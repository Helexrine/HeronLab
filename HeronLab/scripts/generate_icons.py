"""Generate geometric Cloisonne Blue + Sunset Yellow PNG and ICO app icons for HeronLab."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

ICONS_DIR = Path(__file__).resolve().parents[1] / "src-tauri" / "icons"


def make_png(size: int) -> bytes:
    """Create an RGBA PNG matching HeronLab's geometric brand mark."""
    border_outer = (11, 40, 102, 255)   # #0B2866
    accent = (255, 183, 3, 255)         # #FFB703
    canvas = (20, 70, 160, 255)         # #1446A0
    ivory = (255, 253, 247, 255)        # #FFFDF7

    raw = bytearray()
    for y in range(size):
        raw.append(0)  # filter type 0
        ny = y / size
        for x in range(size):
            nx = x / size
            # Outer deep blue border (8% frame)
            if nx < 0.08 or nx >= 0.92 or ny < 0.08 or ny >= 0.92:
                px = border_outer
            # Inner geometric square border
            elif 0.28 <= nx < 0.72 and 0.28 <= ny < 0.72:
                if nx < 0.35 or nx >= 0.65 or ny < 0.35 or ny >= 0.65:
                    px = border_outer
                elif 0.45 <= nx < 0.55 and 0.45 <= ny < 0.55:
                    px = ivory
                else:
                    px = canvas
            else:
                px = accent
            raw.extend(px)

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), 9)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_ico(png_256: bytes) -> bytes:
    """Wrap a 256x256 PNG inside a valid Windows ICO container."""
    header = struct.pack("<HHH", 0, 1, 1)  # reserved, type=ICO, count=1
    entry = struct.pack(
        "<BBBBHHII",
        0,   # width 0 => 256
        0,   # height 0 => 256
        0,   # color count
        0,   # reserved
        1,   # planes
        32,  # bpp
        len(png_256),
        6 + 16,  # offset
    )
    return header + entry + png_256


def main() -> None:
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    png_256 = make_png(256)
    (ICONS_DIR / "icon.png").write_bytes(png_256)
    (ICONS_DIR / "icon.ico").write_bytes(make_ico(png_256))
    print(f"[HeronLab] Generated icons in {ICONS_DIR}")


if __name__ == "__main__":
    main()
