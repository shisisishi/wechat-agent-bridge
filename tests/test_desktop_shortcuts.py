"""Tests for built-in Windows Desktop shortcut creation, inspection, repair, and removal."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bridge import __version__ as BRIDGE_VERSION
from bridge import win_integration
import run as cli_run

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class DesktopShortcutsTests(unittest.TestCase):
    def test_shortcut_specs_point_to_launcher_and_existing_icon(self) -> None:
        specs = win_integration.get_desktop_shortcut_specs(PROJECT_ROOT, sys.executable)
        self.assertEqual(len(specs), 2)
        filenames = [s["filename"] for s in specs]
        self.assertEqual(filenames, list(win_integration.DESKTOP_SHORTCUT_FILES))

        studio, widget = specs
        self.assertIn("launch_desktop.pyw", studio["arguments"])
        self.assertIn("--app hybrid --mode both", studio["arguments"])
        self.assertIn("--app hybrid --mode widget", widget["arguments"])
        self.assertEqual(Path(studio["working_dir"]).resolve(), PROJECT_ROOT.resolve())

        expected_icon = PROJECT_ROOT / "assets" / "wechat_todo.ico"
        self.assertTrue(expected_icon.exists())
        self.assertTrue(studio["icon_location"].startswith(str(expected_icon)))
        self.assertTrue(widget["icon_location"].startswith(str(expected_icon)))

    def test_non_windows_graceful_fallback(self) -> None:
        with mock.patch.object(win_integration.os, "name", "posix"):
            status = win_integration.get_desktop_shortcuts_status(PROJECT_ROOT, sys.executable)
            self.assertFalse(status["supported"])
            self.assertFalse(status["needs_repair"])
            ok_inst, msg_inst = win_integration.install_desktop_shortcuts(PROJECT_ROOT, sys.executable)
            self.assertFalse(ok_inst)
            self.assertIn("Windows", msg_inst)
            ok_rem, msg_rem = win_integration.remove_desktop_shortcuts()
            self.assertFalse(ok_rem)
            self.assertIn("Windows", msg_rem)

    @unittest.skipUnless(os.name == "nt", "Windows .lnk shortcut creation only runs on Windows")
    def test_install_inspect_repair_and_remove_in_temp_desktop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_desktop = Path(tmp)

            before = win_integration.get_desktop_shortcuts_status(
                PROJECT_ROOT, sys.executable, desktop_dir=tmp_desktop
            )
            self.assertTrue(before["supported"])
            self.assertFalse(before["all_installed"])
            self.assertFalse(before["all_valid"])
            self.assertTrue(before["needs_repair"])
            for item in before["items"]:
                self.assertIn("missing", item["issues"])

            ok, msg = win_integration.install_desktop_shortcuts(
                PROJECT_ROOT, sys.executable, desktop_dir=tmp_desktop
            )
            self.assertTrue(ok, msg)
            for filename in win_integration.DESKTOP_SHORTCUT_FILES:
                self.assertTrue((tmp_desktop / filename).exists())

            after = win_integration.get_desktop_shortcuts_status(
                PROJECT_ROOT, sys.executable, desktop_dir=tmp_desktop
            )
            self.assertTrue(after["all_installed"])
            self.assertTrue(after["all_valid"])
            self.assertFalse(after["needs_repair"])

            # Simulate a stale shortcut pointing to an outdated working directory
            stale_lnk = tmp_desktop / win_integration.DESKTOP_SHORTCUT_FILES[0]
            bad_spec = dict(win_integration.get_desktop_shortcut_specs(PROJECT_ROOT, sys.executable)[0])
            bad_spec["working_dir"] = str(tmp_desktop)
            win_integration._write_shortcut_powershell(stale_lnk, bad_spec)

            stale_status = win_integration.get_desktop_shortcuts_status(
                PROJECT_ROOT, sys.executable, desktop_dir=tmp_desktop
            )
            self.assertFalse(stale_status["all_valid"])
            self.assertTrue(stale_status["needs_repair"])
            self.assertIn("workdir_mismatch", stale_status["items"][0]["issues"])

            # Re-install repairs the stale shortcut
            ok_rep, msg_rep = win_integration.install_desktop_shortcuts(
                PROJECT_ROOT, sys.executable, desktop_dir=tmp_desktop
            )
            self.assertTrue(ok_rep, msg_rep)
            repaired = win_integration.get_desktop_shortcuts_status(
                PROJECT_ROOT, sys.executable, desktop_dir=tmp_desktop
            )
            self.assertTrue(repaired["all_valid"])

            # Remove cleans up all managed shortcuts
            ok_rm, msg_rm = win_integration.remove_desktop_shortcuts(desktop_dir=tmp_desktop)
            self.assertTrue(ok_rm, msg_rm)
            for filename in win_integration.DESKTOP_SHORTCUT_FILES:
                self.assertFalse((tmp_desktop / filename).exists())

            # Idempotent second removal
            ok_rm2, _ = win_integration.remove_desktop_shortcuts(desktop_dir=tmp_desktop)
            self.assertTrue(ok_rm2)

    def test_cli_parser_flags_and_dynamic_version(self) -> None:
        parser = cli_run.build_parser()
        self.assertIn(f"v{BRIDGE_VERSION}", parser.description or "")
        args = parser.parse_args(["--install-shortcuts", "--json"])
        self.assertTrue(args.install_shortcuts)
        self.assertTrue(args.as_json)
        args_rm = parser.parse_args(["--remove-shortcuts"])
        self.assertTrue(args_rm.remove_shortcuts)


if __name__ == "__main__":
    unittest.main()
