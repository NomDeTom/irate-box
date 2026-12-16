# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""JS Paint's offline build as the hub installs it: the manifest comes from the NomDeTom/jspaint
fork's bundle workflow (no git clone, no adapt script), the retired adapt code and test are gone,
and the librarian resolves the fork's irate-box-jspaint-* artifact. The built-artifact check is
optional: with JSPAINT_BUNDLE (a built box bundle folder) and JSPAINT_RELEASE_ZIP (the public
release zip) set, it also checks that the box bundle has the gallery switched on while the public
release has it off. python3 tests/sim_jspaint_bundle.py"""

import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

T = Path(tempfile.mkdtemp(prefix="jspaint-bundle-"))
for d in ("apps.d", "addons", "control", "library"):
    (T / d).mkdir()
os.environ["HUB_STATE_DIR"] = str(T)
os.environ["HUB_ETC_DIR"] = str(T)
os.environ["HUB_GIT_ROOT"] = str(T / "git")
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from irate_box.hub import manifests
from irate_box.hub import server as S
from irate_box.library import librarian

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info!r}"))
    fails += not cond


manifest = json.loads((REPO / "addons" / "jspaint.json").read_text())
source = manifest.get("source", {})
check(
    "the manifest installs from the NomDeTom/jspaint fork's bundle workflow",
    source
    == {
        "type": "bundle",
        "repo": "NomDeTom/jspaint",
        "branch": "offline",
        "workflow": "irate-box-bundle.yml",
        "pattern": "irate-box-jspaint-*",
    },
    source,
)
EXPECTED_CONSENT = (
    "This downloads JS Paint, Isaiah Odhner's MS Paint remake (github.com/1j01/jspaint), as the offline build "
    "from github.com/NomDeTom/jspaint. A new web add-on starts disabled. After you enable it, the hub serves it to "
    "the visitors that its Access setting lets open it. The offline build has no online sessions, Imgur upload or "
    "Load From URL, is English only, and leaves out PDF import and the Head Tracker; a strict "
    "Content-Security-Policy stops every request outside the box. Pictures can be saved to the device, or in this "
    "box's gallery, where anyone who can open the add-on can see them; the working autosave stays in this "
    "browser, where other web add-ons on the box can read it. Add JS Paint?"
)
check(
    "  and names the fork in its summary and consent, with the licence holder",
    all(
        "1j01" in str(manifest.get("addon", {}).get(k, ""))
        and "NomDeTom/jspaint" in str(manifest.get("addon", {}).get(k, ""))
        for k in ("summary", "consent")
    )
    and manifest.get("addon", {}).get("consent") == EXPECTED_CONSENT,
    manifest.get("addon"),
)
check(
    "  with a tile that needs its own page, and no outside connection",
    manifest.get("tile", {}).get("path") == manifest.get("needs") == "index.html"
    and not manifest.get("capabilities", {}).get("connect"),
    manifest,
)
check(
    "  and no adapt script left to run on the box",
    "adapt" not in source
    and not (REPO / "irate_box" / "library" / "adapt_jspaint.py").exists()
    and not (REPO / "tests" / "sim_adapt_jspaint.py").exists()
    and "sim_adapt_jspaint.py" not in (REPO / "tests" / "run.sh").read_text(),
)

builtin = manifests.load()
builtin_ids = {m["id"] for m in builtin}
folder_ids = {m["id"] for m in builtin if (m.get("menu") or {}).get("addons")}
try:
    manifests.check_local(manifest, "addons/jspaint.json", builtin_ids, folder_ids)
    check("  it passes the local manifest checks", True)
except manifests.ManifestError as exc:
    check("  it passes the local manifest checks", False, str(exc))

(T / "apps.d" / "jspaint.json").write_text(json.dumps(manifest))
librarian.reload_apps()
src = librarian.default_app_source("jspaint")
check(
    "the librarian watches the fork's workflow artifact, with no pin",
    src
    == {
        "name": "jspaint",
        "kind": "app",
        "type": "nightly-link",
        "repo": "NomDeTom/jspaint",
        "workflow": "irate-box-bundle.yml",
        "branch": "offline",
        "pattern": "irate-box-jspaint-*",
    },
    src,
)

run = {"id": 7, "event": "push", "head_repository": {"full_name": "NomDeTom/jspaint"}, "head_branch": "offline"}
artifact = {
    "id": 9,
    "name": "irate-box-jspaint-53be67a",
    "expired": False,
    "size_in_bytes": 123,
    "digest": "sha256:" + "a" * 64,
}
with mock.patch.object(
    librarian,
    "_api",
    side_effect=[{"workflow_runs": [run]}, {"artifacts": [artifact]}],
):
    resolved = librarian._resolve_nightly(src, None)
check(
    "the newest irate-box-jspaint-* artifact resolves through nightly.link with GitHub's digest",
    resolved["url"] == "https://nightly.link/NomDeTom/jspaint/actions/runs/7/irate-box-jspaint-53be67a.zip"
    and resolved["sha256"] == "a" * 64
    and resolved["version"] == "run-7/9",
    resolved,
)

# An existing box that added JS Paint from the old git source: its manifest names the retired
# adapt script, and its sources.json still holds the git source. It must stay listed and held
# until accepted, then its source must move to the fork's bundle workflow.
old = json.loads(json.dumps(manifest))
old["source"] = {
    "type": "git",
    "repo": "https://github.com/1j01/jspaint",
    "branch": "master",
    "pin": "53be67ab8c47cc0d2168899e7481bc04839c4c81",
    "adapt": "adapt_jspaint.py",
}
old["addon"]["consent"] = "old consent text"
(T / "apps.d" / "jspaint.json").write_text(json.dumps(old))
(T / "addons-consent.json").write_text(
    json.dumps({"jspaint": {"at": 1, "how": "catalogue", "consent": old["addon"]["consent"]}})
)
(T / "library" / "sources.json").write_text(
    json.dumps(
        {
            "policy": {},
            "sources": [
                {
                    "name": "jspaint",
                    "kind": "app",
                    "type": "git",
                    "repo": "https://github.com/1j01/jspaint",
                    "branch": "master",
                    "follow": "pinned",
                    "enabled": True,
                }
            ],
        }
    )
)
(T / "addons" / "jspaint").mkdir()
(T / "addons" / "jspaint" / "index.html").write_text("old")
loaded, errors = manifests.load_local(builtin=builtin)
check(
    "an old git manifest naming the retired adapt script still loads as added",
    [m["id"] for m in loaded] == ["jspaint"] and not errors,
    (loaded, errors),
)
librarian.reload_apps()
state = S.catalogue_sync()
check(
    "  the new catalogue entry waits for the owner's consent, keeping the old copy",
    state.get("jspaint", {}).get("status") == "held"
    and json.loads((T / "apps.d" / "jspaint.json").read_text())["source"]["type"] == "git",
    state.get("jspaint"),
)
started = []
S.library_start = lambda action, fn, kind="all": started.append(action) or True
code, body = S.local_addons_action({"action": "accept", "id": "jspaint", "agree": True})
sources = {s["name"]: s for s in librarian.load_config()["sources"]}
check(
    "accepting moves the stored source from the old git clone to the fork's bundle workflow",
    code == 200
    and sources.get("jspaint")
    == {
        "name": "jspaint",
        "kind": "app",
        "type": "nightly-link",
        "repo": "NomDeTom/jspaint",
        "workflow": "irate-box-bundle.yml",
        "branch": "offline",
        "pattern": "irate-box-jspaint-*",
        "enabled": True,
    },
    (code, body, sources.get("jspaint")),
)
seen = []


def fake_fetch_app(src, cand):
    seen.append(src)
    path = T / "library" / "apps" / "jspaint.zip"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"zip")
    return path, {"app": "jspaint", "commit": "a" * 40, "ref": "offline", "built": "2026-12-16T00:00:00Z", "run": 7}


cand = {
    "version": "run-7/9",
    "url": "https://nightly.link/NomDeTom/jspaint/actions/runs/7/irate-box-jspaint-a.zip",
    "size": 1,
    "zip": True,
    "label": "run 7 (offline), artifact irate-box-jspaint-a",
    "auth": None,
}
with (
    mock.patch.object(librarian, "resolve", return_value=cand),
    mock.patch.object(librarian, "fetch_app", side_effect=fake_fetch_app),
):
    outcome = librarian.update(["jspaint"], mode="fetch", log=lambda *_: None)
check(
    "  and the next update fetches the bundle artifact, not the old git clone",
    bool(seen)
    and seen[0]["type"] == "nightly-link"
    and seen[0]["repo"] == "NomDeTom/jspaint"
    and seen[0]["workflow"] == "irate-box-bundle.yml"
    and "downloaded" in outcome.get("jspaint", ""),
    (outcome, seen),
)

GALLERY_ITEMS = ("Save to the &box", "Open from the b&ox")


def gallery_in_tree(files):
    """What the File menu shows for this tree: the box-gallery.js switch, and the guarded items."""
    flag_text = files.get("box-gallery.js", "")
    match = re.findall(r"^window\.IRATE_BOX_GALLERY\s*=\s*(true|false);\s*$", flag_text, re.M)
    menus = files.get("src/menus.js", "")
    gated = re.search(
        r"\.\.\.\(window\.IRATE_BOX_GALLERY === true \? \[(.*?)\] : \[\]\)",
        menus,
        re.S,
    )
    items = gated.group(1) if gated else ""
    functions = files.get("src/functions.js", "")
    return {
        "valid": len(match) == 1 and bool(gated) and all(item in items for item in GALLERY_ITEMS),
        "flag": match[0] if match else None,
        "shown": bool(match and match[0] == "true" and gated and all(item in items for item in GALLERY_ITEMS)),
        "functions": "async function file_save_to_box()" in functions
        and "async function file_open_from_box()" in functions
        and 'box_bridge("save"' in functions
        and 'box_bridge("open"' in functions
        and "/addon-bridge.html" in functions,
    }


bundle_dir = os.environ.get("JSPAINT_BUNDLE")
release_zip = os.environ.get("JSPAINT_RELEASE_ZIP")
if bundle_dir and release_zip:
    bundle = Path(bundle_dir)
    files = {
        p.relative_to(bundle).as_posix(): p.read_text(errors="replace")
        for p in bundle.rglob("*")
        if p.is_file() and p.suffix in (".js", ".html", ".json")
    }
    box = gallery_in_tree(files)
    marker = json.loads(files.get("irate-box-bundle.json", "{}"))
    check(
        "the box bundle switches the gallery on and ships both File menu items and functions",
        box["valid"] and box["flag"] == "true" and box["shown"] and box["functions"],
        box,
    )
    check(
        "  and carries the hub marker and index.html",
        marker.get("app") == "jspaint"
        and re.fullmatch(r"[0-9a-f]{40}", str(marker.get("commit", ""))) is not None
        and (bundle / "index.html").is_file(),
        marker,
    )
    with zipfile.ZipFile(release_zip) as zf:
        release_names = zf.namelist()
        public = {
            name: zf.read(name).decode("utf-8", "replace")
            for name in release_names
            if name.endswith((".js", ".html", ".json"))
        }
    pub = gallery_in_tree(public)
    check(
        "the public release zip leaves the gallery off, with its items hidden, and has no hub marker",
        pub["valid"]
        and pub["flag"] == "false"
        and not pub["shown"]
        and pub["functions"]
        and "index.html" in release_names
        and "irate-box-bundle.json" not in release_names,
        pub,
    )
else:
    print("SKIP the built box bundle and public zip (set JSPAINT_BUNDLE and JSPAINT_RELEASE_ZIP)")

print(f"failures: {fails}")
sys.exit(1 if fails else 0)
