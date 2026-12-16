# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The hub's app manifests: one JSON file per app in apps.d/, read by server.py (tiles and
/status), librarian.py (where updates come from) and hub_control.py (where an app installs,
and which units the admin page may control). Adding an app is adding a file here.

apps.d/ ships with the code (/opt/irate-box/apps.d, root-owned), so the root helper can act
on it. Every part but "id" and "order" is optional:

  {
    "api": 1,                         the manifest format it was written for (API below; 1 if left out)
    "id": "draw",                     letters, digits, '-'; unique
    "order": 10,                      tiles and /status are sorted by this
    "tile":    {"icon", "name", "desc", "href", "new_tab": bool, "element_id": str,
                "row": "apps" | "box"}  a tile on the home page; or {"widget": "people" | "qr" |
                                      "system", "row": "box"}, one of the hub's live tiles
    "menu":    {"title", "subtitle", "about", "art": "librarian" | "doctor" | "controller" | "electronics",
                "banner": ["<line>", ...],
                "sections": [{"id", "title"}, ...],
                "keep_members": {"min": 3, "word": "drawing tools"}}
                                      the tile opens a list page (at its href), which the hub
                                      renders from every manifest's entries aimed at it; art: a
                                      krab in its bottom-left corner (web/art/); banner: text art,
                                      as written, as a faint ident in the bottom-right corner;
                                      sections: sub-headings on the page, in this order, each entry
                                      naming its own with "section" (entries naming none, or one
                                      not here, come after them); keep_members: the folder may keep
                                      the apps it lists off the home page, once min of them are
                                      installed; word names them in the administrator's settings
    "entries": [{"menus": {"<menu id>": order, ...}, "name", "desc", "href", "new_tab": bool, "admin": bool,
                 "section": "<a menu section's id>"}]
                                      admin: listed only to someone signed in as an administrator (a page
                                      under /admin that only they can use)
                                      lines on those list pages (greyed with this app's status)
    "discover": {"file", "href", "order", "groups": {"<group>": "<menu id>"}}
                                      more entries, from a JSON list [{page, title, group}] the
                                      app's adapt script leaves in its install folder: whatever
                                      the entries above do not already name
    "status":  {"path", "name", "port" | "root_env" | "socket", "unit", "control": bool, "note",
                "web_port", "websocket": bool}
                                      how /status and /admin see it: a loopback port to probe,
                                      or the environment variable naming the folder the
                                      web server serves it from; "control" offers start/stop/boot on /admin;
                                      "web_port" the loopback port the web server passes "path" to, when
                                      "port" is not it (an MQTT broker's own protocol); "websocket" when
                                      "path" speaks only WebSocket, so the doctors ask it with the handshake
    "network": {"listen": [{"proto": "tcp" | "udp", "port"}], "present", "hotspot": "open" | "closed",
                "risk": "ok" | "warn", "says"}
                                      a service that answers the network itself, not through the
                                      web server: its ports; the file that shows it is installed;
                                      whether the hotspot firewall opens it to hotspot guests; how its
                                      listener is rated on the Security page, and what it exposes,
                                      in one plain sentence (services.py; docs/dev/services.md)
    "writes":  {"ram": ["/abs/path", ...], "card": ["/abs/path", ...]}
                                      where its service (status.unit) writes: "ram", paths whose contents are
                                      throwaway (a cache, a download, an export), kept in RAM for the service
                                      (root/servicewrites.py binds a folder in /run over each, lost at a restart);
                                      "card", paths that must survive one (said, for Box doctor); at most 8 each
    "checks":  [{"id", "kind": "file" | "config" | "unit" | "http", "status": "warn" | "problem",
                 "doctor": "security" | "box", "repair", "title", "says", "why", "fix", "commands",
                 ...the kind's own}]
                                      what the doctors check of the add-on itself, while it is installed:
                                      read only, never a command (CHECKS below; declared.py runs them;
                                      docs/dev/services.md)
    "install": {"dir", "needs", "title", "restart"},
                                      where its bundle goes, under /usr/share/hub ("apps/draw");
                                      the file (or glob) that proves a bundle is whole; a unit
                                      to restart after installing
    "source":  {"type": "bundle", "repo", "branch", "workflow", "pattern"}
             | {"type": "git", "repo", "branch", "adapt", "pin"},
                                      where the librarian finds updates: a fork's Actions
                                      artifact, or a git repository (cloned, then run through
                                      the "adapt" script from the hub's code); pin: the full
                                      hash of the last commit known good, which the librarian
                                      installs unless the owner follows the newest (librarian.py)
    "docs":    [{"title", "book", "source", "lang", "size_mb"}]
                                      the book that documents it, where that is known: book is the
                                      librarian's name (<book>.zim, /wiki/content/<book>/), source
                                      the librarian's own source shape, size_mb a hint for the
                                      queue. At most 3; an app with nothing known has none
    "access":  {"title", "note"}       who may open it is set on /admin (public, private, off) for
                                      the apps access.py names; these word its line there
    "core": true                      kept current by default ("Keep all apps current")
    "admin":   {"sections": ["books", …], "title", "icon", "page": bool, "width": "shout_width"}
                                      the /admin sections this app owns, by their id in admin.html:
                                      the app's own page in /admin's Apps group
                                      holds them; title and icon name the page when the tile does not;
                                      page: drawn on the hub page itself, not as a tile (the shoutbox,
                                      the board), its width the setting named
  }

Local add-ons: a static web app the owner adds from /admin, with
no root and no change to this code. Its manifest lives in $HUB_STATE_DIR/apps.d/ (the hub's to
write), says much less than one here, and is turned into the full shape by local():

  {
    "id": "eliza",                    as above; not a built-in's id, nor a page of the hub's
    "order": 65,
    "tile": {"icon", "name", "desc", "path"}      path: the page inside the add-on (default "")
    "menu": {"title", "subtitle", "about", "banner"}   optional: a list page at /<id>.html
    "entries": [{"menus": {"<id>": order}, "name", "desc", "path"}]   lines on its own list,
             or on a folder built into the hub by its id (drawing)
    "source": {"type": "git", "repo", "branch", "pin", "adapt"}   pin required; adapt only a
             | {"type": "bundle", "repo", "workflow", "branch", "pattern"}   script of this code
    "needs": "eliza.html",            the file that proves an install whole
    "addon": {"title", "summary", "consent"}      consent required
    "capabilities": {"connect": ["ws://{box}/mqtt", ...], "storage": true, "local": true}
  }

It is served on the add-on origin (a second port of the web server, from
$HUB_STATE_DIR/addons/<id>/), reached as /addons/<id>/ on the hub's own, which redirects there;
its pages are framed by app.html like any app. connect: what its pages may reach besides
their own origin ({box}: the hub's own host), the rest of its Content-Security-Policy.
local: the app keeps work in the page (data: and blob: URLs), so the header policy allows those
and blob: scripts. A pasted manifest can ask for this, so it is deliberately a weaker policy.

Stdlib only.
"""

import json
import os
import re
from pathlib import Path

from irate_box import validate

CHECKOUT = Path(__file__).resolve().parents[2]
APPS_D = Path(os.environ.get("HUB_APPS_D", CHECKOUT / "apps.d"))
SHARE = Path(os.environ.get("HUB_SHARE_DIR", "/usr/share/hub"))
STATE = Path(os.environ.get("HUB_STATE_DIR", "/var/lib/hub"))
LOCAL_D = STATE / "apps.d"  # the local add-ons' manifests (the hub's)
ADDONS = STATE / "addons"  # and their files, one folder each (the add-on origin)
CATALOGUE = Path(os.environ.get("HUB_ADDON_CATALOGUE", CHECKOUT / "addons"))  # what /admin offers

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
SECTION_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
UNIT_RE = re.compile(r"^[A-Za-z0-9@_][A-Za-z0-9@_.-]*\.service$")  # no leading "-"
DIR_RE = re.compile(r"^[a-z0-9][a-z0-9-]*(/[a-z0-9][a-z0-9-]*)?$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
# A tile's icon is an emoji, or svg:<name> for a picture of the hub's own (web/icons/<name>.svg, drawn in the
# text's colour by style.css's .svg-icon[data-icon=…]).
ICONS = CHECKOUT / "web" / "icons"
SVG_ICON_RE = re.compile(r"^svg:([a-z0-9-]{1,40})$")


def _on_this_hub(href):
    r"""Whether `href` is a path on this hub: one slash, never `//host` or `/\\host`, no spaces or controls."""
    try:
        validate.local_path(href, "The address")
    except validate.Invalid:
        return False
    return True


def svg_icon(icon):
    """The picture's name when an icon is svg:<name> and web/icons has it; else None."""
    m = SVG_ICON_RE.fullmatch(icon or "")
    return m.group(1) if m and (ICONS / f"{m.group(1)}.svg").is_file() else None


GIT_URL_RE = re.compile(r"^https://[A-Za-z0-9.-]+/[A-Za-z0-9_./-]+$")


LOCAL_KEYS = {
    "api",
    "id",
    "order",
    "tile",
    "menu",
    "entries",
    "source",
    "needs",
    "addon",
    "capabilities",
    "checks",
    "docs",
}
# The manifest format this irate-box reads: a manifest says which it was written for ("api", 1 if left out).
# API goes up only when a change would mislead an older reader; API_OLDEST up only when an old form is dropped.
# Outside the range, a local add-on is listed with the reason and not loaded; a built-in one stops the hub.
API, API_OLDEST = 1, 1
# The docs an app may name: a book's name, the librarian's source kinds, and a size hint.
MAX_DOCS = 3
DOC_TYPES = ("release", "actions", "nightly-link", "url", "kiwix")
BOOK_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
LANG_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
# A path inside an add-on: no scheme, no host, no "..", no leading "/".
LOCAL_PATH_RE = re.compile(r"^(?![./])(?!.*\.\.)[A-Za-z0-9._~/-]*(\?[A-Za-z0-9._~=&%+-]*)?$")
# What an add-on's pages may connect to: {box} is the hub's own host.
CONNECT_RE = re.compile(r"^(wss?|https?)://(\{box\}|[a-z0-9.-]+)(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
# Adapt scripts retired in favour of fork bundles. An add-on added from an older catalogue copy
# may still name one in its stored manifest until the owner accepts the new entry; it is still
# a hub script name, never arbitrary code, and running it fails safely when the file is gone.
RETIRED_ADAPTS = {"adapt_jspaint.py", "adapt_drawio.py"}
WIDGETS = ("people", "qr", "system", "factory")
PAGE_RE = re.compile(r"^[A-Za-z0-9_-]+\.html$")
# A manifest's checks (declared.py runs them for the Security doctor, as root, so they only read):
#   file:   "path", "exists" (bool), "owner", "group", "max_mode" ("0640"): it is (or is not) there, owned so, no
#           more permission than that
#   config: "path", "comments" (line prefixes), "ignore_case", and one of "present" or "absent" (a pattern a live
#           line has, or none has), or "value": {"key": a pattern with one group, and one of "min", "max" (numbers),
#           "equals" or "not" (words)}
#   unit:   "property" (as systemctl show names it, of the add-on's own status.unit), and one of "equals" or "not"
#           (words) or "present" or "absent" (a pattern its value has, or has not)
#   http:   "path" (a route), "via" ("front": through the web server, as a guest's browser; "direct": its own
#           status.port), and "expect" (status codes) and/or "header" with "match" (a pattern its value has)
# "doctor": "security" (the default: is it safe) or "box" (does it work); a box check may name a "repair", one of
# the Box doctor's own for the add-on's unit: "restart" or "rerun-install".
# A local add-on's checks (the hub writes its manifest) reach only its own things: file and config with a path
# inside its own folder, read without following a link; http through the web server, a route inside its own; no
# unit, no repair.
# Patterns are matched a line at a time, each line cut at 4 KiB; all of a manifest's checks run in one process,
# stopped after 2 s (secdoctor.run_declared).
CHECKS_MAX = 20
CHECK_KINDS = ("file", "config", "unit", "http")
CHECK_REPAIRS = ("restart", "rerun-install")
CHECK_PROPERTY_RE = re.compile(r"^[A-Z][A-Za-z]{1,40}$")
CHECK_ROUTE_RE = re.compile(r"^/(?!.*/\.\.?(/|$))[A-Za-z0-9._~@+/-]{0,200}$")
CHECK_HEADER_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
CHECK_LOCAL_RE = re.compile(r"^(?![./])(?!.*(^|/)\.\.?(/|$))[A-Za-z0-9._~/-]{1,200}$")
CHECK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
CHECK_PATH_RE = re.compile(r"^/(?!.*/\.\.?(/|$))[A-Za-z0-9._@+/-]{1,255}$")
CHECK_NAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
PATTERN_MAX = 200


class ManifestError(ValueError):
    pass


def _api_problem(m):
    """Why this irate-box can't read the manifest's format, or None."""
    api = m.get("api", 1) if isinstance(m, dict) else 1
    if type(api) is not int:
        return "api: enter an integer, the manifest format that the add-on was written for"
    if api > API:
        return f"written for manifest format {api}; this irate-box reads up to {API}: update the hub"
    if api < API_OLDEST:
        return f"written for manifest format {api}, which this irate-box no longer reads (from {API_OLDEST}): update the add-on"
    return None


def _check_docs(m, need):
    """The optional docs list: the book, its librarian source, language and a size hint."""
    docs = m.get("docs")
    if docs is None:
        return
    need(isinstance(docs, list) and 0 < len(docs) <= MAX_DOCS, f"docs: a list of 1 to {MAX_DOCS} books")
    for doc in docs:
        need(isinstance(doc, dict), "docs: each book an object")
        need(set(doc) <= {"title", "book", "source", "lang", "size_mb"}, "docs: title, book, source, lang, size_mb")
        need(
            isinstance(doc.get("title"), str) and 0 < len(doc["title"]) <= 120,
            "docs.title: a string up to 120 characters",
        )
        need(
            isinstance(doc.get("book"), str) and BOOK_RE.fullmatch(doc["book"]),
            "docs.book: letters, digits, '.', '_' and '-'",
        )
        need(isinstance(doc.get("lang"), str) and LANG_RE.fullmatch(doc["lang"]), "docs.lang: a language such as en")
        need(type(doc.get("size_mb")) is int and 0 < doc["size_mb"] <= 100000, "docs.size_mb: whole megabytes")
        src = doc.get("source")
        need(isinstance(src, dict) and src.get("type") in DOC_TYPES, f"docs.source.type: one of {', '.join(DOC_TYPES)}")
        if src["type"] == "kiwix":
            need(
                isinstance(src.get("kiwix_name"), str) and BOOK_RE.fullmatch(src["kiwix_name"]),
                "docs.source.kiwix_name: a Kiwix catalogue name",
            )
        elif src["type"] == "url":
            need(str(src.get("url", "")).startswith("https://"), "docs.source.url: must start with https://")
        else:
            need(isinstance(src.get("repo"), str) and REPO_RE.fullmatch(src["repo"]), "docs.source.repo: OWNER/REPO")
            if src["type"] in ("actions", "nightly-link"):
                need(
                    isinstance(src.get("workflow"), str) and re.fullmatch(r"^[A-Za-z0-9_.-]+\.ya?ml$", src["workflow"]),
                    "docs.source.workflow: a file name",
                )
            need("branch" not in src or isinstance(src["branch"], str), "docs.source.branch: a string")
            need("pattern" not in src or isinstance(src["pattern"], str), "docs.source.pattern: a string")


def _check(m, where):
    def need(cond, what):
        if not cond:
            raise ManifestError(f"{where}: {what}")

    need(isinstance(m, dict), "not a JSON object")
    need(_api_problem(m) is None, _api_problem(m) or "")
    need(isinstance(m.get("id"), str) and ID_RE.fullmatch(m["id"]), "id: use lower-case letters, digits and hyphens")
    need(type(m.get("order")) is int, "order: an integer")
    tile = m.get("tile")
    if tile is not None:
        need(tile.get("row", "apps") in ("apps", "box"), "tile.row: apps or box")
        if "widget" in tile:
            need(tile["widget"] in WIDGETS, f"tile.widget: one of {', '.join(WIDGETS)}")
        else:
            for k in ("icon", "name", "desc", "href"):
                need(isinstance(tile.get(k), str), f"tile.{k}: a string")
            need(
                not tile["icon"].startswith("svg:") or svg_icon(tile["icon"]),
                "tile.icon: svg:<name> of a file in web/icons/",
            )
            need(_on_this_hub(tile["href"]), "tile.href: a path on this hub")
    menu = m.get("menu")
    if menu is not None:
        need(
            tile is not None and "href" in tile and re.fullmatch(r"^/[a-z0-9-]+\.html$", tile["href"]),
            "a menu needs a tile whose href is its page, /<name>.html",
        )
        for k in ("title", "subtitle"):
            need(isinstance(menu.get(k), str), f"menu.{k}: a string")
        need(
            menu.get("art") in (None, "librarian", "doctor", "controller", "electronics"),
            "menu.art: librarian, doctor, controller or electronics",
        )
        need(menu.get("addons") in (None, True, False), "menu.addons: true or false")
        need(
            "banner" not in menu
            or (
                isinstance(menu["banner"], list)
                and 0 < len(menu["banner"]) <= 20
                and all(isinstance(x, str) and len(x) <= 120 for x in menu["banner"])
            ),
            "menu.banner: up to 20 lines of up to 120 characters",
        )
        sections = menu.get("sections")
        if sections is not None:
            need(
                isinstance(sections, list) and 0 < len(sections) <= 32,
                "menu.sections: 1 to 32 sub-headings",
            )
            ids = []
            for s in sections:
                need(
                    isinstance(s, dict) and set(s) == {"id", "title"},
                    "menu.sections: each an id and a title",
                )
                need(isinstance(s["id"], str) and SECTION_RE.fullmatch(s["id"]), "menu.sections.id: a lower-case id")
                need(
                    isinstance(s["title"], str) and 0 < len(s["title"]) <= 80,
                    "menu.sections.title: up to 80 characters",
                )
                ids.append(s["id"])
            need(len(ids) == len(set(ids)), "menu.sections: each id once")
        keep = menu.get("keep_members")
        if keep is not None:
            need(
                isinstance(keep, dict) and set(keep) == {"min", "word"},
                "menu.keep_members: min and word",
            )
            need(type(keep["min"]) is int and 1 <= keep["min"] <= 32, "menu.keep_members.min: 1 to 32")
            need(
                isinstance(keep["word"], str) and 0 < len(keep["word"]) <= 40,
                "menu.keep_members.word: up to 40 characters",
            )
    for e in m.get("entries", []):
        need(isinstance(e, dict) and isinstance(e.get("menus"), dict) and e["menus"], "entries: each with menus")
        need(all(type(v) is int for v in e["menus"].values()), "entries.menus: menu id -> order")
        for k in ("name", "href"):
            need(isinstance(e.get(k), str), f"entries.{k}: a string")
        need(_on_this_hub(e["href"]), "entries.href: a path on this hub")
        need(e.get("admin", False) in (True, False), "entries.admin: true or false")
        need(
            "section" not in e or (isinstance(e["section"], str) and SECTION_RE.fullmatch(e["section"])),
            "entries.section: a lower-case section id",
        )
    disc = m.get("discover")
    if disc is not None:
        need(m.get("install") is not None, "discover needs an install")
        need(re.fullmatch(r"^[a-z0-9_.-]+\.json$", str(disc.get("file", ""))), "discover.file: a .json name")
        need("{page}" in str(disc.get("href", "")), "discover.href: containing {page}")
        need(isinstance(disc.get("groups"), dict), "discover.groups: group -> menu id")
    _check_docs(m, need)
    status = m.get("status")
    if status is not None:
        need(isinstance(status.get("name"), str), "status.name: a string")
        need(status.get("path") is None or isinstance(status["path"], str), "status.path: a string or null")
        need(sum(k in status for k in ("port", "root_env", "socket")) == 1, "status: one of port, root_env or socket")
        need(
            "socket" not in status or re.fullmatch(r"^/run/[a-z0-9-]+/[a-z0-9.-]+\.sock$", str(status["socket"])),
            "status.socket: a socket under /run",
        )
        need("port" not in status or type(status["port"]) is int, "status.port: an integer")
        need("web_port" not in status or type(status["web_port"]) is int, "status.web_port: an integer")
        need(not status.get("web_port") or status.get("path"), "status.web_port needs a path")
        need("websocket" not in status or type(status["websocket"]) is bool, "status.websocket: true or false")
        need("unit" not in status or UNIT_RE.fullmatch(str(status["unit"])), "status.unit: a .service name")
        need(not status.get("control") or "unit" in status, "status.control needs a unit")
    net = m.get("network")
    if net is not None:
        need(isinstance(net, dict), "network: an object")
        listen = net.get("listen")
        need(isinstance(listen, list) and 0 < len(listen) <= 16, "network.listen: 1 to 16 entries")
        for ln in listen:
            need(
                isinstance(ln, dict) and ln.get("proto") in ("tcp", "udp"), "network.listen: each with proto tcp or udp"
            )
            need(type(ln.get("port")) is int and 0 < ln["port"] < 65536, "network.listen: each with a port, 1 to 65535")
        need(
            isinstance(net.get("present"), str) and net["present"].startswith("/") and ".." not in net["present"],
            "network.present: an absolute path, the file that shows it is installed",
        )
        need(net.get("hotspot", "closed") in ("open", "closed"), "network.hotspot: open or closed")
        need(net.get("risk", "warn") in ("ok", "warn"), "network.risk: ok or warn")
        need(
            isinstance(net.get("says"), str) and 0 < len(net["says"]) <= 300,
            "network.says: one sentence, up to 300 characters",
        )
        need(status is not None and "unit" in status, "network needs status.unit (the service that listens)")
    writes = m.get("writes")
    if writes is not None:
        need(isinstance(writes, dict) and set(writes) <= {"ram", "card"}, "writes: an object of ram and card")
        need(status is not None and "unit" in status, "writes needs status.unit (the service that writes)")
        for k in ("ram", "card"):
            paths = writes.get(k, [])
            need(isinstance(paths, list) and len(paths) <= 8, f"writes.{k}: a list of at most 8 paths")
            need(
                all(
                    isinstance(x, str) and x.startswith("/") and ".." not in x and not x.startswith("/run/")
                    for x in paths
                ),
                f"writes.{k}: absolute paths, outside /run",
            )
    inst = m.get("install")
    if inst is not None:
        need(isinstance(inst.get("dir"), str) and DIR_RE.fullmatch(inst["dir"]), "install.dir: e.g. apps/draw")
        need(
            isinstance(inst.get("needs"), str) and ".." not in inst["needs"] and not inst["needs"].startswith("/"),
            "install.needs: a relative file or glob",
        )
        need("restart" not in inst or UNIT_RE.fullmatch(str(inst["restart"])), "install.restart: a .service name")
    addon = m.get("addon")
    if addon is not None:
        need(
            re.fullmatch(
                r"^--with-(notes|sync|mqtt|irc|inspircd|term|collab|kiwix|tailscale)$", str(addon.get("option", ""))
            ),
            "addon.option: one of install.sh's --with-notes, --with-sync, --with-mqtt, --with-irc, --with-inspircd, --with-term, --with-collab, --with-kiwix, --with-tailscale",
        )
        for k in ("title", "summary"):
            need(isinstance(addon.get(k), str), f"addon.{k}: a string")
        need("consent" not in addon or isinstance(addon["consent"], str), "addon.consent: a string")
        need("needs" not in addon or isinstance(addon["needs"], str), "addon.needs: a string")
        need(
            "group" not in addon
            or (isinstance(addon["group"], str) and re.fullmatch(r"^[a-z0-9][a-z0-9-]{0,31}$", addon["group"])),
            "addon.group: lower-case letters, digits and hyphens",
        )
        need(
            "group" not in addon or (isinstance(addon.get("group_title"), str) and addon["group_title"].strip()),
            "addon.group_title: the group's name",
        )
        need(
            "packages" not in addon
            or (
                isinstance(addon["packages"], list)
                and len(addon["packages"]) <= 40
                and all(
                    isinstance(p, str) and re.fullmatch(r"^[a-z0-9][a-z0-9+.-]{1,62}$", p) for p in addon["packages"]
                )
            ),
            "addon.packages: Debian package names",
        )
    if "checks" in m:
        need(status is not None and "unit" in status, "checks need status.unit (the add-on they check)")
        _check_checks(m["checks"], need)
    adm = m.get("admin")
    if adm is not None:
        need(
            isinstance(adm, dict)
            and isinstance(adm.get("sections", []), list)
            and all(isinstance(x, str) and SECTION_RE.fullmatch(x) for x in adm.get("sections", [])),
            "admin.sections: a list of /admin section ids",
        )
        for k in ("title", "icon"):
            need(k not in adm or isinstance(adm[k], str), f"admin.{k}: a string")
        need(type(adm.get("page", False)) is bool, "admin.page: true for an app drawn on the hub page itself")
        need(
            "width" not in adm or adm["width"] in ("shout_width", "board_width"),
            "admin.width: shout_width or board_width",
        )
    src = m.get("source")
    if src is not None:
        need(inst is not None, "a source needs an install")
        need(src.get("type") in ("bundle", "git"), "source.type: bundle or git")
        if src["type"] == "bundle":
            need(REPO_RE.fullmatch(str(src.get("repo", ""))), "source.repo: OWNER/REPO")
            need(
                re.fullmatch(r"^[A-Za-z0-9_.-]+\.ya?ml$", str(src.get("workflow", ""))), "source.workflow: a file name"
            )
        else:
            need(GIT_URL_RE.fullmatch(str(src.get("repo", ""))), "source.repo: an https:// git URL")
            need(
                "adapt" not in src or re.fullmatch(r"^[a-z_]+\.py$", str(src["adapt"])),
                "source.adapt: a script in the hub's code",
            )
            need("pin" not in src or re.fullmatch(r"^[0-9a-f]{40}$", str(src["pin"])), "source.pin: a full commit hash")


def _pattern(p):
    """A pattern a check may hold: a string, short, that compiles."""
    if not isinstance(p, str) or not 0 < len(p) <= PATTERN_MAX:
        return None
    try:
        return re.compile(p)
    except re.error:
        return None


def _check_checks(checks, need, local=False):
    need(isinstance(checks, list) and 0 < len(checks) <= CHECKS_MAX, f"checks: 1 to {CHECKS_MAX} entries")
    seen = set()
    for c in checks:
        need(isinstance(c, dict), "checks: each an object")
        cid = c.get("id")
        need(isinstance(cid, str) and CHECK_ID_RE.fullmatch(cid), "checks.id: lower-case letters, digits and hyphens")
        need(cid not in seen, f"checks.id: {cid} used twice")
        seen.add(cid)
        where = f"checks.{cid}"
        kinds = ("file", "config", "http") if local else CHECK_KINDS
        need(c.get("kind") in kinds, f"{where}.kind: one of {', '.join(kinds)}")
        need(c.get("status") in ("warn", "problem"), f"{where}.status: warn or problem")
        need(isinstance(c.get("title"), str) and 0 < len(c["title"]) <= 80, f"{where}.title: up to 80 characters")
        for k in ("says", "why", "fix"):
            need(
                (k != "says" and k not in c) or (isinstance(c.get(k), str) and 0 < len(c[k]) <= 300),
                f"{where}.{k}: one sentence, up to 300 characters",
            )
        need(
            "commands" not in c
            or (
                isinstance(c["commands"], list)
                and len(c["commands"]) <= 5
                and all(isinstance(x, str) and 0 < len(x) <= 200 for x in c["commands"])
            ),
            f"{where}.commands: up to 5 lines of up to 200 characters, shown and never run",
        )
        need(c.get("doctor", "security") in ("security", "box"), f"{where}.doctor: security or box")
        need(
            "repair" not in c or (not local and c.get("doctor") == "box" and c["repair"] in CHECK_REPAIRS),
            f"{where}.repair: restart or rerun-install, on a built-in add-on's box check",
        )
        if c["kind"] == "unit":
            need(
                isinstance(c.get("property"), str) and CHECK_PROPERTY_RE.fullmatch(c["property"]),
                f"{where}.property: a systemd property, e.g. ExecStart",
            )
            need(
                sum(k in c for k in ("equals", "not", "present", "absent")) == 1,
                f"{where}: one of equals, not, present or absent",
            )
            need(
                all(isinstance(c[k], str) and len(c[k]) <= 200 for k in ("equals", "not") if k in c)
                and all(_pattern(c[k]) is not None for k in ("present", "absent") if k in c),
                f"{where}: equals and not words, present and absent patterns of up to {PATTERN_MAX} characters",
            )
            continue
        if c["kind"] == "http":
            if local:
                need(
                    c.get("path") == "" or (isinstance(c.get("path"), str) and CHECK_LOCAL_RE.fullmatch(c["path"])),
                    f"{where}.path: a page inside the add-on, e.g. index.html",
                )
                need(c.get("via") == "front", f"{where}.via: front (a local add-on is reached through the web server)")
            else:
                need(
                    isinstance(c.get("path"), str) and CHECK_ROUTE_RE.fullmatch(c["path"]),
                    f"{where}.path: a route, e.g. /wiki/",
                )
                need(c.get("via") in ("front", "direct"), f"{where}.via: front or direct")
            exp = c.get("expect")
            need(
                exp is None
                or (
                    isinstance(exp, list)
                    and 0 < len(exp) <= 10
                    and all(type(x) is int and 100 <= x <= 599 for x in exp)
                ),
                f"{where}.expect: a list of status codes",
            )
            need(
                ("header" in c) == ("match" in c)
                and ("header" not in c or (isinstance(c["header"], str) and CHECK_HEADER_RE.fullmatch(c["header"])))
                and ("match" not in c or _pattern(c["match"]) is not None),
                f"{where}: header and match together, a header name and a pattern",
            )
            need(exp is not None or "header" in c, f"{where}: expect, or header and match")
            continue
        if local:
            need(
                isinstance(c.get("path"), str) and CHECK_LOCAL_RE.fullmatch(c["path"]),
                f"{where}.path: a file inside the add-on's own folder",
            )
        else:
            need(
                isinstance(c.get("path"), str) and CHECK_PATH_RE.fullmatch(c["path"]), f"{where}.path: an absolute path"
            )
        if c["kind"] == "file":
            need(type(c.get("exists", True)) is bool, f"{where}.exists: true or false")
            for k in ("owner", "group"):
                need(k not in c or (isinstance(c[k], str) and CHECK_NAME_RE.fullmatch(c[k])), f"{where}.{k}: a name")
            need(
                "max_mode" not in c
                or (isinstance(c["max_mode"], str) and re.fullmatch(r"^0?[0-7]{3}$", c["max_mode"])),
                f'{where}.max_mode: octal, e.g. "0640"',
            )
        else:
            need(
                "comments" not in c
                or (
                    isinstance(c["comments"], list)
                    and len(c["comments"]) <= 4
                    and all(isinstance(x, str) and 0 < len(x) <= 3 for x in c["comments"])
                ),
                f"{where}.comments: up to 4 line prefixes",
            )
            need(type(c.get("ignore_case", False)) is bool, f"{where}.ignore_case: true or false")
            need(
                sum(k in c for k in ("present", "absent", "value")) == 1,
                f"{where}: one of present, absent or value",
            )
            if "value" in c:
                v = c["value"]
                key = _pattern(v.get("key")) if isinstance(v, dict) else None
                need(key is not None and key.groups == 1, f"{where}.value.key: a pattern with one group")
                tests = [k for k in ("min", "max", "equals", "not") if k in v]
                need(
                    tests in (["min"], ["max"], ["min", "max"], ["equals"], ["not"]),
                    f"{where}.value: min and/or max, or equals, or not",
                )
                need(
                    all(type(v[k]) is int for k in ("min", "max") if k in v)
                    and all(isinstance(v[k], str) and len(v[k]) <= 200 for k in ("equals", "not") if k in v),
                    f"{where}.value: min and max numbers, equals and not words",
                )
            else:
                k = "present" if "present" in c else "absent"
                need(_pattern(c[k]) is not None, f"{where}.{k}: a pattern of up to {PATTERN_MAX} characters")


def load(folder=None):
    """Every manifest, sorted by order. A broken file raises: better a loud failure at start
    than an app that silently vanishes."""
    folder = Path(folder or APPS_D)
    out, seen = [], set()
    for path in sorted(folder.glob("*.json")):
        try:
            m = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ManifestError(f"{path.name}: {exc}") from exc
        _check(m, path.name)
        if m["id"] in seen:
            raise ManifestError(f"{path.name}: Duplicate manifest ID {m['id']}. Each manifest needs its own ID")
        seen.add(m["id"])
        out.append(m)
    out = sorted(out, key=lambda m: (m["order"], m["id"]))
    check_groups(out)
    return out


def check_groups(manifests):
    """A group's members share one port and one add-on slot: never both installed, and a single line on /admin."""
    seen = {}
    for m in manifests:
        addon = m.get("addon") or {}
        group = addon.get("group")
        if not group:
            continue
        option = addon.get("option")
        port = (m.get("status") or {}).get("port")
        if group in seen and (seen[group]["port"] != port or seen[group]["option"] == option):
            raise ManifestError(f"add-on group {group}: its members must share a port and use different options")
        seen[group] = {"port": port, "option": option}


def fold_groups(manifests, installed=(), only=()):
    """One manifest per add-on group: the member installed (or the first), with the group's order.
    only: restrict the choice to these ids (the ones a view can use, e.g. the routed apps).
    The merged manifest keeps the chosen member's tile, status and add-on words, and all its
    members' entries (one per href), so a group is one app in the views that use this."""
    by_group = {}
    for m in manifests:
        group = (m.get("addon") or {}).get("group")
        if group:
            by_group.setdefault(group, []).append(m)
    chosen = {}
    for group, members in by_group.items():
        pool = [m for m in members if not only or m["id"] in only] or members
        pick = next((m for m in pool if m["id"] in installed), None) or pool[0]
        merged = dict(pick)
        merged["id"] = members[0]["id"]  # the app's own id: Access and a switch keep it
        merged["order"] = members[0]["order"]
        merged["group"] = group
        merged["group_members"] = [m["id"] for m in members]
        entries, seen = [], set()
        for m in [pick, *(x for x in members if x is not pick)]:
            for e in m.get("entries", []):
                if e.get("href") not in seen:
                    seen.add(e.get("href"))
                    entries.append(e)
        if entries:
            merged["entries"] = entries
        chosen[group] = merged
    out, done = [], set()
    for m in manifests:
        group = (m.get("addon") or {}).get("group")
        if not group:
            out.append(m)
        elif group not in done:
            done.add(group)
            out.append(chosen[group])
    return out


def _hub_pages():
    """Names the hub's own pages and routes use, which no local add-on may take."""
    web = CHECKOUT / "web"
    names = {p.stem for p in web.glob("*.html")} | {p.name for p in web.iterdir() if p.is_dir()}
    return names | {
        "admin",
        "api",
        "app",
        "addons",
        "status",
        "messages",
        "board",
        "source",
        "flasher",
        "notes",
        "sync",
        "term",
        "wiki",
        "git",
        "git-private",
        "mqtt",
        "socket.io",
    }


def check_local(m, where="local manifest", builtin_ids=(), folder_ids=()):
    """A local add-on's manifest, as pasted or from the catalogue: only what it may say."""

    def need(cond, what):
        if not cond:
            raise ManifestError(f"{where}: {what}")

    need(isinstance(m, dict), "not a JSON object")
    need(_api_problem(m) is None, _api_problem(m) or "")
    extra = set(m) - LOCAL_KEYS
    need(not extra, f"a local add-on cannot use these fields: {', '.join(sorted(extra))}")
    need(isinstance(m.get("id"), str) and ID_RE.fullmatch(m["id"]), "id: use lower-case letters, digits and hyphens")
    need(m["id"] not in builtin_ids and m["id"] not in _hub_pages(), f"id: {m['id']} is already used by the hub server")
    need(type(m.get("order")) is int, "order: an integer")
    tile = m.get("tile")
    need(
        isinstance(tile, dict) and all(isinstance(tile.get(k), str) for k in ("icon", "name", "desc")),
        "tile: icon, name and desc",
    )
    need(set(tile) <= {"icon", "name", "desc", "path"}, "tile: icon, name, desc and path only")
    need(LOCAL_PATH_RE.fullmatch(str(tile.get("path", ""))), "tile.path: a path inside the add-on")
    menu = m.get("menu")
    if menu is not None:
        need(
            isinstance(menu, dict) and set(menu) <= {"title", "subtitle", "about", "banner"},
            "menu: title, subtitle, about, banner",
        )
        need(all(isinstance(menu.get(k), str) for k in ("title", "subtitle")), "menu: title and subtitle")
        need(
            "banner" not in menu
            or (
                isinstance(menu["banner"], list)
                and 0 < len(menu["banner"]) <= 20
                and all(isinstance(x, str) and len(x) <= 120 for x in menu["banner"])
            ),
            "menu.banner: up to 20 lines of up to 120 characters",
        )
    for e in m.get("entries", []):
        need(isinstance(e, dict) and set(e) <= {"menus", "name", "desc", "path"}, "entries: menus, name, desc, path")
        need(
            isinstance(e.get("menus"), dict)
            and e["menus"]
            and set(e["menus"]) <= ({m["id"]} | set(folder_ids))
            and all(type(v) is int for v in e["menus"].values()),
            "entries.menus: this add-on's own list, or a folder that takes add-ons",
        )
        need(
            isinstance(e.get("name"), str) and LOCAL_PATH_RE.fullmatch(str(e.get("path", ""))), "entries: name and path"
        )
    need(
        not any(m["id"] in e["menus"] for e in m.get("entries", [])) or menu is not None,
        "entries for the add-on's own list need a menu",
    )
    _check_docs(m, need)
    src = m.get("source")
    need(isinstance(src, dict) and src.get("type") in ("git", "bundle"), "source: git or bundle")
    if src["type"] == "git":
        need(set(src) <= {"type", "repo", "branch", "pin", "adapt"}, "source: type, repo, branch, pin, adapt")
        need(GIT_URL_RE.fullmatch(str(src.get("repo", ""))), "source.repo: an https:// git URL")
        need(SHA_RE.fullmatch(str(src.get("pin", ""))), "source.pin: the full hash of a commit (required)")
        need(
            "adapt" not in src
            or (
                re.fullmatch(r"^adapt_[a-z_]+\.py$", str(src["adapt"]))
                and (
                    (CHECKOUT / "irate_box" / "library" / src["adapt"]).is_file() or str(src["adapt"]) in RETIRED_ADAPTS
                )
            ),
            "source.adapt: an adapt script of the hub's own (irate_box/library/adapt_*.py)",
        )
    else:
        need(
            set(src) <= {"type", "repo", "workflow", "branch", "pattern"},
            "source: type, repo, workflow, branch, pattern",
        )
        need(REPO_RE.fullmatch(str(src.get("repo", ""))), "source.repo: OWNER/REPO")
        need(re.fullmatch(r"^[A-Za-z0-9_.-]+\.ya?ml$", str(src.get("workflow", ""))), "source.workflow: a file name")
    need(
        isinstance(m.get("needs"), str) and LOCAL_PATH_RE.fullmatch(m["needs"]) and m["needs"],
        "needs: a file inside the add-on",
    )
    addon = m.get("addon")
    need(
        isinstance(addon, dict)
        and set(addon) <= {"title", "summary", "consent"}
        and all(isinstance(addon.get(k), str) and addon[k].strip() for k in ("title", "summary", "consent")),
        "addon: title, summary and consent",
    )
    caps = m.get("capabilities", {})
    need(
        isinstance(caps, dict) and set(caps) <= {"connect", "storage", "local"},
        "capabilities: connect, storage, local",
    )
    need(
        isinstance(caps.get("connect", []), list)
        and len(caps.get("connect", [])) <= 8
        and all(isinstance(c, str) and CONNECT_RE.fullmatch(c) for c in caps.get("connect", [])),
        "capabilities.connect: up to 8 of ws://, wss://, http:// or https:// with a host or {box}",
    )
    need(type(caps.get("storage", False)) is bool, "capabilities.storage: true or false")
    need(type(caps.get("local", False)) is bool, "capabilities.local: true or false")
    if "checks" in m:
        _check_checks(m["checks"], need, local=True)


def local(m):
    """A checked local manifest in the full shape the rest of the code reads."""
    i = m["id"]
    base = f"/app.html#/addons/{i}/"
    full = {
        "id": i,
        "order": m["order"],
        "local": True,
        "tile": {
            "icon": m["tile"]["icon"],
            "name": m["tile"]["name"],
            "desc": m["tile"]["desc"],
            "href": f"/{i}.html" if m.get("menu") else base + m["tile"].get("path", ""),
            "new_tab": not m.get("menu"),
        },
        "status": {"path": f"/addons/{i}/", "name": m["tile"]["name"], "local_dir": str(ADDONS / i)},
        "install": {"dir": i, "needs": m["needs"], "title": m["addon"]["title"]},
        "source": dict(m["source"]),
        "addon": dict(m["addon"]),
        "capabilities": {
            "connect": list(m.get("capabilities", {}).get("connect", [])),
            "storage": bool(m.get("capabilities", {}).get("storage", False)),
            "local": bool(m.get("capabilities", {}).get("local", False)),
        },
    }
    if m.get("docs"):
        full["docs"] = [dict(d) for d in m["docs"]]
    if m.get("checks"):
        full["checks"] = [dict(c) for c in m["checks"]]
    if m.get("menu"):
        full["menu"] = dict(m["menu"])
    if m.get("entries"):
        full["entries"] = [
            {"menus": dict(e["menus"]), "name": e["name"], "desc": e.get("desc", ""), "href": base + e.get("path", "")}
            for e in m["entries"]
        ]
    return full


def load_local(folder=None, builtin=None):
    """([full manifest], {file name: why it was left out}): the local add-ons. A bad one is
    left out and said, never fatal: the hub wrote it, perhaps from a pasted manifest."""
    folder = Path(folder or LOCAL_D)
    built = builtin if builtin is not None else load()
    builtin_ids = {m["id"] for m in built}
    folder_ids = {m["id"] for m in built if (m.get("menu") or {}).get("addons")}
    out, errors, seen = [], {}, set()
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            if path.is_symlink() or path.stat().st_size > 64 << 10:
                raise ManifestError(f"{path.name}: a link, or over 64 KB")
            m = json.loads(path.read_text(encoding="utf-8"))
            check_local(m, path.name, builtin_ids, folder_ids)
            if m["id"] in seen or path.stem != m["id"]:
                raise ManifestError(f"{path.name}: the file is named for its id, once")
            seen.add(m["id"])
            out.append(local(m))
        except (ManifestError, ValueError, OSError) as exc:
            errors[path.name] = str(exc)
    return out, errors


def load_all():
    """The built-in manifests and the local add-ons', sorted by order."""
    builtin = load()
    extra, _ = load_local(builtin=builtin)
    return sorted(builtin + extra, key=lambda m: (m["order"], m["id"]))


# What adding an add-on means agreeing to: changes here wait for the owner (server.py
# catalogue_sync); anything else in a catalogue entry reaches an added add-on by itself.
def agreed_part(m):
    src = m.get("source") or {}
    return {
        "consent": (m.get("addon") or {}).get("consent"),
        "connect": sorted((m.get("capabilities") or {}).get("connect", [])),
        "storage": bool((m.get("capabilities") or {}).get("storage", False)),
        # It widens the add-on's policy (data:, blob:, blob: scripts), so a catalogue entry that adds it waits too.
        "local": bool((m.get("capabilities") or {}).get("local", False)),
        "source": {k: src.get(k) for k in ("type", "repo", "workflow")},
    }


def catalogue():
    """{id: raw local manifest} for the add-ons the hub offers (addons/ in this code)."""
    out = {}
    built = load()
    builtin_ids = {m["id"] for m in built}
    folder_ids = {m["id"] for m in built if (m.get("menu") or {}).get("addons")}
    for path in sorted(CATALOGUE.glob("*.json")) if CATALOGUE.is_dir() else []:
        m = json.loads(path.read_text(encoding="utf-8"))
        check_local(m, f"addons/{path.name}", builtin_ids, folder_ids)
        out[m["id"]] = m
    return out


def admin_apps(manifests, installed=()):
    """/admin's Apps and Folders groups: one entry per app or list page, in the
    hub's order, with the /admin sections it owns. Box widgets without an admin part are left out.
    installed: an add-on group is its installed member, in the page's words and state."""
    out = []
    for m in sorted(fold_groups(manifests, installed), key=lambda x: x["order"]):
        tile, adm, menu = m.get("tile") or {}, m.get("admin") or {}, m.get("menu")
        name = adm.get("title") or tile.get("name") or (menu or {}).get("title") or (m.get("addon") or {}).get("title")
        if not name or (tile.get("widget") and not adm):
            continue
        out.append(
            {
                "id": m["id"],
                "name": name,
                "icon": adm.get("icon") or tile.get("icon", ""),
                "sections": list(adm.get("sections", [])),
                "folder": bool(menu),
                "art": (menu or {}).get("art"),
                "local": bool(m.get("local")),
                "page": bool(adm.get("page")),
                "width": adm.get("width"),
                "updates": bool(m.get("source")),
                "addon": bool((m.get("addon") or {}).get("option")),
                "group": (m.get("addon") or {}).get("group"),
                "group_title": (m.get("addon") or {}).get("group_title"),
                "docs": [dict(d) for d in m.get("docs", [])],
                "href": tile.get("href") or (m.get("status") or {}).get("path"),
            }
        )
    return out


def menus(manifests):
    """{menu id: manifest} for the list pages."""
    return {m["id"]: m for m in manifests if m.get("menu")}


def entries_for(menu_id, manifests, skip=()):
    """The lines of one list page, in order: [(order, entry, status path)]. Entries named in a
    manifest come first by their order; discovered ones (an app's adapt script found them,
    e.g. a calculator added to the site's index) fill in what the entries do not name. skip:
    apps whose entries are left out (not public: access.py)."""
    out = []
    for m in manifests:
        if m["id"] in skip:
            continue
        status_path = m.get("status", {}).get("path")
        named = set()
        for e in m.get("entries", []):
            named.add(e["href"])
            if menu_id in e["menus"]:
                out.append((e["menus"][menu_id], e, status_path))
        disc = m.get("discover")
        if disc:
            try:
                found = json.loads((install_dir(m) / disc["file"]).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                found = []
            for n, item in enumerate(found if isinstance(found, list) else []):
                if not isinstance(item, dict) or not PAGE_RE.fullmatch(str(item.get("page", ""))):
                    continue
                href = disc["href"].replace("{page}", item["page"])
                if href in named or disc["groups"].get(item.get("group")) != menu_id:
                    continue
                named.add(href)
                out.append(
                    (
                        disc.get("order", 1000) + n,
                        {"name": str(item.get("title") or item["page"])[:120], "desc": "", "href": href},
                        status_path,
                    )
                )
    return sorted(out, key=lambda x: x[0])


def addons(manifests=None):
    """{id: manifest} for the add-ons install.sh adds and removes (an "addon" part with its
    --with-* option). The local add-ons, which the hub adds itself, are not among them."""
    return {
        m["id"]: m for m in (manifests if manifests is not None else load()) if m.get("addon") and not m.get("local")
    }


def installable(manifests=None):
    """{id: manifest} for apps the librarian and the root helper install."""
    return {m["id"]: m for m in (manifests or load()) if m.get("install")}


def install_dir(m):
    return ADDONS / m["install"]["dir"] if m.get("local") else SHARE / m["install"]["dir"]


def controllable_units(manifests=None):
    return [m["status"]["unit"] for m in (manifests or load()) if m.get("status", {}).get("control")]
