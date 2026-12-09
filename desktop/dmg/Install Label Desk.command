#!/bin/bash
# Label Desk: installs (or updates) the app in Applications and gets it ready to open. Double-click to run.
cd "$(dirname "$0")" || exit 1
fail() { echo; echo "$1"; read -r -p "Press Return to close. " _; exit 1; }
DEST_DIR="/Applications"
[ -w "$DEST_DIR" ] || { DEST_DIR="$HOME/Applications"; mkdir -p "$DEST_DIR"; }
DEST="$DEST_DIR/Label Desk.app"
echo "Installing Label Desk in $DEST_DIR ..."
if pgrep -xq "Label Desk"; then osascript -e 'quit app "Label Desk"' >/dev/null 2>&1; sleep 2; fi
rm -rf "$DEST" || fail "Couldn't replace the old copy. Quit Label Desk and run this again."
ditto "Label Desk.app" "$DEST" || fail "Copying Label Desk failed."
xattr -cr "$DEST"
# The app isn't signed with a paid Apple certificate; this signs it for this Mac only, so macOS lets it run.
# (The Bluetooth library first: it sits among the app's resources, where the app signature doesn't reach.)
find "$DEST/Contents/Resources/app.asar.unpacked" -name "*.node" -exec codesign --force --sign - {} \; >/dev/null 2>&1
codesign --force --deep --sign - "$DEST" >/dev/null 2>&1 || fail "Preparing Label Desk to run failed (codesign)."
echo "Done. Opening Label Desk ..."
open "$DEST"
echo "You can close this window and eject the Label Desk disk."
