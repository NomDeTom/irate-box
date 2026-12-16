# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The offline kit's apps (install.sh --make-offline-bundle): a box making a kit of itself (--apps) uses its installed
copies, with no download (GitHub's API limit is 60 an hour without a token); only an app it lacks is downloaded, and
only a download that fails counts as missing. The loop is taken from install.sh as it is and run with a librarian
that always fails. python3 tests/sim_bundle_apps.py"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info}"))
    fails += not cond


inst = (REPO / "install.sh").read_text()
loop = re.search(r"(?ms)^\tfor app in draw mermaid svg serial tools room flasher; do\n.*?^\tdone\n", inst).group(0)
T = Path(tempfile.mkdtemp(prefix="bundle-apps-"))
(T / "here").mkdir()
# The librarian, failing as it does when GitHub's API limit is reached.
(T / "here" / "irate-box").write_text("#!/bin/sh\necho 'librarian: GitHub API rate limit reached' >&2\nexit 1\n")
(T / "here" / "irate-box").chmod(0o755)


def run(apps, room):
    for d in apps:
        (T / "apps" / d).mkdir(parents=True, exist_ok=True)
        (T / "apps" / d / "index.html").write_text(d)
    if room:
        (T / "room" / "dist").mkdir(parents=True, exist_ok=True)
        (T / "room" / "dist" / "index.js").write_text("room")
    script = (
        f'set -e\nhere="{T}/here"; kit="{T}/kit"; APPS_SRC="{T}/apps"; ROOM="{T}/room"; MISSING_N=0\n'
        f'tmp="$(mktemp -d)"\n{loop}echo "MISSING=$MISSING_N"\n'
    )
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True).stdout


out = run(["draw", "mermaid", "svg", "serial", "tools", "flasher"], room=True)
check(
    "a box making a kit of itself: every app its installed copy, nothing downloaded, nothing missing",
    "MISSING=0" in out
    and out.count("this box's installed copy") == 7
    and "Missing" not in out
    and all(
        (T / "kit" / "apps" / a).exists() for a in ("draw", "mermaid", "svg", "serial", "tools", "flasher", "room")
    ),
    out,
)
shutil.rmtree(T / "apps", ignore_errors=True)
shutil.rmtree(T / "kit", ignore_errors=True)
out = run(["draw"], room=True)
check(
    "  an app it lacks: downloaded, and missing only when that fails (once each)",
    "MISSING=5" in out and out.count("Missing offline component") == 5 and out.count("this box's installed copy") == 2,
    out,
)
shutil.rmtree(T, ignore_errors=True)

# --- optional add-ons in the kit (--with-addons) and their installation from it
addons_match = re.search(r'(?ms)^\tif \[ -n "\$WITH_ADDONS" \]; then\n.*?^\tfi\n', inst)
check("install.sh has the optional --with-addons step in the kit builder", addons_match is not None)
check(
    "  and normal install takes --addons and installs through librarian install-addon",
    "--with-addons)" in inst
    and "--addons)" in inst
    and '--addons "$here/addons"' in inst
    and "librarian install-addon" in inst,
)
A = Path(tempfile.mkdtemp(prefix="bundle-addons-"))
(A / "here" / "addons").mkdir(parents=True)
(A / "here" / "addons" / "jspaint.json").write_text((REPO / "addons" / "jspaint.json").read_text())
(A / "here" / "addons" / "drawio.json").write_text((REPO / "addons" / "drawio.json").read_text())
calls = A / "calls"
(A / "here" / "irate-box").write_text(
    f"""#!/bin/sh
echo "$@" >> "{calls}"
if [ "$1 $2" = "librarian app-fetch" ] && [ -f "$HUB_STATE_DIR/apps.d/$3.json" ]; then
  mkdir -p "$HUB_STATE_DIR/library/apps"
  printf 'PK\\003\\004fake' > "$HUB_STATE_DIR/library/apps/$3.zip"
  echo "$HUB_STATE_DIR/library/apps/$3.zip"
  echo "$3: abcdef1 (offline, built 2026-12-16T00:00:00Z)" >&2
  exit 0
fi
exit 1
"""
)
(A / "here" / "irate-box").chmod(0o755)
(A / "failing" / "addons").mkdir(parents=True)
(A / "failing" / "addons" / "jspaint.json").write_text((REPO / "addons" / "jspaint.json").read_text())
(A / "failing" / "irate-box").write_text("#!/bin/sh\necho 'librarian: GitHub API rate limit reached' >&2\nexit 1\n")
(A / "failing" / "irate-box").chmod(0o755)


def run_addons(name, with_addons, installed=False, fail_fetch=False):
    kit = A / f"kit-{name}"
    kit.mkdir()
    tmp = A / f"tmp-{name}"
    (tmp / "library").mkdir(parents=True)
    state = A / f"state-{name}"
    apps = A / f"apps-{name}"
    apps.mkdir()
    here = A / ("failing" if fail_fetch else "here")
    if installed:
        (state / "addons" / "jspaint").mkdir(parents=True)
        (state / "addons" / "jspaint" / "index.html").write_text("installed")
        (state / "addons" / "jspaint" / "irate-box-bundle.json").write_text('{"app": "jspaint"}\n')
    before = calls.read_text() if calls.exists() else ""
    block = addons_match.group(0) if addons_match else ""
    script = (
        f"set -e\n"
        f'here="{here}"; kit="{kit}"; tmp="{tmp}"; STATE="{state}"; APPS_SRC="{apps}"; MISSING_N=0\n'
        f'WITH_ADDONS="{with_addons}"\n'
        f'die() {{ echo "$*" >&2; exit 1; }}\n'
        f'{block}echo "MISSING=$MISSING_N"\n'
    )
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True).stdout
    after = calls.read_text() if calls.exists() else ""
    return out, kit, after[len(before) :].strip()


out, kit, called = run_addons("jspaint", "jspaint")
check(
    "a kit made with --with-addons jspaint fetches the add-on through librarian app-fetch",
    "MISSING=0" in out
    and (kit / "addons" / "jspaint.zip").is_file()
    and (kit / "addons" / "jspaint.json").is_file()
    and called == "librarian app-fetch jspaint",
    (out, called, sorted(p.name for p in (kit / "addons").glob("*"))),
)
out, kit, called = run_addons("both", "jspaint,drawio")
check(
    "a kit made with --with-addons jspaint,drawio fetches both add-ons",
    "MISSING=0" in out
    and (kit / "addons" / "jspaint.zip").is_file()
    and (kit / "addons" / "drawio.zip").is_file()
    and (kit / "addons" / "drawio.json").is_file()
    and set(called.splitlines()) == {"librarian app-fetch jspaint", "librarian app-fetch drawio"},
    (out, called),
)
out, kit, called = run_addons("none", "")
check(
    "a kit made without --with-addons has no add-on",
    "MISSING=0" in out and not (kit / "addons" / "jspaint.zip").exists() and called == "",
    (out, called),
)
out, kit, called = run_addons("installed", "jspaint", installed=True)
with zipfile.ZipFile(kit / "addons" / "jspaint.zip") as zf:
    installed_names = set(zf.namelist())
check(
    "a box making a kit of itself copies its installed add-on, with no download",
    "MISSING=0" in out
    and "this box's installed add-on" in out
    and {"index.html", "irate-box-bundle.json"} <= installed_names
    and called == "",
    (out, called, sorted(installed_names)),
)
out, kit, called = run_addons("missing", "jspaint", fail_fetch=True)
check(
    "a download that fails leaves the add-on out, said as missing",
    "MISSING=1" in out
    and "Missing offline component: the jspaint add-on" in out
    and not (kit / "addons" / "jspaint.zip").exists(),
    out,
)

# Installing from the kit layout uses librarian install_local: manifest in apps.d, consent and
# source recorded, files under addons/<id>/, and it starts off like any added add-on.
C = A / "cli"
(C / "library").mkdir(parents=True)
bundle_zip = C / "jspaint.zip"
with zipfile.ZipFile(bundle_zip, "w") as zf:
    zf.writestr(
        "irate-box-bundle.json",
        '{"app": "jspaint", "commit": "' + "a" * 40 + '", "ref": "offline", "built": "2026-12-16"}',
    )
    zf.writestr("index.html", "<!doctype html><title>JS Paint</title>")
env = dict(os.environ, HUB_STATE_DIR=str(C), HUB_ETC_DIR=str(C))
result = subprocess.run(
    [
        str(REPO / "irate-box"),
        "librarian",
        "install-addon",
        str(A / "here" / "addons" / "jspaint.json"),
        str(bundle_zip),
    ],
    env=env,
    capture_output=True,
    text=True,
)

sources = (
    {s["name"]: s for s in json.loads((C / "library" / "sources.json").read_text())["sources"]}
    if (C / "library" / "sources.json").exists()
    else {}
)
consent = json.loads((C / "addons-consent.json").read_text()) if (C / "addons-consent.json").exists() else {}
check(
    "installing from a kit: the bundle is in addons/jspaint, its manifest in apps.d, consent and source recorded",
    result.returncode == 0
    and (C / "addons" / "jspaint" / "index.html").is_file()
    and (C / "addons" / "jspaint" / "irate-box-bundle.json").is_file()
    and json.loads((C / "apps.d" / "jspaint.json").read_text())["source"]["type"] == "bundle"
    and consent.get("jspaint", {}).get("how") == "catalogue"
    and sources.get("jspaint", {}).get("type") == "nightly-link"
    and sources.get("jspaint", {}).get("repo") == "NomDeTom/jspaint",
    (result.returncode, result.stderr, consent, sources),
)
shutil.rmtree(A, ignore_errors=True)
print("ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
