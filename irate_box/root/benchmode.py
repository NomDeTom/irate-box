# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 NomDeTom
"""Bench mode: every meshtasticd service on this box is off while a test runs, and back on when it ends.

    sudo irate-box benchmode run [--unit NAME]... -- COMMAND [ARGS...]
    sudo irate-box benchmode status

A test that flashes or drives a radio needs it to itself, and a running meshtasticd holds the radio's port. run stops
the meshtasticd services that are running (meshtasticd.service, any meshtasticd-*.service of the administrator's, and
MUI), or only the ones named, then runs COMMAND as the user who called sudo.

The lock is a flock that COMMAND inherits, so it is held until the last process of the test has ended, and the kernel
drops it however that happens. (sudo closes what it inherits: a "sudo ... &" that outlives the script does not hold it.) A transient unit (irate-box benchmode restore) waits for it and starts what was
running, so a killed test or a closed SSH session still gives the services back. While bench mode is on, a condition
on each unit keeps anything else from starting it. All of it is in /run: after a restart the box is as it was.
"""

import argparse
import fcntl
import json
import os
import pwd
import re
import signal
import subprocess  # Fixed argv, no shell; the test command is the administrator's own. # nosec B404
import sys
import time
from pathlib import Path

from irate_box import notify
from irate_box.msg import M, Refused
from irate_box.root import safeio

RUN = Path(os.environ.get("HUB_BENCH_RUN", "/run/irate-box-bench"))
LOCK = RUN / "lock"
STATE = RUN / "state.json"  # what is owed: there until every service is back
HOLD = RUN / "hold"  # while it exists, the units' condition keeps them from starting
RUNTIME_UNITS = Path(os.environ.get("HUB_RUNTIME_UNITS", "/run/systemd/system"))
DROPIN = "irate-box-bench.conf"
LAUNCHER = Path(__file__).resolve().parents[2] / "irate-box"
PATTERNS = ("meshtasticd.service", "meshtasticd-*.service", "irate-box-mui.service")
UNIT_RE = re.compile(r"(?:meshtasticd(?:-[A-Za-z0-9_.@-]+)?|irate-box-mui)\.service")
RUNNING = ("active", "activating", "reloading")
RESTORE_WAIT = 60


def _run(*cmd, timeout=150, lock=None):
    keep = () if lock is None else (lock,)
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, pass_fds=keep)  # noqa: TID251
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(cmd, 127, "", str(exc))


def _why(done):
    return ((done.stderr or done.stdout).strip().splitlines() or ["no reason given"])[-1][:200]


def _say(message):
    print(message, file=sys.stderr, flush=True)  # the test's own output keeps stdout


def _state():
    try:
        found = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _units():
    """{unit: running} for each meshtasticd service: those loaded, and those only installed."""
    said = _run("systemctl", "list-units", "--all", "--plain", "--no-legend", "--full", *PATTERNS)
    if said.returncode:
        raise Refused(M("bench.no-list", "The box could not list its services: {why}", why=_why(said)))
    rows = [line.split() for line in said.stdout.splitlines()]
    loaded = {row[0]: row[2] in RUNNING for row in rows if len(row) >= 4 and row[1] == "loaded"}
    said = _run("systemctl", "list-unit-files", "--no-legend", "--full", *PATTERNS)
    files = [line.split() for line in said.stdout.splitlines()]
    installed = {row[0]: False for row in files if len(row) >= 2 and not row[1].startswith("masked")}
    return {name: running for name, running in {**installed, **loaded}.items() if UNIT_RE.fullmatch(name)}


def _choose(names):
    loaded = _units()
    if not names:
        return loaded
    wanted = [name if name.endswith(".service") else f"{name}.service" for name in names]
    for name in wanted:
        if name not in loaded:
            raise Refused(M("bench.unknown-unit", "{unit} is not a meshtasticd service on this box.", unit=name))
    return {name: loaded[name] for name in wanted}


def _open_lock():
    safeio.mkdir(RUN, mode=0o755)
    return os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)


def _take_lock():
    fd = _open_lock()
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise Refused(M("bench.busy", "Bench mode is already on. Wait until the other test ends.")) from None
    return fd


def _start_restorer():
    """The unit that waits for the lock. It is started before anything is stopped: without it nothing is changed."""
    name = f"irate-box-bench-restore-{os.getpid()}"
    # Type=notify: systemd-run returns once restore() says it is waiting, and fails if it ends before that.
    how = ("--quiet", "--collect", "--property=Type=notify", "--property=NotifyAccess=all", f"--unit={name}")
    said = _run("systemd-run", *how, str(LAUNCHER), "benchmode", "restore")
    if said.returncode:
        raise Refused(
            M(
                "bench.no-restorer",
                "Nothing was stopped, as the box could not arrange to undo it: {why}",
                why=_why(said),
            )
        )


def _switch_off(units, lock):
    # systemctl holds the lock too: killed in the middle, a stop still under way ends before the services are restored.
    # A run that starts before the last one's services are back takes over what that one still owes.
    owed = _state().get("units") or {}
    units = {**units, **{name: units.get(name, False) or was for name, was in owed.items()}}
    safeio.write(STATE, json.dumps({"pid": os.getpid(), "since": int(time.time()), "units": units}) + "\n", 0o644)
    for name in units:
        safeio.mkdir(RUNTIME_UNITS / f"{name}.d", mode=0o755)
        safeio.write(RUNTIME_UNITS / f"{name}.d" / DROPIN, f"[Unit]\nConditionPathExists=!{HOLD}\n", 0o644)
    safeio.write(HOLD, "", 0o644)
    said = _run("systemctl", "daemon-reload", lock=lock)
    if said.returncode:
        raise Refused(M("bench.no-reload", "systemd could not read the bench mode settings: {why}", why=_why(said)))
    for name in units:
        said = _run("systemctl", "stop", name, lock=lock)
        if said.returncode:
            raise Refused(M("bench.no-stop", "{unit} could not be stopped: {why}", unit=name, why=_why(said)))
    return units


def restore():
    """Wait until no test holds the lock, then put the services back. The state file goes last: no file, all back."""
    fd = _open_lock()
    try:
        notify.ready()
        fcntl.flock(fd, fcntl.LOCK_EX)
        units = _state().get("units") or {}
        HOLD.unlink(missing_ok=True)  # first: from here the services can start, even if the reload below fails
        for name in units:
            folder = RUNTIME_UNITS / f"{name}.d"
            (folder / DROPIN).unlink(missing_ok=True)
            try:
                folder.rmdir()
            except OSError:
                pass  # someone else's drop-in is in there, or the folder has gone
        failed = 0
        if units:
            _run("systemctl", "daemon-reload")
        for name in [name for name, was_running in units.items() if was_running]:
            said = _run("systemctl", "start", name)
            if said.returncode:
                failed += 1
                _say(M("bench.no-start", "{unit} could not be started again: {why}", unit=name, why=_why(said)))
        STATE.unlink(missing_ok=True)
        return 1 if failed else 0
    finally:
        os.close(fd)


def _caller():
    """subprocess arguments that run the test as the user who called sudo; none for root's own shell."""
    uid = os.environ.get("SUDO_UID")
    if os.geteuid() != 0 or uid in (None, "0"):
        return {}
    try:
        who = pwd.getpwuid(int(uid))
    except (KeyError, ValueError, OverflowError):
        raise Refused(M("bench.no-caller", "The box could not tell which user to run the test as.")) from None
    return {
        "user": who.pw_uid,
        "group": who.pw_gid,
        "extra_groups": os.getgrouplist(who.pw_name, who.pw_gid),
        "env": {**os.environ, "HOME": who.pw_dir, "USER": who.pw_name, "LOGNAME": who.pw_name},
    }


class _Signals:
    """What would end the wrapper ends the test instead, or keeps it from starting. The services are never left half off."""

    def __init__(self):
        self.child, self.got = None, None
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(number, self._take)

    def _take(self, number, _frame):
        if self.child is None:
            self.got = number
        elif number != signal.SIGINT:  # Ctrl+C reaches the test by itself, through the terminal
            self.child.send_signal(number)


def _test(command, lock, signals):
    """Run the test holding the lock. Its exit code, as a shell gives it."""
    who = _caller()
    if signals.got:
        return 128 + signals.got
    try:
        child = subprocess.Popen(command, pass_fds=(lock,), **who)  # noqa: TID251
    except OSError as exc:
        raise Refused(M("bench.no-command", "The test could not be started: {why}", why=str(exc))) from None
    signals.child = child
    if signals.got:
        child.send_signal(signals.got)
    code = child.wait()
    return 128 - code if code < 0 else code


def _wait_restored(units):
    for _ in range(RESTORE_WAIT * 5):
        if not STATE.exists():
            break
        time.sleep(0.2)
    else:
        _say(M("bench.still-on", "Bench mode is still on. A process that the test started still holds the lock."))
        return
    now = _units()
    for name in [name for name, was_running in units.items() if was_running]:
        if now.get(name):
            _say(M("bench.back", "{unit} is running again.", unit=name))
        else:
            _say(M("bench.not-back", "{unit} is not running. Read its log with this command:", unit=name))
            _say(f"  journalctl -u {name} -n 50")


def bench(command, names=()):
    """Run command with the meshtasticd services off. Returns its exit code."""
    lock = _take_lock()
    signals = _Signals()
    units = {}
    try:
        units = _choose(names)
        _start_restorer()
        units = _switch_off(units, lock)
        for name in [name for name, was_running in units.items() if was_running]:
            _say(M("bench.stopped", "{unit} is stopped for the test.", unit=name))
        return _test(command, lock, signals)
    finally:
        # Closed, not unlocked: LOCK_UN would drop it for the test's processes too.
        os.close(lock)
        if STATE.exists():
            _wait_restored(units)


def status():
    found = _state()
    return {"on": bool(found), **found}


def main(argv):
    parser = argparse.ArgumentParser(prog="irate-box benchmode", description="Keep meshtasticd off while a test runs.")
    what = parser.add_subparsers(dest="what", required=True)
    run = what.add_parser("run", help="stop the meshtasticd services, run a command, start them again")
    run.add_argument("--unit", action="append", default=[], help="only this service (may be repeated)")
    run.add_argument("command", nargs=argparse.REMAINDER, help="-- COMMAND [ARGS...]")
    what.add_parser("status", help="whether bench mode is on, and for which services")
    what.add_parser("restore", help="wait for the lock, then start the services (run by the box itself)")
    options = parser.parse_args(argv)
    if options.what == "status":
        print(json.dumps(status(), indent=1, sort_keys=True))
        return 0
    try:
        if options.what == "restore":
            return restore()
        command = options.command[1:] if options.command[:1] == ["--"] else options.command
        if not command:
            parser.error("name the command to run, after --")
        return bench(command, options.unit)
    except PermissionError:
        _say(M("bench.root", "Bench mode needs root. Run the same command with sudo."))
    except Refused as exc:
        _say(exc)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
