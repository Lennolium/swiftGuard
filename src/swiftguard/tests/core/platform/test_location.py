#!/usr/bin/env python3

"""
platform/test_location.py: Verify opt-in WLAN permissions and reads.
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
import plistlib
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest.mock import MagicMock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from core.platform.location import USAGE_KEYS, LocationPermission
from core.platform.wifi import current_interfaces
from core.protection.model import ProtectionModel
from core.protection.monitor import WiFiInterface, WiFiMonitor
from core.protection.observation import ObservationController
from scripts.run_development import build_bundle


class LocationTests(unittest.TestCase):
    """
    Keep real hardware, location prompts and signing out of regressions.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for queued native reader delivery.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def test_request_is_lazy_and_denial_does_not_prompt(self) -> None:
        """
        Never ask on construction or re-prompt a decided denial.

        :return: None.
        :rtype: None
        """

        with patch("core.platform.location._native_types") as native:
            permission = LocationPermission()
            native.assert_not_called()
            result = QSignalSpy(permission.finished)
            with patch.object(
                permission, "status", return_value=Qt.PermissionStatus.Denied
            ):
                permission.request()
            self.assertEqual(result.at(0)[0], False)
            native.assert_not_called()

    def test_undecided_request_requires_usage_description(self) -> None:
        """
        Missing bundle metadata fails visibly without a native prompt.

        :return: None.
        :rtype: None
        """

        permission = LocationPermission()
        result = QSignalSpy(permission.finished)
        with (
            patch.object(
                permission,
                "status",
                return_value=Qt.PermissionStatus.Undetermined,
            ),
            patch("Foundation.NSBundle") as bundle,
            patch("core.platform.location._native_types") as native,
        ):
            manager, delegate = MagicMock(), MagicMock()
            native.return_value = (manager, delegate)
            bundle.mainBundle().objectForInfoDictionaryKey_.return_value = None
            permission.request()
            self.assertIn("usage description", result.at(0)[1])
            native.assert_not_called()
            bundle.mainBundle().objectForInfoDictionaryKey_.return_value = (
                "WLAN identity access"
            )
            permission.request()
            permission.request()
            instance = manager.alloc().init()
            instance.requestWhenInUseAuthorization.assert_called_once()
            instance.requestAlwaysAuthorization.assert_not_called()
            callback = delegate.alloc().init().callback
            callback(0)
            self.app.processEvents()
            self.assertTrue(permission.pending)
            callback(3)
            self.app.processEvents()
            self.assertEqual(result.at(1), [True, ""])
            self.assertFalse(permission.pending)

    def test_native_authorization_states_and_failure(self) -> None:
        """
        Deny restricted or failed authorization without a prompt.

        :return: None.
        :rtype: None
        """

        permission = LocationPermission()
        with (
            patch("core.platform.location._native_types") as native,
            patch(
                "core.platform.location.has_usage_descriptions",
                return_value=True,
            ),
        ):
            manager = MagicMock()
            native.return_value = (manager, MagicMock())
            instance = manager.alloc.return_value.init.return_value
            for value, expected in (
                (0, Qt.PermissionStatus.Undetermined),
                (1, Qt.PermissionStatus.Denied),
                (2, Qt.PermissionStatus.Denied),
                (3, Qt.PermissionStatus.Granted),
                (4, Qt.PermissionStatus.Granted),
                (99, Qt.PermissionStatus.Denied),
            ):
                instance.authorizationStatus.return_value = value
                self.assertEqual(permission.status(), expected)
            instance.authorizationStatus.side_effect = RuntimeError("native")
            result = QSignalSpy(permission.finished)
            permission.request()
            self.assertFalse(result.at(0)[0])
            self.assertIn("could not", result.at(0)[1])
            manager.alloc.assert_called_once()

    def test_status_checks_metadata_before_native_manager(self) -> None:
        """
        Missing metadata prevents native access even for a status check.

        :return: None.
        :rtype: None
        """

        for missing in USAGE_KEYS:
            with (
                self.subTest(missing=missing),
                patch("Foundation.NSBundle") as bundle,
                patch("core.platform.location._native_types") as native,
                self.assertLogs("core.platform.location", level="ERROR"),
            ):
                bundle.mainBundle().objectForInfoDictionaryKey_.side_effect = (
                    lambda key, absent=missing: (
                        None if key == absent else "Wi-Fi access"
                    )
                )
                permission = LocationPermission()
                result = QSignalSpy(permission.finished)
                self.assertEqual(
                    permission.status(), Qt.PermissionStatus.Denied
                )
                permission.request()
                self.assertIn("usage description", result.at(0)[1])
                native.assert_not_called()

    def test_each_usage_key_is_required_before_request(self) -> None:
        """
        Reject incomplete bundle metadata before asking native macOS.

        :return: None.
        :rtype: None
        """

        for missing in USAGE_KEYS:
            with (
                self.subTest(missing=missing),
                patch.object(
                    LocationPermission,
                    "status",
                    return_value=Qt.PermissionStatus.Undetermined,
                ),
                patch("Foundation.NSBundle") as bundle,
                patch("core.platform.location._native_types") as native,
                self.assertLogs("core.platform.location", level="ERROR"),
            ):
                bundle.mainBundle().objectForInfoDictionaryKey_.side_effect = (
                    lambda key, absent=missing: (
                        None if key == absent else "Wi-Fi access"
                    )
                )
                permission = LocationPermission()
                result = QSignalSpy(permission.finished)
                permission.request()
                self.assertEqual(result.count(), 1)
                self.assertFalse(result.at(0)[0])
                self.assertFalse(permission.pending)
                native.assert_not_called()

    def test_authorization_logging_records_transitions_only(self) -> None:
        """
        Avoid flooding logs with unchanged polled permission states.

        :return: None.
        :rtype: None
        """

        permission = LocationPermission()
        with self.assertLogs("core.platform.location", level="INFO") as logs:
            for value in (0, 0, 4, 4, 2, 2):
                permission._completed(value)
        self.assertEqual(len(logs.records), 3)
        self.assertIn("not_determined", logs.output[0])
        self.assertIn("authorized_when_in_use", logs.output[1])
        self.assertIn("denied", logs.output[2])

    def test_manager_survives_grant_and_observes_later_revocation(
        self,
    ) -> None:
        """
        Preserve native authorization lifetime without caching a grant.

        :return: None.
        :rtype: None
        """

        permission = LocationPermission()
        result = QSignalSpy(permission.finished)
        with (
            patch("core.platform.location._native_types") as native,
            patch("Foundation.NSBundle") as bundle,
        ):
            manager, delegate = MagicMock(), MagicMock()
            native.return_value = (manager, delegate)
            instance = manager.alloc.return_value.init.return_value
            instance.authorizationStatus.return_value = 0
            manager.authorizationStatus.return_value = 0
            bundle.mainBundle().objectForInfoDictionaryKey_.return_value = (
                "WLAN identity access"
            )
            permission.request()
            observer = delegate.alloc().init()
            instance.authorizationStatus.return_value = 3
            observer.callback(3)
            self.app.processEvents()
            self.assertEqual(result.at(0), [True, ""])
            self.assertIs(permission._manager, instance)
            self.assertIs(permission._delegate, observer)
            self.assertEqual(permission.status(), Qt.PermissionStatus.Granted)
            manager.authorizationStatus.assert_not_called()
            permission.request()
            instance.requestWhenInUseAuthorization.assert_called_once()
            instance.authorizationStatus.return_value = 2
            observer.callback(2)
            self.app.processEvents()
            self.assertFalse(result.at(result.count() - 1)[0])
            self.assertEqual(permission.status(), Qt.PermissionStatus.Denied)
            permission.request()
            instance.requestWhenInUseAuthorization.assert_called_once()
            instance.authorizationStatus.return_value = 3
            observer.callback(3)
            self.app.processEvents()
            self.assertTrue(result.at(result.count() - 1)[0])
            self.assertEqual(permission.status(), Qt.PermissionStatus.Granted)
            manager.alloc.assert_called_once()

    def test_corewlan_reader_distinguishes_link_and_redaction(self) -> None:
        """
        Inspect native modes without scanning or changing interfaces.

        :return: None.
        :rtype: None
        """

        interface = MagicMock()
        interface.interfaceName.return_value = "en7"
        interface.powerOn.return_value = True
        client = MagicMock()
        client.sharedWiFiClient().interfaces.return_value = [interface]

        def load(
            name: str,
            scope: dict,
            **_: object,
        ) -> None:
            """
            Substitute a native framework without reading real hardware.

            :param name: Framework name.
            :type name: str
            :param scope: Objective-C namespace.
            :type scope: dict
            :param _: Additional bundle arguments.
            :type _: object
            :return: None.
            :rtype: None
            """

            self.assertEqual(name, "CoreWLAN")
            scope["CWWiFiClient"] = client

        with patch("objc.loadBundle", side_effect=load):
            for mode in (1, 2, 3):
                interface.interfaceMode.return_value = mode
                interface.ssid.return_value = "Fixture"
                self.assertEqual(
                    current_interfaces(), (("en7", True, True, "Fixture"),)
                )
            interface.ssid.return_value = "<redacted>"
            self.assertEqual(
                current_interfaces(), (("en7", True, True, None),)
            )
            interface.interfaceMode.return_value = 0
            self.assertEqual(
                current_interfaces(), (("en7", True, False, None),)
            )
            interface.powerOn.return_value = False
            self.assertEqual(
                current_interfaces(), (("en7", False, False, None),)
            )
            interface.powerOn.return_value = True
            interface.interfaceMode.return_value = 99
            with self.assertRaises(RuntimeError):
                current_interfaces()
            client.sharedWiFiClient().interfaces.return_value = None
            with self.assertRaises(RuntimeError):
                current_interfaces()

    def test_denial_and_manual_grant_recover_without_a_false_alarm(
        self,
    ) -> None:
        """
        Wait for a fresh authorized reading before reporting recovery.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(unified_reactions=True)
        for sensor in ("USB", "Bluetooth", "Power"):
            model.set_sensor(sensor, False)
        model.set_sensor("Wi-Fi", True)
        with (
            patch.object(
                LocationPermission,
                "status",
                return_value=Qt.PermissionStatus.Denied,
            ) as status,
            patch("core.protection.monitor.threading.Thread") as thread,
            patch(
                "core.platform.wifi.current_interfaces",
                return_value=(("en7", True, False, None),),
            ),
        ):
            controller = ObservationController(model)
            monitor = controller.wifi
            assert monitor is not None
            try:
                controller.start()
                self.assertIn("Wi-Fi", model.observation_failures)
                self.assertEqual(model.status, "Monitoring incomplete")
                self.assertFalse(model.alarm)
                thread.assert_not_called()
                status.return_value = Qt.PermissionStatus.Granted
                monitor.acquire()
                thread.call_args.kwargs["target"]()
                self.app.processEvents()
                self.assertNotIn("Wi-Fi", model.observation_failures)
                self.assertIn("Wi-Fi", model.observation_baselines)
                self.assertFalse(model.alarm)
                self.assertNotEqual(model.status, "Monitoring incomplete")
            finally:
                controller.stop()
                model.close()

    def test_disabled_wifi_never_requests_location(self) -> None:
        """
        Other sensors run without requesting WLAN privacy access.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(unified_reactions=True)
        model.set_sensor("Wi-Fi", False)
        with (
            patch("core.protection.monitor.ProfilerMonitor.acquire"),
            patch.object(LocationPermission, "request") as request,
            patch.object(LocationPermission, "status") as status,
        ):
            controller = ObservationController(model)
            try:
                controller.start()
                request.assert_not_called()
                status.assert_not_called()
                model.set_sensor("Wi-Fi", True)
                request.assert_called_once()
                model.set_sensor("Wi-Fi", False)
                wifi = controller.wifi
                assert wifi is not None
                wifi.location.finished.emit(True, "")
                self.assertFalse(wifi.running)
                self.assertNotIn("Wi-Fi", model.observation_baselines)
            finally:
                controller.stop()
                model.close()

    def test_denial_and_redaction_fail_without_publishing_a_network(
        self,
    ) -> None:
        """
        Missing identity is unavailable observation, not an intrusion.

        :return: None.
        :rtype: None
        """

        monitor = WiFiMonitor()
        errors = QSignalSpy(monitor.failed)
        updates = QSignalSpy(monitor.updated)
        with (
            patch.object(
                monitor.location,
                "status",
                return_value=Qt.PermissionStatus.Denied,
            ),
            patch.object(monitor.location, "request") as request,
        ):
            monitor.start()
            request.assert_called_once()
            monitor.location.finished.emit(False, "permission denied")
            self.assertEqual(errors.count(), 1)
            self.assertEqual(updates.count(), 0)
        with patch.object(
            monitor.location,
            "status",
            return_value=Qt.PermissionStatus.Granted,
        ):
            monitor._completed(
                0, (WiFiInterface("en7", True, True, None),), ""
            )
            self.assertEqual(errors.count(), 2)
            self.assertEqual(updates.count(), 0)
            monitor._completed(
                0, (WiFiInterface("en7", True, True, "Fixture"),), ""
            )
            self.assertEqual(updates.count(), 1)
        monitor.stop()

    def test_native_reads_are_bounded_and_late_results_are_discarded(
        self,
    ) -> None:
        """
        Never overlap native calls or block shutdown on a stalled read.

        :return: None.
        :rtype: None
        """

        monitor = WiFiMonitor()
        updates = QSignalSpy(monitor.updated)
        errors = QSignalSpy(monitor.failed)
        with (
            patch.object(
                monitor.location,
                "status",
                return_value=Qt.PermissionStatus.Granted,
            ),
            patch("core.protection.monitor.threading.Thread") as thread,
            patch(
                "core.platform.wifi.current_interfaces",
                return_value=(("en7", True, True, "Fixture"),),
            ) as native,
        ):
            monitor.start()
            monitor.acquire()
            thread.assert_called_once()
            native.assert_not_called()
            read = thread.call_args.kwargs["target"]
            monitor._timed_out()
            self.assertEqual(errors.count(), 1)
            monitor.acquire()
            thread.assert_called_once()
            monitor.stop()
            read()
            self.app.processEvents()
            self.assertEqual(updates.count(), 0)
            self.assertFalse(monitor._busy)
            monitor.start()
            self.assertEqual(thread.call_count, 2)
            thread.call_args.kwargs["target"]()
            self.app.processEvents()
            self.assertEqual(updates.count(), 1)
            monitor.stop()

    def test_development_bundle_includes_localized_location_purpose(
        self,
    ) -> None:
        """
        Build private metadata without signing or launching the app.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prefix = root / "venv"
            (prefix / "lib").mkdir(parents=True)
            (prefix / "pyvenv.cfg").write_text("home = fixture\n")
            executable = root / "python"
            executable.write_bytes(b"fixture interpreter")
            with patch("scripts.run_development.subprocess.run") as run:
                target = build_bundle(root, executable, prefix)
                self.assertTrue(target.is_file())
                run.assert_called_once()
            contents = target.parent.parent
            info = plistlib.loads((contents / "Info.plist").read_bytes())
            self.assertIn("Wi-Fi", info["NSLocationUsageDescription"])
            self.assertIn(
                "Bluetooth", info["NSBluetoothAlwaysUsageDescription"]
            )
            self.assertEqual(
                info["NSLocationUsageDescription"],
                info["NSLocationWhenInUseUsageDescription"],
            )
            german = (
                contents / "Resources/de.lproj/InfoPlist.strings"
            ).read_text()
            self.assertIn("NSLocationUsageDescription", german)
            self.assertIn("NSLocationWhenInUseUsageDescription", german)
            self.assertIn("NSBluetoothAlwaysUsageDescription", german)
            self.assertIn("Bluetooth", german)
            self.assertIn("Standortzugriff", german)
