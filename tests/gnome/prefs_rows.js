// SPDX-License-Identifier: GPL-2.0-or-later
//
// Preferences: the dynamic lists (suggestions, languages, custom codes, excluded apps, learned
// emoji) rebuild their rows when the settings change.
// Run via tools/build.sh test, or:
//   GSETTINGS_BACKEND=memory GSETTINGS_SCHEMA_DIR=extension/schemas gjs -m tests/gnome/prefs_rows.js
import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk';

import {buildPreferences} from '../../extension/gnome/prefsUi.js';
import {createPlatform} from '../../extension/gnome/platform.js';

const path = GLib.build_filenamev([GLib.get_current_dir(), 'extension']);
const [, bytes] = GLib.file_get_contents(GLib.build_filenamev([path, 'metadata.json']));
const metadata = JSON.parse(new TextDecoder().decode(bytes));
const ext = {path, metadata, gettext: s => s, ngettext: (s, p, n) => n === 1 ? s : p};

Adw.init();
const settings = new Gio.Settings({schema_id: 'org.gnome.shell.extensions.emoji-everywhere'});
const window = new Adw.PreferencesWindow();
// The real adapter, but no running engine and no learned emoji, so the result does not
// depend on this computer's data
const real = createPlatform();
const platform = {
    ...real,
    engine: {...real.engine, getUsage: () => null},
    usage: {...real.usage, read: () => ({}), write: () => {}},
};
settings.set_string('language', '');
buildPreferences(window, settings, ext, platform);

function find(widget, Type) {
    const found = [];
    const walk = w => {
        for (let c = w.get_first_child(); c; c = c.get_next_sibling()) {
            if (c instanceof Type)
                found.push(c);
            else
                walk(c);
        }
    };
    walk(widget);
    return found;
}

const pages = find(window, Adw.PreferencesPage).filter(p => p.title);

/** Number of rows in group `groupIndex` of page `pageIndex`. */
function rows(pageIndex, groupIndex) {
    const group = find(pages[pageIndex], Adw.PreferencesGroup)[groupIndex];
    const [list] = find(group, Gtk.ListBox);
    let n = 0;
    for (let c = list.get_first_child(); c; c = c.get_next_sibling())
        n++;
    return n;
}

const failures = [];
function check(label, got, want) {
    if (got !== want)
        failures.push(`${label}: ${got}, expected ${want}`);
}

// Group 0 of every page is the header (logo, name, version).
// Page 0: 1 status, 2 suggestions, 3 display, 4 languages
check('suggestion rows', rows(0, 2), 4);
check('language rows', rows(0, 4), 2);
settings.set_strv('languages', ['en', 'de', 'fr']);
check('language rows after adding fr', rows(0, 4), 3);
check('custom code rows (empty)', rows(1, 1), 1);
settings.set_value('custom-codes', new GLib.Variant('a{ss}', {shrug: '¯\\_(ツ)_/¯', mfg: 'Mit freundlichen Grüßen'}));
check('custom code rows after 2 codes', rows(1, 1), 2);
check('excluded app rows (empty)', rows(2, 1), 1);
settings.set_strv('excluded-apps', ['firefox_firefox.desktop', 'doesnotexist.desktop']);
check('excluded app rows after 2 apps', rows(2, 1), 2);
check('learned emoji rows (none learned)', rows(3, 1), 2);

if (failures.length > 0)
    throw new Error(`\n${failures.join('\n')}`);
print('OK');
