# Part 2: image processing of the scanned documents

Status: **implemented** (2026-10-22) in `omr/` (`printing.py`, `scanio.py`, `align.py`, `store.py`, `scan.py`), tested on synthetic scans (`tests/`); not yet tried on real copier scans. See "As built" at the end. Overview in [`optical_reading.md`](optical_reading.md).

> Folder names here are those of 2026-10-22: the `work/` folder is now `build/read/` of the exam's working folder, and the identification models are chosen in the correction app's Settings (defaults `qwen3.5:2b`, then `qwen3.5:4b`). Current layout: `plan/4-gui.md`, "As built".

Turn the copier PDFs into clean, aligned page images, each labelled with its exam, page and student sheet. No reading of answers happens here.

**Input:** one or more scan PDFs, and `<exam>.omr.csv` from [part 1](1-exam-layout.md) (for page size and marker positions).
**Output:** aligned page images plus a `pages.csv` that part 3 consumes.

## Libraries

| Task | Library |
|---|---|
| PDF scan to images | `PyMuPDF` (`fitz`), no external binaries |
| Marker detection, warp, QR | `opencv-python` (`cv2.aruco`, `cv2.QRCodeDetector`) |
| Numbers | `numpy` |

## Pipeline, per page

1. **Rasterize** each page of the scan PDF (the copier produces 300 dpi grayscale PDFs). If the copier embeds one image per page (usual), extract it directly instead of re-rendering.
2. **Detect the four ArUco markers.** If fewer than four are found, try again after rotating 180°, then with light preprocessing (contrast stretch, small blur). Three markers are enough for an affine transform as a fallback; flag the page.
3. **Warp** the page with the perspective transform from the marker centres to their positions in the layout file, into a fixed reference raster (e.g. 300 dpi of the original page size). After this, layout-file coordinates in mm map directly to pixels.
4. **Read the page QR** in the warped image (cropped to the footer region, which is faster and more robust). Parse exam, version and page.
5. **Sanity checks:** exam string matches the expected exam; marker IDs agree with the page orientation; residual error of the transform below a threshold (e.g. 1 mm). Anything else is flagged.
6. Save the warped image as `work/pages/<scan>_<index>.png`, and keep the transform: part 4 uses its inverse to draw the grader's marks on the original scan in the returned PDFs.

## Grouping pages into students

- Pages are taken in scan order. Each **page 1 starts a new student sheet**.
- Check that pages 2…N follow in order. Missing, duplicated or out-of-order pages are flagged, not fixed silently.
- Multiple scan PDFs are processed in the order given; a sheet can't span two PDFs unless explicitly allowed.

## `pages.csv`

One row per scanned page: `scan_file`, `scan_index`, `sheet` (running student-sheet number), `exam`, `version`, `page`, `image`, `rotated`, `markers_found`, `warp_error_mm`, `transform` (3×3 matrix), `flags`.

## Testing without real exams

Render the proof-reading exam PDF, draw filled and crossed-out bubbles, letters drawn in the identification boxes, and some scribbles in the answer areas with Python, then "scan" it: random rotation (±3°), shift, slight scale and perspective, blur, noise, JPEG artifacts, a page upside down, a page missing. Check that every page is aligned within tolerance and grouped correctly.

## Decisions (2026-10-22)

These supersede the sections above where they differ.

1. **Blank pages.** Pages with no markers and no QR are recognised as blank and skipped, whether the exam is printed single- or double-sided. A page with no markers but with ink on it (e.g. a student writing on the back of a single-sided page) is flagged as "extra writing", never discarded.
2. **Grouping by copy number, not scan order.** Every printed copy gets its own number, encoded in the page QR (`<exam>/<copy>/<page>`, e.g. `CP1-F26-M/17/3`; before 2026-10-25 `<exam>|v<version>|c<copy>|p<page>`, still read and kept when such an exam is printed again). A script stamps the copy QRs onto the proof-reading exam PDF and produces one print-ready PDF with N numbered copies; no LaTeX change is needed beyond reserving the QR position. Pages are grouped by copy number, so scan order doesn't matter; missing and duplicated pages are reported exactly ("copy 17 has no page 4"). This replaces "Grouping pages into students" above. Part 1's QR text gains the `c<copy>` field.
3. **Results store.** Part 2 writes to the same SQLite store as part 3 (no separate `pages.csv`). A CSV export of the pages table is available for inspection.
4. **Re-runs and late scans.** Scan files are identified by content hash; re-running skips pages already processed, and adding a PDF later processes only its pages.
5. **Student data location.** See [`student-data.md`](student-data.md).
6. **Images.** Aligned pages are saved as 300 dpi grayscale PNG, with the transform kept in the store (part 4 uses its inverse).
7. **Failed pages.** Pages whose markers or QR can't be read go to the review queue; in the GUI (part 4) they can be assigned to a copy and page, or discarded. No page is dropped silently.
8. **Interface.** A command such as `python -m omr scan --layout midterm_CP1-Fall2026.omr.csv --work C:\exams\cp1 scans\*.pdf`, ending with a summary (pages, sheets, flagged).
9. **Copier settings.** 300 dpi grayscale PDF, no "fit to page". To check on the dry run: whether the copier can skip blank pages.
10. **Input formats.** The copier's output format is not known yet, so all common ones are accepted: PDF (one or more, any number of pages), single images (PNG, JPG), and multi-page TIFF; given as files or as a folder. File names and order don't matter (pages are identified by their QR).
11. **Workflow.**
    - Before the exam: `python -m omr print --layout <exam>.omr.csv --copies N --out print.pdf` makes the exam copies PDF with N numbered copies.
    - After the exam: `python -m omr scan --layout <exam>.omr.csv --work <work folder> <scans folder or files>`; re-run after adding late scans (only new files are processed).
    - `python -m omr pages --csv` exports the page table for inspection until the GUI exists.
    - Completeness is checked only for copies with at least one scanned page (unused printed copies are ignored).

## As built

- **Exam copies PDF:** `python -m omr print --layout <exam>.omr.csv --copies N --out print.pdf [--first-copy K]`. The LaTeX QR is covered with white and replaced by a vector QR (segno) with the copy number, same position and size. 65 copies of a 6-page exam (390 pages) = 1 MB, thanks to shared resources.
- **Inputs:** PDFs are rendered at `--dpi` (default 300) with PyMuPDF, which decodes every codec copiers use; PNG/JPG/BMP and multi-page TIFF are read at their own resolution. Folders are searched recursively.
- **Alignment:** ArUco DICT_4X4_50, sub-pixel corners, retried on a contrast-enhanced and a slightly blurred copy if not all four markers are found. All 16 marker corners feed the transform: homography (RANSAC) with 3–4 markers, similarity with 2 (flagged `few-markers`), failure below 2. Marker corners come in the marker's own order, so upside-down scans need no special case (rotation is stored, e.g. 178.8°). Pages are warped to a 300 dpi reference raster of the layout page (2480 × 3508 px for A4).
- **Accuracy on synthetic scans** (measured against the true distortion, not the markers): ≤ 0.1 mm across 150–600 dpi, 4° skew, heavy noise and blur, dark background; 0.12 mm with a corner cut off (3 markers). About 0.4 s per page at 300 dpi including PNG writing.
- **Blank pages:** no markers and less than 0.2% dark pixels (border ignored) → `blank`, nothing saved. No markers but ink → `flagged`, not recognised (reason: no corner markers), raw image saved to `pages/unaligned/`.
- **Flags:** `few-markers`, `alignment` (residual > 1 mm); `unrecognised`, one per page without a copy and page, with the reason stored on the page (`pages.problem`: no corner markers, QR code not readable, not a page code, another exam or version, a page number out of range, no copy number: printed from the proof-reading exam PDF); and per copy `missing-page` and `duplicate`. `unrecognised`, `missing-page` and `duplicate` are recomputed from the pages table after every run and after the user assigns or ignores a page in the correction app (`pages.assigned = 'manual'`, `status = 'ignored'`); they last as long as their cause (until 2026-10-25 the separate kinds `no-markers`, `qr-unreadable`, `qr-unknown`, `wrong-exam`, `wrong-page`, `no-copy`, converted when an older store is opened).
- **Re-runs:** files are known by content (SHA-256); with the scans folder as input (the app), files read before and no longer there are forgotten with their pages; pages not recognised are decoded again from their stored image (the QR reader tries several crop margins, blurs and scales).
- **Work folder:** `results.sqlite` (tables `meta`, `scan_files`, `pages`, `flags`), aligned pages as `pages/c017-p03.png` (duplicates get a suffix), unidentified ones in `pages/unread/`, unaligned in `pages/unaligned/`. The folder is bound to one exam (refused for another). Refused inside the project folder; warning if inside OneDrive (`--allow-synced`).
- **Re-runs:** files are keyed by SHA-256; finished files are skipped, a file interrupted mid-way is redone.
- **Export:** `python -m omr pages --work <folder> [--csv out.csv]` writes the page table and lists open flags.
- **Fake scans:** `python tests/synth.py --out <folder>` (since 2026-10-24: the template exam, 3 copies, 2 of them with the name printed) writes a demo working folder with fake scans (one page missing, one upside down, a blank, a page of extra writing) to try the commands. Demos go in `C:\Users\marco.pascucci\Downloads\omr-demo` (local, not synced).

## Open questions

- Does the copier crop or shrink the page ("fit to page")? To check on the dry run; affects marker placement in part 1.
- Stapled exams: will the staples be removed and the stack fed through the document feeder in one go? (Assumed yes.)
