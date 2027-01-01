"""
Sega Channel game server

Stands in for the cable headend: the emulator connects over TCP and asks for the
game that was picked in the menu. docs/protocol.md describes the protocol.

Usage:
    python sc_server.py --roms folder [--host 127.0.0.1] [--port 7654]

web_app.py runs the same server and adds a web page to manage it.
"""

import argparse
import json
import os
import re
import socket
import struct
import sys
import threading
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools'))
from menu_matcher import best_match  # noqa: E402

CMD_CATALOG = 0x01
CMD_FETCH = 0x02
CMD_PLAY = 0x05
CMD_PING = 0xFF

RSP_CATALOG = 0x01
RSP_ROMDATA = 0x02
RSP_ERROR = 0xFE
RSP_PONG = 0xFF

DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 7654
IDLE_TIMEOUT = 60           # seconds before a silent client is dropped

ROM_EXTENSIONS = {'.bin', '.gen', '.md', '.smd'}
MIN_ROM = 0x200             # the header alone is this big
MAX_ROM = 0x800000          # the largest Genesis cartridges are 5 MB


class GameLibrary:
    """The player's games: a folder of ROM files, bare or one per zip."""

    def __init__(self, folder, data_dir=None):
        self.folder = Path(folder)
        self.data_dir = Path(data_dir) if data_dir else None
        self.games = {}         # id -> {title, path, zip_entry, size}
        self.queued_id = 0      # played instead of the next pick in the menu
        self.assigned = {}      # menu title -> file name, set in the menu editor
        if self.data_dir and self._assigned_file.exists():
            self.assigned = json.loads(self._assigned_file.read_text(encoding='utf-8'))
        self.scan()

    @property
    def _assigned_file(self):
        return self.data_dir / 'assigned.json'

    def scan(self):
        """Read the folder. Ids count from 1 in file name order."""
        games = {}
        files = sorted(self.folder.iterdir(), key=lambda p: p.name.lower()) if self.folder.is_dir() else []
        for path in files:
            info = self._read_info(path)
            if info and len(games) < 0xFFFF:
                games[len(games) + 1] = info
        self.games = games
        self.queued_id = 0      # ids may have moved

    def _read_info(self, path):
        entry, size = None, 0
        try:
            if path.suffix.lower() == '.zip':
                with zipfile.ZipFile(path) as archive:
                    for item in archive.infolist():
                        if os.path.splitext(item.filename)[1].lower() in ROM_EXTENSIONS:
                            entry, size = item.filename, item.file_size
                            break
            elif path.suffix.lower() in ROM_EXTENSIONS and path.is_file():
                size = path.stat().st_size
        except (OSError, zipfile.BadZipFile) as error:
            print(f'Skipped {path.name}: {error}')
        if not MIN_ROM <= size <= MAX_ROM:
            return None
        # The file name without "(USA)" and the like; the title in the ROM header is
        # often Japanese, shouted or full of spaces
        title = re.sub(r'\s*[(\[].*?[)\]]', '', path.stem).replace('_', ' ').strip() or path.stem
        return {'title': title, 'path': path, 'zip_entry': entry, 'size': size}

    def find(self, menu_title):
        """Id of the game a menu title stands for, or None."""
        return self.find_file(self.assigned.get(menu_title.lower())) or best_match(menu_title, {gid: i['path'].stem for gid, i in self.games.items()})[0]

    def find_file(self, name):
        """Id of the game with this file name, or None."""
        return next((gid for gid, info in self.games.items() if info['path'].name == name), None)

    def assign(self, assigned):
        """Replace the menu title -> file name choices that go before matching by name."""
        self.assigned = {title.lower(): name for title, name in assigned.items()}
        if self.data_dir:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self._assigned_file.write_text(json.dumps(self.assigned, indent=2), encoding='utf-8')

    def pick(self, menu_title):
        """Like find(), but the game queued on the web page goes first, once."""
        game_id, self.queued_id = self.queued_id, 0
        return game_id if game_id in self.games else self.find(menu_title)

    def read(self, game_id):
        """Return a game's ROM, or None."""
        info = self.games.get(game_id)
        if not info:
            return None
        try:
            if info['zip_entry']:
                with zipfile.ZipFile(info['path']) as archive:
                    return archive.read(info['zip_entry'])
            return info['path'].read_bytes()
        except (OSError, KeyError, zipfile.BadZipFile) as error:
            print(f"Cannot read {info['path'].name}: {error}")
            return None


class SegaChannelServer:
    """Answers emulators, one thread per connection."""

    def __init__(self, library, host=DEFAULT_HOST, port=DEFAULT_PORT):
        self.library = library
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name != 'nt':     # on Windows this would let two servers share the port
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.socket.bind((host, port))
            self.socket.listen(5)
        except OSError:
            self.socket.close()
            raise

    def serve(self):
        """Accept connections until close()."""
        while True:
            try:
                connection, _ = self.socket.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(connection,), daemon=True).start()

    def close(self):
        try:
            self.socket.shutdown(socket.SHUT_RDWR)      # wakes accept() on Linux
        except OSError:
            pass
        self.socket.close()

    def _handle(self, connection):
        with connection:
            connection.settimeout(IDLE_TIMEOUT)
            try:
                while True:
                    command = connection.recv(1)
                    if not command:
                        return
                    connection.sendall(self._answer(command[0], connection))
            except OSError:
                pass            # the client left

    def _answer(self, command, connection):
        if command == CMD_PING:
            return bytes([RSP_PONG])
        if command == CMD_CATALOG:
            return self._catalog()
        if command == CMD_FETCH:
            return self._game(struct.unpack('>H', _receive(connection, 2))[0])
        if command == CMD_PLAY:
            title = _receive(connection, _receive(connection, 1)[0]).decode('ascii', 'replace').strip()
            game_id = self.library.pick(title)
            name = self.library.games[game_id]['path'].name if game_id else 'not in the library'
            print(f'Picked "{title}": {name}', flush=True)
            return self._game(game_id) if game_id else _error(f'"{title}" is not in your game folder.')
        return _error(f'Unknown command {command}')

    def _catalog(self):
        answer = bytearray(struct.pack('>BH', RSP_CATALOG, len(self.library.games)))
        for gid, info in self.library.games.items():
            title = info['title'].encode('ascii', 'replace')[:255]
            answer += struct.pack('>HB', gid, len(title)) + title + struct.pack('>I', info['size'])
        return answer

    def _game(self, game_id):
        rom = self.library.read(game_id)
        if rom is None:
            return _error(f'No game with the number {game_id}')
        return struct.pack('>BI', RSP_ROMDATA, len(rom)) + rom


def _receive(connection, size):
    data = b''
    while len(data) < size:
        chunk = connection.recv(size - len(data))
        if not chunk:
            raise ConnectionError('client left')
        data += chunk
    return data


def _error(message):
    message = message.encode('ascii', 'replace')[:255]
    return struct.pack('>BB', RSP_ERROR, len(message)) + message


def add_arguments(parser):
    """Options shared with web_app.py."""
    parser.add_argument('--roms', default='roms', help='folder with your Genesis games (default: roms)')
    parser.add_argument('--host', default=DEFAULT_HOST,
                        help='address to listen on; 0.0.0.0 opens the server, without a password, '
                             'to everyone on your network (default: this computer only)')


def main():
    parser = argparse.ArgumentParser(description='Sega Channel game server')
    add_arguments(parser)
    parser.add_argument('--port', type=int, default=DEFAULT_PORT, help=f'TCP port (default: {DEFAULT_PORT})')
    args = parser.parse_args()

    library = GameLibrary(args.roms, Path(__file__).resolve().parent.parent / 'data')
    try:
        server = SegaChannelServer(library, args.host, args.port)
    except OSError as error:
        sys.exit(f'Cannot listen on {args.host}:{args.port}: {error}')
    print(f'{len(library.games)} games in {args.roms}')
    print(f'Waiting for the emulator on {args.host}:{args.port}. Ctrl+C stops the server.', flush=True)
    thread = threading.Thread(target=server.serve, daemon=True)
    thread.start()
    try:
        while thread.is_alive():
            thread.join(1)
    except KeyboardInterrupt:
        server.close()


if __name__ == '__main__':
    main()
