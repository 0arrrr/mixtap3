#!/usr/bin/env python3
"""Rasterise assets/logo.svg into the pixel grids the installer draws.

Usage (from the repository root): python3 cli/assets/gen_logo.py

Needs `rsvg-convert`. Writes cli/assets/logo_large.rgba and logo_small.rgba:
two little-endian u16 values (width, height) followed by width*height RGBA
bytes, not premultiplied. The height is always even because the installer
prints two pixel rows per terminal row.
"""
import struct
import subprocess
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIZES = {"large": (94, 24), "small": (70, 18)}


def decode_png(data):
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, width, height = 8, b"", 0, 0
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", body)
            assert (depth, color, interlace) == (8, 6, 0), "expected 8-bit RGBA"
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    raw = zlib.decompress(idat)
    stride = width * 4
    rows, prev = [], bytearray(stride)
    for y in range(height):
        kind = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - 4] if i >= 4 else 0
            b = prev[i]
            c = prev[i - 4] if i >= 4 else 0
            if kind == 1:
                line[i] = (line[i] + a) & 255
            elif kind == 2:
                line[i] = (line[i] + b) & 255
            elif kind == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif kind == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if pa <= pb and pa <= pc else b if pb <= pc else c
                line[i] = (line[i] + pred) & 255
        rows.append(line)
        prev = line
    return width, height, b"".join(rows)


for name, (w, h) in SIZES.items():
    png = subprocess.run(
        ["rsvg-convert", "-w", str(w), "-h", str(h), str(ROOT / "assets/logo.svg")],
        check=True, capture_output=True,
    ).stdout
    pw, ph, pixels = decode_png(png)
    assert (pw, ph) == (w, h) and h % 2 == 0, (pw, ph)
    out = ROOT / f"cli/assets/logo_{name}.rgba"
    out.write_bytes(struct.pack("<HH", w, h) + pixels)
    print(f"{out.relative_to(ROOT)}: {w}x{h}", file=sys.stderr)
