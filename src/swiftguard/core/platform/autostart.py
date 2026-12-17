#!/usr/bin/env python3

"""
platform/autostart.py: Optional, private per-user macOS login
launch agent.

The owned plist is the source of truth. Never elevate privileges or copy
application settings, credentials or backend diagnostics into it.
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
import errno
import os
import plistlib
import stat
import sys
import uuid
from pathlib import Path
from xml.parsers.expat import ExpatError

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

LABEL = "dev.lennolium.swiftguard"
LEGACY_LABEL = LABEL + ".login"
SCHEMA_KEY = "SwiftGuardAutostartSchema"
TIMEOUT_MS = 5000
PROJECT = Path(__file__).resolve().parents[2]
_RETIRING: set[QProcess] = set()


def launch_command(
    executable: Path,
    arguments: list[str],
    project: Path,
) -> list[str]:
    """
    Derive a command without resolving virtualenv interpreter links.

    The development consent bundle contains Python, not an app launcher.
    Only a genuine production app can be restarted with Launch Services.

    :param executable: Current absolute interpreter or app executable.
    :type executable: pathlib.Path
    :param arguments: Current application arguments.
    :type arguments: list[str]
    :param project: Absolute source project directory.
    :type project: pathlib.Path
    :return: Safe argument vector, with no shell interpolation.
    :rtype: list[str]
    :raises ValueError: If either supplied path is relative.
    """

    if not executable.is_absolute() or not project.is_absolute():
        raise ValueError("Absolute launch paths required")
    suffix = ["--dev"] if "--dev" in arguments else []
    bundle = _production_bundle(executable)
    if bundle is not None:
        return ["/usr/bin/open", "-a", str(bundle), "--args", *suffix]
    return [str(executable), "-B", str(project / "main.py"), *suffix]


def _production_bundle(executable: Path) -> Path | None:
    """
    Find the genuine app bundle containing the running executable.

    :param executable: Current absolute interpreter or app executable.
    :type executable: pathlib.Path
    :return: Matching production bundle, if present.
    :rtype: pathlib.Path or None
    """

    for bundle in executable.parents:
        if bundle.suffix.lower() != ".app":
            continue
        info = _bundle_info(bundle)
        if _is_production_bundle(bundle, executable, info):
            return bundle
    return None


def _bundle_info(bundle: Path) -> object | None:
    """
    Read bundle metadata without trusting malformed candidates.

    :param bundle: Candidate application bundle.
    :type bundle: pathlib.Path
    :return: Decoded metadata, or None when unreadable.
    :rtype: object or None
    """

    try:
        path = bundle / "Contents" / "Info.plist"
        return plistlib.loads(path.read_bytes())
    except (OSError, ValueError, ExpatError):
        return None


def _is_production_bundle(
    bundle: Path,
    executable: Path,
    info: object | None,
) -> bool:
    """
    Match bundle metadata and executable location to the production app.

    :param bundle: Candidate application bundle.
    :type bundle: pathlib.Path
    :param executable: Current absolute app executable.
    :type executable: pathlib.Path
    :param info: Decoded candidate metadata.
    :type info: object or None
    :return: Whether this is the expected production app.
    :rtype: bool
    """

    binary = bundle / "Contents" / "MacOS" / "swiftGuard"
    return (
        isinstance(info, dict)
        and info.get("CFBundlePackageType") == "APPL"
        and info.get("CFBundleIdentifier") == "dev.lennolium.swiftguard"
        and info.get("CFBundleExecutable") == "swiftGuard"
        and executable.parent == bundle / "Contents" / "MacOS"
        and binary.is_file()
        and not binary.is_symlink()
    )


def _retire(process: QProcess) -> None:
    """
    Keep killed processes alive until exit, outside QObject destruction.

    :param process: Owned process whose parent is being destroyed.
    :type process: QProcess
    :return: None.
    :rtype: None
    """

    if process in _RETIRING:
        return
    if process.state() == QProcess.ProcessState.NotRunning:
        return
    process.setParent(None)
    _RETIRING.add(process)

    def release(*_: object) -> None:
        """
        Release only after termination has actually completed.

        :param _: Ignored completion arguments.
        :type _: object
        :return: None.
        :rtype: None
        """

        if process.state() == QProcess.ProcessState.NotRunning:
            _RETIRING.discard(process)
            process.deleteLater()

    process.finished.connect(release)
    process.errorOccurred.connect(release)
    process.kill()


class AutostartService(QObject):
    """
    Save future login startup; disable with bounded async launchctl.
    """

    changed = Signal(bool)
    failed = Signal(str)

    def __init__(
        self,
        path: Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        """
        Prepare an inert backend; construction never touches the plist.

        :param path: Optional isolated LaunchAgent path.
        :type path: pathlib.Path or None
        :param parent: Qt lifecycle owner, normally the main window.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.path = (
            Path(path).absolute()
            if path is not None
            else Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        )
        self._uid = os.getuid()
        self._pending: bool | None = None
        self._legacy = self.path.with_name(f"{LEGACY_LABEL}.plist")
        self._removals: list[tuple[str, bytes]] = []
        self._new_payload: bytes | None = None
        self._rollback_reason: str | None = None
        self._closed = False
        self.process = QProcess(self)
        self.process.setStandardOutputFile(QProcess.nullDevice())
        self.process.setStandardErrorFile(QProcess.nullDevice())
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(TIMEOUT_MS)
        self.timer.timeout.connect(self._timeout)
        process = self.process
        self.destroyed.connect(lambda: _retire(process))

    @property
    def available(self) -> bool:
        """
        Report native platform support without running launchctl.

        :return: Whether this is a macOS user session.
        :rtype: bool
        """

        return sys.platform == "darwin" and self._uid != 0

    def _payload(self) -> dict[str, object]:
        """
        Build the versioned owned schema without application secrets.

        :return: LaunchAgent dictionary.
        :rtype: dict[str, object]
        """

        command = launch_command(Path(sys.executable), sys.argv, PROJECT)
        payload: dict[str, object] = {
            "Label": LABEL,
            SCHEMA_KEY: 1,
            "ProgramArguments": command,
            "WorkingDirectory": str(PROJECT),
            "RunAtLoad": True,
            "KeepAlive": False,
            "ProcessType": "Interactive",
        }
        if command[0] == "/usr/bin/open":
            payload["AssociatedBundleIdentifiers"] = [LABEL]
        return payload

    def _directory(
        self,
        create: bool = False,
    ) -> int:
        """
        Open the parent by descriptors, rejecting symlink components.

        :param create: Whether missing directories may be created.
        :type create: bool
        :return: Caller-owned directory descriptor.
        :rtype: int
        :raises OSError: If a directory cannot safely be accessed.
        :raises ValueError: If ownership or permissions are unsafe.
        """

        descriptor = os.open(self.path.anchor, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for component in self.path.parent.parts[1:]:
                if create:
                    try:
                        os.mkdir(component, 0o700, dir_fd=descriptor)
                    except FileExistsError:
                        pass
                child = os.open(
                    component,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=descriptor,
                )
                os.close(descriptor)
                descriptor = child
            metadata = os.fstat(descriptor)
            if metadata.st_uid != self._uid or metadata.st_mode & 0o022:
                raise ValueError("Unsafe LaunchAgents directory")
            return descriptor
        except BaseException:
            os.close(descriptor)
            raise

    def _read(
        self,
        directory: int,
        *,
        legacy: bool = False,
    ) -> bytes | None:
        """
        Read only a private, regular, owned and recognized plist.

        :param directory: Safely opened parent descriptor.
        :type directory: int
        :param legacy: Read the previous owned login-agent schema.
        :type legacy: bool
        :return: Original plist bytes, or None when absent.
        :rtype: bytes or None
        :raises OSError: If access fails or a symlink is encountered.
        :raises ValueError: If metadata, contents or command are unsafe.
        """

        try:
            descriptor = os.open(
                self._legacy.name if legacy else self.path.name,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=directory,
            )
        except FileNotFoundError:
            return None
        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid != self._uid
                or metadata.st_mode & 0o077
                or metadata.st_nlink != 1
                or metadata.st_size > 65536
            ):
                raise ValueError("Unsafe LaunchAgent file")
        except BaseException:
            os.close(descriptor)
            raise
        with os.fdopen(descriptor, "rb") as stream:
            data = stream.read(65537)
        self._validate_plist(data, legacy=legacy)
        return data

    def _validate_plist(
        self,
        data: bytes,
        *,
        legacy: bool,
    ) -> None:
        """
        Validate the owned schema and its supported launch commands.

        :param data: Bounded plist bytes read from the owned file.
        :type data: bytes
        :param legacy: Whether to accept the previous owned schema.
        :type legacy: bool
        :return: None.
        :rtype: None
        :raises ValueError: If contents or command are unrecognized.
        """

        try:
            payload = plistlib.loads(data)
        except (ValueError, TypeError, OverflowError, ExpatError) as error:
            raise ValueError("Invalid LaunchAgent plist") from error
        expected = self._expected_plist(legacy=legacy)
        if not isinstance(payload, dict) or set(payload) != set(expected):
            raise ValueError("Unrecognized LaunchAgent schema")
        self._validate_plist_command(payload, expected, legacy=legacy)
        self._validate_plist_values(payload, expected)

    def _expected_plist(
        self,
        *,
        legacy: bool,
    ) -> dict[str, object]:
        """
        Build the exact current or migration schema for comparison.

        :param legacy: Whether the previous owned schema is expected.
        :type legacy: bool
        :return: Expected LaunchAgent mapping.
        :rtype: dict[str, object]
        """

        expected = self._payload()
        if legacy:
            expected.pop("AssociatedBundleIdentifiers", None)
            expected["Label"] = LEGACY_LABEL
        return expected

    def _validate_plist_command(
        self,
        payload: dict[str, object],
        expected: dict[str, object],
        *,
        legacy: bool,
    ) -> None:
        """
        Accept only owned source or production launch argument vectors.

        :param payload: Decoded LaunchAgent mapping.
        :type payload: dict[str, object]
        :param expected: Current expected schema mapping.
        :type expected: dict[str, object]
        :param legacy: Whether the previous source command is supported.
        :type legacy: bool
        :return: None.
        :rtype: None
        :raises ValueError: If the command vector is not recognized.
        """

        command = payload.get("ProgramArguments")
        expected_command = expected["ProgramArguments"]
        if not isinstance(expected_command, list):
            raise TypeError("Invalid expected LaunchAgent command")
        base = [item for item in expected_command if item != "--dev"]
        commands = [base, [*base, "--dev"]]
        if legacy:
            source = [
                str(Path(sys.executable)),
                "-B",
                str(PROJECT / "main.py"),
            ]
            commands.extend([source, [*source, "--dev"]])
        if command not in commands:
            raise ValueError("Unexpected LaunchAgent command")

    @staticmethod
    def _validate_plist_values(
        payload: dict[str, object],
        expected: dict[str, object],
    ) -> None:
        """
        Require exact primitive types and values for every owned key.

        :param payload: Decoded LaunchAgent mapping.
        :type payload: dict[str, object]
        :param expected: Current expected schema mapping.
        :type expected: dict[str, object]
        :return: None.
        :rtype: None
        :raises ValueError: If any field differs from the owned schema.
        """

        command = payload["ProgramArguments"]
        expected["ProgramArguments"] = command
        if any(
            type(payload[key]) is not type(value) or payload[key] != value
            for key, value in expected.items()
        ):
            raise ValueError("Unrecognized LaunchAgent schema")

    def enabled(self) -> bool:
        """
        Read saved desired state, surfacing unsafe or malformed entries.

        :return: Whether a valid owned plist exists.
        :rtype: bool
        :raises OSError: If an existing path cannot safely be read.
        :raises ValueError: If an existing plist is not owned and valid.
        """

        try:
            directory = self._directory()
        except FileNotFoundError:
            return False
        try:
            current = self._read(directory)
            previous = self._read(directory, legacy=True)
            return current is not None or previous is not None
        finally:
            os.close(directory)

    def needs_migration(self) -> bool:
        """
        Identify a validated previous login-agent opt-in.

        :return: Whether the old owned plist exists.
        :rtype: bool
        """

        try:
            directory = self._directory()
        except FileNotFoundError:
            return False
        try:
            return self._read(directory, legacy=True) is not None
        finally:
            os.close(directory)

    def _write(
        self,
        directory: int,
        data: bytes,
        *,
        legacy: bool = False,
    ) -> None:
        """
        Atomically replace the file with a fresh private inode.

        :param directory: Validated parent directory descriptor.
        :type directory: int
        :param data: Serialized owned plist bytes.
        :type data: bytes
        :param legacy: Restore the previous filename during rollback.
        :type legacy: bool
        :return: None.
        :rtype: None
        :raises OSError: If persistence fails.
        """

        name = f".{LABEL}.{uuid.uuid4().hex}"
        descriptor = os.open(
            name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=directory,
        )
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(
                name,
                self._legacy.name if legacy else self.path.name,
                src_dir_fd=directory,
                dst_dir_fd=directory,
            )
        finally:
            try:
                os.unlink(name, dir_fd=directory)
            except FileNotFoundError:
                pass

    def set_enabled(
        self,
        enabled: bool,
    ) -> None:
        """
        Save for the next login, or boot out before deleting on disable.

        Reject concurrent requests without cancelling active work.
        New opt-ins only save a plist. Legacy migration disables the old
        job without terminating an app it may have launched directly.

        :param enabled: Explicit desired user choice.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        if not self.available:
            self.failed.emit("unsupported")
            return
        if self._closed:
            return
        if (
            type(enabled) is not bool
            or self._pending is not None
            or self.process.state() != QProcess.ProcessState.NotRunning
        ):
            self.failed.emit("launchctl")
            return
        try:
            try:
                directory = self._directory(create=enabled)
            except FileNotFoundError:
                self.changed.emit(False)
                return
            try:
                before = self._read(directory)
                previous = self._read(directory, legacy=True)
                if not enabled and before is None and previous is None:
                    self.changed.emit(False)
                    return
                written = plistlib.dumps(self._payload()) if enabled else None
                if enabled and before == written and previous is None:
                    self.changed.emit(True)
                    return
                if written is not None and previous is None:
                    self._write(directory, written)
                else:
                    self._removals = (
                        [(LABEL, before)] if before is not None else []
                    ) + (
                        [(LEGACY_LABEL, previous)]
                        if previous is not None
                        else []
                    )
                    self._new_payload = written
            finally:
                os.close(directory)
        except (OSError, ValueError) as error:
            self.failed.emit(self._category(error))
            return
        if enabled and previous is None:
            self.changed.emit(True)
            return
        self._pending = enabled
        self.timer.start()
        self.process.start(
            "/bin/launchctl",
            [
                "disable"
                if self._removals[0][0] == LEGACY_LABEL
                else "bootout",
                f"gui/{self._uid}/{self._removals[0][0]}",
            ],
        )

    @staticmethod
    def _category(error: OSError | ValueError) -> str:
        """
        Map filesystem failures to stable, non-sensitive UI categories.

        :param error: Local filesystem or validation failure.
        :type error: OSError or ValueError
        :return: Sanitized category.
        :rtype: str
        """

        return (
            "unsafe"
            if isinstance(error, ValueError)
            or error.errno in (errno.ELOOP, errno.ENOTDIR)
            else "io"
        )

    def _fail(
        self,
        category: str,
    ) -> None:
        """
        Preserve the opt-in and publish only a sanitized failure.

        :param category: Trusted failure identifier.
        :type category: str
        :return: None.
        :rtype: None
        """

        self.timer.stop()
        self._pending = None
        self._removals = []
        self._new_payload = None
        self._rollback_reason = None
        self.failed.emit(category)

    def _finished(
        self,
        code: int,
        status: QProcess.ExitStatus,
    ) -> None:
        """
        Commit successful exits, allowing bootout's absent-job code.

        :param code: launchctl exit code; 3 means no such process.
        :type code: int
        :param status: Normal or crashed exit classification.
        :type status: QProcess.ExitStatus
        :return: None.
        :rtype: None
        """

        if self._pending is None:
            return
        if self._rollback_reason is not None:
            reason = self._rollback_reason
            if status != QProcess.ExitStatus.NormalExit or code != 0:
                reason = "launchctl"
            self._fail(reason)
            return
        accepted = (0,) if self._removals[0][0] == LEGACY_LABEL else (0, 3)
        if status != QProcess.ExitStatus.NormalExit or code not in accepted:
            self._fail("launchctl")
            return
        completed_label = self._removals[0][0]
        # Validate every captured file before committing any migration.
        try:
            directory = self._directory()
            try:
                for label, before in self._removals:
                    if (
                        self._read(directory, legacy=label == LEGACY_LABEL)
                        != before
                    ):
                        raise ValueError(
                            "LaunchAgent changed during operation"
                        )
                if len(self._removals) > 1 and completed_label == LABEL:
                    self._removals.reverse()
                    self.process.start(
                        "/bin/launchctl",
                        ["disable", f"gui/{self._uid}/{LEGACY_LABEL}"],
                    )
                    return
                if self._new_payload is not None:
                    self._write(directory, self._new_payload)
                removed: list[tuple[str, bytes]] = []
                try:
                    for label, original in self._removals:
                        if label == LABEL and self._new_payload is not None:
                            continue
                        os.unlink(f"{label}.plist", dir_fd=directory)
                        removed.append((label, original))
                except OSError:
                    for label, original in removed:
                        self._write(
                            directory, original, legacy=label == LEGACY_LABEL
                        )
                    if self._new_payload is not None:
                        previous_current = next(
                            (
                                data
                                for label, data in self._removals
                                if label == LABEL
                            ),
                            None,
                        )
                        if previous_current is None:
                            os.unlink(self.path.name, dir_fd=directory)
                        else:
                            self._write(directory, previous_current)
                    raise
            finally:
                os.close(directory)
        except (OSError, ValueError) as error:
            if isinstance(error, OSError) and completed_label == LEGACY_LABEL:
                try:
                    directory = self._directory()
                    try:
                        if (
                            self._read(directory, legacy=True)
                            != self._removals[0][1]
                        ):
                            raise ValueError("Legacy LaunchAgent changed")
                    finally:
                        os.close(directory)
                except (OSError, ValueError) as rollback_error:
                    self._fail(self._category(rollback_error))
                    return
                self._rollback_reason = self._category(error)
                self.timer.start()
                self.process.start(
                    "/bin/launchctl",
                    ["enable", f"gui/{self._uid}/{LEGACY_LABEL}"],
                )
                return
            self._fail(self._category(error))
            return
        self._pending = None
        self.timer.stop()
        enabled = self._new_payload is not None
        self._removals = []
        self._new_payload = None
        self._rollback_reason = None
        self.changed.emit(enabled)

    def _error(
        self,
        _error: QProcess.ProcessError,
    ) -> None:
        """
        Discard process diagnostics and contain asynchronous failures.

        :param _error: Untrusted process failure category.
        :type _error: QProcess.ProcessError
        :return: None.
        :rtype: None
        """

        if self._pending is not None:
            self._fail("launchctl")
            self.process.kill()

    def _timeout(self) -> None:
        """
        Bound bootout without waiting for the child or removing opt-in.

        :return: None.
        :rtype: None
        """

        if self._pending is not None:
            self._fail("timeout")
            self.process.kill()

    def stop(self) -> None:
        """
        Cancel and kill without waiting or removing existing opt-ins.

        :return: None.
        :rtype: None
        """

        self._closed = True
        self.timer.stop()
        self._pending = None
        self._removals = []
        self._new_payload = None
        self._rollback_reason = None
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
