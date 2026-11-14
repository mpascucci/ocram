"""Align a scanned page onto the layout, read its QR, detect blank pages.

The aligned ("reference") raster is the page at REF_DPI, so a layout position
in mm maps to pixels by ``mm * REF_DPI / 25.4``.
"""

import math
from dataclasses import dataclass

import cv2
import numpy as np

from .layout import MM_PER_INCH, Layout

REF_DPI = 300
PX_PER_MM = REF_DPI / MM_PER_INCH

_DICTIONARY = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)


def _detector() -> cv2.aruco.ArucoDetector:
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    return cv2.aruco.ArucoDetector(_DICTIONARY, params)


_ARUCO = _detector()
_QR = cv2.QRCodeDetector()


@dataclass
class Alignment:
    transform: np.ndarray   # 3x3, scan pixels -> reference pixels
    markers: list[int]      # IDs found
    error_mm: float         # max residual of the marker corners after the transform
    rotation_deg: float     # rotation of the scan relative to the page (180 = upside down)
    method: str             # "homography" (3-4 markers) or "similarity" (2 markers)


def ref_size(layout: Layout) -> tuple[int, int]:
    """Width and height of the reference raster in pixels."""
    return round(layout.width * PX_PER_MM), round(layout.height * PX_PER_MM)


def detect_markers(gray: np.ndarray) -> dict[int, np.ndarray]:
    """Our corner markers (IDs 0-3) found in the image: ID -> 4x2 corners in marker
    order (top-left, top-right, bottom-right, bottom-left of the marker itself,
    whatever the rotation of the scan). Tries a contrast-enhanced copy if needed."""
    found: dict[int, np.ndarray] = {}
    attempts = (lambda g: g,
                lambda g: cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(g),
                lambda g: cv2.GaussianBlur(g, (3, 3), 0))
    for prepare in attempts:
        corners, ids, _ = _ARUCO.detectMarkers(prepare(gray))
        if ids is not None:
            for c, i in zip(corners, ids.flatten()):
                if 0 <= i <= 3 and i not in found:
                    found[int(i)] = c.reshape(4, 2).astype(np.float64)
        if len(found) == 4:
            break
    return found


def align(gray: np.ndarray, layout: Layout) -> Alignment | None:
    """Transform from the scan to the reference raster, from the corner markers.
    None if fewer than two markers are found."""
    found = detect_markers(gray)
    if len(found) < 2:
        return None
    ref_markers = layout.markers()
    src = np.vstack([found[i] for i in sorted(found)])
    dst = np.array([pt for i in sorted(found) for pt in ref_markers[i].corners()]) * PX_PER_MM

    if len(found) >= 3:
        transform, _ = cv2.findHomography(src, dst, cv2.RANSAC, ransacReprojThreshold=3 * PX_PER_MM)
        method = "homography"
    else:
        affine, _ = cv2.estimateAffinePartial2D(src, dst)
        transform = np.vstack([affine, [0, 0, 1]]) if affine is not None else None
        method = "similarity"
    if transform is None:
        return None

    projected = cv2.perspectiveTransform(src.reshape(-1, 1, 2), transform).reshape(-1, 2)
    error_mm = float(np.max(np.linalg.norm(projected - dst, axis=1))) / PX_PER_MM
    rotation = math.degrees(math.atan2(transform[1, 0], transform[0, 0]))
    return Alignment(transform, sorted(found), error_mm, -rotation, method)


def warp(gray: np.ndarray, alignment: Alignment, layout: Layout) -> np.ndarray:
    return cv2.warpPerspective(gray, alignment.transform, ref_size(layout),
                               flags=cv2.INTER_LINEAR, borderValue=255)


def crop_mm(img: np.ndarray, x: float, y: float, w: float, h: float, pad: float = 0) -> np.ndarray:
    """Crop a reference raster to a box in mm (clipped to the image)."""
    x0 = max(0, round((x - pad) * PX_PER_MM))
    y0 = max(0, round((y - pad) * PX_PER_MM))
    x1 = min(img.shape[1], round((x + w + pad) * PX_PER_MM))
    y1 = min(img.shape[0], round((y + h + pad) * PX_PER_MM))
    return img[y0:y1, x0:x1]


def read_qr(aligned: np.ndarray, layout: Layout) -> str | None:
    """Decode the page QR of an aligned page, looking around its layout position. A poor
    print (toner spread, merged modules) often decodes only with some margin, blur and
    scale: the crop is tried with several, the cheap ones first."""
    box = layout.qr_box()
    for pad in (5, 3, 2):
        crop = crop_mm(aligned, box.x, box.y, box.w, box.h, pad=pad)
        for img in _qr_variants(crop):
            text, _, _ = _QR.detectAndDecode(img)
            if text:
                return text
    return None


def _qr_variants(crop: np.ndarray):
    """The crop as scanned, binarized, then blurred more and more, each at a few scales."""
    yield crop
    yield cv2.threshold(crop, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]
    for k in (0, 3, 5, 7):
        blurred = cv2.GaussianBlur(crop, (k, k), 0) if k else crop
        for f in (1.5, 2, 3, 4):
            yield cv2.resize(blurred, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)


def ink_fraction(gray: np.ndarray) -> float:
    """Share of dark pixels, ignoring a 4% border where scanners leave edge shadows."""
    small = cv2.resize(gray, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    h, w = small.shape
    inner = small[int(0.04 * h):int(0.96 * h), int(0.04 * w):int(0.96 * w)]
    return float(np.mean(inner < 160))
