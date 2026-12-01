#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Installiert Emoji Everywhere für diesen Benutzer: Extension samt Engine als ZIP
# (gnome-extensions install) und meldet die Engine bei IBus an.
#   ./install.sh                  aktuellen Stand aus dem Repo packen und installieren
#   ./install.sh <datei>.zip      eine fertige ZIP installieren, z. B. aus releases/
# Kann beliebig oft erneut ausgeführt werden, z. B. nach einem Update.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UUID="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["uuid"])' "$DIR/extension/metadata.json")"
EXT_DIR="$HOME/.local/share/gnome-shell/extensions/$UUID"

if [ -n "${1:-}" ]; then
  ZIP="$1"
else
  echo "→ Packe Extension und Engine"
  ZIP="$("$DIR/build.sh" pack | tail -n1)"
fi

# Entwicklungs-Symlink aufs Repo durch die gepackte Installation ersetzen
if [ -L "$EXT_DIR" ]; then
  echo "→ Entferne Entwicklungs-Symlink $EXT_DIR"
  rm "$EXT_DIR"
fi

echo "→ Installiere $ZIP"
gnome-extensions install --force "$ZIP"

bash "$EXT_DIR/setup-engine.sh"
