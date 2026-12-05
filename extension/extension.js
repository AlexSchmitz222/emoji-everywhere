// SPDX-License-Identifier: GPL-2.0-or-later
//
// GNOME Shell frontend of Emoji Everywhere. Only what really is GNOME Shell lives here
// (window and keyboard focus, Quick Settings, the input source manager). Decisions come
// from core/logic.js; another desktop (e.g. KDE) would only need its own frontend that
// calls the same functions and reports the active app to the engine over D-Bus
// (io.github.EmojiEverywhere.SetFocusedApp).
//  * tells the IBus engine which app has the focus -> exceptions per app
//  * switch in Quick Settings, with the menu "Active in <app>" and the settings button
//  * repairs the input source when GNOME silently falls back to xkb:us::eng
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

import {_, format, setTranslator} from './core/i18n.js';
import * as core from './core/logic.js';
import {applyLanguage} from './gnome/language.js';
import {ActionsService} from './gnome/actions.js';
import {addToQuickMenuHeader, settingsButton} from './gnome/settingsButton.js';
import {icon as namedIcon, setIconsDir} from './gnome/icons.js';

const ICON = 'face-smile-symbolic';

const EmojiToggle = GObject.registerClass(
class EmojiToggle extends QuickMenuToggle {
    constructor(ext) {
        super({title: 'Emoji', gicon: namedIcon(ICON), toggleMode: true});
        this._ext = ext;
        this._settings = ext.getSettings();
        this._settings.bind('enabled', this, 'checked', Gio.SettingsBindFlags.DEFAULT);

        this.menu.setHeader(namedIcon(ICON), 'Emoji Everywhere', _('Type :name for emoji'));
        addToQuickMenuHeader(this.menu, settingsButton('emoji-everywhere', () => {
            Main.panel.closeQuickSettings();
            ext.openPreferences();
        }));

        this._appItem = new PopupMenu.PopupSwitchMenuItem('', false);
        this._appItem.connect('toggled', (_item, on) => this._setExcluded(!on));
        this.menu.addMenuItem(this._appItem);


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
        this.subtitle = excluded ? format(_('off in %s'), app.get_name()) : null;
    }

    _syncAppItem() {
        const app = this._ext.focusedApp;
        this._appItem.visible = !!app;
        if (!app)
            return;
        this._appItem.label.text = format(_('Active in %s'), app.get_name());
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
        setIconsDir(this.dir.get_child('icons'), 'emoji-everywhere');
        this.focusedApp = null;
        this._appId = '';
        this._tracker = Shell.WindowTracker.get_default();
        this._settings = this.getSettings();
        applyLanguage(this, this._settings.get_string('language'));
        this._languageId = this._settings.connect('changed::language', () => {
            applyLanguage(this, this._settings.get_string('language'));
            this._destroyIndicator();   // the menu texts are set once, so build it anew
            this._addIndicator();
            this._actions?.changed();
        });
        this._startActions();
        this._addIndicator();

        this._focusId = global.display.connect('notify::focus-window', () => this._onFocus());
        this._inShellEntry = false;
        this._keyFocusId = global.stage.connect('notify::key-focus', () => this._onKeyFocus());
        // Engine (re)started -> report the current state right away.
        // Engine gone (crash, IBus restart) -> start it again, see _ensureEngine.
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
        // Own IBus connection to notice engine changes. After a failed or aborted
        // activation GNOME silently falls back to xkb:us::eng but keeps showing 🙂
        // (happens e.g. when logging in).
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
        // At login the engine may be gone before we start watching
        this._scheduleCheck(5);
    }

    disable() {
        this._actions?.destroy();
        this._actions = null;
        global.display.disconnect(this._focusId);
        global.stage.disconnect(this._keyFocusId);
        Gio.bus_unwatch_name(this._watchId);
        this._ibusIds.forEach(id => this._ibus.disconnect(id));
        this._ibus = null;
        if (this._timeoutId)
            GLib.source_remove(this._timeoutId);
        this._timeoutId = 0;
        this._send('');  // do not leave the engine stuck in an exception
        this._settings.disconnect(this._languageId);
        this._settings = null;
        this._destroyIndicator();
        setTranslator();
        this._tracker = null;
        this.focusedApp = null;
        setIconsDir(null);
    }

    /** Keyboard shortcuts in Quick Actions can switch emoji input (core.emojiActions). */
    _startActions() {
        try {
            this._actions = new ActionsService(core.ACTIONS_PROVIDER, {
                list: () => core.emojiActions(),
                activate: id => this._activateAction(id),
            });
        } catch (e) {
            console.warn(`Emoji Everywhere: actions for other extensions are not available: ${e.message}`);
            this._actions = null;
        }
    }

    _activateAction(id) {
        if (id === 'toggle') {
            const on = !this._settings.get_boolean('enabled');
            this._settings.set_boolean('enabled', on);
            Main.osdWindowManager.showOne(global.display.get_current_monitor(),
                namedIcon(ICON), on ? _('Emoji on') : _('Emoji off'), null, null);
            return true;
        }
        if (id === 'toggle-app' && this.focusedApp) {
            const app = this.focusedApp;
            const list = core.toggledExclusion(this._settings.get_strv('excluded-apps'), app.get_id());
            this._settings.set_strv('excluded-apps', list);
            Main.osdWindowManager.showOne(global.display.get_current_monitor(), namedIcon(ICON),
                format(list.includes(app.get_id()) ? _('Emoji off in %s') : _('Emoji on in %s'), app.get_name()), null, null);
            return true;
        }
        return false;
    }

    _addIndicator() {
        this._indicator = new EmojiIndicator(this);
        Main.panel.statusArea.quickSettings.addExternalIndicator(this._indicator);
    }

    _destroyIndicator() {
        this._indicator.quickSettingsItems.forEach(item => item.destroy());
        this._indicator.destroy();
        this._indicator = null;
    }

    _onFocus() {
        const win = global.display.focus_window;
        if (!win)
            return;  // e.g. a Shell popup is open: keep the last app
        const app = this._tracker.get_window_app(win);
        this.focusedApp = app;
        this._appId = app?.get_id() ?? win.get_wm_class() ?? '';
        this._sendFocus();
        this._indicator?.toggle._syncSubtitle();
    }

    _onKeyFocus() {
        // Does a Shell text field (St.Entry -> Clutter.Text) have the keyboard? App windows
        // have no Clutter.Text as focus in the stage. In Shell fields the Shell itself
        // takes ↓, Tab and Enter, so the popup could not be used.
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

    /** If 🙂 is the active input source but the engine is not running, or IBus uses
     *  another one: activate 🙂 again. GNOME itself does not try again. */
    _ensureEngine() {
        if (!this._isOurSourceActive() || !this._ibus)
            return;
        this._ibus.get_global_engine_async(-1, null, (bus, res) => {
            let name = null;
            try {
                name = bus.get_global_engine_async_finish(res)?.get_name() ?? null;
            } catch {
                // IBus not reachable (yet)
            }
            if (!this._ibus)
                return;  // disabled meanwhile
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
            console.warn(`emoji-everywhere: ${reason}, giving up after ${core.MAX_RESTARTS_PER_MIN} attempts ` +
                'per minute (see ~/.cache/emoji-everywhere/engine.log)');
            return;
        }
        console.log(`emoji-everywhere: ${reason}, activating the input source again`);
        getInputSourceManager().currentSource.activate(false);
    }

    _send(appId) {
        Gio.DBus.session.call(core.DBUS.name, core.DBUS.path, core.DBUS.iface, 'SetFocusedApp',
            new GLib.Variant('(s)', [appId]), null, Gio.DBusCallFlags.NO_AUTO_START,
            500, null, (conn, res) => {
                try {
                    conn.call_finish(res);
                } catch {
                    // engine not running right now - fine, bus_watch_name catches up
                }
            });
    }
}
