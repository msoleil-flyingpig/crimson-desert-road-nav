"""Reader for the game's road network (layer `worldmaproad` of the road file)."""
import struct

VERSIONS = (46, 47)
LAYER, NEXT_LAYER = b"worldmaproad", b"wagon"
MAX_LAYERS = 64
MAX_COORDINATE = 100_000.0

U32 = struct.Struct("<I")
HEADER = struct.Struct("<I16xI")       # version, number of layers
ROAD = struct.Struct("<26xIII")        # first id, last id, number of ids in between
ROAD_END = struct.Struct("<4xB")       # 1 = conditional, more bytes follow
NODE = struct.Struct("<I3f8xI")        # id, x, y, z, length of an unneeded id list
CONDITION_SIZE = 33
MIN_LINK_SIZE = 4 + 4 + 4 + 1


class UnsupportedVersion(Exception):
    def __init__(self, version):
        super().__init__(f"road file version {version} is not supported")
        self.version = version


class BadRoadData(Exception):
    pass


def read_roads(data):
    """Return (version, node positions, unconditional roads as lists of node indices)."""
    try:
        version, layers = HEADER.unpack_from(data)
        if version not in VERSIONS:
            raise UnsupportedVersion(version)
        if not 2 <= layers <= MAX_LAYERS:
            raise BadRoadData(f"implausible number of layers: {layers}")
        pos = _expect_name(data, HEADER.size, LAYER)
        pos = _skip_links(data, pos)
        roads, pos = _read_roads(data, pos)
        index, positions, pos = _read_nodes(data, pos)
        _expect_name(data, pos, NEXT_LAYER)     # proves that all sizes were right
    except struct.error as error:               # a read beyond the end
        raise BadRoadData(f"road data is cut off: {error}") from error

    result = []
    for ids, conditional in roads:
        try:
            nodes = [index[i] for i in ids]
        except KeyError as error:
            raise BadRoadData(f"road uses unknown node {error}") from error
        if not conditional:
            result.append(nodes)
    return version, positions, result


def _expect_name(data, pos, name):
    expected = U32.pack(len(name)) + name
    end = pos + len(expected)
    if data[pos:end] != expected:
        raise BadRoadData(f"layer {name.decode()!r} not found at offset {pos}")
    return end


def _read_count(data, pos, item_size):
    """Read a count and refuse it if that many items cannot fit into the data."""
    count, = U32.unpack_from(data, pos)
    pos += 4
    _check_fits(data, pos, count, item_size)
    return count, pos


def _check_fits(data, pos, count, item_size):
    if count * item_size > len(data) - pos:
        raise BadRoadData(f"impossible count {count} before offset {pos}")


def _skip_links(data, pos):
    count, pos = _read_count(data, pos, MIN_LINK_SIZE)
    for _ in range(count):
        pos += 4
        for _ in range(2):
            ids, pos = _read_count(data, pos, 4)
            pos += 4 * ids
        pos += 1
    return pos


def _read_roads(data, pos):
    count, pos = _read_count(data, pos, ROAD.size + ROAD_END.size)
    roads = []
    for _ in range(count):
        first, last, between = ROAD.unpack_from(data, pos)
        pos += ROAD.size
        _check_fits(data, pos, between, 4)
        ids = (first, *struct.unpack_from(f"<{between}I", data, pos), last)
        pos += 4 * between
        conditional, = ROAD_END.unpack_from(data, pos)
        pos += ROAD_END.size
        if conditional > 1:
            raise BadRoadData(f"bad condition mark {conditional} before offset {pos}")
        pos += CONDITION_SIZE * conditional
        roads.append((ids, conditional))
    return roads, pos


def _read_nodes(data, pos):
    count, pos = _read_count(data, pos, NODE.size)
    index, positions = {}, []
    for i in range(count):
        node, x, y, z, ids = NODE.unpack_from(data, pos)
        pos += NODE.size
        _check_fits(data, pos, ids, 4)
        pos += 4 * ids
        if node in index:
            raise BadRoadData(f"node {node} exists twice")
        # Written so that NaN fails as well.
        if not (abs(x) <= MAX_COORDINATE and abs(y) <= MAX_COORDINATE
                and abs(z) <= MAX_COORDINATE):
            raise BadRoadData(f"node {node} has an impossible position {(x, y, z)}")
        index[node] = i
        positions.append((x, y, z))
    return index, positions, pos
