"""Areas where guards may attack: castles, manors, police and army grounds. Read from the installed game.

The table `regioninfo` names all regions and gives each a number; the picture `Bitmap_Region`
in the table `bitmapposition` holds that number for every 10 x 10 units of the world (see
FORMAT.md). The game does not say here when an area is really closed: that can depend on the
story. So these areas are avoided, not forbidden.
"""
import collections
import math
import re
import struct

import gameicons
import places

GUARDED = re.compile(r".*_[A-Za-z]*(Castle|Police|ArmyBase|Armory|Manor(_[A-Za-z]+)?)")
TABLES = b"regioninfo", b"bitmapposition"
SIZE, UNIT, LEFT, TOP = 2048, 10.0, -16384.0, 9216.0
PLACEMENT = struct.pack("<4f", -6144, -1024, UNIT, 1450)    # centre x and z, units per cell, height of the sky
CELL = 256.0


class ZonesError(Exception):
    pass


def load(game_dir):
    try:
        files = {name: rest for name, *rest in gameicons.entries(game_dir, places.FOLDER, "0008")
                 if name.rsplit(b".", 1)[0] in TABLES}
        index, data, maps_index, maps = (places._file(game_dir, *files[t + end]) for t in TABLES for end in (b".pabgh", b".pabgb"))
        return Zones(guarded_rows(region_numbers(index, data), region_map(maps_index, maps)))
    except (OSError, struct.error, IndexError, KeyError, gameicons.IconError, places.PlacesError) as e:
        raise ZonesError(f"the table of regions could not be read: {e!r}") from e


def region_numbers(index, data):
    """{region name: its number in the picture}"""
    count = struct.unpack_from("<H", index)[0]
    if len(index) != 2 + 6 * count:
        raise ZonesError("the index of regions has an unexpected format")
    starts = sorted((at, key) for key, at in struct.iter_unpack("<HI", index[2:]))
    out = {}
    for (at, key), end in zip(starts, [at for at, _ in starts[1:]] + [len(data)]):
        if struct.unpack_from("<H", data, at)[0] != key:
            raise ZonesError("the table of regions has an unexpected format")
        name, at = places._text(data, at + 2)
        mark = data.find(b"\0\0\x80\xbf", at, end)              # -1.0 follows the number
        if mark >= at + 2:                                      # a few regions have no number
            out[name] = struct.unpack_from("<H", data, mark - 2)[0]
    if len(out) < .9 * count:
        raise ZonesError("too many regions have no number")
    return out


def region_map(index, data):
    """The region number of every cell, west to east and north to south."""
    count = struct.unpack_from("<H", index)[0]
    if len(index) != 2 + 8 * count:
        raise ZonesError("the index of region pictures has an unexpected format")
    starts = sorted(at for _, at in struct.iter_unpack("<2I", index[2:]))
    for at, end in zip(starts, starts[1:] + [len(data)]):
        name, at = places._text(data, at + 4)
        if name == "Bitmap_Region":
            break
    else:
        raise ZonesError("the region picture is missing")
    if struct.unpack_from("<2I", data, at + 2) != (SIZE, SIZE) or data[at + 11] != 1 or data[end - 17:end - 1] != PLACEMENT:
        raise ZonesError("the region picture has an unexpected format")
    at, halves = at + 13, []
    for _ in range(2):                                          # low bytes, then high bytes
        at += 4 + 4 * struct.unpack_from("<I", data, at)[0]     # a table for jumping ahead, not needed
        runs = struct.unpack_from("<I", data, at)[0]
        packed, at = data[at + 4:at + 4 + 2 * runs], at + 4 + 2 * runs
        if at > end or sum(packed[1::2]) != SIZE * SIZE:
            raise ZonesError("the region picture is damaged")
        halves.append(b"".join(bytes((value,)) * n for value, n in zip(packed[::2], packed[1::2])))
    return halves


def guarded_rows(numbers, halves):
    """[(row, first column, column behind the last)] of all guarded cells."""
    owners = collections.Counter(numbers.values())
    wanted = {n for name, n in numbers.items() if GUARDED.fullmatch(name) and n and owners[n] == 1}
    low, high = halves
    out = []
    for n in wanted:
        cell, at = bytes((n & 255,)), -1
        found = []
        while (at := low.find(cell, at + 1)) >= 0:              # ends: at grows with every step
            if high[at] == n >> 8:
                found.append(at)
        for at in found:
            row, column = divmod(at, SIZE)
            if out and out[-1][0] == row and out[-1][2] == column:
                out[-1][2] += 1
            else:
                out.append([row, column, column + 1])
    if not out:
        raise ZonesError("no guarded area was found")
    return out


class Zones:
    def __init__(self, rows):
        self.cells, self.boxes = set(), collections.defaultdict(list)
        for row, first, end in rows:
            self.cells.update((column, row) for column in range(first, end))
            box = LEFT + first * UNIT, LEFT + end * UNIT, TOP - (row + 1) * UNIT, TOP - row * UNIT
            self.boxes[int(box[0] // CELL), int(box[2] // CELL)].append(box)

    def inside(self, x, z):
        return (int((x - LEFT) // UNIT), int((TOP - z) // UNIT)) in self.cells

    def crossed(self, a, b):
        """How many units of the straight line between two (x, z) spots are guarded."""
        length = math.dist(a, b)
        n = max(1, math.ceil(length / (UNIT / 2)))
        hits = sum(self.inside(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1))
        return length * hits / (n + 1)

    def near(self, x, z, radius):
        """Guarded strips (x0, x1, z0, z1) touching the square around (x, z)."""
        return [q for i in range(int((x - radius) // CELL) - 2, int((x + radius) // CELL) + 1)
                for j in range(int((z - radius) // CELL) - 1, int((z + radius) // CELL) + 1)
                for q in self.boxes.get((i, j), ())
                if q[0] < x + radius and q[1] > x - radius and q[2] < z + radius and q[3] > z - radius]
