# Server protocol

TCP, port 7654. Numbers are big-endian, text is ASCII. The client sends a
command byte with its data; the server answers, and the connection stays open
for the next command. It closes after 60 seconds without one.

| Command | Data | Answer |
|---|---|---|
| `01` CATALOG | | `01`, number of games (2), then per game: id (2), title length (1), title, ROM size (4) |
| `02` FETCH | id (2) | ROM |
| `05` PLAY | title length (1), title | ROM of the game with that title |
| `FF` PING | | `FF` |

A ROM is `02`, its size (4) and its bytes. Any command can answer with an
error instead: `FE`, message length (1), message.

The emulator only uses PLAY, with the title as the menu shows it. The server
sends, in this order:

1. the game queued on the web page, once;
2. the file chosen for this title in the web page's Menu tab;
3. the file whose name fits best (`tools/menu_matcher.py`).

Ids are positions in the game folder. They change when files are added, so
don't store them.

There is no login and no encryption. The server listens on `127.0.0.1`, which
only programs on the same computer can reach, unless you start it with
`--host`. Don't open it to the internet.
