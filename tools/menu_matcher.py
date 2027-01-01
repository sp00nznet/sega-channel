"""
Finds the game in your library that a Sega Channel menu title stands for.

Menus say "Dr. Robotnik" or "Castlevania"; files are called
"Dr. Robotnik's Mean Bean Machine (USA).zip". The server uses best_match() for
every game picked in the menu. Run this file to see the result for a whole menu:

    python menu_matcher.py menu.bin roms
"""

import argparse
import re
import sys
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

ROMAN = {'ii': '2', 'iii': '3', 'iv': '4', 'vi': '6', 'vii': '7', 'viii': '8', 'ix': '9'}
FILLER = {'the', 'a', 'of', 'and', 'in', 'n'}
ACCEPT = 0.6


@lru_cache(maxsize=None)
def _words(title):
    """Split a title into comparable words. Abbreviations keep their dot."""
    title = re.sub(r'[(\[].*?[)\]]', ' ', title.lower())    # (USA), [!]
    title = re.sub(r"'s\b|'", '', title)
    words = [ROMAN.get(w, w) for w in re.findall(r'[^\W_]+\.?', title)]
    return [w for w in words if w.rstrip('.') not in FILLER] or words


def match_score(menu_title, game_title):
    """0 to 1; ACCEPT or more means the same game."""
    menu, game = _words(menu_title), [w.rstrip('.') for w in _words(game_title)]
    plain = [w.rstrip('.') for w in menu]
    if not plain or not game:
        return 0
    if ''.join(plain) == ''.join(game):
        return 1
    # A different number is a different game: Sonic 2 is not Sonic, NHL 94 is not NHL 95
    if {w for w in plain if re.search(r'\d', w)} != {w for w in game if re.search(r'\d', w)}:
        return 0
    found = all(w.rstrip('.') in game or
                (w.endswith('.') and any(g.startswith(w[:-1]) for g in game)) for w in menu)
    if found or set(game) <= set(plain):
        return 0.6 + 0.3 * min(len(plain), len(game)) / max(len(plain), len(game))
    ratio = SequenceMatcher(None, ''.join(plain), ''.join(game)).ratio()
    return ratio * 0.75 if ratio >= 0.85 else 0     # spelling differences


def _release_rank(title):
    """Between files of the same game, take a finished release from the menus' region."""
    title = title.lower()
    unfinished = re.search(r'[(\[][^)\]]*(beta|proto|demo|sample|pirate|hack|unl|aftermarket)', title)
    region = 2 if re.search(r'\((usa|world|u|w|ue|jue)\b', title) else \
        1 if re.search(r'\((europe|e)\b', title) else 0
    return (not unfinished, region)


def best_match(menu_title, games):
    """Return (id, score) of the best game for a menu title, or (None, score).

    `games` maps ids to title strings."""
    best = max(((round(match_score(menu_title, title), 3), _release_rank(title), -gid, gid)
                for gid, title in games.items()), default=(0, None, 0, None))
    return (best[3] if best[0] >= ACCEPT else None), best[0]


def main():
    from rom_patcher import read_menu
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'server'))
    from sc_server import GameLibrary

    parser = argparse.ArgumentParser(description='Show which of your games each title in a menu ROM starts')
    parser.add_argument('rom', help='menu ROM')
    parser.add_argument('games', help='folder with your games')
    args = parser.parse_args()
    try:
        menu = read_menu(Path(args.rom).read_bytes())
    except (OSError, ValueError) as error:
        sys.exit(f'Error: {error}')
    library = GameLibrary(args.games)
    total = missing = 0
    for category in menu:
        for game in category['games']:
            gid = library.find(game['title'])
            total += 1
            missing += gid is None
            print(f"{game['title']:30} {library.games[gid]['path'].name if gid else '-- not in your library'}")
    print(f'{total - missing} of {total} titles found')


if __name__ == '__main__':
    main()
