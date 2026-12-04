#!/usr/bin/env python3

"""
tests/client_test.py: Test the client with a simulation server.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

# Imports.
import asyncio
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from client import HelperClient, ProtocolError, UncertainOutcome

ROOT = Path(__file__).resolve().parents[1]


class ClientTests(unittest.IsolatedAsyncioTestCase):
    """
    Exercise the client against an unprivileged simulation server.
    """

    async def asyncSetUp(self) -> None:
        """
        Create isolated policy, files and a ready simulation socket.

        :return: None.
        :rtype: None
        """

        self.assertNotEqual(os.geteuid(), 0, "Never run helper tests as root")
        self.directory = tempfile.TemporaryDirectory(
            prefix="sg-client-", dir=ROOT / "target"
        )
        self.workspace = tempfile.TemporaryDirectory(dir=ROOT / "target")
        relative_directory = Path(os.path.relpath(self.directory.name))
        self.path = Path(self.directory.name) / "helper.sock"
        relative_socket = relative_directory / "helper.sock"
        self.config = Path(self.directory.name) / "policy.json"
        policy = json.loads(
            (ROOT / "tests/fixtures/development-policy.test.json").read_text()
        )
        policy.update(
            uid=os.geteuid(),
            gid=os.getegid(),
            filesystem_roots=[self.workspace.name],
            allow_shutdown=True,
            allow_hibernate=True,
        )
        self.config.write_text(json.dumps(policy))
        self.process = await asyncio.to_thread(
            subprocess.Popen,
            [
                str(ROOT / "target/debug/swiftguardhelper"),
                "--test-server",
                str(self.config),
                str(relative_directory),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(3):
                while True:
                    self.assertIsNone(self.process.poll())
                    try:
                        _, writer = await asyncio.open_unix_connection(
                            relative_socket
                        )
                    except (FileNotFoundError, ConnectionRefusedError):
                        await asyncio.sleep(0.01)
                    else:
                        writer.close()
                        await writer.wait_closed()
                        break
        except BaseException:
            self.process.kill()
            self.process.wait()
            self.directory.cleanup()
            self.workspace.cleanup()
            raise
        # macOS socket paths cannot fit this workspace's absolute path.
        # Keep the security checks, then use an equivalent relative path
        # only for the fixture connection.
        open_connection = asyncio.open_unix_connection

        async def open_fixture(
            path: Path | str, *, limit: int
        ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
            """
            Use the shorter equivalent socket path for this fixture.

            :param path: Requested socket path.
            :type path: pathlib.Path or str
            :param limit: Stream buffer limit requested by the client.
            :type limit: int
            :return: Reader and writer for the fixture connection.
            :rtype: tuple[asyncio.StreamReader, asyncio.StreamWriter]
            """

            return await open_connection(
                relative_socket if path == self.path else path, limit=limit
            )

        patcher = mock.patch.object(
            asyncio, "open_unix_connection", open_fixture
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = HelperClient(self.path, simulation=True)

    async def asyncTearDown(self) -> None:
        """
        Stop the fixture server and remove temporary test files.

        :return: None.
        :rtype: None
        """

        self.client.close()
        self.process.terminate()
        try:
            await asyncio.to_thread(self.process.wait, 2)
        except subprocess.TimeoutExpired:
            self.process.kill()
            await asyncio.to_thread(self.process.wait)
        self.directory.cleanup()
        self.workspace.cleanup()

    async def test_real_socket_login_queries_and_simulated_actions(
        self,
    ) -> None:
        """
        Exercise login, queries and inert actions over the real socket.

        :return: None.
        :rtype: None
        """

        login = await self.client.connect()
        self.assertIs(login["data"]["simulation"], True)
        for command in ("STATUS", "VERSION", "HELP"):
            result = await self.client.request(command)
            self.assertEqual(result["outcome"], "completed")
        for command in ("SHUTDOWN", "HIBERNATE"):
            result = await self.client.request(command)
            self.assertEqual(result["outcome"], "simulated")
        sentinel = Path(self.workspace.name) / "sentinel"
        sentinel.write_bytes(b"synthetic data, must remain unchanged")
        for command in ("SHRED", "PERMISSIONS"):
            result = await self.client.request(command, paths=[str(sentinel)])
            self.assertEqual(result["outcome"], "simulated")
        self.assertEqual(
            sentinel.read_bytes(), b"synthetic data, must remain unchanged"
        )
        await self.client.request("LOGOUT")

    async def test_replay_is_not_reissued_or_reported_as_completed(
        self,
    ) -> None:
        """
        A repeated request ID must produce an uncertain replay outcome.

        :return: None.
        :rtype: None
        """

        await self.client.connect()
        identifier = "0" * 32
        first = await self.client.request("HIBERNATE", request_id=identifier)
        second = await self.client.request("HIBERNATE", request_id=identifier)
        self.assertEqual(first["outcome"], "simulated")
        self.assertEqual(second["outcome"], "unknown")
        self.assertEqual(second["code"], "duplicate_do_not_retry")

    async def test_production_client_rejects_an_unprivileged_server(
        self,
    ) -> None:
        """
        Production authentication must reject the simulation server.

        :return: None.
        :rtype: None
        """

        production = HelperClient(self.path)
        with self.assertRaises(ProtocolError):
            await production.connect()
        production.close()

    async def test_invalid_requests_are_rejected_locally(self) -> None:
        """
        Invalid commands, paths and IDs must not reach the server.

        :return: None.
        :rtype: None
        """

        await self.client.connect()
        for command in ("FILEVAULT", "SLEEP", "unknown"):
            with self.assertRaises(ValueError):
                await self.client.request(command)
        with self.assertRaises(ValueError):
            await self.client.request("SHRED", paths=[])
        with self.assertRaises(ValueError):
            await self.client.request("STATUS", request_id="invalid")

    async def test_lost_destructive_reply_is_explicitly_uncertain(
        self,
    ) -> None:
        """
        A lost action reply remains uncertain and closes the session.

        :return: None.
        :rtype: None
        """

        await self.client.connect()
        # The deadline expires after the command has been handed to the
        # transport. Only the simulation server receives the request.
        with self.assertRaises(UncertainOutcome) as raised:
            await self.client.request("HIBERNATE", timeout=1e-12)
        self.assertEqual(len(raised.exception.request_id), 32)
        with self.assertRaises(ProtocolError):
            await self.client.request("STATUS")

    async def test_concurrent_queries_are_serialized(self) -> None:
        """
        Concurrent requests receive distinct IDs and complete in order.

        :return: None.
        :rtype: None
        """

        await self.client.connect()
        responses = await asyncio.gather(
            *(self.client.request("STATUS") for _ in range(12))
        )
        self.assertEqual(len({result["id"] for result in responses}), 12)
        self.assertTrue(
            all(result["outcome"] == "completed" for result in responses)
        )
