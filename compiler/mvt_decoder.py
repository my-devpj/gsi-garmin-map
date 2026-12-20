"""Zero-dependency MVT v2 (Protobuf) decoder and polite GSI PBF tile cache fetcher.

Cross-platform (Windows 11 / macOS / Linux) using Python standard library only.
"""

from __future__ import annotations

import gzip
import math
import pathlib
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any

from .config import CACHE_PBF_DIR, GSI_PBF_URL, USER_AGENT

GEOM_TYPE_NAMES = {1: "Point", 2: "LineString", 3: "Polygon"}


def latlon_to_tile(lat: float, lon: float, z: int) -> tuple[int, int]:
    lat_rad = math.radians(lat)
    n = 1 << z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return x, y


def tile_px_to_latlon(tx: int, ty: int, px: float, py: float, extent: int, z: int) -> tuple[float, float]:
    """Convert MVT tile pixel coordinates directly to WGS84 (lat, lon) degrees."""
    n = float(1 << z)
    lon = ((tx + px / float(extent)) / n) * 360.0 - 180.0
    merc_y = math.pi * (1.0 - 2.0 * (ty + py / float(extent)) / n)
    lat = math.degrees(math.atan(math.sinh(merc_y)))
    return lat, lon


def fetch_tile_cached(
    z: int,
    x: int,
    y: int,
    fetch_missing: bool = True,
    cache_dir: pathlib.Path = CACHE_PBF_DIR,
) -> tuple[bytes | None, bool]:
    """Return (pbf_bytes_or_None, was_cached). Fetches politely from GSI if missing."""
    path = cache_dir / str(z) / str(x) / f"{y}.pbf"
    if path.exists() and path.stat().st_size > 0:
        return path.read_bytes(), True
    if not fetch_missing:
        return None, False

    path.parent.mkdir(parents=True, exist_ok=True)
    url = GSI_PBF_URL.format(z=z, x=x, y=y)
    tmp = path.with_suffix(".pbf.tmp")

    data: bytes | None = None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status == 200:
                data = resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, False
        data = None
    except Exception:
        # Fallback to system curl if urllib encounters TLS/proxy issues
        res = subprocess.run(
            ["curl", "-fsSL", "--max-time", "15", "-A", USER_AGENT, "-o", str(tmp), url],
            capture_output=True,
        )
        if res.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
            tmp.replace(path)
            time.sleep(0.15)
            return path.read_bytes(), False
        tmp.unlink(missing_ok=True)
        return None, False

    if not data:
        return None, False

    tmp.write_bytes(data)
    tmp.replace(path)
    time.sleep(0.12)
    return data, False


# ---- MVT v2 Protobuf Decoder ----


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7


def _zigzag(n: int) -> int:
    return (n >> 1) ^ -(n & 1)


def _skip_field(buf: bytes, pos: int, wire_type: int) -> int:
    if wire_type == 0:
        _, pos = _read_varint(buf, pos)
        return pos
    if wire_type == 1:
        return pos + 8
    if wire_type == 2:
        ln, pos = _read_varint(buf, pos)
        return pos + ln
    if wire_type == 5:
        return pos + 4
    raise ValueError(f"Unsupported protobuf wire_type: {wire_type}")


def _decode_value(buf: bytes) -> Any:
    import struct

    pos = 0
    end = len(buf)
    while pos < end:
        key, pos = _read_varint(buf, pos)
        fn, wt = key >> 3, key & 7
        if fn == 1 and wt == 2:
            ln, pos = _read_varint(buf, pos)
            return buf[pos : pos + ln].decode("utf-8", errors="replace")
        if fn == 2 and wt == 5:
            return struct.unpack("<f", buf[pos : pos + 4])[0]
        if fn == 3 and wt == 1:
            return struct.unpack("<d", buf[pos : pos + 8])[0]
        if fn in (4, 5) and wt == 0:
            v, pos = _read_varint(buf, pos)
            return v
        if fn == 6 and wt == 0:
            v, pos = _read_varint(buf, pos)
            return _zigzag(v)
        if fn == 7 and wt == 0:
            v, pos = _read_varint(buf, pos)
            return bool(v)
        pos = _skip_field(buf, pos, wt)
    return None


def _decode_geometry(gtype: int, geom_ints: list[int]) -> list[list[tuple[int, int]]]:
    parts: list[list[tuple[int, int]]] = []
    cur: list[tuple[int, int]] = []
    x = 0
    y = 0
    i = 0
    n = len(geom_ints)
    while i < n:
        cmd_int = geom_ints[i]
        i += 1
        cmd = cmd_int & 0x7
        count = cmd_int >> 3
        if cmd == 1:  # MoveTo
            for _ in range(count):
                if cur and gtype != 1:
                    parts.append(cur)
                    cur = []
                x += _zigzag(geom_ints[i])
                y += _zigzag(geom_ints[i + 1])
                i += 2
                if gtype == 1:
                    parts.append([(x, y)])
                else:
                    cur.append((x, y))
        elif cmd == 2:  # LineTo
            for _ in range(count):
                x += _zigzag(geom_ints[i])
                y += _zigzag(geom_ints[i + 1])
                i += 2
                cur.append((x, y))
        elif cmd == 7:  # ClosePath
            if cur:
                parts.append(cur)
                cur = []
    if cur:
        parts.append(cur)
    return parts


def _decode_packed_varints(buf: bytes) -> list[int]:
    out: list[int] = []
    pos = 0
    end = len(buf)
    while pos < end:
        v, pos = _read_varint(buf, pos)
        out.append(v)
    return out


def _decode_feature(buf: bytes, keys: list[str], values: list[Any]) -> dict[str, Any]:
    pos = 0
    end = len(buf)
    tags: list[int] = []
    gtype = 0
    geom_ints: list[int] = []
    while pos < end:
        key, pos = _read_varint(buf, pos)
        fn, wt = key >> 3, key & 7
        if fn == 2 and wt == 2:
            ln, pos = _read_varint(buf, pos)
            tags.extend(_decode_packed_varints(buf[pos : pos + ln]))
            pos += ln
        elif fn == 3 and wt == 0:
            gtype, pos = _read_varint(buf, pos)
        elif fn == 4 and wt == 2:
            ln, pos = _read_varint(buf, pos)
            geom_ints.extend(_decode_packed_varints(buf[pos : pos + ln]))
            pos += ln
        else:
            pos = _skip_field(buf, pos, wt)

    props: dict[str, Any] = {}
    for i in range(0, len(tags) - 1, 2):
        ki, vi = tags[i], tags[i + 1]
        if ki < len(keys) and vi < len(values):
            props[keys[ki]] = values[vi]

    parts = _decode_geometry(gtype, geom_ints)
    return {"type": gtype, "props": props, "parts": parts}


def _decode_layer(buf: bytes) -> dict[str, Any]:
    pos = 0
    end = len(buf)
    name = ""
    extent = 4096
    keys: list[str] = []
    values: list[Any] = []
    raw_features: list[bytes] = []

    while pos < end:
        key, pos = _read_varint(buf, pos)
        fn, wt = key >> 3, key & 7
        if fn == 1 and wt == 2:
            ln, pos = _read_varint(buf, pos)
            name = buf[pos : pos + ln].decode("utf-8", errors="replace")
            pos += ln
        elif fn == 2 and wt == 2:
            ln, pos = _read_varint(buf, pos)
            raw_features.append(buf[pos : pos + ln])
            pos += ln
        elif fn == 3 and wt == 2:
            ln, pos = _read_varint(buf, pos)
            keys.append(buf[pos : pos + ln].decode("utf-8", errors="replace"))
            pos += ln
        elif fn == 4 and wt == 2:
            ln, pos = _read_varint(buf, pos)
            values.append(_decode_value(buf[pos : pos + ln]))
            pos += ln
        elif fn == 5 and wt == 0:
            extent, pos = _read_varint(buf, pos)
        else:
            pos = _skip_field(buf, pos, wt)

    return {
        "name": name,
        "extent": extent,
        "features": [_decode_feature(rf, keys, values) for rf in raw_features],
    }


def decode_mvt(data: bytes) -> list[dict[str, Any]]:
    """Decode raw (or gzipped) Mapbox Vector Tile v2 bytes into layer dicts."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    pos = 0
    end = len(data)
    layers: list[dict[str, Any]] = []
    while pos < end:
        key, pos = _read_varint(data, pos)
        fn, wt = key >> 3, key & 7
        if fn == 3 and wt == 2:
            ln, pos = _read_varint(data, pos)
            layers.append(_decode_layer(data[pos : pos + ln]))
            pos += ln
        else:
            pos = _skip_field(data, pos, wt)
    return layers


def ring_signed_area_px(ring: list[tuple[int, int]]) -> float:
    """Signed area in MVT pixel space (Y points down: >0 is clockwise = outer ring, <0 is CCW = hole)."""
    area = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return 0.5 * area
