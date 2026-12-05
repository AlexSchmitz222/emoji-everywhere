# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.4.3] - 2026-12-05

### Fixed

- The mouse wheel over the candidate popup moves the selection (it used to act as the
  arrow keys, which open and close the variants in the horizontal bar), and the popup's
  previous/next page buttons work.
- "<3" followed by a digit ("<30 min") is put back to the text instead of staying a heart.
- The Learned page no longer writes `usage.json` behind a running engine that is only slow
  to answer (it blocks while it rebuilds the emoji database): a running engine gets more
  time, and the file is only written when the engine is really not running.

## [2.4.2] - 2026-12-05

### Fixed

- `setup-engine.sh` quotes the engine path in the IBus component, so the engine starts also
  when the extension lives in a folder whose name contains a space. The component no longer
  carries the version, so a new release does not ask for administrator rights again.
- The "Apps" page title is translated.
- README: says that the protection covers only fields that declare themselves as password
  fields (a password prompt in a terminal does not).
- README: the install example names the current release.

## [2.4.1] - 2026-12-05

### Fixed

- An unused bundled icon was removed.
- Shared preferences frame: the icons folder is added to GTK's icon theme only once per
  preferences process, the language choice disconnects from the settings when the window
  closes, and a stored language that is not bundled stays visible instead of being reset.
- Icons that are not bundled fall back to the theme's generic icons again.

## [2.4.0] - 2026-12-05

### Changed

- All icons the extension shows itself – including those that came from GNOME's icon theme
  before (gear, smiley, add, trash, status, …) – are Material Design Icons by Pictogrammers, bundled
  in `extension/icons/`, so they look the same on every desktop theme. App and file icons
  stay the theme's.
- The preferences are built like those of the author's other extensions: every page starts
  with the logo and the name and version of the extension; the first page is "General" and
  ends with the language setting.
- The language setting moved from "Display" into its own group at the end of "General";
  "General" has the gear icon like in the author's other extensions.

## [2.3.0] - 2026-12-04

### Changed

- The settings button (gear) sits at the right of the Quick Settings menu header instead of
  a "Settings" entry – the same in all of the author's extensions.

### Added

- Logo (`docs/logo.svg`) from Material Design Icons by Pictogrammers.

## [2.2.0] - 2026-12-04

### Added

- Actions for other extensions over D-Bus (`io.github.alexschmitz222.Actions1`, provider
  `EmojiEverywhere`), e.g. for keyboard shortcuts in Quick Actions: emoji input on or off,
  and on or off in the active app (an exception, as in the Quick Settings menu); both show a
  short on-screen message.

## [2.1.0] - 2026-12-03

### Added

- English and German: the language of the preferences, the Quick Settings menu, the popup
  of the engine (hint line, skin tones, forms) and of `setup-engine.sh` can be chosen in
  the preferences (“System language” by default). English is the source language, German
  comes as `po/de.po`.

### Changed

- Source code, comments, schema, log messages and README are in English.
- The setting for the languages of the emoji names is now titled “Emoji name languages”,
  to keep it apart from the new interface language.
- Fuzzy search is faster (about 18 ms instead of 45 ms per key press with English and
  German names).

## [2.0.1] - 2026-12-02

### Changed

- Repository layout aligned with the other extensions: `extension/` holds exactly what
  ships, including the IBus engine (`extension/engine/`) and `setup-engine.sh`; the core
  is `extension/core/logic.js`, the GNOME adapters live in `extension/gnome/`. The
  installed layout is unchanged.
- Versions follow Semantic Versioning (`version-name` in `metadata.json`).
- `tools/build.sh` replaces `build.sh`, `install.sh` and `uninstall.sh`: modes `test`,
  `pack`, `install` (also registers the engine) and `release`; packages are built in
  `dist/` and checked for missing or unexpected files. See the README for removing.
- Errors are logged with `console.error()`.

## [2.0.0] - 2026-12-01

Released as `"version": 2`.

### Changed

- `setup-engine.sh` asks for root graphically (pkexec) when there is no terminal.

## [1.0.0] - 2026-12-01

First release (`"version": 1`).

### Added

- IBus engine: type `:name` for emoji suggestions in any app, with fuzzy search, frecency,
  skin tone and shape variants, custom codes and emoticons; silent in password fields.
- GNOME Shell extension: Quick Settings switch, exceptions per app, languages, display
  options, learned emoji; repairs a fallback to `xkb:us::eng`.
- Extension and engine packed into one ZIP; desktop-neutral core with a GNOME adapter.
- Engine log with rotation, crashes in their own `crash.log`.

[2.2.0]: https://github.com/AlexSchmitz222/emoji-everywhere/compare/v2.1.0...v2.2.0
[2.1.0]: https://github.com/AlexSchmitz222/emoji-everywhere/compare/v2.0.1...v2.1.0
[2.0.1]: https://github.com/AlexSchmitz222/emoji-everywhere/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/AlexSchmitz222/emoji-everywhere/compare/v1.0.0...v2.0.0
[1.0.0]: https://github.com/AlexSchmitz222/emoji-everywhere/releases/tag/v1.0.0
