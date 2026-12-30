"""Navigation window with the minimap overlay."""
import ctypes
import locale
import math
import os
import sys
import time
import tkinter as tk
from tkinter import ttk

import nav_core as n
import gameicons
import places as pl
from gamemap import CHARACTERS, ENEMIES
import roads as rd
import terrain as ter
import zones as zn
from i18n import Msg, Translator
from settings import FOLDER, Settings

LOG = os.path.join(FOLDER, "test_log.txt")
JUMP = 200              # a longer way between two looks is fast travel
LOG_MAX = 5_000_000 # bytes; a larger log is set aside when the tool starts
AQUA = "#7fe5dc"    # route and next turn
RIM = 200           # width of the ring that hides the roads outside the round map
FRAME_MS = 10       # pause between two frames; Windows rounds it up to about 16
TEXT_S = 0.2        # the numbers in the window need no more than this
SOON = 60.0         # the next turn is highlighted from here on
OFF_ROUTE = 40.0         # recalculate when this far from the route
REROUTE_S = 3.0
FRIEND, TASK = "#3d9bff", "#ffc42e"
HORSE = 0x2C        # type of the horse's icon
SADDLE, FUR = (255, 158, 64), (128, 232, 112)     # tints: the horse, pets and other animals
CROWDED = 400       # further out only enemies and the horse are drawn; the signs would cover each other
LEVEL = 40.0        # a place this much higher or lower gets a small arrow
CHEST_ICON = 0xE1   # type of the game's own icon at a treasure chest
SHOPS = 1           # kind of row with shops and services
TOUCHING = 20       # pixels; signs of one kind closer than this become one with a number
SAME_SPOT = 4.0     # a sign this close belongs to the character
GROUND = {"land": "#14181c", "water": "#24506e", "mountain": "#35322a"}
GUARDED = "#5a2024"
KEY = "#010203"          # colour Windows treats as transparent


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def trim_log(path, most=LOG_MAX):
    """Keep one older log at most, so the file cannot grow without end."""
    try:
        if os.path.getsize(path) > most:
            os.replace(path, path + ".old")
    except FileNotFoundError:
        pass
    except OSError as e:
        log(f"WARN log not set aside: {e!r}")


cfg = Settings(log)
tr = Translator(log, cfg)


def fmt(v):
    return tr("None") if v is None else "  ".join(f"{a:.1f}" for a in v)


def chest_key(spot):
    return " ".join(str(round(v)) for v in spot)


class Pace:
    """Travel speed from successive positions, smoothed over some seconds.

    Standing still keeps the last speed, so a short stop does not spoil the
    arrival time. None until there was enough movement to judge.
    """
    STEP_S, SMOOTH_S, NEEDED_S, STILL, JUMP = 0.5, 8.0, 3.0, 0.5, 60.0

    def __init__(self):
        self.last, self.speed, self.moved = None, None, 0.0
        self.recent = 0.0                           # speed over the last seconds, stops included

    def update(self, pos, now):
        if pos is None:
            self.last = None
        elif self.last is None or now - self.last[2] > 5 * self.STEP_S:
            self.last = pos[0], pos[2], now
        elif now - self.last[2] >= self.STEP_S:
            dt = now - self.last[2]
            v = math.hypot(pos[0] - self.last[0], pos[2] - self.last[1]) / dt
            self.last = pos[0], pos[2], now
            if v < self.JUMP:
                self.recent += (v - self.recent) * min(1, dt / 2)
            if self.STILL < v < self.JUMP:          # neither a stop nor fast travel
                self.moved += dt
                self.speed = v if self.speed is None else (
                    self.speed + (v - self.speed) * min(1, dt / min(self.moved, self.SMOOTH_S)))
        return self.speed if self.moved >= self.NEEDED_S else None


def zoom_factor(speed):
    """How much further out to look when riding: 1 on foot, up to 2.5."""
    return 1 + 1.5 * min(1, max(0, (speed - 7) / 8))


def eta(left, speed):
    """Time to arrival as text, or None if the distance or the speed is unknown."""
    if left is None or speed is None:
        return None
    if left < 60 * speed:
        return Msg("under 1 min")
    minutes = round(left / speed / 60)
    if minutes < 60:
        return Msg("{minutes} min", minutes=minutes)
    return Msg("{hours} h {minutes} min", hours=minutes // 60, minutes=minutes % 60)


def advice(ahead, angle, keep):
    """What to do at the next junction, as text."""
    d = round(ahead, -1 if ahead >= 50 else None)
    d = f"{d:.0f}"
    if keep:
        return Msg("Keep right in {distance}", distance=d) if angle > 0 else Msg("Keep left in {distance}", distance=d)
    return Msg("Turn right in {distance}", distance=d) if angle > 0 else Msg("Turn left in {distance}", distance=d)


def arrow_points(turn, cx, cy, r):
    """Arrow polygon; 0 points up, positive turns clockwise (to the right)."""
    t = math.radians(turn)
    out = []
    for x, y in ((0, -r), (0.62 * r, 0.75 * r), (0, 0.38 * r), (-0.62 * r, 0.75 * r)):
        out += [cx + x * math.cos(t) - y * math.sin(t), cy + x * math.sin(t) + y * math.cos(t)]
    return out


def merge(signs, apart):
    """Join signs of one kind closer than `apart`: [(middle, sign, how many)].

    signs: [(kind or None, (x, z), sign)]; None is never joined. The result does not depend
    on the order, so that it stays the same while the game reorders its list."""
    kinds, done = {}, []
    for kind, spot, sign in sorted(signs, key=lambda s: s[1]):
        if kind is None:
            done.append((spot, sign, 1))
            continue
        same, new = kinds.setdefault(kind, []), (spot, sign, 1)
        while (i := next((i for i, g in enumerate(same) if math.dist(g[0], new[0]) < apart), None)) is not None:
            (x, z), first, n = same.pop(i)          # one group less each time, so this ends
            (x2, z2), _, m = new
            new = ((x * n + x2 * m) / (n + m), (z * n + z2 * m) / (n + m)), first, n + m
        same.append(new)
    return done + [group for same in kinds.values() for group in same]


def clip(ax, ay, bx, by, r):
    """Part of segment a-b inside a circle of radius r at the origin, or None."""
    dx, dy = bx - ax, by - ay
    a, b, c = dx * dx + dy * dy, ax * dx + ay * dy, ax * ax + ay * ay - r * r
    if a == 0:
        return None
    disc = b * b - a * c
    if disc <= 0:
        return None
    root = math.sqrt(disc)
    t0, t1 = max(0, (-b - root) / a), min(1, (-b + root) / a)
    if t0 >= t1:
        return None
    return ax + t0 * dx, ay + t0 * dy, ax + t1 * dx, ay + t1 * dy


class Overlay:
    """Borderless always-on-top window that never takes focus from the game."""

    def __init__(self, root, key, w, h, x, y):
        self.key, self.grab, self.shown = key, (0, 0), False
        self.w = win = tk.Toplevel(root)
        win.overrideredirect(True)
        win.protocol("WM_DELETE_WINDOW", lambda: None)      # only the main window closes the tool
        win.attributes("-topmost", True)
        win.attributes("-transparentcolor", KEY)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        x, y = cfg.get(key, [x, y], lambda p: len(p) == 2 and all(isinstance(c, int) for c in p)
                       and -w / 2 < p[0] < sw - w / 2 and 0 <= p[1] < sh - h / 2)
        win.geometry(f"{w}x{h}+{x}+{y}")
        self.c = tk.Canvas(win, width=w, height=h, bg=KEY, highlightthickness=0)
        self.c.pack()
        self.c.bind("<Button-1>", lambda e: setattr(self, "grab", (e.x, e.y)))
        self.c.bind("<B1-Motion>", lambda e: win.geometry(
            f"+{e.x_root - self.grab[0]}+{e.y_root - self.grab[1]}"))
        self.c.bind("<ButtonRelease-1>", lambda e: cfg.set(key, [win.winfo_x(), win.winfo_y()]))
        win.update_idletasks()
        u = ctypes.windll.user32
        u.GetParent.restype = ctypes.c_void_p
        u.GetParent.argtypes = [ctypes.c_void_p]
        u.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
        hwnd = u.GetParent(win.winfo_id())
        u.SetWindowLongW(hwnd, -20, u.GetWindowLongW(hwnd, -20) | 0x08000000 | 0x80)
        win.withdraw()

    def show(self, on):
        if on != self.shown:
            self.shown = on
            self.w.deiconify() if on else self.w.withdraw()
        return on


class GameWindow:
    """Tells whether the game is what the player is looking at."""

    def __init__(self, api=None):
        self.api, self.hwnd = api or ctypes.WinDLL("user32"), None
        if api is None:
            self.api.GetForegroundWindow.restype = ctypes.c_void_p
            self.api.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            self.api.IsIconic.argtypes = self.api.IsWindow.argtypes = [ctypes.c_void_p]

    def in_front(self, pid):
        """True while the game has the focus, or this tool has it and the game is not minimized."""
        front, owner = self.api.GetForegroundWindow(), ctypes.c_ulong()
        if not front:
            return False
        self.api.GetWindowThreadProcessId(front, ctypes.byref(owner))
        if owner.value == pid:
            self.hwnd = front
        elif owner.value != os.getpid() or not self.hwnd or not self.api.IsWindow(self.hwnd):
            return False
        return not self.api.IsIconic(self.hwnd)


class Minimap(Overlay):
    """Round road map centred on the player, with the route to the marker."""
    R, MID, ZOOMS = 140, 178, (30, 50, 75, 100, 150, 225, 350, 500, 800, 1200, 2000)
    WIDEST = 3000                               # to show a whole route

    def __init__(self, root):
        w, h, sw, sh = 396, 432, root.winfo_screenwidth(), root.winfo_screenheight()
        x, y = cfg.get("map_pos", [sw - w, sh - h], lambda p: len(p) == 2 and all(isinstance(c, int) for c in p))
        x, y = (x - 34, y - 34) if "map_pos" in cfg.data else (x, y)      # place saved before the compass was added
        super().__init__(root, "map_place", w, h, min(max(x, 0), sw - w), min(max(y, 0), sh - h))
        self.w.attributes("-alpha", 0.88)
        self.zoom = self.ZOOMS.index(cfg.get("map_radius", 100, lambda v: type(v) is int and v in self.ZOOMS))
        self.view = None                            # radius shown now; glides to the wanted one
        self.glide = 0.0
        self.whole = False                          # show the whole route
        self.last = self.captions = None
        self.icons, self.images = None, {}          # the game's own pictures, if readable
        self.c.bind("<MouseWheel>", self.wheel)
        self.c.bind("<Double-Button-1>", lambda e: setattr(self, "whole", not self.whole))

    def radius(self, factor, path, pos):
        """The radius to show now: glides towards the wanted one."""
        want = self.ZOOMS[self.zoom] * factor
        if self.whole and path:
            want = 1.15 * max(math.dist(p[:2], (pos[0], pos[2])) for p in path)
        want = min(max(want, self.ZOOMS[0]), self.WIDEST)
        now = time.perf_counter()
        gone, self.glide = now - self.glide, now
        if self.view is None or abs(want / self.view - 1) < .01:
            self.view = want
        else:
            self.view *= (want / self.view) ** min(1, 6 * gone)
        return self.view

    def icon(self, picture, size, turn, x, y):
        """Draw one of the game's pictures; False if there is none (yet)."""
        if not self.icons:
            return False
        turn = round(turn / gameicons.TURN_STEP) * gameicons.TURN_STEP % 360
        key = picture, size, turn
        if key not in self.images:
            png = self.icons.png(*key)
            if png is None:
                return False
            if len(self.images) > 2000:
                self.images.clear()
            self.images[key] = tk.PhotoImage(master=self.c, data=png)
        self.c.create_image(x, y, image=self.images[key], tags="frame")
        return True

    def gauge(self, temperature):
        """The game's temperature arc to the right of the map, in the game's proportions."""
        if not temperature or not self.icons:
            return
        now, goal, face = temperature
        k, mid = self.R / 100, self.MID             # the game's own map has a radius of 100
        if not self.icon(gameicons.GAUGE, round(150 * k), 0, mid + 90.5 * k, mid - 53 * k):
            return
        spot = lambda angle, r: (mid + r * k * math.cos(math.radians(angle)), mid + r * k * math.sin(math.radians(angle)))
        if goal is not None:
            self.icon(gameicons.GOAL, round(30 * k), goal + 90, *spot(goal, 106))
        colour = next(tint for tint, _, end in gameicons.GAUGE_PARTS if now < end)
        self.icon(gameicons.POINTER, round(45 * k), now + 90, *spot(now, 118))
        x, y = spot(now, 131)
        self.c.create_oval(x - 11, y - 11, x + 11, y + 11, fill="#%02x%02x%02x" % colour, outline="#20242a", tags="frame")
        if face:
            self.icon(face, round(15 * k), 0, x, y)

    def wheel(self, e):
        self.whole = False
        self.zoom = max(0, min(len(self.ZOOMS) - 1, self.zoom + (-1 if e.delta > 0 else 1)))
        cfg.set("map_radius", self.ZOOMS[self.zoom])

    def update(self, on, pos, heading, facing, radius, north_up, roads, marker, path, left, arrival=None, turn=None, icons=(), terrain=None, factor=1.0, compass=True, temperature=None, places=None, zones=None):
        if not self.show(on and pos is not None):
            self.last = self.view = None
            return
        view = radius or self.radius(factor, path, pos)
        ground = terrain.shapes(pos[0], pos[2], view) if terrain else ()
        state = (len(ground), round(pos[0], 1), round(pos[2], 1), heading and round(heading, 1), facing and round(facing), radius, north_up,
                 tuple((round(x, 1), round(z, 1), *rest) for (x, _, z), *rest in icons), self.icons and len(self.icons.ready),
                 marker, round(view, 1), zones, places, places and round(pos[1] / 10), len(path or ()), left and round(left), arrival and str(arrival),
                 turn and (str(advice(*turn)), turn[0] < SOON), tr.code, compass,
                 temperature and tuple(t if t is None or isinstance(t, tuple) else round(t, 1) for t in temperature))
        if state == self.last:
            return
        self.last = state
        c, r, mid = self.c, self.R, self.MID
        up = 0 if north_up or heading is None else math.radians(heading)
        face = up if facing is None and heading is None else math.radians(heading if facing is None else facing)
        k, sin, cos = r / view, math.sin(up), math.cos(up)

        def at(x, z):
            dx, dz = x - pos[0], z - pos[2]
            return (dx * cos - dz * sin) * k, -(dx * sin + dz * cos) * k

        def draw(run, **style):
            if len(run) > 2:
                c.create_line(run, capstyle="round", joinstyle="round", tags="frame", **style)

        def polyline(pts, **style):
            """Draw the parts of a line that lie inside the circle."""
            run, lim = [], r - 2
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                s = clip(ax, ay, bx, by, lim)
                if s is None:
                    draw(run, **style)
                    run = []
                    continue
                if not run or s[0] != ax or s[1] != ay:
                    draw(run, **style)
                    run = [s[0] + mid, s[1] + mid]
                run += [s[2] + mid, s[3] + mid]
            draw(run, **style)

        def caption(x, y, text, colour, size, room=2 * mid, margin=6):
            """Text on a dark plate, shrunk until it fits; returns its box."""
            while True:
                items = [c.create_text(x + off, y + off, text=text, fill=fill, font=("Segoe UI", size, "bold"),
                                       tags="caption") for off, fill in ((1, "black"), (0, colour))]
                box = c.bbox(items[1])
                if box[2] - box[0] <= room or size <= 8:
                    plate = c.create_rectangle(box[0] - margin, box[1], box[2] + 6, box[3], fill="#14181c", outline="", tags="caption")
                    c.tag_lower(plate, items[0])
                    return box
                c.delete(*items)
                size -= 1

        direct = marker and (math.dist((pos[0], pos[2]), (marker[0], marker[2])),
                             math.degrees(math.atan2(marker[0] - pos[0], marker[2] - pos[2]) - up))
        captions = (left and round(left), str(arrival), direct and (round(direct[0]), round(direct[1] / 5)), turn and (str(advice(*turn)), round(turn[1]), turn[0] < SOON), tr.code)
        renew = captions != self.captions           # text is slow to draw and changes rarely
        self.captions = captions
        c.delete(*(("frame", "caption") if renew else ("frame",)))
        c.create_oval(mid - r, mid - r, mid + r, mid + r, fill=GROUND["land"], outline="", tags="frame")
        a, b, x0, z0 = k * cos, k * sin, pos[0], pos[2]
        for square in ground:
            for kind, points in square:
                c.create_polygon([v for x, z in points for v in (
                    mid + (x - x0) * a - (z - z0) * b, mid - (x - x0) * b - (z - z0) * a)],
                    fill=GROUND[kind], outline="", tags="frame")
        for x1, x2, z1, z2 in zones.near(x0, z0, view) if zones else ():
            c.create_polygon([v for x, z in ((x1, z1), (x2, z1), (x2, z2), (x1, z2)) for v in (
                mid + (x - x0) * a - (z - z0) * b, mid - (x - x0) * b - (z - z0) * a)],
                fill=GUARDED, outline=GUARDED, tags="frame")
        if roads:
            width = 4 if view < 90 else 3 if view < 200 else 2 if view < 500 else 1
            for road in roads.lines(x0, z0, view, max([1] + [q // 60 for q in self.ZOOMS if q <= view])):
                c.create_line([v for x, z in road for v in (
                    mid + (x - x0) * a - (z - z0) * b, mid - (x - x0) * b - (z - z0) * a)],
                    fill="#74808c", width=width, tags="frame")
        if path:
            here, spots = (0, 0), [(*at(*p[:2]), p[2]) for p in path]
            if math.hypot(*spots[0][:2]) > 6:
                spots.insert(0, (*here, False))
                spots[1] = (*spots[1][:2], True)
            for off in (True, False):               # dashed: open ground, solid: road
                run = []
                for a, b in zip(spots, spots[1:]):
                    if b[2] is off:
                        run = run or [a[:2]]
                        run.append(b[:2])
                    if b[2] is not off or b is spots[-1]:
                        for width, colour in ((8, "#000000"), (5, AQUA)):
                            polyline(run, fill=colour, width=width, **({"dash": (8, 5)} if off else {}))
                        run = []
        # The roads are not cut at the rim: a wide ring in the transparent colour hides the rest.
        c.create_oval(mid - r - RIM / 2, mid - r - RIM / 2, mid + r + RIM / 2, mid + r + RIM / 2, outline=KEY, width=RIM, tags="frame")
        c.create_oval(mid - r, mid - r, mid + r, mid + r, outline="#c8b48c", width=3, tags="frame")
        if compass:
            self.gauge(temperature)
        for picture, letter, angle in ((gameicons.EAST, "E", 90), (gameicons.WEST, "W", 270),
                                       (gameicons.SOUTH, "S", 180), (gameicons.NORTH, "N", 0)):
            if compass or letter == "N":            # like on the game's map: on the rim, pointing outwards
                angle -= math.degrees(up)
                x, y = (mid + (r + 17) * f for f in (math.sin(math.radians(angle)), -math.cos(math.radians(angle))))
                if not self.icon(picture, gameicons.MARK_SIZE, angle, x, y):
                    c.create_text(x, y, text=letter, fill="#ffffff", font=("Segoe UI", 12, "bold"), tags="frame")
        for picture, (x, y, z) in places.near(x0, z0, view) if places else ():      # below the people
            px, py = at(x, z)
            if math.hypot(px, py) < r - 12 and (picture != gameicons.OPEN_CHEST or view <= CROWDED):
                px, py = mid + px, mid + py
                size = 22 if picture == gameicons.OPEN_CHEST else (26 if view <= CROWDED else 18) - (4 if picture in places.crowded else 0)
                if not self.icon(picture, size, 0, px, py):
                    c.create_rectangle(px - 5, py - 5, px + 5, py + 5, fill="#c89b5a", outline="black", tags="frame")
                if view <= CROWDED and abs(y - pos[1]) > LEVEL:
                    up_down = -1 if y > pos[1] else 1
                    px, py = px + 13, py + 5 * up_down
                    c.create_polygon(px - 5, py - 4 * up_down, px + 5, py - 4 * up_down, px, py + 5 * up_down,
                                     fill="white", outline="black", tags="frame")
        named = [(x, z) for (x, _, z), row, *_ in icons if row != CHARACTERS]
        tasks = [(x, z) for (x, _, z), _, _, picture in icons if picture and "_quest_" in picture[0]]
        signs = []
        for (x, _, z), row, kind, picture in icons:
            person = row == CHARACTERS
            foe, horse = person and kind in ENEMIES, person and kind == HORSE
            level = 3 if foe else 2 if horse else 1 if picture else 0
            if view > CROWDED and level < 2 or level == 0 and (not person or any(math.dist((x, z), q) < SAME_SPOT for q in named)):
                continue                            # too far out, nothing to show, or already shown by its sign
            ring = FRIEND if picture and "_mercenary_" in picture[0] else \
                TASK if any(math.dist((x, z), q) < SAME_SPOT for q in tasks) else None
            animal = picture and gameicons.is_animal(picture)
            same = None if level > 1 or ring else "animal" if animal else "shop" if row == SHOPS else picture or "person"
            signs.append((same, (x, z), (level, picture, ring, SADDLE if horse else FUR if animal else None)))
        near = [(at(*spot), sign, count) for spot, sign, count in merge(signs, TOUCHING / k)]
        near = [q for q in near if math.hypot(*q[0]) < r - 9]
        for level in (0, 1, 2, 3):                  # plain people, the game's pictures, the horse, enemies
            for (px, py), (its_level, picture, ring, tint), count in near:
                if its_level != level:
                    continue
                px, py = mid + px, mid + py
                if level == 3:                             # a red diamond, like on the game's own map
                    c.create_polygon(px, py - 8, px + 7, py, px, py + 8, px - 7, py,
                                     fill="#ff1e14", outline="black", width=2, tags="frame")
                    continue
                large = picture and picture[3] >= 90        # shops and houses; the others are small signs
                if picture and ring:
                    c.create_oval(px - 13, py - 13, px + 13, py + 13, outline=ring, width=3, tags="frame")
                if not picture or not self.icon((*picture, tint) if tint else picture, 26 if large else 22, 0, px, py):
                    c.create_oval(px - 3, py - 3, px + 3, py + 3, fill=ring or ("#%02x%02x%02x" % tint if tint else "#b4ae9c"),
                                  outline="black", tags="frame")
                if count > 1:                       # several of one kind
                    x, y = (px + 11, py + 9) if picture else (px + 9, py)
                    for off, fill in ((1, "black"), (0, "white")):
                        c.create_text(x + off, y + off, text=count, fill=fill, font=("Segoe UI", 9, "bold"), tags="frame")
        if marker:
            mx, my = at(marker[0], marker[2])
            d = math.hypot(mx, my)
            if d > r - 18:                          # out of view: keep it at the rim
                mx, my = mx * (r - 18) / d, my * (r - 18) / d
            if not self.icon(gameicons.RED_X, 30, 0, mid + mx, mid + my):
                c.create_oval(mid + mx - 7, mid + my - 7, mid + mx + 7, mid + my + 7,
                              fill="#e8402a", outline="white", width=2, tags="frame")
        if turn and renew:
            colour = AQUA if turn[0] < SOON else "white"
            x0, y0, _, y1 = caption(mid + 14, 2 * mid + 37, advice(*turn).render(tr), colour, 13, 2 * mid - 40, 28)
            c.create_polygon(arrow_points(turn[1], x0 - 14, (y0 + y1) / 2, 10), outline="black", fill=colour, tags="caption")
        if heading is None or not self.icon(gameicons.PLAYER, 30, math.degrees(face - up), mid, mid):
            c.create_polygon(arrow_points(math.degrees(face - up), mid, mid, 11), outline="black",
                             fill="#808080" if heading is None else "#4fc3ff", tags="frame")
        c.tag_raise("caption")
        if left is not None and renew:
            distance, angle = direct
            x0, y0, _, y1 = caption(mid + 14, 2 * mid + 62, Msg("Direct {distance}", distance=f"{distance:.0f}").render(tr), "#d8d2c4", 12, 2 * mid - 40, 28)
            c.create_polygon(arrow_points(angle, x0 - 14, (y0 + y1) / 2, 9), outline="black", fill="#d8d2c4", tags="caption")
            caption(mid, 2 * mid + 11, Msg("Route {distance}", distance=f"{left:.0f}").render(tr) + (f"  ·  {arrival.render(tr)}" if arrival else ""), AQUA, 14)


def system_language(codes, name=None):
    """The offered language closest to the one Windows uses, else English."""
    if name is None:
        name = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
    name = name.replace("_", "-")
    same = [c for c in codes if c.split("-")[0] == name.split("-")[0]]
    return name if name in codes else same[0] if same else "en"


def ask_language(root):
    """First start: choose a language before anything else. False if the window was closed."""
    if cfg.data.get("language") in tr.tables:
        return True
    root.title("Crimson Desert Navigation")
    root.resizable(False, False)
    box, picked = tk.Frame(root, padx=24, pady=16), tk.StringVar(root)
    box.pack()
    tk.Label(box, text="Choose your language", font=("Segoe UI", 13)).grid(row=0, column=0, columnspan=3, pady=(0, 10))
    likely = system_language(list(tr.names))
    for i, (code, name) in enumerate(tr.names.items()):
        button = tk.Button(box, text=name, width=20, pady=6, command=lambda c=code: picked.set(c))
        button.grid(row=1 + i // 3, column=i % 3, padx=4, pady=4)
        button.bind("<Return>", lambda _e, c=code: picked.set(c))
        if code == likely:
            button.configure(default="active", bg="#d6f3f0")
            button.focus_set()
    root.protocol("WM_DELETE_WINDOW", lambda: picked.set(""))
    root.lift()
    root.wait_variable(picked)
    if picked.get():
        tr.choose(picked.get())
        box.destroy()
    return bool(picked.get())


class App:
    def __init__(self, root):
        self.root, self.nav, self.bad_pid = root, None, None
        self.last_pos, self.watch_until = None, 0.0
        self.last_scan = self.last_log = self.last_text = 0.0
        self.last_marker = None
        root.attributes("-topmost", True)
        root.resizable(False, False)
        self.vars = {}
        self.entries = []                           # (menu, index, English text)
        self.texts = []                             # (widget, English text)
        top = tk.Frame(root)
        top.grid(row=0, column=0, columnspan=2, sticky="e", padx=8, pady=(6, 0))
        self.add(tk.Label(top), "Language").pack(side="left", padx=4)
        self.lang = ttk.Combobox(top, state="readonly", width=19, values=list(tr.names.values()))
        self.lang.current(list(tr.names).index(tr.code))
        self.lang.bind("<<ComboboxSelected>>", self.change_language)
        self.lang.pack(side="left")
        self.msg = Msg("Waiting for the game...")
        self.status = tk.StringVar()
        tk.Label(root, textvariable=self.status, wraplength=460, justify="left",
                 fg="#0050a0").grid(row=1, column=0, columnspan=2, sticky="w", padx=8, pady=6)
        for i, key in enumerate(("Position", "Camera heading", "Character facing", "Marker position",
                                 "Distance to marker", "Turn to marker", "Road distance",
                                 "Arrival", "Next junction"), 2):
            self.add(tk.Label(root), key).grid(row=i, column=0, sticky="w", padx=8)
            self.vars[key] = tk.StringVar()
            tk.Label(root, textvariable=self.vars[key], font=("Consolas", 12), width=32,
                     anchor="w").grid(row=i, column=1, sticky="w")
        self.show_map = self.check(11, "show_map", True, "Show minimap (drag to move, scroll to zoom)")
        self.north_up = self.check(12, "north_up", False, "North up")
        self.same_zoom = self.check(13, "same_zoom", False, "Same zoom as the game's minimap")
        self.show_people = self.check(14, "show_people", True, "Show nearby characters and places")
        self.show_terrain = self.check(15, "show_terrain", True, "Show water and mountains")
        self.auto_zoom = self.check(16, "auto_zoom", True, "Zoom out when moving fast")
        self.show_compass = self.check(17, "show_compass", True, "Show compass and temperature")
        self.show_chests = self.check(18, "show_chests", False, "Show all treasure chests (spoiler)")
        self.show_abyss = self.check(19, "show_abyss", False, "Show Abyss islands and ruins (spoiler)")
        self.avoid = self.check(20, "avoid_guards", True, "Avoid castles, manors and police areas")
        self.gather = {**self.choice(21, 0, "ores", "Ores to show", gameicons.ORES),
                       **self.choice(21, 1, "plants", "Plants to show", gameicons.PLANTS)}
        self.map, self.window = Minimap(root), GameWindow()
        self.roads = self.path = self.goal = self.terrain = self.zones = None
        self.places, self.layer_key, self.layer = {}, None, None
        self.opened = set(cfg.get("opened_chests", [], lambda v: isinstance(v, list) and all(isinstance(k, str) for k in v)))
        self.last_route, self.pace, self.turns = -REROUTE_S, Pace(), []
        self.relabel()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.tick()

    def check(self, row, key, default, text):
        var = tk.BooleanVar(value=cfg.get(key, default, lambda v: isinstance(v, bool)))
        self.add(tk.Checkbutton(self.root, variable=var, command=lambda: cfg.set(key, var.get())), text
                 ).grid(row=row, column=0, columnspan=2, sticky="w", padx=8)
        return var

    def choice(self, row, column, key, text, kinds):
        """A menu to tick what to show; returns {kind: variable}. Saved as a list of kinds."""
        saved = cfg.get(key, [], lambda v: isinstance(v, list))
        chosen = {kind: tk.BooleanVar(value=kind in saved) for kind in kinds}
        button = self.add(tk.Menubutton(self.root, relief="raised", indicatoron=True), text)
        menu = button["menu"] = tk.Menu(button, tearoff=False)

        def save(value=None):
            for var in chosen.values() if value is not None else ():
                var.set(value)
            cfg.set(key, [kind for kind, var in chosen.items() if var.get()])
        self.entry(menu, "command", "All", command=lambda: save(True))
        self.entry(menu, "command", "None", command=lambda: save(False))
        menu.add_separator()
        for kind, (name, _) in kinds.items():
            self.entry(menu, "checkbutton", name, variable=chosen[kind], command=save)
        button.grid(row=row, column=column, sticky="w", padx=8, pady=(4, 8))
        return chosen

    def entry(self, menu, kind, text, **options):
        menu.add(kind, **options)
        self.entries.append((menu, menu.index("end"), text))

    def signs(self, sky):
        """Chests, Abyss places, ores and plants that are switched on, for the ground or the sky."""
        on = [k for k, var in self.gather.items() if var.get()]
        on += [k for k, var in ((pl.RUIN, self.show_abyss), (pl.ISLAND, self.show_abyss), (pl.CHEST, self.show_chests)) if var.get()]
        key = id(self.places), sky, on, self.opened     # note_chests makes a new set for every change
        if key != self.layer_key:
            pictures = {pl.RUIN: gameicons.RUIN, pl.ISLAND: gameicons.ABYSS, pl.CHEST: gameicons.CHEST,
                        **{k: picture for k, (_, picture) in (gameicons.ORES | gameicons.PLANTS).items()}}
            found = [(gameicons.OPEN_CHEST if k == pl.CHEST and chest_key(spot) in self.opened else pictures[k], spot)
                     for k in on for spot in self.places.get(k, ())
                     if (spot[1] > pl.SKY) == sky or k == pl.ISLAND and not sky]      # from the ground: the islands above, not their chests
            self.layer = pl.Layer(found, [pictures[k] for k in self.gather]) if found else None
            self.layer_key = key
        return self.layer

    def add(self, widget, text):
        self.texts.append((widget, text))
        return widget

    def relabel(self):
        self.root.title(tr("Crimson Desert Navigation Test"))
        for widget, text in self.texts:
            widget["text"] = tr(text)
        for menu, index, text in self.entries:
            menu.entryconfigure(index, label=tr(text))
        self.status.set(self.msg.render(tr))
        if not self.nav:                            # live values refresh themselves
            for v in self.vars.values():
                v.set(tr("None"))

    def change_language(self, _event=None):
        tr.choose(list(tr.names)[self.lang.current()])
        self.lang.selection_clear()
        self.relabel()

    def tell(self, msg):
        self.msg = msg
        self.status.set(msg.render(tr))

    def say(self, text, **values):
        self.tell(Msg(text, **values))
        log(str(self.msg))

    def tick(self):
        begin = time.perf_counter()
        try:
            self.step()
        except n.NavError as e:
            if self.nav and not self.nav.r.alive():
                self.detach("Game has exited")
            else:
                self.tell(e.msg)
        except Exception as e:                      # keep the window able to restore
            log(f"ERROR {e!r}")
            self.tell(Msg("Error: {detail}", detail=repr(e)))
        self.root.update_idletasks()                # paint now, so that it counts as work
        work = 1000 * (time.perf_counter() - begin)
        # Wait at least as long as the work took: never more than about half a core.
        self.root.after(max(FRAME_MS, round(work)) if self.nav else 50, self.tick)

    def detach(self, msg):
        self.nav.close()
        self.nav, self.window = None, GameWindow()
        self.map.show(False)
        for source in (self.terrain, self.map.icons):
            if source:
                source.close()
        self.roads = self.path = self.goal = self.terrain = self.zones = None
        self.places = {}
        self.pace = Pace()
        for v in self.vars.values():
            v.set(tr("None"))
        self.say(msg)

    def step(self):
        now = time.monotonic()
        if not self.nav:
            if now - self.last_scan < 2:
                return
            self.last_scan = now
            pid = n.find_pid()
            if pid is None or pid == self.bad_pid:
                return
            try:
                self.nav = n.Navigator(pid, log, cfg.get("minimap_at", None, lambda v: type(v) is int))
            except n.NavError as e:
                self.bad_pid = pid                  # one attempt per game process
                self.say("Connection failed: {reason}", reason=e.msg)
                return
            try:
                self.map.icons = gameicons.Icons(self.nav.game_dir, log)
            except gameicons.IconError as e:
                self.map.icons = None
                log(f"WARN using plain map symbols: {e}")
            wet = None
            try:
                self.terrain = ter.Terrain(self.nav.game_dir, log)
                wet = self.terrain.water()
            except ter.TerrainError as e:
                log(f"WARN water or mountains are missing: {e}")
            try:
                self.places = pl.load(self.nav.game_dir)
                log("places: " + ", ".join(f"{len(v)} {k}" for k, v in self.places.items()))
            except pl.PlacesError as e:
                log(f"WARN chests and Abyss places are missing: {e}")
            try:
                self.zones = zn.load(self.nav.game_dir)
            except zn.ZonesError as e:
                log(f"WARN routes cannot avoid guarded areas: {e}")
            try:
                self.roads = rd.Roads.load(self.nav.game_dir, wet, self.zones and self.zones.crossed)
                self.say("Connected (read-only). Load a save, then place a red X on the world map.")
            except rd.RoadError as e:
                self.say("Connected, but roads are unavailable, so the minimap shows a straight line: {reason}",
                         reason=e.msg)
            return
        if not self.nav.r.alive():
            self.detach("Game has exited")
            return
        self.show(self.nav.sample(), now)
        if self.nav.target.known:
            cfg.set("minimap_at", self.nav.target.known)    # found at once when the tool is opened again

    def note_chests(self, icons):
        """Learn from the game's own icons which chests are open; return the icons without those chests."""
        rest, opened = [], set(self.opened)
        for icon in icons:
            spot, _, kind, picture = icon
            chest = kind == CHEST_ICON and next((c for c in self.places.get(pl.CHEST, ()) if math.dist(c, spot) < SAME_SPOT), None)
            if not chest:
                rest.append(icon)
            elif picture == gameicons.OPEN_CHEST:
                opened.add(chest_key(chest))
            elif picture:                           # shown closed: another save, or filled again
                opened.discard(chest_key(chest))
        if opened != self.opened:
            log(f"opened chests known: {len(opened)}")
            self.opened = opened
            cfg.set("opened_chests", sorted(opened))
        return rest

    def plan(self, pos, marker, now):
        """Keep the route up to date; return (remaining path, distance left, next turn)."""
        if not pos or not marker:
            self.path = self.goal = None
            return None, None, None
        here, goal = (pos[0], pos[2]), (marker[0], marker[2])
        roads = None if pos[1] > pl.SKY else self.roads         # no roads between the Abyss islands
        avoid = self.avoid.get()
        if (goal, roads, avoid) == self.goal:
            off, left, rest = rd.progress(self.path, *here)
            if off <= OFF_ROUTE or now - self.last_route < REROUTE_S:
                return rest, left + off, self.next_turn(left, off)
        self.goal, self.last_route = (goal, roads, avoid), now
        if roads:
            roads.avoid = avoid
        self.path = roads.route(here, goal) if roads else [(*here, False), (*goal, True)]
        self.turns = roads.turns(self.path) if roads else []
        off, left, rest = rd.progress(self.path, *here)
        return rest, left + off, self.next_turn(left, off)

    def next_turn(self, left, off):
        """(distance to it, angle, keep) of the next decision on the route, or None."""
        return next(((left - at + off, angle, keep) for at, angle, keep in self.turns if at < left), None)

    def show(self, s, now):
        pos = s["pos"]
        if pos and self.last_pos and math.dist(pos, self.last_pos) > JUMP:
            self.watch_until = now + 15     # after fast travel: log closely what the game shows
        self.last_pos = pos or self.last_pos
        dist, turn = n.guide(pos, s["marker"], s["heading"])
        front = self.window.in_front(self.nav.r.pid)
        path, left, turning = self.plan(pos, s["marker"], now)
        arrival = eta(left, self.pace.update(pos, now))
        sky = bool(pos) and pos[1] > pl.SKY         # the ground far below would only confuse
        icons = s.get("icons", ())
        if self.places:
            rest = self.note_chests(icons)
            icons = rest if self.show_chests.get() else icons       # one icon per chest
        self.map.update(self.show_map.get() and front, pos, s["heading"], s["facing"], s["radius"] if self.same_zoom.get() else None,
                        self.north_up.get(), None if sky else self.roads, s["marker"], path, left, arrival, turning,
                        icons if self.show_people.get() else (),
                        self.terrain if self.show_terrain.get() and not sky else None,
                        zoom_factor(self.pace.recent) if self.auto_zoom.get() else 1.0,
                        self.show_compass.get(), s.get("temperature"), self.signs(sky),
                        self.zones if self.avoid.get() and not sky else None)
        if not 0 <= now - self.last_text < TEXT_S:
            self.last_text = now
            self.show_texts(s, dist, turn, left, arrival, turning)
        changed = s["marker"] != self.last_marker
        if now - self.last_log >= (0.25 if changed or now < self.watch_until else 2):
            self.last_log, self.last_marker = now, s["marker"]
            foes = [math.dist(p, pos) for p, row, kind, _ in icons if row == CHARACTERS and kind in ENEMIES] if pos else []
            log(f"pos={pos} heading={s['heading']} facing={s['facing']} radius={s['radius']} "
                f"state={s['state']} marker={s['marker']} dist={dist} turn={turn} road={left} "
                f"front={front} speed={self.pace.speed} eta={arrival} next={turning} "
                f"icons={len(icons)} enemies={len(foes)} nearest={min(foes, default=None)} view={self.map.view} shown={self.show_people.get()}")

    def show_texts(self, s, dist, turn, left, arrival, turning):
        deg = lambda a: tr("None") if a is None else f"{a:.0f}°"
        for key, text in {
            "Position": fmt(s["pos"]),
            "Camera heading": deg(s["heading"]),
            "Character facing": deg(s["facing"]),
            "Marker position": fmt(s["marker"]) if s["marker"] else
                tr("Searching for the map...") if s["state"] == "searching" else
                tr("Not supported") if s["state"] == "unsupported" else tr("No red X on the map"),
            "Turn to marker": tr("None") if turn is None else
                f"{abs(turn):.0f}° " + tr("right" if turn >= 0 else "left"),
            "Distance to marker": tr("None") if dist is None else f"{dist:.0f}",
            "Road distance": tr("None") if left is None else f"{left:.0f}",
            "Arrival": arrival.render(tr) if arrival else tr("None"),
            "Next junction": advice(*turning).render(tr) if turning else tr("None"),
        }.items():
            self.vars[key].set(text)

    def on_close(self):
        if self.nav:
            self.nav.close()
        self.root.destroy()


if __name__ == "__main__":
    trim_log(LOG)
    log("--- start ---")
    root = tk.Tk()
    test = "--selftest" in sys.argv
    if test or ask_language(root):
        app = App(root)
        if test:
            root.after(2500, app.on_close)
        root.mainloop()
    else:
        root.destroy()
