"""Indexed std3.json style evaluator covering all GSI Vector source-layers.

Pre-flattens std3.json's hierarchical group/list tree and indexes rules by
(source-layer, type, ftCode, motorway) for fast per-feature evaluation.
"""

from __future__ import annotations

import collections
import json
import pathlib
import re
from typing import Any

from .config import SPRITE_JSON_PATH, STD3_PATH, STYLE_EVAL_ZOOM

RGBA_RE = re.compile(
    r"rgba?\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)(?:\s*,\s*([0-9.]+))?\s*\)"
)


def parse_color(val: Any) -> tuple[int, int, int, int] | None:
    if not isinstance(val, str):
        return None
    s = val.strip()
    m = RGBA_RE.match(s)
    if m:
        r = max(0, min(255, int(round(float(m.group(1))))))
        g = max(0, min(255, int(round(float(m.group(2))))))
        b = max(0, min(255, int(round(float(m.group(3))))))
        a_f = float(m.group(4)) if m.group(4) is not None else 1.0
        a = max(0, min(255, int(round(a_f * 255.0))))
        return (r, g, b, a)
    if s.startswith("#") and len(s) in (4, 7):
        if len(s) == 4:
            r, g, b = int(s[1] * 2, 16), int(s[2] * 2, 16), int(s[3] * 2, 16)
        else:
            r, g, b = int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)
        return (r, g, b, 255)
    return None


def eval_zoom_number(val: Any, z: float, default: float = 1.0) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, dict) and "stops" in val:
        stops = val["stops"]
        if not stops:
            return default
        if z <= stops[0][0]:
            return float(stops[0][1])
        if z >= stops[-1][0]:
            return float(stops[-1][1])
        for i in range(len(stops) - 1):
            z0, v0 = float(stops[i][0]), float(stops[i][1])
            z1, v1 = float(stops[i + 1][0]), float(stops[i + 1][1])
            if z0 <= z <= z1:
                if z1 == z0:
                    return v0
                return v0 + ((z - z0) / (z1 - z0)) * (v1 - v0)
    return default


def eval_filter(flt: Any, props: dict[str, Any], geom_name: str) -> bool:
    if not flt:
        return True
    op = flt[0]
    if op == "all":
        return all(eval_filter(sub, props, geom_name) for sub in flt[1:])
    if op == "any":
        return any(eval_filter(sub, props, geom_name) for sub in flt[1:])
    if op == "none":
        return not any(eval_filter(sub, props, geom_name) for sub in flt[1:])
    if op == "has":
        k = flt[1]
        return k == "$type" or (k in props and props[k] is not None)
    if op == "!has":
        k = flt[1]
        return k != "$type" and (k not in props or props[k] is None)
    key = flt[1]
    val = geom_name if key == "$type" else props.get(key)
    if op == "==":
        return val == flt[2]
    if op == "!=":
        return val != flt[2]
    if op == "in":
        return val in flt[2:]
    if op == "!in":
        return val not in flt[2:]
    if val is None:
        return False
    try:
        if op == ">":
            return val > flt[2]
        if op == ">=":
            return val >= flt[2]
        if op == "<":
            return val < flt[2]
        if op == "<=":
            return val <= flt[2]
    except TypeError:
        return False
    return True


def _extract_index_eq_values(flt: Any, target_key: str) -> set[Any] | None:
    if not flt:
        return None
    op = flt[0]
    if op == "==" and flt[1] == target_key:
        return {flt[2]}
    if op == "in" and flt[1] == target_key:
        return set(flt[2:])
    if op == "all":
        acc: set[Any] | None = None
        for sub in flt[1:]:
            sv = _extract_index_eq_values(sub, target_key)
            if sv is not None:
                acc = sv if acc is None else (acc & sv)
        return acc
    if op == "any":
        acc = set()
        for sub in flt[1:]:
            sv = _extract_index_eq_values(sub, target_key)
            if sv is None:
                return None
            acc |= sv
        return acc
    return None


class IndexedStyleEngine:
    """Fast std3.json evaluator keeping full title paths, zoom ranges, and draw order."""

    def __init__(
        self,
        std3_path: pathlib.Path = STD3_PATH,
        sprite_path: pathlib.Path = SPRITE_JSON_PATH,
        target_zoom: int = STYLE_EVAL_ZOOM,
    ) -> None:
        self.target_zoom = target_zoom
        std3 = json.loads(std3_path.read_text(encoding="utf-8"))
        self.sprite_map: dict[str, dict[str, Any]] = json.loads(sprite_path.read_text(encoding="utf-8"))
        self.rules_by_layer = self._compile_rules(std3, target_zoom)

        self.layer_index: dict[tuple[str, str], dict[str, Any]] = {}
        self.road_index: dict[tuple[Any, Any], list[dict[str, Any]]] = collections.defaultdict(list)
        self.road_wild: list[dict[str, Any]] = []

        for sl, rlist in self.rules_by_layer.items():
            if sl == "road":
                for r in rlist:
                    if r["type"] != "line":
                        continue
                    fts = _extract_index_eq_values(r["filter"], "ftCode")
                    mws = _extract_index_eq_values(r["filter"], "motorway")
                    if fts is not None and mws is not None:
                        for ft in fts:
                            for mw in mws:
                                self.road_index[(ft, mw)].append(r)
                    elif fts is not None:
                        for ft in fts:
                            self.road_index[(ft, None)].append(r)
                    else:
                        self.road_wild.append(r)
            else:
                for dtype in ("fill", "line", "symbol"):
                    ft_buckets: dict[Any, list[dict[str, Any]]] = collections.defaultdict(list)
                    wild: list[dict[str, Any]] = []
                    for r in rlist:
                        if r["type"] != dtype:
                            continue
                        fts = _extract_index_eq_values(r["filter"], "ftCode")
                        if fts is not None:
                            for ft in fts:
                                ft_buckets[ft].append(r)
                        else:
                            wild.append(r)
                    self.layer_index[(sl, dtype)] = {"ft": ft_buckets, "wild": wild}

    def match(self, sl: str, dtype: str, props: dict[str, Any], gname: str) -> list[dict[str, Any]]:
        if sl == "road" and dtype == "line":
            ft = props.get("ftCode")
            mw = props.get("motorway")
            cands = (
                self.road_index.get((ft, mw), [])
                + self.road_index.get((ft, None), [])
                + self.road_wild
            )
            return [r for r in cands if eval_filter(r["filter"], props, gname)]

        idx = self.layer_index.get((sl, dtype))
        if not idx:
            return []
        ft = props.get("ftCode")
        cands = idx["ft"].get(ft, []) + idx["wild"]
        return [r for r in cands if eval_filter(r["filter"], props, gname)]

    def _compile_rules(self, std3: dict[str, Any], target_z: int) -> dict[str, list[dict[str, Any]]]:
        group_defs: dict[str, dict[str, Any]] = {}
        for idx, g in enumerate(std3["group"]):
            zooms = g.get("zoom")
            if zooms is not None and target_z not in zooms:
                continue
            group_defs[g["id"]] = {
                "rank": idx,
                "hasOutline": bool(g.get("hasOutline", False)),
                "additionalFilter": g.get("additional-filter"),
                "roleFilters": g.get("filter") or [],
            }

        rules_by_layer: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
        leaf_seq = 0

        def walk(
            node: Any,
            filters: list[Any],
            minz: int,
            maxz: int,
            groups: list[str],
            z_index: int,
            title_path: str,
        ) -> None:
            nonlocal leaf_seq
            if not isinstance(node, dict) or node.get("visible") is False:
                return
            cur_title = node.get("title", "")
            cur_path = f"{title_path}/{cur_title}".strip("/") if cur_title else title_path
            cur_filters = filters + ([node["filter"]] if node.get("filter") else [])
            cur_minz = max(minz, int(node["minzoom"])) if "minzoom" in node else minz
            cur_maxz = min(maxz, int(node["maxzoom"])) if "maxzoom" in node else maxz
            cur_groups = groups
            if "group" in node and isinstance(node["group"], list) and node["group"] and isinstance(node["group"][0], str):
                cur_groups = node["group"]
            cur_zindex = int(node["zIndex"]) if "zIndex" in node and node["zIndex"] is not None else z_index

            if "draw" in node:
                leaf_seq += 1
                if not (cur_minz <= target_z <= cur_maxz):
                    return
                sl = node.get("source-layer")
                if not sl:
                    return
                draw = node["draw"]
                dtype = node.get("type")
                if dtype == "line" and draw.get("line-visible") is False:
                    return
                if dtype == "fill" and draw.get("fill-visible") is False and draw.get("outline-visible") is False:
                    return
                if dtype == "symbol" and draw.get("icon-visible") is False and draw.get("text-visible") is False:
                    return

                matched_groups = [gid for gid in cur_groups if gid in group_defs] or ["back"]
                line_role = draw.get("line-role", "")
                for gid in matched_groups:
                    gdef = group_defs[gid]
                    role_ok = True
                    for rf in gdef["roleFilters"]:
                        if rf[0] == "==" and rf[1] == "line-role" and line_role != rf[2]:
                            role_ok = False
                        if rf[0] == "!=" and rf[1] == "line-role" and line_role == rf[2]:
                            role_ok = False
                    if not role_ok:
                        continue
                    outline_pass = 0 if (gdef["hasOutline"] and line_role == "outline") else 1
                    full_filters = list(cur_filters)
                    if gdef["additionalFilter"]:
                        full_filters.append(gdef["additionalFilter"])
                    combined = (
                        ["all"] + full_filters
                        if len(full_filters) > 1
                        else (full_filters[0] if full_filters else None)
                    )
                    rules_by_layer[sl].append(
                        {
                            "order": (gdef["rank"], outline_pass, cur_zindex, leaf_seq),
                            "type": dtype,
                            "title": cur_path,
                            "minzoom": cur_minz,
                            "maxzoom": cur_maxz,
                            "filter": combined,
                            "draw": draw,
                        }
                    )
                return

            for ch in node.get("list", []):
                walk(ch, cur_filters, cur_minz, cur_maxz, cur_groups, cur_zindex, cur_path)

        walk(std3, [], 0, 24, ["back"], 0, "")
        for sl in rules_by_layer:
            rules_by_layer[sl].sort(key=lambda r: r["order"])
        return rules_by_layer


_ENGINE_SINGLETON: IndexedStyleEngine | None = None


def get_style_engine() -> IndexedStyleEngine:
    global _ENGINE_SINGLETON
    if _ENGINE_SINGLETON is None:
        _ENGINE_SINGLETON = IndexedStyleEngine()
    return _ENGINE_SINGLETON
