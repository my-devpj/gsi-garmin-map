"""End-to-end GSI 1:25,000 Zukaku -> Garmin .img compiler (Single & Multi-Sheet Bundle).

Usage:
  python -m compiler.img_builder 鎌倉
  python -m compiler.img_builder r074_05_03
  python -m compiler.img_builder --bundle r074_05_03 r074_05_01 --out output/img/kamakura_yokosuka.img
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys
import time
from typing import Any, Callable, Iterable

from .config import (
    CODE_PAGE,
    COPYRIGHT_MSG,
    DRAW_PRIORITY_BASE,
    DRAW_PRIORITY_CASING,
    DRAW_PRIORITY_LV0,
    DRAW_PRIORITY_LV1,
    DRAW_PRIORITY_LV2,
    DRAW_PRIORITY_MAJOR,
    FAMILY_ID,
    FAMILY_NAME,
    FENIX8_AMOLED_PROFILE,
    MAPNAME_BASE,
    MAPNAME_BASE_BG,
    MAPNAME_BASE_CASING,
    MAPNAME_BASE_LV1,
    MAPNAME_BASE_LV2,
    MAPNAME_BASE_MAJOR,
    OUTPUT_IMG_DIR,
    PREVIEW_FAMILY_ID_BASE,
    PRODUCT_ID,
    REGIONS_JAPAN_PATH,
    SERIES_NAME,
    SUPPORTED_LANGS,
    WORK_DIR,
    ZUKAKU_JAPAN_PATH,
    RenderProfile,
    find_mkgmap_jar,
    get_lang_config,
)
from .mkgmap_style_gen import generate_mkgmap_style
from .naming import zukaku_img_filename, zukaku_img_stem
from .osm_emitter import emit_zukaku_osm_layers
from .style_engine import get_style_engine
from .typ_generator import generate_typ_txt
from .type_registry import MasterRegistry

_ZUKAKU_CACHE: list[dict[str, Any]] | None = None
_REGIONS_CACHE: list[dict[str, Any]] | None = None
_REGISTRY_CACHE: MasterRegistry | None = None


def load_zukaku_catalog() -> list[dict[str, Any]]:
    global _ZUKAKU_CACHE
    if _ZUKAKU_CACHE is None:
        items: list[dict[str, Any]] = json.loads(ZUKAKU_JAPAN_PATH.read_text(encoding="utf-8"))
        # Assign deterministic non-colliding 8-digit Garmin mapnames (base/lv0/major/lv1/lv2) & Romaji .img filename
        seen_stems: dict[str, int] = {}
        for idx, z in enumerate(items):
            z["garmin_mapname_base"] = str(MAPNAME_BASE_BG + idx)
            z["garmin_mapname_casing"] = str(MAPNAME_BASE_CASING + idx)
            z["garmin_mapname"] = str(MAPNAME_BASE + idx)
            z["garmin_mapname_major"] = str(MAPNAME_BASE_MAJOR + idx)
            z["garmin_mapname_lv1"] = str(MAPNAME_BASE_LV1 + idx)
            z["garmin_mapname_lv2"] = str(MAPNAME_BASE_LV2 + idx)
            stem = zukaku_img_stem(z)
            if stem in seen_stems:
                seen_stems[stem] += 1
                stem = f"{stem}_{seen_stems[stem]}"
            else:
                seen_stems[stem] = 1
            z["img_stem"] = stem
            z["img_filename"] = f"{stem}.img"
        _ZUKAKU_CACHE = items
    return _ZUKAKU_CACHE


def load_region_catalog() -> list[dict[str, Any]]:
    global _REGIONS_CACHE
    if _REGIONS_CACHE is None:
        _REGIONS_CACHE = json.loads(REGIONS_JAPAN_PATH.read_text(encoding="utf-8"))
    return _REGIONS_CACHE


def get_registry() -> MasterRegistry:
    global _REGISTRY_CACHE
    if _REGISTRY_CACHE is None:
        _REGISTRY_CACHE = MasterRegistry()
    return _REGISTRY_CACHE


def _resolve_preview_tag(
    stem: str,
    preview: str | None,
    out_dir: pathlib.Path = OUTPUT_IMG_DIR,
    base_family_id: int = FAMILY_ID,
) -> tuple[str | None, int]:
    """Resolve optional preview tag ('auto' or 'p01'..'pff') -> (tag, family_id)."""
    if not preview:
        return None, base_family_id
    low = preview.strip().lower()
    if low == "auto":
        pat = re.compile(rf"^{re.escape(stem)}_p([0-9a-f]{{2}})\.img$", re.IGNORECASE)
        max_n = 0
        if out_dir.exists():
            for p in out_dir.iterdir():
                m = pat.match(p.name)
                if m:
                    max_n = max(max_n, int(m.group(1), 16))
        nxt = max_n + 1
        if nxt > 0xFF:
            raise ValueError(f"Preview counter overflow (> pff) for {stem}")
        return f"p{nxt:02x}", PREVIEW_FAMILY_ID_BASE + nxt
    m = re.fullmatch(r"p([0-9a-f]{2})", low)
    if not m or int(m.group(1), 16) == 0:
        raise ValueError(f"Invalid preview tag '{preview}': expected 'auto' or 'p01'..'pff'")
    val = int(m.group(1), 16)
    return f"p{val:02x}", PREVIEW_FAMILY_ID_BASE + val


def prepare_shared_mkgmap_assets(
    registry: MasterRegistry,
    profile: RenderProfile = FENIX8_AMOLED_PROFILE,
    family_id: int = FAMILY_ID,
    code_page: int = CODE_PAGE,
    lang: str = "ja",
    route_numbers: Iterable[int] = (),
    asset_dir: pathlib.Path | None = None,
) -> tuple[pathlib.Path, pathlib.Path]:
    """Generate/refresh the 1-to-1 mkgmap style directory and TYP .txt file."""
    base_dir = WORK_DIR if asset_dir is None else asset_dir
    style_dir = generate_mkgmap_style(registry, base_dir / "style", route_numbers=route_numbers)
    # Give EN its own 8-char TYP prefix ("gsi_en__" -> GSI_EN__.TYP) distinct from JA ("gsi_std_" -> GSI_STD_.TYP)
    typ_prefix = "gsi_en__" if lang == "en" else "gsi_std"
    typ_name = (
        f"{typ_prefix}_{profile.name}_fid{family_id}.txt"
        if family_id != FAMILY_ID
        else f"{typ_prefix}_{profile.name}.txt"
    )
    typ_txt = generate_typ_txt(
        registry,
        base_dir / typ_name,
        profile=profile,
        family_id=family_id,
        code_page=code_page,
        lang=lang,
        route_numbers=route_numbers,
    )
    return style_dir, typ_txt


def _run_mkgmap(args: list[str], cwd: pathlib.Path) -> None:
    jar = find_mkgmap_jar()
    cmd = ["java", "-Xmx2048m", "-jar", str(jar)] + args
    res = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(
            f"mkgmap failed (exit {res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )


def _compile_osm_layers_to_subtiles(
    zukaku: dict[str, Any],
    osm_files: dict[int, pathlib.Path],
    job_dir: pathlib.Path,
    style_dir: pathlib.Path,
    family_id: int = FAMILY_ID,
    family_name: str = FAMILY_NAME,
    series_name: str = SERIES_NAME,
    code_page: int = CODE_PAGE,
    copyright_msg: str = COPYRIGHT_MSG,
    mapname_offset: int = 0,
    lang: str = "ja",
    preview_tag: str | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> list[pathlib.Path]:
    """Compile emitted 6-layer OSM XML files into individual Garmin tile .img files."""
    zid = zukaku["id"]
    zname = zukaku["name"]
    img_stem = str(zukaku.get("img_stem") or zukaku_img_stem(zukaku))
    area_name = img_stem if lang == "en" else zname
    lang_sfx = "_en" if lang == "en" else ""
    tag_suffix = f"_{preview_tag}" if preview_tag else ""
    desc_base = f"GSI {img_stem}{lang_sfx}{tag_suffix}"

    def _mn(key: str, default_base: int) -> str:
        return str(int(zukaku.get(key) or default_base) + int(mapname_offset))

    layer_defs = [
        (-1, _mn("garmin_mapname_base", MAPNAME_BASE_BG), DRAW_PRIORITY_BASE, False, f"{desc_base} BG", "地形・建物・トンネル層"),
        (5, _mn("garmin_mapname_casing", MAPNAME_BASE_CASING), DRAW_PRIORITY_CASING, True, f"{desc_base} C0", "地上道路外枠層 (casing)"),
        (0, _mn("garmin_mapname", MAPNAME_BASE), DRAW_PRIORITY_LV0, True, desc_base, "地上一般道・ラベル層"),
        (10, _mn("garmin_mapname_major", MAPNAME_BASE_MAJOR), DRAW_PRIORITY_MAJOR, True, f"{desc_base} M0", "幹線道路・鉄道層"),
        (1, _mn("garmin_mapname_lv1", MAPNAME_BASE_LV1), DRAW_PRIORITY_LV1, True, f"{desc_base} L1", "高架・跨道橋層 (lv1)"),
        (2, _mn("garmin_mapname_lv2", MAPNAME_BASE_LV2), DRAW_PRIORITY_LV2, True, f"{desc_base} L2", "多層JCT上層 (lv2)"),
    ]

    tiles_out = job_dir / "tiles"
    tiles_out.mkdir(parents=True, exist_ok=True)
    built_tile_imgs: list[pathlib.Path] = []
    active_layers = [ld for ld in layer_defs if osm_files.get(ld[0]) and osm_files[ld[0]].exists()]

    for idx_l, (lv, mapname, prio, is_transparent, desc, label_ja) in enumerate(active_layers, start=1):
        osm_path = osm_files[lv]
        if progress_cb:
            progress_cb({
                "stage": "mkgmap_layer",
                "message": f"mkgmap コンパイル中 ({idx_l}/{len(active_layers)}): {label_ja}...",
                "percent": int(48 + 38 * (idx_l - 1) / max(1, len(active_layers))),
            })
        cmd_args = [
            f"--output-dir={tiles_out}",
            f"--style-file={style_dir}",
            f"--code-page={code_page}",
            f"--family-id={family_id}",
            f"--product-id={PRODUCT_ID}",
            f"--family-name={family_name}",
            f"--series-name={series_name}",
            f"--area-name={area_name}",
            f"--description={desc}"[:48],
            f"--copyright-message={copyright_msg}",
            f"--mapname={mapname}",
            f"--draw-priority={prio}",
            "--order-by-decreasing-area",
            "--keep-going",
        ]
        if lv in (5, 0, 10):
            # Merge opposite-oriented ground road segments cleanly across intersections on casing/lv0/lv0_major
            # (all styles here are symmetric; prevents closed border caps at T-junctions).
            # Omit on lv_base (preserves directional XPMs: weir/tick_bank/cliff) and on lv1/lv2
            # (prevents 180-deg folded hairpin caps on MVT tile-buffer bridge duplicates).
            cmd_args.append("--allow-reverse-merge")
        if is_transparent:
            cmd_args.append("--transparent")
        cmd_args.append(str(osm_path))
        _run_mkgmap(cmd_args, cwd=job_dir)

        tile_img = tiles_out / f"{mapname}.img"
        if tile_img.exists() and tile_img.stat().st_size > 0:
            built_tile_imgs.append(tile_img)

    if not built_tile_imgs:
        raise RuntimeError(f"mkgmap produced no tile .img files for {zid}")
    return built_tile_imgs


def build_zukaku_img(
    zukaku: dict[str, Any],
    output_path: pathlib.Path | None = None,
    fetch_missing: bool = True,
    profile: RenderProfile = FENIX8_AMOLED_PROFILE,
    preview: str | None = None,
    lang: str = "ja",
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Build a standalone single-file Garmin .img containing 6 stacked vertical layers."""
    t0 = time.perf_counter()
    if progress_cb:
        progress_cb({"stage": "init", "message": "PBF タイル取得・OSM 変換を準備中...", "percent": 2})
    registry = get_registry()
    engine = get_style_engine()
    lcfg = get_lang_config(lang)
    norm_lang = str(lcfg["lang"])
    base_fid = int(lcfg["family_id"])
    base_fam_name = str(lcfg["family_name"])
    base_ser_name = str(lcfg["series_name"])
    code_page = int(lcfg["code_page"])
    copyright_msg = str(lcfg["copyright_msg"])
    mapname_offset = int(lcfg["mapname_offset"])

    zid = zukaku["id"]
    zname = zukaku["name"]
    mapname = str(int(zukaku.get("garmin_mapname") or MAPNAME_BASE) + mapname_offset)
    img_stem = str(zukaku.get("img_stem") or zukaku_img_stem(zukaku))
    out_stem = f"{img_stem}_en" if norm_lang == "en" else img_stem
    preview_tag, fid = _resolve_preview_tag(out_stem, preview, OUTPUT_IMG_DIR, base_family_id=base_fid)
    fam_name = f"{base_fam_name} {preview_tag}" if preview_tag else base_fam_name
    ser_name = f"{base_ser_name} {preview_tag}" if preview_tag else base_ser_name
    img_filename = f"{out_stem}_{preview_tag}.img" if preview_tag else f"{out_stem}.img"

    job_dir = WORK_DIR / "jobs" / (f"{zid}_en" if norm_lang == "en" else zid)
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
    job_dir.mkdir(parents=True, exist_ok=True)

    osm_stats = emit_zukaku_osm_layers(
        zukaku,
        job_dir,
        registry=registry,
        engine=engine,
        fetch_missing=fetch_missing,
        lang=norm_lang,
        progress_cb=progress_cb,
    )
    osm_files: dict[int, pathlib.Path] = osm_stats.pop("osm_files")
    route_numbers: list[int] = osm_stats.get("route_numbers", [])

    if progress_cb:
        progress_cb({"stage": "assets", "message": f"スタイル・TYP を生成中 (国道番号 {len(route_numbers)}種)...", "percent": 46})
    style_dir, typ_txt = prepare_shared_mkgmap_assets(
        registry,
        profile=profile,
        family_id=fid,
        code_page=code_page,
        lang=norm_lang,
        route_numbers=route_numbers,
        asset_dir=job_dir,
    )

    tile_imgs = _compile_osm_layers_to_subtiles(
        zukaku,
        osm_files,
        job_dir,
        style_dir,
        family_id=fid,
        family_name=fam_name,
        series_name=ser_name,
        code_page=code_page,
        copyright_msg=copyright_msg,
        mapname_offset=mapname_offset,
        lang=norm_lang,
        preview_tag=preview_tag,
        progress_cb=progress_cb,
    )

    if progress_cb:
        progress_cb({"stage": "combine", "message": "6層サブタイル + TYP を単一 .img に統合中...", "percent": 90})

    mkgmap_out = job_dir / "out"
    mkgmap_out.mkdir(parents=True, exist_ok=True)

    # Combine 6 vertical sub-maps + shared TYP into ONE gmapsupp.img
    desc = f"GSI {out_stem}_{preview_tag}" if preview_tag else f"GSI {out_stem}"
    _run_mkgmap(
        [
            f"--output-dir={mkgmap_out}",
            f"--code-page={code_page}",
            f"--family-id={fid}",
            f"--product-id={PRODUCT_ID}",
            f"--family-name={fam_name}",
            f"--series-name={ser_name}",
            f"--description={desc}"[:48],
            "--gmapsupp",
        ]
        + [str(p) for p in tile_imgs]
        + [str(typ_txt)],
        cwd=job_dir,
    )

    gmapsupp = mkgmap_out / "gmapsupp.img"
    if not gmapsupp.exists() or gmapsupp.stat().st_size == 0:
        raise RuntimeError(f"mkgmap did not produce gmapsupp.img for {zid}")

    if output_path is None:
        output_path = OUTPUT_IMG_DIR / img_filename
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = output_path.with_suffix(".img.tmp")
    shutil.copy2(gmapsupp, tmp_dest)
    tmp_dest.replace(output_path)

    elapsed = round(time.perf_counter() - t0, 2)
    if progress_cb:
        progress_cb({"stage": "done", "message": f"完了: {output_path.name} ({elapsed:.1f}秒)", "percent": 100})
    return {
        "id": zid,
        "name": zname,
        "region": zukaku.get("region", ""),
        "lang": norm_lang,
        "img_filename": output_path.name,
        "preview_tag": preview_tag,
        "garmin_mapname": mapname,
        "subtile_count": len(tile_imgs),
        "family_id": fid,
        "code_page": code_page,
        "profile": profile.name,
        "size_bytes": output_path.stat().st_size,
        "output_path": str(output_path),
        "elapsed_sec": elapsed,
        **osm_stats,
    }


def build_bundle_img(
    zukaku_list: list[dict[str, Any]],
    output_path: pathlib.Path,
    bundle_name: str = "GSI Selected Maps",
    fetch_missing: bool = True,
    profile: RenderProfile = FENIX8_AMOLED_PROFILE,
    preview: str | None = None,
    lang: str = "ja",
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Build multiple 1:25,000 zukaku sheets (with 6-layer stack) into ONE combined Garmin .img."""
    if not zukaku_list:
        raise ValueError("zukaku_list must not be empty")

    t0 = time.perf_counter()
    if progress_cb:
        progress_cb({"stage": "init", "message": "結合ビルドのスタイル・TYP を準備中...", "percent": 2})
    registry = get_registry()
    engine = get_style_engine()
    lcfg = get_lang_config(lang)
    norm_lang = str(lcfg["lang"])
    base_fid = int(lcfg["family_id"])
    base_fam_name = str(lcfg["family_name"])
    base_ser_name = str(lcfg["series_name"])
    code_page = int(lcfg["code_page"])
    copyright_msg = str(lcfg["copyright_msg"])
    mapname_offset = int(lcfg["mapname_offset"])

    base_stem = output_path.stem
    preview_tag, fid = _resolve_preview_tag(base_stem, preview, output_path.parent, base_family_id=base_fid)
    if preview_tag:
        output_path = output_path.parent / f"{base_stem}_{preview_tag}.img"
    fam_name = f"{base_fam_name} {preview_tag}" if preview_tag else base_fam_name
    ser_name = f"{base_ser_name} {preview_tag}" if preview_tag else base_ser_name

    job_dir = WORK_DIR / "jobs" / ("_bundle_en" if norm_lang == "en" else "_bundle")
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
    job_dir.mkdir(parents=True, exist_ok=True)
    mkgmap_out = job_dir / "out"
    mkgmap_out.mkdir(parents=True, exist_ok=True)

    # Pass 1: Decode PBF & emit 6-layer OSM XML for every sheet, aggregating used national route numbers
    sheet_jobs: list[tuple[dict[str, Any], pathlib.Path, dict[int, pathlib.Path]]] = []
    all_route_numbers: set[int] = set()
    total_tiles = 0
    total_ways = 0
    total_pois = 0
    n_sheets = len(zukaku_list)
    for idx_s, z in enumerate(zukaku_list, start=1):
        sub_dir = job_dir / z["id"]
        sub_dir.mkdir(parents=True, exist_ok=True)

        def _osm_cb(ev: dict[str, Any], _i: int = idx_s, _zn: str = z["name"]) -> None:
            if not progress_cb:
                return
            local_p = min(44.0, float(ev.get("percent", 0))) / 44.0
            overall_p = int(4 + ((_i - 1) + local_p) / n_sheets * 42)
            progress_cb({
                "stage": ev.get("stage", "tiles"),
                "message": f"[{_i}/{n_sheets} {_zn}] {ev.get('message', '')}",
                "percent": min(46, overall_p),
            })

        stats = emit_zukaku_osm_layers(
            z, sub_dir, registry=registry, engine=engine, fetch_missing=fetch_missing, lang=norm_lang, progress_cb=_osm_cb
        )
        osm_files: dict[int, pathlib.Path] = stats.pop("osm_files")
        all_route_numbers.update(stats.get("route_numbers", []))
        total_tiles += stats["tiles_total"]
        total_ways += stats["ways"]
        total_pois += stats["pois"]
        sheet_jobs.append((z, sub_dir, osm_files))

    if progress_cb:
        progress_cb({
            "stage": "assets",
            "message": f"共通スタイル・TYP を生成中 (国道番号 {len(all_route_numbers)}種)...",
            "percent": 47,
        })
    style_dir, typ_txt = prepare_shared_mkgmap_assets(
        registry,
        profile=profile,
        family_id=fid,
        code_page=code_page,
        lang=norm_lang,
        route_numbers=all_route_numbers,
        asset_dir=job_dir,
    )

    # Pass 2: Compile 6-layer subtiles per sheet using shared style
    all_tile_imgs: list[pathlib.Path] = []
    for idx_s, (z, sub_dir, osm_files) in enumerate(sheet_jobs, start=1):
        def _compile_cb(ev: dict[str, Any], _i: int = idx_s, _zn: str = z["name"]) -> None:
            if not progress_cb:
                return
            local_p = max(0.0, min(1.0, (float(ev.get("percent", 48)) - 48.0) / 40.0))
            overall_p = int(48 + ((_i - 1) + local_p) / n_sheets * 42)
            progress_cb({
                "stage": ev.get("stage", "mkgmap_layer"),
                "message": f"[{_i}/{n_sheets} {_zn}] {ev.get('message', '')}",
                "percent": min(90, overall_p),
            })

        t_imgs = _compile_osm_layers_to_subtiles(
            z,
            osm_files,
            sub_dir,
            style_dir,
            family_id=fid,
            family_name=fam_name,
            series_name=ser_name,
            code_page=code_page,
            copyright_msg=copyright_msg,
            mapname_offset=mapname_offset,
            lang=norm_lang,
            preview_tag=preview_tag,
            progress_cb=_compile_cb,
        )
        all_tile_imgs.extend(t_imgs)

    if progress_cb:
        progress_cb({"stage": "combine", "message": f"全 {n_sheets} 図郭を単一 .img に統合中...", "percent": 92})

    _run_mkgmap(
        [
            f"--output-dir={mkgmap_out}",
            f"--code-page={code_page}",
            f"--family-id={fid}",
            f"--product-id={PRODUCT_ID}",
            f"--family-name={fam_name}",
            f"--series-name={ser_name}",
            f"--description={bundle_name}"[:48],
            "--gmapsupp",
        ]
        + [str(p) for p in all_tile_imgs]
        + [str(typ_txt)],
        cwd=job_dir,
    )

    gmapsupp = mkgmap_out / "gmapsupp.img"
    if not gmapsupp.exists() or gmapsupp.stat().st_size == 0:
        raise RuntimeError("mkgmap did not produce bundled gmapsupp.img")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = output_path.with_suffix(".img.tmp")
    shutil.copy2(gmapsupp, tmp_dest)
    tmp_dest.replace(output_path)

    elapsed = round(time.perf_counter() - t0, 2)
    if progress_cb:
        progress_cb({"stage": "done", "message": f"結合完了: {output_path.name} ({elapsed:.1f}秒)", "percent": 100})

    return {
        "bundle_name": bundle_name,
        "lang": norm_lang,
        "img_filename": output_path.name,
        "preview_tag": preview_tag,
        "family_id": fid,
        "code_page": code_page,
        "sheet_count": len(zukaku_list),
        "subtile_count": len(all_tile_imgs),
        "sheet_ids": [z["id"] for z in zukaku_list],
        "sheet_names": [z["name"] for z in zukaku_list],
        "size_bytes": output_path.stat().st_size,
        "output_path": str(output_path),
        "tiles_total": total_tiles,
        "ways": total_ways,
        "pois": total_pois,
        "route_numbers": sorted(all_route_numbers),
        "elapsed_sec": elapsed,
    }


def _resolve_zukaku(target: str, catalog: list[dict[str, Any]]) -> dict[str, Any]:
    t = target.strip()
    by_id = {z["id"]: z for z in catalog}
    if t in by_id:
        return by_id[t]
    stem_t = t[:-4] if t.lower().endswith(".img") else t
    if stem_t.lower().endswith("_en"):
        stem_t = stem_t[:-3]
    by_stem = {z["img_stem"]: z for z in catalog}
    if stem_t.lower() in by_stem:
        return by_stem[stem_t.lower()]
    # Official GSI index form: e.g. "高山:7-2" or "高山 7-2"
    m_idx = re.fullmatch(r"(.+?)[:\s]+(\d+)-(\d+)", t)
    if m_idx:
        reg_name, go_s, ban_s = m_idx.group(1).strip(), int(m_idx.group(2)), int(m_idx.group(3))
        for z in catalog:
            if z["region"] == reg_name and int(z["go"]) == go_s and int(z["ban"]) == ban_s:
                return z
    matches = [z for z in catalog if z["name"] == t]
    if not matches and t.isascii():
        # Match by Romaji sheet name suffix (e.g. "kamikouchi", "kamakura", "fujisan")
        tl = t.lower()
        matches = [z for z in catalog if z["img_stem"].split("_")[-1] == tl]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        lines = [f"Multiple zukaku match '{target}'. Specify official index (e.g. 高山:7-2) or ID:"]
        for m in matches:
            lines.append(f"  {m['region']}:{m['go']}-{m['ban']}  ({m['id']} / {m['img_stem']})  {m['name']} ({m['kana']})")
        raise SystemExit("\n".join(lines))
    raise SystemExit(f"Unknown zukaku: {target}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile GSI 1:25,000 zukaku sheets to Garmin .img")
    parser.add_argument(
        "targets",
        nargs="+",
        help="Zukaku name, official index, Romaji stem, or catalog ID (e.g. 上高地, 高山:7-2, takayama_07_02_kamikouchi, r061_07_02)",
    )
    parser.add_argument("--bundle", action="store_true", help="Combine all specified sheets into one .img")
    parser.add_argument("--out", type=pathlib.Path, default=None, help="Output .img path")
    parser.add_argument(
        "--preview",
        nargs="?",
        const="auto",
        default=None,
        help="Emit hex preview filename (<stem>_p01.img .. _pff.img) with unique FID; omit value to auto-increment",
    )
    parser.add_argument(
        "--lang",
        choices=list(SUPPORTED_LANGS),
        default="ja",
        help="Map label language: 'ja' (Japanese CP932, FID=7781) or 'en' (English/Romaji CP1252, FID=7782)",
    )
    parser.add_argument("--offline", action="store_true", help="Use cached PBF tiles only")
    parser.add_argument("--fetch-only", action="store_true", help="Only fetch/cache required PBF tiles")
    args = parser.parse_args()

    catalog = load_zukaku_catalog()
    resolved = [_resolve_zukaku(t, catalog) for t in args.targets]

    if args.fetch_only:
        from .config import SOURCE_TILE_ZOOM
        from .mvt_decoder import fetch_tile_cached, latlon_to_tile

        fetched = cached = missing = 0
        for z in resolved:
            tx0, ty0 = latlon_to_tile(float(z["lat_max"]), float(z["lon_min"]), SOURCE_TILE_ZOOM)
            tx1, ty1 = latlon_to_tile(float(z["lat_min"]), float(z["lon_max"]), SOURCE_TILE_ZOOM)
            for tx in range(tx0, tx1 + 1):
                for ty in range(ty0, ty1 + 1):
                    data, was_cached = fetch_tile_cached(SOURCE_TILE_ZOOM, tx, ty, fetch_missing=True)
                    if data is None:
                        missing += 1
                    elif was_cached:
                        cached += 1
                    else:
                        fetched += 1
        print(json.dumps({"fetched": fetched, "cached": cached, "missing": missing}, indent=2))
        return

    if args.bundle or len(resolved) > 1:
        default_bundle = "gsi_bundle_en.img" if args.lang == "en" else "gsi_bundle.img"
        out = args.out or (OUTPUT_IMG_DIR / default_bundle)
        res = build_bundle_img(resolved, out, fetch_missing=not args.offline, preview=args.preview, lang=args.lang)
    else:
        res = build_zukaku_img(resolved[0], args.out, fetch_missing=not args.offline, preview=args.preview, lang=args.lang)

    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
