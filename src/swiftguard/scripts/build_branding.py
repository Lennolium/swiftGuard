#!/usr/bin/env python3

"""
scripts/build_branding.py: Render native icons from the branding SVG.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PySide6.QtGui import QImage, QImageWriter, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "resources/assets/branding/app-icon.svg"
ICON_SIZES = {
    b"icp4": 16,
    b"icp5": 32,
    b"icp6": 64,
    b"ic07": 128,
    b"ic08": 256,
    b"ic09": 512,
    b"ic10": 1024,
}


def render_png(
    source: Path,
    size: int,
) -> bytes:
    """
    Render a transparent icon with standard macOS outer spacing.

    :param source: Local SVG source.
    :type source: pathlib.Path
    :param size: Square pixel dimension.
    :type size: int
    :return: Encoded PNG data.
    :rtype: bytes
    """

    renderer = QSvgRenderer(str(source))
    if not renderer.isValid() or renderer.viewBoxF().isEmpty():
        raise ValueError("Invalid app icon SVG")
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        margin = size * 0.1
        renderer.render(
            painter,
            QRectF(margin, margin, size - 2 * margin, size - 2 * margin),
        )
    finally:
        painter.end()
    buffer = QBuffer()
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        raise RuntimeError("Cannot create icon image buffer")
    writer = QImageWriter(buffer, QByteArray(b"png"))
    if not writer.write(image):
        raise RuntimeError("Cannot encode branding PNG")
    return bytes(buffer.data().data())


def build_icons(
    output: Path,
    source: Path = SOURCE,
) -> Path:
    """
    Generate a PNG preview and a multi-resolution macOS ICNS container.

    :param output: Build-only destination directory.
    :type output: pathlib.Path
    :param source: Replaceable central SVG template.
    :type source: pathlib.Path
    :return: Generated app icon path.
    :rtype: pathlib.Path
    """

    output.mkdir(parents=True, exist_ok=True)
    chunks = []
    for kind, size in ICON_SIZES.items():
        png = render_png(source, size)
        chunks.append(kind + struct.pack(">I", len(png) + 8) + png)
        if size == 256:
            (output / "app-icon.png").write_bytes(png)
    payload = b"".join(chunks)
    icon = output / "swiftGuard.icns"
    icon.write_bytes(b"icns" + struct.pack(">I", len(payload) + 8) + payload)
    return icon
