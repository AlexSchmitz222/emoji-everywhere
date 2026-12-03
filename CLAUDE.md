# Emoji Everywhere – Hinweise für Claude

## Übersetzungen der Engine und von setup-engine.sh

Seit 2.1.0 ist das Projekt zweisprachig (Englisch als Quelle, Deutsch in `po/de.po`), ohne Ausnahmen von den globalen Regeln.

Eine Besonderheit: `tools/i18n.py` ist eine gemeinsame Datei und liest nur JavaScript. Die sichtbaren Texte der Python-Engine (`N_()`/`_()` in `extension/engine/*.py`) und von `setup-engine.sh` (`t '…'`/`say '…'`) stehen deshalb zusätzlich in `extension/core/engineText.js`. Ein Test in `tests/core.test.mjs` prüft, dass beide Seiten übereinstimmen. Wer dort einen Text ändert oder hinzufügt, trägt ihn auch in `engineText.js` ein und übersetzt ihn in `po/de.po`.

Die Engine liest die Sprache aus dem Schlüssel `language` (nicht `languages`, das sind die Sprachen der Emoji-Namen) und übersetzt über Pythons `gettext` aus `extension/locale/`. Im Emoji-Cache bleiben die Formnamen englisch; übersetzt wird erst beim Anzeigen (`Composer.translate`).
