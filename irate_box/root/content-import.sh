#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 NomDeTom
# Brings a content export into a box that has irate-box already: run it as root from the export's
# irate-box/ folder (a stick, or the download unpacked):  sudo sh import.sh [--dry-run] [--yes]
# Git repositories are added (one already on the box is left as it is); this box's settings, or settings
# and data, are replaced by the export's after a question (--yes answers it); toolkits are imported,
# each package checked against Debian's signatures. Books: /admin → Library → Books → USB stick.
here="$(cd "$(dirname "$0")" && pwd)"
dry=0 yes=0
for a in "$@"; do
	case "$a" in
	--dry-run) dry=1 ;;
	--yes) yes=1 ;;
	*) echo "Usage: sudo sh import.sh [--dry-run] [--yes]" >&2; echo "  --dry-run  Preview the import. It changes nothing." >&2; echo "  --yes      Replace settings and data without asking for approval." >&2; exit 2 ;;
	esac
done
hub=${IRATE_BOX_CLI:-/opt/irate-box/irate-box} state=${HUB_STATE_DIR:-/var/lib/hub}
[ -x "$hub" ] && [ -d "$state" ] || { echo "Irate-Box is not installed here. Install it first, or use an export that carries the hub program." >&2; exit 1; }
[ "$dry" = 1 ] || [ "$(id -u)" = 0 ] || { echo "Run the import as root: sudo sh $0" >&2; exit 1; }
did=0
for repo in "$here"/git/public/*.git "$here"/git/private/*.git; do
	[ -d "$repo" ] || continue
	# A link would be copied as a link, and the chown that follows would change the owner of
	# whatever it points at, outside the box's git folder.
	[ ! -L "$repo" ] || { echo "git: $repo is a symlink. Not copied."; continue; }
	dest="$state/git/$(basename "$(dirname "$repo")")/$(basename "$repo")"
	parent="$(dirname "$dest")"
	root="$(dirname "$parent")"
	if [ -e "$dest" ] || [ -L "$dest" ]; then echo "git: $dest already exists. Not replaced."; continue; fi
	if [ "$dry" = 1 ]; then echo "git: would add $dest"; continue; fi
	# Copy into a root-owned staging folder, then rename into place: the hub owns $state/git, so
	# it could swap $dest for a link between a check and a recursive chown. The rename replaces
	# a link instead of following it.
	stage="$(mktemp -d "${GIT_STAGE_ROOT:-/var/lib}/irate-box-git.XXXXXX")" || continue
	copy="$stage/$(basename "$repo")"
	if ! cp -a "$repo" "$copy"; then rm -rf "$stage"; continue; fi
	# A source swapped for a link between the check and the copy arrives as a link.
	if [ -L "$copy" ]; then rm -rf "$stage"; echo "git: $dest is a symlink. Not copied."; continue; fi
	if ! chown -R hub:hub "$copy"; then rm -rf "$stage"; continue; fi
	# The hub owns the git folder, so it could make $parent a link to a directory of its
	# choosing. Refuse before creating anything there, and check the resolved parent under
	# the expected root again before the rename.
	if [ -L "$root" ] || [ -L "$parent" ]; then
		echo "git: $dest: its folder is a link or outside $root. Not copied."
		rm -rf "$stage"
		continue
	fi
	mkdir -p "$parent"
	real_root="$(readlink -f "$root" 2>/dev/null)" || real_root=""
	real_parent="$(readlink -f "$parent" 2>/dev/null)" || real_parent=""
	if [ -L "$root" ] || [ -L "$parent" ] || [ -z "$real_parent" ] ||
		[ "$real_parent" != "$real_root/$(basename "$parent")" ]; then
		echo "git: $dest: its folder is a link or outside $root. Not copied."
		rm -rf "$stage"
		continue
	fi
	if [ -e "$dest" ] || [ -L "$dest" ]; then
		echo "git: $dest already exists. Not replaced."
		rm -rf "$stage"
		continue
	fi
	if mv -T "$copy" "$dest"; then echo "git: added $dest"; did=1; fi
	rm -rf "$stage"
done
if [ -f "$here/state-backup.tar.gz" ]; then
	echo "state: the export holds:"
	tar -tzf "$here/state-backup.tar.gz" | grep -v '/$' | cut -d/ -f2 | grep -v -e '^$' -e '^BACKUP-CONTENTS.txt$' | sort -u | sed 's/^/    /'
	if [ "$dry" = 1 ]; then
		echo "state: would replace those in $state with the export's copies. Preview only, nothing changed."
	else
		ok=$yes
		if [ "$ok" != 1 ]; then
			printf 'Replace the listed settings and data in %s with the export'"'"'s copies? Files with the same name are overwritten.\nMake a backup first. The hub restarts after the import. [y/N] ' "$state"
			read -r answer
			case "$answer" in y | Y | yes) ok=1 ;; esac
		fi
		if [ "$ok" = 1 ]; then
			runuser -u hub -- tar -xzf "$here/state-backup.tar.gz" -C "$state" --strip-components=1 \
				--exclude=irate-box-state/BACKUP-CONTENTS.txt && echo "state: restored into $state" && did=1
		else
			echo "state: not replaced"
		fi
	fi
fi
if [ -d "$here/kits" ]; then
	if [ "$dry" = 1 ]; then
		echo "toolkits: would import $(cd "$here/kits" && ls -d */*/ 2>/dev/null | cut -d/ -f2 | sort -u | tr '\n' ' ')"
	else
		echo "toolkits: importing. Each package is checked against the hashes in signed Debian indexes."
		"$hub" kits import-dir "$here/kits" --unknown-time | sed 's/^/    /'
	fi
fi
ls "$here"/*.zim >/dev/null 2>&1 && echo "books: not imported by this script. Import them on the Books page, in the USB drive section. That page checks each book."
[ "$did" != 1 ] || echo "Restarting the hub server."
[ "$did" = 1 ] && systemctl restart irate-box 2>/dev/null
exit 0
