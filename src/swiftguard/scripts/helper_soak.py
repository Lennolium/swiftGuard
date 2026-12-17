#!/usr/bin/env python3

"""
scripts/helper_soak.py: Stress a test or development helper.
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
import asyncio
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from functools import partial
from pathlib import Path
from threading import Event

from core.platform.helper_client import HelperClient
from core.platform.helper_identity import expected_helper
from core.platform.helper_stress import (
    MAX_ROUNDS,
    PHASES,
    PRODUCTION_BURST,
    SIMULATION_BURST,
    StressReport,
    create_workspace,
    remove_workspace,
    run_stress,
)

HELPER = Path(__file__).resolve().parents[2] / "swiftguardhelper"
POLICY = HELPER / "tests/fixtures/development-policy.test.json"
DENIAL = re.compile(r"connection_denied phase=(\w+)")
CAPACITY = "connection_capacity"


def arguments(values: list[str] | None = None) -> argparse.Namespace:
    """
    Parse bounded run options.

    :param values: Command-line arguments, or None for ``sys.argv``.
    :type values: list[str] or None
    :return: Parsed options.
    :rtype: argparse.Namespace
    """

    parser = argparse.ArgumentParser(
        description=(
            "Repeat authenticated helper rounds with STATUS, PERMISSIONS "
            "and SHRED of private canary files. Never sends power commands."
        )
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--simulation",
        action="store_true",
        default=True,
        help="Start an unprivileged test server (default).",
    )
    mode.add_argument(
        "--development",
        action="store_true",
        help="Use the installed development helper; canaries are shredded.",
    )
    parser.add_argument("--rounds", type=int, default=100)
    parser.add_argument("--min-interval", type=float, default=0.05)
    parser.add_argument("--max-interval", type=float, default=1.5)
    parser.add_argument("--seed", type=int)
    parser.add_argument(
        "--helper",
        type=Path,
        default=HELPER / "target/debug/swiftguardhelper",
        help="Test server executable for simulation mode.",
    )
    options = parser.parse_args(values)
    if not 0 < options.rounds <= MAX_ROUNDS:
        parser.error(f"--rounds must be between 1 and {MAX_ROUNDS}")
    if not 0 <= options.min_interval <= options.max_interval <= 60:
        parser.error("Intervals must satisfy 0 <= min <= max <= 60")
    return options


def server_policy(workspace: Path) -> dict[str, object]:
    """
    Restrict the fixture server to the run's canary directory.

    :param workspace: Private canary directory.
    :type workspace: pathlib.Path
    :return: Simulation policy without power capabilities.
    :rtype: dict[str, object]
    """

    policy: dict[str, object] = json.loads(POLICY.read_text())
    policy.update(
        uid=os.geteuid(),
        gid=os.getegid(),
        filesystem_roots=[str(workspace)],
        allow_shutdown=False,
        allow_hibernate=False,
    )
    return policy


async def wait_for_server(
    process: subprocess.Popen[bytes],
    factory: Callable[[], HelperClient],
) -> None:
    """
    Wait for a complete health handshake so startup logs no denial.

    :param process: Started test server.
    :type process: subprocess.Popen[bytes]
    :param factory: Client factory for the fixture socket.
    :type factory: Callable[[], HelperClient]
    :return: None.
    :rtype: None
    """

    async with asyncio.timeout(5):
        while True:
            if process.poll() is not None:
                raise RuntimeError("Test server exited during startup")
            client = factory()
            try:
                await client.connect(health_only=True)
            except OSError:
                await asyncio.sleep(0.02)
            else:
                return
            finally:
                client.close()


def passed(
    report: StressReport,
    denials: Counter[str],
) -> bool:
    """
    Require a clean run and exactly one refusal per capacity probe.

    :param report: Finished run.
    :type report: StressReport
    :param denials: Server-logged denial phases and capacity refusals.
    :type denials: collections.Counter[str]
    :return: Whether the soak run passed.
    :rtype: bool
    """

    probes = len(report.latencies.get("capacity", ()))
    return (
        report.passed
        and denials[CAPACITY] == probes
        and not any(key != CAPACITY for key in denials)
    )


def print_report(
    report: StressReport,
    denials: Counter[str],
) -> None:
    """
    Show results grouped by phase.

    :param report: Finished run.
    :type report: StressReport
    :param denials: Server-logged denial phases and capacity refusals.
    :type denials: collections.Counter[str]
    :return: None.
    :rtype: None
    """

    print(f"\nRounds: {report.completed}/{report.rounds} passed")
    if report.cancelled:
        print("Run stopped early.")
    for phase in PHASES:
        samples = report.latencies.get(phase)
        if samples:
            print(
                f"  {phase:<12} n={len(samples):<4} "
                f"p50={report.percentile(phase, 0.5):7.1f} ms  "
                f"p95={report.percentile(phase, 0.95):7.1f} ms  "
                f"p99={report.percentile(phase, 0.99):7.1f} ms  "
                f"max={max(samples):7.1f} ms"
            )
    if report.shredded:
        print(f"Canaries shredded and confirmed on disk: {report.shredded}")
    if report.skipped_shredding:
        print(f"Shredding skipped: {report.skipped_shredding}")
    for key, count in sorted(report.failures.items()):
        print(f"  FAIL {key}: {count}")
    for phase, count in sorted(denials.items()):
        if phase == CAPACITY:
            print(f"  Server capacity refusals: {count}")
        else:
            print(f"  Server denial phase={phase}: {count}")
    print("PASS" if passed(report, denials) else "FAIL")


def progress(report: StressReport) -> None:
    """
    Update one terminal line, or log every 50 rounds to a pipe.

    :param report: Running report.
    :type report: StressReport
    :return: None.
    :rtype: None
    """

    failed = sum(report.failures.values())
    text = f"{report.attempted}/{report.rounds} rounds, {failed} failures"
    if sys.stdout.isatty():
        print(f"\r{text}", end="", flush=True)
    elif report.attempted % 50 == 0 or report.attempted == report.rounds:
        print(text, flush=True)


async def soak(options: argparse.Namespace) -> int:
    """
    Run the selected mode and always remove the canary directory.

    :param options: Parsed run options.
    :type options: argparse.Namespace
    :return: Process exit status.
    :rtype: int
    """

    if options.development and expected_helper() is not None:
        print(
            "This source tree is pinned to the production helper, which "
            "accepts only the signed app. Use the in-app self-test "
            "(Option-click Check in Settings).",
            file=sys.stderr,
        )
        return 2
    seed = (
        options.seed if options.seed is not None else secrets.randbelow(2**32)
    )
    print(f"Seed: {seed}", flush=True)
    workspace = create_workspace(Path.home(), ".swiftguard-soak-")
    cancelled = Event()
    denials: Counter[str] = Counter()
    try:
        factory: Callable[[], HelperClient] = HelperClient
        process: subprocess.Popen[bytes] | None = None
        with tempfile.TemporaryDirectory(
            prefix="sg-soak-",
            # Short private 0700 directory: socket paths max ~104 bytes.
            dir=os.path.realpath("/tmp"),  # noqa: S108
        ) as runtime:
            log = Path(runtime) / "server.log"
            try:
                if not options.development:
                    if not options.helper.is_file():
                        print(
                            f"Missing {options.helper}; run cargo build in "
                            "src/swiftguardhelper first.",
                            file=sys.stderr,
                        )
                        return 2
                    policy = Path(runtime) / "policy.json"
                    policy.write_text(json.dumps(server_policy(workspace)))
                    socket = Path(runtime) / "helper.sock"
                    with log.open("wb") as output:
                        process = await asyncio.to_thread(
                            subprocess.Popen,
                            [
                                str(options.helper),
                                "--test-server",
                                str(policy),
                                runtime,
                            ],
                            stdin=subprocess.DEVNULL,
                            stdout=output,
                            stderr=output,
                        )
                    factory = partial(HelperClient, socket, simulation=True)
                    await wait_for_server(process, factory)
                report = await run_stress(
                    factory,
                    options.rounds,
                    workspace=workspace,
                    simulation=not options.development,
                    cancelled=cancelled,
                    interval=(options.min_interval, options.max_interval),
                    seed=seed,
                    progress=progress,
                    # Only the private test server may be filled.
                    burst=(
                        PRODUCTION_BURST
                        if options.development
                        else SIMULATION_BURST
                    ),
                    overflow=not options.development,
                )
            finally:
                cancelled.set()
                if process is not None:
                    process.terminate()
                    try:
                        await asyncio.to_thread(process.wait, 5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        await asyncio.to_thread(process.wait)
            if log.exists():
                text = log.read_text(errors="replace")
                denials.update(DENIAL.findall(text))
                if count := text.count(CAPACITY):
                    denials[CAPACITY] = count
    finally:
        leftovers = remove_workspace(workspace)
    if leftovers and options.development:
        print(f"\nRemoved {leftovers} canaries the helper left behind.")
    print_report(report, denials)
    return 0 if passed(report, denials) else 1


def main(values: list[str] | None = None) -> int:
    """
    Parse options and run the soak test.

    :param values: Command-line arguments, or None for ``sys.argv``.
    :type values: list[str] or None
    :return: Process exit status.
    :rtype: int
    """

    options = arguments(values)
    try:
        return asyncio.run(soak(options))
    except KeyboardInterrupt:
        print("\nSoak test interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
