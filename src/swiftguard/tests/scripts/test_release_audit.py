#!/usr/bin/env python3

"""
scripts/test_release_audit.py: Verify inert inspection boundaries.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import json
import plistlib
import shutil
import sys
import tempfile
import unittest
from importlib.metadata import PackagePath, distribution
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import release_audit as audit
from scripts.scan_sources import stage_scan_sources
from scripts.scanner_reports import JSONObject, JSONValue
from tests import PROJECT_ROOT


class ReleaseAuditTests(unittest.TestCase):
    """
    Reject invalid artifacts without executing any fixture binary.
    """

    def test_inventory_field_types_and_metadata_preservation(self) -> None:
        """
        Reject malformed dependency graphs without dropping tool data.

        :return: None.
        :rtype: None
        """

        for invalid in (None, True, "root", {"ref": "root"}, [None]):
            inventory: JSONObject = {
                "metadata": {
                    "component": {"bom-ref": "root"},
                    "tools": {"components": []},
                },
                "components": [],
                "dependencies": invalid,
            }
            with (
                self.subTest(invalid=invalid),
                self.assertRaises((ValueError, TypeError)),
            ):
                audit._extend_inventory(inventory, [], [])
        for targets in ("pkg:test", [False], [None], [{}]):
            inventory = {
                "metadata": {
                    "component": {"bom-ref": "root"},
                    "tools": {"components": []},
                },
                "components": [],
                "dependencies": [{"ref": "root", "dependsOn": targets}],
            }
            with (
                self.subTest(targets=targets),
                self.assertRaises((ValueError, TypeError)),
            ):
                audit._extend_inventory(inventory, [], [])
        metadata: JSONObject = {
            "component": {"bom-ref": "root"},
            "tools": {"components": [{"name": "trivy"}]},
            "properties": [{"name": "fixture", "value": "preserved"}],
        }
        inventory = {
            "metadata": metadata,
            "components": [{"purl": "pkg:fixture/retained"}],
            "dependencies": [
                {"ref": "root", "dependsOn": []},
                {"ref": "pkg:fixture/retained"},
            ],
            "serialNumber": "fixture-serial",
        }
        tool: JSONObject = {
            "name": "syft",
            "hashes": [{"alg": "SHA-256", "content": "fixture"}],
        }
        audit._extend_inventory(
            inventory, [audit._generic_component("python", "3.15")], [tool]
        )
        self.assertEqual(inventory["serialNumber"], "fixture-serial")
        self.assertEqual(
            metadata["properties"],
            [{"name": "fixture", "value": "preserved"}],
        )
        self.assertEqual(
            metadata["tools"],
            {"components": [{"name": "trivy"}, tool]},
        )

    def test_scanner_inventory_shapes_fail_explicitly(self) -> None:
        """
        Validate external component values rather than trusting JSON.

        :return: None.
        :rtype: None
        """

        invalid_components: list[JSONValue] = [
            "packages",
            [False],
            [{"type": [], "name": "package"}],
            [{"type": "library", "name": [], "purl": "pkg:fixture/item"}],
            [{"type": "library", "name": "item", "purl": True}],
            [
                {
                    "type": "library",
                    "name": "item",
                    "purl": "pkg:fixture/item",
                    "version": 1,
                }
            ],
        ]
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            output = base / "inventory.json"
            for components in invalid_components:
                output.write_text(
                    json.dumps(
                        {
                            "bomFormat": "CycloneDX",
                            "components": components,
                            "metadata": {"tools": {"components": []}},
                        }
                    )
                )
                with (
                    self.subTest(components=components),
                    patch.object(audit, "run"),
                    self.assertRaises((ValueError, TypeError)),
                ):
                    audit._binary_components(base, base, output)
            for components in ("packages", [True], [{"purl": 1}]):
                output.write_text(
                    json.dumps(
                        {"bomFormat": "CycloneDX", "components": components}
                    )
                )
                with (
                    self.subTest(components=components),
                    patch.object(audit, "run"),
                    self.assertRaises((ValueError, TypeError)),
                ):
                    audit._trivy_inventory(base, base, output)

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

    def test_sbom_inventories_cover_bundled_components(self) -> None:
        """
        Merge Trivy packages with bundled binaries and fail closed.

        :return: None.
        :rtype: None
        """

        package = distribution("packaging")
        calls: list[list[str]] = []
        empty: list[bool] = []
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            helper = base / "helper"
            helper.mkdir()
            (helper / "Cargo.lock").write_text("fixture")
            bundle = base / "dist/swiftGuard.app"
            bundle.mkdir(parents=True)
            output = base / "output"
            output.mkdir()
            cellar = base / "Cellar/openssl@4/4.1.0/lib"
            libraries = "".join(
                f'<included_dll name="{Path(path).name}" '
                f'source_path="{path}" ignored="{ignored}" />'
                for path, ignored in (
                    (Path(sys.base_prefix) / "Python", "no"),
                    (cellar / "libssl.4.dylib", "no"),
                    (cellar / "libcrypto.4.dylib", "no"),
                    (base / "lib/libfixture.dylib", "no"),
                    (base / "lib/libignored.dylib", "yes"),
                    ("${sys.prefix}/lib/libpackaged.dylib", "no"),
                )
            )

            def report(
                version: str,
                runtime: str = "3.15.2",
            ) -> None:
                """
                Write a Nuitka report fixture beside the bundle.

                :param version: Reported distribution version, or empty.
                :type version: str
                :param runtime: Reported Python version, or empty.
                :type runtime: str
                :return: None.
                :rtype: None
                """

                distributions = (
                    f'<distribution name="packaging" version="{version}" />'
                    if version
                    else ""
                )
                bundle.with_name("compilation-report.xml").write_text(
                    f'<report><python python_version="{runtime}" />'
                    f"<distributions>{distributions}</distributions>"
                    f"{libraries}</report>"
                )

            def execute(
                command: list[str],
                cwd: Path,
                **kwargs: object,
            ) -> str:
                """
                Emit a Trivy or Syft inventory at its destination.

                :param command: Proposed scanner command.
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
                if command[0] == "syft":
                    destination = destination.split("=", 1)[1]
                    inventory = {
                        "metadata": {
                            "tools": {"components": [{"name": "syft"}]}
                        },
                        "components": [
                            {
                                "type": "application",
                                "name": "ffmpeg",
                                "version": "9.0.2",
                                "purl": "pkg:generic/ffmpeg@9.0.2",
                                "properties": [],
                            },
                            {"type": "file", "purl": "pkg:generic/file"},
                            {"type": "library", "name": "unversioned"},
                        ],
                    }
                else:
                    inventory = {
                        "metadata": {
                            "component": {"bom-ref": "root"},
                            "tools": {"components": [{"name": "trivy"}]},
                        },
                        "components": [
                            {"purl": f"pkg:fixture/{entry.name}"}
                            for entry in Path(command[-1]).iterdir()
                            if not empty
                        ],
                        "dependencies": [{"ref": "root", "dependsOn": []}],
                    }
                Path(destination).write_text(
                    json.dumps({"bomFormat": "CycloneDX", **inventory})
                )
                return ""

            report(package.version)
            with (
                patch.object(audit.shutil, "which", return_value="/tool"),
                patch.object(audit, "_runtime_metadata"),
                patch.object(audit, "run", side_effect=execute),
            ):
                for machine in ("arm64", "x86_64"):
                    self.assertEqual(
                        audit.write_sboms(
                            PROJECT_ROOT, helper, bundle, output, machine, "1"
                        ),
                        output / f"sbom-app-{machine}.cdx.json",
                    )
            self.assertEqual(len(list(output.glob("*.cdx.json"))), 4)
            inputs = json.loads(
                (output / "sbom-inputs-arm64.cdx.json").read_text()
            )
            self.assertEqual(
                inputs["metadata"]["component"],
                {
                    "bom-ref": "root",
                    "name": "swiftGuard-inputs-arm64",
                    "version": "1",
                },
            )
            self.assertEqual(
                inputs["components"], [{"purl": "pkg:fixture/Cargo.lock"}]
            )
            app = json.loads((output / "sbom-app-x86_64.cdx.json").read_text())
            self.assertEqual(
                app["metadata"]["tools"]["components"],
                [{"name": "trivy"}, {"name": "syft"}],
            )
            native = [
                "pkg:generic/ffmpeg@9.0.2",
                "pkg:generic/python@3.15.2",
                "pkg:generic/openssl%404@4.1.0",
                "pkg:generic/libfixture.dylib",
            ]
            purls = [component["purl"] for component in app["components"]]
            self.assertRegex(
                purls[0], r"^pkg:fixture/packaging-.+\.dist-info$"
            )
            self.assertEqual(purls[1:], native)
            self.assertEqual(app["dependencies"][0]["dependsOn"], native)
            self.assertEqual(
                app["components"][1],
                {
                    "bom-ref": native[0],
                    "type": "application",
                    "name": "ffmpeg",
                    "version": "9.0.2",
                    "purl": native[0],
                },
            )
            self.assertNotIn("version", app["components"][-1])
            for command in calls:
                if command[0] == "syft":
                    self.assertEqual(
                        command[command.index("--config") + 1],
                        str(PROJECT_ROOT / "scripts/analysis/syft.yml"),
                    )
                else:
                    self.assertEqual(command[:2], ["trivy", "rootfs"])
                    self.assertIn("--disable-telemetry", command)
            failures = (
                ("0", "3.15.2", "Mismatched SBOM distribution: packaging"),
                ("", "3.15.2", "Missing compiled distribution report"),
                (package.version, "", "Missing compiled Python runtime"),
            )
            for version, runtime, message in failures:
                report(version, runtime)
                with (
                    patch.object(audit.shutil, "which", return_value="/tool"),
                    patch.object(audit, "_runtime_metadata"),
                    patch.object(audit, "run", side_effect=execute),
                    self.assertRaisesRegex(RuntimeError, message),
                ):
                    audit.write_sboms(
                        PROJECT_ROOT, helper, bundle, output, "arm64", "1"
                    )
            report(package.version)
            with (
                patch.object(
                    audit.shutil,
                    "which",
                    side_effect=lambda tool: None if tool == "syft" else "/",
                ),
                self.assertRaisesRegex(RuntimeError, "syft"),
            ):
                audit.write_sboms(
                    PROJECT_ROOT, helper, bundle, output, "arm64", "1"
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
                    PROJECT_ROOT, helper, bundle, output, "arm64", "1"
                )
            empty.append(True)
            with (
                patch.object(audit.shutil, "which", return_value="/tool"),
                patch.object(audit, "_runtime_metadata"),
                patch.object(audit, "run", side_effect=execute),
                self.assertRaisesRegex(RuntimeError, "empty Trivy inventory"),
            ):
                audit.write_sboms(
                    PROJECT_ROOT, helper, bundle, output, "arm64", "1"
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

    def test_slow_nested_verification_fails_the_release(self) -> None:
        """
        Reject bundles whose nested check exceeds the peer budget.

        :return: None.
        :rtype: None
        """

        limit = audit.PEER_VERIFICATION_LIMIT_SECONDS
        bundle = Path("/release/Swift.app")
        with (
            patch.object(audit, "run") as run,
            patch.object(audit, "monotonic", side_effect=[0.0, limit + 0.5]),
            patch("builtins.print") as output,
            self.assertRaisesRegex(RuntimeError, "helper peer budget"),
        ):
            audit._verify_release_signatures(bundle, Path("/release/helper"))
        run.assert_called_once_with(
            [
                "/usr/bin/codesign",
                "--verify",
                "--deep",
                "--strict",
                str(bundle),
            ],
            bundle.parent,
            quiet=True,
        )
        output.assert_called_once_with(
            f"Nested signature verification took {limit + 0.5:.2f} s"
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
            constraint = "a" * 64

            def execute(
                command: list[str],
                cwd: Path,
                **kwargs: object,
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
                if "--verbose=6" in command:
                    signed = command[-1].endswith(".app")
                    return f"   -11={constraint if signed else 'a' * 64}"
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
                        "/usr/bin/codesign",
                        "/usr/bin/codesign",
                        "/usr/bin/codesign",
                        "/usr/bin/lipo",
                        "/usr/bin/otool",
                        "/usr/bin/lipo",
                        "/usr/bin/otool",
                    ],
                )
                probe = calls[5]
                self.assertEqual(probe[1:4], ["--force", "--sign", "-"])
                self.assertNotIn(str(bundle.resolve()), probe)
                constraint = "b" * 64
                with self.assertRaisesRegex(RuntimeError, "does not match"):
                    audit.inspect_release(bundle, helper, "arm64", report)
                constraint = "0" * 64
                with self.assertRaisesRegex(RuntimeError, "Missing library"):
                    audit.inspect_release(bundle, helper, "arm64", report)
                constraint = "a" * 64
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
