#!/usr/bin/env python3

"""
platform/test_helper_client.py: Verify bounded local protocol exchanges.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import asyncio
import json
import os
import runpy
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.platform.helper_client import (
    MAX_FRAME,
    HelperClient,
    ProtocolError,
    UncertainOutcome,
    _validate_response,
)


class ResponseValidationTests(unittest.TestCase):
    """
    Validate protocol replies independently of a socket or helper.
    """

    def test_workspace_client_preserves_public_exports(self) -> None:
        """
        Preserve the compatibility module without opening a connection.

        :return: None.
        :rtype: None
        """

        from core.platform import helper_client

        path = (
            Path(__file__).resolve().parents[4]
            / "swiftguardhelper"
            / "client.py"
        )
        with patch.object(sys, "path", sys.path.copy()):
            namespace = runpy.run_path(str(path))
        expected = {
            "HelperClient",
            "HelperResponse",
            "ProtocolError",
            "UncertainOutcome",
        }
        self.assertEqual(set(namespace["__all__"]), expected)
        for name in expected:
            with self.subTest(export=name):
                self.assertIs(namespace[name], getattr(helper_client, name))

    def test_response_shape_and_correlation(self) -> None:
        """
        Reject ambiguous, malformed or uncorrelated responses.

        :return: None.
        :rtype: None
        """

        valid = {
            "protocol": 2,
            "id": "a" * 32,
            "command": "STATUS",
            "outcome": "completed",
            "code": "ok",
            "data": {},
        }
        self.assertEqual(
            _validate_response(
                json.dumps(valid).encode(),
                "a" * 32,
                "STATUS",
                simulation=False,
            ),
            valid,
        )
        for field, value in (
            ("protocol", True),
            ("protocol", 3),
            ("id", "b" * 32),
            ("command", "EXIT"),
            ("outcome", "invalid"),
            ("outcome", 1),
            ("code", None),
            ("data", []),
        ):
            with self.subTest(field=field, value=value):
                reply = valid | {field: value}
                with self.assertRaises(ProtocolError):
                    _validate_response(
                        json.dumps(reply).encode(),
                        "a" * 32,
                        "STATUS",
                        simulation=False,
                    )
        for raw in (
            json.dumps(valid | {"extra": 1}).encode(),
            json.dumps(
                {key: value for key, value in valid.items() if key != "data"}
            ).encode(),
            b"[]",
            b'{"protocol":2,"protocol":2}',
            b'{"data":{"x":1,"x":2}}',
            b'{"data":{"x":NaN}}',
        ):
            with self.subTest(raw=raw), self.assertRaises(ProtocolError):
                _validate_response(raw, "a" * 32, "STATUS", simulation=False)

    def test_execution_outcomes(self) -> None:
        """
        Preserve simulation and submitted-command restrictions.

        :return: None.
        :rtype: None
        """

        for command, outcome, simulation, accepted in (
            ("STATUS", "submitted", False, False),
            ("SHUTDOWN", "submitted", False, True),
            ("HIBERNATE", "submitted", False, True),
            ("STATUS", "simulated", False, False),
            ("SHRED", "simulated", True, True),
            ("SHRED", "completed", True, False),
            ("SHUTDOWN", "submitted", True, False),
            ("EXIT", "completed", True, True),
            ("SHRED", "failed", True, True),
            ("SHRED", "unknown", True, True),
        ):
            with self.subTest(
                command=command, outcome=outcome, simulation=simulation
            ):
                raw = json.dumps(
                    {
                        "protocol": 2,
                        "id": "a" * 32,
                        "command": command,
                        "outcome": outcome,
                        "code": "ok",
                        "data": {},
                    }
                ).encode()
                if accepted:
                    self.assertEqual(
                        _validate_response(
                            raw, "a" * 32, command, simulation=simulation
                        )["outcome"],
                        outcome,
                    )
                else:
                    with self.assertRaises(ProtocolError):
                        _validate_response(
                            raw, "a" * 32, command, simulation=simulation
                        )


@unittest.skipUnless(sys.platform == "darwin", "macOS peer credentials")
class HelperClientTests(unittest.IsolatedAsyncioTestCase):
    """
    Use a private, explicitly simulated socket with no privileged calls.
    """

    async def asyncSetUp(self) -> None:
        """
        Start a synthetic protocol peer owned by the test user.

        :return: None.
        :rtype: None
        """

        self.temporary = tempfile.TemporaryDirectory(
            prefix=".sg-wire-", dir="."
        )
        self.path = Path(self.temporary.name).absolute() / "helper.sock"
        self.mode = "valid"
        self.calls: list[str] = []
        self.login_health_only = False
        self.server = await asyncio.start_unix_server(
            self.peer, path=self.path.relative_to(Path.cwd())
        )
        original_connect = asyncio.open_unix_connection

        async def local_connect(
            path: Path,
            *,
            limit: int,
        ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
            """
            Keep the AF_UNIX address below macOS's short path limit.

            :param path: Fully checked fixture path.
            :type path: pathlib.Path
            :param limit: Client stream limit.
            :type limit: int
            :return: Connected fixture streams.
            :rtype: tuple[asyncio.StreamReader, asyncio.StreamWriter]
            """

            return await original_connect(
                path.relative_to(Path.cwd()), limit=limit
            )

        connection_patch = patch.object(
            asyncio, "open_unix_connection", local_connect
        )
        connection_patch.start()
        self.addCleanup(connection_patch.stop)
        self.path.chmod(0o600)
        self.client = HelperClient(self.path, simulation=True)

    async def asyncTearDown(self) -> None:
        """
        Close only the private fixture transport and temporary files.

        :return: None.
        :rtype: None
        """

        self.client.close()
        self.server.close()
        await self.server.wait_closed()
        self.temporary.cleanup()

    async def peer(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        """
        Fragment controlled replies without executing commands.

        :param reader: Fixture input stream.
        :type reader: asyncio.StreamReader
        :param writer: Fixture output stream.
        :type writer: asyncio.StreamWriter
        :return: None.
        :rtype: None
        """

        try:
            while True:
                size = struct.unpack(">I", await reader.readexactly(4))[0]
                request = json.loads(await reader.readexactly(size))
                command = request["command"]["name"]
                self.calls.append(command)
                if command == "LOGIN":
                    self.login_health_only = request["command"].get(
                        "health_only", False
                    )
                response = {
                    "protocol": 2,
                    "id": request["id"],
                    "command": command,
                    "outcome": (
                        "simulated"
                        if command in {"HIBERNATE", "SHRED"}
                        else "completed"
                    ),
                    "code": "ok",
                    "data": {"simulation": True},
                }
                if command != "LOGIN":
                    if self.mode == "lost":
                        return
                    if self.mode == "wrong_id":
                        response["id"] = "0" * 32
                    if self.mode == "wrong_command":
                        response["command"] = "EXIT"
                    if self.mode == "invalid_outcome":
                        response["outcome"] = "completed"
                    if self.mode == "oversized":
                        writer.write(struct.pack(">I", MAX_FRAME + 1))
                        await writer.drain()
                        return
                body = json.dumps(response).encode()
                if command != "LOGIN" and self.mode == "duplicate":
                    body = body[:-1] + b', "id": "duplicate"}'
                frame = struct.pack(">I", len(body)) + body
                for position in range(0, len(frame), 3):
                    writer.write(frame[position : position + 3])
                    await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    async def test_read_only_request_timing_is_path_free(self) -> None:
        """
        Measure signing separately from a synthetic protocol round trip.

        :return: None.
        :rtype: None
        """

        await self.client.connect()
        with (
            patch(
                "core.platform.helper_client.perf_counter",
                side_effect=(1.0, 1.125, 2.0, 2.5),
            ),
            self.assertLogs(
                "core.platform.helper_client", level="DEBUG"
            ) as logs,
        ):
            await self.client.request("STATUS")
        self.assertEqual(len(logs.output), 2)
        self.assertIn(
            "command=STATUS phase=sign elapsed_ms=125.0", logs.output[0]
        )
        self.assertIn(
            "command=STATUS phase=round_trip elapsed_ms=500.0",
            logs.output[1],
        )
        self.assertNotIn(str(self.path), "\n".join(logs.output))

    async def test_fragmented_matching_frames_and_read_only_login(
        self,
    ) -> None:
        """
        Assemble exact frames without interpreting recv boundaries.

        :return: None.
        :rtype: None
        """

        await self.client.connect()
        reply = await self.client.request("STATUS")
        self.assertEqual(reply["command"], "STATUS")
        self.assertEqual(self.calls, ["LOGIN", "STATUS"])
        self.assertFalse(self.login_health_only)

    async def test_health_only_is_an_explicit_login_option(self) -> None:
        """
        Send the signed restriction only for a health LOGIN.

        :return: None.
        :rtype: None
        """

        for invalid in (1, "true", None):
            with self.assertRaises(ValueError):
                await self.client.connect(health_only=invalid)
        self.assertEqual(self.calls, [])
        await self.client.connect(health_only=True)
        self.assertTrue(self.login_health_only)
        await self.client.request("STATUS")
        for invalid in (1, "true", None):
            with self.assertRaises(ValueError):
                await self.client.request("LOGIN", health_only=invalid)
        with self.assertRaises(ValueError):
            await self.client.request("STATUS", health_only=True)
        self.assertEqual(self.calls, ["LOGIN", "STATUS"])

    async def test_mismatched_duplicate_and_oversized_replies_fail(
        self,
    ) -> None:
        """
        Reject uncorrelated or ambiguous messages and retire transport.

        :return: None.
        :rtype: None
        """

        for mode in ("wrong_id", "wrong_command", "duplicate", "oversized"):
            self.client = HelperClient(self.path, simulation=True)
            await self.client.connect()
            self.mode = mode
            with self.assertRaises(ProtocolError):
                await self.client.request("STATUS")
            self.mode = "valid"
            with self.assertRaises(ProtocolError):
                await self.client.request("STATUS")

    async def test_lost_mutation_reply_is_uncertain_without_replay(
        self,
    ) -> None:
        """
        Send a simulated command once and never reconnect automatically.

        :return: None.
        :rtype: None
        """

        await self.client.connect()
        self.mode = "lost"
        with self.assertRaises(UncertainOutcome) as result:
            await self.client.request("HIBERNATE")
        self.assertEqual(len(result.exception.request_id), 32)
        self.assertEqual(self.calls.count("HIBERNATE"), 1)
        with self.assertRaises(ProtocolError):
            await self.client.request("STATUS")

    async def test_invalid_mutation_reply_is_uncertain_without_replay(
        self,
    ) -> None:
        """
        Retire a sent mutation if its simulated outcome is invalid.

        :return: None.
        :rtype: None
        """

        await self.client.connect()
        self.mode = "invalid_outcome"
        with self.assertRaises(UncertainOutcome) as result:
            await self.client.request("HIBERNATE")
        self.assertIsInstance(result.exception.__cause__, ProtocolError)
        self.assertEqual(self.calls.count("HIBERNATE"), 1)
        with self.assertRaises(ProtocolError):
            await self.client.request("STATUS")

    async def test_unprivileged_peer_is_not_a_production_helper(
        self,
    ) -> None:
        """
        Never accept the fixture as a live root service.

        :return: None.
        :rtype: None
        """

        self.assertNotEqual(os.geteuid(), 0)
        live = HelperClient(self.path)
        try:
            with self.assertRaises(ProtocolError):
                await live.connect()
        finally:
            live.close()

    async def test_invalid_requests_never_reach_the_wire(self) -> None:
        """
        Reject unsafe shapes before any frame is sent.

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
            await self.client.request("SHRED", paths=["/bad\0path"])
        for force in (1, "true", None):
            with self.assertRaises(ValueError):
                await self.client.request(
                    "SHRED", paths=["/test/file"], force=force
                )
        with self.assertRaises(ValueError):
            await self.client.request("HIBERNATE", force=True)
        with self.assertRaises(ValueError):
            await self.client.request(
                "PERMISSIONS", paths=["/test/file"], force=True
            )
        self.assertEqual(self.calls, ["LOGIN"])
