# Acknowledgements and third-party licenses

swiftGuard is free software under **GNU GPL-3.0-only**. The complete
application license is in [`LICENSE`](LICENSE). The sibling
`swiftguardhelper` Cargo package also declares `GPL-3.0-only` in its
`Cargo.toml`.

This file is the project's consolidated **third-party acknowledgements and
license notice** for source-code publication and for the free redistribution
of the macOS application and its packaged artifacts (including `.app`, `.pkg`
and related GitHub Release files).

The inventory below records the declared requirements, installed versions and
license metadata found in `.venv-python315`, plus the package graph and
versions in `../swiftguardhelper/Cargo.lock`. Python versions below describe
that installed environment, not immutable pins in `requirements.txt`. Cargo
versions are the exact lockfile versions.

For a release, this file is intended to be shipped with the application and
to be available from the same GitHub repository/release as the binaries. The
release artifact must contain the same third-party components covered by this
notice. If a build omits a component, its notice need not be shipped solely
because that component exists in the development environment.

The About screen embeds this file as a Qt resource. This document is a license
and attribution notice, not legal advice. It does not grant rights beyond the
licenses stated below and does not replace the license terms of any component.

## Application resources

The resource collection in `resources/resources.qrc` embeds swiftGuard's SVG
icons, branding templates, grain image, stylesheets, translations and mail
templates. No separate third-party artwork or font files were found in the
resource tree; there are no bundled `.ttf`, `.otf` or web-font files. These
project resources are part of swiftGuard and are covered by the project
license unless a file says otherwise. Text rendering uses system/Qt fonts,
which are supplied by the operating system or Qt and are not separate
swiftGuard font assets.

## Python application dependencies

The following are direct runtime requirements from `requirements.txt`.
Versions are those installed in `.venv-python315`.

| Distribution | Installed version | License identifier | Upstream |
| --- | --- | --- | --- |
| PySide6 | 6.12.0 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | [Qt for Python](https://doc.qt.io/qtforpython-6/) |
| cryptography | 46.0.7 | `Apache-2.0 OR BSD-3-Clause` | [PyCA cryptography](https://github.com/pyca/cryptography) |
| email-validator | 2.3.0 | Unlicense | [email-validator](https://github.com/JoshData/python-email-validator) |
| keyring | 25.7.0 | MIT | [keyring](https://github.com/jaraco/keyring) |
| pyobjc-framework-Cocoa | 13.0 | MIT | [PyObjC](https://github.com/ronaldoussoren/pyobjc) |
| pyobjc-framework-LocalAuthentication | 13.0 | MIT | [PyObjC](https://github.com/ronaldoussoren/pyobjc) |
| pyobjc-framework-Security | 13.0 | MIT | [PyObjC](https://github.com/ronaldoussoren/pyobjc) |

Installed Python runtime dependencies pulled in by those requirements:

| Distribution | Installed version | License identifier | Dependency / upstream |
| --- | --- | --- | --- |
| PySide6_Addons | 6.12.0 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | PySide6 requirement; [Qt for Python](https://doc.qt.io/qtforpython-6/) |
| PySide6_Essentials | 6.12.0 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | PySide6 requirement; [Qt for Python](https://doc.qt.io/qtforpython-6/) |
| PySide6_Pdf | 6.12.0.140 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | PySide6 requirement; [Qt for Python](https://doc.qt.io/qtforpython-6/) |
| PySide6_WebEngine | 6.12.0.140 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | PySide6 requirement; [Qt for Python](https://doc.qt.io/qtforpython-6/) |
| shiboken6 | 6.12.0 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | PySide6 binding runtime; [Qt for Python](https://doc.qt.io/qtforpython-6/) |
| cffi | 2.1.1 | `MIT-0` | cryptography; [cffi](https://github.com/python-cffi/cffi) |
| pycparser | 3.12 | `BSD-3-Clause` | cffi; [pycparser](https://github.com/eliben/pycparser) |
| dnspython | 2.9.2 | `ISC` | email-validator; [dnspython](https://github.com/rthalley/dnspython) |
| idna | 3.20 | `BSD-3-Clause` | email-validator; [idna](https://github.com/kjd/idna) |
| jaraco.classes | 3.4.0 | MIT | keyring; [jaraco.classes](https://github.com/jaraco/jaraco.classes) |
| jaraco.context | 6.1.2 | MIT | keyring; [jaraco.context](https://github.com/jaraco/jaraco.context) |
| jaraco.functools | 4.6.0 | MIT | keyring; [jaraco.functools](https://github.com/jaraco/jaraco.functools) |
| more-itertools | 11.2.1 | MIT | jaraco dependencies; [more-itertools](https://github.com/more-itertools/more-itertools) |
| pyobjc-core | 13.0 | MIT | PyObjC framework bridges; [PyObjC](https://github.com/ronaldoussoren/pyobjc) |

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
application need to be acknowledged. Qt 6.12 provides an official
third-party-code list and SBOM information:

- [Qt 6.12 licensing](https://doc.qt.io/qt-6.12/licensing.html)
- [Qt 6.12 third-party code](https://doc.qt.io/qt-6/licenses-used-in-qt.html)
- [Qt 6.12 SBOM information](https://doc.qt.io/qt-6/licensing.html)
- [Qt for Python licensing](https://doc.qt.io/qtforpython-6/licenses.html)

The PySide6 distributions listed above were installed in the inspected
environment. The application source inventory does not import the Pdf or
WebEngine Python modules directly, although the PySide6 metapackage installs
them. If the release packaging excludes an unused module, its bundled
third-party notices are not part of that release. If the release bundles
QtWebEngine, its Chromium/WebEngine third-party notices must be retained for
the components actually present in the final bundle.

Because this project distributes a GPL-3.0-only application, the project's
`LICENSE` supplies the GPLv3 license for the project and for Qt components
for which the GPLv3 option is selected. Do not relabel a Qt component as GPLv3
if the actual shipped component is licensed only under another license.

### Cryptography and OpenSSL

The inspected macOS wheels of `cryptography` 50.0.2 (ARM) and 48.0.1
(Intel) report OpenSSL 4.0.3 and 4.0.1 respectively. PyCA's distribution
supplies its Apache-2.0 and BSD-3-Clause license texts below. OpenSSL 4 is
licensed under Apache-2.0; its upstream project is
[OpenSSL](https://www.openssl.org/). Verify the actual backend and notices
for each release, as other permitted dependency versions can differ.

#### OpenSSL 4 — Apache License 2.0

OpenSSL 4 is licensed under the Apache License 2.0. The OpenSSL source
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
`### Cryptography — Apache-2.0 and BSD-3-Clause` applies to OpenSSL 4.
Individual OpenSSL source files may carry additional contributor attributions;
those notices remain part of the OpenSSL source distribution and are not
replaced by this summary.

## Development-only Python dependencies

These come from `requirements-dev.txt` or their transitive dependencies. They
are tools for development, analysis and tests, not runtime requirements of
swiftGuard:

| Distribution | Installed version | License identifier | Upstream / note |
| --- | --- | --- | --- |
| mypy | 2.4.1 | MIT | [mypy](https://github.com/python/mypy); wheel also includes typeshed, Apache-2.0 |
| ruff | 0.17.3 | MIT | [Ruff](https://github.com/astral-sh/ruff); wheel includes its Rust-crate MIT notice |
| coverage | 7.17.3 | Apache-2.0 | [coverage.py](https://github.com/nedbat/coveragepy); wheel includes `NOTICE.txt` |
| ast_serialize | 0.13.1 | MIT | mypy dependency; [ast_serialize](https://github.com/mypyc/ast_serialize) |
| librt | 0.16.0 | MIT | mypy dependency; [mypyc runtime](https://github.com/mypyc/librt) |
| mypy_extensions | 1.2.0 | MIT | mypy dependency; [mypy_extensions](https://github.com/python/mypy_extensions) |
| pathspec | 1.1.1 | MPL-2.0 | mypy dependency; [python-path-specification](https://github.com/cpburnz/python-path-specification) |
| typing_extensions | 4.16.0 | PSF-2.0 | mypy dependency; [typing_extensions](https://github.com/python/typing_extensions) |

The versions above are the installed development environment snapshot. Their
license files/notices are in their installed distribution metadata; they are
not represented as bundled runtime dependencies. `pip` is present as the
environment's installer, not declared by either project requirements file,
so it is not included in the dependency inventory.

## Rust helper dependencies

`../swiftguardhelper/Cargo.toml` identifies `libc`, `rustix`, `serde`, `serde_json`,
`signal-hook`, `sha2` and `thiserror` as normal dependencies, and `tempfile`
as a development-only dependency. The versions below are from that sibling's
`Cargo.lock`; crate provenance is the [crates.io registry](https://crates.io/).
The direct helper is `swiftguardhelper 0.2.0`, licensed `GPL-3.0-only`.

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
Python packages. swiftGuard's helper is a separate project component; no final
helper binary or product installer was examined, so this file does not claim
that a particular helper binary is embedded in or shipped with a particular
swiftGuard release.

## Operating-system and interpreter components

PyObjC provides Python bridges. The native Cocoa/AppKit, LocalAuthentication,
Security/Keychain and CoreWLAN facilities used by this macOS application are
Apple operating-system frameworks, not Python packages redistributed by this
project. Their binaries and system fonts are supplied by macOS and remain
subject to Apple's platform terms. The exact macOS framework versions are
therefore not pinned here.

The Python standard library is supplied by the chosen Python interpreter, not
by `requirements.txt`. Python's license is the
[PSF License](https://docs.python.org/3/license.html); the exact interpreter
distribution is not part of this source inventory.

The installed `.venv-python315` contains PySide6/Qt shared libraries and
plugins. This confirms what the development environment installed, not what a
release installer contains. No release app bundle or installer was checked.
Any redistribution that bundles Qt libraries/plugins or QtWebEngine must
include the applicable Qt and third-party component notices and satisfy their
licenses. PySide6's metapackage also installs Pdf and WebEngine distributions;
application Python sources do not import those modules, but their presence in
the dependency installation is recorded above.

## Locally available runtime license texts and notices

The following texts/notices were present in the installed runtime
distributions. They are reproduced here for those dependencies. A package
license identifier above remains authoritative for the package; the texts
below do not replace any component-specific upstream notices.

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

## Release distribution checklist

This acknowledgement file is intended to accompany the free distribution of
swiftGuard through GitHub, including the source repository and release
artifacts such as `.app` and `.pkg`.

For each release, verify that the artifact contains only the components
described by this file, or update this file before publishing the artifact.
In particular:

1. Keep the GPLv3 `LICENSE` text with the release. It contains the project's
   GNU GPL-3.0-only license.
2. Keep this `ACKNOWLEDGEMENTS.md` file with the release. The About screen may
   also embed the same file.
3. If the application bundle contains Qt/PySide libraries or plugins, retain
   the applicable Qt and third-party notices for the modules actually shipped.
   Qt's official Qt 6.12 third-party list is linked above.
4. Retain the OpenSSL attribution and applicable license notices above for the
   version bundled with `cryptography`; verify the version for each artifact.
5. Preserve the MIT/BSD/ISC/Unicode and other third-party copyright and license
   notices contained in this document when redistributing the application.
6. The macOS system frameworks used through PyObjC are supplied by macOS and
   are not bundled third-party libraries of swiftGuard. Their use remains
   subject to Apple's terms.
7. Development-only packages listed above are included for transparency but
   are not runtime components unless a release artifact actually bundles them.
8. The Rust helper's exact macOS runtime dependency graph is based on the
   inspected `Cargo.lock`. If the helper or its lockfile changes, regenerate
   the dependency/license inventory before the next release.

The source repository and the free GitHub distribution do not change the
licenses of the third-party components. swiftGuard's own code remains
GPL-3.0-only; each third-party component remains under the license stated for
that component.

## Important scope note

This file is prepared from the dependency and package information supplied
for this project. It is deliberately conservative about components that are
not known to be present in the final `.app`/`.pkg`. Qt itself states that only
third-party components actually shipped with an application need to be
acknowledged. Therefore, the final release bundle should be checked once
against this inventory before publication, especially if the packaging step
copies additional QtWebEngine, Chromium, OpenSSL, helper or interpreter files.
