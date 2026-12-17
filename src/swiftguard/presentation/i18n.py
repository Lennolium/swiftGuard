#!/usr/bin/env python3

"""
presentation/i18n.py: Load Qt catalogs and translate UI properties.

Resolve system or manually selected languages with English as the
fallback. Bind source strings to widget properties so language changes
preserve UI state.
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
import logging
import re
from datetime import datetime
from html import escape
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QCoreApplication,
    QDate,
    QDateTime,
    QLocale,
    QObject,
    QTranslator,
    Signal,
)
from PySide6.QtWidgets import QWidget

from resources import PREFIX

if TYPE_CHECKING:
    from core.protection.model import Device

    def QT_TRANSLATE_NOOP(
        context: str,
        source: str,
    ) -> str:
        """
        Describe Qt's unchanged translation source string for static
        checking.

        :param context: Translation context recorded by Qt extraction.
        :type context: str
        :param source: Source text returned unchanged by Qt.
        :type source: str
        :return: The unchanged source text.
        :rtype: str
        """

        return source
else:
    from PySide6.QtCore import QT_TRANSLATE_NOOP

CATALOGS = f"{PREFIX}/translations"
LOGGER = logging.getLogger(__name__)
LANGUAGES = (("Deutsch", "de"), ("English", "en"))
MODEL_FRAGMENTS = (
    QT_TRANSLATE_NOOP("swiftGuard", "Protection response"),
    QT_TRANSLATE_NOOP("swiftGuard", "not approved"),
    QT_TRANSLATE_NOOP("swiftGuard", "USB storage"),
)


def compact_time(
    moment: QDateTime,
    locale: QLocale,
) -> str:
    """
    Format localized seconds with a short rather than named time zone.

    :param moment: Event timestamp used to resolve its local time zone.
    :type moment: QDateTime
    :param locale: Locale controlling clock order and hour convention.
    :type locale: QLocale
    :return: Localized time with compact zone tokens when present.
    :rtype: str
    """

    pattern = locale.timeFormat(QLocale.FormatType.LongFormat)
    pattern = re.sub(
        r"'(?:[^']|'')*'|t{4}",
        lambda match: "t" if match[0] == "tttt" else match[0],
        pattern,
    )
    return locale.toString(moment, pattern)


def event_stamp(
    start: datetime,
    end: datetime | None,
    locale: QLocale,
) -> str:
    """
    Show the clock for today's events and a date for earlier events.

    :param start: Event or edit-group start.
    :type start: datetime
    :param end: Optional timestamp of the last grouped edit.
    :type end: datetime or None
    :param locale: Locale used for the date.
    :type locale: QLocale
    :return: Compact timestamp for an event row.
    :rtype: str
    """

    date = QDateTime(start).date()
    if date != QDate.currentDate():
        return locale.toString(date, QLocale.FormatType.ShortFormat)
    if end is not None and QDateTime(end).date() == date:
        return f"{start:%H:%M:%S}–{end:%H:%M:%S}"
    return f"{start:%H:%M}"


def translate(
    context: str,
    source: str,
    disambiguation: str | None = None,
    n: int = -1,
) -> str:
    """
    Look up text through the translators installed on the Qt
    application.

    :param context: Catalog context containing the source text.
    :type context: str
    :param source: Canonical source text.
    :type source: str
    :param disambiguation: Optional catalog comment distinguishing
        identical text.
    :type disambiguation: str | None
    :param n: Plural count, or -1 for a non-plural lookup.
    :type n: int
    :return: Qt's translated text, falling back to the source.
    :rtype: str
    """

    return QCoreApplication.translate(context, source, disambiguation, n)


def display(source: str) -> str:
    """
    Translate a value or its newline, middle-dot, and colon-separated
    parts.

    :param source: Canonical model text; identities and stored history
        stay intact.
    :type source: str
    :return: Whole-text translation, translated fragments, or unchanged
        source.
    :rtype: str
    """

    translated = translate("swiftGuard", source)
    if translated != source:
        return translated
    for separator in ("\n", " · ", ": "):
        if separator in source:
            return separator.join(
                display(part) for part in source.split(separator)
            )
    return source


def interface_text(value: str) -> str:
    """
    Normalize fixture-facing wording and localize text for the
    interface.

    :param value: Source string to normalize and display.
    :type value: str
    :return: The localized interface string.
    :rtype: str
    """

    replacements = (
        (
            "Local response submitted · unconfirmed",
            QT_TRANSLATE_NOOP("swiftGuard", "Power response requested"),
        ),
        (
            (
                "The helper submitted the power command. "
                "Sleep or shutdown is not confirmed."
            ),
            QT_TRANSLATE_NOOP(
                "swiftGuard", "The helper accepted the power command."
            ),
        ),
        (
            "The local execution adapter reported an error.",
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The helper could not complete the selected action.",
            ),
        ),
        ("Demo response:", "Protection response:"),
        ("Demo Device", QT_TRANSLATE_NOOP("swiftGuard", "USB Storage")),
        (
            "Demo Headphones",
            QT_TRANSLATE_NOOP("swiftGuard", "Wireless Headphones"),
        ),
        ("Demo Network", QT_TRANSLATE_NOOP("swiftGuard", "Guest Network")),
    )
    for before, after in replacements:
        value = value.replace(before, after)
    value = re.sub(
        r"( · )(?:0x)?([0-9a-fA-F]+|apple_vendor_id):"
        r"(?:0x)?([0-9a-fA-F]+):(.*?):"
        r"(?:(?:0x)?[0-9a-fA-F]+(?: / \d+)?)?(?= · |\n|$)",
        lambda match: (
            f"{match[1]}{match[2]}:{match[3]}"
            f"{':' + match[4] if match[4] else ''}"
        ),
        value,
    )
    return display(value)


def device_label(device: Device) -> str:
    """
    Show a human-readable device name without weakening its identity.

    :param device: Device whose complete identity stays in the model.
    :type device: Device
    :return: Localized name, manufacturer or identifying fallback.
    :rtype: str
    """

    if device.identity is not None:
        if device.sensor == "USB":
            return interface_text(device.display_name)
        attributes = dict(device.identity.attributes)
        for key in ("name", "manufacturer", "serial_num", "address"):
            if attributes.get(key):
                return interface_text(attributes[key])
    label, separator, identifiers = device.name.partition(" · ")
    if separator and (
        identifiers.startswith(("Bluetooth:", "Wi-Fi:", "0x"))
        or device.sensor == "USB"
    ):
        return interface_text(label or identifiers)
    return interface_text(device.name)


def plain_tooltip(text: str) -> str:
    """
    Preserve untrusted tooltip text without interpreting markup.

    :param text: Plain text to display.
    :type text: str
    :return: Escaped Qt rich text with preserved line breaks.
    :rtype: str
    """

    return f"<qt>{escape(text).replace(chr(10), '<br>')}</qt>"


def bind(
    widget: QWidget,
    property_name: str,
    source: str,
    **values: str,
) -> None:
    """
    Store a translation binding and immediately update its widget
    property.

    :param widget: Widget receiving the binding and translated property.
    :type widget: PySide6.QtWidgets.QWidget
    :param property_name: Qt property name to set and later retranslate.
    :type property_name: str
    :param source: Canonical text or format string.
    :type source: str
    :param values: Canonical strings to translate and interpolate by
        keyword.
    :type values: str
    :return: None.
    :rtype: None
    """

    widget.setProperty(f"i18n_{property_name}", source)
    widget.setProperty(f"i18n_values_{property_name}", values)
    translated = display(source)
    if values:
        translated = translated.format(
            **{key: display(value) for key, value in values.items()}
        )
    if property_name == "toolTip" and widget.property("plainToolTip"):
        translated = plain_tooltip(translated)
    widget.setProperty(property_name, translated)


def retranslate_widget(widget: QWidget) -> None:
    """
    Refresh supported bound text properties and schedule a widget
    repaint.

    :param widget: Widget whose stored translation bindings should be
        applied.
    :type widget: PySide6.QtWidgets.QWidget
    :return: None.
    :rtype: None
    """

    for name in (
        "text",
        "toolTip",
        "accessibleName",
        "accessibleDescription",
        "placeholderText",
        "windowTitle",
    ):
        source = widget.property(f"i18n_{name}")
        if source is not None:
            values = widget.property(f"i18n_values_{name}") or {}
            translated = display(source)
            if values:
                translated = translated.format(
                    **{key: display(value) for key, value in values.items()}
                )
            if name == "toolTip" and widget.property("plainToolTip"):
                translated = plain_tooltip(translated)
            widget.setProperty(name, translated)
    QWidget.update(widget)


def _application() -> QCoreApplication:
    """
    Return the active Qt application required to install translators.

    :return: Active Qt application instance.
    :rtype: QCoreApplication
    :raises RuntimeError: If no Qt application has been created.
    """

    app = QCoreApplication.instance()
    if app is None:
        raise RuntimeError("No Qt application instance")
    return app


class LanguageManager(QObject):
    """
    Own application and Qt widget translators and announce language
    changes.
    """

    changed = Signal()

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Initialize system-language mode without installing translators
        yet.

        :param parent: Optional Qt lifetime owner.
        :type parent: QObject | None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.mode: str = "system"
        self.language: str | None = None
        self.translator: QTranslator | None = None
        self.qt_translator: QTranslator | None = None
        self.locale: QLocale = QLocale.system()

    @staticmethod
    def system_language() -> str:
        """
        Choose the first supported system UI language, falling back to
        English.

        :return: Supported language code, ``de`` or ``en``.
        :rtype: str
        """

        for tag in QLocale.system().uiLanguages():
            language = tag.replace("_", "-").split("-")[0].lower()
            if language in {code for _, code in LANGUAGES}:
                return language
        return "en"

    def set_language(
        self,
        mode: str,
    ) -> None:
        """
        Load a supported catalog, replace translators, and notify
        listeners.

        Missing Qt widget catalogs only log a warning; the application
        catalog must load before any existing translators are removed.

        :param mode: ``system``, ``de``, or ``en``.
        :type mode: str
        :raises ValueError: If the language mode is unsupported.
        :raises RuntimeError: If the application or its catalog is
            unavailable.
        :return: None.
        :rtype: None
        """

        if mode not in ("system", *(code for _, code in LANGUAGES)):
            raise ValueError(f"Unsupported language: {mode}")
        language = self.system_language() if mode == "system" else mode
        translator, qt_translator = self._load_catalogs(language)
        app = _application()
        previous = self.translator
        if previous is not None:
            app.removeTranslator(previous)
            previous.deleteLater()
        if self.qt_translator is not None:
            app.removeTranslator(self.qt_translator)
            self.qt_translator.deleteLater()
        self.qt_translator = qt_translator
        if qt_translator is not None:
            app.installTranslator(qt_translator)
        self.mode, self.language, self.translator = mode, language, translator
        self.locale = (
            QLocale.system() if mode == "system" else QLocale(language)
        )
        app.installTranslator(translator)
        self.changed.emit()

    def _load_catalogs(
        self,
        language: str,
    ) -> tuple[QTranslator, QTranslator | None]:
        """
        Load both catalogs before disturbing the active language.

        :param language: Resolved application language.
        :return: Required app translator and optional Qt translator.
        :rtype: tuple[QTranslator, QTranslator | None]
        :raises RuntimeError: If the required catalog cannot be loaded.
        """

        translator = QTranslator(self)
        path = f"{CATALOGS}/swiftguard_{language}.qm"
        if not translator.load(str(path)):
            raise RuntimeError(
                f"Translation catalog could not be loaded: {path}"
            )
        qt_translator = QTranslator(self)
        qt_path = f"{CATALOGS}/qtbase_{language}.qm"
        if qt_translator.load(str(qt_path)):
            return translator, qt_translator
        LOGGER.warning(f"Qt widget translations unavailable: {qt_path}")
        qt_translator.deleteLater()
        return translator, None

    def dispose(self) -> None:
        """
        Remove installed translators and schedule their Qt objects for
        deletion.

        :return: None.
        :rtype: None
        :raises RuntimeError: If translators exist but no Qt application
            remains.
        """

        if self.translator is None and self.qt_translator is None:
            return
        app = _application()
        if self.translator is not None:
            app.removeTranslator(self.translator)
            self.translator.deleteLater()
            self.translator = None
        if self.qt_translator is not None:
            app.removeTranslator(self.qt_translator)
            self.qt_translator.deleteLater()
            self.qt_translator = None
