"""The game's own map icons, read in place from the installed game.

Nothing is copied to disk or shipped. The interface pictures lie unencrypted in
0012/*.paz; 0012/0.pamt lists them. Only the few blocks that are needed are decoded.

Index: 12 bytes (second u32: number of archives), 12 bytes per archive, then two
name blocks (u32 size, then entries: u32 parent offset, u8 length, text), folders
(u32 count, then u32 hash, name offset, first file, file count) and files (u32 count,
then u32 name offset, position, stored size, full size, u16 archive, u16 type).
"""
import math
import os
import queue
import struct
import threading
import zlib

FOLDER, SHEET = b"ui/texture", "cd_icon_map_00"
RED_X = (SHEET, 84, 131, 102, 108)          # sheet, left, top, width, height
PLAYER = (SHEET, 352, 0, 78, 102)
CHEST = ("cd_icon_map_04", 470, 177, 84, 64)
OPEN_CHEST = ("cd_icon_map_04", 521, 653, 52, 52)     # the game shows this for a chest that was opened
ABYSS = ("cd_icon_map_04", 14, 2, 108, 202)
RUIN = (SHEET, 453, 11, 82, 80)
NORTH, SOUTH, EAST, WEST = (("cd_icon_map_04", x, y, 100, 50) for x, y in ((157, 293), (221, 109), (1, 973), (103, 973)))
STATUS = "cd_hud_status_00"
POINTER = (STATUS, 715, 611, 120, 120)      # current temperature
GOAL = (STATUS, 455, 393, 60, 60)           # where the temperature is heading
GAUGE = ("temperature gauge", 0, 0, 150, 300)       # put together from the parts below
GAUGE_BACK = (STATUS, 163, 1, 150, 300)
# Parts from hot to cold: colour, picture, and where the part ends (degrees clockwise from east).
GAUGE_PARTS = (((137, 24, 24), (842, 1), -47.0), ((166, 55, 50), (842, 303), -42.0), ((205, 100, 74), (842, 605), -35.0),
               ((107, 179, 98), (555, 1), -17.0), ((28, 122, 212), (555, 303), -5.6), ((16, 92, 208), (555, 605), -1.2),
               ((34, 56, 210), (264, 455), 360.0))
# Animal heads, all drawn in plain white: the middle of each picture in its sheet.
ANIMALS = {SHEET: ((660, 580), (660, 635), (963, 82), (797, 27)),
           "cd_icon_map_04": ((592, 130), (593, 187), (622, 242), (286, 290), (568, 288), (538, 345), (594, 345), (537, 400),
                              (540, 457), (548, 513), (493, 548), (492, 605), (492, 660), (492, 715), (492, 773), (493, 829),
                              (492, 884), (435, 884), (455, 940), (513, 940), (457, 995), (513, 997))}
# What can be gathered: English name and picture.
ORES = {
    "iron": ("Iron", ("cd_icon_map_03", 617, 216, 99, 78)),
    "copper": ("Copper", ("cd_icon_map_03", 414, 14, 86, 74)),
    "gold": ("Gold", ("cd_icon_map_00", 211, 396, 88, 69)),
    "silver": ("Silver", ("cd_icon_map_00", 231, 285, 64, 89)),
    "diamond": ("Diamond", ("cd_icon_map_03", 413, 421, 88, 77)),
    "ruby": ("Ruby", ("cd_icon_map_03", 823, 110, 84, 86)),
    "redstone": ("Redstone", ("cd_icon_map_03", 726, 929, 81, 80)),
    "bluestone": ("Bluestone", ("cd_icon_map_03", 312, 24, 87, 53)),
    "greenstone": ("Greenstone", ("cd_icon_map_03", 520, 721, 72, 88)),
    "whitestone": ("Whitestone", ("cd_icon_map_03", 934, 619, 66, 88)),
    "bismuth": ("Bismuth", ("cd_icon_map_03", 215, 928, 81, 82)),
    "sulfur": ("Sulfur", ("cd_icon_map_03", 822, 625, 87, 76)),
    "mercury": ("Mercury", ("cd_icon_map_03", 620, 849, 87, 37)),
}
PLANTS = {
    "taro": ("Taro", ("cd_icon_map_04", 315, 638, 84, 74)),
    "amaranth": ("Amaranth", ("cd_icon_map_04", 27, 673, 49, 89)),
    "opuntia": ("Prickly pear", ("cd_icon_map_04", 214, 864, 82, 82)),
    "chaya": ("Chaya", ("cd_icon_map_04", 216, 560, 78, 78)),
    "ensete": ("Ensete", ("cd_icon_map_04", 352, 8, 79, 86)),
    "chlorella": ("Chlorella", ("cd_icon_map_04", 168, 207, 78, 68)),
    "dulse": ("Dulse", ("cd_icon_map_04", 264, 177, 91, 68)),
    "kudzu": ("Kudzu", ("cd_icon_map_04", 230, 656, 52, 90)),
    "rubber": ("Rubber tree", ("cd_icon_map_04", 448, 12, 90, 78)),
    "jijeongta": ("Jijeongta leaf", ("cd_icon_map_04", 123, 368, 62, 87)),
}
MARK_SIZE, TURN_STEP = 35, 4                 # compass marks: pixels, degrees between two pictures
MAX_PNGS = 3000
NO_PARENT = 0xFFFFFFFF


class IconError(Exception):
    pass


class Icons:
    """Pictures by (sheet, left, top, width, height), decoded on a background thread.

    A colour (red, green, blue) may follow; it tints the white parts."""

    def __init__(self, game_dir, log):
        self.folder, self.log = os.path.join(game_dir, "0012"), log
        self.sheets, self.sprites = {}, {}
        self.ready, self.asked = {}, set()
        try:
            self.places = {name[:-4].decode("ascii", "replace"): place[:3] for name, *place in entries(game_dir, FOLDER)
                           if name.endswith(b".dds")}
            self.sprite(RED_X), self.sprite(PLAYER)     # fail now if the format has changed
        except (OSError, struct.error, IndexError) as e:
            raise IconError(f"the game's icons could not be read: {e!r}") from e
        self.jobs = queue.SimpleQueue()
        # The compass turns with the camera: make its pictures before they are needed.
        self.early = [(mark, MARK_SIZE, turn) for turn in range(0, 360, TURN_STEP) for mark in (WEST, EAST, SOUTH, NORTH)]
        threading.Thread(target=self._work, daemon=True).start()

    def close(self):
        self.jobs.put(None)

    def png(self, picture, size, turn=0):
        """PNG bytes, or None while it is being made or if it cannot be."""
        key = picture, size, turn
        if key not in self.asked:
            if len(self.asked) >= MAX_PNGS:
                self.ready, self.asked = {}, set()
            self.asked.add(key)
            self.jobs.put(key)
        return self.ready.get(key)

    def _next(self):
        while self.early:                               # shrinks with every turn of the loop
            try:
                return self.jobs.get_nowait()           # what is needed now goes first
            except queue.Empty:
                key = self.early.pop()
                if key not in self.asked:
                    self.asked.add(key)
                    return key
        return self.jobs.get()

    def _work(self):
        while (key := self._next()) is not None:        # ended by close() or with the program
            picture, size, turn = key
            try:
                self.ready[key] = self.sprite(picture).png(size, turn)
            except (OSError, struct.error, IndexError, IconError) as e:
                self.log(f"WARN picture {picture} is shown as a plain symbol: {e!r}")

    def sprite(self, picture):
        if picture not in self.sprites:
            if len(picture) == 6:
                self.sprites[picture] = Sprite([[(*(v * t // 255 for v, t in zip(p, picture[5])), p[3]) for p in row]
                                                for row in self.sprite(picture[:5]).rows])
                return self.sprites[picture]
            sheet, x, y, w, h = picture
            if picture == GAUGE:
                self.sprites[picture] = self._gauge()
                return self.sprites[picture]
            width, height, blocks = self._sheet(sheet)
            if not (0 <= x < x + w <= width and 0 <= y < y + h <= height and w <= 512 and h <= 512):
                raise IconError("the picture lies outside its sheet")
            self.sprites[picture] = Sprite(_crop(blocks, width, x, y, x + w, y + h))
        return self.sprites[picture]

    def _gauge(self):
        """The parts are white in the sheet; the game tints them."""
        rows = [list(row) for row in self.sprite(GAUGE_BACK).rows]
        for tint, (x, y), _ in GAUGE_PARTS:
            for row, part in zip(rows, self.sprite((STATUS, x, y, 150, 300)).rows):
                for i, (r, g, b, a) in enumerate(part):
                    if a > 40:
                        r0, g0, b0, a0 = row[i]
                        mix = [(v * t // 255 * a + v0 * (255 - a)) // 255 for v, t, v0 in zip((r, g, b), tint, (r0, g0, b0))]
                        row[i] = *mix, max(a, a0)
        return Sprite(rows)

    def _sheet(self, name):
        """(width, height, DXT5 blocks)"""
        if name not in self.sheets:
            if name not in self.places:
                raise IconError("no such icon sheet")
            position, stored, archive = self.places[name]
            with open(os.path.join(self.folder, f"{archive}.paz"), "rb") as f:
                f.seek(position)
                data = f.read(min(stored, 8 << 20))
            height, width = struct.unpack_from("<2I", data, 12)
            size = width * height
            if data[:4] != b"DDS " or data[84:88] != b"DXT5" or not 0 < size <= 2048 ** 2:
                raise IconError("the icon sheet has an unexpected format")
            packed, full = struct.unpack_from("<2I", data, 32)      # sizes of the first picture
            if full == size and packed < full:
                blocks = unpack(data[128:128 + packed], size)
            else:
                blocks = data[128:128 + size]
            if len(blocks) != size:
                raise IconError("the icon sheet is damaged")
            self.sheets[name] = width, height, blocks
        return self.sheets[name]


def entries(game_dir, folder, group="0012"):
    """Files of one folder: (name, position, stored size, archive number, full size, type)."""
    with open(os.path.join(game_dir, group, "0.pamt"), "rb") as f:
        d = f.read(16 << 20)
    at = 12 + 12 * struct.unpack_from("<I", d, 4)[0]
    folder_names, at = at + 4, at + 4 + struct.unpack_from("<I", d, at)[0]
    file_names, at = at + 4, at + 4 + struct.unpack_from("<I", d, at)[0]
    folders = struct.unpack_from("<I", d, at)[0]
    files = at + 8 + 16 * folders
    if files > len(d):
        raise IconError("the file index has an unexpected format")
    for i in range(folders):
        _, name, first, count = struct.unpack_from("<4I", d, at + 4 + 16 * i)
        if _name(d, folder_names, name) != folder:
            continue
        for j in range(first, first + count):
            name, position, stored, full, archive, kind = struct.unpack_from("<4I2H", d, files + 20 * j)
            yield _name(d, file_names, name), position, stored, archive, full, kind


def _name(d, base, offset):
    """Full name; long names are stored as a chain of parts, the last part first."""
    parts = []
    while offset != NO_PARENT:
        if len(parts) == 32:
            raise IconError("the file index has an unexpected format")
        at = base + offset
        offset, size = struct.unpack_from("<IB", d, at)
        parts.append(d[at + 5:at + 5 + size])
    return b"".join(reversed(parts))


def unpack(s, want):
    """The first `want` bytes of an LZ4 block."""
    out, i = bytearray(), 0

    def number(n):
        nonlocal i
        more = 255 if n == 15 else 0
        while more == 255:                          # each round uses up a byte
            more = s[i]
            i, n = i + 1, n + more
        return n

    while True:
        token = s[i]
        i += 1
        size = number(token >> 4)
        if i + size > len(s):
            raise IconError("the icon sheet is damaged")
        out += s[i:i + size]
        i += size
        if len(out) >= want:
            return bytes(out[:want])
        back = s[i] | s[i + 1] << 8
        i += 2
        size = number(token & 15) + 4
        if not 0 < back <= len(out):
            raise IconError("the icon sheet is damaged")
        piece = out[-back:] if size >= back else out[len(out) - back:len(out) - back + size]
        out += (piece * (size // back + 1))[:size]


def _crop(blocks, width, x0, y0, x1, y1):
    """Decode part of a DXT5 picture into rows of (r, g, b, a)."""
    rows = [[None] * (x1 - x0) for _ in range(y1 - y0)]
    for by in range(y0 // 4, (y1 + 3) // 4):
        for bx in range(x0 // 4, (x1 + 3) // 4):
            at = (by * (width // 4) + bx) * 16
            a0, a1 = blocks[at], blocks[at + 1]
            n = 7 if a0 > a1 else 5
            alpha = [a0, a1] + [((n - k) * a0 + k * a1) // n for k in range(1, n)] + ([] if n == 7 else [0, 255])
            alpha_bits = int.from_bytes(blocks[at + 2:at + 8], "little")
            c0, c1, bits = struct.unpack_from("<2HI", blocks, at + 8)
            p, q = ([(c >> 11) * 255 // 31, (c >> 5 & 63) * 255 // 63, (c & 31) * 255 // 31] for c in (c0, c1))
            colours = [p, q, [(2 * a + b) // 3 for a, b in zip(p, q)], [(a + 2 * b) // 3 for a, b in zip(p, q)]]
            for k in range(16):
                x, y = bx * 4 + k % 4 - x0, by * 4 + k // 4 - y0
                if 0 <= x < x1 - x0 and 0 <= y < y1 - y0:
                    rows[y][x] = (*colours[bits >> 2 * k & 3], alpha[alpha_bits >> 3 * k & 7])
    return rows


def is_animal(picture):
    sheet, x, y, w, h = picture
    return w <= 70 and any(math.dist((x + w / 2, y + h / 2), q) < 14 for q in ANIMALS.get(sheet, ()))


class Sprite:
    def __init__(self, rows):
        self.rows, self.small = rows, {}

    def png(self, size, turn=0):
        """PNG bytes, `size` pixels high before the turn (degrees clockwise)."""
        rows = self.small.get(size) or self.small.setdefault(size, _resample(self.rows, 2 * size, 0))
        rows = _resample(rows, size, turn)
        raw = b"".join(b"\0" + bytes(v for pixel in row for v in pixel) for row in rows)
        chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", len(rows[0]), len(rows), 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _resample(rows, size, turn):
    """Scale a picture to `size` pixels in height, turned about its middle."""
    h, w = len(rows), len(rows[0])
    step = h / size
    out_w, out_h = max(1, round(w / step)), size
    if turn:
        out_w = out_h = math.ceil(math.hypot(out_w, out_h))
    n = max(1, math.ceil(step))                     # n x n samples per pixel
    cos, sin = math.cos(math.radians(turn)) * step, math.sin(math.radians(turn)) * step
    edge_x, edge_y = w / 2 + 2 * step, h / 2 + 2 * step
    out = []
    for y in range(out_h):
        line = []
        for x in range(out_w):
            dx, dy = x + .5 - out_w / 2, y + .5 - out_h / 2
            if abs(dx * cos + dy * sin) > edge_x or abs(dy * cos - dx * sin) > edge_y:
                line.append((0, 0, 0, 0))               # outside the picture
                continue
            r = g = b = a = 0
            for k in range(n * n):
                dx, dy = x + (k % n + .5) / n - out_w / 2, y + (k // n + .5) / n - out_h / 2
                sx, sy = math.floor(dx * cos + dy * sin + w / 2), math.floor(dy * cos - dx * sin + h / 2)
                if 0 <= sx < w and 0 <= sy < h:
                    pr, pg, pb, pa = rows[sy][sx]
                    r, g, b, a = r + pr * pa, g + pg * pa, b + pb * pa, a + pa
            line.append((r // a, g // a, b // a, a // (n * n)) if a else (0, 0, 0, 0))
        out.append(line)
    return out
