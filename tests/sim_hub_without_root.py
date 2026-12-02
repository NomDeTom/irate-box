# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The hub's pages with irate_box/root unreadable, as on a box (root's alone, 0700): the hotspot plan the
Network page previews, /admin/hotspot's reply, and a preset's current update pattern all come from what root
published (netinv.json's radio_caps, control/security.json), never from importing root's code. Found on two
boards: /admin/hotspot failed with "cannot import name 'radiocaps' from 'irate_box.root'".
python3 tests/sim_hub_without_root.py"""

import copy
import importlib.abc
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
T = Path(tempfile.mkdtemp(prefix="hub-without-root-"))
os.environ["HUB_STATE_DIR"] = str(T)
os.environ["HUB_ETC_DIR"] = str(T / "etc")
(T / "control").mkdir(parents=True)
sys.path.insert(0, str(REPO))
from irate_box.hub import (
    apmode,
    hotspot,
    netinv,
    server,
)

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info}"))
    fails += not cond


class _RootUnreadable(importlib.abc.MetaPathFinder):
    """irate_box.root as the hub sees it on a box: the directory is there, nothing in it can be imported."""

    def find_spec(self, name, path=None, target=None):
        if name == "irate_box.root" or name.startswith("irate_box.root."):
            raise ImportError(f"cannot import name {name!r} (irate_box/root is root's alone)")
        return None


@contextmanager
def as_the_hub():
    saved = {k: v for k, v in sys.modules.items() if k == "irate_box.root" or k.startswith("irate_box.root.")}
    for k in saved:
        del sys.modules[k]
    finder = _RootUnreadable()
    sys.meta_path.insert(0, finder)
    try:
        yield
    finally:
        sys.meta_path.remove(finder)
        sys.modules.update(saved)


phys = netinv.parse_phys((REPO / "tests" / "fixtures" / "iw-list-aic8800dc.txt").read_text())
radio = dict(copy.deepcopy(phys["phy0"]), iface="wlan0", phy="phy0", type="managed", owner="networkmanager")
radio["link"] = {"ssid": "home", "channel": 11}
inv = {
    "radios": [radio],
    "uplink": {"iface": "wlan0", "kind": "wifi"},
    "country": "GB",
    "stacks": {"networkmanager": {"running": True}, "hostapd": {"installed": False}},
}
verdicts = netinv.ap_verdicts(inv)

# Root's plan, from the stored rows it reads itself: a failed try on a channel of its own.
stored = {"phy0": {"own-channel": {"value": "no", "detail": ""}}}
as_root = apmode.plan(inv, verdicts, caps=stored)
from irate_box.root import radiocaps

published = dict(inv, radio_caps={"phy0": {"rows": radiocaps.rows(radio, stored["phy0"])}})

with as_the_hub():
    try:
        as_hub = apmode.plan(published, verdicts)
        err = None
    except ImportError as exc:
        as_hub, err = None, exc
    check("the hub plans the hotspot without importing irate_box.root", err is None, err)
    check(
        "  from the rows root published (radio_caps), the same plan root makes: rung 3, following the link (11)",
        as_hub == as_root and (as_hub["rung"], as_hub["kind"], as_hub["channel"]) == (3, "follow", 11),
        {"hub": as_hub, "root": as_root},
    )
    bare = apmode.plan(inv, verdicts)
    check(
        "  a radio root has not recorded yet: a plan all the same, its own channel still to be tried",
        (bare["rung"], bare["kind"], bare["to_try"]) == (2, "own-channel", True),
        bare,
    )

    # /admin/hotspot's reply: the root helper's status record and the inventory, both published by root.
    (T / "control" / "netinv.json").write_text(json.dumps(dict(published, ap=verdicts)))
    (T / "control" / "ap.json").write_text(json.dumps({"up": False, "plan": None, "caps": stored, "owner": {}}))
    run = hotspot.running()
    check(
        "/admin/hotspot's running part has the preview (the page said: Could not read the hotspot)",
        isinstance(run.get("preview"), dict)
        and run["preview"].get("rung") == 3
        and run.get("radios") == [{"iface": "wlan0", "channels": list(range(1, 14))}],
        run,
    )

    # A preset's current auto-update pattern: from root's security scan, not root's security module.
    security_json = T / "control" / "security.json"
    unattended = {"id": "unattended", "status": "ok", "pattern": {"often": 24, "act": 2, "chosen": True}}
    security_json.write_text(json.dumps({"findings": [{"id": "ssh"}, unattended]}))
    check(
        "a preset's autoupdate choice reads the owner's pattern root published: 24-2",
        server._preset_choice_current("autoupdate-set:24-1", {}) == "24-2",
        server._preset_choice_current("autoupdate-set:24-1", {}),
    )
    unattended["pattern"]["chosen"] = False
    security_json.write_text(json.dumps({"findings": [unattended]}))
    check(
        "  the default, not chosen by the owner: no current pattern",
        server._preset_choice_current("autoupdate-set:24-1", {}) is None,
    )
    security_json.unlink()
    check(
        "  no security scan yet: no current pattern", server._preset_choice_current("autoupdate-set:24-1", {}) is None
    )

print(f"\n{fails} failed")
sys.exit(1 if fails else 0)
