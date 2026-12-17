#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 NomDeTom
"""Irate-Box hub server: shoutbox, board, blob store, status, captive-portal target.

Serves web/ itself so a bare `./irate-box server` works; behind the web server
(nginx, or Caddy) the assets come off disk and only `/` and the API reach this process.
"""

import base64
import binascii
import hashlib
import hmac
import io
import ipaddress
import json
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from irate_box import confine, durable, finding, presets, security_levels, setup_code, validate
from irate_box.choices import CHOICES_RE as HEALTH_CHOICES_RE
from irate_box.hub import (
    access,
    accounts,
    appstore,
    appstore_admin,
    backup,
    board,
    cardhistory,
    ci,
    factory,
    flasher,
    gitrepos,
    hotspot,
    hubclock,
    jsonlog,
    kitauto,
    librarydrive,
    linkhistory,
    manifests,
    memhistory,
    meshbridge,
    notebooks,
    pagehistory,
    reach,
    refused,
    storage,
    store,
    svchistory,
    transport,
    uplink,
    watchlog,
)
from irate_box.library import firmware, holder, librarian, podcast, zimcheck
from irate_box.msg import M, render

CHECKOUT = Path(__file__).resolve().parents[2]  # irate_box/hub/server.py → the checkout
STATIC = CHECKOUT / "web"
# Mutable state lives outside the code directory so packaging can point it at
# /var/lib/hub and `apt purge` cannot eat anyone's messages.
STATE_DIR = Path(os.environ.get("HUB_STATE_DIR", CHECKOUT))
# install.sh's copy of /etc/hub/install-options in the state folder (/etc/hub is not readable
# by the hub); what install.sh recorded as added, and the doctor's source of its version.
INSTALL_OPTIONS = STATE_DIR / "install-options"
DATA_FILE = STATE_DIR / "messages.json"
MAX_MESSAGES = 200
# Shoutbox entries expire against powered-on time, not the wall clock, which does not
# exist on this hardware. See hubclock.py.
SHOUT_TTL = 24 * 3600
PORT = int(os.environ.get("PORT", 8000))
BIND = os.environ.get(
    "HUB_BIND", "127.0.0.1"
)  # the web server fronts it; set another address only with a protected front
# Where captive-portal probes are sent. Unset, the redirect is relative and lands on
# whatever address the probe arrived at -- fine on localhost, and on the AP every name
# resolves to the hub anyway. The Pi's unit sets the real origin, http://192.168.4.1/,
# so the sign-in sheet shows an address a guest can type again later.
HUB_URL = os.environ.get("HUB_URL", "/")
# The hotspot's own subnet (the AP add-on sets it). A guest from it who arrives under any other
# name -- a site they typed, which every name resolves to there -- is sent to HUB_URL too, so
# the address bar shows the hub's address and the browser keeps one site's storage (names,
# theme) rather than one per name typed. Guests on the owner's LAN are never redirected.
try:
    AP_NET = ipaddress.ip_network(os.environ["HUB_AP_NET"]) if os.environ.get("HUB_AP_NET") else None
except ValueError:
    AP_NET = None
HUB_HOST = urlparse(HUB_URL).hostname if HUB_URL.startswith(("http://", "https://")) else None
# Without HUB_AP_NET and an absolute HUB_URL set, the hotspot's own (root/ap.py: 192.168.4.1/24) are
# used while the root helper says it is up (control/ap.json), and never otherwise: a home network
# that happens to be 192.168.4.0/24 is not the hotspot.
HOTSPOT_NET = ipaddress.ip_network("192.168.4.0/24")
HOTSPOT_URL = "http://192.168.4.1/"
_ap_up = {"mtime": None, "up": False}


def hotspot_up():
    path = STATE_DIR / "control" / "ap.json"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return False
    if _ap_up["mtime"] != mtime:
        try:
            _ap_up["up"] = bool(json.loads(path.read_text()).get("up"))
        except (OSError, ValueError, AttributeError):
            _ap_up["up"] = False
        _ap_up["mtime"] = mtime
    return _ap_up["up"]


def ap_net():
    return AP_NET or (HOTSPOT_NET if hotspot_up() else None)


def hub_host():
    return HUB_HOST or (urlparse(HOTSPOT_URL).hostname if hotspot_up() else None)


CLOCK = hubclock.HubClock(STATE_DIR / "clock.json")
BOARD = board.Board(STATE_DIR / "board.json", CLOCK)
# Excalidraw's storage API and the saved-work gallery. See store.py.
STORE = store.Store(STATE_DIR / "store", CLOCK)
# The file drop: guests' files for each other, apart from the store's budget. See store.Drop.
DROP = store.Drop(STATE_DIR / "drop", CLOCK)

# Hosts and paths used by OSes to detect captive portals.
# We redirect them to the hub, which triggers the "sign in to network" popup.
CAPTIVE_HOSTS = {
    "captive.apple.com",
    "www.apple.com",
    "connectivitycheck.gstatic.com",
    "clients3.google.com",
    "connectivitycheck.android.com",
    "www.msftconnecttest.com",
    "www.msftncsi.com",
    "detectportal.firefox.com",
    "nmcheck.gnome.org",
}

CAPTIVE_PATHS = {
    "/hotspot-detect.html",  # iOS / macOS
    "/library/test/success.html",  # older iOS
    "/generate_204",  # Android
    "/gen_204",  # Android's fallback probe (www.google.com); a 404 there reads as "no internet"
    "/connecttest.txt",  # Windows
    "/ncsi.txt",  # Windows (legacy)
    "/canonical.html",  # Firefox
    "/check_network_status.txt",  # GNOME
}

lock = threading.Lock()


def load_messages():
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text())
        except ValueError:
            return []  # torn write from a power cut
    return []


def live_messages(now):
    """Messages that have not aged out. Reads do not rewrite the file."""
    return [m for m in load_messages() if now - m.get("created", now) <= SHOUT_TTL]


# What sits behind the web server: each app's "status" part in apps.d/ (manifests.py), then the box's
# own pieces, which are not apps. Keyed by the path the tile links to.
#   port   a loopback listener to probe: that is what "running" means to a guest
#   unit   its systemd unit, which says whether it is installed at all
#   active running means the unit is active, for a daemon with no loopback port to probe
#   root   (static apps) the env var naming the directory the web server serves, as
#          install.sh writes it into both configs. Unset -- a dev checkout -- counts as installed.
#   note   what the dashboard says in place of a path
# path None: on the service dashboard only, with no tile of its own.
TAILSCALE_NAME = "Remote access (Tailscale)"
# The web server in front (install.sh --web): nginx, or Caddy, the fallback.
WEB_SERVER = os.environ.get("HUB_WEB_SERVER", "nginx")
WEB_SERVER_NAME = {"nginx": "nginx", "caddy": "Caddy"}.get(WEB_SERVER, WEB_SERVER)
# The built-in manifests and the local add-ons' (manifests.py), which the owner adds and removes
# from /admin while the hub runs: refresh_manifests() reads them again when their folder changes.
MANIFESTS = manifests.load_all()


def _service_entry(status):
    entry = {"path": status.get("path"), "name": status["name"]}
    if "root_env" in status:
        entry["root"] = status["root_env"]
    for key in ("port", "socket", "unit", "note", "local_dir"):
        if key in status:
            entry[key] = status[key]
    return entry


def installed_addons():
    """The ids of the add-ons install.sh recorded as installed (its options), or none where the
    box has no record: a group then shows its first member."""
    try:
        opts = set(INSTALL_OPTIONS.read_text().split())
    except OSError:
        return set()
    return {m["id"] for m in MANIFESTS if (m.get("addon") or {}).get("option") in opts}


def folded_manifests():
    """The manifests with each add-on group as one app, its installed member chosen."""
    return manifests.fold_groups(MANIFESTS, installed_addons())


def _services():
    return [dict(_service_entry(m["status"]), app=m["id"]) for m in folded_manifests() if "status" in m] + [
        {
            "path": None,
            "name": TAILSCALE_NAME,
            "unit": "tailscaled.service",
            "active": True,
            "note": "switched on and off from /admin",
        },
        {
            "path": None,
            "name": f"Web server ({WEB_SERVER_NAME})",
            "unit": f"{WEB_SERVER}.service",
            "proxy": True,
        },
        {"path": None, "name": "Hub server", "unit": "irate-box.service", "self": True},
    ]


SERVICES = _services()
_local_stamp = {"at": None}


def refresh_manifests():
    """Read the manifests again when the local add-ons' folder has changed (the hub writes it
    by renaming into place, which changes the folder's time): the tiles, /status, the list
    pages and the librarian's apps follow."""
    global MANIFESTS, SERVICES, MENU_PAGES
    stamp = []
    for p in [
        manifests.LOCAL_D,
        manifests.CATALOGUE,
        *sorted(manifests.CATALOGUE.glob("*.json")),
        manifests.ADDONS,
        STATE_DIR / "install-options",
    ]:
        try:
            stamp.append(p.stat().st_mtime_ns)
        except OSError:
            stamp.append(None)
    if stamp == _local_stamp["at"]:
        return
    # The catalogue may have changed under added add-ons (a hub update): bring them along first.
    # A copy it rewrites changes the folder again, and the next call finds nothing more to do.
    try:
        catalogue_sync()
    except (OSError, ValueError, manifests.ManifestError) as exc:
        print(f"catalogue sync: {exc}", file=sys.stderr)
    _local_stamp["at"] = [
        p.stat().st_mtime_ns if p.exists() else None
        for p in [
            manifests.LOCAL_D,
            manifests.CATALOGUE,
            *sorted(manifests.CATALOGUE.glob("*.json")),
            manifests.ADDONS,
            STATE_DIR / "install-options",
        ]
    ]
    MANIFESTS = manifests.load_all()
    SERVICES = _services()
    MENU_PAGES = {m["tile"]["href"]: m for m in manifests.menus(MANIFESTS).values()}
    librarian.reload_apps()
    _home_page.clear()  # both copies (guests, signed in): a new add-on's tile shows at once


# The hub's live tiles (a manifest names one with "widget"); hub.js and home.js fill them in.
WIDGET_HTML = {
    "people": """      <div class="service-card people-card" id="people-card">
        <span class="icon">👥</span>
        <span class="name" id="people-count">—</span>
        <span class="desc" id="people-desc">Users online</span>
      </div>""",
    "qr": """      <div class="service-card qr-card" id="qr-card">
        <span class="qr" id="hub-qr" role="img" aria-label="QR code for this hub's address"></span>
        <span class="name">Join</span>
        <span class="desc" id="hub-qr-url">Scan to open this hub</span>
      </div>""",
    "factory": """      <div class="service-card factory-card" id="factory-card">
        <span class="icon">🏭</span>
        <span class="name">Firmware Factory</span>
        <span class="desc" id="factory-now">Built on this box</span>
        <span class="bar" id="factory-bar" hidden><span id="factory-progress"></span></span>
        <span class="factory-downloads" id="factory-downloads"></span>
        <span class="factory-releases" id="factory-releases"></span>
      </div>""",
    "system": """      <div class="service-card system-card" id="system-card">
        <span class="icon">💽💾</span>
        <span class="meter" id="mem-meter" hidden><span class="meter-label">Memory <b id="mem-text"></b></span><span class="bar"><span id="mem-bar"></span></span></span>
        <span class="meter" id="disk-meter" hidden><span class="meter-label">Disk <b id="disk-text"></b></span><span class="bar"><span id="disk-bar"></span></span></span>
      </div>""",
}


# Who sees an app's tile, apart from who may open it (access and visibility are not the same).
# The hub's own choice, not root's: it changes which tiles the hub
# draws, not the web server's gates. auto: as its access (public: everyone; users: those logged
# in; private or off: nobody). An app that is off is never shown, whatever is chosen here.
VISIBILITY_FILE = STATE_DIR / "visibility.json"
# admin: only to an admin account signed in on the hub (four levels as a consistent set of
# chips: guests, users, admin and hidden). signed_in, in what follows,
# is the visitor's level: False (a guest), True (an account) or "admin" (an admin account).
VISIBLE = ("auto", "guests", "users", "admin", "hidden")


# The admin, seen at /admin, so admin-only apps show even with accounts off. The box's own login is the web server's, on /admin only, so the home
# page never sees it: /admin's page, which only the admin reaches, leaves a signed cookie that the
# home page reads as "the admin is here". It changes which tiles show, never who may open them.
ADMIN_SEEN_COOKIE = "irate_admin_seen"
ADMIN_SEEN_HOURS = 12
_admin_seen_key = []


def admin_seen_key():
    if not _admin_seen_key:
        f = STATE_DIR / "admin-seen.key"
        try:
            key = f.read_bytes()
        except OSError:
            key = b""
        if len(key) != 32:
            key = secrets.token_bytes(32)
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as out:
                out.write(key)
        _admin_seen_key.append(key)
    return _admin_seen_key[0]


def admin_seen_value(now=None):
    until = int((now or time.time()) + ADMIN_SEEN_HOURS * 3600)
    return f"{until}.{hmac.new(admin_seen_key(), str(until).encode(), 'sha256').hexdigest()}"


def admin_seen_ok(value, now=None):
    until, _, sig = (value or "").partition(".")
    # ASCII only: compare_digest refuses other text, and int() refuses digits such as "²"
    if not (until.isascii() and until.isdigit() and sig.isascii()) or int(until) < (now or time.time()):
        return False
    return hmac.compare_digest(sig, hmac.new(admin_seen_key(), until.encode(), "sha256").hexdigest())


def _unseen(v, signed_in):
    """Is a tile at visibility v hidden from this visitor?"""
    return v == "hidden" or (v == "users" and not signed_in) or (v == "admin" and signed_in != "admin")


def visibility():
    try:
        data = json.loads(VISIBILITY_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and v in VISIBLE} if isinstance(data, dict) else {}


def save_visibility(data):
    durable.write_checked(VISIBILITY_FILE, json.dumps(data))


# What a tile does for a visitor who sees it but may not open it: offer the
# sign-in page, offer sign-up (while accounts are open or by application), a padlock that does
# nothing, or greyed out. Per app; sign-in unless chosen.
LOCKED_AS_FILE = STATE_DIR / "locked_as.json"
LOCKED_AS = ("signin", "signup", "padlock", "grey")


def locked_as():
    try:
        data = json.loads(LOCKED_AS_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and v in LOCKED_AS} if isinstance(data, dict) else {}


def save_locked_as(data):
    durable.write_checked(LOCKED_AS_FILE, json.dumps(data))


# Tiles that follow another app's switch but are only ever for the admin: the private repositories
# open to an admin's sign-in alone (gitrepos.decide), whatever the Git app's access.
ADMIN_TWINS = {"git-private": "git"}


def _switched():
    """The apps with a switch: the built-ins the web server gates, and the local add-ons."""
    return set(access.ROUTED) | {m["id"] for m in MANIFESTS if m.get("local")}


# The apps drawn on the hub page itself, not as tiles (the shoutbox and the board): who sees
# them is a visibility of their own (guests, users or hidden; auto is guests); who may post is
# their shout_who / board_who. id -> the tab they are in index.html.
PAGE_APPS = {"shoutbox": "shout", "board": "board"}


def page_app_hidden(i, signed_in):
    return _unseen(visibility().get(i, "auto"), signed_in)


def hidden_apps(signed_in=False):
    """The apps not on the home page or the list pages: off; and otherwise as their visibility
    says, or (auto) as their access does: private, and for users unless the visitor is logged in
    (access.py; the root helper leaves its copy of the choices in the control folder). A built-in
    with no switch (a list page, the box row, About) is never hidden."""
    state, vis = access.read(ACCESS_STATE), visibility()
    offer = settings_snapshot()["sign_in_offer"]
    out = set()
    for i in _switched():
        mode, v = access.mode_of(state, i), vis.get(i, "auto")
        if mode == "off" or (v != "auto" and _unseen(v, signed_in)):
            out.add(i)
        elif (
            v == "auto"
            and mode != "public"
            and not (signed_in and mode == "users")
            and not (mode == "users" and offer)
            and not (mode == "private" and signed_in == "admin")
        ):
            out.add(i)
    for twin, parent in ADMIN_TWINS.items():
        if access.mode_of(state, parent) == "off" or signed_in != "admin":
            out.add(twin)
    if not gitrepos.served():
        out |= {"git", "git-private"}
    return out


def seen_only():
    """The tiles with no switch of their own: the folders, About. Who opens them
    is no one's to set (their pages are the hub's, open to all), but who sees the tile is.
    """
    sw = _switched()
    return {
        m["id"]
        for m in MANIFESTS
        if m["id"] not in sw
        and m["id"] not in PAGE_APPS
        and m["id"] not in ADMIN_TWINS
        and (m.get("tile") or {}).get("row", "apps") == "apps"
        and not (m.get("tile") or {}).get("widget")
        and (m.get("tile") or m.get("menu"))
    }


def hidden_tiles(signed_in=False):
    """The tiles left off this visitor's home page: hidden_apps, and the seen-only tiles hidden
    from them (whose addresses still work, as for any app whose tile is hidden)."""
    vis = visibility()
    out = set(hidden_apps(signed_in))
    for i in seen_only():
        if _unseen(vis.get(i, "auto"), signed_in):
            out.add(i)
    st = status_tiles_state()
    return out | {i for i, v in st["seen_by"].items() if _unseen(v, signed_in)}


def admin_only_tiles():
    """The tiles only an admin sees: shown to the admin, by choice or (as its access) for a private
    app, and not switched off."""
    state, vis, out = access.read(ACCESS_STATE), visibility(), set()
    for i in _switched():
        mode, v = access.mode_of(state, i), vis.get(i, "auto")
        if mode != "off" and (v == "admin" or (v == "auto" and mode == "private")):
            out.add(i)
    twins = {twin for twin, parent in ADMIN_TWINS.items() if access.mode_of(state, parent) != "off"}
    return out | twins | {i for i in seen_only() if vis.get(i) == "admin"}


def locked_apps(signed_in=False):
    """The apps whose tile shows but which this visitor can't open yet: for users, to someone not
    logged in; private, to anyone (the admin login is asked for at its door)."""
    state = access.read(ACCESS_STATE)
    return {
        i
        for i in _switched()
        if access.mode_of(state, i) == "private" or (access.mode_of(state, i) == "users" and not signed_in)
    } | set(ADMIN_TWINS)


def shown_tile(m):
    """The tile as the owner's Notepad/Paste bin choice presents it, for the one merged app."""
    tile = m.get("tile")
    if tile and m["id"] == "notepad" and settings_snapshot()["notepad_tile"] == "pastebin":
        return {**tile, "icon": "📋", "name": "Paste bin", "href": "/notepad.html#paste"}
    return tile


def render_tiles(
    row="apps",
    hidden=frozenset(),
    factory_tile=False,
    locked=frozenset(),
    admin_only=frozenset(),
):
    """One row of the home page's tiles, from the manifests' "tile" parts. Rendered here
    rather than in the browser, so the page arrives whole. hidden: apps left out, and so a
    list page left with nothing on it. factory_tile: the owner's choice to show the factory's.
    locked: apps shown to this visitor that ask for a login at their door. admin_only: tiles
    only an admin sees, marked so as special to the admin."""
    out = []
    ms = folded_manifests()
    folder_hidden = folder_hidden_tiles() if row == "apps" else set()
    st = status_tiles_state() if row == "box" else None
    if st:
        pos = {i: n for n, i in enumerate(st["order"])}
        ms = sorted(ms, key=lambda m: pos.get(m["id"], len(pos)))
        hidden = set(hidden) | set(st["hidden"])
    own_icons = {}
    lock_ways, access_state = locked_as(), access.read(ACCESS_STATE)
    lock_all = settings_snapshot()["locked_all"]
    sign_up_open = accounts.settings()["signup"] in ("open", "apply")
    if row == "apps":
        st = tiles_state()
        own_icons = st["icon"]
        pos = {i: n for n, i in enumerate(st["order"])}
        ms = sorted(ms, key=lambda m: pos.get(m["id"], len(pos)))
    for m in ms:
        tile = shown_tile(m)
        if not tile or tile.get("row", "apps") != row or m["id"] in hidden or m["id"] in folder_hidden:
            continue
        size = (st or {}).get("size", {}).get(m["id"])
        if tile.get("widget") == "factory" and not factory_tile:
            continue
        if m.get("menu") and not menu_entries(m["id"], hidden):
            continue
        if "widget" in tile:
            w = WIDGET_HTML[tile["widget"]]
            out.append(
                w.replace('class="service-card ', f'class="service-card {size} ', 1).replace(
                    "<div ", f'<div data-size="{size}" ', 1
                )
                if size
                else w
            )
            continue
        # A locked tile (seen, not to be opened by this visitor): as the owner chose for it.
        how = (lock_all or lock_ways.get(m["id"], "signin")) if m["id"] in locked else None
        if how == "signup" and not (sign_up_open and access.mode_of(access_state, m["id"]) == "users"):
            how = "signin"  # no sign-up to offer, or an app for the admin only
        dead = how in ("padlock", "grey")
        attrs = [
            (
                f'class="service-card{" locked" if how else ""}{" greyed" if how == "grey" else ""}{" padlock" if how == "padlock" else ""}'
                f'{" admin-only" if m["id"] in admin_only else ""}{" " + size if size else ""}"'
            )
        ]  # one attribute, two lines
        if size:
            attrs.append(f'data-size="{size}"')
        if tile.get("element_id"):
            attrs.append(f'id="{validate.html_text(tile["element_id"])}"')
        if dead:
            attrs.append('aria-disabled="true"')
        elif how == "signup":
            attrs.append(f'href="/account.html?next={quote(tile["href"], safe="")}#signup"')
        elif how == "signin" and access.mode_of(access_state, m["id"]) == "users":
            attrs.append(f'href="/account.html?next={quote(tile["href"], safe="")}"')
        else:
            attrs.append(f'href="{validate.html_text(tile["href"])}"')
        path = m.get("status", {}).get("path")
        if path:
            attrs.append(f'data-service="{validate.html_text(path)}"')
        if tile.get("new_tab") and not dead:
            attrs.append('target="_blank"')
        tag = "div" if dead else "a"
        lock = {
            "signin": "🔒 sign in to open",
            "signup": "🔒 sign up to open",
            "padlock": "🔒",
        }.get(how)
        out.append(
            f"      <{tag} {' '.join(attrs)}>\n"
            + icon_html(own_icons.get(m["id"]) or tile["icon"])
            + f'        <span class="name">{validate.html_text(tile["name"])}</span>\n'
            f'        <span class="desc">{validate.html_text(tile["desc"])}</span>\n'
            + (f'        <span class="lock">{lock}</span>\n' if lock else "")
            + (
                '        <span class="tile-pill admin-pill" title="Only administrators see this tile">admin only</span>\n'
                if m["id"] in admin_only
                else ""
            )
            + f"      </{tag}>"
        )
    return "\n".join(out)


# --- folders -----------------------------------------------------------------------------------
# A list page (a manifest with a "menu": Meshtastic, the calculators, ELIZA) is a folder of
# entries: pages, downloads, or one page with starting switches. The owner may hide an entry from
# a folder, put a folder's entries in an order of their own, and put an entry from one folder in
# another as well. The hub's own choice (state/folders.json), not root's: it changes what the hub
# lists, not what the web server serves. {folder: {"hidden": [href], "order": [href], "extra": [href]}}
FOLDERS_FILE = STATE_DIR / "folders.json"
FOLDER_PARTS = ("hidden", "order", "extra")
# A folder that keeps its apps out of the home page has two more choices: where its own tile is
# (always, only while it is keeping them, or never), and whether to keep them.
FOLDER_SHOWN = ("always", "auto", "hidden")


def folders_state():
    try:
        data = json.loads(FOLDERS_FILE.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for f, v in data.items():
        if not (isinstance(f, str) and isinstance(v, dict)):
            continue
        part = {k: [h for h in v.get(k, []) if isinstance(h, str)][:500] for k in FOLDER_PARTS}
        if v.get("shown") in FOLDER_SHOWN:
            part["shown"] = v["shown"]
        if type(v.get("keep")) is bool:
            part["keep"] = v["keep"]
        out[f] = part
    return out


def save_folders(data):
    durable.write_checked(FOLDERS_FILE, json.dumps(data))


def keep_members_spec(menu_id):
    """A folder's keep_members part ({"min", "word"}), or None if it may not keep its apps."""
    menu = manifests.menus(MANIFESTS).get(menu_id) or {}
    spec = (menu.get("menu") or {}).get("keep_members")
    return spec if isinstance(spec, dict) else None


def folder_member_installed(m):
    """Whether the app behind a folder entry is installed on this box: a local add-on whose files
    are there, a built-in app of the hub, or a built-in add-on whose install.sh option it records.
    A manifest that lists the folder is not enough."""
    if m.get("local"):
        return manifests.install_dir(m).is_dir()
    option = (m.get("addon") or {}).get("option")
    if not option:
        return True
    try:
        opts = set((STATE_DIR / "install-options").read_text().split())
    except OSError:
        return True
    return option in opts


def folder_member_ids(menu_id):
    """The installed apps with a tile that this folder lists: what it can keep off the home page."""
    out = []
    for m in MANIFESTS:
        tile = m.get("tile") or {}
        if not tile or tile.get("widget") or not folder_member_installed(m):
            continue
        if any(menu_id in (e.get("menus") or {}) for e in m.get("entries", [])):
            out.append(m["id"])
    return out


def folder_keeps_members(menu_id, state=None):
    """Whether this folder is keeping its apps off the home page now: the setting is on, the folder
    is not hidden, and enough of its apps are installed."""
    spec = keep_members_spec(menu_id)
    if not spec:
        return False
    st = (folders_state() if state is None else state).get(menu_id, {})
    if st.get("shown", "auto") == "hidden" or not st.get("keep", True):
        return False
    return len(folder_member_ids(menu_id)) >= spec["min"]


def folder_on_hub(menu_id, state=None):
    """Whether this folder's own tile is on the home page, by its three-way choice."""
    if not keep_members_spec(menu_id):
        return True
    st = (folders_state() if state is None else state).get(menu_id, {})
    shown = st.get("shown", "auto")
    if shown == "hidden":
        return False
    if shown == "always":
        return True
    return folder_keeps_members(menu_id, state)


def folder_hidden_tiles(state=None):
    """The home page tiles a folder's choices leave out: the folder's own, and its apps while it is
    keeping them. Only the home page: /status and the folder's page still list them."""
    state = folders_state() if state is None else state
    out = set()
    for menu_id in manifests.menus(MANIFESTS):
        if not keep_members_spec(menu_id):
            continue
        if not folder_on_hub(menu_id, state):
            out.add(menu_id)
        if folder_keeps_members(menu_id, state):
            out.update(folder_member_ids(menu_id))
    return out


def entry_pool(skip=()):
    """Every entry any folder lists: href -> (order, entry, status path, the folder that names it)."""
    pool = {}
    for mid in manifests.menus(MANIFESTS):
        for o, e, svc in manifests.entries_for(mid, MANIFESTS, skip):
            pool.setdefault(e["href"], (o, e, svc, mid))
    return pool


def menu_entries(menu_id, skip=(), include_hidden=False, state=None):
    """A folder's entries as the owner arranged them: its own (manifests.entries_for), those put
    in from other folders, in its order (the rest after, as they were), less the hidden ones.
    """
    st = (folders_state() if state is None else state).get(menu_id, {})
    items = list(manifests.entries_for(menu_id, MANIFESTS, skip))
    have = {e["href"] for _, e, _ in items}
    if st.get("extra"):
        pool = entry_pool(skip)
        for href in st["extra"]:
            if href in pool and href not in have:
                o, e, svc, _ = pool[href]
                items.append((o, e, svc))
                have.add(href)
    pos = {h: i for i, h in enumerate(st.get("order", []))}
    items = [x for _, x in sorted(enumerate(items), key=lambda p: (pos.get(p[1][1]["href"], len(pos)), p[0]))]
    if not include_hidden:
        hidden = set(st.get("hidden", []))
        items = [x for x in items if x[1]["href"] not in hidden]
    return items


def entry_kind(href):
    """What an entry is, for /admin: one page with starting switches, a download, or a page."""
    tail = href.split("#", 1)[-1]
    if "?" in tail:
        return "switches"
    return "page" if href.startswith("/app.html#") else "download"


def folders_snapshot():
    """/admin/folders: each folder with all its entries (hidden ones too) and the choices."""
    state = folders_state()
    pool = entry_pool()
    out = []
    for mid, m in manifests.menus(MANIFESTS).items():
        st = state.get(mid, {})
        hidden, extra = set(st.get("hidden", [])), set(st.get("extra", []))
        entries = []
        for _, e, _ in menu_entries(mid, include_hidden=True, state=state):
            href = e["href"]
            entries.append(
                {
                    "href": href,
                    "name": e["name"],
                    "desc": e.get("desc", ""),
                    "kind": entry_kind(href),
                    "from": pool.get(href, (0, 0, 0, mid))[3],
                    "hidden": href in hidden,
                    "extra": href in extra,
                }
            )
        folder = {"id": mid, "title": m["menu"]["title"], "entries": entries}
        spec = (m.get("menu") or {}).get("keep_members")
        if isinstance(spec, dict):
            folder["keep_members"] = {
                "min": spec["min"],
                "word": spec["word"],
                "shown": st.get("shown", "auto"),
                "keep": st.get("keep", True),
                "installed": len(folder_member_ids(mid)),
            }
        out.append(folder)
    return {"folders": out, "state": state}


def valid_folders(data):
    """A whole folders.json from /admin: only real folders, only entries some folder lists."""
    if not isinstance(data, dict) or len(data) > 64:
        return None
    menus, pool = manifests.menus(MANIFESTS), entry_pool()
    out = {}
    for f, v in data.items():
        if f not in menus or not isinstance(v, dict):
            return None
        part = {}
        for k in FOLDER_PARTS:
            hrefs = v.get(k, [])
            if (
                not isinstance(hrefs, list)
                or len(hrefs) > 500
                or not all(isinstance(h, str) and h in pool for h in hrefs)
            ):
                return None
            part[k] = list(dict.fromkeys(hrefs))
        if "shown" in v:
            if v["shown"] not in FOLDER_SHOWN:
                return None
            part["shown"] = v["shown"]
        if "keep" in v:
            if type(v["keep"]) is not bool:
                return None
            part["keep"] = v["keep"]
        out[f] = part
    return out


# --- status tiles ------------------------------------------------------------------------------
# The row of readouts under the apps (the box row: people, the join QR, memory and disk, the
# Firmware Factory, services) is one folder of tiles the owner arranges: which show, in what order,
# and which take two cells to say more. The hub's own (state/status_tiles.json).
STATUS_TILES_FILE = STATE_DIR / "status_tiles.json"


# A tile's size: one cell, wide (two across) or large (two across and two down). An older "double"
# list reads as wide.
SIZES = ("wide", "large")
# Who sees a tile, and its part of /status: everyone (the default, not stored), signed-in users, or administrators.
TILE_SEEN_BY = ("users", "admin")


def _sizes(data):
    size = {i: "wide" for i in data.get("double", []) if isinstance(i, str)}
    got = data.get("size", {})
    if isinstance(got, dict):
        size.update({k: v for k, v in got.items() if isinstance(k, str) and v in SIZES})
    return dict(list(size.items())[:100])


def status_tiles_state():
    try:
        data = json.loads(STATUS_TILES_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    out = {k: [x for x in data.get(k, []) if isinstance(x, str)][:50] for k in ("order", "hidden")}
    out["size"] = _sizes(data)
    seen = data.get("seen_by", {})
    out["seen_by"] = (
        {k: v for k, v in seen.items() if isinstance(k, str) and v in TILE_SEEN_BY} if isinstance(seen, dict) else {}
    )
    return out


def box_unseen(signed_in):
    """The box row's tiles this visitor does not see: hidden from everyone, or for signed-in users or
    administrators only (status_tiles.json). Their parts of /status are left out for them too."""
    st = status_tiles_state()
    return set(st["hidden"]) | {i for i, v in st["seen_by"].items() if _unseen(v, signed_in)}


def box_tiles():
    """The box row's tiles, in the manifests' order: [(id, name)]."""
    names = {
        "people": "People here",
        "qr": "Join QR",
        "system": "Memory and disk",
        "factory": "Firmware Factory",
    }
    return [
        (m["id"], m["tile"].get("name") or names.get(m["tile"].get("widget"), m["id"]))
        for m in MANIFESTS
        if (m.get("tile") or {}).get("row") == "box"
    ]


def status_tiles_snapshot():
    st = status_tiles_state()
    pos = {i: n for n, i in enumerate(st["order"])}
    tiles = sorted(box_tiles(), key=lambda t: pos.get(t[0], len(pos)))
    return {
        "tiles": [
            {
                "id": i,
                "name": n,
                "hidden": i in st["hidden"],
                "size": st["size"].get(i, "single"),
                "seen_by": st["seen_by"].get(i, "guests"),
            }
            for i, n in tiles
        ],
        "state": st,
    }


# The apps row's order (on /admin's "All apps"): the hub's own, like the box row's.
TILES_FILE = STATE_DIR / "tiles.json"


# A tile's own icon: emoji, or up to four letters and digits drawn as text.
ICON_TEXT = re.compile(r"^[A-Za-z0-9]{1,4}$")


def valid_icon(s):
    """Up to four letters and digits; or emoji (up to 16 code points, none of them ASCII, so no
    letters, markup or spaces among them)."""
    return isinstance(s, str) and (bool(ICON_TEXT.fullmatch(s)) or (0 < len(s) <= 16 and all(ord(c) > 0x7F for c in s)))


def tiles_state():
    try:
        data = json.loads(TILES_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    icon = data.get("icon", {})
    icon = {k: v for k, v in icon.items() if isinstance(k, str) and valid_icon(v)} if isinstance(icon, dict) else {}
    return {
        "order": [x for x in data.get("order", []) if isinstance(x, str)][:100],
        "size": _sizes(data),
        "icon": icon,
    }


def app_tiles():
    """The apps row's tiles, in the manifests' order: [(id, name, icon)]."""
    out = []
    for m in MANIFESTS:
        tile = shown_tile(m) or {}
        if tile and tile.get("row", "apps") == "apps" and not tile.get("widget"):
            out.append((m["id"], tile.get("name", m["id"]), tile.get("icon", "")))
    return out


def tiles_snapshot():
    st = tiles_state()
    pos = {i: n for n, i in enumerate(st["order"])}
    tiles = sorted(app_tiles(), key=lambda t: pos.get(t[0], len(pos)))
    return {
        "tiles": [
            {
                "id": i,
                "name": n,
                "icon": c,
                "own_icon": st["icon"].get(i),
                "size": st["size"].get(i, "single"),
            }
            for i, n, c in tiles
        ],
        "state": st,
    }


def icon_html(icon):
    """A tile's icon: emoji as they are, letters and digits as a word of their own (F-icons), svg:<name> as the
    hub's own picture (manifests.svg_icon)."""
    name = manifests.svg_icon(icon)
    if name:
        return (
            f'        <span class="icon"><span class="svg-icon" data-icon="{name}" aria-hidden="true"></span></span>\n'
        )
    cls = "icon icon-text" if ICON_TEXT.fullmatch(icon) else "icon"
    return f'        <span class="{cls}">{validate.html_text(icon)}</span>\n'


TILES_MARK = "<!-- apps.d tiles -->"
BOX_MARK = "<!-- apps.d box tiles -->"
ACCOUNT_MARK = "<!-- account nav -->"
FIRST_USE_MARK = "<!-- first use -->"


def _first_use_note():
    """The home page's word while the box is in its first use: whoever on the network makes the first admin account
    becomes the administrator (the set-up page is the only admin page until then), and how to make it safely."""
    if not unclaimed():
        return ""
    return (
        '<section class="first-use-note" role="note"><h2>⚙️ This box is not set up yet</h2>'
        "<p>Until an administrator account is made, any device on this network can make it and become the administrator. Make it now "
        "over HTTPS or at the box's console over SSH (<code>sudo /opt/irate-box/irate-box hub_control set-admin NAME</code>). "
        "Over plain HTTP, others on the network can read the password.</p>"
        '<p><a class="action-btn" href="/admin/setup">Set up this box</a> '
        '<a href="/guide/first-use.html">How: Setting up a new box</a></p></section>'
    )


_home_page = {}  # signed in or not -> {"mtime", "body"}


def _account_nav(signed_in):
    """The header's account buttons. One login for everyone, admins included: "Sign in" for a guest
    (admins sign in there too, so it shows with sign-up off), "My account" for anyone in; "Admin" for a
    signed-in admin only (a box in its first use says so on the home page instead: FIRST_USE_MARK).
    """
    signup = accounts.settings()["signup"]
    title, label = (
        ("Your account", "My account")
        if signed_in
        else ("Sign in" if signup == "off" else "Sign in or sign up", "Sign in")
    )
    out = f'<a class="head-btn labelled" href="/account.html" title="{title}"><span class="head-emoji" aria-hidden="true">👤</span> {label}</a>'
    if signed_in == "admin":
        out += (
            '<a class="head-btn labelled" href="/admin/" title="Administration pages">'
            '<span class="head-emoji" aria-hidden="true">⚙️</span> Admin</a>'
        )
    return out


def home_page(signed_in=False):
    """index.html with the tiles in place, re-read when the file or the access choices change;
    one for guests and one for anyone logged in (who also sees the apps for users)."""
    path = STATIC / "index.html"
    try:
        chosen = ACCESS_STATE.stat().st_mtime
    except OSError:
        chosen = None
    for f in (
        VISIBILITY_FILE,
        FOLDERS_FILE,
        STATUS_TILES_FILE,
        TILES_FILE,
        SETTINGS_FILE,
        LOCKED_AS_FILE,
        PICTURES["hub-art"]["file"],
    ):
        try:
            chosen = (chosen, f.stat().st_mtime)
        except OSError:
            chosen = (chosen, None)
    show_factory = settings_snapshot()["factory_tile"]
    signup = accounts.settings()["signup"]
    words = settings_snapshot()
    notice_over = bool(words["notice_until"]) and time.time() >= words["notice_until"]
    mtime = (
        path.stat().st_mtime,
        chosen,
        show_factory,
        signup,
        accounts.admin_ready(),
        unclaimed(),
        notice_over,
    )
    cached = _home_page.setdefault(signed_in, {"mtime": None, "body": b""})
    if cached["mtime"] != mtime:
        text = path.read_text(encoding="utf-8")
        hidden = hidden_tiles(signed_in)
        locked = locked_apps(signed_in)
        admin_only = admin_only_tiles() if signed_in == "admin" else set()
        # A tab its visitor isn't to see: its link and its pane left out of the page.
        for app, tab in PAGE_APPS.items():
            if page_app_hidden(app, signed_in):
                text = re.sub(rf'\s*<a href="#{tab}" data-tab="{tab}"[^>]*>[^<]*</a>', "", text)
                text = text.replace(f'<div id="tab-{tab}">', f'<div id="tab-{tab}" data-off hidden>').replace(
                    f'<div id="tab-{tab}" hidden>',
                    f'<div id="tab-{tab}" data-off hidden>',
                )
        text = text.replace(
            TILES_MARK,
            render_tiles("apps", hidden, locked=locked, admin_only=admin_only),
        ).replace(BOX_MARK, render_tiles("box", hidden, show_factory, locked))
        text = text.replace(ACCOUNT_MARK, _account_nav(signed_in)).replace(FIRST_USE_MARK, _first_use_note())
        title, sub = validate.html_text(words["hub_title"].strip()), validate.html_text(words["hub_subtitle"].strip())
        # The keeper's own name for the hub is theirs, not the page's words: no message ID on it.
        if title != validate.html_text(DEFAULT_SETTINGS["hub_title"]):
            text = re.sub(r"<title[^>]*>Hub</title>", f"<title>{title}</title>", text, count=1)
            text = re.sub(r"<h1[^>]*>Hub</h1>", f"<h1>{title}</h1>", text, count=1)
        notice, keeper = words["notice_text"].strip(), words["keeper_contact"].strip()
        if notice and not notice_over:
            text = text.replace(
                "</header>",
                f'</header>\n  <p class="hub-notice" role="status">{validate.html_text(notice)}</p>',
                1,
            )
        if keeper:
            text = text.replace(
                '  <script src="qrcode.js">',
                f'  <footer class="hub-keeper">Looked after by: {validate.html_text(keeper)}</footer>\n'
                '  <script src="qrcode.js">',
                1,
            )
        art = picture_mtime("hub-art")
        if art:
            text = re.sub(
                r"<h1[^>]*>",
                lambda m: f'<img class="hub-art" src="/hub-art?{int(art)}" alt="">{m.group(0)}',
                text,
                count=1,
            )
        if sub != validate.html_text(DEFAULT_SETTINGS["hub_subtitle"]):
            text = re.sub(
                r'<p class="subtitle"[^>]*>[^<]*</p>',
                (f'<p class="subtitle">{sub}</p>' if sub else ""),
                text,
                count=1,
            )
        cached["body"] = text.encode()
        cached["mtime"] = mtime
    return cached["body"]


# The list pages (a manifest with a "menu"), at their tile's href. Rendered on each request:
# discovered entries come from the installed apps, which an update changes.
MENU_PAGES = {m["tile"]["href"]: m for m in manifests.menus(MANIFESTS).values()}
# List pages that were merged into another: a bookmark to the old one lands on its part of the new page.
MENU_REDIRECTS = {
    "/tools-general.html": "/calculators.html#general",
    "/tools-electronics.html": "/calculators.html#electronics",
    "/tools-rf.html": "/calculators.html#rf-lora",
}
# A page's tab icon: its emoji drawn as an SVG in the page itself (no request). The first emoji of a tile's icon
# ("📡📻" is 📡), with what joins to it (U+FE0F, a skin tone, a ZWJ sequence, a flag's pair).
FIRST_EMOJI = re.compile("[\U0001f1e6-\U0001f1ff]{2}|.[\ufe0f\U0001f3fb-\U0001f3ff]*(?:\u200d.[\ufe0f]*)*")


def emoji_icon(icon, fallback="🏴\u200d☠️"):
    m = None if (icon or "").startswith("svg:") else FIRST_EMOJI.match(icon or "")
    e = validate.html_text(m.group(0) if m else fallback)
    return (
        '<link rel="icon" href="data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22>'
        f'<text y=%22.9em%22 font-size=%2290%22>{e}</text></svg>">'
    )


MENU_TEMPLATE = """<!DOCTYPE html>
<html lang="en" class="art-page">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{title} · Hub</title>
  {icon}
  <link rel="stylesheet" href="style.css">
  <script src="/themes.js"></script>
  <link rel="stylesheet" href="/layout.css">
</head>
<body{art_attrs}>
  <!-- {about}
       Rendered by server.py from the manifests in apps.d/ ("menu", and every manifest's
       "entries" aimed at it). Each entry opens under the hub bar in a new tab, and greys
       out when data-service is down. -->
  <header class="sub-header">
    <nav class="head-nav"><a class="head-btn labelled" href="/help.html" title="Quick help"><span class="head-emoji" aria-hidden="true">🛟</span> Help</a><a class="head-btn labelled" href="/" title="Back to the hub"><span class="head-emoji" aria-hidden="true">🏠</span> Hub</a></nav>
    <h1>{title}</h1>
    <p class="subtitle">{subtitle}</p>
    <div class="theme-picker" role="group" aria-label="Theme"></div>
  </header>

{sections}

{art}{banner}  <script src="hub.js"></script>
</body>
</html>
"""


def menu_page(m, signed_in=False):
    items = []
    for _, e, service in menu_entries(m["id"], hidden_apps(signed_in)):
        if e.get("admin") and signed_in != "admin":
            continue  # an administrator's page: not listed to anyone else
        items.append((e, service))
    menu = m["menu"]
    sections = menu.get("sections") or []
    groups = []
    if sections:
        known = {s["id"] for s in sections}
        for section in sections:
            found = [(e, service) for e, service in items if e.get("section") == section["id"]]
            if found:
                groups.append((section, found))
        # An entry put in from another folder (or one the manifest leaves unsectioned): after the rest.
        loose = [(e, service) for e, service in items if e.get("section") not in known]
        if loose:
            groups.append((None, loose))
    else:
        groups.append((None, items))
    blocks = []
    for section, found in groups:
        lines = []
        for e, service in found:
            href = e["href"]
            if href.startswith("/app.html#"):
                # The hub bar then offers ↑ back to this list (app.js).
                href = f"/app.html?from={m['id']}#" + href[len("/app.html#") :]
            attrs = f'href="{validate.html_text(href)}"'
            if service:
                attrs += f' data-service="{validate.html_text(service)}"'
            if e.get("new_tab", True):
                attrs += ' target="_blank"'
            desc = f'<span class="desc">{validate.html_text(e["desc"])}</span>' if e.get("desc") else ""
            lines.append(
                f'      <li><a {attrs}><span class="name">{validate.html_text(e["name"])}</span>{desc}</a></li>'
            )
        heading = (
            f'    <h2 id="{validate.html_text(section["id"])}">{validate.html_text(section["title"])}</h2>\n'
            if section
            else ""
        )
        blocks.append(
            '  <section class="item-section">\n'
            + heading
            + '    <ul class="item-list">\n'
            + "\n".join(lines)
            + "\n    </ul>\n  </section>"
        )
    # A krab in the bottom-left corner, if the manifest names one (style.css: data-art).
    art = menu.get("art")
    lines = menu.get("banner")
    # Text art instead, if the manifest has it (e.g. ELIZA's, from its source): the same kind of
    # faint ident in the bottom-right corner, behind the list (style.css: .menu-ident).
    art_attrs = f' data-art="{art}" data-art-side="left"' if art else (' data-art="ident"' if lines else "")
    art_html = '  <div class="admin-art" aria-hidden="true"></div>\n' if art else ""
    banner = (
        f'  <pre class="menu-ident" aria-hidden="true">{validate.html_text(chr(10).join(lines))}</pre>\n'
        if lines
        else ""
    )
    return MENU_TEMPLATE.format(
        art_attrs=art_attrs,
        art=art_html,
        banner=banner,
        title=validate.html_text(menu["title"]),
        subtitle=validate.html_text(menu["subtitle"]),
        icon=emoji_icon((m.get("tile") or {}).get("icon")),
        about=validate.html_text(menu.get("about", "")).replace("--", "-"),
        sections="\n\n".join(blocks),
    ).encode()


STATUS_CACHE_S = 5  # one probe sweep per this many seconds, shared by every client
_status_cache = {"at": 0.0, "ports": {}, "units": {}}

# --- who is here -------------------------------------------------------------
# "Online" is distinct client addresses seen in the last ONLINE_WINDOW seconds of
# powered-on time. Every open page already polls /status and /messages, so this needs
# no heartbeat of its own -- ordinary traffic is the signal. Addresses are held in
# memory only: never written to disk, never served individually, and gone on restart.
# The page is only ever told how many.
ONLINE_WINDOW = 90
# Optional second number: devices that joined the WiFi at all, whether or not anyone
# opened the page. That is the PirateBox station counter, and dnsmasq already keeps it.
LEASES = Path(os.environ.get("HUB_LEASES", "/var/lib/misc/dnsmasq.leases"))
_seen = {}
_seen_lock = threading.Lock()


_online_names = {}  # account name -> when last seen (ticks), in memory only


def note_account(name):
    with _seen_lock:
        _online_names[name] = CLOCK.ticks()


def online_names(now):
    """The accounts seen in the last ONLINE_WINDOW: every one, whatever they chose to show."""
    with _seen_lock:
        return sorted(n for n, t in _online_names.items() if now - t <= ONLINE_WINDOW)


def note_client(handler):
    """Record that this address is around. Behind the web server every request arrives from
    loopback, so the forwarded address is what distinguishes one guest from another."""
    addr = handler._client_addr() if hasattr(handler, "_client_addr") else handler.client_address[0]
    if not addr:
        return
    with _seen_lock:
        _seen[addr] = CLOCK.ticks()


# --- operator settings -------------------------------------------------------
# Options the person who owns the box sets, not the guests. Only keys listed in DEFAULTS,
# with the default's type (and ints not negative), are accepted, so a malformed or
# hand-edited file cannot introduce keys.
# The gate is the web server's basic auth on /admin/*, the same treatment /term/ gets -- run
# the hub bare, with no web server in front, and these are as open as every other hub API.
SETTINGS_FILE = STATE_DIR / "settings.json"
# The owner's pictures (Appearance), each a file in $STATE served at its own path, its type told by its
# first bytes: the favicon (a PNG or an icon file) and the hub page's header picture (PNG, JPEG or WebP).
# Never SVG: one served from the hub's own origin could carry script.
PNG, ICO, JPEG = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\x00\x00\x01\x00", "image/x-icon"),
    (b"\xff\xd8\xff", "image/jpeg"),
)
PICTURES = {
    "favicon": {
        "file": STATE_DIR / "favicon",
        "url": "/favicon.ico",
        "max": 64 * 1024,
        "kinds": (PNG, ICO),
        "says": "a PNG or .ico file",
    },
    "hub-art": {
        "file": STATE_DIR / "hub-art",
        "url": "/hub-art",
        "max": 180 * 1024,
        "kinds": (PNG, JPEG, "webp"),
        "says": "a PNG, JPEG or WebP picture",
    },
}
PICTURE_URLS = {p["url"]: name for name, p in PICTURES.items()}


def picture_kind(name, data):
    for k in PICTURES[name]["kinds"]:
        if k == "webp":
            if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                return "image/webp"
        elif data.startswith(k[0]):
            return k[1]
    return None


def picture_mtime(name):
    try:
        return PICTURES[name]["file"].stat().st_mtime
    except OSError:
        return None


DEFAULT_SETTINGS = {
    # The saved-work store (store.py): its size cap, and how long a gallery save lives
    # (0 = until the cap evicts it). Defaults from HUB_STORE_* in hub.env.
    "store_max_total_mb": max(1, store.MAX_TOTAL >> 20),
    "store_save_ttl_hours": int(store.SAVE_TTL // 3600),
    # The file drop: its own budget, and how long a file lives (powered-on hours; 0 = until
    # the budget evicts it).
    "drop_max_total_mb": max(1, store.DROP_MAX_TOTAL >> 20),
    "drop_ttl_hours": int(store.DROP_TTL // 3600),
    # The paste bin: how long a paste lives (powered-on hours), and which mode the one
    # Notepad tile opens in.
    "paste_ttl_hours": 24,
    "notepad_tile": "notepad",
    # The setup steps on /admin (Welcome) until the owner says they are done with them.
    "setup_done": False,
    # An event box starts each day empty: clear the shoutbox / board when the box boots
    # (a real boot, not the hub restarting for an update; see clear_on_new_boot).
    "shout_reset_on_boot": False,
    "board_reset_on_boot": False,
    # The Firmware Factory's tile on the front page: its queue for anyone to follow, and
    # what it built to download. Off until the owner shows it.
    "factory_tile": False,
    # The shoutbox and the forum: who may post, guests (and
    # users), users only, or off; and whether a user's name carries a check mark.
    "shout_who": "guests",
    "shout_marks": True,
    "board_who": "guests",
    "board_marks": True,
    # Page widths in rem (80 by default, with the owner's choice of 45, 60, 80, 90 or 100): the hub's pages, the admin
    # pages (as the hub's until chosen apart), and the shoutbox and the forum their own, 45 as they always were.
    # Every page reads them from /layout.css.
    "page_width": 80,
    "admin_width": 80,
    "shout_width": 45,
    "board_width": 45,
    # The emoji pickers' set: Unicode's emoji up to a release the guests' phones
    # can draw (a newer emoji shows as an empty box on an older phone). 13.1 for iOS 14.5 and
    # Android 12; 15.0 for iOS 16.4 (every iPhone from the 8 on) and Android 14; 16.0 for iOS 18.4
    # (iPhone XS on) and Android 16. Read by emoji.js from /layout.css.
    "emoji_set": "13.1",
    # The hub's own words and colour (Appearance): its name (the page's heading and the browser
    # tab's), the line under it, and an accent colour for the main light and dark themes ("" keeps
    # theirs). The other themes keep their own colours.
    "hub_title": "Hub",
    "hub_subtitle": "You are connected to the network of the box.",
    "accent": "",
    # The light and dark palettes the owner chose (Appearance): per mode, any of PALETTE_ROLES as #rrggbb; a role
    # left out keeps the theme's own (or, for the accent, the one accent above). {} is the standard theme.
    "palette": {},
    # The Krab art at the foot of the admin pages and a few others: on, or off for a plainer look.
    "krab_art": True,
    # What guests see: a notice at the top of the hub page ("Back online at 6 pm"), until a time
    # (epoch seconds; 0 for no end), and how to reach whoever looks after the box, at its foot.
    "notice_text": "",
    "notice_until": 0,
    "keeper_contact": "",
    # Unique visitors counted by a helper of their own, from salted hashes it keeps in memory
    # (irate_box/root/visitors.py). On by default, as one of the setup's
    # decisions; off, the helper doesn't run at all.
    "visitor_counts": True,
    # Reports (anyone can report a post; the admin decides what counts): the
    # reasons offered, how many reports put a post in the queue, and whether it is hidden from
    # everyone else until looked at.
    "report_reasons": ["spam", "unkind", "personal details", "other"],
    "report_threshold": 1,
    "report_hide": False,
    # A save tied to its account, so its person may open and change it from another device once
    # logged in: off by default (the
    # admin's choice), a guest's saves stay exactly as they are either way.
    "saves_cross_device": False,
    # A sign-in made on a hotspot device is that device's: its session cookie, sent from the hotspot by any
    # other hardware address (a cookie read off the open network), is not taken. On by default; off, a
    # session is its cookie alone, wherever it is sent from.
    "pin_sessions": True,
    # Sign-in and identity (Security): how wrong passwords are slowed (accounts.PRESETS), whether the box adapts a
    # step either way, whether the commonest passwords count as several failures, and how a returning device is
    # known (its device cookie, its address, either or both).
    "signin_level": "standard",
    "signin_adaptive": False,
    "signin_common": True,
    "signin_known_by": "cookie",
    # A password being set (accounts._valid_password): its least length (15 by default, 12 or 8), its rules ("none", NIST's
    # advice, "letters-digits" or "three-kinds"), and whether one of the 10,000 commonest is refused. Passwords
    # already set are not checked again.
    "signin_min_length": 8,
    "signin_rules": "none",
    "signin_block_common": True,
    # A post is hidden (report_hide on) only once this many different people reported it: one person's reports
    # count once, but a person with many devices or accounts can still be several.
    "report_hide_min": 3,
    # Each person's share a day of the store's and the drop's storage (store.py Budget): off, half, quarter, eighth.
    "storage_share": "quarter",
    # Who sees the names of those signed in and around: users, or the admin only. Guests
    # only ever get the count; and each person decides whether their own name shows at all.
    "names_to": "users",
    # The setup tour: which of the decisions that touch security the owner has made,
    # by keeping the default or changing it where it lives. The box runs on the defaults until then.
    "setup_decided": [],
    # Setup steps the owner has muted: still listed, greyed,
    # but not counted in Overview's "needs attention" or the tour's "still to do". Hiding is the whole page.
    "setup_muted": [],
    # The Network page's changes made here that the owner has hidden as old news (handover:<file>,
    # otherap:<uuid>, wifisync): still there, one button away.
    "net_changes_hidden": [],
    # A tile a guest can't open (the setup decision "sign-in-offer"): for an app
    # open to users and left at "as its access", show its tile to guests too, with a lock that leads
    # to sign-in. Off (the default) shows it only to those who may open it, as before.
    "sign_in_offer": False,
    # What every tile does for one who sees it but may not open it, over the per-app choices (a
    # global override). "" (the default) leaves each app to its own choice.
    "locked_all": "",
    # A notebook per login (notebooks.py): "" decides by sign-up (private wherever people may sign
    # in), "private", or "communal" (the shared notes only). At most so many running at once, and
    # none started while the box has less than so much memory free.
    "notebooks": "",
    "notebooks_max": 5,
    "notebooks_keep_free_mb": 96,
    # How hard the box writes to its card (Recovery and monitoring): what may be lost in a crash or a
    # power cut in exchange for writing less. Owner data is written as it changes at every stop. Gentle is the
    # recommended level (root/recommended.py): the clock and the mesh saved every 30 and 15 minutes.
    "card_writes": "gentle",
}
POSTERS = ("guests", "users", "off")
WIDTHS = (45, 60, 80, 90, 100)
EMOJI_SETS = ("13.1", "15.0", "16.0")
NOTEPAD_TILES = ("notepad", "pastebin")
TEXT_LIMITS = {
    "hub_title": 40,
    "hub_subtitle": 120,
    "notice_text": 200,
    "keeper_contact": 200,
}


# A palette role and the colour variable it sets.
PALETTE_ROLES = {
    "bg": "--bg",
    "surface": "--surface",
    "border": "--border",
    "text": "--text",
    "muted": "--muted",
    "accent": "--accent",
}
PALETTE_MODES = ("light", "dark")


def valid_palette(value):
    return (
        isinstance(value, dict)
        and set(value) <= set(PALETTE_MODES)
        and all(
            isinstance(m, dict)
            and set(m) <= set(PALETTE_ROLES)
            and all(isinstance(c, str) and re.fullmatch(r"#[0-9a-f]{6}", c) for c in m.values())
            for m in value.values()
        )
    )


def palette_css(palette):
    """The owner's palettes as rules for the main themes only: dark where the page is dark (chosen, or Auto on a device
    not asking for light), light where it is light; the other themes keep their colours, and so does a visitor who
    chose a palette of their own (themes.js: data-palette: standard, low or high contrast) over the box's.
    """

    def block(colours):
        decl = "".join(f" {PALETTE_ROLES[r]}: {c};" for r, c in sorted(colours.items()))
        if "accent" in colours:
            decl += f" --accent-ink: {accent_ink(colours['accent'])};"
        return "{" + decl + " }"

    out = ""
    dark, light = palette.get("dark") or {}, palette.get("light") or {}
    if dark:
        out += (
            'html:root:not([data-palette])[data-theme="dark"] %s\n'
            "@media not all and (prefers-color-scheme: light) { html:root:not([data-palette]):not([data-theme]) %s }\n"
            % (block(dark), block(dark))
        )
    if light:
        out += (
            'html:root:not([data-palette])[data-theme="light"] %s\n'
            "@media (prefers-color-scheme: light) { html:root:not([data-palette]):not([data-theme]) %s }\n"
            % (block(light), block(light))
        )
    return out


def accent_ink(accent):
    """The text colour on the accent: white or near-black, whichever stands out more from it."""

    def lum(hexc):
        def ch(v):
            v /= 255
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

        r, g, b = (int(hexc[i : i + 2], 16) for i in (1, 3, 5))
        return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)

    a = lum(accent)
    return "#fff" if (1.05) / (a + 0.05) >= (a + 0.05) / (lum("#0f1117") + 0.05) else "#0f1117"


# The setup decisions (anything that has an impact on user or box security):
# web/admin-tour.js has each one's words and where it lives.
# With the setup's own steps and the backup: one list, one tour.
SETUP_DECISIONS = (
    "quick-setup",
    "visitors",
    "names",
    "signup",
    "sign-in-offer",
    "https",
    "root-policy",
    "hotspot",
    "guest-net",
    "ssh",
    "tailscale",
    "cockpit",
    "terminal",
    "password",
    "connection",
    "country",
    "security",
    "addons",
    "books",
    "backup",
)
REPORT_REASONS = ("spam", "unkind", "personal details", "illegal", "other")
_settings_lock = threading.Lock()


def valid_setting(key, value):
    want = type(DEFAULT_SETTINGS[key])
    if key in ("shout_who", "board_who"):
        return value in POSTERS
    if key in ("page_width", "admin_width", "shout_width", "board_width"):
        return type(value) is int and value in WIDTHS
    if key == "report_reasons":
        return (
            isinstance(value, list)
            and 0 < len(value) <= len(REPORT_REASONS)
            and all(v in REPORT_REASONS for v in value)
        )
    if key == "locked_all":
        return value == "" or value in LOCKED_AS
    if key == "net_changes_hidden":
        return (
            isinstance(value, list)
            and len(value) <= 32
            and all(
                isinstance(v, str) and re.fullmatch(r"(handover|otherap|wifisync)(:[A-Za-z0-9._-]{1,80})?", v)
                for v in value
            )
        )
    if key in ("setup_decided", "setup_muted"):
        return (
            isinstance(value, list) and len(value) <= len(SETUP_DECISIONS) and all(v in SETUP_DECISIONS for v in value)
        )
    if key == "emoji_set":
        return value in EMOJI_SETS
    if key in TEXT_LIMITS:
        return (
            isinstance(value, str)
            and len(value.strip()) <= TEXT_LIMITS[key]
            and (key != "hub_title" or value.strip())
            and not any(ord(c) < 32 for c in value)
        )
    if key == "accent":
        return value == "" or (isinstance(value, str) and re.fullmatch(r"#[0-9a-f]{6}", value) is not None)
    if key == "palette":
        return valid_palette(value)
    if key == "names_to":
        return value in ("users", "admin")
    if key == "signin_level":
        return value in accounts.LEVELS
    if key == "signin_known_by":
        return value in accounts.KNOWN_BY
    if key == "signin_min_length":
        return type(value) is int and value in accounts.MIN_LENGTHS
    if key == "signin_rules":
        return value in accounts.RULES
    if key == "report_hide_min":
        return type(value) is int and 1 <= value <= 10
    if key == "paste_ttl_hours":
        return type(value) is int and 1 <= value <= 72
    if key == "notepad_tile":
        return value in NOTEPAD_TILES
    if key == "storage_share":
        return value in store.SHARES
    if key == "report_threshold":
        return type(value) is int and 1 <= value <= 20
    if key == "notebooks":
        return value in notebooks.MODES
    if key == "card_writes":
        return value in CARD_WRITES
    if key == "notebooks_max":
        return type(value) is int and value in notebooks.MAX_CHOICES
    if key == "notebooks_keep_free_mb":
        return type(value) is int and value in notebooks.FREE_CHOICES
    return type(value) is want and (want is not int or value >= 0)


# The write-intensity ladder: seconds between the hub clock's saves and the mesh nodes' saves, per stop.
# (Crash watch reads the same setting for its snapshots: crashwatch.card_writes.)
CARD_WRITES = {
    "everything": (60, 60),
    "thrifty": (600, 300),
    "gentle": (1800, 900),
    "saver": (3600, 1800),
}


def apply_settings(data):
    clock_every, mesh_every = CARD_WRITES.get(data.get("card_writes"), CARD_WRITES["gentle"])
    if "CLOCK" in globals():
        CLOCK.flush_interval = clock_every
    meshbridge.SAVE_EVERY = mesh_every
    store.MAX_TOTAL = max(1, data["store_max_total_mb"]) << 20
    store.SAVE_TTL = data["store_save_ttl_hours"] * 3600
    store.DROP_MAX_TOTAL = max(1, data["drop_max_total_mb"]) << 20
    store.DROP_TTL = data["drop_ttl_hours"] * 3600
    store.PASTE_TTL = data["paste_ttl_hours"] * 3600


def load_settings():
    data = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_FILE) as fh:
            stored = json.load(fh)
    except (OSError, ValueError):
        return data
    if isinstance(stored, dict):
        for key in DEFAULT_SETTINGS:
            if valid_setting(key, stored.get(key)):
                data[key] = stored[key]
        if (
            "admin_width" not in stored
        ):  # chosen before the admin pages had a width of their own: the one width for both
            data["admin_width"] = data["page_width"]
    return data


def save_settings(data):
    durable.write_checked(SETTINGS_FILE, json.dumps(data))


# Held in memory so a page full of /status pollers costs no disk reads.
_settings = load_settings()
apply_settings(_settings)
# The notebooks per login: the list of those running starts empty with the hub (a notebook left
# running from before is stopped, and opens again on its owner's next visit).
NOTEBOOKS = notebooks.Notebooks(
    lambda path: socket_listening(path),
    lambda k: accounts.has_session(k),
    lambda: settings_snapshot(),
    lambda: accounts.settings()["signup"],
    WEB_SERVER,
)


def settings_snapshot():
    with _settings_lock:
        return dict(_settings)


# --- quick presets -----------------------------------------------------------------------------
# Two independent dials (purpose and durability), each a data file in presets.d/. The hub works out
# what changes, applies the hub's own settings, and asks root for the rest through the same paths a
# hand change uses. One record of the whole application is kept for Undo.
PRESET_RECORD = STATE_DIR / "preset-applied.json"


def _read_json(path, default=None):
    try:
        value = json.loads(path.read_text())
        return value
    except (OSError, ValueError):
        return default


def _write_preset_record(record):
    durable.write_checked(PRESET_RECORD, json.dumps(record, indent=1, sort_keys=True) + "\n")


def _preset_record():
    data = _read_json(PRESET_RECORD, {})
    return data if isinstance(data, dict) else {}


def _preset_report():
    return _read_json(CONTROL_DIR / "health.json", {}) or {}


def _preset_install_options():
    try:
        return (STATE_DIR / "install-options").read_text().split()
    except OSError:
        return []


def _preset_addons_installed():
    opts = set(_preset_install_options())
    return {name for name, spec in manifests.addons(MANIFESTS).items() if spec["addon"]["option"] in opts}


def _preset_kits_installed():
    data = _read_json(CONTROL_DIR / "kits.json", {}) or {}
    return set((data.get("installed") or {}).keys())


def _preset_access_state():
    try:
        return access.read(ACCESS_STATE)
    except Exception:  # noqa: BLE001 - an unreadable access file is the defaults
        return access.defaults()


def _preset_arch(name):
    name = str(name or "").lower()
    if name.startswith("armv7"):
        return "armv7"
    if name.startswith("aarch64") or name.startswith("arm64"):
        return "aarch64"
    if name.startswith("x86_64") or name.startswith("amd64"):
        return "x86_64"
    if name.startswith("armv6"):
        return "armv6"
    return name


def _preset_memory_mb():
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError):
        pass
    return 0


def _preset_facts():
    rep = _preset_report()
    settings = rep.get("settings") or {}
    groups = []
    for key in ("groups", "card_groups", "hardening_groups"):
        groups.extend(settings.get(key) or [])
    flash_free = any(
        g.get("key") == "journal" and any(o.get("value") == "flash" for o in g.get("options") or []) for g in groups
    )
    card = storage.places().get("card") or {}
    free_mb = (card.get("free") or 0) // (1 << 20)
    return {
        "arch": _preset_arch(platform.machine()),
        "memory_mb": _preset_memory_mb(),
        "free_mb": free_mb,
        "flash_free": flash_free,
        "access": _preset_access_state(),
        "addons": _preset_addons_installed(),
        "kits": _preset_kits_installed(),
        "report": rep,
    }


def _choice_group_key(choice):
    kind, _, arg = choice.partition(":")
    if kind == "card-set":
        return arg.partition(":")[0]
    if kind.startswith("crashwatch-"):
        return kind[len("crashwatch-") :]
    return kind


def _preset_choice_current(choice, rep):
    settings = (rep or {}).get("settings") or {}
    groups = []
    for key in ("groups", "card_groups", "hardening_groups"):
        groups.extend(settings.get(key) or [])
    wanted = _choice_group_key(choice)
    for group in groups:
        if group.get("key") == wanted and group.get("current") is not None:
            return group["current"]
    for group in groups:
        for option in group.get("options") or []:
            if option.get("choice") == choice:
                return group.get("current")
    if choice.startswith("autoupdate-set:"):
        # The owner's pattern as root's security scan published it (security.py's unattended finding): the hub
        # cannot import irate_box/root, which is root's alone.
        for finding in (_read_json(SECURITY_STATE, {}) or {}).get("findings") or []:
            pattern = finding.get("pattern") if finding.get("id") == "unattended" else None
            if isinstance(pattern, dict) and pattern.get("chosen"):
                return f"{pattern.get('often')}-{pattern.get('act')}"
        return None
    return None


def _preset_before(entry, facts):
    kind = entry.get("type")
    if kind == "hub":
        return _settings.get(entry.get("key"))
    if kind == "accounts":
        return accounts.settings().get(entry.get("key"))
    if kind == "hotspot":
        return hotspot.load().get("mode")
    if kind == "access":
        return access.mode_of(facts["access"], entry.get("app"))
    if kind == "addon":
        return entry.get("addon") in facts["addons"]
    if kind == "kit":
        return entry.get("kit") in facts["kits"]
    if kind == "choice":
        return _preset_choice_current(entry.get("choice"), facts.get("report"))
    return None


def _preset_after(entry):
    if entry.get("type") in ("addon", "kit"):
        return entry.get("on", True) is not False
    return entry.get("value", entry.get("mode"))


def _preset_setup_id(entry):
    """The setup step an entry answers, if any: signup, hotspot, terminal, addons."""
    kind = entry.get("type")
    if kind == "accounts" and entry.get("key") == "signup":
        return "signup"
    if kind == "hotspot":
        return "hotspot"
    if kind == "access" and entry.get("app") == "term":
        return "terminal"
    if kind in ("addon", "kit"):
        return "addons"
    return None


def _preset_setup_ids(record, answers=None):
    """The setup steps the preset completed: quick-setup, and each step whose entry applied.
    answers ({request id: result}) filters out a step whose root request failed; at apply time,
    only the entries that needed no root request are known to have applied."""
    done = {"quick-setup"}
    for item in record.get("changes") or []:
        if not item.get("ok"):
            continue
        step = _preset_setup_id(item.get("entry") or {})
        if not step:
            continue
        request = item.get("request")
        if request and answers is not None and not (answers.get(request) or {}).get("ok"):
            continue
        done.add(step)
    return sorted(done)


def _mark_setup_decided(steps):
    """Keep the setup steps a completed preset answered, with the same setting the tour writes.
    Returns the steps that were not decided before: Undo takes exactly those back out."""
    if not steps:
        return []
    current = settings_snapshot()
    decided = list(current.get("setup_decided") or [])
    added = [step for step in steps if step not in decided]
    if added:
        _apply_hub_settings({"setup_decided": decided + added})
    return added


def _unmark_setup_decided(steps):
    """Take back the steps a preset added, leaving anything decided before or changed since."""
    if not steps:
        return []
    current = settings_snapshot()
    decided = list(current.get("setup_decided") or [])
    removed = [step for step in steps if step in decided]
    if removed:
        _apply_hub_settings({"setup_decided": [step for step in decided if step not in removed]})
    return removed


def _undo_setup_steps(record):
    """The steps an undo takes back: what the preset added, less what was decided or changed since."""
    kept = set(record.get("setup_kept") or [])
    return _unmark_setup_decided([step for step in record.get("setup_added") or [] if step not in kept])


def _apply_hub_settings(patch):
    """A patch to the hub's own settings, through the same validation and save as the settings page."""
    with _settings_lock:
        was_counting = _settings.get("visitor_counts")
        for key in DEFAULT_SETTINGS:
            if key in patch and valid_setting(key, patch[key]):
                _settings[key] = patch[key]
        current = dict(_settings)
        save_settings(current)
        apply_settings(current)
        if current["visitor_counts"] != was_counting or not VISITORS_WANT.exists():
            write_visitors_want(current["visitor_counts"])
    return current


def _preset_entries(purpose_id, durability_id):
    purpose, durability = presets.get(purpose_id), presets.get(durability_id)
    if not purpose or purpose.get("kind") != "purpose":
        raise ValueError(f"there is no purpose preset called {purpose_id}")
    if not durability or durability.get("kind") != "durability":
        raise ValueError(f"there is no durability preset called {durability_id}")
    facts = _preset_facts()
    entries, left = presets.resolve((purpose.get("entries") or []) + (durability.get("entries") or []), facts)
    return purpose, durability, facts, entries, left


def preset_preview(purpose_id=None, durability_id=None):
    purpose = presets.get(purpose_id) if purpose_id else None
    durability = presets.get(durability_id) if durability_id else None
    if not purpose and not durability:
        raise ValueError("choose a purpose or a durability")
    if purpose and purpose.get("kind") != "purpose":
        raise ValueError(f"there is no purpose preset called {purpose_id}")
    if durability and durability.get("kind") != "durability":
        raise ValueError(f"there is no durability preset called {durability_id}")
    facts = _preset_facts()
    entries, left = presets.resolve(
        (purpose.get("entries") if purpose else []) + (durability.get("entries") if durability else []), facts
    )
    changes, installs = [], []
    for entry in entries:
        before, after = _preset_before(entry, facts), _preset_after(entry)
        if before == after:
            continue
        item = {
            "type": entry.get("type"),
            "label": presets.label(entry),
            "why": entry.get("why"),
            "before": before,
            "after": after,
            "entry": entry,
        }
        (installs if entry.get("type") in ("addon", "kit") else changes).append(item)
    left_out = [
        {
            "label": presets.label(item["entry"]),
            "why": item["why"],
            "entry": item["entry"],
        }
        for item in left
    ]
    setup = sorted({step for entry in entries if (step := _preset_setup_id(entry))})
    return {
        "purpose": purpose["id"] if purpose else None,
        "purpose_title": purpose.get("title") if purpose else None,
        "durability": durability["id"] if durability else None,
        "durability_title": durability.get("title") if durability else None,
        "changes": changes,
        "installs": installs,
        "left_out": left_out,
        "setup": setup,
        "summary": _preset_summary(changes, installs, left_out),
        "automatic_undo": _preset_return_hours(durability) if durability else None,
    }


def _preset_summary(changes, installs, left_out):
    parts = []
    if changes:
        parts.append(f"{len(changes)} setting{'s' if len(changes) != 1 else ''} change")
    if installs:
        parts.append(
            f"{len(installs)} app{'s' if len(installs) != 1 else ''} or toolkit{'s' if len(installs) != 1 else ''} installed"
        )
    if left_out:
        parts.append(f"{len(left_out)} left out")
    return ("Apply: " + ", ".join(parts) + ".") if parts else "Nothing changes: the box already has this."


def _preset_return_hours(durability):
    hours = durability.get("auto_return_hours")
    return hours if isinstance(hours, (int, float)) and hours > 0 else None


def _set_hotspot_mode(mode):
    settings = dict(mode) if isinstance(mode, dict) else dict(hotspot.load(), mode=mode)
    return hotspot.save(settings)


def apply_preset(purpose_id, durability_id):
    """Apply a purpose and a durability preset. Hub settings and accounts are done here; access,
    add-ons and toolkits go to root one request each, and root's choices in one request. The record
    says what was before and after, for Undo."""
    previous = _preset_record()
    purpose, durability, facts, entries, left = _preset_entries(purpose_id, durability_id)
    changes, hub_patch, accounts_patch, hotspot_mode = [], {}, {}, None
    ids, failed = [], []
    for entry in entries:
        kind = entry.get("type")
        before, after = _preset_before(entry, facts), _preset_after(entry)
        item = {
            "type": kind,
            "label": presets.label(entry),
            "why": entry.get("why"),
            "before": before,
            "after": after,
            "entry": entry,
            "ok": True,
        }
        if kind == "hotspot":
            item["before_full"] = hotspot.load()
        if before != after:
            try:
                if kind == "hub":
                    hub_patch[entry["key"]] = after
                elif kind == "accounts":
                    accounts_patch[entry["key"]] = after
                elif kind == "hotspot":
                    hotspot_mode = after
                    item["after_full"] = dict(hotspot.load(), mode=after)
                elif kind == "access":
                    request = control_request({"action": "access", "app": entry["app"], "mode": after})
                    ids.append(request)
                    item["request"] = request
                elif kind == "addon":
                    request = control_request({"action": "addon", "addon": entry["addon"], "on": after is True})
                    ids.append(request)
                    item["request"] = request
                elif kind == "kit":
                    request = control_request({"action": "kit-install", "kit": entry["kit"]})
                    ids.append(request)
                    item["request"] = request
            except Exception as exc:  # noqa: BLE001 - one request that cannot be made leaves the others
                item["ok"] = False
                failed.append(f"{item['label']}: {getattr(exc, 'message', exc)}")
        changes.append(item)
    if hub_patch:
        _apply_hub_settings(hub_patch)
    if accounts_patch:
        try:
            accounts.set_settings(**accounts_patch)
        except Exception as exc:  # noqa: BLE001 - the other settings still apply
            failed.append(f"Accounts: {getattr(exc, 'message', exc)}")
            for item in changes:
                if item["type"] == "accounts":
                    item["ok"] = False
    if hotspot_mode:
        try:
            _set_hotspot_mode(hotspot_mode)
        except Exception as exc:  # noqa: BLE001
            failed.append(f"The hotspot: {getattr(exc, 'message', exc)}")
            for item in changes:
                if item["type"] == "hotspot":
                    item["ok"] = False
    if any(item["type"] == "choice" and item["ok"] and item["before"] != item["after"] for item in changes):
        try:
            ids.append(
                control_request({"action": "preset-apply", "purpose": purpose["id"], "durability": durability["id"]})
            )
        except Exception as exc:  # noqa: BLE001
            failed.append(f"Root's settings: {getattr(exc, 'message', exc)}")
    return_durability = None
    if previous.get("status") in ("done", "applying") and previous.get("durability"):
        return_durability = previous["durability"]
    elif durability.get("id") != "balanced":
        return_durability = "balanced"
    hours = _preset_return_hours(durability) if durability.get("id") == "full" else None
    record = {
        "at": time.time(),
        "purpose": purpose["id"],
        "purpose_title": purpose.get("title"),
        "durability": durability["id"],
        "durability_title": durability.get("title"),
        "return_durability": return_durability,
        "returns_at": time.time() + hours * 3600 if hours else None,
        "changes": changes,
        "left_out": [{"label": presets.label(x["entry"]), "why": x["why"]} for x in left],
        "ids": ids,
        "failed": failed,
        "status": "applying" if ids else "done",
        "setup": [],
        "setup_added": [],
    }
    if record["status"] == "done":
        record["setup"] = _preset_setup_ids(record)
        record["setup_added"] = _mark_setup_decided(record["setup"])
    _write_preset_record(record)
    return record


def preset_undo():
    record = _preset_record()
    if not record or record.get("status") == "undone":
        raise ValueError("there is no preset to undo")
    if record.get("status") in ("applying", "undoing"):
        raise ValueError("the preset is still being applied or undone")
    changes = record.get("changes") or []
    current = _preset_facts()
    hub_patch, accounts_patch, hotspot_mode = {}, {}, None
    ids, kept, kept_setup = [], [], set()
    for item in changes:
        entry = item.get("entry") or {}
        before, after = item.get("before"), item.get("after")
        now = _preset_before(entry, current)
        if now != after:
            kept.append({"label": item.get("label"), "now": now, "after": after})
            if step := _preset_setup_id(entry):
                kept_setup.add(step)
            continue
        kind = entry.get("type")
        try:
            if kind == "hub":
                hub_patch[entry["key"]] = before
            elif kind == "accounts":
                accounts_patch[entry["key"]] = before
            elif kind == "hotspot":
                hotspot_mode = item.get("before_full") or before
            elif kind == "access":
                ids.append(control_request({"action": "access", "app": entry["app"], "mode": before}))
            elif kind == "addon":
                ids.append(control_request({"action": "addon", "addon": entry["addon"], "on": before is True}))
            elif kind == "kit":
                ids.append(control_request({"action": "kit-remove", "kit": entry["kit"]}))
        except Exception as exc:  # noqa: BLE001
            kept.append({"label": item.get("label"), "problem": getattr(exc, "message", exc)})
            if step := _preset_setup_id(entry):
                kept_setup.add(step)
    if hub_patch:
        _apply_hub_settings(hub_patch)
    if accounts_patch:
        accounts.set_settings(**accounts_patch)
    if hotspot_mode:
        _set_hotspot_mode(hotspot_mode)
    if any(item.get("type") == "choice" for item in changes):
        try:
            ids.append(control_request({"action": "preset-undo"}))
        except Exception as exc:  # noqa: BLE001
            kept.append({"label": "Root's settings", "problem": getattr(exc, "message", exc)})
    record["status"] = "undoing" if ids else "undone"
    record["undone_at"] = time.time()
    record["ids"] = ids
    record["kept"] = kept
    record["setup_kept"] = sorted(kept_setup)
    if record["status"] == "undone":
        _undo_setup_steps(record)
    _write_preset_record(record)
    return record


def _preset_refresh_status():
    record = _preset_record()
    if not record or record.get("status") not in ("applying", "undoing"):
        return record
    results = {r.get("id"): r for r in control_results(40)}
    ids = record.get("ids") or []
    if ids and all(rid in results for rid in ids):
        done = record["status"] == "applying"
        record["status"] = "done" if done else "undone"
        record["answered"] = [
            {
                "id": rid,
                "ok": bool(results[rid].get("ok")),
                "message": results[rid].get("message"),
            }
            for rid in ids
        ]
        if done:
            record["setup"] = _preset_setup_ids(record, results)
            record["setup_added"] = _mark_setup_decided(record["setup"])
        else:
            _undo_setup_steps(record)
        _write_preset_record(record)
    return record


def _preset_view():
    record = _preset_refresh_status()
    facts = _preset_facts()
    own = []
    if record.get("status") in ("done", "applying"):
        for item in record.get("changes") or []:
            entry = item.get("entry") or {}
            now = _preset_before(entry, facts)
            if now != item.get("after"):
                own.append({"label": item.get("label"), "now": now, "was": item.get("after")})
    options = _preset_install_options()
    suggested = {}
    if "--profile" in options and options.index("--profile") + 1 < len(options):
        suggested["purpose"] = options[options.index("--profile") + 1]
    if "--durability" in options and options.index("--durability") + 1 < len(options):
        suggested["durability"] = options[options.index("--durability") + 1]
    current = {
        "purpose": record.get("purpose") if record.get("status") in ("done", "applying") else suggested.get("purpose"),
        "durability": record.get("durability")
        if record.get("status") in ("done", "applying")
        else suggested.get("durability"),
    }
    return {
        "purposes": [{k: p.get(k) for k in ("id", "title", "summary")} for p in presets.load("purpose")],
        "durabilities": [
            {k: p.get(k) for k in ("id", "title", "summary", "auto_return_hours")} for p in presets.load("durability")
        ],
        "current": current,
        "suggested": suggested,
        "record": record,
        "own_changes": own,
        "results": control_results(20),
    }


def _apply_durability_only(durability_id):
    """A durability preset's changes alone, without touching the purpose. Returns (changes, request ids)."""
    durability = presets.get(durability_id)
    if not durability or durability.get("kind") != "durability":
        raise ValueError(f"there is no durability preset called {durability_id}")
    facts = _preset_facts()
    entries, left = presets.resolve(durability.get("entries") or [], facts)
    changes, hub_patch, ids = [], {}, []
    for entry in entries:
        before, after = _preset_before(entry, facts), _preset_after(entry)
        item = {
            "type": entry.get("type"),
            "label": presets.label(entry),
            "why": entry.get("why"),
            "before": before,
            "after": after,
            "entry": entry,
            "ok": True,
        }
        if before != after:
            try:
                if entry.get("type") == "hub":
                    hub_patch[entry["key"]] = after
                elif entry.get("type") == "choice":
                    pass
            except Exception as exc:  # noqa: BLE001
                item["ok"] = False
                item["problem"] = str(exc)
        changes.append(item)
    if hub_patch:
        _apply_hub_settings(hub_patch)
    if any(item["type"] == "choice" and item["before"] != item["after"] for item in changes):
        ids.append(control_request({"action": "preset-apply", "durability": durability_id, "record": False}))
    return changes, left, ids


def _preset_tick(now=None):
    """Full logging's automatic return to the durability the box had, after a day.

    Only the durability entries change: the administrator's purpose choices of the day, the
    add-ons they installed or removed, and the earlier record for Undo are left alone."""
    record = _preset_record()
    if record.get("status") != "done" or not record.get("returns_at"):
        return None
    now = time.time() if now is None else now
    if now < record["returns_at"]:
        return None
    back = record.get("return_durability") or "balanced"
    durability = presets.get(back)
    changes, _left, ids = _apply_durability_only(back)
    # The record stays, for Undo; its durability entries now say where the automatic return left
    # them, so they are not reported as the administrator's own changes.
    for item in changes:
        for old in record.get("changes") or []:
            if old.get("entry") == item.get("entry"):
                old["after"] = item.get("after")
    record["durability"] = back
    record["durability_title"] = durability.get("title") if durability else back
    record["returned_at"] = now
    record["returns_at"] = None
    if ids:
        record.setdefault("return_ids", []).extend(ids)
    _write_preset_record(record)
    return record


def online_count(now):
    with _seen_lock:
        for addr, seen in list(_seen.items()):
            if now - seen > ONLINE_WINDOW:
                del _seen[addr]
        return len(_seen)


def joined_count():
    """Devices with a DHCP lease, or None where there is no dnsmasq (i.e. in dev).
    Lease expiry is a wall-clock timestamp, which is fiction on a board with no RTC,
    so the lines are counted rather than filtered -- dnsmasq prunes the file itself."""
    try:
        with open(LEASES) as fh:
            return sum(1 for line in fh if line.strip())
    except OSError:
        return None


ARP_TABLE = Path(os.environ.get("HUB_ARP_TABLE", "/proc/net/arp"))
MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")


def device_of(addr):
    """The hardware address of a hotspot device, from the hotspot's DHCP leases (expiry, MAC, IP, …), else
    the kernel's neighbour table; None for an address off the hotspot, or one neither knows."""
    net = ap_net()
    try:
        if not net or ipaddress.ip_address(addr) not in net:
            return None
    except ValueError:
        return None
    for path, ip_col, mac_col in ((LEASES, 2, 1), (ARP_TABLE, 0, 3)):
        try:
            lines = path.read_text().splitlines()
        except OSError:
            continue
        for line in lines:
            f = line.split()
            if len(f) > max(ip_col, mac_col) and f[ip_col] == addr and MAC_RE.fullmatch(f[mac_col].lower()):
                if f[mac_col] != "00:00:00:00:00:00":
                    return f[mac_col].lower()
    return None


_signin_numbers = {}


def signin_numbers(level):
    """accounts.preset_numbers, once a run: a day of an attacker played out costs a few milliseconds."""
    if level not in _signin_numbers:
        _signin_numbers[level] = accounts.preset_numbers(level)
    return _signin_numbers[level]


IDENTITY_KEY_FILE = STATE_DIR / "identity.key"
_identity_key = []


def identity_hash(identity):
    """A visitor's identity (account:<name>, device:<mac> or addr:<ip>) as the hub keeps it where it is stored:
    keyed with a secret of the hub's own (identity.key, the hub's only), so the files say nothing of who it was."""
    if not _identity_key:
        try:
            key = IDENTITY_KEY_FILE.read_bytes()
        except OSError:
            key = b""
        if len(key) != 32:
            key = secrets.token_bytes(32)
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            fd = os.open(IDENTITY_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as out:
                out.write(key)
        _identity_key.append(key)
    return hmac.new(_identity_key[0], identity.encode(), hashlib.sha256).hexdigest()[:32]


def port_listening(port):
    """Whether a TCP socket is listening on this port, read from the kernel's own table rather than
    opened. A connection is logged by the service: ngIRCd writes four lines for each, and the hub's
    status poll every few seconds filled box 181's journal with them. /proc/net/tcp and tcp6 list
    every socket; state 0A is LISTEN. The hub can read them under its sandbox."""
    want = f":{port:04X}"
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(name, encoding="ascii", errors="replace") as fh:
                next(fh, None)  # the header line
                for line in fh:
                    fields = line.split()
                    if len(fields) > 3 and fields[3] == "0A" and fields[1].endswith(want):
                        return True
        except OSError:
            continue
    return False


def socket_listening(path):
    """A service on a UNIX socket (SilverBullet's: no TCP port at all; ttyd's)."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            s.connect(path)
            return True
    except PermissionError:
        # There, but not the hub's to open (ttyd's is root's and the web server's group's).
        # Its folder is the unit's RuntimeDirectory, gone when the unit stops, so it is live.
        return True
    except OSError:
        return False


def unit_states(units):
    """{unit: (installed?, active?, enabled?)} from one `systemctl show`, or {} where there
    is no systemd to ask (a dev machine): the caller then treats every unit as installed.
    """
    try:
        out = subprocess.run(  # noqa: TID251
            [
                "systemctl",
                "show",
                "--property=Id,LoadState,ActiveState,UnitFileState",
                *units,
            ],
            capture_output=True,
            text=True,
            timeout=2,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    states = {}
    for block in out.strip().split("\n\n"):
        fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if "Id" in fields:
            states[fields["Id"]] = (
                fields.get("LoadState") not in ("not-found", ""),
                fields.get("ActiveState") == "active",
                fields.get("UnitFileState") == "enabled",
            )
    # A missing unit still gets a block, under the name it was asked for.
    return states


def kiwix_why():
    """Why /wiki/ is not running, in words a guest or the owner can act on. Cheap enough for
    /status (cached with it): the ZIM headers only, never kiwix-manage."""
    books = sorted(librarian.ZIM_DIR.glob("*.zim")) if librarian.ZIM_DIR.is_dir() else []
    if not books:
        return "No books yet. Add one on the Books page, or from a USB drive."
    bad = [b for b in books if zimcheck.header_problem(b)]
    if len(bad) == len(books):
        return (
            f"None of the {len(books)} book{'s' if len(books) != 1 else ''} can be read (damaged or unfinished "
            "copies). Health says which, and can set them aside."
        )
    try:
        has_books = "<book " in librarian.LIBRARY_XML.read_text(errors="replace")
    except OSError:
        has_books = False
    if not has_books:
        return "The library is empty, though there are books: Health → Rebuild the library."
    return "Kiwix is not running. Health says why, and can start it again."


def service_status(proxied, services=None):
    """Per-service state: "running", "stopped" (installed, not answering) or "missing".
    `up` stays for the tiles: running, and reachable because the web server is in front. Probes
    are cached so a page full of pollers costs one sweep per STATUS_CACHE_S."""
    services = SERVICES if services is None else services
    now = time.monotonic()
    if now - _status_cache["at"] > STATUS_CACHE_S:
        _status_cache["ports"] = {svc["port"]: port_listening(svc["port"]) for svc in services if "port" in svc}
        _status_cache["sockets"] = {
            svc["socket"]: socket_listening(svc["socket"]) for svc in services if "socket" in svc
        }
        _status_cache["units"] = unit_states([s["unit"] for s in services if "unit" in s])
        _status_cache["why"] = {}
        _status_cache["at"] = now
    units = _status_cache["units"]
    out = []
    for svc in services:
        installed, active, _ = units.get(svc["unit"], (True, False, False)) if "unit" in svc else (True, False, False)
        if "local_dir" in svc:
            installed = Path(svc["local_dir"]).is_dir()
            running = installed and proxied
        elif "root" in svc:
            root = os.environ.get(svc["root"])
            installed = root is None or Path(root).is_dir()
            running = installed and proxied
        elif svc.get("self"):
            running = True  # it is answering this request
        elif svc.get("proxy"):
            running = proxied
        elif svc.get("active"):
            running = installed and active
        elif "socket" in svc:
            running = _status_cache["sockets"].get(svc["socket"], False)
        else:
            running = _status_cache["ports"].get(svc["port"], False)
        state = "running" if running else "stopped" if installed else "missing"
        entry = {
            "path": svc["path"],
            "name": svc["name"],
            "state": state,
            "up": proxied and running,
        }
        if "note" in svc:
            entry["note"] = svc["note"]
        if svc["name"] == TAILSCALE_NAME and running:
            # Running is not reachable: a box never logged in to a Tailscale network can't be reached through it.
            ts = tailscale_backend()
            if ts and ts["state"] == "needs-login":
                entry["note"] = (
                    "running, but not signed in to a Tailscale network, so nothing reaches the box through it (System → Access)"
                )
        if state == "stopped" and svc.get("unit") == "kiwix.service":
            why = _status_cache.setdefault("why", {})
            if "kiwix" not in why:
                why["kiwix"] = kiwix_why()
            entry["why"] = why["kiwix"]
        out.append(entry)
    return out


# --- unique visitors ----------------------------------------------------------------
# The hub can't start or stop the counting helper (it runs as root, to read the leases): it records
# the owner's choice in VISITORS_WANT, and a root path unit (irate-box-visitors-switch.path) applies
# it (scripts/visitors-apply.sh). The helper leaves only two numbers in VISITORS_COUNTS.
VISITORS_WANT = STATE_DIR / "visitors.want"
VISITORS_COUNTS = Path(os.environ.get("HUB_VISITORS_COUNTS", "/run/irate-box-visitors/counts.json"))


def write_visitors_want(on):
    tmp = VISITORS_WANT.parent / (VISITORS_WANT.name + ".tmp")
    tmp.write_text("on\n" if on else "off\n")
    os.replace(tmp, VISITORS_WANT)


def visitor_counts():
    """{day, week} from the helper, or None (off, not running yet, or nothing written)."""
    if not _settings.get("visitor_counts"):
        return None
    try:
        data = json.loads(VISITORS_COUNTS.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or type(data.get("day")) is not int or type(data.get("week")) is not int:
        return None
    return {
        "day": data["day"],
        "week": data["week"],
        "date": str(data.get("date", ""))[:10],
    }


# --- remote access -------------------------------------------------------------
# The hub runs unprivileged, so it cannot start tailscaled itself. It records what the
# operator asked for in TAILSCALE_WANT, and a root path unit (irate-box-tailscale.path,
# set up by install.sh) applies it with tailscale-apply.sh. One line:
#   off | on | on <seconds>   -- a timed session ends by itself, and at the next boot.
TAILSCALE_WANT = STATE_DIR / "tailscale.want"
TAILSCALE_MAX_HOURS = 72


_tailscale_cache = {"at": -1e9, "val": None}


def tailscale_backend(run=subprocess.run):  # noqa: TID251
    """Tailscale's own state while tailscaled runs, from `tailscale status --json` (the hub may ask: it is only read):
    {"state": "connected" | "needs-login" | another of its states, lowercased, "name", "tailnet", "ip"}; None when it
    can't be asked (not running, no CLI). Cached as the services' states are."""
    now = time.monotonic()
    if now - _tailscale_cache["at"] < STATUS_CACHE_S:
        return _tailscale_cache["val"]
    val = None
    try:
        r = run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=5)
        d = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        d = None
    if isinstance(d, dict) and isinstance(d.get("BackendState"), str):
        me, net = d.get("Self") or {}, d.get("CurrentTailnet") or {}
        bs = d["BackendState"]
        val = {
            "state": {"Running": "connected", "NeedsLogin": "needs-login"}.get(bs, bs.lower()),
            "name": me.get("DNSName", "").rstrip(".") or me.get("HostName"),
            "tailnet": net.get("Name"),
            "ip": next(iter(me.get("TailscaleIPs") or []), None),
        }
    _tailscale_cache.update(at=now, val=val)
    return val


def read_tailscale_want():
    try:
        parts = TAILSCALE_WANT.read_text().split()
    except OSError:
        parts = []
    if parts[:1] == ["on"]:
        if len(parts) == 2 and parts[1].isdigit():
            return {"mode": "timed", "hours": int(parts[1]) // 3600}
        return {"mode": "on"}
    return {"mode": "off"}


def write_tailscale_want(mode, hours=None):
    line = {"off": "off", "on": "on"}.get(mode)
    if mode == "timed":
        line = f"on {hours * 3600}"
    tmp = TAILSCALE_WANT.parent / (TAILSCALE_WANT.name + ".tmp")
    with open(tmp, "w") as fh:
        fh.write(line + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, TAILSCALE_WANT)
    _status_cache["at"] = 0.0  # the next /status should show the change, not a cached sweep


# --- the librarian -------------------------------------------------------------
# Keeps ZIM books current from their sources (librarian.py). The page reads a snapshot and
# posts actions; anything that touches the network or the card runs in one background
# thread, and the librarian's own lock keeps it from overlapping the hourly timer.
_library_job = {"thread": None, "action": None, "result": None}
_library_lock = threading.Lock()

# The quick installer's queue: kept in the hub's state so a reload finds it, run one item after
# another. Apps and add-ons first, then the books their docs name.
INSTALL_QUEUE = STATE_DIR / "install-queue.json"
_queue_lock = threading.Lock()
_queue_job = {"thread": None, "items": [], "current": None, "results": [], "settings": {}}


def _queue_read():
    try:
        data = json.loads(INSTALL_QUEUE.read_text())
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    items = data.get("items") if isinstance(data.get("items"), list) else []
    return {"items": items, "settings": data.get("settings") if isinstance(data.get("settings"), dict) else {}}


def _queue_write(data):
    INSTALL_QUEUE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=INSTALL_QUEUE.parent, prefix=".install-queue.")
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=1)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, INSTALL_QUEUE)


def queue_order(items):
    """The install order: app bundles, service add-ons and web add-ons first, then books."""
    first = {"app": 0, "addon": 1, "local": 2}
    return sorted(items, key=lambda item: first.get(item.get("kind"), 3))


def _queue_item(raw):
    """One checked item from the page, or None. Ids are the manifests' own; a book must be one a
    manifest's docs names, and its source comes from there, never from the request."""
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind")
    ident = str(raw.get("id") or "")
    if kind == "app":
        if not manifests.ID_RE.fullmatch(ident):
            return None
        return {"kind": kind, "id": ident, "title": str(raw.get("title") or ident)[:120]}
    if kind == "addon":
        if not manifests.ID_RE.fullmatch(ident):
            return None
        entry = manifests.addons(MANIFESTS).get(ident)
        if not entry:
            return None
        return {
            "kind": "addon",
            "id": ident,
            "title": entry["addon"]["title"],
            **({"consent": entry["addon"]["consent"]} if entry["addon"].get("consent") else {}),
        }
    if kind == "local":
        if not manifests.ID_RE.fullmatch(ident):
            return None
        entry = manifests.catalogue().get(ident)
        if not entry:
            return None
        return {
            "kind": "local",
            "id": ident,
            "title": entry["addon"]["title"],
            "consent": entry["addon"]["consent"],
        }
    if kind == "book":
        book = str(raw.get("book") or "")
        if not book:
            return None
        for m in manifests.load_all():
            for doc in m.get("docs", []):
                if doc.get("book") == book:
                    return {
                        "kind": "book",
                        "id": book,
                        "book": book,
                        "title": doc.get("title") or book,
                        "source": dict(doc["source"]),
                        "size_mb": int(doc.get("size_mb") or 0),
                    }
        return None
    return None


def queue_snapshot():
    data = _queue_read()
    with _queue_lock:
        thread = _queue_job["thread"]
        running = bool(thread and thread.is_alive())
        return {
            **data,
            # What is installing, and the items left for their own consent: both stay on the page.
            "items": queue_order(_queue_job["items"] + list(_queue_job.get("held") or []))
            if running
            else data["items"],
            "running": running,
            "waiting": bool(_queue_job.get("waiting")),
            "current": _queue_job["current"],
            "results": list(_queue_job["results"]),
        }


def _queue_wait_control(rid, seconds=600):
    for _ in range(seconds):
        found = next((r for r in control_results(30) if r.get("id") == rid), None)
        if found:
            return found
        time.sleep(1)
    return {"ok": False, "message": "The root helper did not answer."}


def _queue_run(run):
    global _queue_job
    results = []
    for item in run:
        with _queue_lock:
            _queue_job["current"] = item
        try:
            if item["kind"] in ("app", "book"):
                name = item["id"] if item["kind"] == "app" else item["book"]
                kind = "apps" if item["kind"] == "app" else "books"

                def work(name=name, item=item):
                    have = {src["name"] for src in librarian.load_config()["sources"]}
                    if name not in have:
                        source = (
                            librarian.default_app_source(name)
                            if item["kind"] == "app"
                            else {"name": name, **item["source"]}
                        )
                        librarian.add_source(source)
                    return librarian.update([name], mode="update", log=lambda *_: None)

                while not library_start("update", work, kind=kind):
                    with _queue_lock:
                        _queue_job["waiting"] = True
                    time.sleep(2)
                # The librarian's job, not this queue's own thread: waiting on that one would wait on itself.
                with _library_lock:
                    job_thread = _library_job["thread"]
                with _queue_lock:
                    _queue_job["waiting"] = False
                while job_thread and job_thread.is_alive():
                    time.sleep(1)
                with _library_lock:
                    job_result = _library_job.get("result") or {}
                outcome = job_result.get(name, "") if isinstance(job_result, dict) else ""
                state = librarian.load_status().get(name) or {}
                failed = state.get("error") or (job_result.get("error") if isinstance(job_result, dict) else None)
                results.append(
                    {
                        "item": item,
                        "ok": not failed,
                        "message": str(failed or outcome)[:300],
                    }
                )
            elif item["kind"] == "addon":
                rid = control_request({"action": "addon", "addon": item["id"], "on": True})
                answer = _queue_wait_control(rid)
                results.append(
                    {"item": item, "ok": bool(answer.get("ok")), "message": str(answer.get("message") or "")}
                )
            elif item["kind"] == "local":
                code, body = local_addons_action({"action": "add", "id": item["id"], "agree": True})
                results.append({"item": item, "ok": code in (200, 202), "message": str(body.get("message") or "")})
        except Exception as exc:  # noqa: BLE001 - one item failing leaves the rest going
            results.append({"item": item, "ok": False, "message": str(exc)[:300]})
        with _queue_lock:
            _queue_job["results"] = list(results)
            _queue_job["current"] = None
            held = list(_queue_job.get("held") or [])
        _queue_write(
            {
                "items": queue_order(
                    [it for it in run if it not in [r["item"] for r in results if r.get("ok")]] + held
                ),
                "settings": _queue_read()["settings"],
            }
        )
    with _queue_lock:
        _queue_job["current"] = None
        _queue_job["waiting"] = False
        _queue_job["held"] = []


def queue_action(payload):
    """(status, body) for POST /admin/queue: save the list, settings, clear it, or run it."""
    action = payload.get("action")
    data = _queue_read()
    if action == "save":
        items = []
        seen = set()
        for raw in payload.get("items") or []:
            item = _queue_item(raw)
            if item and (item["kind"], item["id"]) not in seen:
                seen.add((item["kind"], item["id"]))
                items.append(item)
        _queue_write({"items": queue_order(items), "settings": data["settings"]})
        return 200, queue_snapshot()
    if action == "settings":
        settings = {
            "docs_with_app": bool(payload.get("docs_with_app")),
            "metered": bool(payload.get("metered")),
        }
        _queue_write({"items": data["items"], "settings": settings})
        return 200, queue_snapshot()
    if action == "clear":
        _queue_write({"items": [], "settings": data["settings"]})
        return 200, queue_snapshot()
    if action == "install":
        ticks = payload.get("ticks") if isinstance(payload.get("ticks"), dict) else {}
        with _queue_lock:
            thread = _queue_job["thread"]
            if thread and thread.is_alive():
                return 409, refused.say(librarian.BUSY)
            items = queue_order([i for i in (_queue_item(x) for x in data["items"]) if i])
            if not items:
                return 400, refused.say(M("install-queue.empty", "Select something to install first."))
            # An item holds only itself: one whose consent is not ticked stays in the queue and says so,
            # while the rest install. Before, it stopped the whole queue without saying why.
            run = [
                item for item in items if not item.get("consent") or ticks.get(f"{item['kind']}:{item['id']}") is True
            ]
            held = [item for item in items if item not in run]
            if not run:
                return 400, refused.say(
                    M(
                        "install-queue.consent",
                        "Tick the consent for {title} before installing it.",
                        title=held[0]["title"],
                    )
                )
            _queue_job.update(items=run, held=held, current=None, results=[], thread=None)
            thread = threading.Thread(target=_queue_run, args=(run,), daemon=True)
            _queue_job["thread"] = thread
            thread.start()
        return 200, queue_snapshot()
    return 400, refused.say(UNKNOWN_ACTION)


def library_snapshot():
    # An app the librarian handed to the root helper: what became of it. A pending id is looked
    # up by its own file too, not only among the newest results, so an answer older than that
    # window is still folded in (settle_pending) rather than leaving the entry waiting for ever.
    results = {r.get("id"): r for r in control_results(30)}
    for entry in librarian.load_status().values():
        if not isinstance(entry, dict):
            continue
        rid = entry.get("pending")
        if rid and rid not in results:
            found = control_result(rid)
            if found:
                results[rid] = found
    snap = librarian.snapshot(results)
    for entry in snap["status"].values():
        if entry.get("pending"):
            entry["install_result"] = results.get(entry["pending"])
    with _library_lock:
        thread = _library_job["thread"]
        snap["job"] = {
            "action": _library_job["action"],
            "kind": _library_job.get("kind", "all"),
            "result": _library_job["result"],
            "busy": bool(thread and thread.is_alive()),
        }
    snap["running"] = snap["running"] or snap["job"]["busy"]
    return snap


def library_start(action, fn, kind="all"):
    """Run fn() in the background unless something is already running; False if busy. kind is
    what it works on (books, apps, holders, firmware, mirrors, rk-images, podcasts), for the page
    that shows its progress."""

    def work():
        try:
            result = fn()
        except librarian.LibrarianError as exc:
            result = refused.answer(exc)
        with _library_lock:
            _library_job["result"] = result

    with _library_lock:
        thread = _library_job["thread"]
        if (thread and thread.is_alive()) or librarian.is_running():
            return False
        _library_job.update(
            action=action,
            kind=kind,
            result=None,
            thread=threading.Thread(target=work, daemon=True),
        )
        _library_job["thread"].start()
    return True


def library_action(payload):
    """(status code, body) for one POST /admin/library."""
    action = payload.get("action")
    names = [n for n in payload.get("names") or [] if isinstance(n, str)]
    quiet = {"log": lambda *_: None}
    try:
        if action == "add":
            librarian.add_source(payload.get("source") or {})
        elif action == "remove":
            librarian.remove_source(str(payload.get("name", "")), bool(payload.get("delete_book")))
        elif action == "policy":
            librarian.set_policy(**{k: payload[k] for k in librarian.DEFAULT_POLICY if type(payload.get(k)) is int})
        elif action == "token":
            librarian.set_token(str(payload.get("value") or ""))
        elif action == "adapt-rate":
            librarian.adapt_rate()
        elif action == "adapt-rate-off":
            librarian.clear_pace()
        elif action == "add-apps":
            # The named apps (an app row's "Keep current"), or every default one.
            have = {s["name"] for s in librarian.load_config()["sources"]}
            for app in names or librarian.default_apps():
                if not librarian.APPS.get(app, {}).get("source"):
                    raise librarian.LibrarianError(
                        M(
                            "library.app.not-kept",
                            "The hub does not keep {app} current.",
                            app=app,
                        )
                    )
                if app not in have:
                    librarian.add_source(librarian.default_app_source(app))
        elif action in ("check", "fetch", "update"):
            if names:
                app_names = {n for n in names if n in librarian.APPS}
                kind = "apps" if len(app_names) == len(names) else "books"
            else:
                kind = "all"
            if not library_start(action, lambda: librarian.update(names or None, mode=action, **quiet), kind=kind):
                return 409, refused.say(librarian.BUSY)
        elif action == "rollback":
            name, version = str(payload.get("name", "")), payload.get("version") or None
            if not library_start(action, lambda: {name: librarian.rollback(name, version)}, kind="books"):
                return 409, refused.say(librarian.BUSY)
        else:
            return 400, refused.say(UNKNOWN_ACTION)
    except librarian.LibrarianError as exc:
        return _busy_or(400, exc)
    return 200, library_snapshot()


def git_snapshot():
    """The Git page: the repositories, and the mirrors with what each keeps (mirrors.py)."""
    from irate_box.library import mirrors

    snap = gitrepos.snapshot()
    mirror_list = mirrors.snapshot()
    # Each repository's newest build, and which mirror a submodule mirror belongs to (the Git
    # page leaves those out of its grid; Library → Mirrors lists them under their parent).
    last = {}
    for r in ci.snapshot(limit=500)["runs"]:
        last.setdefault(
            r["run"].split("/")[0],
            {k: r.get(k) for k in ("run", "state", "started", "duration", "branch", "commit")},
        )
    parent = {}
    for m in mirror_list:
        for sub in (m.get("status") or {}).get("submodules", {}).values():
            parent[(m["area"], sub["repo"])] = m["name"]
    for r in snap["repos"]:
        r["last_build"] = last.get(r["name"]) if r["area"] == "private" else None
        r["submodule_of"] = parent.get((r["area"], r["name"]))
    snap.update(
        mirrors=mirror_list,
        running=librarian.is_running(),
        progress=librarian.progress(),
    )
    return snap


def git_action(payload):
    """(status, body) for POST /admin/git: a repository change (gitrepos.py), or a mirror's."""
    from irate_box.library import mirrors

    action = payload.get("action")
    if not str(action).startswith("mirror-"):
        code, body = gitrepos.action(payload)
        return (code, git_snapshot()) if code == 200 else (code, body)
    try:
        if action == "mirror-add":
            mirrors.add(payload.get("mirror") or {})
        elif action == "mirror-change":
            mirrors.change(payload.get("mirror") or {})
        elif action == "mirror-remove":
            mirrors.remove(str(payload.get("name", "")))
        elif action in ("mirror-check", "mirror-update"):
            names = [str(payload["name"])] if payload.get("name") else None

            def run():
                with librarian.Lock():
                    return {
                        "mirrors": mirrors.sync_all(
                            names,
                            check_only=(action == "mirror-check"),
                            log=lambda *_: None,
                        )
                    }

            if not library_start(action, run, kind="mirrors"):
                return 409, refused.say(librarian.BUSY)
        else:
            return 400, refused.say(UNKNOWN_ACTION)
    except librarian.LibrarianError as exc:
        return _busy_or(400, exc)
    return 200, git_snapshot()


def firmware_action(payload):
    """(status, body) for POST /admin/firmware: the settings, or a run (firmware.py)."""
    action = payload.get("action")
    try:
        if action == "settings":
            firmware.set_settings(
                **{
                    k: payload[k]
                    for k in (
                        "enabled",
                        "configs",
                        "boards",
                        "keep_alpha",
                        "keep_beta",
                        "cache",
                        "proving",
                        "proving_releases",
                        "proving_families",
                        "proving_when",
                        "proving_tooling",
                        "proving_keep",
                        "proving_window_start",
                        "proving_window_end",
                    )
                    if k in payload
                }
            )
        elif action in ("check", "update"):

            def run():
                with librarian.Lock():
                    return {"firmware": firmware.sync(check_only=(action == "check"), log=lambda *_: None)}

            if not library_start(f"firmware-{action}", run, kind="firmware"):
                return 409, refused.say(librarian.BUSY)
        elif action == "flush-cache":
            firmware.flush_cache(log=lambda *_: None)
        else:
            return 400, refused.say(UNKNOWN_ACTION)
    except librarian.LibrarianError as exc:
        return _busy_or(400, exc)
    snap = firmware.snapshot()
    snap.update(running=librarian.is_running(), progress=librarian.progress())
    return 200, snap


def podcast_action(payload):
    """(status, body) for POST /admin/podcasts: its settings and feeds, an OPML in or out, or a run under the
    librarian's lock. A run is answered with the snapshot, which the page polls (running, progress)."""
    action = payload.get("action")
    try:
        if action == "settings":
            podcast.set_settings(**{k: payload[k] for k in podcast.DEFAULTS if k != "feeds" and k in payload})
        elif action == "add":
            podcast.add_feed(str(payload.get("url") or ""), str(payload.get("title") or ""))
        elif action == "remove":
            podcast.remove_feed(str(payload.get("id") or ""), bool(payload.get("delete_files")))
        elif action == "import":
            podcast.import_opml(str(payload.get("opml") or ""))
        elif action == "export":
            return 200, {"opml": podcast.export_opml()}
        elif action in ("check", "update"):
            if not library_start(
                f"podcasts-{action}",
                lambda: {"podcasts": podcast.sync(check_only=(action == "check"), log=lambda *_: None)},
                kind="podcasts",
            ):
                return 409, refused.say(librarian.BUSY)
        else:
            return 400, refused.say(UNKNOWN_ACTION)
    except librarian.LibrarianError as exc:
        return _busy_or(400, exc)
    except OSError as exc:
        return 400, refused.say(
            M("podcast.change.failed", "The change could not be saved: {error}.", error=str(exc)[:120])
        )
    snap = podcast.snapshot()
    snap.update(running=librarian.is_running() or action in ("check", "update"), progress=librarian.progress())
    return 200, snap


def appstore_action(payload):
    """(status, body) for POST /admin/appstore: the settings (appstore_admin.action), or a run: one holder's
    Read the releases again, or every holder's check or update, each under the librarian's lock, as the firmware's page
    starts its own. An answer of a run is read when the page asks again (running, progress)."""
    action = payload.get("action")
    if action in ("survey", "holder-check", "holder-update"):
        holder_id = str(payload.get("id") or "")
        if action == "survey" and not holder_id:
            return 400, refused.say(M("appstore.survey-no-holder", "Select one to look at."))

        def run():
            with librarian.Lock():
                if action == "survey":
                    return {"survey": appstore_admin.survey_job(holder_id)}
                only = {holder_id} if holder_id else None
                return {"holders": holder.sync(check_only=(action == "holder-check"), only=only, log=lambda *_: None)}

        if not library_start(f"appstore-{action}", run, kind="holders"):
            return 409, refused.say(librarian.BUSY)
        snap = appstore_admin.snapshot()
        snap.update(running=True, progress=librarian.progress())
        return 200, snap
    try:
        return appstore_admin.action(payload)
    except (librarian.LibrarianError, OSError, ValueError) as exc:
        return _busy_or(400, exc)


# --- admin: box and services, moderation, saved work, password, backup -----------
# Starting and stopping services and changing the admin password need root. The hub asks:
# it drops a request in control/requests/, irate-box-control.path runs hub_control.py as
# root, which acts only on its own allow-list and answers in control/results/. CONTROL_OPS
# mirrors that allow-list so the page offers only what will be accepted.
CONTROL_DIR = STATE_DIR / "control"
CONTROL_REQUESTS = CONTROL_DIR / "requests"
CONTROL_RESULTS = CONTROL_DIR / "results"
ACCESS_STATE = CONTROL_DIR / "access.json"
KITS_DIR = STATE_DIR / "kits"  # the offline kit the root helper made (/admin, Backup)
USB_STICK = Path(os.environ.get("HUB_RESCUE_USB", "/media/usb"))
NAND_STATE = Path(os.environ.get("HUB_NAND_STATE", "/run/irate-box-nand-state"))
KIT_PROGRESS = CONTROL_DIR / "kit-progress.json"  # the root helper's copy of who may open each app
VERSION_FILE = CHECKOUT / "VERSION"
_ALL_OPS = ["start", "stop", "restart", "enable", "disable"]
CONTROL_OPS = {unit: _ALL_OPS for unit in manifests.controllable_units(MANIFESTS)}
CONTROL_OPS.update({f"{WEB_SERVER}.service": ["restart"], "irate-box.service": ["restart"]})
MIN_PASSWORD = 8
# First use (hub_control.py, the web server's config): while this root-owned file exists no
# admin password has been chosen, the web server lets /admin through with no login, and the
# hub serves only the set-the-password page there. It sits beside that server's config.
UNCLAIMED_FILE = Path(os.environ.get("HUB_UNCLAIMED_FILE", f"/etc/{WEB_SERVER}/irate-box-unclaimed"))


# The front's word that a request came through its /admin route, where it asked for the
# login: a secret it adds there and nowhere else (install.sh makes it, root-only, and hands it
# to the web server and to this unit). Without it, anything that can send a request to the
# hub's loopback port is the admin: a build, a proxy like SilverBullet's, a path
# the front did not normalise. Unset, as when the hub runs bare in development, /admin
# is as open as it always was.
FRONT_SECRET = os.environ.get("HUB_FRONT_SECRET", "")
FRONT_HEADER = "X-Irate-Front"
# The front's word that a request came through it at all: a second secret it adds to every request it
# passes to the hub, and to no other upstream (an app or an add-on must not learn it). The headers the
# front sets (who the guest is, whether over HTTPS, which page a check is for) are believed only
# beside it; without it they are dropped, and the request is what it is, a local process on loopback.
# Else anything on the box could claim another guest's address or HTTPS. Unset (the hub run bare),
# they are believed as they always were.
VIA_SECRET = os.environ.get("HUB_VIA_SECRET", "")
VIA_HEADER = "X-Irate-Via"
# The apps' own origins (ports). A different port is a different origin but the same site: the
# hub's SameSite=Strict cookies still go from these to the hub's port, so a script that ever ran
# there could make a change with an owner's session. Changes are refused from them; the app's own
# store paths are the exception, since that is what the origin is there for.
APP_ORIGIN_PORTS = tuple(
    int(os.environ.get(name, str(default)))
    for name, default in (("HUB_DRAW_PORT", 8096), ("HUB_MERMAID_PORT", 8097), ("HUB_SVG_PORT", 8099))
)
STORE_PATHS = ("/api/saves", "/api/v2")


def _store_path(path):
    return any(path == base or path.startswith(base + "/") for base in STORE_PATHS)


FORWARDED_HEADERS = (
    "X-Forwarded-For",
    "X-Forwarded-Proto",
    "X-Forwarded-Host",
    "X-Forwarded-Uri",
    "X-Forwarded-Method",
    "X-Original-URI",
    "X-Original-Method",
    "X-Real-IP",
    # The app origin's gallery scope: the web server sets it, so it is the front's word too.
    "X-Irate-App",
)


def drop_unvouched(headers):
    """Remove the front's headers from a request that doesn't carry the front's VIA_SECRET; remove
    the secret itself either way, so nothing later reads or repeats it."""
    vouched = not VIA_SECRET or hmac.compare_digest(headers.get(VIA_HEADER, "").encode(), VIA_SECRET.encode())
    del headers[VIA_HEADER]
    if not vouched:
        for name in FORWARDED_HEADERS:
            if name in headers:
                del headers[name]
    return vouched


SESSION_COOKIE = "irate_session"
# A browser that has signed in to an account before (accounts.device_mark): OWASP's device cookie.
DEVICE_COOKIE = "irate_device"


def unclaimed():
    return UNCLAIMED_FILE.exists()


def admin_login_on():
    """Whether the box's own admin login (basic auth) is on: the root helper's record (on unless
    it says off)."""
    try:
        return json.loads((CONTROL_DIR / "admin-login.json").read_text()).get("on") is not False
    except (OSError, ValueError, AttributeError):
        return True


def admin_login_state():
    """The box's own login as the root helper last wrote it: {on, reach (off | local | network), password_set}."""
    try:
        d = json.loads((CONTROL_DIR / "admin-login.json").read_text())
    except (OSError, ValueError):
        d = {}
    on = d.get("on") is not False
    return {
        "on": on,
        "reach": d.get("reach") or ("network" if on else "off"),
        "password_set": d.get("password_set", on),
    }


def accounts_view():
    listing = accounts.listing()
    return {
        "settings": accounts.settings(),
        "accounts": listing,
        "counts": accounts.counts(),
        "admin_login": {
            **admin_login_state(),
            "results": control_results(10),
            "https_admins": [
                a["name"]
                for a in listing
                if a["role"] == "admin" and a["state"] == "user" and a["password_set"] and a.get("https_login")
            ],
        },
    }


def setup_status(rid):
    out = {"unclaimed": unclaimed()}
    if rid:
        out["result"] = next((r for r in control_results(20) if r.get("id") == rid), None)
    return out


# What a backup holds is hub/backup.py's: settings only, or settings and data; never what is
# fetched again (books, mirrors, builds, caches), nor the GitHub token. Syncthing's identity (its private
# keys and config.xml: restored, the box keeps its device ID, but whoever holds the file can pose as the box
# to its peers) only when asked for with ?syncthing=1, which the page labels as such.


def _str_list(v, limit=500):
    return isinstance(v, list) and len(v) <= limit and all(isinstance(x, str) and 0 < len(x) <= 80 for x in v)


def backup_plan():
    """Everything the Backup page offers, with its size (hub/backup.py plan)."""
    from irate_box.hub import kitdefs

    try:
        kits_status = json.loads((CONTROL_DIR / "kits.json").read_text())
    except (OSError, ValueError):
        kits_status = {}
    try:
        titles = {k: d.get("title", k) for k, d in kitdefs.definitions().items()}
    except (OSError, ValueError, AttributeError):
        titles = {}
    out = backup.plan(
        STATE_DIR,
        STATE_DIR / "zim",
        kits_status,
        apps_dir=Path("/usr/share/hub/apps"),
        kit_titles=titles,
    )
    out["image_pending"] = _pending_actions("backup-image")
    return out


# This box's own source, as installed (install.sh writes it; the AGPL's offer to everyone who
# uses the hub over the network, which on an offline box has to come from the box itself).
SOURCE_TARBALL = STATE_DIR / "source" / "irate-box-source.tar.gz"


def hub_version():
    try:
        return VERSION_FILE.read_text().strip()
    except OSError:
        return "a development checkout"


# The request this thread is answering (Handler.do_POST, do_GET), so control_request can say how it came.
_REQUEST = threading.local()
HTTPS_ONLY_SAID = M(
    "hub.https-only",
    "Over plain HTTP, others on the network could copy your session. Open the administration pages over HTTPS "
    "to do this.",
)


class NeedsHTTPS(Exception):
    """A request for root that an administrator may make only over HTTPS (transport.HTTPS_ONLY), asked over plain
    HTTP: do_POST answers it with HTTPS_ONLY_SAID."""


def request_over():
    """How the request this thread answers came (transport.py): "hub" when it answers none."""
    handler = getattr(_REQUEST, "handler", None)
    if handler is None:
        return "hub"
    forwarded = (
        handler._forwarded("X-Forwarded-For")
        if hasattr(handler, "_forwarded")
        else handler.headers.get("X-Forwarded-For", "")
    )
    if not FRONT_SECRET and not forwarded:
        return "loopback"  # the hub run bare: no web server in front, nothing on the network to copy a session
    return "https" if handler._https() else "http"


def control_request(req):
    """Queue a request for hub_control.py; returns its id, which its answer will carry. Raises NeedsHTTPS for an
    HTTPS-only action asked over plain HTTP, before anything is queued."""
    over = request_over()
    if not transport.allowed_choice(req.get("action"), req.get("choice"), over):
        raise NeedsHTTPS(req.get("action"))
    CONTROL_REQUESTS.mkdir(parents=True, exist_ok=True)
    rid = secrets.token_hex(8)
    # Written in the hub's own folder, renamed in: never read half-written. Not in control/,
    # which is root's, nor in requests/, whose path unit would start the helper for it.
    tmp = STATE_DIR / f".request-{rid}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(dict(req, id=rid, over=over), fh)
    os.replace(tmp, CONTROL_REQUESTS / f"{rid}.json")
    return rid


def control_results(limit=10):
    out = []
    for path in sorted(CONTROL_RESULTS.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        try:
            out.append(json.loads(path.read_text()))
        except (OSError, ValueError):
            pass
    return out


def control_result(rid):
    """One root helper result by id, whether or not it is among the newest control_results;
    None for an id that is not a result's name or a file that has gone."""
    rid = str(rid or "")
    if not rid.isalnum():
        return None
    try:
        return json.loads((CONTROL_RESULTS / f"{rid}.json").read_text())
    except (OSError, ValueError):
        return None


MESHTASTICD = "meshtasticd.service"  # sampled for its trends where installed; not one of the hub's services


def meshtasticd_state():
    """meshtasticd on Overview, or None where it is not installed: running or not, how it last
    ended, its restarts since the box started, and systemd's start limit, which ends a crash loop
    (the unit restarts it always, up to the limit, then leaves it failed until it is started again).
    """
    try:
        out = subprocess.run(  # noqa: TID251
            [
                "systemctl",
                "show",
                "--property=LoadState,ActiveState,SubState,Result,NRestarts,StartLimitBurst,StartLimitIntervalUSec",
                MESHTASTICD,
            ],
            capture_output=True,
            text=True,
            timeout=2,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    f = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    if f.get("LoadState") in (None, "", "not-found"):
        return None
    num = lambda k: int(f[k]) if f.get(k, "").isdigit() else None  # noqa: E731
    return {
        "active": f.get("ActiveState"),
        "sub": f.get("SubState"),
        "result": f.get("Result"),
        "restarts": num("NRestarts"),
        "burst": num("StartLimitBurst"),
        "interval": f.get("StartLimitIntervalUSec"),
    }


def net_uptime_72h():
    """The Overview's network heatmap: each link recorded in the last 72 hours, by hour (the Network
    page's own summary, without the days), the box's link to the network first; a link never up in that
    time (a port with no cable) left off."""
    try:
        hist = json.loads(uplink.HISTORY.read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    for iface, u in sorted(
        linkhistory.summarize(hist).items(),
        key=lambda kv: (kv[1]["kind"] != "uplink", kv[0]),
    ):
        # A link never up in the 72 hours (a port with no cable) is left off: drawn, it would be red throughout.
        if u["summary"]["hours_seen"] and (u["kind"] == "uplink" or u["summary"]["up"]):
            out[iface] = {k: u[k] for k in ("kind", "hours", "hour_cols", "hour_full", "summary")}
    return out


def admin_box(proxied):
    units = [s["unit"] for s in SERVICES if "unit" in s]
    states = unit_states(units)
    by_name = {s["name"]: s for s in SERVICES}
    services = []
    for entry in service_status(proxied):
        unit = by_name.get(entry["name"], {}).get("unit")
        _, active, enabled = states.get(unit, (True, False, False))
        services.append(
            dict(
                entry,
                unit=unit,
                active=active,
                enabled=enabled,
                ops=CONTROL_OPS.get(unit, []),
            )
        )
    now = CLOCK.ticks()
    return {
        "system": system_status(admin=True),
        "identity": network_identity(),
        "uptime": now,
        "online": online_count(now),
        "memory_history": memhistory.snapshot(),
        "joined": joined_count(),
        "services": services,
        "version": hub_version(),
        "service_uptime": svchistory.summarize(svchistory.load()),
        "page_use": pagehistory.summarize(pagehistory.load()),
        "net_uptime": net_uptime_72h(),
        "meshtasticd": meshtasticd_state(),
        "first_use": unclaimed(),
        # The hub's own origin, which the administration pages (on a port of their own) name in addresses to copy.
        "hub_port": int(os.environ.get("HUB_PUBLIC_PORT", "80")),
        "hub_tls_port": int(os.environ.get("HUB_PUBLIC_TLS_PORT", "443")),
        "results": control_results(),
        "pending": (len(list(CONTROL_REQUESTS.glob("*.json"))) if CONTROL_REQUESTS.exists() else 0),
        "helper": helper_signal(),
    }


# A refusal, as the pages read it (refused.py): error, its English, as every page expects; message, the message
# itself (its ID and arguments), for a page that says it in the reader's language.
refusal = refused.answer

# Refusals said in more than one place. A request no page of this version makes (an unknown action, a malformed
# body) is still refused in a sentence: an older page open in a tab can make one.
UNKNOWN_ACTION = M("hub.action.unknown", "Unknown action. Reload the page and try again.")
ACCEPTED = M("hub.accept.done", "Accepted. The finding is no longer in the review list.")
REOPENED = M("hub.accept.reopened", "Reopened. The finding is in the review list again.")
BAD_REQUEST = M("hub.request.invalid", "Invalid request. Reload the page and try again.")
NOT_SHOWN = M("hub.not-shown", "Not found. The administrator does not show this page.")
NO_THREAD = M("board.thread.not-found", "Thread not found. It was deleted, or you cannot see it.")
CONSENT_FIRST = M("addons.consent.first", "Read the consent text of the add-on and agree to it first.")
CROSS_SITE = M("hub.cross-site", "Refused. A change must come from a page of this box.")
APP_ORIGIN_CHANGE = M(
    "hub.app-origin.change",
    "Refused. An app on its own address cannot change the hub's pages.",
)
SETUP_FIRST = M(
    "setup.first",
    "The box is in its first use. Select Set up this box and make the first administrator account.",
)


def password_length():
    return M(
        "hub.password.length",
        "The password must be {min} to {max} characters, on one line.",
        min=MIN_PASSWORD,
        max=128,
    )


def _already_added(addon):
    return M("addons.added", "The add-on {addon} is already added.", addon=addon)


def _busy_or(code, exc):
    """A librarian's failure: 409 when the librarian is already running (or the add-on is already added), else code."""
    m = getattr(exc, "message", None)
    return (
        409 if isinstance(m, dict) and m.get("id") in (librarian.BUSY["id"], "addons.added") else code
    ), refused.answer(exc)


UPDATE_STATE = CONTROL_DIR / "update.json"
UPDATE_LOG = CONTROL_DIR / "update.log"
UPDATE_PROGRESS = CONTROL_DIR / "update-progress.json"
DOCTOR_STATE = CONTROL_DIR / "doctor.json"
BRANCHES_STATE = CONTROL_DIR / "update-branches.json"  # root's: what the repository said of its branches
SIGNING_STATE = CONTROL_DIR / "update-signing.json"  # root's: the level, and the keys' names
SECURITY_CHANGES_STATE = CONTROL_DIR / "security-changes.json"  # root's: the levels and the console switch
# Guests' onward internet (root/share.py): the level root keeps, and the devices this hub has asked
# root to let out (for the captive API's answer; root's table holds the real list, each for 12 h).
SHARE_STATE = CONTROL_DIR / "share.json"
SHARE_LEVELS = ("off", "users-web", "sheet-web", "sheet-all", "open")
SHARE_LET_OUT = ("users-web", "sheet-web", "sheet-all")
SHARE_HOURS = 12
_let_out = {}  # address -> until (time.time())
_let_out_lock = threading.Lock()


def share_level():
    try:
        level = json.loads(SHARE_STATE.read_text()).get("level")
    except (OSError, ValueError, AttributeError):
        return "off"
    return level if level in SHARE_LEVELS else "off"


def on_hotspot(addr):
    try:
        return ipaddress.ip_address(addr) in ipaddress.ip_network("192.168.4.0/24") and addr != "192.168.4.1"
    except ValueError:
        return False


def let_out(addr):
    with _let_out_lock:
        return _let_out.get(addr, 0) > time.time()


UPDATE_ACTIONS = {
    "check": "update-check",
    "reach": "update-reach",
    "fetch": "update-fetch",
    "install": "update-install",
    "force-install": "update-force-install",
    "doctor": "update-doctor",
    "clear-cache": "update-clear-cache",
    "poll-target": "update-poll-target",
    "poll-source": "update-poll-target",
    "set-source": "update-set-source",
    "approve-security": "update-approve-security",
    "approve-install": "update-approve-security",
    "state-sync": "update-state-sync",
    "security-record-read": "security-record-read",
    # The OS's other updates and the board's own packages: the helper's security-fix choices, so a doctor button
    # and the Updates cards reach the same code.
    "os-updates": "security-fix",
    "os-fetch": "security-fix",
    "board-updates": "security-fix",
    "board-fetch": "security-fix",
    "board-hold": "security-fix",
    "headers-repair": "security-fix",
}
# Terminal colour codes, in logs written before install.sh stopped sending them to files.
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def update_progress():
    """The root helper's step and download in flight, or None: nothing running, or a file
    left behind by a helper that died."""
    try:
        data = json.loads(UPDATE_PROGRESS.read_text())
        pid = int(data["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    try:
        os.kill(pid, 0)
    except PermissionError:
        pass  # alive, and root's
    except OSError:
        return None
    return data


def hardware_snapshot():
    """/admin/hardware: the hardware status the root helper published (root/hardware.py); the pages read it
    without asking the Box doctor for a scan."""
    try:
        data = json.loads((CONTROL_DIR / "hardware.json").read_text())
    except (OSError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def mui_snapshot():
    """/admin/pins: the modular MUI status and pin picker (root/mui.py's control/mui*.json)."""
    out = {}
    for key, name in (("status", "mui.json"), ("options", "mui-options.json")):
        try:
            data = json.loads((CONTROL_DIR / name).read_text())
        except (OSError, ValueError):
            data = None
        out[key] = data if isinstance(data, dict) else None
    return out


def pins_snapshot():
    """/admin/pins: the last pin map read (root/pinmap.py's control/pins.json), or none yet; the SPI1 LCD and touch
    overlay's state (root/lcdtouch.py's control/lcdtouch.json) too."""
    try:
        data = json.loads((CONTROL_DIR / "pins.json").read_text())
    except (OSError, ValueError):
        data = None
    try:
        overlay = json.loads((CONTROL_DIR / "lcdtouch.json").read_text())
    except (OSError, ValueError):
        overlay = None
    return {
        "pins": data,
        "overlay": overlay,
        "mui": mui_snapshot(),
        "pending": _pending_actions("pins"),
        "results": control_results(10),
    }


def rescue_env_snapshot():
    """/admin/rkboard's env: the last rk-env-show reading, or that it has not been made."""
    data = _read_json(CONTROL_DIR / "rescue.json", {}) or {}
    return data.get("env", {"available": False})


def rescue_confirm_snapshot():
    """/admin/rkboard's boot_confirm: the last confirmation, or why it did not happen."""
    data = _read_json(CONTROL_DIR / "rescue-confirm.json", {}) or {}
    env = rescue_env_snapshot()
    return {
        "available": bool(env.get("available")),
        "bootcount": env.get("bootcount"),
        "bootlimit": env.get("bootlimit"),
        "card_confirms": env.get("card_confirms"),
        "last_confirm": data.get("at"),
        "last_confirm_over": data.get("over"),
        "confirmed": data.get("confirmed", False),
        "reason": data.get("reason", ""),
    }


def rescue_control_snapshot():
    """/admin/rkboard's rescue: whether This box's rescue is ready, and why not."""
    data = _read_json(CONTROL_DIR / "rescue.json", {}) or {}
    return data.get("rescue", {"ready": False, "reasons": ["The boot environment has not been read yet."]})


def rkboard_snapshot():
    """/admin/rkboard: the Rockchip boards on the box's USB as sysfs shows them now (the hub reads it itself), the
    tools the Rockchip boards toolkit brings, the loaders, the root helper's work on them (waiting, and done), and the
    boards to set up (rksetup.py: a setup hotspot in range, and the box's values the page offers)."""
    from irate_box.hub import rksetup, rkusb  # not irate_box.root: that folder is root's alone, unreadable to the hub
    from irate_box.library import rkimages

    return {
        "boards": rkusb.boards(),
        "tools": rkusb.tools(),
        "loaders": [{"id": x["id"], "chip": x["chip"], "boards": x.get("boards", [])} for x in rkusb.loaders()],
        "bootloaders": rkusb.bootloaders(),
        "pending": _pending_actions("rk-"),
        "results": control_results(5),
        "images": rkusb.images(),
        "rescues": rkusb.rescues(),
        "cards": rkusb.cards(),
        "setup": rksetup.snapshot(),
        "install_log": _install_log(),
        "rk_images": {"settings": rkimages.settings(), "status": rkimages.status()},
        "env": rescue_env_snapshot(),
        "rescue": rescue_control_snapshot(),
        "boot_confirm": rescue_confirm_snapshot(),
    }


def rescue_will_snapshot():
    """/admin/rescue-will: the living will as root published it, its defaults, and what a restore can use."""
    from irate_box.hub import rkusb

    view = _read_json(CONTROL_DIR / "living-will.json", {}) or {}
    salvage = []
    for target, folder in (("usb", USB_STICK), ("nand", NAND_STATE)):
        base = folder / "irate-salvage"
        if base.is_dir():
            for path in sorted(base.iterdir()):
                if path.is_dir():
                    salvage.append({"id": f"{target}:{path.name}", "label": f"{path.name} ({target})"})
    return {
        "will": view,
        "defaults": view.get("defaults", {}),
        "restore_candidates": {"images": rkusb.images(), "salvage": salvage},
    }


def _install_log(limit=4000):
    """The new board's install output, as much as the page shows: written by root/rkfinish.py."""
    try:
        return (CONTROL_DIR / "board-install.log").read_text()[-limit:]
    except OSError:
        return ""


def _pending_actions(prefix):
    n = 0
    for path in CONTROL_REQUESTS.glob("*.json") if CONTROL_REQUESTS.exists() else ():
        try:
            n += str(json.loads(path.read_text()).get("action", "")).startswith(prefix)
        except (OSError, ValueError, AttributeError):
            pass
    return n


def _metered_view():
    """For the page: whether the box is on a metered network now, and since when scheduled downloads wait."""
    from irate_box.hub import netpolicy

    try:
        now = netpolicy.metered_now()
    except (OSError, ValueError):
        now = None
    return {"now": now, "waiting": netpolicy.waiting()}


def update_snapshot():
    """What /admin's update buttons show: the last check or fetch (from the root helper),
    the tail of the last install's output, whether a request is still being worked on, and
    the step it is on."""
    try:
        state = json.loads(UPDATE_STATE.read_text())
    except (OSError, ValueError):
        state = None
    try:
        log = [ANSI_RE.sub("", line) for line in UPDATE_LOG.read_text(errors="replace").splitlines()[-40:]]
    except OSError:
        log = []
    try:
        doctor = finding.current(json.loads(DOCTOR_STATE.read_text()))
    except (OSError, ValueError):
        doctor = None
    # The doctor's report is stale once a check, a download or a new source came after it.
    stale = False
    try:
        ran = json.loads(DOCTOR_STATE.read_text()).get("at") or 0
        since = max((p.stat().st_mtime for p in (UPDATE_STATE, INSTALL_OPTIONS) if p.exists()), default=0)
        stale = bool(ran) and since > ran + 1
    except (OSError, ValueError, AttributeError):
        pass
    # Where updates come from now (install.sh's world-readable copy), and what the repository said of its branches.
    try:
        opts = INSTALL_OPTIONS.read_text().split()
        source = {k: opts[opts.index(f"--{k}") + 1] for k in ("repo", "branch") if f"--{k}" in opts[:-1]}
        source.setdefault("branch", "main")
    except OSError:
        source = None
    try:
        branches = json.loads(BRANCHES_STATE.read_text())
    except (OSError, ValueError):
        branches = None
    # Only update requests: a queued app install or service change is not the update's.
    pending = _pending_actions("update-")
    # Automatic updates: the librarian's policy for them, and what its last step did.
    policy = librarian.load_config()["policy"]
    auto = {
        k: policy[k]
        for k in (
            "hub_check_every_hours",
            "hub_auto",
            "hub_window_start",
            "hub_window_end",
        )
    }
    auto["state"] = librarian._hub_update_state()
    try:
        sig = json.loads(SIGNING_STATE.read_text())
    except (OSError, ValueError):
        sig = {"level": "off", "keys": []}
    try:
        security = json.loads(SECURITY_CHANGES_STATE.read_text())
    except (OSError, ValueError):
        security = {
            "toggles": dict(security_levels.DEFAULTS),
            "console_only": False,
            "effective": dict(security_levels.DEFAULTS),
        }
    return {
        "version": hub_version(),
        "state": state,
        "log": log,
        "pending": pending,
        "progress": update_progress(),
        "doctor": doctor,
        "doctor_stale": stale,
        "source": source,
        "branches": branches,
        "results": control_results(5),
        "auto": auto,
        "signing": sig,
        "security": security,
        "metered": _metered_view(),
    }


SECURITY_STATE = CONTROL_DIR / "security.json"


def setup_blocked():
    """Why "Finish setup" is refused (a message): the Security page's last scan says a passwordless sudo rule
    names an account sshd lets in by password, the one state an image leaves that makes a guessed
    password root. None when it does not, or no scan has run."""
    try:
        # Any scan, an older version's too: this refusal reads only a finding's id and status.
        scan = json.loads(SECURITY_STATE.read_text())
    except (OSError, ValueError):
        return None
    for f in scan.get("findings", []) if isinstance(scan, dict) else []:
        if isinstance(f, dict) and f.get("id") == "sudo-nopasswd" and f.get("status") == "problem":
            return M(
                "setup.blocked",
                "Not finished yet. {reason} The Security page offers the fixes. Then finish here.",
                reason=f.get("summary") or f.get("detail", ""),
            )
    return None


AUDIT_STATE = CONTROL_DIR / "security-audit.json"
SECURITY_LOG = CONTROL_DIR / "security-updates.log"
IFACE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,15}$")
MAX_QUERY = 2048
MAX_QUERY_FIELDS = 64
SECURITY_CHOICE_RE = re.compile(
    r"^[a-z-]+(:[A-Za-z0-9@_][A-Za-z0-9@._/-]*)?$"
)  # tcp/8123: a port the hotspot firewall opens


SECURITY_ACCEPTED = STATE_DIR / "security-accepted.json"
ACCEPT_KEY_RE = re.compile(r"^(setting|service|finding|compound|kit|package|hub):[A-Za-z0-9:/._@+-]{1,180}$")


def security_accepted():
    """{item key: {at, title}}: what the owner has looked at and accepted as it is.
    The page lists them apart and leaves them out of its counts; Undo takes one back."""
    try:
        data = json.loads(SECURITY_ACCEPTED.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def security_accept(key, title, yes):
    if not isinstance(key, str) or not ACCEPT_KEY_RE.fullmatch(key):
        raise refused.Refused(M("accept.key.invalid", "Invalid item. Reload the page and try again."))
    return _accept(SECURITY_ACCEPTED, security_accepted(), key, title, yes)


def _accept(path, data, key, title, yes):
    """One doctor's accepted list, a key accepted (with when and its title) or taken back; written whole."""
    if yes:
        if len(data) >= 500 and key not in data:
            raise refused.Refused(
                M(
                    "accept.full",
                    "The list already has 500 accepted items. Reopen some items first.",
                )
            )
        data[key] = {"at": time.time(), "title": str(title or "")[:200]}
    else:
        data.pop(key, None)
    tmp = path.parent / (path.name + ".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)
    return data


# The Box doctor's own accepted list: review findings (warn) the owner has looked at and leaves as they are, by the
# finding's id. The page lists them apart and leaves them out of its counts; a finding that becomes a problem shows again.
HEALTH_ACCEPTED = STATE_DIR / "health-accepted.json"
HEALTH_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:/._@+-]{0,180}$")


def health_accepted():
    try:
        data = json.loads(HEALTH_ACCEPTED.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def health_accept(key, title, yes):
    if not isinstance(key, str) or not HEALTH_KEY_RE.fullmatch(key):
        raise refused.Refused(M("accept.key.invalid", "Invalid item. Reload the page and try again."))
    return _accept(HEALTH_ACCEPTED, health_accepted(), key, title, yes)


def security_snapshot():
    """What the Security page shows: the root helper's last scan of the box. What the hub cannot protect
    (the administrator password over plain HTTP, the apps on the address of the administration pages) is the
    Security doctor's to say (step_tls, step_origins)."""
    try:
        scan = finding.current(json.loads(SECURITY_STATE.read_text()))
    except (OSError, ValueError):
        scan = None
    try:
        audit = finding.current(json.loads(AUDIT_STATE.read_text()))
    except (OSError, ValueError):
        audit = None
    try:
        log = [ANSI_RE.sub("", line) for line in SECURITY_LOG.read_text(errors="replace").splitlines()[-40:]]
    except OSError:
        log = []
    deep = {}
    try:
        d = json.loads((CONTROL_DIR / "security-deep.json").read_text())
        deep = {"at": d.get("at"), "took": d.get("took")}
    except (OSError, ValueError):
        pass
    try:
        deep["progress"] = json.loads((CONTROL_DIR / "security-deep-progress.json").read_text())
    except (OSError, ValueError):
        pass
    imports = {}
    for kind in ("openvas", "nmap"):
        try:
            rep = json.loads((STATE_DIR / "security-imports" / f"{kind}.json").read_text())
            imports[kind] = {
                "name": rep.get("name"),
                "ran": rep.get("ran"),
                "imported": rep.get("imported"),
                "results": len(rep.get("results", [])),
            }
        except (OSError, ValueError):
            pass
    try:
        kinds = json.loads((CONTROL_DIR / "update-kinds.json").read_text())
    except (OSError, ValueError):
        kinds = None
    return {
        "scan": scan,
        "audit": audit,
        "deep": deep,
        "imports": imports,
        "log": log,
        "pending": _pending_actions("security-"),
        "results": control_results(5),
        "accepted": security_accepted(),
        # The Updates page's other two kinds come from their own report (osupdates.kind_findings), not the
        # Security scan: they are the Updates doctor's.
        "kinds": kinds,
    }


HEALTH_STATE = CONTROL_DIR / "health.json"
HOUSECALL_STATE = CONTROL_DIR / "housecall.json"
INSTALL_LOG_DIR = Path(os.environ.get("HUB_LOG_DIR", "/var/log/irate-box"))

HELPER_STUCK_AFTER = 90  # seconds a request may wait before the page says the helper is not answering
HELPER_BUSY_UP_TO = 3 * 3600  # a job running longer than this counts as stuck too
# Busy spells logged, so that patterns in false alarms can be seen:
# one entry per job of the helper's that kept a request waiting past HELPER_STUCK_AFTER.
HELPER_BUSY_LOG = STATE_DIR / "helper-busy.json"
_busy_lock = threading.Lock()


def _helper_doing():
    """What the root helper is running now: the request it says it is on (control/helper-doing.json, e.g.
    "kit-fetch build"), else its child's command line where /proc shows root's processes (e.g.
    "apt-get install --download-only … stage-debug"). None when it can't be told."""
    try:
        d = json.loads((CONTROL_DIR / "helper-doing.json").read_text())
        said = " ".join(str(d.get(k) or "") for k in ("action", "detail")).strip()[:160]
        if said:
            return said
    except (OSError, ValueError, AttributeError):
        pass
    try:
        r = subprocess.run(  # noqa: TID251
            ["systemctl", "show", "irate-box-control.service", "-p", "MainPID"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        pid = r.stdout.strip().partition("=")[2]
        kids = Path(f"/proc/{pid}/task/{pid}/children").read_text().split() if pid.isdigit() and pid != "0" else []
        cmd = Path(f"/proc/{kids[0]}/cmdline").read_bytes().split(b"\0") if kids else []
    except (OSError, subprocess.SubprocessError):
        return None
    words = [w.decode(errors="replace") for w in cmd if w]
    # The command and its plain words; options' values (paths) kept short.
    return (
        " ".join(Path(w).name if w.startswith("/") else w for w in words if not w.startswith("Dir::") and w != "-o")[
            :160
        ]
        or None
    )


# What the helper's action is doing, in words a sentence can put after "running". An action not here is
# said by its prefix; a command line that is the installer is named; anything else is "an earlier job".
HELPER_DOING_WORDS = {
    "kit-fetch": "a toolkit download",
    "kit-install": "installing a toolkit",
    "kit-remove": "removing a toolkit",
    "kit-rollback": "rolling a toolkit back",
    "kit-status": "refreshing the toolkit cache",
    "update-check": "checking for updates",
    "update-fetch": "downloading an update",
    "update-install": "installing an update",
    "update-force-install": "installing an update anyway",
    "update-doctor": "the updates doctor",
    "pkg-check": "checking for package updates",
    "pkg-fetch": "downloading packages",
    "pkg-install": "installing packages",
    "security-scan": "a security scan",
    "security-audit": "a security audit",
    "security-deep-audit": "a deep security audit",
    "security-fix": "a security change",
    "health-scan": "the box doctor",
    "health-fix": "a repair",
    "net-scan": "a network scan",
    "usb-scan": "a scan of the USB drives",
    "usb-import": "a copy from a USB drive",
    "usb-export": "a copy to a USB drive",
    "rerun-install": "re-running the installer",
}
HELPER_DOING_PREFIXES = (
    ("kit-", "work on a toolkit"),
    ("update-", "an update"),
    ("pkg-", "package work"),
    ("security-", "a security check"),
    ("usb-", "a USB drive job"),
    ("net-", "a network job"),
    ("wifi-", "a WiFi change"),
    ("ap-", "a hotspot change"),
    ("tls-", "an HTTPS change"),
    ("rk-", "a firmware factory job"),
    ("housecall-", "a house call"),
    ("pins", "a hardware change"),
    ("hw-", "a hardware change"),
    ("health-", "the box doctor"),
)


def _helper_doing_words():
    """What the helper is doing, in plain words. The helper says its request (kit-fetch build); its child's
    command line is the fallback, and the installer there is called by its work, not its command."""
    said = _helper_doing()
    if not said:
        return None
    words = said.split()
    if any(Path(word).name == "install.sh" for word in words):
        return "re-running the installer"
    verb = words[0]
    if verb in HELPER_DOING_WORDS:
        return HELPER_DOING_WORDS[verb]
    for prefix, phrase in HELPER_DOING_PREFIXES:
        if verb.startswith(prefix):
            return phrase
    return None


def _log_busy(started, busy, waited, now=None):
    """One entry per job: when it started, how long it ran, the longest any request waited behind it,
    what waited, and what the helper was doing. Updated as the job goes on; the last 200 kept.
    """
    now = now or time.time()
    waiting = []
    for path in CONTROL_REQUESTS.glob("*.json") if CONTROL_REQUESTS.exists() else ():
        try:
            waiting.append(str(json.loads(path.read_text()).get("action", "?"))[:40])
        except (OSError, ValueError, AttributeError):
            pass
    with _busy_lock:
        try:
            log = json.loads(HELPER_BUSY_LOG.read_text())
        except (OSError, ValueError):
            log = []
        entry = next((e for e in log if abs(e.get("job_started", 0) - started) < 10), None)
        if entry is None:
            entry = {
                "job_started": round(started),
                "doing": _helper_doing(),
                "waiting": [],
            }
            log.append(entry)
        entry.update(
            seen=round(now),
            busy_for=round(busy),
            longest_wait=max(entry.get("longest_wait", 0), round(waited)),
            waiting=sorted(set(entry["waiting"]) | set(waiting)),
        )
        if not entry.get("doing"):
            entry["doing"] = _helper_doing()
        try:
            _write_atomic(HELPER_BUSY_LOG, json.dumps(log[-200:]))
        except OSError:
            pass


def helper_busy_summary(now=None):
    """The last week's busy spells, for the Health page: how many, the longest wait, the commonest job."""
    now = now or time.time()
    try:
        log = [e for e in json.loads(HELPER_BUSY_LOG.read_text()) if e.get("seen", 0) > now - 7 * 86400]
    except (OSError, ValueError):
        return None
    if not log:
        return None
    kinds = {}
    for e in log:
        k = " ".join((e.get("doing") or "?").split()[:2])
        kinds[k] = kinds.get(k, 0) + 1
    top = max(kinds.items(), key=lambda x: x[1])
    return {
        "count": len(log),
        "longest_wait": max(e.get("longest_wait", 0) for e in log),
        "commonest": top[0],
        "commonest_n": top[1],
        "last": log[-1],
    }


def helper_busy():
    """Seconds the root helper has been at its current job, or None when it isn't running one. It
    takes one request at a time, so a long job (a toolkit's download, an update) keeps the rest
    waiting without anything being wrong (a kit's refresh of minutes is not "not answering").
    systemctl show is the hub's to ask."""
    try:
        r = subprocess.run(  # noqa: TID251
            [
                "systemctl",
                "show",
                "irate-box-control.service",
                "-p",
                "ActiveState",
                "-p",
                "InactiveExitTimestampMonotonic",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    f = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
    if (
        f.get("ActiveState") not in ("activating", "active")
        or not f.get("InactiveExitTimestampMonotonic", "").isdigit()
    ):
        return None
    since = int(f["InactiveExitTimestampMonotonic"]) / 1e6
    return max(0, time.monotonic() - since) if since else None


QUEUE_DETAIL_KEYS = (
    "kit",
    "app",
    "choice",
    "name",
)  # what a request is for, safe to show: never its other fields


def helper_queue(done=8):
    """The root helper's queue, for the page: what it runs now (it says so in control/helper-doing.json), what
    waits, oldest first, and the last answers. A request shows only its action and what it is for (a kit, an
    app, a doctor's choice, a name): requests can carry passwords and passphrases."""
    now = time.time()

    def age(at):
        return round(max(0, now - at)) if isinstance(at, (int, float)) else None

    def detail(req):
        return next(
            (str(req[k])[:60] for k in QUEUE_DETAIL_KEYS if isinstance(req.get(k), str)),
            "",
        )

    try:
        d = json.loads((CONTROL_DIR / "helper-doing.json").read_text())
        running = {
            "action": str(d.get("action", ""))[:40],
            "detail": str(d.get("detail", ""))[:60],
            "for": age(d.get("started")),
        }
    except (OSError, ValueError, AttributeError):
        running = None
    waiting = []
    for path in CONTROL_REQUESTS.glob("*.json") if CONTROL_REQUESTS.exists() else ():
        try:
            req = json.loads(path.read_text())
            waiting.append(
                {
                    "id": path.stem[:32],
                    "action": str(req.get("action", "?"))[:40],
                    "detail": detail(req),
                    "waited": age(path.stat().st_mtime),
                }
            )
        except (OSError, ValueError, AttributeError):
            continue
    waiting.sort(key=lambda w: -(w["waited"] or 0))
    finished = [
        {
            "id": str(r.get("id", ""))[:32],
            "ok": bool(r.get("ok")),
            "message": str(r.get("message", ""))[:200],
            "ago": age(r.get("at")),
        }
        for r in control_results(done)
    ]
    return {"running": running, "waiting": waiting, "done": finished}


def helper_signal():
    """The helper's busy or stuck state, for the pages' buttons: the same reading as helper_state()
    without its busy log or commands. No request waiting means no root work to wait on, so it asks
    systemd nothing."""
    oldest = None
    for path in CONTROL_REQUESTS.glob("*.json") if CONTROL_REQUESTS.exists() else ():
        try:
            m = path.stat().st_mtime
        except OSError:
            continue
        oldest = m if oldest is None or m < oldest else oldest
    age = time.time() - oldest if oldest else 0
    busy = helper_busy() if age > HELPER_STUCK_AFTER else None
    working = busy is not None and busy < HELPER_BUSY_UP_TO
    waiting = _pending_actions("")
    return {
        "waiting": waiting,
        "oldest": round(age),
        "busy": round(busy) if working else None,
        "doing": _helper_doing_words() or "an earlier job",
        "working": waiting > 0 and not (age > HELPER_STUCK_AFTER and not working),
        "stuck": age > HELPER_STUCK_AFTER and not working,
    }


def helper_state():
    """Is the root helper answering? The hub can see that for itself: its requests wait in a
    folder it owns. One left for more than 90 s means everything on /admin that needs root
    goes nowhere, including the doctor, so the page says what to type instead; unless the helper
    is busy with an earlier job, which the page says instead (helper_busy)."""
    oldest = None
    for path in CONTROL_REQUESTS.glob("*.json") if CONTROL_REQUESTS.exists() else ():
        try:
            m = path.stat().st_mtime
        except OSError:
            continue
        oldest = m if oldest is None or m < oldest else oldest
    age = time.time() - oldest if oldest else 0
    busy = helper_busy() if age > HELPER_STUCK_AFTER else None
    working = busy is not None and busy < HELPER_BUSY_UP_TO
    if working:
        _log_busy(time.time() - busy, busy, age)
    return {
        "waiting": _pending_actions(""),
        "oldest": round(age),
        "stuck": age > HELPER_STUCK_AFTER and not working,
        "busy": round(busy) if working else None,
        "busy_log": helper_busy_summary(),
        "commands": [
            "sudo systemctl reset-failed irate-box-control.service irate-box-control.path",
            "sudo systemctl start irate-box-control.path",
            "sudo /opt/irate-box/irate-box health",
        ],
    }


def housecall_snapshot():
    """The Housecall doctor's last report (root helper), or None before its first examination."""
    try:
        report = json.loads(HOUSECALL_STATE.read_text())
    except (OSError, ValueError):
        report = None
    return {"report": finding.current(report)}


def health_snapshot():
    """The Health page: the doctor's last report (root helper), the last install's record and
    the end of its output (both readable by the hub), and whether the helper is answering.
    """

    def load(path):
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return None

    try:
        log = [
            ANSI_RE.sub("", line)
            for line in (INSTALL_LOG_DIR / "install.log").read_text(errors="replace").splitlines()[-80:]
        ]
    except OSError:
        log = []
    return {
        "report": finding.current(load(HEALTH_STATE)),
        "install": load(INSTALL_LOG_DIR / "install-state.json"),
        "log": log,
        "ladder": jsonlog.read(uplink.LADDER),
        "ladder_gaps": linkhistory.gaps(load(uplink.HISTORY)),
        "helper": helper_state(),
        "queue": helper_queue(),
        "pending": _pending_actions("health-"),
        "results": control_results(5),
        "progress": update_progress(),
        "watchers": watchers_glance(),
        "card_history": cardhistory.snapshot(),
        "accepted": health_accepted(),
    }


def watchers_glance():
    """For the doctor's overview: the box's last start and why, the watchdog's last repair and where the
    link stands now (the watchers' record, the watchdog's own report)."""
    boots = watchlog.read(kinds={"boot"})
    repairs = watchlog.read(kinds={"repair"})
    try:
        u = json.loads(uplink.status_path().read_text())
    except (OSError, ValueError):
        u = {}
    return {
        "last_boot": boots[-1] if boots else None,
        "last_repair": repairs[-1] if repairs else None,
        "link": {k: u.get(k) for k in ("at", "state", "iface", "cause")} if u else None,
    }


NETINV_STATE = CONTROL_DIR / "netinv.json"
UPLINK_STATE = CONTROL_DIR / "uplink.json"
MESH = meshbridge.Bridge()  # started in main; idle (retrying now and then) where there is no broker


def network_snapshot():
    """The Network page: the root helper's last inventory, the watchdog's own report, and the
    levels it offers (from uplink.py, so the page and the watchdog cannot disagree)."""

    def load(path):
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return None

    status = load(uplink.status_path())
    if status:
        # A report the watchdog stopped writing is old news: say so rather than show it as live.
        status["stale"] = time.time() - status.get("at", 0) > 3 * max(status.get("settings", {}).get("check", 60), 60)
    # Each link's uptime: hours for a week, days for 35, summed here from the watchdog's
    # five-minute slots, so the page gets a few KB rather than the slots.
    hist = load(uplink.HISTORY)
    return {
        "inventory": load(NETINV_STATE),
        "uplink": status,
        "uptime": linkhistory.summarize(hist),
        "ladder": jsonlog.read(uplink.LADDER),  # the escalation chart, on the Status tab
        "ladder_gaps": linkhistory.gaps(hist),  # its spans with no record (a freeze, a reboot)
        "joined": load(CONTROL_DIR / "wifi-joined.json") or [],  # networks added on the access tab (wifijoin.py)
        "conn_changes": load(CONTROL_DIR / "nm-connection-changes.json")
        or {},  # connections' own settings changed here
        "metered": _metered_view(),
        "other_ap": load(CONTROL_DIR / "other-ap.json") or {},  # other hotspot profiles: removed or left
        "accepted": health_accepted(),  # review items accepted (the Box doctor's list: a network one is "net:<id>")
        "wifisync": load(CONTROL_DIR / "wifisync.json")
        or {},  # mPWRD-OS's wifisync: as the image had it, if changed here
        "levels": uplink.levels(),
        "pending": _pending_actions("net-") + _pending_actions("uplink-") + _pending_actions("wifi-"),
        "results": control_results(5),
    }


ADDON_ID_RE = re.compile(r"^[a-z0-9-]{1,40}$")


def addons_snapshot():
    """The Add-ons page: each add-on from apps.d, whether install.sh has it (its option in
    install-options, which is root-owned and world-readable), and its service's state; plus the
    installer run in flight, which is the same as an update's."""
    try:
        opts = INSTALL_OPTIONS.read_text().split()
    except OSError:
        opts = None  # a dev checkout, or a box installed before install-options existed
    specs = manifests.addons(MANIFESTS)
    units = [
        m["status"]["unit"].replace("@hub.", f"@{os.environ.get('HUB_USER', 'hub')}.")
        for m in specs.values()
        if m.get("status", {}).get("unit")
    ]
    states = unit_states(units) if units else {}
    out = []
    for aid, m in specs.items():
        unit = m.get("status", {}).get("unit", "").replace("@hub.", f"@{os.environ.get('HUB_USER', 'hub')}.")
        _, active, _ = states.get(unit, (False, False, False))
        out.append(
            {
                "id": aid,
                **{k: m["addon"].get(k) for k in ("title", "summary", "consent", "needs")},
                "group": m["addon"].get("group"),
                "group_title": m["addon"].get("group_title"),
                "group_summary": m["addon"].get("group_summary"),
                "added": None if opts is None else m["addon"]["option"] in opts,
                "active": active,
            }
        )
    snap = update_snapshot()
    return {
        "addons": out,
        "known": opts is not None,
        "progress": snap["progress"],
        "log": snap["log"],
        "pending": _pending_actions("addon"),
        "results": control_results(5),
    }


# --- local add-ons --------------------------------------------------------------
# Added, kept current and removed by the hub itself: their manifests in manifests.LOCAL_D, their
# files in manifests.ADDONS (the librarian's), served by the web server's add-on origin. The
# owner's agreement to each is kept in CONSENTS. Switching one on is the access switch (root's).
CONSENTS = STATE_DIR / "addons-consent.json"
# Each added add-on against the catalogue (catalogue_sync): {id: {status, at, changed, held}}.
CATALOGUE_STATE = STATE_DIR / "addons-catalogue.json"
LOCAL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")


def _read_consents():
    try:
        data = json.loads(CONSENTS.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _write_protected(path, text):
    """A setting or a manifest the box keeps: the write, then the card's read-back (durable.write_checked)."""
    durable.write_checked(path, text)


def _agreed_changes(old, new):
    """What changed in the part the owner agreed to, in words, for /admin."""
    a, b = manifests.agreed_part(old), manifests.agreed_part(new)
    out = []
    if a["consent"] != b["consent"]:
        out.append("its consent text")
    added = [c for c in b["connect"] if c not in a["connect"]]
    gone = [c for c in a["connect"] if c not in b["connect"]]
    if added:
        out.append("now connects to " + ", ".join(added))
    if gone:
        out.append("no longer connects to " + ", ".join(gone))
    if a["storage"] != b["storage"]:
        out.append("now keeps data in the visitor's browser" if b["storage"] else "no longer keeps data in the browser")
    if a["source"] != b["source"]:
        out.append(f"comes from {b['source'].get('repo')} (was {a['source'].get('repo')})")
    return out


def catalogue_sync():
    """Bring each add-on added from the catalogue up to the catalogue's entry, as far as the owner's
    consent allows. The added copy (manifests.LOCAL_D) is what the owner
    agreed to; a newer catalogue entry with the same agreed part (manifests.agreed_part: consent
    text, what it connects to, browser storage, where it comes from) replaces it: the tile, its
    list, a moved pin. One that changes the agreed part waits for the owner to accept it (/admin);
    the agreed copy keeps running. Pasted add-ons have no catalogue entry and are left alone.
    """
    try:
        cat = manifests.catalogue()
    except (manifests.ManifestError, OSError, ValueError):
        return {}
    consents = _read_consents()
    try:
        state = json.loads(CATALOGUE_STATE.read_text())
    except (OSError, ValueError):
        state = {}
    now = int(time.time())
    kick = []
    for path in sorted(manifests.LOCAL_D.glob("*.json")) if manifests.LOCAL_D.is_dir() else []:
        i = path.stem
        if (consents.get(i) or {}).get("how") != "catalogue":
            continue
        try:
            copy = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        entry = cat.get(i)
        if entry is None:
            if (state.get(i) or {}).get("status") != "gone":
                state[i] = {"status": "gone", "at": now}
            continue
        if entry == copy:
            # Accepted, or back in the catalogue as it was (gone during an update, say): current again.
            if (state.get(i) or {}).get("status") in ("held", "gone"):
                state[i] = {"status": "current", "at": now}
            continue
        held = _agreed_changes(copy, entry)
        if held:
            state[i] = {"status": "held", "at": now, "held": held}
            continue
        changed = sorted(k for k in set(copy) | set(entry) if copy.get(k) != entry.get(k))
        if (copy.get("source") or {}).get("pin") != (entry.get("source") or {}).get("pin"):
            kick.append(i)
        _write_protected(path, json.dumps(entry, indent=2, ensure_ascii=False) + "\n")
        state[i] = {"status": "updated", "at": now, "changed": changed}
    _write_protected(CATALOGUE_STATE, json.dumps(state, indent=2) + "\n")
    if kick:
        # A moved pin: fetch it now rather than at the librarian's next turn.
        librarian.reload_apps()
        library_start("update", lambda: librarian.update(kick, mode="update", log=lambda *_: None), kind="books")
    return state


def local_addons_snapshot():
    """/admin's local add-ons: the catalogue, what is added (and installed, and how it is
    switched), and any local manifest that was left out and why."""
    refresh_manifests()
    try:
        cat = manifests.catalogue()
        cat_error = None
    except (manifests.ManifestError, OSError, ValueError) as exc:
        cat, cat_error = {}, str(exc)
    local, errors = manifests.load_local(builtin=manifests.load())
    state = access.read(ACCESS_STATE)
    consents = _read_consents()
    status = librarian.load_status()
    try:
        cat_state = json.loads(CATALOGUE_STATE.read_text())
    except (OSError, ValueError):
        cat_state = {}
    added = []
    for m in local:
        i = m["id"]
        added.append(
            {
                "id": i,
                "title": m["addon"]["title"],
                "summary": m["addon"]["summary"],
                "mode": access.mode_of(state, i),
                "installed": librarian.installed_app(i),
                "status": status.get(i, {}),
                "pin": m["source"].get("pin"),
                "repo": m["source"].get("repo"),
                "capabilities": m["capabilities"],
                "from_catalogue": i in cat,
                "consent": consents.get(i),
                "href": m["tile"]["href"],
                "catalogue": cat_state.get(i),
            }
        )
    have = {m["id"] for m in local}
    offered = [
        {
            "id": i,
            "title": c["addon"]["title"],
            "summary": c["addon"]["summary"],
            "consent": c["addon"]["consent"],
            "repo": c["source"].get("repo"),
            "pin": c["source"].get("pin"),
            "capabilities": c.get("capabilities", {}),
            "added": i in have,
        }
        for i, c in cat.items()
    ]
    job = {k: _library_job.get(k) for k in ("action", "result")}
    return {
        "catalogue": offered,
        "catalogue_error": cat_error,
        "added": added,
        "errors": errors,
        "addon_port": int(os.environ.get("HUB_ADDON_PORT", "8090")),
        "job": job,
        "running": librarian.is_running(),
    }


def _local_add(m, how):
    """Write a checked local manifest, record the consent, and fetch it in the background."""
    i = m["id"]
    path = confine.under(manifests.LOCAL_D, f"{i}.json")
    if path.exists():
        raise refused.Refused(_already_added(i))
    _write_protected(path, json.dumps(m, indent=2) + "\n")
    consents = _read_consents()
    consents[i] = {"at": int(time.time()), "how": how, "consent": m["addon"]["consent"]}
    _write_protected(CONSENTS, json.dumps(consents, indent=2) + "\n")
    refresh_manifests()
    # Off until the owner switches it on, whatever was chosen for that name before (a removed
    # add-on, or a former built-in such as ELIZA): root's, which also puts it in the web
    # server's add-on maps.
    rid = control_request({"action": "access", "app": i, "mode": "off"})
    librarian.add_source(librarian.default_app_source(i))
    started = library_start("update", lambda: librarian.update([i], mode="update", log=lambda *_: None), kind="apps")
    return {"added": i, "fetching": started, "access": rid}


def local_addons_action(payload):
    """(status code, body) for one POST /admin/local-addons."""
    action = payload.get("action")
    try:
        if action == "add":
            i = str(payload.get("id", ""))
            cat = manifests.catalogue()
            if i not in cat:
                return 400, refused.say(
                    M(
                        "addons.catalogue.unknown",
                        "Add-on not found in the catalogue. Reload the page and try again.",
                    )
                )
            if payload.get("agree") is not True:
                return 400, refused.say(CONSENT_FIRST)
            return 202, _local_add(cat[i], "catalogue")
        if action == "paste":
            m = payload.get("manifest")
            # Pasted: anyone's manifest, not one this hub's code offers. The page shows the
            # heavy warning; the request must say it was read.
            if payload.get("understood") != "I understand this runs someone else's code on this box's address":
                return 400, refused.say(
                    M(
                        "addons.paste.warning",
                        "Read the warning about pasted add-ons and confirm it first.",
                    )
                )
            built = manifests.load()
            manifests.check_local(
                m,
                "the pasted manifest",
                {x["id"] for x in built},
                {x["id"] for x in built if (x.get("menu") or {}).get("addons")},
            )
            return 202, _local_add(m, "pasted")
        if action == "accept":
            # The catalogue's newer entry, whose agreed part changed: the owner has read the
            # changes on /admin and takes it. It replaces the copy, with a new consent record.
            i = str(payload.get("id", ""))
            cat = manifests.catalogue()
            if (
                not LOCAL_ID_RE.fullmatch(i)
                or i not in cat
                or not confine.under(manifests.LOCAL_D, f"{i}.json").exists()
            ):
                return 400, refused.say(
                    M(
                        "addons.catalogue.not-added",
                        "This add-on was not added from the catalogue. Reload the page and try again.",
                    )
                )
            path = confine.under(manifests.LOCAL_D, f"{i}.json")
            if payload.get("agree") is not True:
                return 400, refused.say(CONSENT_FIRST)
            entry = cat[i]
            _write_protected(path, json.dumps(entry, indent=2, ensure_ascii=False) + "\n")
            consents = _read_consents()
            consents[i] = {
                "at": int(time.time()),
                "how": "catalogue",
                "consent": entry["addon"]["consent"],
            }
            _write_protected(CONSENTS, json.dumps(consents, indent=2) + "\n")
            refresh_manifests()
            librarian.reload_apps()
            library_start(
                "update",
                lambda: librarian.update([i], mode="update", log=lambda *_: None),
                kind="apps",
            )
            return 200, {"accepted": i}
        if action == "remove":
            i = str(payload.get("id", ""))
            if not LOCAL_ID_RE.fullmatch(i) or not confine.under(manifests.LOCAL_D, f"{i}.json").exists():
                return 400, refused.say(
                    M(
                        "addons.not-added",
                        "Add-on not found. It is not added on this box.",
                    )
                )
            try:
                librarian.remove_source(i)
            except librarian.LibrarianError:
                pass
            for p in (
                confine.under(manifests.ADDONS, i),
                confine.under(manifests.ADDONS, f".{i}.prev"),
                confine.under(manifests.ADDONS, f".{i}.new"),
            ):
                shutil.rmtree(p, ignore_errors=True)
            # Off first (root's, while the manifest is still there to name it), then gone.
            control_request({"action": "access", "app": i, "mode": "off"})
            confine.under(manifests.LOCAL_D, f"{i}.json").unlink(missing_ok=True)
            consents = _read_consents()
            consents.pop(i, None)
            _write_protected(CONSENTS, json.dumps(consents, indent=2) + "\n")
            refresh_manifests()
            return 200, {"removed": i}
        return 400, refused.say(UNKNOWN_ACTION)
    except manifests.ManifestError as exc:
        return 400, refused.say(M("addons.manifest.invalid", "Invalid manifest: {reason}.", reason=str(exc)))
    except (ValueError, librarian.LibrarianError) as exc:
        return _busy_or(400, exc)


def kit_snapshot():
    """/admin's offline kit: the one made last (if its file is still there), the one being made,
    and how much the books would add."""
    try:
        kit = json.loads((KITS_DIR / "kit.json").read_text())
        if not (KITS_DIR / kit["name"]).is_file():
            kit = None
    except (OSError, ValueError, KeyError, TypeError):
        kit = None
    try:
        progress = json.loads(KIT_PROGRESS.read_text())
        os.kill(int(progress["pid"]), 0)
    except (OSError, ValueError, KeyError, TypeError):
        progress = None
    books = sorted((STATE_DIR / "zim").glob("*.zim")) if (STATE_DIR / "zim").is_dir() else []
    auto = kitauto.load(STATE_DIR)
    return {
        "kit": kit,
        "progress": progress,
        "pending": _pending_actions("offline-kit") + _pending_actions("content-export"),
        "auto": {"when": auto["when"], "can_refresh": bool(auto["request"])},
        "books": {"count": len(books), "bytes": sum(b.stat().st_size for b in books)},
        "results": control_results(5),
    }


USB_STATE = CONTROL_DIR / "usb.json"
USB_PROGRESS = CONTROL_DIR / "usb-progress.json"
USB_DEVICE_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def usb_snapshot():
    """Books on USB sticks: the root helper's last scan, the copy in flight, the hub's books."""
    try:
        scan = json.loads(USB_STATE.read_text())
    except (OSError, ValueError):
        scan = None
    progress = None
    try:
        progress = json.loads(USB_PROGRESS.read_text())
        os.kill(int(progress["pid"]), 0)
    except PermissionError:
        pass
    except (OSError, ValueError, KeyError, TypeError):
        progress = None
    books = sorted(p.stem for p in (STATE_DIR / "zim").glob("*.zim")) if (STATE_DIR / "zim").is_dir() else []
    return {
        "scan": scan,
        "progress": progress,
        "books": books,
        "pending": _pending_actions("usb-"),
        "results": control_results(5),
    }


def moderation_snapshot():
    now = CLOCK.ticks()
    with lock:
        msgs = live_messages(now)
    st = settings_snapshot()
    return {
        "now": now,
        "messages": list(reversed(msgs)),
        "board": BOARD.all_threads(),
        "drops": [store.public_meta(m) for m in DROP.list()],
        "queue": moderation_queue(),
        "reports": {
            "reasons": st["report_reasons"],
            "all_reasons": list(REPORT_REASONS),
            "threshold": st["report_threshold"],
            "hide": st["report_hide"],
        },
    }


def forget_report(key):
    with _reports_lock:
        data = reports()
        if data.pop(key, None) is not None:
            save_reports(data)


def delete_message(created, name):
    with lock:
        msgs = load_messages()
        kept = [m for m in msgs if not (m.get("created") == created and m.get("name") == name)]
        if len(kept) == len(msgs):
            return False
        save_messages(kept)
        return True


def moderation_action(payload):
    action = payload.get("action")
    if action == "keep" and isinstance(payload.get("key"), str) and REPORT_KEY_RE.fullmatch(payload["key"]):
        # Looked at and kept: out of the queue, and shown again if it was hidden.
        with _reports_lock:
            data = reports()
            ok = payload["key"] in data
            if ok:
                data[payload["key"]]["kept"] = True
                save_reports(data)
        return (200 if ok else 404), moderation_snapshot()
    if action == "delete_message":
        ok = delete_message(payload.get("created"), payload.get("name"))
        if ok:
            forget_report(f"shoutbox:{int(payload.get('created') or 0)}:{str(payload.get('name', ''))[:40]}")
    elif action == "delete_thread" and type(payload.get("id")) is int:
        ok = BOARD.delete_thread(payload["id"])
    elif action == "delete_post" and type(payload.get("id")) is int and type(payload.get("index")) is int:
        thread = BOARD.get_thread(payload["id"])
        posts = thread["thread"]["posts"] if thread else []
        ok = BOARD.delete_post(payload["id"], payload["index"])
        if ok and 0 <= payload["index"] < len(posts):
            forget_report(f"board:{payload['id']}:{int(posts[payload['index']].get('created', 0))}")
    elif action == "delete_drop" and isinstance(payload.get("id"), str):
        ok = DROP.delete(payload["id"], force=True)  # moderation removes locked files too
        if ok:
            forget_report(f"drop:{payload['id']}")
    else:
        return 400, refused.say(UNKNOWN_ACTION)
    return (200 if ok else 404), moderation_snapshot()


# --- who sees what a person posts --------------------------------------------------------------
# Each signed-in person chooses, per app, whether what they post is seen by everyone here,
# signed-in people, or only them (their account page; accounts.py "posts"). Never wider than the
# app itself. A post carries its account and, if narrower than everyone, the choice; what anyone
# reads leaves out what they may not see (store.can_see). The admin's moderation sees all.
store.VIEWER = lambda handler: accounts.session(handler._session_token())
store.IDENTITY = lambda handler: identity_hash(handler._identity())
store.SHARE = lambda: settings_snapshot()["storage_share"]
accounts.SIGNIN = lambda: {
    "level": settings_snapshot()["signin_level"],
    "adaptive": settings_snapshot()["signin_adaptive"],
    "common": settings_snapshot()["signin_common"],
    "known_by": settings_snapshot()["signin_known_by"],
    "min_length": settings_snapshot()["signin_min_length"],
    "rules": settings_snapshot()["signin_rules"],
    "block_common": settings_snapshot()["signin_block_common"],
}
store.ADMIN = lambda handler: (
    bool(FRONT_SECRET) and hmac.compare_digest(handler.headers.get(FRONT_HEADER, "").encode(), FRONT_SECRET.encode())
)
store.SEEN_BY = lambda me, app: accounts.prefs(me["name"])["posts"].get(app, "everyone")
store.REPORT_REASONS = lambda: settings_snapshot()["report_reasons"]
store.HIDDEN = lambda: hidden_by_reports()
# Saves tied to accounts: the admin's setting, off by default.
store.CROSS_DEVICE = lambda: settings_snapshot()["saves_cross_device"]


def seen_by_of(account, app):
    """The narrower-than-everyone choice an account's new post carries, or None."""
    if not account:
        return None
    seen = accounts.prefs(account)["posts"].get(app, "everyone")
    return seen if seen in ("users", "me") else None


# --- reports ---------------------------------------------------------------------------------
# Anyone may report a shoutbox message or a forum post, for one of the reasons the owner offers;
# the owner decides how many reports put it in the queue on /admin → Moderation, and whether it is
# hidden from everyone else until they have looked. A post is known by where it is and when it was
# written: shoutbox:<created>:<name>, board:<thread>:<created>. One report per visitor per post: the
# visitor is their account when signed in, else their hotspot device, else their address (Handler._identity),
# kept as keyed hashes (identity_hash) in reports-seen.json, so a restart does not let them report again.
REPORTS_FILE = STATE_DIR / "reports.json"
REPORTS_SEEN = STATE_DIR / "reports-seen.json"
REPORTS_SEEN_MAX = 10000  # the newest kept: a post reported this long ago is long gone
_reports_lock = threading.Lock()
_reported = {}  # hashes of (visitor, post), oldest first: who has reported what (read from REPORTS_SEEN once)
_report_times = {}  # visitor hash -> recent report times (at most REPORTS_PER_HOUR an hour)
REPORTS_PER_HOUR = 20


def _reports_seen():
    """_reported, read from its file the first time. Lock held."""
    if not _reported:
        try:
            got = json.loads(REPORTS_SEEN.read_text())
        except (OSError, ValueError):
            got = []
        if isinstance(got, list):
            _reported.update((h, True) for h in got if isinstance(h, str))
        _reported.setdefault("", True)  # read: an empty file is not read again
    return _reported


# A notes page by its path in SilverBullet's space (no leading slash, no "..", no control characters).
REPORT_KEY_RE = re.compile(
    r"^(shoutbox:\d{1,20}:.{1,40}|board:\d{1,12}:\d{1,20}|drop:[A-Za-z0-9_-]{1,64}"
    r"|notes:(?!/)(?!(?:.*/)?\.\.(?:/|$))[^\x00-\x1f]{1,200})$"
)


def reports():
    try:
        data = json.loads(REPORTS_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return (
        {k: v for k, v in data.items() if REPORT_KEY_RE.fullmatch(k) and isinstance(v, dict)}
        if isinstance(data, dict)
        else {}
    )


def save_reports(data):
    durable.write_checked(REPORTS_FILE, json.dumps(data))


def report_key(app, ref):
    """The key of a post from what the page sends: shoutbox {created, name}; board {thread, created};
    drop {id}; notes {page}."""
    if not isinstance(ref, dict):
        return None
    if app == "shoutbox" and type(ref.get("created")) in (int, float) and isinstance(ref.get("name"), str):
        key = f"shoutbox:{int(ref['created'])}:{ref['name'][:40]}"
    elif app == "board" and type(ref.get("thread")) is int and type(ref.get("created")) in (int, float):
        key = f"board:{ref['thread']}:{int(ref['created'])}"
    elif app == "drop" and isinstance(ref.get("id"), str):
        key = f"drop:{ref['id']}"
    elif app == "notes" and isinstance(ref.get("page"), str):
        key = f"notes:{ref['page'].strip('/')}"
    else:
        return None
    return key if REPORT_KEY_RE.fullmatch(key) else None


def report(app, ref, reason, identity):
    """One visitor's report (identity: Handler._identity). (status, message), the message a msg.M."""
    st = settings_snapshot()
    key = report_key(app, ref)
    if key is None or reason not in st["report_reasons"]:
        return 400, M("report.invalid", "Invalid report. Select one of the reasons offered.")
    who, mine = identity_hash(identity), identity_hash(f"{identity}\0{key}")
    now = time.monotonic()
    with _reports_lock:
        recent = [t for t in _report_times.get(who, []) if now - t < 3600]
        if len(recent) >= REPORTS_PER_HOUR:
            return 429, M("report.too-many", "Too many reports. Try again later.")
        seen = _reports_seen()
        if mine in seen:
            return 200, M("report.again", "You reported this already. Thank you.")
        seen[mine] = True
        while len(seen) > REPORTS_SEEN_MAX + 1:
            seen.pop(next(h for h in seen if h))
        tmp = REPORTS_SEEN.parent / (REPORTS_SEEN.name + ".tmp")
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps([h for h in seen if h]))
        os.replace(tmp, REPORTS_SEEN)
        _report_times[who] = recent + [now]
        data = reports()
        r = data.setdefault(key, {"app": app, "count": 0, "reasons": {}, "first": CLOCK.ticks()})
        r["count"] += 1
        r["reasons"][reason] = r["reasons"].get(reason, 0) + 1
        r["last"] = CLOCK.ticks()
        save_reports(data)
    return 200, M("report.done", "Reported. Thank you. An administrator will review it.")


def hidden_by_reports():
    """The posts hidden from everyone else until the owner looks (if they chose that): reported by as many people as
    the queue needs, and at least report_hide_min."""
    st = settings_snapshot()
    if not st["report_hide"]:
        return set()
    need = max(st["report_threshold"], st["report_hide_min"])
    return {k for k, r in reports().items() if r.get("count", 0) >= need and not r.get("kept")}


def moderation_queue():
    """The reported posts that count (as many reports as the owner asked), with what they say."""
    st, now = settings_snapshot(), CLOCK.ticks()
    with lock:
        msgs = {f"shoutbox:{int(m.get('created', 0))}:{str(m.get('name', ''))[:40]}": m for m in live_messages(now)}
    posts = {}
    for t in BOARD.all_threads()["threads"]:
        for i, p in enumerate(t["posts"]):
            posts[f"board:{t['id']}:{int(p.get('created', 0))}"] = (t, i, p)
    files = {m.get("id"): m for m in DROP.list()}
    out = []
    for k, r in reports().items():
        if r.get("kept") or r.get("count", 0) < st["report_threshold"]:
            continue
        kind, _, rest = k.partition(":")
        if kind == "drop" and rest in files:
            out.append(
                dict(
                    r,
                    key=k,
                    by=files[rest].get("by") or "",
                    text=files[rest].get("name", ""),
                    where="File drop",
                    drop=rest,
                )
            )
            continue
        if kind == "notes":
            out.append(dict(r, key=k, by="", text=rest, where="Notes", link="/notes/" + rest))
            continue
        if k in msgs:
            m = msgs[k]
            out.append(
                dict(
                    r,
                    key=k,
                    by=m.get("name", ""),
                    text=m.get("text", ""),
                    where="Hub shoutbox",
                )
            )
        elif k in posts:
            t, i, p = posts[k]
            out.append(
                dict(
                    r,
                    key=k,
                    by=p.get("author", ""),
                    text=p.get("text", ""),
                    where=f"Hub board: {t.get('title', '')}",
                    thread=t["id"],
                    index=i,
                )
            )
    out.sort(key=lambda x: (-x["count"], -x.get("last", 0)))
    return out


def store_snapshot():
    return {
        "now": CLOCK.ticks(),
        "saves": [store.public_meta(m) for m in STORE.list_saves()],
        "usage": STORE.usage(),
        "drop": DROP.usage(),
        "pastes": STORE.live_pastes(),
    }


def store_action(payload):
    action, key = payload.get("action"), str(payload.get("id", ""))
    if action in ("rename", "delete") and not store.ID_RE.fullmatch(key):
        return 400, refused.say(store.BAD_ID)
    try:
        if action == "rename":
            name = str(payload.get("name", "")).strip()[: store.MAX_NAME]
            if not name:
                return 400, refused.say(store.NAME_REQUIRED)
            if STORE.rename_save(key, name, force=True) is None:
                return 404, refused.say(store.NOT_FOUND)
        elif action == "delete":
            STORE.delete_save(key, force=True)
        elif action == "clear":
            STORE.clear_namespace(str(payload.get("namespace", "")))
        else:
            return 400, refused.say(UNKNOWN_ACTION)
    except ValueError as exc:
        return 400, refused.answer(exc)
    return 200, store_snapshot()


def card_written():
    """Bytes written to the block device under / since boot (its stat's sectors written), or None."""
    try:
        source = next(
            line.split()[-2] for line in Path("/proc/self/mountinfo").read_text().splitlines() if line.split()[4] == "/"
        )
        dev = Path(source).name
        return int((Path("/sys/class/block") / dev / "stat").read_text().split()[6]) * 512
    except (OSError, ValueError, IndexError, StopIteration):
        return None


_identity = {"at": 0.0, "value": None}


def network_identity():
    """The box's name and its IPv4 addresses, for Overview's first tiles. Read at most once a
    minute: the page polls /admin/box, and spawning `ip` on every poll is wasteful on a small board."""
    now = time.monotonic()
    if _identity["value"] is not None and now - _identity["at"] < 60:
        return _identity["value"]
    try:
        host = Path("/etc/hostname").read_text().strip()
    except OSError:
        host = ""
    addresses = []
    try:
        out = subprocess.run(  # noqa: TID251
            ["ip", "-4", "-o", "addr", "show", "scope", "global"],
            capture_output=True,
            text=True,
            timeout=2,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        out = ""
    for line in out.splitlines():
        parts = line.split()
        if "inet" in parts:
            try:
                addresses.append({"iface": parts[1], "address": parts[parts.index("inet") + 1].split("/")[0]})
            except (IndexError, ValueError):
                pass
    value = {"host": host or socket.gethostname(), "addresses": addresses}
    _identity.update(at=now, value=value)
    return value


def system_status(admin=False):
    """Memory and disk for the box tile, in bytes. MemAvailable, not MemFree: the page
    cache Kiwix leans on counts as available, and is the first thing to go. The state's own
    storage (the NAND beside a card) is for the administrator only: the public meter is the card."""
    out = {}
    try:
        out["boot_uptime"] = float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        pass
    written = card_written()
    if written is not None:
        out["card_written"] = written
    try:
        with open("/proc/meminfo") as fh:
            mem = {k: int(v.split()[0]) * 1024 for k, v in (line.split(":", 1) for line in fh)}
        out["mem_total"], out["mem_available"] = mem["MemTotal"], mem["MemAvailable"]
        out["swap_total"], out["swap_free"] = mem.get("SwapTotal", 0), mem.get("SwapFree", 0)
    except (OSError, KeyError, ValueError):
        pass
    places = storage.places()
    card = places.get("card") or {}
    if card:
        out["disk_total"], out["disk_free"] = card["total"], card["free"]
        out["disk_kind"] = card["kind"]
    state = places.get("state")
    if admin and state:
        out["state_total"], out["state_free"] = state["total"], state["free"]
        out["state_kind"] = state["kind"]
        out["state_device"] = state.get("device")
    if admin and places.get("drives"):
        out["drives"] = [
            {
                "kind": p.get("kind"),
                "device": p.get("device"),
                "mount": p.get("mount"),
                "total": p.get("total"),
                "free": p.get("free"),
            }
            for p in places["drives"]
        ]
    return out


def save_messages(msgs):
    durable.write_checked(DATA_FILE, json.dumps(msgs))


def thread_id(path):
    """Extract N from /board/thread/N, or None if the path is not one."""
    prefix = "/board/thread/"
    if not path.startswith(prefix):
        return None
    try:
        return int(path[len(prefix) :].strip("/"))
    except ValueError:
        return None


MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css",
    ".js": "application/javascript",
    ".ico": "image/x-icon",
    ".webp": "image/webp",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}


class HubServer(ThreadingHTTPServer):
    # socketserver listens with a queue of 5. A burst of new connections -- a page load from
    # several guests, or a proxy that does not reuse them -- overflows it on a small board and
    # waits out SYN retries: p99 over 2 s.
    request_queue_size = 64


# Whatever part of a request's body a route leaves unread is read away (or the connection
# closed) after it answers, so the web server's kept-alive connection never carries it into the
# next request. The security doctor looks for this marker.
DRAINS_REQUEST_BODIES = True
MAX_JSON = 256 * 1024  # the largest JSON body the hub reads; the store and drop have their own
MAX_UPLOAD = 64 << 20  # a bootloader bundle file: the UBI rescue is about 47 MB
# More unread than this, and the connection is closed rather than read. Closing early is the
# rougher choice (a client still sending sees a reset, and may lose the answer), so it is kept
# for bodies far over any the hub takes (the drop's are up to 25 MB by default).
DRAIN_MAX = 64 << 20


class _Counted:
    """The connection's reader, counting the bytes read since the request's headers."""

    def __init__(self, f):
        self._f = f
        self.count = 0

    def read(self, n=-1):
        b = self._f.read(n)
        self.count += len(b)
        return b

    def read1(self, n=-1):
        b = self._f.read1(n)
        self.count += len(b)
        return b

    def readline(self, n=-1):
        b = self._f.readline(n)
        self.count += len(b)
        return b

    def readinto(self, b):
        n = self._f.readinto(b)
        self.count += n or 0
        return n

    def __getattr__(self, name):
        return getattr(self._f, name)


class Handler(BaseHTTPRequestHandler):
    # Socket timeout per request. A phone that stalls mid-upload releases its thread
    # instead of pinning it; the web server in front already shields the listener itself.
    timeout = 30
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.rfile = _Counted(self.rfile)

    def parse_request(self):
        ok = super().parse_request()
        self.rfile.count = 0  # the body starts here
        # A body that will not be read away (chunked: the hub reads none; or too large) means
        # closing after the answer, so the answer says so, and the web server does not send its
        # next request down a connection about to close.
        self._close_after = False
        if ok:
            self._vouched = drop_unvouched(self.headers)
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            self._close_after = bool(self.headers.get("Transfer-Encoding")) or not 0 <= n <= DRAIN_MAX
            # Asked to close (an nginx location that sets its own headers sends Connection: close):
            # Python closes, but says nothing, and the web server would keep the connection for
            # its next request, which then fails (found with the accounts' session check).
            self._close_after = self._close_after or self.headers.get("Connection", "").strip().lower() == "close"
            reach.note(self._client_addr())  # from the internet? (the security doctor asks)
        return ok

    def send_response(self, code, message=None):
        super().send_response(code, message)
        if getattr(self, "_close_after", False):
            self.send_header("Connection", "close")

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (ConnectionResetError, BrokenPipeError):
            # The client went (a kept-alive connection reset while idle, or a client that
            # closed without reading the answer): a closed connection, not the hub's error.
            self.close_connection = True
            return
        if not self.close_connection:
            self._discard_body()

    def log_message(self, fmt, *args):
        pass  # quiet

    def send_json(self, code, data, headers=()):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(body))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_backup(self, with_syncthing=False, level="data"):
        """The hub's state as a .tar.gz, streamed, at the level asked for (hub/backup.py): settings only,
        or settings and data; Syncthing's identity only when asked for. BACKUP-CONTENTS.txt at the top
        says which this is."""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
        kind = ("settings" if level == "settings" else "settings-and-data") + (
            "-with-syncthing-keys" if with_syncthing else ""
        )
        self.send_response(200)
        self.send_header("Content-Type", "application/gzip")
        self.send_header(
            "Content-Disposition",
            f'attachment; filename="irate-box-{kind}-{stamp}.tar.gz"',
        )
        self.send_header("Connection", "close")  # no length known in advance
        self.end_headers()
        self.close_connection = True

        keep = backup.keep_for(level, with_syncthing, backup.git_mirrors(STATE_DIR))

        if with_syncthing:
            about = (
                "This backup CONTAINS THE SYNCTHING PRIVATE KEYS AND CONFIGURATION\n"
                "(.local/state/syncthing: key.pem, https-key.pem, config.xml).\n"
                "Anyone who has this file can pose as this box to its Syncthing peers.\n"
                "Keep it as you keep a password. Delete copies that you do not need.\n"
            )
        else:
            about = (
                "The Syncthing identity (private keys, config.xml) is NOT in this backup.\n"
                "Restored on a box, Syncthing starts with a new device ID, and its peers\n"
                "must be paired again.\n"
            )
        held = (
            "SETTINGS ONLY: what was chosen (the hub's settings, accounts, the apps' and add-ons'\n"
            "settings, the library's and mirrors' sources), none of what was made on the box.\n"
            if level == "settings"
            else "SETTINGS AND DATA: what was chosen, and what was made on the box (notes, saved work,\n"
            "the hub board, the hub shoutbox, dropped files, the box's own git repositories).\n"
        )
        about = (
            f"Irate-Box state backup, {stamp} UTC, from {hub_version()}.\n\n{held}\n{about}\n"
            "Left out: books, the firmware and git mirrors, builds and their caches, crash\n"
            "evidence, the library's archive (all downloaded again), the GitHub token, temporary files.\n"
        )
        try:
            with tarfile.open(fileobj=self.wfile, mode="w|gz") as tar:
                data = about.encode()
                info = tarfile.TarInfo("irate-box-state/BACKUP-CONTENTS.txt")
                info.size, info.mtime, info.mode = len(data), int(time.time()), 0o644
                tar.addfile(info, io.BytesIO(data))
                tar.add(STATE_DIR, arcname="irate-box-state", filter=keep)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_tailscale(self):
        """What the operator asked for, and what the unit is doing. They differ for the
        second or two the path unit takes to act, and permanently if it is not set up.
        """
        proxied = bool(self._forwarded("X-Forwarded-For"))
        state = next(
            (s["state"] for s in service_status(proxied) if s["name"] == TAILSCALE_NAME),
            "missing",
        )
        self.send_json(
            200,
            {
                "want": read_tailscale_want(),
                "state": state,
                "max_hours": TAILSCALE_MAX_HOURS,
                "backend": tailscale_backend() if state == "running" else None,
            },
        )

    def send_empty(self, code):
        # Under HTTP/1.1 keep-alive every response needs a length, or the client
        # waits for a body that never comes.
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _is_captive_probe(self):
        host = self.headers.get("Host", "").split(":")[0]
        path = self.path.split("?")[0]
        return host in CAPTIVE_HOSTS or path in CAPTIVE_PATHS

    def _redirect_to_hub(self):
        # A redirect, and a page as well: some phones act only on a 3xx, others only on a
        # 200 with content where they expected an empty 204, so the probe gets both -- a 302
        # whose body is a page that goes to the hub by itself.
        # A guest on the hotspot goes to the hub's own address (not "/" under whatever name they typed).
        target = HUB_URL if HUB_HOST or not self._from_hotspot() else HOTSPOT_URL
        url = validate.html_text(target, quote=True)
        body = (
            f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>Irate-Box</title>'
            f'<meta http-equiv="refresh" content="0; url={url}"></head>'
            f'<body><p><a href="{url}">Open the hub</a></p></body></html>'
        ).encode()
        self.send_response(302)
        self.send_header("Location", validate.header_value(target))
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _discard_body(self):
        """Read away what is left unread of this request's body when it is small, or close the
        connection. Left in the stream, the web server's kept-alive connection would carry it
        into the next request (the next request fails, or is another). Runs
        after every request (handle_one_request), and before a refusal that reads nothing.
        """
        headers = getattr(self, "headers", None)
        if headers is None:
            return
        try:
            n = int(headers.get("Content-Length") or 0) - self.rfile.count
        except ValueError:
            n = -1
        if getattr(self, "_close_after", False) or n < 0:
            self.close_connection = True
        else:
            try:
                while n > 0:
                    got = len(self.rfile.read(min(n, 1 << 16)))
                    if not got:
                        break
                    n -= got
            except OSError:  # it never came: the socket timed out
                self.close_connection = True

    def _admin_refused(self, path):
        """An /admin request that did not come through the front's /admin route: 403."""
        if not FRONT_SECRET or not path.startswith("/admin"):
            return False
        if hmac.compare_digest(self.headers.get(FRONT_HEADER, "").encode(), FRONT_SECRET.encode()):
            return False
        self._discard_body()
        self.send_json(
            403,
            refused.say(
                M(
                    "hub.admin.front",
                    "Refused. Open /admin through the web server of the box.",
                )
            ),
        )
        return True

    # --- accounts (accounts.py): the session cookie, and whether the request came over HTTPS

    def _https(self):
        """Over HTTPS: the web server says so (X-Forwarded-Proto, which it always sets, replacing a
        guest's own, and which stays only beside its VIA_SECRET). Run bare, the hub is plain HTTP."""
        return bool(self._forwarded("X-Forwarded-For")) and self._forwarded("X-Forwarded-Proto") == "https"

    def _irate_check(self, path):
        """The front's questions (nginx auth_request, Caddy forward_auth), never with a body.
        /_irate/admin: is this an admin account's session? (Asked beside the box's own login for
        /admin, the shell, Syncthing and private apps: either will do.) Yes too while the box is
        unclaimed, for /admin alone (X-Original-URI), which then shows only the set-the-password page
        and asks no login (nginx's satisfy any would otherwise refuse it); never for the shell.
        /_irate/user: is this visitor logged in? (An app in users mode, access.py.) No: 401 for
        nginx (its gate sends them to log in), or for Caddy (?redirect=1) the redirect itself,
        back to where they were going on this origin.
        Caddy's admin gate (access.caddy_admin_gate) asks /_irate/admin?soft=1 (the box's own login
        on: always 204, and X-Irate-Session: admin for an admin account's session, which skips the
        login after it) or ?redirect=1 (the own login off: the same, or the redirect). Not "yes" for
        an unclaimed box there: Caddy's /admin lets that through itself, and the shell and Syncthing
        must not be."""
        me = accounts.session(self._session_token())
        admin = me is not None and me.get("role") == "admin"
        if path == "/_irate/admin" and (self._query_one("soft") == "1" or self._query_one("redirect") == "1"):
            # basic=1 (Caddy, the box's own login on and an admin account ready): a request carrying a
            # login of its own (a script's) goes on to Caddy's basic_auth, which checks it; anyone else
            # without an admin session is sent to the standard sign-in rather than asked for that login.
            if (
                admin
                or self._query_one("soft") == "1"
                or (self._query_one("basic") == "1" and self.headers.get("Authorization", "").startswith("Basic "))
            ):
                self.send_response(204)
                self.send_header("X-Irate-Session", "admin" if admin else "")  # always: see git-access
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            ok = False
        elif path == "/_irate/admin":
            # Unclaimed: /admin shows only the set-the-password page, so it asks no login; the shell,
            # Syncthing and private apps behind the same gate must not open (nginx says which page).
            # nginx sends the request's URI as typed but routes on the normalised one, so
            # "/admin/../term/" reaches the shell's location: judged here as the browser and
            # nginx see it, after unquoting and normalising.
            import posixpath

            uri = posixpath.normpath(unquote(self.headers.get("X-Original-URI", "").partition("?")[0]) or "/")
            ok = admin or (unclaimed() and (uri == "/admin" or uri.startswith("/admin/")))
        else:
            ok = me is not None
        if ok:
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self._query_one("redirect") == "1":
            back = self.headers.get("X-Forwarded-Uri", "/")
            try:
                nxt = validate.local_path(back, "The address")
            except validate.Invalid:
                nxt = "/"
            self.send_response(302)
            self.send_header("Location", validate.header_value("/account.html?next=" + quote(nxt, safe="/")))
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.send_json(
                401,
                refused.say(
                    M(
                        "hub.admin.sign-in",
                        "Administrator access required. Sign in as an administrator.",
                    )
                    if path == "/_irate/admin"
                    else accounts.SIGN_IN_FIRST
                ),
            )

    def _signed_in(self):
        return accounts.session(self._session_token()) is not None if self._session_token() else False

    def _status(self):
        """/status, an allow-list: what every page needs (whether the web server is in front, the version for
        the source offer), and each status tile's part only for a visitor who sees that tile, as the
        administrator set it (Status tiles: hidden, or for signed-in users or administrators only). The
        services: those of the apps this visitor sees, and the box's own only with the Services tile."""
        # The web server's proxy adds X-Forwarded-For; a direct hit has none.
        proxied = bool(self._forwarded("X-Forwarded-For"))
        viewer = self._viewer()
        unseen = set() if viewer == "admin" else box_unseen(viewer)
        apps_unseen = set() if viewer == "admin" else hidden_tiles(viewer)
        now, services = CLOCK.ticks(), SERVICES
        payload = {
            "proxied": proxied,
            # The About page shows it beside the source offer (the tarball is named after it).
            "version": hub_version(),
            # One list, read once: service_status answers it entry for entry; an app's entry has its manifest's id.
            "services": [
                s
                for svc, s in zip(services, service_status(proxied, services), strict=True)
                if (svc["app"] not in apps_unseen if "app" in svc else "box-services" not in unseen)
            ],
        }
        if "box-system" not in unseen:
            payload["system"] = system_status()
            payload["uptime"] = now
        if "box-people" not in unseen:
            payload["online"] = online_count(now)
            joined = joined_count()
            if joined is not None:
                payload["joined"] = joined
            # Different devices today and this week: the numbers only, while counting is on.
            counted = visitor_counts()
            if counted is not None:
                payload["visitors"] = counted
            # Signed in and around: the count for whoever sees the tile; the names only to whom the owner
            # allows, and only of those who said yes on their own account page.
            around = online_names(now)
            payload["signed_in"] = len(around)
            me = accounts.session(self._session_token())
            if me and (settings_snapshot()["names_to"] == "users" or me.get("role") == "admin"):
                payload["names"] = [n for n in around if accounts.prefs(n)["show_online"]]
        return payload

    def _viewer(self):
        """The visitor's level for what the hub shows them: False, True, or "admin" (an admin account,
        or the admin lately at /admin: the box's own login)."""
        if admin_seen_ok(self._cookie(ADMIN_SEEN_COOKIE)):
            return "admin"
        me = accounts.session(self._session_token()) if self._session_token() else None
        return False if me is None else "admin" if me.get("role") == "admin" else True

    def _cookie(self, name):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def _session_token(self):
        """The session cookie, or "" when its session is pinned to a hotspot device (pin_sessions) and this
        request comes from the hotspot with another hardware address. Read once a request."""
        if getattr(self, "_token_for", None) is not self.headers:
            cookie = self._cookie(SESSION_COOKIE)
            if cookie and settings_snapshot()["pin_sessions"]:
                pinned = accounts.session_device(cookie)
                here = device_of(self._client_addr()) if pinned else None
                taken = not (pinned and here and here != pinned)
            else:
                taken = True
            self._token, self._token_for = cookie if taken else None, self.headers
        return self._token or ""

    def _who(self):
        """The device a request comes from, for the sign-in limits: its hardware address on the hotspot, else
        its address (a phone that changes its address on the hotspot gets a new lease, and is a new device)."""
        addr = self._client_addr()
        return device_of(addr) or addr

    def _identity(self):
        """Who this visitor is, for what is counted or budgeted per person (reports, the store's and the drop's
        shares): their account when signed in, else their hotspot device, else their address."""
        me = accounts.session(self._session_token()) if self._session_token() else None
        if me:
            return f"account:{me['name'].lower()}"
        addr = self._client_addr()
        dev = device_of(addr)
        return f"device:{dev}" if dev else f"addr:{addr}"

    def _device_cookie(self, name):
        mark = accounts.device_mark(name) or ""
        return (
            "Set-Cookie",
            f"{DEVICE_COOKIE}={mark}; Path=/; Max-Age={accounts.KNOWN_DAYS * 86400}; HttpOnly; SameSite=Strict"
            + ("; Secure" if self._https() else ""),
        )

    def _session_cookie(self, token, max_age):
        return (
            "Set-Cookie",
            f"{SESSION_COOKIE}={token}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Strict"
            + ("; Secure" if self._https() else ""),
        )

    def _query(self):
        """The request's query, decoded, with at most MAX_QUERY characters and MAX_QUERY_FIELDS fields.
        A query over either is empty, never half-read."""
        if getattr(self, "_query_for", None) is not self.path:
            raw = self.path.partition("?")[2]
            try:
                self._query_args = (
                    parse_qs(raw, keep_blank_values=True, max_num_fields=MAX_QUERY_FIELDS)
                    if len(raw) <= MAX_QUERY
                    else {}
                )
            except ValueError:
                self._query_args = {}
            self._query_for = self.path
        return self._query_args

    def _query_one(self, name, default="", most=None):
        values = self._query().get(name)
        value = values[0] if values else default
        return value[:most] if most is not None and isinstance(value, str) else value

    def _query_flag(self, name):
        return self._query_one(name) in ("1", "true", "yes", "on")

    def _query_int(self, name, default=0, low=None, high=None):
        try:
            value = int(self._query_one(name, str(default)))
        except (TypeError, ValueError):
            return default
        if low is not None and value < low:
            return default
        if high is not None and value > high:
            return default
        return value

    def _forwarded(self, name, default=""):
        """A header the front sets: read only beside its VIA_SECRET when one is configured. The hub run
        bare has no front, and keeps believing them as it always did."""
        if VIA_SECRET and not getattr(self, "_vouched", False):
            return default
        return self.headers.get(name, default)

    def _client_addr(self):
        """The visitor's address: the front's X-Forwarded-For first entry when it is vouched, else the
        socket's peer. A forwarded value that is not an IP is ignored, never kept as a name."""
        fwd = self._forwarded("X-Forwarded-For")
        if fwd:
            first = fwd.split(",")[0].strip()
            try:
                return str(ipaddress.ip_address(first))
            except ValueError:
                pass
        return self.client_address[0]

    def _hue(self, payload, poster):
        """The colour a post is written in: the page's choice, or for someone logged in with none, their
        account's own."""
        hue = payload.get("hue")
        if hue is None and poster and poster[1]:
            hue = accounts.prefs(poster[0])["hue"]
        return hue

    def _note_account(self):
        """A signed-in visitor's name, as around now: in memory only."""
        token = self._session_token()
        if token:
            me = accounts.session(token)
            if me:
                note_account(me["name"])

    def _account_post(self, payload):
        """/api/account: sign up, log in or out, change a password, set one with a code. A page
        elsewhere can't make these (the header, as /admin's), nor is a password taken over plain
        HTTP when the admin has prevented it."""
        site = self.headers.get("Sec-Fetch-Site")
        origin = self.headers.get("Origin")
        if (
            self.headers.get("X-Irate-Account") != "1"
            or (site and site not in ("same-origin", "none"))
            or (origin and urlparse(origin).netloc != self.headers.get("Host", ""))
            or self._app_origin()
        ):
            self.send_json(
                403,
                refused.say(
                    M(
                        "accounts.cross-site",
                        "Refused. Use the account page of this box.",
                    )
                ),
            )
            return
        action, addr = payload.get("action"), self._client_addr()
        who = device_of(addr) or addr  # the sign-in limits count devices
        if action == "logout":
            me = accounts.session(self._session_token())
            accounts.logout(self._session_token())
            if me and not accounts.has_session(me["name"]):
                NOTEBOOKS.close(me["name"])
            self.send_json(200, {"me": None}, [self._session_cookie("", 0)])
            return
        if (
            action in ("signup", "login", "password", "code")
            and not self._https()
            and accounts.settings()["http"] == "prevented"
        ):
            self.send_json(
                403,
                dict(
                    refused.say(
                        M(
                            "accounts.https-only",
                            "This box accepts passwords only over HTTPS. Open this page with https://.",
                        )
                    ),
                    https=False,
                ),
            )
            return
        try:
            if action == "signup":
                state = accounts.signup(payload.get("name"), payload.get("password"), who)
                if state == "asked":
                    self.send_json(200, {"state": "asked"})
                    return
                action = "login"
            if action == "login":
                token, me = accounts.login(
                    payload.get("name"),
                    payload.get("password"),
                    who,
                    https=self._https(),
                    device=device_of(addr),
                    mark=self._cookie(DEVICE_COOKIE),
                )
                self.send_json(
                    200,
                    {"me": me},
                    [self._session_cookie(token, accounts.SESSION_DAYS * 86400), self._device_cookie(me["name"])],
                )
            elif action == "password":
                accounts.change_password(
                    self._session_token(),
                    payload.get("old"),
                    payload.get("new"),
                    who,
                    https=self._https(),
                )
                self.send_json(200, {"changed": True})
            elif action == "code":
                before = accounts.admin_ready()
                name = accounts.use_code(
                    payload.get("code"),
                    payload.get("password"),
                    who,
                    https=self._https(),
                )
                self._admin_gate_follow(before)
                self.send_json(200, {"name": name})
            elif action == "prefs":
                # A person's own settings: theirs alone, through their own session.
                self.send_json(
                    200,
                    {"prefs": accounts.set_prefs(self._session_token(), payload.get("prefs"))},
                )
            else:
                self.send_json(400, refused.say(UNKNOWN_ACTION))
        except accounts.Wait as exc:
            self.send_json(429, refusal(exc))
        except accounts.AccountError as exc:
            self.send_json(400, refusal(exc))

    def _admin_gate_follow(self, before):
        """The admin accounts changed: if one being able to sign in became true or false, the root helper
        rewrites the admin's gates (no login prompt of the box's own while one can; hub_control admin-gate).
        """
        if accounts.admin_ready() != before:
            control_request({"action": "admin-gate"})

    def _forged(self, path):
        """An /admin POST a page elsewhere could have made: it must carry X-Irate-Admin,
        which a cross-site form cannot send and a cross-site fetch cannot without a preflight
        the hub never answers; and when the browser says where it came from (Origin,
        Sec-Fetch-Site), that must be this host. Browsers send a cached login with a forged
        form, so the login alone does not stop it."""
        if not path.startswith("/admin"):
            return False
        ok = self.headers.get("X-Irate-Admin") == "1"
        site = self.headers.get("Sec-Fetch-Site")
        if site and site not in ("same-origin", "none"):
            ok = False
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host", ""):
            ok = False
        if self._app_origin():
            ok = False
        if not ok:
            self._discard_body()
            self.send_json(
                403,
                refused.say(
                    M(
                        "hub.admin.cross-site",
                        "Refused. An /admin change must come from the /admin page itself.",
                    )
                ),
            )
        return not ok

    # What /admin answers on a box in its first use, to anyone: the set-up page, its request's progress
    # (?id=), and making the first administrator account. Nothing else of /admin: until the box has an owner, the
    # first person on its network would otherwise read and change every setting.
    SETUP_PATHS = frozenset(("/admin/setup",))

    def _admin_locked(self, path):
        """A box in its first use: /admin is the set-up page alone (SETUP_PATHS), to anyone on its network, until the
        owner makes the first administrator account there or at the console (set-admin). The pages send a browser
        there; any other /admin request is refused, read or write. An administrator's session passes: the one
        the set-up page signs in with, before the root helper has ended the first use. The box's own login is never
        set from here (/admin/password: script-login at the console)."""
        if not unclaimed() or not (path == "/admin" or path.startswith("/admin/")):
            return False
        me = None if path == "/admin/password" else accounts.session(self._session_token())
        if path in self.SETUP_PATHS or (me is not None and me.get("role") == "admin"):
            return False
        self._discard_body()
        if self.command == "GET" and (path in ("/admin", "/admin/") or path.endswith(".html")):
            self.send_response(302)
            self.send_header("Location", "/admin/setup")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return True
        self.send_json(403, refused.say(SETUP_FIRST))
        return True

    def _off_hub_name(self):
        """A hotspot guest asking under a name that is not the hub's own (see AP_NET)."""
        net, host = ap_net(), hub_host()
        if not (net and host) or self.headers.get("Host", "").split(":")[0] == host:
            return False
        return self._from_hotspot(net)

    def _from_hotspot(self, net=None):
        net = net or ap_net()
        if not net:
            return False
        try:
            return ipaddress.ip_address(self._client_addr()) in net
        except ValueError:
            return False

    def _send_notes(self):
        """The shared notes (SilverBullet's space) as a zip."""
        self._send_zip(
            STATE_DIR / "notes",
            "notes",
            M(
                "notes.download.none",
                "No notes yet. SilverBullet is not installed, or nobody has written a note.",
            ),
        )

    def _send_zip(self, base, stem, missing):
        """A SilverBullet space as a zip: its pages and attachments, without its own hidden files (a
        dot at any level) and never past a link out of the folder. missing: a message, when there is none.
        """
        if not base.is_dir():
            self.send_json(404, refused.say(missing))
            return
        root = base.resolve()
        with tempfile.SpooledTemporaryFile(max_size=32 << 20) as buf:
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = sorted(
                        d for d in dirnames if not d.startswith(".") and not os.path.islink(os.path.join(dirpath, d))
                    )
                    for name in sorted(filenames):
                        full = Path(dirpath) / name
                        if name.startswith(".") or full.is_symlink() or not full.is_file():
                            continue
                        z.write(full, str(full.relative_to(root)))
            size = buf.tell()
            buf.seek(0)
            name = f"{stem}-{time.strftime('%Y-%m-%d')}.zip"
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", validate.content_disposition(name))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            try:
                shutil.copyfileobj(buf, self.wfile, 1 << 20)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _send_kit(self):
        """The offline kit, streamed (with books it runs to gigabytes)."""
        try:
            kit = json.loads((KITS_DIR / "kit.json").read_text())
            name = kit["name"]
            if not re.fullmatch(r"irate-box-(kit|content)-[A-Za-z0-9._-]{1,120}\.tar", name):
                raise ValueError(name)
            fh = open(KITS_DIR / name, "rb")
        except (OSError, ValueError, KeyError, TypeError):
            self.send_json(
                404,
                refused.say(M("kit.download.none", "No offline kit yet. Make one first.")),
            )
            return
        with fh:
            size = os.fstat(fh.fileno()).st_size
            self.send_response(200)
            self.send_header("Content-Type", "application/x-tar")
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", validate.content_disposition(name))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            try:
                shutil.copyfileobj(fh, self.wfile, 1 << 20)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _send_source(self):
        """The installed code as a tarball, named after its version (/about.html links it)."""
        try:
            data = SOURCE_TARBALL.read_bytes()
        except OSError:
            self.send_json(
                404,
                refused.say(
                    M(
                        "hub.source.none",
                        "No source archive. The installer makes it, and this copy of irate-box was not installed.",
                    )
                ),
            )
            return
        try:  # the name install.sh gave it, the same as on the git server and in the drop
            name = (SOURCE_TARBALL.parent / "name").read_text().strip()
        except OSError:
            name = ""
        if not re.fullmatch(r"irate-box-source-[A-Za-z0-9._-]{1,80}\.tar\.gz", name):
            ver = re.sub(r"[^A-Za-z0-9._-]", "", hub_version().split(" ")[0]) or "unknown"
            name = f"irate-box-source-{ver}.tar.gz"
        self.send_response(200)
        self.send_header("Content-Type", "application/gzip")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", validate.content_disposition(name))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        _REQUEST.handler = self
        try:
            self._get()
        finally:
            _REQUEST.handler = None

    def _get(self):
        note_client(self)
        self._note_account()
        refresh_manifests()
        if self._is_captive_probe() or self._off_hub_name():
            self._redirect_to_hub()
            return

        path = self.path.split("?")[0]
        if path in ("/http-admin-warning", "/http-admin-continue"):
            try:
                nxt = validate.local_path(self._query_one("next", "/", 2048), "The address")
            except validate.Invalid:
                nxt = "/admin/"
            # local_path lets no CR or LF through; made plain beside the header.
            nxt = nxt.replace("\r", "").replace("\n", "")
            if path == "/http-admin-continue":
                self.send_response(303)
                self.send_header("Set-Cookie", "irate_http_ok=1; Path=/; HttpOnly; SameSite=Strict")
                self.send_header("Location", validate.header_value(nxt))
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
            else:
                body = (
                    '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                    '<title>Unencrypted administrator access</title><link rel="stylesheet" href="/palette.css">'
                    "<main><h1>Unencrypted administrator access</h1><p>Other people on this network can read your password "
                    'and change traffic sent over HTTP. Use HTTPS when possible.</p><p><a href="/http-admin-continue?next='
                    + validate.html_text(nxt, quote=True)
                    + '">Continue over HTTP</a></p></main></html>'
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'none'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'",
                )
                self.end_headers()
                self.wfile.write(body)
            return
        if self._admin_refused(path) or self._admin_locked(path):
            return

        if path.startswith("/flasher/") or path == "/flasher":
            self._flasher(path)
            return

        if path in ("/appstore", "/appstore/") or path.startswith("/appstore/"):
            self._appstore(path)
            return

        if path in ("/source", "/source/", "/source/irate-box-source.tar.gz"):
            self._send_source()
            return

        if path in ("/_irate/admin", "/_irate/user"):
            self._irate_check(path)
            return

        if path == "/_irate/notebook":
            # The notebooks' origin asks on every request: whose notebook (a header nginx routes on).
            code, k = NOTEBOOKS.gate(accounts.session(self._session_token()))
            self.send_response(204 if code == 204 else code)
            if k:
                self.send_header("X-Irate-Notebook", validate.header_value(k))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/api/notebook":
            self.send_json(200, NOTEBOOKS.status(accounts.session(self._session_token())))
            return

        if path == "/api/notebook/download":
            me = accounts.session(self._session_token())
            k = notebooks.key(me["name"]) if me else None
            if k is None:
                self.send_json(
                    401,
                    refused.say(
                        M(
                            "notebook.download.sign-in",
                            "Sign in to download your notebook.",
                        )
                    ),
                )
                return
            self._send_zip(
                NOTEBOOKS.folder(k),
                f"notebook-{k}",
                M(
                    "notebook.download.none",
                    "No notebook yet. Open your notebook once first.",
                ),
            )
            return

        if path == "/admin/notebooks":
            self.send_json(200, NOTEBOOKS.view())
            return

        if path == "/api/account":
            # The account page's view: what the admin allows, who this is, and their own settings.
            me = accounts.session(self._session_token())
            self.send_json(
                200,
                dict(
                    accounts.settings(),
                    https=self._https(),
                    me=me,
                    prefs=accounts.prefs(me["name"]) if me else None,
                    names_to=settings_snapshot()["names_to"],
                ),
            )
            return

        if path == "/api/trends":
            # The memory and disk history behind the hub page's box tile: an admin account's session only (a guest,
            # or a user, is refused here, not merely not shown the triangle), and the samples alone, never the processes.
            me = accounts.session(self._session_token()) if self._session_token() else None
            if not me or me.get("role") != "admin":
                self.send_json(
                    403,
                    refused.say(M("hub.trends.admin", "Only administrators can see the trends.")),
                )
                return
            snap = memhistory.snapshot()
            self.send_json(
                200,
                {
                    "now": snap["now"],
                    "every": snap["every"],
                    "samples": snap["samples"],
                },
            )
            return

        if path == "/admin/accounts":
            self.send_json(200, accounts_view())
            return

        if path == "/admin/setup" and "?" in self.path:
            # The first use's request, followed (?id=); without a query, the page itself (below).
            self.send_json(200, setup_status(self._query_one("id", "", 40)))
            return

        if path == "/api/podcasts":
            self.send_json(200, {"episodes": podcast.episodes()})
            return

        if path.startswith("/podcasts/"):
            self._podcast_file(path)
            return

        if store.handle(self, "GET", path, STORE, DROP):
            return

        if path == "/api/addons/origin":
            self._addon_origin()
            return

        if path == "/api/report":
            # The reasons a report may give, for a page with no listing of its own to carry them (the hub bar).
            self.send_json(200, {"reasons": settings_snapshot()["report_reasons"]})
            return

        if path == "/messages":
            now = CLOCK.ticks()
            with lock:
                msgs = live_messages(now)
            hide = hidden_by_reports()
            if hide:
                msgs = [
                    m for m in msgs if f"shoutbox:{int(m.get('created', 0))}:{str(m.get('name', ''))[:40]}" not in hide
                ]
            me = accounts.session(self._session_token())
            msgs = [m for m in msgs if store.can_see(m, me)]
            self.send_json(
                200,
                {
                    "now": now,
                    "ttl": SHOUT_TTL,
                    "messages": msgs,
                    "posting": self._posting_view("shout"),
                    "report_reasons": settings_snapshot()["report_reasons"],
                },
            )
            return

        if path == "/board/threads":
            listing, me = BOARD.list_threads(), accounts.session(self._session_token())
            listing["threads"] = [t for t in listing["threads"] if store.can_see(t, me)]
            self.send_json(200, dict(listing, posting=self._posting_view("board")))
            return

        if path == "/admin/folders":
            self.send_json(200, folders_snapshot())
            return

        if path == "/admin/status-tiles":
            self.send_json(200, status_tiles_snapshot())
            return

        if path == "/admin/signin":
            # What each sign-in level buys (worked out by playing it), and what the adaptive choice does now.
            self.send_json(
                200,
                {"levels": {lv: signin_numbers(lv) for lv in accounts.LADDER}, "adaptive": accounts.adaptive_now()},
            )
            return

        if path == "/admin/queue":
            self.send_json(200, queue_snapshot())
            return

        if path == "/admin/tiles":
            self.send_json(200, tiles_snapshot())
            return

        if path == "/admin/apps":
            # The Apps and Folders groups of /admin: which sections each app owns.
            # switch: whether its access can be set (its page then starts with it).
            seen = seen_only()
            self.send_json(
                200,
                {
                    "apps": [
                        dict(
                            a,
                            switch=a["id"] in access.ROUTED or a["local"],
                            seen=a["id"] in seen,
                        )
                        for a in manifests.admin_apps(MANIFESTS, installed_addons())
                    ]
                },
            )
            return

        if path == "/admin/presets":
            self.send_json(200, _preset_view())
            return

        if path == "/admin/settings":
            self.send_json(200, settings_snapshot())
            return

        if path == "/admin/tailscale":
            self._send_tailscale()
            return

        if path == "/admin/library":
            snap = library_snapshot()
            if self._query_one("books") == "0":
                # The Books page asks for its books a page at a time (/admin/books): leave them out.
                snap["sources"] = [x for x in snap["sources"] if x.get("kind") == "app"]
                snap["status"] = {k: v for k, v in snap["status"].items() if k in {x["name"] for x in snap["sources"]}}
            self.send_json(200, snap)
            return

        if path == "/admin/catalogue":
            # Kiwix's online catalogue, to pick books from (librarian.catalogue_search): online only.
            try:
                self.send_json(
                    200,
                    librarian.catalogue_search(
                        q=self._query_one("q", "", 200),
                        language=self._query_one("language", "", 20),
                        category=self._query_one("category", "", 40),
                        start=self._query_int("start", 0, 0, 1_000_000),
                    ),
                )
            except ValueError:
                self.send_json(400, refused.say(BAD_REQUEST))
            except librarian.LibrarianError as exc:
                self.send_json(
                    502,
                    refused.say(
                        M(
                            "library.catalogue.failed",
                            "The box cannot read the Kiwix catalogue: {reason} The catalogue needs the internet.",
                            reason=getattr(exc, "message", None) or str(exc),
                        )
                    ),
                )
            return

        if path == "/admin/books":
            state = self._query_one("state", "", 20)
            try:
                self.send_json(
                    200,
                    librarian.books_page(
                        q=self._query_one("q", "", 100),
                        language=self._query_one("language", "", 20),
                        state=state if state in librarian.BOOK_STATES else "",
                        kept=self._query_one("kept", "", 100),
                        sort=self._query_one("sort", "title", 20),
                        page=self._query_int("page", 1, 1, 100_000),
                        per_page=self._query_int("per_page", librarian.PER_PAGE, 1, 1000),
                        names_only=self._query_flag("names"),
                    ),
                )
            except ValueError:
                self.send_json(400, refused.say(BAD_REQUEST))
            return

        if path == "/admin/box":
            self.send_json(200, admin_box(bool(self._forwarded("X-Forwarded-For"))))
            return

        if path == "/admin/moderation":
            self.send_json(200, moderation_snapshot())
            return

        if path == "/admin/store":
            self.send_json(200, store_snapshot())
            return

        if path == "/admin/backup":
            self._send_backup(
                with_syncthing=self._query_flag("syncthing"),
                level="settings" if self._query_one("level") == "settings" else "data",
            )
            return

        if path == "/admin/backup/plan":
            self.send_json(200, backup_plan())
            return

        if path == "/admin/update":
            self.send_json(200, update_snapshot())
            return

        if path == "/admin/security":
            self.send_json(200, security_snapshot())
            return

        if path == "/admin/hotspot":
            self.send_json(200, dict(hotspot.snapshot(), share=share_level()))
            return

        if path == "/admin/packages":
            # Packages from their makers, watched (root/pkgwatch.py): what root published, and its answers.
            try:
                pkgs = json.loads((CONTROL_DIR / "pkgwatch.json").read_text())
            except (OSError, ValueError):
                pkgs = {}
            self.send_json(200, {"packages": pkgs, "results": control_results(5)})
            return

        if path == "/admin/network":
            self.send_json(200, network_snapshot())
            return

        if path == "/admin/health":
            self.send_json(200, health_snapshot())
            return

        if path == "/admin/housecall":
            self.send_json(200, housecall_snapshot())
            return

        if path == "/admin/rkboard":
            self.send_json(200, rkboard_snapshot())
            return

        if path == "/admin/rescue-will":
            self.send_json(200, rescue_will_snapshot())
            return

        if path == "/admin/rkboard/backup":
            # The same HTTPS-only rule as the backup that made it: this is the whole flash, keys included.
            if "rk-backup" in transport.HTTPS_ONLY and not self._https():
                self.send_json(403, refused.say(HTTPS_ONLY_SAID))
                return
            name = self._query_one("name", "", 200)
            entry = None
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,190}\.bin", name):
                for item in _read_json(CONTROL_DIR / "rkboard-backups.json", []) or []:
                    if isinstance(item, dict) and item.get("name") == name:
                        entry = item
                        break
            try:
                fh = open(validate.path(name, STATE_DIR / "rk-backups", must_exist=True), "rb") if entry else None
            except (OSError, validate.Invalid):
                fh = None
            if fh is None:
                self.send_json(
                    404, refused.say(M("rkboard.backup.missing", "That saved copy is no longer on the box."))
                )
                return
            with fh:
                size = os.fstat(fh.fileno()).st_size
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", validate.content_disposition(name))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                try:
                    shutil.copyfileobj(fh, self.wfile, 1 << 20)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            return

        if path == "/admin/hardware":
            self.send_json(200, hardware_snapshot())
            return

        if path == "/admin/pins":
            self.send_json(200, pins_snapshot())
            return

        if path == "/admin/addons":
            self.send_json(200, addons_snapshot())
            return

        if path == "/admin/local-addons":
            self.send_json(200, local_addons_snapshot())
            return

        if path == "/admin/kit":
            self.send_json(200, kit_snapshot())
            return

        if path == "/admin/kit/download":
            self._send_kit()
            return

        if path == "/admin/notes/download":
            self._send_notes()
            return

        if path == "/admin/access":
            state = access.read(ACCESS_STATE)
            vis = visibility()
            self.send_json(
                200,
                {
                    "apps": [
                        dict(
                            a,
                            mode=access.mode_of(state, a["id"]),
                            visible=vis.get(a["id"], "auto"),
                        )
                        for a in access.apps(MANIFESTS, installed_addons())
                    ],
                    "pages": {i: vis.get(i, "auto") for i in PAGE_APPS},
                    "seen": {i: vis.get(i, "auto") for i in sorted(seen_only())},
                    "locked_as": locked_as(),
                    "results": control_results(),
                },
            )
            return

        if path == "/admin/usb":
            self.send_json(200, usb_snapshot())
            return

        if path == "/admin/git":
            self.send_json(200, git_snapshot())
            return

        if path == "/admin/ci":
            self.send_json(200, ci.snapshot())
            return

        if path == "/admin/kits":
            from irate_box.library import toolkits

            snap = toolkits.snapshot()
            snap["results"] = [r for r in control_results(20)]
            # What the security doctor flags about a kit's cache, shown before an install
            # (an upgrade is fine unless it is a flagged issue).
            try:
                audit = json.loads((CONTROL_DIR / "security-audit.json").read_text())
                snap["flags"] = {
                    i["about"]["key"]: i["titles"]
                    for i in (audit.get("joint") or {}).get("items", [])
                    if i["about"]["kind"] == "kit"
                }
                snap["flag_details"] = {
                    f["about"]["key"]: f.get("summary") or f.get("detail")
                    for st in audit.get("steps", [])
                    for f in st["findings"]
                    if (f.get("about") or {}).get("kind") == "kit" and f["status"] != "ok"
                }
            except (OSError, ValueError, KeyError, TypeError):
                snap["flags"], snap["flag_details"] = {}, {}
            self.send_json(200, snap)
            return

        if path == "/admin/firmware":
            snap = firmware.snapshot()
            snap.update(running=librarian.is_running(), progress=librarian.progress())
            self.send_json(200, snap)
            return

        if path == "/admin/appstore":
            self.send_json(200, appstore_admin.snapshot())
            return

        if path == "/admin/podcasts":
            snap = podcast.snapshot()
            snap.update(running=librarian.is_running(), progress=librarian.progress())
            self.send_json(200, snap)
            return

        if path == "/admin/librarydrive":
            snap = librarydrive.status()
            snap["drives"] = storage.places().get("drives", [])
            snap["pending"] = _pending_actions("librarydrive")
            snap["results"] = control_results(5)
            self.send_json(200, snap)
            return

        if path == "/admin/factory":
            self.send_json(200, factory.snapshot())
            return

        if path == "/admin/mesh":
            # The decoder bridge: everything it heard, the messages too, and the channels
            # by name (never their keys).
            self.send_json(
                200,
                dict(
                    MESH.heard.view(texts=True),
                    state=MESH.state,
                    error=MESH.error,
                    error_message=MESH.error_message,
                    channels=meshbridge.channels_view(),
                ),
            )
            return

        if path == "/admin/tls":
            # HTTPS: the root helper's copy of what it made (root/tls.py status).
            try:
                st = json.loads((CONTROL_DIR / "tls" / "status.json").read_text())
            except (OSError, ValueError):
                st = {"set_up": False}
            try:
                policy = json.loads((CONTROL_DIR / "security-policy.json").read_text())
            except (OSError, ValueError):
                policy = {"mode": "hub"}
            self.send_json(
                200,
                dict(
                    st,
                    policy=policy,
                    pending=_pending_actions("tls-") + _pending_actions("security-policy"),
                    results=control_results(5),
                ),
            )
            return

        if path == "/admin/factory/targets":
            # A source's refs, and its targets at one (factory.py): read from its local copy.
            try:
                src = factory.source(self._query_one("source", "", 200))
                out = {"source": src["name"], "refs": factory.refs(src)}
                ref = self._query_one("ref", "", 200)
                if ref:
                    out.update(factory.targets(src, ref))
                    out["suggested"] = factory.suggested(out["targets"], factory._flasher_boards())
                self.send_json(200, out)
            except ValueError as exc:
                self.send_json(400, refused.answer(exc))
            return

        if path == "/admin/ci/run":
            view = ci.run_view(self._query_one("run", "", 200), self._query_int("from", 0, 0, 1_000_000_000))
            self.send_json(
                *(
                    (200, view)
                    if view
                    else (
                        404,
                        refused.say(M("ci.run.not-found", "Build not found. It was deleted.")),
                    )
                )
            )
            return

        if path == "/admin/ci/file":
            # A build's log (shown as text) or one of its artifacts (a download, never shown).
            name = self._query_one("name", "", 200)
            f = ci.run_file(self._query_one("run", "", 200), name)
            if not f:
                self.send_json(
                    404,
                    refused.say(
                        M(
                            "ci.file.not-found",
                            "File not found. The build was deleted, or it did not make this file.",
                        )
                    ),
                )
                return
            try:
                f = validate.path(f, ci.RUNS, "The build file", must_exist=True)
            except ValueError:
                self.send_json(
                    404,
                    refused.say(
                        M("ci.file.not-found", "File not found. The build was deleted, or it did not make this file.")
                    ),
                )
                return
            body = f.read_bytes()
            self.send_response(200)
            if name == "log.txt":
                self.send_header("Content-Type", "text/plain; charset=utf-8")
            else:
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", validate.content_disposition(name))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        admin_page = False
        if path in ("/admin", "/admin/"):
            path = "/admin.html"
            admin_page = not unclaimed()
        elif path == "/admin/setup":
            # The first use's page: making the admin account; after it, /admin.
            if not unclaimed():
                self.send_response(302)
                self.send_header("Location", "/admin/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            path = "/admin-setup.html"
        elif path == "/admin/factory.html":
            # The Firmware Factory's own page: behind /admin's login, as /admin is.
            path = "/admin-factory.html"
        elif path == "/admin/git.html":
            # Git's Builds on its own page (ci.py, the build cache): behind /admin's login too.
            path = "/admin-git.html"
        elif path == "/admin/mesh.html":
            # Mesh's Heard, the messages' texts too (as the Factory's page): behind /admin's login.
            path = "/admin-mesh.html"
        elif path == "/admin/rockchip.html":
            # Rockchip boards (apps.d/57-rockchip.json): behind /admin's login, as the Factory's page.
            path = "/admin-rockchip.html"
        elif path == "/admin/rk-cards.html":
            # Cards in a reader: a board tool that is not Rockchip-only, on its own page behind /admin's login.
            path = "/admin-rk-cards.html"
        elif path == "/admin/rk-setup.html":
            # New boards: a board tool that is not Rockchip-only, on its own page behind /admin's login.
            path = "/admin-rk-setup.html"
        elif path == "/admin/pins.html":
            # The GPIO pin map (root/pinmap.py): a page in /admin, with its sidebar, for old links.
            self.send_response(302)
            self.send_header("Location", "/admin/#pins")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/api/guest-net":
            # What the sheet shows a guest: whether the owner shares the connection, at what level,
            # and whether this device is out. (root/share.py; the home page's banner, home.js.)
            level, addr = share_level(), self._client_addr()
            self.send_json(
                200,
                {
                    "level": level,
                    "here": on_hotspot(addr),
                    "out": level == "open" or let_out(addr),
                    "signed_in": bool(self._signed_in()),
                    "hours": SHARE_HOURS,
                },
            )
            return

        if path == "/api/captive":
            # RFC 8908's captive-portal API, named by the hotspot's DHCP (option 114, RFC 8910):
            # tells a phone outright that this network has a sign-in page and where, so it need
            # not guess from probes. Captive unless the owner shares the connection and this device
            # is let out (or everyone is: "open"); root/share.py.
            level, addr = share_level(), self._client_addr()
            out = level == "open" or (level in SHARE_LET_OUT and let_out(addr))
            body = json.dumps({"captive": not out, "user-portal-url": HUB_URL if HUB_HOST else "/"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/captive+json")
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/menus.json":
            # The list pages, for the hub bar's ↑ (app.js): {id: {title, href}}, public ones only.
            hidden = hidden_apps(self._viewer())
            self.send_json(
                200,
                {
                    i: {"title": mm["menu"]["title"], "href": mm["tile"]["href"]}
                    for i, mm in manifests.menus(MANIFESTS).items()
                    if i not in hidden
                },
            )
            return

        if path == "/internal/git-access":
            # nginx's auth_request for a push or fetch (gitrepos.decide): 204 if no login is needed
            # or the request's own credentials are an account's that may; 403 if only the box's own
            # login will do (nginx then asks for it). Anything on loopback may ask what a guest may
            # do; an account's answer needs its password.
            mode = access.mode_of(access.read(ACCESS_STATE), "git")
            addr = self._client_addr()
            account = accounts.check_basic(self.headers.get("Authorization", ""), device_of(addr) or addr)
            ok = gitrepos.decide(
                self.headers.get("X-Original-URI", ""),
                self.headers.get("X-Original-Method", "GET"),
                mode,
                account,
            )
            if self._query_one("soft") == "1":
                # Caddy's git routes (no satisfy any): always 204, saying "ok" when the box's own login
                # isn't needed, and the account's name for the push hook's REMOTE_USER (nginx passes
                # $remote_user). Credentials that aren't an account's (the box's own) aren't
                # vouched for here: Caddy's login checks them, so a wrong password isn't let through.
                # Both always sent, empty for nothing: Caddy 2.6's copy_headers otherwise sets the
                # placeholder's own text ({http.reverse_proxy.header.…}) on the request.
                vouched = ok and (account is not None or not self.headers.get("Authorization"))
                self.send_response(204)
                self.send_header("X-Irate-Session", "ok" if vouched else "")
                self.send_header(
                    "X-Irate-User",
                    validate.header_value(account["name"]) if vouched and account is not None else "",
                )
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_empty(204 if ok else 403)
            return

        if path == "/mesh.json":
            # The mesh heard through the box's broker (meshbridge.py): nodes and traffic, never the
            # messages; only while the MQTT app is public (/admin → Access).
            if access.mode_of(access.read(ACCESS_STATE), "mqtt") != "public":
                self.send_json(404, refused.say(NOT_SHOWN))
                return
            self.send_json(200, dict(MESH.heard.view(texts=False), state=MESH.state))
            return

        if path in ("/certificate", "/certificate.json", "/certificate/ca.crt"):
            # HTTPS: the box's CA for guests to install, and what the page says of it.
            # Public: only the CA's public certificate and facts about it, never a key.
            if path == "/certificate":
                self.send_response(302)
                self.send_header("Location", "/certificate.html")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            try:
                st = json.loads((CONTROL_DIR / "tls" / "status.json").read_text())
            except (OSError, ValueError):
                st = {"set_up": False}
            if path == "/certificate.json":
                cert = st.get("cert") or {}
                self.send_json(
                    200,
                    {
                        "set_up": bool(st.get("set_up")),
                        "on": bool(st.get("on")),
                        "port": (st.get("ports") or {}).get("main", 443),
                        "fingerprint": (st.get("ca") or {}).get("fingerprint"),
                        "names": cert.get("names", []),
                        "addresses": cert.get("addresses", []),
                        "expires": cert.get("expires"),
                    },
                )
                return
            try:
                body = (CONTROL_DIR / "tls" / "ca.crt").read_bytes()
            except OSError:
                self.send_json(
                    404,
                    refused.say(
                        M(
                            "tls.ca.none",
                            "No certificate yet. The administrator has not set up HTTPS.",
                        )
                    ),
                )
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/x-x509-ca-cert")
            self.send_header("Content-Disposition", 'attachment; filename="irate-box-ca.crt"')
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path in ("/factory.json", "/factory/file"):
            # The Firmware Factory's tile (factory.py public_view): only while the owner shows it,
            # and only its downloadable files (ESP32 images and zips, UF2s), never logs or sources.
            if not settings_snapshot()["factory_tile"]:
                self.send_json(404, refused.say(NOT_SHOWN))
                return
            if path == "/factory.json":
                show_releases = access.mode_of(access.read(ACCESS_STATE), "flasher") == "public"
                self.send_json(200, factory.public_view(releases=show_releases))
                return
            name = self._query_one("name", "", 200)
            f = factory.public_file(self._query_one("run", "", 200), name)
            if not f:
                self.send_json(
                    404,
                    refused.say(
                        M(
                            "factory.file.not-found",
                            "File not found. The firmware was unpublished.",
                        )
                    ),
                )
                return
            try:
                f = validate.path(f, ci.RUNS, "The firmware file", must_exist=True)
            except ValueError:
                self.send_json(
                    404, refused.say(M("factory.file.not-found", "File not found. The firmware was unpublished."))
                )
                return
            body = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", validate.content_disposition(name))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path in PICTURE_URLS:
            name = PICTURE_URLS[path]
            try:
                body = PICTURES[name]["file"].read_bytes()
            except OSError:
                body = b""
            kind = picture_kind(name, body)
            if not kind:
                self.send_empty(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", len(body))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/layout.css":
            # The owner's page widths for every page: public, tiny, read after style.css.
            # No file of that name in web/, so both web servers hand it to the hub.
            with _settings_lock:
                cur = dict(_settings)
            body = (
                ":root { --page-width: %drem; --shout-width: %drem; --board-width: %drem; --emoji-set: %s; }\n"
                "body.admin { --page-width: %drem; }\n"
                % (
                    cur["page_width"],
                    cur["shout_width"],
                    cur["board_width"],
                    cur["emoji_set"],
                    cur["admin_width"],
                )
            )
            # An uploaded favicon (Appearance) over the pages' own emoji icons: themes.js reads this and swaps it in.
            fav = picture_mtime("favicon")
            if fav:
                body += ':root { --favicon: "%d"; }\n' % int(fav)
            if not cur["krab_art"]:
                body += (
                    ".admin-art, .art-loop { display: none !important; }\n"
                    '[data-art]:not([data-art=""]) { padding-bottom: 0 !important; }\n'
                )
            if cur["accent"]:
                # The main themes only (light, dark, or as the device): another theme keeps its colours.
                body += (
                    'html:root:not([data-palette]):not([data-theme]), html:root:not([data-palette])[data-theme="light"], '
                    'html:root:not([data-palette])[data-theme="dark"] '
                    "{ --accent: %s; --accent-ink: %s; }\n" % (cur["accent"], accent_ink(cur["accent"]))
                )
            body += palette_css(cur["palette"])  # after the one accent: a mode's own accent wins over it
            body = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8")
            self.send_header("Content-Length", len(body))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/status":
            self.send_json(200, self._status())
            return

        tid = thread_id(path)
        if tid is not None:
            result = BOARD.get_thread(tid)
            if result is None:
                self.send_json(404, refused.say(NO_THREAD))
            else:
                me = accounts.session(self._session_token())
                if result["thread"]["posts"] and not store.can_see(result["thread"]["posts"][0], me):
                    self.send_json(404, refused.say(NO_THREAD))
                    return
                result = dict(
                    result,
                    thread=dict(
                        result["thread"],
                        posts=[p for p in result["thread"]["posts"] if store.can_see(p, me)],
                    ),
                )
                hide = hidden_by_reports()
                if hide:
                    t = dict(result["thread"])
                    t["posts"] = [
                        (
                            p
                            if f"board:{t['id']}:{int(p.get('created', 0))}" not in hide
                            else dict(
                                p,
                                text="(hidden while an administrator reviews a report)",
                                hidden=True,
                            )
                        )
                        for p in t["posts"]
                    ]
                    result = dict(result, thread=t)
                self.send_json(
                    200,
                    dict(
                        result,
                        posting=self._posting_view("board"),
                        report_reasons=settings_snapshot()["report_reasons"],
                    ),
                )
            return

        if path in MENU_REDIRECTS:
            self.send_response(302)
            self.send_header("Location", MENU_REDIRECTS[path])
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path in MENU_PAGES and not (
            MENU_PAGES[path].get("local") and MENU_PAGES[path]["id"] in hidden_apps(self._viewer())
        ):
            body = menu_page(MENU_PAGES[path], self._viewer())
            self.send_response(200)
            self.send_header("Content-Type", MIME[".html"])
            self.send_header("Content-Length", len(body))
            self.end_headers()
            self.wfile.write(body)
            return

        if path in ("/", "/index.html"):
            body = home_page(self._viewer())
            self.send_response(200)
            self.send_header("Content-Type", MIME[".html"])
            self.send_header("Content-Length", len(body))
            # Its header buttons follow who is signed in: never a copy from before signing in or out.
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)
            return
        file_path = STATIC / path.lstrip("/")

        if not file_path.resolve().is_relative_to(STATIC.resolve()):
            self.send_empty(403)
            return

        if file_path.is_file():
            body = file_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", MIME.get(file_path.suffix, "application/octet-stream"))
            if admin_page:  # only the admin reaches /admin: the home page may show them the admin's tiles
                self.send_header(
                    "Set-Cookie",
                    f"{ADMIN_SEEN_COOKIE}={admin_seen_value()}; Path=/; Max-Age={ADMIN_SEEN_HOURS * 3600}; "
                    "HttpOnly; SameSite=Strict" + ("; Secure" if self._https() else ""),
                )
            self.send_header("Content-Length", len(body))
            self.end_headers()
            self.wfile.write(body)
        else:
            self._not_found()

    def _not_found(self):
        """A 404 for an address the hub does not have. A browser asking for a page (Accept: text/html) gets the box's
        not-found page, the confused krab; a script's request (fetch's */*), nothing, as before."""
        body = None
        if "text/html" in self.headers.get("Accept", ""):
            try:
                body = (STATIC / "not-found.html").read_bytes()
            except OSError:
                body = None
        if body is None:
            self.send_empty(404)
            return
        self.send_response(404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _rk_upload(self):
        """One staged bootloader file, streamed from the page: checked there, staged by root after its sha256."""
        from irate_box.hub import rkusb

        if "rk-bundle-stage" in transport.HTTPS_ONLY and not self._https():
            self.close_connection = True
            self.send_json(403, refused.say(HTTPS_ONLY_SAID))
            return
        bundle = self.headers.get("X-Rk-Bundle", "")
        name = self.headers.get("X-Rk-File", "")
        meta = next((b for b in rkusb.bootloaders() if b.get("id") == bundle), None)
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", bundle)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}", name)
            or not meta
            or not any(f.get("name") == name for f in meta.get("files") or [])
        ):
            self._discard_body()
            self.send_json(400, refused.say(BAD_REQUEST))
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_UPLOAD:
            self.close_connection = True
            self.send_json(
                413,
                refused.say(
                    M(
                        "hub.request.large",
                        "Request too large. The hub reads at most {kb} KB.",
                        kb=MAX_UPLOAD >> 10,
                    )
                ),
            )
            return
        folder = STATE_DIR / "rk-upload"
        try:
            folder.mkdir(mode=0o750, parents=True, exist_ok=True)
            temp = f"{int(time.time())}-{os.urandom(8).hex()}.part"
            path = folder / temp
            remaining = length
            with path.open("wb") as fh:
                while remaining:
                    chunk = self.rfile.read(min(remaining, 1 << 20))
                    if not chunk:
                        raise OSError("short body")
                    fh.write(chunk)
                    remaining -= len(chunk)
            os.chmod(path, 0o644)
        except OSError:
            self.close_connection = True
            try:
                path.unlink(missing_ok=True)
            except (OSError, UnboundLocalError):
                pass
            self.send_json(400, refused.say(BAD_REQUEST))
            return
        self.send_json(
            202, {"id": control_request({"action": "rk-bundle-stage", "bundle": bundle, "name": name, "temp": temp})}
        )

    def _read_payload(self):
        """The request's JSON, or None. Larger than MAX_JSON is not read at all: the
        caller answers 413 and the drain reads it away or closes the connection."""
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            return None
        if length > MAX_JSON:
            self._too_large = True
            return None
        if length < 0:
            return None  # read(-1) would wait for the client to close; parse_request closes after the answer
        try:
            return json.loads(self.rfile.read(length))
        except (ValueError, RecursionError):  # RecursionError: JSON nested deeper than Python recurses
            return None

    def do_POST(self):
        _REQUEST.handler = self
        try:
            self._post()
        except NeedsHTTPS:
            self.send_json(403, refused.say(HTTPS_ONLY_SAID))
        finally:
            _REQUEST.handler = None

    def _post(self):
        note_client(self)
        self._note_account()
        refresh_manifests()
        path = self.path.split("?")[0]
        if not path.startswith("/_irate/") and self._cross_site(path):
            return

        # Delegated before the body is read: the store takes raw bytes, and the
        # Excalidraw frontend sends no Content-Type for JSON to be parsed from.
        if store.handle(self, "POST", path, STORE, DROP):
            return

        if path in ("/_irate/admin", "/_irate/user"):
            # The front's checks, whatever the method: never a body to read.
            self._irate_check(path)
            return

        if self._admin_refused(path) or self._forged(path) or self._admin_locked(path):
            return
        if path == "/admin/rkboard/upload":
            self._rk_upload()
            return
        self._too_large = False
        payload = self._read_payload()
        if not isinstance(payload, dict):  # None, or a JSON array or string
            if self._too_large:
                self.send_json(
                    413,
                    refused.say(
                        M(
                            "hub.request.large",
                            "Request too large. The hub reads at most {kb} KB.",
                            kb=MAX_JSON >> 10,
                        )
                    ),
                )
                return
            self.send_json(400, refused.say(BAD_REQUEST))
            return

        if path == "/api/podcasts":
            try:
                podcast.set_episode(
                    str(payload.get("feed") or ""),
                    str(payload.get("id") or ""),
                    starred=payload.get("starred"),
                    played=payload.get("played"),
                )
            except librarian.LibrarianError as exc:
                self.send_json(404, refused.answer(exc))
                return
            self.send_json(200, {"ok": True})
            return

        if path == "/api/account":
            self._account_post(payload)
            return

        if path == "/api/notebook":
            # Open (start) this login's own notebook; only from the hub's own pages, as /api/account.
            site = self.headers.get("Sec-Fetch-Site")
            if self.headers.get("X-Irate-Account") != "1" or (site and site not in ("same-origin", "none")):
                self.send_json(403, refused.say(CROSS_SITE))
                return
            me = accounts.session(self._session_token())
            if payload.get("action") == "close":
                if me:
                    NOTEBOOKS.close(me["name"])
                self.send_json(200, NOTEBOOKS.status(me))
            else:
                self.send_json(200, NOTEBOOKS.open(me))
            return

        if path == "/admin/accounts":
            # Accounts (accounts.py): the sign-up level and the HTTP stance; accept, disable,
            # enable, delete, the role; a new account or a reset, each with a one-time code.
            action = payload.get("action")
            before = accounts.admin_ready()
            if unclaimed() and (action == "admin" or (action == "make" and payload.get("role") == "admin")):
                # The first admin is the first use's: made on the set-up page (HTTPS, or HTTP by choice) or at the console.
                self.send_json(403, refused.say(SETUP_FIRST))
                return
            try:
                keep = not admin_login_on()
                if action == "admin-login":
                    # The box's own login: its reach (off, from the box itself, from the network too), the admin's choice;
                    # root's (the web server's login files), checked there too. "on" as before.
                    reach = payload.get("reach")
                    if reach is not None and reach not in ("off", "local", "network"):
                        self.send_json(400, refused.say(BAD_REQUEST))
                        return
                    req = (
                        {"action": "admin-login", "reach": reach}
                        if reach is not None
                        else {"action": "admin-login", "on": payload.get("on") is True}
                    )
                    self.send_json(202, {"id": control_request(req)})
                    return
                if action == "settings":
                    out = {
                        "settings": accounts.set_settings(payload.get("signup"), payload.get("http"), keep_admin=keep)
                    }
                elif action == "make":
                    out = {"code": accounts.make(payload.get("name"), payload.get("role", "user"))}
                elif action == "reset":
                    out = {"code": accounts.reset(payload.get("name"))}
                else:
                    accounts.change(payload.get("name"), action, keep_admin=keep)
                    out = {}
            except accounts.AccountError as exc:
                self.send_json(400, refusal(exc))
                return
            self._admin_gate_follow(before)
            self.send_json(200, dict(out, **accounts_view()))
            return

        if path == "/admin/setup":
            pw, name = payload.get("password"), payload.get("name")
            if not unclaimed():
                self.send_json(
                    403,
                    refused.say(
                        M("setup.done", "This box is already set up. Sign in to change its accounts or passwords.")
                    ),
                )
            elif not setup_code.verify(str(payload.get("code") or "")):
                time.sleep(1.2)
                self.send_json(
                    403,
                    refused.say(
                        M(
                            "setup.code",
                            "The setup code is not right. It is printed at the end of the install, or run: "
                            "sudo /opt/irate-box/irate-box hub_control setup-code",
                        )
                    ),
                )
            elif not self._https() and payload.get("over_http") is not True:
                # The first password over plain HTTP only when the owner chooses it, having been told.
                self.send_json(
                    403,
                    dict(
                        refused.say(
                            M(
                                "setup.http",
                                "Over plain HTTP, others on the network can read the password. "
                                "Use HTTPS or the console, or select the option to set it over HTTP.",
                            )
                        ),
                        https=False,
                    ),
                )
            elif not isinstance(pw, str) or not (MIN_PASSWORD <= len(pw) <= 128) or "\n" in pw:
                self.send_json(400, refused.say(password_length()))
            elif name is None:
                # A script's first use (no name): the box's own login, as before.
                self.send_json(
                    202,
                    {"id": control_request({"action": "password", "password": pw, "setup": True})},
                )
            else:
                # The owner's first use: their admin account, signed in at once. The box's own login goes
                # off (no password made for scripts: script-login at the console makes one).
                try:
                    token, _me = accounts.claim_admin(name, pw, self._who(), device=device_of(self._client_addr()))
                except accounts.Wait as exc:
                    self.send_json(429, refusal(exc))
                    return
                except accounts.AccountError as exc:
                    self.send_json(400, refusal(exc))
                    return
                rid = control_request({"action": "claim"})
                control_request({"action": "admin-gate"})
                self.send_json(
                    202,
                    {"id": rid},
                    [self._session_cookie(token, accounts.SESSION_DAYS * 86400)],
                )
            return

        if path == "/admin/presets":
            action = payload.get("action")
            if action == "preview":
                try:
                    self.send_json(
                        200,
                        preset_preview(str(payload.get("purpose") or ""), str(payload.get("durability") or "")),
                    )
                except ValueError as exc:
                    self.send_json(400, refused.say(M("preset.unknown-name", "{why}.", why=str(exc))))
                return
            if action == "apply":
                try:
                    self.send_json(
                        202,
                        apply_preset(str(payload.get("purpose") or ""), str(payload.get("durability") or "")),
                    )
                except ValueError as exc:
                    self.send_json(400, refused.say(M("preset.unknown-name", "{why}.", why=str(exc))))
                return
            if action == "undo":
                try:
                    self.send_json(202, preset_undo())
                except ValueError as exc:
                    self.send_json(400, refused.say(M("preset.none", "{why}.", why=str(exc))))
                return
            self.send_json(400, refused.say(UNKNOWN_ACTION))
            return

        if path == "/admin/settings":
            if payload.get("setup_done") is True:
                why = setup_blocked()
                if why:
                    self.send_json(409, refused.say(why))
                    return
            for key in ("paste_ttl_hours", "notepad_tile"):
                if key in payload and not valid_setting(key, payload.get(key)):
                    self.send_json(
                        400,
                        refused.say(
                            M(
                                "settings.value.invalid",
                                "Invalid setting value. Enter a value in the range shown.",
                            )
                        ),
                    )
                    return
            with _settings_lock:
                was_counting = _settings.get("visitor_counts")
                for key in DEFAULT_SETTINGS:
                    if valid_setting(key, payload.get(key)):
                        _settings[key] = payload[key]
                current = dict(_settings)
                save_settings(current)
                apply_settings(current)
                if current["visitor_counts"] != was_counting or not VISITORS_WANT.exists():
                    write_visitors_want(current["visitor_counts"])
            self.send_json(200, current)
            return

        if path == "/admin/picture":
            name = payload.get("which")
            if name not in PICTURES:
                self.send_json(400, refused.say(BAD_REQUEST))
                return
            pic = PICTURES[name]
            if payload.get("remove") is True:
                pic["file"].unlink(missing_ok=True)
                self.send_json(200, {name: False})
                return
            try:
                data = base64.b64decode(payload.get("data") or "", validate=True)
            except (binascii.Error, TypeError, ValueError):
                data = b""
            if not data or len(data) > pic["max"] or not picture_kind(name, data):
                self.send_json(
                    400,
                    refused.say(
                        M(
                            "hub.picture.favicon",
                            "Select a PNG or .ico file of at most {kb} KB.",
                            kb=pic["max"] >> 10,
                        )
                        if name == "favicon"
                        else M(
                            "hub.picture.art",
                            "Select a PNG, JPEG or WebP picture of at most {kb} KB.",
                            kb=pic["max"] >> 10,
                        )
                    ),
                )
                return
            tmp = pic["file"].with_name(pic["file"].name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, pic["file"])
            self.send_json(200, {name: True})
            return

        if path == "/admin/tailscale":
            mode, hours = payload.get("mode"), payload.get("hours")
            if mode not in ("off", "on", "timed") or (
                mode == "timed" and not (type(hours) is int and 1 <= hours <= TAILSCALE_MAX_HOURS)
            ):  # not bool
                self.send_json(
                    400,
                    refused.say(
                        M(
                            "tailscale.hours",
                            "Select off, on, or on for 1 to {max} hours.",
                            max=TAILSCALE_MAX_HOURS,
                        )
                    ),
                )
                return
            write_tailscale_want(mode, hours)
            self._send_tailscale()
            return

        if path == "/admin/library":
            self.send_json(*library_action(payload))
            return

        if path == "/admin/control":
            unit, op = payload.get("unit"), payload.get("op")
            if op not in CONTROL_OPS.get(unit, []):
                self.send_json(
                    400,
                    refused.say(
                        M(
                            "hub.control.not-offered",
                            "The hub does not offer {op} for {unit}.",
                            op=str(op),
                            unit=str(unit),
                        )
                    ),
                )
                return
            self.send_json(
                202,
                {"id": control_request({"action": "service", "unit": unit, "op": op})},
            )
            return

        if path == "/admin/password":
            pw = payload.get("password")
            if not self._https():
                self.send_json(
                    403,
                    dict(
                        refused.say(
                            M(
                                "hub.password.https",
                                "An administrator password can change only over HTTPS or at the console over SSH.",
                            )
                        ),
                        https=False,
                    ),
                )
                return
            if not isinstance(pw, str) or not (MIN_PASSWORD <= len(pw) <= 128) or "\n" in pw:
                self.send_json(400, refused.say(password_length()))
                return
            self.send_json(202, {"id": control_request({"action": "password", "password": pw})})
            return

        if path == "/admin/moderation":
            self.send_json(*moderation_action(payload))
            return

        if path == "/admin/update" and payload.get("action") == "signing":
            # How far an update must be vouched for (root/signing.py): root checks and keeps it.
            level, signers = payload.get("level"), payload.get("signers", "")
            if level not in ("off", "github", "tags") or not isinstance(signers, str) or len(signers) > 20000:
                self.send_json(
                    400,
                    refused.say(
                        M(
                            "update.signing.invalid",
                            "Invalid signing settings. Select a level, and enter the signers as allowed_signers lines.",
                        )
                    ),
                )
                return
            self.send_json(
                202,
                {"id": control_request({"action": "update-signing", "level": level, "signers": signers})},
            )
            return

        if path == "/admin/update" and payload.get("action") == "security-changes":
            toggles = payload.get("toggles")
            if not isinstance(toggles, dict):
                self.send_json(400, refused.say(UNKNOWN_ACTION))
                return
            request = {
                "action": "security-changes",
                "toggles": {str(k)[:40]: str(v)[:20] for k, v in list(toggles.items())[:12]},
            }
            if isinstance(payload.get("console_only"), bool):
                request["console_only"] = payload["console_only"]
            self.send_json(202, {"id": control_request(request)})
            return

        if path == "/admin/update":
            action = UPDATE_ACTIONS.get(payload.get("action"))
            if not action:
                self.send_json(400, refused.say(UNKNOWN_ACTION))
                return
            request = {"action": action}
            if action == "update-reach":
                if payload.get("endpoint") not in ("download", "install"):
                    self.send_json(400, refused.say(UNKNOWN_ACTION))
                    return
                request.update(endpoint=payload["endpoint"], candidate=payload.get("candidate"))
            if action == "update-approve-security" and payload.get("action") == "approve-install":
                request.update(install=True)
            if action == "security-fix" and str(payload.get("action", "")).startswith(("os-", "board-")):
                request.update(choice=str(payload["action"]))
            if action in ("update-poll-target", "update-set-source"):
                request.update(repo=str(payload.get("repo") or "")[:300])
            if action == "update-set-source":
                request.update(
                    branch=str(payload.get("branch") or "")[:100],
                    confirmed=payload.get("confirmed") is True,
                    trust_owner=payload.get("trust_owner") is True,
                )
            self.send_json(202, {"id": control_request(request)})
            return

        if path == "/admin/store":
            self.send_json(*store_action(payload))
            return

        if path == "/admin/pastebin/clear":
            if not self._https():
                self.send_json(403, refused.say(HTTPS_ONLY_SAID))
                return
            self.send_json(200, {"removed": STORE.clear_pastes()})
            return

        if path == "/admin/git":
            self.send_json(*git_action(payload))
            return

        if path == "/admin/firmware":
            self.send_json(*firmware_action(payload))
            return

        if path == "/admin/appstore":
            self.send_json(*appstore_action(payload))
            return

        if path == "/admin/podcasts":
            self.send_json(*podcast_action(payload))
            return

        if path == "/admin/queue":
            self.send_json(*queue_action(payload))
            return

        if path == "/admin/librarydrive":
            action = payload.get("action")
            if action == "choose":
                kinds = payload.get("kinds") if isinstance(payload.get("kinds"), dict) else {}
                rid = control_request(
                    {
                        "action": "library-drive",
                        "uuid": str(payload.get("uuid") or "")[:64],
                        "kinds": {
                            k: kinds.get(k) if kinds.get(k) in ("card", "drive") else "card" for k in librarydrive.KINDS
                        },
                    }
                )
                self.send_json(202, {"id": rid})
                return
            if action == "eject":
                self.send_json(202, {"id": control_request({"action": "library-drive-eject"})})
                return
            self.send_json(400, refused.say(UNKNOWN_ACTION))
            return

        if path == "/admin/mesh":
            action = payload.get("action")
            try:
                if action == "add-channel":
                    meshbridge.add_channel(payload.get("name"), payload.get("key"))
                elif action == "remove-channel":
                    meshbridge.remove_channel(str(payload.get("name", "")))
                else:
                    raise refused.Refused(UNKNOWN_ACTION)
            except ValueError as exc:
                self.send_json(400, refused.answer(exc))
                return
            self.send_json(200, {"channels": meshbridge.channels_view()})
            return

        if path == "/admin/tls":
            action = payload.get("action")
            if action == "policy":
                if (
                    unclaimed()
                    or payload.get("mode") not in ("hub", "console")
                    or (payload["mode"] == "console" and payload.get("confirmed") is not True)
                ):
                    self.send_json(
                        400,
                        refused.say(
                            M(
                                "policy.request.invalid",
                                "Claim the box and confirm the security policy choice first.",
                            )
                        ),
                    )
                    return
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "security-policy",
                                "mode": payload["mode"],
                                "confirmed": payload.get("confirmed") is True,
                            }
                        )
                    },
                )
                return
            if action == "settings":
                transport, admin_http = payload.get("transport"), payload.get("admin_http")
                if transport not in (
                    "http",
                    "both",
                    "discovery",
                    "https",
                ) or admin_http not in ("allow", "warning", "block"):
                    self.send_json(400, refused.say(BAD_REQUEST))
                    return
                if (transport in ("discovery", "https") or admin_http == "block") and self.headers.get(
                    "X-Forwarded-Proto"
                ) != "https":
                    self.send_json(
                        409,
                        refused.say(
                            M(
                                "tls.settings.http",
                                "Open /admin over HTTPS first. These settings cannot be enabled from an HTTP session.",
                            )
                        ),
                    )
                    return
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "tls-settings",
                                "transport": transport,
                                "admin_http": admin_http,
                            }
                        )
                    },
                )
                return
            if action in ("on", "off"):
                self.send_json(
                    202,
                    {"id": control_request({"action": "tls-switch", "on": action == "on"})},
                )
                return
            if action == "import":
                # The owner's own certificate and key, staged for the root helper (hub-only, 0600),
                # which checks and installs them and removes these copies.
                chain, key = payload.get("chain"), payload.get("key")
                if (
                    not isinstance(chain, str)
                    or not isinstance(key, str)
                    or len(chain) > 64 << 10
                    or len(key) > 16 << 10
                ):
                    self.send_json(
                        400,
                        refused.say(
                            M(
                                "tls.import.invalid",
                                "Paste the certificate chain and the key, each as PEM text.",
                            )
                        ),
                    )
                    return
                staged = STATE_DIR / "tls-import"
                staged.mkdir(mode=0o700, exist_ok=True)
                for name, text in (("chain.pem", chain), ("key.pem", key)):
                    f = staged / name
                    f.unlink(missing_ok=True)
                    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w") as fh:
                        fh.write(text)
                self.send_json(202, {"id": control_request({"action": "tls-import"})})
                return
            if action == "box":
                self.send_json(202, {"id": control_request({"action": "tls-box"})})
                return
            if action == "admin-only":
                on = payload.get("on") is True
                # Only from a page that came over HTTPS: proof the owner's device trusts the box,
                # so turning it on can't lock them out of /admin.
                if on and self.headers.get("X-Forwarded-Proto") != "https":
                    self.send_json(
                        409,
                        refused.say(
                            M(
                                "tls.admin-only.http",
                                "Open /admin over HTTPS first (https://<this box>/admin/). Then make it HTTPS only. "
                                "Otherwise you can lose access to /admin.",
                            )
                        ),
                    )
                    return
                self.send_json(202, {"id": control_request({"action": "tls-admin-only", "on": on})})
                return
            if action not in ("make", "renew"):
                self.send_json(400, refused.say(UNKNOWN_ACTION))
                return
            self.send_json(
                202,
                {
                    "id": control_request(
                        {
                            "action": f"tls-{action}",
                            "again": payload.get("again") is True,
                        }
                    )
                },
            )
            return

        if path == "/admin/factory":
            # The Firmware Factory's queue (factory.py): queue targets, cancel or move one up, pause.
            action = payload.get("action")
            try:
                if action == "queue":
                    out = factory.queue(
                        str(payload.get("source", "")),
                        str(payload.get("ref", "")),
                        payload.get("targets"),
                    )
                    self.send_json(202, dict(out, snapshot=factory.snapshot()))
                    return
                if action in ("tools", "offline"):
                    out = factory.queue_tools(
                        str(payload.get("source", "")),
                        str(payload.get("ref", "")),
                        str(payload.get("family", "")),
                        offline=action == "offline",
                        env=str(payload.get("env") or "") or None,
                    )
                    self.send_json(202, dict(out, snapshot=factory.snapshot()))
                    return
                if action == "prove":
                    from irate_box.hub import proving

                    out = proving.prove_now(
                        str(payload.get("family") or "") or None, str(payload.get("tag") or "") or None
                    )
                    self.send_json(202, dict(out, snapshot=factory.snapshot()))
                    return
                if action == "prove-check":
                    from irate_box.hub import proving

                    found = proving.check_now(log=lambda *_: None)
                    self.send_json(200, {"tooling": found, "snapshot": factory.snapshot()})
                    return
                if action == "again":
                    factory.again(str(payload.get("run", "")))
                elif action == "publish":
                    factory.publish(str(payload.get("run", "")))
                elif action == "unpublish":
                    factory.unpublish(str(payload.get("version", "")), str(payload.get("env", "")))
                elif action in ("cancel", "up"):
                    (factory.cancel if action == "cancel" else factory.move_up)(str(payload.get("id", "")))
                elif action in ("pause", "resume"):
                    factory.pause(action == "pause")
                else:
                    raise refused.Refused(UNKNOWN_ACTION)
            except ValueError as exc:
                self.send_json(400, refused.answer(exc))
                return
            self.send_json(200, factory.snapshot())
            return

        if path == "/admin/ci":
            # Build now, keep or delete a run, how many runs to keep (ci.py).
            action = payload.get("action")
            try:
                if action == "build":
                    name = str(payload.get("repo", ""))
                    if not gitrepos.NAME_RE.fullmatch(name):
                        raise refused.Refused(
                            M(
                                "ci.repo.invalid",
                                "Invalid repository name. Select a private repository.",
                            )
                        )
                    branch = payload.get("branch")
                    out = ci.queue_build(
                        confine.under(gitrepos.ROOT, "private", f"{name}.git"),
                        str(branch) if branch else None,
                    )
                    self.send_json(202, dict(out, queued=True, snapshot=ci.snapshot()))
                elif action in ("keep", "unkeep", "delete"):
                    ci.queue_run_change(str(payload.get("run", "")), action)
                    self.send_json(202, {"queued": True})
                elif action == "settings":
                    keep = payload.get("keep_runs")
                    if type(keep) is not int or not 1 <= keep <= 50:
                        raise refused.Refused(
                            M(
                                "ci.keep.range",
                                "Enter a number of builds to keep from 1 to 50.",
                            )
                        )
                    ci.SETTINGS.parent.mkdir(parents=True, exist_ok=True)
                    ci.SETTINGS.write_text(json.dumps({"keep_runs": keep}))
                    self.send_json(200, ci.snapshot())
                else:
                    raise refused.Refused(UNKNOWN_ACTION)
            except ValueError as exc:
                self.send_json(400, refused.answer(exc))
            return

        if path == "/admin/kits":
            from irate_box.library import toolkits

            try:
                rid = toolkits.action(payload)
            except librarian.LibrarianError as exc:
                self.send_json(*_busy_or(400, exc))
                return
            snap = toolkits.snapshot()
            if rid:
                snap["id"] = rid
            self.send_json(202 if rid else 200, snap)
            return

        if path == "/admin/usb":
            action, device = payload.get("action"), str(payload.get("device", ""))
            if action == "scan":
                self.send_json(202, {"id": control_request({"action": "usb-scan"})})
            elif action == "filesystems" and payload.get("level") in ("common", "linux", "all"):
                # Which filesystems root mounts from USB drives (root/usbstick.py LEVELS): the administrator's.
                self.send_json(202, {"id": control_request({"action": "usb-filesystems", "level": payload["level"]})})
            elif action == "import" and USB_DEVICE_RE.fullmatch(device) and isinstance(payload.get("file"), str):
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "usb-import",
                                "device": device,
                                "file": payload["file"][:512],
                            }
                        )
                    },
                )
            elif action == "export" and USB_DEVICE_RE.fullmatch(device) and isinstance(payload.get("book"), str):
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "usb-export",
                                "device": device,
                                "book": payload["book"][:64],
                            }
                        )
                    },
                )
            elif (
                action in ("kit-import", "kit-export")
                and USB_DEVICE_RE.fullmatch(device)
                and isinstance(payload.get("kit"), str)
            ):
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": f"usb-{action}",
                                "device": device,
                                "kit": payload["kit"][:32],
                                # The owner's approval to import a release the clock cannot date; root checks
                                # the security policy before taking it.
                                **({"freshness": "unknown-time"} if payload.get("freshness") == "unknown-time" else {}),
                            }
                        )
                    },
                )
            elif (
                action == "export-many"
                and USB_DEVICE_RE.fullmatch(device)
                and _str_list(payload.get("books"))
                and _str_list(payload.get("kits"))
                and _str_list(payload.get("repos", []))
                and payload.get("state", "none") in ("none", "settings", "data")
            ):
                # A content export without the hub program: the layout the other box's USB imports read.
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "usb-export-many",
                                "device": device,
                                "books": payload["books"][:200],
                                "kits": payload["kits"][:50],
                                "repos": payload.get("repos", [])[:200],
                                "state": payload.get("state", "none"),
                            }
                        )
                    },
                )
            elif action == "image" and USB_DEVICE_RE.fullmatch(device):
                self.send_json(
                    202,
                    {"id": control_request({"action": "backup-image", "device": device})},
                )
            else:
                self.send_json(400, refused.say(BAD_REQUEST))
            return

        if path == "/admin/kit":
            books, budget = payload.get("books", False), payload.get("budget_mb")
            if (
                payload.get("action") == "make"
                and (type(books) is bool or _str_list(books))
                and _str_list(payload.get("kits", []))
                and _str_list(payload.get("repos", []))
                and payload.get("state", "none") in ("none", "settings", "data")
                and (budget is None or (type(budget) is int and budget > 0))
            ):
                # A new box's kit with what the owner chose; root checks each again (kit_choices). Kept, so Refresh and
                # the schedule (kitauto) make the same kit again.
                req = {
                    "action": ("offline-kit" if payload.get("hub", True) is not False else "content-export"),
                    "books": books,
                    "kits": payload.get("kits", []),
                    "repos": payload.get("repos", []),
                    "state": payload.get("state", "none"),
                    "budget_mb": budget,
                }
                kitauto.remember(STATE_DIR, req)
                self.send_json(202, {"id": control_request(req)})
            elif payload.get("action") == "refresh":
                req = kitauto.load(STATE_DIR)["request"]
                if not req:
                    self.send_json(
                        400,
                        refused.say(
                            M(
                                "kit.refresh.none",
                                "No export was made yet. Create an export first.",
                            )
                        ),
                    )
                else:
                    self.send_json(202, {"id": control_request(req)})
            elif payload.get("action") == "schedule" and payload.get("when") in kitauto.WHEN:
                kitauto.set_when(STATE_DIR, payload["when"])
                self.send_json(200, kit_snapshot())
            else:
                self.send_json(400, refused.say(BAD_REQUEST))
            return

        if path == "/admin/tiles":
            # The apps row's order: a list of its tiles' ids, the rest after them as before.
            data, ids = payload.get("state"), {i for i, _, _ in app_tiles()}
            size = data.get("size", {}) if isinstance(data, dict) else None
            icon = data.get("icon", {}) if isinstance(data, dict) else None
            if (
                not isinstance(data, dict)
                or not isinstance(data.get("order", []), list)
                or not set(data.get("order", [])) <= ids
                or not isinstance(size, dict)
                or not set(size) <= ids
                or not set(size.values()) <= set(SIZES)
                or not isinstance(icon, dict)
                or not set(icon) <= ids
                or not all(valid_icon(v) for v in icon.values())
            ):
                self.send_json(
                    400,
                    refused.say(
                        M(
                            "tiles.invalid",
                            "Invalid tile arrangement. An icon is an emoji, or up to four letters and digits.",
                        )
                    ),
                )
                return
            durable.write_checked(
                TILES_FILE,
                json.dumps(
                    {
                        "order": list(dict.fromkeys(data.get("order", []))),
                        "size": size,
                        "icon": icon,
                    }
                ),
            )
            self.send_json(200, tiles_snapshot())
            return

        if path == "/admin/status-tiles":
            # The box row's arrangement: its tiles only, each part a list of their ids.
            data, ids = payload.get("state"), {i for i, _ in box_tiles()}
            size = data.get("size", {}) if isinstance(data, dict) else None
            if (
                not isinstance(data, dict)
                or not all(
                    isinstance(data.get(k, []), list) and set(data.get(k, [])) <= ids
                    for k in ("order", "hidden", "double")
                )
                or not isinstance(size, dict)
                or not set(size) <= ids
                or not set(size.values()) <= set(SIZES)
                or not isinstance(data.get("seen_by", {}), dict)
                or not set(data.get("seen_by", {})) <= ids
                or not set(data.get("seen_by", {}).values()) <= {"guests", *TILE_SEEN_BY}
            ):
                self.send_json(400, refused.say(BAD_REQUEST))
                return
            out = {k: list(dict.fromkeys(data.get(k, []))) for k in ("order", "hidden")}
            out["size"] = _sizes(data)  # an older page's "double" list, read as wide
            out["seen_by"] = {k: v for k, v in data.get("seen_by", {}).items() if v in TILE_SEEN_BY}
            durable.write_checked(STATUS_TILES_FILE, json.dumps(out))
            self.send_json(200, status_tiles_snapshot())
            return

        if path == "/admin/folders":
            # The folders' arrangement: the whole of folders.json, checked, at once.
            data = valid_folders(payload.get("state"))
            if data is None:
                self.send_json(400, refused.say(BAD_REQUEST))
                return
            save_folders(data)
            self.send_json(200, folders_snapshot())
            return

        if path == "/admin/visibility" and "locked" in payload:
            # What its tile does for one who sees it but may not open it.
            app, how = str(payload.get("app", "")), payload.get("locked")
            if app not in _switched() or how not in LOCKED_AS:
                self.send_json(400, refused.say(BAD_REQUEST))
                return
            data = locked_as()
            if how == "signin":
                data.pop(app, None)
            else:
                data[app] = how
            save_locked_as(data)
            self.send_json(200, {"locked_as": data})
            return

        if path == "/admin/visibility":
            # Who sees an app's tile: the hub's own, at once; no root, no web server change.
            app, v = str(payload.get("app", "")), payload.get("visible")
            if (app not in _switched() and app not in PAGE_APPS and app not in seen_only()) or v not in VISIBLE:
                self.send_json(400, refused.say(BAD_REQUEST))
                return
            data = visibility()
            if v == "auto":
                data.pop(app, None)
            else:
                data[app] = v
            save_visibility(data)
            self.send_json(200, {"visibility": data})
            return

        if path == "/admin/access":
            app, mode = str(payload.get("app", "")), payload.get("mode")
            if (
                (app not in access.ROUTED and not any(m.get("local") and m["id"] == app for m in MANIFESTS))
                or mode not in access.MODES
                or (mode == "users" and not access.users_allowed(app))
            ):
                self.send_json(
                    400,
                    refused.say(
                        M(
                            "access.invalid",
                            "This app does not offer this access. Reload the page and try again.",
                        )
                    ),
                )
            else:
                self.send_json(
                    202,
                    {"id": control_request({"action": "access", "app": app, "mode": mode})},
                )
            return

        if path == "/admin/local-addons":
            # A local add-on's files are served on the hub's own origin: only an administrator on HTTPS adds one.
            if request_over() == "http":
                raise NeedsHTTPS("local-addons")
            code, body = local_addons_action(payload)
            self.send_json(code, body)
            return

        if path == "/admin/addons":
            aid = str(payload.get("addon", ""))
            switch = payload.get("switch")
            if (
                isinstance(switch, list)
                and len(switch) == 2
                and all(
                    isinstance(x, str) and ADDON_ID_RE.fullmatch(x) and x in manifests.addons(MANIFESTS) for x in switch
                )
            ):
                self.send_json(
                    202,
                    {"id": control_request({"action": "addon-switch", "addon": switch[1], "replace": switch[0]})},
                )
            elif (
                not ADDON_ID_RE.fullmatch(aid)
                or aid not in manifests.addons(MANIFESTS)
                or type(payload.get("on")) is not bool
            ):
                self.send_json(400, refused.say(BAD_REQUEST))
            else:
                self.send_json(
                    202,
                    {"id": control_request({"action": "addon", "addon": aid, "on": payload["on"]})},
                )
            return

        if path == "/admin/hardware":
            act = payload.get("action")
            if act == "status":
                self.send_json(202, {"id": control_request({"action": "hw-status"})})
            elif act == "set" and HEALTH_CHOICES_RE.fullmatch(str(payload.get("choice", ""))):
                self.send_json(
                    202,
                    {"id": control_request({"action": "hw-set", "choice": payload["choice"]})},
                )
            else:
                self.send_json(400, refused.say(UNKNOWN_ACTION))
            return

        if path == "/admin/pins":
            act = payload.get("action")
            pin = payload.get("pin")
            mode = payload.get("mode")
            bias = payload.get("bias", "none")
            value = payload.get("value")
            level = (mode == "in" and value is None) or (mode == "out" and type(value) is int and value in (0, 1))
            if act == "pins":
                self.send_json(202, {"id": control_request({"action": "pins"})})
            elif (
                act == "pins-gpio"
                and type(pin) is int
                and mode in ("in", "out")
                and bias in ("none", "up", "down")
                and level
            ):
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {"action": "pins-gpio", "pin": pin, "mode": mode, "bias": bias, "value": value}
                        )
                    },
                )
            elif (
                act == "pins-hog"
                and type(pin) is int
                and (
                    payload.get("remove") is True
                    or (mode in ("in", "out") and bias in ("none", "up", "down") and level)
                )
            ):
                body = {"action": "pins-hog", "pin": pin}
                if payload.get("remove") is True:
                    body["remove"] = True
                else:
                    body.update(mode=mode, bias=bias, value=value)
                self.send_json(202, {"id": control_request(body)})
            elif act == "pins-overlay" and type(payload.get("on")) is bool:
                self.send_json(202, {"id": control_request({"action": "pins-overlay", "on": payload["on"]})})
            elif act == "pins-display" and type(payload.get("on")) is bool:
                self.send_json(202, {"id": control_request({"action": "pins-display", "on": payload["on"]})})
            elif act == "pins-test":
                self.send_json(202, {"id": control_request({"action": "pins-test"})})
            elif act == "mui-status":
                self.send_json(202, {"id": control_request({"action": "mui", "do": "status"})})
            elif act == "mui-activate" and isinstance(payload.get("selection"), dict):
                self.send_json(
                    202,
                    {"id": control_request({"action": "mui", "do": "activate", "selection": payload["selection"]})},
                )
            elif act == "mui-deactivate":
                self.send_json(202, {"id": control_request({"action": "mui", "do": "deactivate"})})
            elif act == "mui-restart":
                self.send_json(202, {"id": control_request({"action": "mui-restart"})})
            else:
                self.send_json(400, refused.say(UNKNOWN_ACTION))
            return

        if path == "/admin/rescue-will":
            act = payload.get("action")
            if act == "save" and isinstance(payload.get("will"), dict) and len(json.dumps(payload["will"])) < 65536:
                self.send_json(202, {"id": control_request({"action": "will-save", "will": payload["will"]})})
            elif act == "push" and payload.get("confirm") == "WRITE WILL":
                self.send_json(202, {"id": control_request({"action": "will-push", "confirm": "WRITE WILL"})})
            else:
                self.send_json(400, refused.say(UNKNOWN_ACTION))
            return

        if path == "/admin/rkboard":
            act, loader = payload.get("action"), payload.get("loader")
            if act == "env-show":
                self.send_json(202, {"id": control_request({"action": "rk-env-show"})})
            elif (
                act == "boot-confirm"
                and payload.get("confirm") == "CONFIRM"
                and (payload.get("card_confirms") is None or type(payload.get("card_confirms")) is bool)
            ):
                req = {"action": "rk-boot-confirm", "confirm": "CONFIRM"}
                if "card_confirms" in payload:
                    req["card_confirms"] = payload["card_confirms"]
                self.send_json(202, {"id": control_request(req)})
            elif act == "restart-rescue" and isinstance(payload.get("confirm"), str) and len(payload["confirm"]) <= 16:
                self.send_json(
                    202,
                    {"id": control_request({"action": "restart-rescue", "confirm": payload["confirm"]})},
                )
            elif act == "loader":
                self.send_json(202, {"id": control_request({"action": "rk-loader"})})
            elif act == "own-serial" and isinstance(payload.get("on"), bool):
                self.send_json(202, {"id": control_request({"action": "rk-own-serial", "on": payload["on"]})})
            elif act == "read" and (
                loader is None or (isinstance(loader, str) and re.fullmatch(r"[a-z0-9]{1,16}", loader))
            ):
                self.send_json(202, {"id": control_request({"action": "rk-read", "loader": loader})})
            elif act == "backup" and (
                loader is None or (isinstance(loader, str) and re.fullmatch(r"[a-z0-9]{1,16}", loader))
            ):
                self.send_json(202, {"id": control_request({"action": "rk-backup", "loader": loader})})
            elif act == "backup-keep" and isinstance(payload.get("keep"), int) and 1 <= payload["keep"] <= 20:
                self.send_json(202, {"id": control_request({"action": "rk-backup-keep", "keep": payload["keep"]})})
            elif (
                act == "backup-delete"
                and isinstance(payload.get("name"), str)
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,190}\.bin", payload["name"])
            ):
                self.send_json(202, {"id": control_request({"action": "rk-backup-delete", "name": payload["name"]})})
            elif (
                act == "backup-restore"
                and isinstance(payload.get("name"), str)
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,190}\.bin", payload["name"])
                and (loader is None or (isinstance(loader, str) and re.fullmatch(r"[a-z0-9]{1,16}", loader)))
                and (
                    payload.get("confirm") is None
                    or (
                        isinstance(payload.get("confirm"), str)
                        and re.fullmatch(r"[A-Za-z0-9,_-]{0,64}", payload["confirm"])
                    )
                )
            ):
                req = {
                    "action": "rk-backup-restore",
                    "name": payload["name"],
                    "loader": loader,
                    "confirm": payload.get("confirm"),
                }
                self.send_json(202, {"id": control_request(req)})
            elif (
                act == "erase"
                and (loader is None or (isinstance(loader, str) and re.fullmatch(r"[a-z0-9]{1,16}", loader)))
                and (
                    payload.get("confirm") is None
                    or (
                        isinstance(payload.get("confirm"), str)
                        and re.fullmatch(r"[A-Za-z0-9,_-]{0,64}", payload["confirm"])
                    )
                )
            ):
                req = {"action": "rk-erase", "loader": loader, "confirm": payload.get("confirm")}
                self.send_json(202, {"id": control_request(req)})
            elif (
                act == "install"
                and isinstance(payload.get("bootloader"), str)
                and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", payload["bootloader"])
                and (loader is None or (isinstance(loader, str) and re.fullmatch(r"[a-z0-9]{1,16}", loader)))
                and (
                    payload.get("confirm") is None
                    or (
                        isinstance(payload.get("confirm"), str)
                        and re.fullmatch(r"[A-Za-z0-9,_-]{0,64}", payload["confirm"])
                    )
                )
                and (
                    payload.get("rescue") is None
                    or (
                        isinstance(payload.get("rescue"), dict)
                        and isinstance(payload["rescue"].get("image"), str)
                        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.img(?:\.xz)?", payload["rescue"]["image"])
                        and isinstance(payload["rescue"].get("sha256"), str)
                        and re.fullmatch(r"[0-9a-fA-F]{64}", payload["rescue"]["sha256"])
                        and isinstance(payload["rescue"].get("card"), str)
                        and re.fullmatch(r"sd[a-z]{1,2}", payload["rescue"]["card"])
                        and isinstance(payload["rescue"].get("size"), int)
                        and isinstance(payload["rescue"].get("serial"), str)
                        and len(payload["rescue"]["serial"]) < 128
                    )
                )
            ):
                req = {
                    "action": "rk-install",
                    "bootloader": payload["bootloader"],
                    "loader": loader,
                    "confirm": payload.get("confirm"),
                }
                if payload.get("rescue") is not None:
                    rescue = dict(payload["rescue"])
                    rescue["sha256"] = rescue["sha256"].lower()
                    req["rescue"] = rescue
                self.send_json(202, {"id": control_request(req)})
            elif (
                act == "write"
                and (loader is None or (isinstance(loader, str) and re.fullmatch(r"[a-z0-9]{1,16}", loader)))
                and isinstance(payload.get("image"), str)
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.img(?:\.xz)?", payload["image"])
                and isinstance(payload.get("sha256"), str)
                and re.fullmatch(r"[0-9a-fA-F]{64}", payload["sha256"])
            ):
                req = {
                    "action": "rk-write",
                    "image": payload["image"],
                    "sha256": payload["sha256"].lower(),
                    "loader": loader,
                }
                self.send_json(202, {"id": control_request(req)})
            elif (
                act == "setup"
                and payload.get("route") in ("serial", "card", "hotspot", "ssh")
                and isinstance(payload.get("choices"), dict)
                and len(json.dumps(payload["choices"])) < 8192
                and (
                    payload.get("route") != "serial"
                    or (
                        isinstance(payload.get("console"), str)
                        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:+-]{0,127}", payload["console"])
                    )
                )
                and (
                    payload.get("route") != "card"
                    or (
                        isinstance(payload.get("card"), str)
                        and re.fullmatch(r"sd[a-z]{1,2}", payload["card"])
                        and isinstance(payload.get("size"), int)
                        and isinstance(payload.get("serial"), str)
                        and len(payload["serial"]) < 128
                    )
                )
                and (
                    payload.get("route") != "hotspot"
                    or (isinstance(payload.get("hotspot"), str) and len(payload["hotspot"]) <= 128)
                )
                and (
                    payload.get("route") != "ssh"
                    or (
                        isinstance(payload.get("address"), str)
                        and re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", payload["address"])
                    )
                )
            ):
                # Every value is checked again by the root helper (rksetup.problem), which reads this box's own WiFi
                # password itself where it is to be sent.
                route = payload["route"]
                if route == "serial":
                    req = {"action": "rk-serial-setup", "console": payload["console"], "choices": payload["choices"]}
                elif route == "card":
                    req = {
                        "action": "rk-card-setup",
                        "card": payload["card"],
                        "size": payload["size"],
                        "serial": payload["serial"],
                        "choices": payload["choices"],
                    }
                elif route == "hotspot":
                    req = {"action": "rk-hotspot-setup", "hotspot": payload["hotspot"], "choices": payload["choices"]}
                else:
                    req = {"action": "rk-ssh-setup", "address": payload["address"], "choices": payload["choices"]}
                self.send_json(202, {"id": control_request(req)})
            elif (
                act == "finish"
                and isinstance(payload.get("address"), str)
                and re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", payload["address"])
                and isinstance(payload.get("choices"), dict)
                and len(json.dumps(payload["choices"])) < 8192
            ):
                req = {"action": "rk-finish", "address": payload["address"], "choices": payload["choices"]}
                self.send_json(202, {"id": control_request(req)})
            elif (
                act == "board-install"
                and isinstance(payload.get("address"), str)
                and re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", payload["address"])
            ):
                req = {"action": "board-install", "address": payload["address"]}
                self.send_json(202, {"id": control_request(req)})
            elif (
                act in ("card-check", "card-genuine", "card-flash")
                and isinstance(payload.get("card"), str)
                and re.fullmatch(r"sd[a-z]{1,2}", payload["card"])
                and isinstance(payload.get("size"), int)
                and isinstance(payload.get("serial"), str)
                and len(payload["serial"]) < 128
                and (
                    act != "card-flash"
                    or (
                        isinstance(payload.get("image"), str)
                        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.img(?:\.xz)?", payload["image"])
                        and isinstance(payload.get("sha256"), str)
                        and re.fullmatch(r"[0-9a-fA-F]{64}", payload["sha256"])
                    )
                )
            ):
                req = {
                    "action": f"rk-{act}",
                    "card": payload["card"],
                    "size": payload["size"],
                    "serial": payload["serial"],
                }
                if act == "card-flash":
                    req.update(image=payload["image"], sha256=payload["sha256"].lower())
                self.send_json(202, {"id": control_request(req)})
            elif (
                act == "secret"
                and isinstance(payload.get("id"), str)
                and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", payload["id"])
            ):
                # The passwords made for a board: given once, then gone (the root helper's rk-secrets/<id>.json). The
                # file is found among those there, never by a path made from the request.
                got = None
                try:
                    secret = next(
                        (f for f in (CONTROL_DIR / "rk-secrets").glob("*.json") if f.stem == payload["id"]), None
                    )
                    if secret is not None and secret.is_file() and not secret.is_symlink():
                        got = json.loads(secret.read_text())
                        secret.unlink()
                except (OSError, ValueError):
                    got = None
                self.send_json(200, {"secret": got})
            else:
                self.send_json(400, refused.say(BAD_REQUEST))
            return

        if path == "/admin/health":
            if payload.get("action") == "scan":
                self.send_json(202, {"id": control_request({"action": "health-scan"})})
            elif payload.get("action") == "fix" and HEALTH_CHOICES_RE.fullmatch(str(payload.get("choice", ""))):
                self.send_json(
                    202,
                    {"id": control_request({"action": "health-fix", "choice": payload["choice"]})},
                )
            elif payload.get("action") in ("accept", "unaccept"):
                # The owner's own: a review finding looked at and left as it is (or taken back). The hub's file; no root.
                try:
                    data = health_accept(
                        payload.get("key"),
                        payload.get("title"),
                        payload["action"] == "accept",
                    )
                except ValueError as exc:
                    self.send_json(400, refused.answer(exc))
                    return
                self.send_json(
                    200,
                    refused.done(
                        ACCEPTED if payload["action"] == "accept" else REOPENED,
                        accepted=data,
                    ),
                )
            else:
                self.send_json(400, refused.say(UNKNOWN_ACTION))
            return

        if path == "/admin/housecall" and payload.get("action") == "stop":
            self.send_json(202, {"id": control_request({"action": "housecall-stop"})})
            return

        if path == "/admin/housecall" and payload.get("action") == "pair":
            try:
                port = int(payload.get("port") or 22)
            except (TypeError, ValueError):
                port = 0
            self.send_json(
                202,
                {
                    "id": control_request(
                        {
                            "action": "housecall-pair",
                            "name": str(payload.get("name") or ""),
                            "host": str(payload.get("host") or ""),
                            "user": str(payload.get("user") or "root"),
                            "port": port,
                        }
                    )
                },
            )
            return

        if path == "/admin/housecall" and payload.get("action") == "unpair":
            name = str(payload.get("name") or "").strip()
            if not name or "\0" in name or len(name) > 64:
                self.send_json(400, refused.say(M("hub.housecall.peer", "Select a paired box.")))
            else:
                self.send_json(202, {"id": control_request({"action": "housecall-unpair", "name": name})})
            return

        if path == "/admin/housecall" and payload.get("action") == "restore":
            path_arg = str(payload.get("path") or "")
            kind = str(payload.get("kind") or "")
            if not path_arg or "\0" in path_arg or len(path_arg) > 4096:
                self.send_json(
                    400, refused.say(M("hub.housecall.restore-path", "Select a damaged file from the last report."))
                )
            elif kind not in ("", "copy", "git", "package"):
                self.send_json(400, refused.say(M("hub.housecall.restore-kind", "Select how the file comes back.")))
            else:
                self.send_json(
                    202,
                    {"id": control_request({"action": "housecall-restore", "path": path_arg, "kind": kind})},
                )
            return

        if path == "/admin/housecall":
            target = payload.get("target")
            path_arg = str(payload.get("path") or "")
            reference = str(payload.get("reference") or "")
            image_first = str(payload.get("image_first") or "")
            manifest = str(payload.get("manifest") or "")
            if target not in ("image", "device", "root", "this-card", "card", "peer"):
                self.send_json(400, refused.say(UNKNOWN_ACTION))
            elif target not in ("this-card", "card") and (not path_arg or "\0" in path_arg or len(path_arg) > 4096):
                self.send_json(400, refused.say(M("hub.housecall.path", "Give the path the doctor examines.")))
            elif len(reference) > 4096 or "\0" in reference:
                self.send_json(
                    400, refused.say(M("hub.housecall.reference", "The reference file's path is not valid."))
                )
            elif len(manifest) > 4096 or "\0" in manifest:
                self.send_json(400, refused.say(M("hub.housecall.manifest", "The manifest's path is not valid.")))
            elif image_first and (target != "device" or "\0" in image_first or len(image_first) > 4096):
                self.send_json(
                    400,
                    refused.say(
                        M("hub.housecall.image-first", "Give the image's path, and only for a card in a reader.")
                    ),
                )
            else:
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "housecall-scan",
                                "target": target,
                                "path": path_arg,
                                "reference": reference,
                                "manifest": manifest,
                                "image_first": image_first,
                                "on_own_card": payload.get("on_own_card") is True,
                                "dpkg": payload.get("dpkg") is True,
                                "git_tree": payload.get("git_tree") is True,
                            }
                        )
                    },
                )
            return

        if path == "/admin/network":
            act = payload.get("action")
            if act == "scan" and (payload.get("iface") in (None, "") or IFACE_NAME_RE.fullmatch(str(payload["iface"]))):
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "net-scan",
                                "iface": payload.get("iface") or None,
                                "rescan": payload.get("rescan") is True,
                            }
                        )
                    },
                )
            elif act == "settings":
                try:
                    settings = uplink.validate(payload.get("settings"))
                except (ValueError, TypeError) as exc:
                    self.send_json(400, refused.answer(exc))
                    return
                settings.pop("hold_until", None)
                self.send_json(
                    202,
                    {"id": control_request({"action": "uplink-set", "settings": settings})},
                )
            elif act == "do" and payload.get("step") in uplink.STEPS:
                self.send_json(
                    202,
                    {"id": control_request({"action": "uplink-do", "step": payload["step"]})},
                )
            elif act == "hold" and type(payload.get("minutes")) is int and 0 <= payload["minutes"] <= 1440:
                self.send_json(
                    202,
                    {"id": control_request({"action": "uplink-hold", "minutes": payload["minutes"]})},
                )
            elif (
                act == "country"
                and isinstance(payload.get("country"), str)
                and re.fullmatch(r"[A-Z]{2}", payload["country"])
            ):
                # The WiFi country (the root helper checks it against the ISO list).
                self.send_json(
                    202,
                    {"id": control_request({"action": "wifi-country", "country": payload["country"]})},
                )
            elif (
                act == "hostname"
                and isinstance(payload.get("hostname"), str)
                and re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", payload["hostname"])
            ):
                # The box's name on its networks (the root helper's box-hostname).
                self.send_json(
                    202,
                    {"id": control_request({"action": "box-hostname", "hostname": payload["hostname"]})},
                )
            elif act == "profile" and type(payload.get("on")) is bool:
                self.send_json(
                    202,
                    {"id": control_request({"action": "uplink-profile", "on": payload["on"]})},
                )
            elif (
                act == "handover"
                and isinstance(payload.get("name"), str)
                and re.fullmatch(r"[A-Za-z0-9_.@+-]{1,128}\.yaml", payload["name"])
                and type(payload.get("undo", False)) is bool
            ):
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "nm-handover",
                                "name": payload["name"],
                                "undo": payload.get("undo", False),
                            }
                        )
                    },
                )
            elif act == "defaults" and isinstance(payload.get("changes"), dict):
                from irate_box.hub import nmconf

                iface = payload.get("iface")
                try:
                    changes = nmconf.validate(payload["changes"], iface)
                except ValueError as exc:
                    self.send_json(400, refused.answer(exc))
                    return
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "nm-defaults",
                                "iface": iface,
                                "changes": {k: ("default" if v is None else v) for k, v in changes.items()},
                            }
                        )
                    },
                )
            elif (
                act == "radiotest"
                and payload.get("exp") in ("follows-roam", "radio-reset", "driver-reset")
                and IFACE_NAME_RE.fullmatch(str(payload.get("iface") or ""))
            ):
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "radio-test",
                                "iface": payload["iface"],
                                "exp": payload["exp"],
                            }
                        )
                    },
                )
            elif act == "wifisync" and payload.get("do") in ("off", "on", "undo"):
                self.send_json(
                    202,
                    {"id": control_request({"action": "wifisync", "do": payload["do"]})},
                )
            elif (
                act == "otherap"
                and isinstance(payload.get("uuid"), str)
                and payload.get("do") in ("remove", "leave", "undo", "forget")
                and re.fullmatch(
                    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                    payload["uuid"],
                )
            ):
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "other-ap",
                                "uuid": payload["uuid"],
                                "do": payload["do"],
                            }
                        )
                    },
                )
            elif (
                act == "connection"
                and isinstance(payload.get("uuid"), str)
                and re.fullmatch(
                    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                    payload["uuid"],
                )
                and (
                    payload.get("undo") is True
                    or (
                        isinstance(payload.get("changes"), dict)
                        and payload["changes"]
                        and all(isinstance(k, str) and isinstance(v, str) for k, v in payload["changes"].items())
                    )
                )
            ):
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "nm-connection",
                                "uuid": payload["uuid"],
                                "changes": payload.get("changes") or {},
                                "undo": payload.get("undo") is True,
                            }
                        )
                    },
                )
            elif (
                act == "join"
                and isinstance(payload.get("ssid"), str)
                and payload.get("security") in ("wpa-psk", "sae", "open")
                and isinstance(payload.get("psk", ""), str)
                and type(payload.get("hidden", False)) is bool
                and type(payload.get("now", False)) is bool
            ):
                # A network for the box to join: checked again by root (wifijoin.validate); the password
                # goes only into the request file (0600, the hub's) and NetworkManager's keyfile (root's).
                self.send_json(
                    202,
                    {
                        "id": control_request(
                            {
                                "action": "wifi-join",
                                "ssid": payload["ssid"],
                                "security": payload["security"],
                                "psk": payload.get("psk", ""),
                                "hidden": payload.get("hidden", False),
                                "now": payload.get("now", False),
                            }
                        )
                    },
                )
            elif act == "forget" and isinstance(payload.get("uuid"), str):
                self.send_json(
                    202,
                    {"id": control_request({"action": "wifi-forget", "uuid": payload["uuid"]})},
                )
            else:
                self.send_json(400, refused.say(BAD_REQUEST))
            return

        if path == "/admin/packages":
            # Root checks each of these again (pkgwatch.py); here only their shapes.
            act, pkg = payload.get("action"), payload.get("package")
            if (
                not isinstance(pkg, str)
                or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", pkg)
                and not (act == "check" and pkg == "")
            ):
                self.send_json(400, refused.say(BAD_REQUEST))
                return
            if act == "check":
                req = {"action": "pkg-check", **({"package": pkg} if pkg else {})}
            elif act == "fetch" and pkg:
                req = {"action": "pkg-fetch", "package": pkg}
            elif (
                act == "install"
                and isinstance(payload.get("version"), str)
                and re.fullmatch(r"[A-Za-z0-9.+~:-]{1,100}", payload["version"])
            ):
                req = {
                    "action": "pkg-install",
                    "package": pkg,
                    "version": payload["version"],
                }
            elif act == "rollback":
                req = {"action": "pkg-rollback", "package": pkg}
            elif (
                act == "settings"
                and payload.get("channel") in ("beta", "alpha", "daily")
                and payload.get("mode") in ("flag", "watch", "auto", "aged")
                and payload.get("days") in (1, 3, 7, 14, 30)
                and not isinstance(payload.get("days"), bool)
                and payload.get("every", 24) in (0, 6, 24, 168)
                and not isinstance(payload.get("every"), bool)
            ):
                req = {
                    "action": "pkg-settings",
                    "package": pkg,
                    "channel": payload["channel"],
                    "mode": payload["mode"],
                    "days": payload["days"],
                    "every": payload.get("every", 24),
                }
            else:
                self.send_json(400, refused.say(BAD_REQUEST))
                return
            self.send_json(202, {"id": control_request(req)})
            return

        if path == "/admin/hotspot" and payload.get("action") == "share":
            # The owner's level (root/share.py), on Network → The hotspot.
            level = payload.get("level")
            if level not in SHARE_LEVELS:
                self.send_json(400, refused.say(BAD_REQUEST))
                return
            self.send_json(202, {"id": control_request({"action": "share-set", "level": level})})
            return

        if path == "/admin/hotspot" and payload.get("action") in (
            "on",
            "off",
            "try",
            "confirm",
        ):
            # The hotspot itself (root/ap.py through the root helper): on with the owner's choices,
            # off, the try of a channel of its own beside the WiFi link, or keeping one that took it.
            req = {"action": "ap-" + payload["action"]}
            if payload["action"] == "on":
                for k in ("radio", "band", "channel", "take_radio"):
                    if payload.get(k) is not None:
                        req[k] = payload[k]
            self.send_json(202, {"id": control_request(req)})
            return

        if path == "/admin/hotspot":
            try:
                saved = hotspot.save(payload.get("settings"))
            except ValueError as exc:
                self.send_json(400, refused.answer(exc))
                return
            self.send_json(
                200,
                refused.done(
                    M(
                        "hotspot.saved",
                        "Saved: {mode}. The setting applies the next time you enable the hotspot (Network).",
                        mode=hotspot.LABEL_SAID[saved["mode"]],
                    ),
                    settings=saved,
                ),
            )
            return

        if path == "/admin/security":
            if payload.get("action") == "scan":
                self.send_json(202, {"id": control_request({"action": "security-scan"})})
            elif payload.get("action") == "audit":
                self.send_json(202, {"id": control_request({"action": "security-audit"})})
            elif payload.get("action") == "deep":
                self.send_json(202, {"id": control_request({"action": "security-deep-audit"})})
            elif payload.get("action") in ("import", "import-remove"):
                # A scan report read in the owner's browser (secimports.py); the doctor runs again.
                from irate_box.hub import secimports

                try:
                    msg = (
                        secimports.save(payload.get("report"))
                        if payload["action"] == "import"
                        else secimports.remove(str(payload.get("kind", "")))
                    )
                except ValueError as exc:
                    self.send_json(400, refused.answer(exc))
                    return
                self.send_json(
                    202,
                    refused.done(msg, id=control_request({"action": "security-audit"})),
                )
            elif payload.get("action") in ("accept", "unaccept"):
                # The owner's own: looked at, and accepted as it is (or taken back). The hub's file; no root.
                try:
                    data = security_accept(
                        payload.get("key"),
                        payload.get("title"),
                        payload["action"] == "accept",
                    )
                except ValueError as exc:
                    self.send_json(400, refused.answer(exc))
                    return
                self.send_json(
                    200,
                    refused.done(
                        ACCEPTED if payload["action"] == "accept" else REOPENED,
                        accepted=data,
                    ),
                )
            elif payload.get("action") == "fix" and SECURITY_CHOICE_RE.fullmatch(str(payload.get("choice", ""))):
                self.send_json(
                    202,
                    {"id": control_request({"action": "security-fix", "choice": payload["choice"]})},
                )
            else:
                self.send_json(400, refused.say(UNKNOWN_ACTION))
            return

        if path == "/messages":
            self._post_message(payload)
            return

        if path == "/api/guest-net":
            # A guest taps through the sheet (or, at users-web, is signed in): root lets the device out.
            level, addr = share_level(), self._client_addr()
            if level not in SHARE_LET_OUT:
                self.send_json(
                    409,
                    refused.say(
                        M(
                            "share.not-per-device",
                            "The administrator does not share the internet connection one device at a time now.",
                        )
                    ),
                )
                return
            if not on_hotspot(addr):
                self.send_json(
                    400,
                    refused.say(
                        M(
                            "share.not-hotspot",
                            "Only a device on the hotspot of the box can use the shared connection.",
                        )
                    ),
                )
                return
            if level == "users-web" and not self._signed_in():
                self.send_json(
                    403,
                    refused.say(
                        M(
                            "share.users-only",
                            "Sign in first. The administrator shares this connection with users only.",
                        )
                    ),
                )
                return
            if payload.get("agree") is not True:
                self.send_json(
                    400,
                    refused.say(
                        M(
                            "share.agree",
                            "Read what sharing means, and agree to it first.",
                        )
                    ),
                )
                return
            with _let_out_lock:
                if _let_out.get(addr, 0) > time.time() + SHARE_HOURS * 3600 - 60:
                    self.send_json(200, {"out": True})  # asked a moment ago
                    return
                _let_out[addr] = time.time() + SHARE_HOURS * 3600
            self.send_json(
                202,
                {
                    "id": control_request({"action": "share-allow", "ip": addr}),
                    "out": True,
                },
            )
            return

        if path == "/api/report":
            code, message = report(
                str(payload.get("app", "")),
                payload.get("ref"),
                payload.get("reason"),
                self._identity(),
            )
            # report.js reads message (the thanks) or error as text: the English, with the message itself as msg.
            self.send_json(
                code,
                {
                    "message" if code == 200 else "error": render(message),
                    "msg": message,
                },
            )
            return

        if path == "/board/threads":
            poster = self._poster("board", str(payload.get("name", "")))
            if poster is None:
                return
            try:
                result = BOARD.create_thread(
                    poster[0],
                    payload.get("title"),
                    payload.get("text"),
                    self._hue(payload, poster),
                    poster[1],
                    seen_by_of(poster[1], "board"),
                )
            except ValueError as exc:
                self.send_json(400, refused.answer(exc))
                return
            self.send_json(201, result)
            return

        tid = thread_id(path)
        if tid is not None:
            poster = self._poster("board", str(payload.get("name", "")))
            if poster is None:
                return
            try:
                result = BOARD.reply(
                    tid,
                    poster[0],
                    payload.get("text"),
                    self._hue(payload, poster),
                    poster[1],
                    seen_by_of(poster[1], "board"),
                )
            except ValueError as exc:
                self.send_json(400, refused.answer(exc))
                return
            if result is None:
                self.send_json(404, refused.say(NO_THREAD))
            else:
                self.send_json(201, result)
            return

        self.send_empty(404)

    def _app_origin(self):
        """Whether this request's Host names one of the apps' own origins (a sibling port)."""
        try:
            return urlparse("//" + (self.headers.get("Host") or "")).port in APP_ORIGIN_PORTS
        except ValueError:
            return False

    def _cross_site(self, path=""):
        """A change a page on another site made (for /admin,
        see _forged): when the browser says where the request came from (Sec-Fetch-Site, or
        Origin), it must be this host; a sibling port (same-site) does not count. A client that
        sends neither (curl, the box's own scripts) carries no cached login of a browser's.
        A change from an app's own origin is refused too, except its store's paths: a script
        that ever ran there could use the owner's SameSite cookie on the hub's port.
        """
        site = self.headers.get("Sec-Fetch-Site")
        origin = self.headers.get("Origin")
        from_app = bool(path) and not _store_path(path) and self._app_origin()
        if (
            (site and site not in ("same-origin", "none"))
            or (origin and urlparse(origin).netloc != self.headers.get("Host", ""))
            or from_app
        ):
            self._discard_body()
            self.send_json(403, refused.say(APP_ORIGIN_CHANGE if from_app else CROSS_SITE))
            return True
        return False

    def do_PUT(self):
        path = self.path.split("?")[0]
        if not self._cross_site(path) and not store.handle(self, "PUT", path, STORE, DROP):
            self.send_empty(404)

    def do_DELETE(self):
        path = self.path.split("?")[0]
        if not self._cross_site(path) and not store.handle(self, "DELETE", path, STORE, DROP):
            self.send_empty(404)

    def do_PATCH(self):
        path = self.path.split("?")[0]
        if not self._cross_site(path) and not store.handle(self, "PATCH", path, STORE, DROP):
            self.send_empty(404)

    def do_OPTIONS(self):
        path = self.path.split("?")[0]
        if path.startswith("/flasher/api/"):
            # The flasher's CORS preflight: it runs from the guest's disk (origin null).
            self.send_response(204)
            for k, v in flasher.CORS.items():
                self.send_header(k, v)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not store.handle(self, "OPTIONS", path, STORE, DROP):
            self.send_empty(404)

    def _addon_origin(self):
        """The add-on origin's scheme, host and port, from the hub's own request and its installed port: the
        bridge answers only this origin, never one taken from a Referer header."""
        host = (urlparse("//" + (self.headers.get("Host") or "")).hostname or "127.0.0.1").lower()
        if ":" in host:
            host = f"[{host}]"
        scheme = "https" if self._https() else "http"
        port = int(
            os.environ.get(
                "HUB_ADDON_TLS_PORT" if scheme == "https" else "HUB_ADDON_PORT",
                "8490" if scheme == "https" else "8090",
            )
        )
        self.send_json(200, {"origin": f"{scheme}://{host}:{port}"})

    def _podcast_file(self, path):
        """An episode's file from the podcasts' folder, with Range for seeking. Only the folder's own files:
        the feed and file names are checked, and the resolved path must stay under the root."""
        rest = unquote(path[len("/podcasts/") :])
        parts = rest.split("/")
        if len(parts) != 2 or not podcast.NAME_RE.fullmatch(parts[0]) or "/" in parts[1] or parts[1].startswith("."):
            self._not_found()
            return
        root = podcast.ROOT.resolve()
        file_path = (root / parts[0] / parts[1]).resolve()
        if not file_path.is_relative_to(root) or not file_path.is_file():
            self._not_found()
            return
        size = file_path.stat().st_size
        start, end = 0, size - 1
        status = 200
        header = self.headers.get("Range", "")
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
        if m and size:
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            elif m.group(2):
                start = max(0, size - int(m.group(2)))
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            end = min(end, size - 1)
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", MIME.get(file_path.suffix, "application/octet-stream"))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        with open(file_path, "rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                block = fh.read(min(1 << 20, left))
                if not block:
                    break
                self.wfile.write(block)
                left -= len(block)

    def _appstore(self, path):
        """The App store (appstore.py): the page, the files held by the keeper, their lists. The app's own
        switch and each holder's visibility decide what this visitor is shown; Range is honoured, so a phone
        whose download is cut short resumes it."""
        state = access.read(ACCESS_STATE)
        appstore.route(
            self,
            path,
            access.mode_of(state, "appstore"),
            access.mode_of(state, "flasher"),
        )

    def _flasher(self, path):
        """The web flashers (flasher.py): /flasher/ the light one's page, in place; the Meshtastic one
        as a download, with this hub's address in it; and the small API both read. Their static files
        come from the web server."""
        if path == "/flasher":
            self.send_response(301)
            self.send_header("Location", "/flasher/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/flasher/":
            try:
                body = (STATIC / "esp-flasher.html").read_bytes()
            except OSError:
                self.send_empty(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return
        if path == "/flasher/flasher.html":
            body = flasher.page(self.headers.get("Host", ""), "https" if self._https() else "http")
            if body is None:
                self.send_json(
                    404,
                    refused.say(
                        M(
                            "flasher.none",
                            "The web flasher is not installed on this hub.",
                        )
                    ),
                )
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="meshtastic-flasher.html"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return
        if path.startswith("/flasher/api/"):
            code, body = flasher.api(path)
            self.send_response(code)
            for k, v in flasher.CORS.items():
                self.send_header(k, v)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return
        self.send_json(404, refused.say(M("hub.not-found", "Not found.")))

    def _poster(self, kind, name):
        """Who is posting to the shoutbox or forum (kind "shout" or "board"), as the admin allows:
        (name, account), or None once the refusal is sent. A logged-in user posts under their
        account's name; a guest (where guests may) under any name but an account's."""
        shout = kind == "shout"
        who = settings_snapshot()[f"{kind}_who"]
        if who == "off":
            self.send_json(
                403,
                refused.say(
                    M("shoutbox.closed", "The shoutbox is closed.")
                    if shout
                    else M("board.closed", "The message board is closed.")
                ),
            )
            return None
        me = accounts.session(self._session_token())
        if me:
            return me["name"], me["name"]
        if who == "users":
            self.send_json(
                403,
                dict(
                    refused.say(
                        M(
                            "shoutbox.sign-in",
                            "Sign in to post on the shoutbox (/account.html).",
                        )
                        if shout
                        else M(
                            "board.sign-in",
                            "Sign in to post on the message board (/account.html).",
                        )
                    ),
                    login=True,
                ),
            )
            return None
        if accounts.exists(name):
            self.send_json(
                403,
                refused.say(
                    M(
                        "posting.name.account",
                        "{name} is the name of an account. Sign in to post with that name.",
                        name=name.strip(),
                    )
                ),
            )
            return None
        return name, None

    def _posting_view(self, kind):
        """What a page needs to show the shoutbox or forum's posting as it is: who may post,
        whether users' names are marked, and who this is."""
        st = settings_snapshot()
        me = accounts.session(self._session_token())
        return {
            "who": st[f"{kind}_who"],
            "marks": st[f"{kind}_marks"],
            "me": me["name"] if me else None,
        }

    def _post_message(self, payload):
        text = str(payload.get("text", "")).strip()[:200]
        poster = self._poster("shout", str(payload.get("name", "")).strip()[:32])
        if poster is None:
            return
        name, account = poster
        if not name or not text:
            self.send_json(400, refused.say(M("shoutbox.empty", "Enter a name and a message.")))
            return

        # Optional author colour, stored as a hue only (0-359) -- the client's palette
        # picks saturation and lightness. Absent means "derive it from the name", so a
        # guest who renames re-colours instead of carrying a stale hue around.
        hue = self._hue(payload, poster)
        if hue is not None:
            try:
                hue = int(hue) % 360
            except (TypeError, ValueError, OverflowError):  # OverflowError: 1e999, read as infinity
                hue = None

        now = CLOCK.ticks()
        entry = {
            "name": name,
            "text": text,
            "created": now,
            # Kept for debugging only. On a box with no RTC this is fiction; nothing
            # reads it, and nothing should.
            "time": datetime.now(timezone.utc).isoformat(),
        }
        if hue is not None:
            entry["hue"] = hue
        if account:
            entry["account"] = account
            seen = seen_by_of(account, "shoutbox")
            if seen:
                entry["seen_by"] = seen
        with lock:
            msgs = live_messages(now)
            msgs.append(entry)
            if len(msgs) > MAX_MESSAGES:
                msgs = msgs[-MAX_MESSAGES:]
            save_messages(msgs)

        self.send_json(201, entry)


BOOT_ID_FILE = STATE_DIR / "boot_id"


def clear_on_new_boot(boot_id_path=Path("/proc/sys/kernel/random/boot_id")):
    """Clear what the owner chose to clear at boot, once per boot. A boot is the kernel's
    boot_id changing from the one stored last time, so an update or a crash that restarts
    the hub does not wipe the room. Returns what was cleared."""
    try:
        current = boot_id_path.read_text().strip()
    except OSError:
        return []  # no /proc (a dev machine): never clear
    try:
        previous = BOOT_ID_FILE.read_text().strip()
    except OSError:
        previous = None
    if previous == current:
        return []
    cleared = []
    if previous is not None:  # the first start ever is not a reboot
        settings = settings_snapshot()
        if settings["shout_reset_on_boot"]:
            with lock:
                DATA_FILE.write_text("[]")
            cleared.append("shoutbox")
        if settings["board_reset_on_boot"]:
            BOARD.clear()
            cleared.append("board")
    BOOT_ID_FILE.write_text(current + "\n")
    return cleared


if __name__ == "__main__":
    for what in clear_on_new_boot():
        print(f"New boot: cleared the {what}, as set on /admin")
    # The hub starts after a boot and after an update; the root helper only for a request. Asked now, it publishes
    # the hardware status again when the file is another boot's or another code's, before a page reads it.
    try:
        control_request({"action": "hw-current"})
    except OSError as exc:
        print(f"hardware status: not asked for at start: {exc}")
    CLOCK.start()
    # The mesh heard through the box's MQTT broker: decoded with the owner's channel keys.
    MESH.start()
    # The services' uptime: every unit's state every five minutes, for /admin's grid.
    svchistory.Sampler(lambda: [s["unit"] for s in SERVICES if "unit" in s] + [MESHTASTICD]).start()
    memory_sampler = memhistory.Sampler()
    memory_sampler.start()
    # The card's writes by the hour, with the write settings in force (the Box doctor's SD card writes).
    cardhistory.Sampler(lambda: {"card_writes": load_settings()["card_writes"]}).start()

    # Full logging returns to the durability the box had after a day, so a debug level is not left on by mistake.
    def preset_return_loop():
        while True:
            time.sleep(60)
            try:
                _preset_tick()
            except Exception as exc:  # noqa: BLE001 - a failed return leaves the record for the next minute
                print(f"quick preset: automatic return not done: {exc}")

    threading.Thread(target=preset_return_loop, daemon=True).start()
    notebooks.Reaper(NOTEBOOKS).start()
    # The pages the web server serves itself (no unit to sample): their use, from nginx's log of page loads.
    pagehistory.Sampler(lambda: [s["path"] for s in SERVICES if "root" in s and s.get("path")]).start()
    # One thread per request: a 50 MB paste into the blob store must not freeze
    # everyone else's shoutbox poll. State is guarded by `lock` and the store's own.
    server = HubServer((BIND, PORT), Handler)
    print(f"Hub running at http://{BIND}:{PORT}")
    print(f"Uptime clock at {hubclock.format_age(CLOCK.ticks())} cumulative")
    # Stopped (an update, a restart, a shutdown): out through the finally below, so the clock and the
    # mesh nodes are saved; with the card ladder they are otherwise saved only every few minutes.
    import signal

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        server.serve_forever()
    finally:
        memory_sampler.stopping.set()
        try:
            MESH.heard.prune_and_save(force=True)
        except Exception as exc:  # noqa: BLE001 - the clock is saved whatever
            print(f"mesh nodes not saved at stop: {exc}")
        CLOCK.stop()
