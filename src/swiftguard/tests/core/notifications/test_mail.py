#!/usr/bin/env python3

"""
notifications/test_mail.py: Verify SMTP transport and notification
gates.

Mock transports; never use real credentials or send external mail.
Exercise the worker protocol and GUI dispatch without Keychain access.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import io
import json
import os
import smtplib
import socket
import ssl
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from threading import Event, Thread
from typing import ClassVar
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QProcess
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from core.notifications.mail import (
    MailService,
    deliver,
    logo_png,
    prepare_photo,
    render_templates,
    smtp_local_hostname,
    validated_smtp,
)
from core.protection.model import ProtectionModel
from core.protection.monitor import (
    BluetoothSnapshot,
    PowerSnapshot,
    usb_devices,
)
from presentation.pages.settings import email_fields
from presentation.window import SwiftGuardWindow
from tests import PROJECT_ROOT
from tests.core.protection.test_monitor import snapshot
from tests.support.timing import advance_countdown

FIELDS = {
    "smtp_host": "smtp.example.com",
    "smtp_port": "587",
    "smtp_security": "STARTTLS",
    "smtp_user": "guard@example.com",
    "smtp_password": "fixture-only-password",
    "email_sender": "guard@example.com",
    "email_recipients": "one@example.com; two@example.com",
}


class MailTests(unittest.TestCase):
    """
    Verify SMTP transport and shared real/simulated alarm eligibility.
    """

    app: ClassVar[QApplication]

    def test_startup_defers_only_worker_imports_not_alarm_dependencies(
        self,
    ) -> None:
        """
        Keep multimedia ready before alarms without loading SMTP stacks.

        :return: None.
        :rtype: None
        """

        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                (
                    "import json, sys; import ui; "
                    "print(json.dumps({name: name in sys.modules for name in "
                    "('smtplib', 'ssl', 'email.message', "
                    "'PySide6.QtMultimedia', 'email_validator')}))"
                ),
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        )
        self.assertEqual(
            json.loads(result.stdout),
            {
                "smtplib": False,
                "ssl": False,
                "email.message": False,
                "PySide6.QtMultimedia": True,
                "email_validator": True,
            },
        )

    def test_logo_recolors_existing_svg_without_additional_asset(self) -> None:
        """
        Encode the wordmark using application ink and accent colors.

        :return: None.
        :rtype: None
        """

        image = QImage.fromData(logo_png("#102030", "#4070b0"))
        self.assertFalse(image.isNull())
        colors = {
            image.pixelColor(x, y).name()
            for x in range(image.width())
            for y in range(image.height())
            if image.pixelColor(x, y).alpha() == 255
        }
        self.assertEqual(colors, {"#102030", "#4070b0"})
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        dark = QImage.fromData(logo_png("#edf1f5", "#69a9dc"))
        self.assertEqual(dark.pixelColor(0, 0).alpha(), 0)
        self.assertLess(len(logo_png("#102030", "#4070b0")), 256 * 1024)

    def test_photo_box_preserves_actual_image_aspect_ratio(self) -> None:
        """
        Match the details card width without stretching captured photos.

        :return: None.
        :rtype: None
        """

        values = dict.fromkeys(
            (
                "info_heading",
                "info_origin",
                "info_interface",
                "info_date",
                "info_time",
                "info_device",
                "info_action",
                "info_counter_measure",
                "info_status",
                "info_photo",
            ),
            "fixture",
        )
        _, html = render_templates(values, photo=True)
        self.assertIn("width:632px;max-width:100%;height:auto", html)
        self.assertIn('class="alarm-photo"', html)
        self.assertIn('cellpadding="0" cellspacing="0"', html)
        self.assertIn('width="632"', html)
        photo_tag = html.split(
            '<img class="alarm-photo" src="cid:swiftguard-photo"', 1
        )[1]
        self.assertIn('width="632"', photo_tag.split(">", 1)[0])
        self.assertNotIn('height="', photo_tag.split(">", 1)[0])
        _, portrait_html = render_templates(
            values, photo=True, photo_size=(720, 1280)
        )
        portrait_tag = portrait_html.split(
            '<img class="alarm-photo" src="cid:swiftguard-photo"', 1
        )[1]
        self.assertIn('width="632"', portrait_tag.split(">", 1)[0])
        self.assertNotIn('height="', portrait_tag.split(">", 1)[0])
        self.assertIn(
            "font-family:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas",
            html,
        )
        self.assertIn("border-radius:8px", html)
        self.assertIn("font-size:0;line-height:0;", html)
        content_table = html.split('<table class="content-table"', 1)[1]
        details_row, photo_row = content_table.split(
            '<tr><td class="photo-cell"', 1
        )
        self.assertIn('<div class="debug-info"', details_row)
        self.assertNotIn("</table>", details_row)
        self.assertIn('class="alarm-photo"', photo_row)
        self.assertNotIn("<table", photo_row.split("</td></tr>", 1)[0])
        self.assertIn("@media (prefers-color-scheme: dark)", html)
        self.assertIn('src="cid:swiftguard-logo-dark"', html)
        self.assertIn('class="logo-light"', html)
        self.assertIn('style="display:none;width:0;max-height:0;', html)
        self.assertIn('<div class="github-link">', html)
        self.assertIn('</a>\n    </div>\n    <div class="separator">', html)

    def test_inline_photo_preserves_intrinsic_width_and_pixels(self) -> None:
        """
        Match CID bytes to HTML width without distorting markers.

        :return: None.
        :rtype: None
        """

        values = dict.fromkeys(
            (
                "info_heading",
                "info_origin",
                "info_interface",
                "info_date",
                "info_time",
                "info_device",
                "info_action",
                "info_counter_measure",
                "info_status",
                "info_photo",
            ),
            "fixture",
        )
        for width, height in (
            (1280, 720),
            (1280, 960),
            (720, 1280),
            (320, 240),
        ):
            with self.subTest(size=(width, height)):
                image = QImage(width, height, QImage.Format.Format_RGB32)
                image.fill("white")
                painter = QPainter(image)
                painter.fillRect(
                    (width - 200) // 2,
                    (height - 200) // 2,
                    200,
                    200,
                    QColor("black"),
                )
                painter.end()
                data = QByteArray()
                buffer = QBuffer(data)
                self.assertTrue(buffer.open(QIODevice.OpenModeFlag.WriteOnly))
                self.assertTrue(image.save(buffer, "JPEG"))
                buffer.close()
                photo, size = prepare_photo(data.data())
                encoded = QImage.fromData(photo)
                self.assertEqual(size, (encoded.width(), encoded.height()))
                self.assertEqual(encoded.width(), 632)
                marker_width = sum(
                    encoded.pixelColor(x, encoded.height() // 2).lightness()
                    < 80
                    for x in range(encoded.width())
                )
                marker_height = sum(
                    encoded.pixelColor(encoded.width() // 2, y).lightness()
                    < 80
                    for y in range(encoded.height())
                )
                self.assertLessEqual(abs(marker_width - marker_height), 1)
                _, markup = render_templates(
                    values, photo=True, photo_size=size
                )
                self.assertIn(f'width="{encoded.width()}"', markup)
                self.assertNotRegex(
                    markup, r'class="alarm-photo"[^>]*\bheight="'
                )
        with self.assertRaisesRegex(ValueError, "decoded"):
            prepare_photo(b"invalid")

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse one Qt application for process signals and UI tests.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def test_smtp_local_hostname_resolution_and_fallback(self) -> None:
        """
        Bound EHLO lookup while preserving smtplib's normal choices.

        :return: None.
        :rtype: None
        """

        with patch("socket.getfqdn", return_value="mail.example.test"):
            self.assertEqual(smtp_local_hostname(), "mail.example.test")
        with (
            patch("socket.getfqdn", return_value="local"),
            patch("socket.gethostname", return_value="local"),
            patch("socket.gethostbyname", return_value="192.0.2.1"),
        ):
            self.assertEqual(smtp_local_hostname(), "[192.0.2.1]")
        with (
            patch("socket.getfqdn", side_effect=socket.gaierror),
            self.assertLogs("core.notifications.mail", level="WARNING"),
        ):
            self.assertEqual(smtp_local_hostname(), "[127.0.0.1]")

        release = Event()

        def delayed_lookup() -> str:
            """
            Hold the lookup until the timeout has been observed.

            :return: Fixture hostname.
            :rtype: str
            """

            release.wait()
            return "mail.example.test"

        try:
            with (
                patch("socket.getfqdn", side_effect=delayed_lookup),
                self.assertLogs("core.notifications.mail", level="WARNING"),
            ):
                self.assertEqual(
                    smtp_local_hostname(timeout=0.02), "[127.0.0.1]"
                )
        finally:
            release.set()

    def test_verified_tls_and_recipient_envelopes(self) -> None:
        """
        Authenticate after STARTTLS and preserve separate recipients.

        :return: None.
        :rtype: None
        """

        with (
            patch(
                "core.notifications.mail.smtp_local_hostname",
                return_value="fixture.local",
            ),
            patch("smtplib.SMTP") as factory,
        ):
            smtp = factory.return_value.__enter__.return_value
            smtp.send_message.return_value = {}
            self.assertTrue(
                deliver(
                    FIELDS, "swiftGuard test", "Trigger", connection_only=False
                )
            )
            self.assertEqual(
                [call[0] for call in smtp.mock_calls],
                ["ehlo", "starttls", "ehlo", "login", "send_message"],
            )
            context = smtp.starttls.call_args.kwargs["context"]
            self.assertTrue(context.check_hostname)
            self.assertEqual(
                factory.call_args.kwargs["local_hostname"], "fixture.local"
            )
            message = smtp.send_message.call_args.args[0]
            self.assertEqual(message["Subject"], "swiftGuard test")
            self.assertEqual(
                smtp.send_message.call_args.kwargs["to_addrs"],
                ["one@example.com", "two@example.com"],
            )
            self.assertNotIn(FIELDS["smtp_password"], str(message))
            self.assertIn("Message-ID", message)
            smtp.reset_mock()
            smtp.starttls.side_effect = smtplib.SMTPNotSupportedError
            with self.assertRaises(smtplib.SMTPNotSupportedError):
                deliver(FIELDS, "test", "text", connection_only=False)
            smtp.login.assert_not_called()

    def test_ssl_connection_only_and_partial_refusal(self) -> None:
        """
        Authenticate TLS without sending during connection tests.

        :return: None.
        :rtype: None
        """

        fields = {**FIELDS, "smtp_security": "TLS", "smtp_port": "465"}
        with (
            patch(
                "core.notifications.mail.smtp_local_hostname",
                return_value="fixture.local",
            ),
            patch("smtplib.SMTP_SSL") as factory,
        ):
            smtp = factory.return_value.__enter__.return_value
            self.assertTrue(deliver(fields, "", "", connection_only=True))
            smtp.starttls.assert_not_called()
            smtp.send_message.assert_not_called()
            self.assertTrue(factory.call_args.kwargs["context"].check_hostname)
            self.assertEqual(
                factory.call_args.kwargs["local_hostname"], "fixture.local"
            )
            smtp.send_message.return_value = {
                "two@example.com": (550, b"rejected")
            }
            self.assertFalse(
                deliver(fields, "test", "text", connection_only=False)
            )

    def test_explicit_plaintext_smtp_and_connection_test(self) -> None:
        """
        Use plaintext only when selected, for login and mail submission.

        :return: None.
        :rtype: None
        """

        fields = {**FIELDS, "smtp_security": "No encryption"}
        with (
            patch(
                "core.notifications.mail.smtp_local_hostname",
                return_value="fixture.local",
            ),
            patch("smtplib.SMTP") as factory,
            patch("smtplib.SMTP_SSL") as ssl_factory,
        ):
            smtp = factory.return_value.__enter__.return_value
            smtp.send_message.return_value = {}
            self.assertTrue(deliver(fields, "", "", connection_only=True))
            smtp.starttls.assert_not_called()
            smtp.login.assert_called_once_with(
                fields["smtp_user"], fields["smtp_password"]
            )
            smtp.send_message.assert_not_called()
            smtp.reset_mock()
            self.assertTrue(
                deliver(fields, "test", "text", connection_only=False)
            )
            self.assertEqual(
                [call[0] for call in smtp.mock_calls],
                ["ehlo", "login", "send_message"],
            )
            ssl_factory.assert_not_called()

    def test_invalid_settings_and_headers_never_send(self) -> None:
        """
        Reject unsupported modes, bad input and header injection.

        :return: None.
        :rtype: None
        """

        for changes in (
            {"smtp_security": "invalid"},
            {"email_sender": "not an address"},
            {"email_sender": "user@example.com\nBcc: victim@example.com"},
            {"email_recipients": "one@example.com;"},
            {"smtp_port": "0"},
            {"smtp_port": "65536"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validated_smtp({**FIELDS, **changes})
        with (
            patch(
                "core.notifications.mail.smtp_local_hostname",
                return_value="fixture.local",
            ),
            patch("smtplib.SMTP") as factory,
        ):
            with self.assertRaises(ValueError):
                deliver(
                    FIELDS,
                    "test\nBcc: victim@example.com",
                    "text",
                    connection_only=False,
                )
            factory.return_value.__enter__.return_value.send_message.assert_not_called()

    def test_validation_order_is_preserved(self) -> None:
        """
        Report the earliest invalid setting before later input errors.

        :return: None.
        :rtype: None
        """

        cases = (
            ({"smtp_host": "", "smtp_port": "bad"}, "Invalid SMTP host"),
            (
                {"smtp_port": "0", "smtp_security": "bad"},
                "Invalid SMTP port",
            ),
            (
                {"smtp_security": "bad", "smtp_user": ""},
                "Unsupported SMTP encryption mode",
            ),
            (
                {"smtp_user": "", "email_sender": "bad"},
                "Missing SMTP credentials",
            ),
        )
        for changes, error in cases:
            with (
                self.subTest(changes=changes),
                self.assertRaisesRegex(ValueError, error),
            ):
                validated_smtp({**FIELDS, **changes})

        cases = (
            ({"language": "bad", "scenario": "bad"}, "language"),
            ({"scenario": "bad", "shred_count": -1}, "scenario"),
            ({"shred_count": -1, "photo_size": (0, 0)}, "shredding"),
            ({"photo_size": (0, 0)}, "photo dimensions"),
        )
        for options, error in cases:
            with (
                self.subTest(options=options),
                self.assertRaisesRegex(ValueError, error),
            ):
                render_templates({}, **options)

    def test_html_alternative_embeds_photo_without_disk_files(self) -> None:
        """
        Submit plain and HTML alternatives with a CID JPEG attachment.

        :return: None.
        :rtype: None
        """

        photo = b"\xff\xd8fixture-jpeg\xff\xd9"
        with (
            patch(
                "core.notifications.mail.smtp_local_hostname",
                return_value="fixture.local",
            ),
            patch("smtplib.SMTP") as factory,
        ):
            smtp = factory.return_value.__enter__.return_value
            smtp.send_message.return_value = {}
            self.assertTrue(
                deliver(
                    FIELDS,
                    "alarm",
                    "plain",
                    connection_only=False,
                    html='<img src="cid:swiftguard-photo">',
                    photo=photo,
                )
            )
            message = smtp.send_message.call_args.args[0]
            self.assertEqual(
                message.get_content_type(), "multipart/alternative"
            )
            alternatives = list(message.iter_parts())
            self.assertEqual(
                [part.get_content_type() for part in alternatives],
                ["text/plain", "multipart/related"],
            )
            self.assertEqual(
                message.get_body(preferencelist=("plain",)).get_content(),
                "plain\n",
            )
            self.assertEqual(
                message.get_body(preferencelist=("plain",)).get_content_type(),
                "text/plain",
            )
            self.assertEqual(
                message.get_body(preferencelist=("html",)).get_content_type(),
                "text/html",
            )
            image = next(
                part
                for part in message.walk()
                if part.get_content_type() == "image/jpeg"
            )
            self.assertEqual(image["Content-ID"], "<swiftguard-photo>")
            self.assertEqual(image.get_payload(decode=True), photo)
            logo = next(
                part
                for part in message.walk()
                if part.get_content_type() == "image/png"
            )
            self.assertEqual(logo["Content-ID"], "<swiftguard-logo>")
            self.assertIn(b"\x89PNG\r\n\x1a\n", logo.get_payload(decode=True))
            self.assertEqual(
                {
                    part["Content-ID"]
                    for part in message.walk()
                    if part.get_content_type() == "image/png"
                },
                {"<swiftguard-logo>", "<swiftguard-logo-dark>"},
            )

    def test_html_alternative_embeds_logo_without_photo(self) -> None:
        """
        Include the current wordmark even when no photo is selected.

        :return: None.
        :rtype: None
        """

        with (
            patch(
                "core.notifications.mail.smtp_local_hostname",
                return_value="fixture.local",
            ),
            patch("smtplib.SMTP") as factory,
        ):
            smtp = factory.return_value.__enter__.return_value
            smtp.send_message.return_value = {}
            self.assertTrue(
                deliver(
                    FIELDS,
                    "alarm",
                    "plain",
                    connection_only=False,
                    html='<img src="cid:swiftguard-logo">',
                )
            )
            message = smtp.send_message.call_args.args[0]
            logo = next(
                part
                for part in message.walk()
                if part.get_content_type() == "image/png"
            )
            self.assertEqual(logo["Content-ID"], "<swiftguard-logo>")
            self.assertTrue(
                logo.get_payload(decode=True).startswith(b"\x89PNG")
            )
            dark_logo = next(
                part
                for part in message.walk()
                if part["Content-ID"] == "<swiftguard-logo-dark>"
            )
            dark_image = QImage.fromData(dark_logo.get_payload(decode=True))
            self.assertFalse(dark_image.isNull())
            self.assertEqual(dark_image.pixelColor(0, 0).alpha(), 0)
            self.assertFalse(
                any(
                    part.get_content_type() == "image/jpeg"
                    for part in message.walk()
                )
            )

    def test_rendered_mail_byte_regressions(self) -> None:
        """
        Preserve rendered alternatives for every localized scenario.

        :return: None.
        :rtype: None
        """

        values = {
            "info_heading": "Heading",
            "info_origin": "Origin",
            "info_interface": "USB <&\"'",
            "info_bold": "Bold",
            "info_date": "2026-12-08",
            "info_time": "10:18 CET",
            "info_device": "Disk <&\"'",
            "info_action": "Changed <&\"'",
            "info_counter_measure": "Action <&\"'",
            "info_status": "Status",
        }
        expected = {
            ("en", "test"): (
                "d612f0474c8dc15cc79715ce6c00c22c43b0629c571d231b342fb7bb3bc9383e",
                "85e6349c467db5e3498d4632160c8ccc96df1aec0d25ba3ef1ffc164bc4ac515",
            ),
            ("en", "simulation"): (
                "bb1f6bc79ca745dde19f114c5fddd2b04232f2e02938d2399c5d18f86ff56870",
                "3ef94faf418006e4bace10644a5b3d51d8afd1a9f297dfe2c518f84a334eb0d4",
            ),
            ("en", "live_test"): (
                "25ef9786791df55ba162f1f3bb81104807534e0fd25416402ad8a9624af95a99",
                "38c4c0bd2d356a61c86da15aa3205c12ffb02c73b358bf86a20ef3b00299d164",
            ),
            ("en", "incident"): (
                "0b7e521c0922e2132a260506e27c6d1fe9c93fe164231944dcbf1f3c74fbd5b1",
                "05a000aae83517df018e29bac5fc0695ebd4c85cbcef7bc387003afa38c7dc7c",
            ),
            ("de", "test"): (
                "8aa0941713010da87ed9cf6ab5132ba8d5e5a45b21616bff46a147a7ac4f1444",
                "b627c2eb891ef23be5395f384ad8e13c877f41143474c4ed6de71560d12c1804",
            ),
            ("de", "simulation"): (
                "3d3622559c9bd2ef47fa8e62095f73730e7f03eca981ce42dbff4febb6cb3e88",
                "7a4276550d5ac21e1a6334edf722b6990e4ed34ae44a269de3ce1c31b3b966a7",
            ),
            ("de", "live_test"): (
                "14907ce73db7c340890622bbdb3547e5c08adc12e6cf2c4cd9bac8ecb9d24be0",
                "a211712f98f3de22d781107bf63194c08d364a0aaab23a6e0738a1cb0321dac6",
            ),
            ("de", "incident"): (
                "a8dedb5fecca4d4de23cf88608ea9f0923efcd976af5e93339fa468c24e373d9",
                "0fd5b34531b7c5652989f308f7d05e399350a829c3ae9743c60656984c556731",
            ),
        }
        for (language, scenario), expected_hashes in expected.items():
            with self.subTest(language=language, scenario=scenario):
                bodies = render_templates(
                    values,
                    language=language,
                    scenario=scenario,
                    photo=True,
                    photo_size=(500, 300),
                    shred_enabled=True,
                    shred_count=2,
                    photo_requested=True,
                )
                self.assertEqual(
                    tuple(
                        sha256(body.encode("utf-8")).hexdigest()
                        for body in bodies
                    ),
                    expected_hashes,
                )

    def test_mail_copy_reexports(self) -> None:
        """
        Keep the original module's copy and status imports available.

        :return: None.
        :rtype: None
        """

        from core.notifications import mail, mail_copy

        self.assertIs(mail.EMAIL_COPY, mail_copy.EMAIL_COPY)
        self.assertIs(mail._photo_status, mail_copy._photo_status)
        self.assertIs(mail._shred_status, mail_copy._shred_status)

    def test_templates_render_complete_english_and_german_messages(
        self,
    ) -> None:
        """
        Localize the full email prose and distinguish simulated events.

        :return: None.
        :rtype: None
        """

        values = {
            "info_heading": "swiftGuard: Simulation alarm",
            "info_origin": "Developer simulation",
            "info_interface": "USB",
            "info_bold": "Storage device connected",
            "info_date": "2026-11-06",
            "info_time": "18:00 CET",
            "info_device": "Fixture storage",
            "info_action": "Storage device connected",
            "info_counter_measure": "Log only",
            "info_status": "Countdown expired.",
        }
        german_values = {
            **values,
            "info_origin": "Entwicklersimulation",
            "info_action": "USB-Speicher verbunden",
            "info_device": "USB-Speicher",
            "info_counter_measure": "Nur protokollieren",
        }
        english, english_html = render_templates(
            values, language="en", scenario="simulation"
        )
        german, german_html = render_templates(
            german_values, language="de", scenario="simulation"
        )
        test_english, _ = render_templates(
            values, language="en", scenario="test"
        )
        test_german, _ = render_templates(
            german_values, language="de", scenario="test"
        )
        for language, data, label, enabled, disabled in (
            ("en", values, "File/folder shredding", "Enabled", "Disabled"),
            (
                "de",
                german_values,
                "Dateien/Ordner shredden",
                "Aktiviert",
                "Deaktiviert",
            ),
        ):
            for scenario in ("incident", "simulation", "live_test", "test"):
                for selected in (True, False):
                    with self.subTest(
                        language=language, scenario=scenario, selected=selected
                    ):
                        plain, markup = render_templates(
                            data,
                            language=language,
                            scenario=scenario,
                            shred_enabled=selected,
                        )
                        state = (
                            enabled
                            if selected and scenario != "test"
                            else disabled
                        )
                        self.assertIn(f"{label}: {state}", plain)
                        self.assertIn(
                            f"<strong>{label}:</strong> {state}", markup
                        )
                        for body in (plain, markup):
                            self.assertNotIn("Response execution", body)
                            self.assertNotIn("Ausführung der Reaktion", body)
                            self.assertNotIn("cause or intent", body)
                            self.assertNotIn("weder Ursache", body)
                            self.assertNotIn("Countdown expired.", body)
        for language, data, heading in (
            ("en", values, "Live developer test"),
            ("de", german_values, "Entwicklertest mit echten Schutzaktionen"),
        ):
            live_plain, live_html = render_templates(
                data, language=language, scenario="live_test"
            )
            self.assertTrue(live_plain.startswith(heading + "\n"))
            self.assertIn(f"<h1>{heading}</h1>", live_html)
            for body in (live_plain, live_html):
                self.assertNotIn("Countdown expired.", body)
                self.assertNotIn(
                    "no local protection response was executed", body
                )
                self.assertNotIn(
                    "keine lokale Schutzreaktion ausgeführt", body
                )
        self.assertIn(
            "developer-generated simulation of a monitored change", english
        )
        self.assertIn("Selected response: Log only", english)
        self.assertIn("File/folder shredding: Disabled", english)
        self.assertIn("If you recognize this change", english)
        self.assertIn("Manage email notifications", english)
        self.assertIn("swiftGuard on GitHub", english)
        self.assertIn("von der Entwicklerversion erzeugte Simulation", german)
        self.assertIn("Ausgewählte Reaktion: Nur protokollieren", german)
        self.assertIn("Dateien/Ordner shredden: Deaktiviert", german)
        self.assertIn("Wenn Sie diese Änderung zuordnen können", german)
        self.assertIn("E-Mail-Benachrichtigungen verwalten", german)
        self.assertIn("swiftGuard auf GitHub", german)
        self.assertIn('<html lang="de">', german_html)
        self.assertIn('<html lang="en">', english_html)
        self.assertIn("It is not a security alert.", test_english)
        self.assertIn(
            "Es handelt sich nicht um einen Sicherheitsalarm.", test_german
        )
        self.assertNotIn("Diese Nachricht", english)
        self.assertNotIn("developer-generated", german)
        for plain, markup, heading, highlight, contact in (
            (
                english,
                english_html,
                "Simulation alarm",
                "Storage device connected",
                "reach out to me",
            ),
            (
                german,
                german_html,
                "Simulierter Alarm",
                "USB-Speicher verbunden",
                "kontaktieren Sie mich",
            ),
        ):
            self.assertTrue(plain.startswith(heading + "\n"))
            self.assertIn(f"<h1>{heading}</h1>", markup)
            self.assertNotIn("<h1>swiftGuard:", markup)
            self.assertIn(f"<strong>{highlight}</strong>", markup)
            self.assertLess(
                markup.index(f"<strong>{highlight}</strong>"),
                markup.index('class="debug-info"'),
            )
            self.assertIn(
                f'<a href="mailto:swiftguard@lennolium.dev">{contact}</a>',
                markup,
            )
            self.assertIn("swiftguard@lennolium.dev", plain)
            self.assertNotIn("<a ", plain)
            self.assertIn('<h2 style="font-size:14px;', markup)
        unsafe_values = {
            **values,
            "info_action": '<img src="https://invalid.test/">',
        }
        _, escaped = render_templates(unsafe_values)
        self.assertNotIn(unsafe_values["info_action"], escaped)
        self.assertIn(
            "<strong>&lt;img src=&quot;https://invalid.test/"
            "&quot;&gt;</strong>",
            escaped,
        )

    def test_mail_photo_status_and_selected_target_counts(self) -> None:
        """
        Match optional-action wording without losing capture outcomes.

        :return: None.
        :rtype: None
        """

        values = {
            "info_origin": "Monitored change",
            "info_interface": "USB",
            "info_date": "2026-11-15",
            "info_time": "19:00 CET",
            "info_device": "Fixture storage",
            "info_action": "Storage device connected",
            "info_counter_measure": "Log only",
        }
        for language, photo_label, statuses, shred_label, selections in (
            (
                "en",
                "Webcam photo",
                (
                    "Disabled",
                    "Enabled (photo unavailable)",
                    "Enabled (photo attached)",
                ),
                "File/folder shredding",
                (
                    "Enabled (0 files/folders selected)",
                    "Enabled (1 file/folder selected)",
                    "Enabled (3 files/folders selected)",
                ),
            ),
            (
                "de",
                "Webcam-Foto",
                (
                    "Deaktiviert",
                    "Aktiviert (Foto nicht verfügbar)",
                    "Aktiviert (Foto angehängt)",
                ),
                "Dateien/Ordner shredden",
                (
                    "Aktiviert (0 Dateien/Ordner ausgewählt)",
                    "Aktiviert (1 Datei/Ordner ausgewählt)",
                    "Aktiviert (3 Dateien/Ordner ausgewählt)",
                ),
            ),
        ):
            for count, selection in zip((0, 1, 3), selections, strict=True):
                for requested, attached, status in (
                    (False, False, statuses[0]),
                    (True, False, statuses[1]),
                    (True, True, statuses[2]),
                ):
                    with self.subTest(
                        language=language,
                        count=count,
                        requested=requested,
                        attached=attached,
                    ):
                        plain, markup = render_templates(
                            values,
                            language=language,
                            shred_enabled=True,
                            shred_count=count,
                            photo_requested=requested,
                            photo=attached,
                        )
                        for label, state in (
                            (photo_label, status),
                            (shred_label, selection),
                        ):
                            self.assertIn(f"{label}: {state}", plain)
                            self.assertIn(
                                f"<strong>{label}:</strong> {state}", markup
                            )
            test_plain, _ = render_templates(
                values,
                language=language,
                scenario="test",
                photo_requested=True,
                shred_enabled=True,
                shred_count=3,
            )
            self.assertIn(f"{photo_label}: {statuses[0]}", test_plain)
            self.assertNotIn(selections[2], test_plain)
        with self.assertRaises(ValueError):
            render_templates(values, shred_count=-1)

    def test_settings_mail_uses_resolved_system_language(self) -> None:
        """
        Render a test email using the system language resolved by Qt.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(developer_mode=True, monitoring=False)
        try:
            with patch.object(
                window.languages, "system_language", return_value="de"
            ):
                window.languages.set_language("system")
            with patch.object(window.session.mail, "submit") as submit:
                window.session.notifications.test("test", email_fields(window))
            body = submit.call_args.args[3]
            html = submit.call_args.kwargs["html"]
            self.assertIn(
                "Verbindungstest aus den swiftGuard-Einstellungen", body
            )
            self.assertIn("Ereignisdetails", body)
            self.assertIn('<html lang="de">', html)
            self.assertNotIn("connection test initiated", body)
        finally:
            window.close()
            window.deleteLater()

    def test_worker_protocol_has_no_secret_output(self) -> None:
        """
        Execute an invalid worker request without contacting a network.

        :return: None.
        :rtype: None
        """

        for entrypoint in (
            [str(PROJECT_ROOT / "core" / "notifications" / "mail.py")],
            ["-m", "core.notifications.mail"],
        ):
            with self.subTest(entrypoint=entrypoint):
                result = subprocess.run(
                    [sys.executable, "-B", *entrypoint],
                    cwd=PROJECT_ROOT,
                    input=json.dumps(
                        {
                            "fields": {**FIELDS, "smtp_security": "invalid"},
                            "subject": "test",
                            "body": "text",
                            "connection_only": False,
                        }
                    ),
                    text=True,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout.strip(), "configuration")
                self.assertEqual(result.stderr, "")
                self.assertNotIn(FIELDS["smtp_password"], result.stdout)

    def test_binary_worker_entry_bypasses_application_startup(self) -> None:
        """
        Route the binary entry to SMTP without UI or persistent state.

        :return: None.
        :rtype: None
        """

        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(PROJECT_ROOT / "main.py"),
                "--smtp-worker",
            ],
            input=json.dumps(
                {
                    "fields": {**FIELDS, "smtp_security": "invalid"},
                    "subject": "test",
                    "body": "text",
                    "connection_only": False,
                }
            ),
            cwd=PROJECT_ROOT,
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.strip(), "configuration")
        self.assertEqual(result.stderr, "")

    def test_worker_command_matches_source_and_compiled_runtime(self) -> None:
        """
        Reexecute compiled apps without treating them as interpreters.

        :return: None.
        :rtype: None
        """

        for runtime in ("source", "nuitka", "frozen"):
            with self.subTest(runtime=runtime):
                service = MailService(self.app)
                try:
                    with (
                        patch(
                            "core.notifications.mail."
                            "QCoreApplication.applicationFilePath",
                            return_value="/fixture/swiftGuard.app/"
                            "Contents/MacOS/swiftGuard",
                        ),
                        patch(
                            "core.notifications.mail.sys.frozen",
                            runtime == "frozen",
                            create=True,
                        ),
                        patch.dict(
                            "core.notifications.mail.__dict__",
                            {"__compiled__": object()}
                            if runtime == "nuitka"
                            else {},
                        ),
                        patch.object(service.process, "start"),
                    ):
                        service.submit("connection", FIELDS, "", "")
                    self.assertEqual(
                        service.process.program(),
                        sys.executable
                        if runtime == "source"
                        else "/fixture/swiftGuard.app/Contents/MacOS/"
                        "swiftGuard",
                    )
                    self.assertEqual(
                        service.process.arguments(),
                        ["--smtp-worker"]
                        if runtime != "source"
                        else ["-B", "-m", "core.notifications.mail"],
                    )
                    self.assertEqual(
                        service.process.workingDirectory(),
                        str(PROJECT_ROOT)
                        if runtime == "source"
                        else "/fixture/swiftGuard.app/Contents/MacOS",
                    )
                finally:
                    service.stop()
                    service.deleteLater()

    def test_compiled_worker_never_falls_back_to_python_library(self) -> None:
        """
        Fail closed when Qt cannot resolve the compiled executable.

        :return: None.
        :rtype: None
        """

        service = MailService(self.app)
        completed = QSignalSpy(service.completed)
        try:
            with (
                patch.dict(
                    "core.notifications.mail.__dict__",
                    {"__compiled__": object()},
                ),
                patch(
                    "core.notifications.mail."
                    "QCoreApplication.applicationFilePath",
                    return_value="",
                ),
                patch.object(service.process, "start") as start,
                self.assertLogs("core.notifications.mail", level="ERROR"),
            ):
                service.submit("connection", FIELDS, "", "")
            start.assert_not_called()
            self.assertEqual(completed.at(0), ["connection", False, "worker"])
        finally:
            service.stop()
            service.deleteLater()

    def test_worker_internal_errors_never_expose_exception_payloads(
        self,
    ) -> None:
        """
        Report only allowlisted types at the fatal worker boundary.

        :return: None.
        :rtype: None
        """

        from core.notifications.mail import main

        for error, expected in (
            (
                ModuleNotFoundError(FIELDS["smtp_password"]),
                "ModuleNotFoundError",
            ),
            (RuntimeError(FIELDS["smtp_password"]), "RuntimeError"),
            (
                type("UntrustedExternalError", (Exception,), {})(
                    FIELDS["smtp_password"]
                ),
                "other",
            ),
        ):
            with self.subTest(category=expected):
                output, diagnostics = io.StringIO(), io.StringIO()
                with (
                    patch(
                        "core.notifications.mail._run_worker",
                        side_effect=error,
                    ),
                    patch.object(sys, "stdout", output),
                    patch.object(sys, "stderr", diagnostics),
                    self.assertRaises(SystemExit) as stopped,
                ):
                    main()
                self.assertEqual(stopped.exception.code, 1)
                self.assertEqual(output.getvalue(), f"worker:{expected}\n")
                self.assertEqual(diagnostics.getvalue(), "")
                self.assertNotIn(FIELDS["smtp_password"], output.getvalue())

    def test_worker_diagnostics_classify_failures_without_raw_output(
        self,
    ) -> None:
        """
        Keep crash and protocol diagnostics distinct and secret-free.

        :return: None.
        :rtype: None
        """

        cases = (
            (b"", 9, QProcess.ExitStatus.CrashExit, "crash", "worker"),
            (
                FIELDS["smtp_password"].encode(),
                1,
                QProcess.ExitStatus.NormalExit,
                "invalid_reply",
                "worker",
            ),
            (
                b"worker:ModuleNotFoundError",
                1,
                QProcess.ExitStatus.NormalExit,
                "internal_ModuleNotFoundError",
                "worker",
            ),
            (
                b"worker:UntrustedExternalError",
                1,
                QProcess.ExitStatus.NormalExit,
                "invalid_reply",
                "worker",
            ),
            (
                b"accepted",
                1,
                QProcess.ExitStatus.NormalExit,
                "invalid_exit",
                "worker",
            ),
            (
                b"tls",
                1,
                QProcess.ExitStatus.NormalExit,
                "delivery",
                "tls",
            ),
        )
        for output, code, status, stage, outcome in cases:
            with self.subTest(stage=stage):
                service = MailService(self.app)
                completed = QSignalSpy(service.completed)
                try:
                    with patch.object(service.process, "start"):
                        service.submit("connection", FIELDS, "", "")
                    with (
                        patch.object(
                            service.process,
                            "readAllStandardOutput",
                            return_value=QByteArray(output),
                        ),
                        patch.object(
                            service.process,
                            "readAllStandardError",
                            return_value=QByteArray(
                                FIELDS["smtp_password"].encode()
                            ),
                        ),
                        self.assertLogs(
                            "core.notifications.mail", level="ERROR"
                        ) as logged,
                    ):
                        service.finished(code, status)
                    self.assertEqual(
                        completed.at(0), ["connection", False, outcome]
                    )
                    text = "\n".join(logged.output)
                    self.assertIn(f"stage={stage}", text)
                    self.assertIn(f"exit_code={code}", text)
                    self.assertIn(f"exit_status={status.name}", text)
                    self.assertIn("stderr_present=True", text)
                    self.assertNotIn(FIELDS["smtp_password"], text)
                    self.assertNotIn("UntrustedExternalError", text)
                finally:
                    service.stop()
                    service.deleteLater()

    def test_worker_start_failure_reports_only_safe_path_checks(self) -> None:
        """
        Diagnose missing launch paths without logging native error text.

        :return: None.
        :rtype: None
        """

        service = MailService(self.app)
        completed = QSignalSpy(service.completed)
        try:
            with patch.object(service.process, "start"):
                service.submit("connection", FIELDS, "", "")
            with self.assertLogs(
                "core.notifications.mail", level="ERROR"
            ) as logged:
                service.process_error(QProcess.ProcessError.FailedToStart)
            self.assertEqual(completed.at(0), ["connection", False, "worker"])
            text = "\n".join(logged.output)
            self.assertIn("stage=start qt_error=FailedToStart", text)
            self.assertIn("program_exists=True", text)
            self.assertIn("working_directory_exists=True", text)
            self.assertNotIn(FIELDS["smtp_password"], text)
        finally:
            service.stop()
            service.deleteLater()

    def test_bounded_worker_queue_timeout_and_credential_channel(self) -> None:
        """
        Keep secrets out of arguments and reject overload.

        :return: None.
        :rtype: None
        """

        service = MailService(self.app)
        completed = QSignalSpy(service.completed)
        try:
            with patch.object(service.process, "start"):
                service.submit("alarm", FIELDS, "test", "text")
            self.assertNotIn(
                FIELDS["smtp_password"], str(service.process.arguments())
            )
            with patch.object(service.process, "write") as write:
                service.write_request()
            self.assertIn(
                FIELDS["smtp_password"].encode(), write.call_args.args[0]
            )
            self.assertEqual(service.active, ("alarm", b""))
            for _ in range(8):
                service.submit("alarm", FIELDS, "test", "text")
            with self.assertLogs("core.notifications.mail", level="ERROR"):
                service.submit("alarm", FIELDS, "test", "text")
            self.assertEqual(len(service.pending), 8)
            self.assertEqual(completed.at(0), ["alarm", False, "queue"])
            with (
                patch.object(service.process, "kill") as kill,
                patch.object(
                    service.process,
                    "readAllStandardOutput",
                    return_value=QByteArray(b"accepted"),
                ),
                self.assertLogs("core.notifications.mail", level="ERROR"),
            ):
                service.timeout()
                kill.assert_called_once()
                service.finished(0, QProcess.ExitStatus.NormalExit)
            self.assertEqual(completed.at(1), ["alarm", False, "timeout"])
        finally:
            service.stop()
            service.deleteLater()

    def test_alarm_completion_reports_original_incident_token(self) -> None:
        """
        Correlate a terminal SMTP result without changing public status.

        :return: None.
        :rtype: None
        """

        service = MailService(self.app)
        jobs = QSignalSpy(service.job_completed)
        completed = QSignalSpy(service.completed)
        try:
            with patch.object(service.process, "start"):
                service.submit("alarm", FIELDS, "test", "text", token="id-1")
            service.complete(True, "accepted")
            self.assertEqual(jobs.at(0), ["id-1", True, "accepted"])
            self.assertEqual(completed.at(0), ["alarm", True, "accepted"])
        finally:
            service.stop()
            service.deleteLater()

    def test_alarm_queue_rejection_reports_incident_token(self) -> None:
        """
        Release the right incident when the SMTP queue is full.

        :return: None.
        :rtype: None
        """

        service = MailService(self.app)
        jobs = QSignalSpy(service.job_completed)
        try:
            with patch.object(service.process, "start"):
                service.submit("alarm", FIELDS, "test", "text")
            for _ in range(8):
                service.submit("alarm", FIELDS, "test", "text")
            with self.assertLogs("core.notifications.mail", level="ERROR"):
                service.submit("alarm", FIELDS, "test", "text", token="id-2")
            self.assertEqual(jobs.at(0), ["id-2", False, "queue"])
        finally:
            service.stop()
            service.deleteLater()

    def test_rejected_configuration_preserves_signals_and_token(self) -> None:
        """
        Report invalid photos and settings without starting a worker.

        :return: None.
        :rtype: None
        """

        for fields, photo in (
            (FIELDS, b"not a jpeg"),
            ({**FIELDS, "smtp_password": ""}, None),
        ):
            with self.subTest(photo=photo):
                service = MailService(self.app)
                completed = QSignalSpy(service.completed)
                jobs = QSignalSpy(service.job_completed)
                try:
                    with (
                        patch.object(service.process, "start") as start,
                        self.assertLogs(
                            "core.notifications.mail", level="ERROR"
                        ) as logged,
                    ):
                        service.submit(
                            "alarm", fields, "", "", photo=photo, token="id"
                        )
                    start.assert_not_called()
                    self.assertEqual(
                        completed.at(0), ["alarm", False, "configuration"]
                    )
                    self.assertEqual(
                        jobs.at(0), ["id", False, "configuration"]
                    )
                    self.assertNotIn(
                        FIELDS["smtp_password"], "\n".join(logged.output)
                    )
                finally:
                    service.stop()
                    service.deleteLater()

    def test_worker_submits_to_local_verified_tls_server(self) -> None:
        """
        Verify binary-entry delivery using only a loopback fixture.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = rsa.generate_private_key(
                public_exponent=65537, key_size=2048
            )
            name = x509.Name(
                [x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]
            )
            now = datetime.now(UTC)
            certificate = (
                x509.CertificateBuilder()
                .subject_name(name)
                .issuer_name(name)
                .public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=1))
                .not_valid_after(now + timedelta(days=1))
                .add_extension(
                    x509.SubjectAlternativeName([x509.DNSName("localhost")]),
                    critical=False,
                )
                .add_extension(
                    x509.BasicConstraints(ca=True, path_length=None),
                    critical=True,
                )
                .sign(key, hashes.SHA256())
            )
            cert_path = root / "certificate.pem"
            key_path = root / "key.pem"
            cert_path.write_bytes(
                certificate.public_bytes(serialization.Encoding.PEM)
            )
            key_path.write_bytes(
                key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
            )
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert_path, key_path)
            messages: list[bytes] = []
            commands: list[bytes] = []
            greetings: list[bytes] = []
            stages: list[str] = []
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen(1)
                listener.settimeout(30)

                def serve() -> None:
                    """
                    Accept a fixture SMTP transaction over TLS.

                    :return: None.
                    :rtype: None
                    """

                    connection, _ = listener.accept()
                    stages.append("connected")
                    with context.wrap_socket(
                        connection, server_side=True
                    ) as secure:
                        stages.append("tls")
                        secure.settimeout(30)
                        with secure.makefile("rwb") as stream:
                            stream.write(b"220 localhost fixture\r\n")
                            stream.flush()
                            stages.append("greeting")
                            while line := stream.readline():
                                command = (
                                    line.split(b" ", 1)[0].strip().upper()
                                )
                                commands.append(command)
                                if command == b"EHLO":
                                    greetings.append(line.strip())
                                    reply = (
                                        b"250-localhost\r\n250 AUTH PLAIN\r\n"
                                    )
                                elif command == b"AUTH":
                                    reply = b"235 authenticated\r\n"
                                elif command == b"DATA":
                                    stream.write(b"354 send message\r\n")
                                    stream.flush()
                                    body = bytearray()
                                    while data := stream.readline():
                                        if data == b".\r\n":
                                            break
                                        body.extend(data)
                                    messages.append(bytes(body))
                                    reply = b"250 accepted\r\n"
                                elif command == b"QUIT":
                                    stream.write(b"221 goodbye\r\n")
                                    stream.flush()
                                    break
                                else:
                                    reply = b"250 accepted\r\n"
                                stream.write(reply)
                                stream.flush()

                thread = Thread(target=serve, daemon=True)
                thread.start()
                service = MailService(self.app)
                completed = QSignalSpy(service.completed)
                try:
                    set_arguments = service.process.setArguments
                    # Simulate a stuck local lookup in the worker.
                    with (
                        patch.dict(
                            os.environ, {"SSL_CERT_FILE": str(cert_path)}
                        ),
                        patch.object(
                            service.process,
                            "setArguments",
                            side_effect=lambda _: set_arguments(
                                [
                                    "-B",
                                    "-c",
                                    (
                                        "import runpy, socket, sys; "
                                        "import threading; "
                                        "socket.getfqdn = "
                                        "lambda *args: "
                                        "threading.Event().wait(); "
                                        "sys.argv = sys.argv[1:]; "
                                        "runpy.run_path(sys.argv[0], "
                                        "run_name='__main__')"
                                    ),
                                    str(PROJECT_ROOT / "main.py"),
                                    "--smtp-worker",
                                ]
                            ),
                        ),
                    ):
                        service.submit(
                            "test",
                            {
                                **FIELDS,
                                "smtp_host": "localhost",
                                "smtp_security": "TLS",
                                "smtp_port": str(listener.getsockname()[1]),
                            },
                            "Local swiftGuard fixture",
                            "No external message.",
                            html=(
                                '<html><img src="cid:swiftguard-logo">'
                                "<p>No external message.</p></html>"
                            ),
                        )
                        for _ in range(1000):
                            if completed.count():
                                break
                            QTest.qWait(25)
                    self.assertEqual(
                        completed.count(),
                        1,
                        f"SMTP stages: {stages}; commands: {commands}",
                    )
                    self.assertEqual(
                        completed.at(0),
                        ["test", True, "accepted"],
                        f"SMTP stages: {stages}; commands: {commands}",
                    )
                    self.assertEqual(len(messages), 1)
                    self.assertEqual(greetings, [b"ehlo [127.0.0.1]"])
                    self.assertIn(b"No external message.", messages[0])
                    self.assertIn(
                        b"Content-ID: <swiftguard-logo>", messages[0]
                    )
                    self.assertIn(b"image/png", messages[0])
                    self.assertNotIn(
                        FIELDS["smtp_password"].encode(), messages[0]
                    )
                finally:
                    service.stop()
                    service.deleteLater()
                    thread.join(timeout=10)
                self.assertFalse(thread.is_alive())

    def test_real_baselines_approvals_pause_and_expiry(self) -> None:
        """
        Notify after expiry, never for approved changes.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(unified_reactions=True)
        notifications = QSignalSpy(model.notification_requested)
        try:
            model.save_rule(grace_seconds=2, email=True)
            model.enable_usb_observation()
            device = usb_devices(snapshot())[0]
            model.trusted.add(device.name)
            model.apply_usb_snapshot((device,))
            self.assertFalse(model.alarm)
            model.apply_usb_snapshot(())
            self.assertFalse(model.alarm)
            model.trusted.clear()
            model.apply_usb_snapshot((device,))
            self.assertTrue(model.alarm)
            model.handle_change("Another change", "", "Power")
            self.assertEqual(model.countdown, 2)
            self.assertEqual(notifications.count(), 0)
            advance_countdown(model)
            self.assertEqual(notifications.count(), 0)
            advance_countdown(model)
            self.assertEqual(notifications.count(), 1)
            self.assertFalse(notifications.at(0)[1])
            self.assertEqual(notifications.at(0)[0].device, device.name)
            advance_countdown(model)
            self.assertEqual(notifications.count(), 1)
            model.apply_usb_snapshot(())
            model.defuse()
            advance_countdown(model)
            self.assertEqual(notifications.count(), 1)
            model.set_armed(False)
            model.apply_usb_snapshot((device,))
            self.assertFalse(model.alarm)
            model.set_armed(True)
            model.save_rule(email=False, grace_seconds=0)
            model.apply_usb_snapshot(())
            self.assertEqual(notifications.count(), 1)
        finally:
            model.close()

    def test_power_bluetooth_and_simulated_notifications(self) -> None:
        """
        Share countdown behavior for real and developer events.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(
            unified_reactions=True, simulation_enabled=True
        )
        notifications = QSignalSpy(model.notification_requested)
        try:
            model.set_sensor("Power", True)
            model.set_sensor("Bluetooth", True)
            model.save_rule(grace_seconds=0, email=True)
            model.enable_observation("Power")
            model.apply_power_snapshot(
                PowerSnapshot("AC Power", 80, "charging")
            )
            model.apply_power_snapshot(
                PowerSnapshot("AC Power", 81, "charging")
            )
            self.assertEqual(notifications.count(), 0)
            model.apply_power_snapshot(
                PowerSnapshot("Battery Power", 81, "discharging")
            )
            self.assertEqual(notifications.count(), 1)
            model.enable_bluetooth_observation()
            model.apply_bluetooth_snapshot(BluetoothSnapshot(True, ()))
            model.apply_bluetooth_snapshot(BluetoothSnapshot(False, ()))
            self.assertEqual(notifications.count(), 2)
            model.simulate("usb")
            self.assertEqual(notifications.count(), 3)
            self.assertTrue(notifications.at(2)[1])
            model.set_armed(False)
            model.simulate("power")
            self.assertEqual(notifications.count(), 3)
        finally:
            model.close()

    def test_window_dispatches_real_simulation_email_after_defuse_period(
        self,
    ) -> None:
        """
        Wire GUI SMTP fields to expiry, never sending before it.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(developer_mode=True, monitoring=False)
        try:
            window.languages.set_language("en")
            for field, value in FIELDS.items():
                if field == "smtp_security":
                    continue
                getattr(window, field).setText(value)
            window.model.save_rule(grace_seconds=1, email=True)
            with patch.object(window.session.mail, "submit") as submit:
                window.model.simulate("usb")
                submit.assert_not_called()
                window.model.defuse()
                advance_countdown(window.model)
                submit.assert_not_called()
                window.model.simulate("usb")
                advance_countdown(window.model)
                submit.assert_called_once()
                self.assertEqual(submit.call_args.args[0], "alarm")
                self.assertIn("Simulation", submit.call_args.args[2])
                self.assertIn("Developer simulation", submit.call_args.args[3])
                self.assertNotIn(
                    FIELDS["smtp_password"], submit.call_args.args[3]
                )
        finally:
            window.close()
            window.deleteLater()


if __name__ == "__main__":
    unittest.main()
