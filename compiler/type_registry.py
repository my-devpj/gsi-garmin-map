"""Single Source of Truth: GSI Vector -> Garmin Type ID Master Registry.

Covers ALL GSI Vector source-layers (std3.json / dataspec.pdf) systematically:
  - Polygons: waterarea, wstructurea, landforma, building, structurea (+ 0x4b background)
  - Lines: contour (elev & depth), coastline, lake, river, searoute, building outline,
           landforml, structurel, boundary, road (all classes/widths/tunnels/trails/stairs),
           railway (JR striped, private ticks, subway, tram, cableway, tunnels, stations)
  - Points: all ~118 official GSI sprite icons (std.png/std.json) + text-only labels
            (places, mountains, stations, roads/IC, water names, facilities, elevation values)

All extended Garmin type codes strictly obey mkgmap's subtype constraint (low byte 0x00..0x1f).
"""

from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass
from typing import Any

from .config import SPRITE_JSON_PATH, STYLE_EVAL_ZOOM
from .style_engine import eval_zoom_number, parse_color


def _validate_garmin_type(code: int) -> int:
    if code >= 0x10000:
        low = code & 0xFF
        if low > 0x1F:
            raise ValueError(f"Invalid Garmin extended type 0x{code:x}: low byte 0x{low:02x} exceeds 0x1f")
    return code


def alloc_extended_ids(start_high_byte: int, count: int) -> list[int]:
    """Allocate `count` valid Garmin extended type IDs starting at (start_high_byte << 8)."""
    out: list[int] = []
    block = start_high_byte
    sub = 0
    for _ in range(count):
        out.append(_validate_garmin_type((block << 8) | sub))
        sub += 1
        if sub > 0x1F:
            sub = 0
            block += 1
    return out


# =============================================================================
# Globally Deterministic Extended Point IDs for Numbered National Route Shields
#   Blocks 0x115..0x12f (27 blocks * 32 subtypes = 864 slots, covers R1..R863).
#   Every .img built anywhere in Japan assigns the EXACT SAME fixed Garmin Type ID
#   to each national route number (e.g. R1 -> 0x11501, R158 -> 0x1191e), AND bakes
#   all 459 existing Japan national routes (1..507, 4-color 2-bit XPM ~215 KB) into
#   the shared FID=7781 TYP so installing multiple .img files simultaneously on
#   Garmin Fenix 8 NEVER drops route shields due to shared-FID TYP selection!
# =============================================================================
ROUTE_SHIELD_START_BLOCK = 0x115
ROUTE_SHIELD_MAX_NUM = 863
_UNASSIGNED_JAPAN_ROUTES: frozenset[int] = frozenset(
    set(range(59, 101)) | {109, 110, 111, 214, 215, 216}
)
ALL_JAPAN_NATIONAL_ROUTES: tuple[int, ...] = tuple(
    n for n in range(1, 508) if n not in _UNASSIGNED_JAPAN_ROUTES
)


def route_num_garmin_type(route_num: int) -> int:
    """Return the globally fixed Garmin Extended Point Type ID for National Route `route_num`."""
    n = int(route_num)
    if not (1 <= n <= ROUTE_SHIELD_MAX_NUM):
        raise ValueError(f"Unsupported national route number {n}: must be 1..{ROUTE_SHIELD_MAX_NUM}")
    block = ROUTE_SHIELD_START_BLOCK + (n // 32)
    sub = n % 32
    return _validate_garmin_type((block << 8) | sub)


def route_num_cls_id(route_num: int) -> str:
    """Return the deterministic `gsi_cls` tag value for National Route `route_num`."""
    return f"rnum_{int(route_num)}"


@dataclass(frozen=True)
class PolygonSpec:
    cls_id: str
    garmin_type: int
    draw_order: int
    resolution: int
    label_ja: str
    day_fg: str
    night_fg: str
    pattern: str = "solid"  # solid | ltrb | cross | dot | minus
    day_bg: str = "none"
    night_bg: str = "none"


@dataclass(frozen=True)
class LineSpec:
    cls_id: str
    garmin_type: int
    resolution: int
    label_ja: str
    day_fg: str
    night_fg: str
    width: int = 2
    border: int = 0
    day_border: str = "#646464"
    night_border: str = "#909090"
    pattern: str = "solid"  # solid | dash | long_dash | dot_dash | two_dot_dash | tunnel | jr_single | jr_double | private_single | private_double | stairs | cliff | powerline | tick_bank | special_rail
    font_style: str = "NoLabel"  # NoLabel | SmallFont | NormalFont | LargeFont
    day_text: str = ""
    night_text: str = ""


@dataclass(frozen=True)
class SpritePointSpec:
    cls_id: str
    garmin_type: int
    sprite_key: str
    resolution: int
    label_ja: str
    font_style: str = "SmallFont"
    day_text: str = "#111111"
    night_text: str = "#E8E8E8"


@dataclass(frozen=True)
class LabelPointSpec:
    cls_id: str
    garmin_type: int
    resolution: int
    label_ja: str
    font_style: str  # SmallFont | NormalFont | LargeFont
    day_text: str
    night_text: str


# =============================================================================
# 1. POLYGON MASTER TABLE (DrawOrder 1..5, Extended 0x10101..0x1010f + 0x4b)
# =============================================================================

POLYGON_SPECS: list[PolygonSpec] = [
    PolygonSpec(
        "bg_land", 0x4B, 1, 18, "背景（陸地）",
        day_fg="#FFFFFF", night_fg="#101216", pattern="solid",
    ),
    PolygonSpec(
        "waterarea", 0x10101, 2, 18, "水域（海・河川・湖沼）",
        day_fg="#BED2FF", night_fg="#183254", pattern="solid",
    ),
    PolygonSpec(
        "waterarea_island", 0x10102, 3, 18, "水域中抜（島・中洲）",
        day_fg="#FFFFFF", night_fg="#101216", pattern="solid",
    ),
    PolygonSpec(
        "landform_wetland_wide", 0x10103, 3, 18, "湿地（広域）",
        day_fg="#99EEC0", night_fg="#1C4A34", pattern="solid",
    ),
    PolygonSpec(
        "landform_wetland", 0x10104, 3, 22, "湿地",
        day_fg="#145AFF", night_fg="#4E8EFF", pattern="minus", day_bg="none", night_bg="none",
    ),
    PolygonSpec(
        "landform_snow", 0x10105, 3, 22, "万年雪",
        day_fg="#145AFF", night_fg="#7FB3FF", pattern="dot", day_bg="none", night_bg="none",
    ),
    PolygonSpec(
        "landform_gravel", 0x10106, 3, 22, "砂礫地",
        day_fg="#C8A03C", night_fg="#A68634", pattern="dot", day_bg="none", night_bg="none",
    ),
    PolygonSpec(
        "wstructure_dam", 0x10107, 4, 22, "ダム（面）",
        day_fg="#C8C8C8", night_fg="#565B64", pattern="solid",
    ),
    PolygonSpec(
        "wstructure_pier", 0x10108, 4, 22, "桟橋（面）",
        day_fg="#F5F5F5", night_fg="#343840", pattern="solid",
    ),
    PolygonSpec(
        "bldg_normal", 0x10109, 5, 24, "普通建物",
        day_fg="#FFE6BE", night_fg="#4A3B28", pattern="solid",
    ),
    PolygonSpec(
        "bldg_solid", 0x1010A, 5, 23, "堅ろう建物",
        day_fg="#FF874B", night_fg="#CC6C38", pattern="ltrb", day_bg="#FFFFFF", night_bg="#2A2019",
    ),
    PolygonSpec(
        "bldg_tall", 0x1010B, 5, 23, "高層建物",
        day_fg="#FF874B", night_fg="#E07C42", pattern="cross", day_bg="#FFFFFF", night_bg="#2A2019",
    ),
    PolygonSpec(
        "bldg_wallless", 0x1010C, 5, 24, "無壁舎",
        day_fg="#FF874B", night_fg="#CC6C38", pattern="ltrb", day_bg="none", night_bg="none",
    ),
    PolygonSpec(
        "structure_area", 0x1010D, 5, 23, "構造物（面・タンク等）",
        day_fg="#FF874B", night_fg="#CC6C38", pattern="ltrb", day_bg="#FFFFFF", night_bg="#2A2019",
    ),
]


# =============================================================================
# 2. LINE MASTER TABLE
#    Draw-order separation for Garmin RGN/Fenix 8 firmware:
#    - Underlay terrain/water/contour/building/structure/boundary lines use
#      Garmin Standard Non-Routable Types (0x18, 0x1b..0x32), which Garmin
#      renders in the base line pass BELOW Extended Types.
#    - Roads (0x10500..0x10604) and Railways (0x10700..0x1070a) use Extended
#      Types so roads/bridges ALWAYS draw cleanly ON TOP of river edges,
#      contours, cliffs, and building outlines!
# =============================================================================

LINE_SPECS: list[LineSpec] = [
    # --- Contours (Native Garmin contour types for clean elevation labels) ---
    # Exact 2:1 visual hierarchy on Fenix 8 AMOLED matching GSI std3.json (1.4px : 0.7px):
    #   contour_major (50m): native LineWidth=1 (2px physical) in deeper ochre #B48424
    #   contour_minor (10m): 32x1 XPM solid_1px (1px physical) in official #C8A03C
    LineSpec(
        "contour_major", 0x22, 20, "等高線（計曲線）",
        day_fg="#B48424", night_fg="#D0A84A", width=1, pattern="solid",
        font_style="SmallFont", day_text="#9E7820", night_text="#D8B860",
    ),
    LineSpec(
        "contour_minor", 0x21, 22, "等高線（主曲線）",
        day_fg="#C8A03C", night_fg="#8C702D", width=1, pattern="solid_1px",
    ),
    LineSpec(
        "contour_aux", 0x20, 24, "等高線（補助曲線）",
        day_fg="#C8A03C", night_fg="#7A6228", width=1, pattern="long_dash",
    ),
    # --- Depth contours (Native Garmin depth contour types 0x23..0x25, matching 2:1 hierarchy) ---
    LineSpec(
        "depth_major", 0x25, 20, "等深線（計曲線）",
        day_fg="#145AFF", night_fg="#5898FF", width=1, pattern="solid",
        font_style="SmallFont", day_text="#145AFF", night_text="#74A8FF",
    ),
    LineSpec(
        "depth_minor", 0x24, 22, "等深線（主曲線）",
        day_fg="#145AFF", night_fg="#3C74D6", width=1, pattern="solid_1px",
    ),
    LineSpec(
        "depth_aux", 0x23, 24, "等深線（補助曲線）",
        day_fg="#145AFF", night_fg="#3C74D6", width=1, pattern="long_dash",
    ),
    # --- Coastline / Lake / River / Searoute (Standard underlay types: ALWAYS below roads!) ---
    LineSpec(
        "water_edge", 0x18, 18, "海岸線・湖池・河川水涯線",
        day_fg="#145AFF", night_fg="#4E8EFF", width=1, pattern="solid",
    ),
    LineSpec(
        "water_bank", 0x26, 22, "堤防等に接する水涯線",
        day_fg="#646464", night_fg="#A0A8B0", width=2, pattern="tick_bank",
    ),
    LineSpec(
        "river_narrow", 0x1F, 22, "細河川・枯れ川",
        day_fg="#145AFF", night_fg="#4E8EFF", width=2, pattern="solid",
    ),
    LineSpec(
        "canal_open", 0x27, 22, "人工水路（空間）",
        day_fg="#646464", night_fg="#9AA6B8", width=2, pattern="solid",
    ),
    LineSpec(
        "canal_underground", 0x28, 23, "人工水路（地下）",
        day_fg="#145AFF", night_fg="#4E8EFF", width=2, pattern="dash",
    ),
    LineSpec(
        "searoute", 0x33, 20, "航路",
        day_fg="#333333", night_fg="#99AACC", width=2, pattern="searoute",
    ),
    # --- Building outlines, Landform lines, Structure lines (Standard non-routable underlay types) ---
    LineSpec(
        "bldg_outline", 0x2A, 24, "建物外周線",
        day_fg="#FF874B", night_fg="#B86438", width=1, pattern="solid",
    ),
    LineSpec(
        "bldg_outline_dash", 0x2B, 24, "無壁舎外周線",
        day_fg="#FF874B", night_fg="#B86438", width=1, pattern="dash",
    ),
    LineSpec(
        "landform_cliff", 0x34, 23, "土崖・岩崖",
        day_fg="#C8A03C", night_fg="#C8A03C", width=1, pattern="solid",
    ),
    LineSpec(
        "structure_line", 0x31, 22, "構造物線（ダム・桟橋・水門等）",
        day_fg="#646464", night_fg="#A0A6B0", width=1, pattern="solid",
    ),
    LineSpec(
        "structure_dash", 0x32, 23, "構造物破線（せき・透過水制等）",
        day_fg="#646464", night_fg="#A0A6B0", width=1, pattern="dash",
    ),
    LineSpec(
        "structure_powerline", 0x29, 22, "送電線",
        day_fg="#646464", night_fg="#9AA0A8", width=3, pattern="powerline",
    ),
    # --- Boundaries (Standard boundary types 0x1c..0x1e) ---
    LineSpec(
        "boundary_pref", 0x1C, 18, "都府県界",
        day_fg="#440080", night_fg="#B47CFF", width=3, pattern="dot_dash",
    ),
    LineSpec(
        "boundary_muni", 0x1D, 20, "市区町村界",
        day_fg="#440080", night_fg="#9E6CE0", width=2, pattern="two_dot_dash",
    ),
    LineSpec(
        "boundary_special", 0x1E, 22, "特定地区界",
        day_fg="#646464", night_fg="#888E96", width=1, pattern="dash",
    ),
    # --- Road & Railway Extended Line Types in STRICT DESCENDING Fenix 8 Z-order ---
    # Empirically verified on Fenix 8 DUT: LOWER extended hex draws LAST (ON TOP),
    # HIGHER extended hex draws FIRST (ON BOTTOM)!
    #   0x10500..0x10502: Upper-deck JCT viaducts (lvOrder >= 2)          [TOP]
    #   0x10503..0x1050e: Bridges & Elevated Viaducts (ft=2703 / lv>=1)   [UPPER]
    #   0x10510..0x10518: Railways & Station Platforms                    [MID-UPPER]
    #   0x10600..0x10614: Ground-level Roads (exp -> nat -> pref -> gen -> minor) [BASE]
    # Note: Elevated bridges (*_br / *_lv2) use pattern="solid_open" (32xH open-ended XPM)
    # so endpoints join Layer 0 roads seamlessly with ZERO L-shaped border cap notches!
    LineSpec(
        "road_exp_wide_lv2", 0x10500, 18, "高速道路・上層高架（広）",
        day_fg="#5AD700", night_fg="#40A800", width=6, border=1,
        day_border="#404040", night_border="#2A5810", pattern="solid_open",
    ),
    LineSpec(
        "road_exp_mid_lv2", 0x10501, 18, "高速道路・上層高架（中）",
        day_fg="#5AD700", night_fg="#40A800", width=4, border=1,
        day_border="#404040", night_border="#2A5810", pattern="solid_open",
    ),
    LineSpec(
        "road_exp_narrow_lv2", 0x10502, 20, "高速道路・上層高架（狭）",
        day_fg="#64C373", night_fg="#3C944A", width=3, border=1,
        day_border="#404040", night_border="#2A5810", pattern="solid_open",
    ),
    # Bridges & Viaducts (ftCode=2703 or lvOrder >= 1) — strictly ABOVE all ground roads (0x106xx)!
    LineSpec(
        "road_exp_wide_br", 0x10503, 18, "高速道路・高架（広）",
        day_fg="#5AD700", night_fg="#40A800", width=6, border=1,
        day_border="#404040", night_border="#2A5810", pattern="solid_open",
    ),
    LineSpec(
        "road_exp_mid_br", 0x10504, 18, "高速道路・高架（中）",
        day_fg="#5AD700", night_fg="#40A800", width=4, border=1,
        day_border="#404040", night_border="#2A5810", pattern="solid_open",
    ),
    LineSpec(
        "road_exp_narrow_br", 0x10505, 20, "高速道路・高架（狭）",
        day_fg="#64C373", night_fg="#3C944A", width=3, border=1,
        day_border="#404040", night_border="#2A5810", pattern="solid_open",
    ),
    LineSpec(
        "road_nat_wide_br", 0x10506, 18, "国道・橋（広）",
        day_fg="#FF7A7A", night_fg="#D65858", width=6, border=1,
        day_border="#444444", night_border="#703838", pattern="solid_open",
    ),
    LineSpec(
        "road_nat_mid_br", 0x10507, 18, "国道・橋（中）",
        day_fg="#FF7A7A", night_fg="#D65858", width=4, border=1,
        day_border="#444444", night_border="#703838", pattern="solid_open",
    ),
    LineSpec(
        "road_nat_narrow_br", 0x10508, 20, "国道・橋（狭）",
        day_fg="#EB7A7A", night_fg="#C25050", width=3, border=1,
        day_border="#444444", night_border="#703838", pattern="solid_open",
    ),
    LineSpec(
        "road_pref_wide_br", 0x10509, 20, "都道府県道・橋（広）",
        day_fg="#FFE800", night_fg="#C9B000", width=5, border=1,
        day_border="#444444", night_border="#786A10", pattern="solid_open",
    ),
    LineSpec(
        "road_pref_mid_br", 0x1050A, 20, "都道府県道・橋（中）",
        day_fg="#FFFF00", night_fg="#C9B000", width=4, border=1,
        day_border="#444444", night_border="#786A10", pattern="solid_open",
    ),
    LineSpec(
        "road_pref_narrow_br", 0x1050B, 22, "都道府県道・橋（狭）",
        day_fg="#FFFF00", night_fg="#B8A000", width=3, border=1,
        day_border="#444444", night_border="#786A10", pattern="solid_open",
    ),
    LineSpec(
        "road_gen_wide_br", 0x1050C, 20, "一般道・橋（広）",
        day_fg="#FFFFFF", night_fg="#666C76", width=5, border=1,
        day_border="#444444", night_border="#B8C0CC", pattern="solid_open",
    ),
    LineSpec(
        "road_gen_mid_br", 0x1050D, 22, "一般道・橋（中）",
        day_fg="#FFFFFF", night_fg="#585E68", width=3, border=1,
        day_border="#444444", night_border="#B0B8C4", pattern="solid_open",
    ),
    LineSpec(
        "road_gen_narrow_br", 0x1050E, 23, "一般道・橋（狭）",
        day_fg="#FFFFFF", night_fg="#4E545E", width=2, border=1,
        day_border="#444444", night_border="#A8B0BC", pattern="solid_open",
    ),
    # --- Railways (0x10510..0x1051a): Above ground roads (0x106xx), below road overpasses (0x10500..0e) ---
    LineSpec(
        "rail_station", 0x10510, 22, "駅ホーム",
        day_fg="#FFFFFF", night_fg="#2A303A", width=2, border=1,
        day_border="#646464", night_border="#98A2B0", pattern="solid_open",
    ),
    LineSpec(
        "rail_jr_double", 0x10511, 18, "鉄道（JR複線・新幹線）",
        day_fg="#646464", night_fg="#FFFFFF", width=5, pattern="jr_double",
        day_border="#FFFFFF", night_border="#181C22",
    ),
    LineSpec(
        "rail_jr_single", 0x10512, 20, "鉄道（JR単線）",
        day_fg="#646464", night_fg="#E0E6F0", width=5, pattern="jr_single",
        day_border="#FFFFFF", night_border="#181C22",
    ),
    LineSpec(
        "rail_private_double", 0x10513, 18, "鉄道（私鉄複線）",
        day_fg="#606060", night_fg="#E4ECF8", width=7, pattern="private_double",
    ),
    LineSpec(
        "rail_private_single", 0x10514, 20, "鉄道（私鉄単線）",
        day_fg="#606060", night_fg="#D0D8E4", width=7, pattern="private_single",
    ),
    LineSpec(
        "rail_special", 0x10515, 20, "特殊鉄道（モノレール・ケーブルカー）",
        day_fg="#555555", night_fg="#C8D0DC", width=5, pattern="special_rail",
    ),
    LineSpec(
        "rail_tram", 0x10516, 22, "路面電車",
        day_fg="#555555", night_fg="#B8C0CC", width=2, pattern="solid",
    ),
    LineSpec(
        "rail_cable", 0x10517, 22, "索道（ロープウェイ等）",
        day_fg="#808080", night_fg="#A8B4C2", width=3, pattern="powerline",
    ),
    LineSpec(
        "rail_siding", 0x10518, 24, "側線",
        day_fg="#646464", night_fg="#9098A4", width=1, pattern="solid",
    ),
    LineSpec(
        "rail_station_ug", 0x10519, 22, "地下駅",
        day_fg="#C8A03C", night_fg="#C8A03C", width=2, pattern="dash",
    ),
    LineSpec(
        "rail_tunnel", 0x1051A, 20, "鉄道（トンネル・地下）",
        day_fg="#C8A03C", night_fg="#D8B458", width=3, pattern="long_dash",
    ),
    # --- Ground-level Roads (0x10600..0x10614): 2-pass Mapbox-style Casing (P27) + Borderless Fill (P28/P29) ---
    # Bordered ground roads emit their gray outer casing into lv0_casing (P27, 0x10700..0x1070e) and their
    # pure inner color fill into lv0 (P28) / lv0_major (P29) with border=0 so flat intersections (T-junctions,
    # + crossings, width/color transitions) open cleanly with ZERO gray closing walls across the roadway!
    # Note: road_exp_narrow (0x10602) remains bordered in lv_base (P26) so ground IC ramps stay below surface roads.
    LineSpec(
        "road_exp_wide", 0x10600, 18, "高速道路（広）",
        day_fg="#5AD700", night_fg="#40A800", width=6, border=0,
        day_border="#505050", night_border="#183800", pattern="solid",
    ),
    LineSpec(
        "road_exp_mid", 0x10601, 18, "高速道路（中）",
        day_fg="#5AD700", night_fg="#40A800", width=4, border=0,
        day_border="#505050", night_border="#183800", pattern="solid",
    ),
    LineSpec(
        "road_exp_narrow", 0x10602, 20, "高速道路（狭・ランプ）",
        day_fg="#64C373", night_fg="#3C944A", width=3, border=1,
        day_border="#505050", night_border="#183800", pattern="solid",
    ),
    LineSpec(
        "road_nat_wide", 0x10604, 18, "国道（広）",
        day_fg="#FF7A7A", night_fg="#D65858", width=6, border=0,
        day_border="#555555", night_border="#482020", pattern="solid",
    ),
    LineSpec(
        "road_nat_mid", 0x10605, 18, "国道（中）",
        day_fg="#FF7A7A", night_fg="#D65858", width=4, border=0,
        day_border="#555555", night_border="#482020", pattern="solid",
    ),
    LineSpec(
        "road_nat_narrow", 0x10606, 20, "国道（狭）",
        day_fg="#EB7A7A", night_fg="#C25050", width=3, border=0,
        day_border="#555555", night_border="#482020", pattern="solid",
    ),
    LineSpec(
        "road_pref_wide", 0x10608, 20, "都道府県道（広）",
        day_fg="#FFE800", night_fg="#C9B000", width=5, border=0,
        day_border="#606060", night_border="#4A4200", pattern="solid",
    ),
    LineSpec(
        "road_pref_mid", 0x10609, 20, "都道府県道（中）",
        day_fg="#FFFF00", night_fg="#C9B000", width=4, border=0,
        day_border="#606060", night_border="#4A4200", pattern="solid",
    ),
    LineSpec(
        "road_pref_narrow", 0x1060A, 22, "都道府県道（狭）",
        day_fg="#FFFF00", night_fg="#B8A000", width=3, border=0,
        day_border="#646464", night_border="#4A4200", pattern="solid",
    ),
    LineSpec(
        "road_gen_wide", 0x1060C, 20, "一般道（広）",
        day_fg="#FFFFFF", night_fg="#666C76", width=5, border=0,
        day_border="#646464", night_border="#9AA2AE", pattern="solid",
    ),
    LineSpec(
        "road_gen_mid", 0x1060D, 22, "一般道（中）",
        day_fg="#FFFFFF", night_fg="#585E68", width=3, border=0,
        day_border="#646464", night_border="#8E96A2", pattern="solid",
    ),
    LineSpec(
        "road_gen_narrow", 0x1060E, 23, "一般道（狭）",
        day_fg="#FFFFFF", night_fg="#4E545E", width=2, border=0,
        day_border="#707070", night_border="#848C98", pattern="solid",
    ),
    LineSpec(
        "road_alley", 0x10610, 24, "細街路（幅員3m未満）",
        day_fg="#9E9E9E", night_fg="#88909C", width=1, pattern="solid",
    ),
    LineSpec(
        "road_stairs", 0x10611, 24, "石段・階段",
        day_fg="#505050", night_fg="#D0D8E0", width=3, pattern="stairs",
    ),
    LineSpec(
        "road_trail", 0x10612, 22, "徒歩道・登山道",
        day_fg="#646464", night_fg="#D8C090", width=2, pattern="trail",
    ),
    LineSpec(
        "road_garden", 0x10613, 24, "庭園路",
        day_fg="#646464", night_fg="#9EA6B0", width=3, pattern="garden",
        day_border="#FFFFFF", night_border="#242933",
    ),
    LineSpec(
        "road_construction", 0x10614, 22, "建設中道路",
        day_fg="#909090", night_fg="#788088", width=2, pattern="long_dash",
    ),
    # --- Underground Road Tunnels (Extended types 0x10615..0x10618, emitted in lv_base priority=27) ---
    # Proven-rendered Extended XPM types placed in lv_base (priority=27) so they render crisply
    # above embankments/terrain while ALWAYS staying strictly UNDER surface roads in lv0 (priority=28)!
    LineSpec(
        "road_exp_tunnel", 0x10615, 20, "高速道路（トンネル）",
        day_fg="#387A40", night_fg="#58B868", width=6, pattern="tunnel",
        day_border="#AEE0B6", night_border="#1F4A26",
    ),
    LineSpec(
        "road_nat_tunnel", 0x10616, 20, "国道（トンネル）",
        day_fg="#8C3838", night_fg="#D87878", width=5, pattern="tunnel",
        day_border="#F5C0C0", night_border="#4E2626",
    ),
    LineSpec(
        "road_pref_tunnel", 0x10617, 22, "都道府県道（トンネル）",
        day_fg="#807010", night_fg="#D8C030", width=4, pattern="tunnel",
        day_border="#F6F0AA", night_border="#4A4212",
    ),
    LineSpec(
        "road_gen_tunnel", 0x10618, 22, "一般道（トンネル）",
        day_fg="#585858", night_fg="#B0B8C2", width=4, pattern="tunnel",
        day_border="#ECECEC", night_border="#363C44",
    ),
    # --- Auxiliary Landform Lines (Extended low-priority slots 0x10619..0x1061c, in lv_base) ---
    LineSpec(
        "landform_rock", 0x10619, 23, "岩・雨裂・凹地・隠顕岩",
        day_fg="#C8A03C", night_fg="#B8943E", width=1, pattern="solid",
    ),
    LineSpec(
        "landform_water_line", 0x1061A, 23, "湖底急斜面・水部凹地",
        day_fg="#2B6BFF", night_fg="#5A96FF", width=1, pattern="solid",
    ),
    LineSpec(
        "landform_waterfall", 0x1061B, 23, "滝（線）",
        day_fg="#646464", night_fg="#B0C4DE", width=2, pattern="dash",
    ),
    LineSpec(
        "landform_water_dash", 0x1061C, 23, "干潟界・枯れ川水涯線",
        day_fg="#145AFF", night_fg="#4E8EFF", width=2, pattern="dash",
    ),
    LineSpec(
        "structure_weir", 0x1061D, 22, "せき（堰堤）",
        day_fg="#646464", night_fg="#A0A6B0", width=3, pattern="weir",
    ),
    LineSpec(
        "road_pref_trail", 0x1061E, 21, "都道府県道・徒歩道（登山道等）",
        day_fg="#646464", night_fg="#D8C860", width=3, pattern="trail_colored",
        day_border="#FFFF00", night_border="#584C00",
    ),
    LineSpec(
        "road_nat_trail", 0x1061F, 21, "国道・徒歩道（階段国道等）",
        day_fg="#646464", night_fg="#E09090", width=3, pattern="trail_colored",
        day_border="#EB8278", night_border="#5A2828",
    ),
    # --- 2-Pass Ground Road Outer Casings (0x10700..0x1070e, emitted in lv0_casing priority=27) ---
    # Exact width = scaled_fill_width + 2*scaled_border_width (border=0), drawn cleanly BELOW P28/P29 fills.
    LineSpec("road_exp_wide_casing", 0x10700, 18, "高速道路・外枠（広）", day_fg="#505050", night_fg="#183800", width=6, border=1, pattern="casing"),
    LineSpec("road_exp_mid_casing", 0x10701, 18, "高速道路・外枠（中）", day_fg="#505050", night_fg="#183800", width=4, border=1, pattern="casing"),
    LineSpec("road_nat_wide_casing", 0x10704, 18, "国道・外枠（広）", day_fg="#555555", night_fg="#482020", width=6, border=1, pattern="casing"),
    LineSpec("road_nat_mid_casing", 0x10705, 18, "国道・外枠（中）", day_fg="#555555", night_fg="#482020", width=4, border=1, pattern="casing"),
    LineSpec("road_nat_narrow_casing", 0x10706, 20, "国道・外枠（狭）", day_fg="#555555", night_fg="#482020", width=3, border=1, pattern="casing"),
    LineSpec("road_pref_wide_casing", 0x10708, 20, "都道府県道・外枠（広）", day_fg="#606060", night_fg="#4A4200", width=5, border=1, pattern="casing"),
    LineSpec("road_pref_mid_casing", 0x10709, 20, "都道府県道・外枠（中）", day_fg="#606060", night_fg="#4A4200", width=4, border=1, pattern="casing"),
    LineSpec("road_pref_narrow_casing", 0x1070A, 22, "都道府県道・外枠（狭）", day_fg="#646464", night_fg="#4A4200", width=3, border=1, pattern="casing"),
    LineSpec("road_gen_wide_casing", 0x1070C, 20, "一般道・外枠（広）", day_fg="#646464", night_fg="#9AA2AE", width=5, border=1, pattern="casing"),
    LineSpec("road_gen_mid_casing", 0x1070D, 22, "一般道・外枠（中）", day_fg="#646464", night_fg="#8E96A2", width=3, border=1, pattern="casing"),
    LineSpec("road_gen_narrow_casing", 0x1070E, 23, "一般道・外枠（狭）", day_fg="#707070", night_fg="#848C98", width=2, border=1, pattern="casing"),
]

# Ground road classes that use 2-pass Casing (P27, 0x107xx) + Borderless Fill (P28/P29, 0x106xx)
CASING_ROAD_CLASSES: frozenset[str] = frozenset({
    "road_exp_wide", "road_exp_mid",
    "road_nat_wide", "road_nat_mid", "road_nat_narrow",
    "road_pref_wide", "road_pref_mid", "road_pref_narrow",
    "road_gen_wide", "road_gen_mid", "road_gen_narrow",
})


# =============================================================================
# 3. LABEL POINT MASTER TABLE (1x1 transparent icon + colored text, 0x11400..)
# =============================================================================

LABEL_SPECS: list[LabelPointSpec] = [
    LabelPointSpec("lbl_city", 0x11400, 18, "市区町村・主要地名", "LargeFont", "#000000", "#FFFFFF"),
    LabelPointSpec("lbl_town", 0x11401, 22, "町丁目・小地名・島", "NormalFont", "#111111", "#E4E8EE"),
    LabelPointSpec("lbl_mountain", 0x11402, 20, "山岳・峠・地形名", "NormalFont", "#000000", "#F5E2B8"),
    LabelPointSpec("lbl_station", 0x11403, 20, "鉄道駅名", "NormalFont", "#007A43", "#5EEBA8"),
    LabelPointSpec("lbl_transport", 0x11404, 21, "路線名・IC・道路・港", "SmallFont", "#007A43", "#5EEBA8"),
    LabelPointSpec("lbl_water", 0x11405, 20, "河川・湖沼・湾・ダム名", "NormalFont", "#145AFF", "#74B4FF"),
    LabelPointSpec("lbl_facility", 0x11406, 23, "施設・寺社・学校・公園名", "SmallFont", "#222222", "#D0D6DE"),
    LabelPointSpec("lbl_elevation", 0x11407, 22, "標高点数値", "SmallFont", "#282828", "#E6CA7A"),
    LabelPointSpec("lbl_depth", 0x11408, 23, "水深数値", "SmallFont", "#145AFF", "#74B4FF"),
    LabelPointSpec("lbl_route_num", 0x11409, 21, "国道・高速番号", "SmallFont", "#007A43", "#7CF2B8"),
]


# =============================================================================
# 4. SPRITE POINT MASTER TABLE (All 117+ official GSI sprites -> 0x11000..0x1131f)
# =============================================================================

# Low-zoom priority sprites (visible earlier at Res 20-22); vegetation/dense symbols at Res 23-24
_HIGH_PRIO_SPRITES = {
    "市役所・東京都の区役所", "町村役場・政令指定都市の区役所", "都道府県所在地-20",
    "灯台", "温泉", "火山-20", "三角点", "電子基準点", "インターチェンジ-20",
    "ジャンクション-20", "サービスエリア-20", "スマートインターチェンジ-20",
    "国道番号", "国道番号-20", "高速道路番号-20", "都市高速道路番号-20",
    "神社", "寺院", "病院", "郵便局", "警察署", "消防署", "城跡", "史跡・名勝・天然記念物",
}
_VEG_SPRITES = {
    "広葉樹林", "広葉樹林-20", "針葉樹林", "竹林", "ハイマツ地", "ヤシ科樹林", "ヤシ科樹林-20",
    "田", "田-20", "畑", "果樹園", "果樹園-20", "桑畑", "茶畑", "その他の樹木畑", "荒地", "湿地", "植生界",
    "砂礫地（領域が不明瞭な場合）-20", "雨裂（下部）-20",
}


def build_sprite_specs(sprite_json_path: pathlib.Path = SPRITE_JSON_PATH) -> list[SpritePointSpec]:
    """Deterministically assign every sprite in std.json to Extended Point IDs 0x11000..0x1131f."""
    sprite_map: dict[str, Any] = json.loads(sprite_json_path.read_text(encoding="utf-8"))
    keys = [k for k in sprite_map.keys() if k != "unknown"]
    ids = alloc_extended_ids(0x110, len(keys))
    specs: list[SpritePointSpec] = []
    for idx, (skey, gid) in enumerate(zip(keys, ids)):
        if skey in _VEG_SPRITES:
            res = 24
            fstyle = "NoLabel"
        elif skey in _HIGH_PRIO_SPRITES:
            res = 21
            fstyle = "SmallFont"
        elif "標高点" in skey or "水準点" in skey or "水深" in skey:
            res = 22
            fstyle = "SmallFont"
        else:
            res = 23
            fstyle = "SmallFont"
        specs.append(
            SpritePointSpec(
                cls_id=f"sym_{idx:03d}",
                garmin_type=gid,
                sprite_key=skey,
                resolution=res,
                label_ja=skey,
                font_style=fstyle,
            )
        )
    return specs


class MasterRegistry:
    """Complete lookup and classification engine for all GSI -> Garmin types."""

    def __init__(self, sprite_json_path: pathlib.Path = SPRITE_JSON_PATH) -> None:
        self.polygons = list(POLYGON_SPECS)
        self.lines = list(LINE_SPECS)
        self.labels = list(LABEL_SPECS)
        self.sprites = build_sprite_specs(sprite_json_path)

        self.poly_by_cls = {p.cls_id: p for p in self.polygons}
        self.line_by_cls = {l.cls_id: l for l in self.lines}
        self.label_by_cls = {l.cls_id: l for l in self.labels}
        self.sprite_by_key = {s.sprite_key: s for s in self.sprites}

        # Sanity check uniqueness of Garmin types within each geometry domain
        for name, items in [("polygon", self.polygons), ("line", self.lines), ("point", self.sprites + self.labels)]:
            seen: dict[int, str] = {}
            for it in items:
                _validate_garmin_type(it.garmin_type)
                if it.garmin_type in seen:
                    raise ValueError(f"Duplicate {name} Garmin type 0x{it.garmin_type:x}: {seen[it.garmin_type]} vs {it.cls_id}")
                seen[it.garmin_type] = it.cls_id

    # ---- Feature Classifiers (GSI source-layer + props + matched std3 rules -> cls_id) ----

    def classify_polygon(self, sl: str, props: dict[str, Any], matched_rules: list[dict[str, Any]]) -> str | None:
        if sl == "waterarea":
            return "waterarea"
        if sl == "wstructurea":
            for r in matched_rules:
                if "桟橋" in r["title"]:
                    return "wstructure_pier"
            return "wstructure_dam"
        if sl == "landforma":
            for r in matched_rules:
                t = r["title"]
                if "湿地" in t:
                    return "landform_wetland"
                if "万年雪" in t:
                    return "landform_snow"
                if "砂礫地" in t:
                    return "landform_gravel"
            return "landform_gravel"
        if sl == "building":
            for r in matched_rules:
                if r["type"] != "fill":
                    continue
                t = r["title"]
                fstyle = r["draw"].get("fill-style", "fill")
                if "無壁舎" in t:
                    return "bldg_wallless"
                if fstyle == "cross" or "高層" in t:
                    return "bldg_tall"
                if fstyle == "ltrb" or "堅ろう" in t:
                    return "bldg_solid"
            return "bldg_normal"
        if sl == "structurea":
            return "structure_area"
        return None

    def classify_line(self, sl: str, props: dict[str, Any], matched_rules: list[dict[str, Any]]) -> str | None:
        if sl == "contour":
            ft = props.get("ftCode")
            # Depth contours: ftCode 7371/7372/7373 or "/等深線/" in title (avoid matching parent "等高線等深線")
            is_depth = any("/等深線/" in r["title"] for r in matched_rules) or (ft in (7371, 7372, 7373))
            is_major = any("計曲線" in r["title"] for r in matched_rules)
            is_aux = any("補助曲線" in r["title"] for r in matched_rules)
            if is_depth:
                return "depth_major" if is_major else ("depth_aux" if is_aux else "depth_minor")
            return "contour_major" if is_major else ("contour_aux" if is_aux else "contour_minor")

        if sl in ("coastline", "lake", "river"):
            for r in matched_rules:
                t = r["title"]
                if "岩等に接する" in t:
                    return None  # Invisible in std3.json (rgba 0,0,0,0)
                if "地下" in t:
                    return "canal_underground"
                if "人工水路" in t:
                    return "canal_open"
                if "堤防" in t:
                    return "water_bank"
                if "枯れ川" in t:
                    return "river_narrow"
            return "water_edge"

        if sl == "searoute":
            return "searoute"

        if sl == "building":
            for r in matched_rules:
                if r["draw"].get("line-dasharray"):
                    return "bldg_outline_dash"
            return "bldg_outline"

        if sl == "landforml":
            for r in matched_rules:
                t = r["title"]
                if "滝" in t:
                    return "landform_waterfall"
                if "干潟界" in t or "枯れ川" in t:
                    return "landform_water_dash"
                if "湖底" in t or "水部凹地" in t:
                    return "landform_water_line"
                if "崖" in t:
                    return "landform_cliff"
            return "landform_rock"

        if sl == "structurel":
            # Classify by official GSI ftCode first so std3.json's unguarded 透過水制
            # rule (missing ftCode filter for orgGILvl=25000) never turns dams/piers/floodgates
            # into single dashed lines!
            ft = props.get("ftCode", 0)
            if ft == 8202:
                return "structure_powerline"
            if ft == 5514:
                return "structure_weir"
            if ft == 5551:
                return "structure_dash"
            for r in matched_rules:
                t = r["title"]
                if "送電線" in t:
                    return "structure_powerline"
                if "せき" in t:
                    return "structure_weir"
            return "structure_line"

        if sl == "boundary":
            for r in matched_rules:
                t = r["title"]
                if "都府県界" in t or "地方界" in t:
                    return "boundary_pref"
                if "市区町村界" in t or "所属界" in t:
                    return "boundary_muni"
            return "boundary_special"

        if sl == "railway":
            sngl_dbl = props.get("snglDbl")
            rail_state = props.get("railState")
            rt_code = str(props.get("rtCode") or "")
            if sngl_dbl == 0:
                return None  # dataspec/attribute.pdf: 0 = 非表示
            titles = " ".join(r["title"] for r in matched_rules)
            if "地下駅" in titles or (sngl_dbl == 4 and rail_state in (2, 3)):
                return "rail_station_ug"
            if "/駅" in titles or sngl_dbl == 4:
                return "rail_station"
            if "トンネル" in titles or rail_state in (2, 3):
                return "rail_tunnel"
            if "索道" in titles or rt_code.startswith("40206"):
                return "rail_cable"
            if "路面" in titles or rt_code.startswith("40204"):
                return "rail_tram"
            if "特殊鉄道" in titles or rt_code.startswith("40217"):
                return "rail_special"
            if "側線" in titles or sngl_dbl == 3:
                return "rail_siding"
            is_double = ("複線" in titles) or (sngl_dbl in (2, "複線"))
            is_jr = ("/JR/" in titles) or rt_code.startswith(("40201", "40216"))
            if is_jr:
                return "rail_jr_double" if is_double else "rail_jr_single"
            return "rail_private_double" if is_double else "rail_private_single"

        if sl == "road":
            return self._classify_road(props, matched_rules)

        return None

    def _classify_road(self, props: dict[str, Any], matched_rules: list[dict[str, Any]]) -> str | None:
        ft = props.get("ftCode", 0)
        rnk = props.get("rnkWidth", 0) or 0
        rd_ctg = props.get("rdCtg")
        motorway = props.get("motorway")
        state = props.get("state")

        # Inspect matched std3 rules for exact visual properties (tunnel/dash/stairs/color/width)
        center_rules = [r for r in matched_rules if r["draw"].get("line-role", "") != "outline"]
        all_titles = " ".join(r["title"] for r in matched_rules)

        # Official GSI road ftCode matrix (verified against std3.json):
        #   2701..2704: Normal carriageways (1=normal, 2=snowshed, 3=bridge/viaduct, 4=tunnel)
        #   2711..2714: Garden paths (庭園路)
        #   2721..2724: Footpaths / trails (徒歩道)
        #   2731..2734: Stone steps / stairs (石段)
        if "建設中" in all_titles or state in (3, "建設中"):
            return "road_construction"
        if "石段" in all_titles or "階段" in all_titles or ft in (2731, 2732, 2733, 2734):
            return "road_stairs"
        if "庭園路" in all_titles or ft in (2711, 2712, 2713, 2714):
            return "road_garden"
        if "徒歩道" in all_titles or ft in (2721, 2722, 2723, 2724):
            if rd_ctg == 0 or "国道" in all_titles:
                return "road_nat_trail"
            if rd_ctg == 1 or "都道府県道" in all_titles:
                return "road_pref_trail"
            return "road_trail"

        is_tunnel = ("トンネル" in all_titles) or (ft == 2704)

        # Determine road class from std3 color / props
        road_class = "gen"
        if motorway == 1 or rd_ctg == 3 or "高速道路" in all_titles:
            road_class = "exp"
        elif rd_ctg == 0 or "国道" in all_titles:
            road_class = "nat"
        elif rd_ctg == 1 or "都道府県道" in all_titles:
            road_class = "pref"
        else:
            # Fallback check via matched center color
            for r in center_rules:
                c = parse_color(r["draw"].get("line-color"))
                if not c:
                    continue
                if c[1] > 180 and c[0] < 130:
                    road_class = "exp"
                    break
                if c[0] > 210 and c[1] < 160 and c[2] < 160:
                    road_class = "nat"
                    break
                if c[0] > 220 and c[1] > 220 and c[2] < 80:
                    road_class = "pref"
                    break

        if is_tunnel:
            return f"road_{road_class}_tunnel"

        # Width tier: check rnkWidth & evaluated std3 center width
        max_w = 0.0
        for r in center_rules:
            w = eval_zoom_number(r["draw"].get("line-width"), STYLE_EVAL_ZOOM, 1.0)
            if w > max_w:
                max_w = w

        lv_order = int(props.get("lvOrder") or 0) if isinstance(props.get("lvOrder"), (int, float)) else 0
        is_bridge = (ft == 2703) or (lv_order >= 1)

        if road_class in ("exp", "nat", "pref"):
            if rnk in (3, 4) or (rnk not in (0, 1, 2, 5) and max_w >= 5.0):
                tier = "wide"
            elif rnk == 2 or (rnk not in (0, 1, 5) and max_w >= 2.5):
                tier = "mid"
            else:
                tier = "narrow"
            if road_class == "exp" and lv_order >= 2:
                return f"road_exp_{tier}_lv2"
            if is_bridge:
                return f"road_{road_class}_{tier}_br"
            return f"road_{road_class}_{tier}"

        # General / municipal road (official GSI rnkWidth: 0/5=<3m, 1=3-5.5m, 2=5.5-13m, 3/4>=13m)
        if rnk in (3, 4) or (rnk not in (0, 1, 2, 5) and max_w >= 4.0):
            return "road_gen_wide_br" if is_bridge else "road_gen_wide"
        if rnk == 2 or (rnk not in (0, 1, 5) and max_w >= 2.5):
            return "road_gen_mid_br" if is_bridge else "road_gen_mid"
        if rnk == 1 or (rnk not in (0, 5) and max_w >= 1.8):
            return "road_gen_narrow_br" if is_bridge else "road_gen_narrow"
        return "road_alley"

    def classify_label(self, props: dict[str, Any], matched_rules: list[dict[str, Any]]) -> str | None:
        # Strictly obey std3.json visibility at STYLE_EVAL_ZOOM (ZL15 -> covers ZL14-16).
        # Prevents ZL17-only labels (e.g. annoCtg=800 "〇〇二丁目") from appearing alongside
        # mutually exclusive ZL14-16 labels (annoCtg=210 "〇〇（二）").
        if not matched_rules:
            return None

        # Official dataspec.pdf (ZL14-16 注記, p.13) annoCtg mapping:
        anno = props.get("annoCtg")
        # 1. Stations (鉄道駅名)
        if anno == 422:
            return "lbl_station"
        # 2. Transport (道路名/道路施設/道路構造物/鉄道路線/鉄道構造物/港湾/港湾施設/空港名)
        if anno in (411, 412, 413, 421, 423, 431, 432, 441):
            return "lbl_transport"
        # 3. Water bodies (湖沼321, 河川322, 沢・滝323, 海・湾・海峡341/344/345, ダム521)
        if anno in (321, 322, 323, 341, 344, 345, 521):
            return "lbl_water"
        # 4. Mountains & Landforms (山名311, 山岳峰312, 丘塚313, 高原湿原331, 岩崖温泉峠332, 山脈山地333)
        if anno in (311, 312, 313, 314, 315, 316, 331, 332, 333, 334):
            return "lbl_mountain"
        # 5. Major administrative names (市区町村110, 飛び地120, 郡130, 都道府県140)
        if anno in (110, 120, 130, 140):
            return "lbl_city"
        # 6. Town / Settlement / Coast / Cape / Island (210, 220, 342, 343, 346, 347, 351, 352, 353)
        if anno in (210, 220, 342, 343, 346, 347, 351, 352, 353):
            return "lbl_town"
        # 7. Remaining active Z15 labels (構造物511, 堰522, 公園534, 学校・寺社・施設6xx等)
        tc = parse_color(matched_rules[0]["draw"].get("text-color"))
        if tc:
            if tc[1] > 70 and tc[0] < 40:
                return "lbl_transport"
            if tc[2] > 140 and tc[0] < 80:
                return "lbl_water"
        return "lbl_facility"
