# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

### Added
- The server finds the picked game by title in your own folder (`PLAY` command).
  You can choose another file for a title in the Menu tab.
- Patched menus get your descriptions, on the game pages and loading screens too.
- Menu ROMs of 1.5 and 2.25 MB (June 1995 to January 1996).
- `--host`, `rom_patcher.py --list` and `--export`, `menu_matcher.py` as a check
  of your library against a menu.
- Step by step instructions, license, tests.

### Changed
- The server and web page listen on this computer only unless you pass `--host`.
- One Menu tab replaces the Catalog Editor, Menu Generator and ROM Editor tabs.
- The server starts together with the web page; `--auto-start` is gone.
- Uploads accept `.zip`, never overwrite a file and refuse other file types.

### Fixed
- The patcher took the first ten entries of every ROM for categories, which put
  games in the wrong lists on menus with six or eight of them.
- Long titles were cut to the length of the title they replaced.
- Game titles came from ROM headers, many of them unreadable or in Japanese.

### Removed
- The `SCMENU.BIN` generator, whose output no menu program could start, and the
  `MENUDATA` and `QUEUE` commands.
- The one-off analysis scripts. Their results are in `docs/`.
