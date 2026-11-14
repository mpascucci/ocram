"""The exam as printed, frozen in export/ (ocram/snapshot.py), and Read with it."""

import shutil
import zipfile
from pathlib import Path

import pytest

from ocram import snapshot
from ocram.examfolder import STYLE_SOURCE, config, exam_folder_of, save_config
from ocram.export import scores_name
from ocram.items import parse_items
from ocram.layout import load_layout
from ocram.store import Store
from test_part3 import read_run  # noqa: F401  (module fixture: scan + read)

DATA = Path(__file__).with_name("data")
STEM = "midterm_CP1-Fall2026"


def exam_folder(tmp_path: Path) -> Path:
    """A working folder as the generation app leaves it after a build (layout file in build/)."""
    folder = tmp_path / "exam"
    (folder / "build").mkdir(parents=True)
    for f in (f"{STEM}.typ", f"{STEM}.pdf"):
        shutil.copy(DATA / f, folder)
    for f in (f"{STEM}.omr.csv", f"{STEM}.items.json"):
        shutil.copy(DATA / f, folder / "build")
    shutil.copy(STYLE_SOURCE, folder / "build")
    (folder / "README.md").write_text("notes\n", encoding="utf-8")
    save_config(folder, {"source": STEM + ".typ"})
    return folder


def make(folder: Path) -> Path:
    source = folder / f"{STEM}.typ"
    out = folder / "export" / f"{STEM}_copies_to_print.pdf"
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(b"%PDF print")
    return snapshot.make(folder, source, load_layout(folder / "build" / f"{STEM}.omr.csv"), out, 3, 0, None)


def test_make_and_extract(tmp_path):
    folder = exam_folder(tmp_path)
    snap = make(folder)
    assert snap.parent == folder and snap.name.startswith(f"{STEM}_snapshot_")
    with zipfile.ZipFile(snap) as z:
        # paths of the working folder: unzipped there, it restores the exam
        assert set(z.namelist()) == {f"{STEM}.typ", f"{STEM}.pdf", "README.md", "build/exam.toml",
                                     f"export/{STEM}_copies_to_print.pdf", "build/omr.typ",
                                     f"build/{STEM}.omr.csv", f"build/{STEM}.items.json", "build/exam.json"}
    data = snapshot.info(snap)
    assert not (folder / "build" / "exam.json").exists()   # only in the zip
    assert data["course"] == "CP1 — Computer Programming 1" and data["title"] == "Midterm Exam · Fall 2026"
    assert data["pages"] == 7 and data["copies"] == 3 and len(data["items"]) == 24 and data["created"]
    assert data["course_code"] == "CP1"   # from the exam identifier
    texts = parse_items(folder / f"{STEM}.typ")
    assert snapshot.item_texts(data) == {k: texts[k] for k in snapshot.item_texts(data)}
    layout = load_layout(snapshot.extract(snap, folder))
    assert layout.path.parent == folder / "build" / "read" / "exam" and layout.n_pages == 7
    assert parse_items(layout.path.with_name(f"{STEM}.typ")) == texts   # the items file unpacked too
    assert layout.pdf_path().exists() and scores_name(layout) == "CP1_Midterm_Exam_Fall_2026_scores.csv"
    # a new snapshot replaces it while no scans were read
    assert snapshot.read_with(folder) is None
    assert snapshot.current(folder) == snap


def test_exam_toml_of_the_snapshot(tmp_path, read_run):
    """Grading reads the snapshot's exam.toml, not the folder's; a grading never exported is not
    remembered; Export puts it in the snapshot; a new snapshot keeps the previous one in previous_snapshots/."""
    import ocram.gui.app as A
    import ocram.gui.grading_scale as GS
    _, work, *_ = read_run
    folder = exam_folder(tmp_path)
    save_config(folder, config(folder) | {"id_label": "Student ID"})
    snap = make(folder)
    assert snapshot.exam_config(folder)["id_label"] == "Student ID"
    save_config(folder, {"source": STEM + ".typ", "id_label": "Other"})   # the folder's file changes: ignored
    A.CTX.work = folder / "build" / "read"
    A.CTX.settings = dict(A.CTX.settings)
    GS.PENDING.clear()
    assert GS.grading_config(folder)["id_label"] == "Student ID"
    GS.save_exam_grading({**GS.exam_grading()[0], "grade_method": "scale", "grade_scale": "P=60"})
    assert GS.exam_grading()[0]["grade_scale"] == "P=60" and GS.exam_grading()[1]
    assert "grade_method" not in snapshot.exam_config(folder)          # not exported: not in the snapshot
    GS.PENDING.clear()                                                  # the app restarted
    assert not GS.exam_grading()[1]
    GS.save_exam_grading({**GS.exam_grading()[0], "grade_method": "scale", "grade_scale": "P=60"})
    shutil.copytree(work, folder / "build" / "read", dirs_exist_ok=True)
    snapshot.add_results(folder, folder / "build" / "read", None, None, exam=GS.grading_config(folder))
    GS.PENDING.clear()
    assert snapshot.exam_config(folder)["grade_scale"] == "P=60" and GS.exam_grading()[1]
    with zipfile.ZipFile(snap) as z:
        assert z.testzip() is None


def test_new_snapshot_keeps_the_previous(tmp_path):
    folder = exam_folder(tmp_path)
    import time
    first = make(folder)
    time.sleep(1.1)   # the name carries the second
    second = make(folder)
    assert second != first and snapshot.current(folder) == second
    assert (folder / snapshot.PREVIOUS / first.name).exists() and not first.exists()


def test_refused_after_read(tmp_path, read_run):
    _, work, *_ = read_run
    folder = exam_folder(tmp_path)
    shutil.copytree(work, folder / "build" / "read")   # scans already read (the store)
    assert snapshot.read_with(folder) == ""
    with pytest.raises(RuntimeError, match="already read"):
        make(folder)


def test_read_with_snapshot(tmp_path, read_run):
    """Read in the GUI uses the snapshot: edits and builds after printing don't matter."""
    import ocram.gui.app as A
    from ocram.gui.scanread import scan_and_read
    _, work, *_ = read_run
    folder = exam_folder(tmp_path)
    snap = make(folder)
    built = folder / "build" / f"{STEM}.items.json"   # as if edited and built again
    built.write_text(built.read_text(encoding="utf-8").replace("list", "Edited"), encoding="utf-8")
    shutil.copytree(work.parent / "scans", folder / "scans")
    A.CTX.settings = dict(A.CTX.settings)
    scan_and_read(folder, None, False)(lambda _: None, lambda *_: None)
    assert (folder / "build" / "read" / "results.sqlite").exists()
    store = Store(folder / "build" / "read")
    try:
        meta = dict(store.db.execute("SELECT key, value FROM meta").fetchall())
        assert meta["snapshot"] == snap.name
        assert meta["layout"] == f"build/read/exam/{STEM}.omr.csv"   # relative to the working folder
        assert store.recorded_layout()[0].parent == (folder / "build" / "read" / "exam").resolve()
        assert len(store.copies()) == 3
        texts = [r[0] for r in store.db.execute("SELECT text FROM items WHERE text != ''")]
        assert texts and not any("Edited" in t for t in texts) and any("list" in t for t in texts)
    finally:
        store.close()
    with pytest.raises(RuntimeError, match="already read"):
        make(folder)


def test_layout_recorded_on_windows(tmp_path, read_run):
    """TEMPORARY fallback: a store made on Windows records `C:\\...\\x.omr.csv`; read elsewhere, the
    layout is found by its file name in build/ and recorded again, relative."""
    from ocram.export import layout_of
    _, work, *_ = read_run
    store = Store(work)
    try:
        original = layout_of(store).path
        want = original.name
        build = exam_folder_of(work) / "build"   # where the exam's build left it
        build.mkdir(exist_ok=True)
        shutil.copy2(original, build / want)
        with store.db:
            store.db.execute("UPDATE meta SET value = ? WHERE key = 'layout'",
                             (f"C:\\Users\\someone\\Dev\\old exam\\build\\{want}",))
        assert store.recorded_layout()[1] == want
        found = layout_of(store)
        assert found.path.name == want
        row = store.db.execute("SELECT value FROM meta WHERE key = 'layout'").fetchone()
        assert row[0] and not row[0].startswith("C:") and row[0].endswith(want)
    finally:
        store.close()


def test_print_step(tmp_path):
    """Make exam copies PDF in the generation app: the copies in export/, copies.csv in build/,
    the snapshot with the class list."""
    from ocram.gui.generate import print_pdf
    from ocram.roster import Student, write_roster
    folder = exam_folder(tmp_path)
    roster = folder / "class_list.csv"
    students = [Student("Ana", "Lopez", "ana.lopez26@example.edu", 2)]
    write_roster(students, roster)
    source = folder / f"{STEM}.typ"
    out = folder / "export" / f"{STEM}_copies_to_print.pdf"
    print_pdf(source, out, students, 1, roster)(lambda _: None, lambda *_: None)
    assert out.exists() and (folder / "build" / "copies.csv").exists() and not (folder / "copies.csv").exists()
    snap = snapshot.current(folder)
    with zipfile.ZipFile(snap) as z:
        assert {"class_list.csv", "build/copies.csv", f"export/{out.name}"} <= set(z.namelist())
    data = snapshot.info(snap)
    assert data["copies"] == 2 and data["named_copies"] == 1 and data["print_pdf"] == f"export/{out.name}"
    roster.unlink()                                  # gone from the exam folder: the snapshot's copy
    assert snapshot.roster(folder).read_text(encoding="utf-8-sig").startswith("First name")


def test_export_completes_the_snapshot(tmp_path, read_run):
    """Each Export adds the results to the snapshot, never changing the entries of Make
    exam copies PDF; with the scans, the snapshot restores everything (build/ deleted)."""
    import numpy as np
    import ocram.gui.app as A
    from ocram.gui.scanread import scan_and_read
    from ocram.scanio import read_png
    _, work, *_ = read_run
    folder = exam_folder(tmp_path)
    snap = make(folder)
    with zipfile.ZipFile(snap) as z:
        printed = {e.filename: z.read(e.filename) for e in z.infolist()}
    shutil.copytree(work.parent / "scans", folder / "scans")
    A.CTX.settings = dict(A.CTX.settings)
    read = scan_and_read(folder, None, False)
    read(lambda _: None, lambda *_: None)
    store = Store(folder / "build" / "read")
    with store.db:
        store.db.execute("INSERT INTO meta VALUES ('kept', 'yes')")   # stands for the grading work
    images = {k: read_png(p) for k, p in store.page_images().items()}
    store.close()
    export = folder / "export"
    (export / "correction-pdf").mkdir()
    pdfs = [export / "correction-pdf" / "Lopez_Ana_c001.pdf", export / "correction-pdf" / "copy002.pdf"]
    for p in pdfs:
        p.write_bytes(b"%PDF annotated")
    scores = export / "CP1_Midterm_Exam_Fall_2026_scores.csv"
    scores.write_text("first,last\n", encoding="utf-8")
    snapshot.add_results(folder, folder / "build" / "read", scores, pdfs)
    snapshot.add_results(folder, folder / "build" / "read", scores, pdfs[:1])   # again: replaced, not added
    with zipfile.ZipFile(snap) as z:
        names = z.namelist()
        assert all(z.read(n) == b for n, b in printed.items())      # the exam as printed, unchanged
        assert len(names) == len(set(names))
        assert set(names) - set(printed) == {"build/read/results.sqlite", f"export/{scores.name}",
                                             "export/correction-pdf/Lopez_Ana_c001.pdf"}
    # build/ deleted: Read takes the store back from the snapshot and writes the images again
    shutil.rmtree(folder / "build")
    assert snapshot.read_with(folder) == snap.name                  # still no new copies
    read(lambda _: None, lambda *_: None)
    store = Store(folder / "build" / "read")
    try:
        assert store.db.execute("SELECT value FROM meta WHERE key = 'kept'").fetchone()[0] == "yes"
        again = store.page_images()
        assert set(again) == set(images)
        for k, p in again.items():
            assert np.array_equal(read_png(p), images[k]), k
    finally:
        store.close()


def test_older_snapshot_has_exam_toml_in_export(tmp_path):
    """A snapshot made before exam.toml moved to build/ has it as export/exam.toml: still read (TEMPORARY)."""
    folder = exam_folder(tmp_path)
    snap = make(folder)
    old = snap.with_name("old.zip")
    with zipfile.ZipFile(snap) as src, zipfile.ZipFile(old, "w") as z:
        for entry in src.infolist():
            z.writestr("export/exam.toml" if entry.filename == "build/exam.toml" else entry.filename,
                       src.read(entry.filename))
    snap.unlink()
    old.rename(snap)
    assert snapshot.exam_config(folder)["source"] == f"{STEM}.typ"
