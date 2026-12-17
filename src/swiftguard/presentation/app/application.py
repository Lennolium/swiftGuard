#!/usr/bin/env python3

"""
app/application.py: CLI startup and widget capture utility.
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
import argparse
import logging
import platform
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QRect, qVersion
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox

from core.config import (
    APPLICATION_BUILD,
    APPLICATION_ID,
    APPLICATION_VERSION,
    application_data_directory,
    application_log_directory,
    configuration_path,
    history_database_path,
)
from core.exceptions import (
    configuration_emergency_reason,
    configuration_failure_reason,
)
from core.logging_config import configure_logging
from core.platform import _production_identity
from core.platform.startup import (
    FileVaultCheck,
    SingleInstance,
    check_macos_version,
)
from core.storage.settings import (
    ConfigurationStore,
    MacPasswords,
    SettingsTransferError,
)
from presentation.app.runtime import RuntimeLifecycle
from presentation.i18n import (
    LANGUAGES,
    QT_TRANSLATE_NOOP,
    LanguageManager,
    bind,
    translate,
)
from presentation.styling.themes import THEMES
from presentation.views.integrity_alert import IntegrityAlert
from presentation.window import SwiftGuardWindow
from resources import PREFIX


def main() -> int:
    """
    Parse options, verify settings and start the monitored interface.

    :return: Qt's application event-loop exit status.
    :rtype: int
    """

    args = argument_parser().parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("swiftGuard")
    app.setApplicationDisplayName("swiftGuard")
    app.setApplicationVersion(APPLICATION_VERSION)
    app.setWindowIcon(QIcon(f"{PREFIX}/assets/branding/app-icon.svg"))
    app.setOrganizationName("lennolium.dev")
    app.setOrganizationDomain("lennolium.dev")
    if hasattr(app, "setDesktopFileName"):
        app.setDesktopFileName(APPLICATION_ID)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    data_directory = application_data_directory()
    if sys.platform != "darwin":
        preflight_notice(
            app,
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "This version of swiftGuard requires macOS. "
                "Monitoring was not started.",
            ),
        )
        return 1
    instance = SingleInstance(data_directory)
    try:
        acquired = instance.acquire()
    except OSError as error:
        print(
            f"Single-instance check failed: {type(error).__name__}",
            file=sys.stderr,
        )
        preflight_notice(
            app,
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The application lock could not be acquired. "
                "Monitoring was not started.",
            ),
        )
        return 1
    if not acquired:
        print(
            "Another swiftGuard instance is already running.", file=sys.stderr
        )
        preflight_notice(
            app,
            QT_TRANSLATE_NOOP("swiftGuard", "swiftGuard is already running."),
            critical=False,
        )
        return 1
    try:
        return run_application(app, args, data_directory)
    except OSError as error:
        locations = "".join(
            f"  {frame.filename}:{frame.lineno} in {frame.name}\n"
            for frame in traceback.extract_tb(error.__traceback__)
        )
        diagnostic = (
            f"Application startup failed: {type(error).__name__} "
            f"errno={error.errno}\n{locations}"
        )
        logging.getLogger(__name__).critical(diagnostic)
        print(diagnostic, file=sys.stderr)
        preflight_notice(
            app,
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Application resources could not be opened. "
                "Monitoring was not started.",
            ),
        )
        return 1
    finally:
        instance.release()


def argument_parser() -> argparse.ArgumentParser:
    """
    Expose diagnostic logging and source-build-only developer mode.

    :return: Parser shared by startup and isolated CLI tests.
    :rtype: argparse.ArgumentParser
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.set_defaults(dev=False)
    if not _production_identity.PRODUCTION:
        parser.add_argument(
            "--dev", action="store_true", help="Open separate developer tools"
        )
    parser.add_argument(
        "--log-level",
        type=str.upper,
        choices=("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"),
        default="INFO",
        help="Diagnostic log threshold (default: INFO)",
    )
    return parser


def preflight_notice(
    app: QApplication,
    message: str,
    *,
    critical: bool = True,
) -> None:
    """
    Translate pre-window startup failures using the system language.

    :param app: Existing GUI application.
    :type app: QApplication
    :param message: Extracted source text.
    :type message: str
    :param critical: Show failure rather than an informational notice.
    :type critical: bool
    :return: None.
    :rtype: None
    """

    languages = LanguageManager(app)
    languages.set_language("system")
    try:
        show = QMessageBox.critical if critical else QMessageBox.information
        show(None, "swiftGuard", translate("swiftGuard", message))
    finally:
        languages.dispose()


def run_application(
    app: QApplication,
    args: argparse.Namespace,
    data_directory: Path,
) -> int:
    """
    Hold process hooks and owned resources for one locked app session.

    :param app: Existing GUI application.
    :type app: QApplication
    :param args: Validated startup arguments.
    :type args: argparse.Namespace
    :param data_directory: Private application-data destination.
    :type data_directory: pathlib.Path
    :return: Event-loop or explicit failure exit status.
    :rtype: int
    """

    configure_logging(
        application_log_directory(),
        level=args.log_level,
        console=args.dev,
        native_faults=True,
    )
    if not check_macos_version():
        return 1
    filevault = FileVaultCheck(app)

    def cleanup(save_preferences: bool) -> None:
        """
        Stop startup probes and release a constructed UI exactly once.

        :param save_preferences: Whether pending edits may be committed.
        :type save_preferences: bool
        :return: None.
        :rtype: None
        """

        filevault.blockSignals(True)
        filevault.stop()

    lifecycle = RuntimeLifecycle(app, cleanup)
    try:
        result = start_monitoring(
            app, args, data_directory, filevault, lifecycle
        )
        if lifecycle.fatal_pending and not lifecycle.report_closed:
            return lifecycle.finish_startup_failure()
        return result
    except Exception as error:  # noqa: BLE001
        # Fatal boundary: omit exception text that may contain secrets.
        lifecycle.exception_hook(type(error), error, error.__traceback__)
        return lifecycle.finish_startup_failure()
    finally:
        try:
            lifecycle.cleanup(not lifecycle.fatal_pending)
        finally:
            lifecycle.restore()
            logging.getLogger(__name__).info(
                "Application shutdown: resources released"
            )


def start_monitoring(
    app: QApplication,
    args: argparse.Namespace,
    data_directory: Path,
    filevault: FileVaultCheck,
    lifecycle: RuntimeLifecycle,
) -> int:
    """
    Verify settings and attach monitoring to the owned runtime.

    :param app: GUI application.
    :type app: QApplication
    :param args: Validated CLI selections.
    :type args: argparse.Namespace
    :param data_directory: Current app-data destination.
    :type data_directory: pathlib.Path
    :param filevault: Owned asynchronous disk-encryption probe.
    :type filevault: core.platform.startup.FileVaultCheck
    :param lifecycle: Runtime shutdown and exception coordinator.
    :type lifecycle: presentation.app.runtime.RuntimeLifecycle
    :return: Event-loop status.
    :rtype: int
    """

    logging.getLogger(__name__).info(
        f"Application startup: version={APPLICATION_VERSION} "
        f"build={APPLICATION_BUILD} macos={platform.mac_ver()[0]} "
        f"arch={platform.machine()} python={platform.python_version()} "
        f"qt={qVersion()} developer_mode={args.dev}"
    )
    history_path = history_database_path(data_directory, development=args.dev)
    configuration_store = None
    if sys.platform == "darwin":
        try:
            configuration_store = ConfigurationStore(
                configuration_path(data_directory),
                MacPasswords(),
            )
            configuration_store.initialize()
            preferences = configuration_store.preferences
            if preferences.appearance not in ("system", "classic", *THEMES):
                raise SettingsTransferError(
                    "Unsupported configured appearance"
                )
            if preferences.language not in (
                "system",
                *(code for _, code in LANGUAGES),
            ):
                raise SettingsTransferError("Unsupported configured language")
        except (SettingsTransferError, OSError) as error:
            logging.getLogger(__name__).error(
                f"Configuration verification failed; startup blocked: {error}"
            )
            languages = LanguageManager(app)
            languages.set_language("system")
            try:
                theme = (
                    "default_dark"
                    if app.palette()
                    .color(QPalette.ColorRole.Window)
                    .lightness()
                    < 128
                    else "default_light"
                )
                alert = IntegrityAlert(
                    theme,
                    startup=True,
                    path=configuration_path(data_directory),
                    reason=configuration_failure_reason(error),
                    emergency=(
                        not args.dev
                        and configuration_emergency_reason(error) is not None
                    ),
                )
                alert.present()
                alert.exec()
                alert.sound.stop()
            finally:
                languages.dispose()
            return 1
    controller = SwiftGuardWindow(
        "system",
        developer_mode=args.dev,
        history_path=history_path,
        monitoring=True,
        configuration_store=configuration_store,
    )
    controller.exit_on_close = True
    previous_cleanup = lifecycle.cleanup

    def cleanup(save_preferences: bool) -> None:
        """
        Release startup checks and the fully constructed window.

        :param save_preferences: Whether pending settings may be saved.
        :type save_preferences: bool
        :return: None.
        :rtype: None
        """

        try:
            previous_cleanup(save_preferences)
        finally:
            controller.shutdown_resources(save_preferences)

    lifecycle.cleanup = cleanup
    if lifecycle.fatal_pending:
        lifecycle.cleanup(False)
        return 1
    app.aboutToQuit.connect(
        lambda: lifecycle.cleanup(not lifecycle.fatal_pending)
    )
    filevault.completed.connect(
        lambda state: show_filevault_status(controller, state)
    )
    filevault.start()
    controller.start()
    controller.updates.start()
    if lifecycle.fatal_pending:
        lifecycle.cleanup(False)
        return 1
    app.aboutToQuit.connect(
        lambda: logging.getLogger(__name__).info("Application shutdown")
    )
    print(
        f"swiftGuard ready · {THEMES[controller.theme].title} "
        "· observation only",
        flush=True,
    )
    result = app.exec()
    lifecycle.cleanup(not lifecycle.fatal_pending)
    return lifecycle.exit_code or result


def show_filevault_status(
    controller: SwiftGuardWindow,
    state: str,
) -> None:
    """
    Keep disk-encryption warnings visible without disabling monitoring.

    :param controller: Window owning the settings security notice.
    :type controller: SwiftGuardWindow
    :param state: Enabled, disabled or unknown result.
    :type state: str
    :return: None.
    :rtype: None
    """

    if state == "enabled":
        controller.filevault_notice.hide()
        controller.set_filevault_warning(state)
        return
    message = (
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "FileVault is disabled. Enable disk encryption in macOS System "
            "Settings to protect your data when the Mac is powered off. "
            "swiftGuard does not replace disk encryption.",
        )
        if state == "disabled"
        else QT_TRANSLATE_NOOP(
            "swiftGuard",
            "FileVault status could not be verified. Check disk encryption "
            "in macOS System Settings. Monitoring remains active.",
        )
    )
    bind(controller.filevault_notice, "text", message)
    controller.filevault_notice.show()
    controller.set_filevault_warning(state)


def capture_cluster(
    controller: SwiftGuardWindow,
    target: Path | str,
) -> None:
    """
    Capture the main window and visible user-facing panels to an image.

    :param controller: Window whose current panel cluster is captured.
    :type controller: SwiftGuardWindow
    :param target: Destination path for the rendered PNG image.
    :type target: pathlib.Path or str
    :raises OSError: If the image cannot be written to ``target``.
    :return: None.
    :rtype: None
    """

    boxes = [
        controller,
        *(
            box
            for key, box in controller.boxes.items()
            if key != "developer" and box.isVisible()
        ),
    ]
    bounds = QRect(controller.geometry())
    for box in boxes:
        bounds = bounds.united(box.geometry())
    bounds = bounds.adjusted(-18, -18, 18, 18)
    image = QImage(bounds.size(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor("#e8e9e7"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for box in boxes:
        painter.drawPixmap(box.pos() - bounds.topLeft(), box.grab())
    painter.end()
    if not image.save(str(target)):
        raise OSError(f"Could not save preview: {target}")
