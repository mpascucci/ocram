"""Part 2: turn scan files into aligned pages, identified by copy and page.

See plan/2-image-processing.md. Each image is aligned on the corner markers,
its QR is read, and the result is recorded in the store; blank pages are
skipped, and anything doubtful is flagged for review, never fixed silently.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .align import align, ink_fraction, read_qr, ref_size, warp
from .layout import Layout
from .qrcodes import parse_code
from .scanio import count_images, list_inputs, read_images, read_png, sha256, write_png
from .store import Store

MAX_WARP_ERROR_MM = 1.0   # above this, the alignment is flagged
BLANK_INK = 0.002         # a page without markers and less ink than this is blank

PROJECT_DIR = Path(__file__).resolve().parent.parent


def check_data_location(path: Path, what: str, allow_synced: bool, warn: Callable[[str], None]) -> None:
    """Student data must not live in the project folder, and should not be synced
    (plan/student-data.md)."""
    path = path.resolve()
    if path == PROJECT_DIR or PROJECT_DIR in path.parents:
        raise SystemExit(f"error: the {what} ({path}) is inside the project folder; "
                         "student data must be kept elsewhere (see plan/student-data.md)")
    if not allow_synced and any(part.lower().startswith("onedrive") for part in path.parts):
        warn(f"warning: the {what} ({path}) is in a OneDrive folder, which is synced to the cloud "
             "(see plan/student-data.md; --allow-synced silences this)")


@dataclass
class Summary:
    files: int = 0
    skipped_files: int = 0
    images: int = 0
    read: int = 0
    blank: int = 0
    flagged: int = 0
    restored: int = 0       # page images written again (deleted from the read folder)
    dropped: int = 0        # files read before, no longer in the scans folder
    recovered: int = 0      # pages not recognised before, whose QR code reads now
    copies: dict[int, set[int]] = field(default_factory=dict)


def process_image(store: Store, layout: Layout, file_id: int, idx: int, gray, copy_of_file: int | None = None) -> str:
    """Align, identify and record one scanned image; returns its status. `copy_of_file`: the file is an empty
    copy added for a student (`extrastudents.use_empty_copy`): it has no QR code, its images are the pages
    1, 2... of that copy."""
    work = store.work
    alignment = align(gray, layout)
    if alignment is None:
        ink = ink_fraction(gray)
        if ink < BLANK_INK:
            store.add_page(file_id, idx, "blank", ink=ink)
            return "blank"
        image = f"pages/unaligned/f{file_id:03d}-{idx:03d}.png"
        write_png(work / image, gray)
        store.add_page(file_id, idx, "flagged", image=image, ink=ink,
                       problem="no corner markers, but the page has ink: the back of a page, or a page "
                               "from another document?")
        return "flagged"

    aligned = warp(gray, alignment, layout)
    scan_problem = None
    if alignment.method != "homography":
        scan_problem = (f"only corner markers {', '.join(map(str, alignment.markers))} found: aligned "
                        "approximately")
    elif alignment.error_mm > MAX_WARP_ERROR_MM:
        scan_problem = f"the corner markers don't line up ({alignment.error_mm:.1f} mm): paper not flat?"

    if copy_of_file is not None and idx < layout.n_pages:
        text, copy, page, problem = None, copy_of_file, idx + 1, None
    else:
        text = read_qr(aligned, layout)
        copy, page, problem = check_code(text, layout)
    if copy is not None:
        image = f"pages/c{copy:03d}-p{page:02d}.png"
        if store.image_taken(image):  # duplicate scan of the same page
            image = f"pages/c{copy:03d}-p{page:02d}_f{file_id:03d}-{idx:03d}.png"
    else:
        image = f"pages/unread/f{file_id:03d}-{idx:03d}.png"
    write_png(work / image, aligned)
    status = "flagged" if scan_problem or problem else "ok"
    store.add_page(file_id, idx, status, copy=copy, page=page, qr_text=text, image=image, aligned=True,
                   markers=alignment.markers, method=alignment.method,
                   warp_error_mm=round(alignment.error_mm, 3), rotation_deg=round(alignment.rotation_deg, 2),
                   transform=alignment.transform, problem=problem, scan_problem=scan_problem)
    return status


def check_code(text: str | None, layout: Layout) -> tuple[int | None, int | None, str | None]:
    """(copy, page, None) from the text of a page QR, or (None, None, why the page is not
    recognised)."""
    if text is None:
        return None, None, "QR code not readable"
    code = parse_code(text)
    if code is None:
        return None, None, f"QR code {text!r} is not a page code: not a page of this exam"
    if code.exam != layout.exam or code.version != layout.version:
        return None, None, f"a page of {code.exam} v{code.version}, not of this exam"
    if not 1 <= code.page <= layout.n_pages:
        return None, None, f"page {code.page} doesn't exist in this exam"
    if code.copy is None:
        return None, None, "no copy number in the QR code: printed from the proof-reading exam PDF instead of the exam copies PDF?"
    return code.copy, code.page, None


def retry_unrecognised(store: Store, layout: Layout) -> int:
    """Read again the QR of the pages not recognised (aligned, not assigned nor ignored),
    from their stored image: the reading may have improved. Returns how many now are."""
    found = 0
    for r in store.db.execute("""SELECT id, image FROM pages WHERE copy IS NULL AND aligned = 1
                                 AND status = 'flagged' AND assigned IS NULL""").fetchall():
        path = store.work / r["image"]
        if not path.exists():
            continue
        text = read_qr(read_png(path), layout)
        copy, page, _ = check_code(text, layout)
        if copy is not None:
            store.set_page(r["id"], copy, page, assigned=None, qr_text=text)
            found += 1
    return found


def run_scan(layout: Layout, work: Path, inputs: list[Path], dpi: int = 300,
             log: Callable[[str], None] = print,
             progress: Callable[[str, int, int], None] | None = None, drop_missing: bool = False) -> Summary:
    """`progress(phase, done, total)` is called after each image (GUI progress bar).
    `drop_missing`: `inputs` are all the scans (the scans folder), so the files read before
    and no longer among them (deleted, or edited: a new file) are forgotten."""
    store = Store(work)
    try:
        store.bind_exam(layout)
        summary = Summary()
        todo = []
        files = [(path, sha256(path)) for path in list_inputs(inputs)]
        if drop_missing:
            summary.dropped = store.drop_files_except({sha for _, sha in files})
        for path, sha in files:
            if store.file_done(sha):
                store.update_path(sha, path)
                summary.skipped_files += 1
                summary.restored += restore_images(store, layout, path, sha, dpi)
            else:
                todo.append((path, sha))
        total = sum(count_images(path) for path, _ in todo) if progress else 0
        for path, sha in todo:
            summary.files += 1
            file_id = store.start_file(path, sha)
            added = store.db.execute("SELECT copy FROM extra_students WHERE added_sha = ?", (sha,)).fetchone()
            n = 0
            for idx, gray in enumerate(read_images(path, dpi)):
                n += 1
                status = process_image(store, layout, file_id, idx, gray, added["copy"] if added else None)
                summary.images += 1
                summary.blank += status == "blank"
                summary.flagged += status == "flagged"
                summary.read += status == "ok"
                if summary.images % 25 == 0:
                    log(f"  {summary.images} images processed...")
                if progress:
                    progress("scan", summary.images, total)
            store.finish_file(file_id, n)
            if n > 1:
                log(f"  {path.name}: {n} images")
        summary.recovered = retry_unrecognised(store, layout)
        store.recompute_page_flags(layout.n_pages)
        for row in store.pages():
            if row["copy"] is not None:
                summary.copies.setdefault(row["copy"], set()).add(row["page"])
        return summary
    finally:
        store.close()


def restore_images(store: Store, layout: Layout, path: Path, sha: str, dpi: int = 300) -> int:
    """Write again the page images of a processed file that are missing (the read folder,
    build/read/, is temporary): with the recorded transform, so the pages and everything
    placed on them (marks, flags) stay as they were. Returns the number of images written."""
    rows = store.db.execute(
        """SELECT p.idx, p.image, p.transform FROM pages p JOIN scan_files f ON f.id = p.file_id
           WHERE f.sha256 = ? AND p.image IS NOT NULL""", (sha,)).fetchall()
    missing = {r["idx"]: r for r in rows if not (store.work / r["image"]).exists()}
    for idx, gray in enumerate(read_images(path, dpi) if missing else []):
        r = missing.get(idx)
        if r is None:
            continue
        image = gray if r["transform"] is None else cv2.warpPerspective(
            gray, np.array(json.loads(r["transform"])), ref_size(layout), flags=cv2.INTER_LINEAR, borderValue=255)
        write_png(store.work / r["image"], image)
    return len(missing)


def report(summary: Summary, store: Store, n_pages: int, log: Callable[[str], None] = print) -> None:
    log(f"{summary.files} new file{'s' * (summary.files != 1)}, {summary.skipped_files} already processed; "
        f"{summary.images} images: {summary.read} pages read, {summary.blank} blank, {summary.flagged} flagged")
    if summary.restored:
        log(f"{summary.restored} page images written again (missing from the read folder)")
    if summary.dropped:
        log(f"{summary.dropped} file{'s' * (summary.dropped != 1)} read before no longer in the scans folder: "
            "their pages are left out")
    if summary.recovered:
        log(f"{summary.recovered} page{'s' * (summary.recovered != 1)} not recognised before now read")
    complete = [c for c, pages in summary.copies.items() if len(pages) == n_pages]
    log(f"copies found: {len(summary.copies)}, complete: {len(complete)}")
    flags = store.open_flags()
    if flags:
        log(f"open flags ({len(flags)}):")
        for f in flags:
            log(f"  [{f['kind']}] {f['message']}")
    else:
        log("no open flags")
    warnings = store.warnings()
    if warnings:
        log(f"warnings ({len(warnings)}):")
        for f in warnings:
            log(f"  [{f['kind']}] {f['message']}")
