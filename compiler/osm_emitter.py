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
from .style_engine import IndexedStyleEngine, get_style_engine
from .type_registry import MasterRegistry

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
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Decode GSI ZL14 PBF tiles once and split into 4 physical elevation layers:

      - lv_base (-1): opaque base map (polygons, contours, rivers, buildings, cliffs, boundaries, tunnels)
      - lv0 (0): transparent overlay for ground-level surface roads/railways (lvOrder<=0) + POIs/labels
      - lv1 (1): transparent overlay for lvOrder==1 bridges/overpasses (roads & railways)
      - lv2 (2): transparent overlay for lvOrder>=2 upper-deck JCT viaducts (roads & railways)

    Combining these 4 layers with increasing Garmin TRE draw-priority (27 < 28 < 30 < 31) inside
    ONE single .img guarantees physically accurate tunnels, rivers, and 3D overpasses globally.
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
    node_list: list[tuple[int, float, float]] = []
    poi_nodes: list[tuple[int, float, float, list[tuple[str, str]]]] = []
    ways_by_lv: dict[int, list[tuple[int, int, list[int], list[tuple[str, str]]]]] = {-1: [], 0: [], 1: [], 2: []}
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
            node_coord_to_id[qkey] = nid
            node_list.append((nid, qkey[0] / 1_000_000.0, qkey[1] / 1_000_000.0))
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
        bucket = -1 if layer_bucket < 0 else (0 if layer_bucket == 0 else (1 if layer_bucket == 1 else 2))
        ways_by_lv[bucket].append((_way_z_rank(tags, lv_order), wid, nd_ids, tags))
        return wid

    tiles_cached = 0
    tiles_fetched = 0
    layer_counts: dict[str, int] = {}

    # Dedup sets for point features across tile seams (grid cell ~ 25m for symbols, ~ 150m for labels)
    seen_sprites: set[tuple[str, int, int]] = set()
    seen_labels: set[tuple[str, str, int, int]] = set()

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
                    else:
                        bucket = max(0, lv_order)  # Surface roads/rail (0), bridges (1), upper JCT (2+)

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
                        sp = registry.sprite_by_key[icon_name]
                        dkey = (sp.cls_id, int(round(lat * 4000)), int(round(lon * 4000)))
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
                                    tags.append(("name", f"R{props['nRNo']}"))
                                elif props.get("uRNo"):
                                    tags.append(("name", str(props["uRNo"]).strip()))
                                elif props.get("name"):
                                    tags.append(("name", str(props["name"]).strip()))
                            elif props.get("knj"):
                                tags.append(("name", str(props["knj"]).strip()))
                            add_poi_node(lat, lon, tags)
                            layer_counts[f"sym:{lname}"] = layer_counts.get(f"sym:{lname}", 0) + 1

                            # Fenix 8 suppresses map text on multi-color sprite POIs (0x110xx..0x113xx),
                            # so emit a paired 1x1 transparent label POI (0x11407/0x11408) slightly east
                            # of the symbol so elevation numbers (e.g. '31', '73.0') display cleanly!
                            if paired_ele_lbl is not None:
                                lcls, ele_str, lon_off = paired_ele_lbl
                                ldkey = (lcls, ele_str, int(round(lat * 2000)), int(round(lon * 2000)))
                                if ldkey not in seen_labels:
                                    seen_labels.add(ldkey)
                                    add_poi_node(lat, lon + lon_off, [("gsi_cls", lcls), ("name", ele_str)])
                                    layer_counts["lbl:elevation"] = layer_counts.get("lbl:elevation", 0) + 1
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
                    dkey = (lcls, text, int(round(lat * 700)), int(round(lon * 700)))
                    if dkey in seen_labels:
                        continue
                    seen_labels.add(dkey)
                    add_poi_node(lat, lon, [("gsi_cls", lcls), ("name", text)])
                    layer_counts["lbl:label"] = layer_counts.get("lbl:label", 0) + 1

    if progress_cb:
        progress_cb({
            "stage": "osm",
            "message": "4層 OSM XML を書き出し中...",
            "percent": 44,
        })

    osm_files: dict[int, pathlib.Path] = {}
    total_osm_bytes = 0

    lv_base_path = output_dir / f"{zid}_lv_base.osm"
    total_osm_bytes += _write_osm_xml(
        lv_base_path, lat_min, lon_min, lat_max, lon_max,
        node_list, [], ways_by_lv[-1], relations,
    )
    osm_files[-1] = lv_base_path

    lv0_path = output_dir / f"{zid}_lv0.osm"
    total_osm_bytes += _write_osm_xml(
        lv0_path, lat_min, lon_min, lat_max, lon_max,
        node_list, poi_nodes, ways_by_lv[0], [],
    )
    osm_files[0] = lv0_path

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
        "ways_lv0": len(ways_by_lv[0]),
        "ways_lv1": len(ways_by_lv[1]),
        "ways_lv2": len(ways_by_lv[2]),
        "relations": len(relations),
        "pois": len(poi_nodes),
        "layer_counts": layer_counts,
        "osm_bytes": total_osm_bytes,
    }
