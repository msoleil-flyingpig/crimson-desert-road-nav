# Data formats (game 1.14.00, exe 1.0.0.2079)

Facts only: where things are and what they mean. No code. Everything is little-endian;
u16/u32/u64 are unsigned, f32 is a 32-bit float, offsets are in bytes.

## 1. Road file

The game folder contains `0008/1.paz`. An uncompressed road file begins at offset 0 of it;
unrelated data follows. The first 16 MiB are more than enough.

File start: u32 version (46 in this game; 47 has the same layout), 16 bytes unknown, u32
number of layers, then the layers one after another. The first is `worldmaproad`, the
second `wagon`. Only the first is needed.

A text is a u32 length followed by that many ASCII bytes, without terminator.
An id list is a u32 count followed by that many u32 ids.

A layer is: its name (text); u32 count + link records; u32 count + road records;
u32 count + node records. The next layer's name follows immediately, so reaching
the text `wagon` exactly there proves that all sizes were read correctly.

- Link record: u32, id list, id list, 1 byte. Meaning unknown; not needed.
- Road record: 26 bytes unknown; u32 id of the first node; u32 id of the last node; id list
  of the nodes in between, in order; 4 bytes unknown; 1 byte that is 0 or 1. When it is 1,
  33 more bytes follow, and the road only exists under some game condition.
- Node record: u32 id (unique); f32 x, y, z (y is height); 8 bytes unknown; id list (not
  needed).

In this game: 43645 nodes, 19338 roads, 124 of them conditional. Coordinates are world
units and stay within +-100000.

## 2. Player's position

Three f32 (x, y, z) in the game's memory. They are 0, 0, 0 while no save is loaded.

## 3. Minimap object in memory

All offsets of classes are relative to the base of the game's main module. An object begins
with a u64 pointer to its class table ("vtable").

| Class name (compiler type name) | vtable at base + |
|---|---|
| `.?AVUIGamePlayControlRootMiniMap@uiCommonScript@pa@@` (minimap) | 0x4C21220 |
| `.?AVUIGamePlayControlCommon_MiniMapIconCanvas@uiCommonScript@pa@@` (canvas) | 0x4C20E48 |
| `.?AVUIGamePlayControlCommon_MiniMapIcon@uiCommonScript@pa@@` (icon) | 0x4C20918 |

The name can be looked up from a vtable (standard 64-bit MSVC run-time type information):
the u64 just before the vtable points to a record; the u32 at +12 of that record, plus the
module base, is the address of the type descriptor; its zero-terminated name is at +16.

The minimap object lives somewhere in private read-write memory, 8-byte aligned. One exists
while a save is loaded. Loading another save replaces it. Freed copies can remain in memory.

Minimap members:

| Offset | Content |
|---|---|
| 0x238 | array of icon rows |
| 0x248 | array of icon rows, as shown now; characters near the player are only here |
| 0x330 | player position, 3 x f32 |
| 0x3F8 | pointer to the terrain view (a UI element) |
| 0x448 | pointer to the canvas object |

An array member is: u64 pointer to the items, u32 count, u32 capacity.

Icon row (32 bytes): 8 bytes unknown, u32 kind at 8, 4 bytes unknown, array of icon
pointers (u64 each) at 16. A row holds one kind only. Several rows can have the same kind.

| Kind | Meaning |
|---|---|
| 12 | characters, the player included |
| 20 | markers the player placed on the world map (red X) |

Icon members: u16 flags at 0xDE; position 3 x f32 at 0xE0; u64 pointer to the owning
minimap at 0x110; pointer to its picture (a UI element) at 0x118.

- Characters: the flags are the number of an icon (0 player; 0x18 enemy, a red diamond on
  the game's map; 0x66 villager, a white dot; 0x7E cat; 0xAD lizard; 0x160 post; 0xB9 shows no
  picture, often because a shop sign stands in the same spot; 0x16 seen once among enemies).
  Minimap member 0x248 also holds rows of kind 1 (people with a trade), 14 (places) and 17.
- Picture of an icon: UI element, pointer at 0xA8 (style), pointer at 0x38 (list of layers).
  First layer: 0x18 points to the file name (u64 address, u32 size); 0x58 holds left, top,
  width and height as f32. Sheets are DXT5 pictures `ui/texture/cd_icon_map_*.dds`.
- Red X: flags 3 is the current one. Other values, such as 1, are leftovers of old markers.
- The player's own icon has flags 0 and the position from the minimap's member 0x330.
  The two are not updated at the same instant: while the player moves they can differ by
  up to about 2 units. Nearer candidates are the better match.
- Fast travel moves the player thousands of units while the same minimap object stays in
  use. Its position and the player's position (section 2) then disagree for a moment, and
  section 2 can read 0, 0, 0 for some seconds during loading.

UI element: the u64 at 0x48 points to a 4x4 f32 matrix, its transform to the screen. Screen
y points down. The first two values are where the element's right-pointing axis goes; values
4 and 5 are where its downward axis goes. Here it is always a pure turn plus an equal zoom.

- The game turns its map with the camera: map turn (clockwise) = -(camera heading).
- Heading 0 looks along +z, 90 along +x.
- The picture of the player's own icon turns with the character. Its clockwise turn on screen
  = (direction the character faces) - (camera heading).
- The terrain view shows 256 world units across the round map's width at zoom 1.

Example: map turn -175.94, zoom 4.2667, picture turn -176.4: camera heading 175.94,
character facing -0.46, visible radius 30 units.

## World map layers (0012, `ui/texture/image/worldmap`)

`cd_worldmap_<layer>_sdf_32768x32768_<column>_<row>.dds`: 16 x 16 squares per layer
(`land`, `land_2`, `mountain`, `road`, `abyss_hex`; also `cd_worldmap_blur_height_<column>_<row>`,
contour lines). 512 x 512, one byte per pixel, then smaller copies. The u32 values at 32 are the
stored sizes of the first four copies; the first copy is packed with LZ4, the others are plain.
A square without detail is a plain 8 x 8 picture in one shade.

The whole map covers x -16384..3072 (columns, west to east) and z 8192..-11264 (rows, north to
south): 1216 units per square. Found by matching the road layer with the road points.
Shades are distances to an outline at 128: `land` is brighter on dry ground.

## Temperature gauge
Minimap member 0x380 is the UI element that holds the whole minimap. An element's children are an array
(address, count, capacity) at +0x30; +0x68 points to its name (address, u32 size). The path is
MinimapDisplayWrap / TemperatureGaugeContainer / TemperatureGauge / TemperatureGauge.TemperatureGaugeBackground.
Its children TemperatureGauge.TemperatureCurrentGaugeTip and ...GoalGaugeTip are the pointers; their matrix
gives the angle, clockwise from the right-hand side.

## Table of places (0008, levelgimmicksceneobjectinfo)

The layout is described at the top of `places.py`. It was worked out from the game's own files.

## Regions
Tables in the folder of the places table. `regioninfo.pabgh`: u16 count, then u16 key and u32 position
for each region. A region in `regioninfo.pabgb`: u16 key, name (text), other values; the u16 just before
the only f32 -1.0 is its number in the picture (0: not in the picture; some numbers are shared).

`bitmapposition.pabgh`: u16 count, then u32 key and u32 position for each of 7 pictures. A picture in
`bitmapposition.pabgb`: u32 key, name (text), 2 bytes, u32 width, u32 height (2048), 1 byte, 1 byte that is 1 when values have
two bytes, 1 byte, then the low bytes and, if so, the high bytes. Each half: u32 count + that many u32 (positions
for jumping ahead), u32 number of runs, then value (u8) and length (u8) of each run. At the end: f32 centre x -6144,
centre z -1024, 10 units per cell, height 1450, 1 byte. Rows go from north to south.

- `Bitmap_Region`: region numbers. Demeniss Castle is 0xD3D8.
- `Bitmap_Region_Crime`: 255 where the law applies, that is all towns and farms. Not the closed areas.
