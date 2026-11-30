// SPDX-License-Identifier: GPL-2.0-or-later
//
// Shell-Teil von Emoji Everywhere:
//  * meldet der IBus-Engine per D-Bus, welche App den Fokus hat
//    (unter Wayland weiß die Engine das selbst nicht) -> Ausnahmen pro App
//  * Schalter in den Schnelleinstellungen, mit Menü:
//    "In <App> ausschalten" und "Einstellungen"
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Shell from 'gi://Shell';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import {QuickMenuToggle, SystemIndicator} from 'resource:///org/gnome/shell/ui/quickSettings.js';
import {getInputSourceManager} from 'resource:///org/gnome/shell/ui/status/keyboard.js';

const DBUS_NAME = 'io.github.EmojiEverywhere';
const DBUS_PATH = '/io/github/EmojiEverywhere';
const DBUS_IFACE = 'io.github.EmojiEverywhere';
const ICON = 'face-smile-symbolic';
const ENGINE = 'emoji-everywhere';
const MAX_RESTARTS_PER_MIN = 3;

const EmojiToggle = GObject.registerClass(
class EmojiToggle extends QuickMenuToggle {
    constructor(ext) {
        super({title: 'Emoji', iconName: ICON, toggleMode: true});
        this._ext = ext;
        this._settings = ext.getSettings();
        this._settings.bind('enabled', this, 'checked', Gio.SettingsBindFlags.DEFAULT);

        this.menu.setHeader(ICON, 'Emoji Everywhere', ':name tippen für Emoji');

        this._appItem = new PopupMenu.PopupSwitchMenuItem('', false);
        this._appItem.connect('toggled', (_item, on) => this._setExcluded(!on));
        this.menu.addMenuItem(this._appItem);

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this.menu.addAction('Einstellungen', () => ext.openPreferences());

        this.menu.connect('open-state-changed', (_m, open) => {
            if (open)
                this._syncAppItem();
        });
        this._settingsId = this._settings.connect('changed', () => this._syncSubtitle());
        this._syncSubtitle();
    }

    _syncSubtitle() {
        const app = this._ext.focusedApp;
        const excluded = app && this._settings.get_strv('excluded-apps').includes(app.get_id());
        this.subtitle = excluded ? `aus in ${app.get_name()}` : null;
    }

    _syncAppItem() {
        const app = this._ext.focusedApp;
        this._appItem.visible = !!app;
        if (!app)
            return;
        this._appItem.label.text = `In ${app.get_name()} aktiv`;
        this._appItem.setToggleState(!this._settings.get_strv('excluded-apps').includes(app.get_id()));
    }

    _setExcluded(excluded) {
        const app = this._ext.focusedApp;
        if (!app)
            return;
        const id = app.get_id();
        const list = this._settings.get_strv('excluded-apps').filter(a => a !== id);
        if (excluded)
            list.push(id);
        this._settings.set_strv('excluded-apps', list);
    }

    destroy() {
        this._settings.disconnect(this._settingsId);
        super.destroy();
    }
});

const EmojiIndicator = GObject.registerClass(
class EmojiIndicator extends SystemIndicator {
    constructor(ext) {
        super();
        this.toggle = new EmojiToggle(ext);
        this.quickSettingsItems.push(this.toggle);
    }
});

export default class EmojiEverywhereExtension extends Extension {
    enable() {
        this.focusedApp = null;
        this._appId = '';
        this._tracker = Shell.WindowTracker.get_default();

        this._indicator = new EmojiIndicator(this);
        Main.panel.statusArea.quickSettings.addExternalIndicator(this._indicator);

        this._focusId = global.display.connect('notify::focus-window', () => this._onFocus());
        // Engine (neu) gestartet -> sofort aktuellen Stand melden.
        // Engine weg (Absturz, IBus-Neustart) -> wieder anwerfen, siehe _ensureEngine.
        this._engineRunning = false;
        this._restarts = [];
        this._timeoutId = 0;
        this._watchId = Gio.bus_watch_name(Gio.BusType.SESSION, DBUS_NAME,
            Gio.BusNameWatcherFlags.NONE,
            () => {
                this._engineRunning = true;
                this._send(this._appId);
            },
            () => {
                const wasRunning = this._engineRunning;
                this._engineRunning = false;
                if (wasRunning)
                    this._scheduleCheck(1);
            });
        this._onFocus();
        // Beim Anmelden kann die Engine schon weg sein, bevor wir zuschauen
        this._scheduleCheck(5);
    }

    disable() {
        global.display.disconnect(this._focusId);
        Gio.bus_unwatch_name(this._watchId);
        if (this._timeoutId)
            GLib.source_remove(this._timeoutId);
        this._timeoutId = 0;
        this._send('');  // Engine nicht in einer Ausnahme hängen lassen
        this._indicator.quickSettingsItems.forEach(item => item.destroy());
        this._indicator.destroy();
        this._indicator = null;
        this._tracker = null;
        this.focusedApp = null;
    }

    _onFocus() {
        const win = global.display.focus_window;
        if (!win)
            return;  // z. B. Shell-Popup offen: letzte App behalten
        const app = this._tracker.get_window_app(win);
        this.focusedApp = app;
        this._appId = app?.get_id() ?? win.get_wm_class() ?? '';
        this._send(this._appId);
        this._indicator?.toggle._syncSubtitle();
    }

    _scheduleCheck(seconds) {
        if (this._timeoutId)
            return;
        this._timeoutId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, seconds, () => {
            this._timeoutId = 0;
            this._ensureEngine();
            return GLib.SOURCE_REMOVE;
        });
    }

    /** Ist 🙂 die aktive Eingabequelle, die Engine aber nicht da: neu aktivieren.
     *  GNOME selbst versucht das nach einem Fehlschlag nicht noch einmal. */
    _ensureEngine() {
        if (this._engineRunning)
            return;
        const src = getInputSourceManager()?.currentSource;
        if (src?.type !== 'ibus' || src.id !== ENGINE)
            return;
        const now = GLib.get_monotonic_time();
        this._restarts = this._restarts.filter(t => now - t < 60 * 1e6);
        if (this._restarts.length >= MAX_RESTARTS_PER_MIN) {
            console.warn('emoji-everywhere: Engine stürzt wiederholt ab, gebe auf (siehe ~/.cache/emoji-everywhere/engine.log)');
            return;
        }
        this._restarts.push(now);
        console.log('emoji-everywhere: Engine läuft nicht, aktiviere Eingabequelle neu');
        src.activate(false);
    }

    _send(appId) {
        Gio.DBus.session.call(DBUS_NAME, DBUS_PATH, DBUS_IFACE, 'SetFocusedApp',
            new GLib.Variant('(s)', [appId]), null, Gio.DBusCallFlags.NO_AUTO_START,
            500, null, (conn, res) => {
                try {
                    conn.call_finish(res);
                } catch {
                    // Engine läuft gerade nicht - egal, bus_watch_name holt das nach
                }
            });
    }
}
