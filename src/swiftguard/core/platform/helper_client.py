#!/usr/bin/env python3

"""
platform/helper_client.py: Exchange bounded helper protocol-v2 frames.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import re
import socket
import stat
import struct
import uuid
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, TypedDict

from core.platform.helper_identity import (
    IdentityError,
    authenticate_server,
    compiled_application,
    expected_helper,
)
from core.platform.helper_signing import SignedSession, SigningError

if TYPE_CHECKING:
    import asyncio

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

SOCKET = Path(
    "/Library/Application Support/dev.lennolium.swiftguard"
    "/helper-run/helper.sock"
)
MAX_FRAME = 65_536
MUTATING = frozenset(
    {"SHUTDOWN", "HIBERNATE", "SHRED", "PERMISSIONS", "PRIVACY_ACCESS", "EXIT"}
)
COMMANDS = MUTATING | {"LOGIN", "LOGOUT", "STATUS", "VERSION", "HELP"}
LOGGER = logging.getLogger(__name__)


class HelperResponse(TypedDict):
    """
    Represent a strictly validated and correlated protocol reply.
    """

    protocol: int
    id: str
    command: str
    outcome: str
    code: str
    data: dict[str, object]


class ProtocolError(Exception):
    """
    Reject peers that fail protocol or local identity requirements.
    """


def validate_release(response: HelperResponse) -> None:
    """
    Require the same release headers without importing the Qt config.

    :param response: Authenticated LOGIN or VERSION reply.
    :type response: HelperResponse
    :return: None.
    :rtype: None
    :raises ProtocolError: Release version or build does not match.
    """

    if (
        response["outcome"] != "completed"
        or response["code"] != "ok"
        or response["data"].get("version") != __version__
        or response["data"].get("build") != __build__
    ):
        LOGGER.error("Helper release version or build mismatch")
        raise ProtocolError("Helper release version or build mismatch")


class UncertainOutcome(Exception):
    """
    Report potentially executed work that must not be retried.
    """

    def __init__(
        self,
        request_id: str,
    ) -> None:
        """
        Preserve the correlation ID without exposing request contents.

        :param request_id: Potentially dispatched mutation ID.
        :type request_id: str
        :return: None.
        :rtype: None
        """

        super().__init__(
            f"Helper outcome unknown; do not retry (id={request_id})"
        )
        self.request_id = request_id


def _peer_uid(connection: socket.socket) -> int:
    """
    Obtain the server UID from kernel peer credentials.

    :param connection: Connected Unix socket.
    :type connection: socket.socket
    :return: Kernel-reported effective UID.
    :rtype: int
    """

    library = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    function = library.getpeereid
    function.argtypes = [
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
    ]
    function.restype = ctypes.c_int
    uid, gid = ctypes.c_uint32(), ctypes.c_uint32()
    if function(connection.fileno(), ctypes.byref(uid), ctypes.byref(gid)):
        raise ProtocolError("Cannot verify helper peer")
    return uid.value


def _check_path(
    path: Path,
    simulation: bool,
) -> None:
    """
    Refuse replaceable sockets and non-root production ancestors.

    :param path: Absolute Unix-socket path.
    :type path: pathlib.Path
    :param simulation: Explicit opt-in to a user-owned fixture service.
    :type simulation: bool
    :return: None.
    :rtype: None
    """

    if not path.is_absolute() or path != Path(os.path.normpath(path)):
        raise ProtocolError("An absolute normalized socket path is required")
    for parent in reversed(path.parents):
        metadata = parent.lstat()
        if not stat.S_ISDIR(metadata.st_mode):
            raise ProtocolError("Socket ancestors must be real directories")
        if not simulation and (
            metadata.st_uid != 0 or metadata.st_mode & 0o022
        ):
            raise ProtocolError("Socket ancestors must be root-controlled")
    metadata = path.lstat()
    if (
        not stat.S_ISSOCK(metadata.st_mode)
        or metadata.st_uid != os.geteuid()
        or metadata.st_mode & 0o077
    ):
        raise ProtocolError("Socket ownership or permissions are invalid")


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """
    Reject duplicate JSON keys at every nesting level.

    :param pairs: Decoder-provided key-value pairs.
    :type pairs: list[tuple[str, object]]
    :return: Unambiguous object.
    :rtype: dict[str, object]
    """

    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError("Duplicate response field")
        result[key] = value
    return result


def _invalid_constant(value: str) -> object:
    """
    Reject nonstandard JSON constants.

    :param value: Invalid numeric constant.
    :type value: str
    :return: Never returns.
    :rtype: object
    :raises ProtocolError: Always.
    """

    raise ProtocolError("Non-JSON numeric constant")


def _response_matches_request(
    response: dict[str, object],
    identifier: str,
    command: str,
) -> bool:
    """
    Verify exact envelope fields and correlation, rejecting bool IDs.

    :param response: Decoded response object.
    :type response: dict[str, object]
    :param identifier: Expected request correlation ID.
    :type identifier: str
    :param command: Expected command.
    :type command: str
    :return: Whether the response envelope matches the request.
    :rtype: bool
    """

    return (
        response.keys()
        == {"protocol", "id", "command", "outcome", "code", "data"}
        and type(response["protocol"]) is int
        and response["protocol"] == 2
        and response["id"] == identifier
        and response["command"] == command
    )


def _response_fields_are_typed(response: dict[str, object]) -> bool:
    """
    Require the response's outcome, code and data container types.

    :param response: Decoded response object.
    :type response: dict[str, object]
    :return: Whether fields have the protocol's expected types.
    :rtype: bool
    """

    return (
        isinstance(response["outcome"], str)
        and response["outcome"]
        in {"completed", "submitted", "simulated", "failed", "unknown"}
        and isinstance(response["code"], str)
        and isinstance(response["data"], dict)
    )


def _execution_outcome_is_valid(
    response: dict[str, object],
    command: str,
    simulation: bool,
) -> bool:
    """
    Enforce which commands may report submission or simulated execution.

    :param response: Typed response object.
    :type response: dict[str, object]
    :param command: Expected command.
    :type command: str
    :param simulation: Whether the connection is a simulation.
    :type simulation: bool
    :return: Whether its outcome is permitted for this command and mode.
    :rtype: bool
    """

    return not (
        (
            response["outcome"] == "submitted"
            and command not in {"SHUTDOWN", "HIBERNATE"}
        )
        or (response["outcome"] == "simulated" and not simulation)
        or (
            simulation
            and command in MUTATING - {"EXIT"}
            and response["outcome"] in {"completed", "submitted"}
        )
    )


def _validate_response(
    raw: bytes,
    identifier: str,
    command: str,
    *,
    simulation: bool,
) -> HelperResponse:
    """
    Decode and validate a response against its authenticated request.

    :param raw: Bounded response frame body.
    :type raw: bytes
    :param identifier: Expected request correlation ID.
    :type identifier: str
    :param command: Expected command.
    :type command: str
    :param simulation: Whether the connection is a simulation.
    :type simulation: bool
    :return: Validated and correlated response.
    :rtype: HelperResponse
    :raises ProtocolError: Response fields or outcome are invalid.
    """

    response: object = json.loads(
        raw,
        object_pairs_hook=_object,
        parse_constant=_invalid_constant,
    )
    if (
        not isinstance(response, dict)
        or not _response_matches_request(response, identifier, command)
        or not _response_fields_are_typed(response)
    ):
        raise ProtocolError("Response does not match request")
    if not _execution_outcome_is_valid(response, command, simulation):
        raise ProtocolError("Invalid execution outcome")
    return {
        "protocol": 2,
        "id": identifier,
        "command": command,
        "outcome": response["outcome"],
        "code": response["code"],
        "data": response["data"],
    }


class HelperClient:
    """
    Serialize bounded requests without reconnecting or replaying.
    """

    def __init__(
        self,
        path: Path = SOCKET,
        *,
        simulation: bool = False,
    ) -> None:
        """
        Prepare inert transport without touching the service.

        :param path: Explicit local service endpoint.
        :type path: pathlib.Path
        :param simulation: Permit only an explicit fixture service.
        :type simulation: bool
        :return: None.
        :rtype: None
        """

        import asyncio

        self.path = path
        self.simulation = simulation
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._identity_verified = False
        self._signer: SignedSession | None = None
        self._lock = asyncio.Lock()

    async def connect(
        self,
        *,
        health_only: bool = False,
    ) -> HelperResponse:
        """
        Verify server identity and complete the initial LOGIN.

        :param health_only: Restrict the socket to read-only health.
        :type health_only: bool
        :return: Correlated login response.
        :rtype: HelperResponse
        """

        import asyncio

        if type(health_only) is not bool:
            raise ValueError("Invalid health-only option")
        if self._writer is not None:
            raise ProtocolError("Already connected")
        try:
            digest = expected_helper()
        except IdentityError as error:
            raise ProtocolError(str(error)) from None
        if digest is not None and (
            (
                self.simulation
                and (self.path == SOCKET or compiled_application())
            )
            or (not self.simulation and self.path != SOCKET)
        ):
            raise ProtocolError("Production helper endpoint or mode mismatch")
        _check_path(self.path, self.simulation)
        async with asyncio.timeout(5):
            reader, writer = await asyncio.open_unix_connection(
                self.path, limit=MAX_FRAME + 4
            )
        self._reader, self._writer = reader, writer
        try:
            connection = writer.get_extra_info("socket")
            if connection is None or _peer_uid(connection) != (
                os.geteuid() if self.simulation else 0
            ):
                raise ProtocolError("Unexpected helper identity")
            if digest is not None and not self.simulation:
                await self._setup_signing(connection, digest, reader)
            if self._writer is not writer:
                raise ProtocolError("Helper connection retired")
            self._identity_verified = True
            response = (
                await self.request("LOGIN", health_only=True)
                if health_only
                else await self.request("LOGIN")
            )
            if (
                response["outcome"] != "completed"
                or response["code"] != "ok"
                or response["data"].get("simulation") is not self.simulation
            ):
                raise ProtocolError("Helper login or execution mode mismatch")
            if not self.simulation:
                validate_release(response)
            return response
        except BaseException:
            self.close()
            raise

    async def _setup_signing(
        self,
        connection: socket.socket,
        digest: str,
        reader: asyncio.StreamReader,
    ) -> None:
        """
        Authenticate the server before reading its bounded challenge.

        :param connection: Borrowed connected transport socket.
        :type connection: socket.socket
        :param digest: Expected helper code identity.
        :type digest: str
        :param reader: Reader owned by the active connection.
        :type reader: asyncio.StreamReader
        :return: None.
        :rtype: None
        """

        import asyncio

        # No LOGIN bytes precede off-loop Security validation.
        # The worker keeps its duplicate after a timeout.
        try:
            async with asyncio.timeout(5):
                started = perf_counter()
                await authenticate_server(connection, digest)
                elapsed_ms = (perf_counter() - started) * 1000
                LOGGER.debug(
                    "Helper connection timing: phase=server_identity "
                    f"elapsed_ms={elapsed_ms:.1f}"
                )
        except (IdentityError, TimeoutError) as error:
            raise ProtocolError(
                "Production helper authentication failed"
            ) from error
        try:
            async with asyncio.timeout(10):
                size = struct.unpack(">I", await reader.readexactly(4))[0]
                if not 0 < size <= 512:
                    raise ProtocolError(
                        "Invalid helper signing challenge size"
                    )
                nonce = _signing_nonce(await reader.readexactly(size))
                started = perf_counter()
                self._signer = await SignedSession.open(nonce)
                elapsed_ms = (perf_counter() - started) * 1000
                LOGGER.debug(
                    "Helper connection timing: phase=signing_key "
                    f"elapsed_ms={elapsed_ms:.1f}"
                )
        except (SigningError, TimeoutError) as error:
            raise ProtocolError(
                "Production helper signing setup failed"
            ) from error

    def close(self) -> None:
        """
        Close transport without waiting or claiming cancellation.

        :return: None.
        :rtype: None
        """

        writer, self._writer = self._writer, None
        self._reader = None
        self._identity_verified = False
        self._signer = None
        if writer is not None:
            writer.close()

    async def request(
        self,
        command: str,
        *,
        paths: list[str] | None = None,
        request_id: str | None = None,
        timeout: float = 10,
        force: bool = False,
        health_only: bool = False,
    ) -> HelperResponse:
        """
        Exchange one correlated frame with an absolute deadline.

        :param command: Fixed protocol command.
        :type command: str
        :param paths: Explicit file-operation paths.
        :type paths: list[str] or None
        :param request_id: Stable mutation ID, generated when omitted.
        :type request_id: str or None
        :param timeout: Maximum exchange duration in seconds.
        :type timeout: float
        :param force: SHRED-only consent to force-close user apps.
        :type force: bool
        :param health_only: LOGIN-only read-only connection restriction.
        :type health_only: bool
        :return: Strictly validated correlated response.
        :rtype: HelperResponse
        """

        import asyncio

        _validate_request(command, paths, force, health_only)
        identifier: str = (
            request_id if request_id is not None else uuid.uuid4().hex
        )
        body: bytes = _request_frame(
            command, paths, identifier, timeout, force, health_only
        )
        async with self._lock:
            reader, writer = self._reader, self._writer
            if reader is None or writer is None or not self._identity_verified:
                raise ProtocolError("Not connected")
            sent: bool = False
            try:
                async with asyncio.timeout(timeout):
                    timed = command in ("LOGIN", "STATUS", "PRIVACY_ACCESS")
                    started = perf_counter()
                    if self._signer is not None:
                        try:
                            body = await self._signer.encode(body)
                        except SigningError as error:
                            raise ProtocolError(
                                "Helper request signing failed"
                            ) from error
                        if len(body) > MAX_FRAME:
                            raise ProtocolError("Signed frame too large")
                    if timed:
                        elapsed_ms = (perf_counter() - started) * 1000
                        LOGGER.debug(
                            f"Helper request timing: command={command} "
                            "phase=sign "
                            f"elapsed_ms={elapsed_ms:.1f}"
                        )
                    started = perf_counter()
                    sent = True
                    writer.write(struct.pack(">I", len(body)) + body)
                    await writer.drain()
                    size = struct.unpack(">I", await reader.readexactly(4))[0]
                    if not 0 < size <= MAX_FRAME:
                        raise ProtocolError("Invalid response size")
                    raw = await reader.readexactly(size)
                    if timed:
                        elapsed_ms = (perf_counter() - started) * 1000
                        LOGGER.debug(
                            f"Helper request timing: command={command} "
                            "phase=round_trip "
                            f"elapsed_ms={elapsed_ms:.1f}"
                        )
                response: HelperResponse = _validate_response(
                    raw, identifier, command, simulation=self.simulation
                )
                if command in {"LOGOUT", "EXIT"}:
                    self.close()
                return response
            except BaseException as error:
                self.close()
                if isinstance(error, asyncio.CancelledError):
                    if sent and command in MUTATING:
                        error.add_note(
                            f"Outcome unknown; do not retry (id={identifier})"
                        )
                    raise
                if sent and command in MUTATING:
                    raise UncertainOutcome(identifier) from error
                raise


def _signing_nonce(raw: bytes) -> bytes:
    """
    Decode only the fixed version-one initial signing challenge.

    :param raw: Bounded challenge frame payload.
    :type raw: bytes
    :return: Validated challenge nonce.
    :rtype: bytes
    """

    challenge: object = json.loads(
        raw, object_pairs_hook=_object, parse_constant=_invalid_constant
    )
    if (
        not isinstance(challenge, dict)
        or challenge.keys() != {"signing", "challenge", "sequence"}
        or type(challenge["signing"]) is not int
        or challenge["signing"] != 1
        or type(challenge["sequence"]) is not int
        or challenge["sequence"] != 0
        or not isinstance(challenge["challenge"], str)
        or re.fullmatch(r"[0-9a-f]{64}", challenge["challenge"]) is None
    ):
        raise ProtocolError("Invalid helper signing challenge")
    return bytes.fromhex(challenge["challenge"])


def _validate_request(
    command: str,
    paths: list[str] | None,
    force: bool,
    health_only: bool,
) -> None:
    """
    Validate command capabilities and bounded absolute target paths.

    :param command: Requested protocol command.
    :type command: str
    :param paths: Optional filesystem targets.
    :type paths: list[str] or None
    :param force: Explicit SHRED force-close consent.
    :type force: bool
    :param health_only: LOGIN read-only restriction.
    :type health_only: bool
    :return: None.
    :rtype: None
    """

    if type(force) is not bool or (force and command != "SHRED"):
        raise ValueError("Invalid force option")
    if type(health_only) is not bool or (health_only and command != "LOGIN"):
        raise ValueError("Invalid health-only option")
    if command not in COMMANDS or (paths is not None) != (
        command in {"SHRED", "PERMISSIONS"}
    ):
        raise ValueError("Invalid command or paths")
    if paths is not None:
        _validate_paths(paths)


def _validate_paths(paths: list[str]) -> None:
    """
    Enforce the existing count, encoding and path syntax limits.

    :param paths: Explicit filesystem operation targets.
    :type paths: list[str]
    :return: None.
    :rtype: None
    """

    if not 1 <= len(paths) <= 32 or any(
        not isinstance(path, str)
        or not path.startswith("/")
        or "\0" in path
        or len(path.encode("utf-8")) > 4096
        for path in paths
    ):
        raise ValueError("Invalid paths")


def _request_frame(
    command: str,
    paths: list[str] | None,
    identifier: str,
    timeout: float,
    force: bool,
    health_only: bool,
) -> bytes:
    """
    Encode validated command fields and enforce the wire-frame limit.

    :param command: Validated command name.
    :type command: str
    :param paths: Validated optional targets.
    :type paths: list[str] or None
    :param identifier: Correlation ID to validate.
    :type identifier: str
    :param timeout: Maximum exchange duration.
    :type timeout: float
    :param force: Validated force-close consent.
    :type force: bool
    :param health_only: Validated read-only restriction.
    :type health_only: bool
    :return: Bounded encoded frame body.
    :rtype: bytes
    """

    if len(identifier) != 32 or any(
        character not in "0123456789abcdef" for character in identifier
    ):
        raise ValueError("Invalid request ID")
    payload: dict[str, object] = {"name": command}
    if paths is not None:
        payload["paths"] = paths
    if force:
        payload["force"] = True
    if health_only:
        payload["health_only"] = True
    body = json.dumps(
        {"protocol": 2, "id": identifier, "command": payload},
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(body) > MAX_FRAME or not 0 < timeout <= 3605:
        raise ValueError("Invalid frame size or timeout")
    return body


async def _main() -> None:
    """
    Expose only read-only diagnostic commands on the CLI.

    :return: None.
    :rtype: None
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["STATUS", "VERSION", "HELP"])
    parser.add_argument("--socket", type=Path, default=SOCKET)
    parser.add_argument("--simulation", action="store_true")
    arguments = parser.parse_args()
    client = HelperClient(arguments.socket, simulation=arguments.simulation)
    try:
        await client.connect()
        print(json.dumps(await client.request(arguments.command), indent=2))
        await client.request("LOGOUT")
    finally:
        client.close()


if __name__ == "__main__":
    from asyncio import run

    run(_main())
