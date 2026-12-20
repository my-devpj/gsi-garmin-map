"""Automatic Garmin TYP (.txt) generator from MasterRegistry + GSI std.png sprites.

Produces a complete UTF-8 (CodePage=65001) TYP source file with:
  - [_id] matching config.FAMILY_ID / PRODUCT_ID / CODE_PAGE
  - [_drawOrder] strictly ordering background, water, landform hatches, structures, buildings
  - [_polygon] solid fills & 32x32 XPM hatch/dot/minus patterns (Day + AMOLED Night)
  - [_line] bordered solid roads & 32xH XPM patterns (JR striped, private ticks, tunnels,
            contours, stairs, cliffs, powerlines, admin boundaries — Day + AMOLED Night)
  - [_point] all ~118 official GSI sprite icons cropped & scaled from std.png with alpha
             transparency (DayXpm + auto-inverted AMOLED NightXpm) + transparent text labels
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

from .config import (
    CODE_PAGE,
    FAMILY_ID,
    FENIX8_AMOLED_PROFILE,
    PRODUCT_ID,
    SPRITE_JSON_PATH,
    SPRITE_PNG_PATH,
    RenderProfile,
)
from .png_reader import RGBAImage, load_png_rgba, rgba_image_to_typ_xpm_lines
from .type_registry import LabelPointSpec, LineSpec, MasterRegistry, PolygonSpec, SpritePointSpec


def _scale_px(base: int, profile: RenderProfile, min_v: int = 1, max_v: int = 12) -> int:
    return max(min_v, min(max_v, int(round(base * profile.line_scale))))


# =============================================================================
# 32x32 Polygon XPM Pattern Generators
# =============================================================================

def _make_polygon_32x32(pattern: str) -> list[str]:
    """Return 32 rows of 32 chars ('#' = fg, '.' = bg)."""
    rows: list[str] = []
    for y in range(32):
        chars: list[str] = []
        for x in range(32):
            if pattern == "ltrb":
                # 45-degree diagonal hatching (堅ろう建物・構造物)
                ch = "#" if ((x + y) % 6 == 0) else "."
            elif pattern == "cross":
                # Cross-hatching (高層建物)
                ch = "#" if (((x + y) % 6 == 0) or ((x - y) % 6 == 0)) else "."
            elif pattern == "dot":
                # Staggered dots (砂礫地・万年雪)
                ch = "#" if (((y % 8 == 2) and (x % 8 == 2)) or ((y % 8 == 6) and (x % 8 == 6))) else "."
            elif pattern == "minus":
                # Horizontal marsh dashes (湿地)
                ch = "#" if (
                    ((y % 8 == 2) and (1 <= (x % 16) <= 6))
                    or ((y % 8 == 6) and (9 <= (x % 16) <= 14))
                ) else "."
            else:
                ch = "#"
            chars.append(ch)
        rows.append("".join(chars))
    return rows


def _emit_polygon(spec: PolygonSpec) -> list[str]:
    out = [
        "[_polygon]",
        f"Type=0x{spec.garmin_type:x}",
        f"String1=0x00,{spec.label_ja}",
        "ExtendedLabels=Y",
        "FontStyle=NoLabel",
    ]
    if spec.pattern == "solid":
        out.append('Xpm="0 0 2 0"')
        out.append(f'"# c {spec.day_fg}"')
        out.append(f'"3 c {spec.night_fg}"')
    else:
        rows = _make_polygon_32x32(spec.pattern)
        out.append('Xpm="32 32 4 1"')
        out.append(f'"# c {spec.day_fg}"')
        out.append(f'". c {spec.day_bg}"')
        out.append(f'"3 c {spec.night_fg}"')
        out.append(f'"4 c {spec.night_bg}"')
        for row in rows:
            out.append(f'"{row}"')
    out.append("[end]")
    return out


# =============================================================================
# 32xH Line XPM Pattern Generators
# =============================================================================

def _make_line_32xh(pattern: str, h: int) -> tuple[list[str], bool]:
    """Return (rows of 32 chars using '#' fg and '.' bg, uses_border_as_bg).

    In Garmin TYP bitmap lines, 2-color bitmaps have '#' (color1) and '.' (color2 or 'none').
    """
    h = max(1, min(16, h))
    rows: list[str] = []

    if pattern == "dash":
        row = "######....######....######......"[:32]
        return [row for _ in range(h)], False

    if pattern == "long_dash":
        row = "############....############...."
        return [row for _ in range(h)], False

    if pattern == "dot_dash":
        # 都府県界: 一点鎖線 (dash - dot - dash - dot)
        row = "##########...##...##########...."
        return [row for _ in range(h)], False

    if pattern == "two_dot_dash":
        # 市区町村界: 二点鎖線 (dash - dot - dot)
        row = "########..##..##..########..##.."
        return [row for _ in range(h)], False

    if pattern == "tunnel":
        # Official GSI tunnel style (std3.json): muted center fill ('.' = day_border/night_border)
        # flanked by dark dashed rails ('#' = day_fg/night_fg), 2-opaque-color XPM (zero 'none' rows)
        # scaled 2x for Fenix 8 AMOLED physical pixel parity.
        h_xpm = max(8, min(18, h * 2))
        rail = 2
        dash = "######....######....######......"[:32]
        fill = "." * 32
        for y in range(h_xpm):
            if y < rail or y >= h_xpm - rail:
                rows.append(dash)
            else:
                rows.append(fill)
        return rows, True

    if pattern == "jr_single":
        # Iconic GSI JR single track: dark outline + alternating black/white bars!
        # '#' = dark gray/black, '.' = white (border color)
        h = max(4, h)
        for y in range(h):
            if y == 0 or y == h - 1:
                rows.append("#" * 32)
            else:
                rows.append("########........########........")
        return rows, True

    if pattern == "jr_double":
        # Iconic GSI JR double track / Shinkansen: thicker dark outline + black/white with center tick!
        h = max(5, h)
        for y in range(h):
            if y == 0 or y == h - 1:
                rows.append("#" * 32)
            else:
                rows.append("#########...##...#########...##.")
        return rows, True

    if pattern == "private_single":
        # Iconic GSI private railway single track: center line + perpendicular single tick!
        h = max(5, h)
        mid = h // 2
        for y in range(h):
            if y == mid or (h >= 7 and y == mid - 1):
                rows.append("#" * 32)
            else:
                rows.append(".......##..............##.......")
        return rows, False

    if pattern == "private_double":
        # Iconic GSI private railway double track: center line + perpendicular double tick!
        h = max(5, h)
        mid = h // 2
        for y in range(h):
            if y == mid or (h >= 7 and y == mid - 1):
                rows.append("#" * 32)
            else:
                rows.append("......#..#............#..#......")
        return rows, False

    if pattern == "special_rail":
        # Monorail / Cable car: center line + frequent short ticks
        h = max(5, h)
        mid = h // 2
        for y in range(h):
            if y == mid:
                rows.append("#" * 32)
            else:
                rows.append("...#...#...#...#...#...#...#...#")
        return rows, False

    if pattern == "stairs":
        # Steps / stone stairs ladder
        h = max(3, h)
        for y in range(h):
            if y == 0 or y == h - 1:
                rows.append("#" * 32)
            else:
                rows.append("#..#..#..#..#..#..#..#..#..#..#.")
        return rows, False

    if pattern == "cliff":
        # Cliff line with slope ticks on one side
        h = max(3, h)
        for y in range(h):
            if y == 0:
                rows.append("#" * 32)
            else:
                rows.append("..#...#...#...#...#...#...#...#.")
        return rows, False

    if pattern == "powerline":
        # Thin powerline with periodic tower dots
        h = max(3, h)
        mid = h // 2
        for y in range(h):
            if y == mid:
                rows.append("#" * 32)
            else:
                rows.append("...............##...............")
        return rows, False

    if pattern == "tick_bank":
        # Embankment / revetment edge along river/coast
        h = max(3, h)
        for y in range(h):
            if y == 0:
                rows.append("#" * 32)
            else:
                rows.append(".#....#....#....#....#....#.....")
        return rows, False

    # Fallback solid
    return ["#" * 32 for _ in range(h)], False


def _emit_line(spec: LineSpec, profile: RenderProfile) -> list[str]:
    out = [
        "[_line]",
        f"Type=0x{spec.garmin_type:x}",
        f"String1=0x00,{spec.label_ja}",
        "UseOrientation=Y",
        "ExtendedLabels=Y",
        f"FontStyle={spec.font_style}",
    ]
    if spec.font_style != "NoLabel" and spec.day_text:
        out.append("CustomColor=DayAndNight")
        out.append(f"DaycustomColor={spec.day_text}")
        out.append(f"NightcustomColor={spec.night_text or spec.day_text}")

    w = _scale_px(spec.width, profile, min_v=1, max_v=10)
    b = _scale_px(spec.border, profile, min_v=1, max_v=3) if spec.border > 0 else 0

    if spec.pattern == "solid":
        out.append(f"LineWidth={w}")
        if b > 0:
            out.append(f"BorderWidth={b}")
            out.append('Xpm="0 0 4 0"')
            out.append(f'"# c {spec.day_fg}"')
            out.append(f'". c {spec.day_border}"')
            out.append(f'"3 c {spec.night_fg}"')
            out.append(f'"4 c {spec.night_border}"')
        else:
            out.append('Xpm="0 0 2 0"')
            out.append(f'"# c {spec.day_fg}"')
            out.append(f'"3 c {spec.night_fg}"')
    elif spec.pattern == "solid_open" and b > 0:
        # Open-ended bordered road bitmap (no closed axis-aligned endpoint cap!)
        # Eliminates L-shaped ("く") border notches where Layer 1/2 bridges join Layer 0 roads.
        # Empirically measured on Fenix 8 AMOLED: LineWidth/BorderWidth render at 2.0x physical px
        # while XPM line bitmaps render at 1.0x physical px, so double b and w to match seamlessly!
        b_xpm = max(1, b * 2)
        w_xpm = max(2, w * 2)
        h = min(32, w_xpm + 2 * b_xpm)
        inner = max(1, h - 2 * b_xpm)
        rows = ["." * 32 for _ in range(b_xpm)] + ["#" * 32 for _ in range(inner)] + ["." * 32 for _ in range(b_xpm)]
        out.append(f'Xpm="32 {len(rows)} 4 1"')
        out.append(f'"# c {spec.day_fg}"')
        out.append(f'". c {spec.day_border}"')
        out.append(f'"3 c {spec.night_fg}"')
        out.append(f'"4 c {spec.night_border}"')
        for row in rows:
            out.append(f'"{row}"')
    else:
        rows, uses_bg = _make_line_32xh(spec.pattern, w)
        h = len(rows)
        bg_day = spec.day_border if uses_bg else "none"
        bg_night = spec.night_border if uses_bg else "none"
        out.append(f'Xpm="32 {h} 4 1"')
        out.append(f'"# c {spec.day_fg}"')
        out.append(f'". c {bg_day}"')
        out.append(f'"3 c {spec.night_fg}"')
        out.append(f'"4 c {bg_night}"')
        for row in rows:
            out.append(f'"{row}"')

    out.append("[end]")
    return out


# =============================================================================
# Sprite & Label Point Generators
# =============================================================================

def _compute_target_icon_size(
    w: int, h: int, profile: RenderProfile, is_vegetation: bool = False, is_dot: bool = False
) -> tuple[int, int]:
    """Scale native std.png sprite dimensions smoothly for Fenix 8 AMOLED.

    Keep dense vegetation symbols (田/畑/広葉樹等) slightly more compact and elevation
    spot dots (標高点) crisp (~8x8px), while letting landmark symbols stand out cleanly.
    """
    if is_dot:
        return max(6, min(9, w)), max(6, min(9, h))
    scale = min(0.85, profile.icon_scale) if is_vegetation else profile.icon_scale
    max_px = 18 if is_vegetation else profile.icon_max_px
    min_px = 10 if is_vegetation else profile.icon_min_px

    sw = max(1.0, w * scale)
    sh = max(1.0, h * scale)
    mx = max(sw, sh)
    if mx > max_px:
        factor = max_px / mx
        sw *= factor
        sh *= factor
    elif mx < min_px and max(w, h) >= 8:
        factor = min_px / mx
        sw *= factor
        sh *= factor
    return max(6, min(32, int(round(sw)))), max(6, min(32, int(round(sh))))


def _emit_sprite_point(
    spec: SpritePointSpec,
    sheet: RGBAImage,
    rect: dict[str, Any],
    profile: RenderProfile,
) -> list[str]:
    cropped = sheet.crop(int(rect["x"]), int(rect["y"]), int(rect["width"]), int(rect["height"]))
    is_veg = (spec.font_style == "NoLabel")
    is_dot = ("標高点" in spec.sprite_key)
    tw, th = _compute_target_icon_size(cropped.width, cropped.height, profile, is_vegetation=is_veg, is_dot=is_dot)
    resized = cropped.resize_bilinear(tw, th)

    day_xpm = rgba_image_to_typ_xpm_lines(resized, tag_name="DayXpm", night_mode=False)
    night_xpm = rgba_image_to_typ_xpm_lines(resized, tag_name="NightXpm", night_mode=True)

    out = [
        "[_point]",
        f"Type=0x{spec.garmin_type:x}",
        f"String1=0x00,{spec.label_ja}",
        "ExtendedLabels=Y",
        f"FontStyle={spec.font_style}",
    ]
    if spec.font_style != "NoLabel":
        out.append("CustomColor=DayAndNight")
        out.append(f"DaycustomColor={spec.day_text}")
        out.append(f"NightcustomColor={spec.night_text}")
    out.extend(day_xpm)
    out.extend(night_xpm)
    out.append("[end]")
    return out


def _emit_label_point(spec: LabelPointSpec) -> list[str]:
    """Emit a pure text label POI using a 1x1 transparent icon + colored Garmin font."""
    return [
        "[_point]",
        f"Type=0x{spec.garmin_type:x}",
        f"String1=0x00,{spec.label_ja}",
        "ExtendedLabels=Y",
        f"FontStyle={spec.font_style}",
        "CustomColor=DayAndNight",
        f"DayCustomColor={spec.day_text}",
        f"NightCustomColor={spec.night_text}",
        'DayXpm="1 1 1 1"',
        '"  c none"',
        '" "',
        'NightXpm="1 1 1 1"',
        '"  c none"',
        '" "',
        "[end]",
    ]


# =============================================================================
# Public Entry Point
# =============================================================================

def generate_typ_txt(
    registry: MasterRegistry,
    output_path: pathlib.Path,
    profile: RenderProfile = FENIX8_AMOLED_PROFILE,
    sprite_png_path: pathlib.Path = SPRITE_PNG_PATH,
    sprite_json_path: pathlib.Path = SPRITE_JSON_PATH,
    family_id: int | None = None,
) -> pathlib.Path:
    """Generate the complete mkgmap-compatible TYP source file (.txt)."""
    sheet = load_png_rgba(sprite_png_path)
    sprite_map: dict[str, Any] = json.loads(sprite_json_path.read_text(encoding="utf-8"))
    fid = FAMILY_ID if family_id is None else int(family_id)

    lines: list[str] = [
        "; -*- coding: utf-8 -*-",
        f"; Auto-generated GSI Standard Map TYP for Garmin ({profile.name})",
        "; Source: std3.json + GSI std.png/std.json (117+ map symbols)",
        "",
        "[_id]",
        f"FID={fid}",
        f"ProductCode={PRODUCT_ID}",
        f"CodePage={CODE_PAGE}",
        "[end]",
        "",
        "[_drawOrder]",
    ]

    for p in sorted(registry.polygons, key=lambda x: (x.draw_order, x.garmin_type)):
        lines.append(f"Type=0x{p.garmin_type:x},{p.draw_order}")
    lines.append("[end]")
    lines.append("")

    lines.append("; ===== POLYGONS =====")
    for p in registry.polygons:
        lines.extend(_emit_polygon(p))
        lines.append("")

    lines.append("; ===== LINES =====")
    for ln in registry.lines:
        lines.extend(_emit_line(ln, profile))
        lines.append("")

    lines.append("; ===== GSI SPRITE SYMBOLS =====")
    for sp in registry.sprites:
        rect = sprite_map.get(sp.sprite_key)
        if not rect:
            continue
        lines.extend(_emit_sprite_point(sp, sheet, rect, profile))
        lines.append("")

    lines.append("; ===== TEXT-ONLY LABELS =====")
    for lb in registry.labels:
        lines.extend(_emit_label_point(lb))
        lines.append("")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path
