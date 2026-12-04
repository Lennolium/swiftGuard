#!/usr/bin/env python3

"""
platform/build_check.py: Inert compiled-artifact verification.

Never construct the monitored interface, read settings, request
permissions or contact the helper. This is only a packaging entry point.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import importlib
import json
import logging
import ssl
import subprocess
import sys
import tempfile
from pathlib import Path


def verify_smtp_worker() -> None:
    """
    Exercise the shared worker launch without SMTP or persistent state.

    :return: None.
    :rtype: None
    :raises RuntimeError: If the inert request fails unexpectedly.
    """

    from core.notifications.mail import worker_command

    executable, arguments = worker_command()
    result = subprocess.run(  # noqa: S603 -- Own worker; fixed inert input.
        [executable, *arguments],
        input="{}",
        text=True,
        capture_output=True,
        timeout=10,
        cwd=Path(executable).parent,
        check=False,
    )
    if (
        result.returncode != 1
        or result.stdout.strip() != "configuration"
        or result.stderr
    ):
        raise RuntimeError("Compiled SMTP worker launch check failed")


def verify() -> int:
    """
    Verify native imports, embedded assets and bounded import paths.

    :return: Zero only after every dependency check succeeds.
    :rtype: int
    :raises RuntimeError: If not isolated production code.
    """

    from core.platform._production_identity import (
        HELPER_CDHASH,
        PRODUCTION,
    )

    if not PRODUCTION or "__compiled__" not in globals():
        raise RuntimeError("Not an isolated production artifact")
    plugins = Path(sys.executable).parent / "PySide6/qt-plugins"
    for relative in (
        "platforms/libqcocoa.dylib",
        "multimedia/libdarwinmediaplugin.dylib",
        "imageformats/libqjpeg.dylib",
        "iconengines/libqsvgicon.dylib",
    ):
        if not (plugins / relative).is_file():
            raise RuntimeError(f"Required Qt plug-in unavailable: {relative}")
    for module in (
        "AppKit",
        "Foundation",
        "Security",
        "core.platform.helper_signing",
        "LocalAuthentication",
        "keyring.backends.macOS",
        "keyring.backends.macOS.api",
        "cryptography.fernet",
        "PySide6.QtWidgets",
        "PySide6.QtSvg",
        "PySide6.QtMultimedia",
        "PySide6.QtNetwork",
        "ui",
    ):
        importlib.import_module(module)
    from cryptography.fernet import Fernet
    from Foundation import NSObject
    from PySide6.QtWidgets import QApplication

    import resources  # noqa: F401 - Registers the compiled Qt collection.
    from core.platform.location import _native_types

    _application = QApplication(["swiftGuard-build-check"])
    verify_logging()
    verify_smtp_worker()
    # Exercise bridge object creation without TCC, Keychain or sensors.
    if NSObject.alloc().init() is None:
        raise RuntimeError("Native object bridge unavailable")
    _native_types()
    _verify_signing()
    cipher = Fernet(Fernet.generate_key())
    if cipher.decrypt(cipher.encrypt(b"build-check")) != b"build-check":
        raise RuntimeError("Bundled encryption unavailable")
    context = ssl.create_default_context()
    if not context.cert_store_stats()["x509_ca"]:
        raise RuntimeError("System TLS certificate roots unavailable")
    _verify_image_resources()
    print(json.dumps({"production": True, "helper_cdhash": HELPER_CDHASH}))
    return 0


def verify_logging() -> None:
    """
    Exercise startup logging with temporary files in the compiled app.

    Native fault registration uses the production path, including its
    explicit EPERM warning. No existing application logs are accessed.

    :return: None.
    :rtype: None
    :raises RuntimeError: If the startup record cannot be persisted.
    :raises OSError: If logging setup fails.
    """

    from core import logging_config

    root = logging.getLogger()
    previous_handlers = tuple(root.handlers)
    previous_level = root.level
    try:
        with tempfile.TemporaryDirectory() as directory:
            path = logging_config.configure_logging(
                Path(directory), native_faults=True
            )
            marker = "Compiled startup logging check"
            logging.getLogger(__name__).info(marker)
            for handler in root.handlers:
                handler.flush()
            if marker not in path.read_text(encoding="utf-8"):
                raise RuntimeError("Compiled startup logging unavailable")
    finally:
        stream = logging_config._fault_stream
        if stream is not None:
            import faulthandler

            faulthandler.disable()
            stream.close()
            logging_config._fault_stream = None
        logging.captureWarnings(False)
        for handler in root.handlers[:]:
            if handler not in previous_handlers:
                root.removeHandler(handler)
                handler.close()
        root.setLevel(previous_level)


def _verify_image_resources() -> None:
    """
    Verify the embedded icon and encode a JPEG in memory.

    :return: None.
    :rtype: None
    :raises RuntimeError: If a resource or encoder is unavailable.
    """

    from PySide6.QtCore import QBuffer, QByteArray, QFile, QIODevice
    from PySide6.QtGui import QImage, QImageWriter

    if not QFile.exists(":/swiftguard/assets/icons/tether.svg"):
        raise RuntimeError("Compiled resources unavailable")
    image = QImage(2, 2, QImage.Format.Format_RGB32)
    image.fill(0)
    buffer = QBuffer()
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        raise RuntimeError("Build-check buffer unavailable")
    writer = QImageWriter(buffer, QByteArray(b"jpeg"))
    if not writer.write(image):
        raise RuntimeError("Bundled JPEG image plug-in unavailable")


def _verify_signing() -> None:
    """
    Verify a signature with an ephemeral, memory-only key.

    :return: None.
    :rtype: None
    :raises RuntimeError: If native key creation or validation fails.
    """

    import Security as native

    from core.platform.helper_signing import NativeSigningKey

    ephemeral, error = native.SecKeyCreateRandomKey(
        {
            native.kSecAttrKeyType: native.kSecAttrKeyTypeECSECPrimeRandom,
            native.kSecAttrKeySizeInBits: 256,
            native.kSecAttrIsExtractable: False,
            native.kSecAttrIsSensitive: True,
            native.kSecPrivateKeyAttrs: {
                native.kSecAttrIsPermanent: False,
            },
        },
        None,
    )
    if ephemeral is None or error is not None:
        raise RuntimeError("Native ephemeral signing key unavailable")
    public_key = native.SecKeyCopyPublicKey(ephemeral)
    if public_key is None:
        raise RuntimeError("Native signing public key unavailable")
    public_data, error = native.SecKeyCopyExternalRepresentation(
        public_key, None
    )
    if public_data is None or error is not None:
        raise RuntimeError("Native signing public key export unavailable")
    key = NativeSigningKey(ephemeral, bytes(public_data))
    message = b"swiftGuard inert build signing check"
    signature = key.sign(message)
    verified, error = native.SecKeyVerifySignature(
        public_key,
        native.kSecKeyAlgorithmECDSASignatureMessageX962SHA256,
        message,
        signature,
        None,
    )
    if not verified or error is not None:
        raise RuntimeError("Native signing verification failed")
