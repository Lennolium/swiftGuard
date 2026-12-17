#!/usr/bin/env python3

"""
components/sensor_icon_motion.py: Reveal sensor icon artwork in stages.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

from itertools import pairwise
from math import hypot

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainterPath, QPainterPathStroker


def _trace(
    points: tuple[tuple[float, float], ...],
    progress: float,
) -> QPainterPath:
    """
    Reveal connected line segments by distance in icon coordinates.

    :param points: Vertices in the icon's 24 by 24 coordinate space.
    :param progress: Fraction of the path to reveal.
    :return: Rounded clipping region around the revealed path.
    :rtype: QPainterPath
    """

    lengths = [
        hypot(end[0] - start[0], end[1] - start[1])
        for start, end in pairwise(points)
    ]
    remaining = sum(lengths) * max(0.0, min(progress, 1.0))
    path = QPainterPath()
    path.moveTo(*points[0])
    for (x, y), (end_x, end_y), length in zip(points, points[1:], lengths):
        if remaining <= 0:
            break
        fraction = min(1.0, remaining / length)
        path.lineTo(x + (end_x - x) * fraction, y + (end_y - y) * fraction)
        remaining -= length
    stroker = QPainterPathStroker()
    stroker.setWidth(4.0)
    stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
    stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return stroker.createStroke(path)


def _stage(
    progress: float,
    start: float,
    end: float,
) -> float:
    """
    Map the animation clock onto one bounded stage.

    :param progress: Overall animation progress.
    :param start: Stage start.
    :param end: Stage end.
    :return: Stage progress between zero and one.
    :rtype: float
    """

    return max(0.0, min(1.0, (progress - start) / (end - start)))


def sensor_icon_reveal(
    symbol: str,
    progress: float,
) -> QPainterPath:
    """
    Return a clipping region that reveals the original sensor artwork.

    :param symbol: Sensor icon name.
    :param progress: Overall animation progress.
    :return: Revealed area in the icon's coordinate space.
    :rtype: QPainterPath
    """

    reveal = QPainterPath()
    if symbol == "wifi":
        dot = _stage(progress, 0.0, 0.18)
        if dot:
            reveal.addEllipse(QPointF(12, 17), 3 * dot, 3 * dot)
        for start, end, rect in (
            (0.18, 0.58, QRectF(5, 9, 14, 6)),
            (0.58, 1.0, QRectF(1, 3, 22, 8)),
        ):
            part = _stage(progress, start, end)
            if part:
                wave = QPainterPath()
                wave.addRect(
                    QRectF(
                        rect.left(),
                        rect.top(),
                        rect.width() * part,
                        rect.height(),
                    )
                )
                reveal = reveal.united(wave)
    elif symbol == "bluetooth":
        reveal = _trace(
            ((7, 7), (17, 16), (12, 21), (12, 3), (17, 8), (7, 17)),
            progress,
        )
    elif symbol == "usb":
        for points, start, end in (
            (((12, 21), (12, 3)), 0.0, 0.4),
            (((9.5, 5.5), (12, 3), (14.5, 5.5)), 0.4, 0.52),
            (((12, 17), (5, 13), (5, 10)), 0.52, 0.7),
            (((12, 14), (19, 10), (19, 7)), 0.7, 0.88),
        ):
            reveal = reveal.united(
                _trace(points, _stage(progress, start, end))
            )
        tips = 5 * _stage(progress, 0.88, 1.0)
        if tips:
            endpoints = QPainterPath()
            endpoints.addEllipse(QPointF(5, 8), tips, tips)
            endpoints.addEllipse(QPointF(19, 5.2), tips, tips)
            reveal = reveal.united(endpoints)
    elif symbol == "power":
        height = 24 * _stage(progress, 0.0, 1.0)
        if height:
            reveal.addRect(QRectF(0, 0, 24, height))
    return reveal
