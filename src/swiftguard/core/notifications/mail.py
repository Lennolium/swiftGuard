#!/usr/bin/env python3

"""
notifications/mail.py: Send SMTP notifications outside the UI
process.

Use verified TLS unless plaintext is explicitly selected, and a bounded
worker queue with a deadline. Credentials travel through standard input,
never command arguments or event history. SMTP acceptance does not prove
delivery. Never retry automatically.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import base64
import html as html_escape
import json
import logging
import queue
import socket
import sys
from collections import deque
from functools import lru_cache
from pathlib import Path
from string import Template
from threading import Thread
from typing import TYPE_CHECKING
from xml.etree import ElementTree

from email_validator import validate_email
from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QCoreApplication,
    QIODevice,
    QObject,
    QProcess,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QImage, QImageWriter, QPainter
from PySide6.QtSvg import QSvgRenderer

if __package__ or TYPE_CHECKING:
    from core.notifications.mail_copy import (
        EMAIL_COPY as EMAIL_COPY,  # noqa: PLC0414
    )
    from core.notifications.mail_copy import (
        _photo_status as _photo_status,  # noqa: PLC0414
    )
    from core.notifications.mail_copy import (
        _shred_status as _shred_status,  # noqa: PLC0414
    )
else:
    from mail_copy import EMAIL_COPY as EMAIL_COPY  # noqa: PLC0414
    from mail_copy import _photo_status as _photo_status  # noqa: PLC0414
    from mail_copy import _shred_status as _shred_status  # noqa: PLC0414

if TYPE_CHECKING:
    from email.message import EmailMessage

WORKER_ERROR_TYPES = frozenset(
    (
        "ImportError",
        "ModuleNotFoundError",
        "RuntimeError",
        "AttributeError",
        "LookupError",
        "UnicodeError",
        "AssertionError",
        "OverflowError",
        "other",
    )
)


@lru_cache(maxsize=16)
def logo_png(
    ink: str = "#22272d",
    accent: str = "#236bb3",
) -> bytes:
    """
    Render a transparent wordmark for one email appearance.

    :param ink: Application wordmark foreground color.
    :type ink: str
    :param accent: Application wordmark accent color.
    :type accent: str
    :return: PNG bytes for an inline email image.
    :rtype: bytes
    :raises FileNotFoundError: If the bundled brand SVG is unavailable.
    :raises RuntimeError: If the SVG cannot be rendered as a PNG.
    :raises ValueError: If application colors are invalid.
    """

    from resources import PREFIX, read_text

    svg = read_text(f"{PREFIX}/assets/branding/banner-template.svg")
    document = ElementTree.fromstring(svg)  # noqa: S314 -- Bundled SVG only.
    _tint_logo(document, ink, accent)
    renderer = QSvgRenderer(QByteArray(ElementTree.tostring(document)))
    if not renderer.isValid():
        raise RuntimeError("Bundled swiftGuard wordmark is invalid")
    image = QImage(480, 77, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    buffer = QBuffer()
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        raise RuntimeError("Could not create inline swiftGuard wordmark")
    try:
        writer = QImageWriter(buffer, QByteArray(b"png"))
        if not writer.write(image):
            raise RuntimeError("Could not encode inline swiftGuard wordmark")
        encoded = bytes(buffer.data().data())
    finally:
        buffer.close()
    if not encoded or len(encoded) > 256 * 1024:
        raise RuntimeError("Inline swiftGuard wordmark exceeds its size limit")
    return encoded


def _tint_logo(
    document: ElementTree.Element,
    ink: str,
    accent: str,
) -> None:
    """
    Recolor the wordmark groups in their original order.

    :param document: Parsed bundled SVG.
    :type document: ElementTree.Element
    :param ink: Wordmark foreground color.
    :type ink: str
    :param accent: Wordmark accent color.
    :type accent: str
    :return: None.
    :rtype: None
    :raises ValueError: If a color is invalid.
    """

    for element, color in (("swift", ink), ("guard", accent)):
        tint = QColor(color)
        if not tint.isValid():
            raise ValueError("Invalid email logo color")
        group = next(node for node in document if node.get("id") == element)
        for path in group.iter():
            if path.get("fill") is not None:
                path.set("fill", tint.name())


def _mail_template(name: str) -> str:
    """
    Read a current embedded template, falling back to the source file.

    :param name: HTML or plain-text template filename.
    :type name: str
    :return: UTF-8 mail template.
    :rtype: str
    :raises FileNotFoundError: If neither copy exists.
    :raises UnicodeDecodeError: If the source template is not UTF-8.
    """

    from resources import PREFIX, read_text

    resource_path = f"{PREFIX}/templates/{name}"
    try:
        embedded = read_text(resource_path)
    except FileNotFoundError:
        embedded = ""
    if "$details_heading" in embedded:
        return embedded
    source_path = (
        Path(__file__).resolve().parents[2] / "resources" / "templates" / name
    )
    if source_path.is_file():
        return source_path.read_text(encoding="utf-8")
    if embedded:
        return embedded
    raise FileNotFoundError(f"Could not open mail template {resource_path}")


def prepare_photo(photo: bytes) -> tuple[bytes, tuple[int, int]]:
    """
    Fit the inline JPEG to its mail column without stretching.

    :param photo: In-memory captured JPEG.
    :type photo: bytes
    :return: JPEG bytes and their exact intrinsic dimensions.
    :rtype: tuple[bytes, tuple[int, int]]
    :raises ValueError: If decoding or encoding fails.
    """

    image = QImage.fromData(photo)
    if image.isNull():
        raise ValueError("Captured email photo could not be decoded")
    if image.width() == 632:
        return photo, (image.width(), image.height())
    scaled = image.scaledToWidth(
        632, Qt.TransformationMode.SmoothTransformation
    )
    encoded = QByteArray()
    buffer = QBuffer(encoded)
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        raise ValueError("Email photo buffer could not be opened")
    writer = QImageWriter(buffer, QByteArray(b"jpeg"))
    writer.setQuality(85)
    saved = writer.write(scaled)
    buffer.close()
    if not saved:
        raise ValueError("Email photo could not be encoded")
    logging.getLogger(__name__).debug(
        f"Inline email photo: {image.width()}x{image.height()} -> "
        f"{scaled.width()}x{scaled.height()}"
    )
    return bytes(encoded.data()), (scaled.width(), scaled.height())


def render_templates(
    values: dict[str, str],
    *,
    photo: bool = False,
    language: str = "en",
    scenario: str = "incident",
    photo_size: tuple[int, int] = (1280, 720),
    shred_enabled: bool = False,
    shred_count: int = 0,
    photo_requested: bool = False,
) -> tuple[str, str]:
    """
    Render localized plain and HTML alternatives with escaped
    event data.

    :param values: Exact text placeholders from the incident snapshot.
    :type values: dict[str, str]
    :param photo: Whether the message includes an inline JPEG.
    :type photo: bool
    :param language: Resolved application language, ``de`` or ``en``.
    :type language: str
    :param scenario: Test, simulation, live_test or incident context.
    :type scenario: str
    :param photo_size: Intrinsic dimensions of the attached image.
    :type photo_size: tuple[int, int]
    :param shred_enabled: Shredding setting captured at incident start.
    :type shred_enabled: bool
    :param shred_count: Number of selected top-level files/folders.
    :type shred_count: int
    :param photo_requested: Whether the incident rule requests a photo.
    :type photo_requested: bool
    :return: Plain text and HTML alternatives.
    :rtype: tuple[str, str]
    :raises KeyError: If a required placeholder is absent.
    :raises FileNotFoundError: If packaged templates cannot be loaded.
    :raises ValueError: If the language or scenario is unsupported.
    """

    if language not in EMAIL_COPY:
        raise ValueError(f"Unsupported email language: {language}")
    if scenario not in ("test", "simulation", "live_test", "incident"):
        raise ValueError(f"Unsupported email scenario: {scenario}")
    copy = EMAIL_COPY[language]
    shred_status = _shred_status(copy, scenario, shred_enabled, shred_count)
    width, height = photo_size
    if width <= 0 or height <= 0:
        raise ValueError("Invalid email photo dimensions")
    display_width = min(632, width)
    rendered = dict(values)
    rendered.update(
        {
            "info_heading": copy[f"{scenario}_heading"],
            "info_highlight": (
                copy["test_heading"]
                if scenario == "test"
                else values["info_action"]
            ),
            "details_heading": copy["details_heading"],
            "date_label": copy["date_label"],
            "time_label": copy["time_label"],
            "interface_label": copy["interface_label"],
            "change_label": copy["change_label"],
            "device_label": copy["device_label"],
            "selected_label": copy["selected_label"],
            "shred_label": copy["shred_label"],
            "photo_label": copy["photo_label"],
            "guidance": copy["guidance"],
            "contact": copy["contact"].format(
                contact_link=(
                    f"{copy['contact_link']} (swiftguard@lennolium.dev)"
                )
            ),
            "thanks": copy["thanks"],
            "regards": copy["regards"],
            "developer": copy["developer"],
            "github_link": copy["github_link"],
            "footer": copy["footer"],
            "logo_alt": copy["logo_alt"],
            "language_attr": language,
            "info_summary": copy[f"{scenario}_summary"].format(
                info_interface=values["info_interface"]
            ),
            "info_counter_measure": (
                copy["test_selected"]
                if scenario == "test"
                else values["info_counter_measure"]
            ),
            "info_shred": shred_status,
            "info_photo": _photo_status(
                copy, scenario, photo, photo_requested
            ),
            "info_image": (
                '<tr><td class="photo-cell" '
                'style="padding:0 0 20px;'
                'font-size:0;line-height:0;">'
                '<img class="alarm-photo" src="cid:swiftguard-photo" '
                f'width="{display_width}" '
                f'style="display:block;width:{display_width}px;'
                "max-width:100%;height:auto !important;"
                'border:0;border-radius:8px;margin:0;padding:0;" '
                f'alt="{html_escape.escape(copy["photo_alt"], quote=True)}">'
                "</td></tr>"
                if photo
                else ""
            ),
        }
    )
    escaped = {
        key: html_escape.escape(value, quote=True)
        for key, value in rendered.items()
    }
    escaped["info_image"] = rendered["info_image"]
    escaped["contact"] = html_escape.escape(copy["contact"]).format(
        contact_link=(
            '<a href="mailto:swiftguard@lennolium.dev">'
            f"{html_escape.escape(copy['contact_link'])}</a>"
        )
    )
    plain = Template(_mail_template("mail-template.txt")).substitute(rendered)
    rich = Template(_mail_template("mail-template.html")).substitute(escaped)
    return plain, rich


def validated_smtp(fields: dict[str, str]) -> dict[str, str]:
    """
    Normalize mailboxes and reject incomplete or unsupported settings.

    :param fields: Editable SMTP preference fields.
    :type fields: dict[str, str]
    :return: Validated independent settings snapshot.
    :rtype: dict[str, str]
    :raises ValueError: If settings are invalid or unsupported.
    :raises KeyError: If a required field is missing.
    """

    result = dict(fields)
    host = result["smtp_host"].strip()
    if not host or any(character.isspace() for character in host):
        raise ValueError("Invalid SMTP host")
    if not 1 <= int(result["smtp_port"]) <= 65535:
        raise ValueError("Invalid SMTP port")
    if result["smtp_security"] not in ("TLS", "STARTTLS", "No encryption"):
        raise ValueError("Unsupported SMTP encryption mode")
    if not result["smtp_user"].strip() or not result["smtp_password"]:
        raise ValueError("Missing SMTP credentials")
    result["smtp_host"] = host
    _normalize_mailboxes(result)
    return result


def _normalize_mailboxes(result: dict[str, str]) -> None:
    """
    Normalize and deduplicate sender and recipient mailboxes.

    :param result: Validated settings snapshot to update.
    :type result: dict[str, str]
    :return: None.
    :rtype: None
    :raises ValueError: If a mailbox is unsupported.
    :raises KeyError: If a mailbox field is missing.
    """

    addresses = [
        result["email_sender"].strip(),
        *(
            address.strip()
            for address in result["email_recipients"]
            .replace(",", ";")
            .split(";")
        ),
    ]
    normalized = [
        validate_email(
            address, check_deliverability=False, allow_smtputf8=False
        ).ascii_email
        for address in addresses
    ]
    if any(address is None for address in normalized):
        raise ValueError("Unsupported SMTP mailbox")
    result["email_sender"] = normalized[0] or ""
    result["email_recipients"] = ";".join(
        dict.fromkeys(address for address in normalized[1:] if address)
    )


def smtp_local_hostname(timeout: float = 2.0) -> str:
    """
    Resolve the EHLO identity without blocking the worker indefinitely.

    :param timeout: Maximum wait for the local hostname lookup.
    :type timeout: float
    :return: Local FQDN or an SMTP address literal.
    :rtype: str
    """

    result: queue.Queue[str | None] = queue.Queue(maxsize=1)

    def resolve() -> None:
        """
        Follow smtplib's local hostname selection in a daemon thread.

        :return: None.
        :rtype: None
        """

        try:
            hostname = socket.getfqdn()
            if "." not in hostname:
                hostname = f"[{socket.gethostbyname(socket.gethostname())}]"
            result.put_nowait(hostname)
        except (OSError, UnicodeError):
            result.put_nowait(None)

    Thread(target=resolve, daemon=True).start()
    try:
        hostname = result.get(timeout=timeout)
    except queue.Empty:
        logging.getLogger(__name__).warning(
            "SMTP EHLO hostname lookup timed out; using fallback"
        )
        return "[127.0.0.1]"
    if hostname is None:
        logging.getLogger(__name__).warning(
            "SMTP EHLO hostname lookup failed; using fallback"
        )
        return "[127.0.0.1]"
    return hostname


def _add_inline_content(
    message: EmailMessage,
    html: str,
    photo: bytes | None,
    logo_ink: str,
    logo_accent: str,
) -> None:
    """
    Attach the HTML alternative, wordmarks and optional photo.

    :param message: Message with its plain-text body already set.
    :type message: EmailMessage
    :param html: Escaped HTML alternative, or an empty string.
    :type html: str
    :param photo: Optional bounded JPEG.
    :type photo: bytes or None
    :param logo_ink: Application foreground color.
    :type logo_ink: str
    :param logo_accent: Application accent color.
    :type logo_accent: str
    :return: None.
    :rtype: None
    :raises RuntimeError: If an expected message part is missing.
    """

    if html:
        message.add_alternative(html, subtype="html")
        alternative = message.get_body(preferencelist=("html",))
        if alternative is None:
            raise RuntimeError("HTML email alternative is missing")
        alternative.add_related(
            logo_png(
                logo_ink
                if QColor(logo_ink).lightnessF() <= 0.5
                else "#22272d",
                logo_accent,
            ),
            maintype="image",
            subtype="png",
            cid="<swiftguard-logo>",
            filename="swiftguard-logo.png",
            disposition="inline",
        )
        alternative.add_related(
            logo_png("#edf1f5", logo_accent),
            maintype="image",
            subtype="png",
            cid="<swiftguard-logo-dark>",
            filename="swiftguard-logo-dark.png",
            disposition="inline",
        )
    if photo is not None:
        if html:
            alternative = message.get_body(preferencelist=("related",))
            if alternative is None:
                raise RuntimeError("Related email content is missing")
            alternative.add_related(
                photo,
                maintype="image",
                subtype="jpeg",
                cid="<swiftguard-photo>",
                filename="alarm-photo.jpg",
                disposition="inline",
            )
        else:
            message.add_attachment(
                photo,
                maintype="image",
                subtype="jpeg",
                filename="alarm-photo.jpg",
            )


def deliver(
    fields: dict[str, str],
    subject: str,
    body: str,
    *,
    connection_only: bool,
    html: str = "",
    photo: bytes | None = None,
    logo_ink: str = "#22272d",
    logo_accent: str = "#236bb3",
) -> bool:
    """
    Authenticate using the selected transport and optionally send email.

    :param fields: SMTP preferences, validated at the worker boundary.
    :type fields: dict[str, str]
    :param subject: Header-safe notification subject.
    :type subject: str
    :param body: Plain text body without configuration secrets.
    :type body: str
    :param connection_only: Authenticate without submitting a message.
    :type connection_only: bool
    :param html: Escaped HTML alternative.
    :type html: str
    :param photo: Optional bounded in-memory JPEG.
    :type photo: bytes or None
    :param logo_ink: Captured application foreground color.
    :type logo_ink: str
    :param logo_accent: Captured application accent color.
    :type logo_accent: str
    :return: Whether every recipient was accepted, or login succeeded.
    :rtype: bool
    :raises ValueError: If settings or message headers are invalid.
    :raises smtplib.SMTPException: If the server rejects an operation.
    :raises OSError: If networking or TLS verification fails.
    """

    import smtplib
    import ssl
    from email.message import EmailMessage
    from email.utils import formatdate, make_msgid

    fields = validated_smtp(fields)
    if photo is not None and (
        not photo.startswith(b"\xff\xd8")
        or not 0 < len(photo) <= 2 * 1024 * 1024
    ):
        raise ValueError("Invalid photo payload")
    context = ssl.create_default_context()
    host = fields["smtp_host"]
    port = int(fields["smtp_port"])
    local_hostname = smtp_local_hostname()
    # Explicit plaintext mode supports local SMTP servers/relays. The UI
    # warns that credentials and mail contents are not encrypted.
    server = (
        smtplib.SMTP_SSL(
            host,
            port,
            local_hostname=local_hostname,
            timeout=10,
            context=context,
        )
        if fields["smtp_security"] == "TLS"
        else smtplib.SMTP(
            host, port, local_hostname=local_hostname, timeout=10
        )
    )
    with server as connection:
        connection.ehlo()
        if fields["smtp_security"] == "STARTTLS":
            connection.starttls(context=context)
            connection.ehlo()
        connection.login(fields["smtp_user"], fields["smtp_password"])
        if connection_only:
            return True
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = fields["email_sender"]
        recipients = fields["email_recipients"].split(";")
        message["To"] = ", ".join(recipients)
        message["Date"] = formatdate(localtime=True)
        message["Message-ID"] = make_msgid(domain="swiftguard.local")
        message.set_content(body)
        _add_inline_content(message, html, photo, logo_ink, logo_accent)
        rejected = connection.send_message(
            message,
            from_addr=fields["email_sender"],
            to_addrs=recipients,
        )
        return not rejected


def worker_command() -> tuple[str, list[str]]:
    """
    Resolve the actual application binary for compiled worker launches.

    :return: Executable and private worker arguments.
    :rtype: tuple[str, list[str]]
    :raises RuntimeError: If Qt cannot identify the compiled executable.
    """

    if "__compiled__" in globals() or bool(getattr(sys, "frozen", False)):
        executable = QCoreApplication.applicationFilePath()
        if not executable or not Path(executable).is_absolute():
            raise RuntimeError("Compiled SMTP executable unavailable")
        return executable, ["--smtp-worker"]
    return sys.executable, ["-B", "-m", "core.notifications.mail"]


def _worker_outcome(
    result: str,
    code: int,
    status: QProcess.ExitStatus,
    timed_out: bool,
) -> tuple[str, str]:
    """
    Classify the worker reply and its diagnostic stage.

    :param result: Decoded worker output.
    :type result: str
    :param code: Worker exit code.
    :type code: int
    :param status: Normal or crash process exit.
    :type status: QProcess.ExitStatus
    :param timed_out: Whether the deadline expired.
    :type timed_out: bool
    :return: Sanitized result and diagnostic stage.
    :rtype: tuple[str, str]
    """

    known_result = result in (
        "accepted",
        "partial",
        "tls",
        "authentication",
        "configuration",
        "smtp",
        "network",
    )
    if timed_out:
        return "timeout", "deadline"
    if status == QProcess.ExitStatus.CrashExit:
        return "worker", "crash"
    if result.startswith("worker:") and result[7:] in WORKER_ERROR_TYPES:
        return "worker", f"internal_{result[7:]}"
    if not known_result:
        return "worker", "invalid_reply"
    if result == "accepted" and code != 0:
        return "worker", "invalid_exit"
    return result, "delivery"


class MailService(QObject):
    """
    Serialize bounded SMTP jobs using a private process with a deadline.
    """

    completed = Signal(str, bool, str)
    job_completed = Signal(str, bool, str)
    busy_changed = Signal()

    def __init__(
        self,
        parent: QObject,
    ) -> None:
        """
        Create one worker and an absolute thirty-second deadline.

        :param parent: Owning application window.
        :type parent: QObject
        :return: None.
        :rtype: None
        """

        from core.platform.processes import retire_process

        super().__init__(parent)
        self.pending: deque[tuple[str, bytes]] = deque()
        self.active: tuple[str, bytes] | None = None
        self.closed = False
        self.process = QProcess(self)
        self.process.started.connect(self.write_request)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setInterval(30000)
        self.deadline.timeout.connect(self.timeout)
        self.timed_out = False
        process = self.process
        self.destroyed.connect(lambda: retire_process(process))

    @property
    def busy(self) -> bool:
        """
        Report whether a job is active or queued.

        :return: Whether submission remains pending.
        :rtype: bool
        """

        return self.active is not None or bool(self.pending)

    def submit(
        self,
        kind: str,
        fields: dict[str, str],
        subject: str,
        body: str,
        *,
        html: str = "",
        photo: bytes | None = None,
        logo_ink: str = "#22272d",
        logo_accent: str = "#236bb3",
        token: str = "",
    ) -> None:
        """
        Queue a request, visibly rejecting overload or bad input.

        :param kind: Connection, test or alarm result category.
        :type kind: str
        :param fields: SMTP preferences snapshot.
        :type fields: dict[str, str]
        :param subject: Header-safe subject.
        :type subject: str
        :param body: Plain notification text.
        :type body: str
        :param html: Escaped HTML alternative.
        :type html: str
        :param photo: Optional bounded JPEG data.
        :type photo: bytes or None
        :param logo_ink: Captured application foreground color.
        :type logo_ink: str
        :param logo_accent: Captured application accent color.
        :type logo_accent: str
        :param token: Optional incident identifier for tracking.
        :type token: str
        :return: None.
        :rtype: None
        """

        job_kind = f"alarm:{token}" if kind == "alarm" and token else kind
        if self.closed or len(self.pending) >= 8:
            logging.getLogger(__name__).error(
                f"SMTP queue rejected a job: kind={kind} closed={self.closed}"
            )
            self._reject(kind, token, "queue")
            return
        if photo is not None and (
            not photo.startswith(b"\xff\xd8") or len(photo) > 2 * 1024 * 1024
        ):
            logging.getLogger(__name__).error(
                f"Invalid SMTP photo payload: kind={kind}"
            )
            self._reject(kind, token, "configuration")
            return
        try:
            fields = validated_smtp(fields)
        except (ValueError, KeyError):
            logging.getLogger(__name__).error(
                f"SMTP configuration is invalid: kind={kind}"
            )
            self._reject(kind, token, "configuration")
            return
        payload = json.dumps(
            {
                "fields": fields,
                "subject": subject,
                "body": body,
                "connection_only": kind == "connection",
                "html": html,
                "logo_ink": logo_ink,
                "logo_accent": logo_accent,
                "photo": (
                    base64.b64encode(photo).decode("ascii")
                    if photo is not None
                    else None
                ),
            }
        ).encode("utf-8")
        self.pending.append((job_kind, payload))
        logging.getLogger(__name__).info(
            f"SMTP job queued: kind={kind} photo_attached={photo is not None} "
            f"queued_jobs={len(self.pending)}"
        )
        self.start_next()

    def _reject(
        self,
        kind: str,
        token: str,
        result: str,
    ) -> None:
        """
        Report a rejected job with its original category and token.

        :param kind: Connection, test or alarm result category.
        :type kind: str
        :param token: Optional incident identifier.
        :type token: str
        :param result: Credential-free rejection category.
        :type result: str
        :return: None.
        :rtype: None
        """

        self.completed.emit(kind, False, result)
        if token:
            self.job_completed.emit(token, False, result)

    def start_next(self) -> None:
        """
        Start the next worker only after the previous process exits.

        :return: None.
        :rtype: None
        """

        if self.closed or self.active is not None or not self.pending:
            return
        self.active = self.pending.popleft()
        self.timed_out = False
        try:
            executable, arguments = worker_command()
        except RuntimeError:
            logging.getLogger(__name__).error(
                "SMTP worker failed: stage=executable_lookup"
            )
            self.complete(False, "worker")
            return
        self.process.setProgram(executable)
        self.process.setWorkingDirectory(
            str(Path(executable).parent)
            if arguments == ["--smtp-worker"]
            else str(Path(__file__).resolve().parents[2])
        )
        self.process.setArguments(arguments)
        self.process.start()
        self.deadline.start()
        self.busy_changed.emit()

    def write_request(self) -> None:
        """
        Pass credentials over stdin and release the retained payload.

        :return: None.
        :rtype: None
        """

        if self.active is not None:
            kind, payload = self.active
            self.process.write(payload)
            self.process.closeWriteChannel()
            self.active = (kind, b"")

    def process_error(
        self,
        error: QProcess.ProcessError,
    ) -> None:
        """
        Report startup failures without logging worker output.

        :param error: Qt process error.
        :type error: QProcess.ProcessError
        :return: None.
        :rtype: None
        """

        if error == QProcess.ProcessError.FailedToStart:
            logging.getLogger(__name__).error(
                "SMTP worker failed: stage=start "
                f"qt_error={error.name} "
                f"program_exists={Path(self.process.program()).is_file()} "
                "working_directory_exists="
                f"{Path(self.process.workingDirectory()).is_dir()}"
            )
            self.complete(False, "worker")

    def timeout(self) -> None:
        """
        Kill only the owned worker when its absolute deadline expires.

        :return: None.
        :rtype: None
        """

        self.timed_out = True
        self.process.kill()

    def finished(
        self,
        code: int,
        status: QProcess.ExitStatus,
    ) -> None:
        """
        Validate the result and advance the queue without retries.

        :param code: Worker exit code.
        :type code: int
        :param status: Normal or crash process exit.
        :type status: QProcess.ExitStatus
        :return: None.
        :rtype: None
        """

        output = bytes(self.process.readAllStandardOutput().data()).strip()
        stderr = bytes(self.process.readAllStandardError().data())
        stderr_present = bool(stderr)
        result = output.decode("ascii", errors="replace")
        success = (
            code == 0
            and status == QProcess.ExitStatus.NormalExit
            and result == "accepted"
            and not self.timed_out
        )
        outcome, stage = _worker_outcome(result, code, status, self.timed_out)
        for reason in ("timed out", "failed"):
            diagnostic = f"SMTP EHLO hostname lookup {reason}; using fallback"
            if diagnostic.encode("ascii") in stderr:
                logging.getLogger(__name__).warning(diagnostic)
        if not success:
            logging.getLogger(__name__).error(
                f"SMTP worker failed: stage={stage} exit_code={code} "
                f"exit_status={status.name} "
                f"qt_error={self.process.error().name} "
                f"stderr_present={stderr_present}"
            )
        self.complete(success, outcome)

    def complete(
        self,
        success: bool,
        result: str,
    ) -> None:
        """
        Release a job and report a sanitized result on the GUI thread.

        :param success: SMTP submission or authentication success.
        :type success: bool
        :param result: Credential-free result code.
        :type result: str
        :return: None.
        :rtype: None
        """

        self.deadline.stop()
        if self.active is None:
            return
        kind = self.active[0]
        self.active = None
        if not success:
            logging.getLogger(__name__).error(f"SMTP job failed: {result}")
        else:
            logging.getLogger(__name__).info(f"SMTP job accepted: {kind}")
        if not self.closed:
            if kind.startswith("alarm:"):
                self.job_completed.emit(kind[6:], success, result)
                self.completed.emit("alarm", success, result)
            else:
                self.completed.emit(kind, success, result)
        self.busy_changed.emit()
        QTimer.singleShot(0, self.start_next)

    def stop(self) -> None:
        """
        Cancel queued jobs and retire the worker asynchronously.

        :return: None.
        :rtype: None
        """

        from core.platform.processes import retire_process

        if self.closed:
            return
        kinds = {kind for kind, _ in self.pending}
        if self.active is not None:
            kinds.add(self.active[0])
        for kind in kinds:
            logging.getLogger(__name__).warning("SMTP job cancelled on exit")
            if kind.startswith("alarm:"):
                self.job_completed.emit(kind[6:], False, "cancelled")
                self.completed.emit("alarm", False, "cancelled")
            else:
                self.completed.emit(kind, False, "cancelled")
        self.closed = True
        self.pending.clear()
        self.deadline.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            retire_process(self.process)
        self.active = None


def main() -> None:
    """
    Bound unexpected worker failures without exposing request data.

    :return: None.
    :rtype: None
    """

    try:
        _run_worker()
    except Exception as error:  # noqa: BLE001 -- Fatal worker boundary.
        # Never print credential-bearing tracebacks from this process.
        name = type(error).__name__
        category = name if name in WORKER_ERROR_TYPES else "other"
        print(f"worker:{category}", flush=True)
        raise SystemExit(1) from None


def _run_worker() -> None:
    """
    Read a private request and output a sanitized delivery result.

    :return: None.
    :rtype: None
    """

    import smtplib
    import ssl

    try:
        request = json.load(sys.stdin)
        accepted = deliver(
            request["fields"],
            request["subject"],
            request["body"],
            connection_only=request["connection_only"],
            html=request.get("html", ""),
            logo_ink=request.get("logo_ink", "#22272d"),
            logo_accent=request.get("logo_accent", "#236bb3"),
            photo=(
                base64.b64decode(request["photo"], validate=True)
                if request.get("photo") is not None
                else None
            ),
        )
    except ssl.SSLError:
        print("tls", flush=True)
        sys.exit(1)
    except smtplib.SMTPAuthenticationError:
        print("authentication", flush=True)
        sys.exit(1)
    except smtplib.SMTPException:
        print("smtp", flush=True)
        sys.exit(1)
    except (ValueError, KeyError, TypeError):
        print("configuration", flush=True)
        sys.exit(1)
    except OSError:
        print("network", flush=True)
        sys.exit(1)
    print("accepted" if accepted else "partial", flush=True)


if __name__ == "__main__":
    main()
