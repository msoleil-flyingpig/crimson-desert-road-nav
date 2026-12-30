"""Finds the game's minimap object and reads the player's red X and the view from it."""
import math
import struct
import threading
import time

SEARCHING, NO_MARKER, FOUND, UNSUPPORTED = "searching", "none", "found", "unsupported"

# Class tables, relative to the module base.
ROOT_VT, CANVAS_VT, ICON_VT = 0x4C21220, 0x4C20E48, 0x4C20918
CLASSES = (
    (ROOT_VT, b".?AVUIGamePlayControlRootMiniMap@uiCommonScript@pa@@\0"),
    (CANVAS_VT, b".?AVUIGamePlayControlCommon_MiniMapIconCanvas@uiCommonScript@pa@@\0"),
    (ICON_VT, b".?AVUIGamePlayControlCommon_MiniMapIcon@uiCommonScript@pa@@\0"),
)
ICONS, NEARBY = 0x238, 0x248                                    # minimap members: icon rows
PLAYER, TERRAIN, CANVAS = 0x330, 0x3F8, 0x448                   # other minimap members
FLAGS, XYZ, OWNER, ARROW = 0xDE, 0xE0, 0x110, 0x118             # icon members
MATRIX = 0x48                                                   # UI element member
MAP_SIZE, ICON_SIZE = CANVAS + 8, ARROW + 8     # as much of the objects as we need

CHARACTERS, RED_X = 12, 20      # kinds of icon rows
ENEMIES = {0x18}                # character types the game marks with a red diamond
STYLE, LAYERS = 0xA8, 0x38      # UI element -> its style -> background pictures, front one first
LAYER_FILE, LAYER_BOX = 0x18, 0x58      # name (address, size); left, top, width, height
PICTURES = b"ui/texture/"
HUD = 0x380                     # minimap member: the element that holds everything on screen
NAME, PARTS = 0x68, 0x30        # UI element: its name, its children
GAUGE = (b"MinimapDisplayWrap", b"TemperatureGaugeContainer", b"TemperatureGauge", b"TemperatureGauge.TemperatureGaugeBackground")
GOAL_TIP, NOW_TIP = b"TemperatureGauge.TemperatureGoalGaugeTip", b"TemperatureGauge.TemperatureCurrentGaugeTip"
NOW_PICTURE = NOW_TIP + b"Icon", NOW_TIP + b"Status"
MAX_PARTS = 300
GAUGE_TIME = 0.5                # seconds between two looks at the temperature
PICTURE_TIME = 1.0              # seconds before the pictures are looked up again
CURRENT = 3                     # flags of a red X that is not a leftover

SEARCH_INTERVAL = 10.0          # seconds between the starts of two searches
CLOSE_TIMEOUT = 2.0
SCAN_WINDOW = 1 << 20           # find() holds the interpreter lock: keep each call short
MAX_CANDIDATES = 256
MAX_PLAYER_DISTANCE = 200.0
MISFIT_TIMEOUT = 30.0           # fast travel makes the positions disagree for a while
MAX_ICON_LAG = 2.0              # units between the player's icon and position in motion
MAX_ROWS, MAX_ICONS = 1024, 2048        # MAX_ICONS: per kind, all rows together
MAX_LOGGED = 10
MAX_TYPES = 300                 # different icons written to the log
NEARBY_RADIUS = 500.0
UNITS_AT_ZOOM_1 = 256.0
MIN_ZOOM, MAX_ZOOM = 0.05, 100.0
MATRIX_TOLERANCE = 0.01

U64 = struct.Struct("<Q")
VEC3 = struct.Struct("<3f")
ARRAY = struct.Struct("<QII")           # items, count, capacity
ROW = struct.Struct("<8xI4xQII")        # kind, then the array of icon pointers


class GameMap:
    def __init__(self, memory, base, player, log, known=None):
        """known: address where the minimap was last time; tried before a long search."""
        self._memory, self._base, self._player, self._log = memory, base, player, log
        self._stop = threading.Event()
        self._search = None
        self._last_start = -math.inf
        self._map = None                # address of the live minimap
        self.known = known              # where it was last; the game tends to keep it there
        self._misfit_since = None       # when its position stopped fitting the player's
        self._types = set()             # icons seen so far
        self._pictures, self._pictures_since = {}, -math.inf
        self._gauge, self._gauge_since = None, -math.inf
        self._forget_marker()
        wrong = [name for offset, name in CLASSES if not self._class_is(offset, name)]
        self._supported = not wrong
        if wrong:
            names = ", ".join(name.rstrip(b"\0").decode() for name in wrong)
            log(f"WARN: unknown game version, class not where expected: {names}")

    def read(self, now):
        """Return (state, marker, view). Never blocks."""
        if not self._supported:
            return UNSUPPORTED, None, None
        player = self._player()
        self._collect_search(player)
        if self._map is None and self.known and self._is_live(self.known, player):
            self._map = self.known
            self._log(f"minimap is where it was: {self.known:#x}")
        if self._map is not None:
            root = self._read_map(self._map)
            if root is None:
                reason = "object no longer valid"
            elif self._misfit_expired(root, player, now):
                reason = f"its position did not fit for {MISFIT_TIMEOUT:.0f} s"
            else:
                self._update_marker(root)
                return self._state, self._marker, self._view(root)
            self._log(f"minimap at {self._map:#x} lost: {reason}")
            self._map = self._misfit_since = None
            self._forget_marker()
        self._start_search(now, player)
        return SEARCHING, None, None

    def icons(self, now):
        """Return [(position, kind of row, type, picture)] of everything the game's own map
        shows near the player, red X and player excluded; call after read().

        picture: (sheet, left, top, width, height) in the interface archive, or None."""
        root = None if self._map is None else self._read_map(self._map)
        rows = None if root is None else self._icon_rows(root, NEARBY)
        if rows is None:
            return []
        place = VEC3.unpack_from(root, PLAYER)
        if not 0 <= now - self._pictures_since < PICTURE_TIME:      # pictures change rarely
            self._pictures, self._pictures_since = {}, now
        found = []
        for row, pointer in rows:
            icon = None if row == RED_X else self._read_icon(pointer)
            if icon is None:            # the game is changing the list
                continue
            kind, position, owner, element = icon
            distance = math.dist(position, place)
            if row == CHARACTERS and kind == 0 or owner != self._map or not distance <= NEARBY_RADIUS:
                continue                # 0 is the player; NaN fails the comparison
            key = pointer, kind, element
            if key not in self._pictures:
                self._pictures[key] = self._picture(element)
            picture = self._pictures[key]
            found.append((position, row, kind, picture))
            seen = row, kind, picture
            if seen not in self._types and len(self._types) < MAX_TYPES:
                self._types.add(seen)
                self._log(f"new icon: row {row}, type {kind:#x}, {distance:.0f} units away, picture {picture}")
        return found

    def temperature(self, now):
        """Return (pointer now, pointer goal, picture) of the game's temperature gauge, or None.

        The pointers are degrees clockwise from the right-hand side; the goal may be None."""
        if self._map is None:
            self._gauge_since = -math.inf
            return None
        if not 0 <= now - self._gauge_since < GAUGE_TIME:
            self._gauge, self._gauge_since = self._read_gauge(), now
        return self._gauge

    def _read_gauge(self):
        element = self._pointer(self._map + HUD)
        for name in GAUGE:
            element = self._part(element, name)
        tip = self._part(element, NOW_TIP)
        now = None if tip is None else self._turn_and_zoom(tip)
        if now is None:
            return None
        goal = self._part(element, GOAL_TIP)
        goal = None if goal is None else self._turn_and_zoom(goal)
        for name in NOW_PICTURE:
            tip = self._part(tip, name)
        return now[0], goal and goal[0], None if tip is None else self._picture(tip)

    def _part(self, element, name):
        """The child of a UI element with this name, or None."""
        array = None if not element else self._read(element + PARTS, ARRAY.size)
        items = None if array is None else self._read_array(ARRAY.unpack(array), MAX_PARTS, 8)
        for child, in U64.iter_unpack(items or b""):
            ref = self._pointer(child + NAME)
            text = None if not ref else self._read(ref, 12)
            if text is not None:
                address, size = struct.unpack("<QI", text)
                if size == len(name) and self._read(address, size) == name:
                    return child
        return None

    def _icon_rows(self, root, member):
        """Return [(kind of row, icon address)], or None if a list is unreadable."""
        rows = self._read_array(ARRAY.unpack_from(root, member), MAX_ROWS, ROW.size)
        if rows is None:
            return None
        found = {}
        for kind, *array in ROW.iter_unpack(rows):
            items = self._read_array(array, MAX_ICONS - len(found), 8)
            if items is None:
                return None
            found.update((pointer, kind) for pointer, in U64.iter_unpack(items))
        return [(kind, pointer) for pointer, kind in found.items()]

    def _picture(self, element):
        """The picture a UI element shows, or None if it shows none."""
        style = self._pointer(element + STYLE)
        layers = None if not style else self._pointer(style + LAYERS)
        layer = None if not layers else self._read(layers, LAYER_BOX + 16)
        text = None if layer is None else self._read(U64.unpack_from(layer, LAYER_FILE)[0], 12)
        if text is None:
            return None
        address, size = struct.unpack("<QI", text)
        name = self._read(address, size) if 0 < size <= 200 else None
        box = struct.unpack_from("<4f", layer, LAYER_BOX)
        if name is None or not name.startswith(PICTURES) or not name.endswith(b".dds") \
                or not all(0 <= v <= 4096 for v in box):
            return None
        return (name[len(PICTURES):-4].decode("ascii", "replace"), *map(round, box))

    def close(self):
        self._stop.set()
        if self._search is not None:
            self._search.join(CLOSE_TIMEOUT)

    # --- memory ---

    def _read(self, address, size):
        if not 0 < address < 1 << 47:       # not a user-mode address
            return None
        data = self._memory.try_read(address, size)
        return data if data is not None and len(data) == size else None

    def _pointer(self, address):
        data = self._read(address, 8)
        return None if data is None else U64.unpack(data)[0]

    def _class_is(self, offset, name):
        """Look the class name up in the run-time type information."""
        record = self._pointer(self._base + offset - 8)
        rva = None if record is None else self._read(record + 12, 4)
        if rva is None:
            return False
        descriptor = self._base + int.from_bytes(rva, "little")
        return self._read(descriptor + 16, len(name)) == name

    def _read_array(self, array, limit, item_size):
        """Return the raw items, or None if the array is unreadable or implausible."""
        items, count, capacity = array
        if count > min(limit, capacity):
            return None
        return self._read(items, count * item_size) if count else b""

    # --- finding the minimap ---

    def _start_search(self, now, player):
        if (player is None or self._search is not None or self._stop.is_set()
                or now - self._last_start < SEARCH_INTERVAL):
            return
        self._last_start = now
        self._search = _Search(self._memory, U64.pack(self._base + ROOT_VT),
                               self._read_map, self._stop)
        self._search.start()

    def _collect_search(self, player):
        """Judge the result of a finished search with the player's position of now."""
        search = self._search
        if search is None or search.is_alive():
            return
        self._search = None
        if self._stop.is_set() or self._map is not None:
            return                      # cut short by close(), or found where it was meanwhile
        live = [a for a in search.found if self._is_live(a, player)]
        text = f"{len(live)} live of {len(search.found)} candidates, {search.seconds:.1f} s"
        if search.error is not None:
            self._log(f"WARN: minimap search failed: {search.error!r}")
        elif len(live) > 1:
            places = ", ".join(f"{a:#x}" for a in live[:MAX_LOGGED])
            self._log(f"WARN: minimap search ambiguous, using none: {text}: {places}")
        elif live:
            self._map = self.known = live[0]
            self._log(f"minimap found at {live[0]:#x}: {text}")
        else:
            self._log(f"minimap not found: {text}")

    def _read_map(self, address):
        """Return the bytes of the minimap object if it and its canvas have the right class."""
        root = self._read(address, MAP_SIZE)
        if root is None or U64.unpack_from(root)[0] != self._base + ROOT_VT:
            return None
        canvas = self._pointer(U64.unpack_from(root, CANVAS)[0])
        return root if canvas == self._base + CANVAS_VT else None

    def _is_live(self, address, player):
        """A new object must also be where the player is: freed copies are not."""
        root = self._read_map(address)
        return root is not None and _fits(root, player)

    def _misfit_expired(self, root, player, now):
        """Tell whether the position of the object in use has not fitted for too long."""
        if _fits(root, player):
            self._misfit_since = None
            return False
        if self._misfit_since is None:
            self._misfit_since = now
        return now - self._misfit_since >= MISFIT_TIMEOUT

    # --- icons ---

    def _icon_pointers(self, root, kind, member=ICONS):
        """Return the icon addresses of all rows of a kind, or None if a list is unreadable."""
        rows = self._read_array(ARRAY.unpack_from(root, member), MAX_ROWS, ROW.size)
        if rows is None:
            return None
        pointers = []
        for row_kind, *array in ROW.iter_unpack(rows):
            if row_kind != kind:
                continue
            items = self._read_array(array, MAX_ICONS - len(pointers), 8)
            if items is None:
                return None
            pointers += [pointer for pointer, in U64.iter_unpack(items)]
        return list(dict.fromkeys(pointers))

    def _read_icon(self, address):
        """Return (flags, position, owner, picture), or None if this is not an icon."""
        data = self._read(address, ICON_SIZE)
        if data is None or U64.unpack_from(data)[0] != self._base + ICON_VT:
            return None
        flags, = struct.unpack_from("<H", data, FLAGS)
        return (flags, VEC3.unpack_from(data, XYZ),
                U64.unpack_from(data, OWNER)[0], U64.unpack_from(data, ARROW)[0])

    # --- the red X ---

    def _forget_marker(self):
        self._state, self._marker = SEARCHING, None     # the last answer
        self._followed = None                           # icon address of the marker
        self._logged = None

    def _read_markers(self, root):
        """Return {address: (position, flags)} of this map's red X icons, None if unknown."""
        pointers = self._icon_pointers(root, RED_X)
        if pointers is None:
            return None
        markers = {}
        for address in pointers:
            icon = self._read_icon(address)
            if icon is None or not all(map(math.isfinite, icon[1])):
                return None
            flags, position, owner, _ = icon
            if owner == self._map:
                markers[address] = position, flags
        return markers

    def _update_marker(self, root):
        markers = self._read_markers(root)
        if markers is None:             # the game is changing the list: keep the last answer
            return
        seen = sorted(markers.values())
        if seen != self._logged:
            self._logged = seen
            text = "; ".join(f"({x:.1f}, {y:.1f}, {z:.1f}) flags {flags}"
                             for (x, y, z), flags in seen[:MAX_LOGGED])
            self._log(f"{len(seen)} map markers: {text}" if seen else "no map markers")
        current = [a for a, (_, flags) in markers.items() if flags == CURRENT]
        if self._followed not in current:
            self._followed = current[0] if current else None
        if self._followed is None:
            self._state, self._marker = NO_MARKER, None
        else:
            self._state, self._marker = FOUND, markers[self._followed][0]

    # --- the view ---

    def _turn_and_zoom(self, element):
        """Return an UI element's clockwise turn in degrees and its zoom, None if implausible."""
        address = self._pointer(element + MATRIX)
        data = None if address is None else self._read(address, 64)
        if data is None:
            return None
        matrix = struct.unpack("<16f", data)
        (right_x, right_y), (down_x, down_y) = matrix[0:2], matrix[4:6]
        zoom = math.hypot(right_x, right_y)
        # Only a pure turn with an equal zoom is plausible. NaN fails both tests.
        skew = math.hypot(down_x + right_y, down_y - right_x)
        if not (MIN_ZOOM <= zoom <= MAX_ZOOM and skew <= MATRIX_TOLERANCE * zoom):
            return None
        # Screen y points down, so a positive angle is clockwise.
        return math.degrees(math.atan2(right_y, right_x)), zoom

    def _view(self, root):
        terrain = self._turn_and_zoom(U64.unpack_from(root, TERRAIN)[0])
        if terrain is None:
            return None
        turn, zoom = terrain
        heading = _wrap(-turn)
        picture = self._player_picture(root)
        arrow = None if picture is None else self._turn_and_zoom(picture)
        facing = None if arrow is None else _wrap(arrow[0] + heading)
        return heading, facing, UNITS_AT_ZOOM_1 / 2 / zoom

    def _player_picture(self, root):
        """Return the picture of the player's own icon, or None if it is missing."""
        place = VEC3.unpack_from(root, PLAYER)
        icons = [self._read_icon(a) for a in self._icon_pointers(root, CHARACTERS) or ()]
        near = [(distance, picture) for flags, position, owner, picture in filter(None, icons)
                if flags == 0 and owner == self._map
                and (distance := math.dist(position, place)) <= MAX_ICON_LAG]
        return min(near, key=lambda pair: pair[0])[1] if near else None


class _Search(threading.Thread):
    """One pass over the heap, collecting the addresses that `check` accepts."""

    def __init__(self, memory, vtable, check, stop):
        super().__init__(name="minimap search", daemon=True)
        self._memory, self._vtable, self._check, self._halt = memory, vtable, check, stop
        self.found, self.error, self.seconds = [], None, 0.0

    def run(self):
        start = time.monotonic()
        try:
            self.found = self._scan()
        except Exception as error:      # reported by the thread that collects the result
            self.error = error
        self.seconds = time.monotonic() - start

    def _scan(self):
        found = {}                      # a dict, as a block may be delivered twice
        for address, block in self._memory.heap(self._halt):
            for hit in _find_aligned(address, block, self._vtable):
                if self._halt.is_set():
                    return []
                if self._check(hit) is not None:
                    found[hit] = True
                if len(found) > MAX_CANDIDATES:
                    raise RuntimeError(f"more than {MAX_CANDIDATES} candidates")
            if self._halt.is_set():
                return []
        return list(found)


def _find_aligned(address, block, value):
    """Yield the addresses of an 8-byte value in a memory block, 8-byte aligned ones only."""
    needle = value.rstrip(b"\0")        # memory is full of zeros: much faster without them
    for start in range(0, len(block), SCAN_WINDOW):
        end = start + SCAN_WINDOW + len(needle) - 1     # hits that begin in this window
        at = block.find(needle, start, end)
        while at >= 0:
            if (address + at) % 8 == 0 and block[at:at + 8] == value:
                yield address + at
            at = block.find(needle, at + 1, end)


def _fits(root, player):
    """Tell whether the minimap's player position agrees with the player's (NaN does not)."""
    return (player is not None
            and math.dist(VEC3.unpack_from(root, PLAYER), player) <= MAX_PLAYER_DISTANCE)


def _wrap(degrees):
    return (degrees + 180.0) % 360.0 - 180.0
