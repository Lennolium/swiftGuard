#!/usr/bin/env python3

"""
views/history.py: Event-history operations for the
coordinator.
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
from datetime import datetime
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QDateTime,
    QLocale,
    QPoint,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
)
from PySide6.QtGui import (
    QFont,
    QFontMetrics,
)
from PySide6.QtWidgets import (
    QListWidgetItem,
)

from core.protection.model import Event, Rule
from presentation.i18n import (
    QT_TRANSLATE_NOOP,
    compact_time,
    device_label,
    display,
    event_stamp,
    interface_text,
    plain_tooltip,
    translate,
)

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow


def matching_rows(window: SwiftGuardWindow) -> list[int]:
    """
    Return event indices matching the current search text and category.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: Matching model event indices in newest-first order.
    :rtype: list[int]
    """

    query = window.search.text().strip().casefold()
    scope = window.filter.currentData()
    matches = []
    for index in reversed(range(len(window.model.events))):
        event = window.model.events[index]
        if scope != "All" and event.sensor != scope:
            continue
        if query:
            text = window.event_search_text.get(event)
            if text is None:
                text = " ".join(
                    (
                        interface_text(event.title),
                        interface_text(event.detail),
                        interface_text(event.result),
                        " ".join(
                            f"{display(field)} {display(value)}"
                            for _, field, value in event.changes
                        ),
                    )
                ).casefold()
                window.event_search_text[event] = text
            if query not in text:
                continue
        matches.append(index)
    return matches


def load_more_events(
    window: SwiftGuardWindow,
    value: int,
) -> None:
    """
    Materialize another page when the user reaches the loaded history's
    end.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :param value: Current vertical scrollbar position.
    :type value: int
    :return: None.
    :rtype: None
    """

    bar = window.event_list.verticalScrollBar()
    if (
        window.boxes["events"].isVisible()
        and bar.maximum() > 0
        and value >= bar.maximum()
        and len(window.rows) < len(window.matching_rows())
    ):
        window.history_limit += 100
        window.refresh_events()


def event_key(event: Event) -> tuple[str, str | None, datetime] | int:
    """
    Identify an event consistently across model refreshes.

    :param event: Event whose stable key is required.
    :type event: Event
    :return: Category, device, and time for categorized events, or
        object identity for uncategorized events.
    :rtype: tuple[str, str | None, datetime] | int
    """

    return (
        (event.category, event.device, event.time)
        if event.category
        else id(event)
    )


def refresh_events(
    window: SwiftGuardWindow,
    *_: object,
) -> None:
    """
    Reconcile visible event rows, preserve scroll, and update selection.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :param _: Optional Qt signal arguments, which are ignored.
    :type _: tuple[object, ...]
    :return: None.
    :rtype: None
    """

    query_changed = prepare_history_refresh(window)
    if query_changed is None:
        return
    top_item = window.event_list.itemAt(QPoint(2, 1))
    top_event = top_item.data(Qt.ItemDataRole.UserRole) if top_item else None
    top_offset = (
        window.event_list.visualItemRect(top_item).top() if (top_item) else 0
    )
    matches = window.matching_rows()
    if not query_changed and window.selected in matches:
        window.history_limit = max(
            window.history_limit, matches.index(window.selected) + 1
        )
    window.rows = matches[: window.history_limit]
    if window.selected not in window.rows:
        window.selected = window.rows[0] if window.rows else -1
    reconcile_event_rows(window)
    window.count.setText(
        translate(
            "swiftGuard",
            "{visible} of %n event(s)",
            None,
            len(window.model.events),
        ).format(visible=len(matches))
    )
    window.empty_events.setVisible(not window.rows)
    window.resize_event_rows()
    restore_event_scroll(window, top_event, top_offset)
    window.update_selection()


def prepare_history_refresh(window: SwiftGuardWindow) -> bool | None:
    """
    Resolve cache hits and rebind expanded grouped events on changes.

    :param window: Window providing history state and controls.
    :type window: SwiftGuardWindow
    :return: Whether the query changed, or None for a cache hit.
    :rtype: bool or None
    """

    query_key = (window.search.text(), str(window.filter.currentData()))
    query_changed = query_key != window.history_query
    if query_changed:
        window.history_limit = 100
        window.history_query = query_key
    cache = (
        len(window.model.events),
        window.model.event_revision,
        window.search.text(),
        window.filter.currentText(),
        window.history_limit,
    )
    if cache == window.event_cache:
        row = (
            window.rows.index(window.selected)
            if (window.selected in window.rows)
            else -1
        )
        if window.event_list.currentRow() != row:
            with QSignalBlocker(window.event_list):
                window.event_list.setCurrentRow(row)
        window.update_selection()
        return None
    window.event_cache = cache
    current_events = set(window.model.events)
    window.event_search_text = {
        event: text
        for event, text in window.event_search_text.items()
        if event in current_events
    }
    rebind_expanded_event(window)
    return query_changed


def rebind_expanded_event(window: SwiftGuardWindow) -> None:
    """
    Keep an expanded group attached to its latest event snapshot.

    :param window: Window providing the expanded event and history.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    expanded = window.expanded_event
    if expanded is not None and expanded.category:
        window.expanded_event = next(
            (
                event
                for event in window.model.events
                if event_key(event) == event_key(expanded)
            ),
            expanded,
        )


def restore_event_scroll(
    window: SwiftGuardWindow,
    top_event: Event | None,
    top_offset: int,
) -> None:
    """
    Preserve the viewport position of a surviving top history event.

    :param window: Window providing the event list.
    :type window: SwiftGuardWindow
    :param top_event: Event previously visible at the top, if any.
    :type top_event: Event or None
    :param top_offset: Previous vertical offset in the viewport.
    :type top_offset: int
    :return: None.
    :rtype: None
    """

    if top_event is not None:
        for row in range(window.event_list.count()):
            item = window.event_list.item(row)
            if event_key(item.data(Qt.ItemDataRole.UserRole)) == event_key(
                top_event
            ):
                window.event_list.doItemsLayout()
                delta = (
                    window.event_list.visualItemRect(item).top() - top_offset
                )
                bar = window.event_list.verticalScrollBar()
                bar.setValue(bar.value() + delta)
                break


def reconcile_event_rows(window: SwiftGuardWindow) -> None:
    """
    Reuse and reorder items for the selected visible event indices.

    :param window: Window providing history rows and selection.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    with QSignalBlocker(window.event_list):
        wanted = {
            event_key(window.model.events[index]) for index in window.rows
        }
        existing: dict[
            tuple[str, str | None, datetime] | int, QListWidgetItem
        ] = {}
        for row in reversed(range(window.event_list.count())):
            existing_item = window.event_list.item(row)
            event = existing_item.data(Qt.ItemDataRole.UserRole)
            if event_key(event) not in wanted:
                window.event_list.takeItem(row)
            else:
                existing[event_key(event)] = existing_item
        for position, index in enumerate(window.rows):
            event = window.model.events[index]
            item = existing.get(event_key(event))
            if item is None:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, event)
                detail_hint = translate(
                    "swiftGuard", "Click to expand or collapse details below"
                )
                item.setToolTip(
                    plain_tooltip(
                        f"{interface_text(event.detail)}\n{detail_hint}"
                    )
                )
                item.setSizeHint(QSize(0, window.event_height(event)))
                window.event_list.insertItem(position, item)
            elif window.event_list.row(item) != position:
                window.event_list.takeItem(window.event_list.row(item))
                window.event_list.insertItem(position, item)
            item.setData(Qt.ItemDataRole.UserRole, event)
            stamp = event_stamp(
                event.time, event.end_time, window.languages.locale
            )
            item.setText(
                f"{stamp}   {interface_text(event.title)}\n"
                f"{interface_text(event.result)}"
            )
        window.event_list.setCurrentRow(
            window.rows.index(window.selected)
            if window.selected in window.rows
            else -1
        )


def select_row(
    window: SwiftGuardWindow,
    row: int,
) -> None:
    """
    Record a selected visible row and synchronize its timeline state.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :param row: Row index in the current event list.
    :type row: int
    :return: None.
    :rtype: None
    """

    if 0 <= row < len(window.rows):
        window.selected = window.rows[row]
        window.update_selection()


def select_timeline(
    window: SwiftGuardWindow,
    index: int,
) -> None:
    """
    Select a chronological event and reveal its row details.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :param index: Index into the chronologically ordered timeline.
    :type index: int
    :return: None.
    :rtype: None
    """

    matches = window.matching_rows()
    if 0 <= index < len(matches):
        window.selected = sorted(matches)[index]
        if window.selected not in window.rows:
            window.history_limit = max(
                window.history_limit, matches.index(window.selected) + 1
            )
            window.refresh_events()
        window.event_list.setCurrentRow(window.rows.index(window.selected))
        window.show_detail()
        window.event_list.reveal_index(window.event_list.currentIndex())
        window.position_event_action()


def update_selection(window: SwiftGuardWindow) -> None:
    """
    Synchronize the timeline, approval action, pointers, and row
    overlay.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    indices = sorted(window.matching_rows())
    window.timeline.set_events(
        [window.model.events[index] for index in indices],
        indices.index(window.selected) if window.selected in indices else -1,
    )
    event = window.expanded_event
    device = event.device if event else None
    if device is not None and device in window.model.devices:
        trusted = device in window.model.trusted
        window.event_device_name.setText(
            device_label(window.model.devices[device])
        )
        window.event_device_name.setToolTip(
            plain_tooltip(interface_text(device))
        )
        window.event_trust.setText(
            translate("swiftGuard", "Revoke approval")
            if trusted
            else translate("swiftGuard", "Approve device")
        )
        window.event_trust.setAccessibleName(
            f"{device_label(window.model.devices[device])}: "
            f"{window.event_trust.text()}"
        )
        window.event_trust.setToolTip(
            translate(
                "swiftGuard",
                "Changes approval for future connections. "
                "Defuse a running incident separately.",
            )
        )
    window.update_pointers()
    window.position_event_action()


def position_event_action(
    window: SwiftGuardWindow,
    *_: object,
) -> None:
    """
    Place the event's approval action over its visible expanded row.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :param _: Optional Qt scroll or layout signal arguments.
    :type _: tuple[object, ...]
    :return: None.
    :rtype: None
    """

    event = window.expanded_event
    if event is None or event.device not in window.model.devices:
        window.event_device_bar.hide()
        return
    for row in range(window.event_list.count()):
        item = window.event_list.item(row)
        if item.data(Qt.ItemDataRole.UserRole) is event:
            rect = window.event_list.visualItemRect(item)
            window.event_device_bar.setGeometry(
                rect.x() + 18,
                rect.bottom() - 47,
                max(0, rect.width() - 36),
                36,
            )
            window.event_device_bar.setVisible(
                window.event_list.viewport()
                .rect()
                .intersects(window.event_device_bar.geometry())
            )
            window.event_device_bar.raise_()
            return
    window.event_device_bar.hide()


def toggle_event_trust(window: SwiftGuardWindow) -> None:
    """
    Toggle approval for the device in the expanded event.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    event = window.expanded_event
    if event is None:
        return
    device = event.device
    if device is None or device not in window.model.devices:
        return
    for row, index in enumerate(window.rows):
        if (
            0 <= index < len(window.model.events)
            and window.model.events[index] is event
        ):
            window.event_list.setCurrentRow(row)
            window.select_row(row)
            break
    else:
        logging.getLogger(__name__).warning(
            "Event approval edit no longer applies to the selected device"
        )
        return
    trusted = device in window.model.trusted
    window.preferences.request_critical_change(
        lambda: _apply_event_trust(window, event, device, trusted),
        window.update_selection,
    )


def _apply_event_trust(
    window: SwiftGuardWindow,
    event: Event,
    device: str,
    trusted: bool,
) -> None:
    """
    Apply an authorized approval only to the original event and device.

    :param window: Window providing event and device state.
    :type window: SwiftGuardWindow
    :param event: Event selected when the change was requested.
    :type event: Event
    :param device: Device key selected for the approval change.
    :type device: str
    :param trusted: Approval state when the change was requested.
    :type trusted: bool
    :return: None.
    :rtype: None
    """

    if (
        window.expanded_event is not event
        or device not in window.model.devices
        or (device in window.model.trusted) != trusted
        or window.selected not in window.rows
        or not 0 <= window.selected < len(window.model.events)
        or window.model.events[window.selected] is not event
        or not any(
            window.model.events[index] is event
            for index in window.matching_rows()
        )
    ):
        logging.getLogger(__name__).warning(
            "Event approval edit no longer applies to the selected device"
        )
        window.update_selection()
        return
    window.changing_event_trust = True
    scroll = window.event_list.verticalScrollBar().value()
    try:
        window.model.set_trusted(device, not trusted)
    finally:
        window.changing_event_trust = False
    window.event_list.verticalScrollBar().setValue(scroll)


def event_details(
    window: SwiftGuardWindow,
    event: Event,
) -> str:
    """
    Format localized detail text for an event-history row.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :param event: Event whose snapshot and changes should be described.
    :type event: Event
    :return: Multiline localized detail text for the row.
    :rtype: str
    """

    locale = window.languages.locale
    timestamp = detail_stamp(event.time, locale)
    status = translate("swiftGuard", "Protection at the time: {state}").format(
        state=display(
            QT_TRANSLATE_NOOP("swiftGuard", "active")
            if event.armed
            else QT_TRANSLATE_NOOP("swiftGuard", "paused")
        )
    )
    if event.category:
        return categorized_event_details(window, event, timestamp, status)
    if (
        (event.device or event.sensor in window.model.sensors)
        and not event.title.startswith("Demo response:")
        and event.title
        not in (
            "Incident defused",
            "Local protection response",
            "Protection response",
            "Shredding response",
            "Live developer response",
            "Live developer shredding",
        )
    ):
        identity = usb_connection_identity(event)
        return (
            f"{timestamp} · {display(event.sensor)}\n"
            f"{interface_text(event.detail)}"
            f"{identity}\n{status}"
        )
    snapshot = response_snapshot(event.rule)
    return (
        f"{timestamp} · {display(event.sensor)}\n"
        f"{interface_text(event.detail)}\n"
        f"{status}{snapshot}"
    )


def usb_connection_identity(event: Event) -> str:
    """
    Show captured USB identifiers for an unapproved connection.

    :param event: Immutable event containing the observed device key.
    :type event: Event
    :return: Additional identifier line, or an empty string.
    :rtype: str
    """

    if (
        event.sensor != "USB"
        or event.title != "Device connected"
        or not event.detail.endswith(" · Not approved")
        or event.device is None
    ):
        return ""
    _, separator, identity = event.device.rpartition(" · ")
    if not separator:
        return ""
    identifiers, separator, _location = identity.rpartition(":")
    if not separator:
        return ""
    fields = identifiers.split(":", 2)
    if len(fields) != 3 or not fields[0] or not fields[1]:
        return ""
    vendor, product, serial = fields
    if vendor.lower().startswith("0x"):
        vendor = vendor[2:]
    if product.lower().startswith("0x"):
        product = product[2:]
    suffix = f" · S/N: {serial}" if serial else ""
    return f"\nVID: {vendor} · PID: {product}{suffix}"


def categorized_event_details(
    window: SwiftGuardWindow,
    event: Event,
    timestamp: str,
    status: str,
) -> str:
    """
    Format change history and the optional approval device heading.

    :param window: Window providing the locale and known devices.
    :type window: SwiftGuardWindow
    :param event: Categorized history event.
    :type event: Event
    :param timestamp: Event timestamp used when no changes exist.
    :type timestamp: str
    :param status: Localized protection state.
    :type status: str
    :return: Localized categorized history.
    :rtype: str
    """

    locale = window.languages.locale
    history = "\n".join(
        f"{detail_stamp(time, locale)}  {display(field)}: {display(value)}"
        for time, field, value in event.changes
    )
    history = history or timestamp
    if event.category == "approvals":
        if event.device is None:
            raise ValueError("Approval event has no device")
        label = (
            device_label(window.model.devices[event.device])
            if event.device in window.model.devices
            else interface_text(event.device)
        )
        return f"{label} · {display(event.sensor)}\n{status}\n\n{history}"
    return history


def response_snapshot(rule: Rule | None) -> str:
    """
    Format the captured response settings for an incident event.

    :param rule: Response settings captured at the event, if available.
    :type rule: Rule or None
    :return: Localized response summary.
    :rtype: str
    """

    if rule:
        duration = (
            translate("swiftGuard", "Instant response")
            if rule.grace_seconds == 0
            else translate("swiftGuard", "{seconds} s to defuse").format(
                seconds=rule.grace_seconds
            )
        )
        email = display(
            QT_TRANSLATE_NOOP("swiftGuard", "Email enabled")
            if rule.email
            else QT_TRANSLATE_NOOP("swiftGuard", "Email off")
        )
        webcam = (
            f" · {display(QT_TRANSLATE_NOOP('swiftGuard', 'Webcam photo'))}"
            if rule.email and rule.webcam
            else ""
        )
        return f" · {display(rule.action)}\n{duration} · {email}{webcam}"
    return display(QT_TRANSLATE_NOOP("swiftGuard", "No response snapshot"))


def detail_stamp(
    time: datetime,
    locale: QLocale,
) -> str:
    """
    Format a complete timestamp for expanded history details.

    :param time: Event or edit timestamp.
    :type time: datetime
    :param locale: Locale used to present the timestamp.
    :type locale: QLocale
    :return: Localized date and time.
    :rtype: str
    """

    moment = QDateTime(time)
    date = locale.toString(moment.date(), QLocale.FormatType.ShortFormat)
    return f"{date} · {compact_time(moment, locale)}"


def event_height(
    window: SwiftGuardWindow,
    event: Event,
) -> int:
    """
    Calculate the list-row height needed for this event's details.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :param event: Event represented by the row.
    :type event: Event
    :return: Row height in logical pixels.
    :rtype: int
    """

    if event is not window.expanded_event:
        return 70
    font = QFont(window.event_list.font())
    font.setPixelSize(12)
    text_height = (
        QFontMetrics(font)
        .boundingRect(
            QRect(
                0, 0, max(180, window.event_list.viewport().width() - 36), 2000
            ),
            Qt.TextFlag.TextWordWrap,
            window.event_details(event),
        )
        .height()
    )
    return (
        96 + text_height + (46 if event.device in window.model.devices else 0)
    )


def resize_event_rows(window: SwiftGuardWindow) -> None:
    """
    Resize event rows to their content while preserving scroll position.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    top_item = window.event_list.itemAt(QPoint(2, 1))
    top = window.event_list.visualItemRect(top_item).top() if top_item else 0
    bar = window.event_list.verticalScrollBar()
    scroll = bar.value()
    for row in range(window.event_list.count()):
        item = window.event_list.item(row)
        event: Event = item.data(Qt.ItemDataRole.UserRole)
        item.setSizeHint(QSize(0, window.event_height(event)))
        details = (
            window.event_details(event)
            if event is window.expanded_event
            else translate("swiftGuard", "Details collapsed")
        )
        item.setData(
            Qt.ItemDataRole.AccessibleTextRole,
            f"{interface_text(event.title)} · "
            f"{interface_text(event.result)}\n{details}",
        )
    window.event_list.doItemsLayout()
    delta = (
        window.event_list.visualItemRect(top_item).top() - top
        if (top_item)
        else 0
    )
    bar.setValue(scroll + delta)
    window.position_event_action()


def show_detail(
    window: SwiftGuardWindow,
    toggle: bool = False,
) -> None:
    """
    Expand or collapse the selected event and show the history panel.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :param toggle: If true, collapse the row when it is already
        expanded.
    :type toggle: bool
    :return: None.
    :rtype: None
    """

    if window.selected < 0:
        return
    event = window.model.events[window.selected]
    window.expanded_event = (
        None if (toggle and window.expanded_event is event) else event
    )
    if not window.boxes["events"].isVisible():
        window.reveal_box("events")
    window.resize_event_rows()
    window.update_selection()
    window.event_list.viewport().update()


def follow_latest(window: SwiftGuardWindow) -> None:
    """
    Select the newest matching event unless the user is browsing
    history.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    if window.changing_event_trust or window.boxes["events"].isVisible():
        return
    latest = len(window.model.events) - 1
    if latest in window.matching_rows():
        window.selected = latest
        window.refresh_events()
