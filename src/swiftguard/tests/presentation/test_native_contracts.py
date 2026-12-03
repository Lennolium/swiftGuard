#!/usr/bin/env python3

"""
presentation/test_native_contracts.py: Preserve native API spellings.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, QRect
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication

from presentation.components.controls import TimeRing
from presentation.components.shortcut import ShortcutRecorder
from presentation.views import status_item
from resources import read_text


class NativeContractTests(unittest.TestCase):
    """
    Exercise adapters with synthetic native objects and embedded assets.
    """

    @classmethod
    def setUpClass(cls) -> None:
        """
        Retain a Qt application for memory-only icon conversion.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def test_native_selectors_preserve_the_framework_contract(self) -> None:
        """
        Keep Objective-C selector spelling across the complete adapter.

        :return: None.
        :rtype: None
        """

        appkit = Mock()
        foundation = Mock()
        target_factory = Mock()
        bar = appkit.NSStatusBar.systemStatusBar.return_value
        item = bar.statusItemWithLength_.return_value
        button = item.button.return_value
        window = button.window.return_value
        screen = window.screen.return_value
        screen.backingScaleFactor.return_value = 2
        native_rect = SimpleNamespace(
            origin=SimpleNamespace(x=10, y=100),
            size=SimpleNamespace(width=28, height=20),
        )
        window.convertRectToScreen_.return_value = native_rect
        appkit.NSScreen.screens.return_value = [
            SimpleNamespace(
                frame=lambda: SimpleNamespace(
                    size=SimpleNamespace(height=1000)
                )
            )
        ]
        parent = QObject()
        with (
            patch.dict(
                sys.modules, {"AppKit": appkit, "Foundation": foundation}
            ),
            patch.object(status_item, "_target_type", target_factory),
        ):
            adapter = status_item.MacStatusItem(parent)
        button.setButtonType_.assert_called_once_with(
            appkit.NSButtonTypePushOnPushOff
        )
        button.setTarget_.assert_called_once_with(adapter.target)
        button.setAction_.assert_called_once_with("activate:")
        pixmap = QPixmap(18, 18)
        pixmap.fill()
        adapter.setIcon(QIcon(pixmap))
        screen.backingScaleFactor.assert_called_once_with()
        foundation.NSData.dataWithBytes_length_.assert_called_once()
        image = appkit.NSImage.alloc.return_value.initWithData_.return_value
        image.setSize_.assert_called_once_with((18, 18))
        image.setTemplate_.assert_called_once_with(True)
        button.setImage_.assert_called_once_with(image)
        adapter.setToolTip("Fixture")
        button.setToolTip_.assert_called_once_with("Fixture")
        adapter.set_selected(True)
        button.setState_.assert_called_once_with(appkit.NSControlStateValueOn)
        self.assertEqual(adapter.geometry(), QRect(10, 880, 28, 20))
        button.convertRect_toView_.assert_called_once_with(
            button.bounds.return_value, None
        )
        window.convertRectToScreen_.assert_called_once_with(
            button.convertRect_toView_.return_value
        )
        adapter.hide()
        item.setVisible_.assert_called_with(False)
        adapter.show()
        item.setVisible_.assert_called_with(True)
        button.window.return_value = None
        appkit.NSScreen.mainScreen.return_value = None
        adapter.setIcon(QIcon(pixmap))
        appkit.NSScreen.mainScreen.assert_called_once_with()
        self.assertEqual(adapter.geometry(), QRect())
        adapter.dispose()
        adapter.dispose()
        button.setTarget_.assert_called_with(None)
        bar.removeStatusItem_.assert_called_once_with(item)

    def test_qt_signal_names_remain_compatible(self) -> None:
        """
        Preserve Qt-style public signal names and payload types.

        :return: None.
        :rtype: None
        """

        for widget, signature in (
            (TimeRing, "valueChanged(int)"),
            (ShortcutRecorder, "shortcutChanged(QString)"),
            (ShortcutRecorder, "recordingChanged(bool)"),
        ):
            with self.subTest(signature=signature):
                self.assertGreaterEqual(
                    widget.staticMetaObject.indexOfSignal(signature), 0
                )

    def test_resource_import_registers_embedded_assets(self) -> None:
        """
        Keep side-effect registration and explicit missing-file errors.

        :return: None.
        :rtype: None
        """

        self.assertIn(
            "<svg", read_text(":/swiftguard/assets/icons/tether.svg")
        )
        with self.assertRaises(FileNotFoundError):
            read_text(":/swiftguard/assets/icons/nonexistent-fixture.svg")
