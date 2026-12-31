# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The radio reset the uplink watchdog takes (uplink.py's `radio` step), and the radio test's
(radiotests.py), so the two never disagree on how.

What brings back an AIC8800 whose firmware has wedged ("cmd queue crashed"): the USB device reset
at its port, the firmware loaded afresh, then the hotspot started again. With NetworkManager
stopped around it, each of these until the radio is back. A USB radio:

  1. the USB device reset at its port (USBDEVFS_RESET: what `usbreset` does; the driver probes
     again and loads the firmware afresh)
  2. on a board whose chip has a power line software can switch (CHIP_POWER: the Luckfox Lyra
     Zero W's), the chip's power off for 5 s and on again: the one way here that reaches a chip
     a stall has left stuck, since the ways around it leave it powered. A chip that has left the
     bus is switched first (power_cycle), before any reset of the hub it hangs off: for that case
     the board's line comes from POWER_LINES (root/rfkill.py), never from a guess at its USB id
  3. the USB device unbound and bound again (its parent hub's when the device itself has gone)
  4. the USB device's `authorized` set to 0, then 1

A radio on the board's SDIO bus (a Raspberry Pi's):

  1. the SDIO function unbound from its driver and bound again (the driver starts again and loads
     the firmware afresh)
  2. the SD host controller it sits on unbound and bound again (the card found again from scratch;
     where the board has a power line for the chip, it is switched off and on with it)

A device on the PCI bus (an M.2 or mini-PCIe WiFi card, a PCIe network adapter):

  1. the PCI function reset (its `reset` file: a function-level or bus reset, as the device allows)
  2. the device unbound from its driver and bound again
  3. the device removed and the bus rescanned (found afresh, as at boot)

A device on the SoC itself (the platform bus: a board's own Ethernet, WiFi built into the chip):

  1. the device unbound from its driver and bound again

Any, last:

  5. the driver reloaded: the modules that hold it unloaded first (brcmfmac_cyw holds brcmfmac),
     then it (rmmod by the name it is loaded under), then modprobe by its module file's name, which
     DKMS may have changed (aic8800_fdrv from aic8800_fdrv_usb.ko), and the holders again; each
     with a time limit

then NetworkManager started again if it was running, and the hotspot (irate-box-ap.service, the
same boot path a reboot takes) if it was up. The radio counts as back when the interface asked
about, or any network interface of that USB device, is there again: the hotspot's comes back only
when it is started again. Root only; stdlib only.

A driver that resets its own device when the firmware stops answering (the AIC8800's, patched)
says so in sysfs: `recoveries` and `recovered_at` (seconds since boot) among its parameters, and in
the kernel's log. `driver_reset()` reads them, so that the uplink watchdog and crash watch stand
back for DRIVER_GRACE while it works, rather than reset the radio on top of it.
"""

import fcntl
import json
import os
import re
import subprocess
import time
from pathlib import Path

SYS = Path(os.environ.get("HUB_SYSFS", "/sys"))
PROC = Path(os.environ.get("HUB_PROC", "/proc"))
DEV_USB = Path(os.environ.get("HUB_DEV_USB", "/dev/bus/usb"))
MODULES = Path(os.environ.get("HUB_MODULES_DIR", "/lib/modules"))
ETC = Path(os.environ.get("HUB_ETC_DIR", "/etc/hub"))
AP_RECORD = ETC / "ap.json"  # root/ap.py's: whether the hotspot is up
AP_UNIT = "irate-box-ap.service"
PORT_RE = re.compile(r"[0-9]+-[0-9.]+")
PCI_RE = re.compile(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]")
MOD_RE = re.compile(r"[A-Za-z0-9_-]+")
BACK_WAIT = 20  # seconds for the interface to come back after each way
USBDEVFS_RESET = 0x5514  # _IO('U', 20)
DRIVER_GRACE = 90  # seconds a driver's own reset is left to work
NO_WAY = "This box has no way to reset this radio."
NOT_RESET = "Nothing was reset: "  # how reset() starts when every way was declined
SETTLE_WAIT = 30  # seconds a hotspot start waits for a WiFi link that is still joining
DRIVER_LINE = "aic8800: firmware not answering: resetting the device"
# Boards with a power line for their WiFi chip that software can switch: (board model, the chip's USB id) → the rfkill
# switch on that line. The Luckfox Lyra Zero W's AIC8800DC is enabled by GPIO1_C5, which its device tree hands to
# Bluetooth's rfkill: off takes the whole chip off the bus, and on it comes back with its firmware loaded afresh
# (as tested on the board), where a USB reset leaves it powered and, after a real stall, still stuck.
CHIP_POWER = {("Luckfox Lyra Zero W", "a69c:88dc"): "bt_default"}
POWER_OFF = 5  # seconds the chip is left without power


def _run(*cmd, timeout=60):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)  # noqa: TID251
        return p.returncode, (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    except OSError as exc:
        return 1, str(exc)


def _there(iface, target):
    if (SYS / "class/net" / iface).exists():
        return True
    return bool(target) and any((SYS / "bus/usb/devices" / target).glob("*/net/*"))


def _back(iface, wait, sleep, target=None):
    """The interface, or another of the USB device's, there again within `wait` seconds."""
    for _ in range(max(int(wait), 1)):
        if _there(iface, target):
            return True
        sleep(1)
    return _there(iface, target)


def _usb_node(target):
    """/dev/bus/usb/BBB/DDD for a USB device, from its busnum and devnum."""
    d = SYS / "bus/usb/devices" / target
    try:
        return DEV_USB / f"{int((d / 'busnum').read_text()):03d}" / f"{int((d / 'devnum').read_text()):03d}"
    except (OSError, ValueError):
        return None


def _port_reset(target):
    node = _usb_node(target)
    if node is None:
        raise OSError("no device node")
    fd = os.open(node, os.O_WRONLY)
    try:
        fcntl.ioctl(fd, USBDEVFS_RESET, 0)
    finally:
        os.close(fd)


def _module_file(name):
    """The module file's name to load a driver loaded as `name` again: DKMS may install it as
    name_<variant>.ko (aic8800_fdrv_usb.ko for aic8800_fdrv). The name itself when nothing better."""
    try:
        dep = (MODULES / os.uname().release / "modules.dep").read_text()
    except OSError:
        return name
    stems = {Path(line.split(":", 1)[0]).name.split(".ko", 1)[0] for line in dep.splitlines() if line}
    stems = {st.replace("-", "_") for st in stems}
    if name.replace("-", "_") in stems:
        return name
    near = sorted(st for st in stems if st.startswith(name.replace("-", "_") + "_"))
    return near[0] if len(near) == 1 else name


def _uptime():
    try:
        return float((PROC / "uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def _journal_reset(run=_run, grace=DRIVER_GRACE):
    """When the kernel's journal last said the driver reset its device, in seconds since boot, or
    None: for a driver that says so but has no `recovered_at`."""
    code, out = run(
        "journalctl",
        "-k",
        "-b",
        "-q",
        "--no-pager",
        "-o",
        "short-monotonic",
        "--since",
        f"-{int(grace)}s",
        "-g",
        DRIVER_LINE,
        timeout=15,
    )
    if code != 0:
        return None
    at = None
    for line in out.splitlines():
        m = re.match(r"\[\s*([0-9.]+)\]", line)
        if m:
            at = float(m.group(1))
    return at


def driver_reset(run=_run, driver=None):
    """(marker, age): the last reset a radio's driver made of its own device, `marker` telling one
    reset from the next and `age` its seconds ago; (None, None) when there was none. From sysfs
    (recovered_at, with recoveries in the marker), else from the kernel's journal. With `driver`,
    that driver's alone: another radio's reset says nothing about this one."""
    up = _uptime()
    best = (None, None)
    pattern = (
        f"module/{driver.replace('-', '_')}/parameters/recovered_at" if driver else "module/*/parameters/recovered_at"
    )
    for p in sorted(SYS.glob(pattern)):
        try:
            at = int(p.read_text().strip())
            n = (p.parent / "recoveries").read_text().strip()
        except (OSError, ValueError):
            continue
        if at > 0 and up is not None:
            age = max(up - at, 0.0)
            if best[1] is None or age < best[1]:
                best = (f"{p.parts[-3]}:{n}:{at}", age)
    if best[0] is not None or any(SYS.glob(pattern)):
        return best
    at = _journal_reset(run)
    if at is None or up is None:
        return (None, None)
    return (f"journal:{at}", max(up - at, 0.0))


def _board_model():
    try:
        return (SYS / "firmware/devicetree/base/model").read_text().rstrip("\x00\n")
    except (OSError, TypeError):
        return None


def _device_usb_id(d):
    vid, pid = _read(d / "idVendor"), _read(d / "idProduct")
    return f"{vid}:{pid}".lower() if vid and pid else None


def _working_on_chip(chip_ids):
    """Network interfaces that are up on a USB chip whose id is in chip_ids."""
    out = []
    for name in _netdevs():
        if not _netdev_up(name):
            continue
        usb = _netdev_usb(name)
        if usb is not None and _device_usb_id(usb) in chip_ids:
            out.append(name)
    return sorted(out)


def _power_switch(port, gone=False, usb_id=None):
    """The rfkill switch on the power line of the WiFi chip at USB port, on a board known to have
    one. The board's line feeds the one chip CHIP_POWER names for that model and line: with a
    remembered id, only that chip's id gets the line; another remembered device never does. With
    no id remembered, keep the board's own choice, except not while a working interface is on
    the chip the line feeds."""
    if not port or not PORT_RE.fullmatch(port):
        return None
    model = _board_model()
    if not model:
        return None
    from irate_box.root.rfkill import POWER_LINES

    line = None
    if usb_id:
        line = CHIP_POWER.get((model, usb_id.lower()))
        if not line:
            return None
    else:
        dev = SYS / "bus/usb/devices" / port
        if (dev / "idVendor").exists():
            actual = _device_usb_id(dev)
            if not actual:
                return None
            line = CHIP_POWER.get((model, actual))
            if not line:
                return None
        elif gone:
            line = POWER_LINES.get(model)
            if not line:
                return None
            chip_ids = {cid.lower() for (m, cid), n in CHIP_POWER.items() if m == model and n == line}
            if chip_ids:
                try:
                    on_bus = {
                        d.name
                        for d in (SYS / "bus/usb/devices").iterdir()
                        if (d / "idVendor").exists() and _device_usb_id(d) in chip_ids
                    }
                except OSError:
                    on_bus = set()
                if on_bus and port not in on_bus:
                    return None
        else:
            return None
        chip_ids = {cid.lower() for (m, cid), n in CHIP_POWER.items() if m == model and n == line}
        if chip_ids and _working_on_chip(chip_ids):
            return None
    for switch in sorted((SYS / "class/rfkill").glob("rfkill*")) if line else []:
        try:
            if (switch / "name").read_text().strip() == line:
                return switch
        except OSError:
            continue
    return None


def _usb_target(port):
    """The USB device to reset: the radio's own, or the hub it hangs off when it has gone."""
    if not port or not PORT_RE.fullmatch(port):
        return None
    if (SYS / "bus/usb/devices" / port).exists():
        return port
    parent = port.rsplit(".", 1)[0] if "." in port else None
    return parent if parent and (SYS / "bus/usb/devices" / parent).exists() else None


def _sdio_target(iface):
    """For a radio on the SDIO bus: (its function's name, its driver, the SD host's platform device, the
    host's driver), from the interface's place in sysfs; None for any other."""
    try:
        dev = (SYS / "class/net" / iface / "device").resolve()
    except OSError:
        return None
    parts = dev.parts
    if "mmc_host" not in parts or not (dev / "driver").exists():
        return None
    host = parts[parts.index("mmc_host") - 1]
    host_drv = SYS / "bus/platform/devices" / host / "driver"
    return {
        "func": dev.name,
        "driver": (dev / "driver").resolve().name,
        "host": host,
        "host_driver": host_drv.resolve().name if host_drv.exists() else None,
    }


def _bus_target(iface):
    """For a device on the PCI or the platform bus: {bus, name, driver}, from the interface's place in sysfs; None
    for any other (USB and SDIO have their own ways)."""
    try:
        dev = (SYS / "class/net" / iface / "device").resolve()
        bus = (dev / "subsystem").resolve().name
    except OSError:
        return None
    if bus not in ("pci", "platform") or not (dev / "driver").exists():
        return None
    if bus == "pci" and not PCI_RE.fullmatch(dev.name):
        return None
    return {"bus": bus, "name": dev.name, "driver": (dev / "driver").resolve().name}


def _rebind(bus, driver, name, sleep, pause=3):
    d = SYS / "bus" / bus / "drivers" / driver
    (d / "unbind").write_text(name)
    sleep(pause)
    (d / "bind").write_text(name)


def _holders(driver):
    try:
        return sorted(h.name for h in (SYS / "module" / driver.replace("-", "_") / "holders").iterdir())
    except OSError:
        return []


def _read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _netdevs():
    try:
        return sorted(d.name for d in (SYS / "class/net").iterdir())
    except OSError:
        return []


def _netdev_usb(iface):
    """The USB device directory behind a network interface, or None."""
    try:
        real = (SYS / "class/net" / iface / "device").resolve()
    except OSError:
        return None
    usb = real if (real / "idVendor").exists() else real.parent
    return usb if usb and (usb / "idVendor").exists() else None


def _netdev_driver(iface):
    """The driver bound to a network interface, from sysfs."""
    d = SYS / "class/net" / iface / "device"
    try:
        drv = d / "driver"
        name = drv.resolve().name if drv.exists() else None
    except OSError:
        name = None
    if name in (None, "usb"):
        try:
            real = d.resolve()
        except OSError:
            return name
        mods = set()
        for m in ("cfg80211", "mac80211"):
            try:
                mods |= {h.name for h in (SYS / "module" / m / "holders").glob("*")}
            except OSError:
                pass
        for child in sorted(real.glob("*:*")):
            cdrv = child / "driver"
            try:
                cn = cdrv.resolve().name if cdrv.exists() else None
            except OSError:
                cn = None
            if cn and (cn.replace("-", "_") in mods or (not mods and cn.startswith("aic"))):
                return cn
    return name


def _netdev_up(iface):
    d = SYS / "class/net" / iface
    return _read(d / "carrier") == "1" and _read(d / "operstate") in ("up", "unknown")


def _target_path(iface, usb):
    if usb:
        return SYS / "bus/usb/devices" / usb
    try:
        return (SYS / "class/net" / iface / "device").resolve()
    except OSError:
        return None


def _working(iface, target, driver=None, down=()):
    """Other network interfaces that are up, for the step's driver or device guard. An interface on
    the device being reset itself is not another link: its own hotspot must not block its reset."""
    down = set(down or ())
    out = []
    target_dir = target
    for name in _netdevs():
        if name == iface or name in down or not _netdev_up(name):
            continue
        usb = _netdev_usb(name)
        if target_dir is not None and usb is not None:
            usb_r, target_r = usb.resolve(), target_dir.resolve()
            if usb_r == target_r:
                continue
            if driver is not None:
                if _netdev_driver(name) == driver:
                    out.append(name)
            elif usb_r.name.startswith(target_r.name + "."):
                out.append(name)
            else:
                try:
                    usb_r.relative_to(target_r)
                except ValueError:
                    continue
                out.append(name)
        elif target_dir is not None:
            dev = SYS / "class/net" / name / "device"
            try:
                real = dev.resolve()
            except OSError:
                continue
            if driver is not None:
                if real != target_dir.resolve() and _netdev_driver(name) == driver:
                    out.append(name)
            else:
                try:
                    real.relative_to(target_dir.resolve())
                except ValueError:
                    continue
                if real != target_dir.resolve():
                    out.append(name)
    return sorted(out)


def driver_shared(driver, port):
    """Whether another USB device than the one at port has a network interface on this driver."""
    if not driver or not port:
        return False
    for name in _netdevs():
        usb = _netdev_usb(name)
        if usb is not None and usb.name != port and _netdev_driver(name) == driver:
            return True
    return False


def nothing_done(said):
    """Whether reset() said that it did nothing: no way to, or every way would have cut a working link."""
    return isinstance(said, str) and (said == NO_WAY or said.startswith(NOT_RESET))


def _not_reloaded(driver, blockers, what="reloaded"):
    names = ", ".join(blockers)
    verb = "is" if len(blockers) == 1 else "are"
    return f"Driver {driver} not {what}: {names} {verb} up on it"


def hotspot_up():
    try:
        return bool(json.loads(AP_RECORD.read_text()).get("up"))
    except (OSError, ValueError, AttributeError):
        return False


def wifi_joining(run=_run):
    """The WiFi client interfaces NetworkManager is still connecting: joining, the handshake, the address."""
    code, out = run("nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device", timeout=10)
    if code != 0:
        return []
    rows = (line.split(":", 2) for line in out.splitlines())
    return [r[0] for r in rows if len(r) == 3 and r[1] == "wifi" and r[2].startswith("connecting")]


def settle_before_hotspot(run=_run, sleep=time.sleep, wait=SETTLE_WAIT):
    """Seconds waited, up to `wait`, for a WiFi link that is still joining. A hotspot started on the
    same radio during a join can stop an AIC8800's firmware (2026-10-22: its channel scheduler then
    never switches again, and the driver has to reset the chip); a few seconds' wait costs nothing."""
    waited = 0
    while waited < wait and wifi_joining(run):
        sleep(1)
        waited += 1
    return waited


def restore_hotspot(run=_run, sleep=time.sleep):
    """After a radio reset or a restart of the network service, which take the hotspot down with
    them: start it again the way a boot does, if it was up, once no WiFi link is still joining."""
    if not hotspot_up():
        return ""
    waited = settle_before_hotspot(run, sleep)
    code, out = run("systemctl", "start", AP_UNIT, timeout=120)
    after = f" (after {waited} s for the WiFi link to finish joining)" if waited else ""
    return f"The hotspot started again{after}." if code == 0 else f"The hotspot did not start again: {out[-160:]}"


def _switch_power(switch, sleep):
    """The chip's power line off for POWER_OFF s and on again; never left off (systemd-rfkill saves a
    block and puts it back at every boot)."""
    (switch / "soft").write_text("1")
    try:
        sleep(POWER_OFF)
    finally:
        (switch / "soft").write_text("0")


def power_cycle(iface, port=None, run=_run, sleep=time.sleep, wait=BACK_WAIT, driver=None, down=(), usb_id=None):
    """For a radio that has left the bus: the board's known WiFi-chip power line off for POWER_OFF s and on
    again, then wait up to `wait` s for the radio to re-enumerate. (back, said); (False, None) when the board
    has no known power line, so nothing was switched. The line feeds one chip, so no shared-driver guard
    applies to it."""
    switch = _power_switch(port, gone=True, usb_id=usb_id)
    if switch is None:
        return False, None
    try:
        _switch_power(switch, sleep)
    except OSError as exc:
        return False, f"Switching the chip's power failed ({exc})."
    back = _back(iface, wait, sleep, port)
    said = f"The chip's power switched off and on again ({switch.name}); " + (
        f"{iface} is back." if back else f"{iface} did not return."
    )
    if back:
        hs = restore_hotspot(run, sleep)
        said += f" {hs}" if hs else ""
    return back, said


def power_controlled(port, usb_id=None):
    """Whether the board's power line feeds the radio with this remembered USB id. The line feeds
    the one chip CHIP_POWER names for that model and line, whether or not its rfkill switch is
    there now. With no id remembered, whether the board line's switch exists (main's behaviour)."""
    if not port or not PORT_RE.fullmatch(port):
        return False
    model = _board_model()
    if not model:
        return False
    if usb_id:
        return CHIP_POWER.get((model, usb_id.lower())) is not None
    from irate_box.root.rfkill import POWER_LINES

    line = POWER_LINES.get(model)
    if not line:
        return False
    for switch in sorted((SYS / "class/rfkill").glob("rfkill*")):
        if _read(switch / "name") == line:
            return True
    return False


def _driver_family(driver):
    """The driver and the modules it depends on, from modules.dep, or None when modules.dep
    cannot be read or has no line for the driver."""
    name = (driver or "").replace("-", "_").lower()
    if not name:
        return None
    try:
        dep = (MODULES / os.uname().release / "modules.dep").read_text()
    except OSError:
        return None
    deps, stems = {}, set()
    for line in dep.splitlines():
        lhs, _, rhs = line.partition(":")
        if not lhs.strip():
            continue
        stem = Path(lhs.split()[0]).name.split(".ko", 1)[0].replace("-", "_").lower()
        stems.add(stem)
        deps[stem] = [Path(p).name.split(".ko", 1)[0].replace("-", "_").lower() for p in rhs.split()]
    starts = [s for s in stems if s == name or s.startswith(name + "_")]
    if not starts:
        return None
    out, todo = set(), list(starts)
    while todo:
        stem = todo.pop()
        if stem in out:
            continue
        out.add(stem)
        if stem.endswith("_usb"):
            out.add(stem[:-4])
        todo.extend(deps.get(stem, ()))
    return out


def _usb_bound_drivers(d):
    """The drivers bound to interfaces of a USB device."""
    names = set()
    links = list(d.glob("*:*/driver"))
    if (d / "driver").exists():
        links.append(d / "driver")
    for drv in links:
        try:
            names.add(drv.resolve().name.replace("-", "_").lower())
        except OSError:
            pass
    return names


def adapter_left(usb, driver=None):
    """Why a remembered USB radio is no longer a WiFi adapter at its port, or None: a different
    USB id with nothing of its driver family bound, or no device at the port. Call after a radio
    reset did not bring its interface back; the same USB id, a built-in radio, or the powered
    chip CHIP_POWER names is never gone, and without modules.dep for the driver the box can't tell."""
    if not usb:
        return None
    port = usb.get("port")
    if not port or not PORT_RE.fullmatch(port):
        return None
    uid = (usb.get("id") or "").lower()
    if power_controlled(port, uid):
        return None
    d = SYS / "bus/usb/devices" / port
    if not d.exists():
        return f"its USB device is no longer at USB {port}"
    family = _driver_family(driver)
    if family is None:
        return None
    now = _device_usb_id(d)
    if not uid or not now or now == uid:
        return None
    if _usb_bound_drivers(d) & family:
        return None
    return f"its USB device at USB {port} is now {now}"


def reset(
    iface, port=None, driver=None, product=None, run=_run, sleep=time.sleep, wait=BACK_WAIT, down=(), usb_id=None
):
    """Reset the radio behind iface (its USB port and driver as netinv.device_facts gives them).
    One line saying what was done and whether the interface came back. Other links that work hold back
    the steps that would cut them; they are looked for before NetworkManager is stopped, which
    disconnects them, and it is stopped only when a step is left to take."""
    tried = []
    usb = _usb_target(port)
    sdio = None if usb else _sdio_target(iface)  # looked up while the interface is still there
    gone = usb is not None and usb != port  # the chip has left the bus: only the board's line can be known
    power = (
        _power_switch(port, gone=gone, usb_id=usb_id) if usb else None
    )  # the chip's line, from its id or the board's
    onbus = None if usb or sdio else _bus_target(iface)
    on_device = _working(iface, _target_path(iface, usb), down=down) if usb or sdio or onbus else []
    by_driver = bool(driver and MOD_RE.fullmatch(driver))
    on_driver = _working(iface, _target_path(iface, usb), driver=driver, down=down) if by_driver else []
    acts = bool((usb or sdio or onbus) and not on_device) or (gone and bool(power)) or (by_driver and not on_driver)
    nm = acts and run("systemctl", "is-active", "--quiet", "NetworkManager", timeout=10)[0] == 0
    if nm:
        run("systemctl", "stop", "NetworkManager", timeout=90)
    back = False
    try:
        target = usb
        if target:
            name = (
                f"USB {target}"
                + (f" ({product})" if product else "")
                + ("" if target == port else f", the hub {port} hangs off")
            )
            if gone and power:
                try:
                    _switch_power(power, sleep)
                    tried.append(f"The chip's power switched off and on again ({power.name})")
                    back = _back(iface, wait, sleep, port)
                except OSError as exc:
                    tried.append(f"Switching the chip's power failed ({exc})")
            if not back:
                others = on_device
                if others:
                    verb = "is" if len(others) == 1 else "are"
                    tried.append(f"{name} not reset: {', '.join(others)} {verb} up on it")
                else:
                    try:
                        _port_reset(target)
                        tried.append(f"{name} reset at its port")
                        back = _back(iface, wait, sleep, target)
                    except OSError as exc:
                        tried.append(f"{name}: port reset failed ({exc})")
                    if not back and power and not gone:
                        try:
                            _switch_power(power, sleep)
                            tried.append(f"{name}: the chip's power switched off and on again ({power.name})")
                            back = _back(iface, wait, sleep, target)
                        except OSError as exc:
                            tried.append(f"{name}: switching the chip's power failed ({exc})")
                    if not back:
                        try:
                            drv = SYS / "bus/usb/drivers/usb"
                            (drv / "unbind").write_text(target)
                            sleep(3)
                            (drv / "bind").write_text(target)
                            tried.append(f"{name} unbound and bound again")
                            back = _back(iface, wait, sleep, target)
                        except OSError as exc:
                            tried.append(f"{name}: unbind/bind failed ({exc})")
                    if not back:
                        auth = SYS / "bus/usb/devices" / target / "authorized"
                        try:
                            auth.write_text("0")
                            sleep(2)
                            auth.write_text("1")
                            tried.append(f"{name} de-authorised and authorised again")
                            back = _back(iface, wait, sleep, target)
                        except OSError as exc:
                            tried.append(f"{name}: authorized failed ({exc})")
        if not back and sdio:
            others = on_device
            if others:
                verb = "is" if len(others) == 1 else "are"
                tried.append(f"SDIO {sdio['func']} ({sdio['driver']}) not reset: {', '.join(others)} {verb} up on it")
            else:
                name = f"SDIO {sdio['func']} ({sdio['driver']})"
                try:
                    _rebind("sdio", sdio["driver"], sdio["func"], sleep)
                    tried.append(f"{name} unbound and bound again")
                    back = _back(iface, wait, sleep)
                except OSError as exc:
                    tried.append(f"{name}: unbind/bind failed ({exc})")
                if not back and sdio["host_driver"]:
                    try:
                        _rebind("platform", sdio["host_driver"], sdio["host"], sleep)
                        tried.append(f"its SD host {sdio['host']} unbound and bound again")
                        back = _back(iface, wait, sleep)
                    except OSError as exc:
                        tried.append(f"SD host {sdio['host']}: unbind/bind failed ({exc})")
        if not back and onbus and onbus["bus"] == "pci":
            others = on_device
            if others:
                verb = "is" if len(others) == 1 else "are"
                tried.append(f"PCI {onbus['name']} ({onbus['driver']}) not reset: {', '.join(others)} {verb} up on it")
            else:
                name, pci = f"PCI {onbus['name']} ({onbus['driver']})", SYS / "bus/pci/devices" / onbus["name"]
                if (pci / "reset").exists():
                    try:
                        (pci / "reset").write_text("1")
                        tried.append(f"{name} reset")
                        back = _back(iface, wait, sleep)
                    except OSError as exc:
                        tried.append(f"{name}: reset failed ({exc})")
                if not back:
                    try:
                        _rebind("pci", onbus["driver"], onbus["name"], sleep)
                        tried.append(f"{name} unbound and bound again")
                        back = _back(iface, wait, sleep)
                    except OSError as exc:
                        tried.append(f"{name}: unbind/bind failed ({exc})")
                if not back:
                    try:
                        (pci / "remove").write_text("1")
                        sleep(2)
                        (SYS / "bus/pci/rescan").write_text("1")
                        tried.append(f"{name} removed and the bus rescanned")
                        back = _back(iface, wait, sleep)
                    except OSError as exc:
                        tried.append(f"{name}: remove and rescan failed ({exc})")
        if not back and onbus and onbus["bus"] == "platform":
            others = on_device
            if others:
                verb = "is" if len(others) == 1 else "are"
                tried.append(
                    f"Platform device {onbus['name']} ({onbus['driver']}) not reset: "
                    f"{', '.join(others)} {verb} up on it"
                )
            else:
                name = f"Platform device {onbus['name']} ({onbus['driver']})"
                try:
                    _rebind("platform", onbus["driver"], onbus["name"], sleep)
                    tried.append(f"{name} unbound and bound again")
                    back = _back(iface, wait, sleep)
                except OSError as exc:
                    tried.append(f"{name}: unbind/bind failed ({exc})")
        if not back and by_driver:
            others = on_driver
            if others:
                tried.append(_not_reloaded(driver, others))
            else:
                loaded = (SYS / "module" / driver.replace("-", "_")).exists()
                holders = [h for h in _holders(driver) if MOD_RE.fullmatch(h)] if loaded else []
                code, out = 0, ""
                for m in [*holders, driver] if loaded else []:
                    code, out = run("rmmod", m, timeout=30)
                    if code:
                        break
                if code == 0:
                    sleep(2)
                    mod = _module_file(driver)
                    code, out = run("modprobe", mod, timeout=60)
                    for h in holders:  # the driver may load its own again; any it has not, by hand
                        if not (SYS / "module" / h).exists():
                            run("modprobe", h, timeout=60)
                    tried.append(
                        (f"Driver {driver} reloaded" + (f" (with {', '.join(holders)})" if holders else ""))
                        if code == 0
                        else f"Loading {mod} failed: {out[-120:]}"
                    )
                    back = code == 0 and _back(iface, wait, sleep, target)
                else:
                    tried.append(f"Driver {driver} would not unload ({out[-120:] or f'rc {code}'})")
    finally:
        if nm:
            run("systemctl", "start", "NetworkManager", timeout=90)
    if not tried:
        return NO_WAY
    said = ". ".join(t[0].upper() + t[1:] for t in tried) + (
        f". {iface} is back." if back else f". {iface} did not return."
    )
    if not acts:
        return NOT_RESET + said
    hs = restore_hotspot(run)
    return said + (f" {hs}" if hs else "")
