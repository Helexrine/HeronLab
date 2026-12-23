"""生成 HeronLab 的程序图标（icon.png、icon.ico）和界面左上角的鹭标志（heron-mark.svg）。

鹭由三角形、半圆和直线组成，形状只在这里定义一次。只用标准库，直接按到线条的距离计算抗锯齿。
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICONS_DIR = ROOT / "src-tauri" / "icons"
MARK_SVG = ROOT / "frontend" / "src" / "assets" / "brand" / "heron-mark.svg"

BACKGROUND = (10, 29, 71)  # #0A1D47
LINE = (255, 253, 247)  # #FFFDF7
HEAD = (255, 183, 3)  # #FFB703

Point = tuple[float, float]

# 相邻图形的中心线相距 11.2，线宽 6.5 时可见空隙约为线宽的 0.72 倍。
# 腹部与脚是相似三角形；脖子连接头部后端点与身体半圆的端点。
HEAD_SHAPE: list[Point] = [(47, 29), (65.5, 9), (95, 29)]
NECK: list[Point] = [(47, 29), (75.5, 72)]
BODY_CHORD: tuple[Point, Point] = ((18, 85), (75.5, 72))
BELLY: list[Point] = [(26.03, 94.67), (76.07, 83.35), (42.53, 124.67)]
BACK_LEG: list[Point] = [(15.49, 98.75), (34.16, 132.69), (9.5, 171)]
FRONT_LEG: list[Point] = [(42.53, 124.67), (64.7, 164.97)]
FOOT: list[Point] = [(64.7, 164.97), (60.72, 178.79), (82.26, 178.79)]

LINE_WIDTH = 6.5
MARK_LINE_WIDTH = 7.0  # 界面里显示得小，略加粗
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def closed(points: list[Point]) -> list[Point]:
    return [*points, points[0]]


def body_outline(steps: int = 48) -> list[Point]:
    (x0, y0), (x1, y1) = BODY_CHORD
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    radius = math.dist(*BODY_CHORD) / 2
    start = math.atan2(y0 - cy, x0 - cx)
    arc = [
        (cx + radius * math.cos(start + math.pi * i / steps), cy + radius * math.sin(start + math.pi * i / steps))
        for i in range(steps + 1)
    ]
    return closed(arc)


def view(size: int) -> tuple[float, float, float, list[list[Point]]]:
    """返回 (缩放, x 偏移, y 偏移, 白色线条)，坐标以 256 为画布。"""
    if size <= 16:
        # 16 像素放不下整只鹭，只取头、脖子和身体。
        return 3.0, -43.0, 4.0, [NECK, body_outline()]
    top = HEAD_SHAPE[1][1] - LINE_WIDTH / 2
    bottom = FOOT[1][1] + LINE_WIDTH / 2
    scale = 244 / (bottom - top)
    lines = [NECK, FRONT_LEG, body_outline(), closed(BELLY), closed(BACK_LEG), closed(FOOT)]
    return scale, 128 - scale * 52, 6 - scale * top, lines


def segments(lines: list[list[Point]]) -> list[tuple[Point, Point]]:
    return [pair for line in lines for pair in zip(line, line[1:])]


def coverage(x: float, y: float, segs: list[tuple[Point, Point]], pixel: float) -> float:
    """线条对一个像素的覆盖比例；x、y 与 pixel 使用鹭的坐标单位。"""
    best = math.inf
    for (ax, ay), (bx, by) in segs:
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, (x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2)
    return max(0.0, min(1.0, (LINE_WIDTH / 2 - math.sqrt(best)) / pixel + 0.5))


def render(size: int) -> bytes:
    """返回 size×size 的 RGBA 像素。"""
    scale, tx, ty, lines = view(size)
    pixel = 256 / size / scale
    white, yellow = segments(lines), segments([closed(HEAD_SHAPE)])
    out = bytearray()
    for row in range(size):
        y = ((row + 0.5) * 256 / size - ty) / scale
        for col in range(size):
            x = ((col + 0.5) * 256 / size - tx) / scale
            color = BACKGROUND
            for ink, segs in ((LINE, white), (HEAD, yellow)):
                a = coverage(x, y, segs, pixel)
                color = tuple(round(c + (i - c) * a) for c, i in zip(color, ink))
            out += bytes((*color, 255))
    return bytes(out)


def make_png(size: int) -> bytes:
    pixels = render(size)
    raw = b"".join(b"\x00" + pixels[y * size * 4 : (y + 1) * size * 4] for y in range(size))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def make_ico(images: dict[int, bytes]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries = b""
    for size, png in images.items():
        side = size % 256  # 256 在 ICO 中写作 0
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
    return header + entries + b"".join(images.values())


def mark_svg() -> str:
    def path(points: list[Point], close: bool = True) -> str:
        return "M" + "L".join(f"{x:g} {y:g}" for x, y in points) + ("Z" if close else "")

    (x0, y0), (x1, y1) = BODY_CHORD
    radius = math.dist(*BODY_CHORD) / 2
    white = "".join(
        [
            path(NECK, False),
            path(FRONT_LEG, False),
            f"M{x0:g} {y0:g}A{radius:.2f} {radius:.2f} 0 0 1 {x1:g} {y1:g}Z",
            path(BELLY),
            path(BACK_LEG),
            path(FOOT),
        ]
    )
    half = MARK_LINE_WIDTH / 2
    left, top = BACK_LEG[2][0] - half, HEAD_SHAPE[1][1] - half
    width, height = HEAD_SHAPE[2][0] + half - left, FOOT[1][1] + half - top

    def rgb(color: tuple[int, int, int]) -> str:
        return "#%02x%02x%02x" % color

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{left:g} {top:g} {width:g} {height:g}" fill="none" '
        f'stroke-width="{MARK_LINE_WIDTH:g}" stroke-linejoin="round" stroke-linecap="round">\n'
        f'  <path stroke="{rgb(LINE)}" d="{white}"/>\n'
        f'  <path stroke="{rgb(HEAD)}" d="{path(HEAD_SHAPE)}"/>\n'
        "</svg>\n"
    )


def main() -> None:
    images = {size: make_png(size) for size in ICO_SIZES}
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    (ICONS_DIR / "icon.png").write_bytes(images[256])
    (ICONS_DIR / "icon.ico").write_bytes(make_ico(images))
    MARK_SVG.parent.mkdir(parents=True, exist_ok=True)
    MARK_SVG.write_text(mark_svg(), encoding="utf-8", newline="\n")
    print(f"[HeronLab] Generated icons in {ICONS_DIR} and {MARK_SVG}")


if __name__ == "__main__":
    main()
