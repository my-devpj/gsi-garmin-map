#!/usr/bin/env python3
"""Cross-platform (Windows 11 / macOS / Linux) Local Browser UI Server for GSI -> Garmin .img.

Zero external Python dependencies (Python 3 stdlib only).
Launch:
  python server/server.py
  python server/server.py --port 8766 --no-browser
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from compiler import img_builder  # noqa: E402
from compiler.config import (  # noqa: E402
    CACHE_PBF_DIR,
    CODE_PAGE,
    CODE_PAGE_EN,
    COPYRIGHT_MSG,
    COPYRIGHT_MSG_EN,
    FAMILY_ID,
    FAMILY_ID_EN,
    OUTPUT_IMG_DIR,
    SOURCE_TILE_ZOOM,
    find_mkgmap_jar,
)
from compiler.naming import REGION_ROMAJI_BY_CODE  # noqa: E402
from compiler.romaji_labels import kana_to_display_romaji  # noqa: E402

UI_HTML_PATH = pathlib.Path(__file__).resolve().parent / "ui.html"
STATE_FILE = OUTPUT_IMG_DIR / "selection_state.json"

REGIONS_LIST = img_builder.load_region_catalog()
for _r in REGIONS_LIST:
    _r_rom = REGION_ROMAJI_BY_CODE.get(_r["code"], _r["code"])
    _r["name_en"] = _r_rom.replace("_", " & ").title()
REGIONS_BY_CODE = {r["code"]: r for r in REGIONS_LIST}
ZUKAKU_LIST = img_builder.load_zukaku_catalog()
ZUKAKU_BY_ID = {z["id"]: z for z in ZUKAKU_LIST}
ZUKAKU_ID_BY_STEM = {z["img_stem"]: z["id"] for z in ZUKAKU_LIST}
ZUKAKU_BY_REGION: dict[str, list[dict[str, Any]]] = {}
for _z in ZUKAKU_LIST:
    rc = _z.get("region_code") or "unknown"
    _z["region_code"] = rc
    _z["name_en"] = kana_to_display_romaji(_z.get("kana") or "") or _z["img_stem"].split("_")[-1].title()
    _z["region_en"] = REGIONS_BY_CODE[rc]["name_en"] if rc in REGIONS_BY_CODE else rc.title()
    ZUKAKU_BY_REGION.setdefault(rc, []).append(_z)

BLOCK_ORDER = [
    "北海道", "東北", "関東", "中部", "近畿",
    "中国", "四国", "九州", "沖縄・奄美", "伊豆・小笠原諸島",
]

_PREVIEW_RE = re.compile(r"^(.+)_(p[0-9a-f]{2})$", re.IGNORECASE)

# -----------------------------------------------------------------------------
# Thread-safe Job Queue & Live Progress Tracking
# -----------------------------------------------------------------------------

JOB_LOCK = threading.Lock()
JOB_QUEUE: collections.deque[dict[str, Any]] = collections.deque()
ACTIVE_JOB: dict[str, Any] | None = None
LAST_COMPLETED: dict[str, Any] | None = None
BUILD_ERRORS: dict[str, str] = {}
WORKER_STARTED = False
_ENV_CACHE: dict[str, Any] | None = None


def _check_environment() -> dict[str, Any]:
    global _ENV_CACHE
    if _ENV_CACHE is not None:
        return _ENV_CACHE
    java_path = shutil.which("java")
    java_ok = False
    java_ver = ""
    if java_path:
        try:
            proc = subprocess.run([java_path, "-version"], capture_output=True, text=True, timeout=5)
            txt = (proc.stderr or proc.stdout or "").strip().splitlines()
            java_ver = txt[0] if txt else "Java detected"
            java_ok = proc.returncode == 0
        except Exception as exc:
            java_ver = str(exc)

    mkgmap_ok = False
    mkgmap_path = ""
    try:
        jar = find_mkgmap_jar()
        mkgmap_ok = jar.exists()
        mkgmap_path = str(jar)
    except Exception as exc:
        mkgmap_path = str(exc)

    _ENV_CACHE = {
        "os": platform.system(),
        "python": platform.python_version(),
        "java_ok": java_ok,
        "java_version": java_ver,
        "mkgmap_ok": mkgmap_ok,
        "mkgmap_path": mkgmap_path,
    }
    return _ENV_CACHE


def _count_cached_pbf() -> int:
    zdir = CACHE_PBF_DIR / str(SOURCE_TILE_ZOOM)
    if not zdir.exists():
        return 0
    count = 0
    try:
        for _root, _dirs, files in os.walk(zdir):
            for fn in files:
                if fn.endswith(".pbf"):
                    count += 1
    except OSError:
        pass
    return count


def load_selected_ids() -> set[str]:
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            return {zid for zid in data.get("selected_ids", []) if zid in ZUKAKU_BY_ID}
        except Exception:
            pass
    return set()


def save_selected_ids(ids: set[str]) -> None:
    OUTPUT_IMG_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps({"selected_ids": sorted(ids)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _match_img_to_zukaku(stem: str) -> tuple[str | None, str | None, str]:
    """Return (zukaku_id, preview_tag, lang) for a .img filename stem."""
    preview_tag: str | None = None
    lang = "ja"
    base = stem
    m = _PREVIEW_RE.match(base)
    if m:
        base = m.group(1)
        preview_tag = m.group(2).lower()
    if base.lower().endswith("_en"):
        lang = "en"
        base = base[:-3]
    zid = ZUKAKU_ID_BY_STEM.get(base) or (base if base in ZUKAKU_BY_ID else None)
    return zid, preview_tag, lang


def list_output_files() -> list[dict[str, Any]]:
    """List all .img files in OUTPUT_IMG_DIR sorted newest first."""
    if not OUTPUT_IMG_DIR.exists():
        return []
    out: list[dict[str, Any]] = []
    for p in OUTPUT_IMG_DIR.glob("*.img"):
        try:
            st = p.stat()
            if st.st_size <= 0:
                continue
        except OSError:
            continue
        zid, ptag, flang = _match_img_to_zukaku(p.stem)
        z = ZUKAKU_BY_ID.get(zid) if zid else None
        out.append({
            "filename": p.name,
            "size_bytes": st.st_size,
            "updated_at": int(st.st_mtime),
            "zukaku_id": zid,
            "zukaku_name": z["name"] if z else None,
            "zukaku_name_en": z["name_en"] if z else None,
            "region": z["region"] if z else None,
            "region_en": z["region_en"] if z else None,
            "preview_tag": ptag,
            "lang": flang,
            "is_bundle": zid is None,
            "url": f"/api/download/{quote(p.name)}",
        })
    out.sort(key=lambda item: item["updated_at"], reverse=True)
    return out


def scan_built_imgs() -> dict[str, dict[str, Any]]:
    """Map zukaku_id -> latest built file info (supports both release and _pXX preview files)."""
    built: dict[str, dict[str, Any]] = {}
    for f in list_output_files():
        zid = f["zukaku_id"]
        if not zid or f["size_bytes"] <= 1024:
            continue
        prev = built.get(zid)
        if prev is None:
            built[zid] = {
                "size_bytes": f["size_bytes"],
                "updated_at": f["updated_at"],
                "filename": f["filename"],
                "preview_tag": f["preview_tag"],
                "files": [f["filename"]],
            }
        else:
            prev["files"].append(f["filename"])
    return built


def _active_and_queued_ids() -> tuple[set[str], set[str]]:
    building: set[str] = set()
    queued: set[str] = set()
    with JOB_LOCK:
        if ACTIVE_JOB:
            for zid in ACTIVE_JOB.get("zukaku_ids", []):
                building.add(zid)
        for job in JOB_QUEUE:
            for zid in job.get("zukaku_ids", []):
                queued.add(zid)
    return building, queued


def _job_snapshot() -> tuple[dict[str, Any] | None, list[dict[str, Any]], dict[str, Any] | None]:
    with JOB_LOCK:
        act = dict(ACTIVE_JOB) if ACTIVE_JOB else None
        if act:
            act["elapsed_sec"] = round(time.time() - act["started_at"], 1)
        q = [
            {"kind": j["kind"], "title": j["title"], "zukaku_ids": j["zukaku_ids"], "preview": j["preview"]}
            for j in JOB_QUEUE
        ]
        last = dict(LAST_COMPLETED) if LAST_COMPLETED else None
    return act, q, last


def _ensure_worker_thread() -> None:
    global WORKER_STARTED
    with JOB_LOCK:
        if WORKER_STARTED:
            return
        WORKER_STARTED = True

    def loop() -> None:
        global ACTIVE_JOB, LAST_COMPLETED
        while True:
            job: dict[str, Any] | None = None
            with JOB_LOCK:
                if JOB_QUEUE:
                    job = JOB_QUEUE.popleft()
                    ACTIVE_JOB = {
                        "kind": job["kind"],
                        "title": job["title"],
                        "zukaku_ids": job["zukaku_ids"],
                        "preview": job["preview"],
                        "stage": "init",
                        "message": "ビルドを開始しています...",
                        "percent": 1,
                        "started_at": time.time(),
                    }
            if job is None:
                time.sleep(0.25)
                continue

            def _progress(ev: dict[str, Any]) -> None:
                with JOB_LOCK:
                    if ACTIVE_JOB is not None:
                        ACTIVE_JOB["stage"] = ev.get("stage", ACTIVE_JOB["stage"])
                        ACTIVE_JOB["message"] = ev.get("message", ACTIVE_JOB["message"])
                        if "percent" in ev:
                            ACTIVE_JOB["percent"] = int(ev["percent"])

            try:
                if job["kind"] == "single":
                    zid = job["zukaku_ids"][0]
                    z = ZUKAKU_BY_ID[zid]
                    with JOB_LOCK:
                        BUILD_ERRORS.pop(zid, None)
                    res = img_builder.build_zukaku_img(
                        z,
                        output_path=None,
                        fetch_missing=True,
                        preview=job["preview"],
                        lang=job.get("lang", "ja"),
                        progress_cb=_progress,
                    )
                    with JOB_LOCK:
                        LAST_COMPLETED = {
                            "ok": True,
                            "kind": "single",
                            "title": job["title"],
                            "filename": res["img_filename"],
                            "size_bytes": res["size_bytes"],
                            "elapsed_sec": res["elapsed_sec"],
                            "family_id": res["family_id"],
                            "url": f"/api/download/{quote(res['img_filename'])}",
                            "finished_at": int(time.time()),
                        }
                else:
                    sheets = [ZUKAKU_BY_ID[zid] for zid in job["zukaku_ids"] if zid in ZUKAKU_BY_ID]
                    with JOB_LOCK:
                        BUILD_ERRORS.pop("_bundle", None)
                    out_path = OUTPUT_IMG_DIR / f"{job['bundle_stem']}.img"
                    res = img_builder.build_bundle_img(
                        sheets,
                        out_path,
                        bundle_name=job["bundle_desc"],
                        fetch_missing=True,
                        preview=job["preview"],
                        lang=job.get("lang", "ja"),
                        progress_cb=_progress,
                    )
                    with JOB_LOCK:
                        LAST_COMPLETED = {
                            "ok": True,
                            "kind": "bundle",
                            "title": job["title"],
                            "filename": res["img_filename"],
                            "size_bytes": res["size_bytes"],
                            "elapsed_sec": res["elapsed_sec"],
                            "family_id": res["family_id"],
                            "sheet_count": res["sheet_count"],
                            "url": f"/api/download/{quote(res['img_filename'])}",
                            "finished_at": int(time.time()),
                        }
            except Exception as exc:
                err_msg = str(exc)
                with JOB_LOCK:
                    if job["kind"] == "single":
                        BUILD_ERRORS[job["zukaku_ids"][0]] = err_msg
                    else:
                        BUILD_ERRORS["_bundle"] = err_msg
                    LAST_COMPLETED = {
                        "ok": False,
                        "kind": job["kind"],
                        "title": job["title"],
                        "error": err_msg,
                        "finished_at": int(time.time()),
                    }
            finally:
                with JOB_LOCK:
                    ACTIVE_JOB = None

    threading.Thread(target=loop, daemon=True).start()


def enqueue_single_build(zid: str, preview: str | None = None, lang: str = "ja") -> dict[str, Any]:
    _ensure_worker_thread()
    norm_lang = "en" if str(lang).strip().lower() == "en" else "ja"
    z = ZUKAKU_BY_ID[zid]
    with JOB_LOCK:
        if ACTIVE_JOB and ACTIVE_JOB["kind"] == "single" and zid in ACTIVE_JOB["zukaku_ids"] and ACTIVE_JOB.get("lang", "ja") == norm_lang:
            return {"ok": True, "status": "already_building", "id": zid}
        for qj in JOB_QUEUE:
            if qj["kind"] == "single" and zid in qj["zukaku_ids"] and qj.get("lang", "ja") == norm_lang:
                return {"ok": True, "status": "already_queued", "id": zid}
        lang_tag = " [EN]" if norm_lang == "en" else ""
        JOB_QUEUE.append({
            "kind": "single",
            "title": f"{z['name']} ({z['region']} {z['go']}-{z['ban']}){lang_tag}",
            "zukaku_ids": [zid],
            "preview": preview,
            "lang": norm_lang,
        })
    return {"ok": True, "status": "queued", "id": zid, "lang": norm_lang}


def _sanitize_ascii_stem(raw: str, fallback: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", raw.strip()).strip("_").lower()
    if s.endswith("_img"):
        s = s[:-4].rstrip("_")
    return (s or fallback)[:56]


def enqueue_bundle_build(zids: list[str], custom_name: str = "", preview: str | None = None, lang: str = "ja") -> dict[str, Any]:
    _ensure_worker_thread()
    norm_lang = "en" if str(lang).strip().lower() == "en" else "ja"
    sheets = [ZUKAKU_BY_ID[zid] for zid in zids if zid in ZUKAKU_BY_ID]
    if not sheets:
        raise ValueError("No valid zukaku selected")
    default_stem = f"gsi_bundle_{sheets[0]['img_stem']}" + (f"_plus{len(sheets)-1}" if len(sheets) > 1 else "")
    if norm_lang == "en":
        default_stem += "_en"
    bundle_stem = _sanitize_ascii_stem(custom_name, default_stem)
    if norm_lang == "en" and not bundle_stem.endswith("_en"):
        bundle_stem = f"{bundle_stem[:53]}_en"
    bundle_desc = f"GSI {bundle_stem}"[:44]
    lang_tag = " [EN]" if norm_lang == "en" else ""
    with JOB_LOCK:
        JOB_QUEUE.append({
            "kind": "bundle",
            "title": f"結合 ({len(sheets)} 図郭){lang_tag}: {bundle_stem}.img",
            "zukaku_ids": [s["id"] for s in sheets],
            "bundle_stem": bundle_stem,
            "bundle_desc": bundle_desc,
            "preview": preview,
            "lang": norm_lang,
        })
    return {"ok": True, "status": "queued", "count": len(sheets), "stem": bundle_stem, "lang": norm_lang}


def enrich_zukaku(
    z: dict[str, Any],
    built_map: dict[str, dict[str, Any]],
    selected: set[str],
    building_ids: set[str],
    queued_ids: set[str],
) -> dict[str, Any]:
    zid = z["id"]
    info = built_map.get(zid)
    return {
        **z,
        "built": info is not None,
        "building": zid in building_ids,
        "queued": zid in queued_ids,
        "selected": zid in selected,
        "size_bytes": info["size_bytes"] if info else 0,
        "updated_at": info["updated_at"] if info else 0,
        "built_filename": info["filename"] if info else z["img_filename"],
        "built_preview_tag": info["preview_tag"] if info else None,
        "built_files": info["files"] if info else [],
        "error": BUILD_ERRORS.get(zid),
    }


def get_overview() -> dict[str, Any]:
    built_map = scan_built_imgs()
    selected = load_selected_ids()
    building_ids, queued_ids = _active_and_queued_ids()
    active_job, queue, last_completed = _job_snapshot()
    files = list_output_files()

    built_by_reg: dict[str, int] = {}
    sel_by_reg: dict[str, int] = {}
    for zid in built_map:
        z = ZUKAKU_BY_ID.get(zid)
        if z:
            rc = z["region_code"]
            built_by_reg[rc] = built_by_reg.get(rc, 0) + 1
    for zid in selected:
        z = ZUKAKU_BY_ID.get(zid)
        if z:
            rc = z["region_code"]
            sel_by_reg[rc] = sel_by_reg.get(rc, 0) + 1

    return {
        "output_dir": str(OUTPUT_IMG_DIR),
        "family_id": FAMILY_ID,
        "family_id_en": FAMILY_ID_EN,
        "code_page": CODE_PAGE,
        "code_page_en": CODE_PAGE_EN,
        "copyright": COPYRIGHT_MSG,
        "copyright_en": COPYRIGHT_MSG_EN,
        "source_zoom": SOURCE_TILE_ZOOM,
        "cached_pbf_count": _count_cached_pbf(),
        "env": _check_environment(),
        "total_regions": len(REGIONS_LIST),
        "total_zukaku": len(ZUKAKU_LIST),
        "built_count": len(built_map),
        "selected_count": len(selected),
        "output_file_count": len(files),
        "building_ids": sorted(building_ids),
        "queued_ids": sorted(queued_ids),
        "building_any": active_job is not None or len(queue) > 0,
        "active_job": active_job,
        "queue": queue,
        "last_completed": last_completed,
        "bundle_error": BUILD_ERRORS.get("_bundle"),
        "block_order": BLOCK_ORDER,
        "regions": [
            {
                **r,
                "built_count": built_by_reg.get(r["code"], 0),
                "selected_count": sel_by_reg.get(r["code"], 0),
            }
            for r in REGIONS_LIST
        ],
    }


def get_map_grid() -> dict[str, Any]:
    """Return compact metadata for all 4,434 zukaku sheets for the interactive canvas map."""
    built_map = scan_built_imgs()
    selected = load_selected_ids()
    building_ids, queued_ids = _active_and_queued_ids()
    # Compact array per sheet: [id, name, kana, region, go, ban, lat_min, lon_min, lat_max, lon_max, img_filename, flags]
    # flags bitmask: 1=built, 2=selected, 4=building, 8=queued
    rows: list[list[Any]] = []
    for z in ZUKAKU_LIST:
        zid = z["id"]
        flags = 0
        if zid in built_map:
            flags |= 1
        if zid in selected:
            flags |= 2
        if zid in building_ids:
            flags |= 4
        if zid in queued_ids:
            flags |= 8
        rows.append([
            zid,
            z["name"],
            z.get("kana") or "",
            z["region"],
            z["go"],
            z["ban"],
            round(float(z["lat_min"]), 5),
            round(float(z["lon_min"]), 5),
            round(float(z["lat_max"]), 5),
            round(float(z["lon_max"]), 5),
            built_map[zid]["filename"] if zid in built_map else z["img_filename"],
            flags,
            z["name_en"],
            z["region_en"],
        ])
    return {"count": len(rows), "sheets": rows}


def query_zukaku(region_code: str = "", q: str = "", flt: str = "", limit: int = 0, offset: int = 0) -> dict[str, Any]:
    built_map = scan_built_imgs()
    selected = load_selected_ids()
    building_ids, queued_ids = _active_and_queued_ids()
    source = ZUKAKU_BY_REGION.get(region_code, []) if region_code else ZUKAKU_LIST
    ql = q.strip().lower()
    matched = []
    for z in source:
        zid = z["id"]
        if flt == "built" and zid not in built_map and zid not in building_ids and zid not in queued_ids:
            continue
        if flt == "selected" and zid not in selected:
            continue
        if ql:
            official_idx = f"{z['region']}:{z['go']}-{z['ban']} {z['region']} {z['go']}-{z['ban']} {z['region_en']} {z['go']}-{z['ban']}"
            hay = f"{z['name']} {z['name_en']} {z['kana']} {z['region']} {z['region_en']} {zid} {z['img_stem']} {official_idx}".lower()
            if ql not in hay:
                continue
        matched.append(z)

    if ql and not region_code:
        matched.sort(
            key=lambda z: (
                0 if ql in (z["name"].lower(), z["name_en"].lower(), z["kana"].lower()) else
                1 if z["name"].lower().startswith(ql) or z["name_en"].lower().startswith(ql) or z["kana"].lower().startswith(ql) else 2,
                0 if z["id"] in built_map else 1,
                z["region_code"],
                z["go"],
                z["ban"],
            )
        )
    total = len(matched)
    off = max(0, offset)
    if limit > 0:
        matched = matched[off : off + limit]
    elif off > 0:
        matched = matched[off:]
    return {
        "region": REGIONS_BY_CODE.get(region_code) if region_code else None,
        "total_matched": total,
        "offset": off,
        "limit": limit,
        "building_any": bool(building_ids or queued_ids),
        "items": [enrich_zukaku(z, built_map, selected, building_ids, queued_ids) for z in matched],
    }


def open_output_directory() -> None:
    OUTPUT_IMG_DIR.mkdir(parents=True, exist_ok=True)
    sysname = platform.system()
    if sysname == "Windows":
        os.startfile(str(OUTPUT_IMG_DIR))  # type: ignore[attr-defined]
    elif sysname == "Darwin":
        subprocess.Popen(["open", str(OUTPUT_IMG_DIR)])
    else:
        subprocess.Popen(["xdg-open", str(OUTPUT_IMG_DIR)])


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, obj: Any, status: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, text: str) -> None:
        raw = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict[str, Any]:
        clen = int(self.headers.get("Content-Length", "0") or 0)
        if clen <= 0:
            return {}
        body = self.rfile.read(clen)
        return json.loads(body.decode("utf-8")) if body else {}

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            if not UI_HTML_PATH.exists():
                self._send_json({"error": f"UI template not found: {UI_HTML_PATH}"}, 500)
                return
            self._send_html(UI_HTML_PATH.read_text(encoding="utf-8"))
            return

        if path == "/api/overview":
            self._send_json(get_overview())
            return

        if path == "/api/map_grid":
            self._send_json(get_map_grid())
            return

        if path == "/api/files":
            self._send_json({"output_dir": str(OUTPUT_IMG_DIR), "files": list_output_files()})
            return

        if path == "/api/zukaku":
            self._send_json(
                query_zukaku(
                    region_code=qs.get("region", [""])[0],
                    q=qs.get("q", [""])[0],
                    flt=qs.get("filter", [""])[0],
                    limit=int(qs.get("limit", ["0"])[0] or 0),
                    offset=int(qs.get("offset", ["0"])[0] or 0),
                )
            )
            return

        if path.startswith("/api/download/"):
            fname = pathlib.Path(unquote(path[len("/api/download/") :])).name
            fpath = (OUTPUT_IMG_DIR / fname).resolve()
            if fpath.parent != OUTPUT_IMG_DIR.resolve() or not fpath.exists() or fpath.suffix.lower() != ".img":
                self._send_json({"error": "File not found"}, 404)
                return
            size = fpath.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{quote(fname)}"')
            self.send_header("Content-Length", str(size))
            self.end_headers()
            with fpath.open("rb") as fp:
                shutil.copyfileobj(fp, self.wfile, length=256 * 1024)
            return

        self._send_json({"error": "Not found"}, 404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            payload = self._read_json_body()
        except Exception:
            self._send_json({"error": "Invalid JSON body"}, 400)
            return

        if path.startswith("/api/build/"):
            zid = unquote(path[len("/api/build/") :])
            if zid not in ZUKAKU_BY_ID:
                self._send_json({"error": "Unknown zukaku"}, 404)
                return
            raw_prev = payload.get("preview")
            preview_opt = "auto" if raw_prev is True else (str(raw_prev) if isinstance(raw_prev, str) and raw_prev else None)
            lang_opt = "en" if str(payload.get("lang") or "ja").lower() == "en" else "ja"
            self._send_json(enqueue_single_build(zid, preview=preview_opt, lang=lang_opt))
            return

        if path.startswith("/api/select/"):
            zid = unquote(path[len("/api/select/") :])
            if zid not in ZUKAKU_BY_ID:
                self._send_json({"error": "Unknown zukaku"}, 404)
                return
            sel = load_selected_ids()
            if payload.get("selected"):
                sel.add(zid)
            else:
                sel.discard(zid)
            save_selected_ids(sel)
            self._send_json({"ok": True, "selected_count": len(sel)})
            return

        if path == "/api/select_batch":
            sel = load_selected_ids()
            if payload.get("clear"):
                sel.clear()
            else:
                ids = payload.get("ids") or []
                add_flag = bool(payload.get("selected", True))
                for zid in ids:
                    if zid in ZUKAKU_BY_ID:
                        if add_flag:
                            sel.add(zid)
                        else:
                            sel.discard(zid)
            save_selected_ids(sel)
            self._send_json({"ok": True, "selected_count": len(sel)})
            return

        if path == "/api/build_bundle":
            sel = sorted(load_selected_ids())
            if not sel:
                self._send_json({"error": "結合する図郭が選択されていません"}, 400)
                return
            raw_prev = payload.get("preview")
            preview_opt = "auto" if raw_prev is True else (str(raw_prev) if isinstance(raw_prev, str) and raw_prev else None)
            lang_opt = "en" if str(payload.get("lang") or "ja").lower() == "en" else "ja"
            custom_name = str(payload.get("name") or "")
            self._send_json(enqueue_bundle_build(sel, custom_name=custom_name, preview=preview_opt, lang=lang_opt))
            return

        if path.startswith("/api/delete_file/"):
            fname = pathlib.Path(unquote(path[len("/api/delete_file/") :])).name
            fpath = (OUTPUT_IMG_DIR / fname).resolve()
            if fpath.parent != OUTPUT_IMG_DIR.resolve() or not fpath.exists() or fpath.suffix.lower() != ".img":
                self._send_json({"error": "File not found"}, 404)
                return
            fpath.unlink()
            self._send_json({"ok": True, "deleted": fname})
            return

        if path == "/api/open_output_dir":
            try:
                open_output_directory()
                self._send_json({"ok": True, "output_dir": str(OUTPUT_IMG_DIR)})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return

        self._send_json({"error": "Not found"}, 404)

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep console clean (suppress frequent 200 overview polling spam)
        msg = fmt % args
        if "/api/overview" in msg and " 200 " in msg:
            return
        print(f"[{time.strftime('%H:%M:%S')}] {msg}")


class _ExclusiveHTTPServer(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR allows a second process to silently bind to the same port
    # while requests keep hitting the older process. Disabling it catches stale servers cleanly.
    allow_reuse_address = platform.system() != "Windows"


def main() -> None:
    parser = argparse.ArgumentParser(description="GSI Vector -> Garmin .img Local Browser UI Server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8766, help="Port number (default: 8766)")
    parser.add_argument("--lang", choices=["ja", "en"], default="ja", help="Initial browser UI language (default: ja)")
    parser.add_argument("--en", action="store_true", help="Shorthand for --lang en (launch in English mode)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser on startup")
    args = parser.parse_args()

    init_lang = "en" if (args.en or args.lang == "en") else "ja"
    OUTPUT_IMG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        server = _ExclusiveHTTPServer((args.host, args.port), Handler)
    except OSError as exc:
        print(f"ERROR: Port {args.port} is already in use ({exc}).")
        print("  Stop any running `server/server.py` terminal first, or pass `--port 8767`.")
        sys.exit(1)
    url = f"http://{args.host}:{args.port}/" + ("?lang=en" if init_lang == "en" else "")
    env = _check_environment()
    print(f"GSI Garmin .img Builder Server running at {url}")
    print(f"  Language   : {init_lang}")
    print(f"  Output dir : {OUTPUT_IMG_DIR}")
    print(f"  Java       : {'OK' if env['java_ok'] else 'MISSING'} ({env['java_version']})")
    print(f"  mkgmap.jar : {'OK' if env['mkgmap_ok'] else 'MISSING'} ({env['mkgmap_path']})")
    print("  Press Ctrl+C to stop.")

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
