# Sega Channel Revival

Sega Channel (1994 to 1998) sent Genesis games to your TV over the cable line:
an adapter in the cartridge slot, a new menu every month, about 50 games to pick
from. This project makes those menus work again. You start an original Sega
Channel menu ROM in an emulator, pick a title, and a small server on your
computer sends the game from your own collection.

![Browsing a Sega Channel menu, starting a game and returning to the menu](docs/hero.gif)

There are two parts: this repository (the Python server, its web page and the
menu patcher) and
[a Genesis Plus GX fork](https://github.com/sp00nznet/genesis-plus-gx-sega-channel)
that emulates the adapter.

## What works

| | |
|---|---|
| Menu ROMs from June 1995 to 1997 (US, Canadian, PAL) | Yes, 43 of the 44 tried. The dump known as 1997L restarts when you pick a game, patched or not |
| Picking a game starts the one with that title from your folder | Yes, and you can choose the file yourself |
| Your own categories, titles and descriptions in the menu | Yes, with the menu's graphics and music kept |
| Going back to the menu from a game | Yes, with Backspace |
| Saved games | Yes, one file per game |
| Menu ROMs from before June 1995, game guides, `SCMENU.BIN` | No |
| More games in a category than the original had | No, only the same number or fewer |
| News pages with pages of their own (contests in some 1996 menus) | No, they end in a "not in your game folder" message |
| A real Genesis with a real adapter | No, emulator only |

## Getting started

You need a Windows or Linux computer, a Sega Channel menu ROM, and Genesis games
that you own as ROM files (`.bin`, `.gen`, `.md`, `.smd`, or a `.zip` with one of
them). No ROMs are included, and this project can't help you find any.

### 1. Install the tools

**Windows:** install [Python](https://www.python.org/downloads/) 3.10 or later
and [MSYS2](https://www.msys2.org/). Then open **MSYS2 UCRT64** from the Start
menu and run:

```bash
pacman -S --needed git make mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-SDL2 mingw-w64-ucrt-x86_64-zlib
```

**Linux** (Debian, Ubuntu):

```bash
sudo apt install git build-essential libsdl2-dev zlib1g-dev python3-venv
```

### 2. Get both repositories and build the emulator

In the same window, on either system:

```bash
git clone https://github.com/sp00nznet/sega-channel
git clone --depth 1 https://github.com/sp00nznet/genesis-plus-gx-sega-channel
cd genesis-plus-gx-sega-channel/sdl
make -f Makefile.sdl2
```

This takes a few minutes and leaves `gen_sdl2` (`gen_sdl2.exe` on Windows) in
that folder. Keep the window open for step 5.

### 3. Start the server

Open a second window for the server. **Windows:** in PowerShell, go to the
`sega-channel` folder (MSYS2 puts it in `C:\msys64\home\<your name>`) and run:

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python server\web_app.py --roms "C:\path\to\your\games"
```

**Linux:**

```bash
cd sega-channel
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python server/web_app.py --roms /path/to/your/games
```

It prints how many games it found and where it listens:

```
12 games in C:\path\to\your\games
Waiting for the emulator on 127.0.0.1:7654
Web page: http://localhost:8080
```

Leave it running and open <http://localhost:8080>.

![The Server tab: running, with a small game folder](docs/server.png)

### 4. Put your games in the menu

1. On the **Menu** tab, choose your menu ROM and press **Open**. You see its
   lists, and for every title the file the server will send.
2. Change titles and descriptions as you like, or press **Fill with random games
   of mine**. Press **Save**.
3. Press **Download patched ROM** and move `sega_channel.bin` into the
   emulator's `sdl` folder.

You can skip this step and use the menu ROM as it is. Titles you don't have then
show a message when you pick them.

![The Menu tab with a patched game list](docs/server_menu.png)

### 5. Play

In the window from step 2:

```bash
./gen_sdl2 sega_channel.bin
```

The menu appears after about 15 seconds of introduction. F2 switches to full
screen. Then:

| Key | In the menu | On the controller |
|---|---|---|
| Arrows | Move | D-pad |
| F | Select | START |
| S | Back | B |
| A, D | | A, C |
| Backspace | | Leave the game, back to the menu |
| Esc | Quit | |

Pick a category with F, a game with F, and F again on **GAME**. The game starts
after a short loading screen. Backspace returns to the list you came from.

If you see "No Sega Channel server", the server from step 3 isn't running.

## More

**Other computers.** The server only accepts connections from its own computer.
To play from another one, start it with `--host 0.0.0.0` and set
`SC_SERVER_HOST` to the server's address before you start the emulator. There is
no password: anyone on your network can then use the web page, which can also
delete games. Don't open it to the internet.

**Any game, any time.** Queue a game on the web page's Server tab and it starts
at the next pick, whatever the title.

**Without the web page:**

```bash
python server/sc_server.py --roms games                     # only the game server
python tools/rom_patcher.py --rom menu.bin --list           # what is in a menu ROM
python tools/menu_matcher.py menu.bin games                 # which of your games it starts
python tools/rom_patcher.py --rom menu.bin --catalog tools/example_catalog.json --output sega_channel.bin
```

`--export` writes a ROM's own list as a catalog you can edit.

**How it works:** [the menu format](docs/menu_format.md),
[the server protocol](docs/protocol.md) and [what the menus tell us about the
adapter](docs/hardware_map.md). `python -m unittest discover tests` checks the
server and the patcher with made-up data.

## Credits

The menus survive because people saved them. Thanks to the
[Video Game History Foundation](https://gamehistory.org/segachannel/), whose
article tells the whole story, and to:

- Michael Shorrock, former Vice President of Programming at Sega Channel, who
  donated his collection
- Ray ("Sega Channel Guy"), who found former staff and their backup tapes
- Chuck Guzis of Sydex, who read the tapes (in memoriam)
- RisingFromRuins and Nathan Misner (infochunk), who worked out the data formats
- Dustin Hubbard (Hubz) of Gaming Alexandria
- [Sega Retro](https://segaretro.org/), [The Cutting Room
  Floor](https://tcrf.net/) and Hidden Palace, for their documentation

Pacific SoftScape wrote the original menu software. The emulator is
[Genesis Plus GX](https://github.com/ekeeke/Genesis-Plus-GX) by Eke-Eke, based on
Charles MacDonald's Genesis Plus.

## License

This repository is under the [MIT License](LICENSE). The emulator fork is not: it
keeps the license of Genesis Plus GX, which doesn't allow commercial use.

Sega, Genesis and Sega Channel are trademarks of Sega. This project has no
connection with Sega.
