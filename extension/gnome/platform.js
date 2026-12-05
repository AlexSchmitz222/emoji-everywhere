// SPDX-License-Identifier: GPL-2.0-or-later
//
// Platform adapter for the preferences (GLib/Gio/IBus). Everything that touches the
// system - D-Bus to the engine, files, IBus, the app list, input sources - goes through
// here; the logic lives in core/logic.js. For another desktop only this adapter (or its
// desktop-specific part) and the interface would be replaced.
//
// Only inputSources is desktop-specific: GNOME keeps input sources in
// org.gnome.desktop.input-sources. On other desktops it is null, and the status then
// judges only the engine and IBus.
import Gio from 'gi://Gio';
import GioUnix from 'gi://GioUnix';
import GLib from 'gi://GLib';
import IBus from 'gi://IBus';

import {DBUS, ENGINE_ID, languageCodes} from '../core/logic.js';

const DICT_DIR = '/usr/share/ibus/dicts';

function engineAdapter() {
    const owned = () => {
        try {
            return Gio.DBus.session.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus',
                'org.freedesktop.DBus', 'NameHasOwner', new GLib.Variant('(s)', [DBUS.name]),
                null, Gio.DBusCallFlags.NONE, 1000, null).deepUnpack()[0];
        } catch {
            return false;
        }
    };
    const ask = (method, params, timeout) => Gio.DBus.session.call_sync(DBUS.name, DBUS.path, DBUS.iface,
        method, params, null, Gio.DBusCallFlags.NO_AUTO_START, timeout, null);
    // null = the engine is not running. A running engine that is slow (it blocks while it
    // rebuilds its emoji database) gets more time and is never taken for "not running": the
    // caller would then write usage.json behind its back, and the engine would overwrite it.
    const call = (method, params = null) => {
        try {
            return ask(method, params, 1000);
        } catch {
            if (!owned())
                return null;
            try {
                return ask(method, params, 10000);
            } catch (e2) {
                throw new Error(`the engine does not answer (${e2.message})`);
            }
        }
    };
    return {
        /** [[emoji, weight, name], ...] or null if the engine is not running. */
        getUsage() {
            const res = call('GetUsage');
            return res ? JSON.parse(res.deepUnpack()[0]) : null;
        },
        setWeight: (emoji, weight) => call('SetWeight', new GLib.Variant('(sd)', [emoji, weight])) !== null,
        resetUsage: () => call('ResetUsage') !== null,
        /** onChange(running) when the engine starts or stops. Returns a function that stops watching. */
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
        console.error('emoji-everywhere: cannot list emoji languages', e);
    }
    return names;
}

function appsAdapter() {
    return {
        /** [{id, title, gicon}] of all visible apps (.desktop files, desktop-neutral). */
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
        /** onChange(name|null) whenever the IBus engine actually in use changes. */
        watchGlobalEngine(onChange) {
            const bus = IBus.Bus.new_async_client();
            bus.set_watch_ibus_signal(true);
            const query = () => bus.get_global_engine_async(-1, null, (b, res) => {
                let name = null;
                try {
                    name = b.get_global_engine_async_finish(res)?.get_name() ?? null;
                } catch {
                    // IBus not reachable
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

/** GNOME: input sources from org.gnome.desktop.input-sources. */
function gnomeInputSources() {
    const settings = new Gio.Settings({schema_id: 'org.gnome.desktop.input-sources'});
    const isOurs = ([type, id]) => type === 'ibus' && id === ENGINE_ID;
    return {
        /** {configured: in the list?, active: currently chosen? (mru-sources[0])} */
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
