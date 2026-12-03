// SPDX-License-Identifier: GPL-2.0-or-later
//
// Preferences window (GTK/libadwaita): General · Codes · Apps · Learned.
// Interface only: decisions and rules come from core/logic.js, system access goes
// through the platform adapter (platform.js). No resource:/// imports, so it also runs
// outside gnome-extensions prefs (e.g. in tests/gnome/prefs_smoke.js).
import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk';

import {N_, _, format} from '../core/i18n.js';
import * as core from '../core/logic.js';
import {LANGUAGE_NAMES, applyLanguage, availableLanguages, uiLocale} from './language.js';
import {createPlatform} from './platform.js';

// ---------------------------------------------------------------- Building blocks

function iconButton(iconName, tooltip, onClick) {
    const b = new Gtk.Button({
        icon_name: iconName, tooltip_text: tooltip,
        valign: Gtk.Align.CENTER, css_classes: ['flat'],
    });
    b.connect('clicked', onClick);
    return b;
}

/** Searchable selection list as a dialog. items: [{id, title, subtitle, gicon}] */
function choose(parent, title, items, onPick) {
    const dialog = new Adw.Dialog({title, content_width: 440, content_height: 600});
    const view = new Adw.ToolbarView();
    view.add_top_bar(new Adw.HeaderBar());

    const search = new Gtk.SearchEntry({
        placeholder_text: _('Search …'),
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
    search.connect('activate', () => {  // Enter takes the first match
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

/** Rebuilds the rows of a group whenever the setting changes. */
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

// ---------------------------------------------------------------- Learned emoji

/** Live from the engine, otherwise from the file. */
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

// ---------------------------------------------------------------- Pages

/** Status row: is the engine running, active, switched on? Updated live. */
function statusGroup(page, settings, platform) {
    const group = new Adw.PreferencesGroup();
    const row = new Adw.ActionRow({title: _('Engine'), use_markup: false});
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
        button.label = action === 'repair' ? _('Repair') : _('Restart IBus');
        button.tooltip_text = action === 'repair'
            ? _('Makes Emoji Everywhere the IBus engine again')
            : _('Restarts IBus and with it the engine');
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
            row.subtitle = action === 'repair' ? _('Repairing …') : _('Restarting …');
            platform.later(action === 'repair' ? 1 : 4, () => {
                button.sensitive = true;
                watcher.refresh();
            });
        } catch (e) {
            row.subtitle = format(_('Failed: %s'), e.message);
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

function generalPage(window, settings, platform, ext) {
    const page = new Adw.PreferencesPage({title: _('General'), icon_name: 'face-smile-symbolic'});
    page.add(statusGroup(page, settings, platform));
    const locale = uiLocale(settings.get_string('language'));

    // Suggestions
    const g = new Adw.PreferencesGroup({
        title: _('Suggestions'),
        description: _('Type : and the start of a name, e.g. :thu → 👍. ' +
            '↑/↓ select, Enter or Tab insert, Esc closes. ' +
            'Variants: → opens them (in the bar without names: ↑), ← or ↓ goes back.'),
    });
    const enabled = new Adw.SwitchRow({
        title: _('Emoji suggestions'),
        subtitle: platform.inputSources ? _('Can also be switched in Quick Settings') : '',
    });
    settings.bind('enabled', enabled, 'active', Gio.SettingsBindFlags.DEFAULT);
    g.add(enabled);

    const minChars = Adw.SpinRow.new_with_range(1, 5, 1);
    minChars.title = _('Popup after … characters');
    minChars.subtitle = _('How many characters are needed after the colon');
    settings.bind('min-chars', minChars, 'value', Gio.SettingsBindFlags.DEFAULT);
    g.add(minChars);

    const fuzzy = new Adw.SwitchRow({
        title: _('Forgive typos'),
        subtitle: _('From 4 characters on, one letter may be wrong, extra, missing or swapped (:smiel → 😄)'),
    });
    settings.bind('fuzzy', fuzzy, 'active', Gio.SettingsBindFlags.DEFAULT);
    g.add(fuzzy);

    const emoticons = new Adw.SwitchRow({
        title: _('Replace emoticons'),
        subtitle: _(':) → 🙂, ;) → 😉, &lt;3 → ❤️ … immediately; :D, :P, xD at the end of the word. Backspace right after undoes it.'),
    });
    settings.bind('emoticons', emoticons, 'active', Gio.SettingsBindFlags.DEFAULT);
    g.add(emoticons);
    page.add(g);

    // Display
    const look = new Adw.PreferencesGroup({title: _('Display')});
    look.add(languageRow(settings, ext));
    const names = new Adw.SwitchRow({
        title: _('Show names'),
        subtitle: _('On: list with names · Off: only emoji, side by side'),
    });
    settings.bind('show-names', names, 'active', Gio.SettingsBindFlags.DEFAULT);
    look.add(names);

    const hint = new Adw.SwitchRow({
        title: _('Show hint line'),
        subtitle: _('“← back” at the top of the popup while the variants of an emoji are open. Emoji with variants are marked with › in the list.'),
    });
    settings.bind('show-hint', hint, 'active', Gio.SettingsBindFlags.DEFAULT);
    look.add(hint);
    page.add(look);

    // Languages of the emoji names
    const lg = new Adw.PreferencesGroup({
        title: _('Emoji name languages'),
        description: _('Emoji names and keywords in these languages are searched. ' +
            'Discord shortcodes like :joy: always work.'),
    });
    lg.set_header_suffix(iconButton('list-add-symbolic', _('Add language'), () => {
        const current = settings.get_strv('languages');
        const items = core.sortByLanguageName(platform.dictionaries.languageCodes(), locale)
            .filter(c => !current.includes(c))
            .map(c => ({id: c, title: core.languageName(c, locale), subtitle: c}));
        choose(window, _('Add language'), items,
            it => settings.set_strv('languages', core.added(settings.get_strv('languages'), it.id)));
    }));
    dynamicRows(page, lg, settings, 'languages', () => {
        const langs = settings.get_strv('languages');
        return langs.map(code => {
            const row = new Adw.ActionRow({title: core.languageName(code, locale), subtitle: code, use_markup: false});
            const rm = iconButton('user-trash-symbolic', _('Remove'), () =>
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

/** Dialog to add or edit a custom code. */
function editCode(window, settings, oldCode = null) {
    const codes = getCodes(settings);
    const dialog = new Adw.AlertDialog({
        heading: oldCode ? _('Edit code') : _('Add code'),
        body: _('Later, type :code and your emoji or text appears in the popup. ' +
            ':code: replaces it directly.'),
    });
    const list = new Gtk.ListBox({css_classes: ['boxed-list'], selection_mode: Gtk.SelectionMode.NONE});
    const code = new Adw.EntryRow({title: _('Code (without colons)'), text: oldCode ?? ''});
    const text = new Adw.EntryRow({title: _('Emoji or text'), text: oldCode ? codes[oldCode] : ''});
    list.append(code);
    list.append(text);
    dialog.set_extra_child(list);
    dialog.add_response('cancel', _('Cancel'));
    dialog.add_response('save', _('Save'));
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
    const page = new Adw.PreferencesPage({title: _('Codes'), icon_name: 'document-edit-symbolic'});
    const g = new Adw.PreferencesGroup({
        title: _('Custom codes'),
        description: _('Your own shortcodes for emoji or whole snippets of text, e.g. ' +
            ':shrug → ¯\\_(ツ)_/¯ or :br → “Best regards”. ' +
            'In the popup they come before emoji of the same name.'),
    });
    g.set_header_suffix(iconButton('list-add-symbolic', _('Add code'),
        () => editCode(window, settings)));
    dynamicRows(page, g, settings, 'custom-codes', () => {
        const codes = getCodes(settings);
        const keys = Object.keys(codes).sort();
        if (!keys.length) {
            return [new Adw.ActionRow({
                title: _('No custom codes yet'),
                subtitle: _('Add one with + at the top right'),
                css_classes: ['dim-label'],
            })];
        }
        return keys.map(c => {
            const row = new Adw.ActionRow({title: `:${c}`, subtitle: codes[c], use_markup: false});
            row.add_suffix(iconButton('document-edit-symbolic', _('Edit'),
                () => editCode(window, settings, c)));
            row.add_suffix(iconButton('user-trash-symbolic', _('Remove'),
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
        title: _('Exceptions'),
        description: platform.inputSources
            ? _('Emoji Everywhere stays quiet in these apps. You can also exclude the active app directly in Quick Settings (Emoji ▸).')
            : _('Emoji Everywhere stays quiet in these apps. This only works if the desktop reports the active app to the engine (on GNOME, the extension does).'),
    });
    g.set_header_suffix(iconButton('list-add-symbolic', _('Add app'), () => {
        const current = settings.get_strv('excluded-apps');
        const items = platform.apps.list()
            .filter(a => !current.includes(a.id))
            .map(a => ({...a, subtitle: a.id}))
            .sort((a, b) => a.title.localeCompare(b.title, uiLocale(settings.get_string('language'))));
        choose(window, _('Exclude app'), items,
            it => settings.set_strv('excluded-apps', core.added(settings.get_strv('excluded-apps'), it.id)));
    }));
    dynamicRows(page, g, settings, 'excluded-apps', () => {
        const ids = settings.get_strv('excluded-apps');
        if (!ids.length)
            return [new Adw.ActionRow({title: _('No exceptions'), css_classes: ['dim-label']})];
        return ids.map(id => {
            const info = platform.apps.info(id);
            const row = new Adw.ActionRow({title: info?.title ?? id, subtitle: id, use_markup: false});
            row.add_prefix(new Gtk.Image({gicon: info?.gicon ?? platform.apps.fallbackIcon(), pixel_size: 32}));
            row.add_suffix(iconButton('user-trash-symbolic', _('Remove'), () =>
                settings.set_strv('excluded-apps', core.removed(settings.get_strv('excluded-apps'), id))));
            return row;
        });
    });
    page.add(g);

    const help = new Adw.PreferencesGroup({title: _('Not working in an app at all?')});
    help.add(new Adw.ActionRow({
        title: _('It probably runs on X11 without IBus support'),
        subtitle: _('Typical for snaps or flatpaks that force X11 (e.g. VS Code as a snap). ' +
            'Check with “xlsclients” in a terminal. Fix: use the version from the package repository ' +
            'or start the app natively on Wayland (--enable-wayland-ime).'),
        subtitle_lines: 0, use_markup: false,
    }));
    page.add(help);
    return page;
}

function learnedPage(window, platform) {
    const page = new Adw.PreferencesPage({title: _('Learned'), icon_name: 'starred-symbolic'});
    const g = new Adw.PreferencesGroup({
        title: _('Frequently used'),
        description: format(_('What you choose often moves up in the suggestions, even ahead of ' +
            'better matching names. Weights halve after %d days without use. ' +
            'You can adjust them here; 0 or 🗑 removes an emoji.'), core.HALF_LIFE_DAYS),
    });
    page.add(g);

    let rows = [];
    let updating = false;
    // Adding rows sets their value once; that is no change by the user
    const onWeightChanged = row => {
        if (!updating)
            setWeight(platform, row.emoji, row.value);
    };
    const refresh = () => {
        rows.forEach(r => g.remove(r));
        rows = [];
        const {live, items} = loadUsage(platform);
        if (!live) {
            rows.push(new Adw.ActionRow({
                title: _('The engine is not running'),
                subtitle: _('Showing the last saved state.'),
                css_classes: ['dim-label'],
            }));
        }
        if (!items.length)
            rows.push(new Adw.ActionRow({title: _('Nothing learned yet'), css_classes: ['dim-label']}));
        for (const [emoji, weight, name] of items) {
            const row = Adw.SpinRow.new_with_range(0, 99, 0.5);
            row.use_markup = false;
            row.title = name ? `:${name}:` : emoji;
            row.digits = 1;
            row.emoji = emoji;
            row.value = weight;
            row.add_prefix(new Gtk.Label({label: emoji, css_classes: ['title-2'], width_chars: 2}));
            row.connect('notify::value', onWeightChanged);
            row.add_suffix(iconButton('user-trash-symbolic', _('Forget'), () => {
                setWeight(platform, emoji, 0);
                refresh();
            }));
            rows.push(row);
        }
        updating = true;
        rows.forEach(r => g.add(r));
        updating = false;
    };
    g.set_header_suffix(iconButton('view-refresh-symbolic', _('Refresh'), refresh));

    const danger = new Adw.PreferencesGroup();
    const reset = new Adw.ButtonRow({title: _('Forget everything'), css_classes: ['destructive-action']});
    reset.connect('activated', () => {
        const ask = new Adw.AlertDialog({
            heading: _('Reset learned emoji?'),
            body: _('All weights are deleted. The suggestions are back in their default order.'),
        });
        ask.add_response('cancel', _('Cancel'));
        ask.add_response('reset', _('Reset'));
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

    // Reload when the page is shown (typing goes on meanwhile)
    page.connect('map', refresh);
    refresh();
    return page;
}

/** Language of the extension: system language or one of the bundled translations. */
function languageRow(settings, ext) {
    const languages = [['', N_('System language')],
        ...(ext ? availableLanguages(ext) : ['en']).map(code => [code, LANGUAGE_NAMES[code] ?? code])];
    const row = new Adw.ComboRow({
        title: _('Language'),
        subtitle: _('Applies to the menu and the popup immediately and to this window when reopened'),
        model: Gtk.StringList.new(languages.map(([, label]) => _(label))),
    });
    const sync = () => {
        const i = languages.findIndex(([code]) => code === settings.get_string('language'));
        row.selected = Math.max(i, 0);
    };
    sync();
    row.connect('notify::selected', () => {
        const code = languages[row.selected]?.[0] ?? '';
        if (settings.get_string('language') !== code)
            settings.set_string('language', code);
    });
    const id = settings.connect('changed::language', sync);
    row.connect('destroy', () => settings.disconnect(id));
    return row;
}

/**
 * window: Adw.PreferencesWindow, settings: Gio.Settings,
 * ext: ExtensionPreferences, or a stand-in with path, metadata, gettext and ngettext (tests);
 * null leaves the language alone. platform: see platform.js
 */
export function buildPreferences(window, settings, ext, platform = createPlatform()) {
    if (ext)
        applyLanguage(ext, settings.get_string('language'));
    window.set_default_size(640, 760);
    window.search_enabled = true;
    window.add(generalPage(window, settings, platform, ext));
    window.add(codesPage(window, settings));
    window.add(appsPage(window, settings, platform));
    window.add(learnedPage(window, platform));
}
