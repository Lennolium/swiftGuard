#!/usr/bin/env python3

"""
scripts/reset_settings.py: Explicitly reset obsolete macOS settings.

Preview by default. Quit all swiftGuard instances before applying.
Remove only named settings files and their two Keychain entries.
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
import stat
import subprocess
import sys
from pathlib import Path

ACCOUNT = "swiftguard@lennolium.dev"
SERVICES = ("swiftGuard-key", "swiftGuard-hash")


def configuration_files(home: Path) -> tuple[Path, Path, Path]:
    """
    Locate old, current and former development settings files.

    :param home: Current user's home directory.
    :type home: pathlib.Path
    :return: Old, current and former development configuration paths.
    :rtype: tuple[pathlib.Path, pathlib.Path, pathlib.Path]
    """

    support = home / "Library" / "Application Support"
    return (
        support / "dev.lennolium.swiftguard" / "swiftguard.enc",
        support / "dev.lennolium.swiftguard" / "settings" / "swiftguard.enc",
        support / "swiftGuard" / "settings" / "swiftguard.enc",
    )


def check_file(
    path: Path,
    home: Path,
) -> bool:
    """
    Reject aliases and nonregular targets before deleting anything.

    :param path: Exact settings file inside the user's home.
    :type path: pathlib.Path
    :param home: Expected ancestor, never a deletion target.
    :type home: pathlib.Path
    :return: Whether a regular settings file exists.
    :rtype: bool
    :raises OSError: If a path is unsafe or cannot be inspected.
    """

    if not path.is_relative_to(home) or path == home:
        raise OSError("Settings path must be inside the user's home")
    for ancestor in path.parents:
        if ancestor == home:
            break
        if ancestor.is_symlink():
            raise OSError(f"Refusing symlinked settings directory: {ancestor}")
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(mode):
        raise OSError(f"Refusing nonregular settings file: {path}")
    return True


def keychain_command(
    operation: str,
    service: str,
) -> bool:
    """
    Address an exact generic-password item without exposing its value.

    :param operation: Fixed security find or delete operation.
    :type operation: str
    :param service: One of the two configuration services.
    :type service: str
    :return: Whether an item was found or deleted; false means absent.
    :rtype: bool
    :raises OSError: If the command cannot be started.
    :raises RuntimeError: If Keychain access fails.
    """

    if operation not in ("find", "delete") or service not in SERVICES:
        raise ValueError("Unsupported configuration Keychain operation")
    result = subprocess.run(  # noqa: S603 -- Fixed tool and allowlisted operation.
        [
            "/usr/bin/security",
            f"{operation}-generic-password",
            "-s",
            service,
            "-a",
            ACCOUNT,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
        check=False,
    )
    if result.returncode == 44:
        return False
    if result.returncode != 0:
        raise RuntimeError(
            f"Keychain {operation} failed for {service} "
            f"(exit {result.returncode}); reset may be incomplete"
        )
    return True


def reset_settings(
    home: Path,
    *,
    include_current: bool = False,
) -> None:
    """
    Remove only explicitly selected settings and their shared keys.

    :param home: Current user's home directory.
    :type home: pathlib.Path
    :param include_current: Permission to reset current settings too.
    :type include_current: bool
    :return: None.
    :rtype: None
    :raises OSError: If file validation or removal fails.
    :raises RuntimeError: If current settings exist or Keychain fails.
    """

    paths = configuration_files(home)
    existing = [path for path in paths if check_file(path, home)]
    if any(path != paths[0] for path in existing) and not include_current:
        raise RuntimeError(
            "Current settings also use these keys. Nothing was removed. "
            "Current settings require a separate confirmation."
        )
    present_services = [
        service for service in SERVICES if keychain_command("find", service)
    ]
    for path in existing:
        check_file(path, home)
        path.unlink()
        print(f"Removed settings file: {path}", flush=True)
    _delete_present_keys(present_services)


def _delete_present_keys(present_services: list[str]) -> None:
    """
    Delete the configuration keys found during preflight.

    :param present_services: Exact configuration service names found.
    :type present_services: list[str]
    :return: None.
    :rtype: None
    """

    for service in present_services:
        if keychain_command("delete", service):
            print(f"Removed Keychain entry: {service}", flush=True)
        else:
            print(f"Keychain entry already absent: {service}", flush=True)


def _confirm_reset(include_current: bool) -> bool:
    """
    Require a second opt-in before removing current settings.

    :param include_current: Whether current settings are affected.
    :type include_current: bool
    :return: Whether all required confirmations were given.
    :rtype: bool
    """

    if input(
        "Reset settings and shared configuration keys? [y/N]: "
    ).strip() not in ("y", "Y"):
        return False
    if not include_current:
        return True
    print(
        "Current/development settings use the same keys. "
        "Resetting also discards their preferences and approvals."
    )
    return input("Also reset these settings? [y/N]: ").strip() in ("y", "Y")


def main() -> int:
    """
    Preview exact targets and ask before resetting shared settings.

    :return: Zero on preview/success, one on refusal or reset failure.
    :rtype: int
    """

    if len(sys.argv) != 1:
        print(
            "This script accepts no arguments. Run it without options.",
            file=sys.stderr,
        )
        return 1
    home = Path.home()
    old, current, previous = configuration_files(home)
    print(f"Old settings: {old}")
    print(f"Current settings: {current}")
    print(f"Former development settings: {previous}")
    print(f"Keychain: {', '.join(SERVICES)}; account: {ACCOUNT}")
    print(
        "Helper keys, history, logs and other files are not removed.\n"
        "Quit both old and new swiftGuard apps before applying this reset."
    )
    try:
        existing = [
            path for path in (old, current, previous) if check_file(path, home)
        ]
        for path in existing:
            print(f"Existing settings file: {path}")
        print("Preview only so far; no Keychain access or deletions.")
        include_current = any(path != old for path in existing)
        if not _confirm_reset(include_current):
            print("Reset cancelled; nothing was removed.")
            return 0
        if sys.platform != "darwin":
            raise RuntimeError("Applying a reset requires macOS Keychain")
        reset_settings(home, include_current=include_current)
    except (
        OSError,
        RuntimeError,
        subprocess.TimeoutExpired,
        EOFError,
        KeyboardInterrupt,
    ) as error:
        print(f"Settings reset failed: {error}", file=sys.stderr)
        return 1
    print("Selected settings reset. The next launch can use fresh defaults.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
