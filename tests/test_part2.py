"""Part 2 on synthetic scans of the CP1 midterm (built PDF + layout file in the repo).

Run with the project venv:  %USERPROFILE%\\venvs\\omr\\Scripts\\python -m pytest tests
"""

import json
import shutil
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from ocram.align import PX_PER_MM, align, ink_fraction, read_qr
from ocram.layout import load_layout
from ocram.export.protect import derive_password
from ocram.printing import PT_PER_MM, duplex_of, header_top, make_print_pdf
from ocram.qrcodes import PageCode, format_code, parse_code
from ocram import grading as g
from ocram.scan import BLANK_INK, PROJECT_DIR, check_data_location, run_scan
from ocram.scanio import read_png, write_png
from ocram.store import Store
from synth import make_fake_scans, render

# test exam: a programming midterm (CP1) with its build outputs
DATA = Path(__file__).with_name("data")
LAYOUT = DATA / "midterm_CP1-Fall2026.omr.csv"
COPIES = 2
MISSING = {(2, 4)}
DUPLICATE = {(1, 2)}
UPSIDE_DOWN = {(1, 3)}


@pytest.fixture(scope="module")
def layout():
    return load_layout(LAYOUT)


# -- QR codes and layout -------------------------------------------------------

def test_qr_codes_round_trip():
    assert format_code("CP1-F26-M", 3, 17) == "CP1-F26-M/17/3"
    assert parse_code("CP1-F26-M/17/3") == PageCode("CP1-F26-M", "1", 3, 17)
    assert parse_code("CP1-F26-M/3") == PageCode("CP1-F26-M", "1", 3, None)
    for junk in ("", "hello", "X|v1", "CP2-F26-midterm|v1|c17|p3", "X|v1|pthree", "X|v1|p1|p2", "https://example.com", "X/", "/3",
                 "X/1/2/3", "X/a/3", "https://example.com/3", "a b/3"):
        assert parse_code(junk) is None, junk


def test_layout(layout):
    assert (layout.exam, layout.version, layout.n_pages) == ("CP1-F26-M", "1", 7)
    assert (layout.width, layout.height) == (210, 297)
    assert sorted(layout.markers()) == [0, 1, 2, 3]
    assert layout.pdf_path().exists()
    assert len(layout.boxes_on(1, "firstname")) == 21 and len(layout.boxes_on(1, "lastname")) == 21


# -- exam copies PDF -----------------------------------------------------------------

def test_two_sided_copies_start_on_a_new_sheet(layout, tmp_path):
    n = layout.n_pages
    assert n % 2   # else nothing is padded
    out = tmp_path / "two.pdf"
    make_print_pdf(layout, layout.pdf_path(), COPIES, out, two_sided=True)
    doc = pymupdf.open(out)
    assert len(doc) == COPIES * (n + 1) and duplex_of(doc) is True
    for k in range(COPIES):   # each copy's pages, then a page Read skips as blank
        assert read_qr(render(doc, k * (n + 1)), layout) == format_code(layout.exam, 1, k + 1)
        back = render(doc, k * (n + 1) + n)
        assert align(back, layout) is None and ink_fraction(back) < BLANK_INK
    for two_sided, asked in ((False, False), (None, None)):
        one = tmp_path / f"one_{two_sided}.pdf"
        make_print_pdf(layout, layout.pdf_path(), COPIES, one, two_sided=two_sided)
        doc = pymupdf.open(one)
        assert len(doc) == COPIES * n and duplex_of(doc) is asked


def test_print_pdf_has_one_numbered_qr_per_page(layout, tmp_path):
    out = tmp_path / "print.pdf"
    make_print_pdf(layout, layout.pdf_path(), COPIES, out, first_copy=5)
    doc = pymupdf.open(out)
    assert len(doc) == COPIES * layout.n_pages
    for i in range(len(doc)):
        copy, page = 5 + i // layout.n_pages, 1 + i % layout.n_pages
        img = render(doc, i)
        assert read_qr(img, layout) == format_code(layout.exam, page, copy)
        ok, texts, _, _ = cv2.QRCodeDetector().detectAndDecodeMulti(img)
        assert not ok or len([t for t in texts if t]) <= 1  # one QR code per page


KEY = bytes(range(32))


def test_copy_id_is_printed_on_page_one_clear_of_everything(layout, tmp_path):
    """"Copy ID: XXXXXX" (the copy's password) on page 1 of every copy only, right-aligned on the content's right
    edge, above the title box, touching no box of the layout (markers, QR square, answer areas)."""
    out = tmp_path / "print.pdf"
    make_print_pdf(layout, layout.pdf_path(), COPIES, out, first_copy=5, password_key=KEY)
    doc = pymupdf.open(out)
    ident = layout.boxes_on(1, "identifier")[0]
    for i in range(len(doc)):
        copy, page_no = 5 + i // layout.n_pages, 1 + i % layout.n_pages
        found = doc[i].search_for("Copy ID:")
        if page_no > 1:
            assert not found
            continue
        text = next(b for b in doc[i].get_text("blocks") if "Copy ID:" in b[4])
        assert text[4].strip() == f"Copy ID: {derive_password(KEY, copy)}"
        rect = pymupdf.Rect(text[:4]) / PT_PER_MM   # mm
        assert abs(rect.x1 - (ident.x + ident.w)) < 1.0
        assert rect.y1 < header_top(layout.pdf_path())
        for box in (b for b in layout.boxes if b.page == 1 and b.kind != "page"):
            assert not rect.intersects(pymupdf.Rect(box.x, box.y, box.x + box.w, box.y + box.h)), box.kind
    # without a key, nothing is printed
    make_print_pdf(layout, layout.pdf_path(), 1, tmp_path / "plain.pdf")
    assert not pymupdf.open(tmp_path / "plain.pdf")[0].search_for("Copy ID:")


# -- scanning ------------------------------------------------------------------

@pytest.fixture(scope="module")
def scanned(layout, tmp_path_factory):
    """Fake scans of 2 copies in three formats, scanned once; returns the work folder,
    the truth per (file name, index), and the scans folder."""
    base = tmp_path_factory.mktemp("part2")
    make_print_pdf(layout, layout.pdf_path(), COPIES, base / "print.pdf", password_key=KEY)   # Read ignores the Copy ID
    rng = np.random.default_rng(7)
    scans = make_fake_scans(layout, base / "print.pdf", COPIES, rng, missing=MISSING,
                            duplicates=DUPLICATE, upside_down=UPSIDE_DOWN, blanks=1, extra_writing=1)
    rng.shuffle(scans)
    folder = base / "scans"
    truth = {}
    # copy 2 as one PDF, two pages of copy 1 as a multi-page TIFF, the rest as PNG
    pdf_scans = [s for s in scans if s.copy == 2]
    tiff_scans = [s for s in scans if s.copy == 1 and s.page in (5, 6)][:2]
    png_scans = [s for s in scans if s not in pdf_scans and s not in tiff_scans]
    folder.mkdir()
    doc = pymupdf.open()
    for i, s in enumerate(pdf_scans):
        page = doc.new_page(width=layout.width * 72 / 25.4, height=layout.height * 72 / 25.4)
        page.insert_image(page.rect, stream=cv2.imencode(".png", s.image)[1].tobytes())
        truth[("copy2.pdf", i)] = s
    doc.save(folder / "copy2.pdf")
    assert cv2.imwritemulti(str(folder / "two.tif"), [s.image for s in tiff_scans])
    for i, s in enumerate(tiff_scans):
        truth[("two.tif", i)] = s
    for i, s in enumerate(png_scans):
        name = f"{i + 1:04d}.png"
        write_png(folder / name, s.image)
        truth[(name, 0)] = s
    work = base / "work"
    summary = run_scan(layout, work, [folder], log=lambda _: None)
    return work, truth, folder, summary


def page_rows(work):
    store = Store(work)
    try:
        return store.pages(), store.open_flags() + store.warnings()
    finally:
        store.close()


def test_every_exam_page_is_identified(scanned):
    work, truth, _, summary = scanned
    rows, _ = page_rows(work)
    assert summary.images == len(truth)
    for row in rows:
        fake = truth[(Path(row["file"]).name, row["idx"])]
        if fake.kind == "page":
            assert row["aligned"] and row["markers"] == "0,1,2,3"
            assert (row["copy"], row["page"]) == (fake.copy, fake.page), row["file"]
            assert (work / row["image"]).exists()


def test_alignment_matches_the_true_transform(scanned, layout):
    """Scan -> reference (computed) after reference -> scan (true) must be the identity."""
    work, truth, _, _ = scanned
    rows, _ = page_rows(work)
    grid = np.array([[x, y] for x in np.linspace(15, layout.width - 15, 5)
                     for y in np.linspace(15, layout.height - 15, 7)], np.float64) * PX_PER_MM
    worst = 0.0
    for row in rows:
        fake = truth[(Path(row["file"]).name, row["idx"])]
        if fake.kind != "page":
            continue
        computed = np.array(json.loads(row["transform"]))
        back = cv2.perspectiveTransform(grid.reshape(-1, 1, 2), computed @ fake.truth).reshape(-1, 2)
        worst = max(worst, float(np.max(np.linalg.norm(back - grid, axis=1))) / PX_PER_MM)
        assert row["warp_error_mm"] < 0.5
    assert worst < 0.3, f"worst alignment error {worst:.3f} mm"


def test_upside_down_page(scanned):
    work, _, _, _ = scanned
    rows, _ = page_rows(work)
    (row,) = [r for r in rows if (r["copy"], r["page"]) in UPSIDE_DOWN]
    assert abs(abs(row["rotation_deg"]) - 180) < 3
    aligned = read_png(work / row["image"])
    assert aligned.shape == (3508, 2480)


def test_blank_and_extra_writing(scanned):
    work, _, _, _ = scanned
    rows, flags = page_rows(work)
    assert [r["status"] for r in rows if r["copy"] is None].count("blank") == 1
    no_markers = [f for f in flags if f["kind"] == "unrecognised" and "no corner markers" in f["message"]]
    assert len(no_markers) == 1
    (row,) = [r for r in rows if r["id"] == no_markers[0]["page_id"]]
    assert row["status"] == "flagged" and not row["aligned"] and (work / row["image"]).exists()


def test_missing_and_duplicate_pages_are_flagged(scanned):
    work, _, _, _ = scanned
    _, flags = page_rows(work)
    missing = {(f["copy"], f["page"]) for f in flags if f["kind"] == "missing-page"}
    assert missing == MISSING
    duplicates = [f for f in flags if f["kind"] == "duplicate"]   # one per page, whatever the number of scans
    assert {(f["copy"], f["page"]) for f in duplicates} == DUPLICATE and len(duplicates) == 1
    assert {f["kind"] for f in flags} == {"missing-page", "duplicate", "unrecognised"}


def test_rerun_processes_only_new_files(scanned, layout, tmp_path):
    work, _, folder, _ = scanned
    again = run_scan(layout, work, [folder], log=lambda _: None)
    assert (again.files, again.images) == (0, 0) and again.skipped_files == len(list(folder.iterdir()))

    # the missing page turns up and is scanned later
    print_pdf = work.parent / "print.pdf"
    (copy, page), = MISSING
    ref = render(pymupdf.open(print_pdf), (copy - 1) * layout.n_pages + page - 1)
    late = tmp_path / "late.png"
    write_png(late, ref)
    summary = run_scan(layout, work, [folder, late], log=lambda _: None)
    assert (summary.files, summary.read) == (1, 1)
    _, flags = page_rows(work)
    assert not [f for f in flags if f["kind"] == "missing-page"]
    assert all(len(p) == layout.n_pages for p in summary.copies.values())


def test_work_folder_must_be_outside_the_project():
    with pytest.raises(SystemExit):
        check_data_location(PROJECT_DIR / "work", "work folder", False, print)
    warnings = []
    check_data_location(Path.home() / "OneDrive - University" / "exams", "work folder", False, warnings.append)
    assert warnings


# -- pages assigned by hand, ignored, files gone ----------------------------------

@pytest.fixture
def own(scanned, tmp_path):
    """A copy of the scanned work folder and scans, to change freely."""
    work, _, folder, _ = scanned
    shutil.copytree(work, tmp_path / "work")
    shutil.copytree(folder, tmp_path / "scans")
    shutil.copy2(work.parent / "print.pdf", tmp_path)
    return tmp_path / "work", tmp_path / "scans"


def flags_of(work, kind):
    return [f for f in page_rows(work)[1] if f["kind"] == kind]


def test_unreadable_qr_assigned_by_hand(own, layout):
    work, folder = own
    (c, p), = MISSING
    # the missing page, scanned with its QR code unreadable (covered)
    img = render(pymupdf.open(work.parent / "print.pdf"), (c - 1) * layout.n_pages + p - 1)
    q = layout.qr_box()
    img[round(q.y * PX_PER_MM):round((q.y + q.h) * PX_PER_MM), round(q.x * PX_PER_MM):round((q.x + q.w) * PX_PER_MM)] = 255
    write_png(folder / "late.png", img)
    run_scan(layout, work, [folder], log=lambda _: None, drop_missing=True)
    (flag,) = [f for f in flags_of(work, "unrecognised") if "QR code not readable" in f["message"]]
    store = Store(work)
    try:
        assert g.suggest_assignment(store, flag["page_id"], layout.n_pages) == (c, p)   # the only missing page
        store.set_page(flag["page_id"], c, p, assigned="manual")
        store.recompute_page_flags()
        assert (c, p) in store.page_images() and store.page_images()[(c, p)].name == f"c{c:03d}-p{p:02d}.png"
        assert "complete" in g.copy_summary(store, c, layout.n_pages)
    finally:
        store.close()
    assert not flags_of(work, "missing-page") and not [f for f in flags_of(work, "unrecognised")
                                                       if "QR code" in f["message"]]
    # a later scan keeps the assignment
    run_scan(layout, work, [folder], log=lambda _: None, drop_missing=True)
    assert not flags_of(work, "missing-page")

    # the file deleted from the scans folder: its page is forgotten, the page is missing again
    (folder / "late.png").unlink()
    summary = run_scan(layout, work, [folder], log=lambda _: None, drop_missing=True)
    assert summary.dropped == 1 and {(f["copy"], f["page"]) for f in flags_of(work, "missing-page")} == MISSING


def test_duplicate_and_unaligned_pages_ignored(own, layout):
    """One scan of a duplicate kept, an unrecognised page ignored: both flags resolved, still
    listed; taken back, the duplicate is open again."""
    work, _ = own
    (dup,) = flags_of(work, "duplicate")
    (unaligned,) = flags_of(work, "unrecognised")
    store = Store(work)
    try:
        (other,) = store.db.execute("SELECT id, image FROM pages WHERE copy = ? AND page = ? AND id != ?",
                                    (dup["copy"], dup["page"], dup["page_id"])).fetchall()
        with store.db:   # the other scan better aligned: suggested, and read until one is kept
            store.db.execute("UPDATE pages SET warp_error_mm = 0.1 WHERE id = ?", (other["id"],))
            store.db.execute("UPDATE pages SET warp_error_mm = 0.5 WHERE id = ?", (dup["page_id"],))
        store.recompute_page_flags()
        assert store.best_scan(*next(iter(DUPLICATE))) == other["id"]
        assert [f["page_id"] for f in store.open_flags() if f["kind"] == "duplicate"] == [other["id"]]
        assert store.page_images()[next(iter(DUPLICATE))] == work / other["image"]
        store.keep_page(dup["page_id"])
        store.ignore_page(unaligned["page_id"])
        store.recompute_page_flags()
        assert store.page_images()[next(iter(DUPLICATE))] == work / store.db.execute(
            "SELECT image FROM pages WHERE id = ?", (dup["page_id"],)).fetchone()["image"]
        resolved = {(f["kind"], f["message"].split(";")[-1].strip()) for f in store.flags() if f["resolved"]}
        assert ("unrecognised", "ignored") in {(k, m.rsplit(": ", 1)[-1]) for k, m in resolved}
        assert any(k == "duplicate" and m.startswith("kept") for k, m in resolved)
    finally:
        store.close()
    assert not flags_of(work, "duplicate") and not flags_of(work, "unrecognised")
    store = Store(work)
    try:
        store.ignore_page(other["id"], False)   # taken back
        store.recompute_page_flags()
    finally:
        store.close()
    assert len(flags_of(work, "duplicate")) == 1


def test_page_filed_by_hand_then_ignored_leaves_no_duplicate(own):
    """An unrecognised page filed by hand under a page that has a scan raises a duplicate; ignored
    again (unfiled first, as Flags does), the duplicate is gone and the page is an ignored unrecognised
    one."""
    work, _ = own
    (unrec,) = flags_of(work, "unrecognised")
    store = Store(work)
    try:
        copy, page = tuple(store.db.execute(
            "SELECT copy, page FROM pages WHERE copy IS NOT NULL GROUP BY copy, page HAVING COUNT(*) = 1").fetchone())
        # filed by hand (the page isn't even aligned): the user's choice is not set aside for the good scan
        store.set_page(unrec["page_id"], copy, page, assigned="manual")
        store.recompute_page_flags()
        assert [f for f in store.open_flags() if f["kind"] == "duplicate" and (f["copy"], f["page"]) == (copy, page)]
        assert store.db.execute("SELECT status FROM pages WHERE id = ?", (unrec["page_id"],)).fetchone()[0] != "ignored"
        store.unfile_page(unrec["page_id"])
        store.ignore_page(unrec["page_id"])
        store.recompute_page_flags()
        assert not [f for f in store.flags() if f["kind"] == "duplicate" and (f["copy"], f["page"]) == (copy, page)]
        row = store.db.execute("SELECT * FROM pages WHERE id = ?", (unrec["page_id"],)).fetchone()
        assert row["copy"] is None and row["status"] == "ignored"
        assert any(f["kind"] == "unrecognised" and f["resolved"] and f["message"].endswith("ignored")
                   for f in store.flags())
    finally:
        store.close()


def without_bottom_markers(layout, print_pdf: Path, copy: int, page: int) -> np.ndarray:
    """A page whose two bottom corner markers are lost (a phone photo cut short): found with
    two markers only, it is aligned approximately."""
    img = render(pymupdf.open(print_pdf), (copy - 1) * layout.n_pages + page - 1)
    for m in (layout.markers(page)[2], layout.markers(page)[3]):
        img[round((m.y - 1) * PX_PER_MM):round((m.y + m.h + 1) * PX_PER_MM),
            round((m.x - 1) * PX_PER_MM):round((m.x + m.w + 1) * PX_PER_MM)] = 255
    return img


def test_scan_problem(own, layout):
    """A page aligned approximately: a scan problem, a warning (not a flag to resolve);
    scanned again, the duplicate is flagged (never set aside by itself)."""
    work, folder = own
    (c, p), = MISSING
    write_png(folder / "photo.png", without_bottom_markers(layout, work.parent / "print.pdf", c, p))
    run_scan(layout, work, [folder], log=lambda _: None, drop_missing=True)
    (flag,) = flags_of(work, "scan-problem")
    assert (flag["copy"], flag["page"]) == (c, p) and "only corner markers 0, 1 found" in flag["message"]
    assert not flags_of(work, "missing-page")
    store = Store(work)
    try:
        assert not [f for f in store.open_flags() if (f["copy"], f["page"]) == (c, p)]
        assert [f["kind"] for f in store.warnings() if (f["copy"], f["page"]) == (c, p)] == ["scan-problem"]
    finally:
        store.close()
    # a page already scanned well, photographed again badly: nothing is set aside by itself, a duplicate
    # to resolve, the good scan suggested
    write_png(folder / "photo2.png", without_bottom_markers(layout, work.parent / "print.pdf", 1, 5))
    run_scan(layout, work, [folder], log=lambda _: None, drop_missing=True)
    assert len([f for f in flags_of(work, "duplicate") if (f["copy"], f["page"]) == (1, 5)]) == 1
    store = Store(work)
    try:
        scans = store.db.execute("SELECT id, status, scan_problem FROM pages WHERE copy = 1 AND page = 5").fetchall()
        assert len(scans) == 2 and not any(r["status"] == "ignored" for r in scans)
        good = next(r["id"] for r in scans if not r["scan_problem"])
        assert store.best_scan(1, 5) == good
    finally:
        store.close()


def test_rescan_retries_unrecognised_pages(own, layout):
    """A page whose QR wasn't read (an older version of the reading) is read again."""
    work, folder = own
    store = Store(work)
    try:
        row = store.db.execute("SELECT * FROM pages WHERE copy = 2 AND page = 1").fetchone()
        with store.db:
            store.db.execute("""UPDATE pages SET copy = NULL, page = NULL, status = 'flagged',
                                problem = 'QR code not readable' WHERE id = ?""", (row["id"],))
        store.recompute_page_flags()
    finally:
        store.close()
    assert [f for f in flags_of(work, "unrecognised") if "QR code" in f["message"]]
    summary = run_scan(layout, work, [folder], log=lambda _: None, drop_missing=True)
    assert summary.recovered == 1 and not [f for f in flags_of(work, "unrecognised") if "QR code" in f["message"]]
