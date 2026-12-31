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
from typing import Any, Iterable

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
from .type_registry import (
    ALL_JAPAN_NATIONAL_ROUTES,
    LabelPointSpec,
    LineSpec,
    MasterRegistry,
    PolygonSpec,
    SpritePointSpec,
    route_num_garmin_type,
)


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
                # Official GSI marsh/wetland horizontal dashes (湿地 / fill-style="minus"):
                # Non-staggered vertically aligned horizontal dashes (13px dash + 3px gap = 16px X period,
                # 2px tall every 8px Y -> exact 2:1 aspect ratio matching GSI Vector ~29px:14.6px pitch)
                ch = "#" if ((y % 8 in (3, 4)) and (1 <= (x % 16) <= 13)) else "."
            else:
                ch = "#"
            chars.append(ch)
        rows.append("".join(chars))
    return rows


def _typ_string_line(cls_id: str, label_ja: str, lang: str = "ja", custom_en: str | None = None) -> str:
    if lang == "en":
        en = custom_en or cls_id.replace("_", " ").title()
        return f"String1=0x04,{en}"
    return f"String1=0x00,{label_ja}"


def _emit_polygon(spec: PolygonSpec, lang: str = "ja") -> list[str]:
    out = [
        "[_polygon]",
        f"Type=0x{spec.garmin_type:x}",
        _typ_string_line(spec.cls_id, spec.label_ja, lang),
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

    if pattern == "solid_1px":
        # Razor-sharp 1px physical solid line on Fenix 8 AMOLED (e.g. 10m minor contours 0x21
        # and minor depth contours 0x24 -> exact 1:2 ratio against native LineWidth=1 2px majors)
        return ["#" * 32], False

    if pattern == "dash":
        row = "######....######....######......"[:32]
        return [row for _ in range(h)], False

    if pattern == "long_dash":
        row = "############....############...."
        return [row for _ in range(h)], False

    if pattern == "trail":
        # Official GSI footpath/hiking trail (徒歩道 / ftCode=2721, std3.json:
        # rgba(100,100,100,1), line-width=1, line-dasharray=[6,1]):
        # Fixed 2px XPM height (1.0px CSS at Bmp 0.5x / 2px physical on Fenix 8)
        # with long 12px dashes + 4px gaps (6px:2px CSS).
        row = "############....############...."
        return [row, row], False

    if pattern == "trail_colored":
        # Official GSI prefectural/national designated hiking trail (都道府県道・国道/徒歩道):
        # std3.json: width=4 yellow/pink halo (day_border) + width=1 #646464 center dash [6,1]
        # 2-opaque-color 32x6 XPM (zero 'none' rows -> crisp on Fenix 8 AMOLED!)
        halo = "." * 32
        dash = "############....############...."
        return [halo, halo, dash, dash, halo, halo], True

    if pattern == "searoute":
        # Official GSI shipping/ferry lane (航路 / ftCode=5902, std3.json:
        # rgba(0,0,0,1), line-width=1, line-dasharray=[6,6]):
        # Fixed 2px XPM height (1.0px CSS at Bmp 0.5x / 2px physical on Fenix 8)
        row = "########........########........"
        return [row, row], False

    if pattern == "dot_dash":
        # Official GSI 都府県界 (ftCode=1211, std3.json: rgba(68,0,128,1), width=2.5, dasharray=[7,5,0.1,5]):
        # Bold 5px XPM height (2.5px CSS / 5px Fenix 8) with 1 airy 32px cycle (13px dash + 7px gap + 4px dot + 8px gap)
        row = "#############.......####........"
        return [row, row, row, row, row], False

    if pattern == "two_dot_dash":
        # Official GSI 市区町村界 (ftCode=1212, std3.json: rgba(68,0,128,1), width=1.5, dasharray=[6,2,1,2,1,2]):
        # Slim 2px XPM height (1.0px CSS / 2px Fenix 8) with 1 clean 32px cycle (12px dash + 2 dots)
        row = "############....##....##........"
        return [row, row], False

    if pattern == "garden":
        # Official GSI 庭園路 (std3.json ftCode=2711): parallel gray dashed rails flanking white center
        # 2-opaque-color 32x6 XPM (zero 'none' rows, Fenix 8 verified architecture)
        dash = "######..######..######..######.."
        fill = "." * 32
        return [dash, fill, fill, fill, fill, dash], True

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
        # Iconic GSI JR single track (std3.json: rgba(100,100,100,1), width=5 outline + dash [2,2]):
        # Fixed 6px XPM height (1px outline + 4px fill + 1px outline) for sleek proportions within Garmin's 32px period
        row_b = "#" * 32
        row_i = "################................"
        return [row_b, row_i, row_i, row_i, row_i, row_b], True

    if pattern == "jr_double":
        # Iconic GSI JR double track (std3.json: rgba(100,100,100,1), width=5 outline + dash [2,2,0.1,2]):
        # Fixed 6px XPM height + delicate 1px center tick ('#') to maximize white-window clarity
        # within Garmin TYP's hard 32px horizontal repeat limit: 11px gray + 10px white + 1px tick + 10px white
        row_b = "#" * 32
        row_i = "###########..........#.........."
        return [row_b, row_i, row_i, row_i, row_i, row_b], True

    if pattern == "private_single":
        # Iconic GSI private railway single track (std3.json: width=3 center + width=8 tick [0.1,5]):
        # 1 sleek perpendicular tick per 32px (half the previous tick density)
        h = max(7, h)
        mid = h // 2
        for y in range(h):
            if abs(y - mid) <= 1:
                rows.append("#" * 32)
            else:
                rows.append("...............##...............")
        return rows, False

    if pattern == "private_double":
        # Iconic GSI private railway double track (std3.json: width=3 center + double tick [0.1,0.2,0.1,5]):
        # 1 sleek perpendicular double tick per 32px
        h = max(7, h)
        mid = h // 2
        for y in range(h):
            if abs(y - mid) <= 1:
                rows.append("#" * 32)
            else:
                rows.append("..............#..#..............")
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
        # Official GSI embankment / breakwater / seawall (堤防等に接する水涯線 / ftCode=5103, 5203):
        # std3.json: width=1 solid + width=1.5 tick [0.2, 4] -> 5px XPM (2px solid + 3px bold ticks every 8px)
        solid = "#" * 32
        ticks = "..##......##......##......##...."
        return [solid, solid, ticks, ticks, ticks], False

    if pattern == "weir":
        # Official GSI weir (せき / ftCode=5514, std3.json: width=2 solid at offset=0 + width=1 dash [4,2] at offset=+6 RIGHT):
        # Empirically verified on Fenix 8 real hardware (UseOrientation=Y): XPM row 0 draws on the RIGHT side of
        # polyline direction and row H-1 draws on the LEFT side.
        # Center the 3px solid line exactly on the polyline vertex centerline (rows 5..7 of 13px XPM, center=6.0)
        # using 5px transparent bottom padding so sharp 90-deg weir corners join cleanly with ZERO outer gap!
        solid = "#" * 32
        gap = "." * 32
        dash = "###########.....###########....."
        return [
            dash, dash,
            gap, gap, gap,
            solid, solid, solid,
            gap, gap, gap, gap, gap,
        ], False

    # Fallback solid
    return ["#" * 32 for _ in range(h)], False


def _emit_line(spec: LineSpec, profile: RenderProfile, lang: str = "ja") -> list[str]:
    out = [
        "[_line]",
        f"Type=0x{spec.garmin_type:x}",
        _typ_string_line(spec.cls_id, spec.label_ja, lang),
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

    if spec.pattern == "casing":
        # 2-pass Mapbox-style ground road outer casing (drawn in lv0_casing P27 strictly BELOW P28/P29 fills):
        # Exact total width = w + 2*b so border thickness matches LineWidth=w + BorderWidth=b down to 1px!
        out.append(f"LineWidth={min(15, w + 2 * b)}")
        out.append('Xpm="0 0 2 0"')
        out.append(f'"# c {spec.day_fg}"')
        out.append(f'"3 c {spec.night_fg}"')
    elif spec.pattern == "solid":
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
        # while XPM line bitmaps render at 1.0x physical px, so double b and w to match seamlessly.
        # Per official std3.json (ftCode=2703), bridges keep identical center lane width while
        # widening the outer guardrail border by +1 logical px (+2 XPM px) on each side!
        is_road_bridge = spec.cls_id.endswith(("_br", "_lv2"))
        b_xpm = max(1, b * 2) + (2 if is_road_bridge else 0)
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
    if max(w, h) <= 8:
        # Preserve native micro-dots & small dot symbols (e.g. 砂礫地 3x3, 植生界 4x4,
        # 雨裂（下部） 8x8, 水深 8x8, 標高点 8x8, 滝 8x8, 指示点 8x8) at native 1:1 size
        # instead of upscaling them to 15x15 blobs!
        return max(2, w), max(2, h)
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
    lang: str = "ja",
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
        _typ_string_line(spec.cls_id, spec.label_ja, lang),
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


def _emit_label_point(spec: LabelPointSpec, lang: str = "ja") -> list[str]:
    """Emit a pure text label POI using a 1x1 transparent icon + colored Garmin font."""
    return [
        "[_point]",
        f"Type=0x{spec.garmin_type:x}",
        _typ_string_line(spec.cls_id, spec.label_ja, lang),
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
# Numbered National Route Shield XPM Generator (Centered White Digits on Onigiri)
# =============================================================================

# Bold Gothic 6x9 pixel font (4x9 for '1' for clean proportional kerning on 454px AMOLED)
_ROUTE_DIGIT_FONT: dict[str, tuple[str, ...]] = {
    "0": (".####.", "##..##", "##..##", "##..##", "##..##", "##..##", "##..##", "##..##", ".####."),
    "1": ("..##", ".###", "####", "..##", "..##", "..##", "..##", "..##", "..##"),
    "2": (".####.", "##..##", "....##", "...##.", "..##..", ".##...", "##....", "##..##", "######"),
    "3": (".####.", "##..##", "....##", "..###.", "....##", "....##", "....##", "##..##", ".####."),
    "4": ("...##.", "..###.", ".####.", "##.##.", "##.##.", "######", "...##.", "...##.", "...##."),
    "5": ("######", "##....", "##....", "#####.", "....##", "....##", "....##", "##..##", ".####."),
    "6": (".####.", "##..##", "##....", "#####.", "##..##", "##..##", "##..##", "##..##", ".####."),
    "7": ("######", "##..##", "....##", "...##.", "..##..", "..##..", ".##...", ".##...", ".##..."),
    "8": (".####.", "##..##", "##..##", ".####.", "##..##", "##..##", "##..##", "##..##", ".####."),
    "9": (".####.", "##..##", "##..##", "##..##", ".#####", "....##", "....##", "##..##", ".####."),
}


def _prepare_route_shield_grid(
    sheet: RGBAImage,
    rect: dict[str, Any],
    target_w: int = 32,
    target_h: int = 28,
) -> list[list[str]]:
    """Build a crisp 4-color (2-bit) 32x28 base grid (' '=none, 'D'=dark rim, 'B'=GSI blue).

    Using 4-color 2-bit indexed XPM instead of 16-color alpha shrinks each shield from
    ~2.1 KB to ~460 bytes (~215 KB total for ALL 459 Japan national routes!), allowing
    every FID=7781 .img to ship the exact same universal TYP with zero multi-map conflicts!
    """
    cropped = sheet.crop(int(rect["x"]), int(rect["y"]), int(rect["width"]), int(rect["height"]))
    xs = [x for y in range(cropped.height) for x in range(cropped.width) if cropped.get_rgba(x, y)[3] > 20]
    ys = [y for y in range(cropped.height) for x in range(cropped.width) if cropped.get_rgba(x, y)[3] > 20]
    if xs and ys:
        trimmed = cropped.crop(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
    else:
        trimmed = cropped
    base = trimmed.resize_bilinear(target_w, target_h)
    grid: list[list[str]] = []
    for y in range(base.height):
        row: list[str] = []
        for x in range(base.width):
            _r, _g, b, a = base.get_rgba(x, y)
            if a < 128:
                row.append(" ")
            elif b < 165:
                row.append("D")
            else:
                row.append("B")
        grid.append(row)
    return grid


def _emit_route_shield_point(
    route_num: int,
    base_grid: list[list[str]],
    lang: str = "ja",
) -> list[str]:
    """Emit a compact 4-color 2-bit numbered blue onigiri POI with centered white digits."""
    gid = route_num_garmin_type(route_num)
    rtxt = str(route_num)
    h = len(base_grid)
    w = len(base_grid[0]) if h else 32
    grid = [list(row) for row in base_grid]

    glyphs = [_ROUTE_DIGIT_FONT[ch] for ch in rtxt if ch in _ROUTE_DIGIT_FONT]
    if glyphs:
        gap = 2 if len(glyphs) == 2 else 1
        total_w = sum(len(g[0]) for g in glyphs) + gap * (len(glyphs) - 1)
        cx = (w - total_w) // 2
        y0 = 6
        for g in glyphs:
            for dy, grow in enumerate(g):
                py = y0 + dy
                if 0 <= py < h:
                    for dx, ch in enumerate(grow):
                        px = cx + dx
                        if ch == "#" and 0 <= px < w:
                            grid[py][px] = "W"
            cx += len(g[0]) + gap

    bitmap_lines = [f'"{"".join(row)}"' for row in grid]
    out = [
        "[_point]",
        f"Type=0x{gid:x}",
        _typ_string_line(f"route_{route_num}", f"国道{route_num}号", lang, custom_en=f"Route {route_num}"),
        "ExtendedLabels=Y",
        "FontStyle=NoLabel",
        f'DayXpm="{w} {h} 4 1"',
        '"  c none"',
        '"D c #183C88"',
        '"B c #2668FF"',
        '"W c #FFFFFF"',
    ]
    out.extend(bitmap_lines)
    out.extend([
        f'NightXpm="{w} {h} 4 1"',
        '"  c none"',
        '"D c #102A66"',
        '"B c #2258D6"',
        '"W c #FFFFFF"',
    ])
    out.extend(bitmap_lines)
    out.append("[end]")
    return out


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
    code_page: int | None = None,
    lang: str = "ja",
    route_numbers: Iterable[int] = (),
    include_all_national_routes: bool = True,
) -> pathlib.Path:
    """Generate the complete mkgmap-compatible TYP source file (.txt)."""
    sheet = load_png_rgba(sprite_png_path)
    sprite_map: dict[str, Any] = json.loads(sprite_json_path.read_text(encoding="utf-8"))
    fid = FAMILY_ID if family_id is None else int(family_id)
    cp = CODE_PAGE if code_page is None else int(code_page)

    lines: list[str] = [
        "; -*- coding: utf-8 -*-",
        f"; Auto-generated GSI Standard Map TYP for Garmin ({profile.name}, lang={lang})",
        "; Source: std3.json + GSI std.png/std.json (117+ map symbols)",
        "",
        "[_id]",
        f"FID={fid}",
        f"ProductCode={PRODUCT_ID}",
        f"CodePage={cp}",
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
        lines.extend(_emit_polygon(p, lang=lang))
        lines.append("")

    lines.append("; ===== LINES =====")
    for ln in registry.lines:
        lines.extend(_emit_line(ln, profile, lang=lang))
        lines.append("")

    lines.append("; ===== GSI SPRITE SYMBOLS =====")
    for sp in registry.sprites:
        rect = sprite_map.get(sp.sprite_key)
        if not rect:
            continue
        lines.extend(_emit_sprite_point(sp, sheet, rect, profile, lang=lang))
        lines.append("")

    lines.append("; ===== TEXT-ONLY LABELS =====")
    for lb in registry.labels:
        lines.extend(_emit_label_point(lb, lang=lang))
        lines.append("")

    route_set = {int(n) for n in route_numbers}
    if include_all_national_routes:
        route_set.update(ALL_JAPAN_NATIONAL_ROUTES)
    uniq_routes = sorted(route_set)
    shield_rect = sprite_map.get("国道番号")
    if uniq_routes and shield_rect:
        lines.append("; ===== NUMBERED NATIONAL ROUTE SHIELDS (4-color 2-bit universal Japan table) =====")
        base_grid = _prepare_route_shield_grid(sheet, shield_rect)
        for rnum in uniq_routes:
            lines.extend(_emit_route_shield_point(rnum, base_grid, lang=lang))
            lines.append("")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path
