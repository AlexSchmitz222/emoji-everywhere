# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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

[2.0.1]: https://github.com/AlexSchmitz222/emoji-everywhere/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/AlexSchmitz222/emoji-everywhere/compare/v1.0.0...v2.0.0
[1.0.0]: https://github.com/AlexSchmitz222/emoji-everywhere/releases/tag/v1.0.0
