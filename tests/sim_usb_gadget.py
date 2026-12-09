# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""USB networking (root/usbgadget.py), offline: a fake configfs and /sys, the gadget tree the
service writes (NCM plus ACM, the machine's MACs, the UDC), the owner's setting (on by default on a
Lyra, off elsewhere), the pinned source fetch and its sha256 check, and the Box doctor's finding
when it is on but the gadget did not come up. python3 tests/sim_usb_gadget.py"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
T = Path(tempfile.mkdtemp(prefix="usb-gadget-"))
os.environ.update(
    HUB_ETC_DIR=str(T / "etc"),
    HUB_STATE_DIR=str(T / "state"),
    HUB_SYSFS=str(T / "sys"),
    HUB_CONFIGFS=str(T / "config"),
    HUB_DEVICE_TREE=str(T / "dt"),
    HUB_USB_GADGET_RUN=str(T / "run"),
    HUB_KITS_ROOT=str(T / "kits"),
    HUB_CODE_DIR=str(T / "code"),
    HUB_GADGET_SRC=str(T / "src"),
    HUB_MACHINE_ID=str(T / "machine-id"),
    HUB_DNSMASQ_BIN=str(T / "dnsmasq"),
    HUB_MKFS_VFAT="mkfs.vfat",
    HUB_MCOPY="mcopy",
    HUB_MDIR="mdir",
)
for d in (
    "etc",
    "state",
    "sys/class/udc",
    "sys/class/net",
    "sys/class/tty",
    "config",
    "dt",
    "run",
    "kits",
    "code/gadget",
    "code/toolkits",
    "src",
):
    (T / d).mkdir(parents=True, exist_ok=True)
(T / "dt" / "model").write_bytes(b"Luckfox Lyra Zero W\x00")
(T / "machine-id").write_text("machine-one\n")
(T / "dnsmasq").write_text("")
(T / "sys/class/udc/ff740000.usb").write_text("")
for m in ("u_ether", "usb_f_ncm", "u_serial", "usb_f_acm", "usb_f_mass_storage"):
    (T / "sys/module" / m).mkdir(parents=True)
(T / "sys/class/net/usb0").mkdir()
(T / "sys/class/tty/ttyGS0").mkdir()
for f in ("Makefile", "dkms.conf"):
    shutil.copyfile(REPO / "gadget" / f, T / "code" / "gadget" / f)

sys.path.insert(0, str(REPO))
from irate_box.finding import message_ids
from irate_box.hub import store
from irate_box.root import health, usbgadget

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info}"))
    fails += not cond


class Answer:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.data


ran = []


def fake_run(cmd, timeout=120):
    ran.append(cmd)
    return mock.Mock(returncode=0, stdout="", stderr="")


usbgadget.run = fake_run
usbgadget.start_children = lambda: []

# The setting: on for a Lyra, off elsewhere, and the file wins once chosen.
check("a Lyra: USB networking is on by default", usbgadget.load_settings()["on"] is True)
check("  and it is not yet an administrator's choice", usbgadget.chosen() is False)
(T / "dt" / "model").write_bytes(b"Some other board\x00")
check("another board: off by default", usbgadget.load_settings()["on"] is False)
(T / "dt" / "model").write_bytes(b"Luckfox Lyra Zero W\x00")
(T / "machine-id").write_text("machine-one\n")
(T / "dnsmasq").write_text("")

# The gadget tree the service writes.
ok, why, children = usbgadget.setup(sleep=lambda _: None)
g = T / "config/usb_gadget/irate"
check("setup: the gadget is composed", ok, why)
check("  vendor and product", (g / "idVendor").read_text() == "0x1d6b" and (g / "idProduct").read_text() == "0x0104")
check(
    "  its strings",
    (g / "strings/0x409/manufacturer").read_text() == "irate-box"
    and (g / "strings/0x409/product").read_text() == "irate-box USB networking",
)
check(
    "  the config",
    (g / "configs/c.1/MaxPower").read_text() == "250"
    and (g / "configs/c.1/strings/0x409/configuration").read_text() == "USB networking",
)
dev, host = usbgadget.macs()
check(
    "  NCM with the machine's own locally administered MACs",
    (g / "functions/ncm.usb0/dev_addr").read_text() == dev
    and (g / "functions/ncm.usb0/host_addr").read_text() == host
    and dev != host
    and all(int(m.split(":")[0], 16) & 0x03 == 0x02 for m in (dev, host)),
    (dev, host),
)
other = usbgadget.macs("machine-two")
check("  another machine id: another pair", other != (dev, host) and other[0] != other[1], other)
conf = usbgadget.dnsmasq_conf()
check(
    "  the DHCP answer is an address only: no router, no DNS, no wildcard",
    "option:router" not in conf
    and "option:dns-server" not in conf
    and "address=/#/" not in conf
    and "dhcp-option=3" in conf
    and "dhcp-option=6" in conf,
    conf,
)
check("  ACM too", (g / "functions/acm.usb0").is_dir())
check(
    "  both linked into the config",
    (g / "configs/c.1/ncm.usb0").is_symlink() and (g / "configs/c.1/acm.usb0").is_symlink(),
)
check("  bound to the board's UDC", (g / "UDC").read_text() == "ff740000.usb")
check(
    "  usb0 addressed and up",
    ["ip", "addr", "replace", "192.168.7.1/24", "dev", "usb0"] in ran and ["ip", "link", "set", "usb0", "up"] in ran,
)
st = usbgadget.status()
check("status: on, peripheral, up", st["peripheral"] and st["settings"]["on"] and st["up"], st)
check(
    "  the functions and the address",
    st["gadget"]["functions"] == ["acm.usb0", "ncm.usb0"] and st["gadget"]["address"] == "192.168.7.1/24",
    st["gadget"],
)
check("  gadget_state says up too", usbgadget.gadget_state()["up"] is True)

# The doctor: up, down, off, and no peripheral port.
found = health.check_usb_gadget(st)
check(
    "the doctor: up is an ok finding naming the address and the console",
    found and found[0]["status"] == "ok" and "usb-gadget.ok" in message_ids(found[0]),
    found,
)
groups = health.usb_gadget_groups(st)
check(
    "  the setting's group: on, with both choices",
    groups
    and groups[0]["current"] == "on"
    and [o["choice"] for o in groups[0]["options"]] == ["usb-gadget:on", "usb-gadget:off"],
    groups,
)
down = dict(st, up=False, why="u_ether: could not be fetched (offline)", modules={"u_ether": False})
found = health.check_usb_gadget(down)
check(
    "  down: a problem, the why in the evidence, and a restart",
    found
    and found[0]["status"] == "problem"
    and "usb-gadget.down" in message_ids(found[0])
    and found[0]["actions"][0]["choice"] == "unit-restart:irate-box-usb-gadget.service"
    and any("offline" in e for e in found[0]["evidence"]),
    found,
)
off = dict(st, settings={"on": False})
check(
    "  off: no finding, and the group still offers it",
    health.check_usb_gadget(off) == [] and health.usb_gadget_groups(off)[0]["current"] == "off",
)
nodns = dict(st, dnsmasq=False)
found = health.check_usb_gadget(nodns)
check(
    "  dnsmasq missing: a problem naming dnsmasq-base",
    found and found[0]["status"] == "problem" and "usb-gadget.dnsmasq" in message_ids(found[0]),
    found,
)
starting = dict(st, up=False, why="starting")
found = health.check_usb_gadget(starting)
check(
    "  starting: a note, not a problem",
    found and found[0]["status"] == "note" and "usb-gadget.starting" in message_ids(found[0]),
    found,
)
host = dict(st, peripheral=False)
check(
    "  a host port: no finding and no group",
    health.check_usb_gadget(host) == [] and health.usb_gadget_groups(host) == [],
)

# The choice is saved and applied to the live gadget, without a service restart.
ran.clear()
said = usbgadget.set_option("off")
check(
    "set off: saved and the tree unbound, with no systemctl",
    usbgadget.load_settings()["on"] is False
    and not (T / "config/usb_gadget/irate").exists()
    and not any(cmd and cmd[0] == "systemctl" for cmd in ran),
    (said, ran),
)
ran.clear()
said = usbgadget.set_option("on")
check(
    "set on: saved and the tree bound again, with no systemctl",
    usbgadget.load_settings()["on"] is True
    and (T / "config/usb_gadget/irate/UDC").read_text() == "ff740000.usb"
    and (T / "config/usb_gadget/irate/configs/c.1/ncm.usb0").is_symlink()
    and not any(cmd and cmd[0] == "systemctl" for cmd in ran),
    (said, ran),
)

# A service look between the save and the helper's apply must not compose twice.
usbgadget.save_settings(on=False)
usbgadget._tick([], sleep=lambda _: None)
real_compose = usbgadget._compose
count = {"n": 0}


def counting_compose(*args, **kwargs):
    count["n"] += 1
    return real_compose(*args, **kwargs)


usbgadget._compose = counting_compose
usbgadget.save_settings(on=True)
usbgadget._tick([], sleep=lambda _: None)
after_service = count["n"]
usbgadget.apply(sleep=lambda _: None)
check(
    "a service look between the save and apply: one compose, and the helper's apply does not make a second",
    after_service == 1 and count["n"] == 1,
    (after_service, count["n"]),
)
usbgadget._compose = real_compose

# A failed change is remembered for this boot: the service does not retry it every look.
usbgadget.BOOT_ID = T / "boot_id"
usbgadget.BOOT_ID.write_text("boot-usb\n")
usbgadget.clear_failure()
usbgadget.save_settings(on=True, drive=True)
real_prepare = usbgadget._prepare
usbgadget._prepare = lambda settings, log=print: (["ff740000.usb"], None)
composes = {"n": 0}


def failing_compose(settings, udcs, *args, **kwargs):
    if settings.get("drive"):
        composes["n"] += 1
        return False, "configfs: stood in failure", []
    return real_compose(settings, udcs, *args, **kwargs)


usbgadget._compose = failing_compose
for _ in range(3):
    usbgadget._tick([], sleep=lambda _: None)
st = usbgadget.status()
check(
    "a failed compose is tried once in a boot, and status says it failed",
    composes["n"] == 1 and st["failed"] is True and st["pending"] is False and "stood in failure" in st["why"],
    (composes["n"], st),
)

usbgadget.clear_failure()
prepares = {"n": 0}


def failing_prepare(settings, log=print):
    prepares["n"] += 1
    return None, "the drive image could not be built"


usbgadget._prepare = failing_prepare
usbgadget.save_settings(on=True, drive_write=True)
for _ in range(3):
    usbgadget._tick([], sleep=lambda _: None)
check(
    "a failed prepare is tried once in a boot, not on every look",
    prepares["n"] == 1,
    prepares["n"],
)
usbgadget._prepare = real_prepare
usbgadget._compose = real_compose
usbgadget.clear_failure()
usbgadget.save_settings(on=True, drive=False, drive_write=False)
usbgadget._tick([], sleep=lambda _: None)

# Networking off while the drive stays on stops dnsmasq and the console.
real_stop_children = usbgadget.stop_children
real_gadget_state = usbgadget.gadget_state
stopped = []
usbgadget.stop_children = lambda children: stopped.extend(children)
usbgadget.gadget_state = lambda: {"up": True}
usbgadget.save_settings(on=False, drive=True)
usbgadget.ACTIVE.write_text(json.dumps(usbgadget.load_settings()))
usbgadget._tick([object()], sleep=lambda _: None)
check("networking off with the drive on stops the network's helpers", len(stopped) == 1, stopped)
usbgadget.stop_children = real_stop_children
usbgadget.gadget_state = real_gadget_state
usbgadget.save_settings(on=True, drive=False)
usbgadget._tick([], sleep=lambda _: None)
usbgadget.clear_failure()

# While usb0 is not back, the status says pending rather than up.
usb0 = T / "sys/class/net/usb0"
usb0.rename(T / "sys/class/net/usb0.away")
check("a gadget still coming up: status says pending", usbgadget.status()["pending"] is True, usbgadget.status())
usb0 = T / "sys/class/net/usb0.away"
usb0.rename(T / "sys/class/net/usb0")
check("  and no longer pending once usb0 is back", usbgadget.status()["pending"] is False)
udc = T / "sys/class/udc/ff740000.usb"
udc.rename(T / "sys/class/udc/ff740000.usb.away")
check("  no peripheral port: not pending for ever", usbgadget.status()["pending"] is False)
udc = T / "sys/class/udc/ff740000.usb.away"
udc.rename(T / "sys/class/udc/ff740000.usb")


# A change that cannot be made puts the previous configfs tree back.
real_compose = usbgadget._compose


def flaky_compose(settings, udcs, *a, **k):
    if settings.get("drive"):
        return False, "configfs: stood in failure", []
    return real_compose(settings, udcs, *a, **k)


usbgadget._compose = flaky_compose
old_active = usbgadget.active_settings()
ok, why = usbgadget.apply(
    {"on": True, "drive": True, "drive_write": False, "drive_source": "drop"}, sleep=lambda _: None
)
g = T / "config/usb_gadget/irate"
check(
    "a failed live change: refused, and the old tree is back",
    ok is False
    and "stood in failure" in (why or "")
    and (g / "UDC").read_text() == "ff740000.usb"
    and (g / "configs/c.1/ncm.usb0").is_symlink()
    and not (g / "functions/mass_storage.usb0").exists()
    and usbgadget.active_settings() == old_active,
    (ok, why, usbgadget.active_settings()),
)
usbgadget._compose = real_compose

# The USB drive: the file drop as a FAT image, read-only by default, writable by choice.
check("USB drive: off by default", usbgadget.load_settings()["drive"] is False)
drop = T / "state/drop"
drop.mkdir(parents=True, exist_ok=True)
(drop / "one.data").write_bytes(b"hello")
(drop / "one.meta").write_text(json.dumps({"id": "one", "name": "hello.txt", "size": 5, "created": 0}))
said = usbgadget.set_drive("on")
check("  set on: saved", usbgadget.load_settings()["drive"] is True, said)
ran.clear()
writes = []
real_write = usbgadget.write


def recording_write(path, text):
    if str(path).startswith(str(T / "config/usb_gadget/irate/functions/mass_storage.usb0/lun.0")):
        writes.append(Path(path).name)
    return real_write(path, text)


usbgadget.write = recording_write
ok, why, children = usbgadget.setup(sleep=lambda _: None)
usbgadget.write = real_write
g = T / "config/usb_gadget/irate"
lun = g / "functions/mass_storage.usb0/lun.0"
image = drop / ".usb-drive.img"
check("  setup builds the image and the LUN", ok and image.is_file() and lun.is_dir(), why)
check("  the LUN points at the image", lun.joinpath("file").read_text() == str(image))
check("  read-only by default", lun.joinpath("ro").read_text() == "1")
check(
    "  the LUN's flags are written before its file, as the kernel requires",
    writes.index("ro") < writes.index("removable") < writes.index("cdrom") < writes.index("file"),
    writes,
)
check(
    "  the manifest names the drop's file",
    json.loads((drop / ".usb-drive-manifest.json").read_text())["hello.txt"]["id"] == "one",
)
said = usbgadget.set_drive_write("on")
ran.clear()
ok, why, children = usbgadget.setup(sleep=lambda _: None)
check("  writable: the LUN is read-write", ok and lun.joinpath("ro").read_text() == "0", why)
manifest = json.loads((drop / ".usb-drive-manifest.json").read_text())


def fake_import_run(cmd, timeout=120):
    if cmd[0] == usbgadget.MDIR:
        return mock.Mock(returncode=0, stdout="hello.txt\nnew.txt\n", stderr="")
    if cmd[0] == usbgadget.MCOPY:
        Path(cmd[-1]).write_bytes(b"new")
        return mock.Mock(returncode=0, stdout="", stderr="")
    return fake_run(cmd, timeout)


usbgadget.run = fake_import_run
added = usbgadget.import_drive(log=lambda *_: None)
check("  a new file on the drive is added to the drop", added == 1, added)
check(
    "  the manifest remembers it, so it is not imported twice",
    json.loads((drop / ".usb-drive-manifest.json").read_text()).get("new.txt", {}).get("size") == 3,
)
# A host file that would not fit: the import stops and the guests' files stay.
old_total = store.DROP_MAX_TOTAL
store.DROP_MAX_TOTAL = 10


def fake_full_run(cmd, timeout=120):
    if cmd[0] == usbgadget.MDIR:
        return mock.Mock(returncode=0, stdout="hello.txt\nnew.txt\nfull.txt\n", stderr="")
    if cmd[0] == usbgadget.MCOPY:
        Path(cmd[-1]).write_bytes(b"0123456789")
        return mock.Mock(returncode=0, stdout="", stderr="")
    return fake_run(cmd, timeout)


logs = []
usbgadget.run = fake_full_run
added = usbgadget.import_drive(log=logs.append)
check(
    "  a file that would not fit: nothing is added, and the guests' files stay",
    added == 0 and (drop / "one.data").is_file() and any("stopped importing at full.txt" in line for line in logs),
    (added, logs),
)
check(
    "  the manifest is unchanged by the refused import",
    set(json.loads((drop / ".usb-drive-manifest.json").read_text())) == {"hello.txt", "new.txt"},
)
store.DROP_MAX_TOTAL = old_total
usbgadget.run = fake_run
st_drive = usbgadget.status()
check(
    "  the drive state keeps the stopped import",
    st_drive["drive"]["import"]["stopped"] and "storage" in st_drive["drive"]["import"]["stopped"].lower(),
    st_drive["drive"].get("import"),
)
found = health.check_usb_gadget(st_drive)
check(
    "  the doctor says the import stopped at the full drop",
    found and found[0]["status"] == "warn" and "usb-gadget.import-stopped" in message_ids(found[0]),
    found,
)
st_drive["drive"]["tools"]["mkfs.vfat"] = False
found = health.check_usb_gadget(st_drive)
check(
    "  missing dosfstools: a problem naming the tools",
    found and found[0]["status"] == "problem" and "usb-gadget.tools" in message_ids(found[0]),
    found,
)
usbgadget.set_drive_write("off")
g = T / "config/usb_gadget/irate"
check(
    "the drive is still exported when only its writes are turned off",
    (g / "configs/c.1/mass_storage.usb0").is_symlink() and (g / "functions/mass_storage.usb0").is_dir(),
)
usbgadget.set_drive("off")
st_off = usbgadget.status()
check("  off: the drive choice is saved", usbgadget.load_settings()["drive"] is False)
check(
    "  turning the drive off removes the mass-storage function",
    not (g / "functions/mass_storage.usb0").exists() and not (g / "configs/c.1/mass_storage.usb0").exists(),
)
check(
    "  and keeps USB networking: NCM and ACM still linked, and the UDC bound",
    (g / "configs/c.1/ncm.usb0").is_symlink()
    and (g / "configs/c.1/acm.usb0").is_symlink()
    and (g / "UDC").read_text() == "ff740000.usb",
)
check(
    "  the host is offered a network device, not a drive",
    (g / "strings/0x409/product").read_text() == "irate-box USB networking"
    and st_off["up"]
    and st_off["settings"]["drive"] is False
    and st_off["gadget"]["functions"] == ["acm.usb0", "ncm.usb0"],
    st_off,
)
drive_group = next((grp for grp in health.usb_gadget_groups(st_off) if grp["key"] == "usb-gadget-drive"), None)
check(
    "  the drive setting says turning it off leaves USB networking working",
    drive_group is not None and "leaves USB networking working" in drive_group["desc"]["en"],
    drive_group and drive_group["desc"]["en"],
)

# Removing the ACM function must close the console first: the vendor kernel's gserial_free_port waits
# on it (seen on the bench Lyra, 2026-11-05). A fake /proc names one getty holding ttyGS0 and one
# unrelated process, and the console holder is asked to close before the tree is torn down.
import signal as _signal

fake_proc = T / "proc"
(fake_proc / "321" / "fd").mkdir(parents=True)
(fake_proc / "322" / "fd").mkdir(parents=True)
(fake_proc / "321" / "fd" / "0").symlink_to("/dev/ttyGS0")
(fake_proc / "322" / "fd" / "0").symlink_to("/dev/null")
real_proc, real_kill = usbgadget.PROC, os.kill
killed = []


def fake_kill(pid, signum):
    killed.append((pid, signum))
    (fake_proc / str(pid) / "fd" / "0").unlink(missing_ok=True)


usbgadget.PROC = fake_proc
os.kill = fake_kill
holders = usbgadget.release_serial(log=lambda *_: None)
os.kill = real_kill
usbgadget.PROC = real_proc
check(
    "  the serial console is closed before the ACM function is removed",
    holders == [321] and killed == [(321, _signal.SIGTERM)],
    (holders, killed),
)

# The pinned source fetch: the cache first, then the commit's raw file, checked against its sha256.
data = b"// a pinned source\n"
sha = hashlib.sha256(data).hexdigest()
pin = {
    "id": "drivers",
    "title": "Driver resources",
    "packages": ["dkms"],
    "gadget": {
        "repo": "https://github.com/armbian/linux-rockchip",
        "tag": "v6.1.115",
        "commit": "8f84d3b",
        "files": {"drivers/usb/gadget/function/f_ncm.c": sha},
    },
}
(T / "code/toolkits/drivers.json").write_text(json.dumps(pin))
with mock.patch.object(usbgadget.urllib.request, "urlopen", lambda url, timeout=30: Answer(data)):
    files, why = usbgadget.fetch_sources(log=lambda *_: None)
check(
    "fetch: the pinned file, checked and cached",
    files and files["f_ncm.c"].read_bytes() == data and (T / "kits/gadget/f_ncm.c").read_bytes() == data,
    why,
)
(T / "kits/gadget/f_ncm.c").write_bytes(b"tampered")
with mock.patch.object(usbgadget.urllib.request, "urlopen", lambda url, timeout=30: Answer(data)):
    files, why = usbgadget.fetch_sources(log=lambda *_: None)
check("  a tampered cache is replaced", files and (T / "kits/gadget/f_ncm.c").read_bytes() == data, why)
(T / "kits/gadget/f_ncm.c").write_bytes(b"tampered")
with mock.patch.object(usbgadget.urllib.request, "urlopen", lambda url, timeout=30: Answer(b"not it")):
    files, why = usbgadget.fetch_sources(log=lambda *_: None)
check("  a download that does not match its hash is refused", files is None and "sha256" in why, why)

# The build copies the pinned files and the repo's Makefile/dkms.conf, then runs DKMS.
ran.clear()
fake_files = {"f_ncm.c": T / "kits/gadget/f_ncm.c"}
with mock.patch.object(usbgadget, "fetch_sources", lambda log=print: (fake_files, None)):
    ok, why = usbgadget.build_modules(log=lambda *_: None)
check(
    "build: the sources and the build files are in /usr/src, and DKMS ran",
    ok
    and (T / "src/f_ncm.c").is_file()
    and (T / "src/Makefile").is_file()
    and (T / "src/dkms.conf").is_file()
    and any(c[:2] == ["dkms", "build"] for c in ran),
    why,
)

# Installed modules are loaded at boot, not rebuilt.
(T / "sys/module/u_ether").rmdir()
ran.clear()
with mock.patch.object(usbgadget, "build_modules", lambda log=print: (_ for _ in ()).throw(AssertionError("built"))):
    ok, why = usbgadget.ensure_modules(log=lambda *_: None)
check("installed modules are loaded, not rebuilt", ok and ["modprobe", "u_ether"] in ran, why)
(T / "sys/module/u_ether").mkdir()

# Tearing it down unbinds the UDC and removes the tree.
usbgadget.teardown([])
check("teardown: the UDC unbound and the gadget gone", not (T / "config/usb_gadget/irate").exists())

print("ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
