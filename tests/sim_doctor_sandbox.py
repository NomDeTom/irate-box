# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The Box doctor in its own unit's sandbox (ProtectSystem=strict), where every filesystem reads as read-only: that is
not a card that failed, nor a web server that rejects its configuration. Offline: a made /proc, and nginx's own words
from a Pi. python3 tests/sim_doctor_sandbox.py"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
T = Path(tempfile.mkdtemp(prefix="doctorsandbox-"))
PROC = T / "proc"
os.environ.update(HUB_PROC=str(PROC), HUB_ETC_DIR=str(T / "etc"), HUB_STATE_DIR=str(T / "state"))
(PROC / "1").mkdir(parents=True)
sys.path.insert(0, str(REPO))
from irate_box.root import health

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info}"))
    fails += not cond


def mounts(own, box):
    (PROC / "mounts").write_text(f"/dev/mmcblk0p2 / ext4 {own},noatime,commit=60 0 0\n")
    (PROC / "1" / "mounts").unlink(missing_ok=True)
    if box:
        (PROC / "1" / "mounts").write_text(f"/dev/mmcblk0p2 / ext4 {box},noatime,commit=60 0 0\n")


mounts("ro", "rw")
check("the doctor's own read-only view is not the box's", not health._root_read_only())
mounts("ro", "ro")
check("a system that did fall back to read-only is still found", health._root_read_only())
mounts("rw", "ro")
check("and is found by the box's view, whatever the doctor's own says", health._root_read_only())
mounts("ro", None)
check("without the box's view, the doctor's own is used", health._root_read_only())

SYNTAX = "nginx: the configuration file /etc/nginx/nginx.conf syntax is ok\n"
FAILED = "nginx: configuration file /etc/nginx/nginx.conf test failed\n"
STAMP = "2026/12/30 03:54:47 [emerg] 260571#260571: "
READ_ONLY = STAMP + 'open() "/var/log/nginx/error.log" failed (30: Read-only file system)\n'
MISSING = STAMP + 'open() "/srv/logs/own.log" failed (2: No such file or directory)\n'
UNKNOWN = STAMP + 'unknown directive "lisen" in /etc/nginx/conf.d/own.conf:3\n'

health.shutil.which = lambda name: f"/usr/sbin/{name}"


def web(said, code=1):
    health.run = lambda *cmd, **_kw: subprocess.CompletedProcess(cmd, code, "", said)
    return health.check_web()[0]


mounts("ro", "rw")
f = web(SYNTAX + READ_ONLY + FAILED)
check("a log that only the doctor cannot write to is not a rejected configuration", f["status"] == "ok", f)
f = web(UNKNOWN + FAILED)
check("a mistake in the configuration is a problem", f["status"] == "problem" and "lisen" in f["evidence"][0], f)
f = web(SYNTAX + MISSING + FAILED)
check("a log in a folder that is not there is a problem", f["status"] == "problem", f)
f = web(SYNTAX + READ_ONLY + MISSING + FAILED)
check("and is one beside a log that the doctor cannot write to", f["status"] == "problem", f)
f = web(READ_ONLY + FAILED)
check("without nginx's word on the syntax, a failed test is a problem", f["status"] == "problem", f)
f = web(SYNTAX + FAILED)
check("a failed test that gives no reason is a problem", f["status"] == "problem", f)
check("a test that passes is ok", web(SYNTAX, 0)["status"] == "ok")
mounts("ro", "ro")
f = web(SYNTAX + READ_ONLY + FAILED)
check("on a system that is read-only, nginx's failure is a problem", f["status"] == "problem", f)

print(f"failures: {fails}")
sys.exit(1 if fails else 0)
