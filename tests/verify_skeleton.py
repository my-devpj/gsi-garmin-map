"""Quick verification tests for the gsi-garmin-map compiler skeleton."""

from __future__ import annotations

import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from compiler.config import SPRITE_PNG_PATH, WORK_DIR, find_mkgmap_jar  # noqa: E402
from compiler.img_builder import _resolve_zukaku, load_zukaku_catalog  # noqa: E402
from compiler.mkgmap_style_gen import generate_mkgmap_style  # noqa: E402
from compiler.png_reader import load_png_rgba  # noqa: E402
from compiler.typ_generator import generate_typ_txt  # noqa: E402
from compiler.type_registry import MasterRegistry  # noqa: E402


def main() -> None:
    reg = MasterRegistry()
    assert len(reg.polygons) >= 14
    assert len(reg.lines) >= 50
    assert len(reg.sprites) >= 110
    assert len(reg.labels) >= 10

    img = load_png_rgba(SPRITE_PNG_PATH)
    assert img.width == 1024 and img.height == 1024

    typ_txt = generate_typ_txt(reg, WORK_DIR / "test_verify.txt")
    assert typ_txt.exists() and typ_txt.stat().st_size > 100_000

    style_dir = generate_mkgmap_style(reg, WORK_DIR / "test_style")
    for fname in ("version", "info", "options", "polygons", "lines", "points"):
        assert (style_dir / fname).exists()

    jar_label = "skipped (CI)"
    if os.environ.get("SKIP_MKGMAP_CHECK") != "1":
        jar = find_mkgmap_jar()
        assert jar.exists()
        jar_label = jar.name

    cat = load_zukaku_catalog()
    names = [z["img_filename"] for z in cat]
    assert len(names) == len(set(names)), "Duplicate img_filename detected"
    assert all(n.isascii() and n.endswith(".img") for n in names), "Non-ASCII img_filename detected"
    by_name = {z["name"]: z["img_filename"] for z in cat}
    assert by_name["上高地"] == "takayama_07_02_kamikouchi.img", by_name["上高地"]
    assert by_name["穂高岳"] == "takayama_07_01_hotakadake.img", by_name["穂高岳"]
    assert by_name["鎌倉"] == "yokosuka_05_03_kamakura.img", by_name["鎌倉"]
    for q in ("上高地", "高山:7-2", "takayama_07_02_kamikouchi", "r061_07_02"):
        assert _resolve_zukaku(q, cat)["id"] == "r061_07_02"

    # Regression check: GSI road ftCode matrix + ascending ground < bridge < lv2 Z-order
    dummy_exp_rule = [{"title": "標準地図/道路/高速道路/有料/橋・高架", "draw": {"line-role": "", "line-color": "rgba(100,195,115,1)", "line-width": 4}}]
    assert reg.classify_line("road", {"ftCode": 2701, "motorway": 1, "rdCtg": 3, "rnkWidth": 2, "lvOrder": 0}, dummy_exp_rule) == "road_exp_mid"
    assert reg.classify_line("road", {"ftCode": 2703, "motorway": 1, "rdCtg": 3, "rnkWidth": 2, "lvOrder": 1}, dummy_exp_rule) == "road_exp_mid_br"
    assert reg.classify_line("road", {"ftCode": 2703, "motorway": 1, "rdCtg": 3, "rnkWidth": 2, "lvOrder": 2}, dummy_exp_rule) == "road_exp_mid_lv2"
    assert reg.classify_line("road", {"ftCode": 2704, "motorway": 1, "rdCtg": 3, "rnkWidth": 2}, [{"title": "標準地図/道路/高速道路/有料/トンネル", "draw": {"line-role": ""}}]) == "road_exp_tunnel"
    assert reg.classify_line("road", {"ftCode": 2721}, [{"title": "標準地図/道路/徒歩道", "draw": {"line-role": ""}}]) == "road_trail"
    assert reg.classify_line("road", {"ftCode": 2711}, [{"title": "標準地図/道路/庭園路", "draw": {"line-role": ""}}]) == "road_garden"
    assert reg.classify_line("road", {"ftCode": 2731}, [{"title": "標準地図/道路/石段", "draw": {"line-role": ""}}]) == "road_stairs"
    # Fenix 8 draws extended lines in DESCENDING hex order: lower hex = ON TOP!
    assert (
        reg.line_by_cls["road_exp_wide_lv2"].garmin_type
        < reg.line_by_cls["road_exp_wide_br"].garmin_type
        < reg.line_by_cls["road_gen_mid_br"].garmin_type
        < reg.line_by_cls["road_exp_wide"].garmin_type
        < reg.line_by_cls["road_gen_narrow"].garmin_type
    )
    assert reg.classify_label({"annoCtg": 800, "knj": "〇〇二丁目"}, []) is None
    dummy_lbl = [{"draw": {"text-color": "rgba(0,0,0,1)"}}]
    assert reg.classify_label({"annoCtg": 311, "knj": "高尾山"}, dummy_lbl) == "lbl_mountain"
    assert reg.classify_label({"annoCtg": 322, "knj": "鶴見川"}, dummy_lbl) == "lbl_water"
    assert reg.classify_label({"annoCtg": 521, "knj": "宮ヶ瀬ダム"}, dummy_lbl) == "lbl_water"
    assert reg.classify_label({"annoCtg": 511, "knj": "電波塔"}, dummy_lbl) == "lbl_facility"
    assert reg.classify_line("railway", {"snglDbl": 0}, []) is None

    print(
        f"OK: {len(reg.polygons)} polygons, {len(reg.lines)} lines, {len(reg.sprites)} sprites, "
        f"{len(reg.labels)} labels, {len(names)} unique Romaji filenames, jar={jar_label}"
    )
    for sample in ("上高地", "穂高岳", "鎌倉", "八王子", "富士山", "札幌", "那覇"):
        if sample in by_name:
            print(f"  {sample} -> {by_name[sample]}")


if __name__ == "__main__":
    main()
