# Emoji Everywhere – Hinweise für Claude

## Offen: voll zweisprachig machen (Englisch + Deutsch)

Nach den globalen Regeln (`~/.claude/CLAUDE.md`) ist die Projektsprache Englisch, Deutsch gibt es nur als Übersetzung, und die Sprache der Extension ist in den Einstellungen wählbar. Emoji Everywhere ist bisher deutsch. Das ist eine **bewusst offene Ausnahme**, bis dieser Umbau in diesem Projekt angestoßen wird (Entscheidung vom 2026-12-02). Bis dahin bleiben Oberfläche, Meldungen, Kommentare und README deutsch. Neue Dateien, CHANGELOG und Commit-Nachrichten sind schon jetzt englisch.

Was der Umbau umfasst:

- **Extension:** Alle Texte (`extension.js`, `gnome/prefsUi.js`, `core/logic.js`) als englische Quelltexte mit `_()`. Deutsch kommt als `po/de.po` dazu (`tools/i18n.py extract`/`update` legt sie an).
- **Sprachwahl:** Schlüssel `language` im Schema, Auswahl „Systemsprache“ plus jede Übersetzung, eigener `.mo`-Katalog über `core/i18n.js` und `gnome/language.js`. Vorlage ist framework-port-advisor bzw. quick-run. Nicht verwechseln mit dem bestehenden Schlüssel `languages`, der die Sprachen der Emoji-Namen festlegt.
- **Engine:** Die sichtbaren Texte von `extension/engine/*.py` (Hinweiszeile, Popup) und `setup-engine.sh` (Meldungen, `<description>` der IBus-Komponente) folgen derselben gewählten Sprache.
- **Begleitende Texte:** `description` in `metadata.json` und die README auf Englisch, Kommentare in Code und Schema ebenso.
- **Tests:** `tests/gnome/prefs_smoke.js` prüft dann automatisch auch Deutsch. Die Zeile `EXPECTED` bekommt die englischen Titel. `tests/gnome/prefs_rows.js` bleibt.
- **Version:** Das ist ein neues Feature, also eine neue Minor-Version.
