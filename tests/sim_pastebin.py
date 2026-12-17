# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The paste bin (store.py's pastebin namespace, one file per paste): create and read by an
unguessable URL-safe id, no overwrite, expiry by the hub clock, the size and live-paste caps,
the per-person storage share, the old single pastebin text migrated with the default expiry,
and the admin setting's range refused by a running hub; old /pastebin.html redirects in paste
bin mode. python3 tests/sim_pastebin.py"""

import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from freeport import free_port

from irate_box.hub import store

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info!r}"))
    fails += not cond


class Clock:
    def __init__(self, t):
        self.t = t

    def ticks(self):
        return self.t


class Handler:
    def __init__(self, method="GET", body=b"", headers=None):
        self.command = method
        self.headers = {"Content-Length": str(len(body)), **(headers or {})} if body else dict(headers or {})
        self.rfile = io.BytesIO(body)
        self.code = None
        self.body = b""
        self.sent = {}

    def send_response(self, code):
        self.code = code

    def send_header(self, key, value):
        self.sent[key] = value

    def end_headers(self):
        pass

    @property
    def wfile(self):
        return self

    def write(self, data):
        self.body += data

    def json(self):
        return json.loads(self.body or b"{}")


def call(s, method, path, body=b"", **headers):
    h = Handler(method, body, headers)
    handled = store.handle(h, method, path, s)
    return handled, h


def paste_call(s, text, **headers):
    body = json.dumps({"text": text}).encode()
    headers.setdefault("Content-Type", "application/json")
    return call(s, "POST", "/api/v2/pastebin/", body, **headers)


T = Path(tempfile.mkdtemp(prefix="pastebin-"))
try:
    # --- create, read, no overwrite, old endpoint retired -------------------------------
    store.PASTE_TTL = 24 * 3600
    clock = Clock(1000)
    s = store.Store(T / "main", clock)
    handled, h = paste_call(s, "a config\nline two")
    data = h.json()
    check(
        "a paste is created with an unguessable id, its link and its expiry",
        handled
        and h.code == 201
        and re.fullmatch(r"[A-Za-z0-9_-]{22,64}", data.get("id", ""))
        and data.get("path") == f"/notepad.html#paste={data['id']}"
        and data.get("ttl") == 24 * 3600
        and data.get("expires_in") == 24 * 3600,
        (h.code, data),
    )
    pid = data["id"]
    handled, h2 = call(s, "GET", f"/api/v2/pastebin/{pid}")
    got = h2.json()
    check(
        "  and read back whole, with its expiry left",
        handled
        and h2.code == 200
        and got.get("text") == "a config\nline two"
        and got.get("ttl") == 24 * 3600
        and got.get("expires_in") == 24 * 3600,
        (h2.code, got),
    )
    handled, h3 = call(s, "PUT", f"/api/v2/pastebin/{pid}", json.dumps({"text": "overwritten"}).encode())
    handled, h4 = call(s, "GET", f"/api/v2/pastebin/{pid}")
    check(
        "  a paste cannot be overwritten",
        handled and h3.code == 405 and h4.code == 200 and h4.json()["text"] == "a config\nline two",
        (h3.code, h3.body, h4.body),
    )
    handled, h5 = call(s, "DELETE", f"/api/v2/pastebin/{pid}")
    check("  nor deleted through the paste API", handled and h5.code == 405, h5.code)
    for blank in ("", "   \n\t  "):
        handled, hblank = paste_call(s, blank)
        check(
            f"  an empty or whitespace-only paste ({blank!r}) is refused with 400",
            handled and hblank.code == 400 and "empty" in hblank.json().get("error", "").lower(),
            (hblank.code, hblank.body),
        )
    handled, h6 = call(s, "PUT", "/api/v2/pastebin/text", json.dumps({"text": "old key"}).encode())
    handled, h7 = call(s, "GET", "/api/v2/pastebin/text")
    check(
        "  the old shared pastebin/text endpoint no longer reads or writes a paste",
        handled and h6.code == 405 and h7.code == 404,
        (h6.code, h7.code),
    )

    # --- expiry by the hub clock --------------------------------------------------------
    clock.t = 2000
    handled, h = paste_call(s, "expires soon")
    exp = h.json()
    clock.t = 2000 + 24 * 3600 - 1
    handled, hlive = call(s, "GET", f"/api/v2/pastebin/{exp['id']}")
    clock.t = 2000 + 24 * 3600
    handled, hdead = call(s, "GET", f"/api/v2/pastebin/{exp['id']}")
    handled, hafter = call(s, "GET", f"/api/v2/pastebin/{exp['id']}")
    check(
        "a paste lives until its hub-clock expiry, then its link says expired and it is gone",
        hlive.code == 200
        and hdead.code == 410
        and "expired" in hdead.json().get("error", "").lower()
        and hafter.code == 404
        and not (T / "main" / "pastebin" / exp["id"]).exists(),
        (hlive.code, hdead.code, hdead.body, hafter.code),
    )
    # The first paste was made at tick 1000: it expired too, and a read cleans up others.
    check("  expired pastes are pruned from the store", not (T / "main" / "pastebin" / pid).exists())

    # --- size and live-paste caps -------------------------------------------------------
    clock.t = 10_000
    body = json.dumps({"text": "x" * (store.PASTE_MAX + 1)}).encode()
    handled, hbig = call(s, "POST", "/api/v2/pastebin/", body, **{"Content-Type": "application/json"})
    check("a paste larger than 256 KB is refused", handled and hbig.code == 413, (hbig.code, hbig.body[:120]))
    check("  and the cap is 256 KB", store.PASTE_MAX == 256 * 1024)
    saved_max_live = store.PASTE_MAX_LIVE
    store.PASTE_MAX_LIVE = 2
    try:
        made = [paste_call(s, f"one {i}")[1].json()["id"] for i in range(2)]
        handled, hcap = paste_call(s, "three")
        check(
            "at the live-paste cap a new paste is refused and nobody's paste is deleted",
            handled
            and hcap.code == 507
            and "live pastes" in hcap.json().get("error", "")
            and all((T / "main" / "pastebin" / i).exists() for i in made),
            (hcap.code, hcap.body, made),
        )
        clock.t += 24 * 3600
        handled, hagain = paste_call(s, "after expiry")
        check(
            "  expired pastes are pruned first, so their room is free again",
            handled and hagain.code == 201 and hagain.json()["id"] not in made,
            (hagain.code, hagain.body),
        )
    finally:
        store.PASTE_MAX_LIVE = saved_max_live
    check("  the live-paste cap is 200", saved_max_live == 200)

    # --- per-person daily storage share -------------------------------------------------
    saved = (store.MAX_TOTAL, store.SHARE, store.IDENTITY, store.ADMIN)
    store.MAX_TOTAL, store.SHARE = 5000, lambda: "quarter"
    store.IDENTITY = lambda handler: handler.headers.get("X-Who")
    store.ADMIN = lambda handler: handler.headers.get("X-Admin") == "1"
    try:
        clock.t = 20_000
        handled, hshare = paste_call(s, "y" * 2000, **{"X-Who": "person-a"})
        handled, hadmin = paste_call(s, "z" * 2000, **{"X-Who": "person-a", "X-Admin": "1"})
        check(
            "the store's daily storage share applies to paste creation, with the admin bypass",
            handled and hshare.code == 429 and hadmin.code == 201,
            (hshare.code, hshare.body, hadmin.code, hadmin.body[:120]),
        )
    finally:
        store.MAX_TOTAL, store.SHARE, store.IDENTITY, store.ADMIN = saved

    # --- the old single pastebin text migrates ------------------------------------------
    old_store = T / "migrate"
    (old_store / "pastebin").mkdir(parents=True)
    old_path = old_store / "pastebin" / "text"
    old_path.write_text(json.dumps({"text": "old config", "updated": 1}))
    store.PASTE_TTL = 72 * 3600  # the default 24 hours still applies to the migrated paste
    mclock = Clock(5000)
    ms = store.Store(old_store, mclock)
    migrated = ms.migrate_pastes()
    check(
        "the old pastebin text becomes one paste with the default 24-hour expiry from now",
        migrated
        and migrated.get("text") == "old config"
        and migrated.get("created") == 5000
        and migrated.get("expires") == 5000 + 24 * 3600
        and re.fullmatch(r"[A-Za-z0-9_-]{22,64}", migrated.get("id", ""))
        and not old_path.exists(),
        migrated,
    )
    handled, hm = call(ms, "GET", f"/api/v2/pastebin/{migrated['id']}")
    check(
        "  and the migrated paste is readable",
        handled and hm.code == 200 and hm.json()["text"] == "old config",
        hm.body,
    )
    empty_store = T / "migrate-empty"
    (empty_store / "pastebin").mkdir(parents=True)
    empty_path = empty_store / "pastebin" / "text"
    empty_path.write_text(json.dumps({"text": "", "updated": 1}))
    es = store.Store(empty_store, Clock(6000))
    check("  an empty old pastebin text is just retired", es.migrate_pastes() is None and not empty_path.exists())

    # --- the hub setting refuses out-of-range values, and the tile choice changes the tile ---
    state = Path(tempfile.mkdtemp(prefix="pastebin-hub-"))
    port = free_port()
    SECRET = "c" * 64
    env = dict(
        os.environ,
        HUB_FRONT_SECRET=SECRET,
        HUB_STATE_DIR=str(state),
        HUB_ETC_DIR=str(state),
        PORT=str(port),
        HUB_BIND="127.0.0.1",
    )
    hub = subprocess.Popen(
        [str(REPO / "irate-box"), "server"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

    def go(method, path, body=None, admin=False, https=False, extra=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        headers = {
            "Host": f"127.0.0.1:{port}",
            "Content-Type": "application/json",
            "Origin": f"http://127.0.0.1:{port}",
            "Sec-Fetch-Site": "same-origin",
        }
        if https:
            headers.update({"X-Forwarded-For": "192.168.4.20", "X-Forwarded-Proto": "https"})
        if admin:
            headers.update({"X-Irate-Front": SECRET, "X-Irate-Admin": "1"})
        headers.update(extra or {})
        c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=headers)
        r = c.getresponse()
        raw = r.read()
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            data = raw.decode("utf-8", "replace")
        return r.status, data

    try:
        for _ in range(300):
            try:
                http.client.HTTPConnection("127.0.0.1", port, timeout=1).request("GET", "/status")
                break
            except OSError:
                time.sleep(0.1)
        st, settings = go("GET", "/admin/settings", admin=True)
        check(
            "the hub defaults: pastes kept 24 hours, the Notepad tile",
            st == 200 and settings.get("paste_ttl_hours") == 24 and settings.get("notepad_tile") == "notepad",
            (st, settings.get("paste_ttl_hours"), settings.get("notepad_tile")),
        )
        for bad in (0, 73, -1, "24", True, 1.5, None):
            st, _ = go("POST", "/admin/settings", {"paste_ttl_hours": bad}, admin=True)
            _, cur = go("GET", "/admin/settings", admin=True)
            check(
                f"  the server refuses paste_ttl_hours={bad!r} and keeps 24",
                st == 400 and cur.get("paste_ttl_hours") == 24,
                (st, cur.get("paste_ttl_hours")),
            )
        st, _ = go("POST", "/admin/settings", {"notepad_tile": "nonsense"}, admin=True)
        check("  the server refuses an unknown tile choice", st == 400, st)

        st, _ = go("POST", "/admin/settings", {"paste_ttl_hours": 72}, admin=True)
        st1, one = go("POST", "/api/v2/pastebin/", {"text": "kept for 72 hours"})
        go("POST", "/admin/settings", {"paste_ttl_hours": 1}, admin=True)
        st2, two = go("POST", "/api/v2/pastebin/", {"text": "kept for 1 hour"})
        st3, first = go("GET", f"/api/v2/pastebin/{one.get('id', '')}")
        check(
            "the setting applies to new pastes only; existing pastes keep their expiry",
            st == 200
            and st1 == 201
            and one.get("ttl") == 72 * 3600
            and st2 == 201
            and two.get("ttl") == 3600
            and st3 == 200
            and first.get("ttl") == 72 * 3600,
            (st, st1, one.get("ttl"), st2, two.get("ttl"), st3, first.get("ttl")),
        )
        st, _ = go("POST", "/admin/settings", {"notepad_tile": "pastebin"}, admin=True)
        _, home = go("GET", "/")
        check(
            "the paste bin tile choice names and opens the composite page in paste bin mode",
            st == 200
            and '<span class="name">Paste bin</span>' in home
            and 'href="/notepad.html#paste"' in home
            and '<span class="name">Notepad</span>' not in home,
            home[:400] if isinstance(home, str) else home,
        )
        st, _ = go("POST", "/admin/settings", {"notepad_tile": "notepad"}, admin=True)
        _, home = go("GET", "/")
        check(
            "  and choosing Notepad brings back the single Notepad tile",
            st == 200
            and '<span class="name">Notepad</span>' in home
            and 'href="/notepad.html"' in home
            and '<span class="name">Paste bin</span>' not in home,
            home[:400] if isinstance(home, str) else home,
        )

        # Clearing every paste: admin-only, HTTPS-only, notepad untouched.
        st_note, _ = go("PUT", "/api/v2/notepad/text", {"text": "keep the notepad text"})
        st_paste, first_new = go("POST", "/api/v2/pastebin/", {"text": "clear me"})
        first_new_id = first_new.get("id", "")
        st_paste2, new_paste = go("POST", "/api/v2/pastebin/", {"text": "clear me too"})
        paste_id = new_paste.get("id", "")
        st_snapshot, snapshot = go("GET", "/admin/store", admin=True)
        check(
            "the User data page's Pastes count says how many live pastes there are",
            st_snapshot == 200 and snapshot.get("pastes") == 4,
            (st_snapshot, snapshot.get("pastes")),
        )
        st_refused_no_admin, _ = go("POST", "/admin/pastebin/clear", {}, https=True)
        st_refused_front_only, _ = go("POST", "/admin/pastebin/clear", {}, https=True, extra={"X-Irate-Front": SECRET})
        st_refused_http, _ = go("POST", "/admin/pastebin/clear", {}, admin=True)
        st_still, still_there = go("GET", f"/api/v2/pastebin/{paste_id}")
        check(
            "clearing all pastes is refused without the admin or over plain HTTP, and pastes stay",
            st_refused_no_admin == 403
            and st_refused_front_only == 403
            and st_refused_http == 403
            and st_still == 200
            and still_there.get("id") == paste_id,
            (st_refused_no_admin, st_refused_front_only, st_refused_http, st_still, still_there),
        )
        st_clear, cleared = go("POST", "/admin/pastebin/clear", {}, admin=True, https=True)
        st_after_one, after_one = go("GET", f"/api/v2/pastebin/{one.get('id', '')}")
        st_after_two, after_two = go("GET", f"/api/v2/pastebin/{two.get('id', '')}")
        st_after_first_new, after_first_new = go("GET", f"/api/v2/pastebin/{first_new_id}")
        st_after_new, after_new = go("GET", f"/api/v2/pastebin/{paste_id}")
        st_note_get, note = go("GET", "/api/v2/notepad/text")
        st_clear_again, cleared_again = go("POST", "/admin/pastebin/clear", {}, admin=True, https=True)
        st_zero, zero = go("GET", "/admin/store", admin=True)
        check(
            "clearing all pastes deletes every paste, says how many, and leaves the notepad text",
            st_note == 200
            and st_paste == 201
            and st_paste2 == 201
            and st_clear == 200
            and cleared.get("removed") == 4
            and st_after_one == 404
            and st_after_two == 404
            and st_after_first_new == 404
            and st_after_new == 404
            and st_note_get == 200
            and note.get("text") == "keep the notepad text"
            and st_clear_again == 200
            and cleared_again.get("removed") == 0
            and st_zero == 200
            and zero.get("pastes") == 0,
            (
                st_note,
                st_paste,
                st_clear,
                cleared,
                st_after_one,
                st_after_two,
                st_after_first_new,
                st_after_new,
                note,
                cleared_again,
            ),
        )
    finally:
        hub.terminate()
        try:
            hub.wait(timeout=10)
        except subprocess.TimeoutExpired:
            hub.kill()
        shutil.rmtree(state, ignore_errors=True)

    # --- the old page redirects to paste bin mode ---------------------------------------
    paste_page = (REPO / "web" / "pastebin.html").read_text(encoding="utf-8")
    check(
        "old /pastebin.html redirects to the new page in paste bin mode",
        'http-equiv="refresh"' in paste_page and "url=/notepad.html#paste" in paste_page,
        paste_page[:300],
    )
finally:
    shutil.rmtree(T, ignore_errors=True)
print("ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
