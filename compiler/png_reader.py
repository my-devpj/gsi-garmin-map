"""Zero-dependency RGBA PNG reader, resizer, and Garmin TYP XPM converter.

Supports 8-bit RGBA PNG (such as GSI's official std.png sprite sheet) using only
Python's standard library (zlib + struct), working identically on Windows and macOS.
"""

from __future__ import annotations

import pathlib
import struct
import zlib
from typing import Iterable


class RGBAImage:
    """Simple in-memory 8-bit RGBA image."""

    __slots__ = ("width", "height", "pixels")

    def __init__(self, width: int, height: int, pixels: bytearray) -> None:
        self.width = width
        self.height = height
        self.pixels = pixels  # length = width * height * 4

    def get_rgba(self, x: int, y: int) -> tuple[int, int, int, int]:
        idx = (y * self.width + x) * 4
        return (
            self.pixels[idx],
            self.pixels[idx + 1],
            self.pixels[idx + 2],
            self.pixels[idx + 3],
        )

    def set_rgba(self, x: int, y: int, r: int, g: int, b: int, a: int) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            idx = (y * self.width + x) * 4
            self.pixels[idx] = max(0, min(255, r))
            self.pixels[idx + 1] = max(0, min(255, g))
            self.pixels[idx + 2] = max(0, min(255, b))
            self.pixels[idx + 3] = max(0, min(255, a))

    def copy(self) -> "RGBAImage":
        return RGBAImage(self.width, self.height, bytearray(self.pixels))

    def to_night_colors(self) -> "RGBAImage":
        """Return a copy with non-transparent pixels converted via `_invert_for_night`."""
        out = self.copy()
        for y in range(out.height):
            for x in range(out.width):
                r, g, b, a = out.get_rgba(x, y)
                if a >= 24:
                    nr, ng, nb = _invert_for_night(r, g, b)
                    out.set_rgba(x, y, nr, ng, nb, a)
        return out

    def crop(self, x: int, y: int, w: int, h: int) -> "RGBAImage":
        x0 = max(0, min(self.width, x))
        y0 = max(0, min(self.height, y))
        x1 = max(x0, min(self.width, x + w))
        y1 = max(y0, min(self.height, y + h))
        cw = x1 - x0
        ch = y1 - y0
        out = bytearray(cw * ch * 4)
        row_bytes = cw * 4
        for row in range(ch):
            src_off = ((y0 + row) * self.width + x0) * 4
            dst_off = row * row_bytes
            out[dst_off : dst_off + row_bytes] = self.pixels[src_off : src_off + row_bytes]
        return RGBAImage(cw, ch, out)

    def resize_bilinear(self, new_w: int, new_h: int) -> "RGBAImage":
        """Premultiplied-alpha bilinear resize for crisp, halo-free downscaling/upscaling."""
        if new_w == self.width and new_h == self.height:
            return RGBAImage(self.width, self.height, bytearray(self.pixels))
        new_w = max(1, new_w)
        new_h = max(1, new_h)
        out = bytearray(new_w * new_h * 4)
        sw, sh = self.width, self.height
        sx_scale = sw / float(new_w)
        sy_scale = sh / float(new_h)

        for dy in range(new_h):
            # Box-like sampling center
            fy = (dy + 0.5) * sy_scale - 0.5
            y0 = max(0, min(sh - 1, int(fy)))
            y1 = max(0, min(sh - 1, y0 + 1))
            wy = max(0.0, min(1.0, fy - y0))
            for dx in range(new_w):
                fx = (dx + 0.5) * sx_scale - 0.5
                x0 = max(0, min(sw - 1, int(fx)))
                x1 = max(0, min(sw - 1, x0 + 1))
                wx = max(0.0, min(1.0, fx - x0))

                p00 = self.get_rgba(x0, y0)
                p10 = self.get_rgba(x1, y0)
                p01 = self.get_rgba(x0, y1)
                p11 = self.get_rgba(x1, y1)

                w00 = (1.0 - wx) * (1.0 - wy)
                w10 = wx * (1.0 - wy)
                w01 = (1.0 - wx) * wy
                w11 = wx * wy

                a = p00[3] * w00 + p10[3] * w10 + p01[3] * w01 + p11[3] * w11
                if a <= 1.0:
                    r = g = b = 0
                    ai = 0
                else:
                    r = int(
                        round(
                            (p00[0] * p00[3] * w00 + p10[0] * p10[3] * w10 + p01[0] * p01[3] * w01 + p11[0] * p11[3] * w11)
                            / a
                        )
                    )
                    g = int(
                        round(
                            (p00[1] * p00[3] * w00 + p10[1] * p10[3] * w10 + p01[1] * p01[3] * w01 + p11[1] * p11[3] * w11)
                            / a
                        )
                    )
                    b = int(
                        round(
                            (p00[2] * p00[3] * w00 + p10[2] * p10[3] * w10 + p01[2] * p01[3] * w01 + p11[2] * p11[3] * w11)
                            / a
                        )
                    )
                    ai = max(0, min(255, int(round(a))))

                dst = (dy * new_w + dx) * 4
                out[dst] = max(0, min(255, r))
                out[dst + 1] = max(0, min(255, g))
                out[dst + 2] = max(0, min(255, b))
                out[dst + 3] = ai
        return RGBAImage(new_w, new_h, out)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def load_png_rgba(path: pathlib.Path) -> RGBAImage:
    """Decode an 8-bit non-interlaced RGBA (or RGB) PNG file using Python stdlib only."""
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Not a PNG file: {path}")

    pos = 8
    width = height = 0
    bit_depth = color_type = interlace = 0
    idat_chunks: list[bytes] = []

    while pos < len(data):
        length, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        pos += 8
        chunk = data[pos : pos + length]
        pos += length + 4  # skip CRC
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, _comp, _flt, interlace = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"IDAT":
            idat_chunks.append(chunk)
        elif ctype == b"IEND":
            break

    if bit_depth != 8 or interlace != 0 or color_type not in (2, 6):
        raise ValueError(
            f"Unsupported PNG format in {path}: bit_depth={bit_depth}, color_type={color_type}, interlace={interlace}"
        )

    bpp = 4 if color_type == 6 else 3
    stride = width * bpp
    raw = zlib.decompress(b"".join(idat_chunks))

    recon = bytearray(height * stride)
    src_pos = 0
    for y in range(height):
        ftype = raw[src_pos]
        src_pos += 1
        row_start = y * stride
        prev_start = (y - 1) * stride
        for x in range(stride):
            val = raw[src_pos]
            src_pos += 1
            a = recon[row_start + x - bpp] if x >= bpp else 0
            b = recon[prev_start + x] if y > 0 else 0
            c = recon[prev_start + x - bpp] if (y > 0 and x >= bpp) else 0
            if ftype == 0:
                recon[row_start + x] = val
            elif ftype == 1:
                recon[row_start + x] = (val + a) & 0xFF
            elif ftype == 2:
                recon[row_start + x] = (val + b) & 0xFF
            elif ftype == 3:
                recon[row_start + x] = (val + ((a + b) >> 1)) & 0xFF
            elif ftype == 4:
                recon[row_start + x] = (val + _paeth(a, b, c)) & 0xFF
            else:
                raise ValueError(f"Invalid PNG filter type: {ftype}")

    if color_type == 6:
        return RGBAImage(width, height, recon)

    # Convert RGB -> RGBA
    rgba = bytearray(width * height * 4)
    for i in range(width * height):
        rgba[i * 4] = recon[i * 3]
        rgba[i * 4 + 1] = recon[i * 3 + 1]
        rgba[i * 4 + 2] = recon[i * 3 + 2]
        rgba[i * 4 + 3] = 255
    return RGBAImage(width, height, rgba)


# Safe printable ASCII characters for 1-char / 2-char XPM palette keys (avoiding " and \)
_XPM_CHARS = (
    " .+@#$%&*=-;:>,<1234567890qwertyuiopasdfghjklzxcvbnm"
    "QWERTYUIOPASDFGHJKLZXCVBNM!~^()_[]{}|/?'"
)


def _quantize_channel(v: int, step: int = 16) -> int:
    q = int(round(v / step)) * step
    return max(0, min(255, q))


def _quantize_alpha_15(a: int) -> int:
    """Garmin TYP supports 15 transparency levels (0x00 transparent .. 0xFF opaque)."""
    if a < 24:
        return 0
    if a >= 238:
        return 255
    # Map to nearest 0x11 step (0x11, 0x22, ..., 0xEE)
    step = max(1, min(14, int(round(a / 17.0))))
    return step * 17


def _invert_for_night(r: int, g: int, b: int) -> tuple[int, int, int]:
    """Invert low-saturation dark glyphs (black/gray symbols) for AMOLED dark mode while keeping hues."""
    mx = max(r, g, b)
    mn = min(r, g, b)
    sat = (mx - mn) / float(mx) if mx > 0 else 0.0
    if sat < 0.22:
        # Monochrome / near-gray icon: invert luminance cleanly for dark AMOLED background
        inv = 255 - int(round(0.299 * r + 0.587 * g + 0.114 * b))
        inv = max(48, min(245, inv))
        return (inv, inv, inv)
    # Colored icon (red/blue/green/orange): brighten slightly if too dark on black background
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    if lum < 110:
        boost = 110.0 / max(20.0, lum)
        return (
            min(255, int(round(r * boost))),
            min(255, int(round(g * boost))),
            min(255, int(round(b * boost))),
        )
    return (r, g, b)


def rgba_image_to_typ_xpm_lines(
    img: RGBAImage,
    tag_name: str = "DayXpm",
    night_mode: bool = False,
    max_colors: int = 64,
) -> list[str]:
    """Convert an RGBAImage into mkgmap TYP XPM lines (supporting alpha transparency).

    Returns lines starting with e.g. `DayXpm="W H C CPP"` followed by color table and rows.
    """
    w, h = img.width, img.height
    # Step 1: quantize pixels (adaptive step if unique colors exceed max_colors)
    for c_step in (16, 32, 48, 64):
        grid: list[list[tuple[int, int, int, int] | None]] = []
        color_counts: dict[tuple[int, int, int, int] | None, int] = {}
        for y in range(h):
            row: list[tuple[int, int, int, int] | None] = []
            for x in range(w):
                r, g, b, a = img.get_rgba(x, y)
                qa = _quantize_alpha_15(a)
                if qa == 0:
                    key = None
                else:
                    if night_mode:
                        r, g, b = _invert_for_night(r, g, b)
                    key = (_quantize_channel(r, c_step), _quantize_channel(g, c_step), _quantize_channel(b, c_step), qa)
                row.append(key)
                color_counts[key] = color_counts.get(key, 0) + 1
            grid.append(row)
        if len(color_counts) <= max_colors:
            break

    # Ensure at least one transparent entry if needed, or clamp to max_colors
    sorted_keys = sorted(
        color_counts.keys(),
        key=lambda k: (0 if k is None else 1, -color_counts[k]),
    )
    if len(sorted_keys) > max_colors:
        kept = sorted_keys[:max_colors]
        kept_opaque = [k for k in kept if k is not None]
        remap: dict[tuple[int, int, int, int] | None, tuple[int, int, int, int] | None] = {k: k for k in kept}
        for k in sorted_keys[max_colors:]:
            if k is None or not kept_opaque:
                remap[k] = None
            else:
                # Nearest Euclidean RGBA
                best = min(
                    kept_opaque,
                    key=lambda c: (c[0] - k[0]) ** 2 + (c[1] - k[1]) ** 2 + (c[2] - k[2]) ** 2 + (c[3] - k[3]) ** 2,
                )
                remap[k] = best
        grid = [[remap[cell] for cell in row] for row in grid]
        sorted_keys = kept

    num_colors = len(sorted_keys)
    cpp = 1 if num_colors <= len(_XPM_CHARS) else 2
    key_to_sym: dict[tuple[int, int, int, int] | None, str] = {}
    for idx, k in enumerate(sorted_keys):
        if cpp == 1:
            sym = _XPM_CHARS[idx]
        else:
            sym = _XPM_CHARS[idx // len(_XPM_CHARS)] + _XPM_CHARS[idx % len(_XPM_CHARS)]
        key_to_sym[k] = sym

    has_partial_alpha = any(k is not None and k[3] < 255 for k in sorted_keys)

    lines = [f'{tag_name}="{w} {h} {num_colors} {cpp}"']
    for k in sorted_keys:
        sym = key_to_sym[k]
        if k is None:
            if has_partial_alpha:
                lines.append(f'"{sym} c #00000000"')
            else:
                lines.append(f'"{sym} c none"')
        else:
            r, g, b, a = k
            if has_partial_alpha:
                lines.append(f'"{sym} c #{r:02X}{g:02X}{b:02X}{a:02X}"')
            else:
                lines.append(f'"{sym} c #{r:02X}{g:02X}{b:02X}"')

    for row in grid:
        lines.append('"' + "".join(key_to_sym[cell] for cell in row) + '"')
    return lines
