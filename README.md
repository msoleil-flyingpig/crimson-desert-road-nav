# Crimson Desert road navigation overlay

A small minimap for single-player Crimson Desert that draws the real roads and a
route to the red X you place on the world map.

**User guide:** [English](GUIDE.md) · [简体中文](GUIDE.zh-CN.md)

> Unofficial fan tool, not affiliated with or endorsed by Pearl Abyss. This is unofficial
> content which contains copyrighted materials and IP from Pearl Abyss, and is not
> official/endorsed content. Free, for personal and non-commercial use.
> **It works with game version 1.14.00 (exe 1.0.0.2079) only.** It checks the
> version and refuses to connect to any other build.
> **The newer 2.07 versions, current on Steam in December 2026, are not supported.**
> Check your game version before you download.

## What it does

- Round minimap with the game's road network, your position and your red X
- Compass marks and temperature gauge like on the game's own minimap (can be switched off).
- Optional: ores and plants to gather, chosen by kind. The signs show where they grow, not whether they were just taken.
  Some icons were matched by appearance and may be swapped: ruby and redstone; diamond, whitestone and silver; rubber and jijeongta.
- Optional, off by default because they are spoilers: all treasure chests, and the Abyss gates, islands and ruins.
  A small arrow means the place is much higher or lower. A chest that the game shows as opened when you pass it gets
  the game's white open-chest icon and is remembered; until then every chest is drawn closed. The memory is one
  for all saves (`opened_chests` in `settings.json`).
  On the Abyss islands there are no roads, so the route is a straight line.
- Length of the route along the roads, and the straight-line distance and direction to the marker.
- Route along the roads, with the remaining distance. Solid line: road. Dashed
  line: open ground, where you have to find your own way
- The game's own icons for the red X, shops, workshops, camp fires, animals, villagers
  and so on, up to about 100 units away, read from your installation while it runs
- Signs of one kind that would cover each other become one with a number; enemies, horses,
  companions and quest signs always stay apart
- Horses in orange, at every zoom; pets and other animals in green
- Enemies as red diamonds. A blue ring marks companions and a gold ring people with a
  quest sign; both go by the name of the icon sheet and are not confirmed in play yet
- Zoom from 30 units, like the game's own minimap, to 2000. It widens by itself when you
  ride fast. Double-click the minimap to see the whole route
- Rivers, lakes, the sea and mountain areas under the roads
- Arrival time from your own travel speed, and the next junction: "Turn left in 120"
- Guarded areas (castles, manors, police and army grounds) are shown in dark red, and routes go
  around them when there is a reasonable way. Can be switched off
- New route when you leave the old one or move the X
- Turns together with the game's own minimap; the player arrow shows where your
  character faces. "Same zoom" also copies its scale (very close, about 30 units)
- Only visible while you are in the game: hidden when you switch away or minimize it
- 9 languages: English, 简体中文, Español, Français, Deutsch, Português (Brasil),
  Русский, 日本語, 한국어

## Read this first

- The tool only reads the memory of the running game. It opens the game without any
  right to write to it, so it cannot change your game or your save.
- Antivirus programs may complain, because the tool reads another program's memory.
- For single-player use only.
- **Use it at your own risk.** The game's
  [user agreement](https://store.steampowered.com/eula/3321460_eula_0) restricts reverse
  engineering, collecting data from the game and programs that imitate its functions
  (section 5). Pearl Abyss has not approved this tool. Read the agreement and decide for yourself.
- No game files are changed, and none are included here. The road data, the
  water and mountain layers, the places and all icons are read from your own installation;
  they belong to Pearl Abyss.

## How to use it

1. Unpack `CrimsonDesertNav.zip` completely, then open `CrimsonDesertNav.exe` in it.
   Nothing has to be installed. The program is not signed, so Windows may warn about an
   unknown publisher. From the source files instead: install
   [Python 3.12](https://www.python.org/downloads/) and open `nav_test.pyw`.
2. Set the game to borderless window and load your save.
3. After each start of the game, finding its map takes about 10 to 15 seconds. The place is
   then remembered until you close the game.
4. On the first start, choose your language. You can change it later in the window.
5. Place a red X on the world map. The route appears.

Drag the minimap to move it, and scroll on the minimap to zoom.

Settings and a log are kept in `%LOCALAPPDATA%\CrimsonDesertNav` (from source: beside the
files). The log holds your positions in the game, nothing else is recorded and nothing is
sent anywhere.

## Limits

- Routes are chosen by length. They do not avoid enemies, and they leave out roads
  that the game marks as conditional.
- The game's files do not say when an area is closed to you: that can depend on the story. Castles,
  manors, police and army grounds are avoided by their names. Other places where guards attack are not
  known, and a marker inside a guarded area still leads you in.
- Dashed parts only avoid steep height differences. Crossing water counts
  as a long detour, so bridges are preferred. Walls are not known.
- It follows your own red X, not quest or bounty icons.

## Translations

Each language is one file in `languages/`. The translations have not been checked by
native speakers, so corrections are welcome. To add a language, copy a file, change
`_name` and the texts on the right, and keep the `{placeholders}`.

## Build the program

See the top of `build_exe.py`. The result is `dist/CrimsonDesertNav.zip`.

## Tests

    python test_core.py "<game folder>\bin64\CrimsonDesert.exe"
    python test_formats.py "<game folder>\0008\1.paz"
    python test_ui.py

`test_core.py` only reads the game's files and uses made-up memory. None of the tests touches a running game.

## Credits

- [CD TomTom Arrow](https://github.com/Korreca/cd-tomtom-arrow) by Korreca (GPL v3):
  the idea of guiding to the marker and the way to find the position
- [crimson-desert-navigation-mod](https://github.com/snyderb-de/crimson-desert-navigation-mod)
  by snyderb-de: the layout of the road file and of the game's minimap object was
  learned from this project. The facts are written down in [FORMAT.md](FORMAT.md);
  `roadfile.py` and `gamemap.py` were written from that description alone
- [CD Companion](https://github.com/andreikapica-dot/CD_Companion) by
  andreikapica-dot: hints for the position addresses

Most of this code was written with an AI assistant and tested in the game by its user.

## License

GNU General Public License, version 3 or later. See [LICENSE](LICENSE).
