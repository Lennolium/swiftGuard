#!/usr/bin/env python3

"""
storage/test_roundtrip_properties.py: Generate inert storage snapshots.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import unittest
from dataclasses import replace
from datetime import datetime

from hypothesis import given, settings
from hypothesis import strategies as st

from core.protection.model import Event, Rule
from core.storage.event_store import _decode, _encode
from core.storage.preferences import (
    Preferences,
    decode_preferences,
    encode_preferences,
)


class StorageRoundtripProperties(unittest.TestCase):
    """
    Preserve typed data across serialization without real storage.
    """

    @settings(max_examples=150, database=None)
    @given(
        time=st.datetimes(timezones=st.none()),
        title=st.text(max_size=80),
        detail=st.text(max_size=100),
        sensor=st.text(max_size=40),
        result=st.text(max_size=40),
        alert=st.booleans(),
        armed=st.one_of(st.none(), st.booleans()),
        monitored=st.one_of(st.none(), st.booleans()),
        changes=st.lists(
            st.tuples(
                st.datetimes(timezones=st.none()),
                st.text(max_size=30),
                st.text(max_size=40),
            ),
            max_size=8,
        ),
        grace=st.integers(min_value=0, max_value=120),
        with_rule=st.booleans(),
    )
    def test_event_snapshot_roundtrip(
        self,
        time: datetime,
        title: str,
        detail: str,
        sensor: str,
        result: str,
        alert: bool,
        armed: bool | None,
        monitored: bool | None,
        changes: list[tuple[datetime, str, str]],
        grace: int,
        with_rule: bool,
    ) -> None:
        """
        Preserve event metadata and grouped changes across JSON.

        :return: None.
        :rtype: None
        """

        event = Event(
            time=time,
            title=title,
            detail=detail,
            sensor=sensor,
            result=result,
            alert=alert,
            rule=Rule(grace_seconds=grace) if with_rule else None,
            armed=armed,
            monitored=monitored,
            device=detail,
            category=title,
            end_time=time,
            changes=tuple(changes),
        )
        self.assertEqual(_decode(_encode(event)), event)

    @settings(max_examples=150, database=None)
    @given(
        usb=st.booleans(),
        bluetooth=st.booleans(),
        wifi=st.booleans(),
        power=st.booleans(),
        grace=st.integers(min_value=0, max_value=120),
        email=st.booleans(),
        webcam=st.booleans(),
        check_updates=st.booleans(),
        appearance=st.text(max_size=30),
        language=st.text(max_size=15),
        last_check=st.integers(min_value=0, max_value=2**31),
        smtp_host=st.text(max_size=60),
        smtp_security=st.sampled_from(["TLS", "STARTTLS", "No encryption"]),
        forgotten=st.sets(
            st.text(
                alphabet=st.characters(blacklist_characters="\x00"),
                min_size=1,
                max_size=25,
            ),
            max_size=5,
        ),
        armed=st.booleans(),
    )
    def test_preferences_roundtrip(
        self,
        usb: bool,
        bluetooth: bool,
        wifi: bool,
        power: bool,
        grace: int,
        email: bool,
        webcam: bool,
        check_updates: bool,
        appearance: str,
        language: str,
        last_check: int,
        smtp_host: str,
        smtp_security: str,
        forgotten: set[str],
        armed: bool,
    ) -> None:
        """
        Preserve generated canonical settings through the schema codec.

        :return: None.
        :rtype: None
        """

        preferences = replace(
            Preferences(),
            sensors={
                "USB": usb,
                "Bluetooth": bluetooth,
                "Wi-Fi": wifi,
                "Power": power,
            },
            rule=Rule(grace_seconds=grace, email=email, webcam=webcam),
            check_updates=check_updates,
            appearance=appearance,
            language=language,
            last_update_check=last_check,
            smtp={
                **Preferences().smtp,
                "smtp_host": smtp_host,
                "smtp_security": smtp_security,
            },
            forgotten_device_rows=tuple(sorted(forgotten)),
            setup_completed=True,
            armed=armed,
        )
        decoded = decode_preferences(
            {"Redesign": encode_preferences(preferences)}
        )
        self.assertEqual(decoded, preferences)
