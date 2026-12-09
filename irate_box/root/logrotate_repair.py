# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 NomDeTom
"""The Box doctor's logrotate repair from the console: `sudo irate-box logrotate-repair`.

Every logrotate config that is not valid text is put back from its package's .deb (checked against dpkg's md5)
or with apt-get --reinstall --force-confmiss, the two unpackaged ones from their writers, and anything else is
moved aside as name.damaged. /etc/logrotate.conf is never moved aside. Then logrotate -d runs. Root only."""

import os
import sys

from irate_box.root import restore


def main():
    if os.geteuid() != 0:
        sys.exit("run as root")
    lines = restore.logrotate_repair()
    for line in lines:
        print(line)
    if not restore.logrotate_ok(lines):
        sys.exit(1)


if __name__ == "__main__":
    main()
