# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The uplink watchdog's decisions against a simulated clock: pace, reach and sensitivity, flapping on
the ladder, the guards, overrides, episodes, stalls, a wedged driver. No network is touched.
python3 tests/sim_uplink.py"""

import sys
from pathlib import Path

REPO = str(__import__("pathlib").Path(__file__).resolve().parents[1])
sys.path.insert(0, REPO)
from irate_box.hub import uplink as U

ALL = {"reconnect", "restart", "radio", "reboot", "pin"}
NO_PIN = ALL - {"pin"}
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info}"))
    fails += not cond


# The levels by name in these tests: pace/reach (and guests). The old single dial's names map to
# these where a case is about the same thing (patient: reconnect only; stubborn: everything, guests or not).
LV = {
    "off": ("gentle", "watch", "protect"),
    "patient": ("gentle", "reconnect", "protect"),
    "standard": ("steady", "restart", "protect"),
    "persistent": ("brisk", "radio", "protect"),
    "stubborn": ("urgent", "reboot", "ignore"),
}


def C(e, sens=3, over=None, **kw):
    pace, reach, guests = LV[e] if e in LV else (*e.split("/"), "protect")
    return dict({"pace": pace, "reach": reach, "guests": guests, "sensitivity": sens, "overrides": over or {}}, **kw)


def outage(e, sens, dur, link=False, guests=0, busy=None, uptime=1e9, can=NO_PIN, over=None, step=5):
    """Link down (or gateway silent) for dur seconds, observed every `step` s; returns [(t, action)].
    Without NetworkManager's "pin" unless asked, so the ladder's own steps show."""
    w = U.Watch(U.effective(C(e, sens, over)))
    acts = []
    for t in range(0, dur, step):
        obs = {
            "link": link,
            "gateway": False if link else None,
            "drops": [],
            "guests": guests,
            "busy": busy,
            "uptime": uptime + t,
            "can": can,
        }
        for a in w.tick(1000 + t, obs):
            acts.append((t, a))
    return acts, w


# 1. On the ladder after `sensitivity` misses (3 here, every 5 s: at 10 s); each step at its pace's time from the drop.
a, w = outage("patient", 3, 3600)
check(
    "sensitivity 3: on the ladder at the third miss; gentle's reconnect 5 min after the drop, not after the misses",
    a[0] == (300, "reconnect"),
    a[:3],
)
check("reach reconnect: only reconnects", {x for _, x in a} == {"reconnect"}, a)
gaps = [a[i + 1][0] - a[i][0] for i in range(len(a) - 1)]
check("gentle: reconnects back off 900→1800→…", gaps[:2] == [900, 1800], gaps)
a, w = outage("gentle/reboot", 3, 8000)
check(
    "gentle pace, reach reboot: restart 30 min after the drop, radio 60, reboot 120",
    [x for x in a if x[1] != "reconnect"] == [(1800, "restart"), (3600, "radio"), (7200, "reboot")],
    [x for x in a if x[1] != "reconnect"],
)
check(
    "the defaults are the steady pace and retry, the highest reach and 3 missed checks",
    U.DEFAULT["pace"] == "steady"
    and U.DEFAULT["retry"] == "steady"
    and U.DEFAULT["reach"] == "reboot"
    and U.DEFAULT["sensitivity"] == 3
    and U.load_settings()["reach"] == "reboot",
)
a, w = outage("standard", 3, 3600)
check(
    "steady pace: reconnect a minute after the drop, restart at 10",
    a[0] == (60, "reconnect") and (600, "restart") in a,
    a,
)
check("reach restart: no radio/reboot", not ({"radio", "reboot"} & {x for _, x in a}), a)
a, w = outage("persistent", 3, 3600)
check(
    "brisk: reconnect at once, restart at +5 min, radio +15",
    a[0] == (10, "reconnect") and (300, "restart") in a and (900, "radio") in a,
    a,
)
a, w = outage("stubborn", 3, 7200)
check(
    "urgent: reboot at +30 min",
    (1800, "reboot") in a,
    [x for x in a if x[1] != "reconnect"],
)

# 2. Sensitivity: the number of misses, within the pace's window.
a, w = outage("standard", 1, 600, link=True, step=30)
check("sensitivity 1: the first missed check puts it on the ladder", a[0] == (60, "reconnect"), a[:2])
a, w = outage("standard", 5, 1200, link=True, step=60)
check(
    "sensitivity 5, a check a minute: on the ladder at the fifth miss (4 min), the reconnect at once, as its minute is over",
    a[0] == (240, "reconnect"),
    a[:2],
)


# The steps' times count from when the link dropped, however long the misses take to add up.
def dropped(e, sens, looks, over=None):
    """looks: [(t, link, drops)]; returns what is done, when."""
    w = U.Watch(U.effective(C(e, sens, over)))
    return [(t, x) for t, up, d in looks for x in w.tick(t, {"link": up, "drops": d, "can": NO_PIN, "uptime": 1e9})], w


late = [(1000 + t, False, [990] if t == 0 else []) for t in range(0, 1200, 10)]
a, w = dropped("standard", 3, late)
check(
    "counted from the drop, not the first failed check after it",
    a[0] == (1050, "reconnect") and (1590, "restart") in a,
    a,
)
a, w = dropped("standard", 3, [(1000, False, [700, 995]), *late[1:]])
check(
    "  an earlier drop that had come back is not where it counts from",
    a[0] == (1060, "reconnect"),
    a,
)
# NetworkManager joins and is dropped again a few times before it gives up: each a drop, none seen up by a check.
a, w = dropped("standard", 3, [(1000, False, []), (1010, False, [1000, 1004, 1008]), *late[2:]])
check(
    "  short joins between two failed checks don't start it afresh",
    a[0] == (1060, "reconnect"),
    a,
)
a, w = dropped(
    "standard",
    3,
    [
        (1000, False, []),
        (1010, True, []),
        *[(1020 + t, False, []) for t in range(0, 300, 10)],
    ],
)
check("  a check that finds it up does", a[0] == (1080, "reconnect"), a)
a, w = dropped("standard", 15, [(t, False, []) for t in range(0, 1200, 60)], over={"window": 1800})
check(
    "a high sensitivity uses up the restart's time (14 min): the reconnect still comes first, the restart a check later",
    a[:2] == [(840, "reconnect"), (900, "restart")],
    a,
)
w = U.Watch(U.effective(C("standard", 3)))
for t, ok in [(0, False), (60, False), (120, True)]:
    w.tick(t, {"link": True, "gateway": ok, "drops": [], "can": ALL})
check(
    "two misses then fine: not on the ladder, nothing logged",
    w.outage is None and not w.events and w.misses == 2,
    list(w.events),
)
for t, ok in [(700, False)]:
    w.tick(t, {"link": True, "gateway": ok, "drops": [], "can": ALL})
check(
    "  the two have left steady's 10-minute window: one miss, still not on it",
    w.outage is None and w.misses == 1,
    w.misses,
)
w = U.Watch(U.effective(C("standard", 3)))
for t in (0, 200, 400):  # a miss every 200 s, fine between: spread out, still 3 within 10 min
    w.tick(t, {"link": True, "gateway": False, "drops": [], "can": ALL})
    w.tick(t + 60, {"link": True, "gateway": True, "drops": [], "can": ALL})
check(
    "misses spread out within the window count as much as ones together",
    w.events and w.events[0]["kind"] == "down",
    list(w.events),
)
try:
    U.validate({"sensitivity": 0})
    check("sensitivity 0 refused", False)
except ValueError:
    check("sensitivity 0 refused", True)
check("sensitivity as a number, from a form's string too", U.validate({"sensitivity": "7"})["sensitivity"] == 7)


# 3. Flapping: drops between checks are misses; past the line the link is on the ladder while it flaps.
def flap(sens=3, can=ALL, hold=0, n=10, every=60, reach="standard", evidence=None, **kw):
    w = U.Watch(U.effective(C(reach, sens, **kw)))
    acts = []
    for i in range(n):
        acts += [
            (i, a)
            for a in w.tick(
                1000 + i * every,
                {"link": True, "gateway": True, "drops": [1000 + i * every - 1], "can": can, "hold_until": hold}
                | ({"wedged": evidence} if evidence and i >= 5 else {}),
            )
        ]
    return acts, w


a, w = flap()
check(
    "drops between healthy checks: at the third, on the ladder while it flaps (said so)",
    w.events[0]["kind"] == "down"
    and "on the ladder while it flaps" in w.events[0]["text"]
    and w.outage
    and w.outage["flapping"],
    list(w.events)[:2],
)
check(
    "  its reconnect locked to the strongest access point (what the flap detector's pin did)",
    [x for _, x in a][:1] == ["pin"],
    a,
)
a, w = flap(can=NO_PIN)
check("  without NetworkManager: a plain reconnect", [x for _, x in a][:1] == ["reconnect"], a)
a, w = flap(hold=1e12)
check("  repairs held: nothing done", a == [], a)
a, w = flap(n=4)
for t in range(1300, 2200, 60):
    w.tick(t, {"link": True, "gateway": True, "drops": [], "can": ALL})
check(
    "  the drops stop: off the ladder once fewer than the sensitivity are in the window",
    w.outage is None and any(e["text"].startswith("Steady again: fewer than 3 misses within 10 min") for e in w.events),
    [e["text"] for e in w.events][-2:],
)
a, w = flap(sens=20)
check("  sensitivity 20: ten drops in ten minutes stay below the line", a == [] and w.outage is None, a)

# 4. Guards
a, w = outage("persistent", 3, 3600, guests=2)
check(
    "reach radio + guests: radio held, logged once",
    "radio" not in {x for _, x in a} and sum(e["kind"] == "held" for e in w.events) == 1,
    [e["text"] for e in w.events if e["kind"] == "held"],
)
a, w = outage("stubborn", 3, 7200, guests=2)
check("guests ignored: radio and reboot go ahead", {"radio", "reboot"} <= {x for _, x in a}, a)
a, w = outage("stubborn", 3, 7200, busy="a build")
check(
    "a build running: reboot held", "reboot" not in {x for _, x in a} and any("a build" in e["text"] for e in w.events)
)
a, w = outage("stubborn", 3, 7200, uptime=0)
check(
    "soon after boot: reboot only after reboot_gap uptime",
    (1810, "reboot") not in a and any(x == "reboot" for _, x in a),
    [x for x in a if x[1] == "reboot"],
)
w = U.Watch(U.effective(C("stubborn", 3)), reboots=[0, 10000, 20000])
acts = []
for t in range(30000, 40000, 5):
    acts += w.tick(t, {"link": False, "drops": [], "can": ALL})
check("daily cap of 3 reboots", "reboot" not in acts and any("3 times today" in e["text"] for e in w.events))
a, w = outage("persistent", 3, 3600, can={"reconnect", "reboot"})
check(
    "radio not possible → skipped, logged",
    "radio" not in {x for _, x in a} and any(e["kind"] == "skip" for e in w.events),
)

# 5. Overrides
a, w = outage("persistent", 3, 3600, over={"steps": {"restart": 120, "radio": 300}, "repeat": 0})
check(
    "custom: restart 120, radio 300, no repeats",
    a == [(10, "reconnect"), (120, "restart"), (300, "radio")],
    a,
)
a, w = outage("standard", 3, 3600, over={"steps": {"radio": 300}})
check("custom: a step's time set beyond the reach stays beyond it", "radio" not in {x for _, x in a}, a)
a, w = outage("stubborn", 3, 7200, over={"steps": {"reboot": None}})
check("custom: urgent without reboot", "reboot" not in {x for _, x in a}, a)
a, w = outage("standard", 3, 900, link=True, step=60, over={"window": 90})
check(
    "custom window of 90 s with a check a minute: 3 misses can never fit, so never on the ladder",
    a == [] and w.outage is None,
    a,
)

# 6. Recovery logs duration and steps; its misses go with it
w = U.Watch(U.effective(C("standard", 3)))
for t in range(0, 700, 5):
    w.tick(t, {"link": False, "drops": [], "can": ALL})
w.tick(700, {"link": True, "gateway": True, "drops": [], "can": ALL})
check(
    "recovery logged with what was tried",
    w.events[-1]["kind"] == "up" and "restart" in w.events[-1]["text"],
    w.events[-1],
)
check(
    "off the ladder, and the outage's misses cleared (a link that came back is not repaired for them)",
    w.outage is None and w.misses == 0,
)
w.tick(705, {"link": True, "gateway": False, "drops": [], "can": ALL})
check("  so one miss after it is just one", w.outage is None and w.misses == 1)


# 7. A night on a real board, replayed: the link lost at 0–2,
# 3.5–5 and 11–22 min with NetworkManager there; then NM's restart left no backend (only a radio reset
# or a reboot possible) and the link stayed down for 5 hours.
def night(e="standard", sens=3, over=None, step=30, hours=5):
    w = U.Watch(U.effective(C(e, sens, over)))
    acts, down = [], [(0, 120), (210, 300), (660, 1320)]
    for t in range(0, 1320 + hours * 3600, step):
        lost = t >= 1320 or any(a <= t < b for a, b in down)
        can = NO_PIN if t < 1320 else {"radio", "reboot"}
        for a in w.tick(t, {"link": not lost, "gateway": True if not lost else None, "drops": [], "can": can}):
            acts.append((t, a))
    return acts, w


a, w = night()
# Was a reconnect at 1.0, 4.5 and 12.0 min (the ladder starting afresh each outage; the third wedged the
# firmware). Now: on the ladder at the third missed check (1 min), one reconnect then, nothing on the quick
# relapse, the restart when its time from the episode's start comes.
check(
    "night: one reconnect in the episode (a minute into the first outage), then the restart when due",
    a[:2] == [(60, "reconnect"), (720, "restart")] and [x for _, x in a].count("reconnect") == 1,
    a[:5],
)
check(
    "  the relapse said, and the episode kept",
    any("did not hold" in e["text"] for e in w.events)
    and w.episode["outages"] == 3
    and w.episode["failed"] == ["reconnect"],
    (w.episode, [e["text"] for e in w.events][:8]),
)
end = 1320 + 5 * 3600
check(
    "  after NM's restart, no next step: none it may take is possible",
    not [x for t, x in a if t >= 1320] and w.next_step(end) is None,
    (a[-3:], w.next_step(end)),
)
st = w.stall(end)
check(
    "  stalled, needing a radio reset, which reach restart does not go to",
    st
    and st["needs"] == "radio"
    and st["text"]
    == "Stalled: what could help now is to reset the radio, and the reach set goes no further than to restart the network service.",
    st,
)
check(
    "  said once in the log",
    sum(e["kind"] == "stalled" for e in w.events) == 1,
    [e["text"] for e in w.events if e["kind"] == "stalled"],
)
a, w = night("gentle/reboot")
check(
    "night with the gentle pace (reach reboot, 3 misses): the two short outages back before gentle's 5 minutes, one reconnect"
    " at 12 min, the restart skipped (NM gone), the radio reset at 60 min, a reboot at 120 if that fails: not 5 hours stalled",
    a == [(720, "reconnect"), (3600, "radio"), (7200, "reboot")]
    and any(e["text"] == "Cannot restart the network service here; skipped." for e in w.events),
    a,
)

# Stalls: not while a step is only held, not for watch-only, nothing possible at all said so.
a, w = outage("persistent", 3, 3600, guests=2, can={"radio", "reboot"})
check(
    "stall: a radio reset held for guests is held, not a stall",
    w.stall(1000 + 3600) is None and w.next_step(1000 + 3600)["step"] == "radio",
)
a, w = outage("off", 3, 3600)
check(
    "stall: watch-only is the owner's choice, never a stall",
    w.stall(1000 + 3600) is None and not any(e["kind"] == "stalled" for e in w.events),
)
a, w = outage("standard", 3, 3600, can=set())
check(
    "stall: nothing possible at all",
    w.stall(1000 + 3600)["needs"] is None and "nothing the box can do" in w.stall(1000 + 3600)["text"],
)

# A step asked for on /admin: done now whatever the level and a hold, but only if possible and not held.
w = U.Watch(U.effective(C("standard", 3)))
obs = {"link": False, "drops": [], "can": {"radio", "reboot"}, "guests": 0, "hold_until": 1e12}
for t in range(0, 1200, 30):
    w.tick(t, obs)
check(
    "by hand: the radio reset goes, held repairs or not, and is logged",
    w.by_hand(1200, obs, "radio") == (["radio"], None)
    and w.events[-1]["text"] == "Reset the radio, asked on /admin."
    and "radio" in w.outage["done"],
)
check(
    "  not with guests on the hotspot (the guard holds), said why",
    w.by_hand(1210, dict(obs, guests=1), "radio") == ([], "1 guest is on the hotspot"),
)
check("  not what cannot be done here", w.by_hand(1220, obs, "reconnect")[0] == [] and "cannot" in w.events[-1]["text"])
check("  not a made-up step", w.by_hand(1230, obs, "nuke") == ([], "nuke is not a step"))
import tempfile as _tf

U.ETC = Path(_tf.mkdtemp())
U.NOW = U.ETC / "uplink-now.json"
msg = U.request_step("radio")
check(
    "the request: written for the watchdog, root's only",
    U.NOW.exists() and oct(U.NOW.stat().st_mode & 0o777) == "0o600" and "reset the radio" in msg,
)
check(
    "  taken once",
    U.take_request(__import__("time").time()) == "radio" and not U.NOW.exists() and U.take_request(0) is None,
)
U.request_step("reboot")
check(
    "  one from ten minutes ago is not wanted late",
    U.take_request(__import__("time").time() + 700) is None and not U.NOW.exists(),
)
U.NOW.write_text('{"step": "rm -rf", "at": 1}')
check("  a made-up one is dropped", U.take_request(2) is None and not U.NOW.exists())
try:
    U.request_step("nuke")
    check("request_step refuses a made-up step", False)
except ValueError:
    check("request_step refuses a made-up step", True)


# 7c. Episodes: relapses climb within reach, a single outage is as before, an episode ends.
def relapses(e, downs, can=NO_PIN, total=None, step=10, sens=3):
    w = U.Watch(U.effective(C(e, sens)))
    acts = []
    for t in range(0, total or downs[-1][1] + 1200, step):
        lost = any(a <= t < b for a, b in downs)
        for x in w.tick(t, {"link": not lost, "gateway": True if not lost else None, "drops": [], "can": can}):
            acts.append((t, x))
    return acts, w


a, w = relapses("persistent", [(0, 120), (360, 480), (960, 1080)])
check(
    "episode: three relapses climb reconnect → restart → radio (brisk: restart +5 min, radio +15 min from the episode's start)",
    a == [(20, "reconnect"), (380, "restart"), (980, "radio")],
    a,
)
check(
    "  each relapse names what did not hold",
    [e["text"].split(":")[1].split(",")[0].strip() for e in w.events if "did not hold" in e["text"]]
    == ["reconnect did not hold", "restart the network service did not hold"],
    [e["text"] for e in w.events if "did not hold" in e["text"]],
)
check(
    "  steady again: the episode ends after `relapse` (15 min) up, said with what was tried",
    w.episode is None
    and "Steady again after an episode of 3 outages (tried: reconnect, restart the network service, reset the radio)."
    in [e["text"] for e in w.events],
    [e["text"] for e in w.events][-3:],
)
a, w = relapses("persistent", [(0, 120), (2000, 2120)])
check(
    "episode: an outage more than 15 min after the last is a new episode, from the bottom",
    [x for _, x in a] == ["reconnect", "reconnect"],
    a,
)
a, w = relapses("patient", [(0, 120), (300, 420), (600, 720)])
check(
    "episode: with nothing heavier to climb to (reach reconnect), reconnect is tried again",
    a == [(320, "reconnect"), (620, "reconnect")],
    a,
)
a, w = relapses("patient", [(0, 120), (300, 420), (600, 720)], can=ALL)
check(
    "  with NetworkManager, the second one locked to the strongest access point",
    a == [(320, "reconnect"), (620, "pin")],
    a,
)
a1, _ = outage("standard", 3, 3600)
check(
    "episode: a single outage is as it was (reconnect, back-off, restart at +10 min)",
    (600, "restart") in a1 and a1[0] == (60, "reconnect"),
    a1[:3],
)
a, w = flap(reach="persistent", n=60, every=60)
check(
    "flapping with the gateway answering: one reconnect in an hour, and nothing heavier",
    a == [(2, "pin")],
    a,
)
check(
    "  said once in plain words, and never as a stall: the link works",
    sum("works but is unsteady" in e["text"] for e in w.events) == 1
    and not any(e["kind"] == "stalled" for e in w.events)
    and w.stall(1000 + 59 * 60) is None
    and w.next_step(1000 + 59 * 60) is None,
    [e["text"] for e in w.events],
)
looks = {"backend": "networkmanager", "can": ALL, "up": True, "gw": "192.0.2.1", "answers": True, "pinned": None}
st = U._status(w, 1000 + 59 * 60, C("persistent", 3), "nonet0", obs={"guests": 0}, dry=True, **looks)
check("  the page does not call it down", (st["state"], st["unsteady"]) == ("checking", True), st)
a, w = flap(reach="persistent", n=30, every=60, evidence="scans keep failing as busy (32 in 2 minutes)")
check(
    "  flapping with evidence that the radio has failed: the ladder, as for any failed radio",
    [x for _, x in a if x != "pin"][:2] == ["restart", "radio"],
    a,
)
a, w = flap(reach="persistent", n=30, every=60, on_wedge="radio")
check("  a failed radio set to be reset at once: still nothing heavier without evidence", a == [(2, "pin")], a)
a, w = flap(reach="persistent", n=30, every=60, on_wedge="reboot")
check(
    "  the most aggressive choice for a radio (on_wedge: reboot): climbs by the episode's times (restart +5 min, radio +15)",
    [x for _, x in a if x != "pin"][:2] == ["restart", "radio"] and a[0][1] == "pin",
    a,
)

# 7d. A wedged driver: the evidence, from a real board's journal lines, and what is done with it.
J = (Path(REPO) / "tests/fixtures/aic8800-wedge-2026-10-09/journal.txt").read_text().splitlines()
minute5 = [ln for ln in J if ln.startswith("Oct 09 04:05")]
ev = U.wedge_evidence("wlan0", "networkmanager", "networkmanager", minute5, [], 0)
check(
    "wedged: scans failing as busy, from the journal (04:05, 32 of them)",
    ev == "scans keep failing as busy (32 in 2 minutes)",
    ev,
)
after = [ln for ln in J if ln.startswith("Oct 09 04:10")]
ev = U.wedge_evidence("wlan0", "none", "networkmanager", after, [], 0)
check(
    "  after NM's restart: the backend gone though wlan0 is there, and no supplicant for it",
    ev == "networkmanager no longer runs wlan0, though it is still there; the supplicant cannot be started for wlan0",
    ev,
)
check(
    "  ap0's own lines are not wlan0's",
    U.wedge_evidence("ap0", "networkmanager", "networkmanager", minute5, [], 0) is None,
)
cwev = [{"at": 900, "iface": "wlan0", "kind": "failed", "text": "57 driver errors in a minute: cmd queue crashed"}]
check(
    "  crash watch's radio failure, while not recovered",
    "crash watch saw the radio fail" in U.wedge_evidence("wlan0", "networkmanager", None, [], cwev, 1000)
    and U.wedge_evidence(
        "wlan0", "networkmanager", None, [], cwev + [{"at": 950, "iface": "wlan0", "kind": "recovered"}], 1000
    )
    is None,
)
check(
    "  a quiet journal and a backend that never was: nothing",
    U.wedge_evidence("wlan0", "none", None, ["wlan0: CTRL-EVENT-CONNECTED"], [], 0) is None,
)
check("  not WiFi: never", U.wedge_evidence("eth0", "none", "networkmanager", after, cwev, 1000, wifi=False) is None)


def wedged_night(e, on_wedge, guests=0):
    w = U.Watch(U.effective(C(e, 3, on_wedge=on_wedge)))
    acts = []
    for t in range(0, 3600, 30):
        obs = {
            "link": False,
            "drops": [],
            "can": ALL if t < 600 else {"radio", "reboot"},
            "guests": guests,
            "wedged": "scans keep failing as busy (32 in 2 minutes)" if t >= 300 else None,
        }
        acts += [(t, x) for x in w.tick(t, obs)]
    return acts, w


a, w = wedged_night("persistent", "radio")
check(
    "on_wedge radio, the level reaching it: straight to the radio reset when the evidence comes (not restart at 6 min, radio at 16)",
    a[:3] == [(60, "reconnect"), (240, "pin"), (300, "radio")]
    and any("can't mend a failed radio" in e["text"] for e in w.events),
    a,
)
check("  still failed: reset again 10 min after that, then 30", a[3:] == [(900, "radio"), (2700, "radio")], a)
a, w = wedged_night("persistent", "ladder")
check(
    "on_wedge ladder (the default): the ladder as set, the evidence said once",
    (300, "restart") in a and (900, "radio") in a and sum(e["kind"] == "wedged" for e in w.events) == 1,
    a,
)
a, w = wedged_night("standard", "radio")
st = w.stall(3600)
check(
    "on_wedge radio, the level stopping short of it: stalled, needing a radio reset, with the evidence",
    [x for _, x in a] == ["reconnect"]
    and st
    and st["needs"] == "radio"
    and "looks wedged: scans keep failing" in st["text"],
    (a, st),
)
a, w = wedged_night("persistent", "radio", guests=1)
check(
    "on_wedge radio, guests on the hotspot: held, said once, not reset",
    "radio" not in [x for _, x in a] and sum(e["kind"] == "held" for e in w.events) == 1,
    [e["text"] for e in w.events if e["kind"] == "held"],
)
# The driver resetting its device itself (its firmware stopped answering): left to it while that is recent.
w = U.Watch(U.effective(C("persistent", 3, on_wedge="radio")))
acts = []
for t in range(0, 600, 30):
    own = (t - 300) if 300 <= t < 390 else None
    obs = {
        "link": False,
        "drops": [],
        "can": ALL,
        "guests": 0,
        "wedged": "networkmanager no longer runs wlan0, though it is still there" if t >= 300 else None,
        "driver_reset": own,
    }
    acts += [(t, x) for x in w.tick(t, obs)]
check(
    "the driver's own reset: no radio reset of ours on top of it while it is recent, said once",
    not any(x == "radio" and 300 <= t < 390 for t, x in acts)
    and sum("reset it itself" in e["text"] for e in w.events) == 1,
    (acts, [e["text"] for e in w.events]),
)
check(
    "  still down after it: the ladder goes on (a radio reset)", any(x == "radio" and t >= 390 for t, x in acts), acts
)
check("own_reset: none on a box whose driver counts nothing", U.own_reset() is None)
check(
    "validate: on_wedge ladder by default, radio and reboot accepted, nothing else",
    U.validate({})["on_wedge"] == "ladder"
    and U.validate({"on_wedge": "radio"})["on_wedge"] == "radio"
    and U.validate({"on_wedge": "reboot"})["on_wedge"] == "reboot",
)
try:
    U.validate({"on_wedge": "nuke"})
    check("validate refuses on_wedge nuke", False)
except ValueError:
    check("validate refuses on_wedge nuke", True)


# 7d'. Each outage's cause: a failed radio, or the network at fault.
def caused(e, cause, until=3600, step=30, on_wedge="ladder", **kw):
    w = U.Watch(U.effective(C(e, 3, on_wedge=on_wedge, **kw)))
    acts = []
    for t in range(0, until, step):
        c = cause(t) if callable(cause) else cause
        obs = {"link": False, "drops": [], "can": ALL, "guests": 0, "uptime": 1e9, "cause": c}
        acts += [(t, x) for x in w.tick(t, obs)]
    return acts, w


a, w = caused("stubborn", "absent", until=86400 * 2, step=60)
check(
    "the network gone: reconnects only, never a restart, radio reset or reboot, even with the reach at reboot",
    {x for _, x in a} <= {"reconnect", "pin"} and len(a) > 5 and any("not in range" in e["text"] for e in w.events),
    sorted({x for _, x in a}),
)
gaps = [b - t for (t, _), (b, _) in zip(a, a[1:], strict=False)]
check(
    "  tried again for as long as it takes (the default), the gap growing to an hour (steady)",
    a[-1][0] > 86400 and max(gaps) <= 3600 + 60,
    max(gaps),
)
a2, _ = caused("stubborn", "absent", until=86400 * 2, step=60, retry="sparing")
check(
    "  sparing: fewer tries, the gap growing to 6 hours",
    len(a2) < len(a) and max(b - t for (t, _), (b, _) in zip(a2, a2[1:], strict=False)) > 3600,
    (len(a2), len(a)),
)
a3, w3 = caused("stubborn", "absent", until=86400, step=60, give_up="hour")
check(
    "  give up after an hour: no tries after it, said once, the page told it has stopped",
    max(t for t, _ in a3) < 3600 + 60
    and sum("Stopped trying" in e["text"] for e in w3.events) == 1
    and w3.stall(86000)["text"].startswith("Stopped trying")
    and w3.next_step(86000) is None,
    (a3[-3:], w3.stall(86000)),
)
a, w = caused("stubborn", "join", until=7200)
check(
    "the network seen but not joining: reconnects, and the network service restarted once; no radio reset or reboot",
    {x for _, x in a} <= {"reconnect", "pin", "restart"} and [x for _, x in a].count("restart") == 1,
    a,
)
a, w = caused("stubborn", "gateway", until=7200)
check("joined, the gateway silent: reconnects only", {x for _, x in a} <= {"reconnect", "pin"}, a)
a, w = caused("persistent", lambda t: "absent" if t < 600 else "radio", until=3600, on_wedge="radio")
check("  the cause changing from the network to the radio: the radio reset comes then", (600, "radio") in a, a)
a, w = caused("persistent", "radio", until=3600, on_wedge="reboot", reach="reboot")
check(
    "a failed radio, on_wedge reboot: the radio reset at once, a reboot when it isn't back 3 minutes later",
    a[:2] == [(60, "radio"), (240, "reboot")] and any("not back 3 min after its reset" in e["text"] for e in w.events),
    a,
)
a, w = caused("persistent", lambda t: "radio" if t < 90 else "join", until=1200, on_wedge="reboot", reach="reboot")
check("  the radio back but the network not: no reboot", "reboot" not in [x for _, x in a], a)
a, w = caused("persistent", "radio", until=1200, on_wedge="reboot", reach="radio")
check(
    "  the reach stopping at the radio: no reboot",
    "reboot" not in [x for _, x in a] and ("radio" in [x for _, x in a]),
    a,
)
a, w = caused("persistent", "radio", until=3600, on_wedge="radio")
check(
    "  on_wedge radio: the reset, no reboot of its own (the ladder's own reboot comes at its time)",
    a[0] == (60, "radio") and (240, "reboot") not in a,
    a[:3],
)
# The look: why it is down.
scan = lambda out, code=0: lambda *c, **k: (code, out)  # noqa: E731
check(
    "outage_cause: the driver resetting itself, wedge evidence, a radio's interface gone: the radio",
    U.outage_cause("wlan0", False, None, True, True, None, 12.0, "Home") == "radio"
    and U.outage_cause("wlan0", False, None, True, True, "scans keep failing", None, "Home") == "radio"
    and U.outage_cause("wlan0", False, None, True, False, None, None, "Home") == "radio",
)
check(
    "  joined, the gateway silent: gateway; up and answering: nothing to say",
    U.outage_cause("wlan0", True, False, True, True, None, None, "Home") == "gateway"
    and U.outage_cause("wlan0", True, True, True, True, None, None, "Home") is None,
)
check(
    "  the network in NetworkManager's last scan: join; not in it: absent; no scan list or no profile: can't tell",
    U.outage_cause("wlan0", False, None, True, True, None, None, "Home", run=scan("Other\nHome\n")) == "join"
    and U.outage_cause("wlan0", False, None, True, True, None, None, "Home", run=scan("Other\n")) == "absent"
    and U.outage_cause("wlan0", False, None, True, True, None, None, "Home", run=scan("Error: scan failed", 10))
    == "radio"
    and U.outage_cause("wlan0", False, None, True, True, None, None, "") is None,
)
check(
    "  a name with a colon in it, as nmcli escapes it",
    U.outage_cause("wlan0", False, None, True, True, None, None, "a:b", run=scan("a\\:b\n")) == "join",
)
check("  not WiFi: can't tell", U.outage_cause("eth0", False, None, False, True, None, None, "") is None)
check(
    "  no profile in use yet (the box started with the network gone): the networks it knows, any of them seen: join; none: absent",
    U.outage_cause("wlan0", False, None, True, True, None, None, {"Home", "Work"}, run=scan("Work\n")) == "join"
    and U.outage_cause("wlan0", False, None, True, True, None, None, {"Home", "Work"}, run=scan("Cafe\n")) == "absent",
)


def nm(*c, **k):
    if c[:4] == ("nmcli", "-t", "-f", "UUID,TYPE"):
        return 0, "u1:802-11-wireless\nu2:802-3-ethernet\nu3:802-11-wireless\n"
    return 0, {"u1": "Home", "u3": "Work"}.get(c[-1], "")


check("known_ssids: the WiFi profiles' network names, not the wired ones", U.known_ssids(run=nm) == {"Home", "Work"})
check(
    "wedge_evidence: a radio's interface gone is evidence",
    "wlan0 has gone" in (U.wedge_evidence("wlan0", "none", "networkmanager", [], [], 0, exists=False) or ""),
)
check(
    "  crash watch's failure from before the last reset: left behind",
    U.wedge_evidence("wlan0", "networkmanager", None, [], cwev, 1000, since=950) is None,
)


# 7e. Two dials, the restart guard on a shared radio, settings from before carried over.
def shared(guests, sharing, ignore=False):
    w = U.Watch(U.effective(C("brisk/radio", guests="ignore" if ignore else "protect")))
    acts = []
    for t in range(0, 1200, 10):
        acts += [
            (t, x)
            for x in w.tick(t, {"link": False, "drops": [], "can": ALL, "guests": guests, "shared_radio": sharing})
        ]
    return acts, w


a, w = shared(2, True)
check(
    "guests on a hotspot that shares the radio: the restart held too, said why",
    "restart" not in [x for _, x in a]
    and any("2 guests are on the hotspot, which shares the radio" in e["text"] for e in w.events),
    [e["text"] for e in w.events if e["kind"] == "held"],
)
a, w = shared(2, False)
check(
    "  a hotspot on a radio of its own: the restart goes ahead (the radio reset is held)",
    (300, "restart") in a and "radio" not in [x for _, x in a],
    a,
)
a, w = shared(0, True)
check("  no guests: the restart goes ahead", (300, "restart") in a, a)
a, w = shared(2, True, ignore=True)
check("  guests ignored by the owner: everything goes ahead", {"restart", "radio"} <= {x for _, x in a}, a)
v = U.validate(
    {
        "eagerness": "standard",
        "forgiveness": "strict",
        "overrides": {"guests": "ignore", "check": 45, "grace": 15, "flap_action": "pin"},
    }
)
check(
    "settings from before carried over: eagerness as pace and reach, forgiveness as sensitivity (strict: 2), an overridden guests "
    "as the setting, grace and the flap settings dropped",
    (v["pace"], v["reach"], v["guests"], v["sensitivity"], v["overrides"])
    == ("steady", "reboot", "ignore", 2, {"check": 45})
    and "forgiveness" not in v,
    v,
)
check(
    "  tolerant: 5 missed checks; normal: 3; an overridden misses: that number",
    U.validate({"forgiveness": "tolerant"})["sensitivity"] == 5
    and U.validate({"forgiveness": "normal"})["sensitivity"] == 3
    and U.validate({"overrides": {"misses": 7}})["sensitivity"] == 7,
)
check(
    "  stubborn: urgent, reboot, guests or not; off: watch",
    U.validate({"eagerness": "stubborn"})["guests"] == "ignore"
    and U.validate({"eagerness": "off"})["reach"] == "watch",
)
check(
    "  watch: no steps at all, no repeats",
    U.effective(C("gentle/watch"))["steps"] == {} and U.effective(C("gentle/watch"))["repeat"] == 0,
)
for bad in [{"pace": "fast"}, {"reach": "nuke"}, {"guests": "maybe"}]:
    try:
        U.validate(bad)
        check(f"validate rejects {bad}", False)
    except ValueError:
        check(f"validate rejects {bad}", True)
check(
    "the settings in words",
    U.words(U.validate({"pace": "steady", "reach": "radio", "guests": "ignore", "on_wedge": "radio"}))
    == "steady pace, reach radio, sensitivity 3 missed checks, guests or not, a failed radio reset at once"
    and U.words(U.validate({"pace": "gentle", "on_wedge": "reboot", "retry": "sparing", "give_up": "hour"}))
    == "gentle pace, reach reboot, sensitivity 3 missed checks, a failed radio reset at once and the box rebooted if it is not back, "
    "reconnects at most every 6 h, stops trying after an hour of the network at fault",
)

# 7f. The escalation record (the box doctor's chart): each outage, step, hold and stall, with who took it.
a, w = night("gentle/reboot")
lad = [(e["kind"], e.get("step"), e.get("by")) for e in w.ladder]
check(
    "the ladder's events carry their step and who took it",
    ("repair", "reconnect", "auto") in lad
    and ("repair", "radio", "auto") in lad
    and ("skip", "restart", None) in lad
    and lad[0] == ("down", None, None)
    and ("up", None, None) in lad,
    lad[:8],
)
check(
    "  the log's other events are not on it",
    all(k in U.LADDER_KINDS for k, _, _ in lad) and not any(e["kind"] == "info" for e in w.ladder),
)
w.by_hand(99999, {"link": False, "can": ALL, "guests": 0}, "radio")
check("  a step asked on /admin says so", w.ladder[-1]["step"] == "radio" and w.ladder[-1]["by"] == "hand")
import tempfile as _tf2

import irate_box.root.safeio as _sio

_sio.write = lambda path, text, mode=0o644: Path(path).write_text(text)
L = U.Ladder(Path(_tf2.mkdtemp()) / "uplink-ladder.json")
L.add(w.ladder, "wlan0", 100000)
rows = __import__("irate_box.hub.jsonlog", fromlist=["read"]).read(L.path)
check(
    "the record: compact rows, the interface, the text kept short",
    rows[0] == {"at": 60, "k": "down", "i": "wlan0", "t": "Link lost (3 missed checks within 30 min)."}
    and any(r.get("s") == "radio" and r.get("b") == "auto" for r in rows),
    rows[:3],
)
L.add([{"at": 100000 + 73 * 86400, "kind": "down", "text": "Link lost."}], "wlan0", 100000 + 73 * 86400)
check("  72 days kept, older ones dropped", [r["at"] for r in L.rows] == [100000 + 73 * 86400])
check("  nothing to add: nothing written", L.add([], "wlan0", 0) is None)
L2 = U.Ladder(Path(_tf2.mkdtemp()) / "uplink-ladder.json")
for at, n in ((1000, 0), (1010, 1), (1100, 2), (1250, 1), (1320, 0), (1500, 0), (1650, 0)):
    L2.misses(at, n, 3, "wlan0")
rows2 = __import__("irate_box.hub.jsonlog", fromlist=["read"]).read(L2.path) if L2.path.exists() else []
check(
    "the symptoms: the most misses in each five-minute slot, with the line (the sensitivity) then; quiet slots not kept",
    [(r["at"], r["n"], r["th"]) for r in rows2 if r["k"] == "m"] == [(900, 2, 3), (1200, 1, 3)],
    rows2,
)
L2.misses(1800, 0, 5, "wlan0")
L2.misses(2100, 0, 5, "wlan0")
check(
    "  a quiet slot is kept when the line moved",
    [(r["at"], r["n"], r["th"]) for r in __import__("irate_box.hub.jsonlog", fromlist=["read"]).read(L2.path)][-1]
    == (1800, 0, 5),
)

# 8. validate()
for bad, mid in [
    ({"eagerness": "max"}, "uplink.eagerness.unknown"),
    ({"forgiveness": "lax"}, "uplink.forgiveness.unknown"),
    ({"sensitivity": 21}, "uplink.sensitivity.range"),
    ({"sensitivity": "many"}, "uplink.sensitivity.range"),
    ({"overrides": {"check": 5}}, "uplink.custom.check"),
    ({"overrides": {"rm": 1}}, "uplink.custom.unknown"),
    ({"iface": "a;b"}, "uplink.iface.invalid"),
    ({"overrides": {"steps": {"nuke": 1}}}, "uplink.step.unknown-name"),
    ({"overrides": {"window": 10}}, "uplink.custom.window"),
    ({"overrides": {"steps": {"radio": 90000}}}, "uplink.custom.step-radio"),
    ({"roaming": "lock", "lock_bssid": "aa:bb"}, "uplink.lock.no-bssid"),
    ({"per_iface": {"wlan0": {"sensitivity": 0}}}, "uplink.per-iface.sensitivity"),
    ({"cable_out": "never"}, "uplink.cable-out.unknown"),
]:
    try:
        U.validate(bad)
        check(f"validate rejects {bad}", False)
    except ValueError as exc:
        check(f"validate rejects {bad}: {mid}", exc.message["id"] == mid, exc.message)
try:
    U.validate({"overrides": {"check": 5}})
except ValueError as exc:
    check(
        "  a Custom field out of range: its limits and unit in the sentence",
        exc.message["args"] == {"low": 10, "high": 600}
        and str(exc) == "The check interval must be from 10 to 600 seconds.",
        str(exc),
    )
v = U.validate(
    {"eagerness": "stubborn", "forgiveness": "strict", "overrides": {"check": "45", "steps": {"reboot": None}}}
)
check("validate accepts and coerces", v["overrides"] == {"check": 45, "steps": {"reboot": None}}, v)

# 9. Disconnected by hand: no repairs, logged once; connected again → normal
w = U.Watch(U.effective(C("stubborn", 2)))
acts = []
for t in range(0, 3000, 10):
    acts += w.tick(t, {"link": False, "drops": [], "can": ALL, "owner_off": True})
check("owner disconnect: no action in 50 min", acts == [], acts[:3])
check("owner disconnect: logged once", sum("by hand" in e["text"] for e in w.events) == 1, list(w.events))
w.tick(3000, {"link": True, "gateway": True, "drops": [], "can": ALL})
acts = []
for t in range(3010, 3200, 10):
    acts += w.tick(t, {"link": False, "drops": [], "can": ALL, "owner_off": False})
check("after reconnecting, a real drop is repaired again", "reconnect" in acts, acts)
# The links' uptime history (linkhistory.py): five-minute slots, the worst state in each,
# gaps as no data, the clock going back, 72 days kept; the hour and day buckets the page draws.
import json
import os
import tempfile
import time

from irate_box.hub import linkhistory as LH

os.environ["TZ"] = "UTC"
time.tzset()
D0 = 1791331200  # 2026-10-07 00:00 UTC
h = {}
LH.record(h, "wlan0", "u", D0 + 10)
LH.record(h, "wlan0", "g", D0 + 100)
LH.record(h, "wlan0", "u", D0 + 200)
check("history: a slot holds the worst state seen in it", h["ifaces"]["wlan0"]["s"] == "g", h)
LH.record(h, "wlan0", "u", D0 + 300 * 3 + 5)
check("  a gap is no data", h["ifaces"]["wlan0"]["s"] == "g..u", h["ifaces"]["wlan0"]["s"])
check(
    "  the clock gone back: the sample dropped, the slots ahead stand",
    not LH.record(h, "wlan0", "d", D0 + 300) and h["ifaces"]["wlan0"]["s"] == "g..u",
)
check(
    "  an unknown state is not recorded",
    not LH.record(h, "wlan0", "x", D0 + 1500) and not LH.record(h, "wlan0", ".", D0 + 1500),
)
for k in range(4, LH.KEEP + 11):
    LH.record(h, "wlan0", "u", D0 + 300 * k)
e = h["ifaces"]["wlan0"]
check(
    "  72 days kept, the oldest dropped",
    len(e["s"]) == LH.KEEP and e["first"] + len(e["s"]) - 1 == (D0 + 300 * (LH.KEEP + 10)) // 300,
    (len(e["s"]), e["first"]),
)
LH.record(h, "wlan0", "u", D0 + 300 * (3 * LH.KEEP))
check("  a jump past 72 days starts again", h["ifaces"]["wlan0"]["s"] == "u")
# The last 72 hours: nothing for its first two hours, then up throughout, except a 15-minute
# outage in hour 10 and the owner switching it off for the whole of hour 20.
WIN = D0 - 71 * 3600  # the window's oldest hour starts here (hours[0])
h = {}
for slot_i in range(24, 71 * 12 + 6):  # hour index 2 onward; the window's last hour stops 30 min in
    t = WIN + slot_i * 300 + 30
    hr = slot_i // 12
    st = "o" if hr == 20 else "d" if hr == 10 and 2 <= slot_i % 12 < 5 else "u"
    LH.record(h, "wlan0", st, t, "uplink")
now = WIN + 71 * 3600 + 1800  # half an hour into the current (72nd) hour
out = LH.summarize(h, now)["wlan0"]
check(
    "summary: 72 hours, 72 days, in local time",
    len(out["hours"]) == 72 and len(out["hour_cols"]) == 72 and len(out["hour_full"]) == 72 and len(out["month"]) == 72,
    (len(out["hours"]), len(out["month"])),
)
check(
    "  the outage's hour: up 9 of 12, one drop",
    out["hours"][10] == {"up": 0.75, "n": 12, "drops": 1, "off": False},
    out["hours"][10],
)
check(
    "  the owner's hour off: not up, not a drop, marked off",
    out["hours"][20]["up"] == 0 and out["hours"][20]["drops"] == 0 and out["hours"][20]["off"],
)
check("  before the record began: no data", out["hours"][0] is None and out["hours"][1] is None)
check(
    "  the current (partial) hour: fewer samples",
    out["hours"][71] is not None and out["hours"][71]["n"] == 6,
    out["hours"][71],
)
sm = out["summary"]
check(
    "  in words' worth: the share up, one drop, the longest outage and when",
    sm["drops"] == 1 and sm["longest"] == {"minutes": 15, "at": WIN + 10 * 3600 + 2 * 300} and 0.9 < sm["up"] < 1,
    sm,
)
check("  a day with nothing recorded: no data", out["month"][0].get("up") is None and "date" in out["month"][0])
# The watchdog's recorder: written once a slot closes, never while the clock is not trusted.
U.HISTORY = Path(tempfile.mkdtemp()) / "uplink-history.json"
import irate_box.root.safeio as SIO

SIO.write = lambda path, text, mode=0o644: Path(path).write_text(text)
trust = {"ok": False}
rec = U.History(trusted=lambda: trust["ok"])
rec.note(D0, "wlan0", "u", {"eth0": "d"})
rec.note(D0 + 400, "wlan0", "u", {"eth0": "d"})
check("recorder: nothing while the clock is not trusted", not U.HISTORY.exists() and not rec.hist)
trust["ok"] = True
rec.note(D0 + 700, "wlan0", "u", {"eth0": "d"})
rec.note(D0 + 800, "wlan0", "g", {"eth0": "u"})
check("  kept in memory within a slot", not U.HISTORY.exists())
rec.note(D0 + 900, "wlan0", "u", {})
saved = json.loads(U.HISTORY.read_text())
check(
    "  written as the slot closes: the uplink's full state, the others' link (down, then up: down)",
    saved["ifaces"]["wlan0"]["s"] == "g"
    and saved["ifaces"]["wlan0"]["kind"] == "uplink"
    and saved["ifaces"]["eth0"]["s"] == "d"
    and saved["ifaces"]["eth0"]["kind"] == "link",
    saved,
)
check(
    "  the watched link's letter from its state",
    [
        U.history_state(x, ln)
        for x, ln in (("up", True), ("checking", True), ("down", True), ("down", False), ("off", False))
    ]
    == ["u", "g", "g", "d", "o"],
)
rec.note(D0 + 1000, "wlan0", "u", {}, {"ap0": "u"})
rec.note(D0 + 1200, "wlan0", "u", {})
saved = json.loads(U.HISTORY.read_text())
check(
    "  the hotspot recorded as a kind of its own",
    saved["ifaces"]["ap0"]["kind"] == "hotspot" and saved["ifaces"]["ap0"]["s"] == "u",
    saved["ifaces"].get("ap0"),
)
_types = rec.types
_typed = rec.typed
rec.types, rec.typed = {"wlan0": "managed", "ap0": "AP", "ap9": "AP"}, D0 + 10**9
_exists, _up = U.SYS_NET, U.link_up
_net = Path(tempfile.mkdtemp())
(_net / "ap0").mkdir()
U.SYS_NET = _net
U.link_up = lambda name: name == "ap0"
check(
    "  hotspots(): the AP-mode interfaces there, up or down (one gone left out)",
    rec.hotspots(D0 + 10**9) == {"ap0": "u"},
    rec.hotspots(D0 + 10**9),
)
U.SYS_NET, U.link_up, rec.types, rec.typed = _exists, _up, _types, _typed

# Roaming: by default it roams naturally between access points; ignoring short roams is a checkbox; the blip is 20 s.
check(
    "roaming: roam normally by default, no scans or a lock as choices; a lock needs a BSSID, kept only with lock",
    U.ROAMING == ("roam", "no-scan", "lock")
    and U.validate({})["roaming"] == "roam"
    and U.validate({"roaming": "lock", "lock_bssid": "AA:BB:CC:00:00:01"})["lock_bssid"] == "aa:bb:cc:00:00:01"
    and U.validate({"roaming": "roam", "lock_bssid": "aa:bb:cc:00:00:01"})["lock_bssid"] is None,
)
check(
    "  ignoring short roams a checkbox apart, off by default; the first names read as these",
    U.validate({})["ignore_roams"] is False
    and (U.validate({"roaming": "ignore"})["roaming"], U.validate({"roaming": "ignore"})["ignore_roams"])
    == ("roam", True)
    and (U.validate({"roaming": "count"})["roaming"], U.validate({"roaming": "count"})["ignore_roams"])
    == ("roam", False)
    and U.validate({"roaming": "lock", "lock_bssid": "aa:bb:cc:00:00:01", "ignore_roams": True})["ignore_roams"]
    is True,
)
for bad in (
    {"roaming": "never"},
    {"roaming": "lock"},
    {"roaming": "lock", "lock_bssid": "aa:bb"},
    {"overrides": {"blip": 300}},
    {"ignore_roams": "yes"},
):
    try:
        U.validate(bad)
        check(f"  {bad} refused", False)
    except ValueError:
        check(f"  {bad} refused", True)
check(
    "  the blip 20 s unless set, and said in the settings' words",
    U.effective(C("gentle/reboot"))["blip"] == 20
    and "roams not counted" in U.words(U.validate({"ignore_roams": True}))
    and "locked to aa:bb:cc:00:00:01" in U.words(U.validate({"roaming": "lock", "lock_bssid": "aa:bb:cc:00:00:01"})),
)
# The drop watcher keeps when the link came back; a drop still down and younger than the blip waits.
dw = U.DropWatcher.__new__(U.DropWatcher)
import threading

dw.lock, dw.drops = (
    threading.Lock(),
    {"wlan0": [[100.0, 104.0], [150.0, None], [190.0, None]], "eth0": [[120.0, 121.0]]},
)
got = dw.take("wlan0", now=200, blip=20)
check(
    "drops taken: the one back, and the one down past the blip; the young one waits",
    got == [(100.0, 104.0), (150.0, None)] and dw.drops["wlan0"] == [[190.0, None]],
    got,
)
check(
    "  each link's own: the other link's drop stays for its own take",
    dw.drops["eth0"] == [[120.0, 121.0]]
    and dw.take("eth0", now=200) == [(120.0, 121.0)]
    and dw.take("usb0", now=200) == [],
)
eff_i, eff_c = U.effective(C("gentle/reboot", ignore_roams=True)), U.effective(C("gentle/reboot"))
pairs = [(100.0, 104.0), (300.0, 360.0), (500.0, None)]
check(
    "sorted: back within 20 s on the same network is a roam; ignored, it is no miss; counted, it is",
    U.sort_drops(pairs, eff_i, True) == ([300.0, 500.0], [(100.0, 104.0)])
    and U.sort_drops(pairs, eff_c, True) == ([100.0, 300.0, 500.0], [(100.0, 104.0)]),
)
check("  back on another network: not a roam, a miss", U.sort_drops(pairs, eff_i, False)[0] == [100.0, 300.0, 500.0])


def roaming_night(ignore, every=300, hours=3, gw_fail_at=(), long_at=(), **kw):
    """A roam every `every` s (a 4 s blip), gentle pace, sensitivity 3; the gateway failing at the given checks;
    a 60 s loss of the link (no roam: past `blip`) ending at each check in long_at."""
    eff = U.effective(C("gentle/reboot", ignore_roams=ignore, **kw))
    w = U.Watch(eff)
    acts = []
    for t in range(0, hours * 3600, 120):
        pairs = [(float(b), b + 4.0) for b in range(t - 120 + 7, t, every) if b > 0 and (b - 7) % every == 0]
        pairs += [(t - 70.0, t - 10.0)] if t in long_at else []
        drops, roams = U.sort_drops(pairs, eff, True)
        obs = {"link": True, "gateway": t not in gw_fail_at, "drops": [1000 + d for d in drops], "can": ALL}
        obs["roams"] = [1000 + d[0] for d in roams]
        acts += [(t, a) for a in w.tick(1000 + t, obs)]
    return acts, w


a, w = roaming_night(True)
check(
    "roams ignored: a roam every 5 min, gentle pace, sensitivity 3: never on the ladder",
    a == [] and w.outage is None and not w.misses,
    a[:3],
)
a, w = roaming_night(False)
check(
    "roams counted (the default): the same roams put it on the ladder as flapping, a reconnect locked to the strongest",
    any(x == "pin" or x == "reconnect" for _, x in a)
    and any(e["kind"] == "down" and "flaps" in e["text"] for e in w.events),
    a[:3],
)
check(
    "  roams alone, the gateway answering: one reconnect, never a restart, a radio reset or a reboot (said once each)",
    [x for _, x in a] == ["pin"]
    and [e["step"] for e in w.events if e["kind"] == "held" and "its gateway answers" in e["text"]]
    == ["restart", "radio", "reboot"],
    [(e["at"], e["text"]) for e in w.events if e["kind"] in ("repair", "held")],
)
a, w = roaming_night(False, on_wedge="reboot")
check("  the same with on_wedge: reboot: roams alone are never the radio's fault", [x for _, x in a] == ["pin"], a)
a, w = roaming_night(False, long_at=(1200, 1320, 1440))
check("  real losses among the roams (60 s), the gateway answering: one reconnect", [x for _, x in a] == ["pin"], a)
a, w = roaming_night(False, long_at=(1200, 1320, 1440), on_wedge="reboot")
check(
    "  the same with on_wedge: reboot: not roams alone, so it climbs",
    any(x in ("restart", "radio") for _, x in a),
    [x for _, x in a],
)
a, w = roaming_night(False, gw_fail_at=(3600, 3720, 3840))
check(
    "  roams with the gateway failing too: the misses are not all roams, so the ladder climbs as before",
    any(x in ("restart", "radio") for _, x in a),
    [x for _, x in a],
)


def ladder_replay(rows, tell_roams, start, end, step=120, **kw):
    """lyra-bench's real roams (2026-11-09 20:00 to 03:30, its ladder record, BSSIDs replaced), its settings that
    night (gentle, reach reboot, sensitivity 3, roams counted), the gateway answering at every check (aic-monitor's
    minute checks all said ok). Each roam row with a duration was a drop and back."""
    eff = U.effective(C("gentle/reboot", **kw))
    w = U.Watch(eff)
    blips = [(r["at"] - r["d"], r["at"]) for r in rows if r.get("k") == "roam" and r.get("d")]
    acts = []
    for t in range(int(start), int(end), step):
        pairs = [p for p in blips if t - step < p[1] <= t]
        drops, roams = U.sort_drops(pairs, eff, True)
        obs = {"link": True, "gateway": True, "drops": drops, "can": ALL}
        if tell_roams:
            obs["roams"] = [d[0] for d in roams]
        acts += [(t, x) for x in w.tick(t, obs)]
    return acts, w


_rows = [
    json.loads(ln)
    for ln in (Path(REPO) / "tests/fixtures/uplink-roams-lyra-bench-2026-11-09/ladder.jsonl").read_text().splitlines()
]
a, w = ladder_replay(_rows, False, 1794254400, 1794281400)
check("lyra-bench's night replayed, no roam told apart: reconnects only", a and {x for _, x in a} == {"pin"}, a)
a, w = ladder_replay(_rows, False, 1794254400, 1794262000, on_wedge="reboot")
check(
    "  with on_wedge: reboot, as the watchdog saw it then: on the ladder for roams, a restart and a radio reset",
    "restart" in [x for _, x in a] and "radio" in [x for _, x in a],
    a,
)
a, w = ladder_replay(_rows, True, 1794254400, 1794281400, on_wedge="reboot")
check(
    "  with the roams told apart: the same night, locked reconnects only",
    a and all(x in ("pin", "reconnect") for _, x in a),
    a,
)
a, w = roaming_night(True, gw_fail_at=(1200, 1320, 1440))
check(
    "  ignore still counts failed gateway checks: three in the window, on the ladder",
    any(e["kind"] == "down" and "gateway" in e["text"] for e in w.events),
    [e["text"] for e in w.events],
)
eff = U.effective(C("gentle/reboot", ignore_roams=True))
check("  and a 2-minute loss is a miss whatever the choice", U.sort_drops([(100.0, 220.0)], eff, True) == ([100.0], []))
# Roams made visible: a short drop and back, or a new access point between checks.
r = U.Roams()
r.see(1000, {"bssid": "aa:00:00:00:00:01", "channel": 6}, [])
rows = r.see(1300, {"bssid": "aa:00:00:00:00:02", "channel": 11}, [(1290.0, 1294.0)])
check(
    "roams noted: one row per roam, with where it went",
    rows == [{"at": 1294.0, "k": "roam", "d": 4.0, "b": "aa:00:00:00:00:02", "c": 11}],
    rows,
)
rows = r.see(1600, {"bssid": "aa:00:00:00:00:01", "channel": 6}, [])
check(
    "  a new access point with no drop seen is a roam too",
    rows == [{"at": 1600, "k": "roam", "d": 0, "b": "aa:00:00:00:00:01", "c": 6}] and r.hour() == 2,
    rows,
)
r.see(5300, {"bssid": "aa:00:00:00:00:01", "channel": 6}, [])
check("  the last hour's count forgets older ones", r.hour() == 0)

# The watchdog's start on the ladder: its last check before it stopped, so the chart can end an outage
# a freeze or a reboot left open, and draw the time between as no record.
L3 = U.Ladder(Path(_tf2.mkdtemp()) / "uplink-ladder.json")
L3.started(10000, 8000.04, 120)
L3.started(20000, None, 5000)
L3.started(30000, 31000, 5000)
rows3 = __import__("irate_box.hub.jsonlog", fromlist=["read"]).read(L3.path)
check(
    "a start: its last check, and whether the box had just started",
    rows3[0] == {"at": 10000, "k": "start", "t": "Watching again after the box started.", "last": 8000.0},
    rows3[0],
)
check(
    "  the watchdog restarted alone; no last check known, none said",
    rows3[1] == {"at": 20000, "k": "start", "t": "Watching again (the watchdog restarted)."},
    rows3[1],
)
check("  a last check after the start (the clock stepped) left out", "last" not in rows3[2], rows3[2])
H = __import__("irate_box.hub.linkhistory", fromlist=["gaps"])
S = 300
hist = {
    "slot": S,
    "ifaces": {
        "wlan0": {"first": 100, "s": "uuu....uug", "kind": "uplink"},
        "ap0": {"first": 102, "s": "dd", "kind": "link"},
    },
}
check(
    "no record: the slots no link was recorded in", H.gaps(hist, 110 * S) == [[104 * S, 107 * S]], H.gaps(hist, 110 * S)
)
check("  the slots after the last: not while it may still be writing", H.gaps(hist, 111 * S) == [[104 * S, 107 * S]])
check(
    "  but once two slots have passed, up to now",
    H.gaps(hist, 113 * S + 7) == [[104 * S, 107 * S], [110 * S, 113 * S + 7]],
    H.gaps(hist, 113 * S + 7),
)
check("  nothing recorded: no gaps", H.gaps({}, 1000) == [] and H.gaps(None, 1000) == [])

# Steps switched off per connection: kept as the owner chose them, applied to the connection watched.
c = U.validate({"pace": "steady", "steps_off": {"wlan0": ["restart", "restart"], "eth0": []}})
check(
    "steps_off: kept per connection, in the ladder's order, empty ones dropped",
    c["steps_off"] == {"wlan0": ["restart"]},
    c["steps_off"],
)
check(
    "  the WiFi's ladder without the restart; a wired link's whole",
    sorted(U.effective(c, "wlan0")["steps"]) == ["radio", "reboot", "reconnect"]
    and "restart" in U.effective(c, "eth0")["steps"]
    and "restart" in U.effective(c)["steps"],
)
check("  said in words", "on wlan0 never restart the network service" in U.words(c), U.words(c))
for bad in (
    {"steps_off": {"auto": ["restart"]}},
    {"steps_off": {"wlan0": ["nap"]}},
    {"steps_off": {"-x": ["radio"]}},
    {"steps_off": ["wlan0"]},
):
    try:
        U.validate(bad)
        check(f"  refused: {bad}", False)
    except ValueError:
        check(f"  refused: {bad}", True)
c2 = U.validate({"pace": "steady", "steps_off": {"wlan0": ["reconnect"]}})
check("  no reconnect on a connection: no repeats either", U.effective(c2, "wlan0")["repeat"] == 0)

# The doctor reads how well each step works per connection from the ladder record (health.step_record).
from irate_box.finding import message_args as msg_args
from irate_box.msg import render
from irate_box.root import health as HL

now = 2_000_000_000
rows = []


def outage(t, steps, back_after, wedge_after=None, iface="wlan0"):
    rows.append({"at": t, "k": "down", "i": iface})
    for _k, (s, dt) in enumerate(steps):
        rows.append({"at": t + dt, "k": "repair", "s": s, "b": "auto", "i": iface})
        if wedge_after == s:
            rows.append({"at": t + dt + 20, "k": "wedged", "i": iface})
    rows.append({"at": t + back_after, "k": "up", "i": iface})


d = 86400
for n in range(4):  # reconnect mends it
    outage(now - (10 - n) * d, [("reconnect", 60)], 90)
for n in range(4):  # restart doesn't: the radio reset after it does; twice a wedge right after the restart
    outage(
        now - (5 - n) * d,
        [("reconnect", 60), ("restart", 600), ("radio", 640)],
        700,
        wedge_after="restart" if n < 2 else None,
    )
outage(now - 40 * d, [("restart", 60)], 90)  # older than the 14 days: not counted
rec = HL.step_record(rows, now)["wlan0"]
check(
    "step record: outages in the 14 days, each step's tries and mends",
    rec["outages"] == 8
    and rec["steps"]["reconnect"] == {"tries": 8, "mended": 4, "wedged": 0}
    and rec["steps"]["restart"] == {"tries": 4, "mended": 0, "wedged": 2}
    and rec["steps"]["radio"] == {"tries": 4, "mended": 4, "wedged": 0},
    rec,
)
fs = {f["id"]: f for f in HL.step_findings(rows, {}, now)}
check(
    "  said for the flaky connection",
    "uplink-steps-wlan0" in fs
    and any(
        render(n) == "Restart the network service: mended 0 of 4. The radio's driver wedged soon after it 2 times."
        for n in fs["uplink-steps-wlan0"]["notes"]
    ),
    fs.get("uplink-steps-wlan0"),
)
sk = fs.get("uplink-skip-wlan0-restart")
check(
    "  a finding for the restart, with the wedges, and a link to where it is left out",
    sk
    and sk["status"] == "warn"
    and msg_args(sk, "uplink-skip.wedged")["n"] == 2
    and not sk["actions"]
    and sk["go"]["section"] == "up-steps"
    and sk["go"]["mark"] == "up-step-wlan0-restart",
    sk,
)
check("  none for the steps that work", "uplink-skip-wlan0-reconnect" not in fs and "uplink-skip-wlan0-radio" not in fs)
check(
    "  none once it is left out",
    "uplink-skip-wlan0-restart"
    not in {f["id"] for f in HL.step_findings(rows, {"steps_off": {"wlan0": ["restart"]}}, now)},
)
check(
    "  its words name the action to clear",
    render(msg_args(sk, "uplink-skip.fix")["step"]) == "Restart the network service"
    and msg_args(sk, "uplink-skip.fix")["iface"] == "wlan0",
    sk["fix"],
)
check(
    "  its link lands on that tick",
    (sk["go"]["section"], render(sk["go"]["where"]), sk["go"]["mark"])
    == ("up-steps", "Network → Recovery actions", "up-step-wlan0-restart"),
    sk.get("go"),
)
# One wedge charged to one step; a repeat of a step on the same evidence, a flap with no misses, and steps
# taken while the network was at fault are not held against a step.
r2 = []
t0 = now - 2 * d
r2 += [
    {"at": t0, "k": "down", "i": "wlan0"},
    {"at": t0 + 60, "k": "repair", "s": "reconnect", "b": "auto", "i": "wlan0"},
    {"at": t0 + 100, "k": "wedged", "i": "wlan0"},
    {"at": t0 + 100, "k": "repair", "s": "radio", "b": "auto", "i": "wlan0"},
    {"at": t0 + 130, "k": "up", "i": "wlan0"},
    {
        "at": t0 + 130,
        "k": "down",
        "i": "wlan0",
        "t": "Dropped or missed 0 times within 10 min: on the ladder while it flaps.",
    },
    {"at": t0 + 130, "k": "wedged", "i": "wlan0"},
    {"at": t0 + 130, "k": "repair", "s": "radio", "b": "auto", "i": "wlan0"},
    {"at": t0 + 150, "k": "up", "i": "wlan0"},
]
st = HL.step_record(r2, now)["wlan0"]["steps"]
check(
    "a wedge after a reconnect, the radio reset answering it: charged to the reconnect only; the radio reset mended it "
    "(the flap with no misses and that look's stale wedge not held against it); its repeat on the same evidence not counted",
    st["reconnect"] == {"tries": 1, "mended": 0, "wedged": 1} and st["radio"] == {"tries": 1, "mended": 1, "wedged": 0},
    st,
)
t1 = now - 1 * d
r3 = [
    {"at": t1, "k": "down", "i": "wlan0"},
    {"at": t1 + 5, "k": "cause", "s": "absent", "i": "wlan0"},
    {"at": t1 + 60, "k": "repair", "s": "reconnect", "b": "auto", "i": "wlan0"},
    {"at": t1 + 4000, "k": "up", "i": "wlan0"},
]
check(
    "  steps taken while the network was gone: not judged",
    "reconnect" not in HL.step_record(r3, now)["wlan0"]["steps"],
    HL.step_record(r3, now),
)
# The watchdog itself: a link back in the look a drop is seen in starts no flap with no misses.
w = U.Watch(U.effective(C("brisk/reboot", 3)))
for t in range(0, 300, 30):
    w.tick(t, {"link": False, "drops": [], "can": ALL, "guests": 0})
w.tick(300, {"link": True, "gateway": True, "drops": [295], "can": ALL, "guests": 0})
check(
    "the link back with a drop in the same look: the outage ends, no flap declared with no misses",
    w.outage is None and not any("0 times" in e["text"] for e in w.events),
    [e["text"] for e in w.events][-3:],
)
calm = [r for r in rows if r["at"] < now - 6 * d]
check(
    "  a connection with few outages is not judged",
    not HL.step_findings(calm, {}, now),
    HL.step_findings(calm, {}, now),
)
U.SETTINGS = Path(_tf2.mkdtemp()) / "uplink.json"
U.ETC = U.SETTINGS.parent
U.save_settings(U.validate({"pace": "steady", "steps_off": {"eth0": ["radio"]}}))
said = HL.fix("uplink-skip:wlan0:restart")
check(
    "the doctor's fix: the step left out on that connection, the others kept",
    U.load_settings()["steps_off"] == {"eth0": ["radio"], "wlan0": ["restart"]} and said["args"]["iface"] == "wlan0",
    (U.load_settings()["steps_off"], said),
)

# A connection's own pace, reach, sensitivity, guests and wedge choice (per_iface), before everything else.
v = U.validate(
    {
        "pace": "steady",
        "reach": "reboot",
        "per_iface": {"wlan0": {"reach": "radio", "sensitivity": 5, "pace": "steady"}},
    }
)
check(
    "per connection: kept, less what is the same as for every connection",
    v["per_iface"] == {"wlan0": {"reach": "radio", "sensitivity": 5}},
    v["per_iface"],
)
e_w, e_e = U.effective(v, "wlan0"), U.effective(v, "eth0")
check(
    "  wlan0 runs on its own: no reboot step, its sensitivity",
    "reboot" not in e_w["steps"] and "radio" in e_w["steps"] and e_w["sensitivity"] == 5,
    e_w,
)
check(
    "  eth0 on the settings for every connection",
    "reboot" in e_e["steps"] and e_e["sensitivity"] == v["sensitivity"],
    e_e,
)
check(
    "  with steps_off too, both apply",
    "radio" not in U.effective({**v, "steps_off": {"wlan0": ["radio"]}}, "wlan0")["steps"],
)
for bad in (
    {"wlan0": {"roaming": "lock"}},
    {"wlan0": {"pace": "warp"}},
    {"auto": {"pace": "steady"}},
    {"wlan0": {"sensitivity": 99}},
    ["wlan0"],
):
    try:
        U.validate({"per_iface": bad})
        check(f"refused: per_iface {bad}", False)
    except ValueError:
        check(f"refused: per_iface {bad}", True)
check(
    "none of its own: none kept", U.validate({"per_iface": {"wlan0": {"pace": U.DEFAULT["pace"]}}})["per_iface"] == {}
)

# "Keep retrying": decided by what the profile holds, so a profile written afresh (netplan's, at boot)
# gets the change again, with the values from before it kept for undo.
import json as _json
import tempfile as _tf3

U.RECORD = Path(_tf3.mkdtemp()) / "uplink-changes.json"
held = {"connection.autoconnect-retries": "-1", "connection.auth-retries": "-1"}


def nm_run(*cmd, timeout=60):
    if cmd[:4] == ("nmcli", "-t", "-g", "connection.autoconnect-retries,connection.auth-retries"):
        return 0, f"{held['connection.autoconnect-retries']}\n{held['connection.auth-retries']}"
    if cmd[:3] == ("nmcli", "con", "modify"):
        args = cmd[5:]
        for k, v in zip(args[::2], args[1::2], strict=False):
            held[k] = v
        return 0, ""
    return 0, ""


real_run, real_prof = U.run, U._uplink_profile
U.run, U._uplink_profile = nm_run, lambda: {"uuid": "u-home", "name": "netplan-wlan0-Home"}
said = U.profile(True)
rec = _json.loads(U.RECORD.read_text())
check(
    "Keep retrying: both set to 0, the values from before recorded",
    held == {"connection.autoconnect-retries": "0", "connection.auth-retries": "0"}
    and rec["old"] == {"connection.autoconnect-retries": "-1", "connection.auth-retries": "-1"},
    (held, rec, said),
)
check("  pressed again while they hold: already set", "already set" in U.profile(True))
held.update({"connection.autoconnect-retries": "-1", "connection.auth-retries": "-1"})  # netplan wrote it afresh
said = U.profile(True)
rec = _json.loads(U.RECORD.read_text())
check(
    "  written afresh since: set again, and the record still has the values from before",
    held["connection.auth-retries"] == "0" and rec["old"]["connection.auth-retries"] == "-1",
    (held, rec, said),
)
U.profile(False)
check(
    "  undo puts the values from before back",
    held == {"connection.autoconnect-retries": "-1", "connection.auth-retries": "-1"} and not U.RECORD.exists(),
    held,
)
U.run, U._uplink_profile = real_run, real_prof

# 10. Each manager's repairs: the command the watchdog runs for the steps it has, not NetworkManager alone.
calls = []


def record(*cmd, timeout=60):
    calls.append(cmd)
    return 0, "ran"


_real_active, _real_ifup, _real_netd = U.netinv.active, U.netinv.ifupdown_ifaces, U.netinv.networkd_ifaces
_real_net = U.SYS_NET
U.run = record


def commands(fn):
    calls.clear()
    said = fn()
    return list(calls), said


try:
    # The managers whose restart has one path, each with its reconnect.
    for backend, reconnect, restart in (
        (
            "ifupdown",
            [("ifdown", "--force", "wlan0"), ("ifup", "wlan0")],
            [("systemctl", "restart", "networking")],
        ),
        (
            "networkd",
            [("networkctl", "reconfigure", "wlan0")],
            [("systemctl", "restart", "systemd-networkd")],
        ),
        (
            "dhcpcd",
            [],
            [("systemctl", "restart", "dhcpcd")],
        ),
    ):
        actor = U.Actor("wlan0", backend)
        got_reconnect, said = commands(actor._reconnect)
        check(
            f"{backend}: reconnect runs {reconnect or 'nothing (no way to reconnect)'}",
            got_reconnect == reconnect and (said == "no way to reconnect here" if not reconnect else said == "ran"),
            (got_reconnect, said),
        )
        got_restart, said_restart = commands(actor._restart)
        check(
            f"  restart runs {restart}, said so",
            got_restart == restart and said_restart == "ran",
            (got_restart, said_restart),
        )
    # wpa_supplicant's reconnect, and the three paths of its restart past its own unit.
    actor = U.Actor("wlan0", "wpa_supplicant")
    got, said = commands(actor._reconnect)
    check(
        "wpa_supplicant: reconnect reassociates it",
        got == [("wpa_cli", "-i", "wlan0", "reassociate")] and said == "ran",
        (got, said),
    )
    for label, active, ifup, netd, want in (
        (
            "its own unit when active",
            True,
            set(),
            set(),
            [("systemctl", "restart", "wpa_supplicant@wlan0")],
        ),
        (
            "not active but in ifupdown: the link down and up",
            False,
            {"wlan0"},
            set(),
            [("ifdown", "--force", "wlan0"), ("ifup", "wlan0")],
        ),
        (
            "not active and only networkd has it: the service restarted and the link reconfigured",
            False,
            set(),
            {"wlan0"},
            [("systemctl", "restart", "wpa_supplicant"), ("networkctl", "reconfigure", "wlan0")],
        ),
        (
            "not active and none has it: the service restarted",
            False,
            set(),
            set(),
            [("systemctl", "restart", "wpa_supplicant")],
        ),
    ):
        U.netinv.active = lambda unit, active=active: active
        U.netinv.ifupdown_ifaces = lambda ifup=ifup: set(ifup)
        U.netinv.networkd_ifaces = lambda netd=netd: set(netd)
        got, said = commands(actor._restart)
        check(f"wpa_supplicant restart: {label}", got == want and said == "ran", (got, said))
    # The steps offered per manager, with no links of the machine's own in the way.
    U.SYS_NET = Path(_tf.mkdtemp())
    offered = {b: U.repairs_for(b, "wlan0") for b in ("wpa_supplicant", "ifupdown", "networkd", "dhcpcd")}
    check(
        "the steps offered per manager: reconnect and restart, less dhcpcd's reconnect",
        offered
        == {
            "wpa_supplicant": {"reconnect", "restart", "reboot"},
            "ifupdown": {"reconnect", "restart", "reboot"},
            "networkd": {"reconnect", "restart", "reboot"},
            "dhcpcd": {"restart", "reboot"},
        },
        offered,
    )
finally:
    U.run = real_run
    U.netinv.active, U.netinv.ifupdown_ifaces, U.netinv.networkd_ifaces = _real_active, _real_ifup, _real_netd
    U.SYS_NET = _real_net

# 10b. Locking to the strongest access point while the link is down (lyra-tft, 2026-12-17).
from datetime import datetime as _dt

_PIN_J = (Path(REPO) / "tests/fixtures/uplink-pin-lyra-tft-2026-12-17/journal.txt").read_text().splitlines()


def _pin_ts(line):
    return _dt.fromisoformat(line.split(None, 1)[0]).timestamp()


_T_WRONG = next(_pin_ts(ln) for ln in _PIN_J if "reason=WRONG_KEY" in ln)
_T_CONN = max(_pin_ts(ln) for ln in _PIN_J if "reason=CONN_FAILED" in ln)


def _scan_rows(*rows):
    return "\n".join(f"{b.replace(':', chr(92) + ':')}:SKYTB1H1:{sig}" for b, sig in rows)


_pin_state = {}
_pin_calls = []
_real_shutil_which = U.shutil.which


def _pin_run(*cmd, timeout=60):
    _pin_calls.append(cmd)
    if cmd[0] == "journalctl":
        since = max([float(c.split("@", 1)[1]) for c in cmd if c.startswith("--since=@")] or [0])
        return 0, "\n".join(ln for ln in _PIN_J if _pin_ts(ln) >= since)
    if cmd[0] != "nmcli":
        return 0, ""
    joined = " ".join(cmd)
    if "GENERAL.CONNECTION" in cmd:
        active = _pin_state.get("active")
        return 0, f"GENERAL.CONNECTION:{active['name']}" if active else "GENERAL.CONNECTION:--"
    if "connection.interface-name" in joined:
        target = cmd[-1]
        for prof in _pin_state.get("saved", ()):
            if target in (prof.get("uuid"), prof.get("name")):
                return 0, f"{prof['uuid']}\n{prof.get('iface', '')}\n{prof['ssid']}"
        return 0, ""
    if "connection.uuid,802-11-wireless.ssid" in joined:
        active = _pin_state.get("active")
        return (0, f"{active['uuid']}\n{active['ssid']}") if active else (0, "")
    if "UUID,TYPE" in cmd or ("-f" in cmd and "UUID,TYPE" in cmd):
        return 0, "\n".join(f"{prof['uuid']}:802-11-wireless" for prof in _pin_state.get("saved", ()))
    if "wifi" in cmd and "rescan" in cmd:
        return 0, ""
    if "wifi" in cmd and "list" in cmd:
        return 0, _pin_state.get("scan", "")
    if ("con" in cmd and "up" in cmd) or ("dev" in cmd and "connect" in cmd):
        return 0, "Connection successfully activated"
    return 0, ""


def _pin_netrun(*cmd, timeout=15):
    _pin_calls.append(cmd)
    if cmd[:2] == ("iw", "dev"):
        return _pin_state.get("iw", (127, "iw not found"))
    return 0, ""


def _pin_reset(**state):
    _pin_calls.clear()
    _pin_state.clear()
    _pin_state.update({"active": None, "saved": [], "scan": "", "iw": (127, "iw not found")})
    _pin_state.update(state)


def _pin_call(actor, since=None, gap=0, now=None):
    try:
        return actor.pin(since=since, gap=gap, now=now)
    except TypeError:
        return actor.pin()


def _pin_actor(profile=None):
    actor = U.Actor("wlan0", "networkmanager")
    actor.profile = profile
    return actor


_pin_real_run, _pin_real_netrun = U.run, U.netinv.run
try:
    U.run, U.netinv.run = _pin_run, _pin_netrun
    U.shutil.which = lambda name: None if name == "iw" else _real_shutil_which(name)

    _pin_fails = U.pin_failures("wlan0", "SKYTB1H1", _PIN_J) if hasattr(U, "pin_failures") else {}
    check(
        "pin failures from the real lyra-tft journal: WRONG_KEY on ...15:d9 and CONN_FAILED on ...15:e1, not the good AP",
        set(_pin_fails) == {"50:0f:f5:ad:15:d9", "50:0f:f5:ad:15:e1"}
        and abs(_pin_fails.get("50:0f:f5:ad:15:d9", 0) - _T_WRONG) < 1
        and abs(_pin_fails.get("50:0f:f5:ad:15:e1", 0) - _T_CONN) < 1,
        _pin_fails,
    )

    _pin_reset(scan=_scan_rows(("04:95:E6:72:B6:D1", 89)))
    said = _pin_call(
        _pin_actor({"uuid": "uuid-home", "name": "netplan-wlan0-SKYTB1H1", "ssid": "SKYTB1H1"}), None, 0, _T_WRONG
    )
    check(
        "pin while down: uses the profile's SSID and nmcli scan and locks, with no iw installed",
        said == "locked to 04:95:E6:72:B6:D1"
        and any(c[:4] == ("nmcli", "-w", "45", "con") and "ap" in c and "04:95:E6:72:B6:D1" in c for c in _pin_calls)
        and not any(c[0] == "iw" for c in _pin_calls),
        (said, _pin_calls),
    )

    _pin_reset(
        saved=[{"uuid": "uuid-home", "name": "netplan-wlan0-SKYTB1H1", "ssid": "SKYTB1H1", "iface": "wlan0"}],
        scan=_scan_rows(("04:95:E6:72:B6:D1", 89)),
    )
    said = _pin_call(_pin_actor(), None, 0, _T_WRONG)
    check(
        "  no remembered profile: uses the one saved WiFi profile",
        said == "locked to 04:95:E6:72:B6:D1",
        (said, _pin_calls),
    )

    _pin_reset(
        active={"uuid": "uuid-home", "name": "netplan-wlan0-SKYTB1H1", "ssid": "SKYTB1H1"},
        scan=_scan_rows(("04:95:E6:72:B6:D1", 89)),
    )
    said = _pin_call(_pin_actor(), None, 0, _T_WRONG)
    check(
        "  up with no remembered profile: reads the current SSID from NetworkManager's active connection",
        said == "locked to 04:95:E6:72:B6:D1",
        (said, _pin_calls),
    )

    _pin_reset(scan=_scan_rows(("50:0F:F5:AD:15:D9", 99), ("50:0F:F5:AD:15:E1", 95), ("04:95:E6:72:B6:D1", 80)))
    actor = _pin_actor({"uuid": "uuid-home", "ssid": "SKYTB1H1"})
    said = _pin_call(actor, _T_WRONG - 30, 600, _T_WRONG + 10)
    check(
        "pin holds back a wrong-key or CONN_FAILED BSSID for the reconnect gap and picks the strongest other AP",
        said == "locked to 04:95:E6:72:B6:D1",
        (said, _pin_calls),
    )
    _pin_calls.clear()
    said = _pin_call(actor, _T_WRONG - 30, 600, _T_WRONG + 600)
    check(
        "  after the gap the held BSSID is retried",
        said == "locked to 50:0F:F5:AD:15:D9",
        (said, _pin_calls),
    )
    _pin_reset(scan=_scan_rows(("50:0F:F5:AD:15:E1", 99), ("04:95:E6:72:B6:D1", 80)))
    said = _pin_call(actor, _T_WRONG - 30, 600, _T_WRONG + 10)
    check(
        "  CONN_FAILED alone holds its BSSID back too",
        said == "locked to 04:95:E6:72:B6:D1",
        (said, _pin_calls),
    )
    _pin_reset(scan=_scan_rows(("50:0F:F5:AD:15:D9", 99)))
    said = _pin_call(actor, _T_WRONG - 30, 600, _T_WRONG + 10)
    check(
        "  the only AP for the SSID is used even while held",
        said == "locked to 50:0F:F5:AD:15:D9",
        (said, _pin_calls),
    )

    _pin_reset()
    said = _pin_call(_pin_actor(), _T_WRONG - 30, 300, _T_WRONG + 10)
    check(
        "pin with no profile or AP falls back to the plain reconnect and says so",
        "could not lock" in said
        and "plain reconnect" in said
        and "nothing to lock" not in said
        and any(c[0] == "nmcli" and "connect" in c for c in _pin_calls),
        (said, _pin_calls),
    )
    _pin_reset()
    said = _pin_call(_pin_actor({"uuid": "uuid-home", "ssid": "SKYTB1H1"}), _T_WRONG - 30, 300, _T_WRONG + 10)
    check(
        "  a cached scan with no AP: rescans once, then falls back to the plain reconnect with the profile",
        "could not lock" in said
        and "no access point for SKYTB1H1" in said
        and "plain reconnect" in said
        and any(c[:2] == ("nmcli", "dev") and "rescan" in c for c in _pin_calls)
        and any(c[:4] == ("nmcli", "-w", "45", "con") and "ap" not in c and "uuid-home" in c for c in _pin_calls),
        (said, _pin_calls),
    )

    _pin_reset(scan=_scan_rows(("50:0F:F5:AD:15:D9", 99), ("50:0F:F5:AD:15:E1", 95), ("04:95:E6:72:B6:D1", 80)))
    w = U.Watch(
        U.effective(
            U.validate(
                {
                    "pace": "steady",
                    "reach": "reboot",
                    "guests": "protect",
                    "sensitivity": 3,
                    "steps_off": {"wlan0": ["restart"]},
                }
            ),
            "wlan0",
        )
    )
    obs = {"link": False, "drops": [], "can": ALL, "guests": 0, "uptime": 1e9, "cause": "join"}
    acts = []
    for t in range(1797477000, 1797477490, 60):
        acts += [(t, x) for x in w.tick(t, obs)]
    check(
        "ladder 03:10: cause join, first reconnect plain, then the locked reconnect",
        [x for _, x in acts] == ["reconnect", "pin"],
        acts,
    )
    said = _pin_call(
        _pin_actor({"uuid": "uuid-home", "ssid": "SKYTB1H1"}), w.outage["since"], w.outage["gap"], 1797477480
    )
    check(
        "  and the locked reconnect locks to the working AP instead of doing nothing",
        said == "locked to 04:95:E6:72:B6:D1" and any("ap" in c and "04:95:E6:72:B6:D1" in c for c in _pin_calls),
        (said, _pin_calls),
    )

    _pin_reset(saved=[{"uuid": "uuid-home", "ssid": "SKYTB1H1"}], scan=_scan_rows(("04:95:E6:72:B6:D1", 89)))
    cable = U.Actor("eth0", "networkmanager", kind="ethernet")
    said = _pin_call(cable)
    check(
        "a cable asked to lock: a plain reconnect of its own, never with the WiFi's saved profile",
        cable.profile is None
        and not any("uuid-home" in c for c in _pin_calls)
        and any(c[-3:] == ("dev", "connect", "eth0") for c in _pin_calls),
        (said, cable.profile, _pin_calls),
    )
    check("  nor is it offered: a link that is not WiFi", "pin" not in U.repairs_for("networkmanager", "lo"))
    gone = [U.repairs_for("networkmanager", "gone0", seen) for seen in (None, {"driver": "r8152"})]
    check("  nor is it for one that has gone", not any("pin" in can for can in gone), gone)
    _pin_reset(
        saved=[{"uuid": "uuid-other", "iface": "wlan1", "ssid": "SKYTB1H1"}], scan=_scan_rows(("04:95:E6:72:B6:D1", 89))
    )
    said = _pin_call(_pin_actor())
    check(
        "the only saved profile belongs to another radio: not used",
        not any("up" in c and "uuid-other" in c for c in _pin_calls) and "plain reconnect" in said,
        (said, _pin_calls),
    )
    _pin_reset(scan=_scan_rows(("04:95:E6:72:B6:D1", 89)))
    U.run = lambda *cmd, **k: (4, "Error: Connection activation failed.") if "ap" in cmd else _pin_run(*cmd, **k)
    said = _pin_call(_pin_actor({"uuid": "uuid-home", "ssid": "SKYTB1H1"}))
    U.run = _pin_run
    check(
        "a lock that NetworkManager refuses is not reported as locked",
        said.startswith("could not lock to 04:95:E6:72:B6:D1: Error") and "locked to" not in said,
        said,
    )

    w = U.Watch(U.effective(C("standard", 3)))
    acts = []
    for t in range(0, 240, 60):
        acts += [(t, x) for x in w.tick(t, obs)]
    before = list(acts)
    not_done = getattr(w, "not_done", None)
    if not_done:
        not_done(180, "reconnect")
        retry_at = w.outage["next_reconnect"]
        after = []
        for t in (190, retry_at - 1, retry_at):
            after += [(t, x) for x in w.tick(t, obs)]
    else:
        retry_at, after = None, []
    check(
        "a reconnect that does nothing is not counted as tried: it waits for its next scheduled repeat",
        [x for _, x in before] == ["reconnect"] and [t for t, _ in after] == [retry_at],
        (before, retry_at, after),
    )
finally:
    U.run, U.netinv.run = _pin_real_run, _pin_real_netrun
    U.shutil.which = _real_shutil_which

# A radio reset by the ladder filed as crash watch files a failure, with the kernel's last lines.
from irate_box.root import crashwatch as CW

filed = []
_fr, _run = CW.file_radio, U.run
CW.file_radio = lambda now, iface, text, kernel, radio=None: filed.append((iface, text, kernel, radio))
U.run = lambda *c, **k: (0, "[  10.0] aic8800: cmd timed-out\n[  11.0] usb 1-1.1: reset")
U._file_reset("wlan0", "1-1.1")
check(
    "a radio reset by the ladder: filed with the kernel's lines and the radio's port",
    filed
    == [
        (
            "wlan0",
            "radio reset by the uplink watchdog",
            ["[  10.0] aic8800: cmd timed-out", "[  11.0] usb 1-1.1: reset"],
            "1-1.1",
        )
    ],
    filed,
)
CW.file_radio, U.run = _fr, _run

v, w = (
    U.validate({"pace": "prompt", "reach": "radio"}),
    U.validate({"pace": "steady", "per_iface": {"wlan0": {"pace": "prompt"}}}),
)
check(
    "a pace saved by its old name (prompt) loads as brisk, a connection's own too",
    v["pace"] == "brisk" and w["per_iface"].get("wlan0", {}).get("pace") == "brisk",
    (v["pace"], w["per_iface"]),
)
move = U.validate({"hotspot_move": 600})
check(
    "the hotspot move interval: 300 s by default, the owner's number when set",
    U.validate({})["hotspot_move"] == 300 and move["hotspot_move"] == 600,
)
try:
    U.validate({"hotspot_move": 10})
    bad_move = None
except U.Refused as exc:
    bad_move = exc
check(
    "  out of range: refused",
    bad_move is not None and bad_move.message["id"] == "uplink.hotspot-move.range",
    bad_move,
)


# A hotspot that follows its link's channel, after a roam (the dispatcher moves it only when the link comes up).
class Box:
    """The hotspot's record, the channels iw reports, a join under way, and the moves asked of ap-follow."""

    def __init__(self, follows=True, uplink="wlan0"):
        self.rec = {
            "up": True,
            "plan": {"kind": "shared", "iface": "wlan0", "uplink": uplink, "follows_uplink": follows, "channel": 11},
        }
        self.chan = {"wlan0": 11, "ap0": 11}
        self.join = False
        self.moves = []

    def move(self, iface):
        self.moves.append(iface)
        self.chan["ap0"] = self.chan[iface]
        return 0, ""


def follower(box):
    return U.HotspotFollow(lambda: box.rec, lambda: dict(box.chan), lambda: box.join, box.move)


box = Box()
f = follower(box)
check("following: on the link's channel, nothing to do", f.check("wlan0", 1000) == "" and not box.moves)
box.chan["wlan0"] = 6  # roamed to an access point on channel 6
check(
    "  a roam just now: not moved yet (the link settles first)",
    f.check("wlan0", 1005, roamed_at=1000) == "" and not box.moves,
)
box.join = True
check("  a join under way: still waits", f.check("wlan0", 1030, roamed_at=1000) == "" and not box.moves)
box.join = False
said = f.check("wlan0", 1060, roamed_at=1000)
check(
    "  settled, no join: moved once to the link's channel, and said so",
    box.moves == ["wlan0"]
    and box.chan["ap0"] == 6
    and said == "The hotspot moved to channel 6 with the link (it was on 11).",
    (box.moves, said),
)
box.chan["wlan0"] = 1
box.rec["moved_at"] = 1060  # the move ap.follow just made
check(
    "  inside ap.follow's move interval: quiet, not logged as a failure",
    f.check("wlan0", 1100, roamed_at=1080) == "" and box.moves == ["wlan0"],
    box.moves,
)
box.chan["wlan0"] = 11  # roams back
box.rec["moved_at"] = 0
check(
    "  a roam back: moved again at once; the move interval is ap.follow's own",
    f.check("wlan0", 1200, roamed_at=1150).startswith("The hotspot moved to channel 11")
    and box.moves == ["wlan0", "wlan0"],
    box.moves,
)
check("  then nothing more: on its channel", f.check("wlan0", 1400) == "" and box.moves == ["wlan0", "wlan0"])
box = Box(follows=False)
box.chan["wlan0"] = 6
f = follower(box)
check(
    "a hotspot whose plan doesn't follow the link: never moved",
    f.check("wlan0", 5000, roamed_at=1000) == "" and not box.moves,
)
box = Box(uplink="wlan1")
box.chan["wlan0"] = 6
f = follower(box)
check("  nor for a link it doesn't follow", f.check("wlan0", 5000, roamed_at=1000) == "" and not box.moves)
box = Box()
box.chan["wlan0"] = 6
box.move = lambda iface: (1, "The hotspot did not start: no channel")
f = follower(box)
check(
    "a move that fails: said, with the reason",
    f.check("wlan0", 5000, roamed_at=1000)
    == "The hotspot did not move to channel 6 with the link: The hotspot did not start: no channel.",
)


# Associated but answering nothing, the hotspot left on the old channel (lyra-drv, 2026-11-14 19:48: wlan0 roamed
# to channel 11, ap0 stayed on 6, ten minutes with no frame either way; back within 15 s of the move).
def stalled_link(box):
    link = U.Link("wlan0", U.validate({}))
    link.up, link.answers, link.obs, link.roamed_at = True, False, {"hold_until": 0}, 1000
    done = []
    link.actor = type("A", (), {"do": lambda self, step: done.append(step) or "", "remember": lambda self: None})()
    return link, done


_real_follow = U._follow
box = Box()
box.chan["wlan0"] = 6
U._follow = follower(box)
link, done = stalled_link(box)
link.act(1060, ["reconnect"], dict)
check(
    "a link that answers nothing, the hotspot on another channel: the hotspot moved, the reconnect left for the next check",
    box.moves == ["wlan0"]
    and done == []
    and any(e["kind"] == "held" and "just moved" in e["text"] for e in link.w.events)
    and any(e["text"].startswith("The hotspot moved to channel 6") for e in link.w.events),
    (box.moves, done, [e["text"] for e in link.w.events]),
)
link.act(1120, ["reconnect"], dict)
check(
    "  still answering nothing on one channel: the reconnect taken",
    done == ["reconnect"] and box.moves == ["wlan0"],
    (box.moves, done),
)
box = Box()
box.chan["wlan0"] = 6
U._follow = follower(box)
link, done = stalled_link(box)
link.act(1010, ["reconnect"], dict)
check(
    "  the roam only 10 s ago: not moved yet, the reconnect taken as decided",
    not box.moves and done == ["reconnect"],
    (box.moves, done),
)
box = Box()
box.chan["wlan0"] = 6
U._follow = follower(box)
link, done = stalled_link(box)
link.obs["hold_until"] = 5000
link.act(1060, [], dict)
check("  while the owner holds repairs: not moved", not box.moves, box.moves)
U._follow = _real_follow

# 11. A WiFi radio with no device: no network tool is asked, and the outage's cause is the radio.
calls = []
_real_net, _real_backend, _real_gw, _real_ans, _real_up = (
    U.SYS_NET,
    U.backend_of,
    U.gateway_of,
    U.gateway_answers,
    U.link_up,
)
_real_run, _real_guests, _real_shared, _real_busy, _real_uptime = (
    U.netinv.run,
    U.guests,
    U.shared_radio,
    U.busy,
    U.uptime,
)
_real_facts = U.netinv.device_facts
_net = Path(tempfile.mkdtemp())
U.SYS_NET = _net
U.backend_of = lambda i: calls.append(("backend", i)) or "networkmanager"
U.gateway_of = lambda i: calls.append(("gateway", i)) or "192.168.1.1"
U.gateway_answers = lambda i, gw: calls.append(("answers", i)) or True
U.link_up = lambda i: calls.append(("up", i)) or True
U.netinv.run = lambda *a, **k: calls.append(("netinv", a)) or (0, "")
U.netinv.device_facts = lambda i: calls.append(("facts", i)) or {"driver": "aic8800_fdrv", "usb": {"port": "1-1.1"}}
U.guests = lambda: calls.append(("guests",)) or 0
U.shared_radio = lambda i: calls.append(("shared", i)) or False
U.busy = lambda: calls.append(("busy",)) or None
U.uptime = lambda: 1000.0


class Watcher:
    def take(self, *a, **k):
        calls.append(("watcher", a))
        return []


try:
    chosen = U.validate({})
    link = U.Link("wlan0", chosen, dry=True)
    link.radio_seen = {"driver": "aic8800_fdrv", "usb": {"port": "1-1.1"}}
    obs = link.look(1000, chosen, Watcher())
    check(
        "a WiFi link whose interface has gone: no backend, network or iw call (only the systemd build check)",
        calls == [("busy",)] and obs["link"] is False and obs["cause"] == "radio",
        (calls, obs),
    )
    check(
        "  the wedge evidence names the driver that did not bring it back",
        "did not bring it back" in (obs.get("wedged") or ""),
        obs.get("wedged"),
    )
    check(
        "  a radio reset and the reboot step are possible: the reboot no longer has to hang in shutdown",
        "radio" in obs["can"] and "reboot" in obs["can"],
        obs["can"],
    )
    # The driver resetting its own device takes the interface away while it works (lyra-tft, 2026-11-09 12:09 and
    # 23:04: the watchdog reset the radio on top of it in the same second).
    _real_own = U.own_reset
    from irate_box.root import radio as _R2149

    _real_driver_reset = _R2149.driver_reset
    U.own_reset = lambda driver=None: 2.0
    _R2149.driver_reset = lambda driver=None, **k: ("m", 2.0)
    calls.clear()
    gone = U.Link("wlan0", chosen, dry=True)
    gone.radio_seen = {"driver": "aic8800_fdrv", "usb": {"port": "1-1.1"}}
    obs = gone.look(1000, chosen, Watcher())
    _R2149.driver_reset = _real_driver_reset
    check(
        "  gone during the driver's own reset: no wedge, no cause yet, the reset's age passed on; still no tool asked",
        obs["driver_reset"] == 2.0 and obs["wedged"] is None and obs["cause"] is None and calls == [("busy",)],
        (obs, calls),
    )
    # Decided on a look before the driver's reset began, taken after: read again as the step is taken.
    done = []
    gone.actor = type("A", (), {"do": lambda self, step: done.append(step) or "", "remember": lambda self: None})()
    gone.w = U.Watch(U.effective(chosen))
    gone.up = False
    for step in ("restart", "radio", "reboot"):
        gone.act(1000, [step], dict)
    check(
        "  a restart, radio reset or reboot decided just before the driver's own reset: held as it is taken (said so)",
        done == [] and sum("left to it" in e["text"] and e["kind"] == "held" for e in gone.w.events) == 3,
        (done, [e["text"] for e in gone.w.events]),
    )
    w2 = U.Watch(U.effective(U.validate({"pace": "brisk", "reach": "reboot"})), reboots=[500])
    w2.outage = {"done": ["reconnect", "radio", "reboot"], "held": [], "radio_at": 1000, "radio_at_was": None}
    w2.reboots.append(1000)
    for _ in range(3):
        w2.hold_taken(1000, "radio", "left to it")
    w2.hold_taken(1000, "reboot", "left to it")
    check(
        "  held as taken: not counted as done, the radio reset's time put back, a reboot not counted against the day's",
        w2.outage["done"] == ["reconnect"] and "radio_at" not in w2.outage and w2.reboots == [500],
        (w2.outage, w2.reboots),
    )
    check(
        "  and said once in the outage however often it comes due",
        [e["step"] for e in w2.events if e["kind"] == "held"] == ["radio", "reboot"],
        [(e["step"], e["text"]) for e in w2.events],
    )
    # End to end: a reboot decided by the ladder, held as it is taken, comes due again and is not counted.
    w3 = U.Watch(U.effective(U.validate({"pace": "brisk", "reach": "reboot"})))
    gone.w = w3
    dead = {"link": False, "drops": [], "can": {"reconnect", "restart", "radio", "reboot"}, "guests": 0, "uptime": 1e9}
    U.own_reset = lambda driver=None: 5.0
    taken = []
    for t in range(0, 2400, 30):
        acts = w3.tick(10000 + t, dict(dead))
        if "reboot" in acts:
            taken.append(t)
            gone.act(10000 + t, ["reboot"], dict)
    check(
        "  a reboot held as taken: tried again at the next look, never counted against the day's",
        len(taken) > 1 and w3.reboots == [] and "reboot" not in done,
        (taken, w3.reboots),
    )
    U.own_reset = lambda driver=None: None
    asked = []
    U.own_reset = lambda driver=None: asked.append(driver) or 2.0
    cable = U.Link("eth0", chosen, dry=True)
    cable.kind, cable.up = "ethernet", False
    cable.actor = type("A", (), {"do": lambda self, step: done.append(step) or "", "remember": lambda self: None})()
    cable.w = U.Watch(U.effective(chosen))
    cable.act(1000, ["restart"], dict)
    check(
        "  a cable's restart: not held by a radio's reset (no radio of its own to wait for)",
        done == ["restart"] and asked == [],
        (done, asked),
    )
    done.clear()
    gone.act(1000, ["radio"], dict)
    check("  a WiFi link asks about its own driver's reset", asked == ["aic8800_fdrv"], asked)
    U.own_reset = lambda driver=None: None
    gone.act(1000, ["radio"], dict)
    check("  with no reset of its own: taken", done == ["radio"], done)
    U.own_reset = _real_own
    w = U.Watch(U.effective(U.validate({"pace": "brisk", "reach": "reboot", "on_wedge": "reboot"})))
    acts = []
    for t in range(0, 300, 10):
        own = t if t < 90 else None  # the driver's reset at 0; DRIVER_GRACE is 90 s
        obs = {
            "link": False,
            "drops": [],
            "can": {"radio"},
            "guests": 0,
            "uptime": 1e9,
            "wedged": None if own is not None else "wlan0 has gone: its radio's driver did not bring it back",
            "driver_reset": own,
            "cause": None if own is not None else "radio",
        }
        acts += [(t, x) for x in w.tick(t, obs)]
    check(
        "  lyra-tft's settings (brisk, reboot, on_wedge reboot): no radio reset during the driver's 90 s",
        not any(x == "radio" and t < 90 for t, x in acts)
        and not any("looks wedged" in e["text"] for e in w.events if e["at"] < 90),
        (acts, [(e["at"], e["text"]) for e in w.events]),
    )
    check(
        "  still gone after it: the radio reset, as before",
        any(x == "radio" and t >= 90 for t, x in acts),
        acts,
    )
    # lyra-bench, 2026-11-11: joining had failed for an hour, so the repeat gap had grown to an hour. The driver's
    # own reset brought the radio back in seconds, but the next reconnect waited out that gap (the link came
    # back 19 min later, at once on that reconnect). Now a reconnect comes when the driver's time is up.
    w = U.Watch(U.effective(U.validate({"pace": "gentle", "reach": "reboot"})))
    acts = []
    for t in range(0, 8000, 10):
        own = t - 5000 if 5000 <= t < 5090 else None
        obs = {
            "link": False,
            "drops": [],
            "can": {"reconnect", "restart", "radio", "reboot"},
            "guests": 0,
            "uptime": 1e9,
            "wedged": None,
            "driver_reset": own,
            "cause": "join",
        }
        acts += [(t, x) for x in w.tick(t, obs)]
    before = [t for t, x in acts if x == "reconnect" and t < 5000]
    after = [t for t, x in acts if x == "reconnect" and t >= 5000]
    check(
        "  joining failing for over an hour, the gap grown to an hour: no step during the driver's 90 s",
        before == [300, 1200, 3600] and not any(5000 <= t < 5090 for t, _ in acts),
        acts,
    )
    check(
        "  the driver's own reset over and the link still down: a reconnect at once (not at 7220), then the gap afresh (900 s)",
        after[:2] == [5090, 5990],
        (after, [(e["at"], e["text"]) for e in w.events if e["at"] >= 5000]),
    )
    check(
        "  said in plain words",
        any(e["at"] == 5090 and "driver reset it itself, and the link is still down" in e["text"] for e in w.events),
        [(e["at"], e["text"]) for e in w.events if e["at"] >= 5000],
    )
    (_net / "wlan0").mkdir()
    calls.clear()
    obs = link.look(1060, chosen, Watcher())
    check(
        "  the interface back: the normal look runs again",
        ("backend", "wlan0") in calls and obs["link"] is True and obs.get("cause") is None,
        (calls, obs),
    )
    # A short drop is a roam for the hold only when the link came back on another access point.
    (_net / "wlan0" / "phy80211").mkdir()
    seen = {"bssid": "aa:00:00:00:00:01"}
    U.netinv.run = lambda *a, **k: (
        (0, f"Connected to {seen['bssid']} (on wlan0)\n\tSSID: home\n\tfreq: 2412\n")
        if a[:2] == ("iw", "dev") and a[-1] == "link"
        else (0, "")
    )

    class Blips:
        def __init__(self):
            self.next = []

        def take(self, *a, **k):
            out, self.next = self.next, []
            return out

    bw = Blips()
    roamer = U.Link("wlan0", chosen, dry=True)
    roamer.look(2000, chosen, bw)
    bw.next, seen["bssid"] = [(2050.0, 2054.0)], "aa:00:00:00:00:02"
    moved = roamer.look(2060, chosen, bw)
    bw.next = [(2110.0, 2114.0)]
    stayed = roamer.look(2120, chosen, bw)
    check(
        "  a short drop back on another access point: a roam; back on the same one: a drop, not a roam",
        moved["roams"] == [2050.0]
        and moved["drops"] == [2050.0]
        and stayed["roams"] == []
        and stayed["drops"] == [2110.0],
        (moved.get("roams"), moved.get("drops"), stayed.get("roams"), stayed.get("drops")),
    )
    # A drop made by the watchdog's own step is not a miss: lyra-bench, 2026-12-26, where each locked reconnect
    # dropped the link for 2 to 5 s on the same access point, and so let through a restart and then a radio reset.
    U._own_steps.clear()
    U._own_steps["wlan0"] = [(2170.0, 2177.0)]
    bw.next = [(2174.0, 2176.8)]
    ours = roamer.look(2180, chosen, bw)
    bw.next = [(2230.0, 2232.0)]
    later = roamer.look(2240, chosen, bw)
    bw.next, U._own_steps["wlan0"] = [(2290.0, 2292.0)], [(2170.0, 2177.0)]
    U._own_steps["*"] = [(2230.0, 2231.0), (2288.0, 2289.0), (2330.0, 2331.0)]
    restarted = roamer.look(2300, chosen, bw)
    U._own_steps["*"], U._own_steps["eth0"] = [], [(2349.0, 2351.0)]
    bw.next = [(2350.0, 2352.0)]
    other = roamer.look(2360, chosen, bw)
    U._own_steps.clear()
    check(
        "  a drop during the watchdog's own step, or a restart for any link: not a miss; one after it, or during a step on another link: a miss",
        (ours["drops"], later["drops"], restarted["drops"], other["drops"]) == ([], [2230.0], [], [2350.0]),
        (ours["drops"], later["drops"], restarted["drops"], other["drops"]),
    )

    class Steps:
        def do(self, step):
            return ""

        def pin(self, **_):
            return "locked to aa:00:00:00:00:02"

        def remember(self):
            pass

    roamer.actor, roamer.up, roamer.answers = Steps(), True, None
    roamer.act(2400, ["pin"], dict)
    one_link = set(U._own_steps)
    roamer.act(2400, ["restart"], dict)
    check(
        "  each step taken is noted: a reconnect for its link, a restart of the network service for every link",
        one_link == {"wlan0"} and set(U._own_steps) == {"wlan0", "*"},
        (one_link, U._own_steps),
    )
    roamer.act(2400, ["restart"], dict)
    check("  two in one round: the second does not hide the first", len(U._own_steps["*"]) == 2, U._own_steps)
    U._own_steps.clear()
    # What holds back a reboot meant for another link: lyra-tft, 2026-12-26, rebooted for its spare radio when the
    # working link dropped for one second.
    U.link_up = lambda i: True
    roamer.look(3000, chosen, bw)
    U.link_up = lambda i: False
    roamer.look(3060, chosen, bw)
    check(
        "  a link that worked a minute ago still holds back a reboot for another link; after five minutes down it does not",
        not roamer.healthy() and roamer.worked_lately(3060) and not roamer.worked_lately(3301),
        (roamer.healthy(), roamer.well_at),
    )
    check("  a link never seen working holds back nothing", not U.Link("wlan0", chosen, dry=True).worked_lately(10))
finally:
    (
        U.SYS_NET,
        U.backend_of,
        U.gateway_of,
        U.gateway_answers,
        U.link_up,
        U.netinv.run,
        U.netinv.device_facts,
        U.guests,
        U.shared_radio,
        U.busy,
        U.uptime,
    ) = (
        _real_net,
        _real_backend,
        _real_gw,
        _real_ans,
        _real_up,
        _real_run,
        _real_facts,
        _real_guests,
        _real_shared,
        _real_busy,
        _real_uptime,
    )


# 7e. The radio reset more than once in an outage, and for a network's fault that may be the driver's.
def long_down(cause, hours=6, up_at=(), labels=None, each=60, **kw):
    """Down for one cause, all repairs possible; the link up and answering at the checks in up_at."""
    w = U.Watch(U.effective(U.validate({"pace": "steady", "sensitivity": 3, **kw})), labels=labels)
    acts = []
    for t in range(0, hours * 3600, each):
        ok = t in up_at
        obs = {"link": ok or cause == "gateway", "gateway": True if ok else False if cause == "gateway" else None}
        obs |= {"drops": [], "guests": 0, "busy": None, "uptime": 1e9, "can": ALL}
        acts += [(t, x) for x in w.tick(t, obs | {"cause": None if ok else cause})]
    return acts, w


def radios(acts):
    return [t for t, x in acts if x == "radio"]


a, w = long_down("radio", reach="radio", on_wedge="radio")
gaps = [y - x for x, y in zip(radios(a), radios(a)[1:], strict=False)]
check(
    "a failed radio that stays failed, the reach a radio reset: again after 10 min, 30 min, then every hour",
    gaps[:5] == [600, 1800, 3600, 3600, 3600] and "stalled" not in [e["kind"] for e in w.events],
    (radios(a), gaps),
)
a, w = long_down("radio", hours=5, reach="radio")
check(
    "  on the ladder (the default): the first in its turn (20 min), then the same",
    1200 <= radios(a)[0] <= 1320 and [t - radios(a)[0] for t in radios(a)[1:3]] == [600, 2400],
    a,
)
w.tick(5 * 3600, {"link": False, "gateway": None, "can": ALL, "cause": "radio", "guests": 1})
check("  the next one is on the page", w.next_step(5 * 3600)["step"] == "radio", w.next_step(5 * 3600))
for cause in ("join", "gateway"):
    a, w = long_down(cause, on_wedge="reboot")
    check(
        f"the network's fault ({cause}), on_wedge reboot: a radio reset after 10 min, at most one an hour, never a reboot",
        radios(a)
        and radios(a)[0] >= 600
        and all(y - x == 3600 for x, y in zip(radios(a), radios(a)[1:], strict=False))
        and "reboot" not in [x for _, x in a]
        and a[0][1] == "reconnect",
        a,
    )
    check("  said: a failing driver can look like that", any("failing driver" in e["text"] for e in w.events))
    for other in ("ladder", "radio"):
        a, w = long_down(cause, on_wedge=other)
        check(f"  on_wedge {other}: reconnects only, as before", a and not radios(a), a)
    a, w = long_down(cause, on_wedge="reboot", reach="restart")
    check("  the reach below a radio reset: none", a and not radios(a), a)
    a, w = long_down(cause, on_wedge="reboot", give_up="hour", hours=8)
    check("  given up after an hour: no more", len(radios(a)) == 1, a)
a, w = long_down("absent", on_wedge="reboot")
check("the network out of range: never a radio reset, on_wedge reboot or not", a and not radios(a), a)
a, w = long_down("gateway", on_wedge="reboot", labels={"radio": "reset the adapter"})
check("a cable whose gateway is silent: its adapter is not reset for it", a and not radios(a), a)
a, w = long_down("join", hours=1, up_at=range(420, 3600, 480), on_wedge="reboot")
check("joining fails, but never for 10 min on end: no radio reset", not radios(a), a)
w = U.Watch(U.effective(U.validate({"pace": "steady", "on_wedge": "reboot"})))
down = {"link": False, "gateway": None, "drops": [], "can": ALL, "uptime": 1e9, "cause": "join"}
a = [(t, x) for t in range(0, 1800, 60) for x in w.tick(t, down | {"guests": 1})]
check(
    "guests on the hotspot: the reset waits, said once",
    not radios(a) and sum(e["kind"] == "held" for e in w.events) == 1,
    [e["text"] for e in w.events],
)
a = [(t, x) for t in range(1800, 1860, 60) for x in w.tick(t, down | {"guests": 0})]
check("  and comes once they have gone", radios(a) == [1800], a)
w.hold_taken(1800, "radio", "the driver is resetting it itself")
a = [(t, x) for t in range(1860, 1920, 60) for x in w.tick(t, down)]
check("  held as it was about to be taken: due again, not an hour later", radios(a) == [1860], a)
a = [(t, x) for t in range(1920, 2700, 60) for x in w.tick(t, down | {"cause": "radio"})]
check(
    "  then the radio is seen to have failed: reset 10 min on, and a reboot 3 min after that",
    a == [(2460, "radio"), (2640, "reboot")],
    a,
)


# A scan that misses the network now and then does not put the reset off; a network that has gone does.
def joins_but(absent):
    w = U.Watch(U.effective(U.validate({"pace": "steady", "on_wedge": "reboot"})))
    return [(t, x) for t in range(0, 7200, 60) for x in w.tick(t, down | {"cause": "absent" if absent(t) else "join"})]


a = joins_but(lambda t: t % 540 == 480)
check(
    "joining fails, one look in nine finds no network: reset all the same, not at such a look",
    len(radios(a)) == 2 and 600 < radios(a)[0] <= 780 and radios(a)[1] - radios(a)[0] == 3600,
    a,
)
a = joins_but(lambda t: 240 <= t < 720)
check("  the network gone for 8 min: the 10 min start again when it is back", radios(a)[:1] == [1320], a)

# A failed radio reset by hand before the box's own turn (a pause holds it back): what follows is as after its own reset.
for wedge, follows in (("reboot", [(780, "reboot")]), ("radio", [(1200, "radio")])):
    w = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "on_wedge": wedge})))
    w.pause_until = 660
    gone = down | {"cause": "radio"}
    a = [(t, x) for t in range(0, 600, 60) for x in w.tick(t, gone)]
    a += [(600, x) for x in w.by_hand(600, gone, "radio")[0]]
    a += [(t, x) for t in range(660, 1260, 60) for x in w.tick(t, gone)]
    check(
        f"a failed radio reset by hand, on_wedge {wedge}: no restart of the network after it",
        a[:2] == [(600, "radio"), *follows],
        a,
    )

# The radio comes back from its reset, but the network does not: the steps passed over for the radio come after all.
for wedge in ("radio", "reboot"):
    for then in ("join", "gateway"):
        w = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "on_wedge": wedge})))
        a = [(t, x) for t in range(0, 300, 60) for x in w.tick(t, down | {"cause": "radio"})]
        a += [
            (t, x)
            for t in range(300, 1500, 60)
            for x in w.tick(
                t, down | {"cause": then, "link": then == "gateway", "gateway": False if then == "gateway" else None}
            )
        ]
        check(
            f"a failed radio reset and back, then the network at fault ({then}), on_wedge {wedge}: reconnects",
            radios(a)[:1] == [120]
            and [x for t, x in a if t >= 300][:1] == ["reconnect"]
            and "stalled" not in [e["kind"] for e in w.events],
            a,
        )

# The page's next step is the one taken, two of them being due together.
w = U.Watch(U.effective(U.validate({"pace": "steady", "on_wedge": "reboot"})))
wrong = []
for t in range(0, 3600, 60):
    said = w.next_step(t)
    took = w.tick(t, down | {"cause": "join"})
    if took and said and {"pin": "reconnect"}.get(took[0], took[0]) != said["step"]:
        wrong.append((t, said["step"], took))
check("joining fails, on_wedge reboot: the page's next step is the one taken", not wrong, wrong)

# The radio fails, comes back without the network, and fails again: no restart of the network, and the reboot counts from
# the reset after the second failure.
w = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "on_wedge": "reboot"})))
a = []
for t in range(0, 1500, 60):
    a += [(t, x) for x in w.tick(t, down | {"cause": "join" if 240 <= t < 360 else "radio"})]
check(
    "a radio that fails, comes back and fails again: reset, reconnect, reset, reboot, and no restart",
    a == [(120, "radio"), (240, "reconnect"), (720, "radio"), (900, "reboot")],
    a,
)

# A reset by hand held at the last moment, after the box's own reset: that one still counts.
w = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "on_wedge": "reboot"})))
a = [(t, x) for t in range(0, 240, 60) for x in w.tick(t, down | {"cause": "radio"})]
w.by_hand(200, down | {"cause": "radio"}, "radio")
w.hold_taken(200, "radio", "the driver is resetting it itself")
a += [(t, x) for t in range(240, 600, 60) for x in w.tick(t, down | {"cause": "radio"})]
check("a reset by hand that was held: the box's own reset still counts", a == [(120, "radio"), (300, "reboot")], a)

# Several of the ladder's steps due at one check: the page names the one taken.
w = U.Watch(
    U.effective(U.validate({"pace": "steady", "overrides": {"steps": {"reconnect": 10, "restart": 60, "radio": 60}}}))
)
wrong = []
for t in range(0, 600, 30):
    said = w.next_step(t)
    took = w.tick(t, down | {"cause": None})
    if took and said and {"pin": "reconnect"}.get(took[0], took[0]) != said["step"]:
        wrong.append((t, said["step"], took))
check("two steps due together: the page's next step is the one taken", not wrong, wrong)

# A cable pulled out and put back starts afresh: its adapter's earlier resets do not put off the next.
w = U.Watch(
    U.effective(U.validate({"pace": "steady", "reach": "radio", "on_wedge": "radio"})),
    labels={"radio": "reset the adapter"},
)
a = []
for start, cause in (
    (0, "cable"),
    (300, "plugged"),
    (900, "cable"),
    (1200, "plugged"),
    (1800, "cable"),
    (2100, "plugged"),
):
    a += [(t, x) for t in range(start, start + 600, 60) for x in w.tick(t, down | {"cause": cause})]
was = w.outage.get("radio_n", 0)
w.tick(2700, down | {"cause": "cable"})
w.tick(2760, down | {"cause": "plugged"})
check(
    "a cable plugged back in: its adapter's earlier resets are not counted",
    was == 1 and "radio_n" not in w.outage and "radio_at" not in w.outage,
    (was, w.outage),
)


# A hold that ends with several steps due: the reconnect still comes first.
w = U.Watch(U.effective(U.validate({"pace": "steady"})))
gone = {"link": False, "gateway": None, "drops": [], "can": ALL, "guests": 0, "uptime": 1e9, "cause": None}
a = [(t, x) for t in range(0, 900, 60) for x in w.tick(t, gone | {"hold_until": 720})]
check("a hold ends with a restart due too: the reconnect comes first", a[:1] == [(720, "reconnect")], a)
w = U.Watch(U.effective(U.validate({"pace": "steady"})))
for t in range(0, 720, 60):
    w.tick(t, gone | {"hold_until": 720})
check("  and the page says so meanwhile", w.next_step(660)["step"] == "reconnect", w.next_step(660))

# A short drop told while the present one is still too young to tell: the steps count from the present one.
w = U.Watch(U.effective(U.validate({"pace": "steady", "sensitivity": 2})))
w.tick(1000, gone | {"drops": [930], "backs": [930]})
check("an earlier drop that came back does not start the clock", w.down_since == 1000, w.down_since)
w.tick(1015, gone | {"drops": [990], "backs": []})
check("  the drop still open does, told a check late", w.down_since == 990, w.down_since)

# Tonight's ladder (lyra-tft, 2026-11-30): down 03:10:05, the radio wedged at 03:11:20, the radio step at
# 03:12:59 once the driver's own 90 s was over, and then the box stayed gone. With the reboot step possible for
# a radio that has gone, it comes RADIO_WAIT after the radio reset instead of a stall and a skip hours later.
import tempfile

chosen = U.validate({"pace": "steady", "reach": "reboot", "on_wedge": "reboot", "steps_off": {"wlan0": ["restart"]}})
w = U.Watch(U.effective(chosen, "wlan0"))
acts = []
for t in (0, 60, 75, 120, 174, 180, 240, 300, 354, 360, 600, 1200, 1800, 3600, 3660):
    own = t - 75 if 75 <= t < 165 else None  # the driver reset itself at 03:11:25, and its 90 s grace
    obs = {
        "link": False,
        "gateway": None,
        "drops": [],
        "can": {"radio", "reboot"},
        "guests": 0,
        "busy": None,
        "uptime": 1e9,
        "wedged": "wlan0 has gone: its radio's driver did not bring it back",
        "driver_reset": own,
        "cause": None if own is not None else "radio",
    }
    acts += [(t, x) for x in w.tick(t, obs)]
check(
    "tonight's ladder (down 0, wedged 75, radio 174): the reboot comes 3 minutes after the radio reset, not a stall and a skip",
    acts[:2] == [(174, "radio"), (354, "reboot")],
    acts,
)
check("  the reboot not helping either: the radio is reset again", acts[2:] == [(1200, "radio"), (3600, "radio")], acts)
check(
    "  and it no longer stalls or skips the reboot it could not reach",
    not any(e["kind"] in ("stalled", "skip") and e["at"] < 360 for e in w.events),
    [(e["kind"], e["at"], e["text"]) for e in w.events],
)


def gone_watch(**choices):
    chosen = U.validate({"pace": "brisk", "reach": "reboot", "on_wedge": "reboot", **choices})
    return U.Watch(U.effective(chosen, "wlan0"))


def gone_obs(**obs):
    return {
        "link": False,
        "gateway": None,
        "drops": [],
        "can": {"radio", "reboot"},
        "guests": 0,
        "busy": None,
        "uptime": 1e9,
        "wedged": "wlan0 has gone: its radio's driver did not bring it back",
        "cause": "radio",
        **obs,
    }


w = gone_watch()
acts = []
for t in range(0, 900, 30):
    acts += [(t, x) for x in w.tick(t, gone_obs(guests=1))]
check(
    "guests on the hotspot: a gone radio's reset is held, and no reboot follows it",
    not ({"radio", "reboot"} & {x for _, x in acts})
    and any(e["kind"] == "held" and e["step"] == "radio" and "guest" in e["text"] for e in w.events),
    (acts, [(e["step"], e["text"]) for e in w.events if e["kind"] == "held"]),
)
w = gone_watch()
acts = []
for t in range(0, 900, 30):
    acts += [(t, x) for x in w.tick(t, gone_obs(busy="a build"))]
check(
    "a build running: the gone radio is reset, and the reboot is held",
    (60, "radio") in acts and "reboot" not in {x for _, x in acts} and any("a build" in e["text"] for e in w.events),
    acts,
)
w = U.Watch(
    U.effective(U.validate({"pace": "brisk", "reach": "reboot", "on_wedge": "reboot"})), reboots=[500, 600, 700]
)
acts = []
for t in range(0, 900, 30):
    acts += [(1000 + t, x) for x in w.tick(1000 + t, gone_obs())]
check(
    "the daily cap of 3: the gone radio's reboot is held",
    "reboot" not in {x for _, x in acts} and any("3 times today" in e["text"] for e in w.events),
    acts,
)

# The radio step on a radio that has left the bus: the board's known power line off and on first, then the
# usual reset only if it does not come back; a board with no known line goes straight to the reset.
from irate_box.root import radio as R

_saved_power_cycle = getattr(R, "power_cycle", None)
_saved = (U.SYS_NET, U._file_reset, U.netinv.device_facts, R.reset)
try:
    U.SYS_NET = Path(tempfile.mkdtemp(prefix="uplink-absent-"))
    U._file_reset = lambda *a, **k: None
    U.netinv.device_facts = lambda i: {"driver": "aic8800_fdrv", "usb": {"port": "1-1.1"}}
    radio_actor = U.Actor("wlan0", "none")
    radio_actor.facts = {"driver": "aic8800_fdrv", "usb": {"port": "1-1.1"}}
    calls = []
    R.power_cycle = lambda iface, port=None, **k: (
        calls.append(("power", iface, port))
        or (True, "The chip's power switched off and on again (rfkill0); wlan0 is back.")
    )
    R.reset = lambda *args, **k: calls.append(("reset",) + args) or "reset"
    said = radio_actor.do("radio")
    check(
        "an absent WiFi radio with a power line: the chip is powered off and on first, and the reset is not run when it comes back",
        calls == [("power", "wlan0", "1-1.1")] and "power switched off and on again" in said,
        (calls, said),
    )
    calls.clear()
    R.power_cycle = lambda iface, port=None, **k: (
        calls.append(("power", iface, port))
        or (False, "The chip's power switched off and on again (rfkill0); wlan0 did not return.")
    )
    R.reset = lambda *args, **k: calls.append(("reset",) + args) or "wlan0 did not return."
    said = radio_actor.do("radio")
    check(
        "  still gone after the power cycle: the usual radio reset follows it",
        [c[0] for c in calls] == ["power", "reset"] and "did not return" in said,
        (calls, said),
    )
    calls.clear()
    R.power_cycle = lambda *a, **k: calls.append(("power-check",)) or (False, None)
    R.reset = lambda *args, **k: calls.append(("reset",) + args) or "reset"
    said = radio_actor.do("radio")
    check(
        "  a board with no known power line: no switch, straight to the radio reset",
        [c[0] for c in calls] == ["power-check", "reset"],
        (calls, said),
    )
finally:
    U.SYS_NET, U._file_reset, U.netinv.device_facts, R.reset = _saved
    if _saved_power_cycle is not None:
        R.power_cycle = _saved_power_cycle
    else:
        del R.power_cycle

check(
    "validate: the reboot method is the immediate hardware reset by default, soft accepted, nothing else",
    U.validate({}).get("reboot_kind") == "hardware"
    and U.validate({"reboot_kind": "soft"}).get("reboot_kind") == "soft",
    (U.validate({}).get("reboot_kind"), U.validate({"reboot_kind": "soft"}).get("reboot_kind")),
)
try:
    U.validate({"reboot_kind": "nuke"})
    check("  and any other reboot method is refused", False)
except ValueError:
    check("  and any other reboot method is refused", True)
check(
    "the page is offered the two reboot methods",
    U.levels().get("reboot_kind") == ["hardware", "soft"],
    U.levels().get("reboot_kind"),
)
if hasattr(U, "reboot_box"):
    from irate_box.root import crashwatch as CW

    _real_hard = CW.hard_reset
    try:
        seen = []
        CW.hard_reset = lambda: seen.append("hardware") or "resetting now"
        said = U.reboot_box(
            "hardware",
            run=lambda *a, **k: seen.append(("run",) + a),
            popen=lambda *a, **k: seen.append(("popen",) + a),
        )
        check(
            "the reboot step, hardware method: the immediate reset, never systemctl reboot",
            seen == ["hardware"] and "resetting now" in said,
            (seen, said),
        )
        seen.clear()
        CW.hard_reset = lambda: seen.append("hardware") or "x"
        said = U.reboot_box(
            "soft",
            run=lambda *a, **k: seen.append(("run",) + a) or (0, ""),
            popen=lambda *a, **k: seen.append(("popen",) + a),
        )
        check(
            "  soft: sync, then the system's own reboot",
            seen == [("run", "sync"), ("popen", ["systemctl", "reboot"])],
            (seen, said),
        )
    finally:
        CW.hard_reset = _real_hard
else:
    check("the reboot step's hardware and soft methods", False, "no reboot_box")


# 7f. Times and passed-over steps that must not outlive the failed radio they were for, and the page's next step.
def lost(cause, **kw):
    seen = {"link": False, "gateway": None, "drops": [], "guests": 0, "busy": None, "uptime": 1e9, "can": ALL}
    return seen | {"cause": cause} | kw


w = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "on_wedge": "reboot"})))
for t in range(0, 660, 20):
    w.tick(t, lost("radio", busy="a build"))
w.tick(660, lost("join", busy="a build"))
last = w.outage["radio_tried"]
w.by_hand(680, lost("join", busy="a build"), "radio")
w.hold_taken(680, "radio", "the driver reset it itself")
acts = w.tick(700, lost("radio"))
check(
    "a held reset by hand after the radio came back: no reboot counted from an older reset",
    last == 640 and "reboot" not in acts and not w.outage.get("radio_at"),
    (last, acts, w.outage),
)

for reach, want in (("reboot", {"restart"}), ("reconnect", {"reconnect"})):
    w = U.Watch(U.effective(U.validate({"pace": "steady", "reach": reach, "on_wedge": "radio"})))
    for t in range(0, 200, 20):
        w.tick(t, lost("radio"))
    passed = set(w.outage["skipped"])
    w.eff = U.effective(U.validate({"pace": "steady", "reach": reach, "on_wedge": "ladder"}))
    acts = [x for t in range(200, 720, 20) for x in w.tick(t, lost("radio"))]
    check(
        f"a failed radio set back to the normal steps in an outage, reach {reach}: the passed-over steps are taken",
        passed == {"reconnect", "restart"} and want <= set(acts),
        (passed, acts),
    )

w = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "on_wedge": "radio"})))
for t in range(0, 200, 20):
    w.tick(t, lost("radio"))
w.by_hand(200, lost("radio"), "reconnect")
w.eff = U.effective(U.validate({"pace": "steady", "reach": "reconnect", "on_wedge": "ladder"}))
acts = [x for t in range(220, 640, 20) for x in w.tick(t, lost("radio"))]
check("  but not one taken by hand meanwhile", acts == [], acts)


def wedge(choice):
    return U.effective(U.validate({"pace": "steady", "reach": "reboot", "on_wedge": choice}))


for paused, waits in (("in the pause after a save", 330), ("after a step was taken", 0)):
    w = U.Watch(wedge("radio"))
    for t in range(0, 200, 20):
        w.tick(t, lost("radio"))
    w.eff = wedge("ladder")
    for t in range(200, 240, 20):
        w.tick(t, lost("radio", hold_until=waits))
    w.eff = wedge("radio")
    acts = [x for t in range(240, 1600, 20) for x in w.tick(t, lost("radio", hold_until=waits))]
    check(f"  and set to reset at once again, {paused}: only radio resets", set(acts) == {"radio"}, acts)

w = U.Watch(wedge("radio"))
for t in range(0, 100, 20):
    w.tick(t, lost("radio"))
before = {k: list(w.outage[k]) for k in ("done", "skipped", "for_radio")}
w.by_hand(100, lost("radio"), "restart")
w.hold_taken(100, "restart", "the driver reset it itself")
after = {k: list(w.outage[k]) for k in ("done", "skipped", "for_radio")}
w.eff = wedge("ladder")
acts = [x for t in range(120, 720, 20) for x in w.tick(t, lost("radio"))]
same = all(sorted(before[k]) == sorted(after[k]) for k in before)
check("  and a restart by hand that was held is still due", same and "restart" in acts, (before, after, acts))

w = U.Watch(wedge("reboot"))
for t in range(0, 40, 20):
    w.tick(t, lost("radio"))
both = w.tick(40, lost("radio"))
w.by_hand(40, lost("radio"), "radio")
n = w.outage["radio_n"]
w.hold_taken(40, "radio", "the hotspot has just moved")
left = (w.outage.get("radio_n"), w.outage.get("radio_tried"), w.outage.get("radio_at"), "radio" in w.outage["done"])
again = w.tick(60, lost("radio"))
check(
    "a radio reset by the box and by hand in one round: one reset, and none once held",
    both == ["radio"] and n == 1 and left == (0, None, None, False) and again == ["radio"],
    (both, n, left, again),
)

for hand in ("radio", "restart"):
    w = U.Watch(wedge("ladder"))
    acts = []
    for t in range(0, 1200, 20):
        acts = w.tick(t, lost("join"))
        if acts == ["restart"]:
            break
    w.by_hand(t, lost("join"), hand)
    for step in dict.fromkeys([*acts, hand]):
        w.hold_taken(t, step, "the hotspot has just moved")
    later = [x for u in range(t + 20, t + 100, 20) for x in w.tick(u, lost("join"))]
    check(
        f"the box's restart and a {hand} by hand in one round, both held: the restart is still due",
        acts == ["restart"] and "restart" in later,
        (acts, later),
    )

together = {"steps": {"reconnect": 10, "restart": 60, "radio": 60}}
w = U.Watch(U.effective(U.validate({"pace": "steady", "overrides": together})))
full = lost(None, guests=2)
told = []
for t in range(0, 180, 30):
    nxt = w.next_step(t)
    told += [(t, nxt and nxt["step"], x) for x in w.tick(t, full)]
check(
    "the page's next step is not the one a guest holds while a lighter one is due",
    "restart" in [x for _t, _a, x in told] and all(a == b for _t, a, b in told if a),
    told,
)

later = {"steps": {"reconnect": 60, "restart": 1900, "radio": 9000}}
w = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "on_wedge": "reboot", "overrides": later})))
told = []
for t in range(0, 2400, 120):
    nxt = w.next_step(t)
    told += [(t, nxt and nxt["step"], x) for x in w.tick(t, lost("join", hold_until=2000))]
check(
    "a radio reset on suspicion and a restart due together: the page names the restart, as taken",
    ("restart" in [x for _t, _a, x in told]) and all(a == b for _t, a, b in told if a),
    told,
)


# A radio reset by the watchdog teaches the capability record: back within RADIO_WAIT, or not.

from irate_box.root import radiocaps as RC

RT = Path(tempfile.mkdtemp(prefix="uplink-caps-"))
RC.STATE, RC.STORE = RT, RT / "radio-caps.json"
wlink = U.Link("wlan0", C("persistent"))
wlink.kind, wlink.dry, wlink.iface = "wifi", False, "wlan0"
wlink.radio_seen = {"driver": "aic8800_fdrv", "usb": {"id": "a69c:88dc", "port": "1-1.1"}}
wlink.reset_mine, wlink.reset_at = True, 1000.0
wlink.up, wlink.answers = True, True
wlink._learn_reset(1060.0)
row = RC.stored({**wlink.radio_seen, "iface": "wlan0"})["reset-recovery"]
check(
    "a watchdog radio reset, the link back within RADIO_WAIT: learned reset-recovery yes",
    row["value"] == "yes" and row["source"] == "learned" and "back 60 s" in row["detail"],
    row,
)
wlink.reset_mine, wlink.reset_learned, wlink.reset_at = True, False, 2000.0
wlink.up, wlink.answers = False, None
wlink._learn_reset(2000.0 + U.RADIO_WAIT + 1)
row = RC.stored({**wlink.radio_seen, "iface": "wlan0"})["reset-recovery"]
check(
    "  and not back within RADIO_WAIT: learned reset-recovery no, written once",
    row["value"] == "no" and "not back" in row["detail"],
    row,
)
wlink.reset_mine, wlink.reset_learned, wlink.reset_at = True, False, 3000.0
wlink.dry = True
wlink._learn_reset(3000.0 + U.RADIO_WAIT + 1)
check(
    "  a dry run learns nothing", RC.stored({**wlink.radio_seen, "iface": "wlan0"})["reset-recovery"]["value"] == "no"
)

# --- uplink watchdog: failed radio verdict, driver errors, and a gone adapter ---
try:
    ev = U.wedge_evidence(
        "wlan0",
        "networkmanager",
        None,
        [],
        [{"at": 900, "iface": "wlan0", "kind": "recovered", "text": "the radio is back"}],
        1000,
        driver="aic8800_fdrv",
        port="2-1.1",
        kernel=["Dec 29 03:18:00 box kernel: cmd queue crashed"],
    )
except TypeError as exc:
    ev = f"TypeError: {exc}"
check(
    "fresh kernel driver errors rule out absent even after crash watch says recovered",
    isinstance(ev, str) and "driver errors" in ev and "cmd queue crashed" in ev,
    ev,
)
try:
    failed_scan = U.outage_cause(
        "wlan0", False, None, True, True, None, None, "home", run=scan("Error: scan failed", 10)
    )
except (AttributeError, KeyError, TypeError) as exc:
    failed_scan = f"{type(exc).__name__}: {exc}"
check(
    "outage_cause: a failed scan is radio; an empty scan with no errors and a real absent network stay absent",
    failed_scan == "radio"
    and U.outage_cause("wlan0", False, None, True, True, None, None, "home", run=scan("")) == "absent"
    and U.outage_cause("wlan0", False, None, True, True, None, None, "home", run=scan("Other\n")) == "absent",
    failed_scan,
)
w = U.Watch(U.effective(C("brisk/reconnect", 1)))
sequence = (
    (0, "radio"),
    (60, "radio"),
    (120, "absent"),
    (180, "absent"),
    (240, "join"),
    (300, "join"),
    (360, "radio"),
    (420, "radio"),
    (480, "absent"),
    (540, "absent"),
)
acts = []
seq_err = None
try:
    for t, c in sequence:
        acts += [
            (t, x)
            for x in w.tick(
                t,
                {"link": False, "drops": [], "can": ALL, "guests": 0, "uptime": 1e9, "cause": c},
            )
        ]
except (AttributeError, KeyError, TypeError) as exc:
    seq_err = exc
cause_events = [(e["at"], e.get("step"), e["text"]) for e in w.events if e["kind"] == "cause"]
check(
    "before a radio reset, a failed radio verdict stays through absent scans, and join can clear it",
    seq_err is None
    and w.outage
    and w.outage.get("cause") == "radio"
    and not any(e.get("step") == "absent" for e in w.events if e["kind"] == "cause")
    and any(e.get("step") == "join" for e in w.events if e["kind"] == "cause")
    and not any(x == "radio" for _, x in acts)
    and not any("not in range" in e["text"] for e in w.events),
    (seq_err, w.outage and w.outage.get("cause"), cause_events, acts),
)


class _NoOld:
    def take(self, *a, **k):
        return []


def _sys_tree(usb=(), interfaces=(), board=None, power_name=None):
    root = Path(tempfile.mkdtemp(prefix="uplink-gone-"))
    (root / "bus/usb/devices").mkdir(parents=True)
    (root / "class/net").mkdir(parents=True)
    for port, vid, pid in usb:
        d = root / "bus/usb/devices" / port
        d.mkdir(parents=True)
        (d / "idVendor").write_text(vid + "\n")
        (d / "idProduct").write_text(pid + "\n")
    for name, port, driver, up in interfaces:
        n = root / "class/net" / name
        n.mkdir(parents=True)
        (n / "carrier").write_text("1\n" if up else "0\n")
        (n / "operstate").write_text("up\n" if up else "down\n")
        dev = root / "bus/usb/devices" / port / f"{port}:1.0"
        (dev / "net" / name).mkdir(parents=True, exist_ok=True)
        drv = root / "bus/usb/drivers" / driver
        drv.mkdir(parents=True, exist_ok=True)
        (dev / "driver").symlink_to(drv)
        (n / "device").symlink_to(dev)
    if board:
        (root / "firmware/devicetree/base").mkdir(parents=True, exist_ok=True)
        (root / "firmware/devicetree/base/model").write_text(board + "\x00")
    if power_name:
        (root / "class/rfkill/rfkill0").mkdir(parents=True, exist_ok=True)
        (root / "class/rfkill/rfkill0/name").write_text(power_name + "\n")
        (root / "class/rfkill/rfkill0/soft").write_text("0\n")
    return root


def _mods_tree(lines="updates/dkms/aic8800_fdrv_usb.ko: updates/dkms/aic_load_fw_usb.ko\n"):
    root = Path(tempfile.mkdtemp(prefix="uplink-mods-"))
    (root / os.uname().release).mkdir(parents=True)
    if lines is not None:
        (root / os.uname().release / "modules.dep").write_text(lines)
    return root


_empty_net = Path(tempfile.mkdtemp(prefix="uplink-gone-net-"))
_saved_gone = (
    U.SYS_NET,
    R.SYS,
    R.MODULES,
    U.own_reset,
    U.busy,
    getattr(U, "recent_kernel", None),
    getattr(R, "CHIP_POWER", None),
)


def _gone_look(root, seen, errs=()):
    U.SYS_NET = _empty_net
    R.SYS = root
    U.own_reset = lambda driver=None: None
    U.busy = lambda: None
    U.recent_kernel = lambda **k: list(errs)
    link = U.Link("wlan1", U.validate({}), dry=True)
    link.kind = "wifi"
    link.radio_seen = seen
    link.w.outage = {
        "radio_tried": 900.0,
        "cause": "radio",
        "done": ["radio"],
        "held": [],
        "skipped": [],
        "since": 100.0,
        "declared": 120.0,
        "next_reconnect": None,
        "gap": 300,
        "flapping": False,
    }
    return link.look(1000, U.validate({}), _NoOld())


try:
    R.MODULES = _mods_tree()
    seen = {"driver": "aic8800_fdrv", "usb": {"id": "1111:3333", "port": "2-1.2", "product": "Radio"}}
    obs_storage = _gone_look(_sys_tree(usb=[("2-1.2", "1111", "2222")]), seen)
    obs_nodrv = _gone_look(_sys_tree(usb=[("2-1.2", "1111", "3333")]), seen)
    obs_absent = _gone_look(_sys_tree(), seen)
    old_chip = dict(R.CHIP_POWER)
    try:
        R.CHIP_POWER = {("Test Board", "1111:3333"): "wifi_power"}
        obs_powered = _gone_look(_sys_tree(board="Test Board", power_name="wifi_power"), seen)
    finally:
        R.CHIP_POWER = old_chip
    obs_crashed = _gone_look(
        _sys_tree(usb=[("2-1.2", "1111", "3333")]),
        seen,
        ["Dec 29 03:18:00 box kernel: cmd queue crashed"],
    )
finally:
    (
        U.SYS_NET,
        R.SYS,
        R.MODULES,
        U.own_reset,
        U.busy,
        _old_recent_kernel,
        _old_chip_power,
    ) = _saved_gone
    if _old_recent_kernel is None:
        delattr(U, "recent_kernel")
    if _old_chip_power is not None:
        R.CHIP_POWER = _old_chip_power
check(
    "an adapter gone after one failed reset: a changed USB id with no radio driver or no device at the port is gone; "
    "the same USB id and a powered radio are failed radios",
    obs_storage.get("cause") == "gone"
    and "radio" not in obs_storage.get("can", ())
    and obs_storage.get("wedged") is None
    and obs_nodrv.get("cause") == "radio"
    and "radio" in obs_nodrv.get("can", ())
    and obs_absent.get("cause") == "gone"
    and obs_powered.get("cause") == "radio"
    and "radio" in obs_powered.get("can", ()),
    (
        obs_storage.get("cause"),
        obs_storage.get("can"),
        obs_nodrv.get("cause"),
        obs_absent.get("cause"),
        obs_powered.get("cause"),
        obs_crashed.get("cause"),
    ),
)
check(
    "a crashed driver whose interface is gone stays a failed radio, with the fresh driver errors",
    obs_crashed.get("cause") == "radio"
    and "radio" in obs_crashed.get("can", ())
    and "cmd queue crashed" in (obs_crashed.get("wedged") or ""),
    obs_crashed,
)

gone_obs = {
    "link": False,
    "drops": [],
    "can": {"reboot"},
    "guests": 0,
    "uptime": 1e9,
    "cause": "gone",
}
w = U.Watch(U.effective(U.validate({"pace": "brisk", "reach": "reboot"})))
gone_err = None
try:
    acts1 = [x for t in range(0, 400, 60) for x in w.tick(t, gone_obs | {"others_up": ["wlan0"]})]
    w.tick(460, {"link": True, "gateway": True, "drops": [], "can": ALL, "guests": 0, "uptime": 1e9})
    cleared = w.outage is None
    acts2 = [x for t in range(520, 920, 60) for x in w.tick(t, gone_obs | {"others_up": ["wlan0"]})]
except (AttributeError, KeyError, TypeError) as exc:
    gone_err, acts1, acts2, cleared = exc, [], [], False
gone_said = [e for e in w.events if e["kind"] == "cause" and e.get("step") == "gone"]
check(
    "a gone adapter is watched, takes no steps while another link works, is said once, and is cleared when it returns",
    gone_err is None
    and acts1 == []
    and acts2 == []
    and cleared
    and len(gone_said) == 2
    and all("adapter" in e["text"] and "waiting" in e["text"] for e in gone_said),
    (gone_err, acts1, acts2, cleared, [(e["at"], e["text"]) for e in gone_said]),
)
w = U.Watch(U.effective(U.validate({"pace": "brisk", "reach": "reboot"})))
gone_err = None
acts = []
try:
    for t in range(0, 7200, 60):
        acts += [(t, x) for x in w.tick(t, gone_obs)]
except (AttributeError, KeyError, TypeError) as exc:
    gone_err = exc
check(
    "a gone adapter when nothing else works: the owner's reboot step, once",
    gone_err is None and [x for _, x in acts].count("reboot") == 1 and set(x for _, x in acts) == {"reboot"},
    (gone_err, acts),
)
w = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot"})))
gone_err = None
acts = []
try:
    for t in range(0, 3 * 3600, 60):
        cause = "radio" if not any(x == "radio" for _, x in acts) else "gone"
        acts += [
            (t, x)
            for x in w.tick(
                t,
                {
                    "link": False,
                    "drops": [],
                    "can": ALL,
                    "guests": 0,
                    "uptime": 1e9,
                    "cause": cause,
                    "others_up": ["wlan0"],
                },
            )
        ]
except (AttributeError, KeyError, TypeError) as exc:
    gone_err = exc
check(
    "an adapter that leaves after one failed reset is not reset again over the three reset times",
    gone_err is None and [x for _, x in acts].count("radio") == 1 and "reboot" not in [x for _, x in acts],
    (gone_err, acts),
)

_saved_guard = (R.SYS, R.MODULES, R.AP_RECORD, R._port_reset, getattr(R, "_back", None))


def _guard_reset(root, iface, port, down=()):
    R.SYS = root
    R.MODULES = Path(tempfile.mkdtemp(prefix="uplink-mods-"))
    R.AP_RECORD = R.MODULES / "ap.json"
    ports = []
    R._port_reset = lambda target: ports.append(target)
    R._back = lambda *a, **k: False
    ran = []

    def frun(*cmd, timeout=60):
        ran.append(" ".join(cmd))
        if cmd[:3] == ("systemctl", "is-active", "--quiet"):
            return 0, ""
        return 0, ""

    (root / "module" / "aic8800_fdrv").mkdir(parents=True, exist_ok=True)
    try:
        said = R.reset(iface, port, "aic8800_fdrv", "Radio", run=frun, sleep=lambda s: None, wait=1, down=down)
    except TypeError as exc:
        said = f"TypeError: {exc}"
    return said, ran, ports


try:
    root = _sys_tree(
        usb=[("2-1.1", "1111", "3333"), ("2-1.2", "1111", "4444")],
        interfaces=[("wlan0", "2-1.1", "aic8800_fdrv", True)],
    )
    said_shared, ran_shared, ports_shared = _guard_reset(root, "wlan1", "2-1.2")
    root = _sys_tree(
        usb=[("2-1.2", "1111", "4444")],
        interfaces=[("ap0", "2-1.2", "aic8800_fdrv", True)],
    )
    said_same, ran_same, _ports_same = _guard_reset(root, "wlan1", "2-1.2")
    root = _sys_tree(
        usb=[("2-1.1", "1111", "3333"), ("2-1.2", "1111", "4444")],
        interfaces=[("ap0", "2-1.1", "aic8800_fdrv", True)],
    )
    said_hot, ran_hot, _ports_hot = _guard_reset(root, "wlan1", "2-1.2")
    root = _sys_tree(
        usb=[("2-1.1", "1111", "3333"), ("2-1.2", "1111", "4444")],
        interfaces=[("wlan0", "2-1.1", "aic8800_fdrv", True)],
    )
    said_down, ran_down, _ports_down = _guard_reset(root, "wlan1", "2-1.2", down=("wlan0",))
    root = _sys_tree(
        usb=[("2-1", "0000", "0000"), ("2-1.1", "1111", "3333")],
        interfaces=[("wlan0", "2-1.1", "aic8800_fdrv", True)],
    )
    said_hub, ran_hub, ports_hub = _guard_reset(root, "wlan1", "2-1.2")
finally:
    R.SYS, R.MODULES, R.AP_RECORD, R._port_reset = _saved_guard[:4]
    if _saved_guard[4] is not None:
        R._back = _saved_guard[4]
    elif hasattr(R, "_back"):
        delattr(R, "_back")
check(
    "the radio reset reloads a shared driver only when no other device on it is working",
    "TypeError:" not in said_shared
    and ports_shared == ["2-1.2"]
    and not any(c.startswith("rmmod") for c in ran_shared)
    and "not reloaded" in said_shared
    and "wlan0" in said_shared
    and any(c.startswith("rmmod") for c in ran_same)
    and "not reloaded" not in said_same
    and not any(c.startswith("rmmod") for c in ran_hot)
    and "not reloaded" in said_hot
    and "ap0" in said_hot
    and any(c.startswith("rmmod") for c in ran_down)
    and "not reloaded" not in said_down,
    (said_shared, ports_shared, ran_shared, said_same, said_hot, said_down),
)
check(
    "  another working device under the hub stops the hub reset too, and it is said",
    "TypeError:" not in said_hub
    and ports_hub == []
    and not any(c.startswith("rmmod") for c in ran_hub)
    and ("not reset" in said_hub or "not reloaded" in said_hub)
    and "wlan0" in said_hub,
    (said_hub, ports_hub, ran_hub),
)

# A radio verdict clears after a reset that worked, when the network really is out of range.
w = U.Watch(U.effective(U.validate({})), events=[], reboots=[])
base = {
    "link": False,
    "gateway": None,
    "guests": 0,
    "can": {"reconnect", "restart", "radio", "reboot"},
    "hold_until": 0,
    "owner_off": False,
    "shared_radio": False,
    "driver_reset": None,
    "others_up": [],
    "is_uplink": True,
}
steps = []
start_t = 1_800_000_000
for k in range(0, 6 * 3600, 60):
    o = dict(base)
    if k < 1500:
        o.update(wedged="cmd queue crashed", cause="radio")
    else:
        o.update(wedged=None, cause="absent")
    for a in w.tick(start_t + k, o) or []:
        steps.append((k // 60, a))
check(
    "a radio verdict clears after a reset that worked when the network is truly out of range",
    (w.outage or {}).get("cause") == "absent"
    and sum(1 for _, a in steps if a == "radio") == 1
    and not any("reboot" in str(a) for _, a in steps),
    ((w.outage or {}).get("cause"), steps[:40], sum(1 for _, a in steps if a == "radio")),
)
# A changed USB id is still the radio when its firmware loader or driver is bound to it; storage mode is gone.
mods = Path(tempfile.mkdtemp(prefix="uplink-mods-"))
(mods / os.uname().release).mkdir(parents=True)
(mods / os.uname().release / "modules.dep").write_text(
    "updates/dkms/aic8800_fdrv_usb.ko: updates/dkms/aic_load_fw_usb.ko\n"
)
_saved_loader = (
    U.SYS_NET,
    R.SYS,
    R.MODULES,
    U.own_reset,
    U.busy,
    getattr(U, "recent_kernel", None),
)
try:
    R.MODULES = mods
    seen = {"driver": "aic8800_fdrv", "usb": {"id": "1111:3333", "port": "2-1.2", "product": "Radio"}}
    obs_loader = _gone_look(
        _sys_tree(usb=[("2-1.2", "1111", "2222")], interfaces=[("wlan1", "2-1.2", "aic_load_fw", True)]),
        seen,
    )
    obs_storage_drv = _gone_look(
        _sys_tree(usb=[("2-1.2", "1111", "2222")], interfaces=[("wlan1", "2-1.2", "usb-storage", True)]),
        seen,
    )
finally:
    U.SYS_NET, R.SYS, R.MODULES, U.own_reset, U.busy, _old_k = _saved_loader
    if _old_k is None:
        delattr(U, "recent_kernel")
check(
    "a changed USB id bound to the radio's driver or a dependency is a failed radio; bound to storage is gone",
    obs_loader.get("cause") == "radio"
    and "radio" in obs_loader.get("can", ())
    and obs_storage_drv.get("cause") == "gone",
    (obs_loader.get("cause"), obs_loader.get("can"), obs_storage_drv.get("cause")),
)
nm_restart = U.outage_cause(
    "wlan0", False, None, True, True, None, None, "home", run=scan("Error: NetworkManager is not running.", 10)
)
scan_failed = U.outage_cause("wlan0", False, None, True, True, None, None, "home", run=scan("Error: scan failed", 10))
scan_refusals = [
    U.outage_cause(
        "wlan0",
        False,
        None,
        True,
        True,
        None,
        None,
        "home",
        run=scan("Error: Scanning not allowed immediately following previous scan.", 10),
    ),
    U.outage_cause(
        "wlan0",
        False,
        None,
        True,
        True,
        None,
        None,
        "home",
        run=scan("Error: Scanning not allowed while already scanning.", 10),
    ),
]
check(
    "a failed nmcli command and harmless scan refusals are not radio; a failed scan is radio",
    nm_restart is None and scan_failed == "radio" and all(x is None for x in scan_refusals),
    (nm_restart, scan_failed, scan_refusals),
)
ns = __import__("types").SimpleNamespace
links_for_down = {
    "wlan0": ns(w=ns(outage={"since": 1}), healthy=lambda: False),
    "wlan1": ns(w=ns(outage=None, misses=1), healthy=lambda: False),
    "wlan2": ns(w=ns(outage=None, misses=0), healthy=lambda: True),
}
try:
    listed_down = U.known_down(links_for_down, "wlan3")
except (AttributeError, KeyError, TypeError) as exc:
    listed_down = exc
check(
    "known_down lists only links with a declared outage, not one with a missed check",
    listed_down == ["wlan0"],
    listed_down,
)

real_kernel_errors = [
    "Dec 29 03:18:00 box kernel: AICWFDBG(LOGERROR)        cmd queue crashed",
    "Dec 29 03:18:01 box kernel: cmd_mgr_queue cmd timed-out cmd_mgr->queue_sz:1",
    "Dec 29 03:18:02 box kernel: aicbsp: error -110",
]
try:
    quiet_wedge = U.wedge_evidence(
        "wlan1",
        "networkmanager",
        None,
        [],
        [],
        1000,
        driver="aic8800_fdrv",
        port="2-1.1",
        kernel=real_kernel_errors,
        working=True,
    )
    loud_wedge = U.wedge_evidence(
        "wlan1",
        "networkmanager",
        None,
        [],
        [],
        1000,
        driver="aic8800_fdrv",
        port="2-1.1",
        kernel=real_kernel_errors,
        working=False,
    )
    named_iface = U.wedge_evidence(
        "wlan1",
        "networkmanager",
        None,
        [],
        [],
        1000,
        driver="aic8800_fdrv",
        port="2-1.1",
        kernel=["Dec 29 03:18:00 box kernel: wlan1: error -110"],
        working=True,
    )
    named_port = U.wedge_evidence(
        "wlan1",
        "networkmanager",
        None,
        [],
        [],
        1000,
        driver="aic8800_fdrv",
        port="2-1.1",
        kernel=["Dec 29 03:18:00 box kernel: usb 2-1.1: reset high-speed USB device"],
        working=True,
    )
except TypeError as exc:
    quiet_wedge = loud_wedge = named_iface = named_port = f"TypeError: {exc}"
check(
    "a working adapter is not failed by driver-only kernel errors; a down one is; interface or port lines still count",
    quiet_wedge is None
    and isinstance(loud_wedge, str)
    and "3 driver errors" in loud_wedge
    and isinstance(named_iface, str)
    and "driver errors" in named_iface
    and isinstance(named_port, str)
    and "driver errors" in named_port,
    (quiet_wedge, loud_wedge, named_iface, named_port),
)
check(
    "fresh_driver_errors docstring says kernel errors carry no interface name",
    "interface name" in (getattr(U, "fresh_driver_errors", None).__doc__ or ""),
    getattr(U, "fresh_driver_errors", None).__doc__,
)
kernel_calls = []
_saved_kernel = (U.SYS_NET, R.SYS, U.own_reset, U.busy, getattr(U, "recent_kernel", None))
try:
    root = _sys_tree(usb=[("2-1.2", "1111", "3333")])
    U.SYS_NET = _empty_net
    R.SYS = root
    U.own_reset = lambda driver=None: None
    U.busy = lambda: None
    U.recent_kernel = lambda **k: kernel_calls.append(k) or []
    link = U.Link("wlan1", U.validate({}), dry=True)
    link.kind = "wifi"
    link.radio_seen = {"driver": "aic8800_fdrv", "usb": {"id": "1111:3333", "port": "2-1.2", "product": "Radio"}}
    link.w.outage = {
        "radio_tried": 900.0,
        "cause": "radio",
        "done": ["radio"],
        "held": [],
        "skipped": [],
        "since": 100.0,
        "declared": 120.0,
        "next_reconnect": None,
        "gap": 300,
        "flapping": False,
    }
    try:
        obs_kernel = link.look(1000, U.validate({}), _NoOld(), kernel=["Dec 29 03:18:00 box kernel: cmd queue crashed"])
    except TypeError as exc:
        obs_kernel = {"error": str(exc)}
finally:
    U.SYS_NET, R.SYS, U.own_reset, U.busy, _old_k2 = _saved_kernel
    if _old_k2 is None:
        delattr(U, "recent_kernel")
check(
    "Link.look takes the pass's kernel lines without calling journalctl again",
    "error" not in obs_kernel and kernel_calls == [] and "cmd queue crashed" in (obs_kernel.get("wedged") or ""),
    (obs_kernel, kernel_calls),
)

# The incident board: the board power line feeds one chip, the one CHIP_POWER names for that model and line.
from irate_box.root import rfkill as RF

_saved_incident = (R.SYS, R.MODULES, R.AP_RECORD, dict(R.CHIP_POWER), dict(RF.POWER_LINES))
STICK = {"id": "2222:4444", "port": "2-1.2", "product": "Stick"}
CHIP = {"id": "1111:3333", "port": "2-1.1", "product": "Builtin"}


def _incident_tree(stick=None, builtin=True, switch=True, interfaces=()):
    usb = [("2-1", "0000", "0000")]
    if builtin:
        usb.append(("2-1.1", "1111", "3333"))
    if stick:
        usb.append(("2-1.2", stick[:4], stick[5:]))
    return _sys_tree(
        usb=usb,
        interfaces=interfaces,
        board="Test Board",
        power_name="wifi_power" if switch else None,
    )


try:

    def _pow_switch(*a, **k):
        try:
            return R._power_switch(*a, **k)
        except TypeError as exc:
            return f"TypeError: {exc}"

    R.MODULES = _mods_tree()
    R.AP_RECORD = R.MODULES / "ap.json"
    R.CHIP_POWER = {("Test Board", "1111:3333"): "wifi_power"}
    RF.POWER_LINES = {"Test Board": "wifi_power"}
    R.SYS = _incident_tree(stick="2222:5555")
    storage_left = R.adapter_left(STICK, "aic8800_fdrv")
    storage_switch = _pow_switch("2-1.2", gone=True, usb_id=STICK["id"])
    storage_switch_no_id = _pow_switch("2-1.2", gone=True)
    R.SYS = _incident_tree(stick=None)
    unplugged_left = R.adapter_left(STICK, "aic8800_fdrv")
    unplugged_switch = _pow_switch("2-1.2", gone=True, usb_id=STICK["id"])
    unplugged_switch_no_id = _pow_switch("2-1.2", gone=True)
    switch_seen = []
    try:
        R.reset(
            "wlan1",
            "2-1.2",
            "aic8800_fdrv",
            "Stick",
            usb_id=STICK["id"],
            run=lambda *a, **k: (0, ""),
            sleep=lambda s: switch_seen.append(s),
            wait=1,
        )
    except TypeError as exc:
        switch_seen.append(str(exc))
    R.SYS = _incident_tree(stick="2222:4444", builtin=False)
    chip_left = R.adapter_left(CHIP, "aic8800_fdrv")
    chip_switch = _pow_switch("2-1.1", gone=True, usb_id=CHIP["id"])
    R.SYS = _incident_tree(stick="2222:4444", builtin=False, switch=False)
    chip_left_no_switch = R.adapter_left(CHIP, "aic8800_fdrv")
    R.SYS = _incident_tree(
        stick="2222:4444",
        builtin=False,
        interfaces=[("wlan1", "2-1.2", "aic8800_fdrv", True)],
    )
    power_seen = []

    def power_sleep(seconds):
        power_seen.append((R.SYS / "class/rfkill/rfkill0" / "soft").read_text())

    try:
        _pback, power_said = R.power_cycle(
            "wlan0",
            "2-1.1",
            usb_id=CHIP["id"],
            driver="aic8800_fdrv",
            run=lambda *a, **k: (0, ""),
            sleep=power_sleep,
            wait=1,
        )
    except TypeError as exc:
        power_said = f"TypeError: {exc}"
finally:
    R.SYS, R.MODULES, R.AP_RECORD, _old_chip_power, _old_power_lines = _saved_incident
    R.CHIP_POWER = _old_chip_power
    RF.POWER_LINES = _old_power_lines
check(
    "the incident board: the stick's storage or unplugged state is gone and never switches the built-in chip's line; "
    "the built-in chip is never gone even without a switch, and power_cycle may switch its line beside a working stick",
    bool(storage_left)
    and storage_switch is None
    and storage_switch_no_id is None
    and bool(unplugged_left)
    and unplugged_switch is None
    and unplugged_switch_no_id is None
    and R.POWER_OFF not in switch_seen
    and chip_left is None
    and chip_switch is not None
    and chip_left_no_switch is None
    and bool(power_seen)
    and power_seen[0] == "1"
    and "power switched" in power_said,
    (
        storage_left,
        storage_switch,
        storage_switch_no_id,
        unplugged_left,
        unplugged_switch,
        unplugged_switch_no_id,
        switch_seen,
        chip_left,
        bool(chip_switch),
        chip_left_no_switch,
        power_seen,
        power_said,
    ),
)

_saved_m4 = (R.MODULES, R.SYS)
try:
    R.SYS = _sys_tree(
        usb=[("2-1.2", "1111", "2222")],
        interfaces=[("wlan1", "2-1.2", "aic_load_fw", True)],
    )
    loader_usb = {"id": "1111:3333", "port": "2-1.2", "product": "Radio"}
    R.MODULES = _mods_tree(None)
    missing_dep = R.adapter_left(loader_usb, "aic8800_fdrv")
    R.MODULES = _mods_tree("kernel/net/other.ko:\n")
    no_driver_line = R.adapter_left(loader_usb, "aic8800_fdrv")
    R.MODULES = _mods_tree(
        "updates/aic8800_fdrv_usb.ko: updates/dep1.ko\nupdates/dep1.ko: updates/aic_load_fw_usb.ko\n"
    )
    indirect_dep = R.adapter_left(loader_usb, "aic8800_fdrv")
finally:
    R.MODULES, R.SYS = _saved_m4
check(
    "without modules.dep, without a driver line, or with an indirect loader dependency, adapter_left cannot call it gone",
    missing_dep is None and no_driver_line is None and indirect_dep is None,
    (missing_dep, no_driver_line, indirect_dep),
)
sub_wrong = [
    U.fresh_driver_errors(
        ["Dec 29 03:18:00 box kernel: usb 1-1.10: reset high-speed USB device"],
        "wlan1",
        driver="aic8800_fdrv",
        port="1-1.1",
        working=True,
    ),
    U.fresh_driver_errors(
        ["Dec 29 03:18:00 box kernel: 11-1: error -110"],
        "wlan1",
        driver="aic8800_fdrv",
        port="1-1",
        working=True,
    ),
    U.fresh_driver_errors(
        ["Dec 29 03:18:00 box kernel: wlan10: error -110"],
        "wlan1",
        driver="aic8800_fdrv",
        port="1-1.2",
        working=True,
    ),
]
sub_ok = [
    U.fresh_driver_errors(
        ["Dec 29 03:18:00 box kernel: usb 1-1.1: reset high-speed USB device"],
        "wlan1",
        driver="aic8800_fdrv",
        port="1-1.1",
        working=True,
    ),
    U.fresh_driver_errors(
        ["Dec 29 03:18:00 box kernel: 1-1.1:1.0: error -110"],
        "wlan1",
        driver="aic8800_fdrv",
        port="1-1.1",
        working=True,
    ),
    U.fresh_driver_errors(
        ["Dec 29 03:18:00 box kernel: usb 1-1.2: reset high-speed USB device"],
        "wlan1",
        driver="aic8800_fdrv",
        port="1-1.2",
        working=True,
    ),
]
check(
    "interface and port labels match whole words: 1-1.10, 11-1 and wlan10 do not blame 1-1.1, 1-1 or wlan1",
    all(not x for x in sub_wrong) and all(len(x) == 1 for x in sub_ok),
    (sub_wrong, sub_ok),
)
w = U.Watch(U.effective(C("brisk/reboot", 1, on_wedge="radio")))
seq_steps = []
for t_now, c_now, w_now in (
    (1000, "radio", "cmd"),
    (1060, "absent", None),
    (1120, "radio", "cmd"),
    (1180, "absent", None),
):
    seq_steps += [
        (t_now, x)
        for x in w.tick(
            t_now,
            {
                "link": False,
                "drops": [],
                "can": ALL,
                "guests": 0,
                "uptime": 1e9,
                "cause": c_now,
                "wedged": w_now,
            },
        )
    ]
cause_steps = [(e["at"], e.get("step")) for e in w.events if e["kind"] == "cause"]
check(
    "after radio clears to absent, a new radio failure needs its own later reset before absent can clear it",
    cause_steps == [(1000, "radio"), (1060, "absent"), (1120, "radio")]
    and (w.outage or {}).get("cause") == "radio"
    and any(x == "radio" for _, x in seq_steps),
    (cause_steps, w.outage and w.outage.get("cause"), seq_steps),
)
ns = __import__("types").SimpleNamespace
links_down = {
    "wlan0": ns(w=ns(outage={"since": 1}), healthy=lambda: False),
    "wlan1": ns(w=ns(outage={"since": 1}), healthy=lambda: True),
    "wlan2": ns(w=ns(outage={"since": 1}), healthy=lambda: False),
    "wlan3": ns(w=ns(outage=None, misses=1), healthy=lambda: False),
}
try:
    down_after_look = U.known_down(links_down, "wlan0")
except (AttributeError, KeyError, TypeError) as exc:
    down_after_look = exc
check(
    "known_down drops a later-sorted link whose look this pass shows working, and one with only a missed check",
    down_after_look == ["wlan2"],
    down_after_look,
)

_saved_own6 = (
    U.SYS_NET,
    R.SYS,
    R.driver_reset,
    U.backend_of,
    U.link_up,
    U.gateway_of,
    U.gateway_answers,
    U.guests,
    U.busy,
    U.uptime,
    U.shared_radio,
    U.netinv.run,
    U.netinv.device_facts,
    U.own_reset,
    U.recent_journal,
    U.recent_kernel,
    U.crashwatch_events,
    U.run,
    U.known_ssids,
)
net6 = Path(tempfile.mkdtemp(prefix="uplink-own-"))
(net6 / "wlan0" / "phy80211").mkdir(parents=True)
try:
    U.SYS_NET = net6
    R.SYS = _sys_tree()
    U.backend_of = lambda i: "networkmanager"
    U.link_up = lambda i: False
    U.gateway_of = lambda i: None
    U.gateway_answers = lambda i, gw: None
    U.guests = lambda: 0
    U.busy = lambda: None
    U.uptime = lambda: 1e9
    U.shared_radio = lambda i: False
    U.netinv.run = lambda *a, **k: (0, "")
    U.netinv.device_facts = lambda i: {"driver": "aic8800_fdrv", "usb": {"id": "1111:3333", "port": "2-1.1"}}
    U.own_reset = lambda driver=None: 5.0
    R.driver_reset = lambda driver=None, **k: ("m", 5.0)
    U.recent_journal = lambda **k: []
    U.recent_kernel = lambda **k: []
    U.crashwatch_events = lambda: []
    U.run = lambda *a, **k: (0, "")
    U.known_ssids = lambda: {"home"}
    link_own = U.Link("wlan0", U.validate({}), dry=True)
    link_own.kind = "wifi"
    link_own.w.misses = 1
    obs_own = link_own.look(
        1000,
        U.validate({}),
        _NoOld(),
        kernel=["Dec 29 03:18:00 box kernel: wlan0: error -110"],
    )
finally:
    (
        U.SYS_NET,
        R.SYS,
        R.driver_reset,
        U.backend_of,
        U.link_up,
        U.gateway_of,
        U.gateway_answers,
        U.guests,
        U.busy,
        U.uptime,
        U.shared_radio,
        U.netinv.run,
        U.netinv.device_facts,
        U.own_reset,
        U.recent_journal,
        U.recent_kernel,
        U.crashwatch_events,
        U.run,
        U.known_ssids,
    ) = _saved_own6
check(
    "during the driver's own reset on the normal path, no driver errors are taken or latched",
    obs_own.get("driver_errors") is False and "driver errors" not in (obs_own.get("wedged") or ""),
    obs_own,
)

_saved_a = (
    U.SYS_NET,
    R.SYS,
    R.driver_reset,
    U.backend_of,
    U.link_up,
    U.gateway_of,
    U.gateway_answers,
    U.guests,
    U.busy,
    U.uptime,
    U.shared_radio,
    U.netinv.run,
    U.netinv.device_facts,
    U.own_reset,
    U.recent_journal,
    U.recent_kernel,
    U.crashwatch_events,
    U.run,
    U.known_ssids,
)
net_a = Path(tempfile.mkdtemp(prefix="uplink-own-a-"))
(net_a / "wlan0" / "phy80211").mkdir(parents=True)
try:
    U.SYS_NET = net_a
    R.SYS = _sys_tree()
    U.backend_of = lambda i: "networkmanager"
    U.link_up = lambda i: False
    U.gateway_of = lambda i: None
    U.gateway_answers = lambda i, gw: None
    U.guests = lambda: 0
    U.busy = lambda: None
    U.uptime = lambda: 1e9
    U.shared_radio = lambda i: False
    U.netinv.run = lambda *a, **k: (0, "")
    U.netinv.device_facts = lambda i: {"driver": "aic8800_fdrv", "usb": {"id": "1111:3333", "port": "2-1.1"}}
    U.own_reset = lambda driver=None: 5.0
    R.driver_reset = lambda driver=None, **k: ("m", 5.0)
    U.recent_journal = lambda **k: []
    U.recent_kernel = lambda **k: []
    U.crashwatch_events = lambda: []
    U.run = lambda *a, **k: (0, "")
    U.known_ssids = lambda: {"home"}
    link_a = U.Link("wlan0", U.validate({}), dry=True)
    link_a.kind = "wifi"
    link_a.w.misses = 1
    link_a.look(
        1005,
        U.validate({}),
        _NoOld(),
        kernel=["1002.0 Dec 29 03:18:00 box kernel: usb 2-1.1: reset high-speed USB device"],
    )
    U.own_reset = lambda driver=None: None
    R.driver_reset = lambda driver=None, **k: (None, None)
    obs_1095 = link_a.look(
        1095,
        U.validate({}),
        _NoOld(),
        kernel=["1002.0 Dec 29 03:18:00 box kernel: usb 2-1.1: reset high-speed USB device"],
    )
    obs_1101 = link_a.look(
        1101,
        U.validate({}),
        _NoOld(),
        kernel=["1100.0 Dec 29 03:18:00 box kernel: usb 2-1.1: reset high-speed USB device"],
    )
    w_a = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "on_wedge": "radio", "sensitivity": 1})))
    w_a.tick(
        1000,
        {
            "link": False,
            "drops": [],
            "can": ALL,
            "guests": 0,
            "uptime": 1e9,
            "cause": "radio",
            "wedged": "cmd queue crashed",
        },
    )
    w_a.tick(1095, dict(obs_1095, cause="radio", wedged=None))
    latched = (w_a.outage or {}).get("driver_errors_after_reset") is True
finally:
    (
        U.SYS_NET,
        R.SYS,
        R.driver_reset,
        U.backend_of,
        U.link_up,
        U.gateway_of,
        U.gateway_answers,
        U.guests,
        U.busy,
        U.uptime,
        U.shared_radio,
        U.netinv.run,
        U.netinv.device_facts,
        U.own_reset,
        U.recent_journal,
        U.recent_kernel,
        U.crashwatch_events,
        U.run,
        U.known_ssids,
    ) = _saved_a
check(
    "own-reset grace expiry: reset lines before the grace end are not fresh errors or latched; errors after it count",
    obs_1095.get("driver_errors") is False
    and obs_1095.get("wedged") is None
    and not latched
    and obs_1101.get("driver_errors") is True
    and "driver errors" in (obs_1101.get("wedged") or ""),
    (
        obs_1095.get("driver_errors"),
        obs_1095.get("wedged"),
        latched,
        obs_1101.get("driver_errors"),
        obs_1101.get("wedged"),
    ),
)

base_b = {"link": False, "drops": [], "can": ALL, "guests": 0, "uptime": 1e9}
w_b = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "radio", "on_wedge": "ladder", "sensitivity": 1})))
acts_b = []
acts_b += [(0, x) for x in w_b.tick(0, base_b | {"cause": "radio", "wedged": None, "driver_reset": 5.0})]
acts_b += [
    (100, x)
    for x in w_b.tick(100, base_b | {"cause": "absent", "wedged": None, "driver_reset": None, "driver_errors": False})
]
check(
    "a driver's own reset that worked clears radio on a clean absent scan before any radio reset",
    (w_b.outage or {}).get("cause") == "absent" and not any(x == "radio" for _, x in acts_b),
    (acts_b, w_b.outage),
)
w_b2 = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "radio", "on_wedge": "ladder", "sensitivity": 1})))
acts_b2 = []
acts_b2 += [(0, x) for x in w_b2.tick(0, base_b | {"cause": "radio", "wedged": None, "driver_reset": 5.0})]
acts_b2 += [
    (100, x)
    for x in w_b2.tick(100, base_b | {"cause": "absent", "wedged": None, "driver_reset": None, "driver_errors": True})
]
check(
    "  with fresh errors after the grace it stays radio",
    (w_b2.outage or {}).get("cause") == "radio" and not any(x == "radio" for _, x in acts_b2),
    (acts_b2, w_b2.outage),
)
_saved_c = (R.MODULES, R.SYS)
try:
    R.MODULES = _mods_tree(None)
    R.SYS = _sys_tree()
    c_absent = R.adapter_left({"id": "1111:3333", "port": "2-1.2", "product": "Radio"}, "aic8800_fdrv")
finally:
    R.MODULES, R.SYS = _saved_c
check(
    "an empty port at the remembered place is gone without modules.dep too",
    bool(c_absent) and "no longer at USB" in str(c_absent),
    c_absent,
)

base_r = {"link": False, "drops": [], "can": ALL, "guests": 0, "uptime": 1e9}
w_r = U.Watch(U.effective(U.validate({"pace": "brisk", "reach": "reboot", "on_wedge": "radio", "sensitivity": 1})))
acts_r = []
acts_r += [(1000, x) for x in w_r.tick(1000, base_r | {"cause": "radio", "wedged": "cmd queue crashed"})]
acts_r += [(1060, x) for x in w_r.tick(1060, base_r | {"cause": "radio", "wedged": None, "driver_errors": True})]
latched_before = (w_r.outage or {}).get("driver_errors_after_reset") is True
acts_r += [
    (1120, x)
    for x in w_r.tick(
        1120,
        base_r | {"cause": "radio", "wedged": None, "driver_reset": 5.0, "driver_errors": False},
    )
]
latched_after_own = (w_r.outage or {}).get("driver_errors_after_reset") is True
for t_r in (1200, *range(1260, 1701, 60)):
    acts_r += [
        (t_r, x)
        for x in w_r.tick(
            t_r,
            base_r | {"cause": "absent", "wedged": None, "driver_reset": None, "driver_errors": False},
        )
    ]
check(
    "a driver's own reset clears the errors-since-reset latch; a clean absent scan clears radio with no needless reset",
    latched_before
    and not latched_after_own
    and (w_r.outage or {}).get("cause") == "absent"
    and not any(x == "radio" for t_r, x in acts_r if t_r > 1000),
    (latched_before, latched_after_own, w_r.outage, acts_r),
)
w_r2 = U.Watch(U.effective(U.validate({"pace": "brisk", "reach": "reboot", "on_wedge": "radio", "sensitivity": 1})))
acts_r2 = []
acts_r2 += [(1000, x) for x in w_r2.tick(1000, base_r | {"cause": "radio", "wedged": "cmd queue crashed"})]
acts_r2 += [(1060, x) for x in w_r2.tick(1060, base_r | {"cause": "radio", "wedged": None, "driver_errors": True})]
acts_r2 += [
    (1120, x)
    for x in w_r2.tick(
        1120,
        base_r | {"cause": "radio", "wedged": None, "driver_reset": 5.0, "driver_errors": False},
    )
]
acts_r2 += [
    (1220, x)
    for x in w_r2.tick(
        1220,
        base_r
        | {
            "cause": "radio",
            "wedged": "1 driver errors recently: error -110",
            "driver_reset": None,
            "driver_errors": True,
        },
    )
]
for t_r in range(1260, 1561, 60):
    acts_r2 += [
        (t_r, x)
        for x in w_r2.tick(
            t_r,
            base_r | {"cause": "absent", "wedged": None, "driver_reset": None, "driver_errors": False},
        )
    ]
check(
    "errors after the driver's own reset grace still keep the radio verdict",
    (w_r2.outage or {}).get("cause") == "radio",
    (w_r2.outage, acts_r2),
)

_saved_120 = (
    U.SYS_NET,
    R.SYS,
    R.driver_reset,
    U.backend_of,
    U.link_up,
    U.gateway_of,
    U.gateway_answers,
    U.guests,
    U.busy,
    U.uptime,
    U.shared_radio,
    U.netinv.run,
    U.netinv.device_facts,
    U.own_reset,
    U.recent_journal,
    U.recent_kernel,
    U.crashwatch_events,
    U.run,
    U.known_ssids,
)
net_120 = Path(tempfile.mkdtemp(prefix="uplink-own-120-"))
(net_120 / "wlan0" / "phy80211").mkdir(parents=True)
reset_calls_120 = []


def _fake_reset_100(driver=None, **k):
    reset_calls_120.append(driver)
    return ("m", 100.0)


try:
    U.SYS_NET = net_120
    R.SYS = _sys_tree()
    R.driver_reset = _fake_reset_100
    U.backend_of = lambda i: "networkmanager"
    U.link_up = lambda i: False
    U.gateway_of = lambda i: None
    U.gateway_answers = lambda i, gw: None
    U.guests = lambda: 0
    U.busy = lambda: None
    U.uptime = lambda: 1e9
    U.shared_radio = lambda i: False
    U.netinv.run = lambda *a, **k: (0, "")
    U.netinv.device_facts = lambda i: {"driver": "aic8800_fdrv", "usb": {"id": "1111:3333", "port": "2-1.1"}}
    U.recent_journal = lambda **k: []
    U.recent_kernel = lambda **k: []
    U.crashwatch_events = lambda: []
    U.run = lambda *a, **k: (0, "")
    U.known_ssids = lambda: {"home"}
    link_120 = U.Link("wlan0", U.validate({}), dry=True)
    link_120.kind = "wifi"
    link_120.w.misses = 1
    obs_120_ok = link_120.look(
        1100,
        U.validate({}),
        _NoOld(),
        kernel=["1005.0 Dec 29 03:18:00 box kernel: usb 2-1.1: reset high-speed USB device"],
    )
    obs_120_err = link_120.look(
        1100,
        U.validate({}),
        _NoOld(),
        kernel=["1095.0 Dec 29 03:18:00 box kernel: usb 2-1.1: reset high-speed USB device"],
    )
    normal_calls = len(reset_calls_120)
    reset_calls_120.clear()
    U.SYS_NET = _empty_net
    R.driver_reset = _fake_reset_100
    link_120_missing = U.Link("wlan1", U.validate({}), dry=True)
    link_120_missing.kind = "wifi"
    link_120_missing.radio_seen = {"driver": "aic8800_fdrv", "usb": {"id": "1111:3333", "port": "2-1.1"}}
    obs_120m_ok = link_120_missing.look(
        1100,
        U.validate({}),
        _NoOld(),
        kernel=["1005.0 Dec 29 03:18:00 box kernel: usb 2-1.1: reset high-speed USB device"],
    )
    obs_120m_err = link_120_missing.look(
        1100,
        U.validate({}),
        _NoOld(),
        kernel=["1095.0 Dec 29 03:18:00 box kernel: usb 2-1.1: reset high-speed USB device"],
    )
    missing_calls = len(reset_calls_120)
finally:
    (
        U.SYS_NET,
        R.SYS,
        R.driver_reset,
        U.backend_of,
        U.link_up,
        U.gateway_of,
        U.gateway_answers,
        U.guests,
        U.busy,
        U.uptime,
        U.shared_radio,
        U.netinv.run,
        U.netinv.device_facts,
        U.own_reset,
        U.recent_journal,
        U.recent_kernel,
        U.crashwatch_events,
        U.run,
        U.known_ssids,
    ) = _saved_120
check(
    "first trouble look 100 s after the driver's own reset, normal path: reset line excluded, later error counts",
    obs_120_ok.get("driver_errors") is False
    and obs_120_ok.get("wedged") is None
    and obs_120_err.get("driver_errors") is True
    and "driver errors" in (obs_120_err.get("wedged") or "")
    and normal_calls == 2,
    (obs_120_ok.get("driver_errors"), obs_120_ok.get("wedged"), obs_120_err.get("driver_errors"), normal_calls),
)
check(
    "first trouble look 100 s after the driver's own reset, missing-interface path: reset line excluded, later error counts",
    obs_120m_ok.get("driver_errors") is False
    and "driver errors" not in (obs_120m_ok.get("wedged") or "")
    and obs_120m_err.get("driver_errors") is True
    and "driver errors" in (obs_120m_err.get("wedged") or "")
    and missing_calls == 2,
    (
        obs_120m_ok.get("driver_errors"),
        obs_120m_ok.get("wedged"),
        obs_120m_err.get("driver_errors"),
        obs_120m_err.get("wedged"),
        missing_calls,
    ),
)

A_S = {"pace": "steady", "reach": "reboot", "sensitivity": 3, "on_wedge": "ladder", "retry": "steady"}
w0_a = U.Watch(U.effective(U.validate(A_S)), events=[], reboots=[])
w1_a = U.Watch(U.effective(U.validate(A_S)), events=[], reboots=[])
rb_a = []
w0_a.reboots = rb_a
w1_a.reboots = rb_a
base_a = {
    "guests": 0,
    "can": {"reconnect", "restart", "radio", "reboot"},
    "uptime": 1e9,
    "hold_until": 0,
    "owner_off": False,
    "shared_radio": False,
    "driver_reset": None,
    "drops": [],
    "is_uplink": True,
    "driver_errors": False,
}
t0_a = 1_800_000_000
hist_a = []
for s_a in range(0, 7200 + 1500 + 15, 15):
    ok0_a = s_a < 7200
    gone_a = s_a >= 1800
    o1_a = base_a | {
        "link": False,
        "gateway": None,
        "cause": "gone" if gone_a else "radio",
        "wedged": None if gone_a else "gone",
        "others_up": ["wlan0"] if s_a < 7200 + 120 else [],
        "can": {"reboot"} if gone_a else {"radio", "reboot"},
        "others_present": ["wlan0"],
    }
    o0_a = base_a | {
        "link": ok0_a,
        "gateway": ok0_a or None,
        "cause": None if ok0_a else "radio",
        "wedged": None if ok0_a else "cmd queue crashed",
        "others_up": [],
        "others_present": [] if gone_a else ["wlan1"],
    }
    for label_a, w_a_now, o_a in (("wlan0", w0_a, o0_a), ("wlan1", w1_a, o1_a)):
        for a_a in w_a_now.tick(t0_a + s_a, o_a) or []:
            hist_a.append((s_a, label_a, a_a))
after0_a = [a for s_a, label_a, a in hist_a if label_a == "wlan0" and s_a >= 7200]
order_a = []
for a_a in after0_a:
    if a_a not in order_a:
        order_a.append(a_a)
check(
    "a gone adapter's reboot is held while another watched link has its adapter, whose own steps decide first",
    "reconnect" in order_a
    and "restart" in order_a
    and "radio" in order_a
    and order_a.index("reconnect") < order_a.index("restart") < order_a.index("radio")
    and not any(a_a == "reboot" for _, _, a_a in hist_a),
    (order_a, [(round((s - 7200) / 60, 1), iface, a) for s, iface, a in hist_a if s >= 7200]),
)
w_reason_a = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "sensitivity": 1})))
gone_base_a = base_a | {
    "link": False,
    "gateway": None,
    "cause": "gone",
    "wedged": None,
    "others_up": [],
    "can": {"reboot"},
    "others_present": ["wlan0"],
}
acts_reason_a = []
for t_a in (0, 3600):
    acts_reason_a += [(t_a, x) for x in w_reason_a.tick(t_a, gone_base_a)]
held_reason_a = [e["text"] for e in w_reason_a.events if e["kind"] == "held" and e.get("step") == "reboot"]
check(
    "a gone adapter's held reboot says why and next_step agrees there is no reboot to take now",
    not acts_reason_a
    and w_reason_a.next_step(3600) is None
    and held_reason_a
    and all("wlan0" in x and "adapter" in x and "steps decide" in x for x in held_reason_a),
    (acts_reason_a, w_reason_a.next_step(3600), held_reason_a),
)
w_hand_a = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "sensitivity": 1})))
auto_hand_a = []
for t_a in (0, 3600):
    auto_hand_a += [(t_a, x) for x in w_hand_a.tick(t_a, gone_base_a)]
hand_a = w_hand_a.by_hand(3601, gone_base_a, "reboot")
check(
    "a gone link's reboot asked by hand still goes while another watched link has an adapter, and the automatic one stays held",
    not auto_hand_a and hand_a == (["reboot"], None),
    (auto_hand_a, hand_a),
)
w_only_a = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "sensitivity": 1})))
only_base_a = base_a | {
    "link": False,
    "gateway": None,
    "cause": "gone",
    "wedged": None,
    "others_up": [],
    "can": {"reboot"},
    "others_present": [],
}
acts_only_a = []
for t_a in range(0, 7200, 60):
    acts_only_a += [(t_a, x) for x in w_only_a.tick(t_a, only_base_a)]
check(
    "a gone adapter that is the box's only watched link keeps its reboot, once for the absence",
    [x for _, x in acts_only_a].count("reboot") == 1,
    acts_only_a,
)
w_g0_a = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "sensitivity": 1})))
w_g1_a = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "sensitivity": 1})))
rb_gone_a = []
w_g0_a.reboots = rb_gone_a
w_g1_a.reboots = rb_gone_a
acts_gone_a = []
for t_a in range(0, 7200, 60):
    for label_a, w_ga in (("wlan0", w_g0_a), ("wlan1", w_g1_a)):
        acts_gone_a += [(t_a, label_a, x) for x in w_ga.tick(t_a, only_base_a)]
check(
    "all watched links gone together: one reboot, not one per link",
    [x for _, _, x in acts_gone_a].count("reboot") == 1,
    acts_gone_a,
)

# Stopping NetworkManager disconnects every link it runs, so what a radio reset may touch is settled before that.
_saved_stop = (R.SYS, R.MODULES, R.AP_RECORD, R._port_reset, R._back)


def _stop_reset(root, iface, port, driver="aic8800_fdrv", down=()):
    R.SYS, R.MODULES = root, Path(tempfile.mkdtemp(prefix="uplink-mods-"))
    R.AP_RECORD = R.MODULES / "ap.json"
    ports, ran = [], []
    R._port_reset = ports.append
    R._back = lambda *a, **k: False
    (root / "module/aic8800_fdrv").mkdir(parents=True, exist_ok=True)

    def frun(*cmd, timeout=60):
        ran.append(" ".join(cmd))
        if cmd == ("systemctl", "stop", "NetworkManager"):
            for d in (root / "class/net").iterdir():
                (d / "carrier").write_text("0\n")
                (d / "operstate").write_text("down\n")
        return 0, ""

    said = R.reset(iface, port, driver, "Radio", run=frun, sleep=lambda s: None, wait=1, down=down)
    return said, ran, ports


_two = [("2-1", "0000", "0000"), ("2-1.1", "1111", "3333"), ("2-1.2", "1111", "4444")]
_wlan0 = [("wlan0", "2-1.1", "aic8800_fdrv", True)]
try:
    shared = _stop_reset(_sys_tree(usb=_two, interfaces=_wlan0), "wlan1", "2-1.2")
    unplugged = _stop_reset(_sys_tree(usb=_two[:2], interfaces=_wlan0), "wlan1", "2-1.2")
    known_down = _stop_reset(_sys_tree(usb=_two, interfaces=_wlan0), "wlan1", "2-1.2", down=("wlan0",))
    no_way = _stop_reset(_sys_tree(usb=_two, interfaces=_wlan0), "wlan1", None, driver=None)
finally:
    R.SYS, R.MODULES, R.AP_RECORD, R._port_reset, R._back = _saved_stop
_stopped = "systemctl stop NetworkManager"
check(
    "a link that worked until NetworkManager was stopped keeps the shared driver loaded",
    shared[2] == ["2-1.2"]
    and _stopped in shared[1]
    and "systemctl start NetworkManager" in shared[1]
    and not any(c.startswith("rmmod") for c in shared[1])
    and "not reloaded: wlan0 is up on it" in shared[0],
    shared,
)
check(
    "  and the hub it hangs off is not reset; with nothing left to do, NetworkManager is not stopped",
    unplugged[2] == [] and _stopped not in unplugged[1] and "not reset: wlan0 is up on it" in unplugged[0],
    unplugged,
)
check(
    "  a link known to be down holds nothing back",
    known_down[2] == ["2-1.2"] and any(c.startswith("rmmod") for c in known_down[1]),
    known_down,
)
check(
    "a radio with no way to reset it: NetworkManager is not stopped",
    no_way[0] == "This box has no way to reset this radio." and _stopped not in no_way[1],
    no_way,
)

# A radio step that did nothing is not a reset: nothing learned from it, and no reboot for it.
_saved_act = (U.own_reset, U.SYS_NET)
U.own_reset, U.SYS_NET = lambda driver=None: None, _empty_net
try:
    for label, said, counted in (
        ("no way to reset", no_way[0], False),
        ("every step declined", unplugged[0], False),
        ("a real reset", shared[0], True),
    ):
        link = U.Link("wlan1", U.validate({}))
        link.kind = "wifi"
        link.actor = U.Actor("wlan1", "none")
        link.actor.do = lambda step, said=said: said
        link.w.outage = {
            "since": 100.0,
            "declared": 120.0,
            "cause": "radio",
            "done": ["reconnect", "restart", "radio"],
            "held": [],
            "skipped": [],
            "next_reconnect": None,
            "gap": 300,
            "radio_tried": 900.0,
            "radio_n": 1,
            "radio_at": 900.0,
            "radio_at_was": None,
        }
        link.act(900.0, ["radio"], dict)
        o = link.w.outage
        check(
            f"{label}: {'counted' if counted else 'not counted'} as a reset, and its next try keeps its time",
            link.reset_mine is counted
            and bool(link.reset_at) is counted
            and ("radio_at" in o) is counted
            and o["radio_tried"] == 900.0
            and o["radio_n"] == 1,
            (link.reset_mine, link.reset_at, o),
        )
    w = U.Watch(U.effective(U.validate({"pace": "steady", "reach": "reboot", "on_wedge": "reboot"})))
    w.outage = {"done": ["radio"], "radio_tried": 700.0, "radio_n": 2, "radio_at": 700.0, "radio_at_was": 100.0}
    w.not_done(700.0, "radio")
    check(
        "  after a real reset, one that did nothing leaves the reboot due from the real one",
        w.outage.get("radio_at") == 100.0 and w.outage["radio_tried"] == 700.0,
        w.outage,
    )
    _saved_switch = (R.power_cycle, R.reset)
    failed = "Switching the chip's power failed (Input/output error)."
    R.power_cycle = lambda *a, **k: (False, failed)
    said_failed = []
    for left in (no_way[0], unplugged[0]):
        R.reset = lambda *a, left=left, **k: left
        actor = U.Actor("wlan1", "none")
        _saved_file, U._file_reset = U._file_reset, lambda *a: None
        try:
            said_failed.append(actor.do("radio"))
        finally:
            U._file_reset = _saved_file
    R.power_cycle, R.reset = _saved_switch
    check(
        "  nor does one whose power switch failed count, and the failure is still said",
        all(R.nothing_done(s) and failed in s for s in said_failed),
        said_failed,
    )
finally:
    U.own_reset, U.SYS_NET = _saved_act

# A missing interface: its own facts say what can be done, and another adapter's errors are not its own.
_saved_miss = (U.SYS_NET, R.SYS, R.MODULES, U.own_reset, U.busy, U.recent_kernel)
_left = {"driver": "aic8800_fdrv", "usb": {"id": "1111:4444", "port": "2-1.2", "product": "Radio"}}
_storage = [("2-1.1", "1111", "3333"), ("2-1.2", "1111", "5555")]
_crash = "999.0 box kernel: aicwf: cmd queue crashed"
_named = "999.0 box kernel: aicwf 2-1.2: cmd queue crashed"
try:
    R.MODULES = _mods_tree()
    theirs = _gone_look(_sys_tree(usb=_storage, interfaces=_wlan0), _left, [_crash])
    R.MODULES = _mods_tree()
    own = _gone_look(_sys_tree(usb=_storage, interfaces=_wlan0), _left, [_named])
    alone = _gone_look(_sys_tree(usb=_storage[1:]), _left, [_crash])
    unknown = _gone_look(_sys_tree(usb=_storage, interfaces=_wlan0), None)
finally:
    U.SYS_NET, R.SYS, R.MODULES, U.own_reset, U.busy, U.recent_kernel = _saved_miss
check(
    "an unnamed driver error is not charged to a missing adapter while another uses the driver",
    theirs["cause"] == "gone" and not theirs["driver_errors"],
    theirs,
)
check(
    "  one naming its USB port is, and so is any with no other adapter on the driver",
    own["cause"] == "radio" and own["driver_errors"] and alone["cause"] == "radio" and alone["driver_errors"],
    (own, alone),
)
check(
    "a missing interface nothing is known of: no radio reset is offered",
    "radio" not in unknown["can"] and "reboot" in unknown["can"] and "radio" in own["can"],
    (unknown["can"], own["can"]),
)

print("\nfailures:", fails)
sys.exit(1 if fails else 0)
