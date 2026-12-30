#!/bin/bash
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 NomDeTom
# The tests that need nothing but Python: the uplink and clock simulations, and the device-lock
# API against a hub started here on a spare port with throwaway state. tests/container/ (inside
# a systemd container with irate-box installed) and tests/jsdom/ (the pages, with jsdom) need
# more; each says how at the top.
set -u
# The suites check the modes the installer gives files on a box, as CI runs them: a caller's
# desktop umask (002) must not change what the tests see.
umask 022
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(dirname "$here")"
failed=0
# Every temporary file and folder the tests make goes in one folder for the run (they all take
# TMPDIR: Python's tempfile, mktemp), removed at the end, pass or fail: the tests leave theirs.
run_tmp="$(mktemp -d "${TMPDIR:-/tmp}/irate-box-tests.XXXXXX")"
export TMPDIR="$run_tmp"
pid=""
cleanup() { [ -z "$pid" ] || kill "$pid" 2>/dev/null; rm -rf "$run_tmp"; }
trap cleanup EXIT
run() {
	echo "== $1"
	local out rc
	out="$(python3 "$here/$1" 2>&1)"
	rc=$?
	grep -E "^(FAIL|failures)|Error" <<<"$out"
	[ "$rc" = 0 ] || failed=$((failed + 1))
}
run sim_uplink.py
run sim_links.py
run sim_hotspot_guards.py
run sim_hotspot_names.py
run sim_crashwatch.py
run sim_wifi_usb.py
run sim_card_history.py
run sim_doctor_sandbox.py
run sim_servicewrites.py
run sim_nand_state.py
run sim_rescue_env.py
run sim_restart_rescue.py
run sim_boot_confirm.py
run sim_recommended.py
run sim_nmrepair.py
run sim_presets.py
run sim_hardening.py
run sim_alpine_rescue.py
run sim_living_will.py
run sim_uboot_build.py
run sim_layout.py
run sim_abslot.py
run sim_readonly.py
run sim_pinmap.py
run sim_lcdtouch.py
run sim_mui.py
run sim_benchmode.py
run sim_hardware.py
run sim_overlays.py
run sim_hardware_set.py
run sim_hardware_service.py
run sim_pinsgpio.py
run sim_pinhog.py
run sim_lost_writes.py
run sim_bootkey.py
run sim_powerwatch.py
run sim_package_verify.py
run sim_logrotate_repair.py
run sim_space.py
run sim_front_writes.py
run sim_write_checked.py
run write_guard.py
run subprocess_guard.py
run regex_anchor_guard.py
run config_surface_guard.py
run sim_retain.py
run sim_nand_health.py
run sim_led.py
run sim_rfkill.py
run sim_usb_gadget.py
run sim_port_80.py
run sim_wificountry.py
run sim_box_name.py
run sim_knownradios.py
run sim_tailscale.py
run sim_watchlog.py
run sim_faulthandler.py
run sim_pagehistory.py
run sim_usb_filesystems.py
run sim_sysfs_timeout.py
run sim_firmware_integrity.py
run sim_holder.py
run sim_holdsurvey.py
run sim_appstore.py
run sim_not_found.py
run sim_appstore_admin.py
run sim_root_copies.py
run sim_install_source_modes.py
run sim_doctor_choices.py
run sim_idle.py
run sim_sbdocs.py
run sim_pkgwatch.py
run sim_pkgcache.py
run sim_update_pattern.py
run sim_os_updates.py
run sim_os_headers.py
run sim_wifijoin.py
run sim_nmconf.py
run sim_nmhandover.py
run sim_watchdogs_alive.py
run sim_low_memory.py
run sim_build_bounds.py
run sim_nmconnection.py
run sim_netpolicy.py
run sim_otherap.py
run sim_store_quota.py
run sim_shared_text.py
run sim_pastebin.py
run sim_store_edges.py
run sim_store_app_scope.py
run sim_radiotests.py
run sim_radiocaps.py
run sim_roaming.py
run sim_backup.py
run sim_declared_services.py
run sim_declared_checks.py
run sim_ownchecks.py
run sim_web_probes.py
run sim_service_probe.py
run sim_one_login.py
run sim_device_pin.py
run sim_signin.py
run sim_passwords.py
run sim_account_nav.py
run sim_health_accept.py
run sim_housecall.py
run sim_card_genuine.py
run housecall_guard.py
run sim_restore.py
run sim_clock_sources.py
run sim_clock_behind.py
run sim_secdoctor_accounts.py
run sim_secdoctor_manifest.py
run sim_secdoctor_missing.py
run sim_secdoctor_sandbox.py
run sim_front_sandbox.py
run sim_secdoctor_stale.py
run sim_pin_advisories.py
run sim_secdoctor_kernel_features.py
run sim_ap_refresh.py
run sim_helper_busy.py
run sim_widths.py
run sim_wifisync.py
run sim_notes_download.py
run sim_notebooks.py
run sim_card_writes.py
run sim_admin_apps.py
run sim_visibility.py
run sim_folders.py
run sim_calculators.py
run sim_drawing_folder.py
run sim_svgedit_bundle.py
run sim_svg_route.py
run sim_svg_root.py
run sim_visitors.py
run sim_status_tiles.py
run sim_reports.py
run sim_prefs.py
run sim_tour.py
run sim_seen.py
run sim_svchistory.py
run sim_storage.py
run sim_rtc.py
run sim_tls.py
run sim_tls_default.py
run sim_mesh.py
run sim_setup_code.py
run sim_accounts.py
run sim_selfupdate.py
run sim_configs.py
run sim_validate.py
run sim_downloads.py
run sim_codeql_model.py
run sim_hostile_corpus.py
run sink_guard.py
run sim_root_configs.py
run sim_hub_inputs.py
run sim_forwarded.py
run sim_queries_paths.py
run sim_uploads.py
run sim_inspircd.py
run sim_irc_group.py
run sim_irc_app.py
run sim_books.py
run sim_cross_mount.py
run sim_podcast.py
run sim_librarydrive.py
run sim_ghpace.py
run sim_cut_short.py
run sim_download_bounds.py
run sim_internet.py
run sim_rebinding.py
run sim_pin.py
run sim_local_addons.py
run sim_manifest_docs.py
run sim_install_queue.py
run sim_install_pending.py
run sim_source_words.py
run sim_jspaint_bundle.py
run sim_drawio_bundle.py
run sim_adapt_pdfjs.py
run api_admin_gate.py
run api_https_gate.py
run api_parsing.py
run doctor_guard.py
run msg_guard.py
run terms_guard.py
run static_msg_guard.py
run save_guard.py
run popup_guard.py
run sim_netinv.py
run sim_apmode.py
run sim_hub_without_root.py
run sim_syncthing_gui.py
run sim_confine.py
run root_trust_guard.py
run sim_reach.py
run theme_guard.py
run link_guard.py
run icon_guard.py
run root_routes_guard.py
run sim_root_links.py
run cgit_guard.py
run sim_security_image.py
run sim_package_origins.py
run sim_forged_requests.py
run sim_git_public.py
run sim_git_levels.py
run origin_guard.py
run unit_guard.py
run security_manifest_guard.py
run sim_secmanifest_generate.py
run uninstall_guard.py
run sim_mirrors.py
run sim_gitaddon.py
run sim_ci_view.py
run sim_ci_memory.py
run sim_pio_bundle.py
run sim_firmware_bundle.py
run sim_proving.py
run sim_factory.py
run sim_toolkits.py
run sim_kit_base_status.py
run sim_rkboard.py
run sim_rksetup.py
run sim_rkimages.py
run sim_rkserial.py
run sim_ownserial.py
run sim_rkcard.py
run sim_rkpresets.py
run sim_rkspot.py
run sim_rkssh.py
run sim_rkfinish.py
run sim_rkactions.py
run sim_boarddoctor.py
run sim_aptram.py
run sim_kits_usb.py
run sim_bundle_apps.py
run sim_kitauto.py
run sim_secdoctor_debsecan.py
run sim_deepaudit.py
run sim_image_step.py
run sim_image_health.py
run sim_offline_step.py
run sim_firewall.py
run sim_secdoctor_joint.py
run sim_secdoctor_lyra.py
run sim_signing.py
run sim_update_doctor.py
run install_defaults_guard.py
run sim_security_manifest.py
run sim_security_changes.py
run sim_update_parts.py
run sim_updates_addons.py
run sim_update_source_view.py
run sim_update_security_carry.py
run sim_share.py
run sim_guest_net.py
run sim_overview_net.py
run guide_guard.py
# tests/guide-pending: the guide waits for its own pass (the file says why). Until it is deleted, the guide's
# stale labels are listed as a warning, not a failure.
if [ -f "$here/guide-pending" ]; then
	echo "== guide_labels_guard.py (warning: tests/guide-pending)"
	python3 "$here/guide_labels_guard.py" | grep -c "^FAIL" | sed 's/$/ guide page(s) name renamed labels/'
else
	run guide_labels_guard.py
fi

state="$(mktemp -d)"
# shellcheck source=tests/start-hub.sh
. "$here/start-hub.sh"
if start_hub "$state" "$state/server.log"; then
	PORT=$port run api_locks.py
else
	echo "== api_locks.py: no hub to run against"
	failed=$((failed + 1))
fi

# A warning, not a failure: names, plan references and dated comments in the code (history_guard.py --strict fails).
echo "== history_guard.py"
python3 "$here/history_guard.py" | tail -1

[ "$failed" = 0 ] && echo "all passed" || echo "$failed suite(s) failed"
exit $((failed > 0))
