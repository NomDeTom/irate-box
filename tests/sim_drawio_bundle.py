# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""draw.io's offline build as the hub installs it: the manifest comes from the NomDeTom/drawio
fork's irate-box-bundle.yml workflow (no git clone, no adapt script), the retired adapt code is
gone, and the librarian resolves the fork's irate-box-drawio-* artifact. The built-artifact check
is optional: with DRAWIO_BUNDLE (a built box bundle folder) and DRAWIO_RELEASE_ZIP (the public
release zip) set, it also checks the bundle marker and the modified offline page. An existing box
with the old git source stays listed and held, then moves to the bundle workflow on acceptance.
python3 tests/sim_drawio_bundle.py"""

import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

T = Path(tempfile.mkdtemp(prefix="drawio-bundle-"))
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


manifest = json.loads((REPO / "addons" / "drawio.json").read_text())
source = manifest.get("source", {})
check(
    "the manifest installs from the NomDeTom/drawio fork's irate-box-bundle workflow",
    source
    == {
        "type": "bundle",
        "repo": "NomDeTom/drawio",
        "branch": "offline",
        "workflow": "irate-box-bundle.yml",
        "pattern": "irate-box-drawio-*",
    },
    source,
)
EXPECTED_CONSENT = (
    "This downloads draw.io, JGraph's diagram editor (github.com/jgraph/drawio), as the offline build from "
    "github.com/NomDeTom/drawio. A new web add-on starts disabled. After you enable it, the hub serves it to the "
    "visitors that its Access setting lets open it. The offline build has no cloud storage, template gallery, web "
    "fonts or update check; a strict Content-Security-Policy stops every request outside the box. The app still "
    "contains links to draw.io's help and other sites; they open in a new page only when a visitor chooses them. "
    "Add draw.io?"
)
check(
    "  with the shared consent wording and the fork named in summary and consent",
    manifest.get("addon", {}).get("consent") == EXPECTED_CONSENT
    and "NomDeTom/drawio" in str(manifest.get("addon", {}).get("summary", ""))
    and "JGraph" in str(manifest.get("addon", {}).get("summary", "")),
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
    and not (REPO / "irate_box" / "library" / "adapt_drawio.py").exists()
    and not (REPO / "tests" / "sim_adapt_drawio.py").exists(),
)

builtin = manifests.load()
builtin_ids = {m["id"] for m in builtin}
folder_ids = {m["id"] for m in builtin if (m.get("menu") or {}).get("addons")}
try:
    manifests.check_local(manifest, "addons/drawio.json", builtin_ids, folder_ids)
    check("  it passes the local manifest checks", True)
except manifests.ManifestError as exc:
    check("  it passes the local manifest checks", False, str(exc))

(T / "apps.d" / "drawio.json").write_text(json.dumps(manifest))
librarian.reload_apps()
src = librarian.default_app_source("drawio")
check(
    "the librarian watches the fork's workflow artifact, with no pin",
    src
    == {
        "name": "drawio",
        "kind": "app",
        "type": "nightly-link",
        "repo": "NomDeTom/drawio",
        "workflow": "irate-box-bundle.yml",
        "branch": "offline",
        "pattern": "irate-box-drawio-*",
    },
    src,
)
run = {"id": 11, "event": "push", "head_repository": {"full_name": "NomDeTom/drawio"}, "head_branch": "offline"}
artifact = {
    "id": 13,
    "name": "irate-box-drawio-v32.8.8",
    "expired": False,
    "size_in_bytes": 456,
    "digest": "sha256:" + "b" * 64,
}
with mock.patch.object(
    librarian,
    "_api",
    side_effect=[{"workflow_runs": [run]}, {"artifacts": [artifact]}],
):
    resolved = librarian._resolve_nightly(src, None)
check(
    "the newest irate-box-drawio-* artifact resolves through nightly.link with GitHub's digest",
    resolved["url"] == "https://nightly.link/NomDeTom/drawio/actions/runs/11/irate-box-drawio-v32.8.8.zip"
    and resolved["sha256"] == "b" * 64
    and resolved["version"] == "run-11/13",
    resolved,
)

# An existing box that added draw.io from the old git source: its stored manifest names the
# retired adapt script and its sources.json still holds the git source.
old = json.loads(json.dumps(manifest))
old["source"] = {
    "type": "git",
    "repo": "https://github.com/jgraph/drawio",
    "branch": "dev",
    "pin": "84487b4891cbc0f32d7e30f34cf878c87cb1f414",
    "adapt": "adapt_drawio.py",
}
old["addon"]["consent"] = "old consent text"
(T / "apps.d" / "drawio.json").write_text(json.dumps(old))
(T / "addons-consent.json").write_text(
    json.dumps({"drawio": {"at": 1, "how": "catalogue", "consent": old["addon"]["consent"]}})
)
(T / "library" / "sources.json").write_text(
    json.dumps(
        {
            "policy": {},
            "sources": [
                {
                    "name": "drawio",
                    "kind": "app",
                    "type": "git",
                    "repo": "https://github.com/jgraph/drawio",
                    "branch": "dev",
                    "follow": "pinned",
                    "enabled": True,
                }
            ],
        }
    )
)
(T / "addons" / "drawio").mkdir()
(T / "addons" / "drawio" / "index.html").write_text("old")
loaded, errors = manifests.load_local(builtin=builtin)
check(
    "an old git manifest naming the retired adapt script still loads as added",
    [m["id"] for m in loaded] == ["drawio"] and not errors,
    (loaded, errors),
)
librarian.reload_apps()
state = S.catalogue_sync()
check(
    "  the new catalogue entry waits for the owner's consent, keeping the old copy",
    state.get("drawio", {}).get("status") == "held"
    and json.loads((T / "apps.d" / "drawio.json").read_text())["source"]["type"] == "git",
    state.get("drawio"),
)
started = []
S.library_start = lambda action, fn, kind="all": started.append(action) or True
code, body = S.local_addons_action({"action": "accept", "id": "drawio", "agree": True})
sources = {s["name"]: s for s in librarian.load_config()["sources"]}
check(
    "accepting moves the stored source from the old git clone to the fork's bundle workflow",
    code == 200
    and sources.get("drawio")
    == {
        "name": "drawio",
        "kind": "app",
        "type": "nightly-link",
        "repo": "NomDeTom/drawio",
        "workflow": "irate-box-bundle.yml",
        "branch": "offline",
        "pattern": "irate-box-drawio-*",
        "enabled": True,
    },
    (code, body, sources.get("drawio")),
)
seen = []


def fake_fetch_app(src, cand):
    seen.append(src)
    path = T / "library" / "apps" / "drawio.zip"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"zip")
    return path, {"app": "drawio", "commit": "c" * 40, "ref": "v32.8.8", "built": "2026-12-16T00:00:00Z", "run": 11}


cand = {
    "version": "run-11/13",
    "url": "https://nightly.link/NomDeTom/drawio/actions/runs/11/irate-box-drawio-v32.8.8.zip",
    "size": 1,
    "zip": True,
    "label": "run 11 (offline), artifact irate-box-drawio-v32.8.8",
    "auth": None,
}
with (
    mock.patch.object(librarian, "resolve", return_value=cand),
    mock.patch.object(librarian, "fetch_app", side_effect=fake_fetch_app),
):
    outcome = librarian.update(["drawio"], mode="fetch", log=lambda *_: None)
check(
    "  and the next update fetches the bundle artifact, not the old git clone",
    bool(seen)
    and seen[0]["type"] == "nightly-link"
    and seen[0]["repo"] == "NomDeTom/drawio"
    and seen[0]["workflow"] == "irate-box-bundle.yml"
    and "downloaded" in outcome.get("drawio", ""),
    (outcome, seen),
)

bundle_dir = os.environ.get("DRAWIO_BUNDLE")
release_zip = os.environ.get("DRAWIO_RELEASE_ZIP")


def offline_page_problems(page):
    problems = []
    if "<!-- drawio-offline:" not in page:
        problems.append("no modified-copy note")
    if "default-src 'self';" not in page:
        problems.append("no strict CSP")
    if 'rel="manifest"' in page or 'rel="canonical"' in page:
        problems.append("manifest or canonical link")
    if re.search(r'<(?:script|link|img)[^>]+(?:src|href)=["\']https?://', page, re.I):
        problems.append("outside resource")
    return problems


if bundle_dir and release_zip:
    bundle = Path(bundle_dir)
    marker = json.loads((bundle / "irate-box-bundle.json").read_text())
    page = (bundle / "index.html").read_text(encoding="utf-8")
    pre = (bundle / "js" / "PreConfig.js").read_text(encoding="utf-8")
    check(
        "the box bundle carries the hub marker, index.html, LICENSE and the modified offline page",
        marker.get("app") == "drawio"
        and marker.get("repository") == "NomDeTom/drawio"
        and re.fullmatch(r"v[0-9]+(\.[0-9]+)+(-[0-9]+)?", str(marker.get("ref", ""))) is not None
        and re.fullmatch(r"[0-9a-f]{40}", str(marker.get("commit", ""))) is not None
        and (bundle / "index.html").is_file()
        and (bundle / "LICENSE").is_file()
        and not offline_page_problems(page)
        and 'defaultMode: "device"' in pre
        and "disableUpdate: true" in pre
        and "noExitBtn: true" in pre,
        (marker, offline_page_problems(page)),
    )
    with zipfile.ZipFile(release_zip) as zf:
        release_names = zf.namelist()
        public_page = zf.read("index.html").decode("utf-8")
    check(
        "the public release zip has index.html at its root, LICENSE, no hub marker, and the same offline page",
        "index.html" in release_names
        and "LICENSE" in release_names
        and "irate-box-bundle.json" not in release_names
        and not offline_page_problems(public_page),
        (offline_page_problems(public_page), [n for n in release_names if n.endswith(".json")][:5]),
    )
else:
    print("SKIP the built box bundle and public zip (set DRAWIO_BUNDLE and DRAWIO_RELEASE_ZIP)")

print(f"failures: {fails}")
sys.exit(1 if fails else 0)
