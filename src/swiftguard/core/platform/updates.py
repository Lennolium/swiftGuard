#!/usr/bin/env python3

"""
platform/updates.py: Bounded asynchronous checks for stable GitHub
releases.

No scheduling, preferences, credentials, or installation are involved.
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
import re
from dataclasses import dataclass
from functools import partial
from urllib.parse import quote

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import (
    QNetworkAccessManager,
    QNetworkReply,
    QNetworkRequest,
    QSslError,
)

from core.config import APPLICATION_VERSION as CURRENT_VERSION

RELEASE_ENDPOINT = (
    "https://api.github.com/repos/Lennolium/swiftGuard/releases/latest"
)
RELEASE_TAG_BASE = "https://github.com/Lennolium/swiftGuard/releases/tag/"
MAX_RESPONSE_BYTES = 256 * 1024
MAX_NOTES_LENGTH = 4000
REQUEST_TIMEOUT_MS = 8000
_SEMVER = re.compile(
    r"v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?",
    re.ASCII,
)
type _Version = tuple[int, int, int, tuple[str, ...]]


@dataclass(frozen=True)
class Release:
    """
    Describe a stable release using a locally constructed trusted URL.

    :param version: Semantic version without the optional v prefix.
    :type version: str
    :param url: Fixed GitHub repository tag URL.
    :type url: str
    :param notes: Bounded, untrusted Markdown release notes.
    :type notes: str
    """

    version: str
    url: str
    notes: str


def _version(value: str) -> _Version:
    """
    Parse a semantic version without accepting loose version formats.

    :param value: Version or release tag to validate.
    :type value: str
    :return: Core numbers and prerelease identifiers.
    :rtype: tuple[int, int, int, tuple[str, ...]]
    :raises ValueError: If the value is not a semantic version.
    """

    match = _SEMVER.fullmatch(value)
    if match is None:
        raise ValueError("invalid")
    prerelease = tuple(match[4].split(".")) if match[4] else ()
    if any(
        part.isascii()
        and part.isdigit()
        and len(part) > 1
        and part.startswith("0")
        for part in prerelease
    ):
        raise ValueError("invalid")
    try:
        return int(match[1]), int(match[2]), int(match[3]), prerelease
    except ValueError:
        raise ValueError("invalid") from None


def _newer(
    candidate: _Version,
    current: _Version,
) -> bool:
    """
    Compare semantic versions, ignoring build metadata.

    :param candidate: Parsed candidate release version.
    :type candidate: tuple[int, int, int, tuple[str, ...]]
    :param current: Parsed installed version.
    :type current: tuple[int, int, int, tuple[str, ...]]
    :return: Whether candidate has higher semantic precedence.
    :rtype: bool
    """

    if candidate[:3] != current[:3]:
        return candidate[:3] > current[:3]
    left, right = candidate[3], current[3]
    if not left or not right:
        return bool(right) and not left
    for first, second in zip(left, right):
        if first == second:
            continue
        if first.isdigit() and second.isdigit():
            return (len(first), first) > (len(second), second)
        if first.isdigit() != second.isdigit():
            return not first.isdigit()
        return first > second
    return len(left) > len(right)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """
    Reject ambiguous duplicate JSON object keys.

    :param pairs: JSON object entries in their original order.
    :type pairs: list[tuple[str, object]]
    :return: Object with unique keys.
    :rtype: dict[str, object]
    :raises ValueError: If a key occurs more than once.
    """

    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("invalid")
        result[key] = value
    return result


def _invalid_constant(value: str) -> object:
    """
    Reject nonstandard JSON numeric constants.

    :param value: Nonstandard numeric token.
    :type value: str
    :return: Never returns a value.
    :rtype: object
    :raises ValueError: Always, because the token is not JSON.
    """

    raise ValueError("invalid")


def parse_release(
    payload: bytes,
    current_version: str,
) -> Release | None:
    """
    Validate a stable release and compare its tag to the installed app.

    Notes remain untrusted. Missing or null bodies become empty notes.
    The remote html_url is ignored.

    :param payload: UTF-8 GitHub JSON response, at most 256 KiB.
    :type payload: bytes
    :param current_version: Installed semantic version.
    :type current_version: str
    :return: Newer stable release, or None when already up to date.
    :rtype: Release or None
    :raises ValueError: With category invalid or no_release.
    """

    if not isinstance(payload, bytes) or len(payload) > MAX_RESPONSE_BYTES:
        raise ValueError("invalid")
    if not isinstance(current_version, str):
        raise ValueError("invalid")  # noqa: TRY004
    current = _version(current_version)
    tag, notes = _release_fields(payload)
    candidate = _version(tag)
    if candidate[3]:
        raise ValueError("no_release")
    if not _newer(candidate, current):
        return None
    return Release(
        version=tag.removeprefix("v"),
        url=RELEASE_TAG_BASE + quote(tag, safe=""),
        notes=_plain_notes(notes),
    )


def _release_fields(payload: bytes) -> tuple[str, str | None]:
    """
    Decode stable release fields without trusting remote URLs or markup.

    :param payload: Size-checked UTF-8 response body.
    :type payload: bytes
    :return: Validated release tag and optional notes.
    :rtype: tuple[str, str or None]
    """

    try:
        data = json.loads(
            payload.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_constant,
        )
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError("invalid") from None
    if not isinstance(data, dict):
        raise ValueError("invalid")  # noqa: TRY004
    for flag in ("draft", "prerelease"):
        if type(data.get(flag)) is not bool:
            raise ValueError("invalid")
    if data["draft"] or data["prerelease"]:
        raise ValueError("no_release")
    tag = data.get("tag_name")
    notes = data.get("body")
    if not isinstance(tag, str) or not (
        notes is None or isinstance(notes, str)
    ):
        raise ValueError("invalid")
    return tag, notes


def _plain_notes(notes: str | None) -> str:
    """
    Bound display notes and strip controls except tabs and newlines.

    :param notes: Validated optional release notes.
    :type notes: str or None
    :return: Bounded plain display text.
    :rtype: str
    """

    return "".join(
        char
        for char in (notes or "")[:MAX_NOTES_LENGTH]
        if char in "\n\t" or (ord(char) >= 32 and not 127 <= ord(char) <= 159)
    )


class UpdateService(QObject):
    """
    Check GitHub manually with bounded, cancellable Qt network requests.
    """

    finished = Signal(object)
    failed = Signal(str)
    checking = Signal(bool)

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Create the network manager and an absolute request deadline.

        :param parent: Optional Qt lifetime owner.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self._manager = QNetworkAccessManager(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REQUEST_TIMEOUT_MS)
        self._timer.timeout.connect(self._timeout)
        self._reply: QNetworkReply | None = None
        self._body = bytearray()

    def check(self) -> None:
        """
        Start one request unless another check is already in flight.

        :return: None.
        :rtype: None
        """

        if self._reply is not None:
            return
        request = QNetworkRequest(QUrl(RELEASE_ENDPOINT))
        request.setRawHeader(
            b"User-Agent",
            b"Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            b"AppleWebKit/537.36 (KHTML, like Gecko) "
            b"Chrome/152.0.0.0 Safari/537.36",
        )
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.ManualRedirectPolicy,
        )
        for attribute in (
            QNetworkRequest.Attribute.CookieLoadControlAttribute,
            QNetworkRequest.Attribute.CookieSaveControlAttribute,
            QNetworkRequest.Attribute.AuthenticationReuseAttribute,
        ):
            request.setAttribute(attribute, QNetworkRequest.LoadControl.Manual)
        self._body.clear()
        reply = self._manager.get(request)
        self._reply = reply
        reply.setReadBufferSize(MAX_RESPONSE_BYTES + 1)
        reply.readyRead.connect(partial(self._read, reply))
        reply.metaDataChanged.connect(partial(self._metadata, reply))
        reply.finished.connect(partial(self._finished, reply))
        reply.errorOccurred.connect(partial(self._error, reply))
        reply.sslErrors.connect(partial(self._tls, reply))
        self._timer.start()
        self.checking.emit(True)

    def stop(self) -> None:
        """
        Cancel the current check without emitting either outcome signal.

        :return: None.
        :rtype: None
        """

        if self._reply is not None:
            self._complete(self._reply, cancelled=True)

    def _metadata(
        self,
        reply: QNetworkReply,
    ) -> None:
        """
        Reject declared oversized responses before collecting the body.

        :param reply: Reply which supplied metadata.
        :type reply: QNetworkReply
        :return: None.
        :rtype: None
        """

        if reply is not self._reply:
            return
        length = bytes(reply.rawHeader("Content-Length").data())
        if length.isdigit() and (
            len(length) > 9 or int(length) > MAX_RESPONSE_BYTES
        ):
            self._complete(reply, category="invalid")

    def _read(
        self,
        reply: QNetworkReply,
    ) -> None:
        """
        Collect at most one byte beyond the maximum response size.

        :param reply: Reply whose buffered bytes are available.
        :type reply: QNetworkReply
        :return: None.
        :rtype: None
        """

        if reply is not self._reply:
            return
        remaining = MAX_RESPONSE_BYTES + 1 - len(self._body)
        self._body.extend(reply.read(remaining).data())
        if len(self._body) > MAX_RESPONSE_BYTES:
            self._complete(reply, category="invalid")

    def _status_category(
        self,
        reply: QNetworkReply,
    ) -> str | None:
        """
        Translate HTTP status into a safe, fixed error category.

        :param reply: Reply whose status should be inspected.
        :type reply: QNetworkReply
        :return: Error category, or None for a successful status.
        :rtype: str or None
        """

        status = reply.attribute(
            QNetworkRequest.Attribute.HttpStatusCodeAttribute
        )
        if status in (403, 429):
            return "rate_limit"
        if status == 404:
            return "no_release"
        if status == 200:
            return None
        return "api" if status is not None else "network"

    def _finished(
        self,
        reply: QNetworkReply,
    ) -> None:
        """
        Validate one completed response and emit exactly one outcome.

        :param reply: Reply which finished.
        :type reply: QNetworkReply
        :return: None.
        :rtype: None
        """

        if reply is not self._reply:
            return
        self._read(reply)
        if reply is not self._reply:
            return
        category = self._status_category(reply)
        if category is not None:
            self._complete(reply, category=category)
            return
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self._error(reply, reply.error())
            return
        try:
            release = parse_release(bytes(self._body), CURRENT_VERSION)
        except ValueError as error:
            self._complete(reply, category=str(error))
            return
        self._complete(reply, release=release)

    def _error(
        self,
        reply: QNetworkReply,
        error: QNetworkReply.NetworkError,
    ) -> None:
        """
        Translate transport errors without exposing remote messages.

        :param reply: Reply which failed.
        :type reply: QNetworkReply
        :param error: Qt transport error identifier.
        :type error: QNetworkReply.NetworkError
        :return: None.
        :rtype: None
        """

        if reply is not self._reply:
            return
        if error == QNetworkReply.NetworkError.SslHandshakeFailedError:
            category = "tls"
        elif error == QNetworkReply.NetworkError.TimeoutError:
            category = "timeout"
        else:
            category = self._status_category(reply) or "network"
        self._complete(reply, category=category)

    def _tls(
        self,
        reply: QNetworkReply,
        errors: list[QSslError],
    ) -> None:
        """
        Abort certificate failures without bypassing TLS verification.

        :param reply: Reply which encountered certificate errors.
        :type reply: QNetworkReply
        :param errors: Qt certificate errors, never exposed to the UI.
        :type errors: list[QSslError]
        :return: None.
        :rtype: None
        """

        if reply is self._reply:
            self._complete(reply, category="tls")

    def _timeout(self) -> None:
        """
        Enforce the absolute deadline even when data keeps arriving.

        :return: None.
        :rtype: None
        """

        if self._reply is not None:
            self._complete(self._reply, category="timeout")

    def _complete(
        self,
        reply: QNetworkReply,
        *,
        category: str | None = None,
        release: Release | None = None,
        cancelled: bool = False,
    ) -> None:
        """
        Detach before aborting to ignore late and reentrant signals.

        :param reply: Current reply to tear down.
        :type reply: QNetworkReply
        :param category: Sanitized failure category, if any.
        :type category: str or None
        :param release: Successful result, including no newer release.
        :type release: Release or None
        :param cancelled: Suppress outcomes for explicit cancellation.
        :type cancelled: bool
        :return: None.
        :rtype: None
        """

        if reply is not self._reply:
            return
        self._reply = None
        self._timer.stop()
        self._body.clear()
        if not reply.isFinished():
            reply.abort()
        reply.deleteLater()
        self.checking.emit(False)
        if cancelled:
            return
        if category is not None:
            self.failed.emit(category)
        else:
            self.finished.emit(release)
