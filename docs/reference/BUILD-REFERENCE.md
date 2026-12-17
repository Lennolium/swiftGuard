# Build and installation reference

This reference covers build prerequisites, signing, analysis, packaging and
installer behavior. For installing a downloaded PKG, use [INSTALL.md](../../INSTALL.md).
For the threat model and response limits, see [WHITEPAPER.md](../../WHITEPAPER.md).
The PySide6 app and Rust helper must remain siblings at `src/swiftguard/` and
`src/swiftguardhelper/`.

The release command remains `scripts.build_production`, which coordinates
metadata, architecture builds, scans and signing. Supporting responsibilities
are split across `build_common.py` (command execution and Intel toolchain
environment), `release_tests.py` (test suites and coverage),
`release_audit.py` (bundle inspection, load constraints and SBOMs),
`build_third_party.py` and `source_downloads.py` (verified source archives and
notices), and `build_pkg.py` (native Installer package). `release_metadata.py`
and `release_headers.py` own release identity and header synchronization;
`code_signing.py` selects the local signing identity, `build_branding.py`
renders icons, and `scanner_reports.py` validates scanner output.

## Run

Run source commands from `src/swiftguard/`:

```bash
python3.15 -m venv .venv-python315
.venv-python315/bin/python -m pip install -r requirements.txt
.venv-python315/bin/python -m scripts.build_resources
.venv-python315/bin/python main.py
.venv-python315/bin/python main.py --dev
.venv-python315/bin/python main.py --dev --log-level DEBUG
```

Use `.venv-python315` for development.
Source launches remain development clients. They cannot authenticate to the
pinned production helper. They monitor real hardware; `--dev` is not an
isolation mode. See [development safety](HELPER-REFERENCE.md#response-dispatch-and-development-safety).
Production apps reject `--dev`. Production helpers are built with
`--no-default-features` and contain no `--serve-development` entry point.
The development installer explicitly builds with the Cargo feature
`development-service`; never deploy that artifact as the production service.
For its approval and trust boundary, see the
[helper README](../../src/swiftguardhelper/README.md#deployment-and-service-state).

### Local production builds (self-signed certificate)

Production code is signed with the dedicated login-Keychain identity
`Lennart Haack (swiftGuard Code Signing)`, SHA-1 fingerprint
`C41DC4BFFC8BBF82286BAD901F5692E654623660`.
The builder checks both name and exact fingerprint and fails if the valid
identity/private key is unavailable or ambiguous. There is no ad-hoc fallback.
App, helper, bundled native code, maintenance tool and native installer driver
use this identity. The explicitly separate source-development wrapper remains
ad hoc; it cannot authenticate as a production app.

The helper's embedded `CFBundleShortVersionString`, `CFBundleVersion` and
`--version` output use the same `release-metadata.json` version/build as the
app, not the independent Cargo crate version. The native maintenance tool
and the app executable in `Contents/MacOS` also embed their identifier,
executable name, copyright and the shared version/build in
`__TEXT,__info_plist` before signing. The app executable receives the
section through Nuitka's inherited `LDFLAGS`; the build reads it back and
stops unless it matches the release exactly. These metadata describe the
executable; they do not replace code-signing or identity checks.

The certificate expires on **2031-11-18 at 09:02:43 UTC**. Its private key
is in the build user's login Keychain, with `/usr/bin/codesign` as the allowed
signing application; additional macOS authorization prompts may still apply.
Trust was granted only in the build user's domain for Code Signing, not in
the System Keychain and not for TLS. Do not distribute private keys or ask
users to trust this certificate as a root. Other Macs do not inherit this
local trust. The name is self-asserted, not an Apple-verified publisher.

**Back up before relying on this identity:** in Keychain Access → My
Certificates, export the identity **including its private key** to a
password-protected `.p12`, and keep the backup/password securely outside
the source tree and release artifacts. An exported certificate alone cannot
sign updates. Losing the key requires a new identity. Renewal or rotation
requires explicit review and updating `scripts/code_signing.py`; the builder
does not silently select a replacement with the same name.
Signatures currently have no trusted timestamp (`--timestamp=none`); do not
promise validity after certificate expiry. Renew and test the complete
app/helper/install path before then.

The fixed `certificate_pinned_v1` production profile rejects ad-hoc app/helper
signatures while preserving exact CDHash pins, runtime/hard/kill enforcement,
strict helper Library Validation and the app-only library exception, which a
CDHash Library Load Constraint narrows to the bundled libraries.
Install the app and helper together with their approved manifest. The installer
preserves enrollment and journal state. macOS may request Keychain, Full Disk
Access or other consent again after an identity change.

Build both the Rust helper and a **standalone macOS `.app` using
`pyside6-deploy`**, which invokes Nuitka internally:

```bash
# Install the non-Python release analysis tools:
brew install trivy pmd gitleaks syft
# For direct invocation, prepare the build environment manually:
python3.15 -m venv .venv-python315
.venv-python315/bin/python -m pip install -r requirements-build.txt
.venv-python315/bin/python -B -m scripts.build_production
# Default: separate ARM and Intel releases (automatically prepares Intel venv):
../../build.command
# Build only one architecture:
../../build.command --arm
../../build.command --intel
# Show full tool output instead of the default concise progress:
../../build.command --verbose
# Skip Rust and Python test suites for either build mode:
../../build.command --skip-tests
# Leave Python source formatting unchanged:
../../build.command --no-format
# Explicitly skip security and duplication analysis:
../../build.command --skip-analysis
# Skip source scanners only, retaining architecture-specific SBOMs and scans:
../../build.command --skip-source-analysis
# Set the application version for both architectures:
../../build.command --version 1.2.3
# Use an explicit build number instead of incrementing:
../../build.command --build 2026.40
# Rebuild the saved version, build and date without changing metadata:
../../build.command --use-existing-metadata
# Optional custom Intel venv destination:
../../build.command --intel --intel-python /absolute/path/to/intel-venv/bin/python
# Override the release-signing fingerprint:
../../build.command --gpg-key YOUR_FULL_40_HEX_FINGERPRINT
```

These commands run from `src/swiftguard/`. From the repository root, use
`./build.command` with the same options.

The default console output shows build milestones and analysis summaries.
Successful tool output is hidden; on failure its captured diagnostics and the
failed command are displayed. Use `-v` or `--verbose` for live tool output,
including on the Intel child build. A long-running test or compiler may be
silent between milestones in the default mode. Raw scanner reports and
metadata-only queries remain suppressed, including in verbose mode, to avoid
exposing secret matches and flooding the console.

### GitHub Actions and draft releases

The `CI` workflow runs isolated Python and Rust tests with coverage on ARM and
Intel macOS for code-changing pull requests and manual runs, plus Python lint
and type checks and Rust formatting and Clippy. On pushes to `main`, including
direct pushes, only the ARM test job runs these checks; the Intel check reports
an informational result on Linux. Release builds still test both architectures.
A separate ARM job runs the existing advisory source and dependency analysis.
When source analysis is enabled, Ruff security (`S`) findings are blocking in
both the CI analysis job and the release build. Semgrep, Gitleaks, Pysa, PMD
CPD and Trivy findings are reported as warnings and do not by themselves fail
those jobs. Missing tools, failed scanner processes, malformed reports,
invalid models and other analysis errors do fail them. The ordinary CI test,
lint, type, formatting and Clippy checks remain required gates. CodeQL and
Codacy upload findings to code scanning without a finding-count threshold;
scan, report or upload failures can still fail their workflows.
CI does not install or launch the production app or helper.
Pushes and pull requests changing only documentation skip the expensive
CI, CodeQL and Codacy jobs. This includes Markdown under `docs/` and `.github/`,
the root READMEs, `CHANGELOG.md`, `INSTALL.md`, `WHITEPAPER.md`, and the two
source-directory READMEs. `ACKNOWLEDGEMENTS.md` is embedded and rendered by
the app, so it still requires the applicable code checks. Other Markdown in
source or resource paths also requires code checks; add documentation-only
paths to the shared allowlist only after checking that no code consumes them.
A shared Linux scope job compares the actual
changed paths, not the branch name or author. Matrix jobs report each required
check through a lightweight Linux job without installing tools or running
tests; non-matrix analysis jobs are skipped. This preserves all required check
names without allocating macOS runners. Code-changing pull requests and manual
runs retain both architectures. CI fuzzing runs on those events and weekly,
not on pushes; the weekly CI run does not run the test or analysis jobs.
CodeQL and Codacy keep their own scheduled and `main` scans. If scope
detection fails, the applicable jobs run instead of skipping.
The badge workflow leaves existing snapshots untouched when CI skipped
analysis, avoiding missing-artifact downloads and badge update loops.
The opt-in helper development feature has separate CLI and privilege-gate tests;
the normal coverage suite exercises the default, production-safe feature set.
CI and release build jobs enable `PYTHONFAULTHANDLER=1` and `RUST_BACKTRACE=1`.
Python fatal signals such as SIGSEGV dump the Python stacks of all threads to
the job log, and Rust panics include a backtrace. Native C/C++ stack availability
depends on the Python build and platform; forced termination such as SIGKILL
cannot produce a fault-handler traceback. Ordinary Python test failures already
include their exception traceback.

The `CodeQL` workflow analyzes Python, Actions and manually compiled Swift.
It uploads results to GitHub code scanning and requires GitHub's default
CodeQL setup to remain disabled. The Swift analysis includes a generated copy
of installer helpers, so some locations can point to
`build/codeql/helpers.swift` rather than the tracked installer source.

`Draft signed release` is manually dispatched on `main`. It builds and tests
each architecture separately, using the existing release checks and pinned
signing identities. Both builds must succeed before a second job verifies
their signed checksums, signs a combined checksum file and creates a **draft**
GitHub Release. Publishing the draft is a separate manual review. Packages
remain self-signed and are not notarized. As in local combined builds, the
architecture-independent source analysis runs once, in the ARM job; the Intel
job uses `--skip-source-analysis` and retains its SBOM generation and scans.
Pyre publishes no Intel macOS wheel. Because user-domain trust changes need
an interactive authorization dialog, each ephemeral runner trusts the pinned
certificate for code signing only, in its admin domain. Removing that trust
also waits for authorization, so it remains until GitHub discards the runner
VM; the keychain and key files are deleted during cleanup. Release readiness
still depends on the configured secrets, environment approvals and available
runner images; verify them before relying on hosted builds.

The workflow requires a GitHub environment named `release`, restricted to
`main` and configured with required reviewers. Configure these environment
secrets yourself; never commit them or paste them into issues or chat:

- `SIGNING_P12_BASE64`: base64-encoded password-protected `.p12` containing
  the dedicated, pinned code-signing certificate and private key.
- `SIGNING_P12_PASSWORD`: that export's password.
- `GPG_PRIVATE_KEY`: ASCII-armored private key for the pinned release
  fingerprint, including the signing subkey if applicable.
- `GPG_PASSPHRASE`: its passphrase.

For example, after exporting the signing identity with its private key to a
password-protected `.p12` outside the repository, use the GitHub CLI from a
trusted Mac. Replace the path locally; do not put passwords in command
arguments or shell history:

```bash
set -o pipefail
base64 -i /absolute/path/to/signing-identity.p12 | gh secret set SIGNING_P12_BASE64 --env release --repo Lennolium/swiftGuard
gh secret set SIGNING_P12_PASSWORD --env release --repo Lennolium/swiftGuard
gpg --armor --export-secret-keys F452A2521A91043CA02D4C065BE3C31EF9DFCEA7 | gh secret set GPG_PRIVATE_KEY --env release --repo Lennolium/swiftGuard
gh secret set GPG_PASSPHRASE --env release --repo Lennolium/swiftGuard
gh secret list --env release --repo Lennolium/swiftGuard
```

The two password commands read their values interactively; the export may
also require GPG's pinentry. The list command shows names, not values. Use
`set -o pipefail` so an unsuccessful export is not masked by the following
command; if an export fails, check and replace any incorrectly stored secret.
Never paste keys or passwords into chat, workflow logs, or the repository.

The hosted runners temporarily hold these private keys. Anyone able to change
the release workflow, approve its environment, or administer its secrets can
potentially compromise them. Protect `main`, release tags, environment
approvals and administrator access; review workflow and dependency changes.
The runner is ephemeral, but GitHub Secrets are not an HSM and do not provide
the same isolation as keeping the keys offline. Do not configure production
secrets until the workflow and runner trust have been reviewed.

Before preparing a release, run **Prepare community acknowledgements** from
`main`. It reads paginated GitHub contributors, issues, pull requests,
reviews, discussions, comments and discussion replies. Human GitHub accounts
are added to the Community section without removing existing entries; the
project owner and bot accounts are excluded. Deleted accounts cannot be
attributed. The workflow opens a pull request for review and does not merge
it automatically. Review and merge it before preparing the release; if no
names are new, no pull request is created. API failures stop the workflow
without changing the document. The existing `BADGE_UPDATE_TOKEN` secret must
be able to push a branch and create a pull request, and the workflow's
`GITHUB_TOKEN` must be able to read discussions. This workflow must not be
run concurrently with an active release preparation.

Prepare a release on a clean local branch first. Allocate the version/build
once with `prepare_metadata`, commit its changes and a dated changelog section
of the form `## [1.2.3] - YYYY-MM-DD`, and merge the reviewed commit to
`main`. After CI passes, dispatch the workflow from `main` with `1.2.3`.
It checks the version and refuses inconsistent source metadata. Once both
builds and checksum verification succeed, it creates an annotated `v1.2.3`
tag on the tested commit before creating the draft. It refuses to move an
existing tag and checks that `main` still points to the tested commit before
creating the tag. This check and tag creation are not atomic; avoid merging
changes to `main` while a release is running. The builder's
`--use-existing-metadata` option uses the committed version/build/date instead
of incrementing it independently on each runner.
Review the draft, both package identities, signed checksums and release notes
before publication. Configure tag protection to prevent subsequent tag moves.
Release notes include a comparison with the latest published stable release
when one exists and its tag is an ancestor of the release commit.
The workflow depends on GitHub's `macos-15-intel` runner; verify its
availability before relying on hosted Intel releases.

For example, to allocate version `1.2.3` from `src/swiftguard/`:

```bash
.venv-python315/bin/python -B -c \
  'from datetime import UTC, datetime; from pathlib import Path; from scripts.release_metadata import prepare_metadata; print(prepare_metadata(Path.cwd(), "1.2.3", "arm64", datetime.now(UTC).date()))'
```

This modifies `release-metadata.json` and first-party version headers. Review
and commit those changes along with the changelog; do not run it twice for the
same release. The release workflow creates the version tag after its checks.

When `.venv-python315` is absent, `build.command` uses an installed
`python3.15` to create it and installs `requirements-build.txt`. With source
analysis enabled, the builder also creates a missing `.venv-analysis` and
installs `requirements-analysis.txt`. Both installations need access to the
configured Python package index. Existing environments are not recreated or
automatically updated; repair incomplete environments manually. Python,
Homebrew tools, signing identities and other system prerequisites are not
installed by this bootstrap. The Intel build retains its separate setup below.

Runtime requirements are in `requirements.txt`, including `apsw-sqlite3mc`
for authenticated encrypted event history. Its Python 3.15 macOS wheels cover
both ARM and Intel and bundle SQLite3 Multiple Ciphers with memory-only
temporary storage. The standalone app includes the APSW extension module.
`requirements-dev.txt` and
`requirements-build.txt` include the shared `requirements-test.txt`. The build
also enforces its stricter coverage minimum. Scanner dependencies remain in
`requirements-analysis.txt` and their separate environment.

New staging files, coverage reports and release artifacts are written to the
repository's git-ignored `build/` and `dist/` directories. Cargo's own
`target/` remains in the helper project. Python tool configuration lives in
`src/swiftguard/pyproject.toml`, including Pyre's settings.
Build-time Pyre logs and cache use `build/analysis/pyre/`. The Python test
suite stores Hypothesis data in `build/hypothesis/` by default; set
`HYPOTHESIS_STORAGE_DIRECTORY` to override it.

By default the build runs `ruff format` on first-party Python sources before
the tests and compilation. This modifies those files in place, including local
edits; generated resources, build output, the helper and local tooling are not
formatted. Ruff is included in `requirements-build.txt`. A formatting error
stops the build. `--no-format` skips this step, while `--skip-tests` does not.
For a combined build, formatting runs once before both architectures.
The build also runs Ruff's Bandit-inspired `S` rules, local Semgrep rules,
Gitleaks, Pysa, PMD CPD for first-party Python and Rust helper sources, and
Trivy vulnerability scans.
Ruff, Semgrep and PMD target first-party source paths rather than Python tests
or generated resources; Gitleaks scans the nonignored repository snapshot.
Ruff security findings stop both CI analysis and the release build.
Other scanner findings are displayed without stopping the build; missing tools, invalid
models and other analysis errors stop it. `--skip-analysis` explicitly skips
these source checks and SBOM generation and scanning and is logged;
`--skip-tests` does not skip them. Source analysis runs once on the host for
combined builds, before the Intel child. `--skip-source-analysis` retains SBOM
generation and scanning.
Each scanner prints `PASS` with zero findings or `WARN` with finding counts
and safe locations/rule IDs. Gitleaks never prints matched secret values.
Malformed reports and scanner execution errors stop the build; a successful
process exit alone is not treated as proof of zero findings.

Semgrep uses 30 checked-in rules (21 Python, 9 Rust) in
`src/swiftguard/scripts/analysis/semgrep.yml`. The common checks are independently
authored from standard CWE guidance, not copied Registry rules. They cover
shell and dynamic-code execution, unsafe deserialization, disabled TLS
verification, temporary-file races, unfiltered tar extraction, ECB, literal
AEAD nonces, world-writable modes, environment-controlled executable selection
and selected unchecked Rust operations.

Ten project-specific checks guard update redirect policy and version privacy,
forced helper simulation, missing JSON validation hooks, unbounded helper or
configuration reads, blocking Qt process waits, missing `O_NOFOLLOW` /
`O_CLOEXEC` flags in the helper open primitive and inherited worker
environments. These are regression checks, not proofs of complete
authentication, nonce uniqueness, path safety or control-flow correctness.
The worker checks are presence checks; they do not prove execution order or
interprocedural behavior.

The scanner uses the Semgrepignore v2 flag and one explicit repository root for
Python and Rust. Scoped rules remain active when scans target source directories
without a Git repository. Positive and negative fixtures check each rule with
absolute, relative and separate-directory targets.
Builds do not download rules or upload source code. Telemetry and version
checks are disabled. Reviewed Ruff `S314`/`S603` exceptions carry
line-specific `noqa` comments explaining their trust boundaries. Other rules
and other locations remain enabled.

Gitleaks scans a temporary snapshot of nonignored repository files, honoring
root and nested `.gitignore` files without following symlinks. It also scans
all local Git history once a `.git` repository exists; until then that step
is explicitly reported as unavailable. Findings are redacted. Its sole
configured exception is the exact public release-signing fingerprint at its
known source location, not arbitrary keys or tokens.

Each architecture generates `sbom-inputs-<architecture>.cdx.json` and
`sbom-app-<architecture>.cdx.json`, locally in its `build/<build-id>/`
directory. Trivy writes both inventories, so Trivy evaluates them as its own
SBOMs rather than as third-party files.
The input inventory uses that architecture's installed runtime dependency
metadata and the helper's `Cargo.lock`; Python build/test-only tools are
excluded, while Cargo's lockfile can include test/build dependencies.
The app inventory lists the Python distributions from Nuitka's
`compilation-report.xml`; their versions must match the installed metadata.
It adds the components Syft's binary classifiers detect in the bundle (for
example the ffmpeg libraries), the Python runtime and other bundled native
libraries. Homebrew libraries are named by formula and version, others by
file name. These native entries are generic package URLs: they document the
shipped versions, but Trivy has no advisory data to match them against.
Compilation removes package metadata from the bundle, so neither inventory
proves the exact complete shipped dependency set. Syft's online enrichment
and update checks and Trivy's telemetry and version checks are disabled.
These are local developer reports, not signed release downloads. Only the
PKG is listed in the installer's signed `SHA256SUMS`.

After writing them, each architecture scans its app inventory with
`trivy sbom` and reports the result as `Trivy app SBOM`, including the Intel
build that skips source analysis.

Artifact inspection is read-only and always runs, including with
`--skip-analysis` and `--skip-tests`. It checks signatures, hardened flags,
the exact app entitlement set, bundle symlinks/permissions and every Mach-O
object's architecture and loaded dependencies. External runtime search paths
are reported as advisory findings; external non-system loaded dependencies
and invalid artifacts stop the build. `app-inspection.json` records the
evidence and findings under `build/<build-id>/`. Before signing, external
build-time RPATHs (Homebrew paths, obsolete framework-relative paths and
`$ORIGIN`) are replaced by bundle-local `@loader_path`, preserving valid
local search paths and requiring affected `@rpath` libraries to resolve
inside the bundle. These inspections do not launch the normal app or helper.
Nuitka is told not to copy unversioned host `libssl.dylib` and
`libcrypto.dylib`, which QtNetwork would otherwise pick up from Intel Homebrew
in `/usr/local/lib`. Python's bundled `libssl.3.dylib` is unaffected, and
the Intel bundle matches the ARM bundle, where no such host copy is found.

Trivy downloads and refreshes its vulnerability database over the network;
the first download can take longer. Its Python environment scan inventories
all packages installed in the host build environment, including build tools;
the per-architecture app SBOM scan covers the Python distributions compiled
into each app, including Intel-specific ones. Bundled native libraries are
inventoried but not matched against advisories. The Rust scan covers
the helper's `Cargo.lock`. The scoped Pysa model checks data from `os.getenv`,
socket `recv` and Qt `QIODevice.readAll` reaching `os.system`,
`subprocess.run` or `subprocess.Popen`; it does not cover every source or
sink, and a finding is not necessarily exploitable. Pyre invokes Pyrefly from
the separate analysis environment, while its configuration uses
`.venv-python315` to resolve application dependencies. See
[development reference](DEVELOPMENT-REFERENCE.md#checks-and-previews) for a
model fixture and details.
Hypothesis property tests run inside the unittest/coverage suite, using
bounded generated protocol outcomes and countdown schedules with inert
services and simulated incidents.
Fuzzing is not part of the build: it needs `cargo-fuzz`, its findings are
not reproducible per run and parser behavior does not differ between
architectures. CI fuzzes every parser instead; see
[helper soak, fuzz and self-test](DEVELOPMENT-REFERENCE.md#helper-soak-fuzz-and-self-test).
After each architecture's package and checksum signature are verified, the
builder updates the version badge in the English and German root READMEs. An
ARM build also updates their uncompressed app-size badges; Intel builds leave
that size unchanged. A failed build does not update the badges for that
artifact.
The build runs the scoped Ruff security scan, not the general development
`ruff check` or its lint fixes. Even with
`--no-format`, release metadata and source version headers can still change.

Before allocating release metadata or compiling release artifacts, the build
runs the isolated helper tests through `scripts/coverage.sh --release` and
the complete Python `unittest` discovery suite through
`coverage run -m unittest discover -s tests -t . -q -b`.
Tests execute once per suite, with coverage instrumentation;
Rust retains the release profile. After both suites pass, the build compiles
the helper with its release flags (the signed build reuses this compilation)
and runs `scripts.helper_soak` for 200 rounds without random pauses against
that binary's unprivileged test server. Burst rounds retain a 0.25-second
settling interval. The soak fills all eight sockets, requires
a ninth client to be refused and shreds private canaries only; any failed
round or unexpected server denial aborts the build. Its seed is printed for
reproduction. The coverage summaries are visible with
`--verbose`; on failure, captured diagnostics are shown in either mode.
Python coverage data and HTML/JSON reports are saved under
`../../build/coverage/python/`; Rust HTML, JSON, LCOV and text reports are
under `../../build/coverage/rust/` (paths relative to `src/swiftguard/`).
Install `coverage` from `requirements-build.txt` and provision the helper's
`cargo-llvm-cov` and matching LLVM tools (see its README). Missing tools,
failed tests or failed report generation abort the build. Coverage shows which
code ran, not whether it is secure. A combined ARM/Intel build runs both suites
once on ARM; a standalone build runs them on its target architecture.
Python tests run offscreen with live-helper integration explicitly disabled.
CI and release builds print each Python test name. A test lasting more than
60 seconds emits thread tracebacks every minute, including during cleanup.
On macOS an independent watchdog also samples native thread stacks, so
Qt mutex waits remain diagnosable even when the Python GIL is blocked.
English UI assertions select English explicitly, independent of the host's
system language. The test-only Qt handler suppresses exactly the offscreen
plugin's unsupported `raise()` and `propagateSizeHints()` warnings; all other
Qt diagnostics remain visible and native-platform handlers are unchanged.
Any nonzero test exit prints the captured diagnostics and aborts the build
without retrying. `--skip-tests` skips both suites, coverage and the soak, but artifact verification
and signing still run for each build. Use `--intel` without `--skip-tests` to
exercise the suites on Intel explicitly.

Live connections require authenticated `LOGIN` release fields matching both
the app version and build. This compatibility check does not replace native
identity, exact CDHash, capability or action authorization checks. Health polls
run every 60 seconds on a separate connection; see the
[helper reference](HELPER-REFERENCE.md#incident-ownership-and-helper-integration)
for authentication, reuse and timeout limits. The Full Disk Access guidance
dialog rechecks access every two seconds only while it is open.

The build prints architecture-labelled milestones before each major phase.
In an interactive terminal, milestones are bold cyan, completions bold
green, and command failures bold red. Redirected output stays plain; set
`NO_COLOR=1` to disable the emphasis in the terminal too.
Successful compiler output is hidden by default; `--verbose` displays it live.
The Intel child forwards progress output to its parent, with tool-output
visibility controlled by the same verbosity setting. Failed commands report
their exit code and retain their diagnostics.

`release-metadata.json` is the release source of truth. An ARM build advances
the annual build counter once (`2026.1`, `2026.2`, then `2027.1`) and records
the current UTC date. Intel builds reuse that saved version, build and date;
the default combined build therefore does not increment twice. Intel-only
builds never advance the counter. Set `--version MAJOR.MINOR.PATCH`
on the ARM build; omitting it keeps the current application version.
Use `--build YEAR.COUNTER` to select an explicit build number on either
architecture. The number must not be lower than the saved build. Reusing the
same build and version preserves the saved date; a new identity records today's
UTC date. Combined builds forward the explicit number to Intel.
`--build` and `--use-existing-metadata` are mutually exclusive.
Commit the synchronized `release-metadata.json` and source headers to make
the identity available remotely; the release workflow already rebuilds that
committed identity with `--use-existing-metadata`.
Numbers are allocated before compilation, so failed build attempts can leave
gaps. Do not run multiple release builds concurrently in the same source tree.
The builder synchronizes the existing version/build/date headers in first-party
app and helper Python sources, scripts and tests, excluding generated resources,
dependencies and old artifacts. Both allocation and existing-metadata checks
cover the helper headers. Those headers are metadata assignments after the module
docstring, not text replacements inside documentation or examples.
The same values feed the runtime/About display, compiled app, bundle metadata
and development bundle. PKG version metadata comes from its actual app bundle.
The helper's independent Cargo/protocol versions are not application versions.
Each release directory contains `swiftGuard-arm64.pkg` or
`swiftGuard-x86_64.pkg`, without a random suffix in the package filename.

Before signing, the builder copies `ACKNOWLEDGEMENTS.md` and `LICENSE` to
`Contents/Resources`. It downloads hash-pinned QtBase, QtImageFormats,
QtMultimedia, QtSvg and PySide 6.12.1 sources, FFmpeg 9.0.2, the Qt 6.12.1
supermodule with its provisioning recipes, Python 3.15.2, APSW 3.54.1.0 and
SQLite3 Multiple Ciphers 2.7.1 to `dist/<build-id>/third-party-sources`.
Only verbatim license, attribution and referenced license files are copied
to `Contents/Resources/ThirdParty/Notices`; source archives remain outside
the signed app and installer. `sources.json` records upstream URLs and
SHA-256 hashes. Build information records wheel versions and the FFmpeg
configuration strings actually embedded in the architecture's libraries.
The builder rejects missing downloads, hash mismatches, unexpected Qt/PySide
versions and unexpected FFmpeg payloads. Version updates require review
and new source hashes.
`requirements-build.txt` pins PySide6 and APSW to these source-covered
versions, and the release workflow pins Python to 3.15.2, so newer releases
cannot silently change the packaged runtime.

The release workflow verifies each architecture's signed package and source
checksums, requires identical common source archives, and combines them with
both build records into one `third-party-sources.tar.gz` download
on the existing release. Final GPG-signed `SHA256SUMS` covers both PKGs and
this source download. Users do not need to download sources to install.

This collection is **not a complete notice or corresponding-source
determination**. The official PySide wheels lack the complete Qt notices and
do not establish the exact source revisions, patches or configuration used
to build their Qt/FFmpeg binaries. Before publishing, verify that provenance,
identify any missing build materials and provide remaining applicable notices
and sources. Python source license files and source-embedded copyright and
license comments from Python, FFmpeg and SQLite cipher C code
are retained alongside the Qt notices; installed runtime distributions'
license metadata is copied verbatim as well. Cargo license and copyright
files come from the locked macOS dependency graph, conservatively including
build/test crates, and are kept under `ThirdParty/Notices/rust`.
Verify source and build instructions permit recipients to rebuild,
re-sign and install modified versions without distributing private keys.
The builder warns about the outstanding review; it does not certify
compliance. See `ACKNOWLEDGEMENTS.md` for the inspected release inventory.

The builder excludes both the unused PDF image plugin and its native QtPdf
library by their Nuitka DLL destination paths. Excluding the plugin alone
does not guarantee removal of its collected native dependencies.
It rejects the plugin, bare QtPdf library or QtPdf framework in the
bundle; verify this against each newly built artifact. The other image,
multimedia and TLS plugins are retained.
Countdown audio selects the bundled native macOS (`darwin`) multimedia
backend before media objects are constructed. FFmpeg renderer teardown
can deadlock PySide's Python GIL against Qt's QObject mutex during UI
updates or shutdown; the native backend preserves device routing without
that renderer path.

The standard release build requires GPG and the private signing key matching
the default fingerprint configured in `scripts/build_production.py`.
The release workflow reuses GnuPG 2.5.24 or newer on the runner. The runner's
2.5.21 is also accepted specifically for our isolated, fingerprint-pinned
key import and detached signing/verification. Both signing jobs disable
Dirmngr, automatic key retrieval/import and smartcards. The known fixes
after 2.5.21 affecting DNS/LDAP, X.509 debug, smartcards, TOFU and designated
revocation imports do not justify enabling those paths on that version.
This is not a general recommendation to use 2.5.21 for arbitrary keys or
network operations. Other versions are installed only after checking
compatible Homebrew bottles for their dependency tree.
Missing bottles fail early instead of compiling tools from source.
Syft 1.57.2 and Trivy 0.77.0 are downloaded from their official GitHub
releases for each architecture and verified against SHA-256 digests pinned in
`.github/scripts/install-release-tools.sh`. No tests, package analyses or
signature checks are omitted. Trivy is required on both architectures for
SBOM generation and package scanning even when source analysis runs only on ARM.
It creates `SHA256SUMS` for the final architecture-labelled PKG and the
separate source files, plus an ASCII
armored detached signature `SHA256SUMS.asc`, then verifies the signature.
Missing keys or failed signing/verification fail the build; the private key
is never generated, copied or exported by the build. Publishing the PKG alone
is not a complete signed release. Publish both verification files alongside it,
and publish the public-key fingerprint through an independently trusted channel.
Recipients first authenticate/import the release public key, then run:

```bash
gpg --verify SHA256SUMS.asc SHA256SUMS
shasum -a 256 -c SHA256SUMS
```

SBOM and inspection reports remain local. The build does not generate
`AUDIT-SHA256SUMS` or its signature. The release publishes both PKGs,
`third-party-sources.tar.gz`, `SHA256SUMS` and `SHA256SUMS.asc`.

Release and badge-snapshot workflows share the `swiftguard-main-writes`
concurrency group with `queue: max`. Badge updates wait for their PR checks
and merge synchronously while holding that workflow slot; they never leave
an asynchronous auto-merge behind. After entering the shared queue, a release
selects the current `main` commit once and pins both builds, release notes and
tag creation to it. The final checks still reject any subsequent change to
`main`, including manual merges. Do not manually merge other PRs during a
release. Queued runs do not occupy runners; GitHub permits up to 100 pending
runs in this group.

An untrusted checksum alone does not establish provenance; GPG does not provide
Apple notarization or Gatekeeper approval.

#### GPG passphrase prompts

The builder sets `GPG_TTY` to its actual terminal when one is attached. After
restarting/upgrading `gpg-agent`, a previously cached passphrase may need to be
entered again. A terminal-only pinentry cannot reliably show this prompt from
Finder or an IDE without a terminal. For graphical builds, install
`pinentry-mac` separately and configure its absolute executable path with
`pinentry-program` in `~/.gnupg/gpg-agent.conf` (on Apple Silicon Homebrew this
is usually `/opt/homebrew/bin/pinentry-mac`). Then run
`gpgconf --kill gpg-agent`; GPG starts the agent again on demand.
Check that the configured executable still exists after Homebrew upgrades.
`gpg: signing failed: No such file or directory` can indicate a missing
pinentry executable or unavailable terminal; it does not prove a missing key.
The build never weakens passphrase protection, supplies a passphrase itself,
changes agent configuration or installs pinentry automatically. Signing
failures stop the release with an explicit diagnostic.

#### Separate Intel artifacts

Without architecture flags, the Apple Silicon host builds arm64 followed by
x86_64, each with its own helper pins, PKG, checksums and signature.
`--arm` builds only arm64; `--intel` builds only x86_64, re-executing the
builder with Intel Python through Rosetta when necessary. These flags are
mutually exclusive. An Intel host can run `--intel`, not an ARM/combined build.
Rosetta must already
be installed; the script never installs it. If the Intel venv is missing, it
finds an installed Intel-capable Python 3.12+ (including python.org universal2
installations), creates the separate venv (default `.venv-intel-python315`),
and installs missing dependencies from `requirements-build.txt`.
An existing incomplete venv is not overwritten. If the active Rust lacks the
Intel standard library, setup downloads the official Rustup bootstrap over HTTPS,
checks its published SHA-256, and installs a minimal stable toolchain with the
`x86_64-apple-darwin` target under `../../build/intel-rust`. The Intel child build
explicitly uses this toolchain, including Cargo's compiler subprocess.
Homebrew Rust, shell profiles and the user's global Rustup state are untouched.
Python itself and Rosetta are not installed automatically.
`requirements.txt` selects `cryptography>=50,<60` on ARM and
`cryptography>=48.0.1,<49` on macOS Intel. Upstream removed macOS Intel
support in version 49; 48.0.1 is the last Intel wheel and does not include
the fixes in 49 and 50 for CVE-2026-69248, CVE-2026-69249 and
CVE-2026-69247. Current application imports use Fernet and HKDF, not PKCS#7
decryption or the affected `cryptography` X.509 path verification APIs. SMTP TLS uses
Python's `ssl` transport, not those verification APIs. The dependency
regression test flags new explicit `cryptography` imports for reassessment;
it does not cover dynamic imports, transitive calls or establish the absence
of all exposure. These CVEs are not fixed on Intel; reassess Intel distribution
and dependency support before each release.
The builder checks declared
build requirements offline; on an outdated ARM environment, install
`requirements-build.txt` before retrying. It updates an incomplete or
incompatible Intel environment during preparation.
Intel Python/deploy tools
are explicitly launched as x86_64; Rust cross-compiles the helper for Intel.
Actual Intel hardware validation is still required; Rosetta is not proof of
Intel platform support.

Run as a regular user with Xcode Command Line Tools and Cargo available.
The sibling `../swiftguardhelper` checkout and its locked dependencies are
required. The builder never runs `sudo`, installs a daemon, accesses settings
or starts normal monitoring. Build dependencies are explicit; deployment uses
`--no-install`. Both the build requirements and generated deploy configuration
pin Nuitka to 4.4.2. Nuitka 4.4 introduced official Python 3.15 support;
successful builds do not replace validation of the compiled app on ARM and
Intel hardware.

Each build creates a fresh `../../build/<id>/source` staging tree and
`../../dist/<id>/swiftGuard.app`, signed `swiftguardhelper`, compilation report,
and, **only after all checks pass**, `production-manifest.json`.
No configuration, credentials or virtual environment are copied from the
project root. The helper is signed first, its exact CDHash is compiled into
the app, and the final signed app CDHash is recorded for explicit administrator
authorization. Onefile extraction and live-source Python launchers are not used.
The build compiles Qt resources in staging, not over the development assets.
It preserves build work for diagnosis rather than deleting existing output.

The compiled `--verify-build` entry point verifies
the native Qt application initialization and the production logging setup
using temporary files. It verifies that a startup record reaches disk and
cleans up its handlers and files. Fault-handler `EPERM` follows the same
explicit warning path as normal startup; other logging errors fail the build.
This runs after signing on each build architecture, even with `--skip-tests`.
It checks startup logging and imports, not installed permissions or live
monitoring. The remaining checks cover
imports, embedded resources, native bridge availability and the shared SMTP
worker launch with an invalid, network-free request without constructing
the monitored interface, monitoring hardware, prompting for permissions, using Keychain
or contacting a helper. It checks actual import paths rather than assuming
Nuitka reproduces CPython's `sys.flags.isolated` value.

**Library Validation tradeoff:** Apple permits non-system libraries under
Library Validation only with the executable's Apple Team ID. Ad-hoc signatures
have no Team ID; re-signing Python and Qt ad hoc does not solve this.
Self-signed certificates do not provide an Apple-authenticated Team ID either.
Rebuilding every
third-party dependency statically would be a different packaging architecture,
not a switch in pyside6-deploy. Therefore this explicitly selected no-account
profile grants `com.apple.security.cs.disable-library-validation` **only to
the app**, not the helper. It also declares camera access for the existing
optional photo feature; normal macOS user consent is still required.
It also declares `com.apple.security.personal-information.location` on the
app: macOS otherwise suppresses the location prompt under Hardened Runtime
even when the required usage descriptions are present. No location or camera
entitlement is granted to the helper.

The app signature narrows that exception with a Library Load Constraint
(enforced from macOS 14, the minimum permitted version): a CDHash allowlist
of every Mach-O library and plug-in inside the bundle, for each architecture.
dyld refuses any other non-OS library. This covers a replaced library in a
copied bundle as well as third-party plug-ins that macOS frameworks would load
into the process, for example legacy CoreMediaIO DAL camera plug-ins; such
plug-ins do not work with swiftGuard. macOS's own libraries are always
allowed. The build signs all nested code first, then signs the app with
`--library-constraint` and `--enforce-constraint-validity`. Artifact
inspection recomputes the allowlist from the signed bundle and compares its
hash with the constraint slot of the app signature; a missing or different
constraint stops the build. The constraint does not restrict what loaded,
allowed code does. See [Apple's explanation and availability](https://developer.apple.com/videos/play/wwdc2023/10266/)
and `man codesign`.

Hardened Runtime, hard/kill signature enforcement, no debugger/JIT/unsigned-code
or DYLD-environment entitlements, isolated Python imports and root-protected
installation remain required. Before importing the UI, production startup
rejects external Python paths, strips Python/Qt/QML/OpenSSL loader overrides
and TLS key-log environment configuration, and fixes Qt's plug-in search roots
to the bundled plug-ins only. It also changes the working directory to `/`
and limits the fallback search of `ctypes.util.find_library` to `/usr/lib`
and `/System/Library/Frameworks`. Otherwise a `libSecurity.dylib` in the
working directory, `~/lib` or a Homebrew prefix would be loaded in place of
the Security framework that keyring opens by name. The build-time
verification imports keyring's macOS backend directly, because keyring
itself hides a failed backend import. OpenSSL configuration is explicitly
disabled and provider/engine paths are bounded to the bundle, rather than
inheriting the bundled libraries' original Homebrew defaults.
Python TLS uses macOS's shipped
`/etc/ssl/cert.pem`, not a development machine's Homebrew certificate directory
or caller-supplied SSL environment overrides. This is the OS PEM certificate
set, not a live import of custom certificates from the user's Keychain.
The app does not set
the additional `CS_RESTRICT` flag: in the existing no-Team-ID profile it blocks the loader's
bundle-relative `@executable_path` dependencies. Hardened Runtime still denies
DYLD-environment injection. The helper retains explicit restriction and Library
Validation. None of these safeguards makes the app-only exception equivalent
to Library Validation or protects against arbitrary code execution inside the
authorized process.

Sources: [Apple's Library Validation rules](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.cs.disable-library-validation),
[Apple's DYLD-environment entitlement](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.cs.allow-dyld-environment-variables),
[Apple's signing trust model](https://developer.apple.com/library/archive/technotes/tn2206/_index.html),
and [another dynamic-runtime packager's ad-hoc constraints](https://www.electron.build/docs/features/code-signing/code-signing-mac/).
No system-wide Gatekeeper, SIP, AMFI or signature checks are disabled.

Build output is **not installed or automatically trusted**. The protected
production location is
`/Library/Application Support/dev.lennolium.swiftguard/swiftGuard.app`,
not an app under the normally group-writable `/Applications` directory.
Opening the generated PKG and approving its administrator prompt runs the
installer, which verifies artifacts and records the new pins automatically;
no separate manual pin replacement is required. See the [helper README](../../src/swiftguardhelper/README.md).
Existing development services and the persistent replay journal remain untouched
by building. Every rebuilt app needs renewed administrator authorization.
The self-signed certificate and exact-build pins do not provide an
Apple-verified publisher identity, notarization or frictionless Gatekeeper
distribution.

### Native macOS Installer package (no Developer ID)

Build the standalone app, helper and native Installer package together:

```bash
../../build.command
# Equivalent:
.venv-python315/bin/python -B -m scripts.build_production
```

The central icon template is `resources/assets/branding/app-icon.svg`. The production build renders
transparent PNGs and a multi-resolution ICNS icon, passes that icon to the
compiler, sets `CFBundleIconFile` before signing, and includes the SVG in Qt's
compiled resources for the application icon. The default PySide icon is removed
from the final bundle; installer pages have no logo.
Generated icons are build artifacts; replace the
SVG to change the artwork. The PKG file retains Apple's standard package icon.
The headless helper remains a standalone executable, not an app bundle; its
structure, entitlements and identity checks are unchanged for branding.

`build.command` can also be opened from Finder on the developer's Mac.
To package an already built release separately:

```bash
.venv-python315/bin/python -B -m scripts.build_pkg "$PWD/../../dist/<id>"
```

The build-side API is `build_package(release: Path, work: Path) -> Path`
in `scripts.build_pkg`. Both paths must be absolute. It compiles a small native
Swift installer, signs it with the dedicated certificate, Hardened Runtime and strict Library
Validation, and uses Apple's `pkgbuild` and `productbuild`. Those tools are
needed **only on the developer's Mac**. Packaging does not install or launch
the app/helper, modify Keychain, or change any live service. Output is a fresh
Apple-unsigned `swiftGuard-<architecture>-<id>.pkg` alongside existing artifacts.
The standalone package builder does not create GPG release signatures;
use the complete production build for signed release checksums.
Localized welcome and completion pages use system-font typography and the
version/build from the packaged app's `Info.plist`. A separate native Installer
license step displays the complete, unchanged root `LICENSE`; no additional
license terms are introduced.
The package targets the build Mac's architecture. Installer permits macOS 14
and newer; swiftGuard supports macOS 15 and newer. At startup, before it
constructs FileVault or monitoring services, the app warns below macOS 15 and
exits below macOS 14 or when it cannot determine the version.
Every Mach-O slice in the complete app and helper is still inspected;
missing deployment metadata or non-macOS platforms fail the package build.
The build reports the highest bundled requirement separately from this
installer policy. The app's declared bundle minimum and installer gate are
`14.0`, but Python, PySide and Qt executables or libraries can require newer
macOS symbols. The package does not lower or patch their deployment targets,
so a library may prevent startup before the version warning can be logged.
Finder's bundle minimum is not proof of runtime compatibility. The app's
explicit Nuitka minimum-version option and final `LSMinimumSystemVersion`
are both `14.0`, matching the installer policy; the helper is also compiled
with `MACOSX_DEPLOYMENT_TARGET=14.0`. GUI, multimedia and other runtime paths
must be validated on supported macOS versions; installation eligibility alone
does not establish compatibility.
`minimum_system_version(release: Path) -> str` returns the highest bundled
deployment target.

Before replacing code, the authorized installer checks the protected canonical
executable and finds its running instances using kernel process enumeration,
independently of root's GUI session, then sends SIGTERM even when protection is
active. It does not signal a process based only on an unverified app directory.
The installer asks the user to quit that app before retrying. The app's signal
handler performs cleanup. The installer uses no Apple Events, app-authentication
prompt or name-based process killing. It waits up to 30 seconds; failure aborts
replacement rather than force-killing the app. It checks again immediately
before the artifact exchange. The helper is stopped separately through launchd.

**For the recipient:** log in as the person who will use swiftGuard,
then double-click the PKG and approve the administrator
prompt. Installer has English and German welcome/completion pages.
Python, Terminal, Xcode, Cargo and runtime developer tools are not required.
Open **swiftGuard** in Finder → Applications afterward. This is a fixed
symbolic link to the root-protected canonical app, not another executable
launcher. An existing app directory at exactly `/Applications/swiftGuard.app` is
replaced as disclosed on the welcome page. The directory is moved into a private
replacement stage without executing its contents. After successful service
registration it is removed with bounded descriptor-relative traversal that
does not follow symbolic links or cross filesystems. Unexpected files or
links to other destinations are rejected. The installer never launches the
user app as root.
The approved console user enrolls automatically on the app's first normal
authenticated helper connection; no manual keys or encryption setup are needed.

This remains an **unsigned PKG with self-signed contents**, not Apple
Developer ID signing or notarization. Gatekeeper can require explicit
confirmation in System Settings → Privacy & Security → Open Anyway, for the
package and/or app. Availability and wording depend on macOS and local policy;
administratively managed Macs may refuse local approval. Approve only builds
from a trusted source. No Gatekeeper, quarantine, SIP or AMFI bypass is used.
The package is not proof of publisher identity.
Its self-signed driver and embedded digest do not authenticate the package or
its installation scripts before they execute. Verify the signed package
checksum as described in [INSTALL.md](../../INSTALL.md) and protect the
verified package from replacement until Installer consumes it; same-user
replacement after verification is not prevented by the package itself.

The native root installer uses a unique root-owned protected payload stage,
an embedded exact manifest digest, no-follow owner/mode/ACL checks, strict
CDHash verification and the pinned helper's existing production verifiers.
It shares the production installation lock, checks the logged-in console UID
with SystemConfiguration and the native account database, and grants only a
root-protected enrollment permit for that UID. Existing enrollment records and
the replay journal are preserved. Pending or conflicting enrollment state
fails closed rather than silently resetting trust.

The installed `production-trust.json` uses schema version 2 and records the
administrator-approved console UID as `service_uid`. The release manifest
uses schema version 1. After reboot, the helper waits for this user before
creating its socket or accepting actions, then validates the user's home.
`KeepAlive` remains false.

All artifacts are validated before the helper is stopped. The installer uses
`launchd` with `KeepAlive=false`.
The daemon plist includes `AssociatedBundleIdentifiers` pointing to
`dev.lennolium.swiftguard` as descriptive association metadata, not
authentication. Ad-hoc signing has no Apple Team ID, so macOS UI attribution
is not guaranteed; no fabricated TeamIdentifier or broader entitlement is added.
App, helper and daemon plist replacements precede the final trust-pin commit.
If installation fails across artifacts, the installer attempts to stop the
service and reports whether it stopped. It does not roll back automatically;
protected stages remain available for administrator recovery. Successful
installation removes staged payloads and the replaced app bundle using
descriptor-relative, no-follow traversal. Cleanup failure is reported
separately from service registration.
Reinstall a freshly built approved package after resolving the reported cause;
do not delete or reset the journal or enrollment records.

Native `install-driver --check` reports its compiled plan without touching
installed paths, including the exact daemon dictionary also used by installation.
The native fixture compares that dictionary with the canonical helper plist.
Both installer paths set `ProcessType=Standard`. The native `--check` output
uses the same daemon configuration as installation, and its fixture compares
that configuration with the canonical helper plist. Install the PKG to apply it.
`--fixture-native PATH` validates a bounded manifest fixture
as a non-root user only. `--fixture-filesystem OP PATH` exercises runtime,
private-stage or cleanup checks on isolated user-owned directories only.
These are diagnostics, not installation commands.
The isolated packaging tests compile and run those inert modes only; no live
installation, bootstrap, protection or Keychain test is performed.
Source-order regressions cover the installer validation/staging/publication
handoffs and maintenance authorization, service-lock ownership and restart
ordering. These phase boundaries retain the outer transaction locks and the
existing recovery behavior; they do not authorize independent entry points.
