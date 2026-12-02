// SPDX-License-Identifier: GPL-2.0-or-later
//
// Plattform-Adapter für die Einstellungen (GLib/Gio/IBus). Alles, was das System
// anfasst - D-Bus zur Engine, Dateien, IBus, App-Liste, Eingabequellen - läuft
// hierüber; die Logik dazu steckt in core.js. Für einen anderen Desktop wird nur
// dieser Adapter (bzw. sein desktop-spezifischer Teil) und die Oberfläche ersetzt.
//
// Desktop-spezifisch ist nur inputSources: GNOME verwaltet Eingabequellen in
// org.gnome.desktop.input-sources. Auf anderen Desktops ist es null, und der
// Status bewertet dann nur Engine und IBus.
import Gio from 'gi://Gio';
import GioUnix from 'gi://GioUnix';
import GLib from 'gi://GLib';
import IBus from 'gi://IBus';

import {DBUS, ENGINE_ID, languageCodes} from '../core/logic.js';

const DICT_DIR = '/usr/share/ibus/dicts';

function engineAdapter() {
    const call = (method, params = null) => {
        try {
            return Gio.DBus.session.call_sync(DBUS.name, DBUS.path, DBUS.iface, method, params,
                null, Gio.DBusCallFlags.NO_AUTO_START, 1000, null);
        } catch {
            return null;  // Engine läuft nicht
        }
    };
    return {
        /** [[emoji, gewicht, name], ...] oder null, wenn die Engine nicht läuft. */
        getUsage() {
            const res = call('GetUsage');
            return res ? JSON.parse(res.deepUnpack()[0]) : null;
        },
        setWeight: (emoji, weight) => call('SetWeight', new GLib.Variant('(sd)', [emoji, weight])) !== null,
        resetUsage: () => call('ResetUsage') !== null,
        /** onChange(running) bei Start/Ende der Engine. Gibt eine Abmelde-Funktion zurück. */
        watch(onChange) {
            const id = Gio.bus_watch_name(Gio.BusType.SESSION, DBUS.name, Gio.BusNameWatcherFlags.NONE,
                () => onChange(true), () => onChange(false));
            return () => Gio.bus_unwatch_name(id);
        },
    };
}

function usageStore() {
    const file = GLib.build_filenamev([GLib.get_user_data_dir(), 'emoji-everywhere', 'usage.json']);
    return {
        read() {
            try {
                const [, bytes] = GLib.file_get_contents(file);
                return JSON.parse(new TextDecoder().decode(bytes));
            } catch {
                return {};
            }
        },
        write(data) {
            GLib.mkdir_with_parents(GLib.path_get_dirname(file), 0o755);
            GLib.file_set_contents(file, JSON.stringify(data));
        },
    };
}

function listDictionaryFiles() {
    const names = [];
    try {
        const en = Gio.File.new_for_path(DICT_DIR).enumerate_children(
            'standard::name', Gio.FileQueryInfoFlags.NONE, null);
        let info;
        while ((info = en.next_file(null)))
            names.push(info.get_name());
    } catch (e) {
        console.error('emoji-everywhere: Sprachen', e);
    }
    return names;
}

function appsAdapter() {
    return {
        /** [{id, title, gicon}] aller sichtbaren Apps (.desktop-Dateien, desktop-neutral). */
        list: () => Gio.AppInfo.get_all()
            .filter(a => a.should_show() && a.get_id())
            .map(a => ({id: a.get_id(), title: a.get_display_name(), gicon: a.get_icon()})),
        info(id) {
            try {
                const a = GioUnix.DesktopAppInfo.new(id);
                return a ? {title: a.get_display_name(), gicon: a.get_icon()} : null;
            } catch {
                return null;
            }
        },
        fallbackIcon: () => Gio.ThemedIcon.new('application-x-executable'),
    };
}

function ibusAdapter() {
    return {
        /** onChange(name|null) bei jedem Wechsel der tatsächlich genutzten IBus-Engine. */
        watchGlobalEngine(onChange) {
            const bus = IBus.Bus.new_async_client();
            bus.set_watch_ibus_signal(true);
            const query = () => bus.get_global_engine_async(-1, null, (b, res) => {
                let name = null;
                try {
                    name = b.get_global_engine_async_finish(res)?.get_name() ?? null;
                } catch {
                    // IBus nicht erreichbar
                }
                onChange(name);
            });
            const ids = [
                bus.connect('connected', query),
                bus.connect('global-engine-changed', (_b, name) => onChange(name)),
            ];
            if (bus.is_connected())
                query();
            return {refresh: query, stop: () => ids.forEach(id => bus.disconnect(id))};
        },
        restart: () => GLib.spawn_command_line_async('ibus restart'),
        activateEngine: () => GLib.spawn_command_line_async(`ibus engine ${ENGINE_ID}`),
    };
}

/** GNOME: Eingabequellen aus org.gnome.desktop.input-sources. */
function gnomeInputSources() {
    const settings = new Gio.Settings({schema_id: 'org.gnome.desktop.input-sources'});
    const isOurs = ([type, id]) => type === 'ibus' && id === ENGINE_ID;
    return {
        /** {configured: in der Liste?, active: gerade gewählt? (mru-sources[0])} */
        state() {
            const mru = settings.get_value('mru-sources').deepUnpack();
            return {
                configured: settings.get_value('sources').deepUnpack().some(isOurs),
                active: mru.length > 0 && isOurs(mru[0]),
            };
        },
        watch(onChange) {
            const id = settings.connect('changed', onChange);
            return () => settings.disconnect(id);
        },
    };
}

export function isGnome(desktop = GLib.getenv('XDG_CURRENT_DESKTOP') ?? '') {
    return desktop.split(':').some(d => d.toUpperCase() === 'GNOME');
}

export function createPlatform({gnome = isGnome()} = {}) {
    return {
        engine: engineAdapter(),
        usage: usageStore(),
        dictionaries: {languageCodes: () => languageCodes(listDictionaryFiles())},
        apps: appsAdapter(),
        ibus: ibusAdapter(),
        inputSources: gnome ? gnomeInputSources() : null,
        nowSec: () => Date.now() / 1000,
        later: (seconds, fn) => GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, seconds, () => {
            fn();
            return GLib.SOURCE_REMOVE;
        }),
    };
}
