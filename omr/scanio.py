"""Read scanned pages from PDFs, images and multi-page TIFFs as grayscale arrays.

Files are read through numpy buffers rather than cv2.imread/imwrite, which
fail on Windows paths with non-ASCII characters.
"""

import hashlib
from collections.abc import Iterator
from pathlib import Path

import cv2
import numpy as np
import pymupdf

PDF_EXT = {".pdf"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp"}
TIFF_EXT = {".tif", ".tiff"}
SCAN_EXT = PDF_EXT | IMAGE_EXT | TIFF_EXT


def list_inputs(paths: list[Path]) -> list[Path]:
    """Expand folders (recursively) into scan files, sorted by path."""
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files += [f for f in p.rglob("*") if f.is_file() and f.suffix.lower() in SCAN_EXT]
        elif p.is_file():
            if p.suffix.lower() not in SCAN_EXT:
                raise ValueError(f"{p}: not a PDF or image file")
            files.append(p)
        else:
            raise FileNotFoundError(p)
    return sorted(set(files))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def count_images(path: Path) -> int:
    """Number of pages read_images will yield (for progress bars)."""
    ext = path.suffix.lower()
    if ext in PDF_EXT:
        with pymupdf.open(path) as doc:
            return len(doc)
    if ext in TIFF_EXT:
        ok, frames = cv2.imdecodemulti(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)
        return len(frames) if ok else 1
    return 1


def read_images(path: Path, dpi: int = 300) -> Iterator[np.ndarray]:
    """Yield each page of a scan file as a grayscale uint8 array.

    PDF pages are rendered at `dpi` (PyMuPDF decodes every image codec a copier
    may use, including CCITT and JBIG2); images are used at their own resolution.
    """
    ext = path.suffix.lower()
    if ext in PDF_EXT:
        with pymupdf.open(path) as doc:
            for page in doc:
                pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
                yield np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w].copy()
    elif ext in TIFF_EXT:
        ok, frames = cv2.imdecodemulti(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)
        if not ok:
            raise ValueError(f"{path}: cannot decode TIFF")
        yield from frames
    else:
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)
        if img is None:
            raise ValueError(f"{path}: cannot decode image")
        yield img


def write_png(path: Path, img: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    if not ok:
        raise ValueError(f"cannot encode {path}")
    buf.tofile(path)


def read_png(path: Path) -> np.ndarray:
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)
