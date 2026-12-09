# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The status a kit fetch resolves against is the box without its kits, and that status must still be
consistent: on lyra-bench a base package installed after a kit depended on a package the kit added, so
removing only the kits' packages left apt refusing the whole fetch with "Unmet dependencies". Uses the
real stanzas from lyra-bench's dpkg status (tests/fixtures/lyra-bench-kits-base-status.txt).
python3 tests/sim_kit_base_status.py"""

import json
import os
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


def unmet(stanza, have, provided):
    """The dependency groups this package has that nothing installed or provided satisfies."""
    return [
        " | ".join(group)
        for group in groups(stanza)
        if not any(a in have or a in provided or a not in UNIVERSE for a in group)
    ]


def status_have(text):
    have = names(text)
    provided = set()
    for name in have:
        if name in BY_NAME:
            provided |= provides(BY_NAME[name])
    return have, provided


def broken(text):
    """The packages apt-get check would name: installed here, and a dependency no alternative satisfies."""
    have, provided = status_have(text)
    out = set()
    for name in have:
        if name in BY_NAME and unmet(BY_NAME[name], have, provided):
            out.add(name)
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
        have, provided = status_have(text)
        lines = "\n".join(
            f" {p} : Depends: {', '.join(unmet(BY_NAME[p], have, provided))} but it is not installed"
            for p in sorted(bad)
        )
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
said_log = []
diag = kits._base_status(dest, LEAVE_OUT, log=said_log.append)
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

# The diagnostics the update doctor reads, and the log that says which packages went and why.
check("base status: it says how many rounds it took", diag.get("rounds", 0) >= 2, diag)
check(
    "base status: the diagnostics name the base packages it dropped",
    {"gettext", "libnotify4", "libegl-mesa0", "stress-ng"} <= set(diag.get("dropped") or []),
    diag.get("dropped"),
)
check(
    "base status: the diagnostics keep the apt-get check lines that named them",
    any("gettext" in ln and "gettext-base" in ln for ln in diag.get("lines") or []),
    diag.get("lines"),
)
check(
    "base status: the log names each round's packages and the result",
    any("round 1" in ln and "gettext" in ln for ln in said_log) and any("left out over" in ln for ln in said_log),
    said_log,
)
check(
    "a refusal keeps apt's first E: line for the doctor",
    kits._first_apt_error(
        "apt-get install failed: E: Unmet dependencies. Try 'apt --fix-broken install'; E: more detail"
    )
    == "E: Unmet dependencies. Try 'apt --fix-broken install'",
    kits._first_apt_error("apt-get install failed: E: Unmet dependencies."),
)

# A check that fails without naming a package (a lock, a timeout, an odd format) must say so, not fall
# through as if the status were consistent.
nameless_log = []


def fake_nameless(cmd, timeout=0, check=True, env=None):
    if "check" in cmd:
        return R("E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 42.\n", rc=100)
    return R("")


kits.run = fake_nameless
nameless_diag = kits._base_status(T / "status.nameless", LEAVE_OUT, log=nameless_log.append)
check(
    "base status: a check that names no package is reported, not swallowed",
    (nameless_diag.get("check_failed") or {}).get("rc") == 100
    and (nameless_diag.get("check_failed") or {}).get("errors", [""])[0].startswith("E: "),
    nameless_diag,
)
check(
    "base status: the log says the fetch will fail on an inconsistent base status",
    any("without naming a package" in ln and "fetch will fail" in ln for ln in nameless_log),
    nameless_log,
)
# The bounded loop must not end silently: at the cap it logs and records that apt still names packages.
cap_calls = {"n": 0}


def endless(status):
    cap_calls["n"] += 1
    name = f"pkg{cap_calls['n']}"
    return {"rc": 100, "names": {name}, "lines": [f" {name} : Depends: x but it is not installed"], "errors": []}


real_check = kits._status_check
kits._status_check = endless
cap_log = []
cap = kits._base_status(T / "status.cap", LEAVE_OUT, log=cap_log.append)
kits._status_check = real_check
check(
    "base status: the 50-round cap is logged and recorded, not swallowed",
    (cap.get("check_failed") or {}).get("rc") == 100
    and "50 rounds" in ((cap.get("check_failed") or {}).get("errors") or [""])[0]
    and any("50 rounds" in line for line in cap_log),
    cap,
)

kits.run = fake

# The fetch asks apt to resolve against this status; on the old status apt refused the whole request.
r = kits.run(["apt-get", "install", "--print-uris", "-o", f"Dir::State::status={dest}", "some-package"], check=False)
check("a fetch resolves against the consistent base status", r.returncode == 0, r.stdout.strip())
# With only the kits' packages dropped the same request is refused, which is the failure on the box.
r = kits.run(
    ["apt-get", "install", "--print-uris", "-o", f"Dir::State::status={naive_dest}", "some-package"], check=False
)
check("and the old filtered status is refused, as the box was", r.returncode != 0)

# The update doctor's findings for the same failure modes, from the real diagnostics above and a
# check that named no package.
from irate_box.root import health as Health
from irate_box.root import hub_control as H

(T / "cache").mkdir(exist_ok=True)
(T / "cache" / "fetch-diagnostics.json").write_text(
    json.dumps(
        {
            "recovery": {"state": "failed", "at": 1, "why": "E: Unmet dependencies.", "base": diag, "fetched_only": []},
            "rockchip": {
                "state": "failed",
                "at": 1,
                "why": "E: Unmet dependencies.",
                "base": nameless_diag,
                "fetched_only": [],
            },
            "security": {"state": "ok", "at": 1, "base": diag, "fetched_only": ["gettext"]},
            "symbols": {"state": "failed", "at": 1, "why": "E: The package lists could not be parsed.", "base": {}},
        }
    )
)
found = {f["id"]: f for f in H.kits_findings()}
a = found.get("kit-fetch:recovery") or {}
check(
    "doctor: a failed fetch says the base status is inconsistent, with the packages",
    a.get("status") == "problem"
    and a.get("summary", {}).get("id") == "update.kit-fetch.base-inconsistent"
    and "gettext" in (a.get("summary", {}).get("args", {}).get("packages") or ""),
    a,
)
check("doctor: it carries apt's first E: line", "E: Unmet dependencies." in a.get("evidence", []), a.get("evidence"))
b = found.get("kit-fetch:rockchip") or {}
check(
    "doctor: a check that names no package is its own finding, with its return code and error line",
    b.get("status") == "problem"
    and b.get("summary", {}).get("id") == "update.kit-fetch.check-failed"
    and (b.get("summary", {}).get("args", {}).get("rc")) == 100
    and "Could not get lock" in (b.get("summary", {}).get("args", {}).get("error") or ""),
    b,
)
c = found.get("kit-fetch:security") or {}
check(
    "doctor: a successful fetch that dropped base packages is a note, not a warning",
    c.get("status") == "note"
    and c.get("summary", {}).get("id") == "update.kit-fetch.dropped"
    and c.get("summary", {}).get("args", {}).get("n") == len(diag["dropped"]),
    c,
)
d = found.get("kit-fetch:symbols") or {}
check(
    "doctor: any other failed fetch carries apt's first E: line and the kit",
    d.get("status") == "problem"
    and d.get("summary", {}).get("id") == "update.kit-fetch.failed"
    and d.get("summary", {}).get("args", {}).get("kit") == "symbols"
    and d.get("summary", {}).get("args", {}).get("why") == "E: The package lists could not be parsed.",
    d,
)

box = Health.check_toolkit_fetch()
one = box[0] if len(box) == 1 else {}
check(
    "box doctor: one summary for the failed fetches, naming them and pointing to the Updates doctor",
    len(box) == 1
    and one.get("status") == "problem"
    and {"recovery", "symbols"} <= set((one.get("summary", {}).get("args", {}).get("kits") or "").split(", "))
    and "security" not in (one.get("summary", {}).get("args", {}).get("kits") or "")
    and bool(one.get("go")),
    box,
)
(T / "cache" / "fetch-diagnostics.json").write_text("{}")
check("box doctor: nothing when no fetch is notable", Health.check_toolkit_fetch() == [])

# The same finding with a new time must not rewrite the card.
kits._record_fetch("probe", {"state": "ok", "at": 10, "base": diag, "fetched_only": []})
before = kits.fetch_diagnostics().get("probe")
mtime = kits.FETCH_DIAGNOSTICS.stat().st_mtime_ns
kits._record_fetch("probe", {"state": "ok", "at": 20, "base": diag, "fetched_only": []})
check(
    "fetch diagnostics: the same finding with a new time writes nothing and keeps its time",
    kits.fetch_diagnostics().get("probe") == before and kits.FETCH_DIAGNOSTICS.stat().st_mtime_ns == mtime,
    kits.fetch_diagnostics().get("probe"),
)
kits._record_fetch("probe", None)

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
