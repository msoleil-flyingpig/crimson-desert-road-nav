"""Offline tests: the exe and road file on disk (read-only) and made-up game memory."""
import ctypes as C, struct, subprocess, sys, time
import math, os, random
import threading
import nav_core as n, roads as rd, gamemap as tg, roadfile

def test_exe(path):
    with open(path, "rb") as f:
        stamp, va, size, raw = n.parse_header(f.read(0x1000))
        assert stamp == n.BUILD_TIMESTAMP
        f.seek(raw); assert n.find_position(f.read(size), va) == 0x6190568
    print("PASS position found in the exe")
    try: n.find_position(b"\0" * 1000, 0x1000)
    except n.NavError: print("PASS empty code rejected")
    else: raise AssertionError("empty code accepted")

def test_remote():
    c = subprocess.Popen([sys.executable, "-c", "import sys; x = b'find-me' * 3; print(1, flush=True); sys.stdin.read()"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    c.stdout.readline(); r = n.Remote(c.pid); stop = threading.Event()
    assert r.try_read(8, 8) is None and any(b"find-me" * 3 in d for _, d in r.heap(stop))
    addr = next(a for a, _ in r.heap(stop)); stop.set(); assert not list(r.heap(stop))
    k = C.WinDLL("kernel32"); k.WriteProcessMemory.argtypes = [C.c_void_p, C.c_void_p, C.c_char_p, C.c_size_t, C.c_void_p]
    assert not k.WriteProcessMemory(r.h, addr, b"x", 1, None)          # the handle cannot write
    assert r.alive(); c.communicate(timeout=10); assert not r.alive(); r.close()
    src = "".join(open(f, encoding="utf-8").read() for f in ("nav_core.py", "gamemap.py", "roadfile.py", "roads.py", "gameicons.py", "terrain.py", "nav_test.pyw"))
    assert "WriteProcessMemory" not in src and "VirtualAllocEx" not in src and "SuspendThread" not in src
    print("PASS process reading; writing is impossible; exit detected")

def test_target():
    """Fake game memory: marker appears, moves, vanishes; map reloads; junk is refused."""
    B, H = 0x140000000, 0x500000000
    mem = {}
    def put(a, d): mem.update({a + i: x for i, x in enumerate(d)})
    class Fake:
        def try_read(self, a, s):
            return bytes(mem[a + i] for i in range(s)) if a in mem and a + s - 1 in mem and all(a + i in mem for i in range(s)) else None
        def heap(self, stop):
            for root in roots: yield root, self.try_read(root, 0x500)
    for q, (vt, name) in enumerate(tg.CLASSES):
        ty, loc = 0x5000000 + q * 0x1000, 0x5100000 + q * 0x1000
        put(B + ty, bytes(16) + name); put(B + loc, struct.pack("<6I", 1, 0, 0, ty, 0, loc)); put(B + vt - 8, struct.pack("<Q", B + loc))
    def element(a, rot, scale):
        x, y = scale * math.cos(math.radians(rot)), scale * math.sin(math.radians(rot))
        put(a + tg.MATRIX, struct.pack("<Q", a + 0x100)); put(a + 0x100, struct.pack("<16f", x, y, 0, 0, -y, x, *[0] * 10))
    def build(root, icons, pos=(1., 2., 3.), cam=0., turn=0.):
        d = bytearray(0x500); struct.pack_into("<Q", d, 0, B + tg.ROOT_VT); struct.pack_into("<3f", d, tg.PLAYER, *pos)
        struct.pack_into("<Q", d, tg.CANVAS, root + 0x1000); put(root + 0x1000, struct.pack("<Q", B + tg.CANVAS_VT))
        struct.pack_into("<Q", d, tg.TERRAIN, root + 0x6000); element(root + 0x6000, -cam, 128 / 30.)
        struct.pack_into("<QII", d, tg.ICONS, root + 0x2000, len(icons), 8)
        for i, (kind, xyz) in enumerate(icons):
            put(root + 0x2000 + 32 * i, struct.pack("<QQQII", 0, kind, root + 0x3000 + 8 * i, 1, 1)); a = root + 0x4000 + 0x200 * i
            put(root + 0x3000 + 8 * i, struct.pack("<Q", a)); e = bytearray(0x120); struct.pack_into("<Q", e, 0, B + tg.ICON_VT)
            struct.pack_into("<3f", e, tg.XYZ, *xyz[:3]); struct.pack_into("<H", e, tg.FLAGS, xyz[3] if len(xyz) > 3 else 3); struct.pack_into("<Q", e, tg.OWNER, root)
            struct.pack_into("<Q", e, tg.ARROW, a + 0x5000); element(a + 0x5000, turn, 1.); put(a, e)
        put(root, d)
    class TR(tg.GameMap):
        v = tg.GameMap.read
        def r2(self, now): return self.v(now)[:2]
    look = lambda t: tuple(None if v is None else round(v, 2) for v in t.v(0)[2])
    logs, now = [], [100.]
    def settle(t):
        t.r2(now[0]); t._search and t._search.join(); now[0] += 20; return t.r2(now[0])
    roots = [H]; build(H, [(12, (1, 2, 3)), (2, (9, 9, 9))])
    t = TR(Fake(), B, lambda: (1., 2., 3.), logs.append); assert t._supported
    assert t.r2(100.) == ("searching", None); assert settle(t) == ("none", None)
    build(H, [(12, (1, 2, 3)), (20, (50., 1501., -7.))]); assert t.r2(0) == ("found", (50., 1501., -7.))
    build(H, [(20, (60., 5., -8.))]); assert t.r2(0) == ("found", (60., 5., -8.))
    put(H + 0x4000, bytes(8)); assert t.r2(0) == ("found", (60., 5., -8.))             # half-changed list: keep last
    # As seen live on 2026-12-28: two leftovers (flag 1) around the active marker (flag 3)
    build(H, [(20, (-7895.5, 1501., -5677., 1)), (20, (-10719., 998., 110., 3)), (20, (-10612.25, 1501., 815.5, 1))])
    assert t.r2(0) == ("found", (-10719., 998., 110.))
    build(H, [(20, (-10612.25, 1501., 815.5, 1))]); assert t.r2(0) == ("none", None)    # X removed
    # Live numbers of 2026-12-28: map -175.94, arrow -176.4, radius 30; then some turns
    me = [(12, (9., 9., 9., 0x25)), (12, (1., 2., 3., 0))]
    for cam, turn, want in ((175.94, -176.4, (175.94, -0.46, 30.)), (-170., 0., (-170., -170., 30.)), (90., 90., (90., -180., 30.)), (10., -35., (10., -25., 30.))):
        build(H, me, cam=cam, turn=turn); got = look(t); assert all(abs(a - b) < .02 for a, b in zip(got, want)), (got, want)
    build(H, [(12, (9., 9., 9., 0x25))], cam=5.); assert look(t) == (5., None, 30.)        # own arrow missing
    put(H + 0x6000 + tg.MATRIX, bytes(8)); assert t.v(0)[2] is None                        # no matrix: unknown, not 0
    build(H, []); assert t.r2(0) == ("none", None)
    put(H, bytes(8)); roots[:] = [H + 0x100000]; build(H + 0x100000, [(20, (7., 7., 7.))])
    assert t.r2(0)[0] == "searching"; assert settle(t) == ("found", (7., 7., 7.))       # save reloaded
    roots.append(H + 0x200000); build(H + 0x200000, [], pos=(9000., 0., 0.)); put(H + 0x100000, bytes(8)); roots[:] = roots[1:]
    assert t.r2(0)[0] == "searching"; assert settle(t)[0] == "searching"                # dead copy refused
    mem.pop(B + tg.ICON_VT - 8); t = TR(Fake(), B, lambda: (1., 2., 3.), logs.append)
    assert t.r2(0) == ("unsupported", None) and "WARN" in logs[-1]; t.close()
    print("PASS marker reading: appear, move, vanish, reload, refuse junk")


def test_terrain(game):
    """Outlines of made-up pictures, then the real map against the real roads."""
    import terrain as T, roads, random, tempfile, time
    disc = [bytes(255 if 5 <= ((x - 20) ** 2 + (y - 20) ** 2) ** .5 <= 12 else 0 for x in range(41)) for y in range(41)]
    areas = sorted(T._area(p) for p in T.outlines(disc, 128))
    assert len(areas) == 2 and abs(areas[0] + 70) < 12 and abs(areas[1] - 452) < 30, areas          # hole, outer
    assert [round(T._area(p)) for p in T.outlines([b"\xff" * 9] * 9, 128)] == [64] and T.outlines([b"\0" * 9] * 9, 128) == []
    corners = [bytes(255 * ((x + y) % 2) for x in range(6)) for y in range(6)]                       # touching corners
    assert all(T._area(p) for p in T.outlines(corners, 128)) and T._simplify([(0, 0), (5, 0), (9, 0), (9, 9), (0, 9)], .3) == [(0, 0), (9, 0), (9, 9), (0, 9)]
    logs = []; t = T.Terrain(game, logs.append); wet = t.water()
    assert wet((2000, -5000), (2300, -5000)) == 300 and wet((-9e5, 0), (-9e5, 50)) == 0 and wet((5, 5), (5, 5)) == 0      # open sea, off the map
    assert t.shapes(-10719, 110, 350) == []                                                         # made in the background
    end = time.time() + 10
    while len(t.ready) < len(t.asked) and time.time() < end: time.sleep(.02)
    assert t.shapes(-10719, 110, 350) and not logs and t.shapes(9e5, 9e5, 100) == [] and {k for s in t.ready.values() for k, _ in s} >= {"water", "mountain"}
    def kind(x, z):
        out = "land"
        for k, p in t.build(256, int((x - T.LEFT) // T.SIDE), int((T.TOP - z) // T.SIDE)):
            odd = False
            for (x0, z0), (x1, z1) in zip(p, p[1:] + p[:1]):
                odd ^= (z0 > z) != (z1 > z) and x < (x1 - x0) * (z - z0) / (z1 - z0) + x0
            if odd: out = k
        return out
    random.seed(2); pts = random.sample(roads.Roads.load(game).pts, 200)
    assert sum(kind(x, z) == "water" for x, _, z in pts) <= 6 and kind(2000, -5000) == "water"        # roads are dry, the sea is not
    t.files["land", 5, 6] = (0, 0, 0); t.jobs.put((64, 5, 6)); end = time.time() + 5
    while (64, 5, 6) not in t.ready and time.time() < end: time.sleep(.02)
    assert t.ready[64, 5, 6] == [] and "WARN" in logs[-1]; t.close()                                 # damage: square left empty
    try: T.Terrain(tempfile.mkdtemp(), print)
    except T.TerrainError: pass
    else: raise AssertionError
    print("PASS terrain: outlines, background work, roads dry, damage")

def test_icons(game):
    import gameicons as gi, tempfile, tkinter as tk
    # LZ4: plain bytes, a copy that overlaps itself, long lengths, damage
    assert gi.unpack(b"\x10A\x01\x00\x00", 5) == b"AAAAA" and gi.unpack(b"\x1fA\x01\x00\xff\x00\x00", 200) == b"A" * 200
    assert gi.unpack(b"\xf0\x01" + b"abcdefghijklmnop", 16) == b"abcdefghijklmnop"
    for bad in (b"", b"\x10A\x05\x00", b"\x10A\x00\x00", b"\xf0\xff\xff"):
        try: gi.unpack(bad, 50)
        except (gi.IconError, IndexError): pass
        else: raise AssertionError(bad)
    logs = []; store = gi.Icons(game, logs.append); cross, arrow = store.sprite(gi.RED_X), store.sprite(gi.PLAYER); mid = cross.rows[54][51]
    assert mid[3] == 255 and mid[0] > 150 > 100 > mid[1] and (len(cross.rows[0]), len(cross.rows)) == (102, 108)      # red centre
    assert arrow.rows[60][39][3] > 230 and min(arrow.rows[60][39][:3]) > 180 and arrow.rows[100][39][3] < 40        # white, notched
    r = tk.Tk(); r.withdraw(); im = tk.PhotoImage(master=r, data=arrow.png(30, 90)); w = im.width()
    solid = lambda x: sum(not im.transparency_get(x, y) for y in range(im.height()))
    cols = [x for x in range(w) if solid(x)]; assert solid(cols[1]) > solid(cols[-2]), "turned right: the tip must be on the right"
    r.destroy()
    folder = tempfile.mkdtemp(); os.mkdir(folder + "/0012")
    index = open(game + "/0012/0.pamt", "rb").read()
    for bad in (None, b"", index[:5000], index[:100000], b"\xff" * 5000, index.replace(b"cd_icon_map_00", b"cd_icon_map_xx")):
        if bad is not None: open(folder + "/0012/0.pamt", "wb").write(bad)
        try: gi.Icons(folder, print)
        except gi.IconError: pass
        else: raise AssertionError("bad index accepted")
    good, wrong = ("cd_icon_map_quest_03", 1, 1, 100, 100), (("cd_icon_map_04", 1000, 1, 54, 54), ("nowhere", 0, 0, 5, 5), ("cd_icon_map_00", 1, 1, 0, 0))
    assert store.png(good, 26) is None and not [store.png(p, 26) for p in wrong if store.png(p, 26)]; end = time.time() + 5
    while (good, 26, 0) not in store.ready or len(logs) < 3:
        assert time.time() < end; time.sleep(.01)
    assert store.png(good, 26)[:4] == b"\x89PNG" and len(logs) == 3 and not [p for p in wrong if store.png(p, 26)] and len(logs) == 3; store.close()
    print("PASS game icons: read in place, turned, damage refused")

def test_guide():
    # Real log sample of 2026-12-28: marker lies about 595 away and behind the camera.
    dist, turn = n.guide((-10311.9, 787.5, 577.0), (-10887.02, 902.15, 426.13), 83.0)
    assert abs(dist - 594.6) < 1 and 170 < turn < 175, (dist, turn)
    p = (0, 0, 0)
    for marker, heading, want in (((0, 0, 5), 0, 0), ((5, 0, 0), 0, 90), ((-5, 0, 0), 0, -90),
                                  ((5, 0, 0), 90, 0), ((0, 0, 5), 90, -90), ((0, 0, 5), -170, 170)):
        dist, turn = n.guide(p, marker, heading)
        assert dist == 5 and abs(turn - want) < 1e-6, (marker, heading, turn)
    assert n.guide(None, p, 0) == (None, None) and n.guide(p, None, 0) == (None, None)
    assert n.guide(p, (3, 9, 4), None) == (5, None)
    print("PASS distance and turn")

def test_zones(game):
    import zones
    z = zones.load(game)
    for spot, want in (((-8062, -3539), True), ((-8120, -3400), True), ((-7824, -3601), False), ((-7985, -3410), False)):
        assert z.inside(*spot) is want, spot                    # Demeniss: castle, police; cathedral and plaza are open
    assert z.crossed((-8062, -3539), (-8062, -3539)) == 0 and 90 < z.crossed((-8100, -3500), (-8000, -3500)) <= 100
    strips = z.near(-8062, -3539, 50); assert strips and all(x0 < -8012 and x1 > -8112 for x0, x1, _, _ in strips)
    r = rd.Roads.load(game, None, z.crossed); a, b = (-7833., -3498.), (-8141., -3477.)
    inside = lambda p: sum(z.crossed(q[:2], w[:2]) for q, w in zip(p, p[1:]))
    round_way = r.route(a, b); r.avoid = False; through = r.route(a, b)
    assert inside(round_way) == 0 and inside(through) > 100 and rd.length(round_way) > rd.length(through)
    r.avoid = True; p = r.route((-7985., -3410.), (-8062., -3539.)); assert p[-1][:2] == (-8062., -3539.)    # a goal inside is still reached
    # Made-up: a guarded square on the short road, a longer road around it, or no other way
    pts = [(0., 0., 0.), (500., 0., 0.), (1000., 0., 0.), (500., 0., 400.)]
    mid = lambda a, b: 100. if min(a[0], b[0]) < 700 and max(a[0], b[0]) > 300 and a[1] == b[1] == 0 else 0.
    way = rd.Roads(pts, [(0, 1, 2), (0, 3, 2)], None, mid); assert (500., 400., False) in way.route((0, 0), (1000, 0))
    way.avoid = False; assert rd.length(way.route((0, 0), (1000, 0))) == 1000
    assert rd.length(rd.Roads(pts, [(0, 1, 2)], None, mid).route((0, 0), (1000, 0))) == 1000
    table = lambda name, end: open_table(game, name + end)
    index, data = table(b"regioninfo", b".pabgh"), table(b"regioninfo", b".pabgb")
    maps_index, maps = table(b"bitmapposition", b".pabgh"), table(b"bitmapposition", b".pabgb")
    for bad in (lambda: zones.region_numbers(index[:-1], data), lambda: zones.region_numbers(index, data[7:]),
                lambda: zones.region_map(maps_index[:-1], maps), lambda: zones.region_map(maps_index, maps[:5000]),
                lambda: zones.region_map(maps_index, maps.replace(b"Bitmap_Region\0", b"Bitmap_Rejion\0")),
                lambda: zones.region_map(maps_index, maps[:3000] + b"\0\0" + maps[3002:]), lambda: zones.guarded_rows({"X_Castle": 0}, (b"\0", b"\0")),
                lambda: zones.load("Z:/nowhere")):
        try: bad()
        except (zones.ZonesError, struct.error, IndexError, zones.places.PlacesError): pass
        else: raise AssertionError("bad region data accepted")
    print("PASS guarded areas are read and avoided")

def open_table(game, wanted):
    import gameicons, places
    return next(places._file(game, *rest) for name, *rest in gameicons.entries(game, places.FOLDER, "0008") if name == wanted)

def test_roads(game):
    # Small made-up network: a detour road (0,0)-(0,1000)-(1000,1000)-(1000,0)
    pts = [(0., 0., 0.), (0., 0., 1000.), (1000., 0., 1000.), (1000., 0., 0.)]
    r = rd.Roads(pts, [(0, 1), (1, 2), (2, 3)])
    assert rd.length(r.route((0, 0), (0, 10))) == 10
    assert r.route((0, 0), (100, 0)) == [(0, 0, False), (100, 0, True)]                 # short gap: straight
    far = rd.Roads(pts + [(9000., 0., 0.)], [(0, 1), (1, 2), (2, 3), (3, 4)])
    p = far.route((5, 900), (8000, 5)); assert (1000., 1000., False) in p
    gap = lambda y: rd.Roads([(0., 0., 0.), (900., 0., 0.), (1000., y, 0.), (2000., y, 0.)], [(0, 1), (2, 3)]).route((0, 0), (2000, 0))
    assert (1000., 0., True) in gap(20.) and len(gap(20.)) > 4               # short gap is crossed, dashed
    assert (1000., 0., True) not in gap(500.)                              # but not up a cliff
    # Junction at (0,0): from the south; roads go west, east, north and slightly right of north
    star = [(0., 0., -300.), (0., 0., 0.), (-300., 0., 0.), (300., 0., 0.), (0., 0., 300.)]
    def told(points, chains, a, b): q = rd.Roads(points, chains); return [(round(d), round(w), k) for d, w, k in q.turns(q.route(a, b))]
    cross = [(0, 1), (1, 2), (1, 3), (1, 4)]
    assert told(star, cross, (0, -300), (-300, 0)) == [(300, -90, False)] and told(star, cross, (0, -300), (300, 0)) == [(300, 90, False)]
    assert told(star, cross, (0, -300), (0, 300)) == [] and told(star, cross, (300, 0), (0, 300)) == [(300, 90, False)]
    fork = [(0., 0., -300.), (0., 0., 0.), (-80., 0., 300.), (80., 0., 300.)]
    assert [k[1:] for k in told(fork, [(0, 1), (1, 2), (1, 3)], (0, -300), (80, 300))] == [(25, True)]
    assert [k[1:] for k in told(fork, [(0, 1), (1, 2), (1, 3)], (0, -300), (-80, 300))] == [(-25, True)]
    assert told([(0., 0., 0.), (0., 0., 300.), (300., 0., 300.)], [(0, 1), (1, 2)], (0, 0), (300, 300)) == []     # a bend is no junction
    assert rd.Roads([], []).route((0, 0), (5, 5)) == [(0, 0, False), (5, 5, True)]      # no roads at all
    off, left, rest = rd.progress([(0, 0, False), (100, 0, False), (100, 50, True)], 40, 3)
    assert (off, left, rest) == (3, 110, [(40, 0, False), (100, 0, False), (100, 50, True)])
    # A closed loop has no dead end; it must still be joined to the road 300 away, but not to one 700 away
    loop = lambda g: rd.Roads([(0., 0., 0.), (5000., 0., 0.), (5000. + g, 0., 0.), (5400. + g, 0., 400.), (5400. + g, 0., -400.)], [(0, 1), (2, 3, 4, 2)])
    assert any(loop(300.).hops) and (5000., 0., False) in loop(300.).route((0, 0), (5700, 400)) and not any(loop(700.).hops)
    # A river along z = 500 with a bridge road far to the east; the short way over open ground would be wet
    river = lambda a, b: 60. if min(a[1], b[1]) < 500 < max(a[1], b[1]) else 0.
    bank = [(0., 0., 400.), (1500., 0., 400.), (1500., 0., 600.), (0., 0., 600.)]
    assert rd.length(rd.Roads(bank, [(0, 1), (2, 3)]).route((0, 400), (0, 600))) == 200
    dry = rd.Roads(bank, [(0, 1), (2, 3), (1, 2)], river).route((0, 400), (0, 600)); assert rd.length(dry) == 200       # 60 wet units are still better than 3200 of road
    dry = rd.Roads(bank, [(0, 1), (2, 3), (1, 2)], lambda a, b: 3 * river(a, b)).route((0, 400), (0, 600)); assert rd.length(dry) == 3200
    with open(os.path.join(game, "0008", "1.paz"), "rb") as f: data = f.read(rd.MAX_BYTES)
    for bad in (b"", data[:3], data[:5000], b"\x31" + data[1:], b"\xff" * 4000, data.replace(b"worldmaproad", b"worldmapr0ad"),
                data[:data.index(b"wagon") + 2], data[:1000000]):
        try: roadfile.read_roads(bad)
        except (roadfile.BadRoadData, roadfile.UnsupportedVersion): pass
        else: raise AssertionError("bad road data accepted")
    try: rd.Roads.load("Z:/nowhere")
    except rd.RoadError: pass
    else: raise AssertionError
    import terrain; t = terrain.Terrain(game, print); r = rd.Roads.load(game, t.water()); t.close(); rng = random.Random(3); worst = 0
    for _ in range(80):
        a, b = (rng.choice(r.pts) for _ in "ab"); a, b = (a[0] + 30, a[2]), (b[0], b[2] - 30)
        t = time.perf_counter(); p = r.route(a, b); worst = max(worst, time.perf_counter() - t)
        assert p[0][:2] == a and p[-1][:2] == b
        cost = sum(math.dist(p1[:2], p2[:2]) * (rd.OFF_ROAD if p2[2] else 1) + rd.WATER * (r.wet(p1[:2], p2[:2]) if p2[2] else 0) for p1, p2 in zip(p, p[1:]))
        assert cost <= r.open_ground(a, b) + 1
    p = r.route((-10492., -4384.), (-9936., -5072.)); assert len(p) > 8, "once cut off from all other roads"
    p = r.route((-5000., -3000.), (-9936., -5072.)); assert max(math.dist(q[:2], w[:2]) for q, w in zip(p, p[1:]) if w[2]) < 1000
    # Spots from the player's log of 2026-12-28: must follow the road, not cut straight across
    p = r.route((-10168.7, 565.3), (-10888.0, 422.0)); off = sum(math.dist(a[:2], b[:2]) for a, b in zip(p, p[1:]) if b[2])
    assert len(p) > 20 and off < 300 and rd.length(p) < 3000, (len(p), off, rd.length(p))
    print("  log route: total %.0f, open ground %.0f" % (rd.length(p), off))
    t = [(round(a), k) for _, a, k in r.turns(p)]; assert t[0] == (-54, False) and all(abs(a) >= rd.TURN or k for a, k in t), t
    print("  turns on it:", t)
    print("PASS roads:", len(r.pts), "nodes, slowest route %.0f ms, log sample route %.0f long, %d points"
          % (worst * 1000, rd.length(p), len(p)))

test_guide(); test_zones(os.path.dirname(os.path.dirname(sys.argv[1]))); test_roads(os.path.dirname(os.path.dirname(sys.argv[1]))); test_exe(sys.argv[1]); test_icons(os.path.dirname(os.path.dirname(sys.argv[1]))); test_terrain(os.path.dirname(os.path.dirname(sys.argv[1]))); test_target(); test_remote(); print("ALL PASS")
