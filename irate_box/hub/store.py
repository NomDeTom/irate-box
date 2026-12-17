#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 NomDeTom
"""Shared blob store for the hub: Excalidraw's storage API and a saved-work gallery.

Two HTTP contracts over one directory of files, because they want the same thing.

1. `/api/v2/{scenes,rooms,files}` reimplements excalidraw-storage-backend exactly, so
   `VITE_APP_HTTP_STORAGE_BACKEND_URL` can point here instead. That deletes a NestJS
   service and a Redis container from the deployment: the original is a `Keyv` over
   three namespaces with get/set, and this is the same thing over a directory.

2. `/api/saves` is the gallery — a named save with an optional client-rendered
   thumbnail, for Mermaid's History panel and anything else that wants to persist a
   document. Deliberately not a second store: same files, same quota, same eviction.

Everything expires and is ordered by hubclock ticks, never the wall clock, for the
reasons in hubclock.py. Thumbnails are always rendered by the browser and uploaded --
this process must never decode or resize an image, because on a Zero W that is the
difference between a hub that works and one that stalls for everyone on the SSID.

Run directly to serve just this API, which is how to test it against a desktop
Excalidraw or Mermaid build without the rest of the hub:

    ./irate-box store            # listens on :8090, state in ./store-state
"""

import hashlib
import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

from irate_box import confine, validate
from irate_box.hub import hubclock
from irate_box.hub.refused import Refused, Said, answer, say
from irate_box.msg import M

# Namespaces the Excalidraw frontend uses. Scenes are shared drawings, rooms are
# collaboration state, files are pasted images.
# One more is the hub's own shared document (web/notepad.html): every visitor reads and
# writes the one key, "text". The paste bin lives in its own namespace, one file per paste
# under an unguessable id, with the old single "text" blob migrated on first use.
SHARED_NAMESPACES = ("notepad",)
PASTE_NAMESPACE = "pastebin"
BLOB_NAMESPACES = ("scenes", "rooms", "files") + SHARED_NAMESPACES + (PASTE_NAMESPACE,)
SHARED_KEY = "text"
SHARED_MAX = 256 * 1024  # a note, a config, a log: not a file drop
PASTE_MAX = 256 * 1024
PASTE_MAX_LIVE = 200
PASTE_TTL = 24 * 3600  # powered-on seconds; the hub sets this from paste_ttl_hours
PASTE_MIGRATE_TTL = 24 * 3600  # the old single paste bin text's fresh default expiry when migrated
PASTE_ID_BYTES = 24  # 192 bits, URL-safe

# The upstream default, and the frontend can genuinely produce large pastes.
MAX_BODY = int(os.environ.get("HUB_STORE_MAX_BODY", 50 * 1024 * 1024))
DEV_CORS = os.environ.get("HUB_STORE_CORS", "")  # one origin, for development only
# Total on-disk budget for everything here. The card also holds ZIMs and firmware, so
# this is a real ceiling rather than a formality; oldest content is evicted to stay under.
MAX_TOTAL = int(os.environ.get("HUB_STORE_MAX_TOTAL", 64 * 1024 * 1024))
# And a ceiling on the number of files: every write lists them all under the lock, so
# thousands of 1-byte items would make each write slow for everyone while costing no bytes.
MAX_FILES = int(os.environ.get("HUB_STORE_MAX_FILES", 4096))
# 0 disables. Saves are meant to persist; the file drop will set its own.
SAVE_TTL = float(os.environ.get("HUB_STORE_SAVE_TTL", 0))

GLOBAL_PREFIX = os.environ.get("HUB_STORE_PREFIX", "/api/v2")

# The file drop (/api/drop): its own folder and budget, apart from the store's, since a few
# phone videos would otherwise evict everyone's drawings. The per-file cap is the web server's
# too (client_max_body_size, or Caddy's request_body, on /api/drop), which refuses a large
# body before it is read.
DROP_MAX_FILE = int(os.environ.get("HUB_DROP_MAX_FILE", 25 * 1024 * 1024))
DROP_MAX_TOTAL = int(os.environ.get("HUB_DROP_MAX_TOTAL", 256 * 1024 * 1024))
DROP_TTL = float(os.environ.get("HUB_DROP_TTL", 24 * 3600))  # powered-on seconds; 0 = never
DROP_MAX_FILES = int(os.environ.get("HUB_DROP_MAX_FILES", 1024))  # as MAX_FILES, for the drop's files
# Room an upload leaves on the card, so a full drop never fills the books' filesystem.
DROP_MIN_FREE = 64 * 1024 * 1024
DROP_CHUNK = 64 * 1024
MAX_FILENAME = 160

# Each person's share a day of the store's and of the drop's storage (the hub's storage_share): so one person cannot
# write enough to evict everyone's work. A person is the hub's identity for the request (IDENTITY: their account,
# else their hotspot device, else their address, as a keyed hash). The administrator has no share.
SHARES = {"off": 0, "half": 2, "quarter": 4, "eighth": 8}
DAY = 86400  # hubclock ticks: powered-on seconds

# Ids appear in filesystem paths, so they are validated rather than escaped.
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\Z")  # \Z: "$" would let a trailing newline through

MAX_NAME = 64
MAX_KIND = 32
# An app origin asks for the gallery with a fixed header the web server sets on its proxy and
# overrides whatever the client sent: an app's script sees only its own kind, never the other
# apps' saves. The hub's own origin clears the header, so its gallery and its Store pane see all.
APP_HEADER = "X-Irate-App"
APP_KINDS = {"draw": "excalidraw", "mermaid": "mermaid", "svg": "svgedit"}
# SVG-Edit renders its own preview as a PNG data URL. Check that on the server rather than store
# whatever bytes arrive under the name "thumbnail": 512 KB is far beyond a drawing's preview.
THUMB_MAX = int(os.environ.get("HUB_STORE_THUMB_MAX", 512 * 1024))
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# What the store and the drop refuse, said in more than one place (refused.py: {"error": English, "message": message}).
BAD_ID = M("store.id.invalid", "Invalid file identifier.")
NOT_FOUND = M("store.not-found", "Not found. It was deleted, or it expired.")
DROP_GONE = M("drop.not-found", "File not found. It was deleted, or it expired.")
BAD_METHOD = M("store.method.invalid", "Invalid request. The store does not answer this method here.")
BAD_JSON = M("store.json.invalid", "Invalid request. The body is not a JSON object.")
NAME_REQUIRED = M("store.name.required", "Enter a name.")
THUMB_NOT_PNG = M("store.thumb.not-png", "The drawing's preview is not a PNG image.")
THUMB_LARGE = M(
    "store.thumb.large",
    "The drawing's preview is larger than {kb} KB.",
    kb=THUMB_MAX >> 10,
)
NO_LENGTH = M("drop.length.none", "Send the file with a Content-Length header.")
NO_SPACE = M("drop.storage.full", "Insufficient free storage. Delete files from the box, then upload again.")
INTERRUPTED = M("drop.upload.interrupted", "Upload interrupted. Upload the file again.")
PASTE_LARGE = M("paste.large", "This paste is larger than {kb} KB. Paste a smaller one.", kb=PASTE_MAX >> 10)
PASTE_EMPTY = M("paste.empty", "The paste is empty. Type some text first.")
PASTE_EXPIRED = M("paste.expired", "This paste has expired.")
PASTE_MISSING = M("paste.not-found", "Paste not found. It has expired or was removed.")
PASTE_READ_ONLY = M("paste.read-only", "A paste cannot be changed once it is created.")


def paste_full():
    return M(
        "paste.full",
        "The box already holds {max} live pastes, the most it keeps. Try again after one expires.",
        max=PASTE_MAX_LIVE,
    )


def share_used(mb):
    return M(
        "store.share.used",
        "You have stored your share of this box's storage for today ({mb} MB). Try again tomorrow, or ask the "
        "administrator.",
        mb=mb,
    )


class Budget:
    """What each person wrote in the last day, in bytes, by hubclock ticks: {identity: [[ticks, bytes], ...]},
    kept in one small file so a restart does not hand everyone a new share."""

    def __init__(self, path, clock):
        self.path, self.clock, self._lock = Path(path), clock, threading.Lock()

    def _read(self, now):
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        return {
            k: kept
            for k, v in data.items()
            if isinstance(v, list)
            and (kept := [e for e in v if isinstance(e, list) and len(e) == 2 and now - e[0] < DAY])
        }

    def left(self, who, total):
        """Bytes this person may still write today, of a share of `total`; None when there is no share."""
        parts = SHARES.get(SHARE() if SHARE else "off", 0)
        if not parts or not who:
            return None
        with self._lock:
            used = sum(e[1] for e in self._read(self.clock.ticks()).get(who, []))
        return max(0, total // parts - used)

    def spend(self, who, n):
        if not who or not n:
            return
        with self._lock:
            now = self.clock.ticks()
            data = self._read(now)
            data.setdefault(who, []).append([now, n])
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.parent / (self.path.name + ".tmp")
            tmp.write_text(json.dumps(data))
            os.replace(tmp, self.path)


def body_too_large():
    return M("store.body.large", "The request body is missing or too large. The limit is {mb} MB.", mb=MAX_BODY >> 20)


class TooLarge(Said):
    """An item larger than the store's whole budget: refused, before anything is evicted for it."""

    def __init__(self):
        super().__init__(
            M(
                "store.item.large",
                "This item is larger than the storage of the store ({mb} MB). The box did not keep it.",
                mb=MAX_TOTAL >> 20,
            )
        )


class PasteFull(Said):
    """The live-paste cap: refused rather than deleting anyone's paste early."""

    def __init__(self):
        super().__init__(paste_full())


class PasteEmpty(Said):
    def __init__(self):
        super().__init__(PASTE_EMPTY)


class PasteExpired(Said):
    def __init__(self):
        super().__init__(PASTE_EXPIRED)


class PasteMissing(Said):
    def __init__(self):
        super().__init__(PASTE_MISSING)


def _fits(*blobs):
    if sum(map(len, blobs)) > MAX_TOTAL:
        raise TooLarge()


def file_too_large():
    return M("drop.file.large", "File exceeds the {mb} MB limit.", mb=DROP_MAX_FILE >> 20)


# --- locks ---------------------------------------------------------------------------
# A guest can lock a save or a dropped file so that nobody else can change or remove it (it
# still expires and is evicted as usual, and the admin can still remove it). No password is
# typed: the hub serves plain HTTP on an open network, where a password would cross the air in
# clear on every use, and people reuse passwords. Instead a hash chain (S/KEY): the browser
# picks a random seed and sends only head = SHA-256 applied n times to it. Each change sends
# the value one step earlier (the "proof"); the hub checks that one SHA-256 of it is the head
# it holds, then keeps the proof as the new head. A listener sees values already used, and
# cannot hash backwards to make the next one. When n runs low the browser sends a new head
# with a valid proof (X-Lock-Next). Headers:
#   X-Lock-New: <head hex>:<n>    lock what this request creates
#   X-Lock: <proof hex>           authorise a change to something locked
#   X-Lock-Next: <head hex>:<n>   replace the chain (with a valid X-Lock)
# web/lock.js is the browser side. Responses carry "locked" and "lock_n" (how many changes
# the chain has left), never the head.
LOCK_MAX_N = 65536
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class LockError(Said):
    """A change to a locked item without a valid proof."""

    def __init__(self, lock, pinned=False):
        super().__init__(
            M("drop.pinned", "This file belongs to the box. Only an administrator can remove it.")
            if pinned
            else M("store.locked", "This item is locked. Only the browser that locked it can change it.")
        )
        self.lock = lock
        self.pinned = pinned


def parse_lock(value):
    """{"head", "n"} from "<head>:<n>", or None."""
    m = re.fullmatch(r"([0-9a-f]{64}):(\d{1,6})", (value or "").strip().lower())
    if not m or not 1 <= int(m.group(2)) <= LOCK_MAX_N:
        return None
    return {"head": m.group(1), "n": int(m.group(2))}


def advance_lock(lock, proof):
    """The lock after a valid proof, or None if the proof is not the next step of the chain."""
    proof = (proof or "").strip().lower()
    if not lock or not _HEX64.fullmatch(proof) or lock.get("n", 0) < 1:
        return None
    if hashlib.sha256(bytes.fromhex(proof)).hexdigest() != lock.get("head"):
        return None
    return {"head": proof, "n": lock["n"] - 1}


def public_meta(meta):
    """Metadata as clients see it: whether it is locked, never the lock itself."""
    out = {k: v for k, v in meta.items() if k != "lock"}
    out["locked"] = bool(meta.get("lock"))
    if meta.get("lock"):
        out["lock_n"] = meta["lock"]["n"]
    return out


def _lock_after(current, proof=None, new=None, nxt=None, force=False):
    """What the lock becomes for a change, or LockError. current: the item's lock (or None)."""
    if current and not force:
        advanced = advance_lock(current, proof)
        if advanced is None:
            raise LockError(current)
        return nxt or advanced
    if current and force:
        return current
    return new  # unlocked: whoever writes may lock it


def _numeric_id(length=16):
    """Scene ids must be digits only -- the Excalidraw frontend parses them as numbers.

    Upstream uses nanoid with a '0123456789' alphabet for exactly this reason. Getting
    it wrong produces a share link the app silently refuses to open.
    """
    return "".join(secrets.choice("0123456789") for _ in range(length))


def _etag(data):
    """Short content hash, so a polling client can ask 'changed?' for ~0 bytes.

    This is what makes poll-based collaboration viable without a websocket: a client
    holding the current ETag gets a 304 and no body until someone actually edits.
    """
    return '"' + hashlib.sha256(data).hexdigest()[:32] + '"'


class Store:
    """Blobs plus sidecar metadata, in one flat directory per namespace."""

    def __init__(self, root, clock=None):
        self.root = Path(root)
        self.clock = clock or hubclock.get_clock()
        self._lock = threading.Lock()
        self.budget = Budget(self.root / "budget.json", self.clock)

    def _dir(self, namespace):
        path = confine.under(self.root, namespace)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _blob_path(self, namespace, key):
        return confine.under(self._dir(namespace), key)

    def _write(self, path, data):
        """Write-and-rename, as everywhere else in the hub: a power cut mid-write must
        leave the old file intact rather than a truncated new one."""
        tmp = path.parent / (path.name + ".tmp")
        try:
            with open(tmp, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except BaseException:
            tmp.unlink(missing_ok=True)  # a card that filled mid-write: no .tmp left outside the quota
            raise

    # -- blob API (Excalidraw) ------------------------------------------------

    def get(self, namespace, key):
        path = self._blob_path(namespace, key)
        try:
            return path.read_bytes()
        except OSError:
            return None

    def put(self, namespace, key, data):
        _fits(data)
        with self._lock:
            path = self._blob_path(namespace, key)
            self._write(path, data)
            self._enforce_quota(keep={path})
        return key

    def create_scene(self, data):
        _fits(data)
        with self._lock:
            for _ in range(8):
                key = _numeric_id()
                path = self._blob_path("scenes", key)
                if not path.exists():
                    self._write(path, data)
                    self._enforce_quota(keep={path})
                    return key
        # 16 digits colliding eight times running means something is badly wrong.
        raise RuntimeError("could not allocate a scene id")

    # -- paste bin -------------------------------------------------------------

    def _paste_path(self, key):
        return self._blob_path(PASTE_NAMESPACE, key)

    def _read_paste(self, path):
        try:
            meta = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        if (
            not isinstance(meta, dict)
            or not isinstance(meta.get("text"), str)
            or not isinstance(meta.get("expires"), (int, float))
            or not ID_RE.match(str(meta.get("id", "")))
        ):
            return None
        return meta

    def _paste_files_locked(self):
        return [
            path
            for path in self._dir(PASTE_NAMESPACE).iterdir()
            if path.is_file() and path.suffix != ".tmp" and path.name != SHARED_KEY and ID_RE.match(path.name)
        ]

    def _prune_pastes_locked(self, now):
        """Delete expired pastes. Lock held; the old shared key is left for migrate_pastes."""
        for path in self._paste_files_locked():
            meta = self._read_paste(path)
            if meta is not None and now >= meta["expires"]:
                try:
                    path.unlink()
                except OSError:
                    pass

    def _new_paste_locked(self, text, now, ttl):
        for _ in range(8):
            key = secrets.token_urlsafe(PASTE_ID_BYTES)
            path = self._paste_path(key)
            if path.exists():
                continue
            meta = {"id": key, "text": text, "created": now, "expires": now + int(ttl), "ttl": int(ttl)}
            payload = json.dumps(meta).encode()
            _fits(payload)
            self._write(path, payload)
            self._enforce_quota(keep={path})
            return meta
        raise RuntimeError("could not allocate a paste id")

    def migrate_pastes(self):
        """The old single pastebin text becomes one paste with the default expiry, or is retired
        when empty. Called on paste-bin requests; returns the migrated paste's metadata or None."""
        with self._lock:
            old = self._paste_path(SHARED_KEY)
            try:
                raw = old.read_bytes()
            except OSError:
                return None
            try:
                body = json.loads(raw)
            except (ValueError, RecursionError):
                body = None
            text = body.get("text") if isinstance(body, dict) and isinstance(body.get("text"), str) else ""
            now = self.clock.ticks()
            self._prune_pastes_locked(now)
            meta = None
            if text.strip():
                if len(self._paste_files_locked()) >= PASTE_MAX_LIVE:
                    return None
                meta = self._new_paste_locked(text, now, PASTE_MIGRATE_TTL)
            try:
                old.unlink()
            except OSError:
                pass
            return meta

    def create_paste(self, text, ttl=None):
        if not text.strip():
            raise PasteEmpty()
        ttl = int(PASTE_TTL if ttl is None else ttl)
        with self._lock:
            now = self.clock.ticks()
            self._prune_pastes_locked(now)
            if len(self._paste_files_locked()) >= PASTE_MAX_LIVE:
                raise PasteFull()
            return self._new_paste_locked(text, now, ttl)

    def get_paste(self, key):
        """The paste's metadata and the tick it was read at. Expired ones are deleted first."""
        with self._lock:
            now = self.clock.ticks()
            path = self._paste_path(key)
            if not path.exists():
                self._prune_pastes_locked(now)
                raise PasteMissing()
            meta = self._read_paste(path)
            if meta is None or meta.get("id") != key:
                self._prune_pastes_locked(now)
                raise PasteMissing()
            if now >= meta["expires"]:
                try:
                    path.unlink()
                except OSError:
                    pass
                self._prune_pastes_locked(now)
                raise PasteExpired()
            self._prune_pastes_locked(now)
            return meta, now

    def live_pastes(self):
        """How many live (unexpired) pastes there are; expired ones are deleted on the way."""
        self.migrate_pastes()
        with self._lock:
            now = self.clock.ticks()
            self._prune_pastes_locked(now)
            return len(self._paste_files_locked())

    def clear_pastes(self):
        """Delete every file in the paste bin namespace (the notepad is its own namespace);
        returns how many were removed."""
        with self._lock:
            removed = 0
            for path in self._dir(PASTE_NAMESPACE).iterdir():
                if not path.is_file() or path.suffix == ".tmp":
                    continue
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    pass
            return removed

    # -- saves API (gallery) --------------------------------------------------

    def save(self, kind, name, payload, thumb=None, key=None, proof=None, lock_new=None, lock_next=None, marks=None):
        """Store a document plus optional pre-rendered thumbnail. Returns its metadata.

        A client may supply its own id. The Mermaid History panel mints uuids locally
        before it knows the save succeeded, and letting it keep them means the client
        never has to reconcile a local id against a server-assigned one. Overwriting a
        locked save needs its proof (see "locks" above); raises LockError otherwise.
        """
        key = key or secrets.token_hex(8)
        _fits(payload, thumb or b"")
        meta = {
            "id": key,
            "kind": kind,
            "name": name,
            "created": self.clock.ticks(),
            "size": len(payload),
            "thumb": bool(thumb),
        }
        with self._lock:
            saves = self._dir("saves")
            old = self._read_meta(confine.under(saves, key + ".meta"))
            lock = _lock_after((old or {}).get("lock"), proof, lock_new, lock_next)
            if lock:
                meta["lock"] = lock
            # Whose it is and who sees it: its first author's, kept when it is saved over.
            if old and old.get("account"):
                meta.update({k: old[k] for k in ("account", "seen_by") if k in old})
            elif marks:
                meta.update(marks)
            self._write(confine.under(saves, key + ".data"), payload)
            if thumb:
                self._write(confine.under(saves, key + ".thumb"), thumb)
            self._write(confine.under(saves, key + ".meta"), json.dumps(meta).encode())
            self._enforce_quota(keep={confine.under(saves, key + s) for s in (".data", ".thumb", ".meta")})
        return meta

    def list_saves(self):
        """Metadata only, newest first. Payloads are never read to build a listing."""
        now = self.clock.ticks()
        out = []
        for meta_path in self._dir("saves").glob("*.meta"):
            meta = self._read_meta(meta_path)
            if meta is None:
                continue
            if SAVE_TTL and now - meta.get("created", now) > SAVE_TTL:
                with self._lock:
                    # Read again under the lock: a save written over since is not expired.
                    meta = self._read_meta(meta_path)
                    if meta is not None and now - meta.get("created", now) > SAVE_TTL:
                        self._drop_save(meta["id"])
                        continue
                if meta is None:
                    continue
            out.append(meta)
        out.sort(key=lambda m: m.get("created", 0), reverse=True)
        return out

    def rename_save(self, key, name, proof=None, lock_next=None, unlock=False, force=False):
        """Rename (and, with unlock, remove the lock). force: the admin, past any lock."""
        meta_path = confine.under(self._dir("saves"), key + ".meta")
        with self._lock:
            meta = self._read_meta(meta_path)
            if meta is None:
                return None
            lock = _lock_after(meta.get("lock"), proof, None, lock_next, force)
            if name:
                meta["name"] = name
            if unlock or not lock:
                meta.pop("lock", None)
            else:
                meta["lock"] = lock
            self._write(meta_path, json.dumps(meta).encode())
        return meta

    def get_save(self, key):
        meta = self._read_meta(confine.under(self._dir("saves"), key + ".meta"))
        if meta is None:
            return None
        data = self.get("saves", key + ".data")
        if data is None:
            return None
        return meta, data

    def get_thumb(self, key):
        return self.get("saves", key + ".thumb")

    def delete_save(self, key, proof=None, force=False):
        with self._lock:
            meta = self._read_meta(confine.under(self._dir("saves"), key + ".meta"))
            if meta and meta.get("lock") and not force:
                if advance_lock(meta["lock"], proof) is None:
                    raise LockError(meta["lock"])
            return self._drop_save(key)

    def _read_meta(self, path):
        try:
            meta = json.loads(path.read_text())
        except (OSError, ValueError):
            return None  # torn write from a power cut; treat as absent
        return meta if isinstance(meta, dict) and "id" in meta else None

    def _drop_save(self, key):
        found = False
        for suffix in (".data", ".thumb", ".meta"):
            try:
                (confine.under(self._dir("saves"), key + suffix)).unlink()
                found = True
            except OSError:
                pass
        return found

    # -- quota ----------------------------------------------------------------

    # -- admin -----------------------------------------------------------------

    def usage(self):
        """Files and bytes per namespace, against the quota. For the admin page."""
        out = {"max_total": MAX_TOTAL, "save_ttl": SAVE_TTL, "namespaces": {}}
        total = 0
        for namespace in BLOB_NAMESPACES + ("saves",):
            files = size = 0
            for path in self._dir(namespace).iterdir():
                if path.is_file() and path.suffix != ".tmp":
                    try:
                        size += path.stat().st_size
                        files += 1
                    except OSError:
                        pass
            out["namespaces"][namespace] = {"files": files, "bytes": size}
            total += size
        out["total"] = total
        return out

    def clear_namespace(self, namespace):
        """Delete every blob in one of BLOB_NAMESPACES (shared scenes, rooms, files)."""
        if namespace not in BLOB_NAMESPACES:
            raise Refused(
                M(
                    "store.namespace.invalid",
                    "Invalid request. {namespace} is not a storage area of the store.",
                    namespace=str(namespace),
                )
            )
        removed = 0
        with self._lock:
            for path in self._dir(namespace).iterdir():
                if path.is_file():
                    path.unlink(missing_ok=True)
                    removed += 1
        return removed

    def _enforce_quota(self, keep=()):
        """Evict oldest-first until the whole store fits in MAX_TOTAL; never what is in `keep`
        (the item just written: _fits made sure it fits by itself).

        Called with the lock held. With no authentication anywhere on this hub, the
        quota is the only thing standing between a guest and a full SD card, so it runs
        on every write rather than on a timer.
        """
        entries = []
        total = 0
        for namespace in BLOB_NAMESPACES + ("saves",):
            for path in self._dir(namespace).iterdir():
                if not path.is_file() or path.suffix == ".tmp":
                    continue
                try:
                    stat = path.stat()
                except OSError:
                    continue
                total += stat.st_size
                entries.append((stat.st_mtime, stat.st_size, path))

        if total <= MAX_TOTAL and len(entries) <= MAX_FILES:
            return

        # mtime is fine for ordering here even though it is wall-clock derived: within
        # one boot it is monotonic, and across boots the only cost of getting the order
        # wrong is evicting the wrong old thing first.
        entries.sort()
        files = len(entries)
        for _, size, path in entries:
            if total <= MAX_TOTAL and files <= MAX_FILES:
                break
            if path in keep:
                continue
            try:
                path.unlink()
                total -= size
                files -= 1
            except OSError:
                pass


class Drop:
    """Files guests leave for each other: <id>.data with a sidecar <id>.meta (name, size, who,
    created in hubclock ticks). Bodies are streamed to disk, never held whole in memory; the
    oldest go first when the budget is reached, and each lives DROP_TTL of powered-on time."""

    def __init__(self, root, clock=None):
        self.dir = Path(root)
        self.clock = clock or hubclock.get_clock()
        self._lock = threading.Lock()
        self.budget = Budget(self.dir.parent / "drop-budget.json", self.clock)

    def _metas(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        out = []
        for path in self.dir.glob("*.meta"):
            try:
                meta = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(meta, dict) and ID_RE.match(str(meta.get("id", ""))):
                out.append(meta)
        return out

    def _remove(self, key):
        found = False
        for suffix in (".data", ".meta"):
            try:
                (confine.under(self.dir, key + suffix)).unlink()
                found = True
            except OSError:
                pass
        return found

    def _prune(self, keep=None, evict=True):
        """Expired files go; then, unless `evict` is off, the oldest until the rest fit
        DROP_MAX_TOTAL. Lock held. Pinned files (the box's own source, put there by
        install.sh) never expire or go."""
        now = self.clock.ticks()
        metas = []
        for meta in self._metas():
            if not meta.get("pinned") and DROP_TTL and now - meta.get("created", now) > DROP_TTL:
                self._remove(meta["id"])
            else:
                metas.append(meta)
        metas.sort(key=lambda m: m.get("created", 0))
        if not evict:
            return metas
        total = sum(m.get("size", 0) for m in metas)
        files = len(metas)
        for meta in metas:
            if total <= DROP_MAX_TOTAL and files <= DROP_MAX_FILES:
                break
            if meta["id"] != keep and not meta.get("pinned"):
                self._remove(meta["id"])
                total -= meta.get("size", 0)
                files -= 1
        return [m for m in metas if confine.under(self.dir, m["id"] + ".meta").exists()]

    def pin(self, src, key, name, by=""):
        """A fixed file in the drop: copied from src under id `key`, replacing an earlier pin of
        the same id; it never expires, is never evicted, and guests cannot remove it (the
        admin can). install.sh pins the box's own source this way (the AGPL's offer)."""
        if not ID_RE.match(key):
            raise Refused(BAD_ID)
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = confine.under(self.dir, key + ".tmp")
        shutil.copyfile(src, tmp)
        meta = {
            "id": key,
            "name": clean_filename(name),
            "size": tmp.stat().st_size,
            "by": str(by)[:MAX_NAME],
            "created": self.clock.ticks(),
            "pinned": True,
        }
        with self._lock:
            os.replace(tmp, confine.under(self.dir, key + ".data"))
            (confine.under(self.dir, key + ".meta")).write_text(json.dumps(meta))
        return meta

    def list(self):
        with self._lock:
            metas = self._prune()
        now = self.clock.ticks()
        return [dict(m, age=now - m.get("created", now)) for m in sorted(metas, key=lambda m: -m.get("created", 0))]

    def usage(self):
        metas = self._metas()
        return {
            "files": len(metas),
            "bytes": sum(m.get("size", 0) for m in metas),
            "max_total": DROP_MAX_TOTAL,
            "max_file": DROP_MAX_FILE,
            "ttl": DROP_TTL,
        }

    def receive(self, stream, length, name, by="", lock=None, marks=None, evict=True):
        """Stream `length` bytes from `stream` into a new drop. Returns its meta; raises
        ValueError (too large, not enough free storage) or OSError (the body stopped short).
        A caller that must not push other files out passes `evict=False`: it refuses when the
        drop is full instead of removing the oldest file."""
        if length > DROP_MAX_FILE:
            raise Refused(file_too_large())
        self.dir.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(self.dir).free < length + DROP_MIN_FREE:
            raise Refused(NO_SPACE)
        if not evict:
            with self._lock:
                metas = self._prune(evict=False)
                if len(metas) + 1 > DROP_MAX_FILES or sum(m.get("size", 0) for m in metas) + length > DROP_MAX_TOTAL:
                    raise Refused(NO_SPACE)
        key = secrets.token_urlsafe(12)
        tmp = confine.under(self.dir, key + ".tmp")
        try:
            with open(tmp, "wb") as fh:
                left = length
                while left:
                    chunk = stream.read(min(DROP_CHUNK, left))
                    if not chunk:
                        raise OSError("Upload interrupted.")
                    fh.write(chunk)
                    left -= len(chunk)
                fh.flush()
                os.fsync(fh.fileno())
            meta = {
                "id": key,
                "name": clean_filename(name),
                "size": length,
                "by": str(by).strip()[:MAX_NAME],
                "created": self.clock.ticks(),
            }
            if lock:
                meta["lock"] = lock
            meta.update(marks or {})
            with self._lock:
                os.replace(tmp, confine.under(self.dir, key + ".data"))
                (confine.under(self.dir, key + ".meta")).write_text(json.dumps(meta))
                self._prune(keep=key, evict=evict)
            return meta
        finally:
            tmp.unlink(missing_ok=True)

    def open(self, key):
        """(meta, open file) or None."""
        if not ID_RE.match(key):
            return None
        try:
            meta = json.loads((confine.under(self.dir, key + ".meta")).read_text())
            return meta, open(confine.under(self.dir, key + ".data"), "rb")
        except (OSError, ValueError):
            return None

    def delete(self, key, proof=None, force=False):
        """Remove a file: the admin (force), or a guest with the proof for a locked file.
        Nobody else: a file nobody locked stays until it expires or the admin removes it."""
        if ID_RE.match(key) is None:
            return False
        with self._lock:
            try:
                meta = json.loads((confine.under(self.dir, key + ".meta")).read_text())
            except (OSError, ValueError):
                return False
            if not force:
                if meta.get("pinned"):
                    raise LockError(None, pinned=True)
                if not meta.get("lock") or advance_lock(meta["lock"], proof) is None:
                    raise LockError(meta.get("lock"))
            return self._remove(key)


def clean_filename(name):
    """A name to show and to offer when saving: no path, no control characters."""
    name = str(name).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if c.isprintable()).strip().lstrip(".")
    return name[:MAX_FILENAME] or "file"


def _drop_disposition(name):
    """The download header for a dropped file: the shared writer, and a plain "file" when the
    stored name is one it refuses (empty, or with a NUL, CR or LF)."""
    try:
        return validate.content_disposition(name)
    except validate.Invalid:
        return validate.content_disposition("file")


def _handle_drop(handler, method, path, drop):
    from urllib.parse import unquote

    if path == "/api/drop" and method == "GET":
        me = VIEWER(handler) if VIEWER else None
        hidden = HIDDEN() if HIDDEN else set()
        _send_json(
            handler,
            200,
            {
                "files": [
                    {
                        **{k: m.get(k) for k in ("id", "name", "size", "by", "age", "seen_by")},
                        "locked": bool(m.get("lock")),
                        "pinned": bool(m.get("pinned")),
                        **({"lock_n": m["lock"]["n"]} if m.get("lock") else {}),
                    }
                    for m in drop.list()
                    if can_see(m, me) and f"drop:{m.get('id')}" not in hidden
                ],
                "max_file": DROP_MAX_FILE,
                "max_total": DROP_MAX_TOTAL,
                "ttl": DROP_TTL,
                "report_reasons": REPORT_REASONS() if REPORT_REASONS else [],
            },
        )
        return True
    if path == "/api/drop" and method == "POST":
        if handler.headers.get("Transfer-Encoding", "").lower() == "chunked":
            _send_json(handler, 411, say(NO_LENGTH))
            return True
        try:
            length = int(handler.headers.get("Content-Length", ""))
        except ValueError:
            _send_json(handler, 411, say(NO_LENGTH))
            return True
        if length <= 0:
            _send_json(handler, 400, say(M("drop.file.empty", "The file is empty. Select another file.")))
            return True
        if length > DROP_MAX_FILE:
            handler.close_connection = True  # the body is not read
            _send_json(handler, 413, say(file_too_large()))
            return True
        name = unquote(handler.headers.get("X-Drop-Name", "") or "file")
        by = unquote(handler.headers.get("X-Drop-By", "") or "")
        if not _within_share(handler, drop.budget, length, DROP_MAX_TOTAL):
            handler.close_connection = True  # the body is not read
            return True
        try:
            meta = drop.receive(
                handler.rfile,
                length,
                name,
                by,
                lock=parse_lock(handler.headers.get("X-Lock-New")),
                marks=_author_marks(handler, "drop"),
            )
        except ValueError as exc:
            handler.close_connection = True
            _send_json(handler, 507 if getattr(exc, "message", None) == NO_SPACE else 413, answer(exc))
            return True
        except OSError:
            handler.close_connection = True
            _send_json(handler, 400, say(INTERRUPTED))
            return True
        _spend(handler, drop.budget, length)
        _send_json(handler, 201, {**{k: meta[k] for k in ("id", "name", "size")}, "locked": bool(meta.get("lock"))})
        return True
    if path.startswith("/api/drop/") and method == "DELETE":
        key = path[len("/api/drop/") :]
        try:
            gone = drop.delete(key, proof=handler.headers.get("X-Lock"))
        except LockError as exc:
            if exc.pinned:
                _send_json(handler, 403, {**answer(exc), "pinned": True})
            elif exc.lock is None:
                _send_json(
                    handler,
                    403,
                    {
                        **say(
                            M(
                                "drop.unlocked",
                                "Only an administrator can remove a file that nobody locked. "
                                "The box deletes it when it expires.",
                            )
                        ),
                        "locked": False,
                    },
                )
            else:
                _send_locked(handler, exc)
            return True
        _send_json(handler, 200, {"id": key}) if gone else _send_json(handler, 404, say(DROP_GONE))
        return True
    if path.startswith("/api/drop/") and method in ("GET", "HEAD"):
        found = drop.open(path[len("/api/drop/") :])
        if found and (
            not can_see(found[0], VIEWER(handler) if VIEWER else None)
            or (HIDDEN and f"drop:{found[0].get('id')}" in HIDDEN())
        ):
            found[1].close()
            found = None
        if not found:
            _send_json(handler, 404, say(DROP_GONE))
            return True
        meta, fh = found
        with fh:
            size = os.fstat(fh.fileno()).st_size
            handler.send_response(200)
            # Whatever the name says, the browser gets bytes to save, never a page to run.
            handler.send_header("Content-Type", "application/octet-stream")
            handler.send_header("Content-Length", str(size))
            handler.send_header("Content-Disposition", _drop_disposition(meta.get("name", "file")))
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
            handler.end_headers()
            if method == "GET":
                shutil.copyfileobj(fh, handler.wfile, DROP_CHUNK)
        return True
    _send_json(handler, 405, say(BAD_METHOD))
    return True


# ---------------------------------------------------------------------------
# HTTP glue. Kept as a single `handle()` so server.py can delegate in one line
# and this module stays runnable on its own.
# ---------------------------------------------------------------------------


def _send(handler, code, body=b"", ctype="application/octet-stream", extra=None):
    handler.send_response(code)
    handler.send_header("Content-Type", validate.header_value(ctype))
    handler.send_header("Content-Length", str(len(body)))
    # No CORS on the box: everything that uses the store is on the hub's own origin, and
    # a wildcard let any website a guest visited read the drop and saves and change saves.
    # For development with Excalidraw served elsewhere, HUB_STORE_CORS names that one origin.
    if DEV_CORS:
        handler.send_header("Access-Control-Allow-Origin", DEV_CORS)
        handler.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        handler.send_header("Access-Control-Allow-Headers", "*")
    for key, value in (extra or {}).items():
        handler.send_header(key, validate.header_value(value))
    handler.end_headers()
    if body and handler.command != "HEAD":
        handler.wfile.write(body)


def _send_json(handler, code, data, extra=None):
    _send(handler, code, json.dumps(data).encode(), "application/json", extra)


def _lock_headers(handler):
    """(proof, new lock, next lock) from the request: see "locks" above."""
    h = handler.headers
    return h.get("X-Lock"), parse_lock(h.get("X-Lock-New")), parse_lock(h.get("X-Lock-Next"))


def _within_share(handler, budget, n, total):
    """Whether this person may write n more bytes today (their share of `total`); if not, the answer is sent."""
    if ADMIN and ADMIN(handler):
        return True
    left = budget.left(IDENTITY(handler) if IDENTITY else None, total)
    if left is None or n <= left:
        return True
    parts = SHARES.get(SHARE() if SHARE else "off", 1) or 1
    _send_json(handler, 429, say(share_used(f"{total / parts / 2**20:.1f}".removesuffix(".0"))))
    return False


def _spend(handler, budget, n):
    if not (ADMIN and ADMIN(handler)):
        budget.spend(IDENTITY(handler) if IDENTITY else None, n)


def _send_locked(handler, exc):
    lock = exc.lock or {}
    _send_json(handler, 403, {**answer(exc), "locked": True, **({"lock_n": lock["n"]} if "n" in lock else {})})


def _read_body(handler):
    """Raw bytes. Returns None if the body is missing or over the limit.

    The Excalidraw frontend sends no Content-Type, which is why upstream parses the
    body raw regardless of type; we do the same rather than guessing.
    """
    try:
        length = int(handler.headers.get("Content-Length", 0))
    except ValueError:
        return None
    if length <= 0 or length > MAX_BODY:
        return None
    return handler.rfile.read(length)


def _blob_get(handler, store, namespace, key):
    data = store.get(namespace, key)
    if data is None:
        _send_json(handler, 404, say(NOT_FOUND))
        return
    tag = _etag(data)
    if handler.headers.get("If-None-Match") == tag:
        # Polling clients live here: no body, no disk read on the wire.
        _send(handler, 304, b"", "application/octet-stream", {"ETag": tag})
        return
    _send(handler, 200, data, "application/octet-stream", {"ETag": tag})


# Who sees what: the hub sets these. VIEWER(handler) is the signed-in account asking, or None;
# SEEN_BY(account, app) is that account's choice for what it posts ("everyone", "users" or "me").
# A save or a dropped file made by someone signed in carries their account and, if narrower than
# everyone, their choice; the listings and the reads leave out what the asker may not see.
VIEWER = None
# IDENTITY(handler): the person asking, as the hub's keyed hash; SHARE(): the hub's storage_share. See Budget.
IDENTITY = None
SHARE = None
# ADMIN(handler): the request came through the front's administrator route (the Store pane), which sees every save.
ADMIN = None
# Reports (the hub's): the reasons a guest may give, and the keys hidden from everyone until the owner looks.
REPORT_REASONS = None
HIDDEN = None
SEEN_BY = None
# Saves tied to accounts: the admin's setting, off by default (server.py). On, a save's own account may change or remove it from any
# device, past the device lock that otherwise guards it; a guest's saves are untouched either way.
CROSS_DEVICE = None


def _author_marks(handler, app):
    me = VIEWER(handler) if VIEWER else None
    if not me:
        return {}
    seen = SEEN_BY(me, app) if SEEN_BY else "everyone"
    return {"account": me["name"], **({"seen_by": seen} if seen in ("users", "me") else {})}


def _owns_save(store, key, handler):
    """Whether the signed-in visitor is this save's own account, and the admin has turned
    cross-device saves on: past that, the device lock (store.py's S/KEY chain) still applies."""
    if not CROSS_DEVICE or not CROSS_DEVICE():
        return False
    me = VIEWER(handler) if VIEWER else None
    if not me:
        return False
    meta = store._read_meta(confine.under(store._dir("saves"), key + ".meta"))
    return bool(meta) and str(meta.get("account", "")).lower() == me["name"].lower()


def can_see(meta, me):
    seen = meta.get("seen_by")
    if seen == "users":
        return bool(me)
    if seen == "me":
        return bool(me) and str(meta.get("account", "")).lower() == me["name"].lower()
    return True


def app_kind(handler):
    """The one kind this request's app origin may see, or None for the hub's own origin.

    The web server sets APP_HEADER on each app origin's /api/saves proxy, overriding anything the
    client sent; the hub's own origin clears it. An unknown value is treated as no scope, never
    as permission to see more than the app named.
    """
    value = str(handler.headers.get(APP_HEADER, "") or "").strip().lower()
    return APP_KINDS.get(value)


def visible_to_app(meta, kind):
    return kind is None or meta.get("kind") == kind


def handle(handler, method, path, store, drop=None):
    """Route one request. Returns True if this module owned it.

    server.py calls this before its own routing; anything not matching a prefix here
    falls through to the landing page, shoutbox and board untouched.
    """
    if method == "OPTIONS" and (path.startswith(GLOBAL_PREFIX) or path.startswith("/api/saves")):
        _send(handler, 204)
        return True

    if path.startswith(GLOBAL_PREFIX + "/"):
        rest = path[len(GLOBAL_PREFIX) + 1 :]
        namespace, _, key = rest.partition("/")
        if namespace == PASTE_NAMESPACE:
            return _handle_paste(handler, method, key, store)
        if namespace in SHARED_NAMESPACES:
            return _handle_shared(handler, method, namespace, key, store)
        return _handle_blob(handler, method, rest, store)

    if path == "/api/saves" or path.startswith("/api/saves/"):
        return _handle_saves(handler, method, path, store)

    if drop is not None and (path == "/api/drop" or path.startswith("/api/drop/")):
        return _handle_drop(handler, method, path, drop)

    return False


SHARED_LARGE = M("shared.large", "This document is larger than {kb} KB. Paste a smaller one.", kb=SHARED_MAX >> 10)
SHARED_CHANGED = M("shared.changed", "Another person saved this page first. Your words are still here.")


def _handle_shared(handler, method, namespace, key, store):
    """One shared text per namespace, at the key "text": read by everyone, written by everyone."""
    if key != SHARED_KEY:
        _send_json(handler, 404, say(NOT_FOUND))
        return True
    if method == "GET":
        _blob_get(handler, store, namespace, key)
        return True
    if method == "PUT":
        data = _read_body(handler)
        if data is None:
            _send_json(handler, 413, say(body_too_large()))
            return True
        if len(data) > SHARED_MAX:
            _send_json(handler, 413, say(SHARED_LARGE))
            return True
        try:
            body = json.loads(data)
        except (ValueError, RecursionError):
            _send_json(handler, 400, say(BAD_JSON))
            return True
        if not isinstance(body, dict):
            _send_json(handler, 400, say(BAD_JSON))
            return True
        current = store.get(namespace, key)
        tag = _etag(current) if current is not None else None
        match = handler.headers.get("If-Match")
        if (match and (current is None or match != tag)) or (
            not match and handler.headers.get("If-None-Match") == "*" and current is not None
        ):
            _send_json(handler, 412, say(SHARED_CHANGED))
            return True
        # The box's own time: a phone on the hotspot can be hours out.
        body["updated"] = time.time()
        data = json.dumps(body).encode()
        try:
            store.put(namespace, key, data)
        except TooLarge as exc:
            _send_json(handler, 413, answer(exc))
            return True
        _send_json(handler, 200, {"ok": True}, {"ETag": _etag(data)})
        return True
    _send_json(handler, 405, say(BAD_METHOD))
    return True


def paste_view(meta, now):
    return {
        "id": meta["id"],
        "text": meta["text"],
        "ttl": int(meta.get("ttl", meta["expires"] - meta["created"])),
        "expires_in": max(0, int(meta["expires"] - now)),
    }


def _handle_paste(handler, method, key, store):
    """The paste bin: POST /api/v2/pastebin/ creates, GET /api/v2/pastebin/<id> reads; a paste is
    read-only, expires by hubclock ticks, and is deleted when its link is read after expiry."""
    store.migrate_pastes()
    if not key:
        if method != "POST":
            _send_json(handler, 405, say(BAD_METHOD))
            return True
        data = _read_body(handler)
        if data is None:
            _send_json(handler, 413, say(body_too_large()))
            return True
        if len(data) > PASTE_MAX * 6 + 4096:
            _send_json(handler, 413, say(PASTE_LARGE))
            return True
        try:
            body = json.loads(data)
        except (ValueError, RecursionError):
            _send_json(handler, 400, say(BAD_JSON))
            return True
        if not isinstance(body, dict) or not isinstance(body.get("text"), str):
            _send_json(handler, 400, say(BAD_JSON))
            return True
        text = body["text"]
        if not text.strip():
            _send_json(handler, 400, say(PASTE_EMPTY))
            return True
        size = len(text.encode("utf-8"))
        if size > PASTE_MAX:
            _send_json(handler, 413, say(PASTE_LARGE))
            return True
        if not _within_share(handler, store.budget, size, MAX_TOTAL):
            return True
        try:
            meta = store.create_paste(text)
        except PasteEmpty as exc:
            _send_json(handler, 400, answer(exc))
            return True
        except TooLarge as exc:
            _send_json(handler, 413, answer(exc))
            return True
        except PasteFull as exc:
            _send_json(handler, 507, answer(exc))
            return True
        _spend(handler, store.budget, size)
        _send_json(
            handler,
            201,
            {
                "id": meta["id"],
                "path": f"/notepad.html#paste={meta['id']}",
                "ttl": meta["ttl"],
                "expires_in": meta["expires"] - meta["created"],
            },
        )
        return True
    if not ID_RE.match(key):
        _send_json(handler, 400, say(BAD_ID))
        return True
    if method == "GET":
        try:
            meta, now = store.get_paste(key)
        except PasteExpired as exc:
            _send_json(handler, 410, answer(exc))
            return True
        except PasteMissing as exc:
            _send_json(handler, 404, answer(exc))
            return True
        view = paste_view(meta, now)
        view["path"] = f"/notepad.html#paste={meta['id']}"
        _send_json(handler, 200, view)
        return True
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        _send_json(handler, 405, say(PASTE_READ_ONLY))
        return True
    _send_json(handler, 405, say(BAD_METHOD))
    return True


def _handle_blob(handler, method, rest, store):
    parts = rest.split("/")
    namespace = parts[0]
    if namespace not in BLOB_NAMESPACES:
        return False

    key = parts[1] if len(parts) > 1 and parts[1] else None

    if key is not None and not ID_RE.match(key):
        _send_json(handler, 400, say(BAD_ID))
        return True

    if method == "GET" and key:
        _blob_get(handler, store, namespace, key)
        return True

    # Upstream: POST /scenes mints an id, PUT /rooms/:id and /files/:id take one.
    if method == "POST" and namespace == "scenes" and key is None:
        data = _read_body(handler)
        if data is None:
            _send_json(handler, 413, say(body_too_large()))
            return True
        if not _within_share(handler, store.budget, len(data), MAX_TOTAL):
            return True
        try:
            key = store.create_scene(data)
        except TooLarge as exc:
            _send_json(handler, 413, answer(exc))
            return True
        _spend(handler, store.budget, len(data))
        _send_json(handler, 201, {"id": key})
        return True

    if method == "PUT" and key and namespace in ("rooms", "files"):
        data = _read_body(handler)
        if data is None:
            _send_json(handler, 413, say(body_too_large()))
            return True
        if not _within_share(handler, store.budget, len(data), MAX_TOTAL):
            return True
        try:
            store.put(namespace, key, data)
        except TooLarge as exc:
            _send_json(handler, 413, answer(exc))
            return True
        _spend(handler, store.budget, len(data))
        _send_json(handler, 200, {"id": key})
        return True

    _send_json(handler, 405, say(BAD_METHOD))
    return True


def _with_state(store, meta):
    """Metadata plus the stored document, decoded if it is JSON."""
    out = dict(meta)
    data = store.get("saves", meta["id"] + ".data")
    if data is None:
        out["state"] = None
        return out
    try:
        out["state"] = json.loads(data)
    except (ValueError, RecursionError):
        out["state"] = data.decode("utf-8", "replace")
    return out


def _handle_saves(handler, method, path, store):
    kind = app_kind(handler)
    if path == "/api/saves":
        if method == "GET":
            me = VIEWER(handler) if VIEWER else None
            saves = [m for m in store.list_saves() if can_see(m, me) and visible_to_app(m, kind)]
            if "full=1" in (handler.path.split("?", 1)[1] if "?" in handler.path else ""):
                # Opt-in: the listing normally stays metadata-only so a gallery costs
                # one small read per entry. Text documents are cheap enough to inline,
                # which saves the client an N+1 round trip on a hotspot.
                saves = [_with_state(store, meta) for meta in saves]
            _send_json(
                handler,
                200,
                {
                    "now": store.clock.ticks(),
                    "ttl": SAVE_TTL,
                    "saves": [public_meta(m) for m in saves],
                },
            )
            return True
        if method == "POST":
            _create_save(handler, store, kind)
            return True
        _send_json(handler, 405, say(BAD_METHOD))
        return True

    rest = path[len("/api/saves/") :].split("/")
    key = rest[0]
    if not ID_RE.match(key):
        _send_json(handler, 400, say(BAD_ID))
        return True

    wants_thumb = len(rest) > 1 and rest[1] == "thumb"

    if kind is not None:
        # The app origin sees its own kind only: another app's id is simply not found, so its
        # existence, name and thumbnail do not leak through this origin.
        meta = store._read_meta(confine.under(store._dir("saves"), key + ".meta"))
        if meta is None or not visible_to_app(meta, kind):
            _send_json(handler, 404, say(NOT_FOUND))
            return True

    if method == "GET" and wants_thumb:
        # Seen by whoever may see the save itself: ids travel in the clear on a plain-HTTP hotspot.
        meta = store._read_meta(confine.under(store._dir("saves"), key + ".meta"))
        seen = meta is not None and ((ADMIN and ADMIN(handler)) or can_see(meta, VIEWER(handler) if VIEWER else None))
        thumb = store.get_thumb(key) if seen else None
        if thumb is None:
            _send_json(handler, 404, say(NOT_FOUND))
        else:
            # Thumbnails are whatever the browser uploaded. Served as an opaque
            # download rather than inline: everything on this hub shares one origin,
            # so a stored SVG rendered in place would run script against the shoutbox.
            _send(
                handler,
                200,
                thumb,
                "application/octet-stream",
                {"X-Content-Type-Options": "nosniff", "Content-Disposition": "attachment"},
            )
        return True

    if method == "GET":
        meta = store._read_meta(confine.under(store._dir("saves"), key + ".meta"))
        if meta is None or not can_see(meta, VIEWER(handler) if VIEWER else None):
            _send_json(handler, 404, say(NOT_FOUND))
            return True
        payload = public_meta(_with_state(store, meta))
        payload["now"] = store.clock.ticks()
        _send_json(handler, 200, payload)
        return True

    if method == "PATCH":
        raw = _read_body(handler)
        try:
            body = json.loads(raw) if raw else {}
        except (ValueError, RecursionError):
            body = {}
        if not isinstance(body, dict):
            body = {}
        name = str(body.get("name", "")).strip()[:MAX_NAME]
        unlock = body.get("unlock") is True
        proof, _, nxt = _lock_headers(handler)
        if not name and not unlock and not nxt:
            _send_json(handler, 400, say(NAME_REQUIRED))
            return True
        try:
            meta = store.rename_save(
                key, name, proof=proof, lock_next=nxt, unlock=unlock, force=_owns_save(store, key, handler)
            )
        except LockError as exc:
            _send_locked(handler, exc)
            return True
        _send_json(handler, 200, public_meta(meta)) if meta else _send_json(handler, 404, say(NOT_FOUND))
        return True

    if method == "DELETE":
        try:
            gone = store.delete_save(key, proof=_lock_headers(handler)[0], force=_owns_save(store, key, handler))
        except LockError as exc:
            _send_locked(handler, exc)
            return True
        if gone:
            _send_json(handler, 200, {"id": key})
        else:
            _send_json(handler, 404, say(NOT_FOUND))
        return True

    _send_json(handler, 405, say(BAD_METHOD))
    return True


def _create_save(handler, store, kind=None):
    raw = _read_body(handler)
    if raw is None:
        _send_json(handler, 413, say(body_too_large()))
        return
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):  # RecursionError: JSON nested deeper than Python recurses
        _send_json(handler, 400, say(BAD_JSON))
        return
    if not isinstance(payload, dict):
        _send_json(handler, 400, say(BAD_JSON))
        return

    state = payload.get("state")
    if state is None:
        _send_json(handler, 400, say(M("store.state.required", "Invalid save. The request has no drawing state.")))
        return

    # An app origin's fixed header wins over the body: a script on /svg/ cannot write, say, an
    # Excalidraw save that the Excalidraw origin would then trust as its own.
    kind = kind or str(payload.get("kind", "unknown")).strip()[:MAX_KIND] or "unknown"
    name = str(payload.get("name", "")).strip()[:MAX_NAME] or "untitled"

    key = payload.get("id")
    if key is not None:
        key = str(key)
        if not ID_RE.match(key):
            _send_json(handler, 400, say(BAD_ID))
            return
        if kind is not None:
            # An app origin may save over its own kind only: choosing another app's id must not
            # move that row into this app (or replace the other app's drawing with this one).
            old = store._read_meta(confine.under(store._dir("saves"), key + ".meta"))
            if old is not None and old.get("kind") != kind:
                _send_json(handler, 404, say(NOT_FOUND))
                return

    thumb = None
    if payload.get("thumb"):
        # Data URL or bare base64, whichever the client finds easier to produce.
        import base64

        blob = str(payload["thumb"])
        if "," in blob and blob.startswith("data:"):
            blob = blob.split(",", 1)[1]
        try:
            thumb = base64.b64decode(blob, validate=True)
        except (ValueError, TypeError):
            thumb = None
        if kind == "svgedit" and thumb is None:
            _send_json(handler, 400, say(THUMB_NOT_PNG))
            return

    if thumb is not None and kind == "svgedit":
        if len(thumb) > THUMB_MAX:
            _send_json(handler, 400, say(THUMB_LARGE))
            return
        if not thumb.startswith(PNG_MAGIC):
            _send_json(handler, 400, say(THUMB_NOT_PNG))
            return

    body = json.dumps(state).encode()
    cost = len(body) + len(thumb or b"")
    if not _within_share(handler, store.budget, cost, MAX_TOTAL):
        return
    proof, new, nxt = _lock_headers(handler)
    try:
        meta = store.save(
            kind,
            name,
            body,
            thumb,
            key,
            proof=proof,
            lock_new=new,
            lock_next=nxt,
            marks=_author_marks(handler, "saves"),
        )
    except LockError as exc:
        _send_locked(handler, exc)
        return
    except TooLarge as exc:
        _send_json(handler, 413, answer(exc))
        return
    _spend(handler, store.budget, cost)
    _send_json(handler, 201, public_meta(meta))


if __name__ == "__main__":
    import sys

    if len(sys.argv) == 5 and sys.argv[1] == "pin-drop":
        # store.py pin-drop STATE_DIR FILE NAME: install.sh, as the hub user, pinning the
        # box's own source into the file drop.
        state = Path(sys.argv[2])
        meta = Drop(state / "drop", hubclock.HubClock(state / "clock.json")).pin(
            sys.argv[3], "irate-box-source", sys.argv[4], by="this box"
        )
        print(f"pinned {meta['name']} ({meta['size']} bytes) in the file drop")
        sys.exit(0)
    from http.server import BaseHTTPRequestHandler, HTTPServer

    STATE = Path(os.environ.get("HUB_STORE_DIR", Path(__file__).resolve().parents[2] / "store-state"))
    CLOCK = hubclock.HubClock(STATE / "clock.json")
    STORE = Store(STATE / "store", CLOCK)
    PORT = int(os.environ.get("PORT", 8090))

    class StoreHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _dispatch(self, method):
            path = self.path.split("?")[0]
            if not handle(self, method, path, STORE):
                _send_json(self, 404, say(M("hub.not-found", "Not found.")))

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_PUT(self):
            self._dispatch("PUT")

        def do_DELETE(self):
            self._dispatch("DELETE")

        def do_PATCH(self):
            self._dispatch("PATCH")

        def do_OPTIONS(self):
            self._dispatch("OPTIONS")

    CLOCK.start()
    print(f"Store running at http://0.0.0.0:{PORT}{GLOBAL_PREFIX} and /api/saves")
    print(f"State in {STATE}")
    try:
        # Run alone for development only; the hub imports the store.
        HTTPServer(("0.0.0.0", PORT), StoreHandler).serve_forever()  # nosec B104
    finally:
        CLOCK.stop()
