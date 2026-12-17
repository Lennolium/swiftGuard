#!/usr/bin/env python3

"""
tests/production_install_test.py: Test isolated deployment fixtures.
"""

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

# Imports.
import ctypes
import hashlib
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from itertools import product
from pathlib import Path
from types import SimpleNamespace
from typing import NoReturn, Protocol, TypeVar
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "production_installer", ROOT / "scripts/install_production.py"
)
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)

Scalar_co = TypeVar("Scalar_co", covariant=True)


class OutputReference(Protocol[Scalar_co]):
    """
    Describe the writable scalar retained by ctypes.byref.
    """

    @property
    def _obj(self) -> Scalar_co:
        """
        Return the scalar receiving the native output.

        :return: Referenced ctypes scalar.
        :rtype: Scalar_co
        """

        ...


class InstallerEntrypointTests(unittest.TestCase):
    """
    Keep privileged execution independent of writable script paths.
    """

    def test_direct_python_entrypoint_refuses_path_loaded_execution(
        self,
    ) -> None:
        """
        Refuse direct execution of the checkout file.

        :return: None.
        :rtype: None
        """
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(ROOT / "scripts/install_production.py"),
                "/release",
                "a" * 64,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not this file directly", result.stderr)

    def test_shell_wrappers_capture_before_elevation_and_do_not_load_template(
        self,
    ) -> None:
        """
        Capture code before approval and ignore the template.

        :return: None.
        :rtype: None
        """
        for name in ("install_development.sh", "install_production.sh"):
            source = (ROOT / "scripts" / name).read_text(encoding="utf-8")
            with self.subTest(name=name):
                capture = source.index("PAYLOAD=$(/bin/cat ")
                elevation = source.index("/usr/bin/sudo ")
                self.assertLess(capture, elevation)
                self.assertIn(' -I -S -c "$PAYLOAD"', source)
                self.assertIn("/usr/bin/env -i ", source)
                self.assertLess(
                    source.index("/usr/bin/perl "),
                    source.index("/usr/bin/sudo "),
                )
                self.assertIn("validate_python.pl", source)
                self.assertIn(
                    "DEVELOPER_TOOLS=/Library/Developer/CommandLineTools",
                    source,
                )
                self.assertIn(
                    "DEVELOPER_TOOLS=$(/usr/bin/xcode-select -p)", source
                )
                self.assertNotIn("deployment/", source)
                self.assertNotIn("--install-built", source)
        development = (ROOT / "scripts/install_development.sh").read_text()
        self.assertLess(
            development.index("PAYLOAD=$(/bin/cat "),
            development.index("/usr/bin/osascript "),
        )
        self.assertIn("quoted form of item 1 of argv", development)

    def test_captured_code_survives_source_replacement(self) -> None:
        """
        Execute captured code instead of a replaced source.

        :return: None.
        :rtype: None
        """
        with tempfile.TemporaryDirectory(dir=ROOT / "target") as directory:
            path = Path(directory) / "installer.py"
            path.write_bytes(
                (ROOT / "scripts/install_production.py").read_bytes()
            )
            captured = path.read_text()
            path.write_text("raise RuntimeError('replacement executed')\n")
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-S",
                    "-c",
                    captured,
                    "--development",
                    "/x",
                    "a" * 64,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("replacement executed", result.stderr)
            self.assertIn("explicit administrator approval", result.stderr)

    def test_development_plist_is_complete_and_fixed(self) -> None:
        """
        Compare every generated development launchd key and value.

        :return: None.
        :rtype: None
        """
        self.assertEqual(
            installer.plistlib.loads(installer.development_plist()),
            {
                "Label": installer.LABEL,
                "ProgramArguments": [
                    str(installer.HELPER),
                    "--serve-development",
                ],
                "RunAtLoad": True,
                "KeepAlive": {"SuccessfulExit": False},
                "ThrottleInterval": 10,
                "ExitTimeOut": 40,
                "Umask": 63,
                "ProcessType": "Standard",
            },
        )
        self.assertEqual(
            installer.plistlib.loads(installer.development_plist()),
            installer.plistlib.loads(
                (
                    ROOT / "deployment/"
                    "dev.lennolium.swiftguardhelper.development.plist"
                ).read_bytes()
            ),
        )

    def test_interpreter_validator_rejects_unsafe_mock_toolchains(
        self,
    ) -> None:
        """
        Reject unsafe ownership, permissions, ACLs and redirected links.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory(dir=ROOT / "target") as directory:
            root = Path(directory)
            developer = root / "developer"
            framework = developer / "Library/Frameworks/Python3.framework"
            executable = framework / "Versions/3.9/bin/python3.9"
            executable.parent.mkdir(parents=True)
            executable.write_bytes(b"inert")
            executable.chmod(0o755)
            binary_dir = developer / "usr/bin"
            binary_dir.mkdir(parents=True)
            (binary_dir / "python3").symlink_to(
                "../../Library/Frameworks/Python3.framework/"
                "Versions/3.9/bin/python3.9"
            )
            acl_mock = root / "mock-ls"
            acl_mock.write_text(
                "#!/bin/sh\n"
                'case "$2" in *badacl*) '
                "printf '%s\\n' '-rwxr-xr-x+ file' ' 0: allow write';; "
                "*) printf '%s\\n' '-rwxr-xr-x file';; esac\n"
            )
            acl_mock.chmod(0o755)
            code = (ROOT / "scripts/validate_python.pl").read_text()
            code = code.replace(
                "$s[4] == 0",
                "($s[4] == 0 || $s[4] == $<) && $path !~ /badowner/",
            ).replace("'/bin/ls'", repr(str(acl_mock)))
            validator = root / "validator.pl"
            validator.write_text(code)

            def validate() -> subprocess.CompletedProcess[str]:
                """
                Run the mocked validator without elevation.

                :return: Process result.
                :rtype: subprocess.CompletedProcess[str]
                """

                return subprocess.run(
                    ["/usr/bin/perl", str(validator), str(developer)],
                    capture_output=True,
                    text=True,
                    check=False,
                )

            self.assertEqual(validate().returncode, 0)
            for name in ("badowner", "badacl"):
                item = framework / name
                item.write_text("fixture")
                self.assertNotEqual(validate().returncode, 0, name)
                item.unlink()
            executable.chmod(0o775)
            self.assertNotEqual(validate().returncode, 0)
            executable.chmod(0o755)
            developer.chmod(0o775)
            self.assertNotEqual(validate().returncode, 0)
            developer.chmod(0o755)
            hardlink = framework / "hardlink"
            os.link(executable, hardlink)
            self.assertNotEqual(validate().returncode, 0)
            hardlink.unlink()
            link = framework / "escape"
            link.symlink_to("/usr/bin/true")
            self.assertNotEqual(validate().returncode, 0)
            link.unlink()
            link.symlink_to("../../../../../../usr/bin/true")
            self.assertNotEqual(validate().returncode, 0)


class ProductionInstallerTests(unittest.TestCase):
    """
    Verify deployment boundaries using inert files and mocked services.
    """

    def manifest(self) -> dict[str, str | int]:
        """
        Return a structurally valid synthetic artifact manifest.

        :return: Test-only manifest fields.
        :rtype: dict[str, str or int]
        """

        return {
            "version": 1,
            "app_profile": "certificate_pinned_v1",
            "app_bundle": "swiftGuard.app",
            "app_cdhash": "a" * 40,
            "helper_binary": "swiftguardhelper",
            "helper_cdhash": "b" * 40,
            "helper_sha256": "c" * 64,
        }

    def test_development_deployment_pins_helper_and_preserves_journal(
        self,
    ) -> None:
        """
        Reject changed bytes before stopping and preserve the journal.

        :return: None.
        :rtype: None
        """

        for changed in (False, "bytes", "symlink", "hardlink", "timeout"):
            with (
                self.subTest(changed=changed),
                tempfile.TemporaryDirectory(dir=ROOT / "target") as directory,
            ):
                root = Path(directory)
                source = root / "input" / "helper"
                source.parent.mkdir()
                source.write_bytes(b"approved inert helper")
                source.chmod(0o755)
                digest = hashlib.sha256(source.read_bytes()).hexdigest()
                if changed == "bytes":
                    source.write_bytes(b"replaced while approval pending")
                elif changed == "symlink":
                    source.unlink()
                    source.symlink_to(root / "other")
                elif changed == "hardlink":
                    os.link(source, root / "other")
                base = root / "base"
                base.mkdir()
                state = base / "helper-state"
                state.mkdir(mode=0o700)
                journal = state / "requests.journal"
                journal.write_bytes(b"preserved journal")
                journal.chmod(0o600)
                before = (journal.stat().st_ino, journal.read_bytes())
                helper_dir = root / "helpers"
                helper_dir.mkdir()
                daemon_dir = root / "daemons"
                daemon_dir.mkdir()
                old = helper_dir / installer.LABEL
                old.write_bytes(b"old helper")
                calls = []
                with ExitStack() as stack:
                    for name, value in {
                        "BASE": base,
                        "HELPER": helper_dir / "swiftGuardhelper",
                        "LEGACY_HELPER": old,
                        "PLIST": daemon_dir / "daemon.plist",
                        "STATE": state,
                        "RUNTIME": base / "helper-run",
                    }.items():
                        stack.enter_context(
                            patch.object(installer, name, value)
                        )
                    stack.enter_context(
                        patch.object(installer.os, "geteuid", return_value=0)
                    )
                    stack.enter_context(
                        patch.object(
                            installer, "trusted_fd", side_effect=os.fstat
                        )
                    )
                    command = stack.enter_context(
                        patch.object(installer.subprocess, "run")
                    )
                    command.return_value.returncode = 0
                    if changed == "timeout":
                        command.side_effect = subprocess.TimeoutExpired(
                            "/bin/launchctl", 10
                        )
                    stack.enter_context(
                        patch.object(
                            installer,
                            "run",
                            side_effect=(
                                lambda *a, calls=calls: calls.append(a)
                            ),
                        )
                    )
                    if changed:
                        with self.assertRaises(
                            (ValueError, OSError, subprocess.TimeoutExpired)
                        ):
                            installer.install_development(str(source), digest)
                        if changed == "timeout":
                            self.assertEqual(command.call_count, 1)
                            self.assertEqual(
                                command.call_args.kwargs["timeout"], 10
                            )
                        else:
                            command.assert_not_called()
                        self.assertEqual(calls, [])
                        self.assertTrue(old.exists())
                    else:
                        installer.install_development(str(source), digest)
                        self.assertEqual(
                            installer.HELPER.read_bytes(),
                            b"approved inert helper",
                        )
                        self.assertEqual(
                            installer.HELPER.stat().st_mode & 0o777, 0o755
                        )
                        self.assertEqual(
                            installer.plistlib.loads(
                                installer.PLIST.read_bytes()
                            ),
                            installer.plistlib.loads(
                                installer.development_plist()
                            ),
                        )
                        self.assertFalse(old.exists())
                        self.assertTrue(
                            any("bootout" in call for call in calls)
                        )
                        self.assertTrue(
                            any("bootstrap" in call for call in calls)
                        )
                self.assertEqual(
                    (journal.stat().st_ino, journal.read_bytes()), before
                )

    def test_strict_manifest_authorizes_only_fixed_artifact_names(
        self,
    ) -> None:
        """
        Reject unexpected names, fields, versions and identity digests.

        :return: None.
        :rtype: None
        """

        valid = self.manifest()
        self.assertEqual(
            installer.decode_manifest(json.dumps(valid).encode()), valid
        )
        for field, value in (
            ("version", True),
            ("version", 2),
            ("app_profile", "helper"),
            ("app_profile", False),
            ("app_bundle", "../other.app"),
            ("helper_binary", "/usr/bin/true"),
            ("app_cdhash", "A" * 40),
            ("helper_cdhash", "g" * 40),
            ("helper_sha256", "a" * 63),
            ("allow_exit", True),
            ("app_install_path", "/Applications/swiftGuard.app"),
        ):
            with self.subTest(field=field, value=value):
                invalid = dict(valid, **{field: value})
                with self.assertRaises(ValueError):
                    installer.decode_manifest(json.dumps(invalid).encode())
        for data in (
            b"{}",
            b"null",
            b"[]",
            b'{"version":1,"version":1}',
            b" " * 4097,
        ):
            with self.assertRaises(ValueError):
                installer.decode_manifest(data)

    def test_protected_metadata_rejects_nonroot_writable_and_hardlinked_entries(  # noqa: E501
        self,
    ) -> None:
        """
        Reject unsafe ownership, permissions, links and file types.

        :return: None.
        :rtype: None
        """

        for owner, mode, links in (
            (501, stat.S_IFREG | 0o444, 1),
            (0, stat.S_IFREG | 0o664, 1),
            (0, stat.S_IFREG | 0o644, 2),
            (0, stat.S_IFIFO | 0o600, 1),
        ):
            metadata = type(
                "Metadata",
                (),
                {
                    "st_uid": owner,
                    "st_mode": mode,
                    "st_nlink": links,
                },
            )()
            with (
                patch.object(installer.os, "fstat", return_value=metadata),
                self.assertRaises(ValueError),
            ):
                installer.trusted_fd(123)

    def test_native_acl_validation_matches_helper_policy(self) -> None:
        """
        Reject writable ACLs while accepting read-only ACLs.

        :return: None.
        :rtype: None
        """

        installer.check_path(Path("/usr/bin/true"))
        with tempfile.TemporaryDirectory(dir=ROOT / "target") as directory:
            path = Path(directory) / "inert-acl-fixture"
            path.write_bytes(b"synthetic ACL fixture")
            fd = os.open(path, os.O_RDONLY)
            try:
                installer.no_write_acl(fd)
                subprocess.run(
                    ["/bin/chmod", "+a", "everyone allow read", str(path)],
                    check=True,
                )
                installer.no_write_acl(fd)
                subprocess.run(
                    ["/bin/chmod", "+a", "everyone allow write", str(path)],
                    check=True,
                )
                with self.assertRaises(ValueError):
                    installer.no_write_acl(fd)
            finally:
                os.close(fd)

    def test_acl_entry_rejects_permission_errors_and_write_bits(self) -> None:
        """
        Fail closed on ACL read errors and unverifiable permissions.

        :return: None.
        :rtype: None
        """

        lib = Mock()
        lib.acl_get_tag_type.return_value = -1
        with self.assertRaisesRegex(ValueError, "Cannot read ACL permissions"):
            installer.check_acl_entry(lib, None)
        lib.acl_get_permset.assert_not_called()

        def allow_entry(
            _entry: object,
            tag: OutputReference[ctypes.c_int],
        ) -> int:
            """
            Mark a synthetic ACL entry as an allow entry.

            :param _entry: Ignored synthetic ACL entry.
            :type _entry: object
            :param tag: ctypes reference to the output tag.
            :type tag: OutputReference[ctypes.c_int]
            :return: Successful ACL lookup status.
            :rtype: int
            """

            tag._obj.value = 1
            return 0

        lib.acl_get_tag_type.side_effect = allow_entry
        lib.acl_get_permset.return_value = -1
        with self.assertRaisesRegex(ValueError, "Cannot read ACL permissions"):
            installer.check_acl_entry(lib, None)
        lib.acl_get_permset.return_value = 0
        lib.acl_get_perm_np.return_value = -1
        with self.assertRaisesRegex(ValueError, "unverifiable ACL"):
            installer.check_acl_entry(lib, None)

    def test_regular_copy_rejects_changed_size(self) -> None:
        """
        Reject source growth and truncation against captured metadata.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory(dir=ROOT / "target") as directory:
            root = Path(directory)
            source = root / "source"
            source.write_bytes(b"fixture")
            for size, message in (
                (6, "Artifact grew during copy"),
                (8, "Artifact changed during copy"),
            ):
                with self.subTest(size=size):
                    fd = os.open(source, os.O_RDONLY)
                    try:
                        metadata = SimpleNamespace(st_size=size, st_mode=0o644)
                        with self.assertRaisesRegex(ValueError, message):
                            installer.copy_regular_file(
                                fd, metadata, root / str(size), [10, 100]
                            )
                    finally:
                        os.close(fd)

    def test_service_status_timeout_prevents_stop_and_lock_access(
        self,
    ) -> None:
        """
        Abort a stalled status probe without assuming inactivity.

        :return: None.
        :rtype: None
        """

        service_lock = [None]
        with (
            patch.object(
                installer.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired("/bin/launchctl", 10),
            ) as launchctl,
            patch.object(installer, "run") as stop,
            patch.object(installer.os.path, "lexists") as exists,
            self.assertRaises(subprocess.TimeoutExpired),
        ):
            installer.stop_production_service(service_lock)
        launchctl.assert_called_once_with(
            ["/bin/launchctl", "print", "system/" + installer.LABEL],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=installer.ENV,
            check=False,
            timeout=10,
        )
        stop.assert_not_called()
        exists.assert_not_called()
        self.assertEqual(service_lock, [None])

    def test_service_lock_is_retained_on_timeout(self) -> None:
        """
        Retain the opened service descriptor for outer failure cleanup.

        :return: None.
        :rtype: None
        """

        service_lock = [None]
        with (
            patch.object(installer.subprocess, "run") as launchctl,
            patch.object(installer.os.path, "lexists", return_value=True),
            patch.object(installer, "check_path"),
            patch.object(installer, "open_path", return_value=42),
            patch.object(
                installer.fcntl, "flock", side_effect=BlockingIOError
            ) as flock,
            patch.object(installer.time, "monotonic", side_effect=[0, 45]),
            patch.object(installer.time, "sleep") as sleep,
        ):
            launchctl.return_value.returncode = 1
            with self.assertRaisesRegex(ValueError, "Service has not stopped"):
                installer.stop_production_service(service_lock)
        self.assertEqual(service_lock, [42])
        flock.assert_called_once_with(
            42, installer.fcntl.LOCK_EX | installer.fcntl.LOCK_NB
        )
        sleep.assert_not_called()

    def test_install_failure_closes_descriptors_and_stages_in_order(
        self,
    ) -> None:
        """
        Preserve failure cleanup ordering with an acquired service lock.

        :return: None.
        :rtype: None
        """

        events = []
        stages = [Path("first"), Path("second")]

        def stage(
            _source: int,
            _manifest: dict[str, object],
            owned_stages: list[Path],
        ) -> tuple[Path, Path]:
            """
            Record synthetic staging directories for cleanup.

            :param _source: Ignored source descriptor.
            :type _source: int
            :param _manifest: Ignored manifest.
            :type _manifest: dict[str, object]
            :param owned_stages: Installer cleanup list.
            :type owned_stages: list[pathlib.Path]
            :return: Synthetic staged paths.
            :rtype: tuple[pathlib.Path, pathlib.Path]
            """

            owned_stages.extend(stages)
            return Path("app"), Path("helper")

        def stop(service_lock: list[int | None]) -> NoReturn:
            """
            Simulate failure after opening a service lock.

            :param service_lock: Installer service descriptor slot.
            :type service_lock: list[int or None]
            :return: Never; always raises ValueError.
            :rtype: NoReturn
            :raises ValueError: For the synthetic service failure.
            """

            service_lock[0] = 33
            raise ValueError("synthetic stop failure")

        with (
            patch.object(installer.sys, "platform", "darwin"),
            patch.object(installer.os, "geteuid", return_value=0),
            patch.object(installer.os, "umask"),
            patch.object(installer, "open_path", return_value=11),
            patch.object(installer, "read_approved_manifest", return_value={}),
            patch.object(installer, "check_path"),
            patch.object(installer.os.path, "lexists", return_value=True),
            patch.object(installer.os, "open", return_value=22),
            patch.object(installer, "trusted_fd"),
            patch.object(installer.fcntl, "flock"),
            patch.object(installer, "check_install_targets"),
            patch.object(installer, "journal_snapshot"),
            patch.object(installer, "console_uid", return_value=501),
            patch.object(installer, "all_enrollment_snapshot"),
            patch.object(
                installer, "stage_production_artifacts", side_effect=stage
            ),
            patch.object(installer, "validate_staged_production"),
            patch.object(
                installer, "stop_production_service", side_effect=stop
            ),
            patch.object(installer.os, "close", side_effect=events.append),
            patch.object(
                installer.shutil, "rmtree", side_effect=events.append
            ),
            self.assertRaisesRegex(ValueError, "synthetic stop failure"),
        ):
            installer.install("/inert", "a" * 64)
        self.assertEqual(events, [11, 33, stages[1], stages[0], 22])

    def test_publication_failure_does_not_roll_back_prior_renames(
        self,
    ) -> None:
        """
        Leave already published paths unchanged after a later failure.

        :return: None.
        :rtype: None
        """

        stages = [Path("app-stage"), Path("helper-stage"), Path("plist-stage")]
        with (
            patch.object(installer, "journal_snapshot"),
            patch.object(installer, "all_enrollment_snapshot"),
            patch.object(installer.os.path, "lexists", return_value=True),
            patch.object(installer.os, "rename") as rename,
            patch.object(
                installer.os, "replace", side_effect=OSError("synthetic")
            ) as replace,
            patch.object(installer, "authorize_enrollment") as authorize,
            self.assertRaisesRegex(OSError, "synthetic"),
        ):
            installer.publish_production(stages, 501, [None])
        self.assertEqual(
            rename.call_args_list,
            [
                call(installer.APP, stages[0] / "previous.app"),
                call(stages[0] / "swiftGuard.app", installer.APP),
            ],
        )
        replace.assert_called_once_with(
            stages[1] / "swiftguardhelper", installer.HELPER
        )
        authorize.assert_not_called()

    def test_no_follow_copy_preserves_bytes_and_rejects_links_and_special_files(  # noqa: E501
        self,
    ) -> None:
        """
        Copy only bounded regular artifacts without following links.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory(dir=ROOT / "target") as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            (source / "binary").write_bytes(b"synthetic inert artifact")
            (source / "alias").symlink_to("binary")
            os.link(source / "binary", source / "hardlink")
            os.mkfifo(source / "fifo")
            fd = os.open(source, os.O_RDONLY | os.O_DIRECTORY)
            try:
                # Root and ACL checks are tested separately.
                with (
                    patch.object(installer, "trusted_fd"),
                    patch.object(installer, "check_path"),
                ):
                    for name in ("alias", "hardlink", "fifo"):
                        with (
                            self.subTest(name=name),
                            self.assertRaises((ValueError, OSError)),
                        ):
                            installer.copy_entry(
                                fd, name, root / ("out-" + name), [10, 1024]
                            )
                    (source / "hardlink").unlink()
                    installer.copy_entry(
                        fd, "binary", root / "copied", [10, 1024]
                    )
                    self.assertEqual(
                        (root / "copied").read_bytes(),
                        b"synthetic inert artifact",
                    )
                    self.assertEqual(
                        (root / "copied").stat().st_mode & 0o222, 0
                    )
                    with self.assertRaises(ValueError):
                        installer.copy_entry(
                            fd, "binary", root / "too-big", [10, 1]
                        )
                    with self.assertRaises(ValueError):
                        installer.copy_entry(
                            fd, "binary", root / "too-many", [0, 1024]
                        )
                with self.assertRaises(OSError):
                    installer.open_path(source / "alias")
            finally:
                os.close(fd)

    def test_nonroot_cannot_begin_installation_or_launch_service(self) -> None:
        """
        Reject non-root installation before launching commands.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(installer.os, "geteuid", return_value=501),
            patch.object(installer.subprocess, "run") as command,
        ):
            with self.assertRaises(ValueError):
                installer.install("/not/a/release", "a" * 64)
            command.assert_not_called()

    def test_changed_manifest_is_rejected_before_root_destinations_or_service(
        self,
    ) -> None:
        """
        Reject an unapproved manifest before touching service state.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory(dir=ROOT / "target") as directory:
            release = Path(directory)
            (release / "production-manifest.json").write_text(
                json.dumps(self.manifest())
            )
            with (
                patch.object(installer.os, "geteuid", return_value=0),
                patch.object(installer.subprocess, "run") as command,
            ):
                with self.assertRaisesRegex(ValueError, "Manifest changed"):
                    installer.install(str(release), "0" * 64)
                command.assert_not_called()

    def test_staged_deployment_preserves_journal_and_never_stops_before_validation(  # noqa: E501
        self,
    ) -> None:
        """
        Preserve replay state and validate artifacts before stopping.

        :return: None.
        :rtype: None
        """

        for fail_verification, legacy in product(
            (False, True), (False, True, "symlink")
        ):
            with (
                self.subTest(
                    fail_verification=fail_verification, legacy=legacy
                ),
                tempfile.TemporaryDirectory(dir=ROOT / "target") as directory,
            ):
                root = Path(directory)
                release = root / "release"
                release.mkdir()
                app = release / "swiftGuard.app"
                (app / "Contents").mkdir(parents=True)
                (app / "Contents/Info.plist").write_bytes(
                    installer.plistlib.dumps(
                        {
                            "CFBundleIdentifier": "dev.lennolium.swiftguard",
                            "CFBundleExecutable": "swiftGuard",
                        }
                    )
                )
                binary = release / "swiftguardhelper"
                binary.write_bytes(b"synthetic inert helper, never executed")
                binary.chmod(0o755)
                manifest = self.manifest()
                manifest["helper_sha256"] = hashlib.sha256(
                    binary.read_bytes()
                ).hexdigest()
                data = json.dumps(manifest).encode()
                (release / "production-manifest.json").write_bytes(data)
                base = root / "state-parent"
                base.mkdir()
                state = base / "helper-state"
                state.mkdir(mode=0o700)
                journal = state / "requests.journal"
                journal.write_bytes(
                    b"exact existing replay journal, not a valid new journal"
                )
                journal.chmod(0o600)
                journal_inode = journal.stat().st_ino
                journal_before = journal.read_bytes()
                helper_dir = root / "helpers"
                helper_dir.mkdir()
                legacy_helper = helper_dir / installer.LABEL
                sentinel = root / "unrelated"
                sentinel.write_bytes(b"untouched")
                if legacy == "symlink":
                    legacy_helper.symlink_to(sentinel)
                elif legacy:
                    legacy_helper.write_bytes(b"old inert helper")
                    legacy_helper.chmod(0o555)
                plist_dir = root / "daemons"
                plist_dir.mkdir()
                calls = []

                def inert_run(
                    *arguments: str,
                    calls: list[tuple[str, ...]] = calls,
                    fail_verification: bool = fail_verification,
                ) -> None:
                    """
                    Record commands or fail verification.

                    :param arguments: Synthetic command arguments.
                    :type arguments: tuple[str, ...]
                    :param calls: Calls captured for this fixture.
                    :type calls: list[tuple[str, ...]]
                    :param fail_verification: Fail verification.
                    :type fail_verification: bool
                    :return: None.
                    :rtype: None
                    """

                    calls.append(arguments)
                    if (
                        fail_verification
                        and "--verify-production-install" in arguments
                    ):
                        raise ValueError("Synthetic signature failure")

                with ExitStack() as stack:
                    for name, value in {
                        "BASE": base,
                        "APP": base / "swiftGuard.app",
                        "HELPER": helper_dir / "swiftGuardhelper",
                        "LEGACY_HELPER": legacy_helper,
                        "PLIST": plist_dir / (installer.LABEL + ".plist"),
                        "TRUST": base / "production-trust.json",
                        "STATE": state,
                        "RUNTIME": base / "helper-run",
                    }.items():
                        stack.enter_context(
                            patch.object(installer, name, value)
                        )
                    stack.enter_context(
                        patch.object(installer.os, "geteuid", return_value=0)
                    )
                    stack.enter_context(
                        patch.object(
                            installer, "trusted_fd", side_effect=os.fstat
                        )
                    )
                    stack.enter_context(
                        patch.object(
                            installer, "console_uid", return_value=501
                        )
                    )
                    stack.enter_context(
                        patch.object(installer, "run", side_effect=inert_run)
                    )
                    launchctl = stack.enter_context(
                        patch.object(installer.subprocess, "run")
                    )
                    launchctl.return_value.returncode = 0
                    digest = hashlib.sha256(data).hexdigest()
                    if legacy == "symlink":
                        with self.assertRaises(OSError):
                            installer.install(str(release), digest)
                        self.assertTrue(legacy_helper.is_symlink())
                        launchctl.assert_not_called()
                        self.assertEqual(calls, [])
                    elif fail_verification:
                        with self.assertRaisesRegex(
                            ValueError, "Synthetic signature"
                        ):
                            installer.install(str(release), digest)
                        self.assertFalse(
                            any("bootout" in call for call in calls)
                        )
                        launchctl.assert_not_called()
                        self.assertFalse(installer.TRUST.exists())
                        self.assertEqual(legacy_helper.exists(), legacy)
                    else:
                        installer.install(str(release), digest)
                        trust = json.loads(installer.TRUST.read_bytes())
                        self.assertEqual(
                            trust["app_cdhash"], manifest["app_cdhash"]
                        )
                        self.assertEqual(trust["version"], 2)
                        self.assertEqual(trust["service_uid"], 501)
                        self.assertEqual(
                            set(trust),
                            {
                                "version",
                                "app_profile",
                                "app_bundle",
                                "app_cdhash",
                                "helper_binary",
                                "service_uid",
                            },
                        )
                        self.assertEqual(
                            trust["app_bundle"], str(installer.APP)
                        )
                        self.assertEqual(
                            installer.HELPER.read_bytes(),
                            binary.read_bytes(),
                        )
                        self.assertFalse(legacy_helper.exists())
                        self.assertEqual(
                            trust["helper_binary"], str(installer.HELPER)
                        )
                        plist = installer.plistlib.loads(
                            installer.PLIST.read_bytes()
                        )
                        self.assertEqual(
                            plist["ProgramArguments"][0],
                            str(installer.HELPER),
                        )
                        self.assertTrue(
                            any("bootout" in call for call in calls)
                        )
                        self.assertTrue(
                            any("bootstrap" in call for call in calls)
                        )
                        self.assertEqual(
                            json.loads(
                                (
                                    state / "enrollment-permit-501.json"
                                ).read_bytes()
                            ),
                            {"version": 1, "uid": 501},
                        )
                        signature_checks = [
                            call
                            for call in calls
                            if call[0] == "/usr/bin/codesign"
                        ]
                        self.assertEqual(len(signature_checks), 2)
                        for call in signature_checks:
                            self.assertTrue(
                                call[call.index("-R") + 1].startswith(
                                    '=cdhash H"'
                                )
                            )
                self.assertEqual(journal.stat().st_ino, journal_inode)
                self.assertEqual(journal.read_bytes(), journal_before)
                self.assertEqual(sentinel.read_bytes(), b"untouched")
                self.assertFalse(list(base.glob(".swiftguard-stage-*")))

    def test_daemon_and_paths_are_fixed_production_only(self) -> None:
        """
        Keep deployment paths and launchd identity fixed and consistent.

        :return: None.
        :rtype: None
        """

        self.assertEqual(
            str(installer.HELPER),
            "/Library/PrivilegedHelperTools/swiftGuardhelper",
        )
        self.assertEqual(installer.LEGACY_HELPER.name, installer.LABEL)
        metadata = installer.plistlib.loads(
            (ROOT / "deployment/Info.plist").read_bytes()
        )
        self.assertEqual(metadata["CFBundleIdentifier"], installer.LABEL)
        self.assertEqual(
            metadata["NSHumanReadableCopyright"],
            "Copyright (c) Lennart Haack. Licensed under the "
            "GNU General Public License v3.0 (GPLv3).",
        )
        for key in (
            "CFBundleName",
            "CFBundleDisplayName",
            "CFBundleExecutable",
        ):
            self.assertEqual(metadata[key], installer.HELPER.name)
        value = installer.plistlib.loads(installer.daemon_plist())
        self.assertEqual(
            value["ProgramArguments"], [str(installer.HELPER), "--serve"]
        )
        self.assertNotIn("Disabled", value)
        # Background throttling pushed peer verification past its budget.
        self.assertEqual(value["ProcessType"], "Standard")
        self.assertEqual(
            value["AssociatedBundleIdentifiers"], ["dev.lennolium.swiftguard"]
        )
        self.assertEqual(
            value,
            installer.plistlib.loads(
                (
                    ROOT / "deployment/dev.lennolium.swiftguardhelper.plist"
                ).read_bytes()
            ),
        )
        for path in (installer.APP, installer.HELPER, installer.TRUST):
            self.assertTrue(path.is_absolute())
            self.assertFalse(str(path).startswith("/Applications/"))

    def test_enrollment_authorization_preserves_keys_and_permits_without_environment(  # noqa: E501
        self,
    ) -> None:
        """
        Preserve existing enrollment or create one permit for the UID.

        :return: None.
        :rtype: None
        """

        for kind in ("request-key", "enrollment-permit", None):
            with (
                self.subTest(kind=kind),
                tempfile.TemporaryDirectory(dir=ROOT / "target") as directory,
            ):
                state = Path(directory) / "helper-state"
                state.mkdir(mode=0o700)
                path = state / f"{kind or 'enrollment-permit'}-501.json"
                if kind:
                    value = {"version": 1, "uid": 501}
                    if kind == "request-key":
                        value["public_key"] = "04" + "12" * 64
                    path.write_bytes(json.dumps(value).encode())
                    path.chmod(0o600)
                    before, inode = path.read_bytes(), path.stat().st_ino
                with (
                    patch.object(installer, "STATE", state),
                    patch.object(
                        installer, "trusted_fd", side_effect=os.fstat
                    ),
                    patch.dict(
                        os.environ,
                        {"HOME": "/not/trusted", "SUDO_USER": "root"},
                    ),
                ):
                    installer.authorize_enrollment(501)
                    installer.authorize_enrollment(501)
                if kind:
                    self.assertEqual(before, path.read_bytes())
                    self.assertEqual(inode, path.stat().st_ino)
                else:
                    self.assertEqual(
                        json.loads(path.read_bytes()),
                        {"version": 1, "uid": 501},
                    )
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertFalse(list(state.glob("*pending*")))

    def test_interrupted_malformed_and_unsafe_enrollment_never_resets(
        self,
    ) -> None:
        """
        Reject invalid enrollment without deleting or repairing it.

        :return: None.
        :rtype: None
        """

        for kind, data, mode in (
            ("enrollment-pending", b"{}", 0o600),
            ("request-key-pending", b"{}", 0o600),
            ("request-key", b"{}", 0o600),
            (
                "request-key",
                b'{"version":1,"uid":501,"public_key":"04"}',
                0o600,
            ),
            ("enrollment-permit", b'{"version":1,"uid":502}', 0o600),
            ("enrollment-permit", b'{"version":1,"uid":true}', 0o600),
            ("enrollment-permit", b'{"version":1,"uid":501,"uid":501}', 0o600),
            (
                "enrollment-permit",
                b'{"version":1,"uid":501,"extra":false}',
                0o600,
            ),
            ("enrollment-permit", b'{"version":1,"uid":501}', 0o644),
            ("enrollment-permit", b" " * 513, 0o600),
        ):
            with (
                self.subTest(kind=kind, data=data, mode=mode),
                tempfile.TemporaryDirectory(dir=ROOT / "target") as directory,
            ):
                state = Path(directory)
                path = state / f"{kind}-501.json"
                path.write_bytes(data)
                path.chmod(mode)
                with (
                    patch.object(installer, "STATE", state),
                    patch.object(
                        installer, "trusted_fd", side_effect=os.fstat
                    ),
                    self.assertRaises((ValueError, OSError)),
                ):
                    installer.authorize_enrollment(501)
                self.assertEqual(path.read_bytes(), data)
                self.assertEqual(len(list(state.iterdir())), 1)

    def test_enrollment_symlinks_and_conflicting_records_fail_closed(
        self,
    ) -> None:
        """
        Reject linked or conflicting enrollment without mutation.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory(dir=ROOT / "target") as directory:
            state = Path(directory)
            original = state / "original"
            original.write_bytes(b'{"version":1,"uid":501}')
            original.chmod(0o600)
            permit = state / "enrollment-permit-501.json"
            permit.symlink_to("original")
            with (
                patch.object(installer, "STATE", state),
                patch.object(installer, "trusted_fd", side_effect=os.fstat),
            ):
                with self.assertRaises(OSError):
                    installer.authorize_enrollment(501)
                permit.unlink()
                permit.write_bytes(original.read_bytes())
                permit.chmod(0o600)
                key = state / "request-key-501.json"
                key.write_bytes(
                    json.dumps(
                        {
                            "version": 1,
                            "uid": 501,
                            "public_key": "04" + "12" * 64,
                        }
                    ).encode()
                )
                key.chmod(0o600)
                with self.assertRaises(ValueError):
                    installer.authorize_enrollment(501)
                self.assertTrue(permit.exists())
                self.assertTrue(key.exists())

    def test_interrupted_permit_staging_stays_fail_closed(self) -> None:
        """
        Retain the pending marker after interrupted permit publication.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory(dir=ROOT / "target") as directory:
            state = Path(directory)
            with (
                patch.object(installer, "STATE", state),
                patch.object(installer, "trusted_fd", side_effect=os.fstat),
            ):
                with (
                    patch.object(
                        installer.os,
                        "rename",
                        side_effect=OSError("interrupted"),
                    ),
                    self.assertRaises(OSError),
                ):
                    installer.authorize_enrollment(501)
                with self.assertRaisesRegex(
                    ValueError, "Interrupted enrollment"
                ):
                    installer.authorize_enrollment(501)
            self.assertTrue((state / "enrollment-pending-501.json").exists())

    def test_global_enrollment_snapshot_refuses_foreign_uid_pending_or_malformed_records(  # noqa: E501
        self,
    ) -> None:
        """
        Reject interrupted or malformed enrollment for any account.

        :return: None.
        :rtype: None
        """

        for name, value in (
            ("enrollment-pending-502.json", {}),
            ("request-key-pending-502.json", {}),
            ("enrollment-permit-0502.json", {"version": 1, "uid": 502}),
            ("request-key-502.json", {}),
        ):
            with (
                self.subTest(name=name),
                tempfile.TemporaryDirectory(dir=ROOT / "target") as directory,
            ):
                state = Path(directory)
                path = state / name
                path.write_bytes(json.dumps(value).encode())
                path.chmod(0o600)
                with (
                    patch.object(installer, "STATE", state),
                    patch.object(
                        installer, "trusted_fd", side_effect=os.fstat
                    ),
                    self.assertRaises(ValueError),
                ):
                    installer.all_enrollment_snapshot()
                self.assertEqual(len(list(state.iterdir())), 1)

    def test_console_uid_requires_real_eligible_system_account_not_environment(
        self,
    ) -> None:
        """
        Trust only the eligible console account reported by macOS.

        :return: None.
        :rtype: None
        """

        from unittest.mock import Mock

        for uid, gid, account_gid, account_name, have_console in (
            (501, 20, 20, "test-account", True),
            (0, 0, 0, "root", True),
            (500, 20, 20, "test-account", True),
            (501, 20, 21, "test-account", True),
            (501, 20, 20, "_mbsetupuser", True),
            (501, 20, 20, "test-account", False),
        ):
            system, core = Mock(), Mock()

            def console(
                _store: object,
                uid_out: OutputReference[ctypes.c_uint],
                gid_out: OutputReference[ctypes.c_uint],
                *,
                uid: int = uid,
                gid: int = gid,
                have_console: bool = have_console,
            ) -> int | None:
                """
                Return the console identity via native outputs.

                :param _store: Unused native store pointer.
                :type _store: object
                :param uid_out: ctypes reference to the writable UID.
                :type uid_out: OutputReference[ctypes.c_uint]
                :param gid_out: ctypes reference to the writable GID.
                :type gid_out: OutputReference[ctypes.c_uint]
                :param uid: Fixture UID.
                :type uid: int
                :param gid: Fixture GID.
                :type gid: int
                :param have_console: Whether a console is present.
                :type have_console: bool
                :return: Nonzero fixture pointer or None.
                :rtype: int or None
                """

                uid_out._obj.value = uid
                gid_out._obj.value = gid
                return 1 if have_console else None

            system.SCDynamicStoreCopyConsoleUser.side_effect = console
            account = type(
                "Account",
                (),
                {
                    "pw_uid": uid,
                    "pw_gid": account_gid,
                    "pw_name": account_name,
                },
            )()
            with (
                self.subTest(
                    uid=uid,
                    gid=gid,
                    account=account_name,
                    have_console=have_console,
                ),
                patch.object(
                    installer.ctypes, "CDLL", side_effect=[system, core]
                ),
                patch.object(
                    installer.pwd, "getpwuid", return_value=account
                ) as lookup,
                patch.dict(
                    os.environ,
                    {"SUDO_USER": "root", "HOME": "/not/trusted"},
                ),
            ):
                if (
                    uid == 501
                    and account_gid == gid
                    and account_name == "test-account"
                    and have_console
                ):
                    self.assertEqual(installer.console_uid(), 501)
                    lookup.assert_called_once_with(501)
                else:
                    with self.assertRaises(ValueError):
                        installer.console_uid()


if __name__ == "__main__":
    unittest.main()
