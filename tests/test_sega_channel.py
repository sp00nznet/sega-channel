"""
Self-check with made-up data: title matching, the menu ROM patcher, the game
server and the web page. Needs no ROMs. Run it from the repository's folder:

    python -m unittest discover tests
"""

import io
import socket
import struct
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / 'server'), str(REPO / 'tools')]

import rom_patcher  # noqa: E402
import web_app  # noqa: E402
from menu_matcher import best_match  # noqa: E402
from sc_server import GameLibrary, SegaChannelServer  # noqa: E402

MENU = [('Test Arcade', ['Alpha', 'Beta', 'Gamma']), ('Test Sports', ['Delta', 'Epsilon'])]


def fake_menu_rom():
    """Build a ROM with the menu structures of docs/menu_format.md and nothing else."""
    rom = bytearray(0x100400) + bytearray(0x20)

    def put(data):
        rom.extend(data + b'\0' * (len(data) & 1))
        return len(rom) - len(data) - (len(data) & 1)

    def long(*values):
        return struct.pack(f'>{len(values)}I', *values)

    def item(title, node):
        text = put(title.encode() + b'\0')
        script = put(long(0x02E40278, text) * 2)
        return put(long(script, 0, 0, put(long(0x041C0308)), node, 0))

    def node(items, texts=()):
        script = b''.join(b'\x02\x54\0\x40\0\x40\0\x08' + struct.pack('>H', row) + b'\x02\x4E' + long(text)
                          for row, text in texts)
        start = put(script)
        return put(long(start, start + len(script), put(long(*items)) if items else 0, 0, 0)[:16]
                   + bytes([1, min(len(items), 2), len(items), len(items)]))

    def page(title):
        name, text = put(title.encode() + b'\0'), put(b'About this game.\0')
        loading = node([], [(3, name)])
        return node([item('GAME', loading), item('HELP', loading)], [(3, name), (10, text)])

    root = node([item(name, node([item(game, page(game)) for game in games])) for name, games in MENU])
    rom[0x100400:0x100414] = rom[root:root + 20]
    return bytes(rom) + b'\xff' * 256


def titles(rom):
    return [(c['name'], [g['title'] for g in c['games']]) for c in rom_patcher.read_menu(rom)]


class Matching(unittest.TestCase):
    GAMES = dict(enumerate([
        'Sonic The Hedgehog (USA, Europe)', 'Sonic The Hedgehog 2 (World)', 'Sonic The Hedgehog 2 (World) (Beta)',
        'Castlevania - Bloodlines (USA)', "Dr. Robotnik's Mean Bean Machine (USA)", 'OutRun (USA, Europe)',
        'Lost Vikings, The (USA)', 'Pitfall - The Mayan Adventure (USA)', 'World Championship Soccer II (USA)',
        "NHL '94 (USA, Europe)", 'NHL 95 (USA, Europe)', 'Columns (Japan)', 'Columns (World)']))

    def test_titles(self):
        for title, expected in {
                'Sonic the Hedgehog': 0, 'SONIC THE HEDGEHOG II': 1, 'Castlevania': 3, 'Dr. Robotnik': 4,
                'Out Run': 5, 'The Lost Vikings': 6, 'Pitfall: The Mayan Adv.': 7, 'World Champ. Soccer II': 8,
                "NHL '95": 10, 'Columns': 12, 'Sonic the Hedgehog 3': None, 'Vectorman': None, '???': None}.items():
            self.assertEqual(best_match(title, self.GAMES)[0], expected, title)


class Patching(unittest.TestCase):
    def test_round_trip(self):
        rom = fake_menu_rom()
        self.assertEqual(titles(rom), MENU)
        # Unchanged lists give the same menu; longer and shorter titles and lists fit
        self.assertEqual(titles(rom_patcher.patch_rom(rom, rom_patcher.read_catalog(rom))[0]), MENU)
        patched, warnings = rom_patcher.patch_rom(rom, {'categories': [
            {'name': 'Renamed', 'games': [{'title': 'A much longer title than Alpha', 'description': 'New text'},
                                          {'title': 'B'}]},
            {'name': 'test sports', 'games': [{'title': t} for t in 'XYZ']}]})
        self.assertEqual(len(patched), len(rom))
        self.assertEqual(titles(patched), [('Renamed', ['A much longer title than Alph', 'B']),
                                           ('test sports', ['X', 'Y'])])
        self.assertEqual(rom_patcher.read_catalog(patched)['categories'][0]['games'][0]['description'], 'New text')
        self.assertEqual(len(warnings), 2, warnings)
        self.assertIn(b'B'.center(29) + b'\0', patched)     # the list scrolls
        self.assertIn(b' X\0', patched)                     # this one doesn't

    def test_bad_input(self):
        for rom in b'', b'\xff' * 0x200000, fake_menu_rom()[:0x100410]:
            with self.assertRaises(rom_patcher.MenuError):
                rom_patcher.read_menu(rom)
        for catalog in [], {}, {'categories': [{'name': 'x'}]}, {'categories': [{'name': 'x', 'games': [{}]}]}:
            with self.assertRaises(rom_patcher.MenuError):
                rom_patcher.patch_rom(fake_menu_rom(), catalog)


class Serving(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.roms = self.folder / 'roms'
        self.roms.mkdir()
        (self.roms / 'Alpha (USA).bin').write_bytes(b'A' * 0x400)
        with zipfile.ZipFile(self.roms / 'Beta (USA).zip', 'w') as archive:
            archive.writestr('Beta (USA).md', b'B' * 0x600)
        (self.roms / 'broken.zip').write_bytes(b'not a zip')
        (self.roms / 'notes.txt').write_bytes(b'n' * 0x400)
        self.library = GameLibrary(self.roms, self.folder / 'data')

    def test_protocol(self):
        server = SegaChannelServer(self.library, port=0)
        self.addCleanup(server.close)
        threading.Thread(target=server.serve, daemon=True).start()
        with socket.create_connection(server.socket.getsockname(), timeout=10) as client, \
                client.makefile('rb') as answer:
            def play(title):
                client.sendall(bytes([5, len(title)]) + title.encode())
                kind, = answer.read(1)
                if kind == 0xFE:
                    return answer.read(answer.read(1)[0])
                self.assertEqual(kind, 2)
                return answer.read(struct.unpack('>I', answer.read(4))[0])

            client.sendall(b'\xff')
            self.assertEqual(answer.read(1), b'\xff')
            client.sendall(b'\x01')
            self.assertEqual(answer.read(3 + 2 * 7 + 9), b'\x01\0\x02' b'\0\x01\x05Alpha\0\0\x04\0'
                                                         b'\0\x02\x04Beta\0\0\x06\0')
            client.sendall(b'\x02\0\x02')
            self.assertEqual(answer.read(5 + 0x600), b'\x02\0\0\x06\0' + b'B' * 0x600)
            client.sendall(b'\x02\0\x09')
            self.assertEqual(answer.read(1), b'\xfe')
            answer.read(answer.read(1)[0])

            self.assertEqual(play('ALPHA'), b'A' * 0x400)
            self.assertIn(b'not in your game folder', play('Gamma'))
            self.library.assign({'Gamma': 'Beta (USA).zip'})
            self.assertEqual(play('Gamma'), b'B' * 0x600)
            self.library.queued_id = 2
            self.assertEqual(play('Alpha'), b'B' * 0x600)   # queued, once
            self.assertEqual(play('Alpha'), b'A' * 0x400)
        self.assertEqual(GameLibrary(self.roms, self.folder / 'data').assigned, {'gamma': 'Beta (USA).zip'})

    def test_web_page(self):
        web_app.State.library = self.library
        web_app.DATA_DIR = self.folder / 'data'
        client = web_app.app.test_client()

        def post(url, **data):
            return client.post(url, data=data, follow_redirects=True).get_data(as_text=True)

        def upload(name):
            return post('/games/upload', roms=(io.BytesIO(b'C' * 0x400), name))

        for page in '/', '/games', '/menu':
            self.assertEqual(client.get(page).status_code, 200)
        self.assertEqual(client.post('/queue', headers={'Origin': 'http://example.com'}).status_code, 403)
        self.assertEqual(client.get('/', headers={'Host': 'example.com'}).status_code, 403)

        upload('../../Gamma (USA).bin')
        self.assertTrue((self.roms / 'Gamma (USA).bin').exists())
        self.assertIn('already there', upload('Alpha (USA).bin'))
        self.assertIn('not a game file', upload('page.html'))
        self.assertEqual((self.roms / 'Alpha (USA).bin').read_bytes(), b'A' * 0x400)
        post('/games/delete', name='../data/assigned.json')
        post('/games/delete', name='Gamma (USA).bin')
        self.assertFalse((self.roms / 'Gamma (USA).bin').exists())
        post('/queue', game_id='nonsense')
        self.assertIn('Next: Beta', post('/queue', game_id='2'))

        self.assertIn('not a Sega Channel menu', post('/menu/upload', rom=(io.BytesIO(b'x'), 'menu.bin')))
        page = post('/menu/upload', rom=(io.BytesIO(fake_menu_rom()), 'menu.bin'))
        self.assertIn('placeholder="Alpha (USA).bin"', page)
        self.assertEqual(titles(client.get('/menu/patched.bin').data), MENU)
        post('/menu/save', category=['Mine', 'Test Sports'], title0=['Zeta', '', ''], description0=['', '', ''],
             file0=['Beta (USA).zip', '', ''], title1=['Delta', ''], description1=['', ''], file1=['', ''])
        self.assertEqual(titles(client.get('/menu/patched.bin').data),
                         [('Mine', ['Zeta']), ('Test Sports', ['Delta'])])
        self.assertEqual(self.library.find('Zeta'), self.library.find_file('Beta (USA).zip'))
        post('/menu/fill')
        self.assertEqual({g for _, games in titles(client.get('/menu/patched.bin').data) for g in games},
                         {'Alpha', 'Beta', 'Delta'})
        catalog = client.get('/menu/catalog.json').data
        self.assertIn('Cannot use', post('/menu/import', catalog=(io.BytesIO(b'{]'), 'c.json')))
        post('/menu/import', catalog=(io.BytesIO(catalog), 'c.json'))
        self.assertEqual(client.get('/menu/catalog.json').data, catalog)


if __name__ == '__main__':
    unittest.main()
