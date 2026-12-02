#!/usr/bin/env python3

"""
scripts/test_release_audit.py: Verify inert inspection boundaries.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import json
import plistlib
import shutil
import tempfile
import unittest
from importlib.metadata import PackagePath
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import release_audit as audit
from scripts.scan_sources import stage_scan_sources
from tests import PROJECT_ROOT


class ReleaseAuditTests(unittest.TestCase):
    """
    Reject invalid artifacts without executing any fixture binary.
    """

    def test_rpath_normalization_preserves_local_paths_and_dependencies(
        self,
    ) -> None:
        """
        Replace developer paths, keeping dependencies within the bundle.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "Swift.app"
            macos = bundle / "Contents/MacOS"
            macos.mkdir(parents=True)
            binary = macos / "Swift"
            binary.write_bytes(b"\xcf\xfa\xed\xfe")
            (macos / "dependency.dylib").touch()
            (bundle / "Contents/Info.plist").write_bytes(
                plistlib.dumps({"CFBundleExecutable": "Swift"})
            )
            references = (
                ["@rpath/dependency.dylib"],
                ["@executable_path", "/opt/homebrew/lib", "$ORIGIN"],
            )
            with (
                patch.object(
                    audit, "macho_references", return_value=references
                ),
                patch.object(audit, "run") as run,
            ):
                audit.normalize_bundle_rpaths(bundle)
                command = run.call_args.args[0]
                self.assertEqual(
                    command,
                    [
                        "/usr/bin/install_name_tool",
                        "-delete_rpath",
                        "/opt/homebrew/lib",
                        "-delete_rpath",
                        "$ORIGIN",
                        "-add_rpath",
                        "@loader_path",
                        str(binary.resolve()),
                    ],
                )
            (macos / "dependency.dylib").unlink()
            with (
                patch.object(
                    audit, "macho_references", return_value=references
                ),
                patch.object(audit, "run") as run,
                self.assertRaisesRegex(RuntimeError, "Unresolved"),
            ):
                audit.normalize_bundle_rpaths(bundle)
            run.assert_not_called()
            with (
                patch.object(
                    audit,
                    "macho_references",
                    return_value=([], ["@loader_path"]),
                ),
                patch.object(audit, "run") as run,
            ):
                audit.normalize_bundle_rpaths(bundle)
            run.assert_not_called()

    def test_sbom_outputs_are_architecture_scoped_and_errors_propagate(
        self,
    ) -> None:
        """
        Require real CycloneDX output and propagate scanner failures.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            helper = base / "helper"
            helper.mkdir()
            (helper / "Cargo.lock").write_text("fixture")
            output = base / "output"
            output.mkdir()
            calls: list[list[str]] = []

            def execute(
                command: list[str], cwd: Path, **kwargs: object
            ) -> str:
                """
                Emit an inventory at Syft's requested destination.

                :param command: Proposed Syft command.
                :type command: list[str]
                :param cwd: Requested working directory.
                :type cwd: pathlib.Path
                :param kwargs: Child environment options.
                :type kwargs: object
                :return: Empty successful command output.
                :rtype: str
                """

                calls.append(command)
                destination = command[command.index("--output") + 1]
                Path(destination.split("=", 1)[1]).write_text(
                    json.dumps(
                        {
                            "bomFormat": "CycloneDX",
                            "components": [{"name": "fixture"}],
                        }
                    )
                )
                return ""

            with (
                patch.object(audit.shutil, "which", return_value="/tool"),
                patch.object(audit, "_runtime_metadata"),
                patch.object(audit, "run", side_effect=execute),
            ):
                for machine in ("arm64", "x86_64"):
                    audit.write_sboms(
                        PROJECT_ROOT, helper, base, output, machine, "1.2.3"
                    )
            self.assertEqual(len(list(output.glob("*.cdx.json"))), 4)
            self.assertTrue(all("--config" in command for command in calls))
            for command in calls:
                self.assertEqual(
                    command[command.index("--config") + 1],
                    str(PROJECT_ROOT / "scripts/analysis/syft.yml"),
                )
            with (
                patch.object(audit.shutil, "which", return_value=None),
                self.assertRaisesRegex(RuntimeError, "syft"),
            ):
                audit.write_sboms(
                    PROJECT_ROOT, helper, base, output, "arm64", "1.2.3"
                )
            with (
                patch.object(audit.shutil, "which", return_value="/tool"),
                patch.object(audit, "_runtime_metadata"),
                patch.object(
                    audit, "run", side_effect=OSError("scanner failed")
                ),
                self.assertRaisesRegex(OSError, "scanner failed"),
            ):
                audit.write_sboms(
                    PROJECT_ROOT, helper, base, output, "arm64", "1.2.3"
                )

    def test_gitignore_snapshot_and_symlink_boundary(self) -> None:
        """
        Honor nested exclusions and negations without reading symlinks.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "repo"
            nested = root / "src"
            nested.mkdir(parents=True)
            (root / ".gitignore").write_text("build/\n.env*\n!.env.example\n")
            (nested / ".gitignore").write_text("*.tmp\n!keep.tmp\n")
            for relative in (
                "build/private",
                ".env",
                ".env.example",
                "src/hide.tmp",
                "src/keep.tmp",
            ):
                path = root / relative
                path.parent.mkdir(exist_ok=True)
                path.write_text("inert")
            snapshot = base / "snapshot"
            stage_scan_sources(root, snapshot)
            self.assertFalse((snapshot / "build").exists())
            self.assertFalse((snapshot / ".env").exists())
            self.assertTrue((snapshot / ".env.example").is_file())
            self.assertFalse((snapshot / "src/hide.tmp").exists())
            self.assertTrue((snapshot / "src/keep.tmp").is_file())
            with self.assertRaises(ValueError):
                stage_scan_sources(root, root / "snapshot")
            (root / "escape").symlink_to(base)
            with self.assertRaisesRegex(ValueError, "Symlink"):
                stage_scan_sources(root, base / "other")

    def test_project_ignore_scopes_in_scan_snapshot(self) -> None:
        """
        Preserve app and helper exclusions without hiding other files.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "repo"
            root.mkdir()
            shutil.copyfile(
                PROJECT_ROOT.parents[1] / ".gitignore", root / ".gitignore"
            )
            excluded = (
                "src/swiftguard/screenshots/image.png",
                "src/swiftguard/nested/screenshots/image.png",
                "src/swiftguard/.development/state",
                "src/swiftguard/nested/.coverage.fixture",
                "src/swiftguard/nested/coverage.json",
                "src/swiftguard/build/file",
                "src/swiftguard/nested/build/file",
                "src/swiftguardhelper/target/file",
                "src/swiftguard/.env",
            )
            included = (
                "src/swiftguard/.env.example",
                "src/swiftguardhelper/nested/target/file",
                "src/swiftguardhelper/screenshots/image.png",
                "other/coverage.json",
                "other/build/file",
            )
            for relative in (*excluded, *included):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture", encoding="utf-8")
            snapshot = base / "snapshot"
            stage_scan_sources(root, snapshot)
            for relative in excluded:
                with self.subTest(excluded=relative):
                    self.assertFalse((snapshot / relative).exists())
            for relative in included:
                with self.subTest(included=relative):
                    self.assertTrue((snapshot / relative).is_file())

    def test_macho_linkage_boundaries(self) -> None:
        """
        Accept bundle-relative and system links, not developer paths.

        :return: None.
        :rtype: None
        """

        bundle = Path("/fixture/Swift.app")
        executable = bundle / "Contents/MacOS/Swift"
        binary = bundle / "Contents/MacOS/library.dylib"
        for value in (
            "/usr/lib/libSystem.B.dylib",
            "/System/Library/Frameworks/AppKit.framework/AppKit",
            "@rpath/QtCore.framework/QtCore",
            "@loader_path/Python",
            "@executable_path/Python",
        ):
            audit._local_link(value, bundle, binary, executable)
        for value in (
            "/opt/homebrew/lib/library.dylib",
            "/Users/fixture/library.dylib",
            "@loader_path/../../../escape.dylib",
            "@rpath/../escape.dylib",
        ):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                audit._local_link(value, bundle, binary, executable)

    def test_runtime_inventory_excludes_build_tools(self) -> None:
        """
        Use active runtime versions rather than all installed packages.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory)
            audit._runtime_metadata(PROJECT_ROOT, snapshot)
            names = {path.name.casefold() for path in snapshot.iterdir()}
            self.assertTrue(
                any(name.startswith("cryptography-") for name in names)
            )
            self.assertFalse(any(name.startswith("ruff-") for name in names))
            self.assertFalse(
                any(name.startswith("hypothesis-") for name in names)
            )

    def test_runtime_metadata_markers_extras_and_failures(self) -> None:
        """
        Traverse active extras and reject invalid metadata or versions.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "requirements.txt").write_text(
                "# ignored\n\nParent[feature]==1\n"
            )
            parent_file = PackagePath("parent-1.dist-info/METADATA")
            child_file = PackagePath("child-1.dist-info/METADATA")
            packages = {
                "parent": SimpleNamespace(
                    version="1",
                    files=[parent_file],
                    requires=[
                        'child==1; extra == "feature"',
                        'ignored; extra == "other"',
                        "parent[feature]==1",
                    ],
                    locate_file=lambda file: root / file,
                ),
                "child": SimpleNamespace(
                    version="1",
                    files=[child_file],
                    requires=[],
                    locate_file=lambda file: root / file,
                ),
            }
            with (
                patch.object(
                    audit, "distribution", side_effect=packages.__getitem__
                ) as distribution,
                patch.object(audit.shutil, "copytree") as copytree,
            ):
                audit._runtime_metadata(root, root / "snapshot")
                self.assertEqual(
                    [call.args[0] for call in distribution.call_args_list],
                    ["parent", "child"],
                )
                self.assertEqual(copytree.call_count, 2)
                packages["child"].version = "2"
                with self.assertRaisesRegex(
                    RuntimeError,
                    "^Incompatible SBOM runtime dependency: child$",
                ):
                    audit._runtime_metadata(root, root / "snapshot")
                packages["child"].version = "1"
                packages["child"].files = []
                with self.assertRaisesRegex(
                    RuntimeError, "^Missing SBOM package metadata: child$"
                ):
                    audit._runtime_metadata(root, root / "snapshot")

    def test_rpath_duplicates_and_escaping_dependency(self) -> None:
        """
        Preserve duplicate counts and reject escaping dependencies.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            bundle = base / "Swift.app"
            macos = bundle / "Contents/MacOS"
            macos.mkdir(parents=True)
            binary = macos / "Swift"
            binary.write_bytes(b"\xcf\xfa\xed\xfe")
            (bundle / "Contents/Info.plist").write_bytes(
                plistlib.dumps({"CFBundleExecutable": "Swift"})
            )
            outside = base / "outside.dylib"
            outside.touch()
            (macos / "dependency.dylib").symlink_to(outside)
            references = (
                ["@rpath/dependency.dylib"],
                ["@loader_path", "/external", "/external"],
            )
            with (
                patch.object(
                    audit, "macho_references", return_value=references
                ),
                patch.object(audit, "run") as run,
                self.assertRaisesRegex(
                    RuntimeError,
                    "^Unresolved bundle dependency: @rpath/dependency.dylib$",
                ),
            ):
                audit.normalize_bundle_rpaths(bundle)
            run.assert_not_called()
            (macos / "dependency.dylib").unlink()
            (macos / "dependency.dylib").touch()
            with (
                patch.object(
                    audit, "macho_references", return_value=references
                ),
                patch.object(audit, "run") as run,
                patch("builtins.print") as output,
            ):
                audit.normalize_bundle_rpaths(bundle)
            self.assertEqual(
                run.call_args.args[0],
                [
                    "/usr/bin/install_name_tool",
                    "-delete_rpath",
                    "/external",
                    str(binary.resolve()),
                ],
            )
            output.assert_called_once_with(
                "Normalized 2 external Mach-O runtime search paths",
                flush=True,
            )

    def test_inspection_filesystem_and_link_boundaries(self) -> None:
        """
        Reject unsafe files and dependencies but report external rpaths.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            bundle = base / "Swift.app"
            bundle.mkdir()
            binary = bundle / "binary"
            binary.write_bytes(b"\xcf\xfa\xed\xfe")
            helper = base / "helper"
            binary.chmod(0o666)
            with self.assertRaisesRegex(
                RuntimeError, "^Unsafe bundle permissions: binary$"
            ):
                audit._release_binaries(bundle, helper)
            binary.chmod(0o644)
            link = bundle / "escape"
            link.symlink_to(base)
            with self.assertRaisesRegex(
                RuntimeError, "^External bundle symlink: escape$"
            ):
                audit._release_binaries(bundle, helper)
            link.unlink()
            findings: list[str] = []
            with (
                patch.object(audit, "run", return_value="arm64"),
                patch.object(
                    audit,
                    "macho_references",
                    return_value=(["/usr/lib/libSystem.dylib"], ["/external"]),
                ),
                patch("builtins.print") as output,
            ):
                evidence = audit._inspect_binary(
                    binary, bundle, helper, binary, "arm64", findings
                )
            self.assertEqual(evidence["path"], "binary")
            self.assertEqual(evidence["rpaths"], ["/external"])
            self.assertEqual(
                findings, ["External Mach-O reference in binary: /external"]
            )
            output.assert_called_once_with(
                "WARNING: external runtime search path: "
                "External Mach-O reference in binary: /external"
            )
            with (
                patch.object(audit, "run", return_value="arm64"),
                patch.object(
                    audit,
                    "macho_references",
                    return_value=(["/external"], []),
                ),
                self.assertRaisesRegex(
                    RuntimeError,
                    "^External Mach-O reference in binary: /external$",
                ),
            ):
                audit._inspect_binary(
                    binary, bundle, helper, binary, "arm64", []
                )

    def test_inspection_never_executes_artifacts_and_rejects_wrong_arch(
        self,
    ) -> None:
        """
        Require architecture and hardened flags using read-only tools.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            bundle = base / "Swift.app"
            macos = bundle / "Contents/MacOS"
            macos.mkdir(parents=True)
            binary = macos / "Swift"
            binary.write_bytes(b"\xcf\xfa\xed\xfe")
            helper = base / "helper"
            helper.write_bytes(b"\xcf\xfa\xed\xfe")
            (bundle / "Contents/Info.plist").write_bytes(
                plistlib.dumps({"CFBundleExecutable": "Swift"})
            )
            calls: list[list[str]] = []
            architecture = "arm64"
            flags = "hard,kill,restrict,library-validation,runtime"
            adhoc = False
            valid_entitlements = True

            def execute(
                command: list[str], cwd: Path, **kwargs: object
            ) -> str:
                """
                Return controlled native inspection evidence.

                :param command: Proposed native tool command.
                :type command: list[str]
                :param cwd: Tool working directory.
                :type cwd: pathlib.Path
                :param kwargs: Additional tool options.
                :type kwargs: object
                :return: Fixture tool output.
                :rtype: str
                """

                calls.append(command)
                if "--entitlements" in command:
                    return plistlib.dumps(
                        {
                            "com.apple.security.cs."
                            "disable-library-validation": valid_entitlements,
                            "com.apple.security.device.camera": True,
                            "com.apple.security."
                            "personal-information.location": True,
                        }
                    ).decode()
                if "--verbose=4" in command:
                    return f"CodeDirectory flags=0x12b00({flags})" + (
                        "\nSignature=adhoc" if adhoc else ""
                    )
                if command[0] == "/usr/bin/lipo":
                    return architecture
                return ""

            with patch.object(audit, "run", side_effect=execute):
                report = base / "inspection.json"
                audit.inspect_release(bundle, helper, "arm64", report)
                self.assertTrue(
                    json.loads(report.read_text())["signature_verified"]
                )
                self.assertTrue(
                    all(c[0].startswith("/usr/bin/") for c in calls)
                )
                self.assertEqual(
                    [c[0] for c in calls],
                    [
                        "/usr/bin/codesign",
                        "/usr/bin/codesign",
                        "/usr/bin/codesign",
                        "/usr/bin/codesign",
                        "/usr/bin/codesign",
                        "/usr/bin/lipo",
                        "/usr/bin/otool",
                        "/usr/bin/lipo",
                        "/usr/bin/otool",
                    ],
                )
                architecture = "x86_64"
                with self.assertRaisesRegex(RuntimeError, "architecture"):
                    audit.inspect_release(bundle, helper, "arm64", report)
                architecture = "arm64 x86_64"
                with self.assertRaisesRegex(RuntimeError, "architecture"):
                    audit.inspect_release(bundle, helper, "arm64", report)
                architecture = "arm64"
                flags = "hard,kill"
                with self.assertRaisesRegex(RuntimeError, "signature flags"):
                    audit.inspect_release(bundle, helper, "arm64", report)
                flags = "hard,kill,restrict,library-validation,runtime"
                adhoc = True
                with self.assertRaisesRegex(RuntimeError, "Ad-hoc"):
                    audit.inspect_release(bundle, helper, "arm64", report)
                adhoc = False
                valid_entitlements = False
                with self.assertRaisesRegex(RuntimeError, "entitlements"):
                    audit.inspect_release(bundle, helper, "arm64", report)
