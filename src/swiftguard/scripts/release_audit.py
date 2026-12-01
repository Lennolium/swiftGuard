#!/usr/bin/env python3

"""
scripts/release_audit.py: Inspect uninstalled release artifacts.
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
import re
import shutil
import stat
import tempfile
from importlib.metadata import Distribution, distribution
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from scripts.build_common import MACHO_MAGICS, run


def _local_link(
    value: str, bundle: Path, binary: Path, executable: Path
) -> None:
    """
    Reject non-system dependencies and search paths escaping the bundle.

    :param value: Mach-O dependency or runtime search path.
    :type value: str
    :param bundle: Resolved signed bundle root.
    :type bundle: pathlib.Path
    :param binary: Mach-O object owning the reference.
    :type binary: pathlib.Path
    :param executable: Main application executable.
    :type executable: pathlib.Path
    :return: None.
    :rtype: None
    :raises RuntimeError: A reference depends on a developer-local path.
    """

    if value.startswith(("/usr/lib/", "/System/Library/")) and (
        ".." not in Path(value).parts
    ):
        return
    if value.startswith("@rpath/") and ".." not in Path(value).parts:
        return
    for prefix, base in (
        ("@loader_path", binary.parent),
        ("@executable_path", executable.parent),
    ):
        if value == prefix or value.startswith(prefix + "/"):
            target = base / value.removeprefix(prefix).lstrip("/")
            if target.resolve().is_relative_to(bundle):
                return
    raise RuntimeError(f"External Mach-O reference in {binary.name}: {value}")


def macho_references(binary: Path) -> tuple[list[str], list[str]]:
    """
    Read loaded libraries and runtime search paths, not dylib identity.

    :param binary: Mach-O object to inspect.
    :type binary: pathlib.Path
    :return: Loaded dependencies and runtime search paths.
    :rtype: tuple[list[str], list[str]]
    """

    commands = run(
        ["/usr/bin/otool", "-l", str(binary)], binary.parent, quiet=True
    )
    dependencies = re.findall(
        r"cmd LC_(?:LOAD|LOAD_WEAK|REEXPORT|LAZY_LOAD|LOAD_UPWARD)_DYLIB"
        r"\s+cmdsize \d+\s+name (.+?) \(offset",
        commands,
    )
    search_paths = re.findall(
        r"cmd LC_RPATH\s+cmdsize \d+\s+path (.+?) \(offset", commands
    )
    return dependencies, search_paths


def _bundle_executable(bundle: Path) -> Path:
    """
    Locate the application executable within the resolved bundle.

    :param bundle: Resolved application bundle.
    :type bundle: pathlib.Path
    :return: Resolved executable path.
    :rtype: pathlib.Path
    :raises RuntimeError: The executable escapes the bundle.
    """

    info = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
    executable = (
        bundle / "Contents/MacOS" / info["CFBundleExecutable"]
    ).resolve()
    if not executable.is_relative_to(bundle):
        raise RuntimeError("Application executable escapes the bundle")
    return executable


def _external_rpaths(
    paths: list[str], bundle: Path, binary: Path, executable: Path
) -> list[str]:
    """
    Collect search paths that do not pass the local-link check.

    :param paths: Search paths to check.
    :type paths: list[str]
    :param bundle: Resolved bundle root.
    :type bundle: pathlib.Path
    :param binary: Mach-O object owning the paths.
    :type binary: pathlib.Path
    :param executable: Main application executable.
    :type executable: pathlib.Path
    :return: External paths in their original order.
    :rtype: list[str]
    """

    external: list[str] = []
    for value in paths:
        try:
            _local_link(value, bundle, binary, executable)
        except RuntimeError:
            external.append(value)
    return external


def _rpath_roots(
    paths: list[str], external: list[str], binary: Path, executable: Path
) -> list[Path]:
    """
    Collect local roots for resolving runtime dependencies.

    :param paths: Original runtime search paths.
    :type paths: list[str]
    :param external: Paths excluded from resolution.
    :type external: list[str]
    :param binary: Mach-O object owning the paths.
    :type binary: pathlib.Path
    :param executable: Main application executable.
    :type executable: pathlib.Path
    :return: Candidate dependency roots.
    :rtype: list[pathlib.Path]
    """

    roots = [binary.parent]
    for value in paths:
        if value in external:
            continue
        for prefix, base in (
            ("@loader_path", binary.parent),
            ("@executable_path", executable.parent),
        ):
            if value == prefix or value.startswith(prefix + "/"):
                roots.append(base / value.removeprefix(prefix).lstrip("/"))
    return roots


def _check_rpath_dependencies(
    dependencies: list[str],
    roots: list[Path],
    bundle: Path,
    binary: Path,
    executable: Path,
) -> None:
    """
    Verify dependencies before removing external search paths.

    :param dependencies: Mach-O dependencies.
    :type dependencies: list[str]
    :param roots: Local runtime search roots.
    :type roots: list[pathlib.Path]
    :param bundle: Resolved bundle root.
    :type bundle: pathlib.Path
    :param binary: Mach-O object owning the dependencies.
    :type binary: pathlib.Path
    :param executable: Main application executable.
    :type executable: pathlib.Path
    :return: None.
    :rtype: None
    :raises RuntimeError: A dependency is external or unresolved.
    """

    for dependency in dependencies:
        _local_link(dependency, bundle, binary, executable)
        if dependency.startswith("@rpath/") and not any(
            (root / dependency.removeprefix("@rpath/")).is_file()
            and (root / dependency.removeprefix("@rpath/"))
            .resolve()
            .is_relative_to(bundle)
            for root in roots
        ):
            raise RuntimeError(f"Unresolved bundle dependency: {dependency}")


def _normalize_binary_rpaths(
    binary: Path, bundle: Path, executable: Path
) -> int:
    """
    Remove external search paths from one Mach-O object.

    :param binary: Mach-O object to modify.
    :type binary: pathlib.Path
    :param bundle: Resolved bundle root.
    :type bundle: pathlib.Path
    :param executable: Main application executable.
    :type executable: pathlib.Path
    :return: Number of external paths found.
    :rtype: int
    """

    dependencies, paths = macho_references(binary)
    external = _external_rpaths(paths, bundle, binary, executable)
    if not external:
        return 0
    roots = _rpath_roots(paths, external, binary, executable)
    _check_rpath_dependencies(dependencies, roots, bundle, binary, executable)
    command = ["/usr/bin/install_name_tool"]
    for value in dict.fromkeys(external):
        command.extend(["-delete_rpath", value])
    if "@loader_path" not in paths:
        command.extend(["-add_rpath", "@loader_path"])
    run(
        [*command, str(binary)],
        bundle.parent,
        quiet=True,
        capture_stderr=True,
    )
    return len(external)


def normalize_bundle_rpaths(bundle: Path) -> None:
    """
    Replace external build-time search paths before code signing.

    Preserve all valid local/system paths. Verify @rpath dependencies
    still resolve locally before modifying each binary's load commands.

    :param bundle: Uninstalled application bundle awaiting signing.
    :type bundle: pathlib.Path
    :return: None.
    :rtype: None
    :raises RuntimeError: A required library cannot be resolved locally.
    """

    bundle = bundle.resolve(strict=True)
    executable = _bundle_executable(bundle)
    removed = 0
    for binary in sorted(bundle.rglob("*")):
        if binary.is_symlink() or not binary.is_file():
            continue
        with binary.open("rb") as source:
            if source.read(4) not in MACHO_MAGICS:
                continue
        removed += _normalize_binary_rpaths(binary, bundle, executable)
    print(
        f"Normalized {removed} external Mach-O runtime search paths",
        flush=True,
    )


def _verify_release_signatures(bundle: Path, helper: Path) -> dict[str, bool]:
    """
    Verify signatures, entitlements and hardened runtime flags.

    :param bundle: Resolved signed application bundle.
    :type bundle: pathlib.Path
    :param helper: Separately signed privileged helper.
    :type helper: pathlib.Path
    :return: Verified application entitlements.
    :rtype: dict[str, bool]
    :raises RuntimeError: The entitlements or signature flags fail.
    """

    run(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)],
        bundle.parent,
        quiet=True,
    )
    run(
        ["/usr/bin/codesign", "--verify", "--strict", str(helper)],
        helper.parent,
    )
    entitlements = run(
        [
            "/usr/bin/codesign",
            "-d",
            "--entitlements",
            "-",
            "--xml",
            str(bundle),
        ],
        bundle.parent,
        quiet=True,
    )
    expected = {
        "com.apple.security.cs.disable-library-validation": True,
        "com.apple.security.device.camera": True,
        "com.apple.security.personal-information.location": True,
    }
    if plistlib.loads(entitlements.encode()) != expected:
        raise RuntimeError("Unexpected application entitlements")
    for target in (bundle, helper):
        signature = run(
            ["/usr/bin/codesign", "-d", "--verbose=4", str(target)],
            target.parent,
            capture_stderr=True,
            quiet=True,
        )
        required = {"runtime", "hard", "kill"}
        if target == helper:
            required |= {"restrict", "library-validation"}
        flags = re.search(r"flags=0x[0-9a-f]+\(([^)]+)\)", signature)
        if flags is None or not required.issubset(flags[1].split(",")):
            raise RuntimeError(
                f"Missing hardened signature flags: {target.name}"
            )
        if "Signature=adhoc" in signature:
            raise RuntimeError(f"Ad-hoc release signature: {target.name}")
    return expected


def _release_binaries(bundle: Path, helper: Path) -> list[Path]:
    """
    Collect Mach-O objects while checking bundle filesystem boundaries.

    :param bundle: Resolved application bundle.
    :type bundle: pathlib.Path
    :param helper: Separately signed privileged helper.
    :type helper: pathlib.Path
    :return: Helper followed by bundle Mach-O objects.
    :rtype: list[pathlib.Path]
    :raises RuntimeError: A symlink or permission boundary fails.
    """

    binaries = [helper]
    for path in sorted(bundle.rglob("*")):
        if path.is_symlink():
            if not path.resolve(strict=True).is_relative_to(bundle):
                raise RuntimeError(f"External bundle symlink: {path.name}")
            continue
        mode = path.stat().st_mode
        if mode & (stat.S_ISUID | stat.S_ISGID | stat.S_IWGRP | stat.S_IWOTH):
            raise RuntimeError(f"Unsafe bundle permissions: {path.name}")
        if path.is_file():
            with path.open("rb") as source:
                if source.read(4) in MACHO_MAGICS:
                    binaries.append(path)
    return binaries


def _inspect_binary(
    binary: Path,
    bundle: Path,
    helper: Path,
    executable: Path,
    machine: str,
    findings: list[str],
) -> dict[str, object]:
    """
    Inspect one Mach-O object and record advisory search-path findings.

    :param binary: Object to inspect.
    :type binary: pathlib.Path
    :param bundle: Resolved application bundle.
    :type bundle: pathlib.Path
    :param helper: Separately signed privileged helper.
    :type helper: pathlib.Path
    :param executable: Main application executable.
    :type executable: pathlib.Path
    :param machine: Required release architecture.
    :type machine: str
    :param findings: Accumulated advisory findings.
    :type findings: list[str]
    :return: Inspection evidence for the object.
    :rtype: dict[str, object]
    :raises RuntimeError: Architecture or dependency checks fail.
    """

    architectures = run(
        ["/usr/bin/lipo", "-archs", str(binary)],
        binary.parent,
        quiet=True,
    ).split()
    if machine not in architectures or (
        binary in (helper, executable) and architectures != [machine]
    ):
        raise RuntimeError(f"Unexpected Mach-O architecture: {binary.name}")
    dependencies, search_paths = macho_references(binary)
    for value in dependencies:
        _local_link(value, bundle, binary, executable)
    for value in search_paths:
        try:
            _local_link(value, bundle, binary, executable)
        except RuntimeError as error:
            finding = str(error)
            findings.append(finding)
            print(f"WARNING: external runtime search path: {finding}")
    return {
        "path": (
            binary.relative_to(bundle).as_posix()
            if binary.is_relative_to(bundle)
            else helper.name
        ),
        "architectures": architectures,
        "dependencies": dependencies,
        "rpaths": search_paths,
    }


def inspect_release(
    bundle: Path, helper: Path, machine: str, report: Path
) -> None:
    """
    Inspect signed objects without starting or installing the app.

    :param bundle: Finished signed application bundle.
    :type bundle: pathlib.Path
    :param helper: Separately signed privileged helper.
    :type helper: pathlib.Path
    :param machine: Required release architecture.
    :type machine: str
    :param report: Destination for verified inspection evidence.
    :type report: pathlib.Path
    :return: None.
    :rtype: None
    :raises RuntimeError: A signature, architecture or boundary fails.
    """

    bundle = bundle.resolve(strict=True)
    executable = _bundle_executable(bundle)
    expected = _verify_release_signatures(bundle, helper)
    objects: list[dict[str, object]] = []
    findings: list[str] = []
    binaries = _release_binaries(bundle, helper)
    for binary in binaries:
        objects.append(
            _inspect_binary(
                binary, bundle, helper, executable, machine, findings
            )
        )
    report.write_text(
        json.dumps(
            {
                "architecture": machine,
                "signature_verified": True,
                "entitlements": expected,
                "findings": findings,
                "objects": objects,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"Inspected {len(objects)} Mach-O objects; "
        f"{len(findings)} advisory runtime search-path findings",
        flush=True,
    )


def _copy_runtime_metadata(
    package: Distribution, name: str, snapshot: Path
) -> None:
    """
    Copy one installed distribution's metadata into the inventory.

    :param package: Installed distribution to copy.
    :type package: importlib.metadata.Distribution
    :param name: Canonical package name.
    :type name: str
    :param snapshot: Inventory directory.
    :type snapshot: pathlib.Path
    :return: None.
    :rtype: None
    :raises RuntimeError: Package metadata is unavailable.
    """

    metadata = next(
        (
            file
            for file in package.files or ()
            if file.name == "METADATA"
            and file.parent.name.endswith(".dist-info")
        ),
        None,
    )
    if metadata is None:
        raise RuntimeError(f"Missing SBOM package metadata: {name}")
    source = Path(str(package.locate_file(metadata))).parent
    shutil.copytree(source, snapshot / source.name)


def _marker_applies(
    requirement: Requirement, parent_extras: frozenset[str]
) -> bool:
    """
    Evaluate a requirement marker for each active parent extra.

    :param requirement: Dependency requirement to evaluate.
    :type requirement: packaging.requirements.Requirement
    :param parent_extras: Extras requested on the parent package.
    :type parent_extras: frozenset[str]
    :return: Whether the dependency applies.
    :rtype: bool
    """

    return requirement.marker is None or any(
        requirement.marker.evaluate({"extra": extra})
        for extra in parent_extras | {""}
    )


def _runtime_requirements(
    root: Path,
) -> list[tuple[Requirement, frozenset[str]]]:
    """
    Read initial runtime requirements without comments or blank lines.

    :param root: Application source root.
    :type root: pathlib.Path
    :return: Requirements paired with empty parent extras.
    :rtype: list[tuple[Requirement, frozenset[str]]]
    """

    return [
        (Requirement(line), frozenset())
        for line in (root / "requirements.txt").read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def _runtime_metadata(root: Path, snapshot: Path) -> None:
    """
    Copy runtime dependency metadata, excluding build-only tools.

    :param root: Application source root with runtime requirements.
    :type root: pathlib.Path
    :param snapshot: Empty inventory directory.
    :type snapshot: pathlib.Path
    :return: None.
    :rtype: None
    :raises RuntimeError: Installed package metadata is unavailable.
    """

    pending = _runtime_requirements(root)
    visited: set[tuple[str, frozenset[str]]] = set()
    copied: set[str] = set()
    while pending:
        requirement, parent_extras = pending.pop()
        if not _marker_applies(requirement, parent_extras):
            continue
        name = canonicalize_name(requirement.name)
        extras = frozenset(requirement.extras)
        if (name, extras) in visited:
            continue
        visited.add((name, extras))
        package = distribution(name)
        if package.version not in requirement.specifier:
            raise RuntimeError(f"Incompatible SBOM runtime dependency: {name}")
        if name not in copied:
            _copy_runtime_metadata(package, name, snapshot)
            copied.add(name)
        pending.extend(
            (Requirement(dependency), extras)
            for dependency in package.requires or ()
        )


def write_sboms(
    root: Path,
    helper_root: Path,
    bundle: Path,
    output: Path,
    machine: str,
    version: str,
) -> None:
    """
    Inventory runtime build inputs and detectable app components.

    :param root: App source root and installed runtime environment.
    :type root: pathlib.Path
    :param helper_root: Helper root containing Cargo.lock.
    :type helper_root: pathlib.Path
    :param bundle: Finished signed bundle.
    :type bundle: pathlib.Path
    :param output: Architecture-specific release directory.
    :type output: pathlib.Path
    :param machine: Architecture of the active build environment.
    :type machine: str
    :param version: Release version.
    :type version: str
    :return: None.
    :rtype: None
    :raises RuntimeError: Syft is missing or emits an invalid inventory.
    """

    if shutil.which("syft") is None:
        raise RuntimeError("Missing analysis tool: syft")
    with tempfile.TemporaryDirectory(prefix="swiftguard-sbom-") as directory:
        inputs = Path(directory)
        _runtime_metadata(root, inputs)
        shutil.copy2(helper_root / "Cargo.lock", inputs / "Cargo.lock")
        for label, source in (("inputs", inputs), ("app", bundle)):
            destination = output / f"sbom-{label}-{machine}.cdx.json"
            run(
                [
                    "syft",
                    "scan",
                    f"dir:{source}",
                    "--config",
                    str(root / "scripts/analysis/syft.yml"),
                    "--source-name",
                    f"swiftGuard-{label}-{machine}",
                    "--source-version",
                    version,
                    "--output",
                    f"cyclonedx-json={destination}",
                    "--quiet",
                ],
                root,
                overrides={
                    "SYFT_CHECK_FOR_APP_UPDATE": "false",
                    "SYFT_ENRICH": "",
                    "SYFT_PYTHON_SEARCH_REMOTE_LICENSES": "false",
                },
            )
            inventory = json.loads(destination.read_text())
            if inventory.get("bomFormat") != "CycloneDX" or (
                label == "inputs" and not inventory.get("components")
            ):
                raise RuntimeError("Invalid or empty Syft input inventory")
