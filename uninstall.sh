#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Entfernt Emoji Everywhere wieder (Engine, Einstellungs-App, GNOME-Extension).
# Einstellungen (dconf) und Gelerntes (~/.local/share/emoji-everywhere) bleiben.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UUID="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["uuid"])' "$DIR/extension/metadata.json")"
EXT_LINK="$HOME/.local/share/gnome-shell/extensions/$UUID"

remove_from() {  # remove_from <schema> <key> <eintrag-als-python-literal>
  local cur new
  cur="$(gsettings get "$1" "$2")"
  new="$(python3 - "$cur" "$3" <<'PY'
import ast, sys
lst = ast.literal_eval(sys.argv[1].split(' ', 1)[1] if sys.argv[1].startswith('@') else sys.argv[1])
item = ast.literal_eval(sys.argv[2])
print(repr([x for x in lst if x != item]))
PY
)"
  gsettings set "$1" "$2" "$new"
}

if [[ ":${XDG_CURRENT_DESKTOP:-}:" == *:GNOME:* ]]; then
  remove_from org.gnome.desktop.input-sources sources "('ibus', 'emoji-everywhere')"
  gnome-extensions disable "$UUID" 2>/dev/null || remove_from org.gnome.shell enabled-extensions "'$UUID'"
fi
if [ -L "$EXT_LINK" ]; then rm "$EXT_LINK"; fi
rm -f "$HOME/.local/share/applications/io.github.EmojiEverywhere.Settings.desktop"

sudo rm -f /usr/share/ibus/component/emoji-everywhere.xml
ibus write-cache || true
ibus restart || true
echo "Entfernt."
