"""The blank sheet: pages of the proof-reading exam PDF rendered like an aligned scan.

Ink is measured as darkness in the scan *minus* darkness in the blank sheet at
the same spot, so printed outlines, labels and code backgrounds don't count.
"""

from pathlib import Path

import cv2
import numpy as np
import pymupdf

from .align import PX_PER_MM, REF_DPI, ref_size
from .layout import Layout


class Reference:
    def __init__(self, layout: Layout, pdf: Path | None = None):
        self.layout = layout
        self.pdf = pdf or layout.pdf_path()
        self._pages: dict[int, np.ndarray] = {}

    def page(self, n: int) -> np.ndarray:
        if n not in self._pages:
            with pymupdf.open(self.pdf) as doc:
                pix = doc[n - 1].get_pixmap(dpi=REF_DPI, colorspace=pymupdf.csGRAY, alpha=False)
            img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w]
            w, h = ref_size(self.layout)
            img = cv2.resize(img, (w, h)) if img.shape != (h, w) else img.copy()
            # printed lines thickened by 2 px (~0.2 mm) each side, so that they cancel
            # out in the subtraction despite small alignment errors
            self._pages[n] = cv2.erode(img, np.ones((5, 5), np.uint8))
        return self._pages[n]


def ring_ink(scan: np.ndarray, blank: np.ndarray, cx: float, cy: float, r0: float, r1: float) -> float:
    """Darkness added by the student in the ring r0 <= distance < r1 (mm) around (cx, cy) mm."""
    px, py, r = cx * PX_PER_MM, cy * PX_PER_MM, r1 * PX_PER_MM
    x0, y0 = max(0, int(px - r) - 1), max(0, int(py - r) - 1)
    x1, y1 = min(scan.shape[1], int(px + r) + 2), min(scan.shape[0], int(py + r) + 2)
    yy, xx = np.ogrid[y0:y1, x0:x1]
    d2 = (xx - px) ** 2 + (yy - py) ** 2
    mask = (d2 >= (r0 * PX_PER_MM) ** 2) & (d2 < r ** 2)
    if not mask.any():
        return 0.0
    a = 255 - scan[y0:y1, x0:x1][mask].astype(np.float32)
    b = 255 - blank[y0:y1, x0:x1][mask].astype(np.float32)
    return float(np.mean(np.clip(a - b, 0, None)) / 255)


def square_ink(scan: np.ndarray, blank: np.ndarray, cx: float, cy: float, h0: float, h1: float) -> float:
    """Darkness added by the student in the square frame h0 <= max(|dx|, |dy|) < h1 (mm: half
    sides) around (cx, cy) mm; h0 = 0 is the whole square of half side h1."""
    px, py, r = cx * PX_PER_MM, cy * PX_PER_MM, h1 * PX_PER_MM
    x0, y0 = max(0, int(px - r) - 1), max(0, int(py - r) - 1)
    x1, y1 = min(scan.shape[1], int(px + r) + 2), min(scan.shape[0], int(py + r) + 2)
    yy, xx = np.ogrid[y0:y1, x0:x1]
    cheb = np.maximum(np.abs(xx - px), np.abs(yy - py))
    mask = (cheb >= h0 * PX_PER_MM) & (cheb < r)
    if not mask.any():
        return 0.0
    a = 255 - scan[y0:y1, x0:x1][mask].astype(np.float32)
    b = 255 - blank[y0:y1, x0:x1][mask].astype(np.float32)
    return float(np.mean(np.clip(a - b, 0, None)) / 255)


def ink(scan: np.ndarray, blank: np.ndarray, x: float, y: float, w: float, h: float) -> float:
    """Darkness added to a box (mm) by the student: scan minus blank sheet."""
    x0, y0 = round(x * PX_PER_MM), round(y * PX_PER_MM)
    x1, y1 = round((x + w) * PX_PER_MM), round((y + h) * PX_PER_MM)
    a = 255 - scan[y0:y1, x0:x1].astype(np.float32)
    b = 255 - blank[y0:y1, x0:x1].astype(np.float32)
    return float(np.mean(np.clip(a - b, 0, None)) / 255) if a.size else 0.0
