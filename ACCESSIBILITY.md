# Accessibility

swiftGuard is a macOS menu bar app built with Python and PySide6. This
document covers accessibility in the app and how to report barriers in the
app or its documentation.

## Using the app

The app exposes control names, descriptions and values through Qt's
accessibility interfaces. This includes the response-delay ring, event
timeline and countdown. These interfaces are intended for macOS assistive
technology such as VoiceOver.

Keyboard focus indicators are available on interactive controls.
Command-comma opens Settings when the swiftGuard window is visible and the
app is active. The response delay also accepts direct numeric entry, so
dragging the ring is not required.

The High contrast appearance is available in Settings and follows the
macOS light or dark color scheme. On first setup, swiftGuard selects it
when macOS Increase Contrast is enabled. It doesn't override an existing
appearance choice. Optional visual transitions respect macOS Reduce Motion
without changing monitoring or response timing. The helper and protection
indicator animations are decorative; their labels convey the current status
even when motion is disabled. Sensor switch, activation and status transitions
are decorative and follow the confirmed state. Sensor failures are displayed
immediately.

The interface and accessible labels are available in English and German.

## Limits and verification

swiftGuard has custom-painted controls and compact windows. Automated tests
check accessible values, focus styling, selected contrast ratios and some
larger-font layouts. They don't establish that every task works with
VoiceOver or every macOS accessibility setting.

There is no published end-to-end VoiceOver evaluation or claim of WCAG
conformance. Full support for system text-size changes across the interface
has not been verified. Please report clipped text, missing announcements
or controls that you can't reach or operate.

## Report a barrier

Use the [issue form](https://github.com/Lennolium/swiftGuard/issues/new?template=general-issue.yml)
and mention accessibility in the title. You can also email
[swiftguard@lennolium.dev](mailto:swiftguard@lennolium.dev) if the form is
itself a barrier or you prefer a private report.

Describe the task you were trying to complete, what stopped you and any
workaround you found. App version, macOS version, interface language and
assistive technology settings help reproduce the problem. Screenshots and
recordings are optional. You don't need to disclose a disability or diagnosis.

Remove device identifiers, private paths and other personal information
from attachments. Report security vulnerabilities privately using the
[security policy](.github/SECURITY.md).

Lennart Haack maintains this document and reviews accessibility reports.
Reports that block setup, reading protection status or operating protection
controls take priority over cosmetic issues. Confirmed barriers and available
workarounds are tracked in the relevant issue.

## Contributing

For UI changes, check keyboard navigation and visible focus. Use VoiceOver
to check the names, roles, values and state changes of affected controls.
Check both light and dark appearances, High contrast and Reduce Motion.
Describe what you tested and anything you couldn't verify in the pull request.

Use the isolated fixtures described in the
[contribution guide](.github/CONTRIBUTING.md#development-and-testing).
Don't test destructive responses on real files or weaken authentication to
work around an accessibility problem.

For documentation, use descriptive links, ordered headings and useful image
descriptions. Explain complex diagrams in nearby text. Update this document
when a change affects the behavior or limitations described above.
