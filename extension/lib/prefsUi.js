// SPDX-License-Identifier: GPL-2.0-or-later
//
// Einstellungsfenster (GTK/libadwaita). Nur Oberfläche: Entscheidungen und Regeln
// kommen aus core.js, Systemzugriffe über den Plattform-Adapter (platform.js).
// Ohne resource:///-Importe, damit es auch außerhalb der GNOME Shell läuft:
// in gnome-extensions prefs, als eigenständige App (emoji-everywhere-settings,
// z. B. unter KDE) und im Test (tests/prefs_smoke.js).
import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk';

import * as core from './core.js';
import {createPlatform} from './platform.js';

// ---------------------------------------------------------------- Bausteine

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
    list.set_filter_func(row => core.matchesQuery({title: row.title, subtitle: row.subtitle}, search.text));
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

// ---------------------------------------------------------------- Gelerntes

/** Live von der Engine, sonst aus der Datei. */
function loadUsage(platform) {
    const live = platform.engine.getUsage();
    if (live)
        return {live: true, items: live};
    return {live: false, items: core.usageItems(platform.usage.read(), platform.nowSec())};
}

function setWeight(platform, emoji, weight) {
    if (!platform.engine.setWeight(emoji, weight))
        platform.usage.write(core.withWeight(platform.usage.read(), emoji, weight, platform.nowSec()));
}

function resetUsage(platform) {
    if (!platform.engine.resetUsage())
        platform.usage.write({});
}

// ---------------------------------------------------------------- Seiten

/** Status-Zeile: läuft die Engine, ist sie aktiv, ist alles eingeschaltet? Live. */
function statusGroup(page, settings, platform) {
    const group = new Adw.PreferencesGroup();
    const row = new Adw.ActionRow({title: 'Engine', use_markup: false});
    const icon = new Gtk.Image({pixel_size: 24});
    row.add_prefix(icon);
    const button = new Gtk.Button({valign: Gtk.Align.CENTER});
    row.add_suffix(button);
    group.add(row);

    let running = false;
    let ibusEngine = null;
    let action = null;

    const update = () => {
        const sources = platform.inputSources?.state() ?? {configured: null, active: null};
        const status = core.evaluateStatus({
            running, ibusEngine, enabled: settings.get_boolean('enabled'), ...sources,
        });
        action = status.action;
        icon.icon_name = {success: 'emblem-ok-symbolic', warning: 'dialog-warning-symbolic',
            error: 'dialog-error-symbolic'}[status.state];
        for (const c of ['success', 'warning', 'error'])
            icon.remove_css_class(c);
        icon.add_css_class(status.state);
        row.subtitle = status.text;
        button.visible = action !== null;
        button.label = action === 'repair' ? 'Reparieren' : 'IBus neu starten';
        button.tooltip_text = action === 'repair'
            ? 'Setzt Emoji Everywhere wieder als IBus-Engine'
            : 'Startet IBus und damit die Engine neu';
    };

    const watcher = platform.ibus.watchGlobalEngine(name => {
        ibusEngine = name;
        update();
    });
    button.connect('clicked', () => {
        try {
            if (action === 'repair')
                platform.ibus.activateEngine();
            else
                platform.ibus.restart();
            button.sensitive = false;
            row.subtitle = action === 'repair' ? 'Wird repariert …' : 'Wird neu gestartet …';
            platform.later(action === 'repair' ? 1 : 4, () => {
                button.sensitive = true;
                watcher.refresh();
            });
        } catch (e) {
            row.subtitle = `Fehlgeschlagen: ${e.message}`;
        }
    });

    const stops = [
        platform.engine.watch(isRunning => {
            running = isRunning;
            update();
        }),
        () => watcher.stop(),
    ];
    if (platform.inputSources) {
        stops.push(platform.inputSources.watch(() => {
            update();
            watcher.refresh();
        }));
    }
    const enabledId = settings.connect('changed::enabled', update);
    stops.push(() => settings.disconnect(enabledId));
    page.connect('destroy', () => stops.forEach(stop => stop()));
    update();
    return group;
}

function generalPage(window, settings, platform) {
    const page = new Adw.PreferencesPage({title: 'Allgemein', icon_name: 'face-smile-symbolic'});
    page.add(statusGroup(page, settings, platform));

    // Vorschläge
    const g = new Adw.PreferencesGroup({
        title: 'Vorschläge',
        description: 'Tippe : und den Anfang eines Namens, z. B. :thu → 👍. ' +
            '↑/↓ wählen, Enter oder Tab übernehmen, Esc schließt. ' +
            'Varianten: → öffnet sie (in der Leiste ohne Namen: ↑), ← bzw. ↓ geht zurück.',
    });
    const enabled = new Adw.SwitchRow({
        title: 'Emoji-Vorschläge aktiv',
        subtitle: platform.inputSources ? 'Auch über die Schnelleinstellungen umschaltbar' : '',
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
        subtitle: '„← zurück“ oben im Popup, solange die Varianten eines Emoji offen sind. Emoji mit Varianten sind in der Liste mit › markiert.',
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
        const current = settings.get_strv('languages');
        const items = core.sortByLanguageName(platform.dictionaries.languageCodes())
            .filter(c => !current.includes(c))
            .map(c => ({id: c, title: core.languageName(c), subtitle: c}));
        choose(window, 'Sprache hinzufügen', items,
            it => settings.set_strv('languages', core.added(settings.get_strv('languages'), it.id)));
    }));
    dynamicRows(page, lg, settings, 'languages', () => {
        const langs = settings.get_strv('languages');
        return langs.map(code => {
            const row = new Adw.ActionRow({title: core.languageName(code), subtitle: code, use_markup: false});
            const rm = iconButton('user-trash-symbolic', 'Entfernen', () =>
                settings.set_strv('languages', core.removed(settings.get_strv('languages'), code)));
            rm.sensitive = langs.length > 1;
            row.add_suffix(rm);
            return row;
        });
    });
    page.add(lg);
    return page;
}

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
        const c = core.normalizeCode(code.text);
        dialog.set_response_enabled('save', core.canSaveCode({code: c, text: text.text, codes, oldCode}));
        if (c && !core.isValidCode(c))
            code.add_css_class('error');
        else
            code.remove_css_class('error');
        return c;
    };
    code.connect('changed', validate);
    text.connect('changed', validate);
    validate();

    dialog.connect('response', (_d, r) => {
        if (r === 'save')
            setCodes(settings, core.withCode(getCodes(settings), {code: validate(), text: text.text, oldCode}));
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
            row.add_suffix(iconButton('user-trash-symbolic', 'Entfernen',
                () => setCodes(settings, core.withoutCode(getCodes(settings), c))));
            return row;
        });
    });
    page.add(g);
    return page;
}

function appsPage(window, settings, platform) {
    const page = new Adw.PreferencesPage({title: 'Apps', icon_name: 'view-app-grid-symbolic'});

    const g = new Adw.PreferencesGroup({
        title: 'Ausnahmen',
        description: 'In diesen Apps bleibt Emoji Everywhere still.' + (platform.inputSources
            ? ' Die gerade aktive App kannst du auch direkt in den Schnelleinstellungen (Emoji ▸) ausnehmen.'
            : ' Wirkt nur, wenn der Desktop der Engine die aktive App meldet (unter GNOME die Extension).'),
    });
    g.set_header_suffix(iconButton('list-add-symbolic', 'App hinzufügen', () => {
        const current = settings.get_strv('excluded-apps');
        const items = platform.apps.list()
            .filter(a => !current.includes(a.id))
            .map(a => ({...a, subtitle: a.id}))
            .sort((a, b) => a.title.localeCompare(b.title, 'de'));
        choose(window, 'App ausnehmen', items,
            it => settings.set_strv('excluded-apps', core.added(settings.get_strv('excluded-apps'), it.id)));
    }));
    dynamicRows(page, g, settings, 'excluded-apps', () => {
        const ids = settings.get_strv('excluded-apps');
        if (!ids.length)
            return [new Adw.ActionRow({title: 'Keine Ausnahmen', css_classes: ['dim-label']})];
        return ids.map(id => {
            const info = platform.apps.info(id);
            const row = new Adw.ActionRow({title: info?.title ?? id, subtitle: id, use_markup: false});
            row.add_prefix(new Gtk.Image({gicon: info?.gicon ?? platform.apps.fallbackIcon(), pixel_size: 32}));
            row.add_suffix(iconButton('user-trash-symbolic', 'Entfernen', () =>
                settings.set_strv('excluded-apps', core.removed(settings.get_strv('excluded-apps'), id))));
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

function learnedPage(window, platform) {
    const page = new Adw.PreferencesPage({title: 'Gelernt', icon_name: 'starred-symbolic'});
    const g = new Adw.PreferencesGroup({
        title: 'Häufig benutzt',
        description: 'Was du oft wählst, steht in den Vorschlägen weiter oben, auch vor ' +
            `besser passenden Namen. Gewichte halbieren sich nach ${core.HALF_LIFE_DAYS} Tagen ` +
            'ohne Benutzung. Du kannst sie hier anpassen; 0 oder 🗑 entfernt ein Emoji.',
    });
    page.add(g);

    let rows = [];
    let updating = false;
    const refresh = () => {
        rows.forEach(r => g.remove(r));
        rows = [];
        const {live, items} = loadUsage(platform);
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
                    setWeight(platform, emoji, row.value);
            });
            row.add_suffix(iconButton('user-trash-symbolic', 'Vergessen', () => {
                setWeight(platform, emoji, 0);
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
                resetUsage(platform);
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

/** window: Adw.PreferencesWindow, settings: Gio.Settings, platform: siehe platform.js */
export function buildPreferences(window, settings, platform = createPlatform()) {
    window.set_default_size(640, 760);
    window.search_enabled = true;
    window.add(generalPage(window, settings, platform));
    window.add(codesPage(window, settings));
    window.add(appsPage(window, settings, platform));
    window.add(learnedPage(window, platform));
}
