#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Entfernt Emoji Everywhere wieder (Engine + Extension).
# Einstellungen (dconf) und Gelerntes (~/.local/share/emoji-everywhere) bleiben.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UUID="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["uuid"])' "$DIR/extension/metadata.json")"
EXT_DIR="$HOME/.local/share/gnome-shell/extensions/$UUID"

# setup-engine.sh aus der installierten Extension, sonst die aus dem Repo
SETUP="$EXT_DIR/setup-engine.sh"
[ -f "$SETUP" ] || SETUP="$DIR/setup-engine.sh"
bash "$SETUP" --remove

gnome-extensions disable "$UUID" 2>/dev/null || true
if [ -L "$EXT_DIR" ]; then
  rm "$EXT_DIR"
else
  gnome-extensions uninstall "$UUID" 2>/dev/null || rm -rf "$EXT_DIR"
fi
echo "Entfernt."
