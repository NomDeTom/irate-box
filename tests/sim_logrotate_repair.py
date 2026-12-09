# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The Box doctor's logrotate repair (restore.logrotate_repair): a package conffile restored only when its .deb's
file matches dpkg's md5 (else the --reinstall fallback), the two unpackaged configs regenerated, anything else
moved aside, and /etc/logrotate.conf never moved. A stand-in for dpkg, pkgcache, apt and logrotate.
python3 tests/sim_logrotate_repair.py"""

import hashlib
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from irate_box.root import restore

T = Path(tempfile.mkdtemp(prefix="logrotate-repair-"))
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info}"))
    fails += not cond


FF = b"\xff\xff\xff\xff weekly\n"
GOOD = b"/var/log/packaged.log {\n  weekly\n}\n"
MD5 = hashlib.md5(GOOD).hexdigest()


def R(out="", rc=0):
    return SimpleNamespace(stdout=out, stderr="", returncode=rc)


# Stand in for dpkg, pkgcache and logrotate. The conffile extraction is the part under test's control.
real = {
    "package_of": restore._package_of,
    "installed_version": restore._installed_version,
    "conffile_md5": restore._conffile_md5,
    "file_for_conffile": restore._file_for_conffile,
    "from_package": restore.from_package,
}
restore._installed_version = lambda package: "1.0-1"
restore.run = lambda *c, **k: (
    R("error: /etc/logrotate.conf:1 lines must begin with a keyword\n") if "logrotate" in c else R()
)


def fresh():
    """A conf (valid), a drop-in folder, and a packaged 0xFF conffile in it."""
    conf = T / f"conf-{len(list(T.glob('conf-*')))}"
    conf.write_text("weekly\n")
    directory = T / f"d-{len(list(T.glob('d-*')))}"
    directory.mkdir()
    packaged = directory / "packaged"
    packaged.write_bytes(FF)
    return conf, directory, packaged


# A package conffile restored from its .deb only when the file matches dpkg's md5.
conf, directory, packaged = fresh()
restore._package_of = lambda path: "logrotate" if path == packaged else None
restore._conffile_md5 = lambda path, package: MD5
restore._file_for_conffile = lambda path, package, version, md5: GOOD
lines = restore.logrotate_repair(conf=conf, directory=directory)
check(
    "a packaged conffile is restored when its .deb file matches dpkg's md5",
    packaged.read_bytes() == GOOD and any("restored from logrotate" in line for line in lines),
    (packaged.read_bytes(), lines),
)
check(
    "  the repair's last line is logrotate -d's answer",
    lines[-1].startswith("logrotate -d: error: /etc/logrotate.conf:1"),
    lines[-1],
)

# Its .deb file does not match: the --reinstall fallback runs, not a wrong write.
conf, directory, packaged = fresh()
fallback = []
restore._package_of = lambda path: "logrotate" if path == packaged else None
restore._conffile_md5 = lambda path, package: MD5
restore._file_for_conffile = lambda path, package, version, md5: b"not the packaged file\n"


def fake_from_package(path, package=None):
    fallback.append((str(path), package))
    Path(path).write_bytes(GOOD)


restore.from_package = fake_from_package
lines = restore.logrotate_repair(conf=conf, directory=directory)
check(
    "a .deb that does not match dpkg's md5 falls back to --reinstall, not a wrong write",
    fallback == [(str(packaged), "logrotate")] and packaged.read_bytes() == GOOD,
    (fallback, lines),
)

# The two unpackaged configs are regenerated exactly as their writers write them.
conf, directory, _packaged = fresh()
pages = directory / "irate-box-pages"
monitor = directory / "armbian-hardware-monitor"
pages.write_bytes(FF)
monitor.write_bytes(FF)
restore._package_of = lambda path: None
lines = restore.logrotate_repair(conf=conf, directory=directory)
check(
    "the two unpackaged configs are regenerated as their writers make them",
    pages.read_text() == restore.GENERATED_LOGROTATE["irate-box-pages"]
    and monitor.read_text() == restore.GENERATED_LOGROTATE["armbian-hardware-monitor"],
    (pages.read_text(), monitor.read_text()),
)

# Anything else is moved aside as name.damaged, never deleted.
conf, directory, _packaged = fresh()
strange = directory / "strange"
strange.write_bytes(FF)
restore._package_of = lambda path: None
lines = restore.logrotate_repair(conf=conf, directory=directory)
check(
    "an unknown config is moved aside as name.damaged",
    not strange.exists() and strange.with_name("strange.damaged").read_bytes() == FF,
    lines,
)

# /etc/logrotate.conf is never moved aside, even when it has no package and no generator.
T.joinpath("conf-main").write_bytes(FF)
main = T / "conf-main"
directory = T / "d-main"
directory.mkdir()
restore._package_of = lambda path: None
lines = restore.logrotate_repair(conf=main, directory=directory)
check(
    "the main logrotate.conf is left in place, never moved aside",
    main.exists() and not main.with_name("conf-main.damaged").exists() and any("left in place" in l for l in lines),
    lines,
)

# The command is wired: the CLI module and the wrapper's special case.
check(
    "the console command exists and the wrapper finds it",
    (REPO / "irate_box/root/logrotate_repair.py").is_file() and "logrotate-repair" in (REPO / "irate-box").read_text(),
)

restore._package_of = real["package_of"]
restore._installed_version = real["installed_version"]
restore._conffile_md5 = real["conffile_md5"]
restore._file_for_conffile = real["file_for_conffile"]
restore.from_package = real["from_package"]
print("ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
