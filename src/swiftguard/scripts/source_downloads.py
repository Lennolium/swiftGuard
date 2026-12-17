#!/usr/bin/env python3

"""
scripts/source_downloads.py: Download and verify upstream archives.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import hashlib
import urllib.request
from pathlib import Path

from scripts.upstream_sources import Source


def _download(
    source: Source,
    destination: Path,
) -> None:
    """
    Download bounded archive bytes and require the pinned digest.

    :param source: Upstream source identity.
    :type source: Source
    :param destination: New archive path.
    :type destination: pathlib.Path
    :return: None.
    :rtype: None
    """

    digest = hashlib.sha256()
    size = 0
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    try:
        with (
            _source_opener().open(source.url, timeout=120) as response,
            destination.open("xb") as output,
        ):
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > 200 * 1024 * 1024:
                    raise RuntimeError(
                        f"Source archive too large: {source.name}"
                    )
                digest.update(chunk)
                output.write(chunk)
        if digest.hexdigest() != source.sha256:
            raise RuntimeError(f"Source checksum mismatch: {source.name}")
    except (OSError, RuntimeError):
        destination.unlink(missing_ok=True)
        raise


def _source_opener() -> urllib.request.OpenerDirector:
    """
    Allow only HTTPS transport, including redirect destinations.

    :return: Opener without HTTP, FTP or local-file handlers.
    :rtype: urllib.request.OpenerDirector
    """

    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.HTTPSHandler(),
        urllib.request.HTTPRedirectHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPErrorProcessor(),
        urllib.request.UnknownHandler(),
    ):
        opener.add_handler(handler)
    return opener
