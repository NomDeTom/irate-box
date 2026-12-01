# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The kernel's headers move with the kernel (root/osupdates.py): Armbian's and mPWRD-OS's vendor packages, the
Raspberry Pi's old and new names, and plain Debian's; a package already held by the administrator; a board update
that takes the kernel and its headers in one transaction; and the Updates doctor's finding and repair for a box
whose running kernel has no headers, with the package data read from the boxes.

Fixtures: lyra-bench's dpkg, apt-mark and apt-cache output (mPWRD-OS 26.05, trixie, linux-image-vendor-rockchip
26.05.0-trunk held, linux-headers-vendor-rockchip 26.8.3, running 6.1.115-vendor-rockchip); the bench Pi's
(Raspberry Pi OS 13, linux-image-rpi-v8 and linux-headers-rpi-v8 1:6.18.50-1+rpt1); and Raspberry Pi OS 11's own
package names (raspberrypi-kernel, raspberrypi-kernel-headers, raspberrypi-bootloader). apt, dpkg and the disk are
stood in. python3 tests/sim_os_headers.py"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
T = Path(tempfile.mkdtemp(prefix="osheaders-"))
ETC, STATE, POOL, ARCHIVES, MODULES = T / "etc", T / "state", T / "pool", T / "archives", T / "modules"
for d in (ETC, STATE, POOL, ARCHIVES, MODULES, STATE / "control"):
    d.mkdir(parents=True)
os.environ.update(
    HUB_ETC_DIR=str(ETC),
    HUB_STATE_DIR=str(STATE),
    HUB_BOARD_HOLDS=str(ETC / "board-holds.json"),
    HUB_BOARD_POOL=str(POOL),
    HUB_APT_ARCHIVES=str(ARCHIVES),
    HUB_KERNEL_MODULES=str(MODULES),
    HUB_KERNEL_RELEASE="6.1.115-vendor-rockchip",
)
sys.path.insert(0, str(REPO))
from irate_box.finding import message_ids as msg_ids
from irate_box.root import osupdates

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info!r}"))
    fails += not cond


class R:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


# The box the stand-ins read. Each case sets it with setup().
WORLD = {}


def setup(installed, *, holds=(), dpkg_l=None, dpkg_s=None, shows=None, sim="", debs=None, dpkg_i_hook=None, dkms=""):
    WORLD.clear()
    WORLD.update(
        installed=dict(installed),
        holds=set(holds),
        dpkg_l=dpkg_l or {},
        dpkg_s=dpkg_s or {},
        shows=shows or {},
        sim=sim,
        debs=debs or {},
        dpkg_i=[],
        dpkg_i_hook=dpkg_i_hook,
        dkms=dkms,
        apt_mark=[],
        apt=[],
    )
    try:
        (ETC / "board-holds.json").unlink()
    except OSError:
        pass


def run(*cmd, timeout=120, **kw):
    if cmd[0] == "dpkg-query":
        return R(out="".join(f"{n}\t{v}\tinstall ok installed\n" for n, v in WORLD["installed"].items()))
    if cmd[0] == "dpkg" and cmd[1] == "-L":
        return R(out="\n".join(WORLD["dpkg_l"].get(cmd[2], [])) + "\n")
    if cmd[0] == "dpkg" and cmd[1] == "-S":
        owner = WORLD["dpkg_s"].get(cmd[2])
        return (
            R(out=f"{owner}: {cmd[2]}\n")
            if owner
            else R(1, "", f"dpkg-query: no path found matching pattern {cmd[2]}\n")
        )
    if cmd[0] == "dpkg" and cmd[1] == "-i":
        WORLD["dpkg_i"].append(cmd[2])
        if WORLD["dpkg_i_hook"]:
            WORLD["dpkg_i_hook"](cmd[2])
        return R()
    if cmd[0] == "dpkg-deb" and cmd[1] == "-f":
        fields = WORLD["debs"].get(Path(cmd[2]).name)
        if not fields:
            return R(1, "", "no such package")
        return R(out="".join(f"{k}: {v}\n" for k, v in fields.items()))
    if cmd[0] == "apt-cache" and cmd[1] == "show":
        name = cmd[2]
        return R(out=WORLD["shows"].get(name, ""))
    if cmd[0] == "apt-cache" and cmd[1] == "policy":
        return R(out=WORLD["shows"].get("policy:" + cmd[2], ""))
    if cmd[0] == "apt-mark":
        WORLD["apt_mark"].append(list(cmd))
        if cmd[1] == "showhold":
            return R(out="".join(f"{n}\n" for n in sorted(WORLD["holds"])))
        if cmd[1] == "hold":
            WORLD["holds"].update(cmd[2:])
        if cmd[1] == "unhold":
            WORLD["holds"].difference_update(cmd[2:])
        return R()
    if cmd[0] == "dkms" and cmd[1] == "status":
        return R(out=WORLD["dkms"])
    if cmd[0] == "apt-get" and "-s" in cmd:
        return R(out=WORLD["sim"])
    return R()


def apt(argv, timeout=3600, cwd=None):
    WORLD["apt"].append(list(argv))
    if len(argv) > 1 and argv[1] == "download":
        package, _, version = argv[2].partition("=")
        (POOL / f"{package}_{version}_armhf.deb").write_text("kept")
    return R()


def modules_for(release):
    for child in MODULES.iterdir():
        if child.is_dir() or child.is_symlink():
            child.unlink() if child.is_symlink() else shutil.rmtree(child)
    path = MODULES / release
    path.mkdir(parents=True, exist_ok=True)
    (path / "kernel").mkdir()


def with_headers(release, source=T / "src"):
    path = MODULES / release
    path.mkdir(parents=True, exist_ok=True)
    target = source / f"linux-headers-{release}"
    target.mkdir(parents=True, exist_ok=True)
    build = path / "build"
    if build.is_symlink() or build.exists():
        build.unlink()
    build.symlink_to(target)


ARMBIAN_INSTALLED = {
    "armbian-bsp-cli-luckfox-lyra-zero-w-vendor": "26.05.0-trunk",
    "armbian-firmware": "26.05.0-trunk",
    "linux-dtb-vendor-rockchip": "26.05.0-trunk",
    "linux-headers-vendor-rockchip": "26.8.3",
    "linux-image-vendor-rockchip": "26.05.0-trunk",
    "linux-u-boot-luckfox-lyra-zero-w-vendor": "26.05.0-trunk",
    "u-boot-tools": "2025.01-3+deb13u1",
}
ARMBIAN_SHOW = """
Package: linux-headers-vendor-rockchip
Version: 26.11.4
Provides: linux-headers (= 6.1.172), linux-headers-armbian, armbian-vendor
Description: Armbian Linux vendor headers 6.1.172-vendor-rockchip

Package: linux-headers-vendor-rockchip
Version: 26.8.3
Provides: linux-headers (= 6.1.115), linux-headers-armbian, armbian-vendor
Description: Armbian Linux vendor headers 6.1.115-vendor-rockchip

Package: linux-headers-vendor-rockchip
Version: 26.5.1
Provides: linux-headers (= 6.1.115), linux-headers-armbian, armbian-vendor
Description: Armbian Linux vendor headers 6.1.115-vendor-rockchip
"""
PI_INSTALLED = {
    "firmware-atheros": "1:20260519-1~bpo13+1+rpt1",
    "linux-headers-6.18.50+rpt-common-rpi": "1:6.18.50-1+rpt1",
    "linux-headers-6.18.50+rpt-rpi-v8": "1:6.18.50-1+rpt1",
    "linux-headers-rpi-v8": "1:6.18.50-1+rpt1",
    "linux-image-6.18.50+rpt-rpi-v8": "1:6.18.50-1+rpt1",
    "linux-image-rpi-v8": "1:6.18.50-1+rpt1",
    "u-boot-tools": "2025.01-3+deb13u1",
}
PI_SHOW = """
Package: linux-headers-rpi-v8
Version: 1:6.18.65-1+rpt1
Depends: linux-base-rpi-v8 (= 1:6.18.65-1+rpt1), linux-headers-6.18.65+rpt-rpi-v8 (= 1:6.18.65-1+rpt1)

Package: linux-headers-rpi-v8
Version: 1:6.18.50-1+rpt1
Depends: linux-base-rpi-v8 (= 1:6.18.50-1+rpt1), linux-headers-6.18.50+rpt-rpi-v8 (= 1:6.18.50-1+rpt1)
"""

patches = [mock.patch.object(osupdates, "run", run), mock.patch.object(osupdates, "_apt", apt)]
for p in patches:
    p.start()
try:
    # The real package names, per distribution.
    check(
        "Armbian and mPWRD-OS: linux-image-<branch>-<family> and linux-headers-<branch>-<family> are board packages",
        osupdates._kind("linux-image-vendor-rockchip") == "kernel"
        and osupdates._kind("linux-headers-vendor-rockchip") == "headers",
    )
    check(
        "Raspberry Pi OS 12 and later: the linux-image-rpi-* and linux-headers-rpi-* metapackages and their versioned packages",
        all(
            osupdates._board(n)
            for n in (
                "linux-image-rpi-v8",
                "linux-image-rpi-2712",
                "linux-image-rpi-v7",
                "linux-image-6.18.50+rpt-rpi-v8",
                "linux-headers-rpi-v8",
                "linux-headers-6.18.50+rpt-rpi-v8",
                "linux-headers-6.18.50+rpt-common-rpi",
            )
        )
        and osupdates._kind("linux-headers-rpi-v8") == "headers",
    )
    check(
        "Raspberry Pi OS 11 and older: raspberrypi-kernel, its headers and bootloader are board packages now",
        osupdates._kind("raspberrypi-kernel") == "kernel"
        and osupdates._kind("raspberrypi-kernel-headers") == "headers"
        and osupdates._kind("raspberrypi-bootloader") == "bootloader",
    )
    check(
        "plain Debian: the versioned and the -<arch> metapackage names",
        all(
            osupdates._board(n)
            for n in (
                "linux-image-6.1.0-13-amd64",
                "linux-headers-6.1.0-13-amd64",
                "linux-image-amd64",
                "linux-headers-amd64",
            )
        ),
    )
    check(
        "u-boot-tools and a Raspberry Pi keyring stay out of the board's hold",
        osupdates._kind("u-boot-tools") is None and osupdates._kind("raspberrypi-archive-keyring") is None,
    )

    check(
        "a headers description matches its release as a whole token, not inside a longer neighbouring release",
        osupdates._fields_are_for({"Package": "x", "Description": "headers 6.1.115-vendor-rockchip"}, "6.1.11") is False
        and osupdates._fields_are_for(
            {"Package": "x", "Description": "headers 6.1.115-vendor-rockchip"}, "6.1.115-vendor-rockchip"
        )
        is True,
    )

    # The bench Pi: the kernel's metapackages are held but the headers' were not, so the headers could move alone.
    setup(PI_INSTALLED, shows={"linux-headers-rpi-v8": PI_SHOW})
    modules_for("6.18.50+rpt-rpi-v8")
    with_headers("6.18.50+rpt-rpi-v8")
    said = osupdates.hold_board()
    check(
        "holding a Raspberry Pi box holds the headers' metapackages and versioned packages with the kernel",
        said["id"] == "osupdates.hold.held"
        and WORLD["apt_mark"][-1][0:2] == ["apt-mark", "hold"]
        and set(WORLD["apt_mark"][-1][2:]) - {"firmware-atheros"}
        == {
            "linux-headers-6.18.50+rpt-common-rpi",
            "linux-headers-6.18.50+rpt-rpi-v8",
            "linux-headers-rpi-v8",
            "linux-image-6.18.50+rpt-rpi-v8",
            "linux-image-rpi-v8",
        }
        and "linux-headers-rpi-v8" in osupdates.holds()
        and "firmware-atheros" in WORLD["apt_mark"][-1][2:]
        and "u-boot-tools" not in WORLD["apt_mark"][-1][2:],
        (said, WORLD["apt_mark"][-1], osupdates.holds()),
    )

    # The bench Lyra: the administrator held the headers by hand after a failed upgrade. That hold is theirs.
    setup(
        ARMBIAN_INSTALLED,
        holds={"linux-headers-vendor-rockchip", "linux-image-vendor-rockchip"},
        shows={"linux-headers-vendor-rockchip": ARMBIAN_SHOW},
    )
    modules_for("6.1.115-vendor-rockchip")
    with_headers("6.1.115-vendor-rockchip")
    said = osupdates.hold_board()
    check(
        "a headers package the administrator already held is left out of irate-box's record and its hold call",
        said["id"] == "osupdates.hold.held"
        and WORLD["apt_mark"][-1][0:2] == ["apt-mark", "hold"]
        and "linux-headers-vendor-rockchip" not in WORLD["apt_mark"][-1][2:]
        and "linux-headers-vendor-rockchip" not in osupdates.holds()
        and "linux-image-vendor-rockchip" not in osupdates.holds(),
        (said, WORLD["apt_mark"][-1], osupdates.holds()),
    )
    osupdates.release_board()
    check(
        "  releasing what irate-box recorded leaves the administrator's headers hold alone",
        WORLD["holds"] == {"linux-headers-vendor-rockchip", "linux-image-vendor-rockchip"}
        and WORLD["apt_mark"][-1][0:2] == ["apt-mark", "unhold"]
        and set(WORLD["apt_mark"][-1][2:])
        == {
            "armbian-bsp-cli-luckfox-lyra-zero-w-vendor",
            "armbian-firmware",
            "linux-dtb-vendor-rockchip",
            "linux-u-boot-luckfox-lyra-zero-w-vendor",
        },
        (WORLD["apt_mark"][-1], WORLD["holds"]),
    )

    # A board update takes the kernel and its headers in one transaction, Armbian's real versions.
    setup(
        ARMBIAN_INSTALLED,
        holds={
            "armbian-bsp-cli-luckfox-lyra-zero-w-vendor",
            "armbian-firmware",
            "linux-dtb-vendor-rockchip",
            "linux-headers-vendor-rockchip",
            "linux-image-vendor-rockchip",
            "linux-u-boot-luckfox-lyra-zero-w-vendor",
        },
        shows={"linux-headers-vendor-rockchip": ARMBIAN_SHOW},
        sim=(
            "Inst linux-image-vendor-rockchip (26.11.4 armhf [armbian]) []\n"
            "Inst linux-headers-vendor-rockchip (26.11.4 armhf [armbian]) []\n"
        ),
    )
    modules_for("6.1.115-vendor-rockchip")
    with_headers("6.1.115-vendor-rockchip")
    (ETC / "board-holds.json").write_text(
        json.dumps(
            {
                "packages": [
                    "armbian-bsp-cli-luckfox-lyra-zero-w-vendor",
                    "armbian-firmware",
                    "linux-dtb-vendor-rockchip",
                    "linux-headers-vendor-rockchip",
                    "linux-image-vendor-rockchip",
                    "linux-u-boot-luckfox-lyra-zero-w-vendor",
                ]
            }
        )
    )
    said = osupdates.install_kind("board", T / "update.log")
    held = WORLD["apt_mark"][-1][2:]
    check(
        "an Armbian board update installs the kernel and its headers in one apt transaction",
        said["id"] == "osupdates.installed"
        and "linux-image-vendor-rockchip" in WORLD["apt"][-1]
        and "linux-headers-vendor-rockchip" in WORLD["apt"][-1]
        and WORLD["apt_mark"][-2][0:2] == ["apt-mark", "unhold"]
        and set(WORLD["apt_mark"][-2][2:]) == {"linux-image-vendor-rockchip", "linux-headers-vendor-rockchip"}
        and set(held) == {"linux-image-vendor-rockchip", "linux-headers-vendor-rockchip"},
        (said, WORLD["apt"][-1], WORLD["apt_mark"][-2:]),
    )

    # A held headers package does not wait in apt's list; the kernel's move still takes it.
    setup(
        ARMBIAN_INSTALLED,
        holds={"linux-image-vendor-rockchip", "linux-headers-vendor-rockchip"},
        shows={"linux-headers-vendor-rockchip": ARMBIAN_SHOW},
        sim="Inst linux-image-vendor-rockchip (26.11.4 armhf [armbian]) []\n",
    )
    modules_for("6.1.115-vendor-rockchip")
    with_headers("6.1.115-vendor-rockchip")
    (ETC / "board-holds.json").write_text(
        json.dumps({"packages": ["linux-image-vendor-rockchip", "linux-headers-vendor-rockchip"]})
    )
    said = osupdates.install_kind("board", T / "update.log")
    check(
        "a kernel update whose headers are held (and so not listed) still names the headers in the transaction",
        said["id"] == "osupdates.installed"
        and "linux-image-vendor-rockchip" in WORLD["apt"][-1]
        and "linux-headers-vendor-rockchip" in WORLD["apt"][-1]
        and "linux-headers-vendor-rockchip" in WORLD["apt_mark"][-2][2:]
        and "linux-headers-vendor-rockchip" in WORLD["apt_mark"][-1][2:],
        (said, WORLD["apt"][-1], WORLD["apt_mark"][-2:]),
    )

    # The bench Pi's board update: the metapackages' versions move together.
    setup(
        PI_INSTALLED,
        holds={"linux-image-rpi-v8", "linux-image-6.18.50+rpt-rpi-v8", "linux-headers-rpi-v8"},
        shows={"linux-headers-rpi-v8": PI_SHOW},
        sim=(
            "Inst linux-image-rpi-v8 (1:6.18.65-1+rpt1 arm64 [Raspberry Pi]) []\n"
            "Inst linux-image-6.18.50+rpt-rpi-v8 (1:6.18.65-1+rpt1 arm64 [Raspberry Pi]) []\n"
        ),
    )
    modules_for("6.18.50+rpt-rpi-v8")
    with_headers("6.18.50+rpt-rpi-v8")
    (ETC / "board-holds.json").write_text(
        json.dumps({"packages": ["linux-image-rpi-v8", "linux-image-6.18.50+rpt-rpi-v8", "linux-headers-rpi-v8"]})
    )
    said = osupdates.install_kind("board", T / "update.log")
    check(
        "a Raspberry Pi OS 12+ board update names the headers metapackage and its versioned package",
        said["id"] == "osupdates.installed"
        and "linux-image-rpi-v8" in WORLD["apt"][-1]
        and "linux-headers-rpi-v8" in WORLD["apt"][-1]
        and "linux-headers-6.18.50+rpt-rpi-v8" in WORLD["apt"][-1],
        (said, WORLD["apt"][-1]),
    )

    # The administrator froze the kernel outside irate-box: the board update leaves the kernel and its headers alone.
    setup(
        ARMBIAN_INSTALLED,
        holds={"linux-image-vendor-rockchip"},
        shows={"linux-headers-vendor-rockchip": ARMBIAN_SHOW},
        sim="Inst linux-image-vendor-rockchip (26.11.4 armhf [armbian]) []\n",
    )
    modules_for("6.1.115-vendor-rockchip")
    with_headers("6.1.115-vendor-rockchip")
    said = osupdates.install_kind("board", T / "update.log")
    unheld = {tuple(c[2:]) for c in WORLD["apt_mark"] if c[:2] == ["apt-mark", "unhold"]}
    said_msgs = said.get("args", {}).get("all", {}).get("sentences", [said])
    check(
        "an administrator-held kernel: the board update runs no apt and says the kernel and its headers were kept back",
        not WORLD["apt"]
        and ("linux-image-vendor-rockchip",) not in unheld
        and "linux-image-vendor-rockchip" in WORLD["holds"]
        and any(m.get("id") == "osupdates.kept-back" for m in said_msgs)
        and any(
            m.get("id") == "osupdates.kept-back" and m.get("args", {}).get("names") == ["linux-image-vendor-rockchip"]
            for m in said_msgs
        ),
        (said, WORLD["apt"], unheld),
    )

    # An administrator hold on a bootloader or firmware is theirs too, and is not lifted by a board update.
    setup(
        ARMBIAN_INSTALLED,
        holds={"linux-u-boot-luckfox-lyra-zero-w-vendor"},
        shows={"linux-headers-vendor-rockchip": ARMBIAN_SHOW},
        sim=(
            "Inst linux-image-vendor-rockchip (26.11.4 armhf [armbian]) []\n"
            "Inst linux-u-boot-luckfox-lyra-zero-w-vendor (26.11.4 armhf [armbian]) []\n"
        ),
    )
    modules_for("6.1.115-vendor-rockchip")
    with_headers("6.1.115-vendor-rockchip")
    (ETC / "board-holds.json").write_text(json.dumps({"packages": ["linux-image-vendor-rockchip"]}))
    said = osupdates.install_kind("board", T / "update.log")
    lifted = set()
    for c in WORLD["apt_mark"]:
        if c[:2] == ["apt-mark", "unhold"]:
            lifted.update(c[2:])
    said_msgs = said.get("args", {}).get("all", {}).get("sentences", [said])
    check(
        "an administrator-held bootloader is not lifted, not given to apt, and is said kept back",
        "linux-u-boot-luckfox-lyra-zero-w-vendor" not in WORLD["apt"][-1]
        and "linux-image-vendor-rockchip" in WORLD["apt"][-1]
        and "linux-u-boot-luckfox-lyra-zero-w-vendor" not in lifted
        and "linux-u-boot-luckfox-lyra-zero-w-vendor" in WORLD["holds"]
        and "linux-image-vendor-rockchip" in lifted
        and any(
            m.get("id") == "osupdates.kept-back"
            and "linux-u-boot-luckfox-lyra-zero-w-vendor" in m.get("args", {}).get("names", [])
            for m in said_msgs
        ),
        (said, lifted, WORLD["apt_mark"], WORLD["apt"]),
    )

    # Nothing but an administrator-held package waits: no apt install at all, and the result says what was kept.
    setup(
        ARMBIAN_INSTALLED,
        holds={"linux-u-boot-luckfox-lyra-zero-w-vendor"},
        shows={"linux-headers-vendor-rockchip": ARMBIAN_SHOW},
        sim="Inst linux-u-boot-luckfox-lyra-zero-w-vendor (26.11.4 armhf [armbian]) []\n",
    )
    modules_for("6.1.115-vendor-rockchip")
    with_headers("6.1.115-vendor-rockchip")
    before = len(WORLD["apt"])
    said = osupdates.install_kind("board", T / "update.log")
    check(
        "only an administrator-held package waits: apt is not run, and the result names it",
        said.get("id") == "osupdates.kept-back"
        and len(WORLD["apt"]) == before
        and said.get("args", {}).get("names") == ["linux-u-boot-luckfox-lyra-zero-w-vendor"],
        (said, WORLD["apt"][before:]),
    )

    # The administrator held only the headers (lyra-tft's state): the kernel and its headers still move together,
    # and the headers hold is put back afterwards without being recorded as irate-box's.
    setup(
        ARMBIAN_INSTALLED,
        holds={"linux-headers-vendor-rockchip"},
        shows={"linux-headers-vendor-rockchip": ARMBIAN_SHOW},
        sim="Inst linux-image-vendor-rockchip (26.11.4 armhf [armbian]) []\n",
    )
    modules_for("6.1.115-vendor-rockchip")
    with_headers("6.1.115-vendor-rockchip")
    said = osupdates.install_kind("board", T / "update.log")
    check(
        "an administrator-held headers package moves with the kernel and is held again, not recorded",
        said["id"] == "osupdates.installed"
        and "linux-image-vendor-rockchip" in WORLD["apt"][-1]
        and "linux-headers-vendor-rockchip" in WORLD["apt"][-1]
        and ["apt-mark", "unhold", "linux-headers-vendor-rockchip"] in WORLD["apt_mark"]
        and ["apt-mark", "hold", "linux-headers-vendor-rockchip"] in WORLD["apt_mark"]
        and "linux-headers-vendor-rockchip" in WORLD["holds"]
        and "linux-headers-vendor-rockchip" not in osupdates.holds(),
        (said, WORLD["apt"][-1], WORLD["apt_mark"], osupdates.holds()),
    )

    # Raspberry Pi OS 11's own names, a kernel update taking the headers with it.
    setup(
        {
            "raspberrypi-bootloader": "1:1.20230405-1",
            "raspberrypi-kernel": "1:1.20230405-1",
            "raspberrypi-kernel-headers": "1:1.20230405-1",
        },
        holds={"raspberrypi-bootloader", "raspberrypi-kernel", "raspberrypi-kernel-headers"},
        sim="Inst raspberrypi-kernel (1:1.20230509-1 armhf [Raspberry Pi]) []\n",
    )
    modules_for("6.1.21-v7+")
    with_headers("6.1.21-v7+")
    (ETC / "board-holds.json").write_text(
        json.dumps({"packages": ["raspberrypi-bootloader", "raspberrypi-kernel", "raspberrypi-kernel-headers"]})
    )
    said = osupdates.install_kind("board", T / "update.log")
    check(
        "Raspberry Pi OS 11's raspberrypi-kernel update names raspberrypi-kernel-headers in the transaction",
        said["id"] == "osupdates.installed"
        and "raspberrypi-kernel" in WORLD["apt"][-1]
        and "raspberrypi-kernel-headers" in WORLD["apt"][-1],
        (said, WORLD["apt"][-1] if WORLD["apt"] else []),
    )

    # The Updates doctor: the running kernel's headers are for another kernel. The real bench numbers.
    setup(
        dict(ARMBIAN_INSTALLED, **{"linux-headers-vendor-rockchip": "26.11.4"}),
        shows={"linux-headers-vendor-rockchip": ARMBIAN_SHOW},
        dpkg_l={
            "linux-headers-vendor-rockchip": [
                "/usr/src/linux-headers-6.1.172-vendor-rockchip",
                "/usr/src/linux-headers-6.1.172-vendor-rockchip/Makefile",
            ]
        },
    )
    modules_for("6.1.115-vendor-rockchip")
    (MODULES / "6.1.172-vendor-rockchip").mkdir()
    with_headers("6.1.172-vendor-rockchip")
    found = {f["id"]: f for f in osupdates.headers_finding()}
    check(
        "the doctor reports the running kernel's missing headers, naming both kernels and the repair",
        "kernel-headers" in found
        and found["kernel-headers"]["status"] == "problem"
        and "osupdates.headers.mismatch" in msg_ids(found["kernel-headers"])
        and [a["choice"] for a in found["kernel-headers"]["actions"]] == ["headers-repair"],
        found,
    )

    # No DKMS use: a box with no driver toolkit has no headers, and that is normal.
    setup({"linux-image-vendor-rockchip": "26.05.0-trunk"})
    modules_for("6.1.115-vendor-rockchip")
    check(
        "no headers and no DKMS use: no finding",
        osupdates.headers_finding() == [],
        osupdates.headers_finding(),
    )
    setup(
        {"linux-image-vendor-rockchip": "26.05.0-trunk"},
        dkms="aic8800/1.0, 6.1.115-vendor-rockchip, armv7l: installed\n",
    )
    modules_for("6.1.115-vendor-rockchip")
    found = {f["id"]: f for f in osupdates.headers_finding()}
    check(
        "no headers but a DKMS module: the missing-headers finding",
        "kernel-headers" in found and "osupdates.headers.missing" in msg_ids(found["kernel-headers"]),
        found,
    )

    # The fix: put back the version matching the running kernel from the board pool, and hold it.
    setup(
        dict(ARMBIAN_INSTALLED, **{"linux-headers-vendor-rockchip": "26.11.4"}),
        shows={"linux-headers-vendor-rockchip": ARMBIAN_SHOW},
        dpkg_l={
            "linux-headers-vendor-rockchip": [
                "/usr/src/linux-headers-6.1.172-vendor-rockchip",
            ]
        },
        debs={
            "linux-headers-vendor-rockchip_26.8.3_armhf.deb": {
                "Package": "linux-headers-vendor-rockchip",
                "Version": "26.8.3",
                "Provides": "linux-headers (= 6.1.115), linux-headers-armbian, armbian-vendor",
                "Description": "Armbian Linux vendor headers 6.1.115-vendor-rockchip",
            }
        },
        dpkg_i_hook=lambda deb: (
            WORLD["installed"].__setitem__("linux-headers-vendor-rockchip", "26.8.3"),
            with_headers("6.1.115-vendor-rockchip"),
        ),
    )
    modules_for("6.1.115-vendor-rockchip")
    (MODULES / "6.1.172-vendor-rockchip").mkdir()
    with_headers("6.1.172-vendor-rockchip")
    (POOL / "linux-headers-vendor-rockchip_26.8.3_armhf.deb").write_text("deb")
    said = osupdates.repair_headers()
    check(
        "repair installs the pool's headers .deb for the running kernel and holds it",
        said["id"] == "osupdates.headers.repaired"
        and WORLD["dpkg_i"] == [str(POOL / "linux-headers-vendor-rockchip_26.8.3_armhf.deb")]
        and "linux-headers-vendor-rockchip" in WORLD["holds"]
        and "linux-headers-vendor-rockchip" in osupdates.holds(),
        (said, WORLD["dpkg_i"], WORLD["holds"], osupdates.holds()),
    )

    # The same repair where the administrator held the wrong headers by hand: it is put right, held again, and
    # is still not recorded as irate-box's own.
    setup(
        dict(ARMBIAN_INSTALLED, **{"linux-headers-vendor-rockchip": "26.11.4"}),
        holds={"linux-headers-vendor-rockchip", "linux-image-vendor-rockchip"},
        shows={"linux-headers-vendor-rockchip": ARMBIAN_SHOW},
        dpkg_l={
            "linux-headers-vendor-rockchip": [
                "/usr/src/linux-headers-6.1.172-vendor-rockchip",
            ]
        },
        debs={
            "linux-headers-vendor-rockchip_26.8.3_armhf.deb": {
                "Package": "linux-headers-vendor-rockchip",
                "Version": "26.8.3",
                "Provides": "linux-headers (= 6.1.115), linux-headers-armbian, armbian-vendor",
                "Description": "Armbian Linux vendor headers 6.1.115-vendor-rockchip",
            }
        },
        dpkg_i_hook=lambda deb: (
            WORLD["installed"].__setitem__("linux-headers-vendor-rockchip", "26.8.3"),
            with_headers("6.1.115-vendor-rockchip"),
        ),
    )
    modules_for("6.1.115-vendor-rockchip")
    (MODULES / "6.1.172-vendor-rockchip").mkdir()
    with_headers("6.1.172-vendor-rockchip")
    (POOL / "linux-headers-vendor-rockchip_26.8.3_armhf.deb").write_text("deb")
    said = osupdates.repair_headers()
    check(
        "repair lifts the administrator's hold for the install, puts it back, and does not record it",
        said["id"] == "osupdates.headers.repaired"
        and ["apt-mark", "unhold", "linux-headers-vendor-rockchip"] in WORLD["apt_mark"]
        and ["apt-mark", "hold", "linux-headers-vendor-rockchip"] in WORLD["apt_mark"]
        and "linux-headers-vendor-rockchip" in WORLD["holds"]
        and "linux-headers-vendor-rockchip" not in osupdates.holds(),
        (said, WORLD["apt_mark"], WORLD["holds"], osupdates.holds()),
    )

    # No .deb on the box: the archive's own version that provides the running kernel.
    setup(
        dict(ARMBIAN_INSTALLED, **{"linux-headers-vendor-rockchip": "26.11.4"}),
        shows={"linux-headers-vendor-rockchip": ARMBIAN_SHOW},
        dpkg_l={
            "linux-headers-vendor-rockchip": [
                "/usr/src/linux-headers-6.1.172-vendor-rockchip",
            ]
        },
        dpkg_i_hook=lambda deb: None,
    )
    modules_for("6.1.115-vendor-rockchip")
    (MODULES / "6.1.172-vendor-rockchip").mkdir()
    with_headers("6.1.172-vendor-rockchip")
    ap = WORLD["apt"]

    def archive_install(argv, timeout=3600, cwd=None):
        ap.append(list(argv))
        if argv[0] == "apt-get" and argv[1] == "install":
            with_headers("6.1.115-vendor-rockchip")
            WORLD["installed"]["linux-headers-vendor-rockchip"] = "26.8.3"
        return R()

    with mock.patch.object(osupdates, "_apt", archive_install):
        said = osupdates.repair_headers()
    check(
        "with no .deb on the box, repair installs the archive's version that Provides the running kernel",
        said["id"] == "osupdates.headers.repaired"
        and any("linux-headers-vendor-rockchip=26.8.3" in a for a in WORLD["apt"])
        and any("--no-remove" in a for a in WORLD["apt"] if "install" in a),
        (said, WORLD["apt"]),
    )

    # Nothing wrong: no finding.
    setup(
        ARMBIAN_INSTALLED,
        dpkg_l={"linux-headers-vendor-rockchip": ["/usr/src/linux-headers-6.1.115-vendor-rockchip"]},
    )
    modules_for("6.1.115-vendor-rockchip")
    with_headers("6.1.115-vendor-rockchip")
    check(
        "a box whose running kernel has its headers has no finding",
        osupdates.headers_finding() == [],
        osupdates.headers_finding(),
    )
finally:
    for p in patches:
        p.stop()

print("ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
