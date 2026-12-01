#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Liegt in der installierten Extension und meldet die mitgelieferte IBus-Engine an:
#   bash ~/.local/share/gnome-shell/extensions/<uuid>/setup-engine.sh           anmelden
#   bash ~/.local/share/gnome-shell/extensions/<uuid>/setup-engine.sh --remove  abmelden
# Nur die IBus-Komponenten-Datei braucht root (und nur, wenn sie sich ändert).
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
XML=/usr/share/ibus/component/emoji-everywhere.xml
META="$DIR/metadata.json"
[ -f "$META" ] || META="$DIR/extension/metadata.json"  # aus dem Repo heraus (nur --remove)
meta() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$META" "$1"; }
UUID="$(meta uuid)"
VERSION="$(meta version)"
ENGINE="$DIR/engine/engine.py"
SCHEMA_DIR="$DIR/schemas"
SOURCES="$(gsettings get org.gnome.desktop.input-sources sources)"

as_root() {  # sudo im Terminal, sonst grafische Abfrage über pkexec
  if [ -t 0 ] || sudo -n true 2>/dev/null; then sudo "$@"; else pkexec "$@"; fi
}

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

if [ "${1:-}" = "--remove" ]; then
  remove_from org.gnome.desktop.input-sources sources "('ibus', 'emoji-everywhere')"
  if [ -e "$XML" ]; then
    echo "→ Entferne $XML (root)"
    as_root rm -f "$XML"
    ibus write-cache || true
  fi
  ibus restart || true
  exit 0
fi

[ -f "$ENGINE" ] || { echo "✗ $ENGINE fehlt – setup-engine.sh aus der installierten Extension starten." >&2; exit 1; }

# Die Engine liest das Schema aus <extension>/schemas und braucht es kompiliert
[ -f "$SCHEMA_DIR/gschemas.compiled" ] || glib-compile-schemas "$SCHEMA_DIR"

# Tastaturlayout von der ersten xkb-Quelle übernehmen (z. B. 'de' oder 'de+nodeadkeys')
LAYOUT="$(grep -oP "\('xkb', '\K[^']+" <<<"$SOURCES" | head -n1 || true)"
LAYOUT="${LAYOUT:-de}"
XKB_LAYOUT="${LAYOUT%%+*}"
XKB_VARIANT=""
[[ "$LAYOUT" == *+* ]] && XKB_VARIANT="${LAYOUT#*+}"

TMP_XML="$(mktemp)"
trap 'rm -f "$TMP_XML"' EXIT
cat >"$TMP_XML" <<EOF
<?xml version="1.0" encoding="utf-8"?>
<component>
  <name>org.freedesktop.IBus.EmojiEverywhere</name>
  <description>Emoji Everywhere</description>
  <exec>/usr/bin/python3 $ENGINE --ibus</exec>
  <version>$VERSION</version>
  <author>local</author>
  <license>GPL-2.0-or-later</license>
  <homepage></homepage>
  <textdomain></textdomain>
  <engines>
    <engine>
      <name>emoji-everywhere</name>
      <longname>Emoji Everywhere</longname>
      <description>:name tippen für Emoji</description>
      <language>other</language>
      <license>GPL-2.0-or-later</license>
      <author>local</author>
      <icon>face-smile</icon>
      <layout>$XKB_LAYOUT</layout>
      <layout_variant>$XKB_VARIANT</layout_variant>
      <symbol>🙂</symbol>
      <rank>0</rank>
    </engine>
  </engines>
</component>
EOF

if cmp -s "$TMP_XML" "$XML"; then
  echo "→ IBus-Komponente unverändert (Layout: $XKB_LAYOUT${XKB_VARIANT:+ ($XKB_VARIANT)})"
else
  echo "→ Schreibe $XML (root, Layout: $XKB_LAYOUT${XKB_VARIANT:+ ($XKB_VARIANT)})"
  as_root install -m 644 "$TMP_XML" "$XML"
  ibus write-cache || true
fi

# Alte config.json (vor der Extension) einmalig übernehmen
OLD_CFG="$HOME/.config/emoji-everywhere/config.json"
if [ -f "$OLD_CFG" ]; then
  LANGS="$(python3 -c 'import json,sys; print(repr(json.load(open(sys.argv[1])).get("languages") or ["en","de"]))' "$OLD_CFG" 2>/dev/null || true)"
  if [ -n "$LANGS" ]; then
    echo "→ Übernehme Sprachen aus alter config.json: $LANGS"
    gsettings --schemadir "$SCHEMA_DIR" set org.gnome.shell.extensions.emoji-everywhere languages "$LANGS"
  fi
  mv "$OLD_CFG" "$OLD_CFG.migriert"
fi

if ! gnome-extensions enable "$UUID" 2>/dev/null; then
  # Shell kennt die Extension noch nicht (Wayland: erst nach Neu-Anmelden),
  # also direkt in die Liste der aktivierten Extensions eintragen.
  ENABLED="$(gsettings get org.gnome.shell enabled-extensions)"
  NEW="$(python3 - "$ENABLED" "$UUID" <<'PY'
import ast, sys
lst = ast.literal_eval(sys.argv[1].replace("@as ", ""))
if sys.argv[2] not in lst:
    lst.append(sys.argv[2])
print(repr(lst))
PY
)"
  gsettings set org.gnome.shell enabled-extensions "$NEW"
fi

echo "→ IBus neu starten (lädt die Engine neu)"
ibus restart || true
sleep 2

if ! grep -q "'emoji-everywhere'" <<<"$SOURCES"; then
  echo "→ Füge 'Emoji Everywhere' als erste Eingabequelle hinzu"
  NEW="$(python3 - "$SOURCES" <<'PY'
import ast, sys
src = ast.literal_eval(sys.argv[1].replace("@a(ss) ", ""))
src = [('ibus', 'emoji-everywhere')] + [s for s in src if s != ('ibus', 'emoji-everywhere')]
print(repr(src))
PY
)"
  gsettings set org.gnome.desktop.input-sources sources "$NEW"
fi

cat <<EOF

✅ Fertig. Wähle oben rechts in der Leiste die Eingabequelle 🙂
   (oder wechsle mit Super+Leertaste) und tippe z. B. :thu

Die Engine läuft sofort. Die Shell-Extension (Schnelleinstellungen,
Ausnahmen pro App) lädt GNOME unter Wayland erst nach dem nächsten
Ab- und Anmelden. Falls sie danach nicht aktiv ist:
  gnome-extensions enable $UUID
Einstellungen: gnome-extensions prefs $UUID
EOF

if grep -q "typing-booster" <<<"$SOURCES"; then
  echo
  echo "Hinweis: ibus-typing-booster ist noch als Eingabequelle aktiv."
  echo "Entfernen: Einstellungen → Tastatur → Eingabequellen"
fi
