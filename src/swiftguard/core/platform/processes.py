#!/usr/bin/env python3

"""
platform/processes.py: Retain killed children until asynchronous exit.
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
from PySide6.QtCore import QProcess

_RETIRING: set[QProcess] = set()


def retire_process(process: QProcess) -> None:
    """
    Kill without blocking or destroying a still-running Qt process.

    :param process: Owned child being discarded permanently.
    :type process: QProcess
    :return: None.
    :rtype: None
    """

    if process in _RETIRING:
        return
    if process.state() == QProcess.ProcessState.NotRunning:
        return
    process.setParent(None)
    _RETIRING.add(process)

    def release(*_: object) -> None:
        """
        Release only after the backend has actually stopped.

        :param _: Ignored completion or error arguments.
        :type _: object
        :return: None.
        :rtype: None
        """

        if process.state() == QProcess.ProcessState.NotRunning:
            _RETIRING.discard(process)
            process.deleteLater()

    process.finished.connect(release)
    process.errorOccurred.connect(release)
    process.kill()
    release()
