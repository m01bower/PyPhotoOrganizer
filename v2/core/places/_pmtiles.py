"""A small PMTiles v3 reader, writer and extractor (CC-099), so the world map is cut from Protomaps' build in Python.

What: read an archive's header and directories through a `fetch(offset, length) -> bytes` function (a local file or
HTTP Range requests), plan the tiles of a zoom range and, optionally, a bounding box, and write a valid PMTiles v3
file of those tiles (same tile compression and type, metadata copied, min/max zoom and bounds set). Two archives
with different zoom levels can be merged into one (adding deeper levels to the world map).
Why: the world map's first download is the whole world to zoom 8 only (about 0.57 GB of a ~140 GB build); the
extract fetches only those tiles. The extract takes a bbox and zoom range so a by-country choice can be added later.
Spec: https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md
"""
from __future__ import annotations

import bisect
import gzip
import json
import struct
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Iterator

HEADER_LEN = 127
ROOT_MAX = 16384 - HEADER_LEN
NONE, GZIP = 1, 2
Fetch = Callable[[int, int], bytes]


class Damaged(ValueError):
    """The archive (or what came over the network) is not a valid PMTiles v3 file."""


@dataclass
class Entry:
    tile_id: int
    offset: int
    length: int
    run_length: int


@dataclass
class Header:
    root_offset: int = 0
    root_length: int = 0
    metadata_offset: int = 0
    metadata_length: int = 0
    leaf_offset: int = 0
    leaf_length: int = 0
    data_offset: int = 0
    data_length: int = 0
    addressed_tiles: int = 0
    tile_entries: int = 0
    tile_contents: int = 0
    clustered: int = 1
    internal_compression: int = GZIP
    tile_compression: int = GZIP
    tile_type: int = 1
    min_zoom: int = 0
    max_zoom: int = 0
    min_lon_e7: int = -1800000000
    min_lat_e7: int = -850511287
    max_lon_e7: int = 1800000000
    max_lat_e7: int = 850511287
    center_zoom: int = 0
    center_lon_e7: int = 0
    center_lat_e7: int = 0

    _FMT = "<7sB11Q6B4iB2i"

    def pack(self) -> bytes:
        return struct.pack(self._FMT, b"PMTiles", 3, self.root_offset, self.root_length, self.metadata_offset,
                           self.metadata_length, self.leaf_offset, self.leaf_length, self.data_offset,
                           self.data_length, self.addressed_tiles, self.tile_entries, self.tile_contents,
                           self.clustered, self.internal_compression, self.tile_compression, self.tile_type,
                           self.min_zoom, self.max_zoom, self.min_lon_e7, self.min_lat_e7, self.max_lon_e7,
                           self.max_lat_e7, self.center_zoom, self.center_lon_e7, self.center_lat_e7)

    @classmethod
    def unpack(cls, raw: bytes) -> "Header":
        if len(raw) < HEADER_LEN or raw[:7] != b"PMTiles":
            raise Damaged("not a PMTiles file")
        v = struct.unpack(cls._FMT, raw[:HEADER_LEN])
        if v[1] != 3:
            raise Damaged(f"PMTiles version {v[1]}, not 3")
        return cls(*v[2:])


# --- tile ids (Hilbert order, zoom by zoom) ---------------------------------------------------------------------

def first_id(z: int) -> int:
    """The first tile id at zoom z: all tiles of the zooms before it."""
    return ((1 << (2 * z)) - 1) // 3


def _rotate(n: int, x: int, y: int, rx: int, ry: int) -> tuple[int, int]:
    if ry == 0:
        if rx == 1:
            x, y = n - 1 - x, n - 1 - y
        x, y = y, x
    return x, y


def zxy_to_id(z: int, x: int, y: int) -> int:
    n = 1 << z
    d, s = 0, n // 2
    while s > 0:
        rx = 1 if x & s else 0
        ry = 1 if y & s else 0
        d += s * s * ((3 * rx) ^ ry)
        x, y = _rotate(n, x, y, rx, ry)
        s //= 2
    return first_id(z) + d


def id_to_zxy(tile_id: int) -> tuple[int, int, int]:
    z = 0
    while first_id(z + 1) <= tile_id:
        z += 1
    t = tile_id - first_id(z)
    x = y = 0
    s = 1
    while s < (1 << z):
        rx = 1 & (t // 2)
        ry = 1 & (t ^ rx)
        x, y = _rotate(s, x, y, rx, ry)
        x += s * rx
        y += s * ry
        t //= 4
        s *= 2
    return z, x, y


def bbox_tiles(z: int, bbox: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    """(x0, y0, x1, y1) of the tiles at zoom z covering bbox = (west, south, east, north)."""
    import math
    n = 1 << z

    def tx(lon: float) -> int:
        return min(n - 1, max(0, int((lon + 180.0) / 360.0 * n)))

    def ty(lat: float) -> int:
        lat = max(-85.0511287, min(85.0511287, lat))
        r = math.radians(lat)
        return min(n - 1, max(0, int((1.0 - math.asinh(math.tan(r)) / math.pi) / 2.0 * n)))
    west, south, east, north = bbox
    return tx(west), ty(north), tx(east), ty(south)


# --- directories -------------------------------------------------------------------------------------------------

def _varint(out: bytearray, v: int) -> None:
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v)


def _read_varints(raw: bytes) -> Iterator[int]:
    v = shift = 0
    for b in raw:
        v |= (b & 0x7F) << shift
        if b & 0x80:
            shift += 7
            if shift > 63:
                raise Damaged("bad number in a directory")
        else:
            yield v
            v = shift = 0
    if shift:
        raise Damaged("a directory ends in the middle of a number")


def _decompress(raw: bytes, how: int) -> bytes:
    if how == NONE:
        return raw
    if how == GZIP:
        try:
            return gzip.decompress(raw)
        except (OSError, EOFError) as exc:
            raise Damaged(f"a directory does not unpack: {exc}") from None
    raise Damaged(f"directory compression {how} is not supported")


def _compress(raw: bytes, how: int) -> bytes:
    return gzip.compress(raw, compresslevel=6, mtime=0) if how == GZIP else raw


def decode_dir(raw: bytes, how: int) -> list[Entry]:
    nums = list(_read_varints(_decompress(raw, how)))
    if not nums:
        raise Damaged("an empty directory")
    n = nums[0]
    if len(nums) != 1 + 4 * n:
        raise Damaged("a directory has the wrong number of values")
    ids, runs, lengths, offs = (nums[1 + k * n: 1 + (k + 1) * n] for k in range(4))
    out: list[Entry] = []
    tid = 0
    for i in range(n):
        tid += ids[i]
        off = out[-1].offset + out[-1].length if offs[i] == 0 and i > 0 else offs[i] - 1
        if offs[i] == 0 and i == 0:
            raise Damaged("a directory's first offset is missing")
        out.append(Entry(tid, off, lengths[i], runs[i]))
    return out


def encode_dir(entries: list[Entry], how: int) -> bytes:
    out = bytearray()
    _varint(out, len(entries))
    last = 0
    for e in entries:
        _varint(out, e.tile_id - last)
        last = e.tile_id
    for e in entries:
        _varint(out, e.run_length)
    for e in entries:
        _varint(out, e.length)
    for i, e in enumerate(entries):
        prev = entries[i - 1] if i else None
        _varint(out, 0 if prev and e.offset == prev.offset + prev.length else e.offset + 1)
    return _compress(bytes(out), how)


def build_dirs(entries: list[Entry], how: int) -> tuple[bytes, bytes]:
    """(root, leaves): the root alone when it fits in the first 16 KB, else a root of leaf directories."""
    root = encode_dir(entries, how)
    if len(root) <= ROOT_MAX:
        return root, b""
    size = 4096
    while True:
        leaves = bytearray()
        top: list[Entry] = []
        for i in range(0, len(entries), size):
            leaf = encode_dir(entries[i:i + size], how)
            top.append(Entry(entries[i].tile_id, len(leaves), len(leaf), 0))
            leaves += leaf
        root = encode_dir(top, how)
        if len(root) <= ROOT_MAX:
            return root, bytes(leaves)
        size *= 2


# --- reading -----------------------------------------------------------------------------------------------------

@dataclass
class Archive:
    fetch: Fetch
    header: Header
    metadata: dict[str, Any]
    root: list[Entry]
    fetched_dirs: int = 0

    @classmethod
    def open(cls, fetch: Fetch) -> "Archive":
        first = _exact(fetch, 0, ROOT_MAX + HEADER_LEN, at_least=HEADER_LEN)
        h = Header.unpack(first)
        if h.root_offset + h.root_length <= len(first):
            root_raw = first[h.root_offset:h.root_offset + h.root_length]
        else:
            root_raw = _exact(fetch, h.root_offset, h.root_length)
        root = decode_dir(root_raw, h.internal_compression)
        meta: dict[str, Any] = {}
        if h.metadata_length:
            try:
                meta = json.loads(_decompress(_exact(fetch, h.metadata_offset, h.metadata_length),
                                              h.internal_compression) or b"{}")
            except ValueError as exc:
                raise Damaged(f"the metadata does not read: {exc}") from None
        return cls(fetch, h, meta, root)

    def entries(self, lo: int = 0, hi: int | None = None, wanted: list[int] | None = None) -> Iterator[Entry]:
        """Tile entries (run_length >= 1) overlapping tile ids [lo, hi), in order, reading only the leaves needed
        (with wanted, a sorted list of tile ids, only leaves holding one of them)."""
        yield from self._walk(self.root, lo, hi, 0, wanted)

    def _walk(self, dirs: list[Entry], lo: int, hi: int | None, depth: int,
              wanted: list[int] | None = None) -> Iterator[Entry]:
        if depth > 3:
            raise Damaged("directories nest too deep")
        for i, e in enumerate(dirs):
            if hi is not None and e.tile_id >= hi:
                return
            if e.run_length:
                if e.tile_id + e.run_length > lo:
                    yield e
                continue
            nxt = dirs[i + 1].tile_id if i + 1 < len(dirs) else None
            if nxt is not None and nxt <= lo:
                continue
            if wanted is not None:
                k = bisect.bisect_left(wanted, e.tile_id)
                if k == len(wanted) or (nxt is not None and wanted[k] >= nxt):
                    continue
            raw = _exact(self.fetch, self.header.leaf_offset + e.offset, e.length)
            self.fetched_dirs += 1
            yield from self._walk(decode_dir(raw, self.header.internal_compression), lo, hi, depth + 1, wanted)

    def tile(self, e: Entry) -> bytes:
        return _exact(self.fetch, self.header.data_offset + e.offset, e.length)


def _exact(fetch: Fetch, offset: int, length: int, at_least: int | None = None) -> bytes:
    raw = fetch(offset, length)
    need = length if at_least is None else at_least
    if len(raw) < need or len(raw) > length:
        raise Damaged(f"asked for {length} bytes at {offset}, got {len(raw)}")
    return raw


def file_fetch(path: str) -> Fetch:
    def fetch(offset: int, length: int) -> bytes:
        with open(path, "rb") as f:
            f.seek(offset)
            return f.read(length)
    return fetch


# --- planning and writing an extract -----------------------------------------------------------------------------

@dataclass
class Plan:
    """The tiles of an extract: entries with offsets into the new data, and the source pieces to copy, in order."""
    entries: list[Entry] = field(default_factory=list)
    pieces: list[tuple[int, int]] = field(default_factory=list)   # (source data offset, length), new-data order
    data_length: int = 0
    addressed: int = 0

    def batches(self, start: int = 0, most: int = 8 << 20) -> Iterator[tuple[int, int, int]]:
        """(first piece, end piece, source offset): runs of pieces lying one after another in the source."""
        i = start
        while i < len(self.pieces):
            off, length = self.pieces[i]
            j = i + 1
            end = off + length
            while j < len(self.pieces) and self.pieces[j][0] == end and end - off < most:
                end += self.pieces[j][1]
                j += 1
            yield i, j, off
            i = j


Box = tuple[float, float, float, float]


def boxes_of(bbox: "Box | list[Box] | None") -> list[Box] | None:
    if bbox is None:
        return None
    if bbox and isinstance(bbox[0], (int, float)):
        return [tuple(bbox)]  # type: ignore[list-item]
    return [tuple(b) for b in bbox]  # type: ignore[union-attr]


def union(boxes: list[Box]) -> Box:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def wanted_ids(min_zoom: int, max_zoom: int, boxes: list[Box]) -> list[int]:
    """The sorted tile ids touching any of the boxes (west, south, east, north) at each zoom."""
    ids: set[int] = set()
    for z in range(min_zoom, max_zoom + 1):
        for box in boxes:
            x0, y0, x1, y1 = bbox_tiles(z, box)
            for x in range(x0, x1 + 1):
                for y in range(y0, y1 + 1):
                    ids.add(zxy_to_id(z, x, y))
    return sorted(ids)


def plan(src: Archive, min_zoom: int, max_zoom: int, bbox: "Box | list[Box] | None" = None) -> Plan:
    """Which tiles of src an extract of [min_zoom, max_zoom] holds: the whole world, or only the tiles touching
    bbox (one box, or several: a country's far-apart parts)."""
    lo, hi = first_id(min_zoom), first_id(max_zoom + 1)
    boxes = boxes_of(bbox)
    wanted = wanted_ids(min_zoom, max_zoom, boxes) if boxes else None
    p = Plan()
    where: dict[int, int] = {}

    def add(tid: int, run: int, e: Entry) -> None:
        dst = where.get(e.offset)
        if dst is None:
            dst = where[e.offset] = p.data_length
            p.pieces.append((e.offset, e.length))
            p.data_length += e.length
        last = p.entries[-1] if p.entries else None
        if last and last.offset == dst and last.tile_id + last.run_length == tid:
            last.run_length += run
        else:
            p.entries.append(Entry(tid, dst, e.length, run))
        p.addressed += run

    for e in src.entries(lo, hi, wanted):
        a, b = max(lo, e.tile_id), min(hi, e.tile_id + e.run_length)
        if a >= b:
            continue
        if wanted is None:
            add(a, b - a, e)
            continue
        for k in range(bisect.bisect_left(wanted, a), bisect.bisect_left(wanted, b)):
            add(wanted[k], 1, e)
    return p


def write(out_path: str, like: Header, metadata: dict[str, Any], entries: list[Entry],
          data: Iterable[bytes], data_length: int, min_zoom: int, max_zoom: int,
          bbox: "Box | list[Box] | None" = None, addressed: int | None = None) -> None:
    """Write a PMTiles v3 file: header, root, metadata, leaves, then the tile data (streamed, data_length bytes)."""
    how = GZIP
    root, leaves = build_dirs(entries, how)
    meta = dict(metadata)
    meta["minzoom"], meta["maxzoom"] = str(min_zoom), str(max_zoom)
    meta_raw = _compress(json.dumps(meta, separators=(",", ":")).encode(), how)
    h = Header(**{k: getattr(like, k) for k in ("tile_compression", "tile_type", "min_lon_e7", "min_lat_e7",
                                                "max_lon_e7", "max_lat_e7", "center_lon_e7", "center_lat_e7")})
    h.internal_compression = how
    h.clustered = 1
    h.min_zoom, h.max_zoom = min_zoom, max_zoom
    h.center_zoom = max(min_zoom, min(max_zoom, like.center_zoom))
    if bbox:
        bbox = union(boxes_of(bbox) or [])
        h.min_lon_e7, h.min_lat_e7 = int(bbox[0] * 1e7), int(bbox[1] * 1e7)
        h.max_lon_e7, h.max_lat_e7 = int(bbox[2] * 1e7), int(bbox[3] * 1e7)
        h.center_lon_e7, h.center_lat_e7 = (h.min_lon_e7 + h.max_lon_e7) // 2, (h.min_lat_e7 + h.max_lat_e7) // 2
    h.root_offset, h.root_length = HEADER_LEN, len(root)
    h.metadata_offset, h.metadata_length = HEADER_LEN + len(root), len(meta_raw)
    h.leaf_offset, h.leaf_length = h.metadata_offset + len(meta_raw), len(leaves)
    h.data_offset, h.data_length = h.leaf_offset + len(leaves), data_length
    h.tile_entries = len(entries)
    h.addressed_tiles = addressed if addressed is not None else sum(e.run_length for e in entries)
    h.tile_contents = len({e.offset for e in entries})
    written = 0
    with open(out_path, "wb") as out:
        out.write(h.pack() + root + meta_raw + leaves)
        for chunk in data:
            out.write(chunk)
            written += len(chunk)
    if written != data_length:
        raise Damaged(f"wrote {written} bytes of tiles, expected {data_length}")


def check(path: str, tiles_to_read: int = 3) -> Header:
    """Open a local archive again and read every directory and a few tiles; Damaged when anything is wrong."""
    import os
    a = Archive.open(file_fetch(path))
    h = a.header
    if os.path.getsize(path) != h.data_offset + h.data_length:
        raise Damaged("the file's size does not match its header")
    n = 0
    sample: list[Entry] = []
    for e in a.entries():
        if e.offset + e.length > h.data_length:
            raise Damaged("a tile lies outside the file")
        n += 1
        if len(sample) < tiles_to_read:
            sample.append(e)
    if n != h.tile_entries:
        raise Damaged(f"{n} tile entries, the header says {h.tile_entries}")
    for e in sample:
        raw = a.tile(e)
        if h.tile_compression == GZIP:
            try:
                gzip.decompress(raw)
            except (OSError, EOFError):
                raise Damaged("a tile does not unpack") from None
    return h


def merge(out_path: str, base_path: str, extra_path: str) -> Header:
    """One archive with the tiles of both (their zoom ranges do not overlap): base's tiles, then extra's."""
    a, b = Archive.open(file_fetch(base_path)), Archive.open(file_fetch(extra_path))
    if a.header.tile_compression != b.header.tile_compression or a.header.tile_type != b.header.tile_type:
        raise Damaged("the two maps are not stored the same way")
    shift = a.header.data_length
    entries = [Entry(e.tile_id, e.offset, e.length, e.run_length) for e in a.entries()]
    entries += [Entry(e.tile_id, e.offset + shift, e.length, e.run_length) for e in b.entries()]
    entries.sort(key=lambda e: e.tile_id)
    for x, y in zip(entries, entries[1:]):
        if x.tile_id + x.run_length > y.tile_id:
            raise Damaged("the two maps hold the same tiles")

    def data() -> Iterator[bytes]:
        for path, h in ((base_path, a.header), (extra_path, b.header)):
            with open(path, "rb") as f:
                f.seek(h.data_offset)
                left = h.data_length
                while left:
                    chunk = f.read(min(left, 1 << 20))
                    if not chunk:
                        raise Damaged("a map file is shorter than its header says")
                    left -= len(chunk)
                    yield chunk
    meta = dict(a.metadata)
    write(out_path, a.header, meta, entries, data(), a.header.data_length + b.header.data_length,
          min(a.header.min_zoom, b.header.min_zoom), max(a.header.max_zoom, b.header.max_zoom))
    return check(out_path)
