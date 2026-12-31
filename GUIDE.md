# User guide

[简体中文](GUIDE.zh-CN.md) · For Crimson Desert **1.14.00**, Windows, single-player

This is an unofficial fan tool. It adds a second minimap that draws the real roads and a
route to your red X. It only reads the game's data and never changes the game or your save.

> **Newer game versions, including 2.07 (current on Steam in December 2026), are not
> supported.** The tool refuses to connect to them. Check your game version before you download.

## 1. First start

1. Download [CrimsonDesertNav.zip](https://github.com/msoleil-flyingpig/crimson-desert-road-nav/raw/download/CrimsonDesertNav.zip)
   and **unpack it completely** into a folder. Do not start it from inside the zip.
2. Open `CrimsonDesertNav.exe` in that folder. Nothing has to be installed.
3. Choose your language. You can change it later at the top right of the window.
4. In the game's display settings, choose **borderless window**.
5. Load your save and wait 10 to 15 seconds. The minimap appears.

It does not matter whether you start the game or the tool first.

> The program is not signed, so Windows may warn about an unknown publisher. Antivirus
> programs may complain too, because it reads another program's memory. Only download it from
> the address above. If in doubt, do not run it, or read the source code first.

## 2. Navigate

1. Open the game's world map and place a **red X** where you want to go.
2. Go back to the game and follow the **aqua line** on the minimap.
3. If you leave the route or move the X, a new route is calculated.
4. To stop, remove the red X from the world map.

The tool follows only your own red X, not quest or bounty targets. To go there, place an X on them.

The text below the minimap:

| Text | Meaning |
|---|---|
| Route 850 · 3 min | Distance left along the route, and the arrival time at your recent speed |
| Turn left in 120 | What to do at the next junction; turns aqua when you are close |
| Direct 600, with an arrow | Straight-line distance and direction to the X |

Distances are in the game's own coordinate units.

## 3. Lines and colours

| Looks like | Meaning |
|---|---|
| Solid aqua line | Route along a road |
| Dashed aqua line | No road here; find your own way |
| Grey lines | Other roads |
| Blue areas | Rivers, lakes and the sea |
| Brown areas | Mountains |
| Dark red areas | Guarded: castles, manors, police and army grounds. Routes avoid them when they can |

## 4. Signs

| Looks like | Meaning |
|---|---|
| Arrow in the middle | You; it points where your character faces |
| Red X | Your destination. When far away it stays at the rim and shows the direction |
| Red diamond | Enemy |
| Orange horse head | Horse. Other people's horses may look the same |
| Green animal head | Pets and other animals |
| Blue ring | Companion (not confirmed in play yet) |
| Gold ring | Person with a quest sign (not confirmed in play yet) |
| Small dot | Other people |
| Number at the lower right | Several signs of one kind were too close and became one. Zoom in to separate them |
| Small triangle beside a sign | The place is much higher or lower than you |
| White open chest | A chest that was already opened |

Shops, workshops, camp fires and so on use the game's own icons. People and shops appear up to
about 100 units away. When the map is zoomed far out, only enemies, horses and the places you chose
to show (chests, ores and so on) remain.

## 5. Move and zoom the minimap

- **Move**: drag the minimap. Its place is remembered.
- **Zoom**: point at the minimap and scroll.
- **See the whole route**: double-click the minimap. Double-click again to go back.

If the game holds your mouse, press Alt+Tab to switch to the tool's window first.

The minimap hides when you switch to another program or minimize the game, and comes back with the game.
You can minimize the tool's window, but **do not close it**: that ends the tool.

## 6. Options

| Option | Default | What it does |
|---|---|---|
| Show minimap | on | Main switch |
| North up | off | When off, the map turns with the camera |
| Same zoom as the game's minimap | off | As close as the game's own minimap; scrolling then has no effect |
| Show nearby characters and places | on | Enemies, horses, animals, shops and so on |
| Show water and mountains | on | Colours under the roads |
| Zoom out when moving fast | on | See further while riding |
| Show compass and temperature | on | Compass marks and the temperature arc. North stays visible when this is off |
| Show all treasure chests | off | **Spoiler** |
| Show Abyss islands and ruins | off | **Spoiler** |
| Avoid castles, manors and police areas | on | Routes go around guarded areas, which are shown in dark red |
| Ores to show, Plants to show | none | Tick the kinds you want, or all at once |

## 7. Questions

**It keeps saying "Waiting for the game..."**
Check that the game itself is running, not just its launcher.

**"Different game build"**
After a game update the tool refuses to connect until the tool is updated too.

**"Cannot open the game process"**
If the game runs as administrator, the tool must as well. Close the tool, right-click it and choose
"Run as administrator".

**Connected, but there is no minimap**
Load a save, wait 15 seconds, use borderless window, and check that "Show minimap" is ticked.

**There is a minimap, but no route**
Look at "Marker position" in the tool's window. If it says "Searching for the map...", wait a little.
If it says "No red X on the map", place the X again.

**The route is a straight dashed line**
There is no usable road nearby. This is normal on the Abyss islands, which have no roads.

**I was attacked in a place that is not dark red**
Guarded areas are recognised by name, and the game's files do not say when the story closes a place,
so some are missing.

**A chest is shown as open but is not, or the other way round**
The tool learns the state of a chest when you pass it. All saves share one memory, so it can be wrong
after changing saves; it is corrected when you pass the chest again.

**There is no ore or plant at the sign**
Signs show where they grow, not whether they are there now. Some similar icons may also be swapped:
ruby and redstone; diamond, whitestone and silver; rubber tree and Jijeongta leaf.

## 8. Data and removal

Settings and a log are kept in `%LOCALAPPDATA%\CrimsonDesertNav`. The log mainly holds your positions in
the game, and nothing is sent anywhere.

To remove the tool, close it and delete both the unpacked folder and the folder above.

## Before you use it

Use it at your own risk. The game's [user agreement](https://store.steampowered.com/eula/3321460_eula_0)
(section 5) restricts tools of this kind, and Pearl Abyss has not approved this one. It is not
affiliated with Pearl Abyss and is for personal, non-commercial use only.
