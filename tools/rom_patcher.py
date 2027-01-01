"""
Sega Channel menu ROM patcher

Puts your own game list into a Sega Channel menu ROM. The ROM's graphics, music
and animations stay; category names, game titles and game descriptions change.
The menu's data structures are described in docs/menu_format.md.

Usage:
    python rom_patcher.py --rom menu.bin --list
    python rom_patcher.py --rom menu.bin --export catalog.json
    python rom_patcher.py --rom menu.bin --catalog catalog.json --output patched.bin
"""

import argparse
import json
import re
import struct
import sys
import textwrap

ROOT = 0x100400                     # node of the "Now Playing" screen
TITLE_COMMAND = 0x041C0308          # ends an item's display script; its title follows
TITLE_POINTER = bytes.fromhex('02E40278')   # precedes each pointer to that title
# "$0254 width height column row $024E" precedes each pointer to a page's text
TEXT_POINTER = re.compile(rb'\x02\x54.{6}(..)\x02\x4E', re.DOTALL)
TITLE_ROW = b'\0\x03'

CATEGORY_WIDTH = 15                 # characters that fit on screen
LIST_WIDTH = 29
PAGE_WIDTH = 26
DESCRIPTION_WIDTH = 22
DESCRIPTION_LINES = 10


class MenuError(ValueError):
    """The file is not a menu ROM this tool understands."""


def _long(rom, address):
    if address & 1 or not 0 <= address <= len(rom) - 4:
        raise MenuError(f'bad pointer ${address:X}')
    return struct.unpack_from('>I', rom, address)[0]


def _text(rom, address):
    return rom[address:rom.index(b'\0', address)].decode('latin-1')


def _page_refs(rom, node):
    """Addresses of a page's pointers to its title and to its description."""
    titles, descriptions = [], []
    for match in TEXT_POINTER.finditer(rom, _long(rom, node), _long(rom, node + 4)):
        (titles if match.group(1) == TITLE_ROW else descriptions).append(match.end())
    return titles, descriptions


def _button_node(rom, node, button):
    """The screen behind a button of a game's page."""
    return _long(rom, _long(rom, _long(rom, node + 8) + 4 * button) + 16)


def _items(rom, node):
    """Read a node's items: cursor state, title and the node each one opens."""
    table = _long(rom, node + 8)
    items = []
    for i in range(rom[node + 0x12]):
        item = _long(rom, table + 4 * i)
        script, end = _long(rom, item), _long(rom, item + 12)
        refs = [m.end() for m in re.finditer(re.escape(TITLE_POINTER), rom[script:end])]
        if _long(rom, end) != TITLE_COMMAND or not refs:
            raise MenuError(f'no title in the item at ${item:X}')
        refs = [script + r for r in refs]
        items.append({'title': _text(rom, _long(rom, refs[0])).strip(), 'refs': refs,
                      'node': _long(rom, item + 16)})
    return items


def _is_game(rom, node, title):
    """Tell a game's page from a news page.

    Most games have two buttons, GAME and HELP. One sent in parts has more, and
    their screens are called "<title> Part One"; the buttons of news pages aren't."""
    if rom[node + 0x12] <= 2:
        return rom[node + 0x12] == 2
    refs = _page_refs(rom, _button_node(rom, node, 0))[0]
    return bool(refs) and _text(rom, _long(rom, refs[0])).strip().lower().startswith(title.lower())


def read_menu(rom):
    """Return the menu as [{'name', 'refs', 'node', 'games': [{'title', 'refs', 'node'}]}].

    Categories without games (news and contests) have an empty 'games' list."""
    try:
        categories = _items(rom, ROOT)
        for category in categories:
            category['name'] = category.pop('title')
            category['games'] = [g for g in _items(rom, category['node'])
                                 if _is_game(rom, g['node'], g['title'])]
    except (MenuError, IndexError, ValueError) as error:
        raise MenuError(f'not a Sega Channel menu ROM this tool knows ({error})') from error
    if not any(c['games'] for c in categories):
        raise MenuError('no games in this menu')
    return categories


def read_catalog(rom):
    """Return the ROM's own game list in the format patch_rom() takes."""
    catalog = {'categories': []}
    for category in read_menu(rom):
        games = []
        for game in category['games']:
            refs = _page_refs(rom, game['node'])[1]
            description = _text(rom, _long(rom, refs[0])) if refs else ''
            games.append({'title': clean(game['title']), 'description': clean(description)})
        if games:
            catalog['categories'].append({'name': category['name'], 'games': games})
    return catalog


def clean(text):
    """Plain text on one line: the menu font only has ASCII."""
    return ' '.join(str(text).encode('ascii', 'replace').decode().split())


def _centered(text, width):
    text = clean(text)[:width].rstrip()
    return ' ' * ((width - len(text)) // 2) + text


class _Patcher:
    def __init__(self, rom):
        self.rom = bytearray(rom)
        # Room for titles longer than the original: [start, end] of unused bytes
        self.free = [[len(rom.rstrip(b'\xff')) + 2, len(rom)]]
        self.warnings = []

    def _allocate(self, size):
        for area in self.free:
            if area[0] + size <= area[1]:
                area[0] += size
                return area[0] - size
        return None

    def _put(self, refs, text):
        """Store `text` and point `refs` at it, over the old text when it fits.

        `refs` can point at several texts that follow each other, one per language."""
        if not refs:
            return
        text = text.encode('ascii')
        old = sorted({_long(self.rom, ref) for ref in refs})
        start, end = old[0], self.rom.index(b'\0', old[-1]) + 1
        new = start
        if len(text) >= end - start:
            new = self._allocate(len(text) + 1)
        if new is None:
            new = start
            short = text.strip()[:end - start - 1]
            if len(text.strip()) > len(short):
                self.warnings.append(f'no room in the ROM for "{text.strip().decode()}", '
                                     f'cut to "{short.decode()}"')
            text = short.rjust(end - start - 1)     # a little off center at worst
        if new == start:
            self.free.append([start + len(text) + 1, end])
        self.rom[new:new + len(text) + 1] = text + b'\0'
        for ref in refs:
            struct.pack_into('>I', self.rom, ref, new)

    def set_title(self, item, title, width, scrolls=False):
        text = _centered(title, width)
        # A scrolling list draws over the previous title, so spaces have to cover it
        self._put(item['refs'], text.ljust(width) if scrolls else text)

    def set_page(self, node, title, description):
        """Set the title and description of a game's page, and the title on
        the loading screens behind its buttons."""
        titles, descriptions = _page_refs(self.rom, node)
        if not titles:
            self.warnings.append(f'the page of "{title}" keeps its original picture')
        lines = textwrap.wrap(clean(description), DESCRIPTION_WIDTH)[:DESCRIPTION_LINES]
        self._put(descriptions, '\n'.join(lines))
        self._put(titles, _centered(title, PAGE_WIDTH))
        for button in range(self.rom[node + 0x12]):
            self._put(_page_refs(self.rom, _button_node(self.rom, node, button))[0],
                      _centered(title, PAGE_WIDTH))

    def set_game_count(self, category, count):
        node = category['node']
        self.rom[node + 0x11] = min(self.rom[node + 0x11], count)
        self.rom[node + 0x12] = self.rom[node + 0x13] = count


def assign_categories(menu, catalog):
    """Pair catalog categories with the ROM's: same name first, then in order."""
    slots = [c for c in menu if c['games']]
    pairs, rest = [], []
    for wanted in catalog['categories']:
        name = clean(wanted['name']).lower()
        slot = next((s for s in slots if s['name'].lower() == name), None)
        if slot:
            slots.remove(slot)
            pairs.append((wanted, slot))
        else:
            rest.append(wanted)
    for wanted in rest:
        pairs.append((wanted, slots.pop(0) if slots else None))
    return pairs


def check_catalog(catalog):
    """Raise MenuError unless the catalog has the shape patch_rom() needs."""
    try:
        for category in catalog['categories']:
            clean(category['name'])
            for game in category['games']:
                if not clean(game['title']):
                    raise MenuError('the catalog has a game without a title')
    except (KeyError, TypeError) as error:
        raise MenuError('the catalog needs {"categories": [{"name": "...", '
                        '"games": [{"title": "..."}]}]}') from error


def patch_rom(rom, catalog):
    """Return (patched ROM, warnings). Categories the catalog leaves out keep their games."""
    check_catalog(catalog)
    menu = read_menu(rom)
    patcher = _Patcher(rom)
    changes = []
    for wanted, slot in assign_categories(menu, catalog):
        games = wanted['games']
        if slot is None:
            patcher.warnings.append(f'no category left in the ROM for "{wanted["name"]}"')
            continue
        room = len(slot['games'])
        if len(games) > room:
            left = ', '.join(g['title'] for g in games[room:])
            patcher.warnings.append(f'"{wanted["name"]}" has room for {room} games; left out: {left}')
        if games:
            changes.append((wanted, slot))

    # Descriptions first: what they leave unused makes room for long titles
    for wanted, slot in changes:
        for game, entry in zip(wanted['games'], slot['games']):
            if len(clean(game['title'])) > LIST_WIDTH:
                patcher.warnings.append(f'"{game["title"]}" is longer than the {LIST_WIDTH} '
                                        'characters a list shows')
            patcher.set_page(entry['node'], game['title'], game.get('description', ''))
    for wanted, slot in changes:
        scrolls = rom[slot['node'] + 0x12] > rom[slot['node'] + 0x11]
        for game, entry in zip(wanted['games'], slot['games']):
            patcher.set_title(entry, game['title'], LIST_WIDTH, scrolls)
        patcher.set_title(slot, wanted['name'], CATEGORY_WIDTH)
        # Shorten the list, unless news pages share it with the games
        if len(wanted['games']) < len(slot['games']) == rom[slot['node'] + 0x12]:
            patcher.set_game_count(slot, len(wanted['games']))
    return bytes(patcher.rom), patcher.warnings


def main():
    parser = argparse.ArgumentParser(description='Put your own game list into a Sega Channel menu ROM')
    parser.add_argument('--rom', required=True, help='menu ROM to read')
    parser.add_argument('--list', action='store_true', help='print its categories and games, then stop')
    parser.add_argument('--export', metavar='CATALOG', help='write its own game list to a JSON file, then stop')
    parser.add_argument('--catalog', help='game list (JSON) to put in')
    parser.add_argument('--output', help='patched ROM to write')
    args = parser.parse_args()
    if not (args.list or args.export or (args.catalog and args.output)):
        parser.error('give --list, --export, or both --catalog and --output')

    try:
        with open(args.rom, 'rb') as f:
            rom = f.read()
        if args.export:
            with open(args.export, 'w', encoding='utf-8') as f:
                json.dump(read_catalog(rom), f, indent=2)
            print('Wrote', args.export)
        elif not args.list:
            with open(args.catalog, encoding='utf-8') as f:
                catalog = json.load(f)
            rom, warnings = patch_rom(rom, catalog)
            with open(args.output, 'wb') as f:
                f.write(rom)
            for warning in warnings:
                print('Note:', warning)
            print('Wrote', args.output)
        if not args.export:
            for category in read_menu(rom):
                print(f"{category['name']} ({len(category['games'])} games)")
                for game in category['games']:
                    print('   ', game['title'])
    except (OSError, ValueError) as error:
        sys.exit(f'Error: {error}')


if __name__ == '__main__':
    main()
