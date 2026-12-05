"""Génère build/icon.png (icône de l'application) sans dépendance externe.

Dessin industriel : fond anthracite, cadre cyan, voies et monogramme H.
"""
from __future__ import annotations

import os
import struct
import zlib

SIZE = 512
BG = (14, 20, 25, 255)
PANEL = (18, 27, 34, 255)
FRAME = (47, 168, 200, 255)
RAIL = (86, 112, 128, 255)
WHITE = (226, 236, 242, 255)
CYAN = (85, 208, 227, 255)


def canvas() -> list[list[tuple[int, int, int, int]]]:
    return [[BG for _ in range(SIZE)] for _ in range(SIZE)]


def rect(px, x0, y0, x1, y1, color, radius: int = 0) -> None:
    for y in range(max(0, y0), min(SIZE, y1)):
        for x in range(max(0, x0), min(SIZE, x1)):
            if radius:
                dx = min(x - x0, x1 - 1 - x)
                dy = min(y - y0, y1 - 1 - y)
                if dx < radius and dy < radius:
                    if (radius - dx) ** 2 + (radius - dy) ** 2 > radius ** 2:
                        continue
            px[y][x] = color


def main() -> int:
    px = canvas()
    rect(px, 18, 18, SIZE - 18, SIZE - 18, PANEL, 54)
    # Cadre extérieur
    rect(px, 18, 18, SIZE - 18, 26, FRAME, 4)
    rect(px, 18, SIZE - 26, SIZE - 18, SIZE - 18, FRAME, 4)
    rect(px, 18, 18, 26, SIZE - 18, FRAME, 4)
    rect(px, SIZE - 26, 18, SIZE - 18, SIZE - 18, FRAME, 4)

    # Voies schématiques
    rect(px, 74, 352, SIZE - 74, 360, RAIL)
    rect(px, 74, 392, SIZE - 74, 400, RAIL)
    for x in range(96, SIZE - 90, 44):
        rect(px, x, 342, x + 10, 410, (48, 66, 78, 255))

    # Monogramme H
    rect(px, 150, 116, 196, 300, WHITE, 6)
    rect(px, 316, 116, 362, 300, WHITE, 6)
    rect(px, 150, 190, 362, 228, WHITE, 4)

    # Voyant d'exploitation
    rect(px, 348, 66, 376, 94, CYAN, 14)

    os.makedirs(os.path.join(os.path.dirname(__file__), "..", "build"), exist_ok=True)
    out = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "build", "icon.png"))
    raw = bytearray()
    for row in px:
        raw.append(0)
        for pixel in row:
            raw.extend(pixel)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (struct.pack(">I", len(payload)) + tag + payload +
                struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) +
           chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))
    with open(out, "wb") as handle:
        handle.write(png)
    print(f"icône écrite : {out} ({len(png)} octets)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
