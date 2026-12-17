#!/usr/bin/env python3

"""
views/status_item.py: AppKit status item and Qt tray
fallback.

Bridge native macOS status-button actions, highlighting and Retina-aware
icons to the Qt interface. Use Qt's system tray when the native adapter
is not applicable.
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
import logging
import sys
import weakref
from collections.abc import Callable, Sequence
from typing import Protocol
from weakref import ReferenceType

from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QIODevice,
    QObject,
    QRect,
    QSize,
    QTimer,
    Signal,
)
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QSystemTrayIcon


class NativePoint(Protocol):
    """
    Represent a native point with numeric horizontal and vertical
    coordinates.
    """

    x: float
    y: float


class NativeSize(Protocol):
    """
    Represent a native size with numeric width and height dimensions.
    """

    width: float
    height: float


class NativeRect(Protocol):
    """
    Represent a native rectangle with origin and size components.
    """

    origin: NativePoint
    size: NativeSize


class NativeImage(Protocol):
    """
    Expose the image operations used to configure the status-bar icon.
    """

    setSize_: Callable[[tuple[float, float]], None]
    setTemplate_: Callable[[bool], None]


class NativeImageAllocator(Protocol):
    """
    Expose native image initialization from encoded image data.
    """

    initWithData_: Callable[[object], NativeImage]


class NativeImageFactory(Protocol):
    """
    Allocate a native image before initializing it.
    """

    alloc: Callable[[], NativeImageAllocator]


class NativeButton(Protocol):
    """
    Describe the native status button operations used by this adapter.
    """

    setButtonType_: Callable[[int], None]
    setTarget_: Callable[[NativeTarget | None], None]
    setAction_: Callable[[str], None]
    window: Callable[[], NativeWindow | None]
    setImage_: Callable[[NativeImage | None], None]
    setToolTip_: Callable[[str], None]
    setState_: Callable[[int], None]
    highlight_: Callable[[bool], None]
    bounds: Callable[[], NativeRect]
    convertRect_toView_: Callable[[NativeRect, object | None], NativeRect]


class NativeWindow(Protocol):
    """
    Expose native window coordinate conversion and screen lookup.
    """

    screen: Callable[[], NativeScreen | None]
    convertRectToScreen_: Callable[[NativeRect], NativeRect]


class NativeScreen(Protocol):
    """
    Expose the native screen density and frame.
    """

    backingScaleFactor: Callable[[], float]
    frame: Callable[[], NativeRect]


class NativeScreenFactory(Protocol):
    """
    Expose AppKit screen lookup operations.
    """

    mainScreen: Callable[[], NativeScreen | None]
    screens: Callable[[], Sequence[NativeScreen]]


class NativeStatusItem(Protocol):
    """
    Expose the button and visibility controls of an AppKit status item.
    """

    button: Callable[[], NativeButton]
    setVisible_: Callable[[bool], None]


class NativeStatusBar(Protocol):
    """
    Expose status item creation and removal operations.
    """

    statusItemWithLength_: Callable[[int], NativeStatusItem]
    removeStatusItem_: Callable[[NativeStatusItem], None]


class NativeStatusBarFactory(Protocol):
    """
    Expose access to AppKit's system status bar.
    """

    systemStatusBar: Callable[[], NativeStatusBar]


class NativeAppKit(Protocol):
    """
    Describe the AppKit symbols used by the status-item adapter.
    """

    NSStatusBar: NativeStatusBarFactory
    NSScreen: NativeScreenFactory
    NSImage: NativeImageFactory
    NSButtonTypePushOnPushOff: int
    NSControlStateValueOn: int
    NSControlStateValueOff: int


class NativeFoundation(Protocol):
    """
    Describe Foundation's native image-data constructor.
    """

    class NSData(Protocol):
        """
        Create native data values from Python byte sequences.
        """

        dataWithBytes_length_: Callable[[bytes, int], object]


class NativeTarget(Protocol):
    """
    Describe the weakly owned native action target.
    """

    owner: ReferenceType[MacStatusItem] | None

    activate_: Callable[[NativeButton], None]


class NativeTargetAllocator(Protocol):
    """
    Initialize an allocated native action target.
    """

    init: Callable[[], NativeTarget]


class NativeTargetFactory(Protocol):
    """
    Allocate a native action target.
    """

    @classmethod
    def alloc(cls) -> NativeTargetAllocator:
        """
        Allocate an uninitialized native target.

        :return: Native target initializer.
        :rtype: NativeTargetAllocator
        """

        ...


_target_type: type[NativeTargetFactory] | None = None


class MacStatusItem(QObject):
    """
    Adapt an AppKit status-bar button to the tray interface used by the
    demo.
    """

    activated = Signal(object)

    def __init__(
        self,
        parent: QObject,
    ) -> None:
        """
        Create a native status item with a weakly owned Objective-C
        target.

        :param parent: Qt object owning this adapter's lifetime.
        :type parent: QObject
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        import AppKit
        import Foundation

        self.appkit: NativeAppKit = AppKit
        self.foundation: NativeFoundation = Foundation
        self.item: NativeStatusItem = (
            AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(28)
        )
        global _target_type
        if _target_type is None:

            class SwiftGuardStatusTarget(Foundation.NSObject):
                """
                Forward native button actions without strongly retaining
                the adapter.
                """

                owner: ReferenceType[MacStatusItem] | None = None

                def activate_(
                    self,
                    sender: NativeButton,
                ) -> None:
                    """
                    Emit a tray trigger and restore selection on the
                    next Qt turn.

                    :param sender: Native status button invoking the
                        action; unused.
                    :type sender: NativeButton
                    :return: None.
                    :rtype: None
                    """

                    owner = self.owner() if self.owner is not None else None
                    if owner is not None:
                        owner.activated.emit(
                            QSystemTrayIcon.ActivationReason.Trigger
                        )
                        QTimer.singleShot(0, owner.restore_selection)

            _target_type = SwiftGuardStatusTarget
        target: NativeTarget = _target_type.alloc().init()
        target.owner = weakref.ref(self)
        self.target: NativeTarget | None = target
        button = self.item.button()
        button.setButtonType_(AppKit.NSButtonTypePushOnPushOff)
        button.setTarget_(self.target)
        button.setAction_("activate:")
        self.visible: bool = True
        self.symbol: str | None = None
        self.selected: bool = False

    def setIcon(
        self,
        icon: QIcon,
    ) -> None:
        """
        Convert a Qt icon to an 18-point native template image at screen
        density.

        :param icon: Icon to render for the status button.
        :type icon: PySide6.QtGui.QIcon
        :return: None.
        :rtype: None
        """

        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        window = self.item.button().window()
        screen = (
            window.screen()
            if window is not None
            else self.appkit.NSScreen.mainScreen()
        )
        ratio = screen.backingScaleFactor() if screen is not None else 2
        icon.pixmap(QSize(18, 18), ratio).save(buffer, "PNG")
        buffer.close()
        native_data = self.foundation.NSData.dataWithBytes_length_(
            bytes(data.data()), data.size()
        )
        image = self.appkit.NSImage.alloc().initWithData_(native_data)
        image.setSize_((18, 18))
        image.setTemplate_(True)
        self.item.button().setImage_(image)

    def setToolTip(
        self,
        text: str,
    ) -> None:
        """
        Set the native status button's hover text.

        :param text: Tooltip shown by AppKit.
        :type text: str
        :return: None.
        :rtype: None
        """

        self.item.button().setToolTip_(text)

    def set_selected(
        self,
        selected: bool,
    ) -> None:
        """
        Persist the selection state and apply native button
        highlighting.

        :param selected: Whether the associated interface should appear
            selected.
        :type selected: bool
        :return: None.
        :rtype: None
        """

        self.selected = selected
        self.item.button().setState_(
            self.appkit.NSControlStateValueOn
            if selected
            else self.appkit.NSControlStateValueOff
        )
        self.item.button().highlight_(selected)

    def restore_selection(self) -> None:
        """
        Reapply saved highlighting if the native target has not been
        disposed.

        :return: None.
        :rtype: None
        """

        if self.target is not None:
            self.set_selected(self.selected)

    def geometry(self) -> QRect:
        """
        Convert the native button bounds to Qt's top-origin screen
        coordinates.

        :return: Rounded screen rectangle, or an empty rectangle without
            a window.
        :rtype: QRect
        """

        button = self.item.button()
        window = button.window()
        if window is None:
            return QRect()
        rect = window.convertRectToScreen_(
            button.convertRect_toView_(button.bounds(), None)
        )
        top = self.appkit.NSScreen.screens()[0].frame().size.height
        return QRect(
            round(rect.origin.x),
            round(top - rect.origin.y - rect.size.height),
            round(rect.size.width),
            round(rect.size.height),
        )

    def show(self) -> None:
        """
        Mark the adapter visible and show its native status item.

        :return: None.
        :rtype: None
        """

        self.visible = True
        self.item.setVisible_(True)

    def hide(self) -> None:
        """
        Mark the adapter hidden and hide its native status item.

        :return: None.
        :rtype: None
        """

        self.visible = False
        self.item.setVisible_(False)

    def isVisible(self) -> bool:
        """
        Report the visibility last requested through this adapter.

        :return: Stored visibility state.
        :rtype: bool
        """

        return self.visible

    def contextMenu(self) -> None:
        """
        Indicate that the native adapter has no Qt context menu.

        :return: Always ``None``; activation is handled through the
            button target.
        :rtype: None
        """

        return

    def dispose(self) -> None:
        """
        Detach the target and remove the native status item once.

        :return: None.
        :rtype: None
        """

        if self.target is None:
            return
        self.item.button().setTarget_(None)
        self.appkit.NSStatusBar.systemStatusBar().removeStatusItem_(self.item)
        self.target = None


def create_status_item(parent: QObject) -> MacStatusItem | QSystemTrayIcon:
    """
    Prefer AppKit on native macOS Qt, falling back when AppKit is
    unavailable.

    :param parent: Qt object owning the returned tray interface.
    :type parent: QObject
    :return: Native status adapter or a standard Qt system tray icon.
    :rtype: MacStatusItem | QSystemTrayIcon
    """

    if sys.platform == "darwin" and QApplication.platformName() == "cocoa":
        try:
            import AppKit  # noqa: F401 - Check native bridge availability.
        except ImportError:
            logging.getLogger(__name__).warning(
                "AppKit unavailable; using the Qt tray "
                "without native selection highlighting"
            )
            return QSystemTrayIcon(parent)
        return MacStatusItem(parent)
    return QSystemTrayIcon(parent)
