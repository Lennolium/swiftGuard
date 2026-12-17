#!/usr/bin/env python3

"""
pages/developer.py: Developer simulation and UI tools.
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

from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QSignalBlocker,
    QSize,
    Qt,
)
from PySide6.QtWidgets import QMessageBox

from core.protection.model import SimulationKind
from presentation.components.controls import (
    CheckOption,
    DesignComboBox,
)
from presentation.components.widgets import action, caption
from presentation.i18n import (
    QT_TRANSLATE_NOOP,
    bind,
)
from presentation.styling.themes import THEMES

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow


def build_developer(window: SwiftGuardWindow) -> None:
    """
    Construct simulation buttons, theme selection, and status notice
    tools.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    box = window.new_box(
        "developer",
        QT_TRANSLATE_NOOP("swiftGuard", "Developer tools"),
        QSize(340, 650),
    )
    box.body.addWidget(
        caption(
            QT_TRANSLATE_NOOP("swiftGuard", "Developer session"),
            13,
            True,
        )
    )
    window.developer_helper_arm = CheckOption(
        QT_TRANSLATE_NOOP("swiftGuard", "Arm real helper actions"), window
    )
    window.developer_helper_arm.setEnabled(
        window.developer_mode and window.session.helper.enabled
    )
    bind(
        window.developer_helper_arm,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Off by default, never saved. Applies to new simulated incidents "
            "only. Fixed helper safety limits still apply to every action.",
        ),
    )
    box.body.addWidget(window.developer_helper_arm)
    window.developer_helper_warning = caption(
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "LIVE: simulated incidents can delete selected files and "
            "sleep or shut down this Mac.",
        ),
        11,
        True,
    )
    window.developer_helper_warning.setWordWrap(True)
    window.developer_helper_warning.setStyleSheet("color: #c74747;")
    window.developer_helper_warning.hide()
    box.body.addWidget(window.developer_helper_warning)
    window.developer_helper_arm.toggled.connect(
        lambda armed: confirm_helper_arm(window, armed)
    )
    box.body.addWidget(
        caption(
            QT_TRANSLATE_NOOP("swiftGuard", "Simulated events"), 11, muted=True
        )
    )
    window.simulation_controls = {}
    simulations: tuple[tuple[str, SimulationKind], ...] = (
        (QT_TRANSLATE_NOOP("swiftGuard", "Unknown USB device"), "usb"),
        (QT_TRANSLATE_NOOP("swiftGuard", "Approved USB drive"), "trusted_usb"),
        (QT_TRANSLATE_NOOP("swiftGuard", "Bluetooth connection"), "bluetooth"),
        (QT_TRANSLATE_NOOP("swiftGuard", "Change Wi-Fi"), "wifi"),
        (QT_TRANSLATE_NOOP("swiftGuard", "Unplug charger"), "power"),
    )
    for title, kind in simulations:

        def simulate_selected(
            checked: bool = False,
            name: SimulationKind = kind,
        ) -> None:
            """
            Run the simulation command bound to this developer button.

            :param checked: Button signal state, which is ignored.
            :type checked: bool
            :param name: Typed simulation command captured at
                construction.
            :type name: SimulationKind
            :return: None.
            :rtype: None
            """

            window.model.simulate(name)

        control = action(title, simulate_selected)
        control.setEnabled(window.model.simulation_enabled)
        window.simulation_controls[kind] = control
        box.body.addWidget(control)
    box.body.addWidget(
        caption(QT_TRANSLATE_NOOP("swiftGuard", "Themes"), 11, muted=True)
    )
    window.theme_choice = DesignComboBox(window)
    window.theme_choice.addItems([value.title for value in THEMES.values()])
    window.theme_choice.setCurrentIndex(list(THEMES).index(window.theme))
    bind(
        window.theme_choice,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Theme · developer tools"),
    )
    window.theme_choice.currentIndexChanged.connect(window.change_theme)
    box.body.addWidget(window.theme_choice)
    box.body.addWidget(
        caption(
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Separate tool window · Ctrl+Shift+D"
            ),
            10,
            muted=True,
        )
    )
    notice = DesignComboBox(window)
    notice.addItems(
        [
            QT_TRANSLATE_NOOP("swiftGuard", "No notice"),
            QT_TRANSLATE_NOOP("swiftGuard", "Update available"),
            QT_TRANSLATE_NOOP("swiftGuard", "Helper unavailable"),
        ]
    )
    if window.developer_mode:
        notice.addItem(
            QT_TRANSLATE_NOOP("swiftGuard", "FileVault disabled (preview)")
        )
    bind(
        notice,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Simulate status notice"),
    )
    window.developer_notice = notice

    def preview_notice(index: int) -> None:
        """
        Preview the clickable warning without altering verified status.

        :param index: Explicit developer-selected notification preview.
        :type index: int
        :return: None.
        :rtype: None
        """

        window.filevault_preview = window.developer_mode and index == 3
        window.set_notification(
            notice.itemData(index) if index in (1, 2) else "", "settings"
        )

    notice.currentIndexChanged.connect(preview_notice)
    box.body.addWidget(notice)


def confirm_helper_arm(
    window: SwiftGuardWindow,
    armed: bool,
) -> None:
    """
    Require fresh consent without nesting the protection event loop.

    :param window: Explicit developer-window owner.
    :type window: SwiftGuardWindow
    :param armed: Requested session-only live mode.
    :type armed: bool
    :return: None.
    :rtype: None
    """

    if not armed:
        window.session.set_developer_helper_armed(False)
        window.developer_helper_warning.hide()
        return
    with QSignalBlocker(window.developer_helper_arm):
        window.developer_helper_arm.setChecked(False)
    window.developer_helper_arm.setEnabled(False)
    dialog = QMessageBox(window)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.setIcon(QMessageBox.Icon.Warning)
    bind(
        dialog,
        "windowTitle",
        QT_TRANSLATE_NOOP("swiftGuard", "Enable real developer actions?"),
    )
    bind(
        dialog,
        "text",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "All new simulated incidents in this session may execute the "
            "selected real helper actions after their countdown: deletion "
            "of selected files, Hibernate or shutdown. This can cause "
            "irreversible data loss. Fixed helper safety limits remain "
            "unchanged. "
            "Disarming cannot undo commands already sent.",
        ),
    )
    dialog.setStandardButtons(
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
    )
    dialog.setDefaultButton(QMessageBox.StandardButton.No)
    dialog.setEscapeButton(QMessageBox.StandardButton.No)

    def finished(result: int) -> None:
        """
        Accept consent only while the original session still exists.

        :param result: Native dialog result, defaulting to refusal.
        :type result: int
        :return: None.
        :rtype: None
        """

        accepted = result == QMessageBox.StandardButton.Yes
        if accepted:
            try:
                window.session.set_developer_helper_armed(True)
            except ValueError:
                accepted = False
        with QSignalBlocker(window.developer_helper_arm):
            window.developer_helper_arm.setChecked(accepted)
        window.developer_helper_warning.setVisible(accepted)
        window.developer_helper_arm.setEnabled(
            window.developer_mode and window.session.helper.enabled
        )

    dialog.finished.connect(finished)
    dialog.open()
