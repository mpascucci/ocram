"""Draw OCRAM's icon and write it as package data (ocram/icons/): ocram.png (1024 px), ocram.ico (Windows, the
shortcuts), ocram.icns (Mac, the app bundle), favicon.png (64 px, the app's pages). Run by hand when the design
changes; the files are committed, the app never runs this.

    python -m ocram.make_icon [--out <folder>]

The design: three columns in the sections' colours (Create, Grade, Aggregate results), blended at their
boundaries (BLEND), in a rounded square;
a white "A+" in front, drawn as marker strokes (curved, thicker in the middle, round ends: no font needed),
raised by two shadows (a tight one, a wide diffused one). OpenCV draws it; the .ico and .icns containers are written here (PNG images inside)."""

import argparse
import struct
from pathlib import Path

import cv2
import numpy as np

SIZE = 1024
SS = 4                      # supersampling: drawn at 4x, then reduced (smooth edges)
COLUMNS = ["#ea580c", "#1565c0", "#2e7d32"]   # theme.ORANGE, BLUE, GREEN: Create, Grade, Aggregate results
BLEND = 0.18                # each boundary between columns blends over this share of the side (0: a neat jump)
RADIUS = 0.18               # the corners, a share of the side
# the strokes, in the 1024 square: (start, control, end) of a quadratic curve, and the pen's width at its middle
STROKES = [
    ((268, 790), (330, 520), (468, 236), 92),   # A, left leg (up)
    ((468, 236), (560, 520), (604, 782), 88),   # A, right leg (down)
    ((330, 588), (450, 560), (586, 548), 74),   # A, the bar
    ((786, 318), (772, 450), (774, 604), 80),   # +, down
    ((664, 470), (780, 452), (904, 444), 80),   # +, across
]
# the shadows under the letters, for a relief: offset x, y, blur sigma (px at 1024), opacity; a tight one where
# they touch the surface, a wide soft one under them
SHADOWS = [(5, 9, 6, 0.45), (16, 28, 28, 0.55)]


def hex_bgr(colour: str) -> tuple[int, int, int]:
    r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return b, g, r


def rounded_mask(side: int, radius: int) -> np.ndarray:
    mask = np.zeros((side, side), np.uint8)
    cv2.rectangle(mask, (radius, 0), (side - radius, side), 255, -1)
    cv2.rectangle(mask, (0, radius), (side, side - radius), 255, -1)
    for cx in (radius, side - radius - 1):
        for cy in (radius, side - radius - 1):
            cv2.circle(mask, (cx, cy), radius, 255, -1, cv2.LINE_AA)
    return mask


def stroke(mask: np.ndarray, start, control, end, width: float, scale: int) -> None:
    """A marker stroke: discs along a quadratic curve, the pen pressing harder in the middle."""
    p0, p1, p2 = (np.array(p, float) * scale for p in (start, control, end))
    n = 400
    for t in np.linspace(0, 1, n):
        point = (1 - t) ** 2 * p0 + 2 * (1 - t) * t * p1 + t ** 2 * p2
        pressure = 0.78 + 0.22 * np.sin(np.pi * t)   # 78% at the ends, 100% in the middle
        cv2.circle(mask, (int(point[0]), int(point[1])), int(width * scale * pressure / 2), 255, -1, cv2.LINE_AA)


def columns(side: int, blend: float = BLEND) -> np.ndarray:
    """The three columns, BGR float, each boundary blended over `blend` of the side (smoothstep, mixed in CIELAB:
    no kink where the blend starts, no muddy grey between orange and blue)."""
    lab = cv2.cvtColor(np.array([[hex_bgr(c) for c in COLUMNS]], np.float32) / 255, cv2.COLOR_BGR2Lab)[0]
    x = ((np.arange(side) + 0.5) / side).astype(np.float32)
    row = np.repeat(lab[:1], side, axis=0)
    for k, edge in enumerate((1 / 3, 2 / 3)):
        t = (x >= edge).astype(np.float32) if blend == 0 else np.clip((x - edge + blend / 2) / blend, 0, 1)
        t = t * t * (3 - 2 * t)
        row = row * (1 - t[:, None]) + lab[k + 1] * t[:, None]
    bgr = cv2.cvtColor(row[None].astype(np.float32), cv2.COLOR_Lab2BGR)[0] * 255
    return np.repeat(bgr[None], side, axis=0)


def draw(size: int = SIZE) -> np.ndarray:
    """The icon, BGRA, `size` square."""
    side = size * SS
    scale = side / SIZE
    img = columns(side)
    letters = np.zeros((side, side), np.uint8)
    for start, control, end, width in STROKES:
        stroke(letters, start, control, end, width, int(scale))
    for dx, dy, sigma, opacity in SHADOWS:   # each darkens what is under the letters
        shadow = np.roll(np.roll(letters, int(dy * scale), axis=0), int(dx * scale), axis=1).astype(np.float32) / 255
        img *= (1 - cv2.GaussianBlur(shadow, (0, 0), sigma * scale) * opacity)[..., None]
    alpha = letters.astype(np.float32)[..., None] / 255
    img = img * (1 - alpha) + 255 * alpha              # the white letters
    a = rounded_mask(side, int(RADIUS * side))
    out = np.dstack([np.clip(img, 0, 255).astype(np.uint8), a])
    return cv2.resize(out, (size, size), interpolation=cv2.INTER_AREA)


def png_bytes(img: np.ndarray) -> bytes:
    ok, data = cv2.imencode(".png", img)
    assert ok
    return data.tobytes()


def ico_bytes(images: dict[int, bytes]) -> bytes:
    """A Windows .ico of PNG images {size: png} (256 written as 0 in the directory, as the format wants)."""
    head = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, data = b"", b""
    for size, png in sorted(images.items()):
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    return head + entries + data


ICNS_TYPES = {16: b"icp4", 32: b"icp5", 64: b"icp6", 128: b"ic07", 256: b"ic08", 512: b"ic09", 1024: b"ic10"}


def icns_bytes(images: dict[int, bytes]) -> bytes:
    """A Mac .icns of PNG images {size: png}."""
    body = b"".join(ICNS_TYPES[s] + struct.pack(">I", 8 + len(png)) + png for s, png in sorted(images.items()))
    return b"icns" + struct.pack(">I", 8 + len(body)) + body


def write_all(out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    master = draw(SIZE)
    sized = {s: png_bytes(cv2.resize(master, (s, s), interpolation=cv2.INTER_AREA) if s != SIZE else master)
             for s in (16, 24, 32, 48, 64, 128, 256, 512, 1024)}
    files = {"ocram.png": sized[1024], "favicon.png": sized[64],
             "ocram.ico": ico_bytes({s: sized[s] for s in (16, 24, 32, 48, 64, 128, 256)}),
             "ocram.icns": icns_bytes({s: sized[s] for s in (16, 32, 64, 128, 256, 512, 1024)})}
    for name, data in files.items():
        (out / name).write_bytes(data)
    return [out / name for name in files]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent / "icons"), help="default: ocram/icons")
    for path in write_all(Path(parser.parse_args().out)):
        print(f"wrote {path} ({path.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
