#!/bin/sh
# Instrument only isolated tests; never install or contact the live daemon.
set -eu

if [ "$#" -gt 0 ] && [ "$1" = "--release" ]; then
    shift
    RELEASE=--release
else
    RELEASE=
fi
if [ "$#" -eq 2 ] && [ "$1" = "--target" ] \
    && [ "$2" = "x86_64-apple-darwin" ]; then
    TARGET=$2
    shift 2
else
    TARGET=
fi
[ "$#" -eq 0 ] || {
    echo "Usage: sh scripts/coverage.sh [--release] [--target x86_64-apple-darwin]" >&2
    exit 1
}
[ "$(id -u)" -ne 0 ] || {
    echo "Run coverage as the ordinary user, never with sudo." >&2
    exit 1
}
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
cd "$ROOT"
CARGO_TARGET_DIR=${CARGO_TARGET_DIR:-"$ROOT/target/coverage-isolated"}
export CARGO_TARGET_DIR

if ! cargo llvm-cov --version >/dev/null 2>&1; then
    echo "Missing runner: cargo install cargo-llvm-cov --locked" >&2
    exit 1
fi

set --
if [ -n "$RELEASE" ]; then
    set -- "$@" "$RELEASE"
fi
if [ -n "$TARGET" ]; then
    set -- "$@" --target "$TARGET"
fi

# Homebrew Rust has no rustup llvm-tools component. Respect explicit overrides.
if [ -z "${LLVM_COV-}" ] && [ -z "${LLVM_PROFDATA-}" ] \
    && command -v brew >/dev/null 2>&1; then
    if LLVM_PREFIX=$(brew --prefix llvm 2>/dev/null); then
        LLVM_COV="$LLVM_PREFIX/bin/llvm-cov"
        LLVM_PROFDATA="$LLVM_PREFIX/bin/llvm-profdata"
        export LLVM_COV LLVM_PROFDATA
    fi
fi

# Keep test support out of the denominator, not untested helper modules.
IGNORE='(^|/)tests/'
REPORT="$(CDPATH= cd -- "$ROOT/../.." && pwd -P)/build/coverage/rust"
mkdir -p "$REPORT"
echo "Collecting fresh helper coverage (no installed-helper access)."
cargo llvm-cov clean --workspace --locked
cargo llvm-cov "$@" --locked --all-targets --no-report
cargo llvm-cov report "$@" --ignore-filename-regex "$IGNORE" \
    --html --output-dir "$REPORT"
cargo llvm-cov report "$@" --ignore-filename-regex "$IGNORE" \
    --json --output-path "$REPORT/coverage.json"
cargo llvm-cov report "$@" --ignore-filename-regex "$IGNORE" \
    --lcov --output-path "$REPORT/lcov.info"
cargo llvm-cov report "$@" --ignore-filename-regex "$IGNORE" \
    > "$REPORT/summary.txt"
cat "$REPORT/summary.txt"
printf '\nHTML: %s/html/index.html\nJSON: %s/coverage.json\nLCOV: %s/lcov.info\n' \
    "$REPORT" "$REPORT" "$REPORT"
echo "Coverage measures executed code, not security or assertion quality."
