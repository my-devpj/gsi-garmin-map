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
from compiler.romaji_labels import format_label_en  # noqa: E402
from compiler.typ_generator import generate_typ_txt  # noqa: E402
from compiler.type_registry import (  # noqa: E402
    ALL_JAPAN_NATIONAL_ROUTES,
    MasterRegistry,
    route_num_cls_id,
    route_num_garmin_type,
)


def main() -> None:
    reg = MasterRegistry()
    assert len(reg.polygons) >= 14
    assert len(reg.lines) >= 50
    assert len(reg.sprites) >= 110
    assert len(reg.labels) >= 10

    img = load_png_rgba(SPRITE_PNG_PATH)
    assert img.width == 1024 and img.height == 1024

    assert len(ALL_JAPAN_NATIONAL_ROUTES) == 459
    typ_txt = generate_typ_txt(reg, WORK_DIR / "test_verify.txt", route_numbers=[158])
    assert typ_txt.exists() and typ_txt.stat().st_size > 100_000
    typ_content = typ_txt.read_text(encoding="utf-8")
    # Universal FID=7781 TYP must bake ALL 459 Japan national routes (prevents multi-.img green circles!)
    for sample_rnum in (1, 16, 130, 134, 158, 390, 507):
        assert f"Type=0x{route_num_garmin_type(sample_rnum):x}" in typ_content
        assert f"String1=0x00,国道{sample_rnum}号" in typ_content
    # Regression check: 2:1 contour hierarchy (50m major LineWidth=1 #B48424 vs 10m minor 32x1 XPM #C8A03C)
    assert "Type=0x22\nString1=0x00,等高線（計曲線）" in typ_content
    assert '"# c #B48424"' in typ_content
    assert 'Type=0x21\nString1=0x00,等高線（主曲線）\nUseOrientation=Y\nExtendedLabels=Y\nFontStyle=NoLabel\nXpm="32 1 4 1"' in typ_content

    style_dir = generate_mkgmap_style(reg, WORK_DIR / "test_style", route_numbers=[1, 134, 158])
    for fname in ("version", "info", "options", "polygons", "lines", "points"):
        assert (style_dir / fname).exists()
    pts_content = (style_dir / "points").read_text(encoding="utf-8")
    assert f"gsi_cls={route_num_cls_id(158)}" in pts_content

    # Globally fixed route shield IDs: unique & valid low byte (0x00..0x1f) across all Japan routes 1..507
    r_ids = [route_num_garmin_type(n) for n in range(1, 508)]
    assert len(r_ids) == len(set(r_ids))
    assert all((gid & 0xFF) <= 0x1F and 0x11500 <= gid <= 0x12F1F for gid in r_ids)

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
    for q in ("上高地", "高山:7-2", "takayama_07_02_kamikouchi", "takayama_07_02_kamikouchi_en", "kamikouchi", "r061_07_02"):
        assert _resolve_zukaku(q, cat)["id"] == "r061_07_02"

    # Regression check: English/Romaji label formatter (GSI 2026 official English notation rules, strictly ASCII)
    assert format_label_en("上高地（特）", "かみこうち（とく）", "lbl_facility") == "Kamikochi"
    assert format_label_en("田代橋", "たしろばし", "lbl_transport") == "Tashiro Br."
    assert format_label_en("舞浜大橋", "まいはまおおはし", "lbl_transport") == "Maihama-ohashi Br."
    assert format_label_en("梓川", "あずさがわ", "lbl_water") == "Azusa River"
    assert format_label_en("荒川", "あらかわ", "lbl_water") == "Arakawa River"
    assert format_label_en("田代池", "たしろいけ", "lbl_water") == "Tashiro Pond"
    assert format_label_en("洞爺湖", "とうやこ", "lbl_water", 321) == "Lake Toya"
    assert format_label_en("芦ノ湖", "あしのこ", "lbl_water", 321) == "Lake Ashinoko"
    assert format_label_en("襟裳岬", "えりもみさき", "lbl_water", 343) == "Cape Erimo"
    assert format_label_en("富士山", "ふじさん", "lbl_mountain") == "Mt. Fuji"
    assert format_label_en("霞沢岳", "かすみざわだけ", "lbl_mountain") == "Mt. Kasumizawa"
    assert format_label_en("立山", "たてやま", "lbl_mountain") == "Mt. Tateyama"
    assert format_label_en("月山", "がっさん", "lbl_mountain") == "Mt. Gassan"
    assert format_label_en("八ヶ岳", "やつがたけ", "lbl_mountain") == "Mt. Yatsugatake"
    assert format_label_en("丸山", "まるやま", "lbl_town") == "Maruyama"
    assert format_label_en("観音寺市", "かんおんじし", "lbl_city") == "Kan-onji City"
    assert format_label_en("千代田区", "ちよだく", "lbl_city") == "Chiyoda City"
    assert format_label_en("緑区", "みどりく", "lbl_city") == "Midori Ward"
    assert format_label_en("根津神社", "ねづじんじゃ", "lbl_facility") == "Nezu-jinja Shrine"
    assert format_label_en("清水寺", "きよみずでら", "lbl_facility") == "Kiyomizu-dera Temple"
    assert format_label_en("乃木坂駅", "のぎざかえき", "lbl_station") == "Nogizaka Sta."
    assert format_label_en("有明ＪＣＴ", "ありあけＪＣＴ", "lbl_transport") == "Ariake JCT"
    assert format_label_en("六本木（七）", "ろっぽんぎ７ちょうめ", "lbl_town") == "Roppongi 7"
    assert format_label_en("東京メトロ日比谷線", "とうきょうめとろひびやせん", "lbl_transport") == "Tokyo Metro Hibiya Line"
    assert format_label_en("市民会館", "", "lbl_facility") is None
    en_typ = generate_typ_txt(reg, WORK_DIR / "test_en.txt", family_id=7782, code_page=1252, lang="en")
    en_txt = en_typ.read_text(encoding="utf-8")
    assert "FID=7782" in en_txt and "CodePage=1252" in en_txt and "String1=0x04,Route 158" in en_txt

    # Regression check: GSI road ftCode matrix + ascending ground < bridge < lv2 Z-order
    dummy_exp_rule = [{"title": "標準地図/道路/高速道路/有料/橋・高架", "draw": {"line-role": "", "line-color": "rgba(100,195,115,1)", "line-width": 4}}]
    assert reg.classify_line("road", {"ftCode": 2701, "motorway": 1, "rdCtg": 3, "rnkWidth": 2, "lvOrder": 0}, dummy_exp_rule) == "road_exp_mid"
    assert reg.classify_line("road", {"ftCode": 2703, "motorway": 1, "rdCtg": 3, "rnkWidth": 2, "lvOrder": 1}, dummy_exp_rule) == "road_exp_mid_br"
    assert reg.classify_line("road", {"ftCode": 2703, "motorway": 1, "rdCtg": 3, "rnkWidth": 2, "lvOrder": 2}, dummy_exp_rule) == "road_exp_mid_lv2"
    assert reg.classify_line("road", {"ftCode": 2704, "motorway": 1, "rdCtg": 3, "rnkWidth": 2}, [{"title": "標準地図/道路/高速道路/有料/トンネル", "draw": {"line-role": ""}}]) == "road_exp_tunnel"
    assert reg.classify_line("road", {"ftCode": 2721}, [{"title": "標準地図/道路/徒歩道", "draw": {"line-role": ""}}]) == "road_trail"
    assert reg.classify_line("road", {"ftCode": 2721, "rdCtg": 1}, [{"title": "標準地図/道路/都道府県道/徒歩道", "draw": {"line-role": ""}}]) == "road_pref_trail"
    assert reg.classify_line("road", {"ftCode": 2721, "rdCtg": 0}, [{"title": "標準地図/道路/国道/徒歩道", "draw": {"line-role": ""}}]) == "road_nat_trail"
    assert reg.classify_line("road", {"ftCode": 2711}, [{"title": "標準地図/道路/庭園路", "draw": {"line-role": ""}}]) == "road_garden"
    assert reg.classify_line("road", {"ftCode": 2731}, [{"title": "標準地図/道路/石段", "draw": {"line-role": ""}}]) == "road_stairs"
    # Official GSI rnkWidth: 0 and 5 are BOTH <3m narrow alleys (never promoted to wide/narrow double-line!)
    dummy_alley_rule = [{"title": "標準地図/道路/市区町村道/3m未満", "draw": {"line-role": "", "line-width": 1.5}}]
    assert reg.classify_line("road", {"ftCode": 2701, "rdCtg": 2, "rnkWidth": 0, "lvOrder": 0}, dummy_alley_rule) == "road_alley"
    assert reg.classify_line("road", {"ftCode": 2701, "rdCtg": 2, "rnkWidth": 5, "lvOrder": 0}, dummy_alley_rule) == "road_alley"
    assert reg.classify_line("road", {"ftCode": 2701, "rdCtg": 2, "rnkWidth": 1, "lvOrder": 0}, dummy_alley_rule) == "road_gen_narrow"
    assert reg.classify_line("road", {"ftCode": 2701, "rdCtg": 2, "rnkWidth": 2, "lvOrder": 0}, dummy_alley_rule) == "road_gen_mid"
    assert reg.classify_line("road", {"ftCode": 2701, "rdCtg": 2, "rnkWidth": 3, "lvOrder": 0}, dummy_alley_rule) == "road_gen_wide"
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
    # Regression check: structurel ftCode classification (immune to std3.json's unguarded 透過水制 rule)
    dummy_groin = [{"title": "標準地図/構造物/透過水制", "draw": {"line-dasharray": [2, 2]}}]
    assert reg.classify_line("structurel", {"ftCode": 5514, "orgGILvl": "25000"}, dummy_groin) == "structure_weir"
    assert reg.classify_line("structurel", {"ftCode": 5515, "orgGILvl": "25000"}, dummy_groin) == "structure_line"
    assert reg.classify_line("structurel", {"ftCode": 5501, "orgGILvl": "25000"}, dummy_groin) == "structure_line"
    assert reg.classify_line("structurel", {"ftCode": 5511, "orgGILvl": "25000"}, dummy_groin) == "structure_line"
    assert reg.classify_line("structurel", {"ftCode": 5551, "orgGILvl": "25000"}, dummy_groin) == "structure_dash"
    assert reg.classify_line("structurel", {"ftCode": 8202, "orgGILvl": "25000"}, dummy_groin) == "structure_powerline"

    print(
        f"OK: {len(reg.polygons)} polygons, {len(reg.lines)} lines, {len(reg.sprites)} sprites, "
        f"{len(reg.labels)} labels, {len(names)} unique Romaji filenames, jar={jar_label}"
    )
    for sample in ("上高地", "穂高岳", "鎌倉", "八王子", "富士山", "札幌", "那覇"):
        if sample in by_name:
            print(f"  {sample} -> {by_name[sample]}")


if __name__ == "__main__":
    main()
