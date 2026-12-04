#!/usr/bin/env python3

"""
platform/production_runtime.py: Bound imports and Qt plug-ins in builds.

The app-only Library Validation exception makes the signed bundle's
read-only code and explicit loader paths important defense boundaries.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import os
import sys
from pathlib import Path


def configure() -> None:
    """
    Reject external Python paths and pin native and Qt loader roots.

    Run before importing the application or creating any Qt objects.
    No settings, permissions, hardware or helper are accessed.

    :return: None.
    :rtype: None
    :raises RuntimeError: If compiled paths are unsafe or incomplete.
    """

    binary_directory = Path(sys.executable).parent.resolve(strict=True)
    if "site" in sys.modules or any(
        not entry
        or not Path(entry).is_absolute()
        or not Path(entry).resolve().is_relative_to(binary_directory)
        for entry in sys.path
    ):
        raise RuntimeError("Production import path is not isolated")
    for key in tuple(os.environ):
        if key.startswith(
            (
                "QT_",
                "QML_",
                "QML2_",
                "PYSIDE",
                "SHIBOKEN",
                "PYTHON",
                "DYLD_",
                "OPENSSL_",
                "SSLKEYLOGFILE",
                "SSL_CERT_",
            )
        ):
            del os.environ[key]
    # Homebrew libraries otherwise retain writable default paths.
    os.environ["OPENSSL_CONF"] = "/dev/null"
    os.environ["OPENSSL_MODULES"] = str(binary_directory)
    os.environ["OPENSSL_ENGINES"] = str(binary_directory)
    os.environ["SSL_CERT_FILE"] = "/etc/ssl/cert.pem"
    os.environ["SSL_CERT_DIR"] = str(binary_directory)
    # ctypes.util.find_library otherwise prefers the working directory,
    # HOME and Homebrew over system frameworks, e.g. for keyring.
    os.chdir("/")
    from ctypes.macholib import dyld

    # Typeshed omits both fallback lists.
    library = dyld.DEFAULT_LIBRARY_FALLBACK  # type: ignore[attr-defined]
    framework = dyld.DEFAULT_FRAMEWORK_FALLBACK  # type: ignore[attr-defined]
    library[:] = ["/usr/lib"]
    framework[:] = ["/System/Library/Frameworks"]
    plugins = binary_directory / "PySide6/qt-plugins"
    if not plugins.is_dir() or not plugins.resolve().is_relative_to(
        binary_directory
    ):
        raise RuntimeError("Bundled Qt plug-ins unavailable")
    from PySide6.QtCore import QCoreApplication

    QCoreApplication.setLibraryPaths([str(plugins)])
