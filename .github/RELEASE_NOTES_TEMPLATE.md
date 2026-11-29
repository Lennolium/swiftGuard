## What's new

- Summarize user-facing changes and credit contributors where appropriate.

## Fixes and compatibility

- Describe fixes, known issues and any changes to supported macOS versions.
- Call out changes to permissions, configuration, helper protocol or behavior.

## Installation and verification

Choose the PKG for your Mac's architecture and follow the
[installation and verification instructions](https://github.com/Lennolium/swiftGuard/blob/main/INSTALL.md).
Publish both PKGs with one signed `SHA256SUMS` and `SHA256SUMS.asc`.
Authenticate the GPG signing key independently before verifying a download.

State the actual release's signing and notarization status. The current build
produces an unsigned PKG with self-signed contents; it is not notarized.
Installation requires administrator approval and macOS may block the package.

## Security and limitations

Describe relevant security changes and limitations. Do not claim that a
configured or submitted response was executed without confirmation.
Report vulnerabilities privately using the
[security policy](https://github.com/Lennolium/swiftGuard/blob/main/.github/SECURITY.md).

**Full changelog:** Add a link to the comparison for this release.
