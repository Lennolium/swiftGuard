#!/bin/sh
# Build as the logged-in user; elevate only the fixed deployment step.
set -eu

LABEL=dev.lennolium.swiftguardhelper
BINARY=/Library/PrivilegedHelperTools/swiftGuardhelper
LEGACY_BINARY=/Library/PrivilegedHelperTools/dev.lennolium.swiftguardhelper
PLIST=/Library/LaunchDaemons/dev.lennolium.swiftguardhelper.plist
STATE='/Library/Application Support/dev.lennolium.swiftguard/helper-state'

if [ "${1-}" = "--install-built" ]; then
    [ "$#" -eq 4 ] && [ "$(/usr/bin/id -u)" -eq 0 ] || exit 1
    SOURCE=$2
    TEMPLATE=$3
    DIGEST=$4
    for directory in /Library /Library/PrivilegedHelperTools /Library/LaunchDaemons; do
        [ -d "$directory" ] && [ ! -L "$directory" ] || {
            echo "Unsafe deployment directory: $directory" >&2; exit 1;
        }
        [ "$(/usr/bin/stat -f '%u' "$directory")" = 0 ] || exit 1
        mode=$(/usr/bin/stat -f '%OLp' "$directory")
        [ "$((0$mode & 0022))" -eq 0 ] || {
            echo "Writable deployment directory: $directory" >&2; exit 1;
        }
    done
    for target in "$BINARY" "$LEGACY_BINARY" "$PLIST"; do
        [ ! -L "$target" ] || { echo "Refusing deployment symlink" >&2; exit 1; }
        if [ -e "$target" ]; then
            [ -f "$target" ] && [ "$(/usr/bin/stat -f '%u' "$target")" = 0 ] || exit 1
        fi
    done
    STAGE=$(/usr/bin/mktemp -d /Library/PrivilegedHelperTools/.swiftguard-update.XXXXXX)
    cleanup() {
        /bin/rm -f "$STAGE/helper" "$STAGE/daemon.plist" "$STAGE/previous-helper"
        /bin/rmdir "$STAGE"
    }
    trap cleanup EXIT
    /usr/bin/install -o root -g wheel -m 0755 "$SOURCE" "$STAGE/helper"
    [ "$(/usr/bin/shasum -a 256 "$STAGE/helper" | /usr/bin/awk '{print $1}')" = "$DIGEST" ] || {
        echo "Build changed during installation" >&2; exit 1;
    }
    /usr/bin/install -o root -g wheel -m 0644 "$TEMPLATE" "$STAGE/daemon.plist"
    /usr/bin/plutil -lint "$STAGE/daemon.plist"
    [ "$(/usr/libexec/PlistBuddy -c 'Print :Label' "$STAGE/daemon.plist")" = "$LABEL" ] || exit 1
    [ "$(/usr/libexec/PlistBuddy -c 'Print :ProgramArguments:0' "$STAGE/daemon.plist")" = "$BINARY" ] || exit 1
    [ "$(/usr/libexec/PlistBuddy -c 'Print :ProgramArguments:1' "$STAGE/daemon.plist")" = "--serve-development" ] || exit 1
    if /bin/launchctl print "system/$LABEL" >/dev/null 2>&1; then
        /bin/launchctl bootout "system/$LABEL"
    fi
    # Never reset the replay journal, including when updating a stopped service.
    JOURNAL_BEFORE=
    if [ -e "$STATE/requests.journal" ]; then
        [ ! -L "$STATE" ] && [ ! -L "$STATE/requests.journal" ] || exit 1
        JOURNAL_BEFORE=$(/usr/bin/shasum -a 256 "$STATE/requests.journal")
    fi
    /bin/mv -f "$STAGE/helper" "$BINARY"
    /bin/mv -f "$STAGE/daemon.plist" "$PLIST"
    if [ -e "$LEGACY_BINARY" ]; then
        [ ! -L "$LEGACY_BINARY" ] && [ -f "$LEGACY_BINARY" ] || exit 1
        [ "$(/usr/bin/stat -f '%u' "$LEGACY_BINARY")" = 0 ] || exit 1
        /bin/mv "$LEGACY_BINARY" "$STAGE/previous-helper"
    fi
    if [ -n "$JOURNAL_BEFORE" ]; then
        [ "$(/usr/bin/shasum -a 256 "$STATE/requests.journal")" = "$JOURNAL_BEFORE" ] || {
            echo "Journal changed unexpectedly; service remains stopped" >&2; exit 1;
        }
    fi
    /bin/launchctl bootstrap system "$PLIST"
    /bin/launchctl print "system/$LABEL"
    echo "Development helper installed. Same-user development trust still applies."
    exit 0
fi

[ "$(/usr/bin/uname -s)" = Darwin ] || { echo "macOS required" >&2; exit 1; }
[ "$(/usr/bin/id -u)" -ne 0 ] || { echo "Run without sudo; only installation elevates" >&2; exit 1; }
case "$#:${1-}" in
    0:|1:--gui) ;;
    *) echo "Usage: sh scripts/install_development.sh [--gui]" >&2; exit 1 ;;
esac
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
SCRIPT="$ROOT/scripts/install_development.sh"
cd "$ROOT"
cargo build --locked --release --no-default-features --features development-service
SOURCE="$ROOT/target/release/swiftguardhelper"
TEMPLATE="$ROOT/deployment/dev.lennolium.swiftguardhelper.development.plist"
DIGEST=$(/usr/bin/shasum -a 256 "$SOURCE" | /usr/bin/awk '{print $1}')
# Administrator processes may not read a source checkout inside Documents (TCC).
TRANSFER=$(/usr/bin/mktemp -d /private/tmp/swiftguard-install.XXXXXX)
cleanup_transfer() {
    /bin/rm -f "$TRANSFER/install.sh" "$TRANSFER/helper" "$TRANSFER/daemon.plist"
    /bin/rmdir "$TRANSFER"
}
trap cleanup_transfer EXIT
/bin/cp "$SCRIPT" "$TRANSFER/install.sh"
/bin/cp "$SOURCE" "$TRANSFER/helper"
/bin/cp "$TEMPLATE" "$TRANSFER/daemon.plist"
SCRIPT="$TRANSFER/install.sh"
SOURCE="$TRANSFER/helper"
TEMPLATE="$TRANSFER/daemon.plist"
echo "Installing development-only helper; no journal reset or protection action."
if [ "${1-}" = "--gui" ]; then
    /usr/bin/osascript - "$SCRIPT" "$SOURCE" "$TEMPLATE" "$DIGEST" <<'APPLESCRIPT'
on run argv
    set commandText to "/bin/sh " & quoted form of item 1 of argv & " --install-built " & quoted form of item 2 of argv & " " & quoted form of item 3 of argv & " " & quoted form of item 4 of argv
    return do shell script commandText with administrator privileges
end run
APPLESCRIPT
else
    sudo /bin/sh "$SCRIPT" --install-built "$SOURCE" "$TEMPLATE" "$DIGEST"
fi
