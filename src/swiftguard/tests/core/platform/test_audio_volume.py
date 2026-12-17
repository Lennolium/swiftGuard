#!/usr/bin/env python3

"""
platform/test_audio_volume.py: Test reversible countdown controls.
"""

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

# Imports.
import unittest
from unittest.mock import patch

from core.platform.audio_volume import Control, VolumeOverride


class FakeOutput:
    """
    Fakeoutput.
    """

    def __init__(self) -> None:
        """
        Initialize the instance.

        :return: None.
        :rtype: None
        """

        self.values = {"volume": 0.3, "mute": 1.0}
        self.writes: list[tuple[Control, float]] = []
        self.fail: Control | None = None

    def read(
        self,
        control: Control,
    ) -> float:
        """
        Read.

        :return: Result of the operation.
        :rtype: float
        """

        return self.values[control]

    def write(
        self,
        control: Control,
        value: float,
    ) -> None:
        """
        Write.

        :return: None.
        :rtype: None
        """

        self.writes.append((control, value))
        if self.fail == control:
            self.fail = None
            raise OSError("device error")
        self.values[control] = value


class VolumeOverrideTests(unittest.TestCase):
    """
    Volumeoverridetests.
    """

    def setUp(self) -> None:
        """
        Prepare isolated test fixtures.

        :return: None.
        :rtype: None
        """

        self.output = FakeOutput()
        self.override = VolumeOverride(self.output)

    def test_apply_and_restore(self) -> None:
        """
        Verify apply and restore.

        :return: None.
        :rtype: None
        """

        self.override.apply(75)
        self.assertEqual(self.output.values, {"volume": 0.75, "mute": 0})
        self.override.restore()
        self.assertEqual(self.output.values, {"volume": 0.3, "mute": 1})
        self.override.restore()
        self.assertEqual(len(self.output.writes), 4)

    def test_respects_user_changes(self) -> None:
        """
        Verify respects user changes.

        :return: None.
        :rtype: None
        """

        self.override.apply(75)
        self.output.values["volume"] = 0.5
        self.output.values["mute"] = 1
        self.override.restore()
        self.assertEqual(self.output.values, {"volume": 0.5, "mute": 1})
        self.assertEqual(len(self.output.writes), 2)

    def test_partial_failure_rolls_back(self) -> None:
        """
        Verify partial failure rolls back.

        :return: None.
        :rtype: None
        """

        self.output.fail = "mute"
        with self.assertRaises(OSError):
            self.override.apply(75)
        self.assertEqual(self.output.values, {"volume": 0.3, "mute": 1})

    def test_snapshot_failure_does_not_change_anything(self) -> None:
        """
        Verify snapshot failure does not change anything.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(self.output, "read", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.override.apply(75)
        self.assertEqual(self.output.writes, [])

    def test_invalid_control_state_does_not_change_anything(self) -> None:
        """
        Reject invalid hardware values before attempting either write.

        :return: None.
        :rtype: None
        """

        for values in (
            {"volume": float("nan"), "mute": 0.0},
            {"volume": 1.1, "mute": 0.0},
            {"volume": 0.5, "mute": 2.0},
        ):
            self.output.values = values
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.override.apply(75)
            self.assertEqual(self.output.writes, [])

    def test_restore_failure_does_not_skip_other_controls(self) -> None:
        """
        Verify restore failure does not skip other controls.

        :return: None.
        :rtype: None
        """

        self.override.apply(75)
        self.output.fail = "mute"
        with self.assertLogs("core.platform.audio_volume", level="WARNING"):
            self.override.restore()
        self.assertEqual(self.output.values, {"volume": 0.3, "mute": 0})

    def test_rounding_is_used_for_restore_comparison(self) -> None:
        """
        Verify rounding is used for restore comparison.

        :return: None.
        :rtype: None
        """

        original_write = self.output.write

        def rounded(
            control: Control,
            value: float,
        ) -> None:
            """
            Rounded.

            :return: None.
            :rtype: None
            """

            original_write(control, round(value, 1))

        with patch.object(self.output, "write", side_effect=rounded):
            self.override.apply(76)
            self.assertEqual(self.output.values["volume"], 0.8)
            self.override.restore()
        self.assertEqual(self.output.values, {"volume": 0.3, "mute": 1})

    def test_invalid_and_overlapping_requests(self) -> None:
        """
        Verify invalid and overlapping requests.

        :return: None.
        :rtype: None
        """

        for invalid in (-1, 101, True):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                self.override.apply(invalid)
        self.assertEqual(self.output.writes, [])
        self.override.apply(75)
        with self.assertRaises(RuntimeError):
            self.override.apply(50)
        self.override.restore()

    def test_equal_values_still_mark_override_active(self) -> None:
        """
        Verify equal values still mark override active.

        :return: None.
        :rtype: None
        """

        self.output.values = {"volume": 0.75, "mute": 0}
        self.override.apply(75)
        with self.assertRaises(RuntimeError):
            self.override.apply(75)
        self.override.restore()


if __name__ == "__main__":
    unittest.main()
