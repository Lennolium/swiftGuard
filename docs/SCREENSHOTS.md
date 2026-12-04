# Screenshots

[Back to README](../README.md#screenshots)

English interface with synthetic devices and events. Images automatically
follow your light or dark theme.

## Protection overview

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="screenshots/01-overview-dark.png">
  <img src="screenshots/01-overview-light.png" alt="swiftGuard protection overview with demo data" width="960">
</picture>

Protection status, selected sensors and the configured response at a glance.

## Sensors

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="screenshots/02-sensors-dark.png">
  <img src="screenshots/02-sensors-light.png" alt="USB, Bluetooth, Wi-Fi and power monitoring" width="960">
</picture>

Choose which USB, Bluetooth, Wi-Fi and power changes to monitor.

## Devices and approvals

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="screenshots/03-devices-dark.png">
  <img src="screenshots/03-devices-light.png" alt="Approved demo devices and a USB dead-man switch" width="960">
</picture>

Manage approvals and use a USB device as a dead-man switch that triggers an
incident when disconnected.

## Incident countdown

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="screenshots/04-countdown-dark.png">
  <img src="screenshots/04-countdown-light.png" alt="Simulated incident with ten seconds remaining to defuse" width="960">
</picture>

A simulated incident with ten seconds remaining. Authentication to defuse is optional.

## Protection responses

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="screenshots/05-responses-dark.png">
  <img src="screenshots/05-responses-light.png" alt="Configurable protection responses and countdown" width="960">
</picture>

Configure the local response, countdown and optional email or file-shredding actions.

## Event history

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="screenshots/06-history-dark.png">
  <img src="screenshots/06-history-light.png" alt="Red alarm entry followed by a green incident-defused entry" width="960">
</picture>

The original alarm stays red; the newer green entry records its defusal.

## For developers

The images are generated from the editor's full-resolution exports. Run this
from the repository root:

```sh
src/swiftguard/.venv-python315/bin/python src/swiftguard/scripts/readme_screenshots.py /path/to/exports
```

Embedded app windows are captured at four times their logical resolution and
downsampled during composition instead of being enlarged from smaller captures.
