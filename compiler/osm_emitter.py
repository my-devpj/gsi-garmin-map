"""GSI Vector PBF -> Normalized Intermediate OSM XML Emitter for mkgmap.

Handles ALL 17+ GSI Vector source-layers for a given 1:25,000 zukaku bounding box:
  - Proper MVT outer/inner ring classification -> OSM multipolygon relations for polygons with holes
  - Accurate zukaku 4-corner <bounds> so adjacent zukaku .img tiles stitch cleanly on Garmin
  - Elevation attributes (alti) attached to contour lines and elevation points
  - Spatial deduplication of symbols and labels across MVT tile seams
"""

from __future__ import annotations

import math
import pathlib
from typing import Any, Callable
from xml.sax.saxutils import escape

from .config import SOURCE_TILE_ZOOM
from .mvt_decoder import (
    GEOM_TYPE_NAMES,
    decode_mvt,
    fetch_tile_cached,
    latlon_to_tile,
    ring_signed_area_px,
    tile_px_to_latlon,
)
from .romaji_labels import format_label_en
from .style_engine import IndexedStyleEngine, get_style_engine
from .type_registry import CASING_ROAD_CLASSES, ROUTE_SHIELD_MAX_NUM, MasterRegistry, route_num_cls_id

POLYGON_LAYERS = {"waterarea", "wstructurea", "landforma", "building", "structurea"}
LINE_LAYERS = {
    "contour", "coastline", "lake", "river", "searoute",
    "building", "landforml", "structurel", "boundary", "road", "railway",
}


def _xml_attr(val: str) -> str:
    return escape(val, {'"': "&quot;", "'": "&apos;"})


def _bbox_intersects(
    pts: list[tuple[float, float]],
    lat_min: float,
    lon_min: float,
    lat_max: float,
    lon_max: float,
    pad: float = 0.002,
) -> bool:
    p_min_lat = min(p[0] for p in pts)
    p_max_lat = max(p[0] for p in pts)
    p_min_lon = min(p[1] for p in pts)
    p_max_lon = max(p[1] for p in pts)
    return not (
        p_max_lat < lat_min - pad
        or p_min_lat > lat_max + pad
        or p_max_lon < lon_min - pad
        or p_min_lon > lon_max + pad
    )


def _group_mvt_polygon_rings(
    parts: list[list[tuple[int, int]]],
) -> list[tuple[list[tuple[int, int]], list[list[tuple[int, int]]]]]:
    """Group MVT polygon rings into [(outer_ring, [hole_ring, ...]), ...].

    Per MVT v2 spec, exterior rings have positive signed area (CW in Y-down tile coords)
    and interior hole rings immediately follow their parent exterior ring with negative area.
    """
    polygons: list[tuple[list[tuple[int, int]], list[list[tuple[int, int]]]]] = []
    current_outer: list[tuple[int, int]] | None = None
    current_holes: list[list[tuple[int, int]]] = []

    for ring in parts:
        if len(ring) < 3:
            continue
        area = ring_signed_area_px(ring)
        if abs(area) < 1.0:
            continue
        if area > 0:
            if current_outer is not None:
                polygons.append((current_outer, current_holes))
            current_outer = ring
            current_holes = []
        else:
            if current_outer is not None:
                current_holes.append(ring)
            else:
                # Fallback if winding was inverted on a standalone polygon
                polygons.append((list(reversed(ring)), []))

    if current_outer is not None:
        polygons.append((current_outer, current_holes))
    return polygons


def _write_osm_xml(
    osm_path: pathlib.Path,
    lat_min: float,
    lon_min: float,
    lat_max: float,
    lon_max: float,
    node_list: list[tuple[int, float, float]],
    poi_nodes: list[tuple[int, float, float, list[tuple[str, str]]]],
    ways: list[tuple[int, int, list[int], list[tuple[str, str]]]],
    relations: list[tuple[int, list[tuple[str, int, str]], list[tuple[str, str]]]],
) -> int:
    """Write a self-contained OSM XML file containing only nodes referenced by `ways` + `poi_nodes`."""
    used_nids: set[int] = set()
    for _zrank, _wid, nd_ids, _tags in ways:
        used_nids.update(nd_ids)

    osm_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_osm = osm_path.with_suffix(".osm.tmp")
    with tmp_osm.open("w", encoding="utf-8", newline="\n") as fp:
        fp.write('<?xml version="1.0" encoding="UTF-8"?>\n')
        fp.write('<osm version="0.6" generator="gsi-garmin-map">\n')
        fp.write(
            f'  <bounds minlat="{lat_min:.7f}" minlon="{lon_min:.7f}" '
            f'maxlat="{lat_max:.7f}" maxlon="{lon_max:.7f}"/>\n'
        )
        for nid, lat, lon in node_list:
            if nid in used_nids:
                fp.write(f'  <node id="{nid}" visible="true" lat="{lat:.7f}" lon="{lon:.7f}"/>\n')
        for nid, lat, lon, tags in poi_nodes:
            fp.write(f'  <node id="{nid}" visible="true" lat="{lat:.7f}" lon="{lon:.7f}">\n')
            for k, v in tags:
                fp.write(f'    <tag k="{_xml_attr(k)}" v="{_xml_attr(v)}"/>\n')
            fp.write("  </node>\n")
        sorted_ways = sorted(ways, key=lambda w: (w[0], w[1]))
        for _zrank, wid, nd_ids, tags in sorted_ways:
            fp.write(f'  <way id="{wid}" visible="true">\n')
            for nid in nd_ids:
                fp.write(f'    <nd ref="{nid}"/>\n')
            for k, v in tags:
                fp.write(f'    <tag k="{_xml_attr(k)}" v="{_xml_attr(v)}"/>\n')
            fp.write("  </way>\n")
        for rid, members, tags in relations:
            fp.write(f'  <relation id="{rid}" visible="true">\n')
            for mtype, ref, role in members:
                fp.write(f'    <member type="{mtype}" ref="{ref}" role="{role}"/>\n')
            for k, v in tags:
                fp.write(f'    <tag k="{_xml_attr(k)}" v="{_xml_attr(v)}"/>\n')
            fp.write("  </relation>\n")
        fp.write("</osm>\n")

    tmp_osm.replace(osm_path)
    return osm_path.stat().st_size


def emit_zukaku_osm_layers(
    zukaku: dict[str, Any],
    output_dir: pathlib.Path,
    registry: MasterRegistry,
    engine: IndexedStyleEngine | None = None,
    fetch_missing: bool = True,
    lang: str = "ja",
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Decode GSI ZL14 PBF tiles once and split into 5 physical elevation/hierarchy layers:

      - lv_base (-1): opaque base map (polygons, contours, rivers, buildings, cliffs, boundaries, tunnels)
      - lv0 (0): transparent overlay for ground local roads/trails (lvOrder<=0) + POIs/labels
      - lv0_major (10): transparent overlay for ground arterial roads (pref/nat/exp) & ground railways
      - lv1 (1): transparent overlay for lvOrder==1 bridges/overpasses (roads & railways)
      - lv2 (2): transparent overlay for lvOrder>=2 upper-deck JCT viaducts (roads & railways)

    Combining these 5 layers with increasing Garmin TRE draw-priority (27 < 28 < 29 < 30 < 31) inside
    ONE single .img guarantees physically accurate tunnels, flat arterial junctions, and 3D overpasses.
    """
    if engine is None:
        engine = get_style_engine()

    zid = zukaku["id"]
    lat_min = float(zukaku["lat_min"])
    lat_max = float(zukaku["lat_max"])
    lon_min = float(zukaku["lon_min"])
    lon_max = float(zukaku["lon_max"])

    tx0, ty0 = latlon_to_tile(lat_max, lon_min, SOURCE_TILE_ZOOM)
    tx1, ty1 = latlon_to_tile(lat_min, lon_max, SOURCE_TILE_ZOOM)
    tile_coords = [(tx, ty) for tx in range(tx0, tx1 + 1) for ty in range(ty0, ty1 + 1)]

    # Node deduplication table (quantized 1e-6 deg ~ 11 cm) -> node_id
    node_coord_to_id: dict[tuple[int, int], int] = {}
    node_id_to_latlon: dict[int, tuple[float, float]] = {}
    node_list: list[tuple[int, float, float]] = []
    poi_nodes: list[tuple[int, float, float, list[tuple[str, str]]]] = []
    ways_by_lv: dict[int, list[tuple[int, int, list[int], list[tuple[str, str]]]]] = {-1: [], 0: [], 10: [], 1: [], 2: []}
    relations: list[tuple[int, list[tuple[str, int, str]], list[tuple[str, str]]]] = []

    next_node_id = 1
    next_way_id = 1
    next_rel_id = 1

    def _way_z_rank(tags: list[tuple[str, str]], lv_order: int = 0) -> int:
        cls = ""
        for k, v in tags:
            if k == "gsi_cls":
                cls = v
                break
        if not cls:
            return 0  # multipolygon member ring
        if cls.startswith(("waterarea", "landform_", "wstructure_", "bldg_", "structure_area")) and not cls.startswith("bldg_outline"):
            return 10
        if cls.startswith(("contour_", "depth_")):
            return 20
        if cls in ("water_edge", "water_bank", "river_narrow", "canal_open", "canal_underground", "searoute"):
            return 30
        if cls.startswith(("bldg_outline", "landform_", "structure_")):
            return 40
        if cls.startswith("boundary_"):
            return 50
        if cls.startswith("road_"):
            base = 60
            if cls.startswith("road_gen_"):
                base = 64
            elif cls.startswith("road_pref_"):
                base = 68
            elif cls.startswith("road_nat_"):
                base = 72
            elif cls.startswith("road_exp_"):
                base = 76
            return base + max(0, min(4, lv_order)) * 10
        if cls.startswith("rail_"):
            base = 82 if cls != "rail_station" else 95
            return base + max(0, min(4, lv_order)) * 10
        return 55

    def get_shared_node(lat: float, lon: float) -> int:
        nonlocal next_node_id
        qkey = (int(round(lat * 1_000_000)), int(round(lon * 1_000_000)))
        nid = node_coord_to_id.get(qkey)
        if nid is None:
            nid = next_node_id
            next_node_id += 1
            qlat = qkey[0] / 1_000_000.0
            qlon = qkey[1] / 1_000_000.0
            node_coord_to_id[qkey] = nid
            node_id_to_latlon[nid] = (qlat, qlon)
            node_list.append((nid, qlat, qlon))
        return nid

    def add_poi_node(lat: float, lon: float, tags: list[tuple[str, str]]) -> int:
        nonlocal next_node_id
        nid = next_node_id
        next_node_id += 1
        poi_nodes.append((nid, lat, lon, tags))
        return nid

    def add_way(
        pts: list[tuple[float, float]],
        closed: bool,
        tags: list[tuple[str, str]],
        lv_order: int = 0,
        layer_bucket: int = 0,
    ) -> int | None:
        nonlocal next_way_id
        nd_ids: list[int] = []
        for lat, lon in pts:
            nid = get_shared_node(lat, lon)
            if not nd_ids or nd_ids[-1] != nid:
                nd_ids.append(nid)
        if closed:
            if len(nd_ids) < 3:
                return None
            if nd_ids[0] != nd_ids[-1]:
                nd_ids.append(nd_ids[0])
        else:
            if len(nd_ids) < 2:
                return None
        wid = next_way_id
        next_way_id += 1
        if layer_bucket == 10:
            bucket = 10
        else:
            bucket = -1 if layer_bucket < 0 else (0 if layer_bucket == 0 else (1 if layer_bucket == 1 else 2))
        ways_by_lv[bucket].append((_way_z_rank(tags, lv_order), wid, nd_ids, tags))
        return wid

    tiles_cached = 0
    tiles_fetched = 0
    layer_counts: dict[str, int] = {}

    # Dedup sets for point features across tile seams:
    # - Dense landformp / symbol sprites (e.g. 砂礫地 ftCode=7601 spaced 5-15m apart):
    #   use ~2.2m grid (lat/lon * 50000) to eliminate MVT tile-buffer duplicates (<0.5m)
    #   without thinning legitimate closely spaced gravel/scree/vegetation dots!
    # - Route shields (transp) keep ~28m grid (* 4000); text labels keep ~150m grid.
    seen_sprites: set[tuple[str, int, int]] = set()
    seen_labels: set[tuple[str, str, int, int]] = set()
    used_route_numbers: set[int] = set()

    total_tiles = len(tile_coords)
    for idx_t, (tx, ty) in enumerate(tile_coords, start=1):
        if progress_cb and (idx_t == 1 or idx_t == total_tiles or idx_t % 4 == 0):
            progress_cb({
                "stage": "tiles",
                "message": f"PBF タイル取得・デコード中 ({idx_t}/{total_tiles})...",
                "percent": int(5 + 35 * idx_t / max(1, total_tiles)),
                "tiles_done": idx_t,
                "tiles_total": total_tiles,
            })
        raw_pbf, was_cached = fetch_tile_cached(SOURCE_TILE_ZOOM, tx, ty, fetch_missing=fetch_missing)
        if not raw_pbf:
            continue
        if was_cached:
            tiles_cached += 1
        else:
            tiles_fetched += 1

        layers = decode_mvt(raw_pbf)
        for layer in layers:
            lname = layer["name"]
            extent = layer["extent"]

            # --- 1. POLYGONS (always Layer 0) ---
            if lname in POLYGON_LAYERS:
                for feat in layer["features"]:
                    if feat["type"] != 3 or not feat["parts"]:
                        continue
                    props = feat["props"]
                    matched = engine.match(lname, "fill", props, "Polygon")
                    if not matched:
                        continue
                    cls_id = registry.classify_polygon(lname, props, matched)
                    if not cls_id:
                        continue

                    grouped = _group_mvt_polygon_rings(feat["parts"])
                    for outer_px, holes_px in grouped:
                        outer_ll = [tile_px_to_latlon(tx, ty, px, py, extent, SOURCE_TILE_ZOOM) for px, py in outer_px]
                        if not _bbox_intersects(outer_ll, lat_min, lon_min, lat_max, lon_max):
                            continue

                        if not holes_px:
                            wid = add_way(outer_ll, True, [("gsi_cls", cls_id)], layer_bucket=-1)
                            if wid is not None:
                                layer_counts[f"poly:{lname}"] = layer_counts.get(f"poly:{lname}", 0) + 1
                        else:
                            outer_wid = add_way(outer_ll, True, [], layer_bucket=-1)
                            if outer_wid is None:
                                continue
                            members: list[tuple[str, int, str]] = [("way", outer_wid, "outer")]
                            for h_px in holes_px:
                                h_ll = [tile_px_to_latlon(tx, ty, px, py, extent, SOURCE_TILE_ZOOM) for px, py in h_px]
                                h_wid = add_way(h_ll, True, [], layer_bucket=-1)
                                if h_wid is not None:
                                    members.append(("way", h_wid, "inner"))
                            rid = next_rel_id
                            next_rel_id += 1
                            relations.append((rid, members, [("type", "multipolygon"), ("gsi_cls", cls_id)]))
                            layer_counts[f"mpoly:{lname}"] = layer_counts.get(f"mpoly:{lname}", 0) + 1

            # --- 2. LINES (roads & railways split into lv0 / lv1 / lv2+ overlay layers!) ---
            if lname in LINE_LAYERS:
                for feat in layer["features"]:
                    if feat["type"] != 2 or not feat["parts"]:
                        continue
                    props = feat["props"]
                    matched = engine.match(lname, "line", props, "LineString")
                    if not matched:
                        continue
                    cls_id = registry.classify_line(lname, props, matched)
                    if not cls_id:
                        continue

                    tags: list[tuple[str, str]] = [("gsi_cls", cls_id)]
                    if lname == "contour":
                        # attribute.pdf p.10: contour uses `alti` for elevation, `depth` for bathymetry
                        val = props.get("alti") if props.get("alti") is not None else props.get("depth")
                        if val is not None:
                            try:
                                tags.append(("gsi_ele", str(int(round(float(val))))))
                            except (ValueError, TypeError):
                                pass

                    lv_order = int(props.get("lvOrder") or 0) if isinstance(props.get("lvOrder"), (int, float)) else 0
                    if cls_id.endswith("_tunnel") or lname not in ("road", "railway"):
                        bucket = -1  # Terrain underlay + underground tunnels (lv_base, draw-priority=27)
                    elif lv_order <= 0:
                        # Ground-level expressway IC ramps (road_exp_narrow) go to lv_base (priority=27)
                        # so surface streets (lv0, 28) & national/pref/main-expressways (lv0_major, 29)
                        # stay cleanly unbroken where ramps enter/exit (0x10602 still draws above terrain/water!).
                        if cls_id in ("road_exp_narrow", "road_exp_narrow_br"):
                            bucket = -1
                        # Separate ground arterial roads (pref/nat/exp) & railways onto priority=29
                        # so white local roads (priority=28) never poke over red national / yellow pref roads!
                        elif lname == "railway" or cls_id.startswith(("road_pref_", "road_nat_", "road_exp_")):
                            bucket = 10
                        else:
                            bucket = 0
                    else:
                        bucket = lv_order  # Bridges (1 -> priority=30), upper JCT (2+ -> priority=31)

                    for part in feat["parts"]:
                        if len(part) < 2:
                            continue
                        pts_ll = [tile_px_to_latlon(tx, ty, px, py, extent, SOURCE_TILE_ZOOM) for px, py in part]
                        if not _bbox_intersects(pts_ll, lat_min, lon_min, lat_max, lon_max):
                            continue
                        wid = add_way(pts_ll, False, tags, lv_order=lv_order, layer_bucket=bucket)
                        if wid is not None:
                            layer_counts[f"line:{lname}"] = layer_counts.get(f"line:{lname}", 0) + 1

            # --- 3. SPRITE SYMBOLS (symbol, landformp, transp, elevation) ---
            if lname in ("symbol", "landformp", "transp", "elevation"):
                for feat in layer["features"]:
                    if feat["type"] != 1 or not feat["parts"]:
                        continue
                    props = feat["props"]
                    px, py = feat["parts"][0][0]
                    lat, lon = tile_px_to_latlon(tx, ty, px, py, extent, SOURCE_TILE_ZOOM)
                    if not (lat_min <= lat <= lat_max and lon_min <= lon <= lon_max):
                        continue

                    matched = engine.match(lname, "symbol", props, "Point")
                    icon_name: str | None = None
                    if matched:
                        raw_icon = matched[0]["draw"].get("icon-image")
                        if isinstance(raw_icon, str):
                            icon_name = raw_icon

                    if icon_name and icon_name in registry.sprite_by_key:
                        # National Route Shields (国道番号): bake centered white digits directly into
                        # a globally fixed Extended Point Type (0x11501..0x12f1f) so numbers sit dead-center!
                        if lname == "transp" and icon_name in ("国道番号", "国道番号-20") and props.get("nRNo") is not None:
                            raw_nr = str(props["nRNo"]).strip()
                            if raw_nr.isdigit():
                                rnum = int(raw_nr)
                                if 1 <= rnum <= ROUTE_SHIELD_MAX_NUM:
                                    rcls = route_num_cls_id(rnum)
                                    dkey = (rcls, int(round(lat * 4000)), int(round(lon * 4000)))
                                    if dkey not in seen_sprites:
                                        seen_sprites.add(dkey)
                                        used_route_numbers.add(rnum)
                                        r_label = f"Route {rnum}" if lang == "en" else f"国道{rnum}号"
                                        add_poi_node(lat, lon, [("gsi_cls", rcls), ("name", r_label)])
                                        layer_counts["sym:transp"] = layer_counts.get("sym:transp", 0) + 1
                                    continue

                        sp = registry.sprite_by_key[icon_name]
                        # Dense micro-dot & symbol sprites (landformp 砂礫地/雨裂/岩, symbol) can be
                        # legitimately spaced 5-15m apart; dedup tile-seam buffer copies at ~2.2m (*50000),
                        # while keeping ~28m (*4000) dedup for transp badges.
                        grid_scale = 4000 if lname == "transp" else 50000
                        dkey = (sp.cls_id, int(round(lat * grid_scale)), int(round(lon * grid_scale)))
                        if dkey not in seen_sprites:
                            seen_sprites.add(dkey)
                            tags = [("gsi_cls", sp.cls_id)]
                            paired_ele_lbl: tuple[str, str, float] | None = None
                            if lname == "elevation":
                                raw_e = props.get("alti") if props.get("alti") is not None else props.get("altiDpth")
                                if raw_e is not None:
                                    try:
                                        fv = float(raw_e)
                                        ele_str = f"{fv:.1f}" if (fv % 1 != 0) else str(int(round(fv)))
                                        tags.append(("name", ele_str))
                                        is_depth = props.get("ftCode") in (7371, 7372, 7373, 7711)
                                        paired_ele_lbl = ("lbl_depth" if is_depth else "lbl_elevation", ele_str, 0.00018)
                                    except (ValueError, TypeError):
                                        pass
                            elif lname == "symbol" and props.get("alti") is not None:
                                try:
                                    fv = float(props["alti"])
                                    ele_str = f"{fv:.1f}"
                                    tags.append(("name", ele_str))
                                    paired_ele_lbl = ("lbl_elevation", ele_str, 0.00028)
                                except (ValueError, TypeError):
                                    pass
                            elif lname == "transp":
                                if props.get("nRNo"):
                                    rtxt = str(props["nRNo"]).strip()
                                    tags.append(("name", f"R{rtxt}"))
                                    paired_ele_lbl = ("lbl_route_num", rtxt, 0.00024)
                                elif props.get("uRNo"):
                                    rtxt = str(props["uRNo"]).strip()
                                    tags.append(("name", rtxt))
                                    paired_ele_lbl = ("lbl_route_num", rtxt, 0.00024)
                                elif props.get("name"):
                                    rtxt = str(props["name"]).strip()
                                    if lang == "en":
                                        rtxt = format_label_en(rtxt, props.get("kana"), "lbl_transport") or ""
                                    if rtxt:
                                        tags.append(("name", rtxt))
                                        paired_ele_lbl = ("lbl_transport", rtxt, 0.00024)
                            elif props.get("knj"):
                                ktxt = str(props["knj"]).strip()
                                if lang == "en":
                                    ktxt = format_label_en(ktxt, props.get("kana"), "") or ""
                                if ktxt:
                                    tags.append(("name", ktxt))
                            add_poi_node(lat, lon, tags)
                            layer_counts[f"sym:{lname}"] = layer_counts.get(f"sym:{lname}", 0) + 1

                            # Fenix 8 suppresses map text on multi-color sprite POIs (0x110xx..0x113xx),
                            # so emit a paired 1x1 transparent label POI (0x11407/0x11408/0x11409) slightly east
                            # of the symbol so elevation numbers ('31', '73.0') and route shields ('246') display!
                            if paired_ele_lbl is not None:
                                lcls, ele_str, lon_off = paired_ele_lbl
                                ldkey = (lcls, ele_str, int(round(lat * 2000)), int(round(lon * 2000)))
                                if ldkey not in seen_labels:
                                    seen_labels.add(ldkey)
                                    add_poi_node(lat, lon + lon_off, [("gsi_cls", lcls), ("name", ele_str)])
                                    lbl_bucket = "lbl:transp" if lname == "transp" else "lbl:elevation"
                                    layer_counts[lbl_bucket] = layer_counts.get(lbl_bucket, 0) + 1
                            continue

                    if lname == "elevation":
                        raw_e = props.get("alti") if props.get("alti") is not None else props.get("altiDpth")
                        if raw_e is not None:
                            try:
                                fv = float(raw_e)
                                ele_str = f"{fv:.1f}" if (fv % 1 != 0) else str(int(round(fv)))
                            except (ValueError, TypeError):
                                continue
                            is_depth = props.get("ftCode") in (7371, 7372, 7373, 7711)
                            lcls = "lbl_depth" if is_depth else "lbl_elevation"
                            dkey = (lcls, ele_str, int(round(lat * 2000)), int(round(lon * 2000)))
                            if dkey not in seen_labels:
                                seen_labels.add(dkey)
                                add_poi_node(lat, lon, [("gsi_cls", lcls), ("name", ele_str)])
                                layer_counts["lbl:elevation"] = layer_counts.get("lbl:elevation", 0) + 1
                    elif lname == "transp":
                        txt = str(
                            props.get("knj")
                            or props.get("name")
                            or (f"R{props['nRNo']}" if props.get("nRNo") else "")
                            or (props.get("uRNo") or "")
                        ).strip()
                        if txt and lang == "en":
                            txt = format_label_en(txt, props.get("kana"), "lbl_transport") or ""
                        if txt:
                            lcls = "lbl_route_num" if (props.get("nRNo") or props.get("uRNo")) else "lbl_transport"
                            dkey = (lcls, txt, int(round(lat * 800)), int(round(lon * 800)))
                            if dkey not in seen_labels:
                                seen_labels.add(dkey)
                                add_poi_node(lat, lon, [("gsi_cls", lcls), ("name", txt)])
                                layer_counts["lbl:transp"] = layer_counts.get("lbl:transp", 0) + 1

            # --- 4. LABELS ---
            if lname == "label":
                for feat in layer["features"]:
                    if feat["type"] != 1 or not feat["parts"]:
                        continue
                    props = feat["props"]
                    text = str(props.get("knj") or "").strip()
                    if not text:
                        continue
                    px, py = feat["parts"][0][0]
                    lat, lon = tile_px_to_latlon(tx, ty, px, py, extent, SOURCE_TILE_ZOOM)
                    if not (lat_min <= lat <= lat_max and lon_min <= lon <= lon_max):
                        continue
                    matched = engine.match("label", "symbol", props, "Point")
                    lcls = registry.classify_label(props, matched)
                    if not lcls:
                        continue
                    if lang == "en":
                        en_text = format_label_en(text, props.get("kana"), lcls, props.get("annoCtg"))
                        if not en_text:
                            continue
                        text = en_text
                    dkey = (lcls, text, int(round(lat * 700)), int(round(lon * 700)))
                    if dkey in seen_labels:
                        continue
                    seen_labels.add(dkey)
                    add_poi_node(lat, lon, [("gsi_cls", lcls), ("name", text)])
                    layer_counts["lbl:label"] = layer_counts.get("lbl:label", 0) + 1

    if progress_cb:
        progress_cb({
            "stage": "osm",
            "message": "6層 OSM XML を書き出し中...",
            "percent": 44,
        })

    # Post-process cross-layer road handoffs ONLY (keep way topology intact so mkgmap's own
    # MapSplitter keeps every L4 subdivision safely <= 255 extended lines for Fenix 8!).
    # Extend lower-layer road endpoints ~6m under connected upper-layer continuations of the same
    # road tier (e.g. lv1 -> lv2 curved loops) to eliminate V-shaped flat-cap miter notches.
    def _get_cls(tags: list[tuple[str, str]]) -> str:
        for k, v in tags:
            if k == "gsi_cls":
                return v
        return ""

    def _road_family(cls_id: str) -> str | None:
        if not cls_id.startswith("road_") or cls_id.endswith("_tunnel"):
            return None
        if cls_id.endswith("_lv2"):
            return cls_id[:-4]
        if cls_id.endswith("_br"):
            return cls_id[:-3]
        return cls_id

    # Smooth sharp interior bends (>= 14 deg) on elevated solid_open XPM roads (lv1 / lv2)
    # via local Chaikin / quadratic-Bezier corner rounding (preserving exact start/end nodes!).
    # Garmin renders XPM bitmap lines as flat-ended segments without round vertex joins, so
    # reducing 20-30 deg IC spiral kinks to <= 10-12 deg cuts outer V-nicks down to sub-pixel.
    def _smooth_elevated_curve(nds: list[int]) -> list[int]:
        if len(nds) < 3 or nds[0] == nds[-1]:
            return nds
        out: list[int] = [nds[0]]
        for i in range(1, len(nds) - 1):
            a_lat, a_lon = node_id_to_latlon[nds[i - 1]]
            p_lat, p_lon = node_id_to_latlon[nds[i]]
            b_lat, b_lon = node_id_to_latlon[nds[i + 1]]
            cos_lat = math.cos(math.radians(p_lat))
            v1x, v1y = (p_lon - a_lon) * 111320.0 * cos_lat, (p_lat - a_lat) * 111320.0
            v2x, v2y = (b_lon - p_lon) * 111320.0 * cos_lat, (b_lat - p_lat) * 111320.0
            l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
            if l1 < 4.0 or l2 < 4.0:
                out.append(nds[i])
                continue
            cos_ang = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))
            turn_deg = math.degrees(math.acos(cos_ang))
            if turn_deg < 14.0 or turn_deg > 100.0:
                out.append(nds[i])
                continue
            c1 = min(0.32 * l1, 4.5)
            c2 = min(0.32 * l2, 4.5)
            t1 = c1 / l1
            t2 = c2 / l2
            q1_lat = p_lat + (a_lat - p_lat) * t1
            q1_lon = p_lon + (a_lon - p_lon) * t1
            q2_lat = p_lat + (b_lat - p_lat) * t2
            q2_lon = p_lon + (b_lon - p_lon) * t2
            q1_nid = get_shared_node(q1_lat, q1_lon)
            q2_nid = get_shared_node(q2_lat, q2_lon)
            if q1_nid != out[-1]:
                out.append(q1_nid)
            if turn_deg >= 22.0 and c1 >= 3.2 and c2 >= 3.2:
                m_lat = 0.25 * q1_lat + 0.5 * p_lat + 0.25 * q2_lat
                m_lon = 0.25 * q1_lon + 0.5 * p_lon + 0.25 * q2_lon
                m_nid = get_shared_node(m_lat, m_lon)
                if m_nid != out[-1]:
                    out.append(m_nid)
            if q2_nid != out[-1]:
                out.append(q2_nid)
        if nds[-1] != out[-1]:
            out.append(nds[-1])
        return out

    for bkt in (1, 2):
        for idx_w, (zr, wid, nds, tags) in enumerate(ways_by_lv[bkt]):
            cls_id = _get_cls(tags)
            if cls_id.startswith("road_") and cls_id.endswith(("_br", "_lv2")):
                ways_by_lv[bkt][idx_w] = (zr, wid, _smooth_elevated_curve(nds), tags)

    # Extend lower-layer road endpoints ~6m under connected upper-layer continuations of same road tier
    bucket_rank = {-1: 27, 0: 28, 10: 29, 1: 30, 2: 31}
    # Store full forward node sequence away from each upper-layer endpoint so micro-segments (<4m)
    # still produce a full ~6m curve-following overlap past Garmin's 2.4m coordinate grid.
    upper_ep: dict[tuple[str, int], list[tuple[int, list[int]]]] = {}
    for bkt, rank in bucket_rank.items():
        for _zr, _wid, nds, tags in ways_by_lv[bkt]:
            fam = _road_family(_get_cls(tags))
            if not fam or len(nds) < 2 or nds[0] == nds[-1]:
                continue
            upper_ep.setdefault((fam, nds[0]), []).append((rank, nds))
            upper_ep.setdefault((fam, nds[-1]), []).append((rank, list(reversed(nds))))

    def _extend_nodes_if_handoff(fam: str, rank: int, p_nid: int, prev_nid: int, existing: set[int]) -> list[int]:
        cands = upper_ep.get((fam, p_nid))
        if not cands:
            return []
        plat, plon = node_id_to_latlon[p_nid]
        alat, alon = node_id_to_latlon[prev_nid]
        cos_lat = math.cos(math.radians(plat))
        vx_in = (plon - alon) * 111320.0 * cos_lat
        vy_in = (plat - alat) * 111320.0
        len_in = math.hypot(vx_in, vy_in)
        if len_in < 0.2:
            return []

        best_seq: list[int] | None = None
        best_cos = 0.15  # require forward continuation (< ~81 deg turn)
        for hi_rank, seq in cands:
            if hi_rank <= rank or len(seq) < 2:
                continue
            q_nid = seq[1]
            if q_nid == prev_nid or q_nid == p_nid or q_nid in existing:
                continue
            qlat, qlon = node_id_to_latlon[q_nid]
            vx_out = (qlon - plon) * 111320.0 * cos_lat
            vy_out = (qlat - plat) * 111320.0
            len_out = math.hypot(vx_out, vy_out)
            if len_out < 0.2:
                continue
            cos_ang = (vx_in * vx_out + vy_in * vy_out) / (len_in * len_out)
            if cos_ang > best_cos:
                best_cos = cos_ang
                best_seq = seq
        if best_seq is None:
            return []

        # Walk along best_seq away from p_nid until reaching ~6.0m overlap
        target_m = 6.0
        acc = 0.0
        added: list[int] = []
        cur_lat, cur_lon = plat, plon
        for nxt_nid in best_seq[1:]:
            if nxt_nid in existing or nxt_nid in added:
                break
            nlat, nlon = node_id_to_latlon[nxt_nid]
            seg_m = math.hypot((nlon - cur_lon) * 111320.0 * cos_lat, (nlat - cur_lat) * 111320.0)
            if seg_m < 0.05:
                continue
            if acc + seg_m >= target_m:
                if acc + seg_m <= 9.0:
                    added.append(nxt_nid)
                else:
                    rem = target_m - acc
                    t = rem / seg_m
                    new_nid = get_shared_node(cur_lat + (nlat - cur_lat) * t, cur_lon + (nlon - cur_lon) * t)
                    if new_nid not in existing and new_nid not in added:
                        added.append(new_nid)
                break
            added.append(nxt_nid)
            acc += seg_m
            cur_lat, cur_lon = nlat, nlon
        return added

    for bkt, rank in bucket_rank.items():
        if rank >= 31:
            continue
        for _zr, _wid, nds, tags in ways_by_lv[bkt]:
            fam = _road_family(_get_cls(tags))
            if not fam or len(nds) < 2 or nds[0] == nds[-1]:
                continue
            existing = set(nds)
            ext_start = _extend_nodes_if_handoff(fam, rank, nds[0], nds[1], existing)
            existing.update(ext_start)
            ext_end = _extend_nodes_if_handoff(fam, rank, nds[-1], nds[-2], existing)
            if ext_start:
                nds[:0] = list(reversed(ext_start))
            if ext_end:
                nds.extend(ext_end)

    # Build 2-pass ground road outer casing layer (bucket 5 -> lv0_casing, draw-priority=27) AFTER
    # cross-layer handoff underlaps so casings underlap bridges by the exact same ~6m as their fills!
    # Also move borderless road_alley (0x10610) into lv0_casing so gray alleys tuck cleanly under P28 white fills.
    ways_casing: list[tuple[int, int, list[int], list[tuple[str, str]]]] = []
    next_casing_wid = next_way_id
    new_lv0: list[tuple[int, int, list[int], list[tuple[str, str]]]] = []
    for zr, wid, nds, tags in ways_by_lv[0]:
        cls_id = _get_cls(tags)
        if cls_id == "road_alley":
            ways_casing.append((zr, wid, nds, tags))
            continue
        new_lv0.append((zr, wid, nds, tags))
        if cls_id in CASING_ROAD_CLASSES:
            c_tags = [(k, f"{v}_casing" if k == "gsi_cls" else v) for k, v in tags]
            ways_casing.append((zr, next_casing_wid, list(nds), c_tags))
            next_casing_wid += 1
    ways_by_lv[0] = new_lv0

    for zr, _wid, nds, tags in ways_by_lv[10]:
        cls_id = _get_cls(tags)
        if cls_id in CASING_ROAD_CLASSES:
            c_tags = [(k, f"{v}_casing" if k == "gsi_cls" else v) for k, v in tags]
            ways_casing.append((zr, next_casing_wid, list(nds), c_tags))
            next_casing_wid += 1
    ways_by_lv[5] = ways_casing

    osm_files: dict[int, pathlib.Path] = {}
    total_osm_bytes = 0

    lv_base_path = output_dir / f"{zid}_lv_base.osm"
    total_osm_bytes += _write_osm_xml(
        lv_base_path, lat_min, lon_min, lat_max, lon_max,
        node_list, [], ways_by_lv[-1], relations,
    )
    osm_files[-1] = lv_base_path

    if ways_by_lv[5]:
        lv0_casing_path = output_dir / f"{zid}_lv0_casing.osm"
        total_osm_bytes += _write_osm_xml(
            lv0_casing_path, lat_min, lon_min, lat_max, lon_max,
            node_list, [], ways_by_lv[5], [],
        )
        osm_files[5] = lv0_casing_path

    lv0_path = output_dir / f"{zid}_lv0.osm"
    total_osm_bytes += _write_osm_xml(
        lv0_path, lat_min, lon_min, lat_max, lon_max,
        node_list, poi_nodes, ways_by_lv[0], [],
    )
    osm_files[0] = lv0_path

    if ways_by_lv[10]:
        lv0_major_path = output_dir / f"{zid}_lv0_major.osm"
        total_osm_bytes += _write_osm_xml(
            lv0_major_path, lat_min, lon_min, lat_max, lon_max,
            node_list, [], ways_by_lv[10], [],
        )
        osm_files[10] = lv0_major_path

    if ways_by_lv[1]:
        lv1_path = output_dir / f"{zid}_lv1.osm"
        total_osm_bytes += _write_osm_xml(
            lv1_path, lat_min, lon_min, lat_max, lon_max,
            node_list, [], ways_by_lv[1], [],
        )
        osm_files[1] = lv1_path

    if ways_by_lv[2]:
        lv2_path = output_dir / f"{zid}_lv2.osm"
        total_osm_bytes += _write_osm_xml(
            lv2_path, lat_min, lon_min, lat_max, lon_max,
            node_list, [], ways_by_lv[2], [],
        )
        osm_files[2] = lv2_path

    return {
        "osm_files": osm_files,
        "tiles_total": len(tile_coords),
        "tiles_cached": tiles_cached,
        "tiles_fetched": tiles_fetched,
        "nodes": len(node_list) + len(poi_nodes),
        "ways": sum(len(v) for v in ways_by_lv.values()),
        "ways_lv_base": len(ways_by_lv[-1]),
        "ways_lv0_casing": len(ways_by_lv[5]),
        "ways_lv0": len(ways_by_lv[0]),
        "ways_lv0_major": len(ways_by_lv[10]),
        "ways_lv1": len(ways_by_lv[1]),
        "ways_lv2": len(ways_by_lv[2]),
        "relations": len(relations),
        "pois": len(poi_nodes),
        "route_numbers": sorted(used_route_numbers),
        "layer_counts": layer_counts,
        "osm_bytes": total_osm_bytes,
    }
