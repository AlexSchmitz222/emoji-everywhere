# Emoji Everywhere 🙂

`:name` tippen und am Cursor geht ein Popup mit passenden Emoji auf, wie in Discord oder WhatsApp.
Das funktioniert in allen Apps, die IBus nutzen (GNOME unter Wayland).

| Taste | Wirkung |
|---|---|
| `:` + 2 Zeichen | Vorschläge erscheinen |
| ↑ / ↓ (in der waagerechten Leiste ← / →) | auswählen |
| → (in der waagerechten Leiste ↑) | Varianten des gewählten Emoji (markiert mit ›): Formen, dann Hautfarben; ← bzw. ↓ oder Esc zurück |
| Enter / Tab / Klick | übernehmen |
| Esc | Popup schließen; es bleibt für dieses Wort zu, der Text bleibt stehen |
| Leertaste, Satzzeichen | Wort beenden, der Text bleibt stehen |
| `:joy:` | wird direkt ersetzt |

**Wieder öffnen:** Gehst du per Backspace, Entf, Pfeiltasten, Pos1 oder Ende an das Ende eines `:wort`, geht das Popup wieder auf. Beim Auswählen wird `:wort` ersetzt. Beim Öffnen einer Datei, nach einem Klick oder Einfügen bleibt es zu.
Das funktioniert in Apps, die IBus den Text um den Cursor mitteilen. Das tun die meisten GTK-, Qt- und Wayland-Apps.

- **Kein Ärger mit normalem Text:** Nach Buchstaben und Ziffern löst `:` nichts aus, also bleiben `12:30`, `http://` und `Hinweis:` unverändert.
- **Lernt mit:** Was du oft benutzt, steht weiter oben, auch vor besser passenden Namen. Hast du einmal `:sweat_smile:` gewählt, steht 😅 bei `:swe` vor 😓. Gewichte halbieren sich nach 14 Tagen ohne Benutzung.
- **Verzeiht Tippfehler:** Ab 4 Zeichen ist ein Fehler erlaubt (`:smiel` → 😄).
- **Varianten auf Wunsch:** Vorgeschlagen wird immer das neutrale Emoji (🏃 ›). Mit → bzw. ↑ öffnest du die Formen (Person, Frau, Mann, Haare, nach rechts …), ein weiteres → zeigt deren Hautfarben. Die zuletzt gewählte Kombination ist beim nächsten Mal vorausgewählt.
- **Eigene Kürzel:** `:shrug` → `¯\_(ツ)_/¯`, `:mfg` → „Mit freundlichen Grüßen“. Die Kürzel legst du in den Einstellungen an.
- **Emoticons (optional):** `:)` → 🙂, `;)` → 😉, `<3` → ❤️ werden sofort ersetzt (auch `<3<3<3`), `:D` `:P` `xD` erst am Wortende. Backspace direkt danach macht die Ersetzung rückgängig.
- **Mehrsprachig:** Neben den Discord-Kurzcodes werden CLDR-Namen und -Schlagwörter in beliebigen Sprachen durchsucht (`:feuer`, `:feu`, `:fire` → 🔥).

## Installation

Extension und IBus-Engine stecken zusammen in einer ZIP. Installiert wird nach
`~/.local/share/gnome-shell/extensions/emoji-everywhere@alexschmitz222.github.io/`, die Engine liegt dort unter `engine/`.

**Aus der Release-ZIP** (fertige Stände liegen in [releases/](releases/)):

```bash
gnome-extensions install --force releases/emoji-everywhere@alexschmitz222.github.io-v1.shell-extension.zip
bash ~/.local/share/gnome-shell/extensions/emoji-everywhere@alexschmitz222.github.io/setup-engine.sh
```

`setup-engine.sh` meldet die Engine bei IBus an (braucht `sudo` für `/usr/share/ibus/component/`), schaltet die Extension ein und fügt die Eingabequelle 🙂 hinzu.
Alternativ geht `./install.sh releases/<datei>.zip`, das erledigt beide Schritte.

**Aus dem Repo** (aktuellen Stand packen und installieren):

```bash
./install.sh
./uninstall.sh   # Einstellungen und Gelerntes bleiben erhalten
```

Danach wählst du oben rechts die Eingabequelle 🙂 (oder wechselst mit Super+Leertaste).
Die Shell-Extension lädt GNOME unter Wayland erst nach dem nächsten Ab- und Anmelden. Falls sie danach nicht aktiv ist: `gnome-extensions enable emoji-everywhere@alexschmitz222.github.io`.

**Bauen und Releases:**

```bash
./build.sh           # → build/<uuid>.shell-extension.zip
./build.sh release   # → releases/<uuid>-v<version>.shell-extension.zip
```

Für ein neues Release zuerst `version` in `extension/metadata.json` hochzählen. Eine vorhandene Release-ZIP wird nie überschrieben.

## Shell-Extension und Einstellungen

- **Schnelleinstellungen:** ein Schalter „Emoji“. Im Menü kannst du die gerade aktive App mit einem Klick ausnehmen.
- **Einstellungen** (`gnome-extensions prefs emoji-everywhere@alexschmitz222.github.io`):
  - *Allgemein:* Engine-Status, an/aus, Popup ab wie vielen Zeichen, Tippfehler-Toleranz, Emoticons, Namen anzeigen oder nur Emoji (waagerecht), Sprachen
  - *Kürzel:* eigene Kurzcodes und Textbausteine
  - *Apps:* Ausnahmen pro App
  - *Gelernt:* häufig benutzte Emoji ansehen, Gewichte ändern, einzelne vergessen oder alles zurücksetzen

Alle Änderungen wirken sofort, ein Neustart ist nicht nötig.

<p align="center"><img src="docs/settings.png" width="480" alt="Einstellungsfenster: Engine-Status, Vorschläge, Anzeige und Sprachen"></p>

## Bekannte Grenzen

Apps, die über X11/XWayland laufen und kein eigenes IBus-Modul mitbringen, bekommen keine Vorschläge.
Typisches Beispiel ist **VS Code als Snap**: Der Snap erzwingt X11 und bringt das IBus-Modul nicht mit.
Ob eine App über X11 läuft, zeigt `xlsclients` an.
Abhilfe: die Version aus dem Paket-Repository nutzen und mit `--enable-wayland-ime` starten.

## Aufbau

```
engine.py           IBus-Engine (Python): Tasten, Popup, Einstellungen, D-Bus-Schnittstelle
composer.py         Tipp-Logik, Suche, Fuzzy, Frecency – ohne IBus-Abhängigkeit
emojidb.py          Emoji-Daten: data/shortcodes.json + /usr/share/ibus/dicts/emoji-*.dict
extension/          GNOME-Shell-Extension (GNOME 50)
  lib/core.js         desktop-neutraler Kern: Entscheidungen und Regeln, ohne Desktop-Importe
  lib/platform.js     Adapter: D-Bus zur Engine, Dateien, IBus, Apps, Eingabequellen (GNOME-Teil abgegrenzt)
  lib/prefsUi.js      Einstellungsfenster (GTK/libadwaita), nutzt nur core + platform
  extension.js        GNOME-Frontend: Fokus-App → Engine, Schnelleinstellungen, Selbstreparatur
  schemas/            GSettings-Schema, auch von der Engine gelesen
setup-engine.sh     meldet die mitgelieferte Engine bei IBus an (liegt in der ZIP)
build.sh            packt Extension + Engine (gnome-extensions pack), Modus release
install.sh          packt bzw. nimmt eine ZIP, installiert sie und ruft setup-engine.sh auf
tests/
```

Die Logik ist vom Desktop getrennt: Die Engine ist reines IBus/Python, und die Extension trennt den Kern (`core.js`, ohne Desktop-Importe, mit node getestet) vom Adapter (`platform.js`) und vom GNOME-Frontend. Für einen anderen Desktop müssten nur Adapter und Oberfläche ersetzt werden.

Die Engine bietet auf dem Session-Bus `io.github.EmojiEverywhere` folgende Methoden an:
`SetFocusedApp(s)`, `GetUsage() → s`, `SetWeight(s, d)` und `ResetUsage()`.

Engine-Log (nur Start und Fehler, keine Tastendrücke): `~/.cache/emoji-everywhere/engine.log`. Es rotiert bei 256 KB, höchstens zwei alte Dateien bleiben (`engine.log.1`, `.2`).
Abstürze der Engine (z. B. Segfaults in GLib) landen mit Python-Stack in `~/.cache/emoji-everywhere/crash.log`.

## Tests

```bash
python3 -m unittest discover -s tests          # Engine-Logik
node --test tests/                             # desktop-neutraler Kern (extension/lib/core.js)
GSETTINGS_BACKEND=memory GSETTINGS_SCHEMA_DIR=extension/schemas gjs -m tests/prefs_smoke.js
```

`data/shortcodes.json` neu erzeugen: Emojibase-Dateien herunterladen (siehe `generate_shortcodes` in [emojidb.py](emojidb.py)), dann `python3 emojidb.py --shortcodes <ordner>` ausführen.

## Lizenz

GPL-2.0-or-later, siehe [LICENSE](LICENSE).

Die Kurzcodes in `data/shortcodes.json` stammen aus [Emojibase](https://emojibase.dev) (Version 18, Sätze iamcal, github und emojibase), © Miles Johnson, MIT-Lizenz, siehe [data/LICENSE-emojibase](data/LICENSE-emojibase).
Emoji-Namen und Schlagwörter lädt die Engine zur Laufzeit aus den Unicode-CLDR-Daten, die IBus auf dem System mitbringt.
