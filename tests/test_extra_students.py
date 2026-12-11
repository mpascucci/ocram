"""Extra students: a student added in Identification for a late exam (ocram/extrastudents.py)."""

import pymupdf
import pytest

from ocram import extrastudents as ex, snapshot
from ocram.examfolder import ensure_password_key, read_dir
from ocram.layout import load_layout
from ocram.printing import duplex_of, make_print_pdf, write_copies
from ocram.roster import Student
from ocram.store import Store
from test_snapshot import STEM, exam_folder


@pytest.fixture
def exam(tmp_path):
    """An exam folder with its snapshot (3 copies printed, the first named), unpacked as Read does, and a store."""
    folder = exam_folder(tmp_path)
    layout = load_layout(folder / "build" / f"{STEM}.omr.csv")
    out = folder / "export" / f"{STEM}_copies_to_print.pdf"
    out.parent.mkdir()
    named = [Student("Ada", "Lovelace", "ada@x.org", 1), None, None]
    make_print_pdf(layout, layout.pdf_path(), 3, out, students=named, password_key=ensure_password_key(folder))
    write_copies(folder / "build" / "copies.csv", named)
    snap = snapshot.make(folder, folder / f"{STEM}.typ", layout, out, 3, 1, None)
    layout = load_layout(snapshot.extract(snap, folder))
    work = read_dir(folder)
    work.mkdir(parents=True, exist_ok=True)
    store = Store(work)
    yield folder, layout, store
    store.close()


def test_add_remove_and_validation(exam):
    folder, layout, store = exam
    ex.add_extra(store, "Grace", "Hopper", "grace@x.org")
    assert [e["identifier"] for e in ex.extras(store)] == ["grace@x.org"]
    assert store.db.execute("SELECT row FROM students WHERE identifier = 'grace@x.org'").fetchone()["row"] is None
    with pytest.raises(ValueError, match="ID"):
        ex.add_extra(store, "No", "Id", "  ")
    with pytest.raises(ValueError, match="name"):
        ex.add_extra(store, "", "", "z@x.org")
    ex.remove_extra(store, "grace@x.org")
    assert not ex.extras(store) and not store.db.execute("SELECT 1 FROM students").fetchone()


def test_unused_copies_and_reprint(exam):
    folder, layout, store = exam
    assert ex.printed_count(folder) == 3
    assert ex.unused_copies(store, folder) == [(1, "Lovelace, Ada"), (2, ""), (3, "")]
    with store.db:   # copy 2 is confirmed for a student: it is used
        store.db.execute("INSERT INTO sheets (copy, identifier, status) VALUES (2, 'b@x.org', 'confirmed')")
    assert [c for c, _ in ex.unused_copies(store, folder)] == [1, 3]
    out = ex.reprint_pdf(folder, [3, 1], folder / "export" / "again.pdf")
    doc = pymupdf.open(out)
    assert len(doc) == 2 * layout.n_pages   # copies 1 and 3, in order
    assert "Copy 1" in doc[0].get_text() or "page 1/" in doc[0].get_text()
    with pytest.raises(ValueError):
        ex.reprint_pdf(folder, [4], folder / "export" / "x.pdf")


def test_reprints_and_late_copies_follow_two_sided_printing(exam):
    folder, layout, store = exam
    n = layout.n_pages
    assert n % 2   # else nothing is padded
    out = folder / "export" / f"{STEM}_copies_to_print.pdf"
    make_print_pdf(layout, layout.pdf_path(), 3, out, two_sided=True)
    snapshot.make(folder, folder / f"{STEM}.typ", layout, out, 3, 0, None)
    doc = pymupdf.open(ex.reprint_pdf(folder, [3, 2], folder / "export" / "again.pdf"))
    assert len(doc) == 2 * (n + 1) and duplex_of(doc) is True
    assert "Copy 2 " in doc[0].get_text() and "Copy 3 " in doc[n + 1].get_text()
    _, pdf = ex.new_copy_pdf(store, folder, layout, "Grace", "Hopper", "grace@x.org")
    doc = pymupdf.open(pdf)
    assert len(doc) == n + 1 and duplex_of(doc) is True


def test_new_copy_has_the_next_number_and_is_confirmed_when_scanned(exam):
    folder, layout, store = exam
    copy, pdf = ex.new_copy_pdf(store, folder, layout, "Grace", "Hopper", "grace@x.org")
    assert copy == 4 and pdf.exists() and len(pymupdf.open(pdf)) == layout.n_pages
    assert "HOPPER" in pymupdf.open(pdf)[0].get_text().upper()
    assert [(e["identifier"], e["copy"]) for e in ex.extras(store)] == [("grace@x.org", 4)]
    assert ex.next_copy(store, folder) == 5   # the copy is reserved
    assert [c for c, _ in ex.unused_copies(store, folder)] == [1, 2, 3]   # 4 is not "unused": it is for Grace
    with pytest.raises(ValueError, match="already made"):
        ex.new_copy_pdf(store, folder, layout, "Grace", "Hopper", "grace@x.org")
    # the copy comes back scanned (its pages are in the store): Read confirms it for Grace
    with store.db:
        store.db.execute("INSERT INTO scan_files (path, sha256, n_images, added) VALUES ('s.pdf', 'h', 1, 'now')")
        store.db.execute("INSERT INTO pages (file_id, idx, status, copy, page, aligned, image) "
                         "VALUES (1, 0, 'ok', 4, 1, 1, 'pages/c004-p01.png')")
    assert ex.sync(store) == 1
    sheet = store.db.execute("SELECT * FROM sheets WHERE copy = 4").fetchone()
    assert (sheet["identifier"], sheet["status"]) == ("grace@x.org", "confirmed")
    assert ex.sync(store) == 0   # a decision taken is kept
    assert store.added_copies() == set()   # a printed copy with real answers: not marked ADDED


def test_sync_puts_the_students_back_after_the_class_list_is_read(exam):
    folder, layout, store = exam
    ex.add_extra(store, "Grace", "Hopper", "grace@x.org")
    from ocram.read import save_roster
    save_roster(store, [Student("Ada", "Lovelace", "ada@x.org", 2)])   # empties students
    assert [r["identifier"] for r in store.db.execute("SELECT * FROM students")] == ["ada@x.org"]
    ex.sync(store)
    assert {r["identifier"] for r in store.db.execute("SELECT * FROM students")} == {"ada@x.org", "grace@x.org"}


def test_removing_a_student_deletes_the_copy_made_for_them(exam):
    """A new copy made for a student who is removed (by mistake) goes with them: its PDF and its record; a
    printed copy given to a student is not deleted. While they stay, the copy is theirs and not offered."""
    folder, layout, store = exam
    copy, pdf = ex.new_copy_pdf(store, folder, layout, "Grace", "Hopper", "grace@x.org")
    assert copy == 4 and pdf.exists() and ex.made_pdf(store, folder, 4) == pdf
    assert 4 not in [c for c, _ in ex.unused_copies(store, folder)]   # reserved for Grace
    ex.remove_extra(store, "grace@x.org")
    assert not ex.extras(store) and not pdf.exists() and ex.made_pdf(store, folder, 4) is None
    assert 4 not in [c for c, _ in ex.unused_copies(store, folder)] and ex.next_copy(store, folder) == 4
    ex.add_extra(store, "Ada", "Byron", "ada2@x.org", copy=3)   # a printed copy given to a student...
    ex.remove_extra(store, "ada2@x.org")
    assert 3 in [c for c, _ in ex.unused_copies(store, folder)]   # ...is free again, and still printed


def test_empty_copy_is_read_as_the_students_copy(exam):
    """An empty copy in the scans folder has no QR code: Read gives its pages the next copy number and confirms
    the student; two students' files differ; the copy survives a second scan with drop_missing."""
    from ocram.scan import run_scan
    folder, layout, store = exam
    copy, pdf = ex.use_empty_copy(store, folder, layout, "Grace", "Hopper", "grace@x.org")
    copy2, pdf2 = ex.use_empty_copy(store, folder, layout, "Alan", "Turing", "alan@x.org")
    assert (copy, copy2) == (4, 5) and pdf.parent == folder / "scans" and pdf.read_bytes() != pdf2.read_bytes()
    assert "ADDED copy" in pymupdf.open(pdf)[0].get_text()
    run_scan(layout, store.work, [folder / "scans"], log=lambda _: None, drop_missing=True)
    for _ in range(2):   # and again: the files are known, nothing is dropped
        run_scan(layout, store.work, [folder / "scans"], log=lambda _: None, drop_missing=True)
    pages = store.db.execute("SELECT copy, page, status FROM pages ORDER BY copy, page").fetchall()
    assert [(r["copy"], r["page"]) for r in pages] == [(c, p) for c in (4, 5) for p in range(1, layout.n_pages + 1)]
    assert {r["status"] for r in pages} == {"ok"}
    assert ex.sync(store) == 2
    assert {(r["copy"], r["identifier"]) for r in store.db.execute("SELECT * FROM sheets")} == {
        (4, "grace@x.org"), (5, "alan@x.org")}
    with pytest.raises(ValueError, match="already made"):
        ex.use_empty_copy(store, folder, layout, "Grace", "Hopper", "grace@x.org")
    # marked as such in the scores export (Results: the "added" row flag, test_gui)
    assert store.added_copies() == {4, 5}
    import csv
    from ocram.export import export_scores
    export_scores(store, folder / "export" / "scores.csv")
    with open(folder / "export" / "scores.csv", newline="", encoding="utf-8-sig") as f:
        shown = {r["copy"]: r["identification"] for r in csv.DictReader(f) if r["copy"]}
    assert shown == {"4": "added copy", "5": "added copy"}


def test_absent_without_a_scanned_copy(exam):
    """Absent with no scan: the student's own printed copy, else the lowest unused unnamed copy, else the next
    number; 0% in the scores export; off frees the copy; next_copy skips a number held this way."""
    import csv
    from ocram.export import export_scores
    folder, layout, store = exam
    with store.db:
        store.db.executemany("INSERT INTO students VALUES (?, ?, ?, ?)", [
            ("ada@x.org", "Ada", "Lovelace", 1), ("b@x.org", "Bob", "B", 2), ("c@x.org", "Cy", "C", 3),
            ("d@x.org", "Di", "D", 4)])
    assert ex.set_absent_without_scan(store, folder, "ada@x.org", True) == 1   # printed with her name
    assert ex.set_absent_without_scan(store, folder, "b@x.org", True) == 2     # the lowest unnamed unused
    assert ex.set_absent_without_scan(store, folder, "c@x.org", True) == 3
    assert ex.set_absent_without_scan(store, folder, "d@x.org", True) == 4     # none left: the next number
    assert ex.set_absent_without_scan(store, folder, "d@x.org", True) == 4     # again: the same copy
    assert ex.absent_without_scan(store) == {"ada@x.org": 1, "b@x.org": 2, "c@x.org": 3, "d@x.org": 4}
    assert ex.next_copy(store, folder) == 5 and store.absent_copies() == [1, 2, 3, 4]
    export_scores(store, folder / "export" / "scores.csv")
    with open(folder / "export" / "scores.csv", newline="", encoding="utf-8-sig") as f:
        rows = {r["copy"]: (r["identification"], r["percent"]) for r in csv.DictReader(f) if r["copy"]}
    assert rows["4"] == ("absent", "0.00")
    assert ex.set_absent_without_scan(store, folder, "b@x.org", False) == 2
    assert not store.db.execute("SELECT 1 FROM sheets WHERE copy = 2").fetchone()
    assert [c for c, _ in ex.unused_copies(store, folder)] == [2]   # free again
    assert ex.set_absent_without_scan(store, folder, "b@x.org", False) is None


def test_printed_copy_of_a_student(exam):
    folder, layout, store = exam
    assert ex.printed_copy_of(store, "ada@x.org") == 1   # printed with her name
    assert ex.printed_copy_of(store, "ADA@x.org ") == 1   # as identifiers are compared
    assert ex.printed_copy_of(store, "grace@x.org") is None and ex.printed_copy_of(store, "") is None


def test_a_student_with_a_confirmed_copy_cannot_be_removed(exam):
    folder, layout, store = exam
    ex.add_extra(store, "Grace", "Hopper", "grace@x.org")
    with store.db:
        store.db.execute("INSERT INTO sheets (copy, identifier, status) VALUES (4, 'grace@x.org', 'confirmed')")
    with pytest.raises(ValueError, match="confirmed"):
        ex.remove_extra(store, "grace@x.org")
