# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 NomDeTom
"""Put one file back, from a copy, irate-box's git checkout, or its package.

The Housecall doctor's recovery step, and later Box doctor's boot check, both restore files; this is the one
place that writes them. Every restore:

  - takes the source only when it checks out (a SHA-256 the caller gives, or the git blob it asked for);
  - writes the new file beside the old one (the plan's A/B for files), fsyncs it, evicts it from the page cache
    and reads it back from the card, and compares its SHA-256, before anything else changes;
  - keeps the old file as name.damaged (a hard link, made before the switch), then renames the new one into place
    and fsyncs the folder: the target is never missing, even at a power cut;
  - gives the new file the old one's owner, group and mode (server.key is root:<front group> 0640, and Caddy
    reads it), or git's mode for irate-box's own files;
  - changes nothing if the write or the read-back fails.

  from_copy(target, source, sha256=None)       a file beside it, a USB drive, or a copy
  from_bytes(target, data, expect=None)        data the caller made (a regenerated key or front file)
  from_git(target, repo, commit, relative)     irate-box's own file, from the updater's checkout
  from_package(target, package=None)           a package's file, by apt-get install --reinstall
  is_conffile(target, package)                 whether dpkg lists it as a package conffile

Stdlib only.
"""

import hashlib
import os
import secrets
import shutil
import stat
import subprocess  # Fixed argv, trusted executables, no shell. # nosec B404
import tempfile
from pathlib import Path

from irate_box.msg import M, Refused

CHUNK = 1 << 20


def run(*cmd, timeout=600, binary=False):
    """Every command goes through here (the tests stand it in)."""
    try:
        return subprocess.run(cmd, capture_output=True, text=not binary, timeout=timeout)  # noqa: TID251
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(cmd, 127, b"" if binary else "", b"" if binary else str(exc))


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def sha_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _damaged(path):
    """The name the old file is kept under: name.damaged, then name.damaged.2, .3 …"""
    base = Path(str(path) + ".damaged")
    if not base.exists():
        return base
    for n in range(2, 1000):
        candidate = Path(f"{path}.damaged.{n}")
        if not candidate.exists():
            return candidate
    raise Refused(M("restore.damaged-name", "There are too many kept copies beside {path}.", path=str(path)))


def _read_back_sha(dfd, name):
    """The SHA-256 of a file as the card returns it (its pages evicted before: _write_beside)."""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dfd)
    try:
        digest = hashlib.sha256()
        while chunk := os.read(fd, CHUNK):
            digest.update(chunk)
    finally:
        os.close(fd)
    return digest.hexdigest()


def _write_beside(path, data, mode, owner):
    """A new file beside path, fsynced, evicted from the page cache and read back from the card: its name, once the
    read-back matches. Nothing at path changes."""
    path = Path(path)
    dfd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    tmp = f".{path.name}.{secrets.token_hex(8)}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=dfd)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view) :]
            if owner is not None and os.geteuid() == 0:
                os.fchown(fd, *owner)
            os.fchmod(fd, mode)
            os.fsync(fd)
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)
        if _read_back_sha(dfd, tmp) != _sha(data):
            raise Refused(
                M(
                    "restore.read-back",
                    "The new {name} did not read back the same. Nothing was changed.",
                    name=path.name,
                )
            )
        return tmp, dfd
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=dfd)
        except OSError:
            pass
        os.close(dfd)
        raise


def from_bytes(target, data, mode=None, expect=None, keep=True, owner=None, keep_at=None):
    """`data` at target, checked, with the old file kept beside it (or at keep_at, outside a folder a web server
    includes by glob). mode and owner (uid, gid) default to the old file's, else 0644 and root's. The message says
    what was done."""
    target = Path(target)
    digest = _sha(data)
    if expect and expect != digest:
        raise Refused(
            M(
                "restore.source-mismatch",
                "The copy for {name} does not match its SHA-256. Nothing was written.",
                name=target.name,
            )
        )
    if not target.parent.is_dir():
        raise Refused(M("restore.no-folder", "The folder {folder} is not there.", folder=str(target.parent)))
    try:
        old = target.lstat()
    except OSError:
        old = None
    if old is not None and stat.S_ISREG(old.st_mode):
        mode = stat.S_IMODE(old.st_mode) if mode is None else mode
        owner = (old.st_uid, old.st_gid) if owner is None else owner
    mode = 0o644 if mode is None else mode
    tmp, dfd = _write_beside(target, data, mode, owner)
    try:
        kept = None
        if old is not None and keep:
            kept = Path(keep_at) if keep_at else _damaged(target)
            kept.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(target, kept, follow_symlinks=False)
            except OSError:
                # Another filesystem (the box's state on its own partition): a copy instead. A file the storage will
                # not read back (btrfs's EIO for a failed checksum) cannot be copied either: keep nothing, and mend it.
                try:
                    shutil.copy2(target, kept)
                except OSError:
                    kept.unlink(missing_ok=True)
                    kept = None
        os.replace(tmp, target.name, src_dir_fd=dfd, dst_dir_fd=dfd)
        os.fsync(dfd)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=dfd)
        except OSError:
            pass
        raise
    finally:
        os.close(dfd)
    if kept:
        return M(
            "restore.done.kept",
            "The old {name} is kept as {kept}, and the new one reads back the same.",
            name=target.name,
            kept=kept.name,
        )
    return M("restore.done", "The new {name} reads back the same.", name=target.name)


def from_copy(target, source, sha256=None, mode=None, owner=None, keep_at=None):
    """A file from a copy beside it, on a USB drive or in Box doctor's second copy. mode and owner come back as the
    caller says (Box doctor's manifest), else the old file's, else the copy's."""
    source = Path(source)
    try:
        data = source.read_bytes()
    except OSError as exc:
        raise Refused(M("restore.no-source", "The copy could not be read: {why}", why=str(exc))) from None
    if mode is None and not Path(target).exists():
        try:
            mode = stat.S_IMODE(source.stat().st_mode)
        except OSError:
            mode = None
    return from_bytes(target, data, mode=mode, expect=sha256, owner=owner, keep_at=keep_at)


def from_git(target, repo, commit, relative, mode=None):
    """irate-box's own file, from the updater's git checkout at the installed commit (binary-safe), with git's mode:
    an executable (100755) comes back executable."""
    if mode is None:
        listed = run("git", "-C", str(repo), "ls-tree", commit, "--", relative)
        mode = 0o755 if listed.returncode == 0 and listed.stdout.startswith("100755") else 0o644
    said = run("git", "-C", str(repo), "show", f"{commit}:{relative}", binary=True)
    if said.returncode:
        raise Refused(
            M(
                "restore.git",
                "The file is not in the git checkout at {commit}: {why}",
                commit=commit,
                why=(said.stderr or b"").decode(errors="replace").strip()[-200:],
            )
        )
    return from_bytes(target, said.stdout, mode=mode)


def is_conffile(target, package):
    """Whether dpkg lists target among the package's conffiles (the path whole, not /etc/foo in /etc/foo.conf)."""
    said = run("dpkg-query", "-W", "-f=${Conffiles}\n", package, timeout=60)
    return said.returncode == 0 and any(line.split()[:1] == [str(target)] for line in said.stdout.splitlines())


def from_package(target, package=None):
    """The package's own file back, by apt-get install --reinstall. A conffile is moved aside first, so dpkg
    cannot keep the damaged one as an edit (--force-confmiss)."""
    target = Path(target)
    if package is None:
        said = run("dpkg", "-S", str(target), timeout=60)
        if said.returncode:
            raise Refused(M("restore.no-package", "No package owns {path}.", path=str(target)))
        package = said.stdout.split(":", 1)[0].split(",")[0].strip()
    conffile = is_conffile(target, package)
    kept = None
    if conffile and target.exists():
        kept = _damaged(target)
        os.replace(target, kept)
    from irate_box.root import pkgcache

    def args_with(cached):
        out = ["apt-get", "install", "--reinstall", "-y"]
        if cached:
            out += ["--no-download", "-o", f"Dir::Cache::archives={pkgcache.CACHE}"]
        if conffile:
            out += ["-o", "Dpkg::Options::=--force-confmiss"]
        return [*out, package]

    said = run(*args_with(pkgcache.CACHE.is_dir()), timeout=3600)
    if said.returncode:
        said = run(*args_with(False), timeout=3600)
    if said.returncode:
        if kept is not None and not target.exists():
            os.replace(kept, target)  # offline, say: the damaged conffile back, rather than none at all
        raise Refused(
            M(
                "restore.package",
                "The package {package} did not reinstall: {why}",
                package=package,
                why=(said.stderr or said.stdout).strip()[-300:],
            )
        )
    return M("restore.package.done", "The package {package} was installed again.", package=package)


# --- logrotate's configs: the repair the Box doctor offers and irate-box logrotate-repair runs --------------
LOGROTATE_CONF = Path(os.environ.get("HUB_LOGROTATE_CONF", "/etc/logrotate.conf"))
LOGROTATE_DIR = Path(os.environ.get("HUB_LOGROTATE_DIR", "/etc/logrotate.d"))
# The two configs no package owns: each written exactly as its own writer writes it.
GENERATED_LOGROTATE = {
    "irate-box-pages": (
        "# Written by irate-box install.sh: the page loads the hub's use heatmap reads (pagehistory.py).\n"
        "/run/irate-box/pagelog/pages.log {\n"
        "\tsize 1M\n\trotate 0\n\tcopytruncate\n\tmissingok\n\tnotifempty\n}\n"
    ),
    "armbian-hardware-monitor": (
        "/var/log/armbian-hardware-monitor.log {\n  rotate 12\n  weekly\n  compress\n  missingok\n  notifempty\n}\n"
    ),
}


def reads_bad_text(path, limit=8 << 20):
    """A byte text cannot have (NUL or 0xFF), or not UTF-8: a card that lost a write, in a text file. Read past
    the page cache, as health._reads_all_ff does: a file the card now holds as 0xFF must not be read from the copy
    the box still has in memory, or the doctor flags damage the repair then skips. The one reader, shared by the
    Box doctor and the repair."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        except (AttributeError, OSError):
            pass
        chunks, left = [], limit
        while left > 0:
            chunk = os.read(fd, min(1 << 20, left))
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if not data:
        return False
    if b"\x00" in data or b"\xff" in data:
        return True
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _not_text(path):
    return reads_bad_text(path)


def _package_of(path):
    said = run("dpkg", "-S", str(path), timeout=60)
    if said.returncode:
        return None
    return said.stdout.split(":", 1)[0].split(",")[0].strip()


def _installed_version(package):
    said = run("dpkg-query", "-W", "-f=${Version}", package, timeout=60)
    return said.stdout.strip() if said.returncode == 0 else ""


def _conffile_md5(path, package):
    said = run("dpkg-query", "-W", "-f=${Conffiles}\n", package, timeout=60)
    for line in (said.stdout or "").splitlines():
        parts = line.split()
        if parts[:1] == [str(path)] and len(parts) > 1:
            return parts[1]
    return None


def _file_from_deb(deb, target):
    """The file target from a .deb's payload, or None."""
    work = Path(tempfile.mkdtemp(prefix="logrotate-deb-"))
    try:
        said = run("dpkg-deb", "-x", str(deb), str(work), timeout=120)
        if said.returncode:
            return None
        path = work / Path(str(target)).relative_to("/")
        return path.read_bytes() if path.is_file() else None
    except (OSError, ValueError):
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _file_for_conffile(path, package, version, md5):
    """The file from the package's .deb, checked against dpkg's recorded md5: the installed version from pkgcache
    or its download first, then any cached version whose file matches. None when none matches."""
    from irate_box.root import pkgcache

    candidates = list(pkgcache._installed_in_cache({package: version}).values()) if version else []
    if pkgcache.CACHE.is_dir():
        candidates += [p for p in sorted(pkgcache.CACHE.glob(f"{package}_*.deb")) if p not in candidates]
    for deb in candidates:
        data = _file_from_deb(deb, path)
        if data is not None and md5 and hashlib.md5(data, usedforsecurity=False).hexdigest() == md5:
            return data
    work = Path(tempfile.mkdtemp(prefix="logrotate-dl-"))
    try:
        if version:
            run("apt-get", "download", f"{package}={version}", cwd=work, timeout=600)
        for deb in sorted(work.glob("*.deb")):
            data = _file_from_deb(deb, path)
            if data is not None and md5 and hashlib.md5(data, usedforsecurity=False).hexdigest() == md5:
                return data
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return None


def logrotate_repair(conf=None, directory=None):
    """Every logrotate config that is not valid text put back: a package's conffile from its .deb when dpkg's md5
    matches (else apt-get --reinstall with --force-confmiss), the two unpackaged ones from their writers, and
    anything else moved aside as name.damaged. /etc/logrotate.conf is never moved aside. Then logrotate -d runs.
    Returns English lines: what each file got, and the debug run's answer."""
    conf = Path(conf or LOGROTATE_CONF)
    directory = Path(directory or LOGROTATE_DIR)
    out = []
    files = [conf]
    if directory.is_dir():
        files += sorted(p for p in directory.iterdir() if p.is_file() and not p.is_symlink())
    for path in files:
        if not path.exists() or not _not_text(path):
            continue
        try:
            package = _package_of(path)
            if package:
                md5 = _conffile_md5(path, package)
                data = _file_for_conffile(path, package, _installed_version(package), md5)
                if data is not None and md5 and hashlib.md5(data, usedforsecurity=False).hexdigest() == md5:
                    from_bytes(path, data, expect=_sha(data))
                    out.append(f"{path}: restored from {package}'s installed version")
                else:
                    # from_package moves it aside only for the reinstall and puts it back if apt fails, so even
                    # the main file is never left missing.
                    from_package(path, package)
                    out.append(f"{path}: reinstalled from {package}")
            elif path.name in GENERATED_LOGROTATE:
                data = GENERATED_LOGROTATE[path.name].encode()
                from_bytes(path, data, expect=_sha(data))
                out.append(f"{path}: regenerated as {path.name}'s writer makes it")
            elif path == conf:
                out.append(f"{path}: it has no package and no generator, so the main file was left in place")
            else:
                kept = _damaged(path)
                os.replace(path, kept)
                out.append(f"{path}: moved aside as {kept.name}")
        except (OSError, Refused) as exc:
            out.append(f"{path}: not repaired: {exc}")
    report = run("logrotate", "-d", str(conf), timeout=120)
    errors = [
        line.strip()
        for line in ((report.stdout or "") + "\n" + (report.stderr or "")).splitlines()
        if line.strip().startswith("error:")
    ]
    out.append("logrotate -d: no errors." if not errors else "logrotate -d: " + "; ".join(errors[:3]))
    return out


def logrotate_ok(lines):
    """Whether a repair's lines say it worked: no file "not repaired", and logrotate -d's last word is no errors."""
    return bool(lines) and lines[-1].endswith("no errors.") and not any("not repaired" in line for line in lines)
