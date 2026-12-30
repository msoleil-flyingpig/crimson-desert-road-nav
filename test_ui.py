"""Display checks with made-up samples; saves pictures if Pillow exists."""
import importlib.machinery, importlib.util, sys, tkinter as tk, types
l = importlib.machinery.SourceFileLoader("ui", "nav_test.pyw")
u = importlib.util.module_from_spec(importlib.util.spec_from_loader("ui", l)); l.exec_module(u)
logs = []; u.log = logs.append
import ast, glob, json, os, tempfile
import i18n
from settings import Settings
tmp = tempfile.mkdtemp(); cfg = os.path.join(tmp, "settings.json")
load = lambda path=cfg, **k: i18n.Translator(logs.append, Settings(logs.append, path), **k)
u.cfg = Settings(logs.append, cfg); u.tr = i18n.Translator(logs.append, u.cfg)          # never touch the real setting
assert u.tr.code == "en"

# Every literal shown to the user must exist in every language file, and no stale keys.
def used():
    out = {"right", "left"}
    for f in ("nav_core.py", "roads.py", "gamemap.py", "roadfile.py", "places.py", "zones.py", "nav_test.pyw"):
        for c in ast.walk(ast.parse(open(f, encoding="utf-8").read())):
            if isinstance(c, ast.Call):
                name = getattr(c.func, "id", getattr(c.func, "attr", ""))
                pick = {"NavError": 0, "Msg": 0, "tr": 0, "say": 0, "detach": 0, "add": 1, "act": 1, "check": 3, "choice": 3, "RoadError": 0}.get(name)
                if pick is not None and len(c.args) > pick and isinstance(c.args[pick], ast.Constant):
                    out.add(c.args[pick].value)
    return out
keys = used() | {"Position", "Road distance", "Camera heading", "Character facing",
                 "Marker position", "Distance to marker", "Turn to marker", "Arrival", "Next junction", "All"} | {name for name, _ in (*u.gameicons.ORES.values(), *u.gameicons.PLANTS.values())}
for path in glob.glob("languages/*.json"):
    t = json.load(open(path, encoding="utf-8")); t.pop("_name")
    assert set(t) == keys, (path, set(t) ^ keys)
    assert all(i18n.fields(k) == i18n.fields(v) for k, v in t.items()), path
    assert all(k.count("\n") == v.count("\n") and v.strip() for k, v in t.items()), path
assert len(u.tr.tables) == 1 + len(glob.glob("languages/*.json"))
print("PASS translations complete:", len(keys), "texts")
big = os.path.join(tmp, "log.txt"); open(big, "w").write("x" * 20)
u.trim_log(big, 20); assert os.path.exists(big); u.trim_log(big, 19); assert not os.path.exists(big) and os.path.getsize(big + ".old") == 20; u.trim_log(big)
codes = list(u.tr.names)
for name, want in {"zh_CN": "zh-CN", "zh_TW": "zh-CN", "pt_PT": "pt-BR", "de_AT": "de", "ja_JP": "ja", "en_GB": "en", "it_IT": "en", "": "en"}.items():
    assert u.system_language(codes, name) == want, name
assert u.system_language(codes) in codes
def first_start(act):
    root = tk.Tk(); real, u.cfg, u.tr = (u.cfg, u.tr), Settings(logs.append, cfg + "1"), None
    u.tr = i18n.Translator(logs.append, u.cfg); seen = []
    def go():
        box = root.winfo_children()[0]; seen.extend(w for w in box.winfo_children() if isinstance(w, tk.Button))
        if act == "picture" and len(sys.argv) > 2:
            from PIL import ImageGrab
            root.attributes("-topmost", True); root.update(); time.sleep(.3)
            ImageGrab.grab((root.winfo_rootx(), root.winfo_rooty(), root.winfo_rootx() + root.winfo_width(), root.winfo_rooty() + root.winfo_height())).save(sys.argv[2].replace(".png", "_first.png"))
        if act == "close" or act == "picture": root.tk.call(root.protocol("WM_DELETE_WINDOW"))
        else: [w for w in seen if w["text"] == act][0].invoke()
    root.after(300, go); ok = u.ask_language(root); left = len(root.winfo_children()); code = u.tr.code
    root.destroy(); u.cfg, u.tr = real
    return ok, code, len(seen), left
import time
assert first_start("picture")[:3] == (False, "en", len(codes)) and not os.path.exists(cfg + "1")    # closed: nothing saved, asked again
assert first_start("Deutsch") == (True, "de", len(codes), 0) and load(cfg + "1").code == "de"
root = tk.Tk(); real = u.cfg, u.tr; u.cfg = Settings(logs.append, cfg + "1"); u.tr = i18n.Translator(logs.append, u.cfg)
assert u.ask_language(root) and not root.winfo_children(); root.destroy(); u.cfg, u.tr = real       # second start: not asked
print("PASS language choice on first start")
u.n.find_pid = lambda: None               # never attach to a game that happens to run
r = tk.Tk(); a = u.App(r); g = lambda k: a.vars[k].get()
b = dict(pos=(101., 2., 203.), heading=None, facing=None, radius=None, marker=None, state="searching")
a.nav = types.SimpleNamespace(close=lambda: None, r=types.SimpleNamespace(pid=77, alive=lambda: True)); game = a.window; a.window = types.SimpleNamespace(in_front=lambda pid: pid == 77)
a.step = lambda: None                    # only the samples below, no live loop
a.show(b, 10); assert g("Camera heading") == g("Distance to marker") == g("Turn to marker") == "None" and a.map.shown
assert g("Position") == "101.0  2.0  203.0"
assert g("Marker position") == "Searching for the map..."
a.show({**b, "state": "none"}, 11); assert g("Marker position") == "No red X on the map"
live = {**b, "heading": 0., "facing": -20., "radius": 30., "marker": (131., 0., 243.), "state": "found"}
a.show(live, 20); assert g("Distance to marker") == "50" and g("Turn to marker") == "37° right"
pts = u.arrow_points(90, 0, 0, 10); assert pts[0] > 9.9 and abs(pts[1]) < 1e-6   # +90 points right
r.update()
if len(sys.argv) > 1:
    import time; from PIL import ImageGrab
assert g("Camera heading") == "0°" and g("Character facing") == "-20°"
a.show({**live, "heading": None}, 30); assert g("Camera heading") == "None"
a.show({**live, "pos": None}, 31); assert not a.map.shown
a.show(live, 32); assert a.map.shown and a.map.last
a.window.in_front = lambda pid: False; a.show(live, 33); assert not a.map.shown and a.map.last is None and g("Distance to marker") == "50"
a.window.in_front = lambda pid: True; a.show(live, 33.5); assert a.map.shown and a.map.last
# which window is in front: the game, this tool, another program, nothing; minimized; closed
now = dict(front=5, iconic=False, alive=True); owners = {5: 77, 6: os.getpid(), 7: 99}
def owner(w, out): out._obj.value = owners[w]
w = u.GameWindow(types.SimpleNamespace(GetForegroundWindow=lambda: now["front"], GetWindowThreadProcessId=owner,
                                       IsIconic=lambda h: h == 5 and now["iconic"], IsWindow=lambda h: now["alive"]))
def seen(**k): now.update(k); return w.in_front(77)
assert not seen(front=6) and seen(front=5) and seen(front=6) and not seen(front=7) and not seen(front=0)
assert not seen(front=6, iconic=True) and not seen(front=5) and seen(front=5, iconic=False) and not seen(front=6, alive=False)
import ctypes; pid = ctypes.c_ulong(); front = game.api.GetForegroundWindow()       # the real Windows calls
if front:
    game.api.GetWindowThreadProcessId(front, ctypes.byref(pid)); hit = game.in_front(pid.value), game.in_front(0)
    if game.api.GetForegroundWindow() == front: assert hit == (True, pid.value == os.getpid()), hit
print("PASS display checks")
# Pace: walking, a pause, fast travel, riding, unknown position
q = u.Pace(); at = lambda x: (x, 0., 0.); x, t, dt = 0., 0., .05
def go(v, secs):
    global x, t
    for _ in range(round(secs / dt)): x += v * dt; t += dt; out = q.update(at(x), t)
    return out
assert go(5., 2.) is None and abs(go(5., 5.) - 5) < .01 and abs(go(0., 60.) - 5) < .3      # a stop keeps the speed
x += 5000; assert abs(go(5., 1.) - 5) < .3; assert abs(go(12., 40.) - 12) < .1              # a jump is no speed
assert q.update(None, t) > 11 and go(12., 1.) > 11
assert u.eta(100, None) is None and u.eta(None, 5) is None
assert [str(u.eta(d, 5.)) for d in (0, 299, 301, 1000, 17900, 18100, 30000)] == ["under 1 min", "under 1 min", "1 min", "3 min", "1 h 0 min", "1 h 0 min", "1 h 40 min"]
assert [str(u.advice(*v)) for v in ((123., 90., False), (44.4, -50., False), (300., 25., True), (9., -25., True))] == [
    "Turn right in 120", "Turn left in 44", "Keep right in 300", "Keep left in 9"]
print("PASS speed, arrival time and advice")
a.say("Connection failed: {reason}", reason=u.n.NavError("Memory read failed at {addr} (error {code})", addr="0x10", code=5).msg)
a.lang.current(list(u.tr.names).index("zh-CN")); a.change_language()
assert a.status.get() == "连接失败：读取内存失败 0x10（错误 5）"
assert logs[-1] == "Connection failed: Memory read failed at 0x10 (error 5)"       # log stays English
a.show({**live}, 34); assert g("Turn to marker") == "37° 向右"
r.update()
if len(sys.argv) > 2:
    r.lift(); t = time.time() + .5
    while time.time() < t: r.update()
    ImageGrab.grab((r.winfo_rootx(), r.winfo_rooty() - 30, r.winfo_rootx() + r.winfo_width(), r.winfo_rooty() + r.winfo_height())).save(sys.argv[2])
before = a.lang.current()
for i, code in enumerate(u.tr.names):
    a.lang.current(i); a.change_language(); a.show({**live}, 40 + i)
    a.say("Connected (read-only). Load a save, then place a red X on the world map."); r.update()
    for st in ("none", "searching", "unsupported"):
        a.show({**b, "state": st}, 41 + i); assert len(g("Marker position")) <= 32, (code, st)
    a.show({**live}, 42 + i); r.update()
    assert all(len(v.get()) <= 32 for v in a.vars.values()), (code, [v.get() for v in a.vars.values()])
    print("  ", code, "window width", r.winfo_width())
    if len(sys.argv) > 2:
        t = time.time() + .25; r.lift()
        while time.time() < t: r.update()
        ImageGrab.grab((r.winfo_rootx(), r.winfo_rooty(), r.winfo_rootx() + r.winfo_width(), r.winfo_rooty() + r.winfo_height())).save(sys.argv[2].replace(".png", f"_{code}.png"))
assert not [m for m in logs if "translation" in m]
a.lang.current(before); a.change_language()
assert load().code == "zh-CN"                   # remembered
open(cfg, "w").write('{"language": "xx"}'); assert load().code == "en" and "WARN" in logs[-1]
open(cfg, "w").write("broken"); assert load().code == "en" and "WARN" in logs[-1]
open(os.path.join(tmp, "bad.json"), "w").write("{"); assert list(load(cfg + "x", folder=tmp).tables) == ["en"]
u.tr.tables["zh-CN"]["None"] = "{oops}"; assert u.tr("None") == "None" and "WARN" in logs[-1]

# Minimap with real roads, if the game folder is given as third argument
assert u.clip(-5, 0, 5, 0, 2) == (-2, 0, 2, 0) and u.clip(5, 5, 6, 6, 2) is None and u.clip(0, 0, 1, 0, 2) == (0, 0, 1, 0)
u.tr.choose("en")
def tip():                                       # where the blue player arrow points on the map
    c = a.map.c; p = c.coords([i for i in c.find_all() if c.type(i) == "polygon" and c.itemcget(i, "fill") == "#4fc3ff"][-1]); return round(u.math.degrees(u.math.atan2(p[0] - 178, 178 - p[1])))
def north():
    c = a.map.c; p = c.coords([i for i in c.find_all() if c.type(i) == "text" and c.itemcget(i, "text") == "N"][0]); return round(u.math.degrees(u.math.atan2(p[0] - 178, 178 - p[1])))
turned = {**live, "heading": 40., "facing": 100.}
a.north_up.set(False); a.show(turned, 60); assert (tip(), north()) == (60, -40)          # as on the game's map
a.show({**turned, "facing": 130.}, 61); assert (tip(), north()) == (90, -40)             # only the character turns
a.show({**turned, "heading": 70.}, 62); assert (tip(), north()) == (30, -70)             # only the camera turns
a.north_up.set(True); a.show(turned, 63); assert (tip(), north()) == (100, 0); a.north_up.set(False)
def dot():                                       # marker distance from the centre, in pixels
    c = a.map.c; b = c.coords([i for i in c.find_all() if c.type(i) == "oval"][-1]); return u.math.hypot((b[0] + b[2]) / 2 - 178, (b[1] + b[3]) / 2 - 178)
near = {**live, "marker": (111., 0., 203.)}
a.same_zoom.set(True); a.show(near, 64); assert abs(dot() - 10 * 140 / 30) < .1          # 10 units on a 30-unit map
a.same_zoom.set(False); a.show(near, 65); assert abs(dot() - 14) < .1
print("PASS turning and zoom match the game's map")
dots = lambda: [i for i in a.map.c.find_all() if a.map.c.itemcget(i, "fill") == "#b4ae9c"]
foes = lambda: [i for i in a.map.c.find_all() if a.map.c.itemcget(i, "fill") == "#ff1e14"]
px, py, pz = turned["pos"]; who = lambda dx, kind, picture=None, row=12, dz=0: ((px + dx, py, pz + dz), row, kind, picture)
crowd = {**turned, "icons": [who(20, 0xAD), who(0, 0x25, dz=9999)]}
a.show(crowd, 70); assert len(dots()) == 1, "one inside the circle, one outside"
where = a.map.c.coords(dots()[0]); a.show({**crowd, "icons": [who(30, 0xAD)]}, 71); assert a.map.c.coords(dots()[0]) != where
mixed = [who(20, 0x18), who(20, 0xAD), who(0, 0x18, dz=9999)]
a.show({**crowd, "icons": mixed}, 71.2); assert len(dots()) == len(foes()) == 1 and foes()[0] > dots()[0], "enemy on top"
a.show({**crowd, "icons": [who(20, 0xAD), who(-20, 0xAD)]}, 71.4); assert len(dots()) == 2 and not foes()     # type alone changed
numbers = lambda: [a.map.c.itemcget(i, "text") for i in a.map.c.find_all() if a.map.c.type(i) == "text" and a.map.c.itemcget(i, "text").isdigit() and a.map.c.itemcget(i, "fill") == "white"]
group = [who(20, 0xAD), who(21, 0xAD), who(22, 0xAD)]; a.show({**crowd, "icons": group}, 71.41); assert len(dots()) == 1 and numbers() == ["3"]
at_first = a.map.c.coords(dots()[0]); a.show({**crowd, "icons": group[::-1] + [who(-40, 0xAD)]}, 71.42); assert at_first in [a.map.c.coords(i) for i in dots()] and len(dots()) == 2, "order does not matter"
a.show({**crowd, "icons": [who(20, 0x18), who(21, 0x18), who(20, 0x2C), who(21, 0x2C)]}, 71.43); assert len(foes()) == 2 and not numbers(), "enemies and horses stay apart"
near_by = lambda *kinds: sorted(n for _, _, n in u.merge([(q, (i, 0), None) for i, q in enumerate(kinds)], 5))
assert near_by("shop", "shop", "tree") == [1, 2] and near_by(None, None) == [1, 1] and near_by() == [] and sum(near_by(*["a"] * 12)) == 12
import random; heap = [("a", (random.random() * 60, random.random() * 60), None) for _ in range(300)]; left_over = u.merge(heap, 5)
assert sum(n for *_, n in left_over) == 300 and min(u.math.dist(p[0], q[0]) for i, p in enumerate(left_over) for q in left_over[:i]) >= 5, "nothing overlaps"
assert u.merge(heap[::-1], 5) == left_over; e = u.time.perf_counter(); u.merge(heap[:60], 5); assert u.time.perf_counter() - e < .02
rings = lambda colour: [i for i in a.map.c.find_all() if a.map.c.type(i) == "oval" and a.map.c.itemcget(i, "outline") == colour]
quest, ally, shop = ("cd_icon_map_quest_03", 1, 1, 100, 100), ("cd_icon_map_mercenary_00", 1, 1, 100, 100), ("cd_icon_map_01", 205, 205, 100, 100)
a.show({**crowd, "icons": [who(20, 0x66), who(21, 0x1c6, quest, 1), who(-40, 5, ally), who(-20, 9, shop, 1), who(-20, 0xb9), who(50, 0x214, None, 19)]}, 71.5)
assert len(rings(u.TASK)) == 1 and len(rings(u.FRIEND)) == 1 and len(a.map.c.find_all()) - len(rings(u.TASK)) > 3
gold = [i for i in a.map.c.find_all() if a.map.c.type(i) == "oval" and a.map.c.itemcget(i, "fill") == u.TASK]; assert len(gold) == 1      # the sign's stand-in while it loads
a.show({**crowd, "icons": mixed}, 71.6); a.show_people.set(False); a.show(crowd, 72); assert not dots() and not foes(); a.show_people.set(True); a.show(turned, 73); assert not dots()
saddle = lambda: [i for i in a.map.c.find_all() if a.map.c.type(i) == "oval" and a.map.c.itemcget(i, "fill") == "#ff9e40"]
a.show({**crowd, "icons": [who(20, 0x2C), who(20, 0x18), who(20, 0xAD)]}, 73.5); assert dots()[0] < saddle()[0] < foes()[0], "horse above people, below enemies"
a.map.zoom = 8; a.map.view = None; a.map.last = None; a.show({**crowd, "icons": mixed + [who(20, 0x2C)]}, 73.8); assert len(saddle()) == 1 and not dots()
a.map.view = None; a.map.last = None; a.show({**crowd, "icons": mixed}, 74); assert not dots() and len(foes()) == 1; a.show(turned, 75)       # far out: enemies only
# zoom: closest step equals the game's map, glides, widens when riding, shows a whole route
m = a.map; m.zoom = 0; m.view = None; assert m.ZOOMS[0] == 30 and m.radius(1, None, (0, 0, 0)) == 30
m.zoom = 3; assert 30 < m.radius(1, None, (0, 0, 0)) < 100; m.glide -= 9; m.radius(1, None, (0, 0, 0)); assert m.radius(1, None, (0, 0, 0)) == 100
assert [u.zoom_factor(v) for v in (0, 7, 11, 15, 40)] == [1, 1, 1.75, 2.5, 2.5]
m.whole = True; m.view = None; assert abs(m.radius(1, [(0, 0, False), (600, 800, True)], (0, 0, 0)) - 1150) < 1e-6 and m.radius(1, None, (0, 0, 0)) < 1150
m.view = None; assert m.radius(1, [(0, 0, False), (9e4, 0, True)], (0, 0, 0)) == m.WIDEST
import types; m.wheel(types.SimpleNamespace(delta=120)); assert not m.whole and m.zoom == 2; m.zoom = 3; m.view = None
print("PASS zoom steps, gliding, riding, whole route")
a.map.last = None                             # draw the next frame afresh
print("PASS nearby characters: inside only, follow, switch off")
if len(sys.argv) > 3:                            # the game's own pictures replace the drawn symbols
    a.map.icons = u.gameicons.Icons(sys.argv[3], logs.append)
    def settle(s, t):                            # pictures arrive from the background
        a.show(s, t); e = time.time() + 5
        while len(a.map.icons.ready) < len(a.map.icons.asked) and time.time() < e: time.sleep(.01)
        a.show(s, t + .01)
    import time; settle(turned, 66); kinds = [a.map.c.type(i) for i in a.map.c.find_all()]
    assert kinds.count("image") == 6 and (u.gameicons.PLAYER, 30, 60) in a.map.images and (u.gameicons.RED_X, 30, 0) in a.map.images
    settle({**turned, "facing": 130.}, 67); assert (u.gameicons.PLAYER, 30, 88) in a.map.images or (u.gameicons.PLAYER, 30, 92) in a.map.images
    settle({**turned, "icons": [who(20, 0x7e, ("cd_icon_map_04", 259, 263, 54, 54)), who(-20, 0x1c6, shop, 1)]}, 67.5); assert [a.map.c.type(i) for i in a.map.c.find_all()].count("image") == 8
    horse, cat = ("cd_icon_map_00", 827, 109, 52, 52), ("cd_icon_map_04", 259, 263, 54, 54)
    settle({**turned, "icons": [who(20, 0x2C, horse), who(-20, 0x7e, cat)]}, 67.52)
    assert ((*horse, u.SADDLE), 22, 0) in a.map.images and ((*cat, u.FUR), 22, 0) in a.map.images
    assert not u.gameicons.is_animal(horse) and not u.gameicons.is_animal(shop)
    images = lambda: sum(a.map.c.type(i) == "image" for i in a.map.c.find_all())
    hot = {**turned, "temperature": (-21.8, -40., ("cd_icon_map_00", 205, 483, 100, 100))}
    settle(hot, 67.55); settle(hot, 67.6)        # the pointers are asked for once the arc is there
    assert images() == 10 and [i for i in a.map.c.find_all() if a.map.c.type(i) == "oval" and a.map.c.itemcget(i, "fill") == "#6bb362"]      # gauge, goal, pointer, face; green
    settle({**hot, "temperature": (0., None, None)}, 67.7); assert images() == 8
    a.show_compass.set(False); a.show(hot, 67.8); assert images() == 3; a.show_compass.set(True)               # only north is left
    print("PASS compass and temperature")
    a.show({**turned, "heading": None}, 68); assert "image" in [a.map.c.type(i) for i in a.map.c.find_all()]   # unknown direction: grey arrow
    print("PASS game icons on the map")
if len(sys.argv) > 3:
    import time
    a.roads = u.rd.Roads.load(sys.argv[3])
    ground = lambda: [i for i in a.map.c.find_all() if a.map.c.type(i) == "polygon" and a.map.c.itemcget(i, "fill") == u.GROUND["water"]]
    a.terrain = u.ter.Terrain(sys.argv[3], logs.append); s = dict(pos=(-10168.7, 748.7, 565.3), heading=0., facing=None, radius=500., marker=None, state="found")
    a.same_zoom.set(True); a.show(s, 90); assert not ground(); e = time.time() + 5      # appears by itself when ready, standing still
    while len(a.terrain.ready) < len(a.terrain.asked) and time.time() < e: time.sleep(.02)
    a.show(s, 91); assert ground(); a.show_terrain.set(False); a.show(s, 92); assert not ground(); a.show_terrain.set(True); a.same_zoom.set(False)
    print("PASS water and mountains: appear, switch off")
    for k, (pos, mk, h, up, z) in enumerate((((-10168.7, 748.7, 565.3), (-10888., 905., 422.), -146., False, 6),
                                             ((-10168.7, 748.7, 565.3), (-10888., 905., 422.), -146., True, 9),
                                             ((-10259., 763., 627.), (-7500., 0., -2500.), 120., False, 6),
                                             ((-10259., 763., 627.), (-7500., 0., -2500.), 120., False, 10))):
        a.north_up.set(up); a.map.zoom = z; a.map.view = None; a.goal = None
        s = dict(pos=pos, heading=h, facing=None, radius=None, marker=mk, state="found")
        a.show(s, 100 + 10 * k); time.sleep(.6); a.show(s, 100.5 + 10 * k); t = time.perf_counter()
        for q in range(20): a.show({**s, "heading": h + q / 5}, 101 + 10 * k); r.update_idletasks()
        print("   map", k, "frame ms %.1f" % ((time.perf_counter() - t) * 50), "items", len(a.map.c.find_all()), "road", g("Road distance"))
        a.show(s, 102 + 10 * k); t = time.time() + .3; w = a.map.w
        while time.time() < t: r.update_idletasks(); w.update_idletasks(); w.update()
        ImageGrab.grab((w.winfo_x(), w.winfo_y(), w.winfo_x() + w.winfo_width(), w.winfo_y() + w.winfo_height())).save(sys.argv[2].replace(".png", f"map{k}.png"))
    # walking the route: remaining distance falls and no reroute happens while on it
    a.goal = None; mk = (-7500., 0., -2500.); s = dict(pos=(-10259., 0., 627.), heading=0., facing=None, radius=None, marker=mk, state="found")
    a.show(s, 300); full = a.path; before = float(g("Road distance"))
    for q, (x, z, _) in enumerate(full[1:60:4]): a.show({**s, "pos": (x, 0., z)}, 301 + 4 * q)
    assert a.path is full and float(g("Road distance")) < before
    a.show({**s, "pos": (full[30][0] + 900, 0., full[30][1] + 900)}, 500); assert a.path is not full
    # riding the whole log route at 9 units/s: every decision is announced in order, right up to it
    mk = (-10888., 0., 422.); a.goal = None; a.pace = u.Pace(); s = dict(pos=(-10168.7, 0., 565.3), heading=0., facing=None, radius=None, marker=mk, state="found")
    a.show(s, 1000); full = a.path; want = list(a.turns); left = u.rd.length(full); seen = []; near = {}; t = 1000; etas = []
    for p, q in zip(full, full[1:]):
        d = u.math.dist(p[:2], q[:2]); steps = max(1, round(d / 9))
        for i in range(1, steps + 1):
            t += d / steps / 9; pos = (p[0] + (q[0] - p[0]) * i / steps, 0., p[1] + (q[1] - p[1]) * i / steps); a.show({**s, "pos": pos}, t)
            nx = a.next_turn(u.rd.progress(a.path, pos[0], pos[2])[1], 0); etas.append(g("Arrival"))
            if nx and (not seen or seen[-1] != nx[1:]): seen.append(nx[1:])
            if nx: near[nx[1]] = min(near.get(nx[1], 1e9), nx[0])
    assert a.path is full and seen == [w[1:] for w in want] and all(d < 15 for d in near.values()), (seen, want, near)
    assert g("Next junction") == "None" and etas[60] == "3 min" and etas[-1] == "under 1 min", (etas[60], etas[-1])
    a.goal = None; a.show({**s, "pos": (-10168.7, 0., 565.3)}, t + 1); c = a.map.c      # captions fit in every language
    for code in u.tr.names:
        u.tr.choose(code)
        for turning in ((1234., -90., False), (1234., 90., False), (1234., -25., True), (1234., 25., True)):
            a.map.last = None; a.map.update(True, s["pos"], 0., None, None, False, None, mk, a.path, 12345., u.eta(30000, 5.), turning)
            for i in c.find_all():
                if c.type(i) in ("text", "polygon"):
                    x0, y0, x1, y1 = c.bbox(i); assert x0 >= -2 and x1 <= 396 and y1 <= 432, (code, turning, c.bbox(i))
    u.tr.choose("zh-CN"); a.map.last = None; a.show({**s, "pos": (full[30][0], 0., full[30][1])}, t + 3)
    e = time.time() + .4; w = a.map.w
    while time.time() < e: w.update()
    ImageGrab.grab((w.winfo_x(), w.winfo_y(), w.winfo_x() + w.winfo_width(), w.winfo_y() + w.winfo_height())).save(sys.argv[2].replace(".png", "nav.png"))
    print("PASS minimap route checks")
    # chests and Abyss places, from the real game files
    a.places = u.pl.load(sys.argv[3]); chest = min(a.places["chest"], key=lambda q: abs(q[1] - 600))
    a.map.zoom = 3; a.map.whole = False; a.auto_zoom.set(False); drawn = []; icon = a.map.icon
    a.map.icon = lambda picture, *k: drawn.append((picture, *k)) or icon(picture, *k)
    def signs(pos, picture):
        a.map.last = a.map.view = None; drawn.clear(); a.show({**s, "pos": pos, "marker": None}, t + 9); return [d for d in drawn if d[0] == picture]
    beside = (chest[0] - 30, chest[1], chest[2])
    assert not signs(beside, u.gameicons.CHEST)                                         # off until asked for
    a.show_chests.set(True); q = signs(beside, u.gameicons.CHEST)
    assert any(abs(x - (178 + 42)) < 1 and abs(y - 178) < 1 for _, _, _, x, y in q), q  # 30 of 100 to the east
    assert not signs(beside, u.gameicons.ABYSS); island = max(a.places["island"], key=lambda q: q[1])
    a.show_abyss.set(True); assert signs(island, u.gameicons.ABYSS)
    high = next(q for q in a.places["chest"] if q[1] > u.pl.SKY)
    assert signs(high, u.gameicons.CHEST) and not signs((chest[0], 1900., chest[2]), u.gameicons.CHEST)      # each level its own
    a.goal = None; a.show({**s, "pos": island}, t + 20); assert len(a.path) == 2        # straight line in the sky
    a.show({**s, "pos": (-10168.7, 600., 565.3)}, t + 30); assert len(a.path) > 20      # and roads again below
    live = lambda picture: a.show({**s, "pos": beside, "marker": None, "icons": [(chest, 14, u.CHEST_ICON, picture)]}, t + 35)
    opened = u.gameicons.OPEN_CHEST; at_chest = lambda: [d[0] for d in drawn if abs(d[3] - 220) < 1 and abs(d[4] - 178) < 1]
    for picture, seen in ((None, [u.gameicons.CHEST]), (opened, [opened]), (None, [opened]), (("cd_icon_map_04", 371, 261, 54, 54), [u.gameicons.CHEST]), (opened, [opened])):
        a.map.last = None; drawn.clear(); live(picture); assert at_chest() == seen, (picture, at_chest())      # one icon, and it is remembered
    assert Settings(logs.append, cfg).data["opened_chests"] == [u.chest_key(chest)]                          # also after a restart
    a.show_chests.set(False); a.map.last = None; drawn.clear(); live(opened); assert at_chest() == [opened]; a.show_chests.set(True)
    # ores and plants: chosen by kind, saved, thinned out when the view is wide, quick to find
    a.show_chests.set(False); a.show_abyss.set(False); iron = a.places["iron"][0]; pic = u.gameicons.ORES["iron"][1]
    assert set(a.gather) <= set(a.places) and all(a.places[k] for k in a.gather); by = (iron[0] - 30, iron[1], iron[2])
    assert not signs(by, pic); a.gather["iron"].set(True); assert any(abs(q[3] - 220) < 1 and abs(q[4] - 178) < 1 for q in signs(by, pic))
    assert not signs(by, u.gameicons.ORES["copper"][1])
    for var in a.gather.values(): var.set(True)
    layer = a.signs(False); full = [q for k in a.gather for q in a.places[k] if q[1] < u.pl.SKY]; assert a.signs(False) is layer
    for x, _, z in full[::400]:
        got = {q for _, q in layer.near(x, z, 30)}; assert {q for q in full if abs(q[0] - x) <= 30 and abs(q[2] - z) <= 30} <= got
        assert len(layer.near(x, z, 2000)) < 2500
    menu = [m for m, i, text in a.entries if text == "Iron"][0]; menu.invoke(1); assert not a.gather["iron"].get() and a.gather["taro"].get()
    menu.invoke(0); assert Settings(logs.append, cfg).data["ores"] == list(u.gameicons.ORES)
    for var in a.gather.values(): var.set(False)
    # guarded areas: tinted, avoided, and both can be switched off
    a.zones = u.zn.load(sys.argv[3]); castle = {**s, "pos": (-8062., 555., -3539.), "marker": None}; tint = lambda: [i for i in a.map.c.find_withtag("frame") if a.map.c.type(i) == "polygon" and a.map.c.itemcget(i, "fill") == u.GUARDED]
    a.avoid.set(True); a.map.last = None; a.show(castle, t + 41); assert tint()
    a.roads = u.rd.Roads.load(sys.argv[3], None, a.zones.crossed); a.map.view = None; a.map.zoom = 5
    a.show({**castle, "pos": (-7960., 540., -3400.), "marker": (-8141., 503., -3477.)}, t + 41.5); assert tint() and sum(a.zones.crossed(q[:2], v[:2]) for q, v in zip(a.path, a.path[1:])) == 0
    e = time.time() + .4
    while time.time() < e: w.update()
    ImageGrab.grab((w.winfo_x(), w.winfo_y(), w.winfo_x() + w.winfo_width(), w.winfo_y() + w.winfo_height())).save(sys.argv[2].replace(".png", "guard.png"))
    a.avoid.set(False); a.show(castle, t + 42); assert not tint(); a.avoid.set(True); a.zones = None; a.show(castle, t + 43); assert not tint()
    a.places = {}; a.map.last = None; a.show(s, t + 44)                                 # table missing: still draws
    print("PASS chests and Abyss places")
a.nav = None; r.destroy(); print("PASS language checks")
