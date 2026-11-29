#!/usr/bin/env python3
"""Workspace CLI for the canonical app-side asynchronous helper client."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "swiftguard"))

from core.platform.helper_client import (  # noqa: F401
    HelperClient,
    HelperResponse,
    ProtocolError,
    UncertainOutcome,
    _main,
)

if __name__ == "__main__":
    asyncio.run(_main())
