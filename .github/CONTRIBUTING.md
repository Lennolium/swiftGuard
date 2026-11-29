# Contributing

Bug reports, feature proposals, translations, documentation and code
contributions are welcome. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md)
and search existing issues or discussions before opening a new one.

## Before you begin

Read the [project overview](../README.md), the relevant
[development documentation](../docs/reference/DEVELOPMENT-REFERENCE.md), and, for
security-sensitive changes, the [whitepaper](../WHITEPAPER.md) and
[helper documentation](../src/swiftguardhelper/README.md).

Report vulnerabilities privately as described in the
[security policy](SECURITY.md). Do not publish credentials, device identifiers,
personal paths or unredacted logs in issues or pull requests.

## Development and testing

The app and helper require the sibling `src/swiftguard/` and
`src/swiftguardhelper/` directories. See
[source setup](../src/swiftguard/README.md#develop-from-source)
and [helper tests](../src/swiftguardhelper/README.md).

Normal and `--dev` app launches monitor real hardware; neither is an isolated
preview. Use mocked tests and fixture windows, and do not install a helper,
trigger protection responses, access the camera, send mail or modify login
items or Keychain without explicit permission.

From `src/swiftguard/`, install the development requirements and run the relevant
isolated tests. For example:

```bash
.venv-python315/bin/python -m pip install -r requirements-dev.txt
QT_QPA_PLATFORM=offscreen SWIFTGUARD_LIVE_HELPER=0 \
  .venv-python315/bin/python -B -m unittest discover -s tests -t . -q
.venv-python315/bin/python -B -m ruff check --no-fix core presentation development scripts tests main.py ui.py resources/__init__.py
.venv-python315/bin/python -B -m ruff format --check core presentation development scripts tests main.py ui.py resources/__init__.py
.venv-python315/bin/python -B -m mypy --no-incremental
```

In `src/swiftguardhelper/`, `cargo test --locked` runs the Rust test suite. See
the helper README for prerequisites and opt-in checks. Do not run tests as root.
The [translation guide](../docs/reference/DEVELOPMENT-REFERENCE.md#translation-contributions)
explains Qt catalogs and resource rebuilding.

## Pull requests

Explain the change and its motivation, link related issues, describe the tests
you ran, and update relevant documentation. For changes to monitoring,
authentication, helper communication or destructive responses, explain the
security implications and preserve simulation and fail-closed boundaries.

## Legal notice

When contributing to this project, you must agree that you have authored 100%
of the content, that you have the necessary rights to the content and that the
content you contribute may be provided under the project license.
