"""Tests. Usage: python test_cleanroom.py [path of 0008/1.paz] [unittest options]"""
import math
import os
import random
import struct
import sys
import threading
import time
import unittest

import gamemap as gm
import places
from gamemap import FOUND, NO_MARKER, SEARCHING, UNSUPPORTED, GameMap
from roadfile import BadRoadData, UnsupportedVersion, read_roads

REAL_FILE = None


# --- road file ---

def u32(*values):
    return struct.pack(f"<{len(values)}I", *values)


def ids(*values):
    return u32(len(values), *values)


def text(value):
    return u32(len(value)) + value


def road(first, *between, last, condition=0):
    return (b"\xAA" * 26 + u32(first, last) + ids(*between) + b"\xBB" * 4
            + bytes([condition]) + b"\xCC" * 33 * (condition == 1))


def node(number, x, y, z, *links):
    return u32(number) + struct.pack("<3f", x, y, z) + b"\xDD" * 8 + ids(*links)


NODES = [node(70, 1, 2, 3, 5), node(50, 4, 5, 6), node(60, -7, 8, -9, 1, 2, 3)]
ROADS = [road(50, 60, last=70), road(50, last=60, condition=1), road(70, last=50)]


def road_file(version=46, layers=2, name=b"worldmaproad", roads=ROADS, nodes=NODES,
              after=b"wagon"):
    links = [u32(9) + ids(1, 2) + ids() + b"\1", u32(8) + ids() + ids(3) + b"\0"]
    parts = [u32(version), b"\xEE" * 16, u32(layers), text(name)]
    for records in (links, roads, nodes):
        parts += [u32(len(records)), *records]
    return b"".join(parts) + text(after) + b"unrelated"


class RoadFileTest(unittest.TestCase):
    def assert_bad(self, data):
        with self.assertRaises(BadRoadData):
            read_roads(data)

    def test_synthetic(self):
        positions = [(1, 2, 3), (4, 5, 6), (-7, 8, -9)]
        for version in 46, 47:
            self.assertEqual(read_roads(road_file(version)),
                             (version, positions, [[1, 2, 0], [0, 1]]))

    def test_version(self):
        with self.assertRaises(UnsupportedVersion) as caught:
            read_roads(road_file(48))
        self.assertEqual(caught.exception.version, 48)

    def test_every_truncation(self):
        data = road_file()[:-len(b"unrelated")]
        read_roads(data)
        for size in range(len(data)):
            self.assert_bad(data[:size])

    def test_implausible(self):
        cases = {
            "layer name": road_file(name=b"worldmaproof"),
            "next layer": road_file(after=b"wagom"),
            "layers": road_file(layers=2**32 - 1),
            "unknown id": road_file(roads=[road(50, 99, last=70)]),
            "unknown id, conditional": road_file(roads=[road(50, last=99, condition=1)]),
            "condition": road_file(roads=[road(50, last=70, condition=2)]),
            "double id": road_file(nodes=NODES + NODES[:1]),
            "NaN": road_file(nodes=NODES + [node(1, math.nan, 0, 0)]),
            "infinite": road_file(nodes=NODES + [node(1, 0, 0, math.inf)]),
            "huge": road_file(nodes=NODES + [node(1, 0, 100_001, 0)]),
        }
        for name, data in cases.items():
            with self.subTest(name):
                self.assert_bad(data)

    def test_impossible_counts(self):
        data = road_file()
        start = time.perf_counter()
        # Overwrite every position with a huge count; some hit bytes without meaning.
        for at in range(24, len(data) - 4):
            for count in 2**32 - 1, 2**31, 10**6:
                self.damaged(data[:at] + u32(count) + data[at + 4:])
        self.assertLess(time.perf_counter() - start, 5)
        links_at = 24 + 4 + len(b"worldmaproad")
        self.assert_bad(data[:links_at] + u32(2**32 - 1) + data[links_at + 4:])

    def damaged(self, data):
        """Damage may stay unnoticed in unknown bytes, but only our exceptions may appear."""
        try:
            read_roads(data)
        except (BadRoadData, UnsupportedVersion):
            return True
        return False

    def test_random_damage(self):
        rng = random.Random(1)
        original, noticed = road_file(), 0
        for _ in range(5000):
            data = bytearray(original)
            for _ in range(rng.randint(1, 8)):
                data[rng.randrange(len(data))] = rng.randrange(256)
            noticed += self.damaged(bytes(data))
        self.assertGreater(noticed, 1000)
        for _ in range(500):
            self.damaged(rng.randbytes(rng.randrange(300)))

    def test_real_file(self):
        if REAL_FILE is None:
            self.skipTest("no path of the real file given")
        with open(REAL_FILE, "rb") as file:
            data = file.read(16 << 20)
        start = time.perf_counter()
        version, positions, roads = read_roads(data)
        seconds = time.perf_counter() - start
        print(f"real file: {seconds:.3f} s", file=sys.stderr)
        self.assertEqual((version, len(positions), len(roads)), (46, 43645, 19338 - 124))
        self.assertLess(seconds, 1)
        self.assertTrue(all(len(r) >= 2 and 0 <= min(r) <= max(r) < 43645 for r in roads))

        rng, slowest = random.Random(2), 0.0
        for case in range(40):
            if case % 2:
                damaged = data[:rng.randrange(5 << 20)]
            else:
                damaged = bytearray(data)
                for _ in range(20):
                    damaged[rng.randrange(5 << 20)] = rng.randrange(256)
                damaged = bytes(damaged)
            start = time.perf_counter()
            self.damaged(damaged)
            slowest = max(slowest, time.perf_counter() - start)
        self.assertLess(slowest, 2)


# --- minimap ---

BASE = 0x7FF6_1234_0000
HEAP = 0x2000_0000


class FakeMemory:
    """Readable blocks at fixed addresses; only those from alloc() belong to the heap."""

    def __init__(self):
        self.blocks = {}
        self.next = HEAP
        self.passes = 0
        self.gate = None                # an Event that heap() waits for

    def alloc(self, size):
        address, self.next = self.next, self.next + size + 0x100 & ~0xF
        self.blocks[address] = bytearray(size)
        return address

    def try_read(self, address, size):
        for start, block in list(self.blocks.items()):
            if start <= address and address + size <= start + len(block):
                return bytes(block[address - start:address - start + size])
        return None

    def write(self, address, layout, *values):
        for start, block in self.blocks.items():
            if start <= address < start + len(block):
                return struct.pack_into("<" + layout, block, address - start, *values)
        raise AssertionError(f"write to {address:#x}")

    def heap(self, stop):
        self.passes += 1
        while self.gate is not None and not self.gate.is_set() and not stop.is_set():
            stop.wait(0.005)
        for address, block in list(self.blocks.items()):
            if stop.is_set():
                return
            if address < BASE:
                yield address, bytes(block)


class World:
    def __init__(self):
        self.memory = FakeMemory()
        self.position = (1000.0, 50.0, -2000.0)
        self.lines = []
        self.now = 0.0
        for number, (offset, name) in enumerate(gm.CLASSES):
            vtable, info = BASE + offset, 0x1000 * (number + 1)
            self.memory.blocks[vtable - 8] = bytearray(struct.pack("<Q", BASE + info))
            self.memory.blocks[BASE + info] = bytearray(0x200)
            self.memory.write(BASE + info + 12, "I", info + 0x100)
            self.memory.write(BASE + info + 0x110, f"{len(name)}s", name)
        self.root = self.add_map()

    def add_map(self, turn=0.0, zoom=1.0):
        root, canvas = self.memory.alloc(0x500), self.memory.alloc(0x40)
        self.memory.write(root, "Q", BASE + gm.ROOT_VT)
        self.memory.write(canvas, "Q", BASE + gm.CANVAS_VT)
        self.memory.write(root + gm.CANVAS, "Q", canvas)
        self.memory.write(root + gm.PLAYER, "3f", *self.position)
        self.memory.write(root + gm.TERRAIN, "Q", self.element(turn, zoom))
        return root

    def element(self, turn, zoom=1.0):
        element, matrix = self.memory.alloc(0x80), self.memory.alloc(64)
        self.memory.write(element + gm.MATRIX, "Q", matrix)
        self.turn(element, turn, zoom)
        return element

    def turn(self, element, degrees, zoom=1.0):
        matrix, = struct.unpack("<Q", self.memory.try_read(element + gm.MATRIX, 8))
        c, s = (zoom * f(math.radians(degrees)) for f in (math.cos, math.sin))
        self.memory.write(matrix, "16f", c, s, 0, 0, -s, c, 0, 0, 0, 0, 1, 0, 9, 9, 0, 1)

    def icon(self, position, flags, owner=None, picture=0):
        icon = self.memory.alloc(gm.ICON_SIZE)
        self.memory.write(icon, "Q", BASE + gm.ICON_VT)
        self.memory.write(icon + gm.FLAGS, "H3f", flags, *position)
        self.memory.write(icon + gm.OWNER, "QQ", owner or self.root, picture)
        return icon

    def rows(self, *rows, root=None, member=gm.ICONS):
        """Each row is (kind, icon, icon, ...)."""
        table = self.memory.alloc(32 * len(rows) + 32)
        for number, (kind, *icons) in enumerate(rows):
            items = self.memory.alloc(8 * len(icons) + 8)
            self.memory.write(items, f"{len(icons)}Q", *icons)
            self.memory.write(table + 32 * number, "8xI4xQII", kind, items,
                              len(icons), len(icons))
        self.memory.write((root or self.root) + member, "QII", table, len(rows), len(rows))
        return table

    def open(self):
        self.map = GameMap(self.memory, BASE, lambda: self.position, self.lines.append)
        return self

    def read(self):
        self.now += 0.05
        return self.map.read(self.now)

    def finish_search(self):
        """Let a due search run to its end and return the next answer."""
        self.now += gm.SEARCH_INTERVAL
        before = self.memory.passes
        self.read()
        deadline = time.monotonic() + 5
        while any(t.name == "minimap search" for t in threading.enumerate()):
            if time.monotonic() > deadline:
                raise AssertionError("search does not end")
            time.sleep(0.001)
        if self.memory.passes != before + 1:
            raise AssertionError("no search was started")
        return self.read()

    def count(self, part):
        return sum(part in line for line in self.lines)


class GameMapTest(unittest.TestCase):
    def setUp(self):
        self.w = World()

    def tearDown(self):
        if hasattr(self.w, "map"):
            self.w.map.close()

    def test_marker_appears_moves_vanishes(self):
        w = self.w.open()
        self.assertEqual(w.finish_search()[:2], (NO_MARKER, None))
        icon = w.icon((10, 20, 30), 3)
        w.rows((12,), (20, icon))
        self.assertEqual(w.read()[:2], (FOUND, (10, 20, 30)))
        lines = len(w.lines)
        for _ in range(5):
            w.read()
        self.assertEqual(len(w.lines), lines)       # no change, no line
        w.memory.write(icon + gm.XYZ, "3f", 11, 21, 31)
        self.assertEqual(w.read()[:2], (FOUND, (11, 21, 31)))
        self.assertEqual(len(w.lines), lines + 1)
        self.assertIn("flags 3", w.lines[-1])
        w.rows((12,), (20,))
        self.assertEqual(w.read()[:2], (NO_MARKER, None))

    def picture(self, name, *box):
        w, m = self.w, self.w.memory
        element, style, layer, ref, text = m.alloc(0x100), m.alloc(0x80), m.alloc(0x80), m.alloc(16), m.alloc(len(name))
        m.write(text, f"{len(name)}s", name)
        m.write(ref, "QI", text, len(name))
        m.write(layer + gm.LAYER_FILE, "Q", ref)
        m.write(layer + gm.LAYER_BOX, "4f", *box)
        m.write(style + gm.LAYERS, "Q", layer)
        m.write(element + gm.STYLE, "Q", style)
        return element

    def test_icons(self):
        w = self.w
        self.assertEqual(w.open().map.icons(0), [])         # no map yet
        x, y, z = w.position
        cat = self.picture(b"ui/texture/cd_icon_map_04.dds", 259, 263, 54, 54)
        bad = [self.picture(b"other/cd_icon_map_04.dds", 1, 1, 5, 5), self.picture(b"ui/texture/a.dds", math.nan, 1, 5, 5), 0x6666_0000]
        walker = w.icon((x + 9, y, z), 0xAD, picture=cat)
        w.rows((12, w.icon(w.position, 0), walker, w.icon((x, y, z + 5), 0x25), w.icon((x, y, z), 7, owner=8),
                w.icon((math.nan, y, z), 7), w.icon((x + 900, y, z), 7), w.memory.alloc(gm.ICON_SIZE), 0x66660000),
               (14, *(w.icon((x, y, z), 9, picture=p) for p in bad)),
               (20, w.icon((x, y, z), 3)), member=gm.NEARBY)
        w.finish_search()
        shown = "cd_icon_map_04", 259, 263, 54, 54
        expected = [((x + 9, y, z), 12, 0xAD, shown), ((x, y, z + 5), 12, 0x25, None)] + [((x, y, z), 14, 9, None)] * 3
        self.assertEqual(w.map.icons(1), expected)
        w.memory.write(walker + gm.XYZ, "3f", x + 8, y, z)
        self.assertEqual(w.map.icons(1.1)[0], ((x + 8, y, z), 12, 0xAD, shown))
        self.assertEqual((w.count("new icon"), w.count("type 0xad, 9 units")), (3, 1))
        dog = self.picture(b"ui/texture/cd_icon_map_00.dds", 1, 2, 54, 54)
        w.memory.write(cat + gm.STYLE, "Q", struct.unpack("<Q", w.memory.try_read(dog + gm.STYLE, 8))[0])
        self.assertEqual(w.map.icons(1.2)[0][3], shown)     # looked up again after a while
        self.assertEqual(w.map.icons(1.2 + gm.PICTURE_TIME)[0][3], ("cd_icon_map_00", 1, 2, 54, 54))
        w.memory.write(w.root + gm.NEARBY, "QII", 0x6666_0000, 5, 5)
        self.assertEqual(w.map.icons(5), [])                # unreadable list

    def part(self, name, *children, turn=None, element=None):
        w, m = self.w, self.w.memory
        element = element or m.alloc(0x100)
        if turn is not None:
            m.write(element + gm.MATRIX, "Q", struct.unpack("<Q", m.try_read(w.element(turn) + gm.MATRIX, 8))[0])
        ref, text, items = m.alloc(16), m.alloc(len(name)), m.alloc(8 * len(children) + 8)
        m.write(text, f"{len(name)}s", name)
        m.write(ref, "QI", text, len(name))
        m.write(items, f"{len(children)}Q", *children)
        m.write(element + gm.NAME, "Q", ref)
        m.write(element + gm.PARTS, "QII", items, len(children), len(children))
        return element

    def test_temperature(self):
        w = self.w
        self.assertIsNone(w.open().map.temperature(0))      # no map yet
        w.rows((12,))
        w.finish_search()
        self.assertIsNone(w.map.temperature(1))             # no such element
        face = self.part(gm.NOW_PICTURE[1], element=self.picture(b"ui/texture/cd_icon_map_00.dds", 5, 6, 7, 8))
        now = self.part(gm.NOW_TIP, 0x6666_0000, self.part(gm.NOW_PICTURE[0], face), turn=-21.8)
        inner = self.part(gm.GAUGE[3], self.part(b"other"), now)
        for name in (*gm.GAUGE[2::-1], b"MinimapHud"):
            inner = self.part(name, inner)
        w.memory.write(w.root + gm.HUD, "Q", inner)
        self.assertIsNone(w.map.temperature(1.1))           # looked at again after a while
        value, goal, picture = w.map.temperature(2)
        self.assertAlmostEqual(value, -21.8, 3)
        self.assertEqual((goal, picture), (None, ("cd_icon_map_00", 5, 6, 7, 8)))
        w.memory.write(now + gm.MATRIX, "Q", 0x6666_0000)
        self.assertIsNone(w.map.temperature(3))

    def test_leftovers_ignored(self):
        w = self.w
        other = w.memory.alloc(8)
        w.rows((20, w.icon((1, 1, 1), 1)), (20, w.icon((2, 2, 2), 3, owner=other)),
               (21, w.icon((3, 3, 3), 3)))
        self.assertEqual(w.open().finish_search()[:2], (NO_MARKER, None))
        w.rows((20, w.icon((1, 1, 1), 1)), (20, w.icon((4, 4, 4), 3)))
        self.assertEqual(w.read()[:2], (FOUND, (4, 4, 4)))
        self.assertIn("flags 1", w.lines[-1])

    def test_several_markers_stay_on_followed(self):
        w = self.w
        a, b, c = (w.icon((n, n, n), 3) for n in (1, 2, 3))
        w.rows((20, b))
        self.assertEqual(w.open().finish_search()[1], (2, 2, 2))
        w.rows((20, a, b), (20, c))
        self.assertEqual(w.read()[1], (2, 2, 2))
        w.rows((20, c), (20, b, a))
        self.assertEqual(w.read()[1], (2, 2, 2))
        w.memory.write(b + gm.FLAGS, "H", 1)
        self.assertEqual(w.read()[1], (3, 3, 3))

    def test_changing_list_keeps_answer(self):
        w = self.w
        good = w.icon((5, 6, 7), 3)
        w.rows((20, good))
        self.assertEqual(w.open().finish_search()[0], FOUND)
        no_icon = w.memory.alloc(gm.ICON_SIZE)
        table = w.root + gm.ICONS
        changes = {
            "unreadable icon": lambda: w.rows((20, 0x6666_0000)),
            "null icon": lambda: w.rows((20, 0)),
            "not an icon": lambda: w.rows((20, good, no_icon)),
            "NaN": lambda: w.rows((20, w.icon((math.nan, 0, 0), 3))),
            "unreadable rows": lambda: w.memory.write(table, "QII", 0x6666_0000, 3, 3),
            "null rows": lambda: w.memory.write(table, "QII", 0, 3, 3),
            "huge row count": lambda: w.memory.write(table, "QII", HEAP, *[2**32 - 1] * 2),
            "count over capacity": lambda: w.memory.write(table, "QII", HEAP, 3, 2),
            "huge icon count": lambda: w.memory.write(w.rows((20, good)) + 24, "II",
                                                      *[2**32 - 1] * 2),
        }
        for name, change in changes.items():
            with self.subTest(name):
                change()
                self.assertEqual(w.read()[:2], (FOUND, (5, 6, 7)))
        w.rows()
        self.assertEqual(w.read()[:2], (NO_MARKER, None))

    def test_unreadable_from_the_start_is_not_none(self):
        self.w.rows((20, 0))
        state, marker, view = self.w.open().finish_search()
        self.assertEqual((state, marker), (SEARCHING, None))
        self.assertIsNotNone(view)

    def test_freed_copies_refused(self):
        w = self.w
        far, bad_canvas, nan = (w.add_map() for _ in range(3))
        w.memory.write(far + gm.PLAYER, "3f", 0, 0, 0)
        w.memory.write(bad_canvas + gm.CANVAS, "Q", 0x6666_0000)
        w.memory.write(nan + gm.PLAYER, "f", math.nan)
        misaligned = w.memory.alloc(0x600)
        w.memory.write(misaligned + 4, "Q", BASE + gm.ROOT_VT)
        self.assertEqual(w.open().finish_search()[0], NO_MARKER)
        self.assertEqual(w.count(f"found at {w.root:#x}"), 1)
        # Without the live one nothing is left.
        w.memory.write(w.root, "Q", 0)
        self.assertEqual(w.read(), (SEARCHING, None, None))
        self.assertEqual(w.finish_search(), (SEARCHING, None, None))
        self.assertEqual(w.count("not found"), 1)

    def test_save_reload(self):
        w = self.w
        w.rows((20, w.icon((1, 2, 3), 3)))
        self.assertEqual(w.open().finish_search()[0], FOUND)
        w.position = None
        self.assertEqual(w.read()[0], FOUND)        # may still be fast travel
        w.memory.write(w.root + gm.CANVAS, "Q", 0)
        self.assertEqual(w.read(), (SEARCHING, None, None))
        self.assertEqual(w.count("lost"), 1)
        w.now += 100
        w.read()
        self.assertEqual(w.memory.passes, 1)        # no save, no search
        w.position = (-500.0, 0.0, 500.0)           # the old object stays as a freed copy
        w.root = w.add_map()
        w.rows((20, w.icon((7, 8, 9), 3)))
        self.assertEqual(w.finish_search()[:2], (FOUND, (7, 8, 9)))
        self.assertEqual(w.count("lost"), 1)

    def follow_marker(self):
        w = self.w
        w.rows((20, w.icon((1, 2, 3), 3)))
        self.assertEqual(w.open().finish_search()[:2], (FOUND, (1, 2, 3)))
        return w

    def assert_kept(self, seconds):
        """Read for some seconds: same object and marker, no line logged, no search."""
        w, lines, passes = self.w, len(self.w.lines), self.w.memory.passes
        for _ in range(round(seconds * 20)):
            state, marker, view = w.read()
            self.assertEqual((state, marker), (FOUND, (1, 2, 3)))
            self.assertIsNotNone(view)
        self.assertEqual((len(w.lines), w.memory.passes), (lines, passes))

    def test_fast_travel_keeps_object_and_marker(self):
        w = self.follow_marker()
        w.position = (9000.0, 50.0, 7000.0)
        self.assert_kept(5)
        w.memory.write(w.root + gm.PLAYER, "3f", *w.position)
        self.assert_kept(40)
        w.position = (0.0, 0.0, 0.0)        # the 30 seconds begin anew
        self.assert_kept(29)

    def test_loading_keeps_object_and_marker(self):
        w = self.follow_marker()
        place, w.position = w.position, None
        self.assert_kept(8)
        w.position = place
        self.assert_kept(40)

    def test_30_seconds_without_a_fit_drop_the_object(self):
        for position in None, (9000.0, 50.0, 7000.0):
            with self.subTest(position):
                self.w = World()
                w = self.follow_marker()
                w.position = position
                self.assert_kept(29.9)
                w.now += 0.2
                self.assertEqual(w.read(), (SEARCHING, None, None))
                self.assertEqual(w.count("lost"), 1)
                w.map.close()

    def test_misfit_after_a_pause_without_reads(self):
        w = self.follow_marker()
        w.now += 1000
        w.position = None
        self.assert_kept(5)

    def test_wrong_class_drops_at_once_during_misfit(self):
        for part in "map", "canvas":
            with self.subTest(part):
                self.w = World()
                w = self.follow_marker()
                w.position = None
                self.assert_kept(1)
                canvas, = struct.unpack("<Q", w.memory.try_read(w.root + gm.CANVAS, 8))
                w.memory.write(w.root if part == "map" else canvas, "Q", BASE)
                self.assertEqual(w.read(), (SEARCHING, None, None))
                self.assertEqual(w.count("lost"), 1)

    def test_new_object_must_fit_at_once(self):
        w = self.w
        w.memory.write(w.root + gm.PLAYER, "3f", 9000, 50, 7000)
        self.assertEqual(w.open().finish_search(), (SEARCHING, None, None))
        self.assertEqual(w.count("not found"), 1)

    def test_known_place_needs_no_search(self):
        w = self.w.open()
        w.finish_search()
        self.assertEqual(w.map.known, w.root)
        w.map.close()
        w.map = GameMap(w.memory, BASE, lambda: w.position, w.lines.append, w.root)
        passes = w.memory.passes
        self.assertEqual(w.read()[0], NO_MARKER)            # the very first look
        x, y, z = w.position
        w.position = x + 900, y, z                          # fast travel; the map follows late
        w.read()
        w.now += gm.MISFIT_TIMEOUT
        w.memory.gate = threading.Event()                   # the search hangs
        self.assertEqual(w.read()[0], SEARCHING)
        w.memory.write(w.root + gm.PLAYER, "3f", *w.position)
        self.assertEqual(w.read()[0], NO_MARKER)            # back at once
        w.memory.gate.set()
        w.map._search.join(5)
        self.assertEqual(w.read()[0], NO_MARKER)            # the late result changes nothing
        self.assertEqual(w.count("is where it was"), 2)
        self.assertLessEqual(w.memory.passes, passes + 1)

    def test_known_place_may_be_wrong(self):
        w = self.w
        for wrong in (8, 0x6666_0000, w.memory.alloc(gm.MAP_SIZE), 1 << 60, -5):
            with self.subTest(wrong):
                w.map = GameMap(w.memory, BASE, lambda: w.position, w.lines.append, wrong)
                self.assertEqual(w.read()[0], SEARCHING)
                self.assertEqual(w.finish_search()[0] if w.map._search is None else NO_MARKER, NO_MARKER)
                w.map.close()

    def test_object_replaced_while_player_is_known(self):
        w = self.w.open()
        w.finish_search()
        old, w.root = w.root, w.add_map()
        w.memory.write(old + gm.CANVAS, "Q", 0)
        w.now += gm.SEARCH_INTERVAL
        self.assertEqual(w.read(), (SEARCHING, None, None))
        w.map._search.join(5)
        self.assertEqual(w.memory.passes, 2)        # started by the very same call
        self.assertEqual(w.read()[0], NO_MARKER)

    def test_several_live_candidates(self):
        w = self.w
        second = w.add_map()
        self.assertEqual(w.open().finish_search(), (SEARCHING, None, None))
        self.assertEqual(w.count("WARN"), 1)
        self.assertEqual(len(w.lines), 1)
        w.memory.write(second, "Q", 0)
        self.assertEqual(w.finish_search()[0], NO_MARKER)

    def test_wrong_class_names(self):
        for number in range(3):
            with self.subTest(gm.CLASSES[number][1]):
                w = World()
                w.memory.write(BASE + 0x1000 * (number + 1) + 0x115, "s", b"?")
                self.assertEqual(w.open().read(), (UNSUPPORTED, None, None))
                self.assertEqual(w.count("WARN"), 1)
                self.assertEqual(w.memory.passes, 0)
        w = World()
        del w.memory.blocks[BASE + gm.ICON_VT - 8]      # unreadable
        self.assertEqual(w.open().read(), (UNSUPPORTED, None, None))

    def test_view(self):
        w = self.w
        terrain, picture = w.element(0), w.element(0)
        w.memory.write(w.root + gm.TERRAIN, "Q", terrain)
        npc = w.icon((1001, 50, -2000), 0, picture=w.element(77))
        flagged = w.icon(w.position, 1, picture=w.element(88))
        w.rows((12, npc, flagged), (12, 0, w.icon(w.position, 0, picture=picture)))
        w.open().finish_search()
        cases = (       # map turn, zoom, picture turn -> heading, facing, radius
            (-175.94, 4.2667, -176.4, 175.94, -0.46, 30.0),     # the example of FORMAT.md
            (0, 1, 0, 0, 0, 128),
            (-90, 2, 0, 90, 90, 64),
            (-170, 1, 30, 170, -160, 128),                      # wraps upwards
            (170, 1, -30, -170, 160, 128),                      # wraps downwards
        )
        for turn, zoom, arrow, *expected in cases:
            with self.subTest(turn=turn):
                w.turn(terrain, turn, zoom)
                w.turn(picture, arrow, 0.5)
                for value, wanted in zip(w.read()[2], expected, strict=True):
                    self.assertAlmostEqual(value, wanted, delta=0.01)
        w.turn(terrain, 180)
        self.assertAlmostEqual(abs(w.read()[2][0]), 180, places=3)

    def test_lagging_player_icon(self):
        w = self.w
        x, y, z = w.position
        lagging = w.icon((x + 1.5, y, z), 0, picture=w.element(20))
        w.rows((12, lagging))
        self.assertAlmostEqual(w.open().finish_search()[2][1], 20, places=3)
        nearer = w.icon((x, y, z - 0.5), 0, picture=w.element(40))
        for icons in (lagging, nearer), (nearer, lagging):
            w.rows((12, *icons))
            self.assertAlmostEqual(w.read()[2][1], 40, places=3)
        w.memory.write(nearer + gm.FLAGS, "H", 1)       # not a player's icon
        self.assertAlmostEqual(w.read()[2][1], 20, places=3)
        w.memory.write(lagging + gm.XYZ, "f", x + 2.5)
        self.assertIsNone(w.read()[2][1])

    def test_missing_player_icon(self):
        w = self.w
        w.rows((12, w.icon((1003, 50, -2000), 0, picture=w.element(10))))
        self.assertEqual(w.open().finish_search()[2], (0, None, 128))
        w.rows((12, w.icon(w.position, 0, picture=0)))          # no picture
        self.assertEqual(w.read()[2], (0, None, 128))
        w.memory.write(w.root + gm.ICONS, "QII", 0, 1, 1)       # unreadable
        self.assertEqual(w.read()[2], (0, None, 128))

    def test_implausible_matrix(self):
        w = self.w
        w.rows((20, w.icon((1, 2, 3), 3)))
        w.open().finish_search()
        element, = struct.unpack("<Q", w.memory.try_read(w.root + gm.TERRAIN, 8))
        matrix, = struct.unpack("<Q", w.memory.try_read(element + gm.MATRIX, 8))
        for name, axes in {"zero": (0, 0, 0, 0), "NaN": (math.nan, 0, 0, 1),
                           "infinite": (math.inf, 0, 0, math.inf), "skewed": (1, 0, 1, 1),
                           "mirrored": (1, 0, 0, -1), "unequal": (1, 0, 0, 2),
                           "huge": (1e6, 0, 0, 1e6)}.items():
            with self.subTest(name):
                w.memory.write(matrix, "2f8x2f", *axes)
                self.assertEqual(w.read(), (FOUND, (1, 2, 3), None))
        w.memory.write(element + gm.MATRIX, "Q", 0)
        self.assertIsNone(w.read()[2])

    def test_read_does_not_block_and_one_search_at_a_time(self):
        w = self.w
        w.memory.gate = threading.Event()
        w.open()
        start = time.perf_counter()
        for _ in range(100):
            w.now += 1
            self.assertEqual(w.read(), (SEARCHING, None, None))
        self.assertLess(time.perf_counter() - start, 0.5)
        self.assertEqual(w.memory.passes, 1)
        w.memory.gate.set()
        w.map._search.join(5)
        self.assertEqual(w.read()[0], NO_MARKER)

    def test_search_interval(self):
        w = self.w
        w.memory.write(w.root, "Q", 0)
        w.open().finish_search()
        for _ in range(100):                # 5 seconds
            w.read()
        self.assertEqual(w.memory.passes, 1)
        w.finish_search()
        self.assertEqual(w.memory.passes, 2)
        self.assertEqual(len(w.lines), 2)   # one line per search

    def test_failing_search_is_logged(self):
        def heap(stop):
            w.memory.passes += 1
            raise OSError("gone")
        w = self.w
        w.memory.heap = heap
        self.assertEqual(w.open().finish_search(), (SEARCHING, None, None))
        self.assertIn("WARN", w.lines[0])
        self.assertIn("gone", w.lines[0])

    def test_close_ends_search(self):
        w = self.w
        w.memory.gate = threading.Event()       # never set
        w.open().read()
        thread = w.map._search
        self.assertTrue(thread.is_alive() and thread.daemon)
        start = time.perf_counter()
        w.map.close()
        self.assertLess(time.perf_counter() - start, 1)
        self.assertFalse(thread.is_alive())
        w.now += 100
        self.assertEqual(w.read(), (SEARCHING, None, None))
        w.map.close()
        self.assertEqual(w.memory.passes, 1)    # no new search after close()
        self.assertEqual(w.lines, [])           # a search cut short proves nothing

    def test_close_waits_two_seconds_at_most(self):
        w = self.w
        release = threading.Event()

        def heap(stop):                         # ignores the stop event
            release.wait(10)
            return iter(())
        w.memory.heap = heap
        w.open().read()
        start = time.perf_counter()
        w.map.close()
        self.assertLess(time.perf_counter() - start, 2.5)
        release.set()

    def test_hits_at_window_borders(self):
        value = struct.pack("<Q", BASE + gm.ROOT_VT)
        block = bytearray(2 * gm.SCAN_WINDOW + 64)
        places = [0, gm.SCAN_WINDOW - 8, gm.SCAN_WINDOW, 2 * gm.SCAN_WINDOW + 56]
        for at in places + [gm.SCAN_WINDOW + 20]:       # the last one is not aligned
            block[at:at + 8] = value
        self.assertEqual(list(gm._find_aligned(HEAP, bytes(block), value)),
                         [HEAP + at for at in places])
        self.assertEqual(list(gm._find_aligned(HEAP + 4, bytes(block), value)),
                         [HEAP + 4 + gm.SCAN_WINDOW + 20])


def places_table(groups):
    """(index, data) in the layout that places.py describes."""
    index, data = u32(len(groups)), b""
    for key, (name, spots) in enumerate(groups.items(), 100):
        index += u32(key, len(data))
        data += u32(key) + text(name.encode()) + b"\0" + text(b"region") + u32(len(spots))
        for i, spot in enumerate(spots):
            data += u32(key, 7) + bytes(8) + text(b"level") + u32(5) + bytes(36) + u32(9) + text(b"") + \
                struct.pack("<7f", *spot, 0, 0, 0, 1) + bytes(65) + u32(i) + bytes(20 * i)
    return index, data


class PlacesTests(unittest.TestCase):
    GROUPS = {"Other": [(1, 2, 3)]} | {name: [] for name in places.GROUPS}

    def test_reads_and_joins(self):
        index, data = places_table({**self.GROUPS, "TreasureBox": [(1, 2, 3), (1, 2, 4)],
                                    "AbyssGate": [(9, 1800, 9)], "AbyssRuins_AbyssIsland": [(10, 1801, 9), (900, 1800, 9)]})
        self.assertEqual({k: v for k, v in places.read_table(index, data).items() if v}, {
            places.CHEST: [(1, 2, 3), (1, 2, 4)], places.ISLAND: [(9, 1800, 9), (900, 1800, 9)]})

    def test_ores_and_plants(self):
        index, data = places_table({**self.GROUPS, "MineIron_01": [(0, 5, 0), (1, 5, 0), (99, 5, 0)], "MineIron_04": [(500, 5, 0)],
                                    "MineIronic": [(7, 7, 7)], "Taro": [(3, 3, 3)], "Vein_Minerals_North_Gold_Levelindex_02": [(4, 4, 4)]})
        found = places.read_table(index, data)
        self.assertEqual({k: sorted(v) for k, v in found.items() if v},
                         {"iron": [(0, 5, 0), (99, 5, 0), (500, 5, 0)], "taro": [(3, 3, 3)], "gold": [(4, 4, 4)]})

    def test_rejects_damage(self):
        index, data = places_table({**self.GROUPS, "TreasureBox": [(1, 2, 3), (4, 5, 6)]})
        bad = [(index, data[:n]) for n in range(0, len(data), 7)] + [(index[:-1], data), (index[:-8], data)]
        bad += [places_table({k: v for k, v in self.GROUPS.items() if k != "AbyssGate"}),
                places_table({**self.GROUPS, "TreasureBox": [(float("nan"), 2, 3)]})]
        for table in bad:
            with self.assertRaises((places.PlacesError, struct.error, IndexError)):
                places.read_table(*table)


if __name__ == "__main__":
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        REAL_FILE = sys.argv.pop(1)
    unittest.main(verbosity=2)
