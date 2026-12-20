"""Zero-dependency Garmin .img FAT directory inspector for verifying built .img files."""

from __future__ import annotations

import pathlib
import struct
import sys


def inspect_img(path: pathlib.Path) -> None:
    data = path.read_bytes()
    if len(data) < 0x600:
        raise ValueError("File too small to be a valid Garmin .img")

    xor_byte = data[0]
    if xor_byte != 0:
        data = bytes(b ^ xor_byte for b in data[:0x10000])

    # Header fields (standard Garmin IMG)
    e1 = data[0x61]
    e2 = data[0x62]
    block_size = 1 << (e1 + e2)
    desc1 = data[0x49:0x5D].decode("ascii", errors="replace").strip("\x00 ")
    desc2 = data[0x65:0x83].decode("ascii", errors="replace").strip("\x00 ")
    sig = data[0x10:0x17].decode("ascii", errors="replace")

    print(f"File: {path} ({path.stat().st_size:,} bytes)")
    print(f"  Signature: {sig!r} | BlockSize: {block_size} | Desc: {desc1!r} {desc2!r}")

    # FAT starts at 0x600 (512-byte entries)
    pos = 0x600
    subfiles: list[tuple[str, str, int, list[int]]] = []
    by_key: dict[tuple[str, str], list[int]] = {}
    sizes: dict[tuple[str, str], int] = {}
    order: list[tuple[str, str]] = []
    while pos + 512 <= len(data):
        entry = data[pos : pos + 512]
        pos += 512
        flag = entry[0]
        if flag == 0:
            break
        if flag != 1:
            continue
        name = entry[1:9].decode("ascii", errors="replace").strip("\x00 ")
        ext = entry[9:12].decode("ascii", errors="replace").strip("\x00 ")
        size = struct.unpack("<I", entry[12:16])[0]
        part = struct.unpack("<H", entry[16:18])[0]
        blocks = [b for b in (struct.unpack("<H", entry[p : p + 2])[0] for p in range(0x20, 0x200, 2)) if b != 0xFFFF]
        key = (name, ext)
        if key not in by_key:
            by_key[key] = []
            order.append(key)
        if part == 0:
            sizes[key] = size
        by_key[key].extend(blocks)

    for key in order:
        subfiles.append((key[0], key[1], sizes.get(key, 0), by_key[key]))

    print(f"  Subfiles ({len(subfiles)}):")
    for name, ext, size, blocks in subfiles:
        extra = ""
        if ext == "TRE" and blocks:
            tre = data[blocks[0] * block_size : blocks[0] * block_size + min(size, 0x50)]
            if len(tre) >= 0x42:
                flags = tre[0x3F]
                prio = tre[0x40]
                is_trans = bool(flags & 0x02)
                extra = f"  [draw-priority={prio}, transparent={is_trans}, flags=0x{flags:02x}]"
        print(f"    {name}.{ext:<3s}  {size:>10,} bytes{extra}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python tests/inspect_img.py <file.img>")
        sys.exit(1)
    inspect_img(pathlib.Path(sys.argv[1]))
