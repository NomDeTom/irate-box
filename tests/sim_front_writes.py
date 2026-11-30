# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The front and TLS files are written only when they change (notes: box-doctor-hardening-plan Part 2, step 6),
offline: tls._write leaves an identical file alone (its inode, mtime and bytes); nginx_front.prepare renders the
same bytes for the same inputs, reuses that bundle and keeps one in the staging folder; and install.sh sends the
front, its logins, hub.env and install-options through write_if_changed rather than rewriting them.
python3 tests/sim_front_writes.py"""

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
T = Path(tempfile.mkdtemp(prefix="front-writes-"))
etc, state, stage = T / "etc", T / "state", T / "stage"
for p in (etc, state, stage):
    p.mkdir(parents=True)
os.environ.update(HUB_ETC_DIR=str(etc), HUB_STATE_DIR=str(state), HUB_CODE_DIR=str(REPO))
stage.chmod(0o700)
sys.path.insert(0, str(REPO))
from irate_box import durable
from irate_box.root import nginx_front, tls

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info!r}"))
    fails += not cond


path = etc / "tls" / "ports.json"
tls._write(path, '{"http": {}}\n', 0o644)
before = path.stat()
check("a new TLS file is written", path.read_text() == '{"http": {}}\n' and before.st_ino, before)

path.stat()
time.sleep(0.01)
tls._write(path, '{"http": {}}\n', 0o644)
after = path.stat()
check(
    "the same words and mode: the file is left alone (same inode, mtime and bytes)",
    after.st_ino == before.st_ino and after.st_mtime_ns == before.st_mtime_ns and path.read_text() == '{"http": {}}\n',
    (before.st_ino, after.st_ino, before.st_mtime_ns, after.st_mtime_ns),
)

tls._write(path, '{"http": {}}\n', 0o600)
same = path.stat()
check(
    "a mode-only change: chmod, not a rewrite",
    same.st_ino == after.st_ino and same.st_mode & 0o777 == 0o600 and same.st_mtime_ns == after.st_mtime_ns,
    (same.st_ino, after.st_ino, oct(same.st_mode & 0o777)),
)

tls._write(path, '{"http": {"main": "8080"}}\n', 0o644)
check(
    "different words: a new file",
    path.read_text() == '{"http": {"main": "8080"}}\n' and path.stat().st_ino != same.st_ino,
    path.read_text(),
)

template = stage / "template.conf"
template.write_text("server {\n\tlisten @PORT@;\n}\n")
values = {"PORT": "80"}
first = nginx_front.prepare(template, stage, values, "commit-one")
manifest, site = nginx_front.read_bundle(first)
check(
    "a prepared bundle: the render, and the generation taken from the render's own inputs",
    site.read_bytes() == first.joinpath("site.conf").read_bytes()
    and manifest["generation"] in site.read_text()
    and manifest["source"] == "commit-one",
    manifest,
)
site_before, manifest_before = site.stat(), (first / "manifest.json").stat()
time.sleep(0.01)
second = nginx_front.prepare(template, stage, values, "commit-one")
check(
    "the same template, settings and commit: the same bundle, nothing written",
    second == first
    and (first / "site.conf").stat().st_mtime_ns == site_before.st_mtime_ns
    and (first / "manifest.json").stat().st_mtime_ns == manifest_before.st_mtime_ns,
    (site_before.st_mtime_ns, (first / "site.conf").stat().st_mtime_ns),
)
bundles = [p for p in stage.iterdir() if p.name.startswith("nginx-")]
check("  and one bundle in the staging folder", bundles == [first], bundles)

third = nginx_front.prepare(template, stage, values, "commit-two")
bundles = [p for p in stage.iterdir() if p.name.startswith("nginx-")]
check(
    "a changed input: a new bundle, the earlier one left for any transaction that names it",
    third != first and set(bundles) == {first, third},
    (third, bundles),
)
third_generation = nginx_front.read_bundle(third)[0]["generation"]
changed = nginx_front.prepare(template, stage, {"PORT": "8080"}, "commit-two")
check(
    "a changed setting: a different generation",
    nginx_front.read_bundle(changed)[0]["generation"] != third_generation,
)

# The transaction's snapshot: a hard link for a file every writer replaces by rename, a copy for ca.srl, which
# openssl writes in place. A rollback restores the old contents of both.
tx, live, srl = T / "tx", T / "live.conf", T / "ca.srl"
live.write_text("old\n")
srl.write_text("1\n")
nginx_front.begin(tx, [live, srl])
snap = tx / "previous" / "0"
check("a front file's snapshot is a hard link (same inode, no copy)", snap.stat().st_ino == live.stat().st_ino, snap)
check(
    "  ca.srl is copied, as openssl writes it in place",
    (tx / "previous" / "1").stat().st_ino != srl.stat().st_ino,
)
durable.write_checked(live, "new\n")
durable.write_checked(srl, "2\n")
nginx_front.recover(tx)
check(
    "a rollback restores both, sharing no inode risk with the rewrite",
    live.read_text() == "old\n" and srl.read_text() == "1\n",
    (live.read_text(), srl.read_text()),
)
check("  and the transaction is restored", nginx_front.transaction_state(tx)["state"] == "restored")


# A rollback on a box that had no hub must not probe the hub: on a first install the restore is
# what it should be, and probing left it marked for console recovery (bench Lyra, 2026-11-05).
def good_runner(*_argv):
    return type("R", (), {"returncode": 0})()


tx_first, first_site, first_env = T / "tx-first", T / "first-site.conf", T / "first-hub.env"
nginx_front.begin(tx_first, [first_site, first_env])
calls = []
check(
    "a first-install rollback restores without probing the hub",
    nginx_front.rollback(tx_first, runner=good_runner, probe=lambda _s: calls.append(_s)) is True
    and nginx_front.transaction_state(tx_first)["state"] == "restored"
    and calls == [],
    calls,
)
tx_hub, hub_site, hub_env = T / "tx-hub", T / "hub-site.conf", T / "hub.env"
hub_site.write_text("server {}\n")
hub_env.write_text("PORT=80\n")
nginx_front.begin(tx_hub, [hub_site, hub_env])


def bad_probe(_settings):
    raise ValueError("the hub did not answer")


try:
    nginx_front.rollback(tx_hub, runner=good_runner, probe=bad_probe)
except ValueError as exc:
    refused = "console recovery" in str(exc)
else:
    refused = False
check(
    "a rollback on a box that had a hub still probes it and says console recovery when it fails",
    refused and nginx_front.transaction_state(tx_hub)["state"] == "recovery-required",
)

# A rerun after a forward step failed: the journal is recovery-required because the hub probe failed,
# the hub is still dead, and begin must not ask it again. It still restores the snapshot and runs nginx -t;
# the forward path probes the hub once it has started it.
rerun = T / "rerun"
rerun.mkdir()
tx_rerun, rerun_site, rerun_env = T / "tx-rerun", rerun / "irate-box.conf", rerun / "hub.env"
rerun_site.write_text("old site\n")
rerun_env.write_text("PORT=80\n")
nginx_front.begin(tx_rerun, [rerun_site, rerun_env])
try:
    nginx_front.rollback(tx_rerun, runner=good_runner, probe=bad_probe)
except ValueError:
    pass
check(
    "the failed run leaves the rerun's journal recovery-required",
    nginx_front.transaction_state(tx_rerun)["state"] == "recovery-required",
)
# The failed candidate's files, as a partial run would leave them (a replace, as the front's writers do).
durable.write_checked(rerun_site, "candidate that failed\n")
durable.write_checked(rerun_env, "PORT=8080\n")
calls, probed = [], []


def rerun_runner(*argv):
    calls.append(argv)
    return type("R", (), {"returncode": 0})()


def dead_hub(settings):
    probed.append(settings)
    raise ValueError("irate-box.service is failed")


old_system, old_health, old_argv = nginx_front.system, nginx_front.health, sys.argv
nginx_front.system, nginx_front.health = rerun_runner, dead_hub
try:
    sys.argv = ["nginx_front", "begin", str(tx_rerun), str(rerun_site), str(rerun_env)]
    try:
        nginx_front.main()
        rerun_error = None
    except ValueError as exc:
        rerun_error = str(exc)
finally:
    nginx_front.system, nginx_front.health, sys.argv = old_system, old_health, old_argv
check(
    "a rerun with a recovery-required journal and a dead hub: the snapshot is restored, nginx -t runs, and it prepares",
    rerun_error is None
    and nginx_front.transaction_state(tx_rerun)["state"] == "prepared"
    and rerun_site.read_text() == "old site\n"
    and rerun_env.read_text() == "PORT=80\n"
    and ("nginx", "-t", "-q") in calls
    and probed == [],
    (
        rerun_error,
        nginx_front.transaction_state(tx_rerun),
        rerun_site.read_text(),
        rerun_env.read_text(),
        calls,
        probed,
    ),
)
check(
    "  the transaction stays private (0700 directory, no group or other access on the journal)",
    tx_rerun.stat().st_mode & 0o077 == 0 and (tx_rerun / "journal.json").stat().st_mode & 0o077 == 0,
    (oct(tx_rerun.stat().st_mode), oct((tx_rerun / "journal.json").stat().st_mode)),
)

# Even on a rerun, a restored front that nginx rejects is not accepted.
bad = T / "bad"
bad.mkdir()
tx_bad, bad_site, bad_env = T / "tx-bad", bad / "irate-box.conf", bad / "hub.env"
bad_site.write_text("old\n")
bad_env.write_text("PORT=80\n")
nginx_front.begin(tx_bad, [bad_site, bad_env])
try:
    nginx_front.rollback(tx_bad, runner=good_runner, probe=bad_probe)
except ValueError:
    pass


def failing_nginx(*argv):
    return type("R", (), {"returncode": 1 if argv[:2] == ("nginx", "-t") else 0})()


nginx_front.system, nginx_front.health, old_argv = failing_nginx, dead_hub, sys.argv
try:
    sys.argv = ["nginx_front", "begin", str(tx_bad), str(bad_site), str(bad_env)]
    try:
        nginx_front.main()
    except ValueError as exc:
        refused_rerun = "console recovery" in str(exc)
    else:
        refused_rerun = False
finally:
    nginx_front.system, nginx_front.health, sys.argv = old_system, old_health, old_argv
check(
    "  a rerun still refuses a restored front that nginx -t rejects, leaving console recovery",
    refused_rerun and nginx_front.transaction_state(tx_bad)["state"] == "recovery-required",
    (refused_rerun, nginx_front.transaction_state(tx_bad)["state"]),
)

inst = (REPO / "install.sh").read_text()
check("install.sh has the write-if-changed helper", "write_if_changed() {" in inst and 'cmp -s "$tmp" "$path"' in inst)
for call in (
    'write_if_changed "$ETC/hub.env" 644',
    'write_if_changed "$ETC/install-options" 644',
):
    check(f"  {call}", call in inst, call)
check(
    "  a repeat install keeps the htpasswd hash when it still verifies the password",
    'openssl passwd -6 -salt "$salt" -stdin' in inst and 'hash="${existing#*:}"' in inst,
)
check(
    "  the hub's own copy of install-options is installed after a compare, never through the hub's folder",
    'if ! cmp -s "$ETC/install-options" "$STATE/install-options"; then' in inst
    and 'install -m 644 "$ETC/install-options" "$STATE/install-options"' in inst,
)
check(
    "  the generation names the front's secrets too",
    'front_id="$(git -C "${SRC:-$CODE}" rev-parse HEAD 2>/dev/null || echo installed-source)-$(printf' in inst
    and '"$FRONT_SECRET" "$VIA_SECRET" "$hash" | sha256sum' in inst,
)
check(
    "  a first install's InspIRCd key reads a file that is not there yet without stopping",
    "irate-box.conf 2>/dev/null | head -1 || true" in inst,
)
check(
    "  InspIRCd's moment-long config check captures timeout's 124 instead of stopping at it",
    "rc=0\n\t\ttimeout 4 runuser -u irc -- /usr/sbin/inspircd" in inst and "|| rc=$?" in inst,
)
check(
    "  the collaboration relay's unit is written only when its app is there",
    'if [ -f "$ROOM/dist/index.js" ]; then\n\t\tcat >/etc/systemd/system/excalidraw-room.service' in inst
    and '[ "$WITH_COLLAB" = 1 ] && [ -f "$ROOM/dist/index.js" ] && units+=(excalidraw-room)' in inst,
)
check(
    "  the secrets are not in python3's arguments",
    '"$FRONT_SECRET" "$VIA_SECRET" "$hash" <<' not in inst and '"$ETC/front-secret.env" "$front_hash" <<' in inst,
)
check(
    "  the front's four files are written together through write-batch",
    'nginx_prepare write-batch "$front_plan"' in inst
    and '"path": site, "text": open(site_src).read(), "mode": 0o644' in inst
    and '"path": front, "text": front_text, "mode": 0o600' in inst
    and '"path": via, "text": via_text, "mode": 0o600' in inst
    and '"path": logins, "text": f"admin:{hash_}\\n", "mode": 0o640, "group": group' in inst,
)
nf = (REPO / "irate_box/root/nginx_front.py").read_text()
check(
    "  nginx_front has the write-batch command, using durable.write_batch",
    'command == "write-batch"' in nf and "durable.write_batch(entries)" in nf,
)
for rewrites in (
    '>"$NGINX_FRONT"',
    '>"$NGINX_VIA"',
    'cat >"$ETC/hub.env"',
    '} >"$ETC/install-options"',
    '>"$UNCLAIMED_MARK"',
    '>"$ETC/front-secret.env"',
):
    check(f"  no in-place rewrite left: {rewrites}", rewrites not in inst, rewrites)

shutil.rmtree(T, ignore_errors=True)
print("ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
