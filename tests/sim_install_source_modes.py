# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The modes of the code install.sh installs as root: a checkout given with --src, a clone under umask 077,
the code in an offline kit (--make-offline-bundle, which setup.sh later passes as --src), the --apps
and room copies, the kit setup's and content-import's git repository copies. A 0700 source directory, a loose-mode file and a setuid file end up as 0755/0644 without
the set-id bit: the installed tree's modes are the installer's, never the source's or the umask's.
python3 tests/sim_install_source_modes.py"""

import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INST = (REPO / "install.sh").read_text()

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info}"))
    fails += not cond


def between(start, end):
    return INST.split(start, 1)[1].split(end, 1)[0]


# The real blocks, as install.sh runs them, not copies that could drift from it.
code_start = 'if [ -n "$SRC" ]; then\n'
code_block = code_start + between(code_start, "\n# --- Tailscale")
kit_start = '\tif git -C "$here" rev-parse >/dev/null 2>&1; then\n'
kit_block = kit_start + between(kit_start, '\techo "    irate-box $ver"\n')
apps_start = 'if [ -n "$APPS_SRC" ]; then\n'
apps_block = apps_start + between(apps_start, "\n# The light web flasher")
room_start = '\tif [ -f "${APPS_SRC:-/nonexistent}/room/dist/index.js" ]; then\n'
room_block = room_start + between(room_start, "\n\t# Without the relay there is nothing to run.")
kit_apps_start = "\tfor app in draw mermaid svg serial tools room flasher; do\n"
kit_apps_block = kit_apps_start + between(kit_apps_start, '\techo "==> Release downloads for: $BUNDLE_ARCHS"\n')
setup_git_start = '\t\tfor repo in "$here"/git/public/*.git "$here"/git/private/*.git; do\n'
setup_git_block = setup_git_start + between(setup_git_start, '\t\tif [ -d "$here/kits" ]; then\n')
CI = (REPO / "irate_box/root/content-import.sh").read_text()
ci_start = 'for repo in "$here"/git/public/*.git "$here"/git/private/*.git; do\n'
ci_block = ci_start + CI.split(ci_start, 1)[1].split('\nif [ -f "$here/state-backup.tar.gz" ]', 1)[0]
ewt_start = 'if [ "$(cat "$APPS/esp-web-tools/VERSION" 2>/dev/null)" != "$EWT_VERSION" ]; then\n'
ewt_block = ewt_start + between(ewt_start, "\n# Its notices:")
focd_start = 'if [ "$(cat "$APPS/freeocd/VERSION" 2>/dev/null)" != "$FOCD_VERSION" ]; then\n'
focd_block = focd_start + between(focd_start, '\n[ ! -d "$APPS/freeocd" ] || install -m 644')

check(
    "install.sh normalises the code directory after every creation path, without following .git",
    'chmod 755 "$CODE"' in code_block
    and 'find "$CODE" -path "$CODE/.git" -prune -o ! -type l -exec chmod u=rwX,go=rX {} +' in code_block
    and 'find "$CODE" -path "$CODE/.git" -prune -o -perm /6000 -exec chmod ug-s {} +' in code_block,
    code_block,
)
check(
    "install.sh's offline kit sets its code directory 0755 and strips set-id bits",
    'chmod 755 "$kit/irate-box"' in kit_block
    and 'find "$kit/irate-box" -perm /6000 -exec chmod ug-s {} +' in kit_block,
    kit_block,
)
check(
    "install.sh gives the --apps and room copies the installer's modes and strips set-id bits",
    'chmod -R u=rwX,go=rX "$APPS/$app"' in apps_block
    and 'find "$APPS/$app" -perm /6000 -exec chmod ug-s {} +' in apps_block
    and 'chmod -R u=rwX,go=rX "$ROOM"' in INST
    and 'find "$ROOM" -perm /6000 -exec chmod ug-s {} +' in INST
    and 'chmod -R u=rwX,go=rX "$kit/apps/$app"' in INST
    and 'find "$kit/apps/$app" -perm /6000 -exec chmod ug-s {} +' in INST,
    apps_block,
)
check(
    "install.sh refuses a symlinked top-level --apps, room or kit app source before any recursive chown or chmod",
    '[ ! -L "$APPS_SRC/$app" ]' in apps_block
    and '[ ! -L "$APPS_SRC/room" ]' in room_block
    and '[ ! -L "$src" ]' in kit_apps_block,
    (apps_block, room_block, kit_apps_block),
)
check(
    "install.sh also strips set-id bits from the two digest-pinned bundles",
    'find "$APPS/.esp-web-tools.new" -perm /6000 -exec chmod ug-s {} +' in INST
    and 'find "$APPS/.freeocd.new" -perm /6000 -exec chmod ug-s {} +' in INST,
    INST,
)


def source_tree(root):
    (root / "irate_box" / "hub").mkdir(parents=True)
    (root / "irate_box" / "hub" / "server.py").write_text("")
    victim = root / "leftover"
    victim.write_text("x")
    victim.chmod(0o4755)
    root.chmod(0o700)
    return victim


def can_unshare():
    return os.geteuid() == 0 or subprocess.run(["unshare", "-Ur", "true"], capture_output=True).returncode == 0


def run_block(script, as_root):
    if as_root and os.geteuid() != 0:
        return subprocess.run(["unshare", "-Ur", "bash", "-c", "set -eu\n" + script], capture_output=True, text=True)
    if as_root:
        return subprocess.run(["bash", "-c", "set -eu\n" + script], capture_output=True, text=True)
    # Without a user namespace, chown root:root cannot run; the modes under test are the rest.
    return subprocess.run(["bash", "-c", "set -eu\nchown() { :; }\n" + script], capture_output=True, text=True)


def mode(path):
    return stat.S_IMODE(path.stat().st_mode) if path.exists() else None


def shown(path):
    return oct(mode(path)) if mode(path) is not None else "missing"


def test_src(as_root):
    T = Path(tempfile.mkdtemp(prefix="src-modes-"))
    src = T / "src"
    src.mkdir()
    source_tree(src)
    outside = T / "outside"
    outside.write_text("x")
    outside.chmod(0o4755)
    (src / "outside-link").symlink_to(outside)
    code = T / "code"
    code.mkdir()
    code.chmod(0o700)  # an installed tree left at the source's old mode
    script = f'say() {{ :; }}\ndie() {{ echo "$*" >&2; exit 1; }}\nSRC={src}\nCODE={code}\n{code_block}'
    out = run_block(script, as_root)
    check(
        "a 0700 source through --src: the installed directory is 0755 and the setuid file has no set-id bit",
        out.returncode == 0 and mode(code) == 0o755 and mode(code / "leftover") & 0o6000 == 0,
        (out.returncode, out.stderr, shown(code), shown(code / "leftover")),
    )
    check(
        "  the symlink survives but its target outside the tree is not chmodded",
        (code / "outside-link").is_symlink() and mode(outside) == 0o4755,
        (shown(code / "outside-link"), shown(outside)),
    )
    if not as_root:
        # tar drops set-id bits for a non-root extractor, so exercise the hardening line itself too.
        (code / "later").write_text("x")
        (code / "later").chmod(0o4755)
        subprocess.run(["find", str(code), "-perm", "/6000", "-exec", "chmod", "ug-s", "{}", "+"], check=True)
        check(
            "  the hardening command strips a set-id file the extraction would have left",
            mode(code / "later") & 0o6000 == 0,
            oct(mode(code / "later")),
        )


def test_kit(as_root):
    T = Path(tempfile.mkdtemp(prefix="kit-modes-"))
    here = T / "here"
    here.mkdir()
    source_tree(here)
    (here / "VERSION").write_text("test (installed today)\n")
    kit = T / "kit"
    (kit / "irate-box").mkdir(parents=True)
    (kit / "irate-box").chmod(0o700)
    script = f"here={here}\nkit={kit}\n{kit_block}"
    out = run_block(script, as_root)
    check(
        "a 0700 checkout through --make-offline-bundle: the kit's code is 0755 and the setuid file has no set-id bit",
        out.returncode == 0 and mode(kit / "irate-box") == 0o755 and mode(kit / "irate-box" / "leftover") & 0o6000 == 0,
        (out.returncode, out.stderr, shown(kit / "irate-box"), shown(kit / "irate-box" / "leftover")),
    )
    if not as_root:
        (kit / "irate-box" / "later").write_text("x")
        (kit / "irate-box" / "later").chmod(0o4755)
        subprocess.run(
            ["find", str(kit / "irate-box"), "-perm", "/6000", "-exec", "chmod", "ug-s", "{}", "+"], check=True
        )
        check(
            "  the kit's hardening command strips a set-id file too",
            mode(kit / "irate-box" / "later") & 0o6000 == 0,
            oct(mode(kit / "irate-box" / "later")),
        )


def test_clone():
    T = Path(tempfile.mkdtemp(prefix="clone-modes-"))
    repo = T / "repo"
    repo.mkdir()
    (repo / "irate_box" / "hub").mkdir(parents=True)
    (repo / "irate_box" / "hub" / "server.py").write_text("")
    (repo / "web").mkdir()
    (repo / "web" / "index.html").write_text("html\n")
    (repo / "tool.sh").write_text("#!/bin/sh\n")
    (repo / "tool.sh").chmod(0o755)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=test@example.invalid", "-c", "user.name=test", "add", "-A"],
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "user.name=test",
            "commit",
            "-qm",
            "test",
        ],
        check=True,
    )
    code = T / "code"
    script = (
        f'say() {{ :; }}\ndie() {{ echo "$*" >&2; exit 1; }}\nSRC=\nCODE={code}\nREPO={repo.as_uri()}\nBRANCH=main\n'
        f"umask 077\n{code_block}"
    )
    out = run_block(script, as_root=False)
    check(
        "a clone under umask 077: the code is 0755, its files readable, its executables 0755, and .git not exposed",
        out.returncode == 0
        and mode(code) == 0o755
        and mode(code / "web" / "index.html") == 0o644
        and mode(code / "tool.sh") == 0o755
        and mode(code / ".git") & 0o077 == 0,
        (out.returncode, out.stderr, shown(code), shown(code / "web" / "index.html"), shown(code / "tool.sh")),
    )


def test_apps(as_root):
    T = Path(tempfile.mkdtemp(prefix="apps-modes-"))
    apps_src = T / "apps-src"
    app = apps_src / "draw"
    (app / "dist").mkdir(parents=True)
    (app / "index.html").write_text("html\n")
    (app / "index.html").chmod(0o666)
    (app / "setuid").write_text("x")
    (app / "setuid").chmod(0o4755)
    (app / "dist" / "app.js").write_text("js\n")
    (app / "dist" / "app.js").chmod(0o600)
    (app / "group-dir").mkdir()
    (app / "group-dir" / "file").write_text("g\n")
    (app / "group-dir").chmod(0o2755)
    (app / "user-dir").mkdir()
    (app / "user-dir" / "file").write_text("u\n")
    (app / "user-dir").chmod(0o4755)
    app.chmod(0o700)
    apmdir = T / "apps"
    apmdir.mkdir()
    script = f"say() {{ :; }}\nAPPS_SRC={apps_src}\nAPPS={apmdir}\n{apps_block}"
    out = run_block(script, as_root)
    installed = apmdir / "draw"
    check(
        "an --apps copy: the app directory is 0755, a loose file 0644, a setuid file has no set-id bit, "
        "a 0700 subdirectory is traversable, and setgid/setuid directories lose their set-id bit",
        out.returncode == 0
        and mode(installed) == 0o755
        and mode(installed / "index.html") == 0o644
        and mode(installed / "setuid") & 0o6000 == 0
        and mode(installed / "dist") == 0o755
        and mode(installed / "dist" / "app.js") == 0o644
        and mode(installed / "group-dir") == 0o755
        and mode(installed / "user-dir") == 0o755,
        (
            out.returncode,
            out.stderr,
            shown(installed),
            shown(installed / "index.html"),
            shown(installed / "setuid"),
            shown(installed / "dist"),
            shown(installed / "dist" / "app.js"),
            shown(installed / "group-dir"),
            shown(installed / "user-dir"),
        ),
    )


def symlinked_source(T, name, files):
    outside = T / f"outside-{name}"
    outside.mkdir()
    for rel, mode in files.items():
        path = outside / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n")
        path.chmod(mode)
    outside.chmod(0o777)
    apps_src = T / "apps-src"
    apps_src.mkdir()
    (apps_src / name).symlink_to(outside)
    return apps_src, outside


def copied_as_link(outside):
    # The copy arrives as a link, as it would if the source were swapped between the check and cp -a.
    return f'cp() {{ rm -rf "$3"; ln -s {outside} "$3"; }}\n'


def outside_tree(T, name, files):
    outside = T / f"outside-{name}"
    outside.mkdir()
    for rel, mode in files.items():
        path = outside / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n")
        path.chmod(mode)
    outside.chmod(0o777)
    return outside


def test_apps_symlink(as_root):
    T = Path(tempfile.mkdtemp(prefix="apps-link-"))
    apps_src, outside = symlinked_source(T, "draw", {"index.html": 0o666})
    apmdir = T / "apps"
    apmdir.mkdir()
    script = f'say() {{ :; }}\ndie() {{ echo "$*" >&2; exit 1; }}\nAPPS_SRC={apps_src}\nAPPS={apmdir}\n{apps_block}'
    out = run_block(script, as_root)
    check(
        "a symlinked --apps source is refused, names the path, and leaves the outside directory and file alone",
        out.returncode != 0
        and str(apps_src / "draw") in out.stderr
        and mode(outside) == 0o777
        and mode(outside / "index.html") == 0o666
        and not (apmdir / "draw").exists(),
        (out.returncode, out.stderr, shown(outside), shown(outside / "index.html"), shown(apmdir / "draw")),
    )


def test_room_symlink(as_root):
    T = Path(tempfile.mkdtemp(prefix="room-link-"))
    apps_src, outside = symlinked_source(T, "room", {"dist/index.js": 0o666})
    room = T / "room"
    script = f'say() {{ :; }}\ndie() {{ echo "$*" >&2; exit 1; }}\nAPPS_SRC={apps_src}\nROOM={room}\n{room_block}'
    out = run_block(script, as_root)
    check(
        "a symlinked room source is refused, names the path, and leaves the outside directory and file alone",
        out.returncode != 0
        and str(apps_src / "room") in out.stderr
        and mode(outside) == 0o777
        and mode(outside / "dist" / "index.js") == 0o666
        and not room.exists(),
        (out.returncode, out.stderr, shown(outside), shown(outside / "dist" / "index.js"), shown(room)),
    )


def test_kit_app_symlink(as_root):
    T = Path(tempfile.mkdtemp(prefix="kit-link-"))
    apps_src, outside = symlinked_source(T, "draw", {"index.html": 0o666})
    kit = T / "kit"
    (kit / "apps").mkdir(parents=True)
    here = T / "here"
    here.mkdir()
    tmp = T / "tmp"
    tmp.mkdir()
    script = (
        f'say() {{ :; }}\ndie() {{ echo "$*" >&2; exit 1; }}\nAPPS_SRC={apps_src}\nROOM={T / "room"}\n'
        f"kit={kit}\nhere={here}\ntmp={tmp}\nMISSING_N=0\n{kit_apps_block}"
    )
    out = run_block(script, as_root)
    check(
        "a symlinked kit app source is refused, names the path, and leaves the outside directory and file alone",
        out.returncode != 0
        and str(apps_src / "draw") in out.stderr
        and mode(outside) == 0o777
        and mode(outside / "index.html") == 0o666
        and not (kit / "apps" / "draw").exists(),
        (out.returncode, out.stderr, shown(outside), shown(outside / "index.html"), shown(kit / "apps" / "draw")),
    )


def test_apps_link_after_copy(as_root):
    T = Path(tempfile.mkdtemp(prefix="apps-swap-"))
    apps_src = T / "apps-src"
    app = apps_src / "draw"
    app.mkdir(parents=True)
    (app / "index.html").write_text("html\n")
    outside = outside_tree(T, "draw", {"index.html": 0o666})
    apmdir = T / "apps"
    apmdir.mkdir()
    script = (
        f'say() {{ :; }}\ndie() {{ echo "$*" >&2; exit 1; }}\nAPPS_SRC={apps_src}\nAPPS={apmdir}\n'
        f"{copied_as_link(outside)}{apps_block}"
    )
    out = run_block(script, as_root)
    installed = apmdir / "draw"
    check(
        "an --apps source copied as a link after the check is refused, the link is removed, and the outside tree is untouched",
        out.returncode != 0
        and str(installed) in out.stderr
        and not os.path.lexists(installed)
        and mode(outside) == 0o777
        and mode(outside / "index.html") == 0o666,
        (out.returncode, out.stderr, shown(outside), shown(outside / "index.html"), shown(installed)),
    )


def test_room_link_after_copy(as_root):
    T = Path(tempfile.mkdtemp(prefix="room-swap-"))
    apps_src = T / "apps-src"
    room_src = apps_src / "room"
    (room_src / "dist").mkdir(parents=True)
    (room_src / "dist" / "index.js").write_text("js\n")
    outside = outside_tree(T, "room", {"dist/index.js": 0o666})
    room = T / "room"
    script = (
        f'say() {{ :; }}\ndie() {{ echo "$*" >&2; exit 1; }}\nAPPS_SRC={apps_src}\nROOM={room}\n'
        f"{copied_as_link(outside)}{room_block}"
    )
    out = run_block(script, as_root)
    check(
        "a room source copied as a link after the check is refused, the link is removed, and the outside tree is untouched",
        out.returncode != 0
        and str(room) in out.stderr
        and not os.path.lexists(room)
        and mode(outside) == 0o777
        and mode(outside / "dist" / "index.js") == 0o666,
        (out.returncode, out.stderr, shown(outside), shown(outside / "dist" / "index.js"), shown(room)),
    )


def test_kit_app_link_after_copy(as_root):
    T = Path(tempfile.mkdtemp(prefix="kit-swap-"))
    apps_src = T / "apps-src"
    app = apps_src / "draw"
    app.mkdir(parents=True)
    (app / "index.html").write_text("html\n")
    outside = outside_tree(T, "draw", {"index.html": 0o666})
    kit = T / "kit"
    (kit / "apps").mkdir(parents=True)
    here = T / "here"
    here.mkdir()
    tmp = T / "tmp"
    tmp.mkdir()
    script = (
        f'say() {{ :; }}\ndie() {{ echo "$*" >&2; exit 1; }}\nAPPS_SRC={apps_src}\nROOM={T / "room"}\n'
        f"kit={kit}\nhere={here}\ntmp={tmp}\nMISSING_N=0\n{copied_as_link(outside)}{kit_apps_block}"
    )
    out = run_block(script, as_root)
    installed = kit / "apps" / "draw"
    check(
        "a kit app source copied as a link after the check is refused, the link is removed, and the outside tree is untouched",
        out.returncode != 0
        and str(installed) in out.stderr
        and not os.path.lexists(installed)
        and mode(outside) == 0o777
        and mode(outside / "index.html") == 0o666,
        (out.returncode, out.stderr, shown(outside), shown(outside / "index.html"), shown(installed)),
    )


def recording_chown(path):
    """A chown that records what it was asked to change, so a test can see a target outside the tree."""
    return f'chown() {{ printf "%s\\n" "$*" >> "{path}"; }}\n'


def chown_targets(path):
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return []
    return [line.split()[-1] for line in lines if line.strip()]


def under(path, root):
    try:
        target, base = Path(path).resolve(), Path(root).resolve()
    except OSError:
        return False
    return target == base or base in target.parents


def outside_targets(path, outside):
    return [t for t in chown_targets(path) if under(t, outside)]


def setup_git_script(T, block):
    destroot = T / "dest"
    for kind in ("public", "private"):
        (destroot / "git" / kind).mkdir(parents=True)
    stage = T / "stage"
    stage.mkdir(exist_ok=True)
    return (
        f'die() {{ echo "$*" >&2; exit 1; }}\nhere={T / "here"}\nDEST_ROOT={destroot}\nGIT_STAGE_ROOT={stage}\n{block}',
        destroot,
    )


def content_import_script(T, block):
    here = T / "here"
    for kind in ("public", "private"):
        (here / "git" / kind).mkdir(parents=True)
    state = T / "state"
    for kind in ("public", "private"):
        (state / "git" / kind).mkdir(parents=True)
    stage = T / "stage"
    stage.mkdir(exist_ok=True)
    return f"dry=0\nhere={here}\nstate={state}\nGIT_STAGE_ROOT={stage}\ndid=0\n{block}", here, state, stage


def test_setup_git_symlink(as_root):
    T = Path(tempfile.mkdtemp(prefix="setup-git-link-"))
    here = T / "here"
    for kind in ("public", "private"):
        (here / "git" / kind).mkdir(parents=True)
    outside = outside_tree(T, "repo", {"HEAD": 0o666})
    repo = here / "git" / "public" / "repo.git"
    repo.symlink_to(outside)
    block = setup_git_block.replace('dest="/var/lib/hub/git/', 'dest="${DEST_ROOT}/git/')
    script, destroot = setup_git_script(T, block)
    chowns = T / "chowns"
    script = recording_chown(chowns) + script
    out = run_block(script, as_root)
    dest = destroot / "git" / "public" / "repo.git"
    check(
        "the kit setup.sh git loop skips a symlinked repository, copies nothing and chowns nothing outside",
        out.returncode == 0
        and str(repo) in out.stdout
        and not os.path.lexists(dest)
        and mode(outside) == 0o777
        and mode(outside / "HEAD") == 0o666
        and not outside_targets(chowns, outside)
        and str(dest) not in chown_targets(chowns),
        (
            out.returncode,
            out.stdout,
            out.stderr,
            shown(dest),
            shown(outside),
            shown(outside / "HEAD"),
            chown_targets(chowns),
        ),
    )


def test_setup_git_link_after_copy(as_root):
    T = Path(tempfile.mkdtemp(prefix="setup-git-swap-"))
    here = T / "here"
    repo = here / "git" / "public" / "repo.git"
    repo.mkdir(parents=True)
    (repo / "HEAD").write_text("ref: refs/heads/main\n")
    outside = outside_tree(T, "repo", {"HEAD": 0o666})
    block = setup_git_block.replace('dest="/var/lib/hub/git/', 'dest="${DEST_ROOT}/git/')
    script, destroot = setup_git_script(T, block)
    chowns = T / "chowns"
    script = recording_chown(chowns) + script
    script = script.replace("die()", copied_as_link(outside) + "die()", 1)
    out = run_block(script, as_root)
    dest = destroot / "git" / "public" / "repo.git"
    check(
        "the kit setup.sh git loop refuses a repository copied as a link after the check, chowns nothing outside, and leaves the outside tree alone",
        out.returncode == 0
        and str(dest) in out.stdout
        and not os.path.lexists(dest)
        and mode(outside) == 0o777
        and mode(outside / "HEAD") == 0o666
        and not outside_targets(chowns, outside),
        (
            out.returncode,
            out.stdout,
            out.stderr,
            shown(dest),
            shown(outside),
            shown(outside / "HEAD"),
            chown_targets(chowns),
        ),
    )


def test_setup_git_chowns_a_copy(as_root):
    T = Path(tempfile.mkdtemp(prefix="setup-git-stage-"))
    here = T / "here"
    repo = here / "git" / "public" / "repo.git"
    repo.mkdir(parents=True)
    (repo / "HEAD").write_text("ref: refs/heads/main\n")
    block = setup_git_block.replace('dest="/var/lib/hub/git/', 'dest="${DEST_ROOT}/git/')
    script, destroot = setup_git_script(T, block)
    chowns = T / "chowns"
    script = recording_chown(chowns) + script
    out = run_block(script, as_root)
    dest = destroot / "git" / "public" / "repo.git"
    targets = chown_targets(chowns)
    check(
        "the kit setup.sh git loop chowns the staged copy, never the hub-owned destination path",
        out.returncode == 0
        and (dest / "HEAD").read_text() == "ref: refs/heads/main\n"
        and targets
        and all(str(dest) != t for t in targets)
        and all(under(t, T / "stage") for t in targets),
        (out.returncode, out.stdout, out.stderr, targets, shown(dest)),
    )


def test_setup_git_parent_link(as_root):
    T = Path(tempfile.mkdtemp(prefix="setup-git-parent-link-"))
    here = T / "here"
    repo = here / "git" / "public" / "repo.git"
    repo.mkdir(parents=True)
    (repo / "HEAD").write_text("ref: refs/heads/main\n")
    outside = outside_tree(T, "place", {"keep": 0o666})
    block = setup_git_block.replace('dest="/var/lib/hub/git/', 'dest="${DEST_ROOT}/git/')
    script, destroot = setup_git_script(T, block)
    public = destroot / "git" / "public"
    public.rmdir()
    public.symlink_to(outside)
    chowns = T / "chowns"
    out = run_block(recording_chown(chowns) + script, as_root)
    dest = destroot / "git" / "public" / "repo.git"
    check(
        "the kit setup.sh git loop refuses a destination parent that is a link, leaving the outside directory alone",
        out.returncode == 0
        and str(dest) in out.stdout
        and not (outside / "repo.git").exists()
        and mode(outside) == 0o777
        and mode(outside / "keep") == 0o666
        and public.is_symlink()
        and not outside_targets(chowns, outside),
        (
            out.returncode,
            out.stdout,
            out.stderr,
            (outside / "repo.git").exists(),
            shown(outside),
            chown_targets(chowns),
        ),
    )


def test_content_import_symlink(as_root):
    T = Path(tempfile.mkdtemp(prefix="content-link-"))
    outside = outside_tree(T, "repo", {"HEAD": 0o666})
    script, here, state, stage = content_import_script(T, ci_block)
    repo = here / "git" / "public" / "repo.git"
    repo.symlink_to(outside)
    chowns = T / "chowns"
    out = run_block(recording_chown(chowns) + script, as_root)
    dest = state / "git" / "public" / "repo.git"
    check(
        "content-import skips a symlinked repository, copies nothing and chowns nothing outside",
        out.returncode == 0
        and str(repo) in out.stdout
        and not os.path.lexists(dest)
        and mode(outside) == 0o777
        and mode(outside / "HEAD") == 0o666
        and not outside_targets(chowns, outside)
        and str(dest) not in chown_targets(chowns),
        (out.returncode, out.stdout, out.stderr, shown(dest), shown(outside), chown_targets(chowns)),
    )


def test_content_import_link_after_copy(as_root):
    T = Path(tempfile.mkdtemp(prefix="content-swap-"))
    script, here, state, stage = content_import_script(T, ci_block)
    repo = here / "git" / "public" / "repo.git"
    repo.mkdir()
    (repo / "HEAD").write_text("ref: refs/heads/main\n")
    outside = outside_tree(T, "repo", {"HEAD": 0o666})
    chowns = T / "chowns"
    out = run_block(recording_chown(chowns) + copied_as_link(outside) + script, as_root)
    dest = state / "git" / "public" / "repo.git"
    check(
        "content-import refuses a repository copied as a link after the check, chowns nothing outside, and removes it",
        out.returncode == 0
        and str(dest) in out.stdout
        and not os.path.lexists(dest)
        and mode(outside) == 0o777
        and mode(outside / "HEAD") == 0o666
        and not outside_targets(chowns, outside),
        (out.returncode, out.stdout, out.stderr, shown(dest), shown(outside), chown_targets(chowns)),
    )


def test_content_import_chowns_a_copy(as_root):
    T = Path(tempfile.mkdtemp(prefix="content-stage-"))
    script, here, state, stage = content_import_script(T, ci_block)
    repo = here / "git" / "public" / "repo.git"
    repo.mkdir()
    (repo / "HEAD").write_text("ref: refs/heads/main\n")
    chowns = T / "chowns"
    out = run_block(recording_chown(chowns) + script, as_root)
    dest = state / "git" / "public" / "repo.git"
    targets = chown_targets(chowns)
    check(
        "content-import chowns the staged copy, never the hub-owned destination path",
        out.returncode == 0
        and (dest / "HEAD").read_text() == "ref: refs/heads/main\n"
        and targets
        and all(str(dest) != t for t in targets)
        and all(under(t, stage) for t in targets),
        (out.returncode, out.stdout, out.stderr, targets, shown(dest)),
    )


def test_content_import_parent_link(as_root):
    T = Path(tempfile.mkdtemp(prefix="content-parent-link-"))
    outside = outside_tree(T, "place", {"keep": 0o666})
    script, here, state, stage = content_import_script(T, ci_block)
    repo = here / "git" / "public" / "repo.git"
    repo.mkdir()
    (repo / "HEAD").write_text("ref: refs/heads/main\n")
    public = state / "git" / "public"
    public.rmdir()
    public.symlink_to(outside)
    chowns = T / "chowns"
    out = run_block(recording_chown(chowns) + script, as_root)
    dest = state / "git" / "public" / "repo.git"
    check(
        "content-import refuses a destination parent that is a link, leaving the outside directory alone",
        out.returncode == 0
        and str(dest) in out.stdout
        and not (outside / "repo.git").exists()
        and mode(outside) == 0o777
        and mode(outside / "keep") == 0o666
        and public.is_symlink()
        and not outside_targets(chowns, outside),
        (
            out.returncode,
            out.stdout,
            out.stderr,
            (outside / "repo.git").exists(),
            shown(outside),
            chown_targets(chowns),
        ),
    )


def test_bundle_setid_strip(as_root):
    T = Path(tempfile.mkdtemp(prefix="bundle-modes-"))
    apps = T / "apps"
    apps.mkdir()
    cache = T / "cache"
    cache.mkdir()
    script = (
        f'say() {{ :; }}\nproblem() {{ echo "$*" >&2; }}\nAPPS={apps}\nOWN_CACHE={cache}\n'
        "EWT_VERSION=test\nEWT_NAME=esp.tgz\newt_get() { return 0; }\n"
        'tar() {\n\tlocal d=""\n\twhile [ $# -gt 0 ]; do case "$1" in -C) shift; d="$1" ;; esac; shift; done\n'
        '\tmkdir -p "$d/package/dist/web"\n\tprintf "licence\\n" >"$d/package/LICENSE"\n}\n'
        'cp() {\n\tlocal dest="$3"\n\tmkdir -p "$dest/sub"\n\tprintf "js\\n" >"$dest/bundle.js"\n'
        '\tchmod 4755 "$dest/bundle.js"\n\tchmod 2755 "$dest/sub"\n}\n'
        f"{ewt_block}\n"
        "FOCD_VERSION=test\nFOCD_NAME=freeocd.zip\nfocd_get() { return 0; }\n"
        'unzip() {\n\tlocal d=""\n\twhile [ $# -gt 0 ]; do case "$1" in -d) shift; d="$1" ;; esac; shift; done\n'
        '\tmkdir -p "$d/bin/sub"\n\tprintf "bin\\n" >"$d/bin/freeocd"\n'
        '\tchmod 4755 "$d/bin/freeocd"\n\tchmod 2755 "$d/bin/sub"\n}\n'
        f"{focd_block}\n"
    )
    out = run_block(script, as_root)
    ewt = apps / "esp-web-tools"
    focd = apps / "freeocd"
    check(
        "the ESP Web Tools staging directory is installed with its version and no set-id bit on a file or directory",
        out.returncode == 0
        and mode(ewt / "VERSION") is not None
        and (ewt / "VERSION").read_text().strip() == "test"
        and mode(ewt / "bundle.js") & 0o6000 == 0
        and mode(ewt / "sub") & 0o6000 == 0,
        (out.returncode, out.stderr, shown(ewt / "bundle.js"), shown(ewt / "sub"), shown(ewt / "VERSION")),
    )
    check(
        "the FreeOCD staging directory is installed with its version and no set-id bit on a file or directory",
        out.returncode == 0
        and mode(focd / "VERSION") is not None
        and (focd / "VERSION").read_text().strip() == "test"
        and mode(focd / "bin" / "freeocd") & 0o6000 == 0
        and mode(focd / "bin" / "sub") & 0o6000 == 0,
        (
            out.returncode,
            out.stderr,
            shown(focd / "bin" / "freeocd"),
            shown(focd / "bin" / "sub"),
            shown(focd / "VERSION"),
        ),
    )


root = can_unshare()
if not root:
    print("note: no user namespace; the extract runs as this user and the hardening line is checked directly")
test_src(root)
test_kit(root)
test_clone()
test_apps(root)
test_apps_symlink(root)
test_room_symlink(root)
test_kit_app_symlink(root)
test_apps_link_after_copy(root)
test_room_link_after_copy(root)
test_kit_app_link_after_copy(root)
test_setup_git_symlink(root)
test_setup_git_link_after_copy(root)
test_setup_git_chowns_a_copy(root)
test_setup_git_parent_link(root)
test_content_import_symlink(root)
test_content_import_link_after_copy(root)
test_content_import_chowns_a_copy(root)
test_content_import_parent_link(root)
test_bundle_setid_strip(root)

print("\nfailures:", fails)
sys.exit(1 if fails else 0)
