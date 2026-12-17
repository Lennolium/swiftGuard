#!/usr/bin/env python3

"""
platform/test_autostart.py: Test private login agents without launchctl.

All filesystem fixtures live beneath this project, never in the user's
LaunchAgents directory. Process completion and deadlines are simulated.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

# Imports.
import inspect
import os
import plistlib
import shutil
import stat
import unittest
import uuid
from pathlib import Path
from typing import ClassVar, cast
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QProcess
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from core.platform import autostart
from core.platform.autostart import (
    LABEL,
    PROJECT,
    AutostartService,
    launch_command,
)


class FakeProcess(QProcess):
    """
    Preserve real Qt lifecycle semantics without starting any process.
    """

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Initialize inert process state.

        :param parent: Service owning this process.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.current_state = QProcess.ProcessState.NotRunning
        self.commands: list[tuple[str, list[str]]] = []
        self.kills = 0

    def start(
        self,
        *args: object,
        **kwargs: object,
    ) -> None:
        """
        Record exactly one command without running launchctl.

        :param args: Program and argument vector.
        :type args: object
        :param kwargs: Unused Qt overload arguments.
        :type kwargs: object
        :return: None.
        :rtype: None
        """

        del kwargs
        self.commands.append((cast(str, args[0]), cast(list[str], args[1])))
        self.current_state = QProcess.ProcessState.Running

    def state(self) -> QProcess.ProcessState:
        """
        Return simulated process state.

        :return: Simulated process state.
        :rtype: QProcess.ProcessState
        """

        return self.current_state

    def kill(self) -> None:
        """
        Count termination requests without completing synchronously.

        :return: None.
        :rtype: None
        """

        self.kills += 1

    def complete(
        self,
        code: int = 0,
        status: QProcess.ExitStatus = QProcess.ExitStatus.NormalExit,
    ) -> None:
        """
        Deliver a manually selected asynchronous exit.

        :param code: Simulated launchctl status.
        :type code: int
        :param status: Normal or crashed exit.
        :type status: QProcess.ExitStatus
        :return: None.
        :rtype: None
        """

        self.current_state = QProcess.ProcessState.NotRunning
        self.finished.emit(code, status)


class AutostartTests(unittest.TestCase):
    """
    Verify command provenance, persistence and bootout cancellation.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Keep the Qt event dispatcher alive without opening a window.

        :return: None.
        :rtype: None
        """

        cls.app = cast(
            QApplication,
            QApplication.instance() or QApplication([]),
        )

    def setUp(self) -> None:
        """
        Isolate every filesystem path and replace all process execution.

        :return: None.
        :rtype: None
        """

        self.root = PROJECT / "tests" / f".autostart-{uuid.uuid4().hex}"
        self.root.mkdir(mode=0o700)
        self.addCleanup(shutil.rmtree, self.root)
        self.path = self.root / "LaunchAgents" / f"{LABEL}.plist"
        self.uid = os.getuid()
        self.uid_patch = patch.object(
            autostart.os, "getuid", return_value=self.uid
        )
        self.uid_patch.start()
        self.addCleanup(self.uid_patch.stop)
        self.platform = patch.object(autostart.sys, "platform", "darwin")
        self.platform.start()
        self.addCleanup(self.platform.stop)
        self.process_patch = patch.object(autostart, "QProcess", FakeProcess)
        self.process_patch.start()
        self.addCleanup(self.process_patch.stop)
        self.service = AutostartService(self.path)
        self.process = cast(FakeProcess, self.service.process)
        self.changed = QSignalSpy(self.service.changed)
        self.failed = QSignalSpy(self.service.failed)
        self.addCleanup(self._close_service)

    def _close_service(self) -> None:
        """
        Finish fake work before deleting Qt objects.

        :return: None.
        :rtype: None
        """

        self.service.stop()
        self.process.complete()
        self.service.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def _save(
        self,
        payload: dict[str, object] | None = None,
    ) -> bytes:
        """
        Persist a private fixture using the expected owned schema.

        :param payload: Optional modified schema.
        :type payload: dict[str, object] or None
        :return: Serialized fixture bytes.
        :rtype: bytes
        """

        self.path.parent.mkdir(mode=0o700, exist_ok=True)
        data = plistlib.dumps(
            self.service._payload() if payload is None else payload
        )
        self.path.write_bytes(data)
        self.path.chmod(0o600)
        return data

    def test_source_command_is_absolute_and_keeps_interpreter_link(
        self,
    ) -> None:
        """
        Retain virtualenv identity and forward only the dev selector.

        :return: None.
        :rtype: None
        """

        executable = self.root / "environment with spaces" / "bin" / "python"
        for arguments, suffix in (
            (["main.py", "--private-value"], []),
            (["main.py", "--dev", "--private-value"], ["--dev"]),
        ):
            self.assertEqual(
                launch_command(executable, arguments, self.root),
                [str(executable), "-B", str(self.root / "main.py"), *suffix],
            )
        with self.assertRaises(ValueError):
            launch_command(Path("python"), [], self.root)

    def test_genuine_production_app_uses_launch_services(self) -> None:
        """
        Locate the enclosing app, not an app name in argv or cwd.

        :return: None.
        :rtype: None
        """

        bundle = self.root / "swift Guard.app"
        executable = bundle / "Contents" / "MacOS" / "swiftGuard"
        executable.parent.mkdir(parents=True)
        executable.touch()
        info = {
            "CFBundleIdentifier": "dev.lennolium.swiftguard",
            "CFBundlePackageType": "APPL",
            "CFBundleExecutable": "swiftGuard",
        }
        metadata = bundle / "Contents" / "Info.plist"
        metadata.write_bytes(plistlib.dumps(info))
        self.assertEqual(
            launch_command(executable, ["main", "--dev"], self.root),
            ["/usr/bin/open", "-a", str(bundle), "--args", "--dev"],
        )
        with (
            patch.object(autostart.sys, "executable", str(executable)),
            patch.object(autostart.sys, "argv", ["main", "--dev"]),
            patch.object(self.process, "start") as start,
        ):
            self.service.set_enabled(True)
        start.assert_not_called()
        payload = plistlib.loads(self.path.read_bytes())
        self.assertIs(payload["RunAtLoad"], True)
        self.assertEqual(
            payload["ProgramArguments"],
            ["/usr/bin/open", "-a", str(bundle), "--args", "--dev"],
        )
        self.assertEqual(payload["AssociatedBundleIdentifiers"], [LABEL])
        self.assertEqual(self.changed.at(0), [True])
        info["CFBundleExecutable"] = "unrelated"
        metadata.write_bytes(plistlib.dumps(info))
        self.assertEqual(
            launch_command(executable, [], self.root)[0], str(executable)
        )

    def test_development_consent_bundle_is_not_an_app_launcher(self) -> None:
        """
        Restart copied development Python with the source script.

        :return: None.
        :rtype: None
        """

        bundle = self.root / "swiftGuard Development.app"
        executable = bundle / "Contents" / "MacOS" / "swiftGuard"
        executable.parent.mkdir(parents=True)
        executable.touch()
        (bundle / "Contents" / "Info.plist").write_bytes(
            plistlib.dumps(
                {
                    "CFBundleIdentifier": (
                        "dev.lennolium.swiftguard.development"
                    ),
                    "CFBundlePackageType": "APPL",
                    "CFBundleExecutable": "swiftGuard",
                }
            )
        )
        self.assertEqual(
            launch_command(executable, ["--dev"], self.root),
            [str(executable), "-B", str(self.root / "main.py"), "--dev"],
        )

    def test_bundled_python_selects_actual_application_executable(
        self,
    ) -> None:
        """
        Attribute compiled login startup to swiftGuard, not Python.

        :return: None.
        :rtype: None
        """

        bundle = self.root / "swiftGuard.app"
        macos = bundle / "Contents/MacOS"
        macos.mkdir(parents=True)
        (macos / "swiftGuard").touch()
        (macos / "Python").touch()
        (bundle / "Contents/Info.plist").write_bytes(
            plistlib.dumps(
                {
                    "CFBundleIdentifier": LABEL,
                    "CFBundlePackageType": "APPL",
                    "CFBundleExecutable": "swiftGuard",
                }
            )
        )
        self.assertEqual(
            launch_command(macos / "Python", [], self.root),
            ["/usr/bin/open", "-a", str(bundle), "--args"],
        )

    def test_legacy_agent_migrates_after_confirmed_disable(self) -> None:
        """
        Disable the old job without terminating its running app.

        :return: None.
        :rtype: None
        """

        self.path.parent.mkdir(mode=0o700)
        payload = self.service._payload()
        payload["Label"] = autostart.LEGACY_LABEL
        old = self.service._legacy
        before = plistlib.dumps(payload)
        old.write_bytes(before)
        old.chmod(0o600)
        self.assertTrue(self.service.enabled())
        self.assertTrue(self.service.needs_migration())
        self.service.set_enabled(True)
        self.assertEqual(old.read_bytes(), before)
        self.assertFalse(self.path.exists())
        self.assertEqual(
            self.process.commands[-1],
            (
                "/bin/launchctl",
                ["disable", f"gui/{self.uid}/{autostart.LEGACY_LABEL}"],
            ),
        )
        self.process.complete()
        self.assertFalse(old.exists())
        self.assertEqual(
            plistlib.loads(self.path.read_bytes())["Label"], LABEL
        )
        self.assertEqual(self.changed.at(0), [True])

    def test_legacy_disable_failure_and_write_failure_preserve_opt_in(
        self,
    ) -> None:
        """
        Do not silently remove a saved opt-in when migration fails.

        :return: None.
        :rtype: None
        """

        self.path.parent.mkdir(mode=0o700)
        payload = self.service._payload()
        payload["Label"] = autostart.LEGACY_LABEL
        old = self.service._legacy
        before = plistlib.dumps(payload)
        old.write_bytes(before)
        old.chmod(0o600)
        self.service.set_enabled(False)
        self.process.complete(5)
        self.assertEqual(old.read_bytes(), before)
        self.service.set_enabled(True)
        with patch.object(
            self.service, "_write", side_effect=OSError("fixture")
        ):
            self.process.complete()
        self.assertEqual(
            self.process.commands[-1],
            (
                "/bin/launchctl",
                ["enable", f"gui/{self.uid}/{autostart.LEGACY_LABEL}"],
            ),
        )
        self.process.complete()
        self.assertEqual(old.read_bytes(), before)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.changed.count(), 0)
        self.service.set_enabled(False)
        self.process.complete(0)
        self.assertFalse(old.exists())
        self.assertEqual(self.changed.at(0), [False])

    def test_both_labels_are_removed_only_after_both_jobs_are_handled(
        self,
    ) -> None:
        """
        Remove duplicate owned agents without skipping the legacy job.

        :return: None.
        :rtype: None
        """

        current = self._save()
        payload = plistlib.loads(current)
        payload["Label"] = autostart.LEGACY_LABEL
        old = self.service._legacy
        old.write_bytes(plistlib.dumps(payload))
        old.chmod(0o600)
        self.service.set_enabled(False)
        self.process.complete()
        self.assertTrue(self.path.exists())
        self.assertTrue(old.exists())
        self.assertEqual(
            self.process.commands[-1],
            (
                "/bin/launchctl",
                ["disable", f"gui/{self.uid}/{autostart.LEGACY_LABEL}"],
            ),
        )
        self.process.complete()
        self.assertFalse(self.path.exists())
        self.assertFalse(old.exists())
        self.assertEqual(self.changed.at(0), [False])

    def test_legacy_unlink_failure_restores_canonical_opt_in(self) -> None:
        """
        Roll back both persistence and job disable if migration fails.

        :return: None.
        :rtype: None
        """

        self.path.parent.mkdir(mode=0o700)
        payload = self.service._payload()
        payload["Label"] = autostart.LEGACY_LABEL
        old = self.service._legacy
        before = plistlib.dumps(payload)
        old.write_bytes(before)
        old.chmod(0o600)
        unlink = autostart.os.unlink

        def fail_old(
            path: str,
            *,
            dir_fd: int,
        ) -> None:
            """
            Inject only the legacy plist removal failure.

            :param path: Descriptor-relative unlink target.
            :type path: str
            :param dir_fd: Owned fixture directory descriptor.
            :type dir_fd: int
            :return: None.
            :rtype: None
            """

            if path == old.name:
                raise OSError("fixture")
            unlink(path, dir_fd=dir_fd)

        self.service.set_enabled(True)
        with patch.object(autostart.os, "unlink", side_effect=fail_old):
            self.process.complete()
        self.assertEqual(old.read_bytes(), before)
        self.assertFalse(self.path.exists())
        self.process.complete()
        self.assertEqual(self.failed.at(0), ["io"])
        self.assertEqual(self.changed.count(), 0)

    def test_constructor_is_inert_and_parent_keyword_is_supported(
        self,
    ) -> None:
        """
        Construction must not create even the LaunchAgents directory.

        :return: None.
        :rtype: None
        """

        self.assertTrue(self.service.available)
        self.assertFalse(self.path.parent.exists())
        self.assertFalse(self.service.enabled())
        self.assertEqual(self.process.commands, [])
        parent = QObject()
        with patch.object(autostart.Path, "home", return_value=self.root):
            service = AutostartService(parent=parent)
        self.assertIs(service.parent(), parent)
        self.assertFalse(service.enabled())
        self.assertFalse((self.root / "Library").exists())
        self.assertEqual(cast(FakeProcess, service.process).commands, [])
        service.stop()

    def test_backend_never_uses_blocking_process_waits(self) -> None:
        """
        Protect shutdown and error paths against synchronous waiting.

        :return: None.
        :rtype: None
        """

        self.assertNotIn("waitFor", inspect.getsource(autostart))

    def test_enable_saves_only_and_disable_commits_after_exit(
        self,
    ) -> None:
        """
        Save private schema and remove it only after successful bootout.

        :return: None.
        :rtype: None
        """

        executable = Path(autostart.sys.executable)
        with (
            patch.object(autostart.sys, "argv", ["main.py", "--dev"]),
            patch.object(self.process, "start") as start,
        ):
            self.service.set_enabled(True)
            self.assertTrue(self.service.enabled())
        start.assert_not_called()
        self.assertEqual(self.process.commands, [])
        self.assertFalse(self.service.timer.isActive())
        self.assertEqual(self.changed.at(0), [True])
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        payload = plistlib.loads(self.path.read_bytes())
        self.assertIs(payload["RunAtLoad"], True)
        self.assertIs(payload["KeepAlive"], False)
        self.assertEqual(payload["ProcessType"], "Interactive")
        self.assertEqual(payload["Label"], LABEL)
        self.assertEqual(
            payload["ProgramArguments"],
            [str(executable), "-B", str(PROJECT / "main.py"), "--dev"],
        )
        self.service.set_enabled(False)
        self.assertTrue(self.path.exists())
        self.assertEqual(
            self.process.commands[-1],
            ("/bin/launchctl", ["bootout", f"gui/{self.uid}/{LABEL}"]),
        )
        self.process.complete()
        self.assertFalse(self.path.exists())
        self.assertEqual(self.changed.at(1), [False])
        self.assertEqual(self.failed.count(), 0)

    def test_enable_write_failure_leaves_no_new_plist(self) -> None:
        """
        Failed persistence must not publish a successful opt-in.

        :return: None.
        :rtype: None
        """

        for index, operation in enumerate(("fsync", "replace")):
            with patch.object(
                autostart.os, operation, side_effect=OSError("private")
            ):
                self.service.set_enabled(True)
            self.assertFalse(self.path.exists())
            self.assertEqual(list(self.path.parent.iterdir()), [])
            self.assertEqual(self.failed.at(index), ["io"])
        self.assertEqual(self.changed.count(), 0)
        self.assertEqual(self.process.commands, [])

    def test_enable_write_failure_preserves_exact_previous_dev_choice(
        self,
    ) -> None:
        """
        Preserve prior bytes if saving a different dev mode fails.

        :return: None.
        :rtype: None
        """

        with patch.object(autostart.sys, "argv", ["main.py"]):
            before = self._save()
            with (
                patch.object(autostart.sys, "argv", ["main.py", "--dev"]),
                patch.object(
                    autostart.os, "fsync", side_effect=OSError("private")
                ),
            ):
                self.service.set_enabled(True)
                self.assertEqual(self.path.read_bytes(), before)
                self.assertTrue(self.service.enabled())
        self.assertEqual(self.failed.at(0), ["io"])
        self.assertEqual(self.changed.count(), 0)
        self.assertEqual(self.process.commands, [])

    def test_bootout_only_accepts_specific_missing_job_status(self) -> None:
        """
        Code three is idempotent; other failed exits preserve opt-in.

        :return: None.
        :rtype: None
        """

        before = self._save()
        self.service.set_enabled(False)
        self.process.complete(5)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.failed.at(0), ["launchctl"])
        self.service.set_enabled(False)
        self.process.complete(3)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.changed.at(0), [False])

    def test_crashed_bootout_does_not_accept_missing_job_code(self) -> None:
        """
        A crash must never be treated as a successful removal.

        :return: None.
        :rtype: None
        """

        before = self._save()
        self.service.set_enabled(False)
        self.process.complete(3, QProcess.ExitStatus.CrashExit)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.failed.at(0), ["launchctl"])

    def test_timeout_and_process_error_preserve_opt_in(
        self,
    ) -> None:
        """
        Kill once, never wait, and ignore subsequent completion signals.

        :return: None.
        :rtype: None
        """

        before = self._save()
        self.service.set_enabled(False)
        self.service.timer.timeout.emit()
        self.assertEqual(self.failed.at(0), ["timeout"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.process.kills, 1)
        self.process.complete(9)
        self.assertEqual(self.failed.count(), 1)
        self.service.set_enabled(False)
        self.process.errorOccurred.emit(QProcess.ProcessError.FailedToStart)
        self.assertEqual(self.failed.at(1), ["launchctl"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.changed.count(), 0)

    def test_disable_timeout_preserves_owned_plist(self) -> None:
        """
        Timing out must not revoke the persisted user choice.

        :return: None.
        :rtype: None
        """

        before = self._save()
        self.service.set_enabled(False)
        self.service.timer.timeout.emit()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.failed.at(0), ["timeout"])

    def test_stop_cancels_disable_without_signals_or_waiting(self) -> None:
        """
        Preserve saved bytes and ignore late completion.

        :return: None.
        :rtype: None
        """

        before = self._save()
        self.service.set_enabled(False)
        self.service.stop()
        self.assertEqual(self.process.kills, 1)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.service.timer.isActive())
        self.process.complete()
        self.assertEqual(self.changed.count(), 0)
        self.assertEqual(self.failed.count(), 0)
        self.service.set_enabled(True)
        self.assertEqual(len(self.process.commands), 1)

    def test_stop_preserves_successfully_enabled_entry(self) -> None:
        """
        Shutdown must not revoke a newly saved next-login choice.

        :return: None.
        :rtype: None
        """

        self.service.set_enabled(True)
        before = self.path.read_bytes()
        self.service.stop()
        self.process.complete()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(self.service.enabled())
        self.assertEqual(self.changed.count(), 1)
        self.assertEqual(self.changed.at(0), [True])
        self.assertEqual(self.failed.count(), 0)
        self.assertEqual(self.process.commands, [])
        self.assertEqual(self.process.kills, 0)

    def test_stop_does_not_remove_existing_opt_in(self) -> None:
        """
        Closing the app is not an explicit disabling action.

        :return: None.
        :rtype: None
        """

        before = self._save()
        self.service.set_enabled(False)
        self.service.stop()
        self.process.complete()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.changed.count(), 0)

    def test_destroyed_owner_retires_running_process_without_wait(
        self,
    ) -> None:
        """
        A killed child outlives its owner until it exits.

        :return: None.
        :rtype: None
        """

        owner = QObject()
        service = AutostartService(self.path, parent=owner)
        process = cast(FakeProcess, service.process)
        self._save()
        service.set_enabled(False)
        service.stop()
        owner.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertIsNone(process.parent())
        self.assertIn(process, autostart._RETIRING)
        process.complete()
        self.assertNotIn(process, autostart._RETIRING)

    def test_repeated_requests_do_not_start_concurrent_processes(self) -> None:
        """
        Pending transactions remain bounded and cannot be overwritten.

        :return: None.
        :rtype: None
        """

        self._save()
        self.service.set_enabled(False)
        self.service.set_enabled(True)
        self.assertEqual(len(self.process.commands), 1)
        self.assertEqual(self.failed.at(0), ["launchctl"])
        self.process.complete()
        self.service.set_enabled(True)
        self.assertEqual(len(self.process.commands), 1)
        self.assertEqual(self.changed.at(1), [True])
        self.service.set_enabled(True)
        self.assertEqual(len(self.process.commands), 1)
        self.assertEqual(self.changed.at(2), [True])

    def test_disabled_absent_entry_is_idempotent(self) -> None:
        """
        Do not run launchctl or create directories for absent entries.

        :return: None.
        :rtype: None
        """

        self.service.set_enabled(False)
        self.assertEqual(self.changed.at(0), [False])
        self.assertFalse(self.path.parent.exists())
        self.assertEqual(self.process.commands, [])

    def test_unsupported_platform_and_root_do_not_touch_files(self) -> None:
        """
        Never install a root or non-macOS login agent.

        :return: None.
        :rtype: None
        """

        with patch.object(autostart.sys, "platform", "linux"):
            self.assertFalse(self.service.available)
            self.service.set_enabled(True)
        self.service._uid = 0
        self.assertFalse(self.service.available)
        self.service.set_enabled(True)
        self.assertEqual(self.failed.count(), 2)
        self.assertEqual(self.failed.at(0), ["unsupported"])
        self.assertFalse(self.path.parent.exists())

    def test_unsafe_schema_and_commands_are_never_overwritten(self) -> None:
        """
        Do not claim or delete unrelated or malformed launch agents.

        :return: None.
        :rtype: None
        """

        for key, value in (
            ("Label", "some.other.agent"),
            (autostart.SCHEMA_KEY, 2),
            ("ProgramArguments", ["/bin/rm", "-rf", "/"]),
            ("RunAtLoad", 1),
            ("KeepAlive", True),
            ("WorkingDirectory", "/"),
        ):
            with self.subTest(key=key):
                payload = self.service._payload()
                payload[key] = value
                before = self._save(payload)
                with self.assertRaises(ValueError):
                    self.service.enabled()
                for desired in (True, False):
                    self.service.set_enabled(desired)
                    self.assertEqual(self.path.read_bytes(), before)
                    self.assertEqual(
                        self.failed.at(self.failed.count() - 1), ["unsafe"]
                    )
        self.assertEqual(self.process.commands, [])

    def test_malformed_and_nonregular_entries_surface_read_errors(
        self,
    ) -> None:
        """
        Existing invalid entries must not look like a disabled checkbox.

        :return: None.
        :rtype: None
        """

        self._save()
        for index, data in enumerate(
            (b"not a plist", b'<?xml version="1.0"?><plist><dict>')
        ):
            self.path.write_bytes(data)
            with self.assertRaises(ValueError):
                self.service.enabled()
            self.service.set_enabled(False)
            self.assertEqual(self.failed.at(index), ["unsafe"])
        self.path.unlink()
        self.path.mkdir()
        with self.assertRaises(ValueError):
            self.service.enabled()
        self.service.set_enabled(True)
        self.assertTrue(self.path.is_dir())
        self.assertEqual(self.process.commands, [])

    def test_private_permissions_and_owner_are_required(self) -> None:
        """
        Reject permissive or foreign-owned entries without changes.

        :return: None.
        :rtype: None
        """

        self._save()
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.service.enabled()
        self.service.set_enabled(False)
        self.assertTrue(self.path.exists())
        self.path.chmod(0o600)
        self.service._uid = self.uid + 1
        with self.assertRaises(ValueError):
            self.service.enabled()
        self.service.set_enabled(True)
        self.assertEqual(self.failed.at(1), ["unsafe"])
        self.assertEqual(self.process.commands, [])

    def test_symlink_file_and_parent_never_touch_target(self) -> None:
        """
        Refuse symlinks, dangling links and linked directories.

        :return: None.
        :rtype: None
        """

        target = self.root / "unrelated.plist"
        target.write_bytes(b"untouched")
        self.path.parent.mkdir(mode=0o700)
        self.path.symlink_to(target)
        with self.assertRaises(OSError):
            self.service.enabled()
        self.service.set_enabled(True)
        self.service.set_enabled(False)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_bytes(), b"untouched")
        target.unlink()
        with self.assertRaises(OSError):
            self.service.enabled()
        self.path.unlink()
        self.path.parent.rmdir()
        self.path.parent.symlink_to(self.root, target_is_directory=True)
        self.service.set_enabled(True)
        self.assertEqual(self.failed.at(2), ["unsafe"])
        self.assertEqual(self.process.commands, [])

    def test_atomic_write_failure_keeps_previous_bytes(self) -> None:
        """
        A failed replacement leaves no partial file or staging inode.

        :return: None.
        :rtype: None
        """

        with patch.object(autostart.sys, "argv", ["main.py"]):
            before = self._save()
            with (
                patch.object(autostart.sys, "argv", ["main.py", "--dev"]),
                patch.object(
                    autostart.os, "replace", side_effect=OSError("private")
                ),
            ):
                self.service.set_enabled(True)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertEqual(self.failed.at(0), ["io"])
        self.assertEqual(self.process.commands, [])

    def test_external_replacement_survives_cancelled_disable(
        self,
    ) -> None:
        """
        Cancellation must not change another writer's replacement.

        :return: None.
        :rtype: None
        """

        self._save()
        self.service.set_enabled(False)
        other = self.service._payload()
        other["Label"] = "another.owner"
        replacement = self._save(other)
        self.service.stop()
        self.process.complete()
        self.assertEqual(self.path.read_bytes(), replacement)
        self.assertEqual(self.failed.count(), 0)
        self.assertEqual(self.changed.count(), 0)

    def test_disable_revalidates_file_after_bootout(self) -> None:
        """
        Successful bootout is not permission to remove a changed file.

        :return: None.
        :rtype: None
        """

        self._save()
        self.service.set_enabled(False)
        other = self.service._payload()
        other["Label"] = "another.owner"
        replacement = self._save(other)
        self.process.complete()
        self.assertEqual(self.path.read_bytes(), replacement)
        self.assertEqual(self.failed.at(0), ["unsafe"])
        self.assertEqual(self.changed.count(), 0)


if __name__ == "__main__":
    unittest.main()
