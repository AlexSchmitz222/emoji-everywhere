// SPDX-License-Identifier: GPL-2.0-or-later
//
// Einstellungsfenster. Absichtlich ohne resource:///-Importe, damit es sich
// auch außerhalb von gnome-extensions testen lässt (siehe tests/prefs_smoke.js).
import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import GioUnix from 'gi://GioUnix';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk';
import IBus from 'gi://IBus';

const DICT_DIR = '/usr/share/ibus/dicts';
const DBUS_NAME = 'io.github.EmojiEverywhere';
const DBUS_PATH = '/io/github/EmojiEverywhere';
const DBUS_IFACE = 'io.github.EmojiEverywhere';
const USAGE_FILE = GLib.build_filenamev([GLib.get_user_data_dir(), 'emoji-everywhere', 'usage.json']);
const HALF_LIFE_DAYS = 14;  // wie in composer.py

// ---------------------------------------------------------------- Helfer

const languageNames = (() => {
    try {
        return new Intl.DisplayNames(['de'], {type: 'language'});
    } catch {
        return null;
    }
})();

function languageName(code) {
    try {
        const name = languageNames?.of(code.replace('_', '-'));
        if (name && name !== code)
            return name;
    } catch {
        // unbekannter Code
    }
    return code;
}

function availableLanguages() {
    const codes = [];
    try {
        const en = Gio.File.new_for_path(DICT_DIR).enumerate_children(
            'standard::name', Gio.FileQueryInfoFlags.NONE, null);
        let info;
        while ((info = en.next_file(null))) {
            const m = info.get_name().match(/^emoji-(.+)\.dict$/);
            if (m)
                codes.push(m[1]);
        }
    } catch (e) {
        logError(e, 'emoji-everywhere: Sprachen');
    }
    return codes.sort((a, b) => languageName(a).localeCompare(languageName(b), 'de'));
}

function appInfo(id) {
    try {
        return GioUnix.DesktopAppInfo.new(id);
    } catch {
        return null;
    }
}

function iconButton(iconName, tooltip, onClick) {
    const b = new Gtk.Button({
        icon_name: iconName, tooltip_text: tooltip,
        valign: Gtk.Align.CENTER, css_classes: ['flat'],
    });
    b.connect('clicked', onClick);
    return b;
}

/** Durchsuchbare Auswahlliste als Dialog. items: [{id, title, subtitle, gicon}] */
function choose(parent, title, items, onPick) {
    const dialog = new Adw.Dialog({title, content_width: 440, content_height: 600});
    const view = new Adw.ToolbarView();
    view.add_top_bar(new Adw.HeaderBar());

    const search = new Gtk.SearchEntry({
        placeholder_text: 'Suchen …',
        margin_start: 12, margin_end: 12, margin_top: 6, margin_bottom: 6,
    });
    const list = new Gtk.ListBox({
        css_classes: ['boxed-list'], selection_mode: Gtk.SelectionMode.NONE,
        margin_start: 12, margin_end: 12, margin_bottom: 12, valign: Gtk.Align.START,
    });
    for (const it of items) {
        const row = new Adw.ActionRow({
            title: it.title, subtitle: it.subtitle ?? '', use_markup: false, activatable: true,
        });
        if (it.gicon)
            row.add_prefix(new Gtk.Image({gicon: it.gicon, pixel_size: 32}));
        row.connect('activated', () => {
            onPick(it);
            dialog.close();
        });
        list.append(row);
    }
    list.set_filter_func(row => {
        const q = search.text.trim().toLowerCase();
        return !q || `${row.title} ${row.subtitle}`.toLowerCase().includes(q);
    });
    search.connect('search-changed', () => list.invalidate_filter());
    search.connect('activate', () => {  // Enter nimmt den ersten Treffer
        for (let r = list.get_first_child(); r; r = r.get_next_sibling()) {
            if (r.get_child_visible()) {
                r.emit('activated');
                return;
            }
        }
    });

    const box = new Gtk.Box({orientation: Gtk.Orientation.VERTICAL});
    box.append(search);
    box.append(new Gtk.ScrolledWindow({vexpand: true, child: list}));
    view.set_content(box);
    dialog.set_child(view);
    dialog.present(parent);
    search.grab_focus();
}

/** Zeilen einer Gruppe bei jeder Einstellungsänderung neu aufbauen. */
function dynamicRows(page, group, settings, key, build) {
    let rows = [];
    const refresh = () => {
        rows.forEach(r => group.remove(r));
        rows = build();
        rows.forEach(r => group.add(r));
    };
    const id = settings.connect(`changed::${key}`, refresh);
    page.connect('destroy', () => settings.disconnect(id));
    refresh();
    return refresh;
}

// ---------------------------------------------------------------- D-Bus / Gelerntes

function callEngine(method, params = null) {
    try {
        return Gio.DBus.session.call_sync(DBUS_NAME, DBUS_PATH, DBUS_IFACE, method, params,
            null, Gio.DBusCallFlags.NO_AUTO_START, 1000, null);
    } catch {
        return null;  // Engine läuft nicht
    }
}

function readUsageFile() {
    try {
        const [, bytes] = GLib.file_get_contents(USAGE_FILE);
        return JSON.parse(new TextDecoder().decode(bytes));
    } catch {
        return {};
    }
}

function writeUsageFile(data) {
    GLib.mkdir_with_parents(GLib.path_get_dirname(USAGE_FILE), 0o755);
    GLib.file_set_contents(USAGE_FILE, JSON.stringify(data));
}

/** [[emoji, gewicht, name], ...] - live von der Engine, sonst aus der Datei. */
function loadUsage() {
    const res = callEngine('GetUsage');
    if (res)
        return {live: true, items: JSON.parse(res.deepUnpack()[0])};
    const now = Date.now() / 1000;
    const items = Object.entries(readUsageFile()).map(([e, v]) => {
        const [score, ts] = Array.isArray(v) ? v : [v, now];
        return [e, score * 0.5 ** (Math.max(0, now - ts) / (HALF_LIFE_DAYS * 86400)), ''];
    }).filter(([, s]) => s >= 0.05).sort((a, b) => b[1] - a[1]);
    return {live: false, items};
}

function setWeight(emoji, weight) {
    if (callEngine('SetWeight', new GLib.Variant('(sd)', [emoji, weight])))
        return;
    const data = readUsageFile();
    if (weight <= 0)
        delete data[emoji];
    else
        data[emoji] = [weight, Date.now() / 1000];
    writeUsageFile(data);
}

function resetUsage() {
    if (!callEngine('ResetUsage'))
        writeUsageFile({});
}

// ---------------------------------------------------------------- Seiten

/** Status-Zeile: läuft die Engine, ist 🙂 aktiv, ist alles eingeschaltet? Live. */
function statusGroup(page, settings) {
    const group = new Adw.PreferencesGroup();
    const row = new Adw.ActionRow({title: 'Engine', use_markup: false});
    const icon = new Gtk.Image({pixel_size: 24});
    row.add_prefix(icon);
    // Ein Knopf, zwei Aufgaben: Engine läuft nicht -> IBus neu starten;
    // IBus nutzt eine andere Engine als GNOME anzeigt -> Engine wieder setzen
    const restart = new Gtk.Button({valign: Gtk.Align.CENTER});
    restart.connect('clicked', () => {
        const cmd = running ? 'ibus engine emoji-everywhere' : 'ibus restart';
        try {
            GLib.spawn_command_line_async(cmd);
            restart.sensitive = false;
            row.subtitle = running ? 'Wird repariert …' : 'Wird neu gestartet …';
            GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, running ? 1 : 4, () => {
                restart.sensitive = true;
                refreshEngine();
                return GLib.SOURCE_REMOVE;
            });
        } catch (e) {
            row.subtitle = `Fehlgeschlagen: ${e.message}`;
        }
    });
    row.add_suffix(restart);
    group.add(row);

    const sources = new Gio.Settings({schema_id: 'org.gnome.desktop.input-sources'});
    let running = false;
    let ibusEngine = null;  // was IBus tatsächlich nutzt (null = unbekannt)

    const update = () => {
        // mru-sources[0] ist die gerade aktive Eingabequelle
        const mru = sources.get_value('mru-sources').deepUnpack();
        const active = mru.length && mru[0][0] === 'ibus' && mru[0][1] === 'emoji-everywhere';
        const configured = sources.get_value('sources').deepUnpack()
            .some(([t, id]) => t === 'ibus' && id === 'emoji-everywhere');
        let state, text;
        if (!running) {
            state = 'error';
            text = configured
                ? 'Läuft nicht. Ein IBus-Neustart startet sie wieder.'
                : 'Läuft nicht und ist nicht als Eingabequelle eingerichtet (install.sh ausführen).';
        } else if (!active) {
            state = 'warning';
            text = 'Läuft, aber 🙂 ist nicht die aktive Eingabequelle. Umschalten mit Super+Leertaste.';
        } else if (ibusEngine && ibusEngine !== 'emoji-everywhere') {
            state = 'error';
            text = `GNOME zeigt 🙂, IBus nutzt aber „${ibusEngine}“ – Vorschläge kommen so nicht an.`;
        } else if (!settings.get_boolean('enabled')) {
            state = 'warning';
            text = 'Läuft, Vorschläge sind aber ausgeschaltet.';
        } else {
            state = 'success';
            text = 'Läuft und ist aktiv.';
        }
        icon.icon_name = {success: 'emblem-ok-symbolic', warning: 'dialog-warning-symbolic',
            error: 'dialog-error-symbolic'}[state];
        for (const c of ['success', 'warning', 'error'])
            icon.remove_css_class(c);
        icon.add_css_class(state);
        row.subtitle = text;
        const mismatch = running && active && ibusEngine && ibusEngine !== 'emoji-everywhere';
        restart.visible = (!running && configured) || mismatch;
        restart.label = mismatch ? 'Reparieren' : 'IBus neu starten';
        restart.tooltip_text = mismatch
            ? 'Setzt Emoji Everywhere wieder als IBus-Engine'
            : 'Startet IBus und damit die Engine neu';
    };

    // Welche Engine nutzt IBus wirklich? (GNOME kann sich da irren, z. B. nach dem Anmelden)
    const ibus = IBus.Bus.new_async_client();
    ibus.set_watch_ibus_signal(true);
    const refreshEngine = () => {
        ibus.get_global_engine_async(-1, null, (bus, res) => {
            try {
                ibusEngine = bus.get_global_engine_async_finish(res)?.get_name() ?? null;
            } catch {
                ibusEngine = null;
            }
            update();
        });
    };
    const ibusIds = [
        ibus.connect('connected', refreshEngine),
        ibus.connect('global-engine-changed', (_b, name) => {
            ibusEngine = name;
            update();
        }),
    ];

    const watchId = Gio.bus_watch_name(Gio.BusType.SESSION, DBUS_NAME, Gio.BusNameWatcherFlags.NONE,
        () => {
            running = true;
            update();
        },
        () => {
            running = false;
            update();
        });
    const ids = [
        [sources, sources.connect('changed', () => {
            update();
            refreshEngine();
        })],
        [settings, settings.connect('changed::enabled', update)],
    ];
    if (ibus.is_connected())
        refreshEngine();
    page.connect('destroy', () => {
        Gio.bus_unwatch_name(watchId);
        ibusIds.forEach(id => ibus.disconnect(id));
        ids.forEach(([obj, id]) => obj.disconnect(id));
    });
    update();
    return group;
}

function generalPage(window, settings) {
    const page = new Adw.PreferencesPage({title: 'Allgemein', icon_name: 'face-smile-symbolic'});
    page.add(statusGroup(page, settings));

    // Vorschläge
    const g = new Adw.PreferencesGroup({
        title: 'Vorschläge',
        description: 'Tippe : und den Anfang eines Namens, z. B. :thu → 👍. ' +
            '↑/↓ wählen, Enter oder Tab übernehmen, Esc schließt. ' +
            'Hautfarben: → öffnet sie (in der Leiste ohne Namen: ↑), ← bzw. ↓ geht zurück.',
    });
    const enabled = new Adw.SwitchRow({
        title: 'Emoji-Vorschläge aktiv',
        subtitle: 'Auch über die Schnelleinstellungen umschaltbar',
    });
    settings.bind('enabled', enabled, 'active', Gio.SettingsBindFlags.DEFAULT);
    g.add(enabled);

    const minChars = Adw.SpinRow.new_with_range(1, 5, 1);
    minChars.title = 'Popup ab … Zeichen';
    minChars.subtitle = 'Wie viele Zeichen nach dem Doppelpunkt nötig sind';
    settings.bind('min-chars', minChars, 'value', Gio.SettingsBindFlags.DEFAULT);
    g.add(minChars);

    const fuzzy = new Adw.SwitchRow({
        title: 'Tippfehler verzeihen',
        subtitle: 'Ab 4 Zeichen darf ein Buchstabe falsch, zu viel, zu wenig oder vertauscht sein (:smiel → 😄)',
    });
    settings.bind('fuzzy', fuzzy, 'active', Gio.SettingsBindFlags.DEFAULT);
    g.add(fuzzy);

    const emoticons = new Adw.SwitchRow({
        title: 'Emoticons ersetzen',
        subtitle: ':) → 🙂, ;) → 😉, &lt;3 → ❤️ … sofort; :D, :P, xD erst am Wortende. Backspace direkt danach macht es rückgängig.',
    });
    settings.bind('emoticons', emoticons, 'active', Gio.SettingsBindFlags.DEFAULT);
    g.add(emoticons);
    page.add(g);

    // Anzeige
    const look = new Adw.PreferencesGroup({title: 'Anzeige'});
    const names = new Adw.SwitchRow({
        title: 'Namen anzeigen',
        subtitle: 'An: Liste mit Namen untereinander · Aus: nur Emoji nebeneinander',
    });
    settings.bind('show-names', names, 'active', Gio.SettingsBindFlags.DEFAULT);
    look.add(names);

    const hint = new Adw.SwitchRow({
        title: 'Hinweiszeile anzeigen',
        subtitle: '„← zurück“ oben im Popup, solange die Hautfarben eines Emoji offen sind. Emoji mit Hautfarben sind in der Liste mit › markiert.',
    });
    settings.bind('show-hint', hint, 'active', Gio.SettingsBindFlags.DEFAULT);
    look.add(hint);
    page.add(look);

    // Sprachen
    const lg = new Adw.PreferencesGroup({
        title: 'Sprachen',
        description: 'Emoji-Namen und Schlagwörter in diesen Sprachen werden durchsucht. ' +
            'Discord-Kurzcodes wie :joy: funktionieren immer.',
    });
    lg.set_header_suffix(iconButton('list-add-symbolic', 'Sprache hinzufügen', () => {
        const current = new Set(settings.get_strv('languages'));
        const items = availableLanguages().filter(c => !current.has(c))
            .map(c => ({id: c, title: languageName(c), subtitle: c}));
        choose(window, 'Sprache hinzufügen', items,
            it => settings.set_strv('languages', [...settings.get_strv('languages'), it.id]));
    }));
    dynamicRows(page, lg, settings, 'languages', () => {
        const langs = settings.get_strv('languages');
        return langs.map(code => {
            const row = new Adw.ActionRow({title: languageName(code), subtitle: code, use_markup: false});
            const rm = iconButton('user-trash-symbolic', 'Entfernen', () =>
                settings.set_strv('languages', settings.get_strv('languages').filter(c => c !== code)));
            rm.sensitive = langs.length > 1;
            row.add_suffix(rm);
            return row;
        });
    });
    page.add(lg);
    return page;
}

const CODE_RE = /^[\p{L}\p{N}_+-]+$/u;  // wie in der Engine: Buchstaben, Ziffern, _ + -

function getCodes(settings) {
    return settings.get_value('custom-codes').deepUnpack();
}

function setCodes(settings, codes) {
    settings.set_value('custom-codes', new GLib.Variant('a{ss}', codes));
}

/** Dialog zum Anlegen/Bearbeiten eines Kürzels. */
function editCode(window, settings, oldCode = null) {
    const codes = getCodes(settings);
    const dialog = new Adw.AlertDialog({
        heading: oldCode ? 'Kürzel bearbeiten' : 'Kürzel hinzufügen',
        body: 'Tippe später :kürzel – im Popup erscheint dann dein Emoji oder Text. ' +
            'Mit :kürzel: wird direkt ersetzt.',
    });
    const list = new Gtk.ListBox({css_classes: ['boxed-list'], selection_mode: Gtk.SelectionMode.NONE});
    const code = new Adw.EntryRow({title: 'Kürzel (ohne Doppelpunkte)', text: oldCode ?? ''});
    const text = new Adw.EntryRow({title: 'Emoji oder Text', text: oldCode ? codes[oldCode] : ''});
    list.append(code);
    list.append(text);
    dialog.set_extra_child(list);
    dialog.add_response('cancel', 'Abbrechen');
    dialog.add_response('save', 'Speichern');
    dialog.set_response_appearance('save', Adw.ResponseAppearance.SUGGESTED);
    dialog.set_default_response('save');
    dialog.set_close_response('cancel');

    const validate = () => {
        const c = code.text.trim().toLowerCase().replace(/^:+|:+$/g, '');
        const ok = CODE_RE.test(c) && text.text.trim() !== '' &&
            (c === oldCode || !(c in codes));
        dialog.set_response_enabled('save', ok);
        if (c && !CODE_RE.test(c))
            code.add_css_class('error');
        else
            code.remove_css_class('error');
        return c;
    };
    code.connect('changed', validate);
    text.connect('changed', validate);
    validate();

    dialog.connect('response', (_d, r) => {
        if (r !== 'save')
            return;
        const c = validate();
        const next = getCodes(settings);
        if (oldCode)
            delete next[oldCode];
        next[c] = text.text.trim();
        setCodes(settings, next);
    });
    dialog.present(window);
}

function codesPage(window, settings) {
    const page = new Adw.PreferencesPage({title: 'Kürzel', icon_name: 'document-edit-symbolic'});
    const g = new Adw.PreferencesGroup({
        title: 'Eigene Kürzel',
        description: 'Eigene Kurzcodes für Emoji oder ganze Textbausteine, z. B. ' +
            ':shrug → ¯\\_(ツ)_/¯ oder :mfg → „Mit freundlichen Grüßen“. ' +
            'Sie stehen im Popup vor gleichnamigen Emoji.',
    });
    g.set_header_suffix(iconButton('list-add-symbolic', 'Kürzel hinzufügen',
        () => editCode(window, settings)));
    dynamicRows(page, g, settings, 'custom-codes', () => {
        const codes = getCodes(settings);
        const keys = Object.keys(codes).sort();
        if (!keys.length) {
            return [new Adw.ActionRow({
                title: 'Noch keine eigenen Kürzel',
                subtitle: 'Mit + oben rechts anlegen',
                css_classes: ['dim-label'],
            })];
        }
        return keys.map(c => {
            const row = new Adw.ActionRow({title: `:${c}`, subtitle: codes[c], use_markup: false});
            row.add_suffix(iconButton('document-edit-symbolic', 'Bearbeiten',
                () => editCode(window, settings, c)));
            row.add_suffix(iconButton('user-trash-symbolic', 'Entfernen', () => {
                const next = getCodes(settings);
                delete next[c];
                setCodes(settings, next);
            }));
            return row;
        });
    });
    page.add(g);
    return page;
}

function appsPage(window, settings) {
    const page = new Adw.PreferencesPage({title: 'Apps', icon_name: 'view-app-grid-symbolic'});

    const g = new Adw.PreferencesGroup({
        title: 'Ausnahmen',
        description: 'In diesen Apps bleibt Emoji Everywhere still. Die gerade aktive App ' +
            'kannst du auch direkt in den Schnelleinstellungen (Emoji ▸) ausnehmen.',
    });
    g.set_header_suffix(iconButton('list-add-symbolic', 'App hinzufügen', () => {
        const current = new Set(settings.get_strv('excluded-apps'));
        const items = Gio.AppInfo.get_all()
            .filter(a => a.should_show() && a.get_id() && !current.has(a.get_id()))
            .map(a => ({id: a.get_id(), title: a.get_display_name(), subtitle: a.get_id(), gicon: a.get_icon()}))
            .sort((a, b) => a.title.localeCompare(b.title, 'de'));
        choose(window, 'App ausnehmen', items,
            it => settings.set_strv('excluded-apps', [...settings.get_strv('excluded-apps'), it.id]));
    }));
    dynamicRows(page, g, settings, 'excluded-apps', () => {
        const ids = settings.get_strv('excluded-apps');
        if (!ids.length)
            return [new Adw.ActionRow({title: 'Keine Ausnahmen', css_classes: ['dim-label']})];
        return ids.map(id => {
            const info = appInfo(id);
            const row = new Adw.ActionRow({title: info?.get_display_name() ?? id, subtitle: id, use_markup: false});
            row.add_prefix(new Gtk.Image({
                gicon: info?.get_icon() ?? Gio.ThemedIcon.new('application-x-executable'),
                pixel_size: 32,
            }));
            row.add_suffix(iconButton('user-trash-symbolic', 'Entfernen', () =>
                settings.set_strv('excluded-apps', settings.get_strv('excluded-apps').filter(a => a !== id))));
            return row;
        });
    });
    page.add(g);

    const help = new Adw.PreferencesGroup({title: 'Funktioniert in einer App gar nicht?'});
    help.add(new Adw.ActionRow({
        title: 'Wahrscheinlich läuft sie über X11 ohne IBus-Unterstützung',
        subtitle: 'Typisch für Snaps/Flatpaks, die X11 erzwingen (z. B. VS Code als Snap). ' +
            'Prüfen mit „xlsclients“ im Terminal. Abhilfe: Version aus dem Paket-Repo nutzen ' +
            'oder die App nativ unter Wayland starten (--enable-wayland-ime).',
        subtitle_lines: 0, use_markup: false,
    }));
    page.add(help);
    return page;
}

function learnedPage(window) {
    const page = new Adw.PreferencesPage({title: 'Gelernt', icon_name: 'starred-symbolic'});
    const g = new Adw.PreferencesGroup({
        title: 'Häufig benutzt',
        description: 'Was du oft wählst, steht in den Vorschlägen weiter oben, auch vor ' +
            'besser passenden Namen. Gewichte halbieren sich nach 14 Tagen ohne Benutzung. ' +
            'Du kannst sie hier anpassen; 0 oder 🗑 entfernt ein Emoji.',
    });
    page.add(g);

    let rows = [];
    let updating = false;
    const refresh = () => {
        rows.forEach(r => g.remove(r));
        rows = [];
        const {live, items} = loadUsage();
        if (!live) {
            rows.push(new Adw.ActionRow({
                title: 'Engine läuft gerade nicht',
                subtitle: 'Angezeigt wird der zuletzt gespeicherte Stand.',
                css_classes: ['dim-label'],
            }));
        }
        if (!items.length)
            rows.push(new Adw.ActionRow({title: 'Noch nichts gelernt', css_classes: ['dim-label']}));
        for (const [emoji, weight, name] of items) {
            const row = Adw.SpinRow.new_with_range(0, 99, 0.5);
            row.use_markup = false;
            row.title = name ? `:${name}:` : emoji;
            row.digits = 1;
            row.value = weight;
            row.add_prefix(new Gtk.Label({label: emoji, css_classes: ['title-2'], width_chars: 2}));
            row.connect('notify::value', () => {
                if (!updating)
                    setWeight(emoji, row.value);
            });
            row.add_suffix(iconButton('user-trash-symbolic', 'Vergessen', () => {
                setWeight(emoji, 0);
                refresh();
            }));
            rows.push(row);
        }
        updating = true;
        rows.forEach(r => g.add(r));
        updating = false;
    };
    g.set_header_suffix(iconButton('view-refresh-symbolic', 'Aktualisieren', refresh));

    const danger = new Adw.PreferencesGroup();
    const reset = new Adw.ButtonRow({title: 'Alles vergessen', css_classes: ['destructive-action']});
    reset.connect('activated', () => {
        const ask = new Adw.AlertDialog({
            heading: 'Gelerntes zurücksetzen?',
            body: 'Alle Gewichte werden gelöscht. Die Vorschläge sind danach wieder in der Standard-Reihenfolge.',
        });
        ask.add_response('cancel', 'Abbrechen');
        ask.add_response('reset', 'Zurücksetzen');
        ask.set_response_appearance('reset', Adw.ResponseAppearance.DESTRUCTIVE);
        ask.connect('response', (_d, r) => {
            if (r === 'reset') {
                resetUsage();
                refresh();
            }
        });
        ask.present(window);
    });
    danger.add(reset);
    page.add(danger);

    // Beim Öffnen der Seite frisch laden (es wird ja nebenher weitergetippt)
    page.connect('map', refresh);
    refresh();
    return page;
}

export function buildPreferences(window, settings) {
    window.set_default_size(640, 760);
    window.search_enabled = true;
    window.add(generalPage(window, settings));
    window.add(codesPage(window, settings));
    window.add(appsPage(window, settings));
    window.add(learnedPage(window));
}
