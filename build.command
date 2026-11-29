#!/bin/sh
set -eu
VERBOSE=0
for arg in "$@"; do
    case "$arg" in
        -v|--verbose) VERBOSE=1 ;;
    esac
done
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$ROOT/src/swiftguard"
if [ ! -x ".venv-python315/bin/python" ]; then
    if [ -e ".venv-python315" ] || [ -L ".venv-python315" ]; then
        printf '%s\n' "Incomplete build environment: .venv-python315; repair it before retrying." >&2
        exit 1
    fi
    if [ "$(/usr/bin/id -u)" -eq 0 ]; then
        printf '%s\n' "Build as a regular user, never root." >&2
        exit 1
    fi
    if ! command -v python3.15 >/dev/null 2>&1; then
        printf '%s\n' "Python 3.15 is required to create .venv-python315; install it and retry." >&2
        exit 1
    fi
    printf '%s\n' "==> Creating .venv-python315 with Python 3.15"
    python3.15 -m venv .venv-python315
    printf '%s\n' "==> Installing build dependencies in .venv-python315"
    if [ "$VERBOSE" -eq 1 ]; then
        if ! ".venv-python315/bin/python" -m pip install -r requirements-build.txt; then
            printf '%s\n' "Build dependency installation failed; repair .venv-python315 and retry." >&2
            exit 1
        fi
    else
        LOG=$(/usr/bin/mktemp "${TMPDIR:-/tmp}/swiftguard-build.XXXXXXXX")
        trap '/bin/rm -f -- "$LOG"' EXIT
        trap 'exit 1' HUP INT TERM
        if ! ".venv-python315/bin/python" -m pip install -r requirements-build.txt >"$LOG" 2>&1; then
            /bin/cat "$LOG" >&2
            printf '%s\n' "Build dependency installation failed; repair .venv-python315 and retry." >&2
            exit 1
        fi
        /bin/rm -f -- "$LOG"
        trap - EXIT HUP INT TERM
    fi
fi
exec ".venv-python315/bin/python" -B -u -m scripts.build_production "$@"
