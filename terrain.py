"""Water and mountains for the minimap, read in place from the installed game.

Nothing is copied to disk or shipped. The world map is stored as layers of 16 x 16
pictures, <layer>_<column>_<row>.dds: 512 x 512 grey pixels each, followed by smaller
copies (256, 128, 64...). Only the first copy is packed, so the smaller ones can be read
directly. A layer without detail in a square holds a tiny picture in one shade.
The whole map covers x -16384..3072 (west to east) and z 8192..-11264 (north to south).

The shades are distances to an outline, so the outline can be followed with sub-pixel
accuracy. Shapes are made on a background thread, square by square, when first needed.
"""
import math
import os
import queue
import re
import struct
import threading

import gameicons

FOLDER = b"ui/texture/image/worldmap"
LEFT, TOP, SQUARES = -16384.0, 8192.0, 16
SIDE = 19456.0 / SQUARES                        # game units per square
# layer, shade of the outline, True if the inside is darker
WATER, MOUNTAIN = ("land", 136, True), ("mountain", 76, False)     # 136, not 128: narrow rivers stay in one piece
SIZES = ((400, 256), (1300, 128), (float("inf"), 64))      # view radius up to -> pixels per square
MAX_SQUARES = 400                               # kept in memory
# Corners inside (1 top left, 2 top right, 4 bottom right, 8 bottom left) -> pieces of
# outline from one side of the cell to another, with the inside on the left.
PIECES = {1: ("LT",), 2: ("TR",), 3: ("LR",), 4: ("RB",), 5: ("LT", "RB"), 6: ("TB",), 7: ("LB",), 8: ("BL",),
          9: ("BT",), 10: ("TR", "BL"), 11: ("BR",), 12: ("RL",), 13: ("RT",), 14: ("TL",)}
CHANGE = re.compile(rb"[^\0]")


class TerrainError(Exception):
    pass


class Terrain:
    def __init__(self, game_dir, log):
        self.folder, self.log = os.path.join(game_dir, "0012"), log
        self.files, self.ready, self.asked = {}, {}, set()
        try:
            for name, position, stored, archive, *_ in gameicons.entries(game_dir, FOLDER):
                m = re.fullmatch(rb"cd_worldmap_(land|mountain)_sdf_32768x32768_(\d+)_(\d+)\.dds", name)
                if m:
                    self.files[m[1].decode(), int(m[2]), int(m[3])] = position, stored, archive
        except (OSError, struct.error, IndexError, gameicons.IconError) as e:
            raise TerrainError(f"the map index could not be read: {e!r}") from e
        if len(self.files) != 2 * SQUARES ** 2:
            raise TerrainError(f"{len(self.files)} map pictures instead of {2 * SQUARES ** 2}")
        self.jobs = queue.SimpleQueue()
        threading.Thread(target=self._work, daemon=True).start()

    def close(self):
        self.jobs.put(None)

    def water(self):
        """Return wet(a, b): how many units of the straight line between two (x, z) are water."""
        size, across = 128, 128 * SQUARES
        try:
            squares = {(c, r): self._picture(WATER[0], size, c, r) for c in range(SQUARES) for r in range(SQUARES)}
        except (OSError, struct.error, IndexError) as e:
            raise TerrainError(f"the water layer could not be read: {e!r}") from e
        grid = b"".join(squares[c, y // size][y % size * size:(y % size + 1) * size]
                        for y in range(across) for c in range(SQUARES))
        scale = size / SIDE

        def wet(a, b):
            length = math.dist(a, b)
            n = max(1, math.ceil(length / 8))
            u, v = (a[0] - LEFT) * scale + .5, (TOP - a[1]) * scale + .5
            du, dv = (b[0] - a[0]) * scale / n, (a[1] - b[1]) * scale / n
            hits = 0
            for i in range(n + 1):
                x, y = int(u + du * i), int(v + dv * i)
                if 0 <= x < across and 0 <= y < across and grid[y * across + x] < WATER[1]:
                    hits += 1
            return length * hits / (n + 1)
        return wet

    def shapes(self, x, z, radius):
        """Squares touching the view that are ready: lists of (mountain|water|land, points).

        Draw each list in order. Missing squares are requested and appear later."""
        size = next(s for limit, s in SIZES if radius <= limit)
        out = []
        for col in range(max(0, int((x - radius - LEFT) // SIDE)), min(SQUARES - 1, int((x + radius - LEFT) // SIDE)) + 1):
            for row in range(max(0, int((TOP - z - radius) // SIDE)), min(SQUARES - 1, int((TOP - z + radius) // SIDE)) + 1):
                key = size, col, row
                if key in self.ready:
                    out.append(self.ready[key])
                elif key not in self.asked:
                    self.asked.add(key)
                    self.jobs.put(key)
        return out

    def _work(self):
        while (key := self.jobs.get()) is not None:         # ended by close() or with the program
            try:
                shapes = self.build(*key)
            except (OSError, struct.error, IndexError, TerrainError) as e:
                self.log(f"WARN no terrain for square {key}: {e!r}")
                shapes = []                                 # not tried again
            if len(self.ready) >= MAX_SQUARES:
                self.ready, self.asked = {}, set()
            self.ready[key] = shapes

    def build(self, size, col, row):
        out = []
        step = SIDE / size
        for (layer, level, dark), inside, hole in ((MOUNTAIN, "mountain", "land"), (WATER, "water", "land")):
            grid = self._grid(layer, size, col, row)
            if dark:
                grid, level = [line.translate(INVERT) for line in grid], 256 - level
            loops = [(area, pts) for pts in outlines(grid, level) if abs(area := _area(pts)) > 3]
            for area, pts in sorted(loops, key=lambda q: -abs(q[0])):       # a lake, then its islands
                pts = _simplify(pts, 0.3)
                if len(pts) > 2:
                    out.append((inside if area > 0 else hole,
                                [(LEFT + col * SIDE + x * step, TOP - row * SIDE - y * step) for x, y in pts]))
        return out

    def _grid(self, layer, size, col, row):
        """size + 1 rows of size + 1 shades; the last ones belong to the next squares."""
        near = lambda c, r: self._picture(layer, size, min(c, SQUARES - 1), min(r, SQUARES - 1))
        here, right, below, corner = near(col, row), near(col + 1, row), near(col, row + 1), near(col + 1, row + 1)
        rows = [here[y * size:(y + 1) * size] + right[y * size:y * size + 1] for y in range(size)]
        return rows + [below[:size] + corner[:1]]

    def _picture(self, layer, size, col, row):
        position, stored, archive = self.files[layer, col, row]
        with open(os.path.join(self.folder, f"{archive}.paz"), "rb") as f:
            f.seek(position)
            head = f.read(136)
            height, width = struct.unpack_from("<2I", head, 12)
            if head[:4] != b"DDS " or width != height:
                raise TerrainError("unexpected picture format")
            if width == 8:                                  # one shade
                return head[128:129] * size ** 2
            packed, *plain = struct.unpack_from("<4I", head, 32)
            if width != 512 or plain != [256 ** 2, 128 ** 2, 64 ** 2]:
                raise TerrainError("unexpected picture format")
            f.seek(position + 128 + packed + sum(n for n in plain if n > size ** 2))
            data = f.read(size ** 2)
        if len(data) != size ** 2:
            raise TerrainError("the picture is cut off")
        return data


INVERT = bytes(255 - i for i in range(256))


def outlines(grid, level):
    """Closed outlines of the area with shades >= level, in pixels. Areas are closed at the
    edge of the grid. Outer outlines and holes run in opposite directions."""
    n, w = len(grid), len(grid) + 2
    mask = bytes(i >= level for i in range(256))
    empty = bytes(w)
    rows = [empty] + [b"\0" + line.translate(mask) + b"\0" for line in grid] + [empty]
    ints = [int.from_bytes(r, "big") for r in rows]

    def cut(x0, y0, x1, y1):
        """Where the outline crosses between two neighbouring pixels (frame included)."""
        a = grid[y0 - 1][x0 - 1] if 0 < x0 <= n and 0 < y0 <= n else None
        b = grid[y1 - 1][x1 - 1] if 0 < x1 <= n and 0 < y1 <= n else None
        if a is None or b is None or a == b:
            t = 0 if b is None else 1                       # on the edge of the grid
        else:
            t = min(1, max(0, (level - .5 - a) / (b - a)))
        return x0 - 1 + (x1 - x0) * t, y0 - 1 + (y1 - y0) * t

    follow, places = {}, {}
    for y in range(n + 1):
        a, b, up, down = ints[y], ints[y + 1], rows[y], rows[y + 1]
        mixed = (a ^ a >> 8) | (b ^ b >> 8) | (a ^ b) | (a ^ b) >> 8
        for m in CHANGE.finditer(mixed.to_bytes(w, "big")):
            x = m.start() - 1                               # the cell between x and x + 1
            if x < 0:
                continue
            kind = up[x] | up[x + 1] << 1 | down[x + 1] << 2 | down[x] << 3
            for start, end in PIECES.get(kind, ()):
                ids = []
                for side in (start, end):
                    if side in "TB":
                        yy = y + (side == "B")
                        edge = 2 * (yy * w + x)
                        ends = x, yy, x + 1, yy
                    else:
                        xx = x + (side == "R")
                        edge = 2 * (y * w + xx) + 1
                        ends = xx, y, xx, y + 1
                    if edge not in places:
                        places[edge] = cut(*ends)
                    ids.append(edge)
                follow[ids[0]] = ids[1]
    out = []
    while follow:                                           # every round removes entries
        first, at = follow.popitem()
        loop = [places[first]]
        while at != first and at in follow:
            loop.append(places[at])
            at = follow.pop(at)
        if at == first:
            out.append(loop)
    return out


def _area(pts):
    """Positive for an outer outline."""
    return sum(x1 * y0 - x0 * y1 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1])) / 2


def _simplify(pts, tolerance):
    """Drop points that lie closer than `tolerance` to the line between the kept ones."""
    far = max(range(len(pts)), key=lambda i: (pts[i][0] - pts[0][0]) ** 2 + (pts[i][1] - pts[0][1]) ** 2)
    pts = pts + pts[:1]
    keep, todo = {0, far}, [(0, far), (far, len(pts) - 1)]
    while todo:                                             # each part is split into shorter ones
        a, b = todo.pop()
        if b - a < 2:
            continue
        (ax, ay), (bx, by) = pts[a], pts[b]
        dx, dy = bx - ax, by - ay
        length = (dx * dx + dy * dy) ** .5 or 1
        best, at = max((abs((x - ax) * dy - (y - ay) * dx) / length, i) for i, (x, y) in enumerate(pts[a + 1:b], a + 1))
        if best > tolerance:
            keep.add(at)
            todo += (a, at), (at, b)
    return [pts[i] for i in sorted(keep)]
