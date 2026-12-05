#!/usr/bin/env python3

"""
main.py: Launch swiftGuard and propagate its process exit status.

Provide the executable entry point while keeping application
construction, command-line options and event-loop management in the
presentation package.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

# Imports.
import sys

if __name__ == "__main__":
    from core.platform._production_identity import PRODUCTION

    if PRODUCTION:
        from core.platform.production_runtime import configure

        configure()
    if sys.argv[1:] == ["--smtp-worker"]:
        from core.notifications.mail import main as smtp_main

        smtp_main()
    elif sys.argv[1:] == ["--verify-build"]:
        from core.platform.build_check import verify

        raise SystemExit(verify())
    else:
        from ui import main

        raise SystemExit(main())
