"""
Sega Channel game server with a web page

Runs the game server of sc_server.py and a web page with three tabs: start and
stop the server, manage your games, and edit the menu ROM.

Usage:
    python web_app.py [--roms roms] [--host 127.0.0.1] [--port 8080] [--tcp-port 7654]
"""

import argparse
import io
import json
import os
import random
import re
import sys
import textwrap
import threading
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit

from flask import Flask, abort, flash, redirect, render_template, request, send_file, url_for

from sc_server import DEFAULT_PORT, ROM_EXTENSIONS, GameLibrary, SegaChannelServer, add_arguments
from rom_patcher import (CATEGORY_WIDTH, LIST_WIDTH, MenuError, assign_categories, check_catalog,
                         clean, patch_rom, read_catalog, read_menu)

DATA_DIR = Path(__file__).resolve().parent.parent / 'data'     # never committed
UPLOAD_LIMIT = 256 * 1024 * 1024

app = Flask(__name__)
app.secret_key = os.urandom(16)
app.config['MAX_CONTENT_LENGTH'] = UPLOAD_LIMIT


class State:
    library = None
    server = None           # None while stopped
    host = '127.0.0.1'
    tcp_port = DEFAULT_PORT


def start_server():
    State.server = SegaChannelServer(State.library, State.host, State.tcp_port)
    threading.Thread(target=State.server.serve, daemon=True).start()


@app.before_request
def refuse_other_sites():
    """There is no password, so keep other web pages in the browser from using this one."""
    host = urlsplit(request.host_url).hostname
    origin = request.headers.get('Origin')
    if State.host == '127.0.0.1' and host not in ('127.0.0.1', 'localhost'):
        abort(403)
    if request.method == 'POST' and origin and urlsplit(origin).netloc != request.host:
        abort(403)


# --- Server tab ---

@app.route('/')
def server_page():
    return render_template('server.html', page='server', state=State, library=State.library)


@app.route('/server/<action>', methods=['POST'])
def server_action(action):
    if action == 'start' and not State.server:
        try:
            start_server()
        except OSError as error:
            flash(f'Cannot listen on port {State.tcp_port}: {error}', 'error')
    elif action == 'stop' and State.server:
        State.server.close()
        State.server = None
    return redirect(url_for('server_page'))


@app.route('/queue', methods=['POST'])
def queue():
    game_id = request.form.get('game_id', 0, type=int)
    State.library.queued_id = game_id if game_id in State.library.games else 0
    return redirect(url_for('server_page'))


# --- Games tab ---

@app.route('/games')
def games_page():
    return render_template('games.html', page='games', library=State.library,
                           extensions=','.join(sorted(ROM_EXTENSIONS | {'.zip'})))


@app.route('/games/rescan', methods=['POST'])
def rescan():
    State.library.scan()
    flash(f'{len(State.library.games)} games found')
    return redirect(url_for('games_page'))


@app.route('/games/upload', methods=['POST'])
def upload():
    folder = State.library.folder
    folder.mkdir(parents=True, exist_ok=True)
    added = 0
    for file in request.files.getlist('roms'):
        name = PureWindowsPath(file.filename or '').name    # splits on / and \
        if not name:
            continue
        if Path(name).suffix.lower() not in ROM_EXTENSIONS | {'.zip'} or re.search(r'[\0-\x1f<>:"|?*]|^\.', name):
            flash(f'{name} is not a game file', 'error')
            continue
        try:
            with open(folder / name, 'xb') as out:
                file.save(out)
            added += 1
        except FileExistsError:
            flash(f'{name} is already there', 'error')
        except OSError as error:
            flash(f'Cannot save {name}: {error}', 'error')
    State.library.scan()
    flash(f'{added} files added')
    return redirect(url_for('games_page'))


@app.route('/games/delete', methods=['POST'])
def delete():
    """By file name: ids may have moved since the page was loaded."""
    name = request.form.get('name')
    game_id = State.library.find_file(name)
    if game_id:
        try:
            State.library.games[game_id]['path'].unlink()
            flash(f'Deleted {name}')
        except OSError as error:
            flash(f'Cannot delete {name}: {error}', 'error')
        State.library.scan()
    return redirect(url_for('games_page'))


# --- Menu tab ---

def load_menu():
    """Return (menu ROM, catalog), or (None, None) before one was uploaded."""
    try:
        rom = (DATA_DIR / 'menu.bin').read_bytes()
        return rom, json.loads((DATA_DIR / 'catalog.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None, None


def save_catalog(rom, catalog):
    """Save the catalog in the order of the ROM's categories, cut to what fits on screen."""
    check_catalog(catalog)
    menu = [c for c in read_menu(rom) if c['games']]
    by_slot = {id(slot): wanted for wanted, slot in assign_categories(menu, catalog) if slot}
    result = []
    for slot, original in zip(menu, read_catalog(rom)['categories']):
        wanted = by_slot.get(id(slot), original)
        games = [{'title': clean(g['title'])[:LIST_WIDTH].rstrip(), 'description': clean(g.get('description', ''))}
                 for g in wanted['games'][:len(slot['games'])]]
        result.append({'name': clean(wanted['name'])[:CATEGORY_WIDTH].rstrip() or original['name'],
                       'games': games or original['games']})
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / 'catalog.json').write_text(json.dumps({'categories': result}, indent=2), encoding='utf-8')


@app.route('/menu')
def menu_page():
    rom, catalog = load_menu()
    if not rom:
        return render_template('menu.html', page='menu', categories=None)
    library = State.library
    categories = []
    for slot, category in zip([c for c in read_menu(rom) if c['games']], catalog['categories']):
        rows = []
        for game in category['games']:
            game_id = library.find(game['title'])
            rows.append({**game, 'found': library.games[game_id]['path'].name if game_id else None,
                         'assigned': library.assigned.get(game['title'].lower(), '')})
        rows += [{}] * (len(slot['games']) - len(rows))
        categories.append({'name': category['name'], 'rows': rows})
    return render_template('menu.html', page='menu', categories=categories, library=library,
                           category_width=CATEGORY_WIDTH, list_width=LIST_WIDTH)


@app.route('/menu/upload', methods=['POST'])
def menu_upload():
    file = request.files.get('rom')
    rom = file.read() if file else b''
    try:
        catalog = read_catalog(rom)
    except MenuError as error:
        flash(str(error), 'error')
        return redirect(url_for('menu_page'))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / 'menu.bin').write_bytes(rom)
    save_catalog(rom, catalog)
    return redirect(url_for('menu_page'))


@app.route('/menu/save', methods=['POST'])
def menu_save():
    rom, _ = load_menu()
    if not rom:
        return redirect(url_for('menu_page'))
    form, catalog, assigned = request.form, {'categories': []}, {}
    for c, name in enumerate(form.getlist('category')):
        games = []
        for title, description, file in zip(form.getlist(f'title{c}'), form.getlist(f'description{c}'),
                                            form.getlist(f'file{c}')):
            title = clean(title)[:LIST_WIDTH].rstrip()
            if title:
                games.append({'title': title, 'description': description})
                if file:
                    assigned[title] = file
        catalog['categories'].append({'name': name, 'games': games})
    save_catalog(rom, catalog)
    for title, file in list(assigned.items()):
        if not State.library.find_file(file):
            flash(f'{file} is not in your game folder', 'error')
            del assigned[title]
    State.library.assign(assigned)
    flash('Saved')
    for warning in patch_rom(*load_menu())[1]:
        flash(warning)
    return redirect(url_for('menu_page'))


@app.route('/menu/fill', methods=['POST'])
def menu_fill():
    """Fill the menu with random games from the library."""
    rom, catalog = load_menu()
    library = State.library
    if not rom or not library.games:
        flash('Add a menu ROM and some games first', 'error')
        return redirect(url_for('menu_page'))
    picks = random.sample(list(library.games.values()), len(library.games))
    assigned = {}
    for category, slot in zip(catalog['categories'], [c for c in read_menu(rom) if c['games']]):
        games = []
        while picks and len(games) < len(slot['games']):
            info = picks.pop()
            title = re.sub(r'^(.*?), (The|A)\b', r'\2 \1', info['title'])
            if len(title) > LIST_WIDTH:
                title = title.split(' - ')[0]
            title = textwrap.shorten(clean(title), LIST_WIDTH, placeholder='')
            if title and title not in assigned:
                games.append({'title': title})
                assigned[title] = info['path'].name
        category['games'] = games or category['games']
    save_catalog(rom, catalog)
    library.assign(assigned)
    return redirect(url_for('menu_page'))


@app.route('/menu/import', methods=['POST'])
def menu_import():
    rom, _ = load_menu()
    file = request.files.get('catalog')
    if rom and file:
        try:
            save_catalog(rom, json.loads(file.read().decode('utf-8-sig')))
        except ValueError as error:
            flash(f'Cannot use this catalog: {error}', 'error')
    return redirect(url_for('menu_page'))


@app.route('/menu/catalog.json')
def menu_export():
    rom, _ = load_menu()
    return send_file(DATA_DIR / 'catalog.json', as_attachment=True) if rom else abort(404)


@app.route('/menu/patched.bin')
def menu_download():
    rom, catalog = load_menu()
    if not rom:
        abort(404)
    return send_file(io.BytesIO(patch_rom(rom, catalog)[0]), as_attachment=True, download_name='sega_channel.bin')


def main():
    parser = argparse.ArgumentParser(description='Sega Channel game server with a web page')
    add_arguments(parser)
    parser.add_argument('--port', type=int, default=8080, help='port of the web page (default: 8080)')
    parser.add_argument('--tcp-port', type=int, default=DEFAULT_PORT,
                        help=f'port for the emulator (default: {DEFAULT_PORT})')
    args = parser.parse_args()

    State.library = GameLibrary(args.roms, DATA_DIR)
    State.host, State.tcp_port = args.host, args.tcp_port
    try:
        start_server()
    except OSError as error:
        sys.exit(f'Cannot listen on {args.host}:{args.tcp_port}: {error}')
    print(f'{len(State.library.games)} games in {args.roms}')
    print(f'Waiting for the emulator on {args.host}:{args.tcp_port}')
    print(f'Web page: http://{"localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host}:{args.port}',
          flush=True)
    app.run(host=args.host, port=args.port)


if __name__ == '__main__':
    main()
