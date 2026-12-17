#!/usr/bin/env python3

"""
styling/themes.py: Immutable palettes and appearance
presets.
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
from dataclasses import dataclass, replace

from presentation.i18n import QT_TRANSLATE_NOOP


@dataclass(frozen=True)
class Theme:
    """
    Immutable palette and shape settings used to paint the interface.

    :param title: Display name of the appearance.
    :type title: str
    :param background: Main surface background color.
    :type background: str
    :param ink: Primary foreground color.
    :type ink: str
    :param muted: Secondary foreground color.
    :type muted: str
    :param line: Border and separator color.
    :type line: str
    :param accent: Highlight color.
    :type accent: str
    :param selected: Selection background color.
    :type selected: str
    :param radius: Rounded-corner radius in logical pixels.
    :type radius: int
    :param glow: Optional sequence of decorative glow colors.
    :type glow: tuple[str, ...]
    :param dark: Whether this palette represents a dark appearance.
    :type dark: bool
    :param highlight_gradient: Optional card and timer gradient.
    :type highlight_gradient: tuple[str, ...]
    """

    title: str
    background: str
    ink: str
    muted: str
    line: str
    accent: str
    selected: str
    radius: int
    glow: tuple[str, ...] = ()
    dark: bool = False
    highlight_gradient: tuple[str, ...] = ()

    @property
    def card(self) -> str:
        """
        Return the card surface color appropriate to this palette.

        :return: A dark charcoal or white card color.
        :rtype: str
        """

        return "#202125" if self.dark else "#ffffff"


THEMES: dict[str, Theme] = {
    "default_light": Theme(
        QT_TRANSLATE_NOOP("swiftGuard", "Default · Light"),
        "#f5f6f8",
        "#22282f",
        "#687480",
        "#dce1e7",
        "#236aa6",
        "#e4eef8",
        32,
    ),
    "graphite": Theme(
        QT_TRANSLATE_NOOP("swiftGuard", "Silver Mist · Graphite gradient"),
        "#f5f6f8",
        "#26292e",
        "#69717c",
        "#dce1e7",
        "#505d70",
        "#e9edf2",
        32,
        ("#8b98a9", "#465364"),
    ),
    "cobalt": Theme(
        QT_TRANSLATE_NOOP("swiftGuard", "Coastal · Blue & ice"),
        "#f5f6f8",
        "#22282f",
        "#687480",
        "#dce1e7",
        "#365da8",
        "#eaf0fb",
        32,
        ("#6894de", "#74c8d3"),
    ),
    "forest": Theme(
        QT_TRANSLATE_NOOP("swiftGuard", "Northern Light · Sage & gold"),
        "#f5f6f8",
        "#22282f",
        "#687480",
        "#dce1e7",
        "#38634e",
        "#e9f1eb",
        32,
        ("#77ad96", "#d0b77d", "#8ba6b7"),
    ),
    "ember": Theme(
        QT_TRANSLATE_NOOP("swiftGuard", "Dune · Sand & terracotta"),
        "#f5f6f8",
        "#22282f",
        "#687480",
        "#dce1e7",
        "#876342",
        "#f3ede5",
        32,
        ("#d5af79", "#cc8b7d", "#a9b5c5"),
    ),
    "classic_dark": Theme(
        QT_TRANSLATE_NOOP("swiftGuard", "swiftGuard Classic · Dark"),
        "#121315",
        "#f3f1f5",
        "#a7a5af",
        "#35343d",
        "#ea7987",
        "#352a30",
        32,
        ("#ea7987", "#514998", "#c89370"),
        True,
        ("#ea7987", "#ce65a8", "#8964c5"),
    ),
}
THEMES["default_dark"] = replace(
    THEMES["default_light"],
    title=QT_TRANSLATE_NOOP("swiftGuard", "Dark"),
    background="#171a1e",
    ink="#edf1f5",
    muted="#a1acb8",
    line="#39424c",
    accent="#70b3e0",
    selected="#253b4e",
    dark=True,
)
THEMES["classic_light"] = replace(
    THEMES["classic_dark"],
    title=QT_TRANSLATE_NOOP("swiftGuard", "swiftGuard Classic · Light"),
    background="#f8f5f6",
    ink="#2d272d",
    muted="#766b76",
    line="#e5dce2",
    selected="#f9e6e9",
    dark=False,
)
THEMES["high_contrast"] = Theme(
    QT_TRANSLATE_NOOP("swiftGuard", "High contrast"),
    "#ffffff",
    "#000000",
    "#333333",
    "#454545",
    "#003b80",
    "#dbeaff",
    32,
)
THEMES["high_contrast_dark"] = replace(
    THEMES["high_contrast"],
    background="#000000",
    ink="#ffffff",
    muted="#dedede",
    line="#c0c0c0",
    accent="#8bcaff",
    selected="#172d40",
    dark=True,
)


# Shared countdown tint for the wordmark, defuse glow and window mist.
ALARM_GLOW = "#e2703f"
# Incident tones for the window mist, keyed by brand tone.
TONE_GLOWS = {"alarm": ALARM_GLOW, "critical": "#dc4f4f"}


def tone_accent(
    theme: Theme,
    tone: str,
) -> str:
    """
    Choose the readable incident color for wordmark accents.

    :param theme: Active palette whose brightness selects the shade.
    :type theme: Theme
    :param tone: Brand tone, either ``alarm`` or ``critical``.
    :type tone: str
    :return: Hex color for the accent part of the wordmark.
    :rtype: str
    """

    if tone == "critical":
        return "#e46a6a" if theme.dark else "#ad3d3d"
    return "#e07a4a" if theme.dark else "#aa4d28"


def normalize_appearance(mode: str) -> str:
    """
    Normalize stored Classic palette names to their adaptive mode.

    :param mode: Stored or explicitly requested appearance.
    :type mode: str
    :return: Canonical appearance mode.
    :rtype: str
    """

    return "classic" if mode in ("classic_light", "classic_dark") else mode


def resolve_theme(
    mode: str,
    *,
    dark: bool,
) -> str:
    """
    Resolve an adaptive appearance without changing fixed palettes.

    :param mode: Canonical appearance mode or fixed palette key.
    :type mode: str
    :param dark: Whether the operating system requests dark colors.
    :type dark: bool
    :return: Palette key for the requested appearance.
    :rtype: str
    """

    family = {
        "system": "default",
        "classic": "classic",
        "high_contrast": "high_contrast",
    }.get(mode)
    if family is None:
        return mode
    if dark:
        return f"{family}_dark"
    return "high_contrast" if family == "high_contrast" else f"{family}_light"
