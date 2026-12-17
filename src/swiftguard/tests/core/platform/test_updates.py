#!/usr/bin/env python3

"""
platform/test_updates.py: Validate release parsing and inert Qt
requests.

All responses and deadlines are simulated; no network is contacted.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

# Imports.
import json
import unittest
from dataclasses import FrozenInstanceError
from typing import ClassVar
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QByteArray, QObject, Signal
from PySide6.QtNetwork import QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QApplication

from core.platform.updates import (
    CURRENT_VERSION,
    MAX_NOTES_LENGTH,
    MAX_RESPONSE_BYTES,
    RELEASE_ENDPOINT,
    RELEASE_TAG_BASE,
    REQUEST_TIMEOUT_MS,
    Release,
    UpdateService,
    _newer,
    _version,
    parse_release,
)


def release_payload(**changes: object) -> bytes:
    """
    Encode a valid stable response with explicit field overrides.

    :param changes: Overrides to the stable release fixture.
    :type changes: object
    :return: UTF-8 encoded JSON response.
    :rtype: bytes
    """

    data: dict[str, object] = {
        "tag_name": "v2.0.0",
        "name": "Untrusted display name",
        "draft": False,
        "prerelease": False,
        "body": "Release notes",
        "html_url": "https://untrusted.example/not-a-release",
    }
    data.update(changes)
    return json.dumps(data).encode("utf-8")


class FakeReply(QObject):
    """
    Provide inert reply signals and bounded reads without Qt networking.
    """

    readyRead = Signal()
    metaDataChanged = Signal()
    finished = Signal()
    errorOccurred = Signal(object)
    sslErrors = Signal(object)

    def __init__(self) -> None:
        """
        Initialize a pending successful response.

        :return: None.
        :rtype: None
        """

        super().__init__()
        self.payload = b""
        self.status: int | None = 200
        self.network_error = QNetworkReply.NetworkError.NoError
        self.content_length = b""
        self.done = False
        self.aborted = False
        self.deleted = False
        self.read_buffer_size = 0
        self.read_sizes: list[int] = []

    def setReadBufferSize(
        self,
        size: int,
    ) -> None:
        """
        Record the requested Qt read-buffer bound.

        :param size: Requested buffer capacity.
        :type size: int
        :return: None.
        :rtype: None
        """

        self.read_buffer_size = size

    def read(
        self,
        size: int,
    ) -> QByteArray:
        """
        Return no more than the requested number of fixture bytes.

        :param size: Maximum bytes to return.
        :type size: int
        :return: Next buffered fixture chunk.
        :rtype: QByteArray
        """

        self.read_sizes.append(size)
        result, self.payload = self.payload[:size], self.payload[size:]
        return QByteArray(result)

    def rawHeader(
        self,
        name: str,
    ) -> QByteArray:
        """
        Return the optional advertised response length.

        :param name: Requested header name.
        :type name: str
        :return: Fixture Content-Length, or an empty header.
        :rtype: QByteArray
        """

        return QByteArray(
            self.content_length if name == "Content-Length" else b""
        )

    def attribute(
        self,
        attribute: QNetworkRequest.Attribute,
    ) -> int | None:
        """
        Return the configured HTTP status.

        :param attribute: Requested Qt response attribute.
        :type attribute: QNetworkRequest.Attribute
        :return: Status code, or None without an HTTP response.
        :rtype: int or None
        """

        return self.status

    def error(self) -> QNetworkReply.NetworkError:
        """
        Return the configured transport error.

        :return: Current fixture transport error.
        :rtype: QNetworkReply.NetworkError
        """

        return self.network_error

    def isFinished(self) -> bool:
        """
        Report whether the fixture has finished or been aborted.

        :return: Fixture completion state.
        :rtype: bool
        """

        return self.done

    def abort(self) -> None:
        """
        Emit synchronous abort signals to exercise reentrancy handling.

        :return: None.
        :rtype: None
        """

        self.aborted = True
        self.done = True
        self.network_error = QNetworkReply.NetworkError.OperationCanceledError
        self.errorOccurred.emit(self.network_error)
        self.finished.emit()

    def deleteLater(self) -> None:
        """
        Record deferred deletion without destroying the test fixture.

        :return: None.
        :rtype: None
        """

        self.deleted = True

    def finish(
        self,
        payload: bytes = b"",
    ) -> None:
        """
        Complete a fixture, leaving final bytes for the finish handler.

        :param payload: Final response bytes.
        :type payload: bytes
        :return: None.
        :rtype: None
        """

        self.payload += payload
        self.done = True
        self.finished.emit()


class ReleaseTests(unittest.TestCase):
    """
    Exercise strict parsing, stable releases, and version precedence.
    """

    def test_release_fields_and_safe_url(self) -> None:
        """
        Build URLs from tags, never display names or remote links.

        :return: None.
        :rtype: None
        """

        result = parse_release(
            release_payload(tag_name="v2.3.4+build.5"), "1.0.0"
        )
        self.assertEqual(
            result,
            Release(
                "2.3.4+build.5",
                RELEASE_TAG_BASE + "v2.3.4%2Bbuild.5",
                "Release notes",
            ),
        )
        assert result is not None
        with self.assertRaises(FrozenInstanceError):
            result.version = "3.0.0"  # type: ignore[misc]

    def test_current_or_older_returns_none(self) -> None:
        """
        Ignore older releases and build-only differences.

        :return: None.
        :rtype: None
        """

        for tag in ("v1.0.0", "0.9.9", "1.0.0+build.10"):
            with self.subTest(tag=tag):
                self.assertIsNone(
                    parse_release(release_payload(tag_name=tag), "1.0.0")
                )
        self.assertIsNotNone(
            parse_release(release_payload(tag_name="1.10.0"), "1.9.9")
        )
        self.assertIsNotNone(
            parse_release(release_payload(tag_name="1.0.0"), "1.0.0-rc.9")
        )

    def test_semver_prerelease_ordering(self) -> None:
        """
        Follow numeric, lexical, and identifier-count precedence.

        :return: None.
        :rtype: None
        """

        versions = (
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-alpha.beta",
            "1.0.0-beta",
            "1.0.0-beta.2",
            "1.0.0-beta.11",
            "1.0.0-rc.1",
            "1.0.0",
            "1.0.1",
            "1.1.0",
            "2.0.0",
        )
        for index, first in enumerate(versions):
            for other_index, second in enumerate(versions):
                with self.subTest(first=first, second=second):
                    self.assertEqual(
                        _newer(_version(first), _version(second)),
                        index > other_index,
                    )

    def test_malformed_json_and_response_types(self) -> None:
        """
        Reject malformed, ambiguous, nonstandard, and oversized JSON.

        :return: None.
        :rtype: None
        """

        for payload in (
            b"",
            b"not-json",
            b"\xff",
            b"[]",
            b"null",
            b'{"draft":false,"draft":true}',
            b'{"number":NaN}',
            b'{"number":Infinity}',
            b"[" * 2000 + b"]" * 2000,
            b" " * (MAX_RESPONSE_BYTES + 1),
        ):
            with (
                self.subTest(payload=payload[:50]),
                self.assertRaisesRegex(ValueError, "^invalid$"),
            ):
                parse_release(payload, "1.0.0")

    def test_invalid_fields_and_tags(self) -> None:
        """
        Require booleans, semantic tags, and text or null release notes.

        :return: None.
        :rtype: None
        """

        changes: tuple[dict[str, object], ...] = (
            {"draft": 0},
            {"draft": None},
            {"prerelease": "false"},
            {"prerelease": 0},
            {"tag_name": None},
            {"tag_name": "1.2"},
            {"tag_name": "1.02.3"},
            {"tag_name": "1.2.3-01"},
            {"tag_name": "v1.2.3\n"},
            {"tag_name": "1.2.3/../../evil"},
            {"tag_name": "https://evil.example/2.0.0"},
            {"tag_name": "1.2.3+bad%tag"},
            {"body": {"html": "bad"}},
        )
        for fields in changes:
            with (
                self.subTest(fields=fields),
                self.assertRaisesRegex(ValueError, "^invalid$"),
            ):
                parse_release(release_payload(**fields), "1.0.0")
        data = json.loads(release_payload())
        del data["draft"]
        with self.assertRaisesRegex(ValueError, "^invalid$"):
            parse_release(json.dumps(data).encode(), "1.0.0")
        with self.assertRaisesRegex(ValueError, "^invalid$"):
            parse_release(release_payload(), "not-a-version")

    def test_no_stable_release(self) -> None:
        """
        Reject drafts, flagged prereleases, and prerelease tags.

        :return: None.
        :rtype: None
        """

        for changes in (
            {"draft": True},
            {"prerelease": True},
            {"tag_name": "2.0.0-rc.1"},
        ):
            with (
                self.subTest(changes=changes),
                self.assertRaisesRegex(ValueError, "^no_release$"),
            ):
                parse_release(release_payload(**changes), "1.0.0")

    def test_notes_are_bounded_plain_text(self) -> None:
        """
        Preserve unrendered notes and strip unsafe control characters.

        :return: None.
        :rtype: None
        """

        result = parse_release(
            release_payload(body="\x00\x1b\x7f\x85Text\n\t" + "x" * 5000),
            "1.0.0",
        )
        assert result is not None
        self.assertTrue(result.notes.startswith("Text\n\t"))
        self.assertLessEqual(len(result.notes), MAX_NOTES_LENGTH)
        result = parse_release(release_payload(body=None), "1.0.0")
        assert result is not None
        self.assertEqual(result.notes, "")


class UpdateServiceTests(unittest.TestCase):
    """
    Exercise bounded requests, one-shot outcomes, and cancellation.
    """

    application: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Retain a shared Qt application without running its event loop.

        :return: None.
        :rtype: None
        """

        existing = QApplication.instance()
        cls.application = (
            existing
            if isinstance(existing, QApplication)
            else QApplication([])
        )

    def setUp(self) -> None:
        """
        Replace the manager before construction to forbid real requests.

        :return: None.
        :rtype: None
        """

        self.reply = FakeReply()
        self.manager = MagicMock()
        self.manager.get.return_value = self.reply
        manager_patch = patch(
            "core.platform.updates.QNetworkAccessManager",
            return_value=self.manager,
        )
        manager_patch.start()
        self.addCleanup(manager_patch.stop)
        self.service = UpdateService()
        self.addCleanup(self.service.stop)
        self.results: list[Release | None] = []
        self.failures: list[str] = []
        self.states: list[bool] = []
        self.service.finished.connect(self.results.append)
        self.service.failed.connect(self.failures.append)
        self.service.checking.connect(self.states.append)

    def test_request_policy_and_inflight_guard(self) -> None:
        """
        Use only the fixed HTTPS endpoint without redirects or cookies.

        :return: None.
        :rtype: None
        """

        self.service.check()
        self.service.check()
        self.manager.get.assert_called_once()
        request = self.manager.get.call_args.args[0]
        self.assertEqual(request.url().toString(), RELEASE_ENDPOINT)
        self.assertEqual(
            request.rawHeader("User-Agent").data(),
            b"Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            b"AppleWebKit/537.36 (KHTML, like Gecko) "
            b"Chrome/152.0.0.0 Safari/537.36",
        )
        self.assertEqual(
            request.rawHeader("Accept").data(),
            b"application/vnd.github+json",
        )
        self.assertEqual(
            request.attribute(
                QNetworkRequest.Attribute.RedirectPolicyAttribute
            ),
            QNetworkRequest.RedirectPolicy.ManualRedirectPolicy,
        )
        for attribute in (
            QNetworkRequest.Attribute.CookieLoadControlAttribute,
            QNetworkRequest.Attribute.CookieSaveControlAttribute,
            QNetworkRequest.Attribute.AuthenticationReuseAttribute,
        ):
            self.assertEqual(
                request.attribute(attribute),
                QNetworkRequest.LoadControl.Manual,
            )
        self.assertTrue(self.service._timer.isActive())
        self.assertEqual(self.service._timer.interval(), REQUEST_TIMEOUT_MS)
        self.assertEqual(self.reply.read_buffer_size, MAX_RESPONSE_BYTES + 1)
        self.assertEqual(self.states, [True])

    def test_success_and_late_finish(self) -> None:
        """
        Consume final buffered data and finish only once.

        :return: None.
        :rtype: None
        """

        self.service.check()
        self.reply.finish(release_payload())
        self.reply.finished.emit()
        self.reply.errorOccurred.emit(
            QNetworkReply.NetworkError.UnknownNetworkError
        )
        self.assertEqual(len(self.results), 1)
        self.assertIsInstance(self.results[0], Release)
        self.assertEqual(self.failures, [])
        self.assertEqual(self.states, [True, False])
        self.assertTrue(self.reply.deleted)
        self.assertFalse(self.service._timer.isActive())

    def test_no_update_is_successful_none(self) -> None:
        """
        Distinguish an installed stable release from request failures.

        :return: None.
        :rtype: None
        """

        self.service.check()
        self.reply.finish(release_payload(tag_name=CURRENT_VERSION))
        self.assertEqual(self.results, [None])
        self.assertEqual(self.failures, [])

    def test_http_statuses(self) -> None:
        """
        Categorize HTTP failures without trusting their response bodies.

        :return: None.
        :rtype: None
        """

        for status, category in (
            (301, "api"),
            (302, "api"),
            (307, "api"),
            (403, "rate_limit"),
            (429, "rate_limit"),
            (404, "no_release"),
            (500, "api"),
            (204, "api"),
            (None, "network"),
        ):
            with self.subTest(status=status):
                reply = FakeReply()
                reply.status = status
                self.manager.get.return_value = reply
                self.service.check()
                reply.finish(b"untrusted response containing secrets")
                self.assertEqual(self.failures[-1], category)
                self.assertTrue(reply.deleted)
        self.assertEqual(len(self.failures), 9)
        self.assertEqual(self.results, [])

    def test_transport_errors_and_tls(self) -> None:
        """
        Categorize transport failures independently from raw messages.

        :return: None.
        :rtype: None
        """

        for error, category in (
            (QNetworkReply.NetworkError.HostNotFoundError, "network"),
            (QNetworkReply.NetworkError.TimeoutError, "timeout"),
            (QNetworkReply.NetworkError.SslHandshakeFailedError, "tls"),
        ):
            with self.subTest(error=error):
                reply = FakeReply()
                self.manager.get.return_value = reply
                self.service.check()
                reply.network_error = error
                reply.errorOccurred.emit(error)
                reply.finished.emit()
                self.assertEqual(self.failures[-1], category)
                self.assertTrue(reply.aborted)
        self.assertEqual(len(self.failures), 3)
        self.assertEqual(self.results, [])

    def test_http_error_signal_preserves_status(self) -> None:
        """
        Preserve rate-limit and missing-release categories on Qt errors.

        :return: None.
        :rtype: None
        """

        for status, category in ((403, "rate_limit"), (404, "no_release")):
            reply = FakeReply()
            reply.status = status
            self.manager.get.return_value = reply
            self.service.check()
            reply.errorOccurred.emit(
                QNetworkReply.NetworkError.ContentAccessDenied
            )
            self.assertEqual(self.failures[-1], category)

    def test_certificate_error_aborts(self) -> None:
        """
        Abort SSL errors without ever requesting insecure continuation.

        :return: None.
        :rtype: None
        """

        self.service.check()
        self.reply.sslErrors.emit([])
        self.assertEqual(self.failures, ["tls"])
        self.assertTrue(self.reply.aborted)
        self.assertTrue(self.reply.deleted)
        self.assertEqual(self.results, [])

    def test_absolute_timeout(self) -> None:
        """
        Keep the absolute timer active across reads and abort on expiry.

        :return: None.
        :rtype: None
        """

        self.service.check()
        self.reply.payload = b"{"
        self.reply.readyRead.emit()
        self.assertTrue(self.service._timer.isActive())
        self.service._timer.timeout.emit()
        self.service._timer.timeout.emit()
        self.reply.finished.emit()
        self.assertEqual(self.failures, ["timeout"])
        self.assertEqual(self.states, [True, False])
        self.assertTrue(self.reply.aborted)
        self.assertTrue(self.reply.deleted)

    def test_streamed_size_limit(self) -> None:
        """
        Reject oversized chunked bodies with a bounded read allocation.

        :return: None.
        :rtype: None
        """

        self.service.check()
        self.reply.payload = b" " * (MAX_RESPONSE_BYTES - 1)
        self.reply.readyRead.emit()
        self.reply.payload = b"more bytes"
        self.reply.readyRead.emit()
        self.assertEqual(self.reply.read_sizes[-1], 2)
        self.assertEqual(self.failures, ["invalid"])
        self.assertTrue(self.reply.aborted)
        self.assertEqual(self.results, [])

    def test_advertised_size_limit(self) -> None:
        """
        Reject large Content-Length before reading response data.

        :return: None.
        :rtype: None
        """

        self.service.check()
        self.reply.content_length = str(MAX_RESPONSE_BYTES + 1).encode()
        self.reply.metaDataChanged.emit()
        self.assertEqual(self.failures, ["invalid"])
        self.assertEqual(self.reply.read_sizes, [])
        self.assertTrue(self.reply.aborted)

    def test_exact_limit_is_accepted(self) -> None:
        """
        Accept a valid response padded to the exact byte limit.

        :return: None.
        :rtype: None
        """

        payload = release_payload()
        payload += b" " * (MAX_RESPONSE_BYTES - len(payload))
        self.service.check()
        self.reply.finish(payload)
        self.assertEqual(len(self.results), 1)
        self.assertEqual(self.failures, [])

    def test_final_buffer_is_size_limited(self) -> None:
        """
        Bound final bytes even without an earlier readyRead signal.

        :return: None.
        :rtype: None
        """

        self.service.check()
        self.reply.finish(b"x" * (MAX_RESPONSE_BYTES + 100))
        self.assertEqual(self.failures, ["invalid"])
        self.assertEqual(self.reply.read_sizes, [MAX_RESPONSE_BYTES + 1])
        self.assertEqual(self.results, [])

    def test_finished_transport_failure(self) -> None:
        """
        Reject a transport failure even without an earlier error signal.

        :return: None.
        :rtype: None
        """

        self.service.check()
        self.reply.network_error = (
            QNetworkReply.NetworkError.RemoteHostClosedError
        )
        self.reply.finish(release_payload())
        self.assertEqual(self.failures, ["network"])
        self.assertEqual(self.results, [])

    def test_malformed_release_and_stable_policy(self) -> None:
        """
        Expose parser categories once through the asynchronous API.

        :return: None.
        :rtype: None
        """

        for payload, category in (
            (b"{}", "invalid"),
            (release_payload(draft=True), "no_release"),
            (release_payload(prerelease=True), "no_release"),
        ):
            reply = FakeReply()
            self.manager.get.return_value = reply
            self.service.check()
            reply.finish(payload)
            self.assertEqual(self.failures[-1], category)
        self.assertEqual(self.results, [])
        self.assertEqual(len(self.failures), 3)

    def test_stop_and_restart_ignore_old_reply(self) -> None:
        """
        Cancel without outcomes and ignore old signals after restarting.

        :return: None.
        :rtype: None
        """

        self.service.stop()
        self.service.check()
        self.service.stop()
        self.service.stop()
        self.assertEqual(self.states, [True, False])
        self.assertTrue(self.reply.aborted)
        self.assertTrue(self.reply.deleted)
        replacement = FakeReply()
        self.manager.get.return_value = replacement
        self.service.check()
        self.reply.readyRead.emit()
        self.reply.finished.emit()
        self.reply.sslErrors.emit([])
        self.reply.metaDataChanged.emit()
        self.assertEqual(self.failures, [])
        self.assertEqual(self.results, [])
        replacement.finish(release_payload())
        self.assertEqual(len(self.results), 1)
        self.assertEqual(self.states, [True, False, True, False])
