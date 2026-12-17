#!/usr/bin/env python3

"""
styling/graphics.py: Branding, tray masks and surface
rendering.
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

from functools import lru_cache

from PySide6.QtCore import (
    QPoint,
    QRectF,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QWidget,
)

from presentation.styling.themes import Theme
from resources import PREFIX

BRANDING = f"{PREFIX}/assets/branding"


def paint_focus(
    painter: QPainter,
    widget: QWidget,
    color: str,
    radius: float = 8,
    *,
    inset: float = 3,
) -> None:
    """
    Draw a themed inset focus outline without changing pointer styling.

    :param painter: Active widget painter.
    :type painter: QPainter
    :param widget: Focusable control being painted.
    :type widget: QWidget
    :param color: Theme accent or high-contrast foreground.
    :type color: str
    :param radius: Rounded outline radius.
    :type radius: float
    :param inset: Space for the outline inside the control's bounds.
    :type inset: float
    :return: None.
    :rtype: None
    """

    if not widget.hasFocus():
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(color), 2))
    painter.drawRoundedRect(
        QRectF(widget.rect()).adjusted(inset, inset, -inset, -inset),
        radius,
        radius,
    )
    painter.restore()


@lru_cache(maxsize=1)
def tray_template() -> QImage:
    """
    Load and cache the tray's source image.

    :return: The decoded tray-template image.
    :rtype: QImage
    :raises RuntimeError: If the branding image cannot be loaded.
    """

    path = f"{BRANDING}/tray-template.png"
    image = QImage(str(path))
    if image.isNull():
        raise RuntimeError(f"Could not load logo: {path}")
    return image


def normal_tray_icon(dark: bool = False) -> QIcon:
    """
    Create the standard tray icon, recoloring it for dark appearances.

    :param dark: Whether the icon foreground should use the light mask
        color.
    :type dark: bool
    :return: A mask-enabled icon suitable for the system tray.
    :rtype: QIcon
    """

    image = tray_template()
    pixmap = QPixmap.fromImage(image)
    if dark:
        painter = QPainter(pixmap)
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceIn
        )
        painter.fillRect(pixmap.rect(), QColor("#edf1f5"))
        painter.end()
    result = QIcon(pixmap)
    result.setIsMask(True)
    return result


@lru_cache(maxsize=16)
def banner_pixmap(
    theme: Theme,
    device_ratio: float,
    width: int = 84,
    accent: str | None = None,
) -> QPixmap:
    """
    Render the two-color brand banner at the requested device scale.

    :param theme: Theme supplying the wordmark ink and accent colors.
    :type theme: Theme
    :param device_ratio: Device-pixel ratio for the returned pixmap.
    :type device_ratio: float
    :param width: Banner width in logical pixels.
    :type width: int
    :param accent: Optional color replacing the theme accent.
    :type accent: str or None
    :return: A transparent, theme-colored banner pixmap.
    :rtype: QPixmap
    :raises RuntimeError: If the banner SVG cannot be rendered.
    """

    path = f"{BRANDING}/banner-template.svg"
    renderer = QSvgRenderer(str(path))
    if not renderer.isValid():
        raise RuntimeError(f"Could not load logo: {path}")
    size = renderer.defaultSize()
    height = round(width * size.height() / size.width())
    pixmap = QPixmap(round(width * device_ratio), round(height * device_ratio))
    pixmap.setDevicePixelRatio(device_ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    viewbox = renderer.viewBoxF()
    for element, color in (
        ("swift", theme.ink),
        ("guard", accent or theme.accent),
    ):
        bounds = renderer.boundsOnElement(element)
        target = QRectF(
            (bounds.x() - viewbox.x()) * width / viewbox.width(),
            (bounds.y() - viewbox.y()) * height / viewbox.height(),
            bounds.width() * width / viewbox.width(),
            bounds.height() * height / viewbox.height(),
        )
        layer = QPixmap(pixmap.size())
        layer.setDevicePixelRatio(device_ratio)
        layer.fill(Qt.GlobalColor.transparent)
        brush = QPainter(layer)
        renderer.render(brush, element, target)
        brush.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceIn
        )
        brush.fillRect(QRectF(0, 0, width, height), QColor(color))
        brush.end()
        painter.drawPixmap(0, 0, layer)
    painter.end()
    return pixmap


def global_point(
    widget: QWidget,
    point: QPoint,
) -> QPoint:
    """
    Map a widget-local point into global window coordinates.

    :param widget: Widget whose window-relative position is used.
    :type widget: QWidget
    :param point: Point expressed in the widget's local coordinate
        system.
    :type point: QPoint
    :return: The corresponding global point.
    :rtype: QPoint
    """

    # Frameless Qt geometry stays current while Cocoa commits a move.
    window = widget.window()
    return window.pos() + widget.mapTo(window, point)


@lru_cache(maxsize=1)
def grain_texture() -> QImage:
    """
    Load the precomputed localized grain patch independent of window
    dimensions.

    :return: Transparent 420-pixel texture with softly fading noise.
    :rtype: QImage
    :raises RuntimeError: If the embedded grain image cannot be loaded.
    """

    path = f"{BRANDING}/grain.png"
    image = QImage(path)
    if image.isNull():
        raise RuntimeError(f"Could not load grain texture: {path}")
    return image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
