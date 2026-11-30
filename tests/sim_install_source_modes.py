# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The modes of the code install.sh copies from a source tree: a checkout given with --src, and the code
in an offline kit (--make-offline-bundle, which setup.sh later passes as --src). A 0700 source directory
and a setuid file in it end up as 0755 and without the set-id bit: the installed directory's mode and
the set-id bits are the installer's, never the source's. python3 tests/sim_install_source_modes.py"""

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


# The real blocks, as install.sh runs them, not a copy that could drift from it.
src_block = between('if [ -n "$SRC" ]; then\n', 'elif [ -d "$CODE/.git" ]; then\n')
kit_start = '\tif git -C "$here" rev-parse >/dev/null 2>&1; then\n'
kit_block = kit_start + between(kit_start, '\techo "    irate-box $ver"\n')

check(
    "install.sh's --src copy sets the code directory 0755 and strips set-id bits",
    'chmod 755 "$CODE"' in src_block and 'find "$CODE" -perm /6000 -exec chmod ug-s {} +' in src_block,
    src_block,
)
check(
    "install.sh's offline kit sets its code directory 0755 and strips set-id bits",
    'chmod 755 "$kit/irate-box"' in kit_block
    and 'find "$kit/irate-box" -perm /6000 -exec chmod ug-s {} +' in kit_block,
    kit_block,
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
    victim = source_tree(src)
    code = T / "code"
    code.mkdir()
    code.chmod(0o700)  # an installed tree left at the source's old mode
    script = f'say() {{ :; }}\ndie() {{ echo "$*" >&2; exit 1; }}\nSRC={src}\nCODE={code}\n{src_block}'
    out = run_block(script, as_root)
    check(
        "a 0700 source through --src: the installed directory is 0755 and the setuid file has no set-id bit",
        out.returncode == 0 and mode(code) == 0o755 and mode(code / "leftover") & 0o6000 == 0,
        (out.returncode, out.stderr, shown(code), shown(code / "leftover")),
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


root = can_unshare()
if not root:
    print("note: no user namespace; the extract runs as this user and the hardening line is checked directly")
test_src(root)
test_kit(root)

print("\nfailures:", fails)
sys.exit(1 if fails else 0)
