# SPDX-License-Identifier: GPL-2.0-or-later
"""Emoji search and typing logic, independent of IBus (so it can be tested).

Behaves like Discord/WhatsApp:
  * ``:`` starts the input (not after letters or digits, so ``12:30``, ``http://``
    or ``Note:`` stay untouched)
  * from 2 characters on (configurable) suggestions appear, frequently used first
  * ↑/↓ select, Enter/Tab insert, Esc cancels (the text stays)
  * ``:joy:`` with a closing colon is replaced directly

Visible texts are English source strings marked with N_(); the engine translates them
through ``Composer.translate`` (see core/engineText.js).
"""
import re
import time

MIN_QUERY = 2
MAX_RESULTS = 45
HALF_LIFE_DAYS = 14   # learned emoji lose half their weight every 2 weeks
MIN_LEARNED = 0.25    # below this an emoji counts as "forgotten"
FUZZY_MIN = 4         # typo tolerance only from this many characters on

MODIFIER_KEYS = {
    'Shift_L', 'Shift_R', 'Control_L', 'Control_R', 'Alt_L', 'Alt_R',
    'Meta_L', 'Meta_R', 'Super_L', 'Super_R', 'Hyper_L', 'Hyper_R',
    'ISO_Level3_Shift', 'ISO_Level5_Shift', 'Caps_Lock', 'Num_Lock',
}


def N_(msgid):
    """Marks a text for translation; translated when shown (Composer.translate)."""
    return msgid


# ":word" right before the cursor, at the start of a word (not after a letter/digit, ":", "/")
WORD_AT_END = re.compile(r'(?:^|(?<=[^\w:/])):([\w+\-]+)$')


def is_system_key(key):
    """Keys that have nothing to do with the text (screenshot, media, brightness …)."""
    return key in ('Print', 'Sys_Req') or key.startswith('XF86')


def is_name_char(ch):
    return ch.isalnum() or ch in '_+-'


def _one_edit(a, b):
    """True if a and b differ by at most one edit
    (replace, insert, delete or swap two neighbours)."""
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
    """Does q match the start of word with one typo?"""
    # Quick reject: one edit keeps q[0] or q[1] among the first two characters of word
    if len(q) >= 2 and word[:1] not in (q[0], q[1]) and word[1:2] not in (q[0], q[1]):
        return False
    n = len(q)
    return any(_one_edit(q, word[:m]) for m in (n, n - 1, n + 1) if 0 < m <= len(word))


# Emoticon -> emoji (optional, setting "emoticons"). Right at the last character,
# unless it is a letter (:D :P xD -> only at the end of the word). Backspace right
# after undoes the replacement.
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
# Keys after which the popup may open again at a :word
CURSOR_KEYS = {'Left', 'Right', 'Up', 'Down', 'Home', 'End', 'Delete', 'BackSpace',
               'KP_Left', 'KP_Right', 'KP_Up', 'KP_Down', 'KP_Home', 'KP_End', 'KP_Delete'}

SKIN_TONE_NAMES = {'\U0001F3FB': N_('light'), '\U0001F3FC': N_('medium-light'),
                   '\U0001F3FD': N_('medium'), '\U0001F3FE': N_('medium-dark'),
                   '\U0001F3FF': N_('dark')}


def _emoticon_start_ok(pre):
    """No emoticon right after a letter or digit (abc:) x<3 stay), but after a space,
    punctuation, an emoji or another emoticon that is valid itself - e.g. a <3 turned
    back by Backspace (it ends in a digit). x<3<3 and 0xD<3 stay raw, though: there
    the first "emoticon" itself follows a letter or is part of a word.
    A loop instead of recursion, so long <3<3<3… chains hit no limit."""
    while pre and pre[-1].isalnum():
        emo = next((e for e in _EMOTICONS_LONGEST_FIRST if pre.endswith(e)), None)
        if emo is None:
            return False
        pre = pre[:-len(emo)]
    return True


def _plain(e):
    """Emoji without skin tone and variation selector (to compare forms)."""
    return ''.join(ch for ch in e if ch not in SKIN_TONE_NAMES and ch != '\ufe0f')


def tone_name(variant):
    return next((n for t, n in SKIN_TONE_NAMES.items() if t in variant), N_('neutral'))


class EmojiIndex:
    def __init__(self, entries):
        # entries: [[emoji, [shortcodes], [keywords], ([skin tones]), ([[form, label]])], ...]
        # Custom codes come as ordinary entries at the very front.
        self.entries = [(ent[0], ent[1], ent[2]) for ent in entries]
        self.variants = {ent[0]: ent[3] for ent in entries if len(ent) > 3 and ent[3]}  # skin tones
        self.forms = {ent[0]: [tuple(f) for f in ent[4]]
                      for ent in entries if len(ent) > 4 and ent[4]}  # gender/hair/direction
        self.root_of = {f: root for root, forms in self.forms.items() for f, _ in forms}
        # Words after the first "_" of every code, split once instead of on every key press
        self._parts = [[(c, c.split('_')[1:]) for c in codes] for _, codes, _ in self.entries]
        self.by_code = {}
        self.name_of = {}
        for e, codes, _ in self.entries:
            self.name_of.setdefault(e, codes[0] if codes else '')
            for c in codes:
                self.by_code.setdefault(c, e)

    def exact(self, query):
        return self.by_code.get(query.lower())

    def search(self, query, usage=None, limit=MAX_RESULTS, fuzzy=True):
        """Returns [(emoji, shown_shortcode), ...], best first."""
        q = query.lower()
        if not q:
            return []
        usage = usage or {}
        fuzzy = fuzzy and len(q) >= FUZZY_MIN
        q01 = q[:2]  # quick reject for fuzzy_prefix, inlined because search runs on every key
        hits = []
        for i, (e, codes, kws) in enumerate(self.entries):
            best = None  # (tier, shortcode)
            for c, parts in self._parts[i]:
                if c == q:
                    s = 0
                elif c.startswith(q):
                    s = 1 if '_' not in c else 2
                elif any(p.startswith(q) for p in parts):
                    s = 3
                elif len(q) >= 3 and q in c:
                    s = 5
                elif fuzzy and ((c[:1] in q01 or c[1:2] in q01) and fuzzy_prefix(q, c)
                                or any(fuzzy_prefix(q, p) for p in parts
                                       if p[:1] in q01 or p[1:2] in q01)):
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
                # Learned weight beats the match tier (":swe" -> 😅 before 😓 if you
                # often take 😅). Only an exact match and plain substring matches
                # are left out.
                learned = usage.get(e, 0) if 0 < tier < 5 else 0  # not for substring/fuzzy
                if learned < MIN_LEARNED:
                    learned = 0
                hits.append((tier > 0, -learned, tier, len(code), i, e, code))
        hits.sort()
        # Do not show forms (🏃‍♀️, 👩‍⚕️ …) next to their neutral root: if the root
        # matches itself, only it is listed (forms via →); otherwise the best form.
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
    """Frecency: frequency with a half-life. An emoji not used for a while slowly
    moves down again."""

    def __init__(self, data=None, now=time.time):
        self.now = now
        self.data = {}  # emoji -> [score, timestamp]
        t = now()
        for e, v in (data or {}).items():
            try:
                if isinstance(v, (int, float)):  # old format: a plain counter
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
        """Sets a weight by hand (preferences); <= 0 removes the emoji."""
        if weight <= 0:
            self.data.pop(e, None)
        else:
            self.data[e] = [float(weight), self.now()]

    def clear(self):
        self.data.clear()

    def to_json(self):
        return self.data


class Composer:
    """State machine. ``ui`` must offer commit(text), show(preedit, candidates, cursor, hint),
    hide() and delete_before(n).

    Two ways the popup can be open:
      * ``active``: ":" was just typed, the word is still preedit text
      * ``reopened``: the cursor is at the end of an already written ":word"
        (via Backspace, arrow keys, click). Choosing deletes ":word" in the text and
        replaces it with the emoji. Needs the text around the cursor (on_surrounding),
        which not every app provides.
    In both cases → (list) or ↑ (bar) opens the variants of the selected emoji in the
    same popup; ← or ↓ or Esc goes back.
    Esc closes the popup for the current word until the cursor leaves it.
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
        self.horizontal = False  # horizontal bar (only emoji, without names)
        self.emoticons = False   # :) -> 🙂 etc.
        self.last_conv = None    # (emoji, emoticon) of the last replacement: Backspace undoes it
        self.no_convert = False  # after an undo: do not replace this word again
        self.learn = True        # False in private fields (incognito): remember nothing
        self.show_hint = True    # hint line "← back" in the variant view
        self.translate = str     # gettext function for visible texts (set by the engine)
        self.prev = None         # character before the cursor (None = unknown)
        self.tail = None         # text before the cursor, as far as known (None = unknown)
        self.has_surrounding = False  # the app reports the text around the cursor
        self.active = False
        self.query = ''
        self.reopened = None     # word (without ":") the popup is open again for
        self.dismissed = False   # Esc pressed: leave this word alone
        self.armed = False       # the cursor was moved by a key -> reopening allowed
        self.variant_base = None  # neutral emoji whose variants are open
        self._level = 'main'     # 'main' | 'forms' (woman/man/…) | 'tones' (skin tones)
        self._stack = []         # (candidates, selection, level) of the levels above
        self.cands = []
        self.sel = 0

    # -- public API --------------------------------------------------------

    def reset(self):
        """Focus change, mouse click etc.: drop everything without committing."""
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
        """Leave the typed raw text and end the mode."""
        if self.active:
            self._finish(':' + self.query)
        elif self.reopened is not None:
            self._close_reopened()

    def on_surrounding(self, before, after):
        """The text before/after the cursor changed (None = unknown/selection)."""
        self.tail = before
        if before is not None:
            self.has_surrounding = True
        if self.active:  # preedit text is not part of the surrounding text, nothing to do
            return
        if before is None:
            self._close_reopened()
            return
        self.prev = before[-1] if before else None
        m = WORD_AT_END.search(before)
        if not m or (after and is_name_char(after[0])):
            # the cursor is not at the end of a :word -> the word was left
            self.dismissed = False
            self._close_reopened()
            return
        word = m.group(1)
        if self.dismissed or len(word) < self.min_query:
            self._close_reopened()
            return
        # Only open if YOU moved to the word with a key - not because the cursor
        # happens to be there after opening a file or pasting.
        if self.reopened is None and not self.armed:
            return
        if word != self.reopened:
            self._show_reopened(word)

    def process(self, ch, key, has_mod):
        """ch: typed character or None, key: keyval name, has_mod: Ctrl/Alt/Super.
        Returns True if the key was consumed."""
        if key in MODIFIER_KEYS or is_system_key(key):
            return False  # e.g. Print, volume: the popup stays open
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
            else:  # the colon itself was deleted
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
            else:  # e.g. "::" - leave the raw text, start again
                self.ui.commit(':' + self.query)
                if self.tail is not None:
                    self.tail += ':' + self.query
                self.query = ''
                self._update()
            return True
        if key == 'Escape':
            had_popup = bool(self.cands)
            self.flush()
            self.dismissed = True  # stays closed until the word ends
            return had_popup
        if ch:  # space, punctuation, ")" ...
            raw = ':' + self.query + ch
            if self.emoticons and raw in EMOTICONS and not ch.isalpha():
                self._finish(EMOTICONS[raw])        # ":)" -> 🙂 right away
                self.last_conv = (EMOTICONS[raw], raw)
                self.no_convert = False
                return True
            raw = ':' + self.query
            if ch in BOUNDARY_CHARS and self._emoticon_or_raw() != raw:
                emoji = self._emoticon_or_raw()     # ":D " -> 😄 at the end of the word
                self._finish(emoji + ch)
                self.last_conv = (emoji, raw)
                self.no_convert = False
                return True
            self._finish(raw + ch)
            return True
        # arrow left/right, Home, Delete ...
        self.flush()
        self.prev = self.tail = None
        return False

    def choose(self, i):
        if not 0 <= i < len(self.cands):
            return
        e = self.cands[i][0]
        # the neutral emoji of the group is what is learned (🏃 for 🏃🏽‍♀️)
        base = self.variant_base or self.index.root_of.get(e, e)
        if self.learn and (self.variant_base is not None or e != base):
            self.variant_pref[base] = e  # preselected next time
        if self.reopened is not None:
            self._replace(e, base)
        else:
            self._pick(e, base)

    # -- internal: keys in the open popup ----------------------------------

    def _popup_key(self, key):
        """Navigation and variants. True/False = handled, None = not responsible."""
        if not self.cands:
            return None
        step = self._nav_step(key)
        if step:
            self._move(step)
            return True
        open_keys, back_keys = ((('Up', 'KP_Up'), ('Down', 'KP_Down')) if self.horizontal
                                else (('Right', 'KP_Right'), ('Left', 'KP_Left')))
        if key in open_keys:
            self._open_level()  # without variants: do nothing (do not close the popup by accident)
            return True
        if key in back_keys or (key == 'Escape' and self._stack):
            if self._stack:
                self._close_level()
                return True
            return True if self.horizontal else None
        return None

    def has_more(self, e):
        """Can e be expanded further with →? (for the › marker)"""
        if self._level == 'main':
            return e in self.index.forms or e in self.index.variants
        if self._level == 'forms':
            return e in self.index.variants
        return False

    def _open_level(self):
        """Main list -> forms (woman/man/…) -> skin tones, depending on what exists."""
        e = self.cands[self.sel][0]
        if self._level == 'main' and e in self.index.forms:
            level, cands = 'forms', [(f, self._form_label(label)) for f, label in self.index.forms[e]]
        elif self._level in ('main', 'forms') and e in self.index.variants:
            level, cands = 'tones', [(v, self.translate(tone_name(v)))
                                     for v in [e] + self.index.variants[e]]
        else:
            return
        if self._level == 'main':
            self.variant_base = self.index.root_of.get(e, e)
        self._stack.append((self.cands, self.sel, self._level))
        self._level, self.cands = level, cands
        # preselect the last chosen combination (form or exact skin tone)
        pref = self.variant_pref.get(self.variant_base)
        want = pref if level == 'tones' else (_plain(pref) if pref else None)
        self.sel = next((k for k, (v, _) in enumerate(cands)
                         if (v if level == 'tones' else _plain(v)) == want), 0)
        self._render()

    def _form_label(self, label):
        """'woman, red hair' -> translated part by part (emojidb.form_groups joins them)."""
        return ', '.join(self.translate(part) for part in label.split(', '))

    def _close_level(self):
        self.cands, self.sel, self._level = self._stack.pop()
        if self._level == 'main':
            self.variant_base = None
        self._render()

    def _clear_variants(self):
        self.variant_base = None
        self._level = 'main'
        self._stack = []

    # -- internal: popup for an already written word ------------------------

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
        # Typing on or deleting in the word: the key goes to the app. We track the
        # word ourselves in case the app does not report the new text (in time).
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
        n = len(self.reopened) + 1  # including ":"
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

    # -- internal ----------------------------------------------------------

    def _nav_step(self, key):
        """Moves the selection: ↑/↓ in the list, ←/→ in the horizontal bar."""
        prev_keys, next_keys = ((('Left', 'KP_Left'), ('Right', 'KP_Right')) if self.horizontal
                                else (('Up', 'KP_Up'), ('Down', 'KP_Down')))
        if key in prev_keys:
            return -1
        if key in next_keys:
            return 1
        return 0

    def scroll(self, step):
        """Mouse wheel over the candidate popup: previous/next, whatever the layout."""
        if self.cands and step:
            self._move(step)

    def jump(self, amount):
        """The popup's page buttons: move the selection by `amount`, stopping at the ends."""
        if self.cands and amount:
            self.sel = max(0, min(len(self.cands) - 1, self.sel + amount))
            self._render()

    def _move(self, step):
        self.sel = (self.sel + step) % len(self.cands)
        self._render()

    def _hint(self):
        """Hint line only in the variant view ("← back")."""
        if not self.show_hint or self.variant_base is None:
            return None  # in the main list › marks the emoji with variants
        return self.translate(N_('↓ back') if self.horizontal else N_('← back'))

    def _pass(self, ch, backspace=False):
        """The key goes to the app: update our picture of the text before the cursor."""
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
        if ch and ch.isdigit() and self.last_conv and self.last_conv[1] == '<3':
            # "<30 min": the digit shows the "<3" was a comparison, put it back
            self._revert_conversion()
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
            if self.no_convert:                     # end of word after an undo: leave it alone
                self.no_convert = False
            elif self.emoticons:
                converted = self._convert_emoticon_before_cursor(ch)
                if converted is not None:
                    return converted
        if ch:
            self._pass(ch)
        elif key == 'BackSpace':
            self._pass(None, backspace=True)
        else:  # arrow keys, Home ...: text before the cursor unknown until the next report
            self.prev = self.tail = None
            self.armed = key in CURSOR_KEYS
            self.last_conv = None
            self.no_convert = False
        return False

    def _immediate_emoticon(self, ch):
        """Replace emoticons that do not end in a letter (<3 :) ;) :/ …) right at the
        last character - so <3<3<3 works too. Those ending in a letter (:D :P xD) only
        at the end of the word, otherwise :Data could not be typed."""
        if self.tail is None:
            return False
        text = self.tail + ch
        for emo in _EMOTICONS_LONGEST_FIRST:
            if emo[-1].isalpha() or not text.endswith(emo):
                continue
            pre = text[:-len(emo)]
            n = len(emo) - 1                        # this many characters are already in the app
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
        """Backspace right after a replacement: ❤️ becomes <3 again."""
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
        """Is there an emoticon right before the cursor (at the start of a word)? Then
        replace it. Only if the app reports the text around the cursor - otherwise the
        deleting would be guesswork. Returns True/False like process(), None = nothing done."""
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
                return bool(ch)  # space/punctuation consumed, Enter goes through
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
