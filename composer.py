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


class EmojiIndex:
    def __init__(self, entries):
        # entries: [[emoji, [kurzcodes...], [schlagwörter...]], ...]
        self.entries = entries
        self.by_code = {}
        self.name_of = {}
        for e, codes, _ in entries:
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
        return [(e, c) for *_, e, c in hits[:limit]]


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
    """Zustandsautomat. ``ui`` muss commit(text), show(preedit, kandidaten, cursor),
    hide() und delete_before(n) anbieten.

    Zwei Arten, wie das Popup offen sein kann:
      * ``active``: gerade ":" getippt, das Wort ist noch Vorschautext (preedit)
      * ``reopened``: der Cursor steht am Ende eines schon geschriebenen ":wort"
        (per Backspace, Pfeiltasten, Klick). Beim Auswählen wird ":wort" im Text
        gelöscht und durch das Emoji ersetzt. Braucht den Text um den Cursor
        (on_surrounding), den nicht jede App liefert.
    Esc schließt das Popup für das aktuelle Wort, bis der Cursor es verlässt.
    """

    ENTER_KEYS = ('Return', 'KP_Enter', 'Tab', 'ISO_Left_Tab')

    def __init__(self, index, ui, usage=None, on_use=None, min_query=MIN_QUERY, fuzzy=True):
        self.index = index
        self.ui = ui
        self.usage = usage if usage is not None else Usage()
        self.on_use = on_use
        self.min_query = min_query
        self.fuzzy = fuzzy
        self.horizontal = False  # waagerechte Leiste (nur Emoji, ohne Namen)
        self.prev = None         # Zeichen vor dem Cursor (None = unbekannt)
        self.active = False
        self.query = ''
        self.reopened = None     # Wort (ohne ":"), zu dem das Popup wieder offen ist
        self.dismissed = False   # Esc gedrückt: dieses Wort in Ruhe lassen
        self.cands = []
        self.sel = 0

    # -- öffentliche API ---------------------------------------------------

    def reset(self):
        """Fokuswechsel, Mausklick usw.: alles verwerfen, ohne zu committen."""
        self.active = False
        self.query = ''
        self.reopened = None
        self.dismissed = False
        self.cands = []
        self.prev = None
        self.ui.hide()

    def flush(self):
        """Getippten Rohtext stehen lassen und Modus beenden."""
        if self.active:
            self._finish(':' + self.query)
        elif self.reopened is not None:
            self._close_reopened()

    def on_surrounding(self, before, after):
        """Text vor/nach dem Cursor hat sich geändert (None = unbekannt/Auswahl)."""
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
        self._show_reopened(word)

    def process(self, ch, key, has_mod):
        """ch: getipptes Zeichen oder None, key: Keyval-Name, has_mod: Strg/Alt/Super.
        Gibt True zurück, wenn die Taste verschluckt wurde."""
        if key in MODIFIER_KEYS or is_system_key(key):
            return False  # z. B. Druck, Lautstärke: Popup bleibt offen
        if self.reopened is not None:
            return self._process_reopened(ch, key, has_mod)
        if not self.active:
            return self._idle(ch, has_mod)

        if has_mod:
            self.flush()
            self.prev = None
            return False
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
        step = self._nav_step(key) if self.cands else 0
        if step:
            self._move(step)
            return True
        if key in self.ENTER_KEYS:
            if self.cands:
                self.choose(self.sel)
                return True
            self.flush()
            return False
        if ch == ':':
            e = self.index.exact(self.query) if self.query else None
            if e:
                self._pick(e)
            else:  # z. B. "::" - Rohtext stehen lassen, neu anfangen
                self.ui.commit(':' + self.query)
                self.query = ''
                self._update()
            return True
        if key == 'Escape':
            had_popup = bool(self.cands)
            self.flush()
            self.dismissed = True  # bleibt zu, bis das Wort zu Ende ist
            return had_popup
        if ch:  # Leerzeichen, Satzzeichen ...
            self._finish(':' + self.query + ch)
            return True
        # Pfeil links/rechts, Pos1, Entf ...
        self.flush()
        self.prev = None
        return False

    def choose(self, i):
        if not 0 <= i < len(self.cands):
            return
        if self.reopened is not None:
            self._replace(self.cands[i][0])
        else:
            self._pick(self.cands[i][0])

    # -- intern: Popup zu einem schon geschriebenen Wort -------------------

    def _process_reopened(self, ch, key, has_mod):
        if has_mod:
            self._close_reopened()
            self.prev = None
            return False
        step = self._nav_step(key)
        if step:
            self._move(step)
            return True
        if key in self.ENTER_KEYS:
            self._replace(self.cands[self.sel][0])
            return True
        if ch == ':':
            e = self.index.exact(self.reopened)
            if e:
                self._replace(e)
                return True
            self._close_reopened()
            self.prev = ch
            return False
        if key == 'Escape':
            self._close_reopened()
            self.dismissed = True
            return True
        # Weitertippen/Löschen im Wort: Taste geht an die App. Wir führen das
        # Wort selbst mit, falls die App den neuen Text nicht (rechtzeitig) meldet.
        if ch and is_name_char(ch):
            self._show_reopened(self.reopened + ch)
            self.prev = ch
            return False
        if key == 'BackSpace':
            word = self.reopened[:-1]
            if len(word) >= self.min_query:
                self._show_reopened(word)
            else:
                self._close_reopened()
            self.prev = None
            return False
        self._close_reopened()
        return self._idle(ch, has_mod)

    def _show_reopened(self, word):
        cands = self.index.search(word, self.usage.scores(), fuzzy=self.fuzzy)
        if not cands:
            self._close_reopened()
            return
        if word != self.reopened:
            self.sel = 0
        self.reopened = word
        self.cands = cands
        self.ui.show(None, self.cands, self.sel)

    def _close_reopened(self):
        if self.reopened is not None:
            self.reopened = None
            self.cands = []
            self.ui.hide()

    def _replace(self, e):
        n = len(self.reopened) + 1  # inkl. ":"
        self.reopened = None
        self.cands = []
        self.ui.hide()
        self._record(e)
        self.ui.delete_before(n)
        self.ui.commit(e)
        self.prev = e[-1]

    # -- intern ------------------------------------------------------------

    def _nav_step(self, key):
        """Auswahl verschieben? ↑/↓ immer; ←/→ nur in der waagerechten Leiste
        (in der senkrechten Liste bewegen sie wie gewohnt den Cursor)."""
        if key in ('Up', 'KP_Up') or (self.horizontal and key in ('Left', 'KP_Left')):
            return -1
        if key in ('Down', 'KP_Down') or (self.horizontal and key in ('Right', 'KP_Right')):
            return 1
        return 0

    def _move(self, step):
        self.sel = (self.sel + step) % len(self.cands)
        self._render()

    def _idle(self, ch, has_mod):
        if has_mod:
            self.prev = None
            return False
        if ch == ':' and not (self.prev and (self.prev.isalnum() or self.prev in ':/')):
            self.active = True
            self.dismissed = False
            self.query = ''
            self._update()
            return True
        self.prev = ch  # None bei Pfeiltasten, Backspace usw.
        return False

    def _update(self):
        self.cands = (self.index.search(self.query, self.usage.scores(), fuzzy=self.fuzzy)
                      if len(self.query) >= self.min_query else [])
        self.sel = 0
        self._render()

    def _render(self):
        preedit = None if self.reopened is not None else ':' + self.query
        self.ui.show(preedit, self.cands, self.sel)

    def _finish(self, text):
        self.active = False
        self.query = ''
        self.cands = []
        self.ui.hide()
        self.ui.commit(text)
        self.prev = text[-1]

    def _record(self, e):
        self.usage.record(e)
        if self.on_use:
            self.on_use()

    def _pick(self, e):
        self._record(e)
        self._finish(e)
