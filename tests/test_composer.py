# SPDX-License-Identifier: GPL-2.0-or-later
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from composer import Composer, EmojiIndex, Usage  # noqa: E402

DATA = [
    ['😂', ['joy', 'face_with_tears_of_joy'], ['laugh', 'lol']],
    ['😄', ['smile', 'grinning_face_with_smiling_eyes'], ['happy']],
    ['👍', ['thumbsup', '+1', 'thumbs_up', 'daumen_hoch'], ['like']],
    ['🔥', ['fire', 'feuer'], ['lit']],
]


class FakeUI:
    def __init__(self):
        self.out = ''
        self.preedit = ''
        self.cands = []
        self.cursor = 0

    def commit(self, t):
        self.out += t

    def show(self, p, c, cur):
        self.preedit, self.cands, self.cursor = p, c, cur

    def hide(self):
        self.preedit, self.cands = '', []


class T(unittest.TestCase):
    def setUp(self):
        self.ui = FakeUI()
        self.c = Composer(EmojiIndex(DATA), self.ui)

    def type(self, text):
        """Tippt Text; nicht verschluckte Zeichen landen wie in einer App im Output."""
        for ch in text:
            if not self.c.process(ch, ch, False):
                self.ui.out += ch

    def key(self, name):
        handled = self.c.process(None, name, False)
        if not handled and name == 'Return':
            self.ui.out += '\n'
        return handled

    def test_popup_after_two_chars(self):
        self.type(':j')
        self.assertEqual(self.ui.preedit, ':j')
        self.assertEqual(self.ui.cands, [])
        self.type('o')
        self.assertEqual(self.ui.cands[0][0], '😂')

    def test_enter_picks(self):
        self.type('hi :jo')
        self.assertTrue(self.key('Return'))
        self.assertEqual(self.ui.out, 'hi 😂')

    def test_arrows_and_tab(self):
        self.type(':f')
        self.type('i')
        self.key('Down')  # nur 1 Treffer -> wrap
        self.key('Tab')
        self.assertEqual(self.ui.out, '🔥')

    def test_closing_colon(self):
        self.type('a :thumbsup: b')
        self.assertEqual(self.ui.out, 'a 👍 b')

    def test_german(self):
        self.type(':feuer:')
        self.assertEqual(self.ui.out, '🔥')

    def test_no_trigger_after_word_or_digit(self):
        self.type('12:30 http://x Hinweis:jo')
        self.assertEqual(self.ui.out, '12:30 http://x Hinweis:jo')

    def test_escape_keeps_text(self):
        self.type(':jo')
        self.assertTrue(self.key('Escape'))
        self.assertEqual(self.ui.out, ':jo')
        self.assertFalse(self.c.active)

    def test_space_aborts(self):
        self.type(':jo nein')
        self.assertEqual(self.ui.out, ':jo nein')

    def test_smiley_untouched(self):
        self.type('cool :) :D :-(')
        self.assertEqual(self.ui.out, 'cool :) :D :-(')

    def test_backspace(self):
        self.type(':jo')
        self.key('BackSpace')
        self.key('BackSpace')
        self.assertTrue(self.c.active)
        self.key('BackSpace')  # löscht den Doppelpunkt
        self.assertFalse(self.c.active)
        self.assertEqual(self.ui.out, '')

    def test_enter_without_popup_passes(self):
        self.type(':x')
        self.assertFalse(self.key('Return'))
        self.assertEqual(self.ui.out, ':x\n')

    def test_usage_ranking(self):
        ix = EmojiIndex([['❤️', ['heart'], []], ['♥️', ['hearts'], []]])
        self.assertEqual(ix.search('hea')[0][0], '❤️')
        self.assertEqual(ix.search('hea', {'♥️': 3})[0][0], '♥️')

    def test_horizontal_left_right_navigate(self):
        ix = EmojiIndex([['😓', ['sweat'], []], ['😅', ['sweat_smile'], []], ['💦', ['sweat_drops'], []]])
        c = Composer(ix, self.ui)
        c.horizontal = True
        for ch in ':swe':
            c.process(ch, ch, False)
        self.assertTrue(c.process(None, 'Right', False))
        self.assertEqual(self.ui.cursor, 1)
        self.assertTrue(c.process(None, 'Left', False))
        self.assertEqual(self.ui.cursor, 0)
        self.assertTrue(c.process(None, 'Left', False))   # wrap ans Ende
        self.assertEqual(self.ui.cursor, 2)
        self.assertTrue(c.active)

    def test_vertical_left_right_move_cursor(self):
        self.type(':jo')
        self.assertFalse(self.key('Left'))   # Taste geht an die App
        self.assertFalse(self.c.active)
        self.assertEqual(self.ui.out, ':jo')

    def test_double_colon(self):
        self.type('::jo')
        self.key('Return')
        self.assertEqual(self.ui.out, ':😂')

    def test_min_query_setting(self):
        self.c.min_query = 1
        self.type(':j')
        self.assertEqual(self.ui.cands[0][0], '😂')

    def test_learned_beats_better_tier(self):
        ix = EmojiIndex([['😓', ['sweat'], []], ['😅', ['sweat_smile'], []]])
        self.assertEqual(ix.search('swe')[0][0], '😓')
        self.assertEqual(ix.search('swe', {'😅': 2})[0][0], '😅')
        # exakt ausgeschrieben gewinnt trotzdem der exakte Treffer
        self.assertEqual(ix.search('sweat', {'😅': 2})[0][0], '😓')

    def test_picking_teaches(self):
        ix = EmojiIndex([['😓', ['sweat'], []], ['😅', ['sweat_smile'], []]])
        c = Composer(ix, self.ui)
        self.type_into(c, ':sweat_smile:')
        self.type_into(c, ' :swe')
        self.assertEqual(self.ui.cands[0][0], '😅')

    def type_into(self, c, text):
        for ch in text:
            if not c.process(ch, ch, False):
                self.ui.out += ch


class FuzzyTest(unittest.TestCase):
    def test_one_edit(self):
        from composer import fuzzy_prefix
        self.assertTrue(fuzzy_prefix('smiel', 'smile'))     # vertauscht
        self.assertTrue(fuzzy_prefix('thmbs', 'thumbsup'))  # fehlt
        self.assertTrue(fuzzy_prefix('fiire', 'fire'))      # zu viel
        self.assertTrue(fuzzy_prefix('hexr', 'heart'))      # ersetzt
        self.assertFalse(fuzzy_prefix('herz', 'heart'))     # zwei Fehler sind zu viel
        self.assertFalse(fuzzy_prefix('xyzw', 'heart'))

    def test_fuzzy_ranks_last_and_can_be_off(self):
        ix = EmojiIndex(DATA)
        self.assertEqual(ix.search('smiel')[0][0], '😄')
        self.assertEqual(ix.search('smiel', fuzzy=False), [])
        self.assertEqual(ix.search('smi')[0][0], '😄')       # unter 4 Zeichen kein Fuzzy nötig
        self.assertEqual(ix.search('fir', fuzzy=True)[0][0], '🔥')


class UsageTest(unittest.TestCase):
    def test_set_weight(self):
        u = Usage(now=lambda: 0.0)
        u.set('🔥', 5)
        self.assertEqual(u.scores(), {'🔥': 5.0})
        u.set('🔥', 0)
        self.assertEqual(u.scores(), {})

    def test_decay(self):
        t = [1000.0]
        u = Usage(now=lambda: t[0])
        u.record('😅')
        u.record('😅')
        self.assertAlmostEqual(u.scores()['😅'], 2.0)
        t[0] += 14 * 86400  # eine Halbwertszeit später
        self.assertAlmostEqual(u.scores()['😅'], 1.0)
        u.record('😅')
        self.assertAlmostEqual(u.scores()['😅'], 2.0)

    def test_old_format(self):
        u = Usage({'👍': 3, 'kaputt': 'x', '🔥': [2, 0]}, now=lambda: 0.0)
        self.assertEqual(u.scores(), {'👍': 3.0, '🔥': 2.0})


class RealDataTest(unittest.TestCase):
    """Mit den echten Emoji-Daten (übersprungen, wenn IBus-Wörterbücher fehlen)."""

    @classmethod
    def setUpClass(cls):
        try:
            import emojidb
            cls.ix = EmojiIndex(emojidb.build(['en', 'de']))
        except Exception as err:  # pragma: no cover
            raise unittest.SkipTest(f'keine Emoji-Daten: {err}')

    def test_sweat_smile_example(self):
        self.assertEqual(self.ix.search('swe')[0][0], '😓')
        self.assertEqual(self.ix.search('swe', {'😅': 1})[0][0], '😅')

    def test_typos(self):
        self.assertEqual(self.ix.search('smiel')[0][0], '😄')
        self.assertEqual(self.ix.search('thubms')[0][0], '👍')
        self.assertIn('🔥', [e for e, _ in self.ix.search('feuar')[:3]])

    def test_fast_enough(self):
        import time
        t = time.perf_counter()
        for q in ('smiel', 'thubms', 'xyzq', 'herz', 'sweat'):
            self.ix.search(q)
        self.assertLess((time.perf_counter() - t) / 5, 0.03)  # < 30 ms pro Tastendruck


if __name__ == '__main__':
    unittest.main()
