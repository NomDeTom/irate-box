# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""Bench mode (root/benchmode.py) with real processes and a real lock; systemctl and systemd-run are stand-ins that
keep each unit's state in a file. Changes nothing on the machine. python3 tests/sim_benchmode.py"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
T = Path(tempfile.mkdtemp(prefix="benchmode-"))
BIN, UNITS, RUNTIME, RUN = T / "bin", T / "units", T / "system", T / "run"
for folder in (BIN, UNITS, RUNTIME, T / "unloaded"):
    folder.mkdir()
# start honours the drop-in's condition, as systemd does: a unit whose condition fails is skipped, without an error.
(BIN / "systemctl").write_text(f"""#!/bin/sh
echo "$*" >> {T}/calls
verb=$1; for unit; do :; done
case $verb in
list-units) for f in {UNITS}/*; do echo "$(basename "$f") loaded $(cat "$f") x A service"; done ;;
list-unit-files) for f in {UNITS}/* {T}/unloaded/*; do [ -e "$f" ] && echo "$(basename "$f") disabled enabled"; done ;;
daemon-reload) [ ! -e {T}/no-reload ] || exit 1
  rm -rf {T}/loaded; cp -r {RUNTIME} {T}/loaded ;;
stop) [ -e {T}/slow ] && [ $unit = meshtasticd-sfpp.service ] && {{ touch {T}/stopping; sleep 2; }}
  [ -e {T}/stuck ] && {{ echo "Job timed out" >&2; exit 1; }}; echo inactive > {UNITS}/$unit ;;
start) c={T}/loaded/$unit.d/irate-box-bench.conf
  [ -e "$c" ] && [ -e "$(sed -n 's/^ConditionPathExists=!//p' "$c")" ] || echo active > {UNITS}/$unit ;;
esac
""")
(BIN / "systemd-run").write_text(f"""#!/bin/sh
[ -e {T}/no-restorer ] && {{ echo "no bus" >&2; exit 1; }}
notify=
case "$*" in *Type=notify*) notify=1 ;; esac
while case $1 in --*) true ;; *) false ;; esac; do shift; done
[ -e {T}/dead-restorer ] && set -- false
[ -n "$notify" ] || {{ setsid "$@" > {T}/restorer.log 2>&1 < /dev/null & exit 0; }}
exec python3 {BIN}/notify "$@"
""")
# As systemd does for Type=notify: start the unit, and return once it says READY=1, or fail if it ends before that.
(BIN / "notify").write_text(f"""import os, socket, subprocess, sys, tempfile
where = os.path.join(tempfile.mkdtemp(dir={str(T)!r}), "notify")
box = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM); box.bind(where); box.settimeout(0.1)
log = open({str(T / "restorer.log")!r}, "w")
unit = subprocess.Popen(sys.argv[1:], env=dict(os.environ, NOTIFY_SOCKET=where), stdin=subprocess.DEVNULL,
                        stdout=log, stderr=log, start_new_session=True)
while True:
    try:
        sys.exit(0 if b"READY=1" in box.recv(100) else 1)
    except TimeoutError:
        if unit.poll() is not None:
            sys.exit("the unit ended")
""")
for tool in BIN.iterdir():
    tool.chmod(0o755)
ENV = {
    **os.environ,
    "PATH": f"{BIN}:{os.environ['PATH']}",
    "HUB_BENCH_RUN": str(RUN),
    "HUB_RUNTIME_UNITS": str(RUNTIME),
}
ENV.pop("SUDO_UID", None)
SFPP, PLAIN, MUI = "meshtasticd-sfpp.service", "meshtasticd.service", "irate-box-mui.service"
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info!r}"))
    fails += not cond


def reset():
    for unit, state in ((SFPP, "active"), (PLAIN, "inactive"), (MUI, "inactive")):
        (UNITS / unit).write_text(state + "\n")
    (T / "calls").write_text("")


def state(unit):
    return (UNITS / unit).read_text().strip()


def start(*args):
    return subprocess.Popen(
        [str(REPO / "irate-box"), "benchmode", *args],
        env=ENV,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def bench(*args):
    process = start(*args)
    out, err = process.communicate(timeout=60)
    return process.returncode, out, err


def until(what, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if what():
            return True
        time.sleep(0.05)
    return False


def status():
    return json.loads(bench("status")[1])


def clean():
    return not (RUN / "state.json").exists() and not list(RUNTIME.iterdir())


reset()
check("bench mode is off to begin with", status() == {"on": False}, status())
code, out, err = bench("run", "--", "sh", "-c", f"cat {UNITS}/{SFPP}; exit 7")
check("the service is off while the test runs", out == "inactive\n", (out, err))
check("the test's exit code is passed on", code == 7, code)
check("the service runs again afterwards", state(SFPP) == "active" and "is running again" in err, err)
check("a service that was off stays off", state(PLAIN) == "inactive" and state(MUI) == "inactive")
check("nothing is left behind", clean(), list(T.rglob("*")))

reset()
test = start("run", "--", "sh", "-c", f"touch {T}/on; while [ -e {T}/on ]; do sleep 0.1; done")
check("the test starts", until(lambda: (T / "on").exists()))
found = status()
check("status names the services", found["on"] and found["units"] == {SFPP: True, PLAIN: False, MUI: False}, found)
subprocess.run([str(BIN / "systemctl"), "start", SFPP], check=True)
subprocess.run([str(BIN / "systemctl"), "start", PLAIN], check=True)
check("nothing else can start them meanwhile", state(SFPP) == state(PLAIN) == "inactive")
code, _, err = bench("run", "--", "true")
check("a second test is refused", code == 1 and "already on" in err, (code, err))
check("the refused test changed nothing", state(SFPP) == "inactive" and test.poll() is None)
test.send_signal(signal.SIGKILL)
test.wait(timeout=10)  # not communicate(): the test still holds the wrapper's output open
time.sleep(0.5)
check(
    "if only the wrapper is killed, the test keeps the lock",
    state(SFPP) == "inactive" and (RUN / "state.json").exists(),
)
(T / "on").unlink()
check("the service returns when the test itself ends", until(lambda: state(SFPP) == "active" and clean()))

reset()
test = start("run", "--", "sleep", "30")
check("a long test starts", until(lambda: state(SFPP) == "inactive" and "stop " + SFPP in (T / "calls").read_text()))
time.sleep(0.5)
test.send_signal(signal.SIGTERM)
test.communicate(timeout=20)
check("stopping the wrapper stops the test", test.returncode == 128 + signal.SIGTERM, test.returncode)
check("and the service returns", state(SFPP) == "active" and clean())

reset()
(UNITS / PLAIN).write_text("active\n")
code, out, err = bench("run", "--unit", "meshtasticd-sfpp", "--", "cat", str(UNITS / PLAIN), str(UNITS / SFPP))
check("only the named service is stopped", out == "active\ninactive\n", (out, err))
code, _, err = bench("run", "--unit", "ssh", "--", "true")
check("a service that is not meshtasticd is refused", code == 1 and "ssh.service is not" in err, err)

reset()
(T / "no-restorer").touch()
code, out, err = bench("run", "--", "echo", "ran")
check("with no way to undo it, nothing is stopped", code == 1 and not out and state(SFPP) == "active" and clean(), err)
(T / "no-restorer").unlink()
(T / "stuck").touch()
code, out, err = bench("run", "--", "echo", "ran")
check("if a service does not stop, the test does not run", code == 1 and not out and "Job timed out" in err, (out, err))
check("and bench mode is off again", clean() and state(SFPP) == "active")
(T / "stuck").unlink()
code, _, err = bench("run", "--", "/no/such/test")
check("a test that cannot start gives the service back", code == 1 and state(SFPP) == "active" and clean(), err)


reset()
(T / "dead-restorer").touch()
code, out, err = bench("run", "--", "echo", "ran")
check(
    "if the undo ends at once, nothing is stopped", code == 1 and not out and state(SFPP) == "active" and clean(), err
)
(T / "dead-restorer").unlink()

for number, what in ((signal.SIGTERM, "stopped"), (signal.SIGKILL, "killed")):
    reset()
    (T / "slow").touch()
    test = start("run", "--", "touch", str(T / "ran"))
    check(f"{what} while a service is stopping: it got that far", until(lambda: (T / "stopping").exists()))
    test.send_signal(number)
    test.wait(timeout=20)
    check(
        f"{what} while a service is stopping: the service returns", until(lambda: clean() and state(SFPP) == "active")
    )
    time.sleep(2.5)  # a stop that was still under way has ended by now
    check(f"{what} while a service is stopping: it stays on", state(SFPP) == "active", state(SFPP))
    check(f"{what} while a service is stopping: the test never ran", not (T / "ran").exists())
    (T / "slow").unlink()
    (T / "stopping").unlink()

reset()
(T / "unloaded" / "meshtasticd-spare.service").touch()
code, out, err = bench("run", "--", "ls", str(RUNTIME))
check("a service that is installed but not loaded is held off too", "meshtasticd-spare.service.d" in out, out)
(T / "unloaded" / "meshtasticd-spare.service").unlink()

reset()
code, out, err = bench("run", "--", "touch", str(T / "no-reload"))
check(
    "the service returns even if systemd cannot reload",
    state(SFPP) == "active",
    (err, (T / "restorer.log").read_text()),
)
(T / "no-reload").unlink()

reset()
(UNITS / SFPP).write_text("inactive\n")
RUN.mkdir(exist_ok=True)
(RUN / "state.json").write_text(json.dumps({"units": {SFPP: True}}))
code, out, err = bench("run", "--", "true")
check("a test takes over what the last one still owed", state(SFPP) == "active" and clean(), err)

folder = RUNTIME / f"{SFPP}.d"
folder.mkdir()
(folder / "own.conf").write_text("[Service]\n")
reset()
bench("run", "--", "true")
check("someone else's drop-in is left alone", [f.name for f in folder.iterdir()] == ["own.conf"])

sys.path.insert(0, str(REPO))
from irate_box.msg import Refused
from irate_box.root import benchmode

os.geteuid = lambda: 0
os.environ["SUDO_UID"] = str(os.getuid())
who = benchmode._caller()
check(
    "under sudo the test runs as the caller", who.get("user") == os.getuid() and os.getgid() in who["extra_groups"], who
)
for bad in ("nobody-here", "4294960000"):
    os.environ["SUDO_UID"] = bad
    try:
        said = benchmode._caller()
    except Refused as exc:
        said = exc.message["id"]
    check(f"a caller that is not known ({bad}) is never run as root", said == "bench.no-caller", said)
del os.environ["SUDO_UID"]
check("root's own shell runs it as root", benchmode._caller() == {})

print(f"failures: {fails}")
sys.exit(1 if fails else 0)
