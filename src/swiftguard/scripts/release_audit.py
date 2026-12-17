#!/usr/bin/env python3

"""
scripts/release_audit.py: Inspect uninstalled release artifacts.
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
import re
import shutil
import stat
import sys
import tempfile
import xml.etree.ElementTree as ET
from importlib.metadata import Distribution, distribution
from pathlib import Path
from time import monotonic
from urllib.parse import quote

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from scripts.build_common import MACHO_MAGICS, run
from scripts.scanner_reports import (
    JSONObject,
    JSONValue,
    json_array,
    json_object,
    json_string,
)

# Half of the helper's peer verification budget; the helper repeats this
# nested signature check for every connection and request.
PEER_VERIFICATION_LIMIT_SECONDS = 4.0


def _local_link(
    value: str,
    bundle: Path,
    binary: Path,
    executable: Path,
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
    :raises TypeError: The property list is not a dictionary.
    """

    info: object = plistlib.loads(
        (bundle / "Contents/Info.plist").read_bytes()
    )
    if not isinstance(info, dict):
        raise TypeError("Invalid application Info.plist")
    name: object = info.get("CFBundleExecutable")
    if not isinstance(name, str) or not name:
        raise RuntimeError("Missing application executable name")
    executable = (bundle / "Contents/MacOS" / name).resolve()
    if not executable.is_relative_to(bundle):
        raise RuntimeError("Application executable escapes the bundle")
    return executable


def _external_rpaths(
    paths: list[str],
    bundle: Path,
    binary: Path,
    executable: Path,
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
    paths: list[str],
    external: list[str],
    binary: Path,
    executable: Path,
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
    binary: Path,
    bundle: Path,
    executable: Path,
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


def code_directory_hashes(binary: Path) -> set[str]:
    """
    Collect the CodeDirectory hashes of every architecture slice.

    :param binary: Signed Mach-O object.
    :type binary: pathlib.Path
    :return: Lowercase 20-byte CodeDirectory hashes.
    :rtype: set[str]
    :raises RuntimeError: A slice has no code signature.
    """

    hashes: set[str] = set()
    for architecture in run(
        ["/usr/bin/lipo", "-archs", str(binary)], binary.parent, quiet=True
    ).split():
        signature = run(
            [
                "/usr/bin/codesign",
                "-d",
                "--verbose=4",
                "--arch",
                architecture,
                str(binary),
            ],
            binary.parent,
            capture_stderr=True,
            quiet=True,
        )
        candidates = re.findall(
            r"^CandidateCDHash \w+=([0-9a-f]{40})$", signature, re.MULTILINE
        )
        if not candidates:
            raise RuntimeError(f"Unsigned Mach-O slice: {binary.name}")
        hashes.update(candidates)
    return hashes


def library_constraint(bundle: Path) -> dict[str, object]:
    """
    Allow the app to load only its own signed code and system libraries.

    macOS always permits operating system libraries. Call after nested
    code is signed; the main executable is never loaded as a library.

    :param bundle: Application bundle with signed nested code.
    :type bundle: pathlib.Path
    :return: Library load constraint for ``codesign``.
    :rtype: dict[str, object]
    """

    bundle = bundle.resolve(strict=True)
    executable = _bundle_executable(bundle)
    hashes: set[str] = set()
    for binary in sorted(bundle.rglob("*")):
        if binary.is_symlink() or not binary.is_file() or binary == executable:
            continue
        with binary.open("rb") as source:
            if source.read(4) not in MACHO_MAGICS:
                continue
        hashes |= code_directory_hashes(binary)
    return {
        "cdhash": {"$in": [bytes.fromhex(value) for value in sorted(hashes)]}
    }


def _constraint_slot(target: Path) -> str:
    """
    Read the signed library constraint hash from the special slots.

    :param target: Signed code object.
    :type target: pathlib.Path
    :return: Hash of the embedded library load constraint.
    :rtype: str
    :raises RuntimeError: The signature has no library load constraint.
    """

    signature = run(
        ["/usr/bin/codesign", "-d", "--verbose=6", str(target)],
        target.parent,
        capture_stderr=True,
        quiet=True,
    )
    slots = [
        match.group(1)
        for match in re.finditer(
            r"^\s*-11=([0-9a-f]{64})$", signature, re.MULTILINE
        )
    ]
    if len(slots) != 1 or not slots[0].strip("0"):
        raise RuntimeError(f"Missing library load constraint: {target.name}")
    return slots[0]


def _verify_library_constraint(bundle: Path) -> None:
    """
    Require the signed load allowlist to match the bundle's native code.

    A scratch ad-hoc signature encodes the expected constraint because
    ``codesign`` cannot print an embedded one.

    :param bundle: Resolved signed application bundle.
    :type bundle: pathlib.Path
    :return: None.
    :rtype: None
    :raises RuntimeError: The constraint is missing or stale.
    """

    with tempfile.TemporaryDirectory() as directory:
        constraint = Path(directory) / "library-constraint.plist"
        constraint.write_bytes(plistlib.dumps(library_constraint(bundle)))
        probe = Path(directory) / "probe"
        shutil.copyfile("/usr/bin/true", probe)
        run(
            [
                "/usr/bin/codesign",
                "--force",
                "--sign",
                "-",
                "--library-constraint",
                str(constraint),
                str(probe),
            ],
            probe.parent,
            quiet=True,
        )
        expected = _constraint_slot(probe)
    if _constraint_slot(bundle) != expected:
        raise RuntimeError("Library load constraint does not match bundle")


def _verify_release_signatures(
    bundle: Path,
    helper: Path,
) -> dict[str, bool]:
    """
    Verify signatures, entitlements, runtime flags and load constraint.

    :param bundle: Resolved signed application bundle.
    :type bundle: pathlib.Path
    :param helper: Separately signed privileged helper.
    :type helper: pathlib.Path
    :return: Verified application entitlements.
    :rtype: dict[str, bool]
    :raises RuntimeError: The entitlements or signature flags fail, or
        nested verification is too slow for the helper's peer budget.
    """

    started = monotonic()
    run(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)],
        bundle.parent,
        quiet=True,
    )
    elapsed = monotonic() - started
    print(f"Nested signature verification took {elapsed:.2f} s")
    if elapsed > PEER_VERIFICATION_LIMIT_SECONDS:
        raise RuntimeError(
            f"Nested signature verification took {elapsed:.2f} s; the "
            f"helper peer budget allows {PEER_VERIFICATION_LIMIT_SECONDS} s"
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
    _verify_library_constraint(bundle)
    return expected


def _release_binaries(
    bundle: Path,
    helper: Path,
) -> list[Path]:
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
    bundle: Path,
    helper: Path,
    machine: str,
    report: Path,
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
    package: Distribution,
    name: str,
    snapshot: Path,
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
    requirement: Requirement,
    parent_extras: frozenset[str],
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


def _runtime_metadata(
    root: Path,
    snapshot: Path,
) -> None:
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


def _bundled_distributions(
    report: ET.Element,
    snapshot: Path,
) -> None:
    """
    Copy metadata of the Python distributions compiled into the app.

    :param report: Nuitka compilation report.
    :type report: xml.etree.ElementTree.Element
    :param snapshot: Empty inventory directory.
    :type snapshot: pathlib.Path
    :return: None.
    :rtype: None
    :raises RuntimeError: The report lists no distributions, or a
        reported version differs from the installed metadata.
    """

    entries = report.findall("distributions/distribution")
    if not entries:
        raise RuntimeError("Missing compiled distribution report")
    for entry in entries:
        name = canonicalize_name(entry.get("name", ""))
        package = distribution(name)
        if package.version != entry.get("version"):
            raise RuntimeError(f"Mismatched SBOM distribution: {name}")
        _copy_runtime_metadata(package, name, snapshot)


def _generic_component(
    name: str,
    version: str | None,
) -> dict[str, str]:
    """
    Describe a native component without an ecosystem package URL.

    :param name: Component name.
    :type name: str
    :param version: Component version, or None when unknown.
    :type version: str or None
    :return: CycloneDX library component.
    :rtype: dict[str, str]
    """

    component = {"type": "library", "name": name}
    purl = f"pkg:generic/{quote(name, safe='')}"
    if version:
        component["version"] = version
        purl += f"@{quote(version, safe='')}"
    return {"bom-ref": purl, **component, "purl": purl}


def _native_components(report: ET.Element) -> list[dict[str, str]]:
    """
    List the Python runtime and native libraries outside packages.

    Homebrew libraries are named by formula and version, others by file
    name. Libraries inside the compiling runtime belong to its entry.

    :param report: Nuitka compilation report.
    :type report: xml.etree.ElementTree.Element
    :return: Generic CycloneDX components.
    :rtype: list[dict[str, str]]
    :raises RuntimeError: The report lacks the Python runtime version.
    """

    python = report.find("python")
    version = None if python is None else python.get("python_version")
    if not version:
        raise RuntimeError("Missing compiled Python runtime report")
    components = [_generic_component("python", version)]
    runtime = Path(sys.base_prefix).resolve()
    for library in report.iter("included_dll"):
        source = library.get("source_path", "")
        if library.get("ignored") != "no" or not source.startswith("/"):
            continue
        path = Path(source).resolve()
        if path.is_relative_to(runtime):
            continue
        cellar = re.search(r"/Cellar/([^/]+)/([^/]+)/", path.as_posix())
        components.append(
            _generic_component(cellar[1], cellar[2])
            if cellar
            else _generic_component(path.name, None)
        )
    return components


def _binary_components(
    root: Path,
    bundle: Path,
    destination: Path,
) -> tuple[list[dict[str, str]], list[JSONObject]]:
    """
    Detect versioned native binaries with Syft's classifiers.

    :param root: App source root containing the Syft configuration.
    :type root: pathlib.Path
    :param bundle: Finished signed bundle.
    :type bundle: pathlib.Path
    :param destination: Temporary Syft inventory path.
    :type destination: pathlib.Path
    :return: Package components and Syft tool entries.
    :rtype: tuple[list[dict[str, str]], list[JSONObject]]
    :raises RuntimeError: Syft emits an invalid inventory.
    """

    run(
        [
            "syft",
            "scan",
            f"dir:{bundle}",
            "--config",
            str(root / "scripts/analysis/syft.yml"),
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
    inventory = json_object(json.loads(destination.read_text()))
    if inventory.get("bomFormat") != "CycloneDX":
        raise RuntimeError("Invalid Syft app inventory")
    components: list[dict[str, str]] = []
    for value in json_array(inventory.get("components", [])):
        component = json_object(value)
        kind = json_string(component["type"])
        purl = component.get("purl")
        if kind == "file" or purl is None:
            continue
        package = json_string(purl)
        if not package:
            continue
        entry = {
            "bom-ref": package,
            "purl": package,
            "type": kind,
            "name": json_string(component["name"]),
        }
        if "version" in component:
            entry["version"] = json_string(component["version"])
        components.append(entry)
    metadata = json_object(inventory["metadata"])
    tools = json_object(metadata["tools"])
    return components, [
        json_object(tool) for tool in json_array(tools["components"])
    ]


def _trivy_inventory(
    root: Path,
    source: Path,
    output: Path,
) -> JSONObject:
    """
    Inventory installed Python metadata and Cargo lockfiles with Trivy.

    :param root: Working directory for the scanner.
    :type root: pathlib.Path
    :param source: Staged metadata directory.
    :type source: pathlib.Path
    :param output: Temporary inventory path.
    :type output: pathlib.Path
    :return: Decoded CycloneDX inventory.
    :rtype: JSONObject
    :raises RuntimeError: Trivy emits an invalid or empty inventory.
    """

    run(
        [
            "trivy",
            "rootfs",
            "--format",
            "cyclonedx",
            "--output",
            str(output),
            "--skip-version-check",
            "--disable-telemetry",
            "--quiet",
            str(source),
        ],
        root,
        quiet=True,
    )
    inventory = json_object(json.loads(output.read_text()))
    if inventory.get("bomFormat") != "CycloneDX" or not inventory.get(
        "components"
    ):
        raise RuntimeError("Invalid or empty Trivy inventory")
    for value in json_array(inventory["components"]):
        component = json_object(value)
        if "purl" in component:
            json_string(component["purl"])
    return inventory


def _extend_inventory(
    inventory: JSONObject,
    components: list[dict[str, str]],
    tools: list[JSONObject],
) -> None:
    """
    Attach additional components to the inventory's root component.

    :param inventory: Decoded Trivy inventory to modify.
    :type inventory: JSONObject
    :param components: Components to add once per package URL.
    :type components: list[dict[str, str]]
    :param tools: Additional generating tools.
    :type tools: list[JSONObject]
    :return: None.
    :rtype: None
    :raises RuntimeError: The inventory has no root dependency entry.
    """

    metadata = json_object(inventory["metadata"])
    reference = json_string(json_object(metadata["component"])["bom-ref"])
    dependencies = json_array(inventory.setdefault("dependencies", []))
    graph: list[JSONValue] | None = None
    for value in dependencies:
        entry = json_object(value)
        dependency = json_string(entry["ref"])
        targets = json_array(entry.get("dependsOn", []))
        for target in targets:
            json_string(target)
        if dependency == reference:
            entry["dependsOn"] = targets
            graph = targets
    if graph is None:
        raise RuntimeError("Missing Trivy inventory root")
    tool_entries = json_array(json_object(metadata["tools"])["components"])
    for tool in tool_entries:
        json_object(tool)
    tool_entries.extend(tools)
    packages = json_array(inventory["components"])
    present = {
        json_string(json_object(component)["purl"])
        for component in packages
        if "purl" in json_object(component)
    }
    for component in components:
        if component["purl"] in present:
            continue
        present.add(component["purl"])
        packages.append(dict(component))
        dependencies.append({"ref": component["bom-ref"], "dependsOn": []})
        graph.append(component["bom-ref"])


def write_sboms(
    root: Path,
    helper_root: Path,
    bundle: Path,
    output: Path,
    machine: str,
    version: str,
) -> Path:
    """
    Inventory runtime build inputs and the compiled app's components.

    Trivy generates both inventories, so its own scans evaluate them.
    The app inventory takes Python distributions from the Nuitka report
    beside the bundle and adds Syft-detected binaries, the Python
    runtime and other native libraries as generic components.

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
    :return: Path of the app inventory.
    :rtype: pathlib.Path
    :raises RuntimeError: A tool is missing or an inventory is invalid.
    """

    for tool in ("trivy", "syft"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"Missing analysis tool: {tool}")
    report = ET.parse(  # noqa: S314 -- Build-generated report only.
        bundle.with_name("compilation-report.xml")
    ).getroot()
    with tempfile.TemporaryDirectory(prefix="swiftguard-sbom-") as directory:
        base = Path(directory)
        inputs, app = base / "inputs", base / "app"
        inputs.mkdir()
        app.mkdir()
        _runtime_metadata(root, inputs)
        shutil.copy2(helper_root / "Cargo.lock", inputs / "Cargo.lock")
        _bundled_distributions(report, app)
        binaries, tools = _binary_components(
            root, bundle, base / "syft.cdx.json"
        )
        for label, source, components, sources in (
            ("inputs", inputs, [], []),
            ("app", app, binaries + _native_components(report), tools),
        ):
            inventory = _trivy_inventory(root, source, base / "trivy.json")
            metadata = json_object(inventory["metadata"])
            json_object(metadata["component"]).update(
                name=f"swiftGuard-{label}-{machine}", version=version
            )
            _extend_inventory(inventory, components, sources)
            destination = output / f"sbom-{label}-{machine}.cdx.json"
            destination.write_text(json.dumps(inventory, indent=2) + "\n")
    return output / f"sbom-app-{machine}.cdx.json"
