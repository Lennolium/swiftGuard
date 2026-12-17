#!/usr/bin/env python3

"""
storage/integrity.py: Recheck authenticated settings off the UI
thread.

Compare disk state with the last verified in-memory anchor. Never adopt
external changes, create a baseline, or access Keychain in a worker.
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
import hmac
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from core.exceptions import (
    ConfigurationIntegrityError,
    SettingsTransferError,
    configuration_failure_reason,
)
from core.storage.settings import read_regular_file

if TYPE_CHECKING:
    from core.storage.settings import ConfigurationStore

ConfigurationState = tuple[Path, Path | None, str | None]
LOGGER = logging.getLogger(__name__)


def verify_configuration(state: ConfigurationState) -> None:
    """
    Check file contents against the last authenticated configuration.

    :param state: Destination, authoritative source and expected anchor.
    :type state: tuple[pathlib.Path, pathlib.Path or None, str or None]
    :return: None.
    :rtype: None
    :raises ConfigurationIntegrityError: If disk state is unexpected.
    :raises OSError: If the configuration cannot be read.
    """

    destination, source, anchor = state
    if source is None:
        if destination.exists() or destination.is_symlink():
            raise ConfigurationIntegrityError(
                "Configuration appeared externally"
            )
        return
    if source != destination and (
        destination.exists() or destination.is_symlink()
    ):
        raise ConfigurationIntegrityError("Configuration appeared externally")
    actual = hashlib.blake2b(
        read_regular_file(source), person=b"swiftGuard-2024"
    ).hexdigest()
    if anchor is None or not hmac.compare_digest(actual, anchor):
        raise ConfigurationIntegrityError("Configuration changed externally")


class VerificationSignals(QObject):
    """
    Deliver immutable verification results to the owning Qt thread.
    """

    completed = Signal(object, bool, str)


class VerificationTask(QRunnable):
    """
    Verify one bounded file snapshot without reading live model state.
    """

    def __init__(
        self,
        state: ConfigurationState,
        signals: VerificationSignals,
    ) -> None:
        """
        Capture expected state and the retained result bridge.

        :param state: Immutable configuration paths and anchor.
        :type state: ConfigurationState
        :param signals: Parentless bridge retained until completion.
        :type signals: VerificationSignals
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.state = state
        self.signals = signals

    def run(self) -> None:
        """
        Publish success or a sanitized failure without file contents.

        :return: None.
        :rtype: None
        """

        try:
            verify_configuration(self.state)
        except (OSError, SettingsTransferError) as error:
            valid = False
            reason = configuration_failure_reason(error)
        else:
            valid = True
            reason = ""
        self.signals.completed.emit(self.state, valid, reason)


class ConfigurationIntegrityMonitor(QObject):
    """
    Check every ten seconds and latch the first current failure.
    """

    failed = Signal()

    def __init__(
        self,
        store: ConfigurationStore,
        parent: QObject,
    ) -> None:
        """
        Schedule serial verification without polling the Keychain.

        :param store: Authenticated settings service owned by the UI.
        :type store: ConfigurationStore
        :param parent: Owner of the monitor and its lifetime.
        :type parent: QObject
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.store = store
        self.closed = False
        self.pending = False
        self.pool = QThreadPool.globalInstance()
        self.signals = VerificationSignals()
        self.signals.completed.connect(self.completed)
        self.timer = QTimer(self)
        self.timer.setInterval(10000)
        self.timer.timeout.connect(self.check)
        self.timer.start()
        QTimer.singleShot(0, self.check)

    def state(self) -> ConfigurationState:
        """
        Snapshot the latest source and anchor on the owning thread.

        :return: Destination, authoritative source and expected anchor.
        :rtype: ConfigurationState
        """

        return self.store.path, self.store.source, self.store.anchor

    def check(self) -> None:
        """
        Submit at most one bounded verification task at a time.

        :return: None.
        :rtype: None
        """

        if self.closed or self.pending or self.store.failed:
            return
        self.pending = True
        self.pool.start(VerificationTask(self.state(), self.signals))

    def completed(
        self,
        state: ConfigurationState,
        valid: bool,
        reason: str = "unknown",
    ) -> None:
        """
        Ignore superseded results after an authorized settings commit.

        :param state: Expected state used by the completed worker.
        :type state: ConfigurationState
        :param valid: Whether the file matched its expected anchor.
        :type valid: bool
        :param reason: Sanitized verification failure identifier.
        :type reason: str
        :return: None.
        :rtype: None
        """

        self.pending = False
        if self.closed or self.store.failed:
            return
        if state != self.state():
            self.check()
            return
        if not valid:
            self.timer.stop()
            self.store.failed = True
            self.store.failure_reason = reason
            self.store.emergency_reason = (
                reason if reason in ("hash", "missing") else None
            )
            LOGGER.critical(
                "Runtime configuration verification failed; edits blocked: "
                f"reason={reason}"
            )
            self.failed.emit()

    def stop(self) -> None:
        """
        Stop scheduling without joining the immutable read-only task.

        :return: None.
        :rtype: None
        """

        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        if self.pending:
            self.signals.completed.connect(self.signals.deleteLater)
        else:
            self.signals.deleteLater()
