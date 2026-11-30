// SPDX-License-Identifier: GPL-2.0-or-later
// Baut das Einstellungsfenster ohne es anzuzeigen und prüft die dynamischen Teile.
// Start: GSETTINGS_BACKEND=memory GSETTINGS_SCHEMA_DIR=extension/schemas gjs -m tests/prefs_smoke.js
import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {buildPreferences} from '../extension/lib/prefsUi.js';

Adw.init();
const settings = new Gio.Settings({schema_id: 'org.gnome.shell.extensions.emoji-everywhere'});
const win = new Adw.PreferencesWindow();
buildPreferences(win, settings);

const count = (page, groupIdx) => {
    // Zeilen einer Gruppe zählen (Adw.PreferencesGroup -> ... -> ListBox)
    let groups = [];
    const walk = w => {
        for (let c = w.get_first_child(); c; c = c.get_next_sibling()) {
            if (c instanceof Adw.PreferencesGroup) groups.push(c); else walk(c);
        }
    };
    walk(page);
    const lb = (function find(w) {
        for (let c = w.get_first_child(); c; c = c.get_next_sibling()) {
            if (c.constructor.name === 'Gtk_ListBox' || c instanceof imports.gi.Gtk.ListBox) return c;
            const r = find(c); if (r) return r;
        }
        return null;
    })(groups[groupIdx]);
    let n = 0; for (let c = lb.get_first_child(); c; c = c.get_next_sibling()) n++;
    return n;
};
const pages = [];
for (let c = win.get_visible_page(); c; c = null) pages.push(c);
const all = [];
const walkPages = w => { for (let c = w.get_first_child(); c; c = c.get_next_sibling()) { if (c instanceof Adw.PreferencesPage) all.push(c); else walkPages(c); } };
walkPages(win);
print('Seiten:', all.map(p => p.title).join(', '));
// Allgemein: 0 Status, 1 Vorschläge, 2 Anzeige, 3 Sprachen
print('Vorschläge-Zeilen:', count(all[0], 1));
print('Sprachen-Zeilen:', count(all[0], 3));
settings.set_strv('languages', ['en', 'de', 'fr']);
print('nach +fr:', count(all[0], 3));
print('Kürzel-Zeilen (leer):', count(all[1], 0));
settings.set_value('custom-codes', new GLib.Variant('a{ss}', {shrug: '¯\\_(ツ)_/¯', mfg: 'Mit freundlichen Grüßen'}));
print('nach 2 Kürzeln:', count(all[1], 0));
print('Ausnahmen-Zeilen (leer):', count(all[2], 0));
settings.set_strv('excluded-apps', ['firefox_firefox.desktop', 'gibtsnicht.desktop']);
print('nach 2 Ausnahmen:', count(all[2], 0));
print('Gelernt-Zeilen:', count(all[3], 0));
print('OK');
