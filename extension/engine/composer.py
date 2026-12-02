# SPDX-License-Identifier: GPL-2.0-or-later
"""Emoji-Suche und Tipp-Logik, unabhängig von IBus (damit testbar).

Verhalten wie in Discord/WhatsApp:
  * ``:`` startet die Eingabe (nicht nach Buchstaben/Ziffern, also kein Ärger
    mit ``12:30``, ``http://`` oder ``Hinweis:``)
  * ab 2 Zeichen (einstellbar) erscheinen Vorschläge, oft benutzte zuerst
  * ↑/↓ wählen, Enter/Tab übernehmen, Esc bricht ab (Text bleibt stehen)
  * ``:joy:`` mit schließendem Doppelpunkt wird direkt ersetzt
"""
import re
import time

MIN_QUERY = 2
MAX_RESULTS = 45
HALF_LIFE_DAYS = 14   # Gelerntes verliert alle 2 Wochen die Hälfte an Gewicht
MIN_LEARNED = 0.25    # darunter gilt ein Emoji als "vergessen"
FUZZY_MIN = 4         # Tippfehler-Toleranz erst ab so vielen Zeichen

MODIFIER_KEYS = {
    'Shift_L', 'Shift_R', 'Control_L', 'Control_R', 'Alt_L', 'Alt_R',
    'Meta_L', 'Meta_R', 'Super_L', 'Super_R', 'Hyper_L', 'Hyper_R',
    'ISO_Level3_Shift', 'ISO_Level5_Shift', 'Caps_Lock', 'Num_Lock',
}


# ":wort" direkt vor dem Cursor, am Wortanfang (nicht nach Buchstabe/Ziffer, ":", "/")
WORD_AT_END = re.compile(r'(?:^|(?<=[^\w:/])):([\w+\-]+)$')


def is_system_key(key):
    """Tasten, die nichts mit dem Text zu tun haben (Screenshot, Medien, Helligkeit …)."""
    return key in ('Print', 'Sys_Req') or key.startswith('XF86')


def is_name_char(ch):
    return ch.isalnum() or ch in '_+-'


def _one_edit(a, b):
    """True, wenn a und b sich um höchstens eine Änderung unterscheiden
    (ersetzen, einfügen, löschen oder zwei Nachbarn vertauschen)."""
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diff = [k for k in range(la) if a[k] != b[k]]
        return (len(diff) <= 1 or
                (len(diff) == 2 and diff[1] == diff[0] + 1
                 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]))
    if la > lb:
        a, b = b, a
    k = 0
    while k < len(a) and a[k] == b[k]:
        k += 1
    return a[k:] == b[k + 1:]


def fuzzy_prefix(q, word):
    """Passt q mit einem Tippfehler auf den Anfang von word?"""
    n = len(q)
    return any(_one_edit(q, word[:m]) for m in (n, n - 1, n + 1) if 0 < m <= len(word))


# Emoticon -> Emoji (optional, Einstellung "emoticons"). Sofort beim letzten Zeichen,
# außer wenn es ein Buchstabe ist (:D :P xD -> erst am Wortende). Backspace direkt
# danach macht die Ersetzung rückgängig.
EMOTICONS = {
    ':)': '🙂', ':-)': '🙂', ':(': '🙁', ':-(': '🙁', ';)': '😉', ';-)': '😉',
    ':D': '😄', ':-D': '😄', 'xD': '😆', 'XD': '😆',
    ':P': '😛', ':-P': '😛', ':p': '😛', ':-p': '😛',
    ':O': '😮', ':-O': '😮', ':o': '😮', ':-o': '😮',
    ":'(": '😢', ':/': '😕', ':-/': '😕', ':|': '😐', ':-|': '😐',
    ':*': '😘', ':-*': '😘', '<3': '❤️', '</3': '💔',
}
_EMOTICONS_LONGEST_FIRST = sorted(EMOTICONS, key=len, reverse=True)
BOUNDARY_CHARS = ' .,!?'
# Tasten, nach denen das Popup an einem :wort wieder aufgehen darf
CURSOR_KEYS = {'Left', 'Right', 'Up', 'Down', 'Home', 'End', 'Delete', 'BackSpace',
               'KP_Left', 'KP_Right', 'KP_Up', 'KP_Down', 'KP_Home', 'KP_End', 'KP_Delete'}

SKIN_TONE_NAMES = {'\U0001F3FB': 'hell', '\U0001F3FC': 'mittelhell', '\U0001F3FD': 'mittel',
                   '\U0001F3FE': 'mitteldunkel', '\U0001F3FF': 'dunkel'}


def _emoticon_start_ok(pre):
    """Emoticon nicht direkt nach Buchstabe/Ziffer (abc:) x<3 bleiben), aber nach
    Leerzeichen, Satzzeichen, einem Emoji oder einem anderen Emoticon, das selbst
    gültig steht - z. B. ein per Backspace zurückverwandeltes <3 (endet auf eine
    Ziffer). x<3<3 und 0xD<3 bleiben dagegen roh: dort steht das vordere
    "Emoticon" selbst nach einem Buchstaben bzw. ist Teil eines Wortes.
    Schleife statt Rekursion, damit lange <3<3<3…-Ketten kein Limit sprengen."""
    while pre and pre[-1].isalnum():
        emo = next((e for e in _EMOTICONS_LONGEST_FIRST if pre.endswith(e)), None)
        if emo is None:
            return False
        pre = pre[:-len(emo)]
    return True


def _plain(e):
    """Emoji ohne Hautfarbe und ohne Variation Selector (zum Vergleichen von Formen)."""
    return ''.join(ch for ch in e if ch not in SKIN_TONE_NAMES and ch != '\ufe0f')


def tone_name(variant):
    return next((n for t, n in SKIN_TONE_NAMES.items() if t in variant), 'neutral')


class EmojiIndex:
    def __init__(self, entries):
        # entries: [[emoji, [kurzcodes], [schlagwörter], ([hautfarben]), ([[form, label]])], ...]
        # Eigene Kürzel kommen als normale Einträge ganz vorne dazu.
        self.entries = [(ent[0], ent[1], ent[2]) for ent in entries]
        self.variants = {ent[0]: ent[3] for ent in entries if len(ent) > 3 and ent[3]}  # Hautfarben
        self.forms = {ent[0]: [tuple(f) for f in ent[4]]
                      for ent in entries if len(ent) > 4 and ent[4]}  # Geschlecht/Haare/Richtung
        self.root_of = {f: root for root, forms in self.forms.items() for f, _ in forms}
        self.by_code = {}
        self.name_of = {}
        for e, codes, _ in self.entries:
            self.name_of.setdefault(e, codes[0] if codes else '')
            for c in codes:
                self.by_code.setdefault(c, e)

    def exact(self, query):
        return self.by_code.get(query.lower())

    def search(self, query, usage=None, limit=MAX_RESULTS, fuzzy=True):
        """Liefert [(emoji, angezeigter_kurzcode), ...], bestes zuerst."""
        q = query.lower()
        if not q:
            return []
        usage = usage or {}
        fuzzy = fuzzy and len(q) >= FUZZY_MIN
        hits = []
        for i, (e, codes, kws) in enumerate(self.entries):
            best = None  # (stufe, kurzcode)
            for c in codes:
                if c == q:
                    s = 0
                elif c.startswith(q):
                    s = 1 if '_' not in c else 2
                elif any(p.startswith(q) for p in c.split('_')[1:]):
                    s = 3
                elif len(q) >= 3 and q in c:
                    s = 5
                elif fuzzy and (fuzzy_prefix(q, c)
                                or any(fuzzy_prefix(q, p) for p in c.split('_')[1:])):
                    s = 6
                else:
                    continue
                if best is None or s < best[0]:
                    best = (s, c)
            if best is None or best[0] > 3:
                for k in kws:
                    if k == q:
                        s = 3.5
                    elif len(q) >= 3 and k.startswith(q):
                        s = 4
                    else:
                        continue
                    if best is None or s < best[0]:
                        best = (s, codes[0])
            if best is not None:
                tier, code = best
                # Gelerntes schlägt die Trefferstufe (":swe" -> 😅 vor 😓, wenn du 😅
                # oft nimmst). Nur ein exakter Treffer und reine Teilstring-Treffer
                # bleiben außen vor.
                learned = usage.get(e, 0) if 0 < tier < 5 else 0  # nicht bei Teilstring/Fuzzy
                if learned < MIN_LEARNED:
                    learned = 0
                hits.append((tier > 0, -learned, tier, len(code), i, e, code))
        hits.sort()
        # Formen (🏃‍♀️, 👩‍⚕️ …) nicht neben ihrer neutralen Wurzel anzeigen: Passt die
        # Wurzel selbst, steht nur sie da (Formen über →); sonst die beste Form.
        matched = {h[5] for h in hits}
        out, seen = [], set()
        for *_, e, c in hits:
            root = self.root_of.get(e, e)
            if root in seen or (root != e and root in matched):
                continue
            seen.add(root)
            out.append((e, c))
            if len(out) >= limit:
                break
        return out


class Usage:
    """Frecency: Häufigkeit mit Halbwertszeit. Wer ein Emoji eine Weile nicht
    benutzt, rutscht langsam wieder nach unten."""

    def __init__(self, data=None, now=time.time):
        self.now = now
        self.data = {}  # emoji -> [punkte, zeitstempel]
        t = now()
        for e, v in (data or {}).items():
            try:
                if isinstance(v, (int, float)):  # altes Format: reiner Zähler
                    self.data[e] = [float(v), t]
                else:
                    self.data[e] = [float(v[0]), float(v[1])]
            except (TypeError, ValueError, IndexError):
                continue

    @staticmethod
    def _decay(score, ts, t):
        return score * 0.5 ** (max(0.0, t - ts) / (HALF_LIFE_DAYS * 86400))

    def record(self, e):
        t = self.now()
        score, ts = self.data.get(e, (0.0, t))
        self.data[e] = [self._decay(score, ts, t) + 1, t]

    def scores(self):
        t = self.now()
        return {e: self._decay(s, ts, t) for e, (s, ts) in self.data.items()}

    def set(self, e, weight):
        """Gewicht von Hand setzen (Einstellungen); <= 0 entfernt das Emoji."""
        if weight <= 0:
            self.data.pop(e, None)
        else:
            self.data[e] = [float(weight), self.now()]

    def clear(self):
        self.data.clear()

    def to_json(self):
        return self.data


class Composer:
    """Zustandsautomat. ``ui`` muss commit(text), show(preedit, kandidaten, cursor, hinweis),
    hide() und delete_before(n) anbieten.

    Zwei Arten, wie das Popup offen sein kann:
      * ``active``: gerade ":" getippt, das Wort ist noch Vorschautext (preedit)
      * ``reopened``: der Cursor steht am Ende eines schon geschriebenen ":wort"
        (per Backspace, Pfeiltasten, Klick). Beim Auswählen wird ":wort" im Text
        gelöscht und durch das Emoji ersetzt. Braucht den Text um den Cursor
        (on_surrounding), den nicht jede App liefert.
    In beiden Fällen öffnet → (Liste) bzw. ↑ (Leiste) die Hautfarben-Varianten des
    gewählten Emoji im selben Popup; ← bzw. ↓ oder Esc geht zurück.
    Esc schließt das Popup für das aktuelle Wort, bis der Cursor es verlässt.
    """

    ENTER_KEYS = ('Return', 'KP_Enter', 'Tab', 'ISO_Left_Tab')

    def __init__(self, index, ui, usage=None, on_use=None, min_query=MIN_QUERY, fuzzy=True,
                 variant_pref=None):
        self.index = index
        self.ui = ui
        self.usage = usage if usage is not None else Usage()
        self.on_use = on_use
        self.variant_pref = variant_pref if variant_pref is not None else {}
        self.min_query = min_query
        self.fuzzy = fuzzy
        self.horizontal = False  # waagerechte Leiste (nur Emoji, ohne Namen)
        self.emoticons = False   # :) -> 🙂 usw.
        self.last_conv = None    # (emoji, emoticon) der letzten Ersetzung: Backspace macht rückgängig
        self.no_convert = False  # nach Rückgängig: dieses Wort nicht wieder ersetzen
        self.learn = True        # False in privaten Feldern (Inkognito): nichts merken
        self.show_hint = True    # Hinweiszeile "← zurück" in der Varianten-Ansicht
        self.prev = None         # Zeichen vor dem Cursor (None = unbekannt)
        self.tail = None         # Text vor dem Cursor, soweit bekannt (None = unbekannt)
        self.has_surrounding = False  # App meldet den Text um den Cursor
        self.active = False
        self.query = ''
        self.reopened = None     # Wort (ohne ":"), zu dem das Popup wieder offen ist
        self.dismissed = False   # Esc gedrückt: dieses Wort in Ruhe lassen
        self.armed = False       # Cursor wurde per Taste bewegt -> Wieder-Öffnen erlaubt
        self.variant_base = None  # neutrales Emoji, dessen Varianten gerade offen sind
        self._level = 'main'     # 'main' | 'forms' (Frau/Mann/…) | 'tones' (Hautfarben)
        self._stack = []         # (kandidaten, auswahl, ebene) der Ebenen darüber
        self.cands = []
        self.sel = 0

    # -- öffentliche API ---------------------------------------------------

    def reset(self):
        """Fokuswechsel, Mausklick usw.: alles verwerfen, ohne zu committen."""
        self.active = False
        self.query = ''
        self.reopened = None
        self.dismissed = False
        self.armed = False
        self.last_conv = None
        self.no_convert = False
        self._clear_variants()
        self.cands = []
        self.prev = None
        self.tail = None
        self.has_surrounding = False
        self.ui.hide()

    def flush(self):
        """Getippten Rohtext stehen lassen und Modus beenden."""
        if self.active:
            self._finish(':' + self.query)
        elif self.reopened is not None:
            self._close_reopened()

    def on_surrounding(self, before, after):
        """Text vor/nach dem Cursor hat sich geändert (None = unbekannt/Auswahl)."""
        self.tail = before
        if before is not None:
            self.has_surrounding = True
        if self.active:  # Vorschautext steht nicht im Umfeld, hier nichts zu tun
            return
        if before is None:
            self._close_reopened()
            return
        self.prev = before[-1] if before else None
        m = WORD_AT_END.search(before)
        if not m or (after and is_name_char(after[0])):
            # Cursor steht nicht am Ende eines :wort -> Wort verlassen
            self.dismissed = False
            self._close_reopened()
            return
        word = m.group(1)
        if self.dismissed or len(word) < self.min_query:
            self._close_reopened()
            return
        # Nur aufgehen, wenn DU per Taste ans Wort gegangen bist - nicht weil der
        # Cursor beim Öffnen einer Datei oder nach dem Einfügen zufällig dort steht.
        if self.reopened is None and not self.armed:
            return
        if word != self.reopened:
            self._show_reopened(word)

    def process(self, ch, key, has_mod):
        """ch: getipptes Zeichen oder None, key: Keyval-Name, has_mod: Strg/Alt/Super.
        Gibt True zurück, wenn die Taste verschluckt wurde."""
        if key in MODIFIER_KEYS or is_system_key(key):
            return False  # z. B. Druck, Lautstärke: Popup bleibt offen
        if self.reopened is not None:
            return self._process_reopened(ch, key, has_mod)
        if not self.active:
            return self._idle(ch, key, has_mod)

        if has_mod:
            self.flush()
            self.prev = self.tail = None
            return False
        handled = self._popup_key(key)
        if handled is not None:
            return handled
        if ch and is_name_char(ch):
            self.query += ch
            self._update()
            return True
        if key == 'BackSpace':
            if self.query:
                self.query = self.query[:-1]
                self._update()
            else:  # den Doppelpunkt selbst gelöscht
                self.active = False
                self.ui.hide()
            return True
        if key in self.ENTER_KEYS:
            if self.cands:
                self.choose(self.sel)
                return True
            self._finish(self._emoticon_or_raw())
            return False
        if ch == ':':
            e = self.index.exact(self.query) if self.query else None
            if e:
                self._pick(e)
            else:  # z. B. "::" - Rohtext stehen lassen, neu anfangen
                self.ui.commit(':' + self.query)
                if self.tail is not None:
                    self.tail += ':' + self.query
                self.query = ''
                self._update()
            return True
        if key == 'Escape':
            had_popup = bool(self.cands)
            self.flush()
            self.dismissed = True  # bleibt zu, bis das Wort zu Ende ist
            return had_popup
        if ch:  # Leerzeichen, Satzzeichen, ")" ...
            raw = ':' + self.query + ch
            if self.emoticons and raw in EMOTICONS and not ch.isalpha():
                self._finish(EMOTICONS[raw])        # ":)" -> 🙂 sofort
                self.last_conv = (EMOTICONS[raw], raw)
                self.no_convert = False
                return True
            raw = ':' + self.query
            if ch in BOUNDARY_CHARS and self._emoticon_or_raw() != raw:
                emoji = self._emoticon_or_raw()     # ":D " -> 😄 am Wortende
                self._finish(emoji + ch)
                self.last_conv = (emoji, raw)
                self.no_convert = False
                return True
            self._finish(raw + ch)
            return True
        # Pfeil links/rechts, Pos1, Entf ...
        self.flush()
        self.prev = self.tail = None
        return False

    def choose(self, i):
        if not 0 <= i < len(self.cands):
            return
        e = self.cands[i][0]
        # gelernt wird immer das neutrale Emoji der Gruppe (🏃 für 🏃🏽‍♀️)
        base = self.variant_base or self.index.root_of.get(e, e)
        if self.learn and (self.variant_base is not None or e != base):
            self.variant_pref[base] = e  # beim nächsten Mal vorausgewählt
        if self.reopened is not None:
            self._replace(e, base)
        else:
            self._pick(e, base)

    # -- intern: Tasten im offenen Popup -----------------------------------

    def _popup_key(self, key):
        """Navigation und Varianten. True/False = erledigt, None = nicht zuständig."""
        if not self.cands:
            return None
        step = self._nav_step(key)
        if step:
            self._move(step)
            return True
        open_keys, back_keys = ((('Up', 'KP_Up'), ('Down', 'KP_Down')) if self.horizontal
                                else (('Right', 'KP_Right'), ('Left', 'KP_Left')))
        if key in open_keys:
            self._open_level()  # ohne Varianten: nichts tun (Popup nicht versehentlich schließen)
            return True
        if key in back_keys or (key == 'Escape' and self._stack):
            if self._stack:
                self._close_level()
                return True
            return True if self.horizontal else None
        return None

    def has_more(self, e):
        """Lässt sich e mit → weiter aufklappen? (für die ›-Markierung)"""
        if self._level == 'main':
            return e in self.index.forms or e in self.index.variants
        if self._level == 'forms':
            return e in self.index.variants
        return False

    def _open_level(self):
        """Hauptliste -> Formen (Frau/Mann/…) -> Hautfarben, je nachdem was es gibt."""
        e = self.cands[self.sel][0]
        if self._level == 'main' and e in self.index.forms:
            level, cands = 'forms', list(self.index.forms[e])
        elif self._level in ('main', 'forms') and e in self.index.variants:
            level, cands = 'tones', [(v, tone_name(v)) for v in [e] + self.index.variants[e]]
        else:
            return
        if self._level == 'main':
            self.variant_base = self.index.root_of.get(e, e)
        self._stack.append((self.cands, self.sel, self._level))
        self._level, self.cands = level, cands
        # zuletzt gewählte Kombination vorauswählen (Form bzw. genaue Hautfarbe)
        pref = self.variant_pref.get(self.variant_base)
        want = pref if level == 'tones' else (_plain(pref) if pref else None)
        self.sel = next((k for k, (v, _) in enumerate(cands)
                         if (v if level == 'tones' else _plain(v)) == want), 0)
        self._render()

    def _close_level(self):
        self.cands, self.sel, self._level = self._stack.pop()
        if self._level == 'main':
            self.variant_base = None
        self._render()

    def _clear_variants(self):
        self.variant_base = None
        self._level = 'main'
        self._stack = []

    # -- intern: Popup zu einem schon geschriebenen Wort -------------------

    def _process_reopened(self, ch, key, has_mod):
        if has_mod:
            self._close_reopened()
            self.prev = self.tail = None
            return False
        handled = self._popup_key(key)
        if handled is not None:
            return handled
        if key in self.ENTER_KEYS:
            self.choose(self.sel)
            return True
        if ch == ':':
            e = self.index.exact(self.reopened)
            if e:
                self._replace(e, e)
                return True
            self._close_reopened()
            self._pass(ch)
            return False
        if key == 'Escape':
            self._close_reopened()
            self.dismissed = True
            return True
        # Weitertippen/Löschen im Wort: Taste geht an die App. Wir führen das
        # Wort selbst mit, falls die App den neuen Text nicht (rechtzeitig) meldet.
        if ch and is_name_char(ch):
            self._show_reopened(self.reopened + ch)
            self._pass(ch)
            return False
        if key == 'BackSpace':
            word = self.reopened[:-1]
            if len(word) >= self.min_query:
                self._show_reopened(word)
            else:
                self._close_reopened()
            self._pass(None, backspace=True)
            return False
        self._close_reopened()
        return self._idle(ch, key, has_mod)

    def _show_reopened(self, word):
        cands = self.index.search(word, self.usage.scores(), fuzzy=self.fuzzy)
        if not cands:
            self._close_reopened()
            return
        if word != self.reopened or self.variant_base is not None:
            self.sel = 0
        self._clear_variants()
        self.reopened = word
        self.cands = cands
        self._render()

    def _close_reopened(self):
        if self.reopened is not None:
            self.reopened = None
            self._clear_variants()
            self.cands = []
            self.ui.hide()

    def _replace(self, e, base):
        n = len(self.reopened) + 1  # inkl. ":"
        self.reopened = None
        self._clear_variants()
        self.cands = []
        self.ui.hide()
        self._record(base)
        self.ui.delete_before(n)
        self.ui.commit(e)
        if self.tail is not None:
            self.tail = self.tail[:-n] + e if len(self.tail) >= n else None
        self.prev = e[-1]

    # -- intern ------------------------------------------------------------

    def _nav_step(self, key):
        """Auswahl verschieben: in der Liste ↑/↓, in der waagerechten Leiste ←/→."""
        prev_keys, next_keys = ((('Left', 'KP_Left'), ('Right', 'KP_Right')) if self.horizontal
                                else (('Up', 'KP_Up'), ('Down', 'KP_Down')))
        if key in prev_keys:
            return -1
        if key in next_keys:
            return 1
        return 0

    def _move(self, step):
        self.sel = (self.sel + step) % len(self.cands)
        self._render()

    def _hint(self):
        """Hinweiszeile nur in der Varianten-Ansicht ("← zurück")."""
        if not self.show_hint or self.variant_base is None:
            return None  # in der Hauptliste markiert › die Emoji mit Hautfarben
        return '↓ zurück' if self.horizontal else '← zurück'

    def _pass(self, ch, backspace=False):
        """Taste geht an die App: unser Bild vom Text vor dem Cursor nachführen."""
        if backspace:
            self.prev = None
            self.armed = True
            if self.tail:
                self.tail = self.tail[:-1]
        else:
            self.prev = ch
            self.armed = False
            if self.tail is not None and ch:
                self.tail += ch

    def _idle(self, ch, key, has_mod):
        if has_mod:
            self.prev = self.tail = None
            self.last_conv = None
            return False
        if key == 'BackSpace' and self._revert_conversion():
            return True
        if ch:
            self.last_conv = None
        if ch == ':' and not (self.prev and (self.prev.isalnum() or self.prev in ':/')):
            self.active = True
            self.dismissed = False
            self.query = ''
            self._update()
            return True
        if self.emoticons and ch and not ch.isalpha() and self._immediate_emoticon(ch):
            return True
        if ch in BOUNDARY_CHARS if ch else key in self.ENTER_KEYS[:2]:
            if self.no_convert:                     # Wortende nach Rückgängig: in Ruhe lassen
                self.no_convert = False
            elif self.emoticons:
                converted = self._convert_emoticon_before_cursor(ch)
                if converted is not None:
                    return converted
        if ch:
            self._pass(ch)
        elif key == 'BackSpace':
            self._pass(None, backspace=True)
        else:  # Pfeiltasten, Pos1 ...: Text vor dem Cursor unbekannt bis zur nächsten Meldung
            self.prev = self.tail = None
            self.armed = key in CURSOR_KEYS
            self.last_conv = None
            self.no_convert = False
        return False

    def _immediate_emoticon(self, ch):
        """Emoticons, die nicht auf einen Buchstaben enden (<3 :) ;) :/ …), sofort
        beim letzten Zeichen ersetzen - so geht auch <3<3<3. Auf Buchstaben endende
        (:D :P xD) erst am Wortende, sonst ließe sich :Daten nicht tippen."""
        if self.tail is None:
            return False
        text = self.tail + ch
        for emo in _EMOTICONS_LONGEST_FIRST:
            if emo[-1].isalpha() or not text.endswith(emo):
                continue
            pre = text[:-len(emo)]
            n = len(emo) - 1                        # so viele Zeichen stehen schon in der App
            if not _emoticon_start_ok(pre) or (n and not self.has_surrounding):
                return False
            emoji = EMOTICONS[emo]
            if n:
                self.ui.delete_before(n)
            self.ui.commit(emoji)
            self.tail, self.prev = pre + emoji, emoji[-1]
            self.last_conv = (emoji, emo)
            self.no_convert = False
            self.armed = False
            return True
        return False

    def _revert_conversion(self):
        """Backspace direkt nach einer Ersetzung: ❤️ wird wieder zu <3."""
        if not self.last_conv or not self.has_surrounding or self.tail is None:
            return False
        emoji, original = self.last_conv
        if not self.tail.endswith(emoji):
            return False
        self.ui.delete_before(len(emoji))
        self.ui.commit(original)
        self.tail = self.tail[:-len(emoji)] + original
        self.prev = original[-1]
        self.last_conv = None
        self.no_convert = True
        return True

    def _convert_emoticon_before_cursor(self, ch):
        """Steht direkt vor dem Cursor ein Emoticon (am Wortanfang)? Dann ersetzen.
        Nur wenn die App den Text um den Cursor meldet - sonst wäre das Löschen
        Glückssache. Rückgabe: True/False wie process(), None = nichts getan."""
        if not self.has_surrounding or not self.tail:
            return None
        for emo in _EMOTICONS_LONGEST_FIRST:
            if self.tail.endswith(emo):
                pre = self.tail[:-len(emo)]
                if not _emoticon_start_ok(pre):
                    return None
                emoji = EMOTICONS[emo]
                self.ui.delete_before(len(emo))
                self.ui.commit(emoji + (ch or ''))
                self.tail = pre + emoji + (ch or '')
                self.prev = self.tail[-1]
                self.last_conv = (emoji, emo)
                self.no_convert = False
                return bool(ch)  # Leerzeichen/Satzzeichen geschluckt, Enter geht durch
        return None

    def _emoticon_or_raw(self):
        raw = ':' + self.query
        return EMOTICONS.get(raw, raw) if self.emoticons else raw

    def _update(self):
        self._clear_variants()
        self.cands = (self.index.search(self.query, self.usage.scores(), fuzzy=self.fuzzy)
                      if len(self.query) >= self.min_query else [])
        self.sel = 0
        self._render()

    def _render(self):
        preedit = None if self.reopened is not None else ':' + self.query
        self.ui.show(preedit, self.cands, self.sel, self._hint())

    def _finish(self, text):
        self.active = False
        self.query = ''
        self._clear_variants()
        self.cands = []
        self.ui.hide()
        self.ui.commit(text)
        if self.tail is not None:
            self.tail += text
        self.prev = text[-1]

    def _record(self, key):
        if not self.learn:
            return
        self.usage.record(key)
        if self.on_use:
            self.on_use()

    def _pick(self, e, base=None):
        self._record(base or e)
        self._finish(e)
