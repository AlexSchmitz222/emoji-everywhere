// SPDX-License-Identifier: GPL-2.0-or-later
//
// GNOME-Shell-Frontend von Emoji Everywhere. Hier steht nur, was wirklich GNOME
// Shell ist (Fenster-/Tastaturfokus, Schnelleinstellungen, Eingabequellen-Manager).
// Entscheidungen kommen aus core/logic.js; ein anderer Desktop (z. B. KDE) bräuchte
// nur ein eigenes Frontend, das dieselben Funktionen aufruft und der Engine über
// D-Bus (io.github.EmojiEverywhere.SetFocusedApp) die aktive App meldet.
//  * meldet der IBus-Engine, welche App den Fokus hat -> Ausnahmen pro App
//  * Schalter in den Schnelleinstellungen, mit Menü "In <App> aktiv" / "Einstellungen"
//  * repariert die Eingabequelle, wenn GNOME still auf xkb:us::eng zurückfällt
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Clutter from 'gi://Clutter';
import GObject from 'gi://GObject';
import IBus from 'gi://IBus';
import Shell from 'gi://Shell';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import {QuickMenuToggle, SystemIndicator} from 'resource:///org/gnome/shell/ui/quickSettings.js';
import {getInputSourceManager} from 'resource:///org/gnome/shell/ui/status/keyboard.js';

import * as core from './core/logic.js';

const ICON = 'face-smile-symbolic';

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
        const list = this._settings.get_strv('excluded-apps');
        this._settings.set_strv('excluded-apps',
            excluded ? core.added(list, app.get_id()) : core.removed(list, app.get_id()));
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
        this._inShellEntry = false;
        this._keyFocusId = global.stage.connect('notify::key-focus', () => this._onKeyFocus());
        // Engine (neu) gestartet -> sofort aktuellen Stand melden.
        // Engine weg (Absturz, IBus-Neustart) -> wieder anwerfen, siehe _ensureEngine.
        this._engineRunning = false;
        this._restarts = [];
        this._timeoutId = 0;
        this._watchId = Gio.bus_watch_name(Gio.BusType.SESSION, core.DBUS.name,
            Gio.BusNameWatcherFlags.NONE,
            () => {
                this._engineRunning = true;
                this._sendFocus();
            },
            () => {
                const wasRunning = this._engineRunning;
                this._engineRunning = false;
                if (wasRunning)
                    this._scheduleCheck(1);
            });
        // Eigene IBus-Verbindung, um Engine-Wechsel mitzubekommen. GNOME fällt bei
        // einer fehlgeschlagenen/abgebrochenen Aktivierung still auf xkb:us::eng
        // zurück, zeigt aber weiter 🙂 an (passiert z. B. beim Anmelden).
        this._ibus = IBus.Bus.new_async_client();
        this._ibus.set_watch_ibus_signal(true);
        this._ibusIds = [
            this._ibus.connect('connected', () => this._scheduleCheck(2)),
            this._ibus.connect('global-engine-changed', (_bus, name) => {
                if (name !== core.ENGINE_ID)
                    this._scheduleCheck(2);
            }),
        ];
        this._onFocus();
        // Beim Anmelden kann die Engine schon weg sein, bevor wir zuschauen
        this._scheduleCheck(5);
    }

    disable() {
        global.display.disconnect(this._focusId);
        global.stage.disconnect(this._keyFocusId);
        Gio.bus_unwatch_name(this._watchId);
        this._ibusIds.forEach(id => this._ibus.disconnect(id));
        this._ibus = null;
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
        this._sendFocus();
        this._indicator?.toggle._syncSubtitle();
    }

    _onKeyFocus() {
        // Shell-Textfeld (St.Entry -> Clutter.Text) hat die Tastatur? App-Fenster
        // haben in der Stage keinen Clutter.Text als Fokus. Dort fängt die Shell
        // ↓, Tab und Enter selbst ab - das Popup wäre nicht bedienbar.
        const inEntry = global.stage.key_focus instanceof Clutter.Text;
        if (inEntry !== this._inShellEntry) {
            this._inShellEntry = inEntry;
            this._sendFocus();
        }
    }

    _sendFocus() {
        this._send(core.focusReport({inShellEntry: this._inShellEntry, appId: this._appId}));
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

    /** Ist 🙂 die aktive Eingabequelle, läuft aber die Engine nicht oder nutzt IBus
     *  eine andere: 🙂 neu aktivieren. GNOME selbst versucht das nicht noch einmal. */
    _ensureEngine() {
        if (!this._isOurSourceActive() || !this._ibus)
            return;
        this._ibus.get_global_engine_async(-1, null, (bus, res) => {
            let name = null;
            try {
                name = bus.get_global_engine_async_finish(res)?.get_name() ?? null;
            } catch {
                // IBus (noch) nicht erreichbar
            }
            if (!this._ibus)
                return;  // inzwischen deaktiviert
            const reason = core.reactivationReason({
                ourSourceActive: this._isOurSourceActive(),
                engineRunning: this._engineRunning,
                globalEngine: name,
            });
            if (reason)
                this._reactivate(reason);
        });
    }

    _isOurSourceActive() {
        const src = getInputSourceManager()?.currentSource;
        return src?.type === 'ibus' && src.id === core.ENGINE_ID;
    }

    _reactivate(reason) {
        const {allowed, restarts} = core.allowRestart(this._restarts, GLib.get_monotonic_time());
        this._restarts = restarts;
        if (!allowed) {
            console.warn(`emoji-everywhere: ${reason}, gebe nach ${core.MAX_RESTARTS_PER_MIN} Versuchen ` +
                'pro Minute auf (siehe ~/.cache/emoji-everywhere/engine.log)');
            return;
        }
        console.log(`emoji-everywhere: ${reason}, aktiviere Eingabequelle neu`);
        getInputSourceManager().currentSource.activate(false);
    }

    _send(appId) {
        Gio.DBus.session.call(core.DBUS.name, core.DBUS.path, core.DBUS.iface, 'SetFocusedApp',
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
