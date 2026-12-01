#!/bin/sh
# Build as the logged-in user; capture the fixed deployment code before approval.
set -eu
[ "$(/usr/bin/uname -s)" = Darwin ] || { echo 'macOS required' >&2; exit 1; }
[ "$(/usr/bin/id -u)" -ne 0 ] || { echo 'Run without sudo; only installation elevates' >&2; exit 1; }
case "$#:${1-}" in
    0:|1:--gui) ;;
    *) echo 'Usage: sh scripts/install_development.sh [--gui]' >&2; exit 1 ;;
esac
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
cd "$ROOT"
cargo build --locked --release --no-default-features --features development-service
SOURCE="$ROOT/target/release/swiftguardhelper"
DIGEST=$(/usr/bin/shasum -a 256 "$SOURCE" | /usr/bin/awk '{print $1}')
case "$DIGEST" in ''|*[!0-9a-f]*) echo 'Cannot read helper digest' >&2; exit 1 ;; esac
[ "${#DIGEST}" -eq 64 ] || exit 1
# Capture before approval; the privileged interpreter never reads this file.
PAYLOAD=$(/bin/cat "$ROOT/scripts/install_production.py")
[ -n "$PAYLOAD" ] || exit 1
if [ -x /Library/Developer/CommandLineTools/usr/bin/python3 ]; then
    DEVELOPER_TOOLS=/Library/Developer/CommandLineTools
else
    DEVELOPER_TOOLS=$(/usr/bin/xcode-select -p)
fi
PYTHON=$(/usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin \
    /usr/bin/perl "$ROOT/scripts/validate_python.pl" "$DEVELOPER_TOOLS") || {
    echo 'Unsafe developer-tools Python; install or repair root-protected Command Line Tools.' >&2
    exit 1
}
# Documents may be inaccessible to root under macOS TCC.
umask 077
TRANSFER=$(/usr/bin/mktemp -d /Users/Shared/swiftguard-install.XXXXXX)
cleanup_transfer() {
    /bin/rm -f "$TRANSFER/helper"
    /bin/rmdir "$TRANSFER"
}
trap cleanup_transfer EXIT
/bin/cp "$SOURCE" "$TRANSFER/helper"
echo "Installing development-only helper with SHA-256 $DIGEST; no journal reset or protection action."
if [ "${1-}" = --gui ]; then
    /usr/bin/osascript - "$PAYLOAD" "$TRANSFER/helper" "$DIGEST" "$PYTHON" <<'APPLESCRIPT'
on run argv
    set commandText to "/usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin " & quoted form of item 4 of argv & " -I -S -c " & quoted form of item 1 of argv & " --development " & quoted form of item 2 of argv & " " & quoted form of item 3 of argv
    return do shell script commandText with administrator privileges
end run
APPLESCRIPT
else
    /usr/bin/sudo /usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin "$PYTHON" -I -S -c "$PAYLOAD" --development "$TRANSFER/helper" "$DIGEST"
fi
