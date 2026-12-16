# Acknowledgements and third-party licenses

## Community

Thank you to everyone who has contributed to swiftGuard, gave feedback,
opened an issue or discussion, or taken part in one:

[@aleksandr-vin](https://github.com/aleksandr-vin),
[@ArnelK](https://github.com/ArnelK),
[@Bubba8291](https://github.com/Bubba8291),
[@crimsonpython24](https://github.com/crimsonpython24),
[@driftcowl](https://github.com/driftcowl),
[@DuckyScript](https://github.com/DuckyScript),
[@fh314](https://github.com/fh314),
[@leander-hass](https://github.com/leander-hass),
[@maltfield](https://github.com/maltfield),
[@NestaNat](https://github.com/NestaNat),
[@ortiz3m](https://github.com/ortiz3m),
[@pascal-kuschkowitz](https://github.com/pascal-kuschkowitz),
[@pmcarrion](https://github.com/pmcarrion),
[@sealvessel](https://github.com/sealvessel),
[@snw7](https://github.com/snw7),
[@vordenken](https://github.com/vordenken), and
[@wd-creator](https://github.com/wd-creator).

## License notice

swiftGuard is free software under **GNU GPL-3.0-only**. The complete
application license is in [`LICENSE`](LICENSE). The sibling
`swiftguardhelper` Cargo package also declares `GPL-3.0-only` in its
`Cargo.toml`.

This file is the project's consolidated **third-party acknowledgements and
license notice** for source-code publication and for the free redistribution
of the macOS application and its packaged artifacts (including `.app`, `.pkg`
and related GitHub Release files).

The release inventory was checked on 2026-12-07 against both packages in the
swiftGuard 1.0.0 draft, build 2026.40, produced by
[release workflow run 47691680540](https://github.com/Lennolium/swiftGuard/actions/runs/47691680540)
from commit `bfe30aaff8bc425a20e6d8dcf904033edcaf92a7`. Both downloaded packages
matched the release's `SHA256SUMS`. Their payloads, native library dependencies
and embedded version strings were inspected without running the application.
Python distribution versions below come from the corresponding build logs;
installed distributions are distinguished from observed native payloads.
Cargo versions come from `src/swiftguardhelper/Cargo.lock` at that commit.
These are release snapshots, not immutable Python dependency pins.

The production builder copies this file and `LICENSE` into the app's
`Contents/Resources` before signing. Verbatim third-party license and
attribution files are in `Contents/Resources/ThirdParty/Notices`.
This includes installed Python distribution notices and the helper's locked
macOS Cargo graph, conservatively including build/test dependencies.
Copyright and license comments embedded in Python, FFmpeg and SQLite cipher
C source are retained as separate notice files without implementation code.
Versioned Qt, PySide, FFmpeg, Python and SQLite cipher source archives are
provided separately as `third-party-sources.tar.gz` on the
[same release page](https://github.com/Lennolium/swiftGuard/releases/tag/v1.0.0);
they are not included in the app or installer. The source download includes
upstream URLs, SHA-256 hashes, Qt provisioning recipes and per-architecture
build information. This conservative collection does not assert that every
listed component was built into the app or independently establish exact
wheel source revisions and downstream patches. Components added by a later
build require their own notices and applicable sources.
If a build omits a component, its notice need not be shipped solely
because that component exists in the development environment.

The About screen embeds this file as a Qt resource. This document is a license
and attribution notice, not legal advice. It does not grant rights beyond the
licenses stated below and does not replace the license terms of any component.

## Application resources

The resource collection in `src/swiftguard/resources/resources.qrc` embeds
swiftGuard's SVG icons, branding templates, grain image, stylesheets, translations and mail
templates. No separate third-party artwork or font files were found in the
resource tree; there are no bundled `.ttf`, `.otf` or web-font files. These
project resources are part of swiftGuard and are covered by the project
license unless a file says otherwise. Text rendering uses system/Qt fonts,
which are supplied by the operating system or Qt and are not separate
swiftGuard font assets.

## Python application dependencies

The following are direct runtime requirements from
`src/swiftguard/requirements.txt`. Versions are those installed in the ARM and
Intel release build environments; both used the same versions except for
`cryptography`.

| Distribution | Installed version | License identifier | Upstream |
| --- | --- | --- | --- |
| PySide6 | 6.12.1 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | [Qt for Python](https://doc.qt.io/qtforpython-6/) |
| cryptography | 51.0.1 (ARM), 48.0.1 (Intel) | `Apache-2.0 OR BSD-3-Clause` | [PyCA cryptography](https://github.com/pyca/cryptography) |
| email-validator | 2.4.0 | Unlicense | [email-validator](https://github.com/JoshData/python-email-validator) |
| keyring | 25.7.0 | MIT | [keyring](https://github.com/jaraco/keyring) |
| apsw-sqlite3mc | 3.54.1.0 | APSW license (zlib-style, with an any-OSI alternative); separately licensed SQLite and Multiple Ciphers code | [apsw-sqlite3mc](https://github.com/utelle/apsw-sqlite3mc) |
| pyobjc-framework-Cocoa | 13.1 | MIT | [PyObjC](https://github.com/ronaldoussoren/pyobjc) |
| pyobjc-framework-LocalAuthentication | 13.1 | MIT | [PyObjC](https://github.com/ronaldoussoren/pyobjc) |
| pyobjc-framework-Security | 13.1 | MIT | [PyObjC](https://github.com/ronaldoussoren/pyobjc) |

Installed Python runtime dependencies pulled in by those requirements:

| Distribution | Installed version | License identifier | Dependency / upstream |
| --- | --- | --- | --- |
| PySide6_Addons | 6.12.1 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | PySide6 requirement; [Qt for Python](https://doc.qt.io/qtforpython-6/) |
| PySide6_Essentials | 6.12.1 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | PySide6 requirement; [Qt for Python](https://doc.qt.io/qtforpython-6/) |
| PySide6_Pdf | 6.12.1.140 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | Installed; native QtPdf is bundled through the PDF image plugin |
| PySide6_WebEngine | 6.12.1.140 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | Installed, but no QtWebEngine library or process was found in either release payload |
| shiboken6 | 6.12.1 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | PySide6 binding runtime; [Qt for Python](https://doc.qt.io/qtforpython-6/) |
| cffi | 2.1.1 | `MIT-0` | cryptography; [cffi](https://github.com/python-cffi/cffi) |
| pycparser | 3.12 | `BSD-3-Clause` | cffi; [pycparser](https://github.com/eliben/pycparser) |
| dnspython | 2.9.2 | `ISC` | email-validator; [dnspython](https://github.com/rthalley/dnspython) |
| idna | 3.21 | `BSD-3-Clause` | email-validator; [idna](https://github.com/kjd/idna) |
| jaraco.classes | 3.4.0 | MIT | keyring; [jaraco.classes](https://github.com/jaraco/jaraco.classes) |
| jaraco.context | 6.1.2 | MIT | keyring; [jaraco.context](https://github.com/jaraco/jaraco.context) |
| jaraco.functools | 4.6.0 | MIT | keyring; [jaraco.functools](https://github.com/jaraco/jaraco.functools) |
| more-itertools | 11.2.1 | MIT | jaraco dependencies; [more-itertools](https://github.com/more-itertools/more-itertools) |
| pyobjc-core | 13.1 | MIT | PyObjC framework bridges; [PyObjC](https://github.com/ronaldoussoren/pyobjc) |

PySide6's installed distribution metadata gives the same three-way license
expression for PySide6, its Essentials/Addons/Pdf/WebEngine distributions and
shiboken6:

`LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`

This is an **alternative**, not three simultaneous licenses. For this GPL-3.0
project, the GPL-3.0 option is compatible with the application's GPL-3.0-only
license where that option applies to the shipped Qt/PySide component. Qt's
official licensing documentation confirms that Qt's open-source licensing
includes GPLv3 and LGPLv3 options and that Qt also contains separately
licensed third-party code.

For redistribution, only the Qt third-party components actually shipped in the
application need to be acknowledged. Qt 6.12.1 provides an official
third-party-code list and SBOM information:

- [Qt 6.12 licensing](https://doc.qt.io/qt-6.12/licensing.html)
- [Qt 6.12 third-party code](https://doc.qt.io/qt-6/licenses-used-in-qt.html)
- [Qt 6.12 SBOM information](https://doc.qt.io/qt-6/licensing.html)
- [Qt for Python licensing](https://doc.qt.io/qtforpython-6/licenses.html)

### Qt libraries and plugins observed in both packages

Both payloads contain QtCore, QtGui, QtWidgets, QtNetwork, QtSvg,
QtMultimedia, QtConcurrent, QtDBus and QtPdf, plus PySide6 and shiboken6
binding libraries. The plugin groups are `iconengines`, `imageformats`,
`multimedia`, `platforms`, `styles` and `tls`. These include JPEG, TIFF, WebP,
SVG and PDF image plugins, Darwin and FFmpeg multimedia backends, and
OpenSSL and Secure Transport TLS backends.

swiftGuard does not import QtPdf or QtWebEngine Python modules. Nevertheless,
`imageformats/libqpdf.dylib` depends on QtPdf, so QtPdf is present in both
packages. Absence of a Python import is not evidence that a native dependency
is absent. No QtWebEngine library or QtWebEngineProcess was found; this does
not exclude Chromium-derived code within QtPdf.

The current builder excludes the PDF image plugin specifically, while keeping
the other image plugins, and rejects a bundle that still contains that plugin
or QtPdf (including a bare library or framework). The inventory above
describes the earlier draft packages;
the exclusion must be verified against newly built artifacts.

Qt's upstream notices for the shipped module groups are:

| Module group | Upstream component notices |
| --- | --- |
| QtCore | [QtCore third-party code](https://doc.qt.io/qt-6/licenses-used-in-qt.html#qt-core), including PCRE2, double-conversion, Unicode data and platform support code |
| QtGui and platform plugins | [QtGui third-party code](https://doc.qt.io/qt-6/licenses-used-in-qt.html#qt-gui), including rasterization, text shaping, image codecs and Cocoa support |
| QtMultimedia | [QtMultimedia third-party code](https://doc.qt.io/qt-6/licenses-used-in-qt.html#qt-multimedia), including FFmpeg and its separately licensed code |
| QtPdf | [QtPdf third-party code](https://doc.qt.io/qt-6/licenses-used-in-qt.html#qt-pdf), including PDFium, Chromium project code, Abseil, FreeType, fast_float, ICU, libjpeg-turbo, libpng and zlib |

These module lists cover multiple platforms and build configurations; they
are not proof that every listed upstream component is compiled into these
macOS binaries. The separate source download includes the QtBase,
QtImageFormats, QtMultimedia, QtSvg and PySide 6.12.1 source archives.
The app retains their license and attribution files and the original files
referenced by their attribution metadata.
QtPdf is excluded from new builds, subject to artifact verification.
These files are not proof that Qt's build configuration or patches exactly
match the wheel binaries; verify that provenance and any additional applicable
notices before publishing.

Because this project distributes a GPL-3.0-only application, the project's
`LICENSE` supplies the GPLv3 license for the project and for Qt components
for which the GPLv3 option is selected. Do not relabel a Qt component as GPLv3
if the actual shipped component is licensed only under another license.

### Cryptography and OpenSSL

The release build logs identify `cryptography` 51.0.1 (ARM) and 48.0.1
(Intel). The bundled `cryptography/hazmat/bindings/_rust.so` binaries contain
OpenSSL version strings for 4.1.1 and 4.0.1 respectively. This inspection did
not execute their backend functions. PyCA's distribution supplies its
Apache-2.0 and BSD-3-Clause license texts below. OpenSSL 3 and 4 are
licensed under Apache-2.0; its upstream project is
[OpenSSL](https://www.openssl.org/). Verify the actual backend and notices
for each build, as other permitted dependency versions can differ.

Both payloads also contain separate `libssl.3.dylib` and `libcrypto.3.dylib`
from the Python interpreter distribution. Their embedded OpenSSL version is
3.5.9, independent of cryptography's statically linked OpenSSL. These are
redistributed libraries, not macOS system frameworks.

#### OpenSSL 3 and 4 — Apache License 2.0

OpenSSL 3 and 4 are licensed under the Apache License 2.0. The OpenSSL source
distribution contains the authoritative copyright notices for the individual
source files. The principal attribution for the release is:

```text
Copyright (c) 1998-2026 The OpenSSL Project Authors.
Copyright (c) 1995-1998 Eric A. Young, Tim J. Hudson.
All rights reserved.

Licensed under the Apache License 2.0 (the "License"). You may not use
this file except in compliance with the License. You may obtain a copy
of the License in the OpenSSL source distribution or at:

https://www.openssl.org/source/license.html
```

The complete Apache License 2.0 text reproduced below under
`### Cryptography — Apache-2.0 and BSD-3-Clause` applies to OpenSSL 3 and 4.
Individual OpenSSL source files may carry additional contributor attributions;
those notices remain part of the OpenSSL source distribution and are not
replaced by this summary.

### APSW, SQLite and SQLite3 Multiple Ciphers

Both payloads contain `apsw/__init__.so` from `apsw-sqlite3mc` 3.54.1.0.
Its embedded version string identifies SQLite3 Multiple Ciphers 2.7.1.
APSW is by Roger Binns; the complete installed APSW notice is reproduced
below. SQLite is [public domain](https://sqlite.org/copyright.html).
SQLite3 Multiple Ciphers is by Ulrich Telle and is
[MIT licensed](https://github.com/utelle/SQLite3MultipleCiphers/blob/v2.7.1/LICENSE);
its MIT notice is reproduced below.

SQLite3 Multiple Ciphers incorporates additional cryptographic and supporting
code with its own notices. The project's MIT license does not replace those
component-specific terms in the
[versioned source tree](https://github.com/utelle/SQLite3MultipleCiphers/tree/v2.7.1).

### FFmpeg

Both payloads contain FFmpeg 9.0.2 libraries: `libavcodec.63.dylib`,
`libavformat.63.dylib`, `libavutil.61.dylib`, `libswresample.7.dylib` and
`libswscale.10.dylib`, loaded by QtMultimedia's FFmpeg backend.
The binaries identify their license as **LGPL version 2.1 or later**.
Their recorded configure options do not enable GPL or nonfree components.

Qt's [FFmpeg 9.0.2 notice](https://doc.qt.io/qt-6/qtmultimedia-attribution-ffmpeg.html)
attributes FFmpeg to:

```text
Copyright (c) 2000-2023 the FFmpeg developers
```

That notice includes the full LGPL 2.1 text and identifies additional
BSD, ISC, MIT and MPL-2.0 code within FFmpeg. Qt also lists separate
Boost, libjpeg and zlib notices for its FFmpeg sources. Redistribution must
retain the applicable notices and satisfy the source/relinking requirements
of the selected license. The separate release source download includes the
original
[FFmpeg 9.0.2 source](https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.gz)
and the versioned Qt supermodule archive containing
[provisioning scripts](https://code.qt.io/cgit/qt/qt5.git/tree/coin/provisioning?h=v6.12.1).
Qt's FFmpeg provisioning utility specifies the same source archive SHA-1
(`40c70cddcdc2e32b1b0fad2c85915c9145532452`); its macOS recipe and
configuration resemble the options embedded in the inspected draft binaries.
This does not independently establish that those recipes, sources and patches
are the complete corresponding source of the wheel binaries.

### Zstandard

Both payloads contain `libzstd.1.dylib` from the Python distribution.
Its Mach-O library version is 1.5.7. Zstandard is by Meta Platforms, Inc.
and affiliates, under `BSD-3-Clause OR GPL-2.0-only`; the BSD alternative
is used here. The complete
[Zstandard 1.5.7 BSD notice](https://github.com/facebook/zstd/blob/v1.5.7/LICENSE)
is reproduced below. The `zstandard` Python package installed as a build-tool
dependency is distinct from this native library.

### Nuitka compiled runtime

Nuitka 4.4.1 compiled the Python application. No standalone Nuitka compiler
is distributed with it. The installed Nuitka C runtime headers and support
code carry AGPLv3 notices with the **Nuitka Runtime Library Exception,
Version 1.0**. This exception permits compilation output incorporating
independent modules to be conveyed under other terms; it does not relicense
the compiler itself. The exception text is reproduced below.

## Development-only Python dependencies

These come from `requirements-dev.txt` or their transitive dependencies. They
are tools for development, analysis and tests, not runtime requirements of
swiftGuard:

| Distribution | Installed version | License identifier | Upstream / note |
| --- | --- | --- | --- |
| mypy | 2.4.1 | MIT | [mypy](https://github.com/python/mypy); wheel also includes typeshed, Apache-2.0 |
| ruff | 0.17.6 | MIT | [Ruff](https://github.com/astral-sh/ruff); wheel includes its Rust-crate MIT notice |
| coverage | 7.18.0 | Apache-2.0 | [coverage.py](https://github.com/nedbat/coveragepy); wheel includes `NOTICE.txt` |
| ast_serialize | 0.13.1 | MIT | mypy dependency; [ast_serialize](https://github.com/mypyc/ast_serialize) |
| librt | 0.17.0 | MIT | mypy dependency; [mypyc runtime](https://github.com/mypyc/librt) |
| mypy_extensions | 1.2.0 | MIT | mypy dependency; [mypy_extensions](https://github.com/python/mypy_extensions) |
| pathspec | 1.1.1 | MPL-2.0 | mypy dependency; [python-path-specification](https://github.com/cpburnz/python-path-specification) |
| typing_extensions | 4.16.0 | PSF-2.0 | mypy dependency; [typing_extensions](https://github.com/python/typing_extensions) |

The versions above are the release builders' development-tool snapshot. Their
license files/notices are in their installed distribution metadata; they are
not represented as bundled runtime dependencies. `pip` is present as the
environment's installer, not declared by either project requirements file,
so it is not included in the dependency inventory.

## Rust helper dependencies

`src/swiftguardhelper/Cargo.toml` identifies `libc`, `rustix`, `serde`, `serde_json`,
`signal-hook`, `sha2` and `thiserror` as normal dependencies, and `tempfile`
as a development-only dependency. The versions below are from that sibling's
`Cargo.lock`; crate provenance is the [crates.io registry](https://crates.io/).
The direct helper is `swiftguardhelper 1.0.0`, licensed `GPL-3.0-only`.

### macOS helper dependency graph

The helper's macOS graph includes normal dependencies and proc-macro/build
crates. The license identifiers are from locally cached crate manifests.
Links identify each upstream crate:

| License identifier | Locked crates |
| --- | --- |
| `MIT OR Apache-2.0` | [libc 0.2.191](https://crates.io/crates/libc), [serde 1.0.229](https://crates.io/crates/serde), [serde_core 1.0.229](https://crates.io/crates/serde_core), [serde_json 1.0.154](https://crates.io/crates/serde_json), [sha2 0.10.9](https://crates.io/crates/sha2), [cfg-if 1.0.5](https://crates.io/crates/cfg-if), [cpufeatures 0.2.17](https://crates.io/crates/cpufeatures), [crypto-common 0.1.7](https://crates.io/crates/crypto-common), [digest 0.10.7](https://crates.io/crates/digest), [block-buffer 0.10.4](https://crates.io/crates/block-buffer), [itoa 1.0.19](https://crates.io/crates/itoa), [errno 0.3.15](https://crates.io/crates/errno), [signal-hook-registry 1.4.8](https://crates.io/crates/signal-hook-registry), [thiserror 2.0.21](https://crates.io/crates/thiserror), [thiserror-impl 2.0.21](https://crates.io/crates/thiserror-impl), [proc-macro2 1.0.107](https://crates.io/crates/proc-macro2), [quote 1.0.47](https://crates.io/crates/quote), [syn 3.0.10](https://crates.io/crates/syn), [typenum 1.20.1](https://crates.io/crates/typenum), [version_check 0.9.5](https://crates.io/crates/version_check) |
| `MIT` | [generic-array 0.14.7](https://crates.io/crates/generic-array), [zmij 1.0.23](https://crates.io/crates/zmij) |
| `Unlicense OR MIT` | [memchr 2.8.3](https://crates.io/crates/memchr) |
| `Apache-2.0 OR MIT` | [signal-hook 0.3.18](https://crates.io/crates/signal-hook) |
| `MIT OR Apache-2.0` | [bitflags 2.13.2](https://crates.io/crates/bitflags) |
| `Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT` | [rustix 1.1.6](https://crates.io/crates/rustix) |
| `(MIT OR Apache-2.0) AND Unicode-3.0` | [unicode-ident 1.0.27](https://crates.io/crates/unicode-ident) |

`serde_derive`, `thiserror-impl`, `proc-macro2`, `quote`, `syn`,
`unicode-ident` and `version_check` participate in macro/build-time work;
they are not all runtime libraries in the resulting helper. Rust crate
licenses commonly offer an MIT alternative to Apache-2.0; where an alternative
is used, retain the notices required by that crate's selected license.
`unicode-ident` additionally declares Unicode-3.0.

### Helper tests and non-macOS targets

Cargo.lock also records `tempfile 3.27.0` (`MIT OR Apache-2.0`) for helper
tests, with `fastrand 2.5.0`, `getrandom 0.4.3`,
`once_cell 1.21.4`, `rustix 1.1.6` and target-specific packages in its
dependency tree. `rustix` and its `bitflags` dependency are also used by the
macOS helper at runtime; the other listed crates are test-only.
The locally cached manifests declare `bitflags 2.13.2` as
`MIT OR Apache-2.0`, `fastrand 2.5.0` as `Apache-2.0 OR MIT`,
`getrandom 0.4.3` and `once_cell 1.21.4` as `MIT OR Apache-2.0`,
and `tempfile 3.27.0` as `MIT OR Apache-2.0`.

The lockfile also has `windows-link 0.2.1` and `windows-sys 0.61.2` for
non-macOS target resolution, and `linux-raw-sys 0.12.1` and `r-efi 6.0.0` in
the test/platform graph. Their source archives/manifests were not available in
the local Cargo cache, and Cargo.lock itself does not contain license
identifiers. They are listed by exact locked version but their license
identifiers and texts are **not verified by this inventory**. Verify them from
the corresponding upstream crate sources before redistributing a helper for
those targets. This limitation does not affect the inspected macOS normal
dependency graph.

Some cached Cargo manifests use slash notation such as `Apache-2.0/MIT`;
the table normalizes that conventional dual-license notation to the SPDX
`OR` form. `Cargo.lock` pins package versions and checksums, but does not pin
license declarations.

The Cargo crate sources are compiled into the helper rather than installed as
Python packages. Both inspected packages contain `swiftguardhelper` and an
`install-driver` beside the staged `swiftGuard.app`; the production manifest
records the helper's hash and signature identity. Both are project components.
This inventory uses their release source and Cargo lockfile; it does not
infer individual linked Rust crates from stripped binary symbols.

## Operating-system and interpreter components

PyObjC provides Python bridges. The native Cocoa/AppKit, LocalAuthentication,
Security/Keychain and CoreWLAN facilities used by this macOS application are
Apple operating-system frameworks, not Python packages redistributed by this
project. Their binaries and system fonts are supplied by macOS and remain
subject to Apple's platform terms. The exact macOS framework versions are
therefore not pinned here.

Both release builds used CPython 3.15.2. Both packages redistribute a `Python`
runtime library and standard-library extension modules; the interpreter is
not supplied solely by the user's macOS installation. CPython is by the
Python Software Foundation and its contributors. Its
[versioned license file](https://github.com/python/cpython/blob/v3.15.2/LICENSE)
contains the PSF License Version 2 and the retained BeOpen, CNRI and CWI
license agreements. These agreements and the applicable third-party notices
from Python's source must be retained with redistributed interpreter code;
the swiftGuard GPL license does not replace them.

## Locally available runtime license texts and notices

The following texts/notices come from installed runtime distributions or
the linked versioned upstream sources. They are reproduced here for those
dependencies. The texts below do not replace any additional component-specific
upstream notices.

### MIT-0 — cffi

```text
Except when otherwise stated (look for LICENSE files in directories or
information at the beginning of each file) all software and
documentation is licensed as follows:

    MIT No Attribution

    Permission is hereby granted, free of charge, to any person
    obtaining a copy of this software and associated documentation
    files (the "Software"), to deal in the Software without
    restriction, including without limitation the rights to use,
    copy, modify, merge, publish, distribute, sublicense, and/or
    sell copies of the Software, and to permit persons to whom the
    Software is furnished to do so.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS
    OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL
    THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
    FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
    DEALINGS IN THE SOFTWARE.
```

### BSD-3-Clause — pycparser

```text
pycparser -- A C parser in Python

Copyright (c) 2008-2027, Eli Bendersky
All rights reserved.

Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

* Redistributions of source code must retain the above copyright notice, this
  list of conditions and the following disclaimer.
* Redistributions in binary form must reproduce the above copyright notice,
  this list of conditions and the following disclaimer in the documentation
  and/or other materials provided with the distribution.
* Neither the name of the copyright holder nor the names of its contributors
  may be used to endorse or promote products derived from this software
  without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE
GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT
OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### BSD-3-Clause — idna

```text
BSD 3-Clause License

Copyright (c) 2013-2026, Kim Davies and contributors.
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
3. Neither the name of the copyright holder nor the names of its contributors
   may be used to endorse or promote products derived from this software
   without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE
GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT
OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### ISC — dnspython

```text
ISC License

Copyright (C) Dnspython Contributors

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY
SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER
RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT,
NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE
USE OR PERFORMANCE OF THIS SOFTWARE.

Copyright (C) 2001-2017 Nominum, Inc.
Copyright (C) Google Inc.

Permission to use, copy, modify, and distribute this software and its
documentation for any purpose with or without fee is hereby granted, provided
that the above copyright notice and this permission notice appear in all
copies.

THE SOFTWARE IS PROVIDED "AS IS" AND NOMINUM DISCLAIMS ALL WARRANTIES WITH
REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY
AND FITNESS. IN NO EVENT SHALL NOMINUM BE LIABLE FOR ANY SPECIAL, DIRECT,
INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM
LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR
OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR
PERFORMANCE OF THIS SOFTWARE.
```

### Unlicense — email-validator

```text
This is free and unencumbered software released into the public domain.

Anyone is free to copy, modify, publish, use, compile, sell, or distribute
this software, either in source code form or as a compiled binary, for any
purpose, commercial or non-commercial, and by any means.

In jurisdictions that recognize copyright laws, the author or authors of
this software dedicate any and all copyright interest in the software to the
public domain. We make this dedication for the benefit of the public at large
and to the detriment of our heirs and successors. We intend this dedication
to be an overt act of relinquishment in perpetuity of all present and future
rights to this software under copyright law.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN
ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION
WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

For more information, please refer to https://unlicense.org/
```

### MIT — keyring 25.7.0

```text
Copyright (c) 2025 Jason R. Coombs

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### MIT — jaraco.context 6.1.2

```text
Copyright (c) 2026 Jason R. Coombs

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### MIT — jaraco.functools 4.6.0

```text
Copyright (c) 2026 Jason R. Coombs

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### MIT notices — PyObjC, keyring, jaraco and more-itertools

The PyObjC license text installed with Cocoa and LocalAuthentication
attributes the project to Bill Bumgarner, Ronald Oussoren, Steve Majewski,
Lele Gaifax and others (2002–2003), and Ronald Oussoren (2003–2025). The
Security bridge declares the same MIT license. The installed wheel metadata for keyring and the jaraco packages contained
placeholder copyright-holder text. For this release notice, the upstream
project attribution is recorded as **Jason R. Coombs / jaraco**. `jaraco.classes`
declares MIT, but its installed license file contains no separate copyright
line; the package name and MIT license are nevertheless retained in the
dependency table above.

```text
(This is the MIT license, note that libffi-src is a separate product with its own license)

Copyright 2002, 2003 - Bill Bumgarner, Ronald Oussoren, Steve Majewski, Lele
Gaifax, et.al.
Copyright 2003-2025 - Ronald Oussoren

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

The installed `more-itertools` MIT notice is:

```text
Copyright (c) 2012 Erik Rose

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### Unicode-3.0 — unicode-ident

The locked `unicode-ident` crate declares
`(MIT OR Apache-2.0) AND Unicode-3.0`. Its locally cached Unicode notice is:

```text
UNICODE LICENSE V3

COPYRIGHT AND PERMISSION NOTICE

Copyright © 1991-2023 Unicode, Inc.

NOTICE TO USER: Carefully read the following legal agreement. BY
DOWNLOADING, INSTALLING, COPYING OR OTHERWISE USING DATA FILES, AND/OR
SOFTWARE, YOU UNEQUIVOCALLY ACCEPT, AND AGREE TO BE BOUND BY, ALL OF THE
TERMS AND CONDITIONS OF THIS AGREEMENT. IF YOU DO NOT AGREE, DO NOT
DOWNLOAD, INSTALL, COPY, DISTRIBUTE OR USE THE DATA FILES OR SOFTWARE.

Permission is hereby granted, free of charge, to any person obtaining a
copy of data files and any associated documentation (the "Data Files") or
software and any associated documentation (the "Software") to deal in the
Data Files or Software without restriction, including without limitation
the rights to use, copy, modify, merge, publish, distribute, and/or sell
copies of the Data Files or Software, and to permit persons to whom the
Data Files or Software are furnished to do so, provided that either (a)
this copyright and permission notice appear with all copies of the Data
Files or Software, or (b) this copyright and permission notice appear in
associated Documentation.

THE DATA FILES AND SOFTWARE ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY
KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF
THIRD PARTY RIGHTS.

IN NO EVENT SHALL THE COPYRIGHT HOLDER OR HOLDERS INCLUDED IN THIS NOTICE
BE LIABLE FOR ANY CLAIM, OR ANY SPECIAL INDIRECT OR CONSEQUENTIAL DAMAGES,
OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS,
WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION,
ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THE DATA
FILES OR SOFTWARE.

Except as contained in this notice, the name of a copyright holder shall
not be used in advertising or otherwise to promote the sale, use or other
dealings in these Data Files or Software without prior written
authorization of the copyright holder.
```

### Cryptography — Apache-2.0 and BSD-3-Clause

PyCA cryptography's installed `LICENSE` says its software is available under
either `LICENSE.APACHE` or `LICENSE.BSD`, and that contributions are made
under both. The following Apache text is the complete Apache License 2.0 text
from the installed cryptography distribution and is also the applicable
license text for OpenSSL 4.x.

```text
                                 Apache License
                           Version 2.0, January 2004
                        https://www.apache.org/licenses/

   TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION

   1. Definitions.

      "License" shall mean the terms and conditions for use, reproduction,
      and distribution as defined by Sections 1 through 9 of this document.

      "Licensor" shall mean the copyright owner or entity authorized by
      the copyright owner that is granting the License.

      "Legal Entity" shall mean the union of the acting entity and all
      other entities that control, are controlled by, or are under common
      control with that entity. For the purposes of this definition,
      "control" means (i) the power, direct or indirect, to cause the
      direction or management of such entity, whether by contract or
      otherwise, or (ii) ownership of fifty percent (50%) or more of the
      outstanding shares, or (iii) beneficial ownership of such entity.

      "You" (or "Your") shall mean an individual or Legal Entity
      exercising permissions granted by this License.

      "Source" form shall mean the preferred form for making modifications,
      including but not limited to software source code, documentation
      source, and configuration files.

      "Object" form shall mean any form resulting from mechanical
      transformation or translation of a Source form, including but
      not limited to compiled object code, generated documentation,
      and conversions to other media types.

      "Work" shall mean the work of authorship, whether in Source or
      Object form, made available under the License, as indicated by a
      copyright notice that is included in or attached to the work
      (an example is provided in the Appendix below).

      "Derivative Works" shall mean any work, whether in Source or Object
      form, that is based on (or derived from) the Work and for which the
      editorial revisions, annotations, elaborations, or other modifications
      represent, as a whole, an original work of authorship. For the purposes
      of this License, Derivative Works shall not include works that remain
      separable from, or merely link (or bind by name) to the interfaces of,
      the Work and Derivative Works thereof.

      "Contribution" shall mean any work of authorship, including
      the original version of the Work and any modifications or additions
      to that Work or Derivative Works thereof, that is intentionally
      submitted to Licensor for inclusion in the Work by the copyright owner
      or by an individual or Legal Entity authorized to submit on behalf of
      the copyright owner. For the purposes of this License, "submitted"
      means any form of electronic, verbal, or written communication sent
      to the Licensor or its representatives, including but not limited to
      communication on electronic mailing lists, source code control systems,
      and issue tracking systems that are managed by, or on behalf of,
      the Licensor for the purpose of discussing and improving the Work, but
      excluding communication that is conspicuously marked or otherwise
      designated in writing by the copyright owner as "Not a Contribution."

      "Contributor" shall mean Licensor and any individual or Legal Entity
      on behalf of whom a Contribution has been received by Licensor and
      subsequently incorporated within the Work.

   2. Grant of Copyright License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      copyright license to reproduce, prepare Derivative Works of,
      publicly display, publicly perform, sublicense, and distribute the
      Work and such Derivative Works in Source or Object form.

   3. Grant of Patent License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      (except as stated in this section) patent license to make, have made,
      use, offer to sell, sell, import, and otherwise transfer the Work,
      where such license applies only to those patent claims licensable
      by such Contributor that are necessarily infringed by their
      Contribution(s) alone or by combination of their Contribution(s)
      with the Work to which such Contribution(s) was submitted. If You
      institute patent litigation against any entity (including a
      cross-claim or counterclaim in a lawsuit) alleging that the Work
      or a Contribution incorporated within the Work constitutes direct
      or contributory patent infringement, then any patent licenses
      granted to You under this License for that Work shall terminate
      as of the date such litigation is filed.

   4. Redistribution. You may reproduce and distribute copies of the
      Work or Derivative Works thereof in any medium, with or without
      modifications, and in Source or Object form, provided that You
      meet the following conditions:

      (a) You must give any other recipients of the Work or
          Derivative Works a copy of this License; and

      (b) You must cause any modified files to carry prominent notices
          stating that You changed the files; and

      (c) You must retain, in the Source form of any Derivative Works
          that You distribute, all copyright, patent, trademark, and
          attribution notices from the Source form of the Work,
          excluding those notices that do not pertain to any part of
          the Derivative Works; and

      (d) If the Work includes a "NOTICE" text file as part of its
          distribution, then any Derivative Works that You distribute must
          include a readable copy of the attribution notices contained
          within such NOTICE file, excluding those notices that do not
          pertain to any part of the Derivative Works, in at least one of
          the following places: within a NOTICE text file distributed
          as part of the Derivative Works; within the Source form or
          documentation, if provided along with the Derivative Works; or,
          within a display generated by the Derivative Works, if and
          wherever such third-party notices normally appear. The contents
          of the NOTICE file are for informational purposes only and do
          not modify the License. You may add Your own attribution
          notices within Derivative Works that You distribute, alongside
          or as an addendum to the NOTICE text from the Work, provided
          that such additional attribution notices cannot be construed
          as modifying the License.

      You may add Your own copyright statement to Your modifications
      and may provide additional or different license terms and
      conditions for use, reproduction, or distribution of Your
      modifications, or for any such Derivative Works as a whole,
      provided Your use, reproduction, and distribution of the Work
      otherwise complies with the conditions stated in this License.

   5. Submission of Contributions. Unless You explicitly state otherwise,
      any Contribution intentionally submitted for inclusion in the Work
      by You to the Licensor shall be under the terms and conditions of
      this License, without any additional terms or conditions.
      Notwithstanding the above, nothing herein shall supersede or modify
      the terms of any separate license agreement you may have executed
      with Licensor regarding such Contributions.

   6. Trademarks. This License does not grant permission to use the trade
      names, trademarks, service marks, or product names of the Licensor,
      except as required for reasonable and customary use in describing the
      origin of the Work and reproducing the content of the NOTICE file.

   7. Disclaimer of Warranty. Unless required by applicable law or
      agreed to in writing, Licensor provides the Work (and each
      Contributor provides its Contributions) on an "AS IS" BASIS,
      WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or
      implied, including, without limitation, any warranties or conditions
      of TITLE, NON-INFRINGEMENT, MERCHANTABILITY, or FITNESS FOR A
      PARTICULAR PURPOSE. You are solely responsible for determining the
      appropriateness of using or redistributing the Work and assume any
      risks associated with Your exercise of permissions under this License.

   8. Limitation of Liability. In no event and under no legal theory,
      whether in tort (including negligence), contract, or otherwise,
      unless required by applicable law (such as deliberate and grossly
      negligent acts) or agreed to in writing, shall any Contributor
      be liable to You for damages, including any direct, indirect,
      special, incidental, or consequential damages of any character
      arising as a result of this License or out of the use or inability
      to use the Work (including but not limited to damages for loss of
      goodwill, work stoppage, computer failure or malfunction, or any
      and all other commercial damages or losses), even if such
      Contributor has been advised of the possibility of such damages.

   9. Accepting Warranty or Additional Liability. While redistributing
      the Work or Derivative Works thereof, You may choose to offer,
      and charge a fee for, acceptance of support, warranty, indemnity,
      or other liability obligations and/or rights consistent with this
      License. However, in accepting such obligations, You may act only
      on Your own behalf and on Your sole responsibility, not on behalf
      of any other Contributor, and only if You agree to indemnify,
      defend, and hold each Contributor harmless for any liability
      incurred by, or claims asserted against, such Contributor by reason
      of your accepting any such warranty or additional liability.

   END OF TERMS AND CONDITIONS

   APPENDIX: How to apply the Apache License to your work.

      To apply the Apache License to your work, attach the following
      boilerplate notice, with the fields enclosed by brackets "[]"
      replaced with your own identifying information. (Don't include
      the brackets!) The text should be enclosed in the appropriate
      comment syntax for the file format. We also recommend that a
      file or class name and description of purpose be included on the
      same "printed page" as the copyright notice for easier
      identification within third-party archives.

   Copyright [yyyy] [name of copyright owner]

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       https://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.
```

The installed cryptography BSD-3-Clause notice is:

```text
Copyright (c) Individual contributors.
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright
   notice, this list of conditions and the following disclaimer in the
   documentation and/or other materials provided with the distribution.
3. Neither the name of PyCA Cryptography nor the names of its contributors
   may be used to endorse or promote products derived from this software
   without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
```

### APSW — installed license notice

From `apsw-sqlite3mc` 3.54.1.0's installed `licenses/LICENSE`:

```text
Copyright (c) 2004-2026 Roger Binns <rogerb@rogerbinns.com>

All code and documentation is provided under this license:

This software is provided 'as-is', without any express or implied
warranty. In no event will the authors be held liable for any damages
arising from the use of this software.

Permission is granted to anyone to use this software for any purpose,
including commercial applications, and to alter it and redistribute it
freely, subject to the following restrictions:

    1. The origin of this software must not be misrepresented; you must not
    claim that you wrote the original software. If you use this software
    in a product, an acknowledgment in the product documentation would be
    appreciated but is not required.

    2. Altered source versions must be plainly marked as such, and must not be
    misrepresented as being the original software.

    3. This notice may not be removed or altered from any source
    distribution.

Alternatively you may strike the license above and use it under any
OSI approved open source license such as those listed at
https://opensource.org/licenses/alphabetical

SPDX-License-Identifier: any-OSI
```

### MIT — SQLite3 Multiple Ciphers 2.7.1

From the [versioned upstream license](https://github.com/utelle/SQLite3MultipleCiphers/blob/v2.7.1/LICENSE):

```text
MIT License

Copyright (c) 2019-2026 Ulrich Telle

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### BSD-3-Clause — Zstandard 1.5.7

From the [versioned upstream license](https://github.com/facebook/zstd/blob/v1.5.7/LICENSE):

```text
BSD License

For Zstandard software

Copyright (c) Meta Platforms, Inc. and affiliates. All rights reserved.

Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

 * Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

 * Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

 * Neither the name Facebook, nor Meta, nor the names of its contributors may
   be used to endorse or promote products derived from this software without
   specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR
ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
(INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON
ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### CPython 3.15.2 — retained license agreements

From the [versioned CPython license](https://github.com/python/cpython/blob/v3.15.2/LICENSE),
the agreements applicable to Python software are reproduced below.
The original file also contains historical context and the separate
zero-clause BSD license for code in Python's documentation.

```text
PYTHON SOFTWARE FOUNDATION LICENSE VERSION 2
--------------------------------------------

1. This LICENSE AGREEMENT is between the Python Software Foundation
("PSF"), and the Individual or Organization ("Licensee") accessing and
otherwise using this software ("Python") in source or binary form and
its associated documentation.

2. Subject to the terms and conditions of this License Agreement, PSF hereby
grants Licensee a nonexclusive, royalty-free, world-wide license to reproduce,
analyze, test, perform and/or display publicly, prepare derivative works,
distribute, and otherwise use Python alone or in any derivative version,
provided, however, that PSF's License Agreement and PSF's notice of copyright,
i.e., "Copyright (c) 2001 Python Software Foundation; All Rights Reserved"
are retained in Python alone or in any derivative version prepared by Licensee.

3. In the event Licensee prepares a derivative work that is based on
or incorporates Python or any part thereof, and wants to make
the derivative work available to others as provided herein, then
Licensee hereby agrees to include in any such work a brief summary of
the changes made to Python.

4. PSF is making Python available to Licensee on an "AS IS"
basis.  PSF MAKES NO REPRESENTATIONS OR WARRANTIES, EXPRESS OR
IMPLIED.  BY WAY OF EXAMPLE, BUT NOT LIMITATION, PSF MAKES NO AND
DISCLAIMS ANY REPRESENTATION OR WARRANTY OF MERCHANTABILITY OR FITNESS
FOR ANY PARTICULAR PURPOSE OR THAT THE USE OF PYTHON WILL NOT
INFRINGE ANY THIRD PARTY RIGHTS.

5. PSF SHALL NOT BE LIABLE TO LICENSEE OR ANY OTHER USERS OF PYTHON
FOR ANY INCIDENTAL, SPECIAL, OR CONSEQUENTIAL DAMAGES OR LOSS AS
A RESULT OF MODIFYING, DISTRIBUTING, OR OTHERWISE USING PYTHON,
OR ANY DERIVATIVE THEREOF, EVEN IF ADVISED OF THE POSSIBILITY THEREOF.

6. This License Agreement will automatically terminate upon a material
breach of its terms and conditions.

7. Nothing in this License Agreement shall be deemed to create any
relationship of agency, partnership, or joint venture between PSF and
Licensee.  This License Agreement does not grant permission to use PSF
trademarks or trade name in a trademark sense to endorse or promote
products or services of Licensee, or any third party.

8. By copying, installing or otherwise using Python, Licensee
agrees to be bound by the terms and conditions of this License
Agreement.


BEOPEN.COM LICENSE AGREEMENT FOR PYTHON 2.0
-------------------------------------------

BEOPEN PYTHON OPEN SOURCE LICENSE AGREEMENT VERSION 1

1. This LICENSE AGREEMENT is between BeOpen.com ("BeOpen"), having an
office at 160 Saratoga Avenue, Santa Clara, CA 95051, and the
Individual or Organization ("Licensee") accessing and otherwise using
this software in source or binary form and its associated
documentation ("the Software").

2. Subject to the terms and conditions of this BeOpen Python License
Agreement, BeOpen hereby grants Licensee a non-exclusive,
royalty-free, world-wide license to reproduce, analyze, test, perform
and/or display publicly, prepare derivative works, distribute, and
otherwise use the Software alone or in any derivative version,
provided, however, that the BeOpen Python License is retained in the
Software, alone or in any derivative version prepared by Licensee.

3. BeOpen is making the Software available to Licensee on an "AS IS"
basis.  BEOPEN MAKES NO REPRESENTATIONS OR WARRANTIES, EXPRESS OR
IMPLIED.  BY WAY OF EXAMPLE, BUT NOT LIMITATION, BEOPEN MAKES NO AND
DISCLAIMS ANY REPRESENTATION OR WARRANTY OF MERCHANTABILITY OR FITNESS
FOR ANY PARTICULAR PURPOSE OR THAT THE USE OF THE SOFTWARE WILL NOT
INFRINGE ANY THIRD PARTY RIGHTS.

4. BEOPEN SHALL NOT BE LIABLE TO LICENSEE OR ANY OTHER USERS OF THE
SOFTWARE FOR ANY INCIDENTAL, SPECIAL, OR CONSEQUENTIAL DAMAGES OR LOSS
AS A RESULT OF USING, MODIFYING OR DISTRIBUTING THE SOFTWARE, OR ANY
DERIVATIVE THEREOF, EVEN IF ADVISED OF THE POSSIBILITY THEREOF.

5. This License Agreement will automatically terminate upon a material
breach of its terms and conditions.

6. This License Agreement shall be governed by and interpreted in all
respects by the law of the State of California, excluding conflict of
law provisions.  Nothing in this License Agreement shall be deemed to
create any relationship of agency, partnership, or joint venture
between BeOpen and Licensee.  This License Agreement does not grant
permission to use BeOpen trademarks or trade names in a trademark
sense to endorse or promote products or services of Licensee, or any
third party.  As an exception, the "BeOpen Python" logos available at
http://www.pythonlabs.com/logos.html may be used according to the
permissions granted on that web page.

7. By copying, installing or otherwise using the software, Licensee
agrees to be bound by the terms and conditions of this License
Agreement.


CNRI LICENSE AGREEMENT FOR PYTHON 1.6.1
---------------------------------------

1. This LICENSE AGREEMENT is between the Corporation for National
Research Initiatives, having an office at 1895 Preston White Drive,
Reston, VA 20191 ("CNRI"), and the Individual or Organization
("Licensee") accessing and otherwise using Python 1.6.1 software in
source or binary form and its associated documentation.

2. Subject to the terms and conditions of this License Agreement, CNRI
hereby grants Licensee a nonexclusive, royalty-free, world-wide
license to reproduce, analyze, test, perform and/or display publicly,
prepare derivative works, distribute, and otherwise use Python 1.6.1
alone or in any derivative version, provided, however, that CNRI's
License Agreement and CNRI's notice of copyright, i.e., "Copyright (c)
1995-2001 Corporation for National Research Initiatives; All Rights
Reserved" are retained in Python 1.6.1 alone or in any derivative
version prepared by Licensee.  Alternately, in lieu of CNRI's License
Agreement, Licensee may substitute the following text (omitting the
quotes): "Python 1.6.1 is made available subject to the terms and
conditions in CNRI's License Agreement.  This Agreement together with
Python 1.6.1 may be located on the internet using the following
unique, persistent identifier (known as a handle): 1895.22/1013.  This
Agreement may also be obtained from a proxy server on the internet
using the following URL: http://hdl.handle.net/1895.22/1013".

3. In the event Licensee prepares a derivative work that is based on
or incorporates Python 1.6.1 or any part thereof, and wants to make
the derivative work available to others as provided herein, then
Licensee hereby agrees to include in any such work a brief summary of
the changes made to Python 1.6.1.

4. CNRI is making Python 1.6.1 available to Licensee on an "AS IS"
basis.  CNRI MAKES NO REPRESENTATIONS OR WARRANTIES, EXPRESS OR
IMPLIED.  BY WAY OF EXAMPLE, BUT NOT LIMITATION, CNRI MAKES NO AND
DISCLAIMS ANY REPRESENTATION OR WARRANTY OF MERCHANTABILITY OR FITNESS
FOR ANY PARTICULAR PURPOSE OR THAT THE USE OF PYTHON 1.6.1 WILL NOT
INFRINGE ANY THIRD PARTY RIGHTS.

5. CNRI SHALL NOT BE LIABLE TO LICENSEE OR ANY OTHER USERS OF PYTHON
1.6.1 FOR ANY INCIDENTAL, SPECIAL, OR CONSEQUENTIAL DAMAGES OR LOSS AS
A RESULT OF MODIFYING, DISTRIBUTING, OR OTHERWISE USING PYTHON 1.6.1,
OR ANY DERIVATIVE THEREOF, EVEN IF ADVISED OF THE POSSIBILITY THEREOF.

6. This License Agreement will automatically terminate upon a material
breach of its terms and conditions.

7. This License Agreement shall be governed by the federal
intellectual property law of the United States, including without
limitation the federal copyright law, and, to the extent such
U.S. federal law does not apply, by the law of the Commonwealth of
Virginia, excluding Virginia's conflict of law provisions.
Notwithstanding the foregoing, with regard to derivative works based
on Python 1.6.1 that incorporate non-separable material that was
previously distributed under the GNU General Public License (GPL), the
law of the Commonwealth of Virginia shall govern this License
Agreement only as to issues arising under or with respect to
Paragraphs 4, 5, and 7 of this License Agreement.  Nothing in this
License Agreement shall be deemed to create any relationship of
agency, partnership, or joint venture between CNRI and Licensee.  This
License Agreement does not grant permission to use CNRI trademarks or
trade name in a trademark sense to endorse or promote products or
services of Licensee, or any third party.

8. By clicking on the "ACCEPT" button where indicated, or by copying,
installing or otherwise using Python 1.6.1, Licensee agrees to be
bound by the terms and conditions of this License Agreement.

        ACCEPT


CWI LICENSE AGREEMENT FOR PYTHON 0.9.0 THROUGH 1.2
--------------------------------------------------

Copyright (c) 1991 - 1995, Stichting Mathematisch Centrum Amsterdam,
The Netherlands.  All rights reserved.

Permission to use, copy, modify, and distribute this software and its
documentation for any purpose and without fee is hereby granted,
provided that the above copyright notice appear in all copies and that
both that copyright notice and this permission notice appear in
supporting documentation, and that the name of Stichting Mathematisch
Centrum or CWI not be used in advertising or publicity pertaining to
distribution of the software without specific, written prior
permission.

STICHTING MATHEMATISCH CENTRUM DISCLAIMS ALL WARRANTIES WITH REGARD TO
THIS SOFTWARE, INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND
FITNESS, IN NO EVENT SHALL STICHTING MATHEMATISCH CENTRUM BE LIABLE
FOR ANY SPECIAL, INDIRECT OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT
OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```

### Nuitka Runtime Library Exception, Version 1.0

Copyright 2026, Kay Hayen. The runtime code notices refer to the
[AGPLv3](https://www.gnu.org/licenses/agpl-3.0.html) and this
[additional permission](https://github.com/Nuitka/Nuitka/blob/4.4/LICENSE-RUNTIME.txt):

```text
Nuitka Runtime Library Exception

Version 1.0

This Nuitka Runtime Library Exception ("Exception") is an additional permission
under section 7 of the GNU Affero General Public License, version 3 ("AGPLv3").
It applies to a given file (the "File") that bears a notice placed by the
copyright holder of the file stating that the file is governed by AGPLv3 along
with this Exception.

The purpose of this Exception is to allow the compilation of non-AGPL (including
proprietary) Python programs to use, in this way, the header files and runtime
libraries covered by this Exception, without the requirement that the resulting
executable or library be licensed under the AGPLv3.

0. Definitions

"Runtime Library" means the Nuitka static C code, header files, and helper
functions that are intended to be linked or included into the code generated by
Nuitka.

"Independent Module" means a module which is not derived from or based on the
Runtime Library. Usage of the Runtime Library interface (macros, function
signatures, data structures) for the purpose of valid compilation/linking does
not make a module "derived from" the Runtime Library for the purposes of this
definition.

"Target Code" means an executable or library created by the Compilation Process.

"Compilation Process" means the process of transforming Python source code (or
other input accepted by Nuitka) into C source code using Nuitka, and
subsequently compiling and linking that C source code with the Runtime Library
to produce Target Code.

1. Grant of Additional Permission

You have permission to propagate a work of Target Code formed by combining the
Runtime Library with Independent Modules, even if such propagation would
otherwise violate the terms of AGPLv3, provided that all Independent Modules are
combined with the Runtime Library through the Compilation Process. You may then
convey such a combination under terms of your choice.

2. No Weakening of Nuitka Copyleft

The availability of this Exception does not imply any general exception to the
third-party beneficiary rights or other terms of the AGPLv3 for the Nuitka
compiler itself (typically `nuitka` package logic), nor does it apply to the
Compilation Process itself (i.e., you cannot distribute a modified version of
the Nuitka compiler under proprietary terms). This Exception only applies to the
*output* of the Compilation Process (the Target Code) that links against the
Runtime Library.

3. Intention

This exception is intended to allow the creation of closed-source Python
applications that use Nuitka, but it does prevent the creation of closed-source
Nuitka itself except by the source code owner.
```
