#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Lives in the installed extension and registers the bundled IBus engine:
#   bash ~/.local/share/gnome-shell/extensions/<uuid>/setup-engine.sh           register
#   bash ~/.local/share/gnome-shell/extensions/<uuid>/setup-engine.sh --remove  unregister
# Only the IBus component file needs root (and only when it changes).
# Messages follow the language chosen in the preferences (catalog in locale/).
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
XML=/usr/share/ibus/component/emoji-everywhere.xml
META="$DIR/metadata.json"
meta() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$META" "$1"; }
UUID="$(meta uuid)"
VERSION="$(meta version-name)"
ENGINE="$DIR/engine/engine.py"
SCHEMA_DIR="$DIR/schemas"
SCHEMA_ID=org.gnome.shell.extensions.emoji-everywhere
SOURCES="$(gsettings get org.gnome.desktop.input-sources sources)"

# The engine reads the schema from <extension>/schemas and needs it compiled
[ -f "$SCHEMA_DIR/gschemas.compiled" ] || glib-compile-schemas "$SCHEMA_DIR" 2>/dev/null || true

# Language of the messages: the "language" setting, '' = system language
LANG_SETTING="$(gsettings --schemadir "$SCHEMA_DIR" get "$SCHEMA_ID" language 2>/dev/null || true)"
LANG_SETTING="${LANG_SETTING//\'/}"
[ -n "$LANG_SETTING" ] && export LANGUAGE="$LANG_SETTING"
export TEXTDOMAINDIR="$DIR/locale"

t() {  # t '<text>': translated text (marked texts are listed in core/engineText.js)
  if command -v gettext >/dev/null; then gettext -d "$UUID" "$1"; else printf '%s' "$1"; fi
}
say() {  # say '<format>' [args…]: translated line with %s placeholders
  local fmt
  fmt="$(t "$1")"
  shift
  # shellcheck disable=SC2059  # the format is our own (translated) text
  printf "$fmt\n" "$@"
}

as_root() {  # sudo in a terminal, otherwise a graphical prompt via pkexec
  if [ -t 0 ] || sudo -n true 2>/dev/null; then sudo "$@"; else pkexec "$@"; fi
}

remove_from() {  # remove_from <schema> <key> <entry as a Python literal>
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
    printf '→ '; say 'Removing %s (needs root)' "$XML"
    as_root rm -f "$XML"
    ibus write-cache || true
  fi
  ibus restart || true
  exit 0
fi

[ -f "$ENGINE" ] || { printf '✗ ' >&2; say '%s is missing. Run setup-engine.sh from the installed extension.' "$ENGINE" >&2; exit 1; }

# Keyboard layout of the first xkb source (e.g. 'de' or 'de+nodeadkeys')
LAYOUT="$(grep -oP "\('xkb', '\K[^']+" <<<"$SOURCES" | head -n1 || true)"
LAYOUT="${LAYOUT:-de}"
XKB_LAYOUT="${LAYOUT%%+*}"
XKB_VARIANT=""
[[ "$LAYOUT" == *+* ]] && XKB_VARIANT="${LAYOUT#*+}"
LAYOUT_TEXT="$XKB_LAYOUT${XKB_VARIANT:+ ($XKB_VARIANT)}"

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
  <homepage>$(meta url)</homepage>
  <textdomain></textdomain>
  <engines>
    <engine>
      <name>emoji-everywhere</name>
      <longname>Emoji Everywhere</longname>
      <description>$(t 'Type :name for emoji')</description>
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
  printf '→ '; say 'IBus component unchanged (layout: %s)' "$LAYOUT_TEXT"
else
  printf '→ '; say 'Writing %s (needs root, layout: %s)' "$XML" "$LAYOUT_TEXT"
  as_root install -m 644 "$TMP_XML" "$XML"
  ibus write-cache || true
fi

# Take over an old config.json (from before the extension) once
OLD_CFG="$HOME/.config/emoji-everywhere/config.json"
if [ -f "$OLD_CFG" ]; then
  LANGS="$(python3 -c 'import json,sys; print(repr(json.load(open(sys.argv[1])).get("languages") or ["en","de"]))' "$OLD_CFG" 2>/dev/null || true)"
  if [ -n "$LANGS" ]; then
    printf '→ '; say 'Taking over the languages from the old config.json: %s' "$LANGS"
    gsettings --schemadir "$SCHEMA_DIR" set "$SCHEMA_ID" languages "$LANGS"
  fi
  mv "$OLD_CFG" "$OLD_CFG.migrated"
fi

if ! gnome-extensions enable "$UUID" 2>/dev/null; then
  # The Shell does not know the extension yet (Wayland: only after logging in again),
  # so add it to the list of enabled extensions directly.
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

printf '→ '; say 'Restarting IBus (reloads the engine)'
ibus restart || true
sleep 2

if ! grep -q "'emoji-everywhere'" <<<"$SOURCES"; then
  printf '→ '; say 'Adding Emoji Everywhere as the first input source'
  NEW="$(python3 - "$SOURCES" <<'PY'
import ast, sys
src = ast.literal_eval(sys.argv[1].replace("@a(ss) ", ""))
src = [('ibus', 'emoji-everywhere')] + [s for s in src if s != ('ibus', 'emoji-everywhere')]
print(repr(src))
PY
)"
  gsettings set org.gnome.desktop.input-sources sources "$NEW"
fi

echo
printf '✅ '; say 'Done. Choose the input source 🙂 in the top bar (or switch with Super+Space) and type e.g. :thu'
echo
say 'The engine runs right away. On Wayland, GNOME loads the Shell extension (Quick Settings, exceptions per app) after you log out and back in. If it is not active then:'
echo "  gnome-extensions enable $UUID"
say 'Preferences:'
echo "  gnome-extensions prefs $UUID"

if grep -q "typing-booster" <<<"$SOURCES"; then
  echo
  say 'Note: ibus-typing-booster is still an input source.'
  say 'Remove it in Settings → Keyboard → Input Sources.'
fi
