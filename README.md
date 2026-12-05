<img src="docs/logo.svg" alt="" width="96" align="right">

# Emoji Everywhere 🙂

Type `:name` and a popup with matching emoji opens at the cursor, like in Discord or WhatsApp.
It works in every app that uses IBus (GNOME on Wayland).

## Features

| Key | Effect |
|---|---|
| `:` + 2 characters | suggestions appear |
| ↑ / ↓ (← / → in the horizontal bar) | select |
| → (↑ in the horizontal bar) | variants of the selected emoji (marked with ›): forms, then skin tones; ← or ↓ or Esc goes back |
| Enter / Tab / click | insert |
| Esc | close the popup; it stays closed for this word, the text stays |
| Space, punctuation | end the word, the text stays |
| `:joy:` | replaced directly |

**Reopening:** If you move to the end of a `:word` with Backspace, Delete, the arrow keys, Home or End, the popup opens again. Choosing replaces `:word`. After opening a file, a click or pasting it stays closed.
This works in apps that tell IBus the text around the cursor, which most GTK, Qt and Wayland apps do.

- **No trouble with normal text:** after letters and digits `:` does nothing, so `12:30`, `http://` and `Note:` stay as they are.
- **Learns along:** what you use often moves up, even ahead of better matching names. Once you have chosen `:sweat_smile:`, 😅 comes before 😓 for `:swe`. Weights halve after 14 days without use.
- **Forgives typos:** from 4 characters on, one mistake is allowed (`:smiel` → 😄).
- **Variants on request:** the neutral emoji is always suggested (🏃 ›). → or ↑ opens the forms (person, woman, man, hair, facing right …), another → shows their skin tones. The last chosen combination is preselected next time.
- **Custom codes:** `:shrug` → `¯\_(ツ)_/¯`, `:br` → “Best regards”. You add them in the preferences.
- **Emoticons (optional):** `:)` → 🙂, `;)` → 😉, `<3` → ❤️ are replaced right away (also `<3<3<3`), `:D` `:P` `xD` at the end of the word. Backspace right after undoes the replacement.
- **Multilingual search:** besides the Discord shortcodes, CLDR names and keywords in any languages are searched (`:feuer`, `:feu`, `:fire` → 🔥).
- **Keyboard shortcuts:** with [Quick Actions](https://github.com/AlexSchmitz222/quick-actions), a shortcut switches emoji input on or off – everywhere
  or only in the active app.
- **English or German interface:** the language of the preferences, the menu and the popup can be chosen in the preferences (system language by default).

## Installation

The extension and the IBus engine come together in one ZIP. It is installed to
`~/.local/share/gnome-shell/extensions/emoji-everywhere@alexschmitz222.github.io/`; the engine lives there in `engine/`.

### From a release ZIP

Finished versions are in [releases/](releases/):

```bash
gnome-extensions install --force releases/emoji-everywhere@alexschmitz222.github.io-v2.4.3.shell-extension.zip
bash ~/.local/share/gnome-shell/extensions/emoji-everywhere@alexschmitz222.github.io/setup-engine.sh
```

`setup-engine.sh` registers the engine with IBus (needs root for `/usr/share/ibus/component/`; without a terminal it asks graphically), enables the extension and adds the input source 🙂.

### From source

```bash
npm install              # once, for the tests
tools/build.sh install   # tests, packs, installs and runs setup-engine.sh
```

Then choose the input source 🙂 in the top bar (or switch with Super+Space).
On Wayland, GNOME loads the Shell extension only after you log out and back in. If it is not active then: `gnome-extensions enable emoji-everywhere@alexschmitz222.github.io`.

### Removing

Settings and learned emoji are kept:

```bash
bash ~/.local/share/gnome-shell/extensions/emoji-everywhere@alexschmitz222.github.io/setup-engine.sh --remove
gnome-extensions uninstall emoji-everywhere@alexschmitz222.github.io
```

## Usage

- **Quick Settings:** an “Emoji” switch. Its menu excludes the active app with one click; the gear in its header opens the preferences.
- **Preferences** (`gnome-extensions prefs emoji-everywhere@alexschmitz222.github.io`):
  - *General:* engine status, on/off, popup after how many characters, typo tolerance, emoticons, language, names or only emoji (horizontal), languages of the emoji names
  - *Codes:* custom shortcodes and snippets of text
  - *Apps:* exceptions per app
  - *Learned:* see frequently used emoji, change weights, forget single ones or reset everything

All changes apply immediately, no restart needed.

<p align="center"><img src="docs/settings.png" width="480" alt="Preferences window: engine status, suggestions, display and languages"></p>

## Data and privacy

- Learned emoji are stored in `~/.local/share/emoji-everywhere/usage.json` and `variants.json`, on this computer only. Nothing is learned in private (incognito) fields.
- In password, PIN and number fields the engine does nothing at all and does not even keep the text.
  This only covers fields that declare themselves as password fields: a password prompt in a
  terminal does not, so a password that begins with `:` is shown as a suggestion there.
- The engine log `~/.cache/emoji-everywhere/engine.log` holds only starts and errors, never key presses. It rotates at 256 KB, keeping at most two old files (`engine.log.1`, `.2`). Engine crashes (e.g. segfaults in GLib) land with the Python stack in `~/.cache/emoji-everywhere/crash.log`.
- Nothing is sent over the network.

## Known limitations

Apps that run on X11/XWayland without an IBus module of their own get no suggestions.
A typical example is **VS Code as a snap**: the snap forces X11 and does not bring the IBus module.
`xlsclients` shows whether an app runs on X11.
Fix: use the version from the package repository and start it with `--enable-wayland-ime`.

## Translating

Source strings are English. Translations live in `po/`:

```sh
tools/i18n.py update            # refresh po/*.pot and merge into po/*.po
cp po/*.pot po/fr.po            # start a new language, then fill in the msgstr lines
tools/i18n.py check             # list missing translations
tools/build.sh                  # compile into extension/locale/
```

`tools/i18n.py` reads only JavaScript. Texts of the IBus engine and of `setup-engine.sh`
are therefore listed in `extension/core/engineText.js`; the engine (Python `gettext`) and
the script (`gettext(1)`) translate them from the same catalog. A test checks that the list
matches the strings marked in those files.

The language setting does not change GNOME's locale: for a language other than the
system one the extension reads its own compiled catalog (`extension/locale/<lang>/…mo`).
Plural forms use the "n != 1" rule, which fits English and German.

## Development

```
extension/              exactly what goes into the ZIP (GNOME 50)
  extension.js          GNOME frontend: focused app → engine, Quick Settings, self-repair
  prefs.js              entry point of the preferences window (content in gnome/prefsUi.js)
  core/logic.js         desktop-neutral core: decisions and rules, no desktop imports
  core/i18n.js          translation helpers and .mo parser
  core/engineText.js    texts of the engine and setup-engine.sh, for extraction
  gnome/platform.js     adapter: D-Bus to the engine, files, IBus, apps, input sources
  gnome/language.js     language selection (system language or own catalog)
  gnome/prefsUi.js      preferences window (GTK/libadwaita), uses only core + adapters
  schemas/              GSettings schema, also read by the engine
  engine/engine.py      IBus engine (Python): keys, popup, settings, D-Bus interface
  engine/composer.py    typing logic, search, fuzzy matching, frecency – no IBus dependency
  engine/emojidb.py     emoji data: data/shortcodes.json + /usr/share/ibus/dicts/emoji-*.dict
  engine/data/          shortcodes from Emojibase
  setup-engine.sh       registers the bundled engine with IBus (--remove: unregisters)
po/                     translation template and German translation
tests/                  node (core), Python (engine), gnome/ for gjs (preferences)
tools/build.sh          build, test, pack, install, release
tools/i18n.py           translations
```

The logic is kept apart from the desktop: the engine is plain IBus/Python, and the extension
separates the core (`core/`, no desktop imports, tested with node) from the adapters
(`gnome/`) and the GNOME frontend. Another desktop would only need new adapters and interface.

On the session bus the engine offers `io.github.EmojiEverywhere` with the methods
`SetFocusedApp(s)`, `GetUsage() → s`, `SetWeight(s, d)` and `ResetUsage()`.

```bash
tools/build.sh           # compile schema and translations in the repository
tools/build.sh test      # node (core), ESLint, conventions, translations, Python (engine), gjs (preferences)
tools/build.sh pack      # dist/<uuid>.shell-extension.zip, contents are checked
tools/build.sh install   # test + pack + install + setup-engine.sh
tools/build.sh release   # test + pack + releases/<uuid>-v<version>.shell-extension.zip
```

For a release, raise `version-name` in `extension/metadata.json`, add a section to
`CHANGELOG.md`, run `tools/build.sh release`, commit as `Release <version>` and tag
`v<version>`. An existing release ZIP is never overwritten.

To regenerate `data/shortcodes.json`, download the Emojibase files (see `generate_shortcodes`
in [emojidb.py](extension/engine/emojidb.py)), then run
`python3 extension/engine/emojidb.py --shortcodes <folder>`.

## License

GPL-2.0-or-later, see [LICENSE](LICENSE).

The logo (`docs/logo.svg`) uses the icon "emoticon-happy-outline" from [Material Design Icons](https://pictogrammers.com/library/mdi/) by Pictogrammers, Apache-2.0. The other icons in `extension/icons/` (gear, smiley, add, trash, status, …) are Material Design Icons as well; each SVG names its source.

The shortcodes in `extension/engine/data/shortcodes.json` come from [Emojibase](https://emojibase.dev) (version 18, sets iamcal, github and emojibase), © Miles Johnson, MIT license, see [extension/engine/data/LICENSE-emojibase](extension/engine/data/LICENSE-emojibase).
The engine loads emoji names and keywords at run time from the Unicode CLDR data that IBus ships on the system.
