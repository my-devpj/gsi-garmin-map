"""Auto-generate a 1-to-1 mkgmap style directory from MasterRegistry.

Because all GSI std3.json classification is resolved cleanly in Python, the mkgmap
style rules are completely deterministic 1-to-1 mappings from `gsi_cls=<cls_id>`
to the exact Garmin Type ID and appearance resolution.
"""

from __future__ import annotations

import pathlib
from typing import Iterable

from .config import MKGMAP_LEVELS
from .type_registry import MasterRegistry, route_num_cls_id, route_num_garmin_type


def generate_mkgmap_style(
    registry: MasterRegistry,
    style_dir: pathlib.Path,
    route_numbers: Iterable[int] = (),
) -> pathlib.Path:
    """Write version, info, options, polygons, lines, points into `style_dir`."""
    style_dir.mkdir(parents=True, exist_ok=True)

    (style_dir / "version").write_text("1\n", encoding="utf-8")
    (style_dir / "info").write_text(
        "summary: GSI Standard Map (std3.json) 1-to-1 Garmin Style\n"
        "version: 0.1\n"
        "description: Auto-generated from MasterRegistry for Garmin Fenix 8 AMOLED.\n",
        encoding="utf-8",
    )
    (style_dir / "options").write_text(
        f"levels = {MKGMAP_LEVELS}\n"
        "extra-used-tags = gsi_cls name gsi_ele\n",
        encoding="utf-8",
    )

    # Polygons (skip 0x4b background which mkgmap generates automatically)
    poly_lines = ["# Auto-generated 1-to-1 GSI polygon rules"]
    for p in registry.polygons:
        if p.garmin_type == 0x4B:
            continue
        poly_lines.append(
            f"gsi_cls={p.cls_id} [0x{p.garmin_type:x} resolution {p.resolution}]"
        )
    (style_dir / "polygons").write_text("\n".join(poly_lines) + "\n", encoding="utf-8")

    # Lines (Garmin native 0x22 contour expects elevation in feet -> convert meters to feet!)
    line_lines = ["# Auto-generated 1-to-1 GSI line rules"]
    for ln in registry.lines:
        if ln.cls_id in ("contour_major", "depth_major"):
            line_lines.append(
                f"gsi_cls={ln.cls_id} {{ name '${{gsi_ele|conv:m=>ft}}' }} [0x{ln.garmin_type:x} resolution {ln.resolution}]"
            )
        else:
            line_lines.append(
                f"gsi_cls={ln.cls_id} [0x{ln.garmin_type:x} resolution {ln.resolution}]"
            )
    (style_dir / "lines").write_text("\n".join(line_lines) + "\n", encoding="utf-8")

    # Points (all 117+ GSI sprite icons + text-only labels; explicitly bind ${name} into LBL!)
    point_lines = ["# Auto-generated 1-to-1 GSI point rules (sprites + labels)"]
    for sp in registry.sprites:
        point_lines.append(
            f"gsi_cls={sp.cls_id} {{ name '${{name}}' }} [0x{sp.garmin_type:x} resolution {sp.resolution}]"
        )
    for lb in registry.labels:
        point_lines.append(
            f"gsi_cls={lb.cls_id} {{ name '${{name}}' }} [0x{lb.garmin_type:x} resolution {lb.resolution}]"
        )
    for rnum in sorted({int(n) for n in route_numbers}):
        point_lines.append(
            f"gsi_cls={route_num_cls_id(rnum)} {{ name '${{name}}' }} [0x{route_num_garmin_type(rnum):x} resolution 21]"
        )
    (style_dir / "points").write_text("\n".join(point_lines) + "\n", encoding="utf-8")

    return style_dir
