#!/usr/bin/env python3

"""
presentation/test_shred_estimates.py: Verify asynchronous estimates.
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
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from threading import Event
from time import monotonic
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QObject
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from core.protection.shred_estimate import Estimate, scan
from presentation.pages.shredding import EstimateService, estimate_text


class ShredEstimateServiceTests(unittest.TestCase):
    """
    Keep filesystem metadata scans off the UI thread.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Create an offscreen Qt application.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def test_destroyed_owner_cancels_estimate_service(self) -> None:
        """
        Signal cancellation when Qt destroys the service and its owner.

        :return: None.
        :rtype: None
        """

        parent = QObject()
        service = EstimateService(parent)
        closed = service.closed
        self.assertFalse(closed.is_set())
        parent.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertTrue(closed.is_set())

    def test_stopped_service_rejects_results_and_new_scans(self) -> None:
        """
        Retire estimate callbacks before Qt destroys child widgets.

        :return: None.
        :rtype: None
        """

        parent = QObject()
        service = EstimateService(parent)
        service.paths = ("/fixture",)
        service.running = True
        generation = service.generation
        changed = QSignalSpy(service.changed)
        with patch.object(service, "_start") as start:
            service.stop()
            service._receive(generation, {"/fixture": Estimate(3, 12, 1)})
            service.refresh()
            service.select(("/other",))
            service._timeout()
        self.assertTrue(service.closed.is_set())
        self.assertFalse(service.timeout.isActive())
        self.assertEqual(service.results, {})
        start.assert_not_called()
        self.assertEqual(changed.count(), 0)

    def test_scans_and_refreshes_private_fixture(self) -> None:
        """
        Show updated metadata after an explicit refresh.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture"
            path.write_bytes(b"abc")
            parent = QObject()
            service = EstimateService(parent)
            service.select((str(path),))
            self.wait_for(lambda: not service.running)
            self.assertEqual(service.results[str(path)], Estimate(3, 12, 1))
            self.assertIn("about", estimate_text(service.results[str(path)]))
            path.write_bytes(b"12345")
            service.refresh()
            self.wait_for(lambda: not service.running)
            self.assertEqual(service.results[str(path)], Estimate(5, 20, 1))

    def test_stalled_scan_coalesces_selection_and_ignores_stale_result(
        self,
    ) -> None:
        """
        Mark a stall unavailable, then scan the latest selection.

        :return: None.
        :rtype: None
        """

        entered, release = Event(), Event()
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first"
            second = Path(directory) / "second"
            first.write_bytes(b"one")
            second.write_bytes(b"second")

            def blocked(paths: tuple[str, ...]) -> dict[str, Estimate | None]:
                """
                Hold the first scan until the newer selection is queued.

                :param paths: Selected fixture targets.
                :type paths: tuple[str, ...]
                :return: Metadata estimates after releasing the gate.
                :rtype: dict[str, Estimate or None]
                """

                if paths == (str(first),):
                    entered.set()
                    release.wait(2)
                return scan(paths)

            parent = QObject()
            service = EstimateService(parent)
            try:
                with patch(
                    "presentation.pages.shredding.scan", side_effect=blocked
                ):
                    service.select((str(first),))
                    self.wait_for(entered.is_set)
                    service.select((str(second),))
                    service._timeout()
                    self.assertEqual(service.results, {str(second): None})
                    release.set()
                    self.wait_for(lambda: not service.running)
                    self.assertEqual(
                        service.results, {str(second): Estimate(6, 24, 1)}
                    )
            finally:
                release.set()

    def wait_for(
        self,
        condition: Callable[[], bool],
    ) -> None:
        """
        Process Qt events until the fixture condition is true.

        :param condition: Predicate indicating fixture completion.
        :type condition: Callable[[], bool]
        :return: None.
        :rtype: None
        """

        deadline = monotonic() + 3
        while not condition():
            self.assertLess(monotonic(), deadline)
            QTest.qWait(5)
