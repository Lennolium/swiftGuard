#!/usr/bin/env python3

"""
pages/devices.py: Build and synchronize the devices page.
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
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QEasingCurve,
    QSignalBlocker,
    QSize,
    Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.protection.model import Device, DeviceIdentity
from presentation.components.controls import DesignComboBox
from presentation.components.motion import (
    FadingSnapshot,
    InlineReveal,
    fade_device_row,
    motion_enabled,
    reveal_notice,
)
from presentation.components.widgets import (
    action,
    caption,
    horizontal,
    vertical,
)
from presentation.i18n import (
    QT_TRANSLATE_NOOP,
    bind,
    display,
    interface_text,
    translate,
)
from presentation.styling.icons import icon, icon_pixmap
from presentation.styling.themes import THEMES

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow

LOGGER = logging.getLogger(__name__)


def build_devices(window: SwiftGuardWindow) -> None:
    """
    Construct searchable connected/disconnected device approval rows.

    :param window: Controller receiving the page controls and their
        signals.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    box = window.new_box(
        "devices",
        QT_TRANSLATE_NOOP("swiftGuard", "Devices & approvals"),
        QSize(650, 440),
    )
    box.body.addWidget(
        caption(
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Connection and approval are independent. "
                "Approved devices do not trigger a "
                "response.",
            ),
            12,
            muted=True,
        )
    )
    window.usb_observation_note = caption(
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Observation only. No alarm actions.",
        ),
        12,
        muted=True,
    )
    window.usb_observation_note.setVisible(bool(window.model.observed_sensors))
    window.bluetooth_observation_note = caption(
        QT_TRANSLATE_NOOP("swiftGuard", "Bluetooth observation only"),
        12,
        muted=True,
    )
    window.bluetooth_observation_note.setVisible(
        "Bluetooth" in window.model.observed_sensors
    )
    window.usb_observation_note.hide()
    window.bluetooth_observation_note.hide()
    window.usb_observation_note.setParent(box)
    window.bluetooth_observation_note.setParent(box)
    window.observation_status = caption("", 12, muted=True, animated=True)
    window.observation_status.setTextFormat(Qt.TextFormat.PlainText)
    window.observation_status.setWordWrap(True)
    window.observation_status.hide()
    InlineReveal(window.observation_status, box.body)
    window.device_search = QLineEdit()
    bind(
        window.device_search,
        "placeholderText",
        QT_TRANSLATE_NOOP(
            "swiftGuard", "Search devices, networks or connection types"
        ),
    )
    bind(
        window.device_search,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Search devices"),
    )
    window.device_search.setClearButtonEnabled(True)
    window.device_search.textChanged.connect(window.refresh_devices)
    search_controls = horizontal()
    search_controls.addWidget(window.device_search, 1)
    window.device_scope = DesignComboBox(window)
    window.device_scope.addItems(
        [
            QT_TRANSLATE_NOOP("swiftGuard", "All connections"),
            QT_TRANSLATE_NOOP("swiftGuard", "Connected now"),
            QT_TRANSLATE_NOOP("swiftGuard", "Disconnected"),
        ]
    )
    bind(
        window.device_scope,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Filter devices by connection status"),
    )
    window.device_scope.setMinimumWidth(178)
    window.device_scope.currentIndexChanged.connect(window.refresh_devices)
    search_controls.addWidget(window.device_scope)
    box.body.addLayout(search_controls)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    content = QWidget()
    scroll.setWidget(content)
    layout = vertical(content, 2, 14)
    layout.setContentsMargins(2, 2, 10, 2)
    window.device_sections = {}
    window.device_rows = {}
    window.device_diagnostic_state = None
    window.trust_controls = {}
    window.dead_man_controls = {}
    for connected in (True, False):
        section = QWidget()
        section_layout = vertical(section, 0, 8)
        heading = caption("", 12, True)
        section_layout.addWidget(heading)
        window.device_sections[connected] = (section, heading, section_layout)
        layout.addWidget(section)
    window.forget_devices = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Clear remembered devices"),
        lambda: forget_disconnected(window),
        role="notice",
    )
    bind(
        window.forget_devices,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Remove disconnected devices without an approval or dead-man "
            "switch from this list. Event history stays unchanged.",
        ),
    )
    layout.addWidget(window.forget_devices, 0, Qt.AlignmentFlag.AlignHCenter)
    layout.addStretch()
    box.body.addWidget(scroll, 1)
    window.devices_empty = caption(
        QT_TRANSLATE_NOOP("swiftGuard", "No matching devices."), 12, muted=True
    )
    box.body.addWidget(window.devices_empty)


def refresh_devices(
    window: SwiftGuardWindow,
    *_: object,
) -> None:
    """
    Apply device search and connection filters and refresh approvals.

    :param window: Controller holding the device controls and model.
    :type window: SwiftGuardWindow
    :param _: Optional Qt signal arguments, which are ignored.
    :type _: tuple[object, ...]
    :return: None.
    :rtype: None
    """

    query = window.device_search.text().strip().casefold()
    messages = [
        f"{display(sensor)}: {interface_text(message)}"
        for sensor, message in window.model.observation_messages.items()
        if message
        not in (
            "USB observation only",
            "Observation only",
            "Bluetooth observation only",
        )
    ]
    window.observation_status.setText("\n".join(messages))
    reveal_notice(window.observation_status, bool(messages))
    counts = {True: 0, False: 0}
    changed_rows = []
    devices = device_representatives(window)
    restore_remembered_devices(window)
    _sync_inventory_controls(window, devices)
    for name, device in devices.items():
        visible, fade = _refresh_device_row(window, name, device, query)
        if fade:
            changed_rows.append(window.device_rows[name])
        counts[device.connected] += visible
        _refresh_device_controls(window, name, device)
    for connected, (
        section,
        heading,
        _section_layout,
    ) in window.device_sections.items():
        heading.setText(
            translate("swiftGuard", "{connection}  ·  {count}").format(
                connection=display(
                    translate("swiftGuard", "Connected now")
                    if connected
                    else translate("swiftGuard", "Disconnected · remembered")
                ),
                count=counts[connected],
            )
        )
        section.setVisible(counts[connected] > 0)
    window.devices_empty.setVisible(not any(counts.values()))
    diagnostic_state = (
        sum(
            device.sensor == "USB" for device in window.model.devices.values()
        ),
        sum(
            device.sensor == "USB" and device.connected
            for device in window.model.devices.values()
        ),
        sum(device.sensor == "USB" for device in devices.values()),
        counts[True],
        counts[False],
        bool(query),
        window.device_scope.currentIndex(),
    )
    if diagnostic_state != window.device_diagnostic_state:
        window.device_diagnostic_state = diagnostic_state
        LOGGER.info(
            "Device list: usb_total=%d usb_connected=%d usb_rows=%d "
            "visible_connected=%d visible_disconnected=%d "
            "search_active=%s scope=%d",
            *diagnostic_state,
        )
    for row in changed_rows:
        fade_device_row(row)
    connected_count = sum(device.connected for device in devices.values())
    with QSignalBlocker(window.device_scope):
        window.device_scope.setItemText(
            1,
            translate("swiftGuard", "Connected · {count}").format(
                count=connected_count
            ),
        )
        window.device_scope.setItemText(
            2,
            translate("swiftGuard", "Disconnected · {count}").format(
                count=len(devices) - connected_count
            ),
        )


def forget_disconnected(window: SwiftGuardWindow) -> None:
    """
    Forget unprotected disconnected rows without changing sensor state.

    :param window: Controller owning the device list.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    writer = window.session.preferences
    forgotten = set(writer.preferences.forgotten_device_rows)
    forgotten.update(
        name
        for name, device in window.model.devices.items()
        if not device.connected
        and name not in window.model.trusted
        and name not in window.model.dead_man_switches
    )
    writer.edit(forgotten_device_rows=tuple(sorted(forgotten)))
    window.refresh_devices()


def device_representatives(window: SwiftGuardWindow) -> dict[str, Device]:
    """
    Select one row per display identity and distinguish policy states.

    :param window: Controller with authoritative observed inventory.
    :type window: SwiftGuardWindow
    :return: Display rows keyed by the original observation names.
    :rtype: dict[str, Device]
    """

    groups: dict[tuple[DeviceIdentity | str, bool, bool], Device] = {}
    forgotten = set(
        window.session.preferences.preferences.forgotten_device_rows
    )
    for name, device in window.model.devices.items():
        trusted = name in window.model.trusted
        switch = name in window.model.dead_man_switches
        if name in forgotten and not (device.connected or trusted or switch):
            continue
        key = (display_identity(device), trusted, switch)
        previous = groups.get(key)
        if previous is None or (
            device.connected,
            name in window.device_rows,
        ) > (previous.connected, previous.name in window.device_rows):
            groups[key] = device
    return {device.name: device for device in groups.values()}


def connected_device_count(window: SwiftGuardWindow) -> int:
    """
    Count connected presentation rows independently of search filters.

    :param window: Controller with authoritative observed inventory.
    :type window: SwiftGuardWindow
    :return: Number of connected device representatives.
    :rtype: int
    """

    return sum(
        device.connected for device in device_representatives(window).values()
    )


def restore_remembered_devices(window: SwiftGuardWindow) -> None:
    """
    Restore reconnected or protected rows after display selection.

    :param window: Current inventory and preference owner.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    writer = window.session.preferences
    saved = set(writer.preferences.forgotten_device_rows)
    forgotten = saved.difference(
        name
        for name, device in window.model.devices.items()
        if device.connected
        or name in window.model.trusted
        or name in window.model.dead_man_switches
    )
    if forgotten != saved:
        writer.edit(forgotten_device_rows=tuple(sorted(forgotten)))


def display_identity(device: Device) -> DeviceIdentity | str:
    """
    Ignore USB port and descriptive metadata in the device list only.

    :param device: Observed or synthetic inventory row.
    :type device: Device
    :return: Presentation grouping key, not an authorization identity.
    :rtype: DeviceIdentity or str
    """

    identity = device.identity
    if identity is None:
        return device.name
    if identity.sensor != "USB":
        return identity
    attributes = dict(identity.attributes)
    if not attributes.get("vendor_id") or not attributes.get("product_id"):
        return device.name
    return DeviceIdentity(
        "USB",
        tuple(
            (field, attributes[field])
            for field in ("vendor_id", "product_id", "serial_num")
            if field in attributes
        ),
    )


def _sync_inventory_controls(
    window: SwiftGuardWindow,
    devices: dict[str, Device],
) -> None:
    """
    Remove obsolete rows and offer cleanup only for eligible devices.

    :param window: Window owning the device rows and cleanup button.
    :param devices: Current device representatives by inventory key.
    :return: None.
    :rtype: None
    """

    for name in window.device_rows.keys() - devices.keys():
        row = window.device_rows.pop(name)
        window.trust_controls.pop(name)
        window.dead_man_controls.pop(name)
        if row.parentWidget() is not None:
            window.device_sections[bool(row.property("connectionState"))][
                2
            ].removeWidget(row)
        row.hide()
        row.deleteLater()
    window.forget_devices.setVisible(
        any(
            not device.connected
            and name not in window.model.trusted
            and name not in window.model.dead_man_switches
            for name, device in devices.items()
        )
    )


def _refresh_device_row(
    window: SwiftGuardWindow,
    name: str,
    device: Device,
    query: str,
) -> tuple[bool, bool]:
    """
    Create, place and filter a device row without changing its policy.

    :param window: Controller holding the device rows.
    :type window: SwiftGuardWindow
    :param name: Device inventory key.
    :type name: str
    :param device: Current representative device.
    :type device: Device
    :param query: Normalized search query.
    :type query: str
    :return: Visibility and whether the visible row should fade in.
    :rtype: tuple[bool, bool]
    """

    new_row = name not in window.device_rows
    if new_row:
        add_device_row(window, name, device)
    row = window.device_rows[name]
    changed = row.property("connectionState") != device.connected
    row.setProperty("connectionState", device.connected)
    section, _heading, layout = window.device_sections[device.connected]
    if row.parentWidget() is not section:
        previous = row.parentWidget()
        if previous is not None and row.isVisible() and motion_enabled():
            snapshot = FadingSnapshot(previous, row.grab())
            snapshot.move(row.pos())
        layout.addWidget(row)
    visible = (
        query
        in interface_text(
            f"{name} · {device.sensor} · {device.description}"
        ).casefold()
    )
    scope = window.device_scope.currentIndex()
    visible = visible and (scope == 0 or device.connected == (scope == 1))
    row.setVisible(visible)
    return visible, visible and (new_row or changed)


def add_device_row(
    window: SwiftGuardWindow,
    name: str,
    device: Device,
) -> None:
    """
    Create one themed row for initial or newly observed inventory.

    :param window: Controller owning the device page.
    :type window: SwiftGuardWindow
    :param name: Device identity used by session approvals.
    :type name: str
    :param device: Device details and current connection state.
    :type device: Device
    :return: None.
    :rtype: None
    """

    row = QFrame()
    row.setProperty("role", "deviceRow")
    row.setProperty("connectionState", device.connected)
    row.setMinimumHeight(62)
    line = horizontal(10)
    line.setContentsMargins(12, 6, 12, 6)
    row.setLayout(line)
    mark = caption("")
    mark.setFixedSize(22, 24)
    mark.setPixmap(
        icon_pixmap(
            {
                "USB": "usb",
                "Bluetooth": "bluetooth",
                QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi"): "wifi",
            }[device.sensor],
            "#697480",
            20,
            window.devicePixelRatioF(),
        )
    )
    line.addWidget(mark)
    identity = QVBoxLayout()
    identity.setSpacing(4)
    for text, size, bold, muted in (
        (interface_text(name), 12, True, False),
        (f"{device.sensor} · {device.description}", 10, False, True),
    ):
        label = caption(text, size, bold, muted, animated=True)
        label.setWordWrap(False)
        label.setProperty("elide", True)
        label.setProperty("motionTextFade", False)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setProperty("plainToolTip", True)
        label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        bind(label, "toolTip", text)
        bind(label, "accessibleDescription", text)
        identity.addWidget(label)
    line.addLayout(identity, 1)
    switch = action("", checkable=True, symbol="tether")
    bind(
        switch,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Dead-man switch for {device}"),
        device=name,
    )
    switch.toggled.connect(
        lambda checked, key=name: window.preferences.request_critical_change(
            lambda: window.model.set_dead_man_switch(key, checked),
            window.model.changed.emit,
        )
    )
    line.addWidget(switch)
    window.dead_man_controls[name] = switch
    control = action("", checkable=True)
    bind(
        control,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Approval for {device}"),
        device=name,
    )
    control.setFixedWidth(134)
    control.toggled.connect(
        lambda checked, key=name: window.preferences.request_critical_change(
            lambda: window.model.set_trusted(key, checked),
            window.model.changed.emit,
        )
    )
    line.addWidget(control)
    window.trust_controls[name] = control
    window.device_rows[name] = row
    window.device_sections[device.connected][2].addWidget(row)


def _refresh_device_controls(
    window: SwiftGuardWindow,
    name: str,
    device: Device,
) -> None:
    """
    Refresh one row's approval and dead-man controls.

    :param window: Controller holding the device controls and model.
    :type window: SwiftGuardWindow
    :param name: Device inventory key.
    :type name: str
    :param device: Current representative device.
    :type device: Device
    :return: None.
    :rtype: None
    """

    control = window.trust_controls[name]
    switch = window.dead_man_controls[name]
    enabled = name in window.model.dead_man_switches
    healthy = not bool(window.model.configuration_error)
    switch.setEnabled(healthy)
    control.setEnabled(healthy)
    for button, role in (
        (switch, None if enabled else "icon"),
        (control, "icon" if enabled else None),
    ):
        if button.property("role") != role:
            button.setProperty("role", role)
            button.style().unpolish(button)
            button.style().polish(button)
    with QSignalBlocker(switch):
        switch.setChecked(enabled)
    switch.setText(
        translate("swiftGuard", "Dead-man switch") if enabled else ""
    )
    animate_width(
        switch,
        switch.fontMetrics().horizontalAdvance(switch.text()) + 50
        if enabled
        else 32,
    )
    switch.setIcon(icon("tether", THEMES[window.theme].muted, 17))
    switch.setToolTip(
        translate(
            "swiftGuard",
            "Connecting is always allowed.\n"
            "Disconnecting triggers an alarm while protection\n"
            "and this sensor are active. Replaces approval.",
        )
    )
    switch.setAccessibleDescription(switch.toolTip())
    _refresh_approval(window, name, device, enabled)


def _refresh_approval(
    window: SwiftGuardWindow,
    name: str,
    device: Device,
    dead_man: bool,
) -> None:
    """
    Reflect approval without emitting a policy-change signal.

    :param window: Window owning the device controls.
    :param name: Device inventory key.
    :param device: Current representative device.
    :param dead_man: Whether the switch takes precedence over approval.
    :return: None.
    :rtype: None
    """

    control = window.trust_controls[name]
    trusted = name in window.model.trusted
    with QSignalBlocker(control):
        control.setChecked(trusted)
    control.setText(
        ""
        if dead_man
        else translate("swiftGuard", "Approved")
        if trusted
        else translate("swiftGuard", "+ Approve")
    )
    animate_width(
        control,
        32
        if dead_man
        else max(
            134, control.fontMetrics().horizontalAdvance(control.text()) + 32
        ),
    )
    control.setIcon(
        icon("check", THEMES[window.theme].muted, 17)
        if dead_man or trusted
        else QIcon()
    )
    connection = display(
        QT_TRANSLATE_NOOP("swiftGuard", "Connected")
        if device.connected
        else QT_TRANSLATE_NOOP("swiftGuard", "Disconnected")
    )
    approval = (
        translate(
            "swiftGuard",
            "Approve device and disable its dead-man switch",
        )
        if dead_man
        else translate("swiftGuard", "Approved, click to revoke")
        if trusted
        else translate("swiftGuard", "Not approved, click to approve")
    )
    control.setAccessibleDescription(f"{connection} · {approval}")
    control.setToolTip(control.accessibleDescription())


def animate_width(
    button: QPushButton,
    width: int,
) -> None:
    """
    Animate width without restarting unchanged refreshes.

    :param button: Device action whose width changes.
    :type button: QPushButton
    :param width: Final logical width.
    :type width: int
    :return: None.
    :rtype: None
    """

    animation = button.findChild(QVariantAnimation, "deviceActionWidth")
    if animation is None:
        animation = QVariantAnimation(button)
        animation.setObjectName("deviceActionWidth")
        animation.setDuration(180)
        animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        animation.valueChanged.connect(
            lambda value: button.setFixedWidth(round(value))
        )
        animation.setEndValue(width)
        button.setFixedWidth(width)
        return
    if not button.isVisible() or not motion_enabled():
        animation.stop()
        animation.setEndValue(width)
        button.setFixedWidth(width)
        return
    if animation.endValue() == width:
        return
    animation.stop()
    animation.setStartValue(button.width())
    animation.setEndValue(width)
    animation.start()
