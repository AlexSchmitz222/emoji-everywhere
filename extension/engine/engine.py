#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""IBus engine: type :name -> popup with emoji at the cursor.

Settings come from GSettings (the schema lives in extension/schemas and is shared
with the Shell extension). The extension reports over D-Bus which app has the focus;
on Wayland the engine cannot know that itself.

Visible texts follow the language chosen in the preferences ("language", '' = system
language) and come from the extension's compiled catalog in extension/locale/.
"""
import faulthandler
import gettext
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
from composer import N_, Composer, EmojiIndex, Usage  # noqa: E402

ENGINE_NAME = 'emoji-everywhere'
BUS_NAME = 'org.freedesktop.IBus.EmojiEverywhere'
PAGE_SIZE = 9

SCHEMA_ID = 'org.gnome.shell.extensions.emoji-everywhere'
# <extension>/engine/engine.py next to <extension>/schemas and <extension>/locale
SCHEMA_DIR = os.path.join(HERE, '..', 'schemas')
LOCALE_DIR = os.path.join(HERE, '..', 'locale')
GETTEXT_DOMAIN = 'emoji-everywhere@alexschmitz222.github.io'
DEFAULTS = {'enabled': True, 'language': '', 'languages': ['en', 'de'], 'min-chars': 2, 'excluded-apps': [],
            'fuzzy': True, 'show-names': True, 'emoticons': False, 'custom-codes': {},
            'show-hint': True}
# fields in which the engine stays completely quiet
OFF_PURPOSES = {IBus.InputPurpose.PASSWORD, IBus.InputPurpose.PIN, IBus.InputPurpose.DIGITS,
                IBus.InputPurpose.NUMBER, IBus.InputPurpose.PHONE}
OFF_HINTS = IBus.InputHints.HIDDEN_TEXT | IBus.InputHints.NO_EMOJI
CODE_RE = re.compile(r'^[\w+\-]+$')

SHELL_ENTRY = ':shell-entry'  # reported by the extension: a Shell text field has the focus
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
VARIANTS = os.path.join(DATA_DIR, 'variants.json')  # last chosen variant per emoji
LOG_FILE = os.path.join(emojidb.CACHE_DIR, 'engine.log')
CRASH_LOG = os.path.join(emojidb.CACHE_DIR, 'crash.log')
LOG_MAX_BYTES = 256 * 1024
LOG_BACKUPS = 2  # engine.log.1, engine.log.2


def setup_logging():
    """Only start and errors, never typed characters. engine.log rotates so it does
    not grow forever (at most ~3 x 256 KB)."""
    os.makedirs(emojidb.CACHE_DIR, exist_ok=True)
    handler = RotatingFileHandler(LOG_FILE, maxBytes=LOG_MAX_BYTES,
                                  backupCount=LOG_BACKUPS, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    logger = logging.getLogger('emoji-everywhere')
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    logger.propagate = False

    # Crashes in C code (a segfault in GLib or the like) show up nowhere else:
    # faulthandler then writes the Python stack. A file of its own, because
    # faulthandler needs a file that stays open - with engine.log it would silently
    # write into the renamed old file after a rotation. Written only on crashes;
    # grown too big -> start over at startup.
    try:
        too_big = os.path.getsize(CRASH_LOG) > LOG_MAX_BYTES
    except OSError:
        too_big = False
    crash = open(CRASH_LOG, 'w' if too_big else 'a', buffering=1)  # noqa: SIM115 (stays open)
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
        log.warning('cannot load the schema (%s), using defaults', err.message)
    return None


def translator(lang):
    """gettext function for `lang` ('' = system language, 'en' = the English source)."""
    return gettext.translation(GETTEXT_DOMAIN, LOCALE_DIR, languages=[lang] if lang else None,
                               fallback=True).gettext


class Shared:
    """Settings, index and learned emoji, shared by all engine instances."""

    def __init__(self):
        self.settings = open_settings()
        self.usage = Usage(read_json(USAGE, {}))
        self.variant_pref = read_json(VARIANTS, {})
        self.focused_app = ''
        self.engines = []
        self.language = None
        self.translate = str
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
        if self._get('language') != self.language:
            self.language = self._get('language')
            self.translate = translator(self.language)
        langs = list(self._get('languages')) or ['en']
        custom = {k.lower(): v for k, v in dict(self._get('custom-codes')).items()
                  if CODE_RE.match(k) and v}
        if langs != self.langs:
            self.langs = langs
            self.db = emojidb.load(langs)
            log.info('languages: %s', ', '.join(langs))
            self.custom = None
        if custom != self.custom:
            self.custom = custom
            # custom codes in front: they win on equal matches and for ":code:"
            entries = [[text, [code], []] for code, text in sorted(custom.items())]
            self.index = EmojiIndex(entries + self.db)
        for eng in self.engines:
            eng.apply_settings()

    def is_active(self):
        # SHELL_ENTRY: search field and the like of GNOME Shell - the Shell takes ↓, Tab
        # and Enter itself there, so the popup could not be used
        return (self.enabled and self.focused_app != SHELL_ENTRY
                and self.focused_app not in self.excluded)

    # -- learned emoji -----------------------------------------------------

    def used(self):
        if not self._save_pending:  # save in batches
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
    """Small interface on the session bus for the extension and the preferences."""

    def __init__(self, shared):
        self.shared = shared
        self.node = Gio.DBusNodeInfo.new_for_xml(DBUS_XML)
        self.owner_id = Gio.bus_own_name(
            Gio.BusType.SESSION, DBUS_NAME,
            Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT | Gio.BusNameOwnerFlags.REPLACE,
            self._on_bus, None, lambda *_: log.warning('lost the D-Bus name'))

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
        for _ in range(PAGE_SIZE):  # no "1." "2." ... in front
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
        self.composer.translate = s.translate
        # With names: a vertical list (Discord). Only emoji: a horizontal bar (WhatsApp).
        self.table.set_orientation(IBus.Orientation.VERTICAL if s.show_names
                                   else IBus.Orientation.HORIZONTAL)
        if not s.enabled:
            self.composer.reset()

    # -- UI interface for the composer -------------------------------------

    def commit(self, text):
        self.commit_text(IBus.Text.new_from_string(text))

    def delete_before(self, n):
        self.delete_surrounding_text(-n, n)

    def show(self, preedit, cands, cursor, hint=None):
        if preedit is not None:  # None: the word is already in the text (reopened)
            t = IBus.Text.new_from_string(preedit)
            t.append_attribute(IBus.AttrType.UNDERLINE, IBus.AttrUnderline.SINGLE, 0, len(preedit))
            # COMMIT: if the window loses the focus, the typed text stays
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
        # hint line above the list ("← back")
        if hint:
            self.update_auxiliary_text(IBus.Text.new_from_string(hint), True)
        else:
            self.hide_auxiliary_text()

    def hide(self):
        self.hide_lookup_table()
        self.hide_auxiliary_text()
        self.update_preedit_text(IBus.Text.new_from_string(''), 0, False)

    # -- IBus callbacks ----------------------------------------------------

    # -- kind of field (password and the like) -----------------------------

    def _field(self):
        """'off' (password, PIN, hidden, numbers, no emoji wanted),
        'private' (incognito: works, but learns nothing) or 'on'."""
        purpose, hints = self.get_content_type()
        if purpose in OFF_PURPOSES or hints & OFF_HINTS:
            return 'off'
        if hints & IBus.InputHints.PRIVATE:
            return 'private'
        return 'on'

    def do_set_content_type(self, purpose, hints):
        field = self._field()
        if field == 'off':
            self.composer.reset()  # take nothing along, show nothing
        self.composer.learn = field == 'on'

    def do_process_key_event(self, keyval, keycode, state):
        if state & IBus.ModifierType.RELEASE_MASK:
            return False
        try:
            # password fields and the like: do nothing at all, every key passes unchanged
            field = self._field()
            if field == 'off':
                if self.composer.active or self.composer.reopened is not None:
                    self.composer.reset()
                return False
            self.composer.learn = field == 'on'
            if not self.shared.is_active():  # switched off or app excluded
                self.composer.flush()
                return False
            ch = IBus.keyval_to_unicode(keyval)
            ch = ch if ch and ch.isprintable() else None
            mods = IBus.ModifierType.CONTROL_MASK | IBus.ModifierType.MOD1_MASK \
                | IBus.ModifierType.SUPER_MASK | IBus.ModifierType.MOD4_MASK
            return self.composer.process(ch, IBus.keyval_name(keyval) or '', bool(state & mods))
        except Exception:
            # the keyboard must never hang: just pass the key on
            log.exception('error while processing a key')
            try:
                self.composer.reset()
            except Exception:
                pass
            return False

    def do_candidate_clicked(self, index, button, state):
        page_start = self.table.get_cursor_pos() // PAGE_SIZE * PAGE_SIZE
        self.composer.choose(page_start + index)

    def do_cursor_up(self):
        self.composer.scroll(-1)

    def do_cursor_down(self):
        self.composer.scroll(1)

    def do_page_up(self):
        self.composer.jump(-PAGE_SIZE)

    def do_page_down(self):
        self.composer.jump(PAGE_SIZE)

    def do_set_surrounding_text(self, text, cursor_pos, anchor_pos):
        if self._field() == 'off':
            # password or the like: do not even keep the text
            self.composer.reset()
            return
        IBus.Engine.do_set_surrounding_text(self, text, cursor_pos, anchor_pos)
        try:
            if not self.shared.is_active():
                return
            s = text.get_text() or ''
            if cursor_pos != anchor_pos or cursor_pos > len(s):  # selection / implausible
                self.composer.on_surrounding(None, None)
            else:
                self.composer.on_surrounding(s[:cursor_pos], s[cursor_pos:])
        except Exception:
            log.exception('error in surrounding text')

    def do_enable(self):
        # tell the app that we need the text around the cursor (for reopening)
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
        # Keep references while IBus uses the engine! IBus does not take over the
        # object; otherwise Python frees it right away and IBus talks into the void.
        # But: after "Destroy" (happens e.g. at login) the engine is dead and has no
        # object path anymore. It must NEVER be returned again, or libibus crashes
        # while replying (g_variant_new("(o)", NULL)).
        self.engines = {}  # object path -> engine
        self.counter = 0

    def do_create_engine(self, engine_name):
        try:
            self.counter += 1
            path = f'/org/freedesktop/IBus/Engine/EmojiEverywhere/{self.counter}'
            engine = EmojiEngine(self.bus, path, self.shared)
            self.engines[path] = engine
            engine.connect('destroy', self._on_destroy, path)
            log.info('engine %s created (%s)', engine_name, path)
            return engine
        except Exception:
            log.exception('cannot create the engine')
            raise

    def _on_destroy(self, engine, path):
        # let go only in the next iteration, not in the middle of Destroy
        def release():
            self.engines.pop(path, None)
            if engine in self.shared.engines:
                self.shared.engines.remove(engine)
            log.info('engine %s released', path)
            return GLib.SOURCE_REMOVE
        GLib.idle_add(release)


def engine_desc(translate, layout='de'):
    return IBus.EngineDesc(
        name=ENGINE_NAME,
        longname='Emoji Everywhere',
        description=translate(N_('Type :name for emoji')),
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
        sys.exit('emoji-everywhere: no connection to the IBus daemon')
    loop = GLib.MainLoop()
    bus.connect('disconnected', lambda *_: loop.quit())
    shared = Shared()
    factory = Factory(bus, shared)  # noqa: F841  (must stay alive)
    service = DBusService(shared)  # noqa: F841
    log.info('started (%s), settings: %s', ' '.join(sys.argv[1:]),
             'GSettings' if shared.settings else 'defaults')

    if '--ibus' in sys.argv:  # started by ibus-daemon
        bus.request_name(BUS_NAME, 0)
    else:  # started by hand (development/test)
        layout = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--layout=')), 'de')
        comp = IBus.Component(name=BUS_NAME, description='Emoji Everywhere', version='0.1',
                              license='GPL-2.0-or-later', author='', homepage='', textdomain='')
        comp.add_engine(engine_desc(shared.translate, layout))
        bus.register_component(comp)
    loop.run()


if __name__ == '__main__':
    main()
