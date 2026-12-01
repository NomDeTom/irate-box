#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The OS's packages by kind, and the board's own packages held.

The hub updates the OS's packages through its root helper and apt; it cannot update the image (a new
release is a new card). Three kinds, each with its own choice:

  security   Debian's security archive and the fixes a point release folds in (as before, #176)
  os         Debian's other waiting updates
  board      the kernel, device tree, bootloader, board package and firmware, from the board's maker

The board's packages are held with `apt-mark hold` when irate-box installs, so neither a security
update nor unattended-upgrades swaps the kernel by surprise. The kernel's headers are one of them:
DKMS builds every driver against the running kernel, so the headers move only with the kernel. What
this module held is recorded in /etc/hub/board-holds.json, so uninstall.sh releases it and a later
update holds it again. A board update is fetched into a pool of its own
(/var/cache/irate-box/board), the installed version kept beside it, so the update is ready offline
and the old kernel is there to go back to. A board update that moves the kernel takes its headers in
the same apt transaction.

  irate-box osupdates hold-board       hold the board's packages now, and record them
  irate-box osupdates release-board    let them move again (uninstall.sh's)
  irate-box osupdates kinds            what waits, by kind

Read only unless a command says otherwise. Stdlib only.
"""

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from irate_box.finding import action, finding
from irate_box.msg import M, Refused, render, sentences
from irate_box.root import aptram, safeio

ETC = Path(os.environ.get("HUB_ETC_DIR", "/etc/hub"))
STATE = Path(os.environ.get("HUB_STATE_DIR", "/var/lib/hub"))
CONTROL = STATE / "control"
HOLDS = Path(os.environ.get("HUB_BOARD_HOLDS", ETC / "board-holds.json"))
POOL = Path(os.environ.get("HUB_BOARD_POOL", "/var/cache/irate-box/board"))
APT_ARCHIVES = Path(os.environ.get("HUB_APT_ARCHIVES", "/var/cache/apt/archives"))
BOARD_KEEP = 2  # the version installed and the one before it, as a toolkit keeps
APT_ENV = {"DEBIAN_FRONTEND": "noninteractive", "APT_LISTCHANGES_FRONTEND": "none", "LC_ALL": "C"}

# The board's own packages, by what they are. The kernel's headers move with it: DKMS builds every driver
# against the running kernel, so holding the kernel alone lets unattended-upgrades take the headers away.
# The names are each distribution's own: Armbian's (and mPWRD-OS's) linux-image-<branch>-<family>,
# Raspberry Pi OS 12's linux-image-rpi-* and versioned linux-image-6.x, Raspberry Pi OS 11's
# raspberrypi-kernel, and Debian's linux-image-<version> and -<arch> metapackage.
BOARD = (
    ("kernel", re.compile(r"^(?:linux-image-|raspberrypi-kernel$)")),
    ("headers", re.compile(r"^(?:linux-headers-|raspberrypi-kernel-headers$)")),
    ("device tree", re.compile(r"^linux-dtb-")),
    (
        "bootloader",
        re.compile(r"^(?:linux-u-boot-.+|u-boot-(?!tools$|common$|menuconfig$).+|raspberrypi-bootloader.*)$"),
    ),
    ("board package", re.compile(r"^armbian-bsp")),
    ("firmware", re.compile(r"^(?:armbian-firmware|linux-firmware|firmware-|raspi-firmware)")),
)
KINDS = ("security", "os", "board")
KERNELS = Path(os.environ.get("HUB_KERNEL_MODULES", "/lib/modules"))


def run(*cmd, timeout=120):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)  # noqa: TID251


def _read(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, path)


def _kind(package):
    for kind, pattern in BOARD:
        if pattern.match(package):
            return kind
    return None


def _board(name):
    return _kind(name) is not None


def holds():
    """The board packages this module holds, as a set of names."""
    data = _read(HOLDS, {})
    return set(data.get("packages") or []) if isinstance(data, dict) else set()


def holding_on():
    """Whether the administrator's setting is to hold the board's packages (on unless turned off)."""
    from irate_box.root import recommended

    return recommended.chosen().get("board-hold", "on") != "off"


def set_holding(on):
    """Turn holding on or off, and release only what this module held when it goes off."""
    from irate_box.root import recommended

    recommended.record("board-hold", "on" if on else "off")
    return hold_board() if on else release_board()


def showhold():
    """The packages apt holds now, by name."""
    try:
        out = run("apt-mark", "showhold", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return set()
    return {line.split(":")[0].strip() for line in out.stdout.splitlines() if line.strip()}


def _record(packages, *, keep_fetched=None):
    data = _read(HOLDS, {})
    if not isinstance(data, dict):
        data = {}
    data["packages"] = sorted(set(packages))
    data["at"] = time.time()
    if keep_fetched is not None:
        data["fetched"] = keep_fetched
    _write(HOLDS, data)


def _apt_mark(verb, packages):
    packages = [p for p in packages if p]
    if not packages:
        return 0
    out = run("apt-mark", verb, *packages, timeout=120)
    return out.returncode


def installed_versions():
    """{package: version} for the installed packages."""
    out = run("dpkg-query", "-W", "-f", "${Package}\t${Version}\t${Status}\n", timeout=120)
    if out.returncode != 0:
        raise OSError((out.stderr or out.stdout or "dpkg-query failed").strip()[-200:])
    found = {}
    for line in out.stdout.splitlines():
        name, _, rest = line.partition("\t")
        version, _, status = rest.partition("\t")
        if name and "install ok installed" in status:
            found[name.split(":")[0]] = version
    return found


def installed_board():
    """{package: version} for the board's packages that are installed."""
    try:
        return {name: version for name, version in installed_versions().items() if _board(name)}
    except OSError:
        return {}


def running_release():
    """The kernel the box runs: the release whose headers DKMS builds a driver against."""
    return os.environ.get("HUB_KERNEL_RELEASE") or os.uname().release


def headers_present(release=None):
    """Whether the running kernel has its headers, at /lib/modules/<release>/build (DKMS's own test)."""
    release = release or running_release()
    try:
        return (KERNELS / release / "build").exists()
    except OSError:
        return False


def installed_header_packages():
    """{package: version} for the installed packages that carry a kernel's headers."""
    try:
        return {name: version for name, version in installed_versions().items() if _kind(name) == "headers"}
    except OSError:
        return {}


def _package_releases(package):
    """The kernel releases a headers package carries, from the files dpkg says it owns."""
    releases = set()
    try:
        out = run("dpkg", "-L", package, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return releases
    if out.returncode != 0:
        return releases
    for line in out.stdout.splitlines():
        m = re.fullmatch(r"/usr/src/linux-headers-([^/]+)", line)
        if m:
            releases.add(m[1])
        m = re.fullmatch(r"/(?:usr/)?lib/modules/([^/]+)/build", line)
        if m:
            releases.add(m[1])
    return releases


def _deb_fields(deb):
    """The control fields of a .deb, or None when it cannot be read."""
    try:
        out = run("dpkg-deb", "-f", str(deb), "Package", "Version", "Provides", "Description", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    fields = {}
    for line in out.stdout.splitlines():
        key, _, value = line.partition(":")
        if key.strip():
            fields[key.strip()] = value.strip()
    return fields


def _fields_are_for(fields, release):
    """Whether a package's control fields say it carries this kernel's headers. Armbian and newer Debian
    provide linux-headers (= <release>) and say the release in the description; Raspberry Pi OS's versioned
    package says it in its name; Raspberry Pi OS 11's name does not, and its kernel package's version is the test."""
    name = fields.get("Package", "")
    if name == f"linux-headers-{release}":
        return True
    for item in fields.get("Provides", "").split(","):
        m = re.fullmatch(r"\s*linux-headers\s*\(=\s*(.+?)\s*\)\s*", item)
        if m and m[1] == release:
            return True
    return re.search(rf"(?<![\w.+-]){re.escape(release)}(?![\w.+-])", fields.get("Description", "")) is not None


def show_versions(package):
    """[(version, fields)] for every version of a package apt's lists know, newest first."""
    out = run("apt-cache", "show", package, timeout=120)
    found = []
    for stanza in out.stdout.split("\n\n"):
        fields = {}
        for line in stanza.splitlines():
            if not line or line[0] in " \t":
                continue
            key, _, value = line.partition(":")
            if key.strip():
                fields[key.strip()] = value.strip()
        if fields.get("Version"):
            found.append((fields["Version"], fields))
    return found


def _archive_version(package, release):
    """The version of a package apt's lists say carries this kernel's headers, or None."""
    try:
        for version, fields in show_versions(package):
            if _fields_are_for(fields, release):
                return version
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _local_headers_deb(release):
    """(package, version, path) for a headers .deb already on the box that carries this kernel's headers:
    the board's pool first, then apt's archive cache."""
    for directory in (POOL, APT_ARCHIVES):
        try:
            debs = sorted(directory.glob("*.deb"))
        except OSError:
            continue
        for deb in debs:
            name = deb.name.split("_")[0]
            if _kind(name) != "headers":
                continue
            fields = _deb_fields(deb)
            if fields and _fields_are_for(fields, release):
                return fields.get("Package") or name, fields.get("Version"), deb
    return None


def headers_target(release=None):
    """(package, version, .deb or None) for the headers of a kernel release: a .deb on the box, else the
    version the package lists say, else Raspberry Pi OS 11's, whose headers share its kernel's version.
    None when the box and its packages have no headers for that kernel."""
    release = release or running_release()
    local = _local_headers_deb(release)
    if local:
        return local
    installed = installed_header_packages()
    candidates = [f"linux-headers-{release}", *sorted(installed), "raspberrypi-kernel-headers"]
    seen = set()
    for name in candidates:
        if name in seen:
            continue
        seen.add(name)
        version = _archive_version(name, release)
        if version:
            return name, version, None
    if "raspberrypi-kernel" in installed:
        return "raspberrypi-kernel-headers", installed["raspberrypi-kernel"], None
    return None


def _dkms_in_use():
    """Whether DKMS has a module built here, or a toolkit that builds with it is installed. Without either, a
    box that runs no out-of-tree driver has no headers and that is normal, not a fault."""
    try:
        said = run("dkms", "status", timeout=120)
        if said.returncode == 0 and said.stdout.strip():
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        from irate_box.root import kits

        for kit in kits.installed_state():
            man = kits.manifest(kit) or {}
            for package in man.get("packages", []):
                name = package.get("name") if isinstance(package, dict) else None
                if isinstance(name, str) and name.split(":")[0] == "dkms":
                    return True
    except (OSError, ValueError, TypeError, KeyError, ImportError):
        pass
    return False


def headers_finding():
    """The Updates doctor's finding when the running kernel has no headers for DKMS: absent, or a package
    for another kernel (the in-place replacement Armbian's and mPWRD-OS's headers do). Empty when fine.
    partswatch's kernel-dkms check is the other half: a newer kernel whose driver did not build."""
    release = running_release()
    if headers_present(release):
        return []
    installed = installed_header_packages()
    carried = {}
    for name in sorted(installed):
        releases = _package_releases(name)
        if releases:
            carried[name] = sorted(releases)
    if carried:
        other = sorted({r for releases in carried.values() for r in releases} - {release})
        summary = M(
            "osupdates.headers.mismatch",
            "The headers installed are for {other}, not the running kernel {release}, so a driver cannot be built "
            "or rebuilt for it.",
            other=", ".join(other) or "another kernel",
            release=release,
        )
        evidence = [f"{name} {installed[name]}: {', '.join(releases)}" for name, releases in carried.items()]
    else:
        if not _dkms_in_use():
            return []
        summary = M(
            "osupdates.headers.missing",
            "The running kernel {release} has no headers, so a driver cannot be built or rebuilt for it.",
            release=release,
        )
        evidence = [f"no headers package owns /lib/modules/{release}/build"]
    return [
        finding(
            "kernel-headers",
            M("osupdates.headers.title", "The kernel's headers"),
            "problem",
            summary,
            M(
                "osupdates.headers.why",
                "DKMS builds every driver against the running kernel's headers. Without them a driver, such as the "
                "WiFi adapter's, cannot be rebuilt after an update.",
            ),
            M(
                "osupdates.headers.fix",
                "Put back the headers for the running kernel and hold them, so a board update moves them with the "
                "kernel.",
            ),
            notes=[
                M(
                    "osupdates.headers.note",
                    "The Updates doctor's driver check is the other half: a newer kernel whose driver did not build.",
                )
            ],
            evidence=evidence,
            release=release,
            actions=[
                action(
                    "headers-repair",
                    M("osupdates.headers.repair", "Put back the headers for {release}", release=release),
                    M(
                        "osupdates.headers.repair.confirm",
                        "This installs the headers that match the running kernel and holds them with it.",
                    ),
                )
            ],
        )
    ]


def repair_headers(log_path=None):
    """Put back the headers that match the running kernel and hold them with it. The .deb comes from the
    board's pool, apt's archive cache, or the archive; an administrator's own hold is kept and not recorded."""
    release = running_release()
    if headers_present(release):
        if holding_on():
            hold_board()
        return M("osupdates.headers.present", "The running kernel {release} has its headers already.", release=release)
    target = headers_target(release)
    if not target:
        raise Refused(
            M(
                "osupdates.headers.no-source",
                "No .deb on this box and no version in its packages has the headers for the running kernel {release}.",
                release=release,
            )
        )
    name, version, deb = target
    was_held = name in showhold()
    if was_held:
        _apt_mark("unhold", [name])
    try:
        if deb:
            argv = ["dpkg", "-i", str(deb)]
            out = run(*argv, timeout=600)
        else:
            argv = ["apt-get", "install", "-y", "--allow-downgrades", "--no-remove", f"{name}={version}"]
            out = _apt(argv, 900)
    finally:
        if was_held:
            _apt_mark("hold", [name])
    if log_path:
        with safeio.open_new(log_path) as log:
            _log_write(log, "$ " + " ".join(argv) + "\n\n")
            _log_write(log, (out.stdout or "") + (out.stderr or "") + "\n")
    if not headers_present(release):
        raise Refused(
            M(
                "osupdates.headers.repair.failed",
                "The headers for the running kernel {release} were not put back. apt stopped with exit code {code}.",
                release=release,
                code=out.returncode,
            )
        )
    if holding_on():
        hold_board()
    return M(
        "osupdates.headers.repaired",
        "The box put back the headers for the running kernel {release} and holds them with the kernel.",
        release=release,
    )


def hold_board():
    """Hold the board's packages this module did not find held already, and record only those, so a security
    update cannot swap the kernel by surprise and an administrator's own hold stays their own."""
    if not holding_on():
        return M(
            "osupdates.hold.off",
            "Holding the board's packages is off. They move with the board's repository.",
        )
    # An older rule held u-boot-tools, Debian's userspace tool, as a bootloader. Release a hold
    # this module recorded that is not a board package now.
    wrong = sorted(p for p in holds() if not _board(p))
    if wrong:
        _apt_mark("unhold", wrong)
        _record(set(holds()) - set(wrong))
    board = installed_board()
    if not board:
        return M("osupdates.hold.none", "This box runs none of a board's own packages, so there is nothing to hold.")
    already = showhold()
    new = sorted(set(board) - already)
    if not new:
        return M("osupdates.hold.already", "The board's own packages are held already.")
    if _apt_mark("hold", new):
        raise Refused(M("osupdates.hold.failed", "apt-mark could not hold the board's packages."))
    _record(set(holds()) | set(new))
    return M(
        "osupdates.hold.held",
        {
            "one": "The box holds {n} of the board's own package, so no update swaps the kernel by surprise.",
            "other": "The box holds {n} of the board's own packages, so no update swaps the kernel by surprise.",
        },
        n=len(new),
    )


def release_board():
    """Let the held board packages move again. Idempotent."""
    held = holds()
    if not held:
        return M("osupdates.release.none", "The box holds none of the board's own packages.")
    _apt_mark("unhold", held)
    try:
        HOLDS.unlink()
    except OSError:
        pass
    return M(
        "osupdates.release.released",
        {
            "one": "The box released {n} of the board's own package.",
            "other": "The box released {n} of the board's own packages.",
        },
        n=len(held),
    )


def kinds(simulated=""):
    """What waits, by kind: {security, os, board, other}, each a list of {package, version, origin}."""
    from irate_box.root import security

    every = security.pending_updates(simulated)
    secure = set(security.pending_security(simulated))
    out = {kind: [] for kind in (*KINDS, "other")}
    for item in every:
        if _board(item["package"]):
            out["board"].append(item)
        elif item["package"] in secure:
            out["security"].append(item)
        elif "Debian" in (item.get("origin") or "") and "Debian-Security" not in (item.get("origin") or ""):
            out["os"].append(item)
        else:
            out["other"].append(item)
    return out


def _simulated():
    with aptram.argv(["apt-get", "-s", "-o", "Debug::NoLocking=1", "upgrade"]) as full:
        return run(*full, timeout=180).stdout


def waiting(kind, simulated=None):
    return kinds(simulated if simulated is not None else _simulated())[kind]


def _deb_of(package, version):
    return any(APT_ARCHIVES.glob(f"{package}_{version}_*.deb"))


def fetched(kind, items):
    """How many of the waiting updates are already downloaded: in apt's archives for os, in the board pool for board."""
    if kind == "board":
        return sum(1 for item in items if any(POOL.glob(f"{item['package']}_{item['version']}_*.deb")))
    return sum(1 for item in items if _deb_of(item["package"], item["version"]))


def _apt(argv, timeout, cwd=None):
    with aptram.argv(argv) as full:
        return subprocess.run(  # noqa: TID251
            full,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            env=dict(os.environ, **APT_ENV),
            timeout=timeout,
            cwd=cwd,
        )


def _log_write(log, text):
    log.write(text)
    log.flush()


def _headers_counterpart(package):
    """The headers package that belongs to a kernel package: Armbian's and Debian's same suffix, or Raspberry
    Pi OS 11's own name. None for a package that is not a kernel."""
    if package == "raspberrypi-kernel":
        return "raspberrypi-kernel-headers"
    if package.startswith("linux-image-"):
        return "linux-headers-" + package[len("linux-image-") :]
    return None


def _known_package(name):
    """Whether this box's package lists have a package by that name."""
    try:
        out = run("apt-cache", "show", "--no-all-versions", name, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0 and bool(out.stdout.strip())


def _kernel_counterpart(headers):
    """The kernel package a headers package belongs to, or None."""
    if headers == "raspberrypi-kernel-headers":
        return "raspberrypi-kernel"
    if headers.startswith("linux-headers-"):
        return "linux-image-" + headers[len("linux-headers-") :]
    return None


def _with_headers(packages):
    """The packages to move together, with each moving kernel's headers beside it. A headers package that is
    held may not appear in apt's list of what waits; naming it here keeps the two in one transaction. A kernel
    the administrator froze outside irate-box does not move, so its headers are not added either."""
    out = list(dict.fromkeys(packages))
    try:
        installed = installed_versions()
    except OSError:
        installed = {}
    admin_held = showhold() - holds()
    for package in list(out):
        if _kind(package) != "kernel" or package in admin_held:
            continue
        counterpart = _headers_counterpart(package)
        if not counterpart or counterpart in out:
            continue
        if counterpart in installed or _known_package(counterpart):
            out.append(counterpart)
    return out


def _kept_back(packages):
    """What a board update left alone because the administrator holds it."""
    return M(
        "osupdates.kept-back",
        {
            "one": "The box kept {names} back: the administrator holds it.",
            "other": "The box kept {names} back: the administrator holds them.",
        },
        n=len(packages),
        names=packages,
    )


def _take(kind, log, items, install):
    """Install or download one kind's waiting updates. The board's packages this module holds are released for this
    run and held again after; a fetch fills the box's own pool, and an install takes its files from there."""
    requested = [item["package"] for item in items]
    packages = list(requested)
    if not packages:
        return M("osupdates.none", "No update of this kind is waiting.")
    board = kind == "board"
    lifted = []
    missing_previous = []
    kept = []
    if board:
        admin_held = showhold() - holds()
        packages = _with_headers(requested)
        # A kernel the administrator froze does not move, so neither does an unheld headers package beside it.
        frozen = {_headers_counterpart(p) for p in requested if p in admin_held}
        packages = [p for p in packages if p not in frozen]
        if holding_on():
            # irate-box's own holds are lifted for this transaction and put back after. An administrator's
            # hold stays theirs: it is lifted only on a headers package that moves with a kernel that is not
            # itself administrator-held, then put back without being recorded.
            lifted = set(packages) & holds()
            for header in set(packages) & admin_held:
                if _kind(header) == "headers" and _kernel_counterpart(header) in (set(requested) - admin_held):
                    lifted.add(header)
            lifted = sorted(lifted)
        # apt refuses a held package under -y, which would stop the whole transaction: leave the
        # administrator's packages out and say so.
        kept = sorted((set(packages) & admin_held) - set(lifted))
        packages = [p for p in packages if p not in kept]
        if not packages:
            return _kept_back(kept)
        missing_previous = keep_current(packages)
        if lifted:
            _apt_mark("unhold", lifted)
        POOL.mkdir(parents=True, exist_ok=True)
    argv = ["apt-get", "install", "-y", "--only-upgrade", *([] if install else ["--download-only"])]
    if board:
        argv += ["-o", f"Dir::Cache::archives={POOL}"]
        if install:
            argv += ["--no-download"]
    if install:
        argv += ["-o", "Dpkg::Options::=--force-confold"]
    argv += packages
    try:
        _log_write(log, "$ " + " ".join(argv) + "\n\n")
        out = _apt(argv, 3600, cwd=POOL if board and install else None)
        _log_write(log, (out.stdout or "") + (out.stderr or "") + "\n")
    finally:
        if lifted:
            _apt_mark("hold", lifted)
            if holds():
                _record(holds(), keep_fetched=_pool_versions())
    if out.returncode != 0:
        raise Refused(
            M(
                "osupdates.failed",
                "apt stopped with exit code {code}. Read the log on Updates.",
                code=out.returncode,
            )
        )
    if install and missing_previous:
        said = M(
            "osupdates.installed.without-previous",
            {
                "one": "The box installed {n} update. The installed version of {names} could not be kept, so going back is not ready.",
                "other": "The box installed {n} updates. The installed version of {names} could not be kept, so going back is not ready.",
            },
            n=len(packages),
            names=", ".join(missing_previous),
        )
        return sentences(said, _kept_back(kept)) if kept else said
    if install:
        said = M(
            "osupdates.installed",
            {"one": "The box installed {n} update.", "other": "The box installed {n} updates."},
            n=len(packages),
        )
    else:
        said = M(
            "osupdates.downloaded",
            {
                "one": "The box downloaded {n} update. It is ready to install.",
                "other": "The box downloaded {n} updates. They are ready to install.",
            },
            n=len(packages),
        )
    return sentences(said, _kept_back(kept)) if kept else said


def keep_current(packages):
    """Keep the installed version of each package beside the new one, so the old kernel is there to go back to:
    apt's own archive when it has it, else `apt-get download` it while the repository still does. Returns the names
    that could not be kept."""
    missing = []
    try:
        installed = installed_versions()
    except OSError:
        return list(packages)
    POOL.mkdir(parents=True, exist_ok=True)
    for package in packages:
        version = installed.get(package)
        if not version or any(POOL.glob(f"{package}_{version}_*.deb")):
            continue
        found = sorted(APT_ARCHIVES.glob(f"{package}_{version}_*.deb"))
        if found:
            try:
                shutil.copy2(found[-1], POOL / found[-1].name)
                continue
            except OSError:
                pass
        out = _apt(["apt-get", "download", f"{package}={version}"], 600, cwd=POOL)
        if out.returncode != 0 or not any(POOL.glob(f"{package}_{version}_*.deb")):
            missing.append(package)
    prune_pool()
    return missing


def _pool_versions():
    """{package: newest version in the pool} for the record."""
    out = {}
    for deb in POOL.glob("*.deb"):
        package, _, rest = deb.name.partition("_")
        version = rest.rpartition("_")[0]
        if package and version:
            out[package] = max(out.get(package, ""), version)
    return out


def prune_pool():
    """Keep the newest two versions of each package in the pool: the one fetched and the one before it."""
    try:
        debs = sorted(POOL.glob("*.deb"))
    except OSError:
        return
    by_package = {}
    for deb in debs:
        package = deb.name.partition("_")[0]
        by_package.setdefault(package, []).append(deb)
    for found in by_package.values():
        if len(found) <= BOARD_KEEP:
            continue
        found.sort(key=lambda p: p.stat().st_mtime)
        for old in found[:-BOARD_KEEP]:
            try:
                old.unlink()
            except OSError:
                pass


def install_kind(kind, log_path):
    """Install the waiting updates of one kind, with the board's packages released for this run and held again."""
    items = waiting(kind)
    if not items:
        return M("osupdates.none", "No update of this kind is waiting.")
    with safeio.open_new(log_path) as log:
        return _take(kind, log, items, True)


def fetch_kind(kind, log_path):
    """Download one kind's waiting updates without installing them."""
    items = waiting(kind)
    if not items:
        return M("osupdates.none", "No update of this kind is waiting.")
    with safeio.open_new(log_path) as log:
        return _take(kind, log, items, False)


def check_kind(kind, log_path):
    """Apt's lists afresh, then what waits of this kind, said."""
    with safeio.open_new(log_path) as log:
        _log_write(log, "$ apt-get update\n\n")
        out = _apt(["apt-get", "update", "-q"], 900)
        _log_write(log, (out.stdout or "") + (out.stderr or "") + "\n")
    items = waiting(kind)
    if not items:
        return M("osupdates.none", "No update of this kind is waiting.")
    return M(
        "osupdates.waiting",
        {"one": "{n} update of this kind is waiting.", "other": "{n} updates of this kind are waiting."},
        n=len(items),
    )


def _kind_finding(kind, items, simulated):
    title = {
        "os": M("osupdates.os.title", "Debian's other updates"),
        "board": M("osupdates.board.title", "The board's packages"),
    }[kind]
    down = fetched(kind, items)
    if kind == "os":
        if not items:
            return [
                finding(
                    "os-updates",
                    title,
                    "ok",
                    M("osupdates.os.none", "No other Debian update is waiting."),
                )
            ]
        return [
            finding(
                "os-updates",
                title,
                "warn",
                M(
                    "osupdates.os.waiting",
                    {
                        "one": "{n} Debian update is waiting, apart from security's.",
                        "other": "{n} Debian updates are waiting, apart from security's.",
                    },
                    n=len(items),
                ),
                M(
                    "osupdates.os.why",
                    "These are Debian's own packages, outside the security archive. They are the point releases and routine fixes.",
                ),
                M("osupdates.os.fix", "Download and install them here, or leave them until you need them."),
                evidence=[f"{item['package']} {item['version']}" for item in items],
                waiting=len(items),
                fetched=down,
                packages=[item["package"] for item in items],
                actions=[
                    action(
                        "os-updates",
                        M(
                            "osupdates.os.install",
                            {"one": "Install {n} Debian update", "other": "Install {n} Debian updates"},
                            n=len(items),
                        ),
                        M("osupdates.os.install.confirm", "This can take several minutes on this board."),
                    ),
                    action("os-fetch", M("osupdates.download", "Download {n}", n=len(items))),
                ],
            )
        ]
    board = installed_board()
    held = holds() & set(board)
    holding = holding_on()
    evidence = [f"{item['package']} {item['version']}" for item in items]
    if not board:
        return [
            finding(
                "board-updates",
                title,
                "ok",
                M("osupdates.board.none", "This box runs none of a board's own packages."),
            )
        ]
    if not items and not held:
        if not holding:
            return [
                finding(
                    "board-updates",
                    title,
                    "note",
                    M(
                        "osupdates.board.off",
                        "The board's packages move with the board's repository: holding them is off in the Box doctor's settings.",
                    ),
                    notes=[
                        M(
                            "osupdates.board.off.note",
                            "A security update or unattended-upgrades can then swap the kernel by surprise.",
                        )
                    ],
                    evidence=sorted(board),
                )
            ]
        return [
            finding(
                "board-updates",
                title,
                "warn",
                M("osupdates.board.unheld", "The board's own packages are not held."),
                M(
                    "osupdates.board.unheld.why",
                    "Without the hold, a security update or unattended-upgrades can swap the kernel by surprise.",
                ),
                M(
                    "osupdates.board.unheld.fix",
                    "Hold them. Their updates are then fetched and installed here, with the warning.",
                ),
                evidence=sorted(board),
                actions=[action("board-hold", M("osupdates.board.hold", "Hold the board's packages"))],
            )
        ]
    if not items:
        return [
            finding(
                "board-updates",
                title,
                "ok",
                M(
                    "osupdates.board.ok",
                    {
                        "one": "{n} board package is held, and none waits for an update.",
                        "other": "{n} board packages are held, and none waits for an update.",
                    },
                    n=len(held),
                )
                if holding
                else M("osupdates.board.ok-off", "No board package waits for an update, and holding them is off."),
                evidence=sorted(held) if holding else sorted(board),
                waiting=0,
                fetched=0,
                packages=[],
                held=sorted(held) if holding else [],
            )
        ]
    notes = [
        M(
            "osupdates.board.bootloader",
            "A bootloader package does not flash itself: installing its update does nothing unless the board's "
            "maker's tool writes it.",
        )
    ]
    if not holding:
        notes.append(
            M(
                "osupdates.board.off.why",
                "Holding the board's packages is off, so they move with the board's repository. A security update or "
                "unattended-upgrades can then swap the kernel by surprise.",
            )
        )
    summary = (
        M(
            "osupdates.board.waiting-held",
            {
                "one": "{n} of the board's own packages waits behind the hold.",
                "other": "{n} of the board's own packages wait behind the hold.",
            },
            n=len(items),
        )
        if holding
        else M(
            "osupdates.board.waiting-off",
            {
                "one": "{n} of the board's own packages waits.",
                "other": "{n} of the board's own packages wait.",
            },
            n=len(items),
        )
    )
    fix = (
        M(
            "osupdates.board.fix-held",
            "The offer lifts the hold for one upgrade and holds again after. Going back works only while the box "
            "still boots.",
        )
        if holding
        else M(
            "osupdates.board.fix-off",
            "The offer installs them with no hold. Going back works only while the box still boots.",
        )
    )
    confirm = (
        M(
            "osupdates.board.install.confirm-held",
            "Install the board's waiting packages? The hold is lifted for this upgrade and put back after. One "
            "kernel and no fallback: a kernel that does not boot needs the card rewritten.",
        )
        if holding
        else M(
            "osupdates.board.install.confirm-off",
            "Install the board's waiting packages? Holding them is off. One kernel and no fallback: a kernel that "
            "does not boot needs the card rewritten.",
        )
    )
    return [
        finding(
            "board-updates",
            title,
            "warn",
            summary,
            M(
                "osupdates.board.why",
                "On this image /boot holds one kernel. A kernel that does not boot leaves a headless box down until its "
                "card is rewritten, and the kernel can be one the image was not built with.",
            ),
            fix,
            notes=notes,
            evidence=evidence,
            waiting=len(items),
            fetched=down,
            packages=[item["package"] for item in items],
            held=sorted(held),
            actions=[
                action(
                    "board-updates",
                    M(
                        "osupdates.board.install",
                        {"one": "Install {n} board update", "other": "Install {n} board updates"},
                        n=len(items),
                    ),
                    confirm,
                ),
                action("board-fetch", M("osupdates.download", "Download {n}", n=len(items))),
            ],
        )
    ]


KINDS_STATE = CONTROL / "update-kinds.json"


def kinds_report(simulated=None):
    """The two kinds as findings, and a copy in control/ for the Updates page's cards, which do not scan themselves."""
    findings = _kind_findings(simulated if simulated is not None else _simulated())
    data = {"at": time.time(), "findings": findings}
    try:
        _write(KINDS_STATE, data)
    except OSError:
        pass
    return data


def _kind_findings(simulated):
    found = kinds(simulated)
    return (
        _kind_finding("os", found["os"], simulated)
        + _kind_finding("board", found["board"], simulated)
        + headers_finding()
    )


def kind_findings(simulated):
    """The OS and board kinds as findings, for the Updates page and the Updates doctor. Security's is its own.
    Working them out also leaves the page's copy, so its cards never say "not checked yet" after any reader."""
    return kinds_report(simulated)["findings"]


def report_quietly(simulated=None):
    """The page's copy after an action that worked the kinds out. A report that cannot be made must not fail the
    action that asked for it."""
    with contextlib.suppress(Exception):
        kinds_report(simulated)


def _main(argv):
    if not argv:
        print(__doc__)
        return 2
    verb = argv[0]
    if verb == "hold-board":
        said = hold_board()
        report_quietly()
        print(render(said))
        return 0
    if verb == "release-board":
        said = release_board()
        report_quietly()
        print(render(said))
        return 0
    if verb == "kinds":
        found = kinds()
        for kind in (*KINDS, "other"):
            print(f"{kind}: {', '.join(item['package'] for item in found[kind]) or 'none'}")
        return 0
    print(f"osupdates: unknown command: {verb}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
