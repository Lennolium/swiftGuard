#!/bin/sh
# Explicit administrator approval of exactly one previously built release.
set -eu
[ "$#" -eq 1 ] || {
    echo 'Usage: sh scripts/install_production.sh /absolute/path/to/dist/buildid' >&2
    exit 1
}
case "$1" in /*) ;; *) echo 'Absolute release directory required' >&2; exit 1 ;; esac
[ "$(/usr/bin/uname -s)" = Darwin ] || exit 1
[ "$(/usr/bin/id -u)" -ne 0 ] || { echo 'Run without sudo; only installation elevates' >&2; exit 1; }
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
DIGEST=$(/usr/bin/shasum -a 256 "$1/production-manifest.json" | /usr/bin/awk '{print $1}')
case "$DIGEST" in ''|*[!0-9a-f]*) echo 'Cannot read release manifest' >&2; exit 1 ;; esac
[ "${#DIGEST}" -eq 64 ] || exit 1
# Capture before approval; the privileged interpreter never reads this file.
PAYLOAD=$(/bin/cat "$ROOT/install_production.py")
[ -n "$PAYLOAD" ] || exit 1
if [ -x /Library/Developer/CommandLineTools/usr/bin/python3 ]; then
    DEVELOPER_TOOLS=/Library/Developer/CommandLineTools
else
    DEVELOPER_TOOLS=$(/usr/bin/xcode-select -p)
fi
PYTHON=$(/usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin \
    /usr/bin/perl "$ROOT/validate_python.pl" "$DEVELOPER_TOOLS") || {
    echo 'Unsafe developer-tools Python; install or repair root-protected Command Line Tools.' >&2
    exit 1
}
echo 'Approve installation of this exact local signed build; no protection action is requested.'
echo "Release manifest SHA-256: $DIGEST"
exec /usr/bin/sudo /usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin "$PYTHON" -I -S -c "$PAYLOAD" "$1" "$DIGEST"
