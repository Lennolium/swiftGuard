#!/usr/bin/env python3

"""
styling/styles.py: Cache QSS templates and substitute theme
values.

Load editable stylesheets from the registered Qt resources and expand
their placeholders using the selected palette. Missing resources or
tokens raise errors.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

# Imports.
from functools import cache
from string import Template

from resources import PREFIX, read_text

if TYPE_CHECKING:
    from presentation.styling.themes import Theme


STYLES = f"{PREFIX}/assets/styles"


@cache
def template(name: str) -> Template:
    """
    Load and cache an embedded stylesheet as a string template.

    :param name: Stylesheet basename without the QSS extension.
    :type name: str
    :return: Cached template containing the resource text.
    :rtype: Template
    """

    return Template(read_text(f"{STYLES}/{name}.qss"))


def style(
    name: str,
    **values: str | float,
) -> str:
    """
    Substitute supplied values into a named stylesheet template.

    :param name: Stylesheet basename without the QSS extension.
    :type name: str
    :param values: Template placeholder names and replacement values.
    :type values: str | int | float
    :return: Expanded Qt stylesheet.
    :rtype: str
    :raises KeyError: If a required template placeholder has no value.
    """

    return template(name).substitute(values)


def stylesheet(
    theme: Theme,
    name: str | None = None,
) -> str:
    """
    Build the application stylesheet from a theme's colors and dark-mode
    flag.

    :param theme: Palette exposing the color attributes used by the QSS
        template.
    :type theme: Theme
    :param name: Compatibility argument; the application template is
        always used.
    :type name: str | None
    :return: Expanded application-wide Qt stylesheet.
    :rtype: str
    """

    return style(
        "application",
        ink=theme.ink,
        muted=theme.muted,
        line=theme.line,
        card=theme.card,
        selected=theme.selected,
        accent=theme.accent,
        background=theme.background,
        quit_color="#e5a89c" if theme.dark else "#854f43",
        quit_background="#3a2826" if theme.dark else "#f7e5df",
    )
