#!/usr/bin/env python3

"""
scripts/run_development.py: Launch a development consent bundle.

Give the development interpreter its own stable bundle identity and
privacy usage descriptions without modifying the installed Python.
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
import argparse
import hashlib
import os
import plistlib
import shutil
import signal
import subprocess
import sys
from pathlib import Path

IDENTIFIER = "dev.lennolium.swiftguard.development"


def build_bundle(
    root: Path,
    executable: Path,
    prefix: Path,
) -> Path:
    """
    Copy only the interpreter and reuse this environment's libraries.

    :param root: New-project root holding live sources.
    :type root: pathlib.Path
    :param executable: Development Python executable.
    :type executable: pathlib.Path
    :param prefix: Virtual environment directory.
    :type prefix: pathlib.Path
    :return: Stable bundled interpreter path.
    :rtype: pathlib.Path
    :raises RuntimeError: If not running inside a virtual environment.
    :raises OSError: If bundle construction fails.
    :raises subprocess.CalledProcessError: If ad-hoc signing fails.
    """

    config = prefix / "pyvenv.cfg"
    if not config.is_file() or not (prefix / "lib").is_dir():
        raise RuntimeError("Run this module with the project virtualenv")
    bundle = root / ".development" / "swiftGuard Development.app"
    contents = bundle / "Contents"
    macos = contents / "MacOS"
    macos.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = macos / "swiftGuard"
    source = executable.resolve(strict=True)
    digest = hashlib.sha256(source.read_bytes()).hexdigest().encode("ascii")
    fingerprint = contents / "Resources" / "interpreter.sha256"
    changed = False
    if (
        not target.exists()
        or not fingerprint.exists()
        or fingerprint.read_bytes() != digest
    ):
        shutil.copy2(source, target)
        changed = True
    target.chmod(0o700)
    if _update_metadata(contents, config, digest):
        changed = True
    if _update_environment_links(contents, prefix):
        changed = True
    _sign_or_verify(bundle, changed)
    return target


def _update_metadata(
    contents: Path,
    config: Path,
    digest: bytes,
) -> bool:
    """
    Write changed development bundle metadata before signing.

    :param contents: Bundle contents directory.
    :param config: Virtual environment configuration file.
    :param digest: Interpreter fingerprint in ASCII hex.
    :return: Whether any file was updated.
    :rtype: bool
    """

    changed = False
    for relative, payload in (
        ("Resources/pyvenv.cfg", config.read_bytes()),
        ("Resources/interpreter.sha256", digest),
        (
            "Info.plist",
            plistlib.dumps(
                {
                    "CFBundleIdentifier": IDENTIFIER,
                    "CFBundleExecutable": "swiftGuard",
                    "CFBundleName": "swiftGuard Development",
                    "NSHumanReadableCopyright": (
                        "Copyright (c) Lennart Haack. Licensed under the "
                        "GNU General Public License v3.0 (GPLv3)."
                    ),
                    "CFBundlePackageType": "APPL",
                    "CFBundleVersion": __build__,
                    "CFBundleShortVersionString": __version__,
                    "NSPrincipalClass": "NSApplication",
                    "NSHighResolutionCapable": True,
                    "LSUIElement": True,
                    "NSCameraUsageDescription": (
                        "swiftGuard captures an optional alarm photo "
                        "after the defuse countdown expires."
                    ),
                    "NSBluetoothAlwaysUsageDescription": (
                        "swiftGuard monitors Bluetooth device connections "
                        "when Bluetooth monitoring is enabled."
                    ),
                    "NSLocationUsageDescription": (
                        "swiftGuard needs location permission to identify "
                        "the connected Wi-Fi network when Wi-Fi monitoring "
                        "is enabled. No geographic location is recorded."
                    ),
                    "NSLocationWhenInUseUsageDescription": (
                        "swiftGuard needs location permission to identify "
                        "the connected Wi-Fi network when Wi-Fi monitoring "
                        "is enabled. No geographic location is recorded."
                    ),
                }
            ),
        ),
        (
            "Resources/de.lproj/InfoPlist.strings",
            (
                '"NSCameraUsageDescription" = "swiftGuard nimmt nach Ablauf '
                'der Entschärfungsfrist optional ein Alarmfoto auf.";\n'
                '"NSBluetoothAlwaysUsageDescription" = "swiftGuard '
                "überwacht Bluetooth-Geräteverbindungen, wenn die "
                'Bluetooth-Überwachung aktiviert ist.";\n'
                '"NSLocationUsageDescription" = "swiftGuard benötigt '
                "Standortzugriff, um bei aktivierter WLAN-Überwachung das "
                "verbundene WLAN zu erkennen. Es werden keine geografischen "
                'Standortdaten aufgezeichnet.";\n'
                '"NSLocationWhenInUseUsageDescription" = "swiftGuard benötigt '
                "Standortzugriff, um bei aktivierter WLAN-Überwachung das "
                "verbundene WLAN zu erkennen. Es werden keine geografischen "
                'Standortdaten aufgezeichnet.";\n'
            ).encode(),
        ),
    ):
        path = contents / relative
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not path.exists() or path.read_bytes() != payload:
            path.write_bytes(payload)
            path.chmod(0o600)
            changed = True
    return changed


def _update_environment_links(
    contents: Path,
    prefix: Path,
) -> bool:
    """
    Point the bundle at the development environment's libraries.

    :param contents: Bundle contents directory.
    :param prefix: Virtual environment root.
    :return: Whether a link was changed.
    :rtype: bool
    """

    changed = False
    libraries = contents / "lib"
    expected = (prefix / "lib").resolve(strict=True)
    if libraries.is_symlink():
        if libraries.resolve(strict=True) != expected:
            libraries.unlink()
            changed = True
    elif libraries.exists():
        raise RuntimeError("Unexpected directory in development bundle")
    if not libraries.exists():
        libraries.symlink_to(expected, target_is_directory=True)
        changed = True
    alias = contents / "pyvenv.cfg"
    if not alias.is_symlink():
        if alias.exists():
            alias.unlink()
        alias.symlink_to("Resources/pyvenv.cfg")
        changed = True
    return changed


def _sign_or_verify(
    bundle: Path,
    changed: bool,
) -> None:
    """
    Sign a changed development bundle or verify an unchanged one.

    :param bundle: Development application bundle.
    :param changed: Whether an input to signing was modified.
    :return: None.
    :rtype: None
    :raises subprocess.CalledProcessError: If codesign rejects it.
    """

    if changed:
        subprocess.run(  # noqa: S603 -- Fixed codesign; owned dev bundle.
            [
                "/usr/bin/codesign",
                "--force",
                "--sign",
                "-",
                "--identifier",
                IDENTIFIER,
                str(bundle),
            ],
            check=True,
        )
    else:
        subprocess.run(  # noqa: S603 -- Fixed codesign; owned dev bundle.
            ["/usr/bin/codesign", "--verify", str(bundle)], check=True
        )


def run_child(
    command: list[str],
    root: Path,
    environment: dict[str, str],
) -> int:
    """
    Wait for the app's interrupt shutdown without a traceback.

    :param command: App interpreter and source arguments.
    :type command: list[str]
    :param root: App working directory.
    :type root: pathlib.Path
    :param environment: Sanitized child environment.
    :type environment: dict[str, str]
    :return: Child app exit status.
    :rtype: int
    """

    def terminal_interrupt(
        signum: int,
        frame: object,
    ) -> None:
        """
        Let the foreground child handle the shared terminal SIGINT.

        :param signum: Delivered interrupt signal.
        :type signum: int
        :param frame: Interrupted Python frame.
        :type frame: object
        :return: None.
        :rtype: None
        """

        # Unlike SIG_IGN, a caught handler resets at exec.
        return

    previous = signal.signal(signal.SIGINT, terminal_interrupt)
    try:
        return subprocess.run(  # noqa: S603 -- Own interpreter; argv, no shell.
            command, cwd=root, env=environment, check=False
        ).returncode
    finally:
        signal.signal(signal.SIGINT, previous)


def main() -> int:
    """
    Build the isolated bundle and run the unbundled, editable sources.

    :return: Child app exit status, or zero for build-only.
    :rtype: int
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-only", action="store_true")
    args, forwarded = parser.parse_known_args()
    if sys.platform != "darwin":
        parser.error("The consent bundle is only needed on macOS")
    from Foundation import NSBundle

    root = Path(__file__).resolve().parents[1]
    interpreter = NSBundle.mainBundle().executablePath()
    if not interpreter:
        raise RuntimeError("Could not locate the native Python interpreter")
    executable = build_bundle(root, Path(interpreter), Path(sys.prefix))
    if args.build_only:
        print(executable)
        return 0
    environment = dict(os.environ)
    environment.pop("PYTHONHOME", None)
    environment.pop("PYTHONPATH", None)
    return run_child(
        [str(executable), "-B", str(root / "main.py"), "--dev", *forwarded],
        root,
        environment,
    )


if __name__ == "__main__":
    raise SystemExit(main())
