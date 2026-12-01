#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Packt Extension + IBus-Engine in eine ZIP (gnome-extensions pack).
#   ./build.sh           → build/<uuid>.shell-extension.zip
#   ./build.sh release   → releases/<uuid>-v<version>.shell-extension.zip (überschreibt nie)
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODE="${1:-pack}"
meta() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$DIR/extension/metadata.json" "$1"; }
UUID="$(meta uuid)"
VERSION="$(meta version)"

# Schema auch im Repo kompilieren (Engine aus dem Repo, tests/prefs_smoke.js)
glib-compile-schemas "$DIR/extension/schemas"

STAGE="$DIR/build/stage"
rm -rf "$STAGE"
mkdir -p "$STAGE/engine"
cp -r "$DIR/extension/." "$STAGE/"
rm -f "$STAGE/schemas/gschemas.compiled"
cp "$DIR"/{engine.py,composer.py,emojidb.py} "$STAGE/engine/"
cp -r "$DIR/data" "$STAGE/engine/data"
cp "$DIR/setup-engine.sh" "$STAGE/"
find "$STAGE" -name __pycache__ -prune -exec rm -rf {} +

gnome-extensions pack "$STAGE" --force -o "$DIR/build" \
  --extra-source=lib --extra-source=engine --extra-source=setup-engine.sh
ZIP="$DIR/build/$UUID.shell-extension.zip"

case "$MODE" in
  pack)
    echo "$ZIP" ;;
  release)
    OUT="$DIR/releases/$UUID-v$VERSION.shell-extension.zip"
    if [ -e "$OUT" ]; then
      echo "✗ $OUT gibt es schon. Für ein neues Release die version in extension/metadata.json hochzählen." >&2
      exit 1
    fi
    mkdir -p "$DIR/releases"
    cp "$ZIP" "$OUT"
    echo "$OUT" ;;
  *)
    echo "Aufruf: $0 [pack|release]" >&2; exit 2 ;;
esac
