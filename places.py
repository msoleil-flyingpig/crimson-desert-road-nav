"""Treasure chests, Abyss places, ores and plants, read in place from the installed game.

Nothing is copied to disk or shipped. The table levelgimmicksceneobjectinfo in 0008 is
packed but not encrypted. Its .pabgh file is the index: u32 count, then u32 key and u32
position per group. A group in the .pabgb file: u32 key, text name, u8, text region,
u32 count, then the objects. An object: u32 key of its group, u32, 8 bytes, text level,
u32 region, 16 bytes id, 20 bytes, u32, text name, f32 x y z, f32[4] rotation, 65 bytes,
u32 n and n times 20 bytes. A group ends with settings that are not needed here.
A text is u32 length and that many bytes.
"""
import collections
import math
import os
import re
import struct

import gameicons

FOLDER, TABLE = b"gamedata/binary__/client/bin", b"levelgimmicksceneobjectinfo"
CHEST, ISLAND, RUIN = "chest", "island", "ruin"
GROUPS = {"TreasureBox": CHEST, "TreasureBox_Sector": CHEST,
          "AbyssGate": ISLAND, "AbyssBridge_AbyssIsland": ISLAND, "AbyssRuins_AbyssIsland": ISLAND,
          "AbyssRuins_AbyssIsland_Quest": ISLAND, "AbyssRuins_Field": RUIN}
# Ores and plants: the group is this name, usually with a number, or a vein of gold or silver.
GATHER = {"MineIron": "iron",
          "MineCopper": "copper",
          "MineDiamond": "diamond",
          "MineRuby": "ruby",
          "MineRedstone": "redstone",
          "MineBluestone": "bluestone",
          "MineGreenstone": "greenstone",
          "MineWhitestone": "whitestone",
          "MineBismuth": "bismuth",
          "SulfurStone": "sulfur",
          "Mercury": "mercury",
          "Taro": "taro",
          "Amaranth": "amaranth",
          "Opuntia": "opuntia",
          "Chaya": "chaya",
          "Ensete": "ensete",
          "Chlorella": "chlorella",
          "Dulse": "dulse",
          "Kudzu_Vine": "kudzu",
          "Rubber": "rubber",
          "Jijeongta_leaf": "jijeongta"}
GATHER_GROUP = re.compile(rf"({'|'.join(GATHER)})(?:_\d\d)?|Vein_Minerals_[A-Za-z]+_(Gold|Silver)_Levelindex_\d+")
CLUSTER = 12.0          # one sign for ores or plants of one kind within about this distance
SAME = 30.0             # places of one kind closer than this are drawn once (not chests)
SKY = 1500.0            # the Abyss islands float above this height; no road reaches it
MAX_BYTES = 32 << 20


class PlacesError(Exception):
    pass


def load(game_dir):
    """{kind: [(x, y, z)]}: the kinds above and those of GATHER."""
    try:
        files = {name: rest for name, *rest in gameicons.entries(game_dir, FOLDER, "0008")
                 if name.startswith(TABLE + b".")}
        return read_table(*(_file(game_dir, *files[TABLE + end]) for end in (b".pabgh", b".pabgb")))
    except (OSError, struct.error, IndexError, KeyError, gameicons.IconError) as e:
        raise PlacesError(f"the table of places could not be read: {e!r}") from e


def _file(game_dir, position, stored, archive, full, kind):
    if kind not in (0, 2) or max(stored, full) > MAX_BYTES:
        raise PlacesError("the table of places is stored in an unexpected way")
    with open(os.path.join(game_dir, "0008", f"{archive}.paz"), "rb") as f:
        f.seek(position)
        data = f.read(stored)
    data = gameicons.unpack(data, full) if kind == 2 else data
    if len(data) != full:
        raise PlacesError("the table of places is cut off")
    return data


def read_table(index, data):
    count = struct.unpack_from("<I", index)[0]
    if len(index) != 4 + 8 * count:
        raise PlacesError("the index of places has an unexpected format")
    groups = sorted((at, key) for key, at in struct.iter_unpack("<2I", index[4:]))
    ends = [at for at, _ in groups[1:]] + [len(data)]
    out, seen = {k: [] for k in (CHEST, ISLAND, RUIN, "gold", "silver", *GATHER.values())}, set()
    for (at, key), end in zip(groups, ends):
        if struct.unpack_from("<I", data, at)[0] != key:
            raise PlacesError("the table of places has an unexpected format")
        name, _ = _text(data, at + 4)
        if name in GROUPS:
            seen.add(name)
            kind = out[GROUPS[name]]
            for spot in _objects(data, at, end, key):
                if GROUPS[name] == CHEST or all(math.dist(spot, other) > SAME for other in kind):
                    kind.append(spot)
        elif found := GATHER_GROUP.fullmatch(name):
            out[GATHER[found[1]] if found[1] else found[2].lower()] += _objects(data, at, end, key)
    if seen != set(GROUPS):
        raise PlacesError(f"groups are missing: {sorted(set(GROUPS) - seen)}")
    for kind in ("gold", "silver", *GATHER.values()):
        out[kind] = thin(out[kind], CLUSTER)
    return out


def thin(spots, size):
    """The spots without those that have an earlier one of the rest within size."""
    kept = collections.defaultdict(list)
    for x, y, z in spots:
        cx, cz = int(x // size), int(z // size)
        if all(math.dist((x, y, z), q) > size for i in (-1, 0, 1) for j in (-1, 0, 1) for q in kept.get((cx + i, cz + j), ())):
            kept[cx, cz].append((x, y, z))
    return [q for group in kept.values() for q in group]


class Layer:
    """Signs for the map, quick to find around a place. signs: [(picture, spot)], drawn in this order."""
    CELL = 256.0

    def __init__(self, signs, crowded=()):
        """crowded: pictures of which only some are given when the view is wide."""
        self.signs, self.crowded, self.levels = signs, set(crowded), {}

    def near(self, x, z, radius):
        """Signs in the square around (x, z), and perhaps a few outside."""
        # Neighbouring signs of one kind merge: up to a quarter of the view, in steps of two.
        apart = 2.0 ** math.floor(math.log2(radius / 4))
        if apart not in self.levels:
            self.levels[apart] = self._cells(apart)
        cells, c = self.levels[apart], self.CELL
        found = [sign for i in range(int((x - radius) // c), int((x + radius) // c) + 1)
                 for j in range(int((z - radius) // c), int((z + radius) // c) + 1) for sign in cells.get((i, j), ())]
        return [sign for _, sign in sorted(found, key=lambda s: s[0])]

    def _cells(self, apart):
        cells, groups = collections.defaultdict(list), collections.defaultdict(list)
        for n, (picture, spot) in enumerate(self.signs):
            groups[picture].append((n, spot))
        for picture, members in groups.items():
            if picture in self.crowded:
                keep = set(thin([spot for _, spot in members], apart))
                members = [m for m in members if m[1] in keep]
            for n, spot in members:
                cells[int(spot[0] // self.CELL), int(spot[2] // self.CELL)].append((n, (picture, spot)))
        return cells


def _text(data, at):
    size = struct.unpack_from("<I", data, at)[0]
    if size > 200 or at + 4 + size > len(data):
        raise PlacesError("the table of places has an unexpected format")
    return data[at + 4:at + 4 + size].decode("utf-8", "replace"), at + 4 + size


def _objects(data, at, end, key):
    _, at = _text(data, at + 4)
    _, at = _text(data, at + 1)
    count, at = struct.unpack_from("<I", data, at)[0], at + 4
    if count > (end - at) // 100:
        raise PlacesError("the table of places has an unexpected format")
    out = []
    for _ in range(count):
        if struct.unpack_from("<I", data, at)[0] != key:
            raise PlacesError("the table of places has an unexpected format")
        _, at = _text(data, at + 16)
        _, at = _text(data, at + 44)
        x, y, z, *turn = struct.unpack_from("<7f", data, at)
        if not abs(math.hypot(*turn) - 1) < .01 or not max(map(abs, (x, y, z))) < 50000:
            raise PlacesError("a place has an impossible position")
        out.append((x, y, z))
        more = struct.unpack_from("<I", data, at + 93)[0]
        if more > 100:
            raise PlacesError("the table of places has an unexpected format")
        at += 97 + 20 * more
    if at > end:
        raise PlacesError("the table of places has an unexpected length")
    return out
