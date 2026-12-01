#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""IBus-Engine: :name tippen -> Popup mit Emoji am Cursor.

Einstellungen kommen aus GSettings (Schema liegt in extension/schemas und wird
auch von der Shell-Extension benutzt). Die Extension meldet per D-Bus, welche
App gerade den Fokus hat; unter Wayland weiß die Engine das selbst nicht.
"""
import faulthandler
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import re
import sys

import gi

gi.require_version('IBus', '1.0')
from gi.repository import Gio, GLib, IBus  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import emojidb  # noqa: E402
from composer import Composer, EmojiIndex, Usage  # noqa: E402

ENGINE_NAME = 'emoji-everywhere'
BUS_NAME = 'org.freedesktop.IBus.EmojiEverywhere'
PAGE_SIZE = 9

SCHEMA_ID = 'org.gnome.shell.extensions.emoji-everywhere'
# installiert: <extension>/engine/engine.py neben <extension>/schemas; im Repo: extension/schemas
SCHEMA_DIR = next((d for d in (os.path.join(HERE, '..', 'schemas'),
                               os.path.join(HERE, 'extension', 'schemas'))
                   if os.path.exists(os.path.join(d, 'gschemas.compiled'))),
                  os.path.join(HERE, 'extension', 'schemas'))
DEFAULTS = {'enabled': True, 'languages': ['en', 'de'], 'min-chars': 2, 'excluded-apps': [],
            'fuzzy': True, 'show-names': True, 'emoticons': False, 'custom-codes': {},
            'show-hint': True}
# Felder, in denen die Engine komplett schweigt
OFF_PURPOSES = {IBus.InputPurpose.PASSWORD, IBus.InputPurpose.PIN, IBus.InputPurpose.DIGITS,
                IBus.InputPurpose.NUMBER, IBus.InputPurpose.PHONE}
OFF_HINTS = IBus.InputHints.HIDDEN_TEXT | IBus.InputHints.NO_EMOJI
CODE_RE = re.compile(r'^[\w+\-]+$')

SHELL_ENTRY = ':shell-entry'  # von der Extension gemeldet: Eingabefeld der Shell hat den Fokus
DBUS_NAME = 'io.github.EmojiEverywhere'
DBUS_PATH = '/io/github/EmojiEverywhere'
DBUS_XML = '''
<node>
  <interface name="io.github.EmojiEverywhere">
    <method name="SetFocusedApp"><arg type="s" name="app_id" direction="in"/></method>
    <method name="ResetUsage"/>
    <method name="GetUsage"><arg type="s" name="json" direction="out"/></method>
    <method name="SetWeight">
      <arg type="s" name="emoji" direction="in"/>
      <arg type="d" name="weight" direction="in"/>
    </method>
  </interface>
</node>'''

DATA_DIR = os.path.join(os.environ.get('XDG_DATA_HOME', os.path.expanduser('~/.local/share')),
                        'emoji-everywhere')
USAGE = os.path.join(DATA_DIR, 'usage.json')
VARIANTS = os.path.join(DATA_DIR, 'variants.json')  # zuletzt gewählte Hautfarbe je Emoji
LOG_FILE = os.path.join(emojidb.CACHE_DIR, 'engine.log')
CRASH_LOG = os.path.join(emojidb.CACHE_DIR, 'crash.log')
LOG_MAX_BYTES = 256 * 1024
LOG_BACKUPS = 2  # engine.log.1, engine.log.2


def setup_logging():
    """Nur Start/Fehler, niemals getippte Zeichen. engine.log rotiert, damit es
    nicht endlos wächst (höchstens ~3 x 256 KB)."""
    os.makedirs(emojidb.CACHE_DIR, exist_ok=True)
    handler = RotatingFileHandler(LOG_FILE, maxBytes=LOG_MAX_BYTES,
                                  backupCount=LOG_BACKUPS, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    logger = logging.getLogger('emoji-everywhere')
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    logger.propagate = False

    # Abstürze in C-Code (Segfault in GLib o. ä.) erscheinen sonst nirgends:
    # faulthandler schreibt dann den Python-Stack. Eigene Datei, weil faulthandler
    # einen dauerhaft offenen Dateizugriff braucht - bei engine.log würde er nach
    # einer Rotation unbemerkt in die umbenannte alte Datei schreiben. Wird nur
    # bei Abstürzen beschrieben; zu groß geworden -> beim Start neu anfangen.
    try:
        too_big = os.path.getsize(CRASH_LOG) > LOG_MAX_BYTES
    except OSError:
        too_big = False
    crash = open(CRASH_LOG, 'w' if too_big else 'a', buffering=1)  # noqa: SIM115 (bleibt offen)
    faulthandler.enable(file=crash, all_threads=True)
    return logger, crash


log, _crash_log = setup_logging()


def read_json(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def open_settings():
    try:
        src = Gio.SettingsSchemaSource.new_from_directory(
            SCHEMA_DIR, Gio.SettingsSchemaSource.get_default(), False)
        schema = src.lookup(SCHEMA_ID, False)
        if schema:
            return Gio.Settings.new_full(schema, None, None)
    except GLib.Error as err:
        log.warning('Schema nicht ladbar (%s), nutze Standardwerte', err.message)
    return None


class Shared:
    """Einstellungen, Index und Gelerntes, geteilt von allen Engine-Instanzen."""

    def __init__(self):
        self.settings = open_settings()
        self.usage = Usage(read_json(USAGE, {}))
        self.variant_pref = read_json(VARIANTS, {})
        self.focused_app = ''
        self.engines = []
        self.langs = None
        self.custom = None
        self.db = None
        self.index = None
        self._save_pending = False
        self._load()
        if self.settings:
            self.settings.connect('changed', lambda *_: self._load())

    def _get(self, key):
        if self.settings:
            return self.settings.get_value(key).unpack()
        return DEFAULTS[key]

    def _load(self):
        self.enabled = self._get('enabled')
        self.min_chars = self._get('min-chars')
        self.fuzzy = self._get('fuzzy')
        self.show_names = self._get('show-names')
        self.excluded = set(self._get('excluded-apps'))
        self.emoticons = self._get('emoticons')
        self.show_hint = self._get('show-hint')
        langs = list(self._get('languages')) or ['en']
        custom = {k.lower(): v for k, v in dict(self._get('custom-codes')).items()
                  if CODE_RE.match(k) and v}
        if langs != self.langs:
            self.langs = langs
            self.db = emojidb.load(langs)
            log.info('Sprachen: %s', ', '.join(langs))
            self.custom = None
        if custom != self.custom:
            self.custom = custom
            # Eigene Kürzel vorne: gewinnen bei gleichem Treffer und bei ":kürzel:"
            entries = [[text, [code], []] for code, text in sorted(custom.items())]
            self.index = EmojiIndex(entries + self.db)
        for eng in self.engines:
            eng.apply_settings()

    def is_active(self):
        # SHELL_ENTRY: Suchfeld & Co. der GNOME Shell - die Shell fängt dort ↓, Tab,
        # Enter selbst ab, das Popup wäre nicht bedienbar
        return (self.enabled and self.focused_app != SHELL_ENTRY
                and self.focused_app not in self.excluded)

    # -- Gelerntes ---------------------------------------------------------

    def used(self):
        if not self._save_pending:  # gebündelt speichern
            self._save_pending = True
            GLib.timeout_add_seconds(2, self._save)

    def _save(self):
        self._save_pending = False
        try:
            write_json(USAGE, self.usage.to_json())
            write_json(VARIANTS, self.variant_pref)
        except OSError as err:
            log.error('usage.json: %s', err)
        return False

    def reset_usage(self):
        self.usage.clear()
        self._save()

    def set_weight(self, e, weight):
        self.usage.set(e, weight)
        self._save()

    def top_usage(self, n=60):
        top = sorted(self.usage.scores().items(), key=lambda kv: -kv[1])
        return [[e, round(s, 2), self.index.name_of.get(e, '')]
                for e, s in top[:n] if s >= 0.05]


class DBusService:
    """Kleine Schnittstelle auf dem Session-Bus für Extension und Einstellungen."""

    def __init__(self, shared):
        self.shared = shared
        self.node = Gio.DBusNodeInfo.new_for_xml(DBUS_XML)
        self.owner_id = Gio.bus_own_name(
            Gio.BusType.SESSION, DBUS_NAME,
            Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT | Gio.BusNameOwnerFlags.REPLACE,
            self._on_bus, None, lambda *_: log.warning('D-Bus-Name verloren'))

    def _on_bus(self, conn, _name):
        conn.register_object(DBUS_PATH, self.node.interfaces[0], self._on_call, None, None)

    def _on_call(self, _conn, _sender, _path, _iface, method, params, inv):
        try:
            if method == 'SetFocusedApp':
                self.shared.focused_app = params.unpack()[0]
                inv.return_value(None)
            elif method == 'SetWeight':
                e, w = params.unpack()
                self.shared.set_weight(e, w)
                inv.return_value(None)
            elif method == 'ResetUsage':
                self.shared.reset_usage()
                inv.return_value(None)
            elif method == 'GetUsage':
                inv.return_value(GLib.Variant('(s)', (json.dumps(self.shared.top_usage(),
                                                                ensure_ascii=False),)))
            else:
                inv.return_dbus_error('org.freedesktop.DBus.Error.UnknownMethod', method)
        except Exception as err:
            log.exception('D-Bus %s', method)
            inv.return_dbus_error('org.freedesktop.DBus.Error.Failed', str(err))


class EmojiEngine(IBus.Engine):
    __gtype_name__ = 'EmojiEverywhereEngine'

    def __init__(self, bus, path, shared):
        super().__init__(connection=bus.get_connection(), object_path=path)
        self.shared = shared
        self.table = IBus.LookupTable.new(PAGE_SIZE, 0, True, False)
        for _ in range(PAGE_SIZE):  # keine "1." "2." ... davor
            self.table.append_label(IBus.Text.new_from_string(''))
        self.composer = Composer(shared.index, self, shared.usage, shared.used,
                                 variant_pref=shared.variant_pref)
        shared.engines.append(self)
        self.apply_settings()

    def apply_settings(self):
        s = self.shared
        self.composer.index = s.index
        self.composer.min_query = s.min_chars
        self.composer.fuzzy = s.fuzzy
        self.composer.horizontal = not s.show_names
        self.composer.emoticons = s.emoticons
        self.composer.show_hint = s.show_hint
        # Mit Namen: Liste untereinander (Discord). Nur Emoji: Leiste nebeneinander (WhatsApp).
        self.table.set_orientation(IBus.Orientation.VERTICAL if s.show_names
                                   else IBus.Orientation.HORIZONTAL)
        if not s.enabled:
            self.composer.reset()

    # -- UI-Schnittstelle für Composer ------------------------------------

    def commit(self, text):
        self.commit_text(IBus.Text.new_from_string(text))

    def delete_before(self, n):
        self.delete_surrounding_text(-n, n)

    def show(self, preedit, cands, cursor, hint=None):
        if preedit is not None:  # None: Wort steht schon im Text (wieder geöffnet)
            t = IBus.Text.new_from_string(preedit)
            t.append_attribute(IBus.AttrType.UNDERLINE, IBus.AttrUnderline.SINGLE, 0, len(preedit))
            # COMMIT: verliert das Fenster den Fokus, bleibt der getippte Text stehen
            self.update_preedit_text_with_mode(t, len(preedit), True, IBus.PreeditFocusMode.COMMIT)
        if not cands:
            self.hide_lookup_table()
            self.hide_auxiliary_text()
            return
        self.table.clear()
        names = self.shared.show_names
        for e, code in cands:
            if names:
                more = '  ›' if self.composer.has_more(e) else ''
                label = f'{e}  {code}{more}'
            else:
                label = e
            self.table.append_candidate(IBus.Text.new_from_string(label))
        self.table.set_cursor_pos(cursor)
        self.update_lookup_table(self.table, True)
        # Hinweiszeile über der Liste ("→ Hautfarben" / "← zurück")
        if hint:
            self.update_auxiliary_text(IBus.Text.new_from_string(hint), True)
        else:
            self.hide_auxiliary_text()

    def hide(self):
        self.hide_lookup_table()
        self.hide_auxiliary_text()
        self.update_preedit_text(IBus.Text.new_from_string(''), 0, False)

    # -- IBus-Callbacks ----------------------------------------------------

    # -- Feldart (Passwort & Co.) -------------------------------------------

    def _field(self):
        """'off' (Passwort, PIN, verdeckt, Zahlen, keine Emoji erwünscht),
        'private' (Inkognito: funktioniert, lernt aber nichts) oder 'on'."""
        purpose, hints = self.get_content_type()
        if purpose in OFF_PURPOSES or hints & OFF_HINTS:
            return 'off'
        if hints & IBus.InputHints.PRIVATE:
            return 'private'
        return 'on'

    def do_set_content_type(self, purpose, hints):
        field = self._field()
        if field == 'off':
            self.composer.reset()  # nichts von vorher mitnehmen, nichts anzeigen
        self.composer.learn = field == 'on'

    def do_process_key_event(self, keyval, keycode, state):
        if state & IBus.ModifierType.RELEASE_MASK:
            return False
        try:
            # Passwortfelder & Co.: absolut nichts tun, jede Taste geht unverändert durch
            field = self._field()
            if field == 'off':
                if self.composer.active or self.composer.reopened is not None:
                    self.composer.reset()
                return False
            self.composer.learn = field == 'on'
            if not self.shared.is_active():  # abgeschaltet oder App ausgenommen
                self.composer.flush()
                return False
            ch = IBus.keyval_to_unicode(keyval)
            ch = ch if ch and ch.isprintable() else None
            mods = IBus.ModifierType.CONTROL_MASK | IBus.ModifierType.MOD1_MASK \
                | IBus.ModifierType.SUPER_MASK | IBus.ModifierType.MOD4_MASK
            return self.composer.process(ch, IBus.keyval_name(keyval) or '', bool(state & mods))
        except Exception:
            # Tastatur darf nie hängen: Taste einfach durchreichen
            log.exception('Fehler bei Tastenverarbeitung')
            try:
                self.composer.reset()
            except Exception:
                pass
            return False

    def do_candidate_clicked(self, index, button, state):
        page_start = self.table.get_cursor_pos() // PAGE_SIZE * PAGE_SIZE
        self.composer.choose(page_start + index)

    def do_cursor_up(self):
        self.composer.process(None, 'Up', False)

    def do_cursor_down(self):
        self.composer.process(None, 'Down', False)

    def do_set_surrounding_text(self, text, cursor_pos, anchor_pos):
        if self._field() == 'off':
            # Passwort o. ä.: Text nicht einmal zwischenspeichern
            self.composer.reset()
            return
        IBus.Engine.do_set_surrounding_text(self, text, cursor_pos, anchor_pos)
        try:
            if not self.shared.is_active():
                return
            s = text.get_text() or ''
            if cursor_pos != anchor_pos or cursor_pos > len(s):  # Auswahl / unplausibel
                self.composer.on_surrounding(None, None)
            else:
                self.composer.on_surrounding(s[:cursor_pos], s[cursor_pos:])
        except Exception:
            log.exception('Fehler bei surrounding text')

    def do_enable(self):
        # Der App sagen, dass wir den Text um den Cursor brauchen (zum Wieder-Öffnen)
        self.get_surrounding_text()

    def do_focus_in(self):
        self.composer.reset()

    def do_focus_out(self):
        self.composer.reset()

    def do_reset(self):
        self.composer.reset()

    def do_disable(self):
        self.composer.reset()


class Factory(IBus.Factory):
    def __init__(self, bus, shared):
        super().__init__(connection=bus.get_connection(), object_path=IBus.PATH_FACTORY)
        self.bus = bus
        self.shared = shared
        # Referenzen halten, solange IBus die Engine benutzt! IBus übernimmt das
        # Objekt nicht, sonst räumt Python es sofort ab und IBus redet ins Leere.
        # Aber: Nach "Destroy" (passiert z. B. beim Anmelden) ist die Engine tot und
        # hat keinen Objektpfad mehr. Sie darf dann NIE wieder zurückgegeben werden,
        # sonst stürzt libibus beim Antworten ab (g_variant_new("(o)", NULL)).
        self.engines = {}  # objektpfad -> engine
        self.counter = 0

    def do_create_engine(self, engine_name):
        try:
            self.counter += 1
            path = f'/org/freedesktop/IBus/Engine/EmojiEverywhere/{self.counter}'
            engine = EmojiEngine(self.bus, path, self.shared)
            self.engines[path] = engine
            engine.connect('destroy', self._on_destroy, path)
            log.info('Engine %s erzeugt (%s)', engine_name, path)
            return engine
        except Exception:
            log.exception('Engine konnte nicht erzeugt werden')
            raise

    def _on_destroy(self, engine, path):
        # Erst im nächsten Durchlauf loslassen, nicht mitten im Destroy
        def release():
            self.engines.pop(path, None)
            if engine in self.shared.engines:
                self.shared.engines.remove(engine)
            log.info('Engine %s freigegeben', path)
            return GLib.SOURCE_REMOVE
        GLib.idle_add(release)


def engine_desc(layout='de'):
    return IBus.EngineDesc(
        name=ENGINE_NAME,
        longname='Emoji Everywhere',
        description=':name tippen für Emoji',
        language='other',
        license='GPL-2.0-or-later',
        author='',
        icon='face-smile',
        layout=layout,
        symbol='🙂',
        rank=0,
    )


def main():
    IBus.init()
    bus = IBus.Bus()
    if not bus.is_connected():
        sys.exit('emoji-everywhere: keine Verbindung zum IBus-Daemon')
    loop = GLib.MainLoop()
    bus.connect('disconnected', lambda *_: loop.quit())
    shared = Shared()
    factory = Factory(bus, shared)  # noqa: F841  (muss am Leben bleiben)
    service = DBusService(shared)  # noqa: F841
    log.info('gestartet (%s), Einstellungen: %s', ' '.join(sys.argv[1:]),
             'GSettings' if shared.settings else 'Standardwerte')

    if '--ibus' in sys.argv:  # von ibus-daemon gestartet
        bus.request_name(BUS_NAME, 0)
    else:  # manuell gestartet (Entwicklung/Test)
        layout = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--layout=')), 'de')
        comp = IBus.Component(name=BUS_NAME, description='Emoji Everywhere', version='0.1',
                              license='GPL-2.0-or-later', author='', homepage='', textdomain='')
        comp.add_engine(engine_desc(layout))
        bus.register_component(comp)
    loop.run()


if __name__ == '__main__':
    main()
