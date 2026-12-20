#!/usr/bin/env python3
"""Download and extract mkgmap (GPL, external tool) into vendor/mkgmap/.

Zero external Python dependencies (Python 3 stdlib only, Windows/macOS/Linux).
Usage:
  python tools/setup_mkgmap.py
  python tools/setup_mkgmap.py --force
"""

from __future__ import annotations

import argparse
import pathlib
import shutil
import sys
import urllib.request
import zipfile

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
VENDOR_DIR = PROJECT_ROOT / "vendor"
MKGMAP_DIR = VENDOR_DIR / "mkgmap"
MKGMAP_URL = "https://www.mkgmap.org.uk/download/mkgmap-latest.zip"
USER_AGENT = "gsi-garmin-map-setup/1.0"


def _existing_jar() -> pathlib.Path | None:
    direct = MKGMAP_DIR / "mkgmap.jar"
    if direct.exists():
        return direct
    for candidate in sorted(MKGMAP_DIR.glob("mkgmap-*/mkgmap.jar"), reverse=True):
        return candidate
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Download and extract mkgmap into vendor/mkgmap/")
    parser.add_argument("--url", default=MKGMAP_URL, help=f"mkgmap zip URL (default: {MKGMAP_URL})")
    parser.add_argument("--force", action="store_true", help="Re-download even if mkgmap.jar already exists")
    args = parser.parse_args()

    existing = _existing_jar()
    if existing and not args.force:
        print(f"Already installed: {existing}")
        return

    VENDOR_DIR.mkdir(parents=True, exist_ok=True)
    MKGMAP_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = VENDOR_DIR / "mkgmap-latest.zip"

    print(f"Downloading {args.url} ...")
    req = urllib.request.Request(args.url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp, zip_path.open("wb") as fp:
        shutil.copyfileobj(resp, fp)

    print(f"Extracting into {MKGMAP_DIR} ...")
    target_root = MKGMAP_DIR.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            dest = (target_root / member.filename).resolve()
            if not str(dest).startswith(str(target_root)):
                raise RuntimeError(f"Refusing unsafe zip member path: {member.filename}")
        zf.extractall(MKGMAP_DIR)

    zip_path.unlink(missing_ok=True)
    jar = _existing_jar()
    if not jar:
        print("ERROR: Extracted archive did not contain mkgmap.jar", file=sys.stderr)
        raise SystemExit(1)

    print(f"OK: Installed {jar}")


if __name__ == "__main__":
    main()
