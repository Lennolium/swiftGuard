#!/usr/bin/env python3

"""
platform/test_protocol_properties.py: Generate inert protocol cases.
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
import unittest

from hypothesis import given, settings
from hypothesis import strategies as st

from core.platform.helper_client import (
    COMMANDS,
    MUTATING,
    ProtocolError,
    _validate_response,
)


class ProtocolPropertyTests(unittest.TestCase):
    """
    Check correlation and execution claims without connecting a socket.
    """

    @settings(max_examples=100, database=None)
    @given(
        field=st.sampled_from(
            ["protocol", "id", "command", "outcome", "code", "data"]
        ),
        duplicate=st.one_of(
            st.none(), st.booleans(), st.integers(), st.text()
        ),
    )
    def test_duplicate_response_fields_are_rejected(
        self,
        field: str,
        duplicate: object,
    ) -> None:
        """
        Reject ambiguous objects even when the first value is valid.

        :param field: Required response field to duplicate.
        :type field: str
        :param duplicate: Generated second value for the field.
        :type duplicate: object
        :return: None.
        :rtype: None
        """

        reply = {
            "protocol": 2,
            "id": "a" * 32,
            "command": "STATUS",
            "outcome": "completed",
            "code": "ok",
            "data": {},
        }
        raw = (
            json.dumps(reply)[:-1]
            + ","
            + json.dumps(field)
            + ":"
            + json.dumps(duplicate)
            + "}"
        ).encode()
        with self.assertRaises(ProtocolError):
            _validate_response(raw, "a" * 32, "STATUS", simulation=False)

    @settings(max_examples=150, database=None)
    @given(
        command=st.sampled_from(sorted(COMMANDS)),
        outcome=st.sampled_from(
            ["completed", "submitted", "simulated", "failed", "unknown"]
        ),
        simulation=st.booleans(),
        identifier=st.text(
            alphabet="0123456789abcdef", min_size=32, max_size=32
        ),
    )
    def test_outcome_policy(
        self,
        command: str,
        outcome: str,
        simulation: bool,
        identifier: str,
    ) -> None:
        """
        Accept outcomes consistent with command and simulation scope.

        :param command: Protocol command under test.
        :type command: str
        :param outcome: Claimed execution result.
        :type outcome: str
        :param simulation: Explicit fixture scope.
        :type simulation: bool
        :param identifier: Request correlation identifier.
        :type identifier: str
        :return: None.
        :rtype: None
        """

        reply = {
            "protocol": 2,
            "id": identifier,
            "command": command,
            "outcome": outcome,
            "code": "ok",
            "data": {},
        }
        invalid = (
            (
                outcome == "submitted"
                and command not in {"SHUTDOWN", "HIBERNATE"}
            )
            or (outcome == "simulated" and not simulation)
            or (
                simulation
                and command in MUTATING - {"EXIT"}
                and outcome in {"completed", "submitted"}
            )
        )
        raw = json.dumps(reply).encode()
        if invalid:
            with self.assertRaises(ProtocolError):
                _validate_response(
                    raw, identifier, command, simulation=simulation
                )
        else:
            self.assertEqual(
                _validate_response(
                    raw, identifier, command, simulation=simulation
                ),
                reply,
            )
        with self.assertRaises(ProtocolError):
            _validate_response(
                raw, identifier + "0", command, simulation=simulation
            )

    @settings(max_examples=75, database=None)
    @given(
        version=st.one_of(
            st.booleans(), st.integers().filter(lambda n: n != 2)
        )
    )
    def test_protocol_version_is_exact_integer(
        self,
        version: bool | int,
    ) -> None:
        """
        Reject wrong versions including integer-shaped booleans.

        :param version: Invalid protocol version.
        :type version: bool or int
        :return: None.
        :rtype: None
        """

        raw = json.dumps(
            {
                "protocol": version,
                "id": "a" * 32,
                "command": "STATUS",
                "outcome": "completed",
                "code": "ok",
                "data": {},
            }
        ).encode()
        with self.assertRaises(ProtocolError):
            _validate_response(raw, "a" * 32, "STATUS", simulation=False)

    @settings(max_examples=150, database=None)
    @given(
        field=st.sampled_from(
            ["protocol", "id", "command", "outcome", "code", "data"]
        ),
        invalid=st.one_of(
            st.none(),
            st.booleans(),
            st.one_of(st.integers(max_value=1), st.integers(min_value=3)),
            st.lists(st.integers(), max_size=3),
        ),
    )
    def test_invalid_response_field_types(
        self,
        field: str,
        invalid: object,
    ) -> None:
        """
        Reject generated wrong field types independently of transport.

        :param field: Required response field to replace.
        :type field: str
        :param invalid: Non-string, non-object field value.
        :type invalid: object
        :return: None.
        :rtype: None
        """

        reply: dict[str, object] = {
            "protocol": 2,
            "id": "a" * 32,
            "command": "STATUS",
            "outcome": "completed",
            "code": "ok",
            "data": {},
        }
        reply[field] = invalid
        with self.assertRaises(ProtocolError):
            _validate_response(
                json.dumps(reply).encode(),
                "a" * 32,
                "STATUS",
                simulation=False,
            )
