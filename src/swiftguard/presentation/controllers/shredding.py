#!/usr/bin/env python3

"""
controllers/shredding.py: Coordinate persisted shredding selections.

Own selection revisions and admit only matching helper results.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import logging
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Literal

from core.storage.settings import SettingsTransferError

if TYPE_CHECKING:
    from core.protection.model import ProtectionModel
    from core.protection.responses import ResponseResult
    from core.storage.preference_writer import PreferenceWriter

# Preserve the existing diagnostic channel for selection failures.
LOGGER = logging.getLogger("presentation.pages.shredding")


class ShreddingSelection:
    """
    Own selection commits and stale-result checks without widgets.
    """

    def __init__(
        self,
        model: ProtectionModel,
        writer: PreferenceWriter,
        critical_access: Callable[[], bool],
    ) -> None:
        """
        Capture verified selections without starting helper work.

        :param model: Configuration authority and failure latch.
        :type model: ProtectionModel
        :param writer: Pending preferences or isolated fixture state.
        :type writer: PreferenceWriter
        :param critical_access: Current authorization for user edits.
        :type critical_access: Callable[[], bool]
        :return: None.
        :rtype: None
        """

        self.model = model
        self.writer = writer
        self.critical_access = critical_access
        preferences = writer.preferences
        self.enabled = preferences.shred_enabled
        self.paths = preferences.shred_paths
        self.revision = 0
        self.check_revision: int | None = None

    def save(
        self,
        *,
        enabled: bool,
        paths: tuple[str, ...],
        force: bool | None = None,
        completed_response: bool = False,
    ) -> Literal["saved", "blocked", "failed"]:
        """
        Commit before updating the selection or advancing its revision.

        :param enabled: Future shredding response selection.
        :type enabled: bool
        :param paths: Complete ordered target selection.
        :type paths: tuple[str, ...]
        :param force: Optional update to the force-close preference.
        :type force: bool or None
        :param completed_response: Remove confirmed deleted targets.
        :type completed_response: bool
        :return: Saved, denied or failed commit.
        :rtype: Literal["saved", "blocked", "failed"]
        """

        if self.model.configuration_error:
            return "blocked"
        if not completed_response and not self.critical_access():
            LOGGER.warning(
                "Shredding selection edit denied: settings access expired"
            )
            return "blocked"
        store = self.model.configuration_store
        selected_force = (
            self.writer.preferences.shred_force if force is None else force
        )
        if store is not None:
            try:
                store.update(
                    preferences=replace(
                        store.preferences,
                        shred_enabled=enabled,
                        shred_paths=paths,
                        shred_force=selected_force,
                    )
                )
            except (SettingsTransferError, OSError):
                LOGGER.error("Shredding selection could not be saved")
                return "failed"
        else:
            self.writer.edit(
                shred_enabled=enabled,
                shred_paths=paths,
                shred_force=selected_force,
            )
        self.enabled = enabled
        if self.paths != paths:
            self.revision += 1
        self.paths = paths
        return "saved"

    def finish_check(
        self,
        existing: tuple[str, ...],
    ) -> Literal["inactive", "blocked", "stale", "ready"]:
        """
        Retire a pending permission check before considering its result.

        :param existing: Selection captured at check request time.
        :type existing: tuple[str, ...]
        :return: Whether the result matches the active selection.
        :rtype: Literal["inactive", "blocked", "stale", "ready"]
        """

        revision = self.check_revision
        if revision is None:
            return "inactive"
        self.check_revision = None
        if self.model.configuration_error:
            return "blocked"
        if revision != self.revision or existing != self.paths:
            return "stale"
        return "ready"

    def remaining_paths(
        self,
        result: ResponseResult,
    ) -> tuple[str, ...] | None:
        """
        Remove only confirmed targets from the originating request.

        :param result: Incident-bound helper completion evidence.
        :type result: ResponseResult
        :return: Updated selection, or None for ineligible evidence.
        :rtype: tuple[str, ...] or None
        """

        if (
            result.component != "shred"
            or result.status not in ("executed", "unknown")
            or (
                result.request.incident.simulation
                and not result.request.live_test
            )
        ):
            return None
        completed = set(result.deleted_paths)
        if result.status == "executed" and not completed:
            completed = set(result.request.shred_paths)
        completed.intersection_update(result.request.shred_paths)
        return tuple(path for path in self.paths if path not in completed)
