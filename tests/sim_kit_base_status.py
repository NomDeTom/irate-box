# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The status a kit fetch resolves against is the box without its kits, and that status must still be
consistent: on lyra-bench a base package installed after a kit depended on a package the kit added, so
removing only the kits' packages left apt refusing the whole fetch with "Unmet dependencies". Uses the
real stanzas from lyra-bench's dpkg status (tests/fixtures/lyra-bench-kits-base-status.txt).
python3 tests/sim_kit_base_status.py"""

import os
import re
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "lyra-bench-kits-base-status.txt"
T = Path(tempfile.mkdtemp(prefix="kit-base-"))
os.environ.update(
    HUB_STATE_DIR=str(T / "state"),
    HUB_KITS_ROOT=str(T / "cache"),
    HUB_KITS_DEFS=str(T / "defs"),
    HUB_DPKG_STATUS=str(FIXTURE),
    HUB_POLICY_RC=str(T / "policy-rc.d"),
)
(T / "defs").mkdir()
sys.path.insert(0, str(REPO))
from irate_box.root import kits

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info}"))
    fails += not cond


def stanzas(text):
    out = []
    for s in text.split("\n\n"):
        s = s.strip("\n")
        if s.strip() and s.startswith("Package: "):
            out.append(s)
    return out


def field(stanza, name):
    lines, on = [], False
    for line in stanza.splitlines():
        if line.startswith(name + ":"):
            on = True
            lines.append(line.split(":", 1)[1].strip())
        elif on and line.startswith(" "):
            lines.append(line.strip())
        elif on:
            break
    return " ".join(lines)


def names(text):
    return {s.split("\n", 1)[0][len("Package: ") :] for s in stanzas(text)}


def groups(stanza):
    """[[alternative, ...], ...] for Depends and Pre-Depends, versions and architectures stripped."""
    out = {}
    for name in ("Pre-Depends", "Depends"):
        for group in field(stanza, name).split(","):
            alts = []
            for alt in group.split("|"):
                alt = alt.strip().split("(")[0].split(":")[0].strip()
                if alt:
                    alts.append(alt)
            if alts:
                out.setdefault(name, []).append(alts)
    return [g for gs in out.values() for g in gs]


def provides(stanza):
    return {p.strip().split("(")[0].split(":")[0].strip() for p in field(stanza, "Provides").split(",") if p.strip()}


# The real fixture, and every package it names: a dependency on a package outside it is a base
# package this excerpt does not model, so it counts as present.
FIXTURE_TEXT = FIXTURE.read_text()
UNIVERSE = names(FIXTURE_TEXT)
BY_NAME = {s.split("\n", 1)[0][len("Package: ") :]: s for s in stanzas(FIXTURE_TEXT)}


def broken(text):
    """The packages apt-get check would name: installed here, and a dependency no alternative satisfies."""
    have = names(text)
    provided = set()
    for name in have:
        if name in BY_NAME:
            provided |= provides(BY_NAME[name])
    out = set()
    for name in have:
        if name not in BY_NAME:
            continue
        for group in groups(BY_NAME[name]):
            if not any(a in have or a in provided or a not in UNIVERSE for a in group):
                out.add(name)
                break
    return out


class R:
    def __init__(self, out="", rc=0):
        self.stdout, self.stderr, self.returncode = out, "", rc


def opt(cmd, key):
    for i, a in enumerate(cmd):
        if a == "-o" and cmd[i + 1].startswith(key + "="):
            return cmd[i + 1].split("=", 1)[1]
    return None


def fake(cmd, timeout=0, check=True, env=None):
    assert Path(cmd[0]).name == "apt-get", cmd
    text = Path(opt(cmd, "Dir::State::status")).read_text()
    bad = broken(text)
    if "check" in cmd:
        if not bad:
            return R("Reading package lists...\n")
        lines = "\n".join(f" {p} : Depends: x but it is not installed" for p in sorted(bad))
        return R(f"Reading package lists...\nThe following packages have unmet dependencies:\n{lines}\n", rc=100)
    if "install" in cmd and bad:
        return R(
            "E: Unmet dependencies. Try 'apt --fix-broken install' with no packages (or specify a solution).\n", rc=100
        )
    return R("")


kits.run = fake

# What the kits on lyra-bench had added, as installed.json recorded it (the fixture's members).
LEAVE_OUT = {
    "gettext-base",
    "libdeflate0",
    "libgdk-pixbuf-2.0-0",
    "libgdk-pixbuf2.0-common",
    "libjbig0",
    "libjpeg62-turbo",
    "liblerc4",
    "libsctp1",
    "libsharpyuv0",
    "libtiff6",
    "libwebp7",
    "libxcb-shm0",
    "shared-mime-info",
}
# The old filter: drop only the kits' packages. It is what left the box refusing every fetch.
naive = "\n\n".join(s for s in stanzas(FIXTURE_TEXT) if s.split("\n", 1)[0][len("Package: ") :] not in LEAVE_OUT)
naive_dest = T / "status.naive"
naive_dest.write_text(naive + "\n")
check(
    "the fixture reproduces the box: dropping only the kits' packages leaves packages broken",
    broken(naive) == {"gettext", "libegl-mesa0", "libnotify4", "stress-ng"},
    sorted(broken(naive)),
)

dest = T / "status"
kits._base_status(dest, LEAVE_OUT)
base = dest.read_text()
have = names(base)

check("base status: the kits' packages are gone", not (have & LEAVE_OUT), sorted(have & LEAVE_OUT))
check(
    "base status: the packages they broke are gone too",
    not (
        have
        & {
            "gettext",
            "libegl-mesa0",
            "libnotify4",
            "stress-ng",
            "libegl1",
            "intltool-debian",
            "po-debconf",
            "debhelper",
        }
    ),
    sorted(
        have
        & {
            "gettext",
            "libegl-mesa0",
            "libnotify4",
            "stress-ng",
            "libegl1",
            "intltool-debian",
            "po-debconf",
            "debhelper",
        }
    ),
)
check("base status: apt finds it consistent", broken(base) == set(), sorted(broken(base)))
check("base status: a package the kits did not touch stays", {"libacl1", "libattr1"} <= have, sorted(have))

# The fetch asks apt to resolve against this status; on the old status apt refused the whole request.
r = kits.run(["apt-get", "install", "--print-uris", "-o", f"Dir::State::status={dest}", "some-package"], check=False)
check("a fetch resolves against the consistent base status", r.returncode == 0, r.stdout.strip())
# With only the kits' packages dropped the same request is refused, which is the failure on the box.
r = kits.run(
    ["apt-get", "install", "--print-uris", "-o", f"Dir::State::status={naive_dest}", "some-package"], check=False
)
check("and the old filtered status is refused, as the box was", r.returncode != 0)

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
