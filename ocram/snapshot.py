"""The whole exam except the scans, in one file: <exam folder>/<name>_snapshot_<date-time>.zip.

Its entries are paths of the working folder, so unzipping it there (next to scans/)
restores the exam:

    <name>.typ, <name>.pdf, <name>_solutions.pdf, the class list, README.md
    build/exam.toml, export/<name>_copies_to_print.pdf, images/ (the image cards' files)
    build/omr.typ, build/<name>.omr.csv, build/<name>.items.json, build/copies.csv, build/exam.json
    (only in the zip, not in the folder), and the rest of build/ (not build/read/)
                                  written by Make exam copies PDF (generation app): a new zip,
                                  never changed afterwards
    build/read/results.sqlite, export/<scores>.csv, export/correction-pdf/...
                                  added (or replaced) by each Export (correction app)

exam.json: when it was made, the exam's heading, pages, copies, the generation entries,
and every graded item with its text, solution, error budget and weight. Read takes the exam as
printed from the zip, unpacked into build/read/exam/, so editing or rebuilding the exam
afterwards can't change how its scans are read and graded; the results store records
which snapshot it used. Once scans have been read, a new snapshot is refused (the
scanned pages belong to the old layout).
"""

import json
import os
import sqlite3
import tempfile
import tomllib
import zipfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .examfolder import (BUILD, CORRECTION_PDF, EXAM_FILE, EXPORT, READ, config, config_text,
                         info_dir_old, items_file, read_dir, results_db, save_config)
from .items import ItemText, heading, parse_items
from .layout import Layout

EXAM_JSON = f"{BUILD}/exam.json"
RESULTS = f"{BUILD}/{READ}/results.sqlite"
EXAM_ENTRY = f"{BUILD}/{EXAM_FILE}"   # the snapshot's copy of exam.toml
EXAM_ENTRY_OLD = f"{EXPORT}/{EXAM_FILE}"   # where older snapshots have it. TEMPORARY: remove before the release
EXTRACTED = "exam"   # in build/read/: the exam as printed, unpacked for Read
PREVIOUS = "previous_snapshots"   # in the working folder: the snapshots replaced by a newer one


def current(folder: Path) -> Path | None:
    """The exam's snapshot (the newest, if there are several); one left in export/ or
    export/exam_info/ by an older version is moved to the root."""
    for old_dir in (folder / EXPORT, info_dir_old(folder)):
        for old in old_dir.glob("*_snapshot_*.zip"):
            old.rename(folder / old.name)
    try:
        info_dir_old(folder).rmdir()   # emptied
    except OSError:
        pass
    found = sorted(folder.glob("*_snapshot_*.zip"))
    return found[-1] if found else None


def _old_format(z: zipfile.ZipFile) -> bool:
    """A snapshot of an older version: flat, exam.json at the top."""
    return EXAM_JSON not in z.namelist()


def info(path: Path) -> dict:
    """exam.json of a snapshot."""
    with zipfile.ZipFile(path) as z:
        return json.loads(z.read("exam.json" if _old_format(z) else EXAM_JSON))


def read_with(folder: Path) -> str | None:
    """Name of the snapshot the scans of this folder were read with: "" if they were read
    without one (older folders), None if no scans were read (by the results store, or
    the one exported into the snapshot)."""
    db = results_db(read_dir(folder))
    if not db.exists():
        snap = current(folder)
        if snap:
            with zipfile.ZipFile(snap) as z:
                if RESULTS in z.namelist():
                    return snap.name
        return None
    con = sqlite3.connect(db)
    try:
        if not con.execute("SELECT name FROM sqlite_master WHERE name = 'pages'").fetchone() \
                or not con.execute("SELECT 1 FROM pages LIMIT 1").fetchone():
            return None
        row = con.execute("SELECT value FROM meta WHERE key = 'snapshot'").fetchone()
        return row[0] if row else ""
    finally:
        con.close()


def check_replace(folder: Path) -> None:
    """Refuse a new snapshot once scans were read (with the current one, or without any)."""
    used = read_with(folder)
    if used is not None:
        raise RuntimeError(f"scans were already read with {used or 'the current exam files'}: the scanned pages "
                           f"belong to that version, so new copies can't be made. To start over, move "
                           f"build/read/ and the snapshot away.")


def _generation_files(folder: Path, source: Path, print_pdf: Path, roster: Path | None) -> list[Path]:
    """What Make exam copies PDF puts in the snapshot: the root files, export/ (the exam copies
    PDF), images/ (the image cards' files), and build/ (exam.toml too) except build/read/."""
    root = [source, source.with_suffix(".pdf"), source.with_name(source.stem + "_solutions.pdf"), roster,
            folder / "README.md"]
    build = folder / BUILD
    built = [p for p in sorted(build.rglob("*")) if p.is_file() and (build / READ) not in p.parents]
    images = [p for p in sorted((folder / "images").rglob("*")) if p.is_file()]
    return [p for p in root + [print_pdf] + images + built if p and p.exists()]


def make(folder: Path, source: Path, layout: Layout, print_pdf: Path, copies: int, named: int,
         roster: Path | None, printing: dict | None = None) -> Path:
    """Write a new snapshot (replacing the previous one), with build/exam.json in the zip only
    (build/exam.toml is in it, moved there from an older place first); returns its path. `printing`: the print
    settings used (font, embedding, bubble thresholds), recorded as exam.json's "print"."""
    check_replace(folder)
    created = datetime.now()
    save_config(folder, config(folder))   # in build/ (an older folder: moved), as it is printed
    course, title = heading(items_file(source))
    texts = parse_items(source)
    items = [asdict(texts.get((g.question, g.part)) or ItemText(g.question, g.part))
             | {"error_budget": g.error_budget, "weight": g.weight, "bonus": g.bonus} for g in layout.grading]
    files = _generation_files(folder, source, print_pdf, roster)
    names = [p.relative_to(folder).as_posix() for p in files if p != folder / EXAM_JSON]
    data = {"created": created.isoformat(timespec="seconds"), "course": course, "title": title,
            # the first part of the exam identifier <course>-<term>-<exam>
            "course_code": layout.exam.split("-")[0],
            "exam": layout.exam, "version": layout.version, "source": source.name,
            "layout": layout.path.relative_to(folder).as_posix(), "pdf": source.with_suffix(".pdf").name,
            "pages": layout.n_pages, "total_weight": sum(g.weight for g in layout.grading if not g.bonus),
            "print_pdf": print_pdf.relative_to(folder).as_posix(), "copies": copies, "named_copies": named,
            "roster": roster.name if roster and roster.exists() else "",
            "copies_csv": f"{BUILD}/copies.csv" if (folder / BUILD / "copies.csv").exists() else "",
            "files": names + [EXAM_JSON], "items": items, "print": printing or {}}
    out = folder / f"{source.stem}_snapshot_{created:%Y%m%d-%H%M%S}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            if p != folder / EXAM_JSON:
                z.write(p, p.relative_to(folder).as_posix())
        z.writestr(EXAM_JSON, json.dumps(data, ensure_ascii=False, indent=1))
    (folder / EXAM_JSON).unlink(missing_ok=True)   # only in the zip; a loose one of an older version goes
    for old in folder.glob("*_snapshot_*.zip"):   # the previous ones are kept, not deleted
        if old != out:
            kept = folder / PREVIOUS
            kept.mkdir(exist_ok=True)
            target, n = kept / old.name, 1
            while target.exists():
                n += 1
                target = kept / f"{old.stem}-{n}{old.suffix}"
            old.rename(target)
    return out


def entry_text(folder: Path, name: str) -> str | None:
    """The text of an entry of the snapshot (`build/exam.key`...); None without a snapshot or without the entry."""
    snap = current(folder)
    if snap is None:
        return None
    try:
        with zipfile.ZipFile(snap) as z:
            return z.read(name).decode("utf-8")
    except (KeyError, OSError, zipfile.BadZipFile):
        return None


def exam_config(folder: Path) -> dict:
    """The snapshot's copy of exam.toml (the grading scales of the last export included); {} without one."""
    snap = current(folder)
    if snap is None:
        return {}
    try:
        with zipfile.ZipFile(snap) as z:
            names = set(z.namelist())
            entry = EXAM_ENTRY if EXAM_ENTRY in names else EXAM_ENTRY_OLD   # TEMPORARY: older snapshots
            return tomllib.loads(z.read(entry).decode("utf-8"))
    except (KeyError, OSError, tomllib.TOMLDecodeError):
        return {}


def add_results(folder: Path, work: Path, scores: Path | None, pdfs: list[Path] | None,
                exam: dict | None = None) -> Path:
    """After an Export: put the results store, the scores and the annotated PDFs in the snapshot,
    replacing the ones of the previous export; `scores` or `pdfs` None: not exported this time, the
    snapshot's kept. `exam`: the exam.toml to keep in the snapshot (the grading scales exported with),
    else its copy is kept. The other entries written by Make exam copies PDF are copied unchanged.
    Returns the snapshot."""
    snap = current(folder)
    if snap is None:
        raise ValueError("no snapshot of the exam (make the exam copies PDF in the generation app)")
    data = info(snap)
    generation = set(data.get("files", []))
    ours = {RESULTS} | ({f"{EXPORT}/{scores.name}"} if scores else set()) \
        | {f"{EXPORT}/{CORRECTION_PDF}/{p.name}" for p in pdfs or []}
    if ours & generation:
        raise ValueError(f"export entries clash with the exam as printed: {', '.join(sorted(ours & generation))}")

    def exported(name: str) -> bool:
        """An entry of a previous export (replaced now)."""
        return name == RESULTS or (exam is not None and name in (EXAM_ENTRY, EXAM_ENTRY_OLD)) or (pdfs is not None and name.startswith(f"{EXPORT}/{CORRECTION_PDF}/")) or (
            scores is not None and name.startswith(f"{EXPORT}/")
            and name.endswith(("_scores.csv", "_scores.xlsx", "_scores.ods")) and name not in generation)

    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        # a consistent copy of the store, even while the app has it open
        db = Path(tmp) / "results.sqlite"
        src, dst = sqlite3.connect(results_db(work)), sqlite3.connect(db)
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
        new = Path(tmp) / snap.name
        with zipfile.ZipFile(snap) as old, zipfile.ZipFile(new, "w", zipfile.ZIP_DEFLATED) as z:
            for entry in old.infolist():
                if not exported(entry.filename):
                    z.writestr(entry, old.read(entry.filename))   # same bytes, same date
            z.write(db, RESULTS)
            if exam is not None:
                z.writestr(EXAM_ENTRY, config_text(exam))
            if scores:
                z.write(scores, f"{EXPORT}/{scores.name}")
            for p in pdfs or []:
                z.write(p, f"{EXPORT}/{CORRECTION_PDF}/{p.name}")
        os.replace(new, snap)
    return snap


def clear_events(folder: Path) -> bool:
    """The grading statistics' detailed record deleted from the snapshot's copy of the results store
    too (restore_results would bring it back); the rest of the snapshot unchanged. True if there
    was a copy."""
    snap = current(folder)
    if snap is None:
        return False
    with zipfile.ZipFile(snap) as z:
        if RESULTS not in z.namelist():
            return False
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        db = Path(tmp) / "results.sqlite"
        with zipfile.ZipFile(snap) as z:
            db.write_bytes(z.read(RESULTS))
        con = sqlite3.connect(db)
        try:
            if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'events'").fetchone():
                con.execute("DELETE FROM events")
                con.commit()
            con.execute("VACUUM")   # no trace left in the file's free pages
        finally:
            con.close()
        new = Path(tmp) / snap.name
        with zipfile.ZipFile(snap) as old, zipfile.ZipFile(new, "w", zipfile.ZIP_DEFLATED) as z:
            for entry in old.infolist():
                if entry.filename != RESULTS:
                    z.writestr(entry, old.read(entry.filename))
            z.write(db, RESULTS)
        os.replace(new, snap)
    return True


def restore_results(folder: Path) -> bool:
    """No results store in build/read/ (build/ deleted, or the exam unzipped elsewhere):
    take the one of the last export from the snapshot, with the exam as printed it was
    read with (build/read/exam/). Returns True if it did. Page images and crops are
    written again by the next Read."""
    if not folder.is_dir():
        return False
    db = results_db(read_dir(folder))
    snap = current(folder)
    if db.exists() or snap is None:
        return False
    with zipfile.ZipFile(snap) as z:
        if RESULTS not in z.namelist():
            return False
        db.parent.mkdir(parents=True, exist_ok=True)
        db.write_bytes(z.read(RESULTS))
    extract(snap, folder)
    return True


def extract(path: Path, folder: Path) -> Path:
    """Unpack the exam as printed (source, PDFs, layout and items files, copies.csv, class list,
    exam.json) into build/read/exam/, replacing what was there; returns its layout file."""
    dest = read_dir(folder) / EXTRACTED
    dest.mkdir(parents=True, exist_ok=True)
    for old in dest.iterdir():
        if old.is_file():
            old.unlink()
    data = info(path)
    with zipfile.ZipFile(path) as z:
        if _old_format(z):
            z.extractall(dest)
            return dest / data["layout"]
        stem = data["source"].removesuffix(".typ")
        wanted = [data["source"], data["pdf"], data["layout"], f"{BUILD}/{stem}.items.json", data.get("copies_csv"),
                  data.get("roster"), EXAM_JSON, stem + "_solutions.pdf"]
        for name in filter(None, wanted):
            if name in z.namelist():
                (dest / Path(name).name).write_bytes(z.read(name))
    return dest / Path(data["layout"]).name


def roster(folder: Path) -> Path | None:
    """The snapshot's class list (unpacked into build/read/exam/ if needed), if it has one."""
    snap = current(folder)
    name = info(snap)["roster"] if snap else ""
    if not name:
        return None
    dest = read_dir(folder) / EXTRACTED / name
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(snap) as z:
            dest.write_bytes(z.read(name))
    return dest


def item_texts(data: dict) -> dict[tuple[str, str], ItemText]:
    """The item texts of exam.json, as ocram.items.parse_items gives them."""
    fields = ItemText.__dataclass_fields__
    return {(i["question"], i["part"]): ItemText(**{k: v for k, v in i.items() if k in fields} |
                                                 {"areas": [tuple(a) for a in i.get("areas", [])]})
            for i in data["items"]}
