// SPDX-License-Identifier: GPL-2.0-or-later
//
// Texts shown by the IBus engine (engine/*.py) and by setup-engine.sh.
//
// tools/i18n.py reads only JavaScript, so these strings are listed here to reach
// po/*.pot. The engine (Python gettext) and setup-engine.sh (gettext(1)) translate
// them at run time from the same compiled catalog, in the language chosen in the
// preferences. tests/core.test.mjs checks that this list matches the strings marked
// in those files: N_ and _ calls in Python, t and say calls in the script.

import {N_} from './i18n.js';

export const ENGINE_TEXTS = Object.freeze([
    // Translators: hint above the variants of an emoji; the arrow is the key that goes back
    N_('← back'),
    // Translators: hint above the variants of an emoji in the horizontal bar
    N_('↓ back'),
    // Translators: skin tone of an emoji variant
    N_('neutral'),
    // Translators: skin tone of an emoji variant
    N_('light'),
    // Translators: skin tone of an emoji variant
    N_('medium-light'),
    // Translators: skin tone of an emoji variant
    N_('medium'),
    // Translators: skin tone of an emoji variant
    N_('medium-dark'),
    // Translators: skin tone of an emoji variant
    N_('dark'),
    // Translators: form of an emoji variant (gender-neutral)
    N_('person'),
    // Translators: form of an emoji variant
    N_('woman'),
    // Translators: form of an emoji variant
    N_('man'),
    // Translators: form of an emoji variant
    N_('red hair'),
    // Translators: form of an emoji variant
    N_('curly hair'),
    // Translators: form of an emoji variant
    N_('white hair'),
    // Translators: form of an emoji variant
    N_('bald'),
    // Translators: form of an emoji variant (e.g. a runner looking to the right)
    N_('facing right'),
    // Translators: description of the input source in the IBus component
    N_('Type :name for emoji'),
    N_('Removing %s (needs root)'),
    N_('%s is missing. Run setup-engine.sh from the installed extension.'),
    N_('IBus component unchanged (layout: %s)'),
    N_('Writing %s (needs root, layout: %s)'),
    N_('Taking over the languages from the old config.json: %s'),
    N_('Restarting IBus (reloads the engine)'),
    N_('Adding Emoji Everywhere as the first input source'),
    N_('Done. Choose the input source 🙂 in the top bar (or switch with Super+Space) and type e.g. :thu'),
    N_('The engine runs right away. On Wayland, GNOME loads the Shell extension (Quick Settings, exceptions per app) after you log out and back in. If it is not active then:'),
    N_('Preferences:'),
    N_('Note: ibus-typing-booster is still an input source.'),
    N_('Remove it in Settings → Keyboard → Input Sources.'),
]);
