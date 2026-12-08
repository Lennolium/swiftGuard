#!/usr/bin/env python3

"""
controllers/test_shredding.py: Isolated selection and commit contracts.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from core.protection.incident import Incident, ResponseRequest
from core.protection.model import Event, ProtectionModel, Rule
from core.protection.responses import ResponseResult
from core.storage.preference_writer import PreferenceWriter
from core.storage.preferences import Preferences
from core.storage.settings import ConfigurationStore
from presentation.controllers.shredding import ShreddingSelection
from tests.core.storage.test_settings import MemoryPasswords


class ShreddingSelectionTests(unittest.TestCase):
    """
    Verify coordinator state without pickers or helper processes.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Share the Qt event loop required by model timers.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """
        Use encrypted temporary configuration and inert model services.

        :return: None.
        :rtype: None
        """

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = ConfigurationStore(
            Path(directory.name) / "settings.enc", MemoryPasswords()
        )
        self.model = ProtectionModel(configuration_store=self.store)
        self.addCleanup(self.model.close)
        self.writer = PreferenceWriter(self.store)
        self.addCleanup(lambda: self.writer.close(save=False))
        self.authorized = True
        self.selection = ShreddingSelection(
            self.model, self.writer, lambda: self.authorized
        )

    def test_commit_precedes_state_update_and_revision_changes(self) -> None:
        """
        Publish paths only after a successful durable commit.

        :return: None.
        :rtype: None
        """

        paths = ("/synthetic/first", "/synthetic/second")
        observed: list[tuple[tuple[str, ...], int]] = []
        update = self.store.update

        def commit(*, preferences: Preferences) -> None:
            """
            Observe the old selection at the persistence boundary.

            :param preferences: Forwarded configuration update.
            :type preferences: Preferences
            :return: None.
            :rtype: None
            """

            observed.append((self.selection.paths, self.selection.revision))
            update(preferences=preferences)

        with patch.object(self.store, "update", side_effect=commit):
            self.assertEqual(
                self.selection.save(enabled=True, paths=paths, force=True),
                "saved",
            )
        self.assertEqual(observed, [((), 0)])
        self.assertEqual(self.selection.paths, paths)
        self.assertEqual(self.selection.revision, 1)
        self.assertEqual(self.store.preferences.shred_paths, paths)
        self.assertTrue(self.store.preferences.shred_force)
        self.assertEqual(
            self.selection.save(enabled=False, paths=paths), "saved"
        )
        self.assertEqual(self.selection.revision, 1)
        self.assertTrue(self.store.preferences.shred_force)

    def test_denial_and_write_failure_leave_selection_unchanged(self) -> None:
        """
        Keep failed or unauthorized edits out of accepted UI state.

        :return: None.
        :rtype: None
        """

        self.authorized = False
        with patch.object(self.store, "update") as update:
            self.assertEqual(
                self.selection.save(enabled=True, paths=("/synthetic/new",)),
                "blocked",
            )
            update.assert_not_called()
        self.authorized = True
        with patch.object(self.store, "update", side_effect=OSError):
            self.assertEqual(
                self.selection.save(enabled=True, paths=("/synthetic/new",)),
                "failed",
            )
        self.assertEqual(self.selection.paths, ())
        self.assertFalse(self.selection.enabled)
        self.assertEqual(self.selection.revision, 0)
        self.model.configuration_error = "blocked fixture"
        self.assertEqual(
            self.selection.save(
                enabled=True,
                paths=("/synthetic/new",),
                completed_response=True,
            ),
            "blocked",
        )

    def test_permission_results_are_one_shot_and_revision_bound(self) -> None:
        """
        Reject late results even when paths return to their old value.

        :return: None.
        :rtype: None
        """

        selection = self.selection
        self.assertEqual(selection.finish_check(()), "inactive")
        selection.check_revision = selection.revision
        self.assertEqual(selection.finish_check(()), "ready")
        self.assertEqual(selection.finish_check(()), "inactive")
        selection.check_revision = selection.revision
        selection.save(enabled=False, paths=("/synthetic/new",))
        selection.save(enabled=False, paths=())
        self.assertEqual(selection.finish_check(()), "stale")
        selection.check_revision = selection.revision
        self.assertEqual(
            selection.finish_check(("/synthetic/other",)), "stale"
        )
        selection.check_revision = selection.revision
        self.model.configuration_error = "blocked fixture"
        self.assertEqual(selection.finish_check(()), "blocked")
        self.assertIsNone(selection.check_revision)

    def test_completion_cannot_remove_new_or_unconfirmed_targets(self) -> None:
        """
        Limit cleanup to confirmed request targets and live evidence.

        :return: None.
        :rtype: None
        """

        stamp = datetime(2026, 1, 2)
        rule = Rule()
        event = Event(stamp, "Fixture", "", "USB", "", rule=rule)
        request = ResponseRequest(
            Incident("fixture", event, rule, False),
            stamp,
            shred_paths=("/synthetic/old",),
        )
        self.selection.paths = ("/synthetic/old", "/synthetic/new")
        result = ResponseResult(
            request,
            "unknown",
            "uncertain",
            component="shred",
            deleted_paths=("/synthetic/old", "/synthetic/new"),
        )
        self.assertEqual(
            self.selection.remaining_paths(result), ("/synthetic/new",)
        )
        self.assertEqual(
            self.selection.remaining_paths(replace(result, deleted_paths=())),
            self.selection.paths,
        )
        self.assertEqual(
            self.selection.remaining_paths(
                replace(result, status="executed", deleted_paths=())
            ),
            ("/synthetic/new",),
        )
        self.assertIsNone(
            self.selection.remaining_paths(
                replace(result, component="primary")
            )
        )
        simulated = replace(
            request, incident=replace(request.incident, simulation=True)
        )
        self.assertIsNone(
            self.selection.remaining_paths(replace(result, request=simulated))
        )
        self.authorized = False
        self.assertEqual(
            self.selection.save(
                enabled=True,
                paths=("/synthetic/new",),
                completed_response=True,
            ),
            "saved",
        )
