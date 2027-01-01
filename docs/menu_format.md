# Menu ROM format

How the Sega Channel menu ROMs store their lists. Worked out on dumps of the
monthly menus from June 1995 to 1997 (US, Canadian and PAL);
`tools/rom_patcher.py` reads and changes these structures. All numbers are
big-endian, and all pointers are absolute: a pointer is also a file offset.

The program is in the first megabyte and the menu's data starts at `$100000`.
The data is a tree of *nodes*: one per screen, each with a script that draws it
and a table of the items you can select.

## Node

The root node, the "Now Playing" screen, is at `$100400`.

| Offset | Size | Meaning |
|---|---|---|
| +$00 | long | Start of the script that draws the screen |
| +$04 | long | End of that script |
| +$08 | long | Table of item pointers, one long each |
| +$10 | byte | Columns |
| +$11 | byte | Rows visible at once |
| +$12 | byte | Number of items |
| +$13 | byte | Rows per column |

| Screen | Items |
|---|---|
| Categories (the root) | one per category |
| A category | one per game or news page |
| A game's page | two, GAME and HELP, or three for a game sent in parts. News pages usually have none |
| Loading screen | none |

## Item

| Offset | Size | Meaning |
|---|---|---|
| +$00 | long | Display script, starts with `$0428` |
| +$04 | long | State without the cursor, in that script |
| +$08 | long | State with the cursor, in that script |
| +$0C | long | Title command: `$041C $0308`, then the original title |
| +$10 | long | Node this item opens |
| +$14 | word | Flags, among them the rating shown for a game |

Each of the two cursor states has `$02E4 $0278` and a pointer to the title.
Those pointers decide what is drawn, so a title can move anywhere in the ROM.
Titles end with a zero byte and are centered with spaces. In a list that scrolls,
spaces fill the full 29 characters, because each title is drawn over another.

## Game pages

In a page's script, this sequence draws a text:

    $0254 width height column row $024E pointer

Row 3 is the title; the description is at row 9 or lower. The Canadian menu has
four of each, one per language, stored one after the other. A few pages have
no title in the script because their picture contains it; the patcher reports those.

The loading screens behind GAME and HELP show the title in the same way.

## What fits

| Text | Characters |
|---|---|
| Category | 15 |
| Title in a list | 29 |
| Title on a page | 26 |
| Description | 10 lines of 22 |

The patcher writes a text over the old one when it fits. Otherwise it uses the
end of the ROM, which is filled with `$FF`, or space left by shorter texts.
Lists can get shorter (items and rows in the node) but not longer. A category's
heading is a picture, and the rating and number of players belong to the
original game; the patcher leaves them alone.

## Where the menu is

The menu keeps a stack in 68K RAM, at the same address in every menu tried:

| Address | Size | Meaning |
|---|---|---|
| `$FFF750` | word | Address of the current entry |
| `$FFF752` | 8 bytes each | Entries: node (long), first visible row (byte), selected item (byte), zero (word) |

Entry 0 is the category screen, 1 a list, 2 a game's page and 3 the loading
screen. The emulator watches it to see that a game was picked, and reads the
title through the node and selected item of entry 1.

## Not supported

`rom_patcher.py --list` refuses what it does not know: the menus before June
1995, the separate game guides and the `SCMENU.BIN` files, which hold only the
data part and for another version of the program.
