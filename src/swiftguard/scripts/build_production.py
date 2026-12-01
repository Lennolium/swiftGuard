#!/usr/bin/env python3

"""
scripts/build_production.py: Build pinned, signed macOS artifacts.

Run as the developer, never root. This script builds and packages all
artifacts; it does not install them. Open the PKG and authorize
installation as an administrator. The installer updates CDHash pins
automatically as part of that installation.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import argparse
import configparser
import csv
import hashlib
import io
import json
import os
import platform
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

from scripts import build_common, release_tests
from scripts.build_common import MACHO_MAGICS, highlight
from scripts.code_signing import APP_PROFILE, signing_identity
from scripts.release_metadata import (
    BUILD_PATTERN,
    VERSION_PATTERN,
    ReleaseMetadata,
    prepare_metadata,
    read_metadata,
    verify_metadata_headers,
)
from scripts.scanner_reports import finding_array, json_findings

ROOT = Path(__file__).resolve().parents[1]
IDENTIFIER = "dev.lennolium.swiftguard"
HELPER_PATH = "/Library/PrivilegedHelperTools/swiftGuardhelper"
SIGN_OPTIONS = "runtime,hard,kill,restrict,library"
DEFAULT_GPG_KEY = "F452A2521A91043CA02D4C065BE3C31EF9DFCEA7"


def run(
    command: list[str],
    cwd: Path,
    *,
    overrides: dict[str, str] | None = None,
    stream: bool = False,
    capture_stderr: bool = False,
    quiet: bool = False,
    passthrough: bool = False,
) -> str:
    """
    Execute a checked command without inheriting Python/DYLD overrides.

    :param command: Argument vector, never a shell expression.
    :type command: list[str]
    :param cwd: Explicit working directory.
    :type cwd: pathlib.Path
    :param overrides: Explicit child-only environment overrides.
    :type overrides: dict[str, str] or None
    :param stream: Inherit stdout instead of capturing it.
    :type stream: bool
    :param capture_stderr: Include tool diagnostics in returned output.
    :type capture_stderr: bool
    :param quiet: Hide successful metadata commands, never failures.
    :type quiet: bool
    :param passthrough: Show nested build progress.
    :type passthrough: bool
    :return: Captured stdout, or an empty string when streaming.
    :rtype: str
    """

    return build_common.run(
        command,
        cwd,
        overrides=overrides,
        stream=stream,
        capture_stderr=capture_stderr,
        quiet=quiet,
        passthrough=passthrough,
        root=ROOT,
    )


def progress(
    architecture: str, message: str, *, complete: bool = False
) -> None:
    """
    Print a build milestone before starting work on it.

    :param architecture: Architecture whose build is reporting progress.
    :type architecture: str
    :param message: Description of the next phase or completed build.
    :type message: str
    :param complete: Whether this milestone confirms completion.
    :type complete: bool
    :return: None.
    :rtype: None
    """

    line = highlight(
        f"==> [{architecture}] {message}", 32 if complete else 36, sys.stdout
    )
    print(f"\n{line}", flush=True)


def stage_sources(root: Path, stage: Path, helper_cdhash: str) -> None:
    """
    Copy only application sources and explicitly compiled resources.

    :param root: Source project root.
    :type root: pathlib.Path
    :param stage: New isolated source directory.
    :type stage: pathlib.Path
    :param helper_cdhash: Exact signed helper build identity.
    :type helper_cdhash: str
    :return: None.
    :rtype: None
    """

    if re.fullmatch(r"[a-f0-9]{40}", helper_cdhash) is None:
        raise ValueError("Invalid helper CDHash")
    stage.mkdir(mode=0o700)
    for directory in (
        "core",
        "presentation",
        "development",
        "resources",
        "scripts",
    ):
        source = root / directory
        for candidate in source.rglob("*"):
            if candidate.is_symlink():
                raise ValueError(f"Symlink in source tree: {candidate}")
        shutil.copytree(
            source,
            stage / directory,
            ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", ".DS_Store", "resources_rc.py"
            ),
        )
    if (root / "ui.py").is_symlink():
        raise ValueError("Symlink in source file: ui.py")
    shutil.copy2(root / "ui.py", stage / "ui.py")
    for name in ("ACKNOWLEDGEMENTS.md", "LICENSE"):
        source = root.parent.parent / name
        if source.is_symlink():
            raise ValueError(f"Symlink in source file: {name}")
        shutil.copy2(source, stage / name)
    shutil.copy2(root / "main.py", stage / "swiftGuard.py")
    (stage / "core/platform/_production_identity.py").write_text(
        '"""Generated production identity; compiled into this app."""\n'
        "PRODUCTION = True\n"
        f"HELPER_CDHASH = {helper_cdhash!r}\n"
        f"HELPER_PATH = {HELPER_PATH!r}\n",
        encoding="utf-8",
    )


def deployment_spec(
    stage: Path, output: Path, metadata: ReleaseMetadata | None = None
) -> Path:
    """
    Write an explicit standalone, isolated pyside6-deploy configuration.

    :param stage: Isolated application sources.
    :type stage: pathlib.Path
    :param output: New artifact directory.
    :type output: pathlib.Path
    :param metadata: Shared release identity, read centrally if omitted.
    :type metadata: ReleaseMetadata or None
    :return: Written deployment spec.
    :rtype: pathlib.Path
    """

    from scripts.build_branding import build_icons

    metadata = metadata or read_metadata(ROOT)
    app_icon = build_icons(stage / "build-branding")
    config = configparser.ConfigParser(interpolation=None)
    config.read_dict(
        {
            "app": {
                "title": "swiftGuard",
                "project_dir": str(stage),
                "input_file": str(stage / "swiftGuard.py"),
                "exec_directory": str(output),
                "project_file": "",
                "icon": str(app_icon),
            },
            "python": {"packages": "Nuitka==4.3.5"},
            "qt": {
                "qml_files": "",
                "excluded_qml_plugins": "",
                "modules": "Core,Gui,Widgets,Network,Svg,Multimedia",
                "plugins": (
                    "platforms,styles,imageformats,iconengines,multimedia"
                ),
            },
            "nuitka": {
                "mode": "standalone",
                "macos.permissions": "",
                "extra_args": shlex.join(
                    [
                        "--python-flag=isolated",
                        "--python-flag=no_site",
                        "--python-flag=safe_path",
                        "--noinclude-qt-translations",
                        "--macos-app-name=swiftGuard",
                        "--macos-signed-app-name=" + IDENTIFIER,
                        "--macos-app-mode=ui-element",
                        "--macos-app-version=" + metadata.version,
                        "--macos-app-macos-min-version=14.0",
                        "--assume-yes-for-downloads",
                        "--include-package=AppKit",
                        "--include-package=Foundation",
                        "--include-package=Security",
                        "--include-package=LocalAuthentication",
                        "--include-package=keyring.backends",
                        "--include-module=core.platform._production_identity",
                        "--report=" + str(output / "compilation-report.xml"),
                    ]
                ),
            },
        }
    )
    path = stage / "pysidedeploy.spec"
    with path.open("w", encoding="utf-8") as stream:
        config.write(stream)
    return path


def code_hash(path: Path) -> str:
    """
    Extract the native signature CDHash, rejecting ambiguous output.

    :param path: Signed code object.
    :type path: pathlib.Path
    :return: Lowercase 20-byte CodeDirectory hash.
    :rtype: str
    """

    result = subprocess.run(  # noqa: S603 -- Fixed codesign; artifact path.
        ["/usr/bin/codesign", "-d", "--verbose=4", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    matches = re.findall(
        r"^CDHash=([a-fA-F0-9]{40})$", result.stderr, re.MULTILINE
    )
    if len(matches) != 1:
        raise RuntimeError(f"No unique CDHash: {path.name}")
    return matches[0].lower()


def sign(path: Path, *, app: bool = False) -> None:
    """
    Sign using the dedicated identity and required runtime flags.

    :param path: Code object to sign.
    :type path: pathlib.Path
    :param app: Whether this is the final Python/Qt app bundle.
    :type app: bool
    :return: None.
    :rtype: None
    """

    arguments = [
        "/usr/bin/codesign",
        "--force",
        "--sign",
        signing_identity(),
        "--options",
        "runtime,hard,kill" if app else SIGN_OPTIONS,
        "--timestamp=none",
    ]
    if app:
        arguments.extend(
            ["--entitlements", str(ROOT / "deployment/app.entitlements")]
        )
    run([*arguments, str(path)], path.parent)


def prepare_bundle(
    bundle: Path, metadata: ReleaseMetadata | None = None
) -> None:
    """
    Finalize privacy metadata and sign every code object inside out.

    Reject symlinks escaping the bundle; preserve framework-local links.

    :param bundle: Freshly compiled standalone app.
    :type bundle: pathlib.Path
    :param metadata: Shared release identity, read centrally if omitted.
    :type metadata: ReleaseMetadata or None
    :return: None.
    :rtype: None
    """

    metadata = metadata or read_metadata(ROOT)
    info_path = bundle / "Contents/Info.plist"
    from scripts.build_branding import build_icons

    app_icon = build_icons(bundle / "Contents/Resources")
    (bundle / "Contents/Resources/pyside_icon.icns").unlink(missing_ok=True)
    info = plistlib.loads(info_path.read_bytes())
    info.update(
        CFBundleIdentifier=IDENTIFIER,
        CFBundleName="swiftGuard",
        CFBundleDisplayName="swiftGuard",
        NSHumanReadableCopyright=(
            "Copyright (c) Lennart Haack. "
            "Licensed under the GNU General Public License v3.0 (GPLv3)."
        ),
        CFBundleVersion=metadata.build,
        CFBundleShortVersionString=metadata.version,
        LSMinimumSystemVersion="14.0",
        CFBundleIconFile=app_icon.name,
        LSUIElement=True,
        NSHighResolutionCapable=True,
        NSCameraUsageDescription=(
            "swiftGuard captures an optional alarm photo "
            "after the defuse countdown expires."
        ),
        NSLocationUsageDescription=(
            "swiftGuard needs location permission to identify the connected "
            "Wi-Fi network. No geographic location is recorded."
        ),
    )
    info["NSLocationWhenInUseUsageDescription"] = info[
        "NSLocationUsageDescription"
    ]
    info_path.write_bytes(plistlib.dumps(info))
    for language, camera, location in (
        (
            "en",
            info["NSCameraUsageDescription"],
            info["NSLocationUsageDescription"],
        ),
        (
            "de",
            (
                "swiftGuard nimmt nach Ablauf der Entschaerfungsfrist "
                "optional ein Alarmfoto auf."
            ),
            (
                "swiftGuard benoetigt Standortzugriff, um das verbundene WLAN "
                "zu erkennen. Geografische Standortdaten werden nicht erfasst."
            ),
        ),
    ):
        localized = bundle / f"Contents/Resources/{language}.lproj"
        localized.mkdir(parents=True, exist_ok=True)
        (localized / "InfoPlist.strings").write_text(
            f'"NSCameraUsageDescription" = {json.dumps(camera)};\n'
            f'"NSLocationUsageDescription" = {json.dumps(location)};\n'
            f'"NSLocationWhenInUseUsageDescription" = '
            f"{json.dumps(location)};\n",
            encoding="utf-8",
        )
    from scripts.release_audit import normalize_bundle_rpaths

    normalize_bundle_rpaths(bundle)
    objects: set[Path] = set()
    for child in bundle.rglob("*"):
        if child.is_symlink():
            if not child.resolve(strict=True).is_relative_to(bundle.resolve()):
                raise RuntimeError(f"External bundle symlink: {child}")
            continue
        if child.is_dir():
            if child.suffix in (".framework", ".app", ".xpc", ".bundle"):
                objects.add(child)
            continue
        with child.open("rb") as stream:
            if stream.read(4) in MACHO_MAGICS:
                objects.add(child)
    for child in sorted(objects, key=lambda p: len(p.parts), reverse=True):
        sign(child)
    sign(bundle, app=True)
    run(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)],
        bundle.parent,
    )


def build_maintenance(bundle: Path, work: Path) -> None:
    """
    Compile the fixed-operation native tool before bundle signing.

    :param bundle: Freshly compiled standalone app.
    :type bundle: pathlib.Path
    :param work: Isolated release work directory.
    :type work: pathlib.Path
    :return: None.
    :rtype: None
    """

    installer = (ROOT / "deployment/pkg/Install.swift").read_text("utf-8")
    marker = "\ndo {\n    let arguments = Array(CommandLine.arguments"
    if installer.count(marker) != 1:
        raise RuntimeError("Cannot isolate native installer safety helpers")
    source = work / "Maintenance.swift"
    source.write_text(
        installer.split(marker)[0]
        + "\n"
        + (ROOT / "deployment/Maintenance.swift").read_text("utf-8"),
        encoding="utf-8",
    )
    target = bundle / "Contents/Resources/swiftguard-maintenance"
    target.parent.mkdir(parents=True, exist_ok=True)
    run(
        [
            "/usr/bin/xcrun",
            "swiftc",
            "-O",
            "-target",
            platform.machine() + "-apple-macosx14.0",
            str(source),
            "-o",
            str(target),
        ],
        work,
    )
    run([str(target), "--check"], work)


def release_checksums(package: Path, key: str) -> None:
    """
    Sign final PKG checksums, then verify the signature.

    :param package: Final, immutable package to distribute.
    :type package: pathlib.Path
    :param key: Full signing-key fingerprint.
    :type key: str
    :return: None.
    :rtype: None
    """

    if re.fullmatch(r"[A-Fa-f0-9]{40}", key) is None:
        raise ValueError("A full 40-digit GPG fingerprint is required")
    checksums = package.parent / "SHA256SUMS"
    with package.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    checksums.write_text(f"{digest}  {package.name}\n", encoding="ascii")
    signature = checksums.with_suffix(".asc")
    try:
        run(
            [
                "gpg",
                "--armor",
                "--detach-sign",
                "--local-user",
                key,
                "--output",
                str(signature),
                str(checksums),
            ],
            package.parent,
        )
    except subprocess.CalledProcessError as error:
        raise RuntimeError(
            "GPG signing failed; this is NOT a complete signed release. "
            "Check gpg-agent and its pinentry-program path. For terminal "
            "pinentry, run from a terminal; GPG_TTY is set automatically. "
            "For Finder/IDE builds, configure a graphical pinentry-mac. "
            "See docs/reference/BUILD-REFERENCE.md: GPG passphrase prompts."
        ) from error
    run(
        ["gpg", "--verify", str(signature), str(checksums)],
        package.parent,
    )


def intel_rust_environment() -> dict[str, str]:
    """
    Keep Rustup state and proxy executables inside the project.

    :return: Child-only Rust toolchain locations.
    :rtype: dict[str, str]
    """

    return build_common.intel_rust_environment(ROOT)


def prepare_local_intel_rust() -> None:
    """
    Bootstrap Rustup locally without changing shell or Homebrew.

    :return: None.
    :rtype: None
    """

    root = ROOT.parent.parent / "build/intel-rust"
    root.mkdir(parents=True, exist_ok=True)
    environment = intel_rust_environment()
    rustup = root / "cargo/bin/rustup"
    if not rustup.is_file():
        host = "aarch64" if platform.machine() == "arm64" else "x86_64"
        url = (
            "https://static.rust-lang.org/rustup/dist/"
            + host
            + "-apple-darwin/rustup-init"
        )
        installer = root / "rustup-init"
        checksum = root / "rustup-init.sha256"
        for remote, destination in (
            (url, installer),
            (url + ".sha256", checksum),
        ):
            run(
                [
                    "/usr/bin/curl",
                    "--fail",
                    "--location",
                    "--proto",
                    "=https",
                    "--tlsv1.2",
                    "--output",
                    str(destination),
                    remote,
                ],
                ROOT,
            )
        expected = checksum.read_text(encoding="ascii").split()[0]
        with installer.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if (
            re.fullmatch(r"[a-f0-9]{64}", expected) is None
            or actual != expected
        ):
            raise RuntimeError("Rustup bootstrap checksum mismatch")
        installer.chmod(0o700)
        run(
            [
                str(installer),
                "-y",
                "--no-modify-path",
                "--default-toolchain",
                "none",
            ],
            ROOT,
            overrides={
                **environment,
                "RUSTUP_INIT_SKIP_PATH_CHECK": "yes",
            },
        )
    run(
        [
            str(rustup),
            "toolchain",
            "install",
            "stable",
            "--profile",
            "minimal",
            "--target",
            "x86_64-apple-darwin",
        ],
        ROOT,
        overrides=environment,
    )
    libraries = Path(
        run(
            [
                str(rustup),
                "run",
                "stable",
                "rustc",
                "--print",
                "target-libdir",
                "--target",
                "x86_64-apple-darwin",
            ],
            ROOT,
            overrides=environment,
        ).strip()
    )
    if not list(libraries.glob("libstd-*.rlib")):
        raise RuntimeError("Project-local Intel Rust standard library missing")


def check_build_requirements(python: Path, *, intel: bool = False) -> None:
    """
    Verify installed build requirements offline without modifying them.

    :param python: Interpreter belonging to the target environment.
    :type python: pathlib.Path
    :param intel: Run the interpreter through Rosetta.
    :type intel: bool
    :return: None.
    :rtype: None
    """

    run(
        [
            *(["/usr/bin/arch", "-x86_64"] if intel else []),
            str(python),
            "-B",
            "-m",
            "pip",
            "install",
            "--dry-run",
            "--no-index",
            "--no-deps",
            "-r",
            str(ROOT / "requirements-build.txt"),
        ],
        ROOT,
    )


def prepare_intel_environment(python: Path) -> None:
    """
    Prepare an isolated Intel environment without installing Rosetta.

    :param python: Target virtual environment interpreter.
    :type python: pathlib.Path
    :return: None.
    :rtype: None
    """

    try:
        run(["/usr/bin/arch", "-x86_64", "/usr/bin/true"], ROOT)
    except subprocess.CalledProcessError as error:
        raise RuntimeError(
            "Rosetta is unavailable; it will not be installed automatically"
        ) from error
    if not python.is_file():
        environment = python.parent.parent
        if environment.exists():
            raise RuntimeError(
                f"Incomplete Intel environment: {environment}; "
                "select a fresh path with --intel-python"
            )
        candidates = [
            Path(sys.base_prefix) / "bin/python3",
            *sorted(
                Path("/Library/Frameworks/Python.framework/Versions").glob(
                    "3.*/bin/python3"
                ),
                reverse=True,
            ),
        ]
        base = None
        for candidate in dict.fromkeys(candidates):
            if not candidate.is_file():
                continue
            try:
                details = json.loads(
                    run(
                        [
                            "/usr/bin/arch",
                            "-x86_64",
                            str(candidate),
                            "-c",
                            (
                                "import json,platform,sys; print(json.dumps("
                                "[platform.machine(),list(sys.version_info[:2])]))"
                            ),
                        ],
                        ROOT,
                    )
                )
            except subprocess.CalledProcessError:
                continue
            if details[0] == "x86_64" and details[1] >= [3, 12]:
                base = candidate
                break
        if base is None:
            raise RuntimeError(
                "No Intel-capable Python 3.12+ found. Install a universal2 "
                "Python from python.org or supply --intel-python."
            )
        run(
            [
                "/usr/bin/arch",
                "-x86_64",
                str(base),
                "-m",
                "venv",
                str(environment),
            ],
            ROOT,
        )
    if not (python.parent.parent / "pyvenv.cfg").is_file():
        raise RuntimeError(
            "--intel-python must belong to a virtual environment"
        )
    architecture = run(
        [
            "/usr/bin/arch",
            "-x86_64",
            str(python),
            "-c",
            "import platform; print(platform.machine())",
        ],
        ROOT,
    ).strip()
    if architecture != "x86_64":
        raise RuntimeError("--intel-python must run as x86_64")
    try:
        check_build_requirements(python, intel=True)
    except subprocess.CalledProcessError:
        run(
            [
                "/usr/bin/arch",
                "-x86_64",
                str(python),
                "-m",
                "pip",
                "install",
                "-r",
                str(ROOT / "requirements-build.txt"),
            ],
            ROOT,
        )
        check_build_requirements(python, intel=True)
    rust_libraries = Path(
        run(
            [
                "rustc",
                "--print",
                "target-libdir",
                "--target",
                "x86_64-apple-darwin",
            ],
            ROOT,
        ).strip()
    )
    if not list(rust_libraries.glob("libstd-*.rlib")):
        prepare_local_intel_rust()


def check_signing_prerequisites(machine: str, gpg_key: str) -> str:
    """
    Verify the dedicated code-signing identity and release GPG key.

    :param machine: Build host architecture.
    :type machine: str
    :param gpg_key: Requested release-signing fingerprint.
    :type gpg_key: str
    :return: Normalized full GPG fingerprint.
    :rtype: str
    :raises ValueError: If the fingerprint is malformed.
    :raises RuntimeError: If GPG is unavailable.
    """

    progress(machine, "Checking build prerequisites and signing identities")
    signing_identity()
    key = gpg_key.replace(" ", "").replace("\u00a0", "").upper()
    if re.fullmatch(r"[A-F0-9]{40}", key) is None:
        raise ValueError("A full 40-digit GPG fingerprint is required")
    if shutil.which("gpg") is None:
        raise RuntimeError("GPG is required to sign release checksums")
    run(["gpg", "--list-secret-keys", key], ROOT)
    return key


def build_signed_helper(
    machine: str, helper_root: Path, output: Path, target: str | None
) -> tuple[Path, str]:
    """
    Compile, sign and verify the helper before staging the app.

    :param machine: Build host architecture.
    :type machine: str
    :param helper_root: Sibling helper project root.
    :type helper_root: Path
    :param output: Release output directory.
    :type output: Path
    :param target: Optional Cargo target.
    :type target: str or None
    :return: Signed helper path and verified code hash.
    :rtype: tuple[Path, str]
    """

    cargo = [
        "cargo",
        "build",
        "--locked",
        "--release",
        "--no-default-features",
    ]
    if target:
        cargo.extend(["--target", target])
    progress(machine, "Compiling the Rust helper")
    run(cargo, helper_root)
    progress(machine, "Signing and verifying the Rust helper")
    helper = output / "swiftguardhelper"
    helper_build = helper_root / "target"
    if target:
        helper_build /= target
    shutil.copy2(helper_build / "release/swiftguardhelper", helper)
    sign(helper)
    run(["/usr/bin/codesign", "--verify", "--strict", str(helper)], output)
    return helper, code_hash(helper)


def run_release_tests(
    machine: str, helper_root: Path, target: str | None
) -> None:
    """
    Run the helper and isolated app suites and produce coverage reports.

    :param machine: Build host architecture.
    :type machine: str
    :param helper_root: Sibling helper project root.
    :type helper_root: Path
    :param target: Optional Cargo target.
    :type target: str or None
    :return: None.
    :rtype: None
    """

    release_tests.run_release_tests(
        machine,
        helper_root,
        target,
        root=ROOT,
        run=run,
        progress=progress,
        intel_rust_environment=intel_rust_environment,
    )


def analysis_summary(
    machine: str,
    label: str,
    details: list[str],
    counts: dict[str, int] | None = None,
) -> None:
    """
    Distinguish advisory findings from clean, successful analysis.

    :param machine: Build architecture.
    :type machine: str
    :param label: Scanner and scan scope.
    :type label: str
    :param details: Safe metadata, never secrets or source text.
    :type details: list[str]
    :param counts: Optional destination for per-scan finding counts.
    :type counts: dict[str, int] or None
    :return: None.
    :rtype: None
    """

    if counts is not None:
        if label in counts:
            raise ValueError(f"Duplicate analysis result: {label}")
        counts[label] = len(details)
    status = "WARN" if details else "PASS"
    progress(
        machine,
        f"{status}: {label} - {len(details)} findings",
        complete=not details,
    )
    for detail in details:
        print(f"  {' '.join(detail.split())}", flush=True)


def report_secrets(
    machine: str,
    command: list[str],
    base: Path,
    counts: dict[str, int] | None = None,
) -> None:
    """
    Display Gitleaks locations without exposing matched text or secrets.

    :param machine: Build architecture.
    :type machine: str
    :param command: Gitleaks command with redaction enabled.
    :type command: list[str]
    :param base: Snapshot or repository root.
    :type base: pathlib.Path
    :param counts: Optional destination for per-scan finding counts.
    :type counts: dict[str, int] or None
    :return: None.
    :rtype: None
    """

    findings = json_findings(run(command, ROOT, quiet=True))
    details: list[str] = []
    for finding in findings:
        path = Path(str(finding["File"]))
        if path.is_absolute() and path.is_relative_to(base):
            path = path.relative_to(base)
        details.append(
            f"{path}:{finding['StartLine']} "
            f"[{finding['RuleID']}] (secret redacted)"
        )
    analysis_summary(machine, f"Gitleaks {command[1]}", details, counts)


def prepare_analysis_environment(machine: str) -> Path:
    """
    Create the isolated scanner environment only when it is absent.

    :param machine: Build architecture for progress messages.
    :type machine: str
    :return: Directory containing the analysis executables.
    :rtype: pathlib.Path
    :raises RuntimeError: An existing environment is incomplete.
    """

    environment = ROOT / ".venv-analysis"
    analysis_bin = environment / "bin"
    if not environment.exists() and not environment.is_symlink():
        progress(machine, "Creating the isolated analysis environment")
        run([sys.executable, "-B", "-m", "venv", str(environment)], ROOT)
        progress(machine, "Installing analysis dependencies")
        run(
            [
                str(analysis_bin / "python"),
                "-B",
                "-m",
                "pip",
                "install",
                "-r",
                str(ROOT / "requirements-analysis.txt"),
            ],
            ROOT,
            stream=True,
        )
    if not all(
        (analysis_bin / name).is_file()
        for name in ("pyre", "pyrefly", "semgrep")
    ):
        raise RuntimeError(
            "Incomplete analysis environment: install "
            "requirements-analysis.txt in .venv-analysis"
        )
    return analysis_bin


def run_secret_analysis(
    machine: str, counts: dict[str, int] | None = None
) -> None:
    """
    Scan the repository snapshot and available Git history for secrets.

    :param machine: Build host architecture.
    :type machine: str
    :param counts: Optional destination for per-scan finding counts.
    :type counts: dict[str, int] or None
    :return: None.
    :rtype: None
    """

    from scripts.scan_sources import stage_scan_sources

    progress(machine, "Scanning nonignored repository files with Gitleaks")
    repository = ROOT.parent.parent
    secret_options = [
        "--config",
        str(ROOT / "scripts/analysis/gitleaks.toml"),
        "--redact",
        "--no-banner",
        "--no-color",
        "--ignore-gitleaks-allow",
        "--exit-code",
        "0",
        "--report-format",
        "json",
        "--report-path",
        "-",
    ]
    with tempfile.TemporaryDirectory(
        prefix="swiftguard-secrets-"
    ) as directory:
        snapshot = Path(directory)
        stage_scan_sources(repository, snapshot)
        report_secrets(
            machine,
            ["gitleaks", "dir", *secret_options, str(snapshot)],
            snapshot,
            counts,
        )
    if (repository / ".git").exists():
        progress(machine, "Scanning all local Git history with Gitleaks")
        report_secrets(
            machine,
            [
                "gitleaks",
                "git",
                "--log-opts=--all",
                *secret_options,
                str(repository),
            ],
            repository,
            counts,
        )
    else:
        progress(
            machine, "Git history scan unavailable: no repository initialized"
        )


def run_release_analysis(
    machine: str, helper_root: Path, counts: dict[str, int] | None = None
) -> None:
    """
    Run advisory checks before release assembly.

    :param machine: Build host architecture.
    :type machine: str
    :param helper_root: Sibling helper source directory.
    :type helper_root: pathlib.Path
    :param counts: Optional destination for per-scan finding counts.
    :type counts: dict[str, int] or None
    :return: None.
    :rtype: None
    """

    for executable in ("trivy", "pmd", "gitleaks"):
        if shutil.which(executable) is None:
            raise RuntimeError(f"Missing analysis tool: {executable}")
    analysis_bin = prepare_analysis_environment(machine)
    pyre = analysis_bin / "pyre"
    pyrefly = analysis_bin / "pyrefly"
    semgrep = analysis_bin / "semgrep"
    sources = [
        "core",
        "presentation",
        "development",
        "scripts",
        "main.py",
        "ui.py",
        "resources/__init__.py",
    ]
    progress(machine, "Checking Python security rules with Ruff")
    findings = json_findings(
        run(
            [
                sys.executable,
                "-B",
                "-m",
                "ruff",
                "check",
                "--no-fix",
                "--exit-zero",
                "--select",
                "S",
                "--output-format",
                "json",
                *sources,
            ],
            ROOT,
            quiet=True,
        )
    )
    details: list[str] = []
    for item in findings:
        location = item["location"]
        if not isinstance(location, dict):
            raise TypeError("Invalid Ruff location")
        details.append(
            f"{item['filename']}:{location['row']} [{item['code']}]"
        )
    analysis_summary(machine, "Ruff security", details, counts)
    progress(
        machine, "Checking Python and Rust security patterns with Semgrep"
    )
    findings = json_findings(
        run(
            [
                str(semgrep),
                "scan",
                "--config",
                str(ROOT / "scripts/analysis/semgrep.yml"),
                "--semgrepignore-v2",
                "--project-root",
                str(ROOT.parent.parent),
                "--metrics=off",
                "--disable-version-check",
                "--strict",
                "--no-error",
                "--jobs=4",
                "--json",
                *sources,
                str(helper_root / "src"),
            ],
            ROOT,
            overrides={"SEMGREP_SEND_METRICS": "off"},
            quiet=True,
        ),
        "results",
    )
    details = []
    for item in findings:
        location = item["start"]
        if not isinstance(location, dict):
            raise TypeError("Invalid Semgrep location")
        details.append(
            f"{item['path']}:{location['line']} [{item['check_id']}]"
        )
    analysis_summary(machine, "Semgrep", details, counts)
    run_secret_analysis(machine, counts)
    progress(machine, "Analyzing Python data flows with Pysa")
    findings = json_findings(
        run(
            [
                str(pyre),
                "--noninteractive",
                "--log-level",
                "ERROR",
                "--max-number-of-workers",
                "4",
                "--dot-pyre-directory",
                str(ROOT.parent.parent / "build" / "analysis" / "pyre"),
                "analyze",
                "--pyrefly-binary",
                str(pyrefly),
            ],
            ROOT,
            quiet=True,
        )
    )
    analysis_summary(
        machine,
        "Pysa (scoped models)",
        [
            f"{item['path']}:{item['line']} [{item['code']}]"
            for item in findings
        ],
        counts,
    )
    run_duplication_analysis(machine, sources, helper_root, counts)
    run_dependency_analysis(machine, helper_root, counts)


def run_duplication_analysis(
    machine: str,
    sources: list[str],
    helper_root: Path,
    counts: dict[str, int] | None = None,
) -> None:
    """
    Check Python and Rust sources for duplication.

    :param machine: Build host architecture.
    :type machine: str
    :param sources: Python source paths.
    :type sources: list[str]
    :param helper_root: Sibling helper source directory.
    :type helper_root: pathlib.Path
    :param counts: Optional destination for per-scan finding counts.
    :type counts: dict[str, int] or None
    :return: None.
    :rtype: None
    """

    progress(machine, "Checking Python and Rust duplication with PMD CPD")
    for language, directories, cwd in (
        ("python", sources, ROOT),
        ("rust", ["src"], helper_root),
    ):
        command = [
            "pmd",
            "cpd",
            "--language",
            language,
            "--minimum-tokens",
            "100",
            "--no-fail-on-violation",
            "--format",
            "csv",
        ]
        for directory in directories:
            command.extend(["--dir", directory])
        rows = list(csv.reader(io.StringIO(run(command, cwd, quiet=True))))
        if not rows or rows[0][:3] != ["lines", "tokens", "occurrences"]:
            raise ValueError("Invalid PMD CPD report")
        analysis_summary(
            machine,
            f"PMD CPD {language}",
            [
                f"{row[0]} lines, {row[1]} tokens, {row[2]} occurrences: "
                + ", ".join(row[3:])
                for row in rows[1:]
                if row
            ],
            counts,
        )


def run_dependency_analysis(
    machine: str, helper_root: Path, counts: dict[str, int] | None = None
) -> None:
    """
    Scan Python and Rust dependencies for vulnerabilities.

    :param machine: Build host architecture.
    :type machine: str
    :param helper_root: Sibling helper source directory.
    :type helper_root: pathlib.Path
    :param counts: Optional destination for per-scan finding counts.
    :type counts: dict[str, int] or None
    :return: None.
    :rtype: None
    """

    progress(machine, "Scanning Python and Rust dependencies with Trivy")
    packages = run(
        [sys.executable, "-B", "-m", "pip", "list", "--format=freeze"],
        ROOT,
        quiet=True,
    )
    with tempfile.TemporaryDirectory(
        prefix="swiftguard-analysis-"
    ) as directory:
        requirements = Path(directory) / "requirements.txt"
        requirements.write_text(packages, encoding="utf-8")
        for target in (Path(directory), helper_root):
            results = json_findings(
                run(
                    [
                        "trivy",
                        "fs",
                        "--scanners",
                        "vuln",
                        "--skip-dirs",
                        "target",
                        "--skip-version-check",
                        "--no-progress",
                        "--format",
                        "json",
                        str(target),
                    ],
                    ROOT,
                    quiet=True,
                ),
                "Results",
            )
            details = [
                f"{result['Target']}: {item['PkgName']} "
                f"{item['InstalledVersion']} [{item['VulnerabilityID']}, "
                f"{item['Severity']}] fixed: {item.get('FixedVersion', 'n/a')}"
                for result in results
                for item in finding_array(result.get("Vulnerabilities") or [])
            ]
            scope = (
                "Python environment" if target != helper_root else "Cargo.lock"
            )
            analysis_summary(machine, f"Trivy {scope}", details, counts)


def main() -> int:
    """
    Build both artifacts and publish a manifest only after inert checks.

    :return: Zero on a complete uninstalled production release.
    :rtype: int
    :raises RuntimeError: If prerequisites or verification fail.
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Show full tool output"
    )
    parser.add_argument(
        "--version",
        help="Release version MAJOR.MINOR.PATCH (set on the ARM build)",
    )
    numbering = parser.add_mutually_exclusive_group()
    numbering.add_argument(
        "--build",
        help="Use explicit YEAR.COUNTER instead of automatic build numbering",
    )
    numbering.add_argument(
        "--use-existing-metadata",
        action="store_true",
        help="Use committed release metadata without allocating a build",
    )
    parser.add_argument(
        "--gpg-key",
        default=DEFAULT_GPG_KEY,
        help="Full release-signing fingerprint (defaults to the project key)",
    )
    architectures = parser.add_mutually_exclusive_group()
    architectures.add_argument(
        "--intel",
        action="store_true",
        help="Build only x86_64 using Rosetta and --intel-python if needed",
    )
    architectures.add_argument(
        "--arm",
        action="store_true",
        help="Build only arm64 (default without architecture flags: both)",
    )
    parser.add_argument(
        "--intel-python",
        type=Path,
        default=ROOT / ".venv-intel-python315/bin/python",
        help="Intel venv path (created automatically if missing)",
    )
    parser.add_argument(
        "--skip-tests",
        action="store_true",
        help="Skip tests and coverage, not artifact verification",
    )
    parser.add_argument(
        "--no-format",
        action="store_true",
        help="Do not format first-party Python sources before building",
    )
    parser.add_argument(
        "--skip-analysis",
        action="store_true",
        help="Skip source analysis and SBOMs, not artifact verification",
    )
    parser.add_argument(
        "--skip-source-analysis",
        action="store_true",
        help="Skip source analysis only; retain per-architecture SBOMs",
    )
    args = parser.parse_args()
    build_common.VERBOSE = args.verbose
    if (
        args.version is not None
        and re.fullmatch(VERSION_PATTERN, args.version) is None
    ):
        parser.error("--version must have the form MAJOR.MINOR.PATCH")
    if (
        args.build is not None
        and re.fullmatch(BUILD_PATTERN, args.build) is None
    ):
        parser.error("--build must have the form YEAR.COUNTER")
    if sys.platform != "darwin" or os.geteuid() == 0:
        raise RuntimeError("Build on macOS as a regular user, never root")
    machine = platform.machine()
    key = check_signing_prerequisites(machine, args.gpg_key)
    both = not args.arm and not args.intel
    if machine not in ("arm64", "x86_64"):
        raise RuntimeError("Unsupported build architecture")
    if machine != "arm64" and (args.arm or both):
        raise RuntimeError(
            "ARM or combined builds require an Apple Silicon host"
        )
    helper_root = ROOT.parent / "swiftguardhelper"
    if not (helper_root / "Cargo.lock").is_file():
        raise RuntimeError("Sibling swiftguardhelper checkout required")
    progress(machine, "Checking installed build dependency versions")
    try:
        check_build_requirements(Path(sys.executable))
    except subprocess.CalledProcessError as error:
        raise RuntimeError(
            "Build dependencies are missing or incompatible; install "
            "requirements-build.txt in the active build environment"
        ) from error
    if args.no_format:
        progress(machine, "Skipping Python source formatting")
    else:
        progress(machine, "Formatting first-party Python sources with Ruff")
        run(
            [
                sys.executable,
                "-B",
                "-m",
                "ruff",
                "format",
                "core",
                "presentation",
                "development",
                "scripts",
                "tests",
                "main.py",
                "ui.py",
                "resources/__init__.py",
            ],
            ROOT,
            stream=True,
        )
    if args.skip_analysis or args.skip_source_analysis:
        progress(machine, "Skipping security and duplication analysis")
    else:
        run_release_analysis(machine, helper_root)
    if machine == "arm64" and (args.intel or both):
        progress("x86_64", "Preparing the Intel build environment")
        prepare_intel_environment(args.intel_python)
    if machine == "arm64" and args.intel:
        progress("x86_64", "Starting the Intel build under Rosetta")
        run(
            [
                "/usr/bin/arch",
                "-x86_64",
                str(args.intel_python),
                "-B",
                "-m",
                "scripts.build_production",
                "--intel",
                "--no-format",
                "--skip-analysis"
                if args.skip_analysis
                else "--skip-source-analysis",
                "--gpg-key",
                key,
                *(["--version", args.version] if args.version else []),
                *(["--build", args.build] if args.build else []),
                *(["--skip-tests"] if args.skip_tests else []),
                *(["--verbose"] if args.verbose else []),
                *(
                    ["--use-existing-metadata"]
                    if args.use_existing_metadata
                    else []
                ),
            ],
            ROOT,
            stream=True,
            passthrough=True,
        )
        return 0
    target = "x86_64-apple-darwin" if machine == "x86_64" else None
    if args.skip_tests:
        progress(machine, "Skipping tests and coverage collection")
    else:
        run_release_tests(machine, helper_root, target)
    progress(machine, "Preparing release metadata and output directories")
    if args.use_existing_metadata:
        metadata = read_metadata(ROOT)
        if args.version is not None and args.version != metadata.version:
            raise ValueError("Requested version differs from release metadata")
        verify_metadata_headers(ROOT, metadata)
    else:
        metadata = prepare_metadata(
            ROOT,
            args.version,
            platform.machine(),
            datetime.now(UTC).date(),
            build=args.build,
        )
    print(
        f"Release version={metadata.version} build={metadata.build} "
        f"date={metadata.date}",
        flush=True,
    )
    build_id = (
        datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        + "-"
        + uuid.uuid4().hex[:8]
        + "-"
        + platform.machine()
    )
    output = ROOT.parent.parent / "dist" / build_id
    output.mkdir(parents=True, mode=0o700)
    work = ROOT.parent.parent / "build" / build_id
    work.mkdir(parents=True, mode=0o700)
    helper, helper_cdhash = build_signed_helper(
        machine, helper_root, output, target
    )
    stage = work / "source"
    progress(machine, "Staging application sources and compiling Qt resources")
    stage_sources(ROOT, stage, helper_cdhash)
    run(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.build_resources",
            "--documents-dir",
            str(stage),
        ],
        stage,
    )
    spec = deployment_spec(stage, output, metadata)
    deploy = Path(sys.executable).with_name("pyside6-deploy")
    progress(machine, "Compiling swiftGuard.app with PySide6 and Nuitka")
    run(
        [
            str(deploy),
            "-c",
            str(spec),
            "--force",
            "--no-install",
            "--keep-deployment-files",
        ],
        stage,
        stream=True,
    )
    bundle = output / "swiftGuard.app"
    if not bundle.is_dir():
        raise RuntimeError("pyside6-deploy did not produce swiftGuard.app")
    progress(
        machine, "Building the native maintenance tool and signing the app"
    )
    build_maintenance(bundle, work)
    prepare_bundle(bundle, metadata)
    from scripts.release_audit import inspect_release, write_sboms

    progress(
        machine, "Inspecting Mach-O architectures, entitlements and linkage"
    )
    inspect_release(bundle, helper, machine, work / "app-inspection.json")
    if args.skip_analysis:
        progress(machine, "Skipping SBOM generation")
    else:
        progress(machine, "Generating architecture-specific CycloneDX SBOMs")
        write_sboms(ROOT, helper_root, bundle, work, machine, metadata.version)
    progress(machine, "Verifying the compiled app and writing the manifest")
    info = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
    executable = bundle / "Contents/MacOS" / info["CFBundleExecutable"]
    result = run([str(executable), "--verify-build"], output)
    if json.loads(result) != {
        "production": True,
        "helper_cdhash": helper_cdhash,
    }:
        raise RuntimeError("Compiled helper identity does not match artifact")
    manifest = {
        "version": 1,
        "app_profile": APP_PROFILE,
        "app_bundle": "swiftGuard.app",
        "app_cdhash": code_hash(bundle),
        "helper_binary": helper.name,
        "helper_cdhash": helper_cdhash,
        "helper_sha256": hashlib.sha256(helper.read_bytes()).hexdigest(),
    }
    (output / "production-manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    from scripts.build_pkg import build_package

    progress(machine, "Building the macOS Installer package")
    package = build_package(output, work)
    progress(machine, "Signing and verifying release checksums with GPG")
    release_checksums(package, key)
    from scripts.readme_badges import update_readme

    progress(machine, "Updating README version and app size")
    update_readme(ROOT.parent.parent / "README.md", bundle, metadata, machine)
    update_readme(
        ROOT.parent.parent / "README.de.md", bundle, metadata, machine
    )
    progress(
        machine, "Release artifacts verified (not installed)", complete=True
    )
    print(f"Artifacts: {output}\nInstaller: {package}", flush=True)
    if both:
        # The parent has already run or explicitly skipped both suites.
        progress("x86_64", "Starting the Intel build under Rosetta")
        run(
            [
                "/usr/bin/arch",
                "-x86_64",
                str(args.intel_python),
                "-B",
                "-m",
                "scripts.build_production",
                "--intel",
                "--skip-tests",
                "--no-format",
                "--skip-analysis"
                if args.skip_analysis
                else "--skip-source-analysis",
                "--gpg-key",
                key,
                *(["--verbose"] if args.verbose else []),
                *(["--build", args.build] if args.build else []),
                *(
                    ["--use-existing-metadata"]
                    if args.use_existing_metadata
                    else []
                ),
            ],
            ROOT,
            stream=True,
            passthrough=True,
        )
        progress(
            "arm64 + x86_64", "Both release builds completed", complete=True
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
