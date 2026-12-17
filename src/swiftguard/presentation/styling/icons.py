#!/usr/bin/env python3

"""
styling/icons.py: Tint SVG icons and cache density-aware
rendering.

Load editable vector resources and expose them through a scalable Qt
icon engine. Cache tinted sources and rasterizations at the requested
size and device density.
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

from PySide6.QtCore import QByteArray, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QIconEngine, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from resources import PREFIX, read_text

INK = "#22272d"


class SvgIconEngine(QIconEngine):
    """
    Render a validated SVG source without mode- or state-specific
    variations.
    """

    def __init__(
        self,
        source: bytes,
    ) -> None:
        """
        Create a renderer and reject invalid SVG content.

        :param source: UTF-8 encoded SVG document.
        :type source: bytes
        :raises ValueError: If Qt cannot render the SVG document.
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.source: bytes = source
        self.renderer: QSvgRenderer = QSvgRenderer(QByteArray(source))
        if not self.renderer.isValid():
            raise ValueError("Invalid SVG icon")

    def clone(self) -> SvgIconEngine:
        """
        Create an independent icon engine backed by the same SVG bytes.

        :return: Newly constructed engine.
        :rtype: SvgIconEngine
        """

        return SvgIconEngine(self.source)

    def paint(
        self,
        painter: QPainter,
        rect: QRect,
        mode: QIcon.Mode,
        state: QIcon.State,
    ) -> None:
        """
        Render the SVG into the requested rectangle, ignoring mode and
        state.

        :param painter: Destination painter.
        :type painter: QPainter
        :param rect: Target rectangle in painter coordinates.
        :type rect: QRect
        :param mode: Qt icon mode, unused by this engine.
        :type mode: QIcon.Mode
        :param state: Qt icon state, unused by this engine.
        :type state: QIcon.State
        :return: None.
        :rtype: None
        """

        self.renderer.render(painter, QRectF(rect))

    def pixmap(
        self,
        size: QSize,
        mode: QIcon.Mode,
        state: QIcon.State,
    ) -> QPixmap:
        """
        Request a pixmap at unit pixel density.

        :param size: Requested logical dimensions.
        :type size: QSize
        :param mode: Qt icon mode, accepted but not used for rendering.
        :type mode: QIcon.Mode
        :param state: Qt icon state, accepted but not used for
            rendering.
        :type state: QIcon.State
        :return: Rendered pixmap with device pixel ratio one.
        :rtype: QPixmap
        """

        return self.scaledPixmap(size, mode, state, 1)

    def scaledPixmap(
        self,
        size: QSize,
        mode: QIcon.Mode,
        state: QIcon.State,
        scale: float,
    ) -> QPixmap:
        """
        Copy a cached rendering at the requested device pixel ratio.

        :param size: Requested logical dimensions.
        :type size: QSize
        :param mode: Qt icon mode, unused by this engine.
        :type mode: QIcon.Mode
        :param state: Qt icon state, unused by this engine.
        :type state: QIcon.State
        :param scale: Destination device pixel ratio.
        :type scale: float
        :return: Copy of the density-aware cached pixmap.
        :rtype: QPixmap
        """

        return QPixmap(
            rendered_icon(self.source, size.width(), size.height(), scale)
        )


@lru_cache(maxsize=256)
def rendered_icon(
    source: bytes,
    width: int,
    height: int,
    scale: float,
) -> QPixmap:
    """
    Cache an SVG rendering on a transparent, density-aware pixmap.

    :param source: UTF-8 encoded SVG document.
    :type source: bytes
    :param width: Logical rendering width.
    :type width: int
    :param height: Logical rendering height.
    :type height: int
    :param scale: Device pixel ratio used to calculate physical
        dimensions.
    :type scale: float
    :return: Cached pixmap, at least one physical pixel on each axis.
    :rtype: QPixmap
    """

    pixmap = QPixmap(
        max(1, round(width * scale)), max(1, round(height * scale))
    )
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(source)).render(
        painter, QRectF(0, 0, width, height)
    )
    painter.end()
    return pixmap


@lru_cache(maxsize=256)
def icon(
    name: str,
    color: str = INK,
    size: int = 22,
) -> QIcon:
    """
    Load an embedded SVG and replace its current-color markers with a
    tint.

    :param name: Icon resource basename without the SVG extension.
    :type name: str
    :param color: Qt-compatible tint color.
    :type color: str
    :param size: Cache-key compatibility argument; rendering size is
        chosen later.
    :type size: int
    :return: Cached scalable icon backed by the tinted SVG.
    :rtype: QIcon
    :raises ValueError: If the tint or SVG is invalid.
    """

    source = read_text(f"{PREFIX}/assets/icons/{name}.svg")
    tint = QColor(color)
    if not tint.isValid():
        raise ValueError(f"Invalid icon color: {color}")
    source = source.replace(
        "currentColor", tint.name(QColor.NameFormat.HexRgb)
    )
    return QIcon(SvgIconEngine(source.encode("utf-8")))


def icon_pixmap(
    name: str,
    color: str,
    size: int,
    device_ratio: float,
) -> QPixmap:
    """
    Render a named icon as a square pixmap for a particular display
    density.

    :param name: Icon resource basename without the SVG extension.
    :type name: str
    :param color: Qt-compatible tint color.
    :type color: str
    :param size: Requested logical width and height.
    :type size: int
    :param device_ratio: Destination device pixel ratio.
    :type device_ratio: float
    :return: Density-aware icon pixmap.
    :rtype: QPixmap
    """

    return icon(name, color, size).pixmap(QSize(size, size), device_ratio)
