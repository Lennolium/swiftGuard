#!/bin/sh
# Explicit administrator approval of exactly one previously built release.
set -eu
[ "$#" -eq 1 ] || {
    echo "Usage: sh scripts/install_production.sh /absolute/path/to/dist/buildid" >&2
    exit 1
}
case "$1" in /*) ;; *) echo "Absolute release directory required" >&2; exit 1 ;; esac
[ "$(/usr/bin/uname -s)" = Darwin ] || exit 1
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
DIGEST=$(/usr/bin/shasum -a 256 "$1/production-manifest.json" | /usr/bin/awk '{print $1}')
case "$DIGEST" in ''|*[!0-9a-f]*) echo "Cannot read release manifest" >&2; exit 1 ;; esac
[ "${#DIGEST}" -eq 64 ] || exit 1
echo "Approve installation of this exact local signed build; no protection action is requested."
echo "Release manifest SHA-256: $DIGEST"
if [ "$(/usr/bin/id -u)" -eq 0 ]; then
    exec /usr/bin/python3 -I "$ROOT/install_production.py" "$1" "$DIGEST"
fi
exec /usr/bin/sudo /usr/bin/python3 -I "$ROOT/install_production.py" "$1" "$DIGEST"
