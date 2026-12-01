#!/usr/bin/env python3

"""
tests/__init__.py: Discover UI and history regression tests.
"""

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.36"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

os.environ.setdefault(
    "HYPOTHESIS_STORAGE_DIRECTORY",
    str(PROJECT_ROOT.parent.parent / "build" / "hypothesis"),
)

from tests.support.qt_messages import install_offscreen_filter

install_offscreen_filter()
