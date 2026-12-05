# Emoji Everywhere – Hinweise für Claude

## Übersetzungen der Engine und von setup-engine.sh

Seit 2.1.0 ist das Projekt zweisprachig (Englisch als Quelle, Deutsch in `po/de.po`), ohne Ausnahmen von den globalen Regeln.

Eine Besonderheit: `tools/i18n.py` ist eine gemeinsame Datei und liest nur JavaScript. Die sichtbaren Texte der Python-Engine (`N_()`/`_()` in `extension/engine/*.py`) und von `setup-engine.sh` (`t '…'`/`say '…'`) stehen deshalb zusätzlich in `extension/core/engineText.js`. Ein Test in `tests/core.test.mjs` prüft, dass beide Seiten übereinstimmen. Wer dort einen Text ändert oder hinzufügt, trägt ihn auch in `engineText.js` ein und übersetzt ihn in `po/de.po`.

Die Engine liest die Sprache aus dem Schlüssel `language` (nicht `languages`, das sind die Sprachen der Emoji-Namen) und übersetzt über Pythons `gettext` aus `extension/locale/`. Im Emoji-Cache bleiben die Formnamen englisch; übersetzt wird erst beim Anzeigen (`Composer.translate`).

## Aktionen für andere Extensions (seit 2.2.0)

Emoji Everywhere bietet über die gemeinsame D-Bus-Schnittstelle `io.github.alexschmitz222.Actions1` (Vertrag: `HACKING.md` von quick-actions, Abschnitt „Actions1“) die Aktionen `toggle` (Emoji-Eingabe an/aus) und `toggle-app` (an/aus in der aktiven App, als Ausnahme in `excluded-apps`) an, z. B. für Tastenkürzel in Quick Actions. Liste und Regeln stehen in `core/logic.js` (`emojiActions`, `toggledExclusion`), der D-Bus-Teil in `gnome/actions.js` (dieselbe generische Datei wie in den anderen Extensions; Anbietername `EmojiEverywhere`, Pfad `/io/github/alexschmitz222/Actions/EmojiEverywhere`). Kein direkter JS-Bezug zu Quick Actions.

## Kopfzeile und Logo (seit 2.3.0)

Das Zahnrad sitzt rechts im Kopf des Quick-Settings-Menüs (`gnome/settingsButton.js`, in allen
Extensions des Autors gleich, aber keine synchronisierte gemeinsame Datei – Änderungen überall
gleichzeitig machen; Regeln in der globalen CLAUDE.md). Logo: `docs/logo.svg`
(Material Design Icons, Apache-2.0).

## Icons und Einstellungsfenster (seit 2.4.0)

Alle eigenen Symbole (auch frühere GNOME-Theme-Symbole) liegen als MDI-Dateien in
`extension/icons/` und laufen über `gnome/icons.js`. Das Einstellungsfenster nutzt den
gemeinsamen Rahmen `gnome/prefsCommon.js` (Kopf mit Logo, Name und Version; „General“ zuerst,
Sprache zuletzt). Beides sind gemeinsame Dateien, Regeln in der globalen CLAUDE.md.
