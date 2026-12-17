#!/usr/bin/env python3

"""
scripts/readme_screenshots.py: Generate Retina-ready gallery images.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import argparse
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter

NAMES = (
    "01-overview",
    "02-sensors",
    "03-devices",
    "04-countdown",
    "05-responses",
    "06-history",
)


def generate(
    exports: Path,
    destination: Path,
) -> None:
    """
    Preserve 2880px originals and derive aligned README canvases.

    :param exports: Editor exports containing light and dark sets.
    :param destination: Repository screenshot directory.
    :return: None.
    :rtype: None
    """

    sources: dict[tuple[str, str], QImage] = {}
    for theme in ("light", "dark"):
        for index, name in enumerate(NAMES, start=1):
            source = (
                exports
                / theme
                / "macos/mac/2880x1800/en"
                / f"{index:02}-no-device.png"
            )
            image = QImage(str(source))
            if image.isNull() or (image.width(), image.height()) != (
                2880,
                1800,
            ):
                raise ValueError(f"Missing full-resolution export: {source}")
            sources[theme, name] = image

    output = destination / "readme"
    output.mkdir(parents=True, exist_ok=True)
    for (theme, name), image in sources.items():
        target = destination / f"{name}-{theme}.png"
        if not image.save(str(target)):
            raise OSError(f"Could not save screenshot: {target}")
    for theme in ("light", "dark"):
        for name, width, left, right, variant in (
            ("01-overview", 3200, 160, 160, "desktop"),
            ("03-devices", 1600, 160, 6, "desktop"),
            ("04-countdown", 1600, 6, 160, "desktop"),
            ("03-devices", 1600, 0, 16, "mobile"),
            ("04-countdown", 1600, 16, 0, "mobile"),
        ):
            image = sources[theme, name].scaledToWidth(
                width - left - right,
                Qt.TransformationMode.SmoothTransformation,
            )
            canvas = QImage(width, image.height(), QImage.Format.Format_ARGB32)
            canvas.fill(Qt.GlobalColor.transparent)
            painter = QPainter(canvas)
            painter.drawImage(left, 0, image)
            painter.end()
            target = output / f"{name}-{theme}-{variant}.png"
            if not canvas.save(str(target)):
                raise OSError(f"Could not save README screenshot: {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exports", type=Path)
    parser.add_argument(
        "--destination",
        type=Path,
        default=Path(__file__).resolve().parents[3] / "docs/screenshots",
    )
    arguments = parser.parse_args()
    generate(arguments.exports, arguments.destination)
