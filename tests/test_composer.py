# SPDX-License-Identifier: GPL-2.0-or-later
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'extension', 'engine'))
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

    def show(self, p, c, cur, hint=None):
        self.preedit, self.cands, self.cursor, self.hint = p, c, cur, hint

    def hide(self):
        self.preedit, self.cands = '', []


class T(unittest.TestCase):
    def setUp(self):
        self.ui = FakeUI()
        self.c = Composer(EmojiIndex(DATA), self.ui)

    def type(self, text):
        """Types text; characters not consumed end up in the output, as in an app."""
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
        self.key('Down')  # only 1 match -> wrap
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
        self.key('BackSpace')  # deletes the colon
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
        self.assertTrue(c.process(None, 'Left', False))   # wrap to the end
        self.assertEqual(self.ui.cursor, 2)
        self.assertTrue(c.active)

    def test_vertical_left_right_move_cursor(self):
        self.type(':jo')
        self.assertFalse(self.key('Left'))   # the key goes to the app
        self.assertFalse(self.c.active)
        self.assertEqual(self.ui.out, ':jo')

    def test_system_keys_keep_popup(self):
        self.type(':jo')
        for k in ('Print', 'XF86AudioRaiseVolume'):
            self.assertFalse(self.key(k))
        self.assertTrue(self.c.active)
        self.assertEqual(self.ui.cands[0][0], '😂')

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
        # written out exactly, the exact match still wins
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


class FakeApp:
    """Simulated app with a text buffer: keys not consumed act on the text, then the
    text around the cursor is reported (like IBus surrounding text)."""

    def __init__(self, ix, surrounding=True):
        self.text, self.cur = '', 0
        self.preedit, self.cands, self.cursor = None, [], 0
        self.surrounding = surrounding
        self.c = Composer(ix, self)

    # UI interface
    def commit(self, t):
        self.text = self.text[:self.cur] + t + self.text[self.cur:]
        self.cur += len(t)

    def delete_before(self, n):
        assert n <= self.cur, 'would delete more than there is before the cursor'
        self.text = self.text[:self.cur - n] + self.text[self.cur:]
        self.cur -= n

    def show(self, p, c, cur, hint=None):
        self.preedit, self.cands, self.cursor, self.hint = p, c, cur, hint

    def hide(self):
        self.preedit, self.cands = None, []

    # typing
    def _report(self):
        if self.surrounding:
            self.c.on_surrounding(self.text[:self.cur], self.text[self.cur:])

    def key(self, name, ch=None):
        if not self.c.process(ch, name, False):
            if ch:
                self.commit(ch)
            elif name == 'BackSpace' and self.cur:
                self.delete_before(1)
            elif name == 'Left':
                self.cur = max(0, self.cur - 1)
            elif name == 'Right':
                self.cur = min(len(self.text), self.cur + 1)
            elif name == 'End':
                self.cur = len(self.text)
        self._report()

    def type(self, s):
        for ch in s:
            self.key(ch, ch)

    def click(self, pos):
        self.c.reset()
        self.cur = pos
        self._report()

    @property
    def popup(self):
        return [e for e, _ in self.cands]


REOPEN_DATA = [['😂', ['joy'], []], ['😓', ['sweat'], []], ['😅', ['sweat_smile'], []],
               ['🔥', ['fire'], []]]


class ReopenTest(unittest.TestCase):
    def app(self, **kw):
        return FakeApp(EmojiIndex(REOPEN_DATA), **kw)

    def test_backspace_into_word_reopens_and_replaces(self):
        a = self.app()
        a.type('hi :jo ')
        self.assertEqual((a.text, a.popup), ('hi :jo ', []))
        a.key('BackSpace')
        self.assertEqual(a.popup, ['😂'])
        self.assertIsNone(a.preedit)          # the text is already there, no preedit
        a.key('Return')
        self.assertEqual(a.text, 'hi 😂')
        self.assertEqual(a.popup, [])

    def test_click_does_not_reopen(self):
        a = self.app()
        a.type(':fi x')
        a.click(3)                           # behind ":fi" - a click is no typing
        self.assertEqual(a.popup, [])

    def test_opening_file_with_word_at_cursor_does_not_open(self):
        a = self.app()
        a.c.reset()                          # focus on a new document
        a.text, a.cur = 'Daumen :thu und so', 11
        a._report()
        self.assertEqual(a.popup, [])
        a.key('End')
        self.assertEqual(a.popup, [])        # cursor at the end, not at a :word

    def test_arrow_back_to_word_end_reopens(self):
        a = self.app()
        a.type(':fi x')
        a.key('Left')                        # ":fi |x" -> no :word right before
        self.assertEqual(a.popup, [])
        a.key('Left')                        # ":fi| x"
        self.assertEqual(a.popup, ['🔥'])
        a.key('Tab')
        self.assertEqual(a.text, '🔥 x')

    def test_typing_after_arrow_disarms(self):
        a = self.app()
        a.type('ab')
        a.key('Left')
        a.type(':')                          # ":" in the middle of a word -> no popup
        self.assertEqual(a.popup, [])

    def test_cursor_inside_word_does_not_reopen(self):
        a = self.app()
        a.type(':joy ')
        a.key('Left')
        a.key('Left')                        # ":jo|y"
        self.assertEqual(a.popup, [])

    def test_typing_on_in_reopened_word(self):
        a = self.app()
        a.type(':swe ')
        a.key('BackSpace')
        self.assertEqual(a.popup, ['😓', '😅'])
        a.type('at_')                        # the text goes to the app, the list follows
        self.assertEqual(a.popup[0], '😅')   # (😓 only as a typo match behind it)
        a.key('Return')
        self.assertEqual(a.text, '😅')

    def test_reopened_closing_colon(self):
        a = self.app()
        a.type(':joy ')
        a.key('BackSpace')
        a.type(':')
        self.assertEqual(a.text, '😂')

    def test_esc_keeps_closed_until_word_ends(self):
        a = self.app()
        a.type(':jo')
        a.key('Escape')
        self.assertEqual((a.text, a.popup), (':jo', []))
        a.type('y')                          # same word -> stays closed
        self.assertEqual((a.text, a.popup), (':joy', []))
        a.key('BackSpace')
        self.assertEqual(a.popup, [])
        a.type(' ')                          # word left
        a.key('BackSpace')                   # back in -> may open again
        self.assertEqual(a.popup, ['😂'])

    def test_esc_in_reopened_popup(self):
        a = self.app()
        a.type(':jo ')
        a.key('BackSpace')
        a.key('Escape')
        self.assertEqual(a.popup, [])
        a.type('y')
        self.assertEqual(a.popup, [])

    def test_horizontal_arrows_in_reopened_popup(self):
        a = self.app()
        a.c.horizontal = True
        a.type(':swe ')
        a.key('BackSpace')
        a.key('Right')
        self.assertEqual(a.cursor, 1)
        self.assertEqual(a.text, ':swe')     # cursor in the app not moved
        a.key('Return')
        self.assertEqual(a.text, '😅')

    def test_no_reopen_after_word_or_url(self):
        a = self.app()
        a.type('Hinweis:jo http://fire ')
        a.key('BackSpace')
        self.assertEqual(a.popup, [])

    def test_normal_typing_unaffected(self):
        a = self.app()
        a.type('hallo :fire: und :jo')
        a.key('Return')
        self.assertEqual(a.text, 'hallo 🔥 und 😂')

    def test_without_surrounding_text_no_reopen(self):
        a = self.app(surrounding=False)
        a.type(':jo ')
        a.key('BackSpace')
        self.assertEqual(a.popup, [])
        self.assertEqual(a.text, ':jo')


VAR_DATA = [['👍', ['thumbsup'], [], ['👍🏻', '👍🏼', '👍🏽', '👍🏾', '👍🏿']],
            ['👎', ['thumbsdown'], [], ['👎🏻', '👎🏼', '👎🏽', '👎🏾', '👎🏿']],
            ['⚡', ['zap'], []]]


class VariantTest(unittest.TestCase):
    def app(self, horizontal=False):
        a = FakeApp(EmojiIndex(VAR_DATA))
        a.c.horizontal = horizontal
        a.c.fuzzy = False
        return a

    def test_default_is_neutral_without_hint(self):
        a = self.app()
        a.type(':thu')
        self.assertEqual(a.popup[:2], ['👍', '👎'])
        self.assertIsNone(a.hint)                       # › in the list is enough

    def test_right_opens_variants_enter_picks(self):
        a = self.app()
        a.type(':thu')
        a.key('Right')
        self.assertEqual(a.popup, ['👍', '👍🏻', '👍🏼', '👍🏽', '👍🏾', '👍🏿'])
        self.assertEqual(a.hint, '← back')
        self.assertEqual([c for _, c in a.cands][3], 'medium')
        a.key('Down'); a.key('Down'); a.key('Down')
        a.key('Return')
        self.assertEqual(a.text, '👍🏽')
        self.assertIn('👍', a.c.usage.scores())          # the neutral one is learned
        self.assertNotIn('👍🏽', a.c.usage.scores())

    def test_left_goes_back_keeps_selection(self):
        a = self.app()
        a.type(':thu')
        a.key('Down')                                   # 👎 selected
        a.key('Right')
        self.assertEqual(a.popup[0], '👎')
        a.key('Left')
        self.assertEqual(a.popup[:2], ['👍', '👎'])
        self.assertEqual(a.cursor, 1)
        self.assertTrue(a.c.active)

    def test_esc_in_variants_goes_back(self):
        a = self.app()
        a.type(':thu')
        a.key('Right')
        a.key('Escape')
        self.assertEqual(a.popup[:2], ['👍', '👎'])
        self.assertTrue(a.c.active)

    def test_last_variant_preselected(self):
        a = self.app()
        a.type(':thu')
        a.key('Right'); a.key('Up')                     # wrap to the end: 👍🏿
        a.key('Return')
        a.type(' :thu')
        self.assertEqual(a.popup[0], '👍')              # the main list stays neutral
        a.key('Right')
        self.assertEqual(a.popup[a.cursor], '👍🏿')

    def test_right_without_variants_does_nothing(self):
        a = self.app()
        a.type(':zap')
        self.assertEqual(a.popup, ['⚡'])
        self.assertTrue(a.c.process(None, 'Right', False))
        self.assertTrue(a.c.active)
        self.assertEqual(a.popup, ['⚡'])

    def test_hint_only_in_variant_view(self):
        a = self.app()
        a.type(':thu')
        for _ in range(3):
            self.assertIsNone(a.hint)
            a.key('Down')
        a.key('Up'); a.key('Up'); a.key('Up')
        a.key('Right')
        self.assertEqual(a.hint, '← back')
        a.c.show_hint = False
        a.key('Down')
        self.assertIsNone(a.hint)

    def test_horizontal_up_down(self):
        a = self.app(horizontal=True)
        a.type(':thu')
        self.assertIsNone(a.hint)
        a.key('Up')
        self.assertEqual(a.hint, '↓ back')
        a.key('Right'); a.key('Right')                  # in the bar: ←/→ select
        a.key('Return')
        self.assertEqual(a.text, '👍🏼')

    def test_typing_leaves_variants(self):
        a = self.app()
        a.type(':thu')
        a.key('Right')
        a.type('mbsd')
        self.assertEqual(a.popup, ['👎'])

    def test_variants_in_reopened_popup(self):
        a = self.app()
        a.type(':thu ')
        a.key('BackSpace')
        a.key('Right'); a.key('Down')
        a.key('Return')
        self.assertEqual(a.text, '👍🏻')


class PrivateTest(unittest.TestCase):
    def test_private_field_learns_nothing(self):
        a = FakeApp(EmojiIndex(VAR_DATA))
        a.c.learn = False
        a.type(':thu')
        a.key('Right'); a.key('Down')
        a.key('Return')
        self.assertEqual(a.text, '👍🏻')               # works ...
        self.assertEqual(a.c.usage.scores(), {})        # ... but remembers nothing
        self.assertEqual(a.c.variant_pref, {})


TONES5 = ['\U0001F3FB', '\U0001F3FC', '\U0001F3FD', '\U0001F3FE', '\U0001F3FF']
RUN, RUN_W, RUN_M = '🏃', '🏃\u200d♀️', '🏃\u200d♂️'
FORM_DATA = [
    [RUN, ['runner'], [], [RUN + t for t in TONES5],
     [[RUN, 'person'], [RUN_W, 'woman'], [RUN_M, 'man']]],
    [RUN_W, ['woman_running'], [], ['🏃' + t + '\u200d♀️' for t in TONES5]],
    [RUN_M, ['man_running'], [], ['🏃' + t + '\u200d♂️' for t in TONES5]],
    ['🍙', ['rice_ball'], []],
]


class FormTest(unittest.TestCase):
    def app(self):
        a = FakeApp(EmojiIndex(FORM_DATA))
        a.c.fuzzy = False
        return a

    def test_main_list_shows_only_root(self):
        a = self.app()
        a.type(':run')
        self.assertEqual(a.popup, [RUN])
        self.assertTrue(a.c.has_more(RUN))

    def test_visible_texts_are_translated(self):
        german = {'person': 'Person', 'woman': 'Frau', 'man': 'Mann', 'medium': 'mittel',
                  'red hair': 'rote Haare', '← back': '← zurück'}
        a = self.app()
        a.c.translate = lambda s: german.get(s, s)
        a.type(':run')
        a.key('Right')
        self.assertEqual([c for _, c in a.cands], ['Person', 'Frau', 'Mann'])
        self.assertEqual(a.hint, '← zurück')
        self.assertEqual(a.c._form_label('woman, red hair'), 'Frau, rote Haare')

    def test_form_found_directly_by_name(self):
        a = self.app()
        a.type(':woman_r')
        self.assertEqual(a.popup, [RUN_W])

    def test_two_levels_and_back(self):
        a = self.app()
        a.type(':run')
        a.key('Right')                                   # level 1: forms
        self.assertEqual(a.popup, [RUN, RUN_W, RUN_M])
        self.assertEqual([c for _, c in a.cands], ['person', 'woman', 'man'])
        self.assertEqual(a.hint, '← back')
        a.key('Down')                                    # woman
        self.assertTrue(a.c.has_more(RUN_W))
        a.key('Right')                                   # level 2: skin tones of the woman
        self.assertEqual(a.popup[0], RUN_W)
        self.assertEqual(len(a.popup), 6)
        self.assertFalse(a.c.has_more(a.popup[1]))
        a.key('Left')                                    # back to the forms, woman selected
        self.assertEqual(a.popup[a.cursor], RUN_W)
        a.key('Left')                                    # back to the list
        self.assertEqual(a.popup, [RUN])
        self.assertIsNone(a.hint)

    def test_pick_form_tone_learns_root_and_preselects(self):
        a = self.app()
        a.type(':run')
        a.key('Right'); a.key('Down'); a.key('Right')
        a.key('Down'); a.key('Down'); a.key('Down')      # medium
        a.key('Return')
        self.assertEqual(a.text, '🏃\U0001F3FD\u200d♀️')
        self.assertEqual(list(a.c.usage.scores()), [RUN])
        a.type(' :run')
        a.key('Right')
        self.assertEqual(a.popup[a.cursor], RUN_W)       # form preselected
        a.key('Right')
        self.assertEqual(a.popup[a.cursor], '🏃\U0001F3FD\u200d♀️')  # skin tone too

    def test_pick_form_without_tone(self):
        a = self.app()
        a.type(':run')
        a.key('Right'); a.key('Up')                      # wrap: man
        a.key('Return')
        self.assertEqual(a.text, RUN_M)

    def test_no_forms_right_is_noop(self):
        a = self.app()
        a.type(':rice')
        self.assertTrue(a.c.process(None, 'Right', False))
        self.assertEqual(a.popup, ['🍙'])


class EmoticonTest(unittest.TestCase):
    def app(self, surrounding=True):
        a = FakeApp(EmojiIndex(REOPEN_DATA), surrounding=surrounding)
        a.c.emoticons = True
        return a

    def test_off_by_default(self):
        a = FakeApp(EmojiIndex(REOPEN_DATA))
        a.type('cool :) ')
        self.assertEqual(a.text, 'cool :) ')

    def test_basic(self):
        a = self.app()
        a.type('cool :) und ;-) und <3 xD ')
        self.assertEqual(a.text, 'cool 🙂 und 😉 und ❤️ 😆 ')

    def test_letters_via_compose(self):
        a = self.app()
        a.type(':D :-P :o!')
        self.assertEqual(a.text, '😄 😛 😮!')

    def test_enter_converts_and_passes(self):
        a = self.app()
        a.type('ok :)')
        self.assertFalse(a.c.process(None, 'Return', False))
        self.assertEqual(a.text, 'ok 🙂')

    def test_immediate_hearts(self):
        a = self.app()
        a.type('<3<3<3')
        self.assertEqual(a.text, '❤️❤️❤️')

    def test_immediate_without_space(self):
        a = self.app()
        a.type('ok ;)')
        self.assertEqual(a.text, 'ok 😉')
        a.type(':)')
        self.assertEqual(a.text, 'ok 😉🙂')

    def test_backspace_reverts(self):
        a = self.app()
        a.type('ich <3')
        a.key('BackSpace')
        self.assertEqual(a.text, 'ich <3')
        a.type('0 Leute')                               # actually meant "<30"
        self.assertEqual(a.text, 'ich <30 Leute')

    def test_digit_after_heart_puts_it_back(self):
        a = self.app()
        a.type('ab <30 min')                            # a comparison, not a heart
        self.assertEqual(a.text, 'ab <30 min')

    def test_after_revert_next_heart_converts(self):
        a = self.app()
        a.type('<3')
        a.key('BackSpace')
        self.assertEqual(a.text, '<3')
        a.type('<3')                                    # right behind it
        self.assertEqual(a.text, '<3❤️')
        a.type(' <3')                                   # and with a space
        self.assertEqual(a.text, '<3❤️ ❤️')

    def test_raw_emoticon_after_letter_does_not_enable_next(self):
        a = self.app()
        a.type('x<3<3')                                 # x<3 stayed raw -> the second one too
        self.assertEqual(a.text, 'x<3<3')
        a = self.app()
        a.type('x<3:) ')
        self.assertEqual(a.text, 'x<3:) ')

    def test_words_ending_like_emoticon_are_no_boundary(self):
        for word in ('0xD', 'boxD', 'C:o'):
            a = self.app()
            a.type(word + '<3')
            self.assertEqual(a.text, word + '<3', word)

    def test_revert_then_immediate_then_word_end(self):
        a = self.app()
        a.type('<3')
        a.key('BackSpace')
        a.type('<3xD ')
        self.assertEqual(a.text, '<3❤️😆 ')

    def test_backspace_reverts_compose_smiley(self):
        a = self.app()
        a.type('na :)')
        self.assertEqual(a.text, 'na 🙂')
        a.key('BackSpace')
        self.assertEqual(a.text, 'na :)')
        a.key('BackSpace')                              # a second Backspace deletes normally
        self.assertEqual(a.text, 'na :')

    def test_letter_emoticon_revert_not_reconverted(self):
        a = self.app()
        a.type(':D ')
        self.assertEqual(a.text, '😄 ')
        a.key('BackSpace'); a.key('BackSpace')          # space gone, then undo
        self.assertEqual(a.text, ':D')
        a.type(' ')
        self.assertEqual(a.text, ':D ')                 # do not replace again right away

    def test_letter_emoticons_wait_for_word_end(self):
        a = self.app()
        a.type(':Daten')
        self.assertTrue(a.c.active)                     # still a normal :-input
        a.key('Escape')
        self.assertEqual(a.text, ':Daten')

    def test_only_at_word_start(self):
        a = self.app()
        a.type('abc:) x<3 ')
        self.assertEqual(a.text, 'abc:) x<3 ')

    def test_not_after_escape(self):
        a = self.app()
        a.type(':D')
        a.key('Escape')
        self.assertEqual(a.text, ':D')

    def test_no_conversion_without_surrounding(self):
        a = self.app(surrounding=False)
        a.type('hi ;) ')
        self.assertEqual(a.text, 'hi ;) ')
        a.type(':D ')                                   # runs in the preedit: works this way too
        self.assertEqual(a.text, 'hi ;) 😄 ')

    def test_names_still_work(self):
        a = self.app()
        a.type(':joy: :fi')
        a.key('Return')
        self.assertEqual(a.text, '😂 🔥')


class CustomCodesTest(unittest.TestCase):
    def test_custom_first_and_exact(self):
        ix = EmojiIndex([['¯\\_(ツ)_/¯', ['shrug'], []], ['👌', ['ok'], []]] + REOPEN_DATA
                        + [['🤷', ['shrug'], []]])
        self.assertEqual(ix.search('shr')[0][0], '¯\\_(ツ)_/¯')
        self.assertEqual(ix.exact('shrug'), '¯\\_(ツ)_/¯')


class FuzzyTest(unittest.TestCase):
    def test_one_edit(self):
        from composer import fuzzy_prefix
        self.assertTrue(fuzzy_prefix('smiel', 'smile'))     # swapped
        self.assertTrue(fuzzy_prefix('thmbs', 'thumbsup'))  # missing
        self.assertTrue(fuzzy_prefix('fiire', 'fire'))      # extra
        self.assertTrue(fuzzy_prefix('hexr', 'heart'))      # replaced
        self.assertFalse(fuzzy_prefix('herz', 'heart'))     # two mistakes are too many
        self.assertFalse(fuzzy_prefix('xyzw', 'heart'))

    def test_fuzzy_ranks_last_and_can_be_off(self):
        ix = EmojiIndex(DATA)
        self.assertEqual(ix.search('smiel')[0][0], '😄')
        self.assertEqual(ix.search('smiel', fuzzy=False), [])
        self.assertEqual(ix.search('smi')[0][0], '😄')       # under 4 characters no fuzzy needed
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
        t[0] += 14 * 86400  # one half-life later
        self.assertAlmostEqual(u.scores()['😅'], 1.0)
        u.record('😅')
        self.assertAlmostEqual(u.scores()['😅'], 2.0)

    def test_old_format(self):
        u = Usage({'👍': 3, 'kaputt': 'x', '🔥': [2, 0]}, now=lambda: 0.0)
        self.assertEqual(u.scores(), {'👍': 3.0, '🔥': 2.0})


class RealDataTest(unittest.TestCase):
    """With the real emoji data (skipped if the IBus dictionaries are missing)."""

    @classmethod
    def setUpClass(cls):
        try:
            import emojidb
            cls.ix = EmojiIndex(emojidb.build(['en', 'de']))
        except Exception as err:  # pragma: no cover
            raise unittest.SkipTest(f'no emoji data: {err}')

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
        self.assertLess((time.perf_counter() - t) / 5, 0.03)  # < 30 ms per key press


if __name__ == '__main__':
    unittest.main()
