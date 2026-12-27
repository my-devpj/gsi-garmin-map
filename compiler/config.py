"""Project paths, Garmin Family/Product IDs, and Fenix 8 AMOLED rendering profile."""

from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
ASSETS_DIR = PROJECT_ROOT / "assets"
STD3_PATH = ASSETS_DIR / "styles" / "std3.json"
SPRITE_PNG_PATH = ASSETS_DIR / "sprite" / "std.png"
SPRITE_JSON_PATH = ASSETS_DIR / "sprite" / "std.json"

ZUKAKU_JAPAN_PATH = DATA_DIR / "zukaku_japan.json"
REGIONS_JAPAN_PATH = DATA_DIR / "regions_japan.json"

CACHE_PBF_DIR = PROJECT_ROOT / "cache" / "pbf"
WORK_DIR = PROJECT_ROOT / "work"
OUTPUT_IMG_DIR = PROJECT_ROOT / "output" / "img"
VENDOR_MKGMAP_DIR = PROJECT_ROOT / "vendor" / "mkgmap"

GSI_PBF_URL = "https://cyberjapandata.gsi.go.jp/xyz/experimental_bvmap/{z}/{x}/{y}.pbf"
USER_AGENT = "GSIGarminMap-PoC/0.1 (Garmin Fenix8 Topo Experiment)"

# Garmin mapset identifiers (chosen to avoid collision with TopoActive / Japan DKG Map)
FAMILY_ID = 7781
FAMILY_ID_EN = 7782  # Dedicated FID for English/Romaji edition (coexists with JA on watch)
PREVIEW_FAMILY_ID_BASE = 7800  # p01 -> 7801, p02 -> 7802, ..., pff -> 8055
PRODUCT_ID = 1
FAMILY_NAME = "GSI Standard Map"
SERIES_NAME = "GSI Vector Japan"
CODE_PAGE = 932  # Shift_JIS (CP932): preserves uppercase ＰＡ/ＪＣＴ on Fenix 8!
COPYRIGHT_MSG = "出典:国土地理院(地理院地図Vectorを加工)"

FAMILY_NAME_EN = "GSI Standard Map EN"
SERIES_NAME_EN = "GSI Vector Japan EN"
CODE_PAGE_EN = 1252  # Latin-1 (CP1252): pure ASCII Romaji/English for Non-APAC / Global Garmin!
COPYRIGHT_MSG_EN = "Source: GSI Japan (Vector Map)"
SUPPORTED_LANGS = ("ja", "en")

# Base 8-digit mapname offsets per vertical layer (4,434 unique non-colliding IDs each)
# English edition adds MAPNAME_EN_OFFSET (+5000) so JA & EN of the exact same sheet coexist cleanly.
MAPNAME_EN_OFFSET = 5000
MAPNAME_BASE_BG = 70000001      # lv_base (-1): opaque terrain, water, buildings, contours, tunnels
MAPNAME_BASE_CASING = 75000001  # lv0_casing (5): transparent 2-pass ground road outer casings + alleys
MAPNAME_BASE = 73000001         # lv0 (0): transparent ground local road fills/trails + POIs/labels
MAPNAME_BASE_MAJOR = 74000001   # lv0_major (10): transparent ground arterial road fills & ground railways
MAPNAME_BASE_LV1 = 71000001     # lv1 (1): transparent lvOrder==1 bridge/overpass layer
MAPNAME_BASE_LV2 = 72000001     # lv2 (2): transparent lvOrder>=2 upper-deck JCT layer


def normalize_lang(lang: str | None) -> str:
    val = (lang or "ja").strip().lower()
    if val not in SUPPORTED_LANGS:
        raise ValueError(f"Unsupported lang '{lang}': expected one of {SUPPORTED_LANGS}")
    return val


def get_lang_config(lang: str = "ja") -> dict[str, object]:
    """Return Garmin metadata parameters for 'ja' (CP932) or 'en' (CP1252)."""
    norm = normalize_lang(lang)
    if norm == "en":
        return {
            "lang": "en",
            "family_id": FAMILY_ID_EN,
            "family_name": FAMILY_NAME_EN,
            "series_name": SERIES_NAME_EN,
            "code_page": CODE_PAGE_EN,
            "copyright_msg": COPYRIGHT_MSG_EN,
            "mapname_offset": MAPNAME_EN_OFFSET,
        }
    return {
        "lang": "ja",
        "family_id": FAMILY_ID,
        "family_name": FAMILY_NAME,
        "series_name": SERIES_NAME,
        "code_page": CODE_PAGE,
        "copyright_msg": COPYRIGHT_MSG,
        "mapname_offset": 0,
    }

# Valid Garmin TRE draw-priority range is 0..31 (Garmin preloaded maps are ~24..25)
DRAW_PRIORITY_BASE = 26
DRAW_PRIORITY_CASING = 27
DRAW_PRIORITY_LV0 = 28
DRAW_PRIORITY_MAJOR = 29
DRAW_PRIORITY_LV1 = 30
DRAW_PRIORITY_LV2 = 31

# Source GSI Vector tile zoom (1:25,000 detail is in ZL14)
SOURCE_TILE_ZOOM = 14
STYLE_EVAL_ZOOM = 15

# Garmin zoom levels (Level 0 = Resolution 24 ~2.4m precision, down to Level 3 = Resolution 18)
MKGMAP_LEVELS = "0:24, 1:22, 2:20, 3:18"


@dataclass(frozen=True)
class RenderProfile:
    """Visual tuning profile for target Garmin display."""

    name: str
    # Multiplier for line widths & XPM line thicknesses (Fenix 8 51mm AMOLED = 454x454 high DPI)
    line_scale: float = 1.35
    # Maximum icon pixel dimension for sprite POI icons in TYP (Garmin handles up to 32x32 well)
    icon_max_px: int = 24
    # Minimum icon pixel dimension for small symbols so they stay legible on 454px AMOLED
    icon_min_px: int = 12
    # Scale factor applied to native std.png sprite dimensions before clamping
    icon_scale: float = 0.80
    # Background colors for Day (GSI standard white) and Night (AMOLED dark)
    day_bg_hex: str = "#FFFFFF"
    night_bg_hex: str = "#101216"


FENIX8_AMOLED_PROFILE = RenderProfile(
    name="fenix8_amoled_51mm",
    line_scale=1.35,
    icon_max_px=30,
    icon_min_px=15,
    icon_scale=1.15,
    day_bg_hex="#FFFFFF",
    night_bg_hex="#101216",
)


def find_mkgmap_jar() -> pathlib.Path:
    """Locate mkgmap.jar via MKGMAP_JAR env var or under vendor/mkgmap/."""
    env_jar = os.environ.get("MKGMAP_JAR")
    if env_jar:
        p = pathlib.Path(env_jar).expanduser()
        if p.exists():
            return p
    direct = VENDOR_MKGMAP_DIR / "mkgmap.jar"
    if direct.exists():
        return direct
    for candidate in sorted(VENDOR_MKGMAP_DIR.glob("mkgmap-*/mkgmap.jar"), reverse=True):
        return candidate
    raise FileNotFoundError(
        f"mkgmap.jar not found under {VENDOR_MKGMAP_DIR} (or MKGMAP_JAR env var). "
        "Run `python tools/setup_mkgmap.py` or download from https://www.mkgmap.org.uk/download/."
    )
