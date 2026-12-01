#!/usr/bin/env python3

"""
swiftguardhelper/client.py: Workspace CLI for the helper client.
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
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "swiftguard"))

from core.platform.helper_client import (
    HelperClient,
    HelperResponse,
    ProtocolError,
    UncertainOutcome,
    _main,
)

__all__ = [
    "HelperClient",
    "HelperResponse",
    "ProtocolError",
    "UncertainOutcome",
]

if __name__ == "__main__":
    asyncio.run(_main())
