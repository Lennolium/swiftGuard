#!/usr/bin/env python3

"""
scripts/build_pkg.py: Build a macOS package with a pinned native driver.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import hashlib
import json
import os
import platform
import plistlib
import re
import shlex
import shutil
import stat
import subprocess
import sys
import uuid
from pathlib import Path
from xml.sax.saxutils import escape

from scripts import build_common
from scripts.code_signing import APP_PROFILE, signing_identity

ROOT = Path(__file__).resolve().parents[1]
BASE = "/Library/Application Support/dev.lennolium.swiftguard"
IDENTIFIER = "dev.lennolium.swiftguard.package"
SIGN_OPTIONS = "runtime,hard,kill,restrict,library"
PACKAGE_MINIMUM_OS = "14.0"
MACHO_MAGICS = {
    b"\xfe\xed\xfa\xce",
    b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf",
    b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe",
    b"\xbe\xba\xfe\xca",
    b"\xca\xfe\xba\xbf",
    b"\xbf\xba\xfe\xca",
}
FIELDS = {
    "version",
    "app_profile",
    "app_bundle",
    "app_cdhash",
    "helper_binary",
    "helper_cdhash",
    "helper_sha256",
}


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """
    Decode JSON without silently accepting duplicate fields.

    :param pairs: Decoded field pairs.
    :type pairs: list[tuple[str, object]]
    :return: Unique fields.
    :rtype: dict[str, object]
    """

    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate manifest field")
        result[key] = value
    return result


def _validate_manifest_digests(manifest: dict[str, object]) -> None:
    """
    Validate lowercase hexadecimal production identity digests.

    :param manifest: Manifest with the expected fields.
    :type manifest: dict[str, object]
    :return: None.
    :rtype: None
    """

    for field, length in (
        ("app_cdhash", 40),
        ("helper_cdhash", 40),
        ("helper_sha256", 64),
    ):
        value = manifest[field]
        if not isinstance(value, str) or not re.fullmatch(
            "[0-9a-f]{" + str(length) + "}", value
        ):
            raise ValueError("Invalid production identity digest")


def _validate_manifest(manifest: object) -> dict[str, object]:
    """
    Validate the exact production manifest schema and identity.

    :param manifest: Decoded JSON value.
    :type manifest: object
    :return: Validated manifest fields.
    :rtype: dict[str, object]
    """

    if not isinstance(manifest, dict) or set(manifest) != FIELDS:
        raise ValueError("Unexpected manifest fields")
    if (
        type(manifest["version"]) is not int
        or manifest["version"] != 1
        or manifest["app_profile"] != APP_PROFILE
        or manifest["app_bundle"] != "swiftGuard.app"
        or manifest["helper_binary"] != "swiftguardhelper"
    ):
        raise ValueError("Unsupported production manifest")
    _validate_manifest_digests(manifest)
    return manifest


def read_manifest(release: Path) -> tuple[bytes, dict[str, object]]:
    """
    Validate exact artifact names and bounded manifest identity fields.

    :param release: Existing verified production release.
    :type release: pathlib.Path
    :return: Original approved bytes and parsed fields.
    :rtype: tuple[bytes, dict[str, object]]
    """

    path = release / "production-manifest.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("A regular production manifest is required")
    data = path.read_bytes()
    if len(data) > 4096:
        raise ValueError("Manifest exceeds limit")
    return data, _validate_manifest(
        json.loads(data, object_pairs_hook=_unique_object)
    )


def _run(arguments: list[str], cwd: Path) -> str:
    """
    Run developer tools without inherited loader overrides.

    :param arguments: Native argument vector.
    :type arguments: list[str]
    :param cwd: Build work directory.
    :type cwd: pathlib.Path
    :return: Captured standard output.
    :rtype: str
    """

    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("DYLD_", "PYTHON"))
    }
    try:
        if build_common.VERBOSE:
            print(f"+ {shlex.join(arguments)}", flush=True)
        result = subprocess.run(  # noqa: S603 -- Build-owned argv; no shell.
            arguments,
            cwd=cwd,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
        if build_common.VERBOSE:
            if result.stdout:
                print(result.stdout, end="", flush=True)
            if result.stderr:
                print(result.stderr, end="", file=sys.stderr, flush=True)
        return result.stdout
    except subprocess.CalledProcessError as error:
        print(error.stderr, file=sys.stderr)
        raise


def _validate_artifact_entries(entries: list[Path]) -> None:
    """
    Enforce regular-file, link and size limits on artifact entries.

    :param entries: Source root and its discovered descendants.
    :type entries: list[pathlib.Path]
    :return: None.
    :rtype: None
    """

    if len(entries) > 100_000:
        raise ValueError("Artifact exceeds entry limit")
    total = 0
    for entry in entries:
        metadata = entry.lstat()
        if stat.S_ISDIR(metadata.st_mode):
            continue
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError("Artifact links and special files are prohibited")
        total += metadata.st_size
        if total > 8 << 30:
            raise ValueError("Artifact exceeds byte limit")


def _artifact_mode(metadata: os.stat_result) -> int:
    """
    Select the immutable payload mode for a source entry.

    :param metadata: Source entry metadata.
    :type metadata: os.stat_result
    :return: Normalized directory or file mode.
    :rtype: int
    """

    return (
        0o755
        if stat.S_ISDIR(metadata.st_mode)
        else 0o555
        if metadata.st_mode & 0o111
        else 0o444
    )


def _copy_artifact(source: Path, destination: Path) -> None:
    """
    Copy a bounded regular tree without links or writable payload modes.

    :param source: Verified release artifact.
    :type source: pathlib.Path
    :param destination: New package payload path.
    :type destination: pathlib.Path
    :return: None.
    :rtype: None
    """

    entries = [source]
    if source.is_dir() and not source.is_symlink():
        entries.extend(source.rglob("*"))
    _validate_artifact_entries(entries)
    if source.is_dir():
        shutil.copytree(source, destination, copy_function=shutil.copyfile)
    else:
        shutil.copyfile(source, destination)
    for entry in entries:
        target = destination / entry.relative_to(source)
        metadata = entry.lstat()
        target.chmod(_artifact_mode(metadata))


def _macho_block_minimum(block: str) -> tuple[int, int, int]:
    """
    Parse and validate one deployment load command.

    :param block: One vtool load-command block.
    :type block: str
    :return: Declared minimum macOS version.
    :rtype: tuple[int, int, int]
    """

    commands = re.findall(r"^\s*cmd (\S+)\s*$", block, re.MULTILINE)
    if commands == ["LC_BUILD_VERSION"]:
        platforms = re.findall(r"^\s*platform (\S+)\s*$", block, re.MULTILINE)
        if platforms != ["MACOS"]:
            raise ValueError("Unsupported Mach-O deployment platform")
        field = "minos"
    elif commands == ["LC_VERSION_MIN_MACOSX"]:
        field = "version"
    else:
        raise ValueError("Unsupported Mach-O deployment load command")
    values = re.findall(rf"^\s*{field} (\S+)\s*$", block, re.MULTILINE)
    if len(values) != 1 or not re.fullmatch(
        r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", values[0]
    ):
        raise ValueError("Invalid Mach-O minimum macOS version")
    components = [int(value) for value in values[0].split(".")]
    if components[0] < 10:
        raise ValueError("Unsupported Mach-O minimum macOS version")
    return (
        components[0],
        components[1],
        components[2] if len(components) == 3 else 0,
    )


def _macho_minimum(output: str) -> tuple[int, int, int]:
    """
    Require one supported macOS deployment command per Mach-O slice.

    :param output: Complete vtool build-command output for all slices.
    :type output: str
    :return: Highest required macOS version across the slices.
    :rtype: tuple[int, int, int]
    """

    slices = re.findall(r"^.+:\s*$", output, re.MULTILINE)
    blocks = re.split(r"^Load command \d+\s*$", output, flags=re.MULTILINE)[1:]
    if not slices or len(slices) != len(blocks):
        raise ValueError("Missing or ambiguous Mach-O deployment load command")
    return max(_macho_block_minimum(block) for block in blocks)


def _is_macho(path: Path) -> bool:
    """
    Validate an artifact entry and inspect its Mach-O magic.

    :param path: Artifact entry to inspect.
    :type path: pathlib.Path
    :return: Whether the entry is a Mach-O file.
    :rtype: bool
    """

    metadata = path.lstat()
    if stat.S_ISDIR(metadata.st_mode):
        return False
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise ValueError("Mach-O inspection refuses linked artifacts")
    with path.open("rb") as stream:
        magic = stream.read(4)
    return magic in MACHO_MAGICS


def minimum_system_version(release: Path) -> str:
    """
    Inspect every bundled Mach-O slice, including embedded libraries.

    The native installer itself targets macOS 13. Missing or unsupported
    deployment load commands fail rather than assuming compatibility.

    :param release: Existing release containing the app and helper.
    :type release: pathlib.Path
    :return: Maximum declared deployment version, at least 13.0.
    :rtype: str
    """

    app = release / "swiftGuard.app"
    helper = release / "swiftguardhelper"
    if app.is_symlink() or not app.is_dir():
        raise ValueError("A regular application tree is required")
    required = (13, 0, 0)
    count = 0
    helper_seen = False
    for path in [helper, *app.rglob("*")]:
        if not _is_macho(path):
            continue
        count += 1
        helper_seen |= path == helper
        output = _run(
            ["/usr/bin/vtool", "-show-build", str(path)],
            release,
        )
        required = max(required, _macho_minimum(output))
    if count < 2 or not helper_seen:
        raise ValueError("A Mach-O helper and application code are required")
    parts = required if required[2] else required[:2]
    return ".".join(str(value) for value in parts)


def _write_script(path: Path, executable: str, action: str) -> None:
    """
    Write a fixed native invocation, rejecting non-startup volumes.

    :param path: Package script path.
    :type path: pathlib.Path
    :param executable: Fixed compiled native driver path.
    :type executable: str
    :param action: Fixed driver mode.
    :type action: str
    :return: None.
    :rtype: None
    """

    path.write_text(
        "#!/bin/sh\n"
        "set -eu\n"
        '[ "${3:-}" = "/" ] || { '
        'echo "Install on the current startup disk only" >&2; exit 1; }\n'
        f"exec /usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin "
        f'"{executable}" {action}\n',
        encoding="utf-8",
    )
    path.chmod(0o555)


def prepare_resources(release: Path, resources: Path) -> None:
    """
    Render localized Installer pages using the packaged app identity.

    :param release: Production release containing the signed bundle.
    :type release: pathlib.Path
    :param resources: Fresh Installer resource directory.
    :type resources: pathlib.Path
    :return: None.
    :rtype: None
    """

    info_path = release / "swiftGuard.app/Contents/Info.plist"
    if info_path.is_symlink():
        raise ValueError("Bundle metadata must not be a symlink")
    info = plistlib.loads(info_path.read_bytes())
    values = {}
    for placeholder, field in (
        ("@VERSION@", "CFBundleShortVersionString"),
        ("@BUILD@", "CFBundleVersion"),
    ):
        value = info.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Missing app identity field: {field}")
        values[placeholder] = escape(value)
    shutil.copytree(ROOT / "deployment/pkg/resources", resources)
    for page in resources.glob("*.lproj/*.html"):
        text = page.read_text(encoding="utf-8")
        for placeholder, value in values.items():
            text = text.replace(placeholder, value)
        page.write_text(text, encoding="utf-8")
    license_text = (ROOT.parent.parent / "LICENSE").read_text(encoding="utf-8")
    license_page = (
        '<!doctype html><html><head><meta charset="utf-8">'
        "<style>body{font-family:-apple-system,BlinkMacSystemFont,"
        "'Helvetica Neue',Helvetica,Arial,sans-serif;font-size:12px;}"
        "pre{white-space:pre-wrap;font:inherit;}</style></head>"
        "<body><pre>" + escape(license_text) + "</pre></body></html>"
    )
    for language in ("de", "en"):
        (resources / f"{language}.lproj/License.html").write_text(
            license_page, encoding="utf-8"
        )


def _release_version(release: Path) -> str:
    """
    Read the validated release version from bundle metadata.

    :param release: Production release containing the signed bundle.
    :type release: pathlib.Path
    :return: Dotted numeric release version.
    :rtype: str
    """

    info = plistlib.loads(
        (release / "swiftGuard.app/Contents/Info.plist").read_bytes()
    )
    version = info.get("CFBundleShortVersionString")
    if (
        not isinstance(version, str)
        or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) is None
    ):
        raise ValueError("Bundle has no valid release version")
    return version


def _stage_approved_artifacts(
    release: Path, payload: Path, directory: Path, manifest: dict[str, object]
) -> None:
    """
    Copy and verify artifacts against the approved manifest.

    :param release: Production release containing approved artifacts.
    :type release: pathlib.Path
    :param payload: New package payload directory.
    :type payload: pathlib.Path
    :param directory: Developer work directory for signature checks.
    :type directory: pathlib.Path
    :param manifest: Validated production identity fields.
    :type manifest: dict[str, object]
    :return: None.
    :rtype: None
    """

    for name in ("swiftGuard.app", "swiftguardhelper"):
        _copy_artifact(release / name, payload / name)
    helper_digest = hashlib.sha256(
        (payload / "swiftguardhelper").read_bytes()
    ).hexdigest()
    if helper_digest != manifest["helper_sha256"]:
        raise ValueError("Helper digest does not match approved manifest")
    for name, field in (
        ("swiftGuard.app", "app_cdhash"),
        ("swiftguardhelper", "helper_cdhash"),
    ):
        _run(
            [
                "/usr/bin/codesign",
                "--verify",
                "--deep",
                "--strict",
                "-R",
                '=cdhash H"' + str(manifest[field]) + '"',
                str(payload / name),
            ],
            directory,
        )


def build_package(release: Path, work: Path) -> Path:
    """
    Package an approved release without installing or starting it.

    Requires developer-side Swift tools, pkgbuild and productbuild only.
    The resulting end-user installer never calls Python, Swift or Xcode.

    :param release: Absolute release directory with approved artifacts.
    :type release: pathlib.Path
    :param work: Developer build directory; a fresh child is used.
    :type work: pathlib.Path
    :return: Fresh unsigned distribution PKG in the release directory.
    :rtype: pathlib.Path
    """

    if sys.platform != "darwin" or os.geteuid() == 0:
        raise RuntimeError("Package on macOS as a regular user, never root")
    if not release.is_absolute() or not work.is_absolute():
        raise ValueError("Absolute release and work paths are required")
    release = release.resolve(strict=True)
    work.mkdir(parents=True, exist_ok=True)
    work = work.resolve(strict=True)
    manifest_bytes, manifest = read_manifest(release)
    version = _release_version(release)
    declared_minimum_os = minimum_system_version(release)
    print(
        f"Package minimum macOS: {PACKAGE_MINIMUM_OS}; "
        f"highest bundled declaration: {declared_minimum_os}. "
        "Package policy does not guarantee dependency compatibility.",
        flush=True,
    )
    token = uuid.uuid4().hex
    directory = work / ("pkg-" + token)
    directory.mkdir(mode=0o700)
    payload_path = BASE + "/package-staging/" + token
    payload_root = directory / "root"
    payload = payload_root / payload_path.removeprefix("/")
    payload.mkdir(parents=True, mode=0o700)
    payload.parent.chmod(0o700)
    scripts = directory / "scripts"
    scripts.mkdir(mode=0o700)
    resources = directory / "resources"
    prepare_resources(release, resources)
    _stage_approved_artifacts(release, payload, directory, manifest)
    (payload / "production-manifest.json").write_bytes(manifest_bytes)
    (payload / "production-manifest.json").chmod(0o444)
    approved = hashlib.sha256(manifest_bytes).hexdigest()
    source = directory / "Install.swift"
    source.write_text(
        (ROOT / "deployment/pkg/Install.swift")
        .read_text(encoding="utf-8")
        .replace("@MANIFEST_SHA256@", approved)
        .replace("@PAYLOAD_PATH@", payload_path),
        encoding="utf-8",
    )
    driver = payload / "install-driver"
    _run(
        [
            "/usr/bin/xcrun",
            "swiftc",
            "-O",
            "-target",
            platform.machine() + "-apple-macosx13.0",
            "-whole-module-optimization",
            "-framework",
            "SystemConfiguration",
            str(source),
            "-o",
            str(driver),
        ],
        directory,
    )
    _run(
        [
            "/usr/bin/codesign",
            "--force",
            "--sign",
            signing_identity(),
            "--options",
            SIGN_OPTIONS,
            "--timestamp=none",
            str(driver),
        ],
        directory,
    )
    driver.chmod(0o555)
    _run(["/usr/bin/codesign", "--verify", "--strict", str(driver)], directory)
    plan = json.loads(_run([str(driver), "--check"], directory))
    if plan["manifest_sha256"] != approved or plan["payload"] != payload_path:
        raise RuntimeError("Native installer plan differs from approved build")
    shutil.copyfile(driver, scripts / "install-driver")
    (scripts / "install-driver").chmod(0o555)
    # Installer supplies $0 in its private extracted Scripts directory.
    preinstall = scripts / "preinstall"
    preinstall.write_text(
        "#!/bin/sh\nset -eu\n"
        '[ "${3:-}" = "/" ] || exit 1\n'
        "exec /usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin "
        '"${0%/*}/install-driver" --preflight\n',
        encoding="utf-8",
    )
    preinstall.chmod(0o555)
    _write_script(
        scripts / "postinstall", payload_path + "/install-driver", "--install"
    )
    # Do not let Installer relocate the canonical protected app bundle.
    component_plist = directory / "component.plist"
    component_plist.write_bytes(
        b'<?xml version="1.0"?><plist version="1.0"><array/></plist>'
    )
    component = directory / "component.pkg"
    _run(
        [
            "/usr/bin/pkgbuild",
            "--root",
            str(payload_root),
            "--scripts",
            str(scripts),
            "--ownership",
            "recommended",
            "--identifier",
            IDENTIFIER + "." + token,
            "--version",
            version,
            "--install-location",
            "/",
            "--component-plist",
            str(component_plist),
            str(component),
        ],
        directory,
    )
    distribution = directory / "Distribution.xml"
    distribution.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<installer-gui-script minSpecVersion="2">\n'
        "<title>swiftGuard</title>\n"
        '<welcome file="Welcome.html"/>\n'
        '<license file="License.html"/>\n'
        '<conclusion file="Conclusion.html"/>\n'
        '<options customize="never" require-scripts="true" '
        'hostArchitectures="' + platform.machine() + '"/>\n'
        '<allowed-os-versions><os-version min="'
        + PACKAGE_MINIMUM_OS
        + '"/></allowed-os-versions>\n'
        '<domains enable_anywhere="false" enable_currentUserHome="false" '
        'enable_localSystem="true"/>\n'
        '<choices-outline><line choice="default"/></choices-outline>\n'
        '<choice id="default" visible="false"><pkg-ref id="'
        + IDENTIFIER
        + "."
        + token
        + '"/></choice>\n'
        '<pkg-ref id="'
        + IDENTIFIER
        + "."
        + token
        + '" version="'
        + version
        + '" onConclusion="none">'
        + escape(component.name)
        + "</pkg-ref>\n"
        "</installer-gui-script>\n",
        encoding="utf-8",
    )
    output = release / ("swiftGuard-" + platform.machine() + ".pkg")
    if output.exists():
        raise FileExistsError(f"Package already exists: {output}")
    _run(
        [
            "/usr/bin/productbuild",
            "--distribution",
            str(distribution),
            "--resources",
            str(resources),
            "--package-path",
            str(directory),
            str(output),
        ],
        directory,
    )
    print(f"Built unsigned Installer package with signed contents: {output}")
    return output


def main() -> int:
    """
    Package one release using a fresh local work directory.

    :return: Zero after package creation.
    :rtype: int
    """

    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m scripts.build_pkg ABS_RELEASE")
    release = Path(sys.argv[1])
    build_package(release, ROOT.parent.parent / "build" / "packages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
