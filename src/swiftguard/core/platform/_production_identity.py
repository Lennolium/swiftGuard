#!/usr/bin/env python3

"""
platform/_production_identity.py: Build-time production identity inputs.

The isolated production build replaces this module before compilation.
Never read these values from environment variables or writable files.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-29"
__status__ = "Development"

PRODUCTION = False
HELPER_CDHASH = ""
HELPER_PATH = "/Library/PrivilegedHelperTools/swiftGuardhelper"
