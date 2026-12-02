#!/usr/bin/env python3

"""
scripts/build_common.py: Shared release build command utilities.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import os
import platform
import shlex
import subprocess  # nosec B404 - No user input.
import sys
import tempfile
from pathlib import Path
from typing import TextIO

ROOT = Path(__file__).resolve().parents[1]
VERBOSE = False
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


def highlight(text: str, color: int, output: TextIO) -> str:
    """
    Emphasize terminal messages without adding escapes to build logs.

    :param text: Message to emphasize.
    :type text: str
    :param color: ANSI foreground color code.
    :type color: int
    :param output: Stream receiving the message.
    :type output: TextIO
    :return: Styled terminal text or unchanged plain text.
    :rtype: str
    """

    if (
            output.isatty()
            and os.environ.get("TERM") not in (None, "", "dumb")
            and not os.environ.get("NO_COLOR")
    ):
        return f"\x1b[1;{color}m{text}\x1b[0m"
    return text


def intel_rust_environment(root: Path = ROOT) -> dict[str, str]:
    """
    Keep Rustup state and proxy executables inside the repository.

    :param root: Application source root.
    :type root: pathlib.Path
    :return: Child-only Rust toolchain locations.
    :rtype: dict[str, str]
    """

    directory = root.parent.parent / "build/intel-rust"
    return {
            "CARGO_HOME": str(directory / "cargo"),
            "RUSTUP_HOME": str(directory / "rustup"),
            "RUSTUP_TOOLCHAIN": "stable",
            "RUSTC": str(directory / "cargo/bin/rustc"),
            }


def run(
        command: list[str],
        cwd: Path,
        *,
        overrides: dict[str, str] | None = None,
        stream: bool = False,
        capture_stderr: bool = False,
        quiet: bool = False,
        passthrough: bool = False,
        root: Path = ROOT,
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
    :param passthrough: Show a nested build's own progress messages.
    :type passthrough: bool
    :param root: Application source root for local Intel tools.
    :type root: pathlib.Path
    :return: Captured stdout, or an empty string when streaming.
    :rtype: str
    """

    command, environment = _prepare_command(command, overrides, root)
    if VERBOSE and not quiet:
        print(f"+ {shlex.join(command)}", flush=True)
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as diagnostics:
        stdout, stderr = _command_streams(
                diagnostics, stream, capture_stderr, passthrough
                )
        try:
            result = subprocess.run(  # nosec B603  # noqa: S603
                    # nosemgrep:
                    # python.lang.security.audit.dangerous-subprocess-use
                    # -tainted-env-args.dangerous-subprocess-use-tainted-env
                    # -args
                    command,
                    cwd=cwd,
                    env=environment,
                    check=True,
                    text=True,
                    stdout=stdout,
                    stderr=stderr,
                    )
        except subprocess.CalledProcessError as error:
            _report_failure(error, diagnostics, command)
            raise
        if VERBOSE and result.stdout and not quiet:
            print(result.stdout, end="", flush=True)
    return result.stdout or ""


def _prepare_command(
        command: list[str], overrides: dict[str, str] | None, root: Path
        ) -> tuple[list[str], dict[str, str]]:
    """
    Resolve Intel tool wrappers and a child-only sanitized environment.

    :param command: Original build argument vector.
    :type command: list[str]
    :param overrides: Explicit child environment values.
    :type overrides: dict[str, str] or None
    :param root: Source root for local Intel tools.
    :type root: pathlib.Path
    :return: Wrapped command and its environment.
    :rtype: tuple[list[str], dict[str, str]]
    """

    environment = _command_environment(command, overrides)
    local_rust = root.parent.parent / "build/intel-rust/cargo/bin/rustup"
    if (
            platform.machine() == "x86_64"
            and command[0] in ("cargo", "rustc")
            and local_rust.is_file()
    ):
        environment.update(intel_rust_environment(root))
        command = [str(local_rust), "run", "stable", *command]
    if platform.machine() == "x86_64" and (
            command[0] == sys.executable
            or Path(command[0]).name == "pyside6-deploy"
    ):
        command = ["/usr/bin/arch", "-x86_64", *command]
    return command, environment


def _command_environment(
        command: list[str], overrides: dict[str, str] | None
        ) -> dict[str, str]:
    """
    Remove inherited loader settings and retain explicit overrides.

    :param command: Command before architecture wrapping.
    :type command: list[str]
    :param overrides: Explicit child-only values.
    :type overrides: dict[str, str] or None
    :return: Sanitized environment with GPG terminal selection.
    :rtype: dict[str, str]
    """

    environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("PYTHON", "DYLD_"))
            }
    if overrides:
        environment.update(overrides)
    if command[0] in ("gpg", "gpg-connect-agent") and sys.stdin.isatty():
        environment["GPG_TTY"] = os.ttyname(sys.stdin.fileno())
    return environment


def _command_streams(
        diagnostics: TextIO,
        stream: bool,
        capture_stderr: bool,
        passthrough: bool
        ) -> tuple[TextIO | int | None, TextIO | int | None]:
    """
    Select subprocess output routing without losing failure diagnostics.

    :param diagnostics: Temporary file retaining hidden tool output.
    :type diagnostics: typing.TextIO
    :param stream: Whether stdout should stream.
    :type stream: bool
    :param capture_stderr: Whether stderr joins stdout.
    :type capture_stderr: bool
    :param passthrough: Whether nested output is displayed directly.
    :type passthrough: bool
    :return: Subprocess stdout and stderr destinations.
    :rtype: tuple[TextIO or int or None, TextIO or int or None]
    """

    show_stream = stream and (VERBOSE or passthrough)
    stdout = (
            None if show_stream else diagnostics if stream else subprocess.PIPE
    )
    stderr = (
            subprocess.STDOUT
            if capture_stderr or (stream and not show_stream)
            else None
            if VERBOSE or passthrough
            else diagnostics
    )
    return stdout, stderr


def _report_failure(
        error: subprocess.CalledProcessError,
        diagnostics: TextIO,
        command: list[str],
        ) -> None:
    """
    Print retained failure output and the exact failed command.

    :param error: Checked subprocess failure.
    :type error: subprocess.CalledProcessError
    :param diagnostics: Retained hidden diagnostics.
    :type diagnostics: typing.TextIO
    :param command: Actual wrapped argument vector.
    :type command: list[str]
    :return: None.
    :rtype: None
    """

    if error.stdout:
        print(error.stdout, end="", file=sys.stderr, flush=True)
    diagnostics.seek(0)
    output = diagnostics.read()
    if output:
        print(output, end="", file=sys.stderr, flush=True)
    label = highlight(
            f"Command failed (exit {error.returncode})", 31, sys.stderr
            )
    print(f"{label}: {shlex.join(command)}", file=sys.stderr, flush=True)
