#!/usr/bin/env python3

"""
scripts/test_reset_settings.py: Isolate the explicit settings reset.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-29"
__status__ = "Development"

# Imports.
import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, call, patch

from scripts.reset_settings import (
    ACCOUNT,
    SERVICES,
    configuration_files,
    keychain_command,
    main,
    reset_settings,
)


class ResetSettingsTests(unittest.TestCase):
    """
    Never access real settings or Keychain during reset verification.
    """

    def test_preview_and_cancel_make_no_changes(self) -> None:
        """
        Show the preview first and cancel without changes.

        :return: None.
        :rtype: None
        """

        with (
            patch("sys.argv", ["reset_settings"]),
            patch("builtins.input", return_value=""),
            patch("scripts.reset_settings.check_file", return_value=False),
            patch("scripts.reset_settings.reset_settings") as reset,
            patch("scripts.reset_settings.subprocess.run") as command,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(main(), 0)
            reset.assert_not_called()
            command.assert_not_called()
        with (
            patch("sys.argv", ["reset_settings", "--apply"]),
            patch("builtins.input") as prompt,
            patch("scripts.reset_settings.reset_settings") as reset,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(main(), 1)
            reset.assert_not_called()
            prompt.assert_not_called()

    def test_old_only_reset_needs_one_confirmation(self) -> None:
        """
        Accept a single y when no current settings need confirmation.

        :return: None.
        :rtype: None
        """

        with (
            patch("sys.argv", ["reset_settings"]),
            patch("scripts.reset_settings.sys.platform", "darwin"),
            patch("scripts.reset_settings.Path.home", return_value=Path("/x")),
            patch("scripts.reset_settings.check_file", return_value=False),
            patch("builtins.input", return_value="Y") as prompt,
            patch("scripts.reset_settings.reset_settings") as reset,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(main(), 0)
            prompt.assert_called_once()
            reset.assert_called_once_with(Path("/x"), include_current=False)

    def test_confirmed_apply_passes_current_reset_choice(self) -> None:
        """
        Confirm current and former settings separately with y or Y.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            for path in configuration_files(home)[1:]:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"settings")
            for answers in (("y", "Y"), ("Y", "y"), ("y", "n")):
                with (
                    self.subTest(answers=answers),
                    patch("sys.argv", ["reset_settings"]),
                    patch("scripts.reset_settings.sys.platform", "darwin"),
                    patch(
                        "scripts.reset_settings.Path.home", return_value=home
                    ),
                    patch("builtins.input", side_effect=answers) as prompt,
                    patch("scripts.reset_settings.reset_settings") as reset,
                    redirect_stdout(io.StringIO()) as output,
                ):
                    self.assertEqual(main(), 0)
                    self.assertEqual(prompt.call_count, 2)
                    self.assertIn("Preview only so far", output.getvalue())
                    if answers[1] == "n":
                        reset.assert_not_called()
                    else:
                        reset.assert_called_once_with(
                            home, include_current=True
                        )

    def test_reset_preserves_other_files_and_refuses_current_settings(
        self,
    ) -> None:
        """
        Delete named files only and protect shared-key current settings.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            old, current, previous = configuration_files(home)
            old.parent.mkdir(parents=True)
            current.parent.mkdir(parents=True)
            old.write_bytes(b"old")
            current.write_bytes(b"current")
            previous.parent.mkdir(parents=True)
            previous.write_bytes(b"previous")
            history = current.parent / "history.sqlite3"
            history.write_bytes(b"untouched")
            with patch(
                "scripts.reset_settings.keychain_command", return_value=True
            ) as command:
                with self.assertRaisesRegex(RuntimeError, "Nothing"):
                    reset_settings(home)
                command.assert_not_called()
                self.assertEqual(old.read_bytes(), b"old")
                self.assertEqual(current.read_bytes(), b"current")
                with redirect_stdout(io.StringIO()):
                    reset_settings(home, include_current=True)
                self.assertFalse(old.exists())
                self.assertFalse(current.exists())
                self.assertFalse(previous.exists())
                self.assertEqual(history.read_bytes(), b"untouched")
                self.assertEqual(
                    command.call_args_list,
                    [call("find", s) for s in SERVICES]
                    + [call("delete", s) for s in SERVICES],
                )

    def test_old_only_reset_is_idempotent(self) -> None:
        """
        Permit absent settings or keys without touching other data.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            old, _, _ = configuration_files(home)
            old.parent.mkdir(parents=True)
            old.write_bytes(b"old")
            with (
                patch(
                    "scripts.reset_settings.keychain_command",
                    return_value=False,
                ) as command,
                redirect_stdout(io.StringIO()),
            ):
                reset_settings(home)
                reset_settings(home)
            self.assertFalse(old.exists())
            self.assertTrue(old.parent.is_dir())
            self.assertTrue(
                all(c.args[0] == "find" for c in command.call_args_list)
            )

    def test_keychain_failure_and_symlinks_abort_before_deletion(self) -> None:
        """
        Fail closed on unsafe files or denied Keychain access.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            old, _, _ = configuration_files(home)
            old.parent.mkdir(parents=True)
            old.write_bytes(b"old")
            with (
                patch(
                    "scripts.reset_settings.keychain_command",
                    side_effect=RuntimeError("denied"),
                ),
                self.assertRaisesRegex(RuntimeError, "denied"),
            ):
                reset_settings(home)
            self.assertEqual(old.read_bytes(), b"old")
            old.unlink()
            target = home / "untouched"
            target.write_bytes(b"target")
            old.symlink_to(target)
            with patch("scripts.reset_settings.keychain_command") as command:
                with self.assertRaises(OSError):
                    reset_settings(home)
                command.assert_not_called()
            self.assertEqual(target.read_bytes(), b"target")
            old.unlink()
            old.parent.rmdir()
            old.parent.symlink_to(home, target_is_directory=True)
            with self.assertRaises(OSError):
                reset_settings(home)

    def test_keychain_commands_use_exact_service_and_account(self) -> None:
        """
        Treat only item-not-found as absent and suppress secret output.

        :return: None.
        :rtype: None
        """

        with patch("scripts.reset_settings.subprocess.run") as command:
            for operation in ("find", "delete"):
                command.return_value = Mock(returncode=0)
                self.assertTrue(keychain_command(operation, SERVICES[0]))
                args = command.call_args
                self.assertEqual(
                    args.args[0],
                    [
                        "/usr/bin/security",
                        f"{operation}-generic-password",
                        "-s",
                        SERVICES[0],
                        "-a",
                        ACCOUNT,
                    ],
                )
                self.assertEqual(args.kwargs["stdout"], subprocess.DEVNULL)
                self.assertEqual(args.kwargs["stderr"], subprocess.DEVNULL)
            command.return_value = Mock(returncode=44)
            self.assertFalse(keychain_command("find", SERVICES[0]))
            command.return_value = Mock(returncode=36)
            with self.assertRaises(RuntimeError):
                keychain_command("find", SERVICES[0])


if __name__ == "__main__":
    unittest.main()
