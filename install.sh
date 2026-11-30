#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Installiert Emoji Everywhere: IBus-Engine + GNOME-Shell-Extension.
# Nur die IBus-Komponenten-Datei braucht root (und nur, wenn sie sich ändert).
# Kann beliebig oft erneut ausgeführt werden, z. B. nach einem Update.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
XML=/usr/share/ibus/component/emoji-everywhere.xml
UUID="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["uuid"])' "$DIR/extension/metadata.json")"
EXT_LINK="$HOME/.local/share/gnome-shell/extensions/$UUID"
SCHEMA_DIR="$DIR/extension/schemas"

echo "→ Einstellungs-Schema kompilieren"
glib-compile-schemas "$SCHEMA_DIR"

# Tastaturlayout von der ersten xkb-Quelle übernehmen (z. B. 'de' oder 'de+nodeadkeys')
SOURCES="$(gsettings get org.gnome.desktop.input-sources sources)"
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
  <exec>/usr/bin/python3 $DIR/engine.py --ibus</exec>
  <version>0.1</version>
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
  echo "→ Schreibe $XML (sudo, Layout: $XKB_LAYOUT${XKB_VARIANT:+ ($XKB_VARIANT)})"
  sudo install -m 644 "$TMP_XML" "$XML"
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

echo "→ Shell-Extension verlinken: $EXT_LINK"
mkdir -p "$(dirname "$EXT_LINK")"
if [ -e "$EXT_LINK" ] && [ ! -L "$EXT_LINK" ]; then
  echo "  ⚠ $EXT_LINK existiert und ist kein Link, lasse es in Ruhe"
else
  ln -sfn "$DIR/extension" "$EXT_LINK"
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
Ab- und Anmelden. Einstellungen danach: gnome-extensions prefs $UUID
EOF

if grep -q "typing-booster" <<<"$SOURCES"; then
  echo
  echo "Hinweis: ibus-typing-booster ist noch als Eingabequelle aktiv."
  echo "Entfernen: Einstellungen → Tastatur → Eingabequellen"
fi
