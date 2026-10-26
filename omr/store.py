"""The results store: one SQLite file per exam in the work folder.

Part 2 owns the tables below; parts 3 and 4 add theirs to the same file.
Image paths are stored relative to the work folder.
"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from .examfolder import results_db
from .layout import Layout

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_files (
    id       INTEGER PRIMARY KEY,
    path     TEXT NOT NULL,
    sha256   TEXT NOT NULL UNIQUE,
    n_images INTEGER,               -- NULL while the file is being processed
    added    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pages (
    id            INTEGER PRIMARY KEY,
    file_id       INTEGER NOT NULL REFERENCES scan_files(id),
    idx           INTEGER NOT NULL, -- image index in the file, from 0
    status        TEXT NOT NULL,    -- ok | flagged | blank | ignored (by the user)
    copy          INTEGER,
    page          INTEGER,
    qr_text       TEXT,
    image         TEXT,             -- aligned page, or the raw scan if it couldn't be aligned
    aligned       INTEGER NOT NULL,
    markers       TEXT,             -- IDs found, e.g. "0,1,2,3"
    method        TEXT,
    warp_error_mm REAL,
    rotation_deg  REAL,
    transform     TEXT,             -- JSON 3x3, scan pixels -> reference pixels
    ink           REAL,
    problem       TEXT,             -- why the page was not recognised (copy NULL)
    assigned      TEXT,             -- 'manual': copy and page chosen by the user
    footer        TEXT,             -- "copy/page" read by the model on the footer of a page not
                                    -- recognised ("" nothing usable): omr/footer.py
    UNIQUE (file_id, idx)
);
CREATE TABLE IF NOT EXISTS flags (
    id       INTEGER PRIMARY KEY,
    page_id  INTEGER REFERENCES pages(id),
    copy     INTEGER,
    page     INTEGER,
    kind     TEXT NOT NULL,
    message  TEXT NOT NULL,
    resolved INTEGER NOT NULL DEFAULT 0
);
"""

# Part 3 (optical reading). A sheet is one printed copy, identified by its number.
SCHEMA_READ = """
CREATE TABLE IF NOT EXISTS students (
    identifier TEXT PRIMARY KEY,         -- student ID or email, as in the class list
    first_name TEXT NOT NULL,
    last_name  TEXT NOT NULL,
    row        INTEGER
);
CREATE TABLE IF NOT EXISTS items (
    question TEXT NOT NULL,
    part     TEXT NOT NULL,              -- '' for a question without parts
    max      REAL NOT NULL,
    weight   REAL NOT NULL,
    bonus    INTEGER NOT NULL,
    text     TEXT,                       -- question text (from the .tex source)
    solution TEXT,
    edited   INTEGER NOT NULL DEFAULT 0, -- max/weight changed in the GUI: keep on re-runs
    PRIMARY KEY (question, part)
);
CREATE TABLE IF NOT EXISTS sheets (
    copy     INTEGER PRIMARY KEY,
    identifier TEXT,                     -- proposed or confirmed student
    status   TEXT NOT NULL,              -- unidentified | proposed | confirmed
    distance REAL,                       -- of the proposed student (0 = perfect)
    margin   REAL,                       -- distance gap to the second candidate
    clear    INTEGER,                    -- proposal good and well ahead of the second
    reading_id INTEGER                   -- the id_readings row the proposal comes from
);
CREATE TABLE IF NOT EXISTS candidates (
    copy     INTEGER NOT NULL,
    rank     INTEGER NOT NULL,
    identifier TEXT NOT NULL,
    distance REAL NOT NULL,
    d_first  REAL, d_last REAL, d_identifier REAL,
    PRIMARY KEY (copy, rank)
);
CREATE TABLE IF NOT EXISTS id_readings (
    id           INTEGER PRIMARY KEY,
    copy         INTEGER NOT NULL,
    model        TEXT NOT NULL,
    dpi          INTEGER NOT NULL,
    ok           INTEGER NOT NULL,       -- valid answer from the model
    first_name   TEXT, last_name TEXT, identifier TEXT,
    raw          TEXT,                   -- model answer as received
    seconds      REAL,
    time         TEXT,
    UNIQUE (copy, model, dpi)
);
CREATE TABLE IF NOT EXISTS bubbles (
    copy     INTEGER NOT NULL,
    page     INTEGER NOT NULL,
    question TEXT NOT NULL, part TEXT NOT NULL,
    kind     TEXT NOT NULL,              -- choice | multichoice
    label    TEXT NOT NULL,              -- A, B, ...
    correct  INTEGER NOT NULL,
    x REAL, y REAL, w REAL, h REAL,
    fill     REAL,                       -- darkness inside, minus the blank sheet
    outside  REAL,                       -- darkness in a ring around it, minus the blank sheet
    class    TEXT,                       -- empty | filled | crossed | ambiguous
    PRIMARY KEY (copy, question, part, label)
);
CREATE TABLE IF NOT EXISTS marks (
    id       INTEGER PRIMARY KEY,
    copy     INTEGER NOT NULL,
    question TEXT NOT NULL, part TEXT NOT NULL,
    page     INTEGER NOT NULL,
    x REAL, y REAL,                      -- page coordinates (mm)
    kind     TEXT NOT NULL,              -- X (1 error) | ~ (0.5)
    source   TEXT NOT NULL,              -- auto | manual
    comment  TEXT
);
CREATE TABLE IF NOT EXISTS crops (
    copy     INTEGER NOT NULL,
    question TEXT NOT NULL, part TEXT NOT NULL,
    n        INTEGER NOT NULL,           -- answer areas of the same item, from 1
    page     INTEGER NOT NULL,
    image    TEXT NOT NULL,
    x REAL, y REAL, w REAL, h REAL,      -- crop rectangle on the page (mm)
    PRIMARY KEY (copy, question, part, n)
);
CREATE TABLE IF NOT EXISTS transcriptions (
    copy     INTEGER NOT NULL,
    question TEXT NOT NULL, part TEXT NOT NULL,
    n        INTEGER NOT NULL,
    text     TEXT NOT NULL,
    model    TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    seconds  REAL,
    time     TEXT,
    PRIMARY KEY (copy, question, part, n)
);
"""

# Part 4 (grading in the GUI)
SCHEMA_GRADE = """
CREATE TABLE IF NOT EXISTS comments (
    id       INTEGER PRIMARY KEY,
    copy     INTEGER NOT NULL,
    question TEXT NOT NULL, part TEXT NOT NULL,
    page     INTEGER NOT NULL,
    x REAL, y REAL,                      -- page coordinates (mm)
    text     TEXT NOT NULL,
    mode     TEXT NOT NULL,              -- inline | numbered
    source   TEXT NOT NULL,              -- manual | suggested (edited or not by the corrector)
    model    TEXT, raw TEXT,             -- for suggested comments: model and its raw suggestion
    time     TEXT
);
CREATE TABLE IF NOT EXISTS comment_library (
    question TEXT NOT NULL, part TEXT NOT NULL,
    text     TEXT NOT NULL,
    uses     INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (question, part, text)
);
CREATE TABLE IF NOT EXISTS comment_drafts (  -- comment box beside each answer area, not yet added
    copy     INTEGER NOT NULL,
    question TEXT NOT NULL, part TEXT NOT NULL,
    n        INTEGER NOT NULL,           -- answer area number
    text     TEXT NOT NULL,
    model    TEXT, raw TEXT,             -- when generated: model and its raw suggestion
    PRIMARY KEY (copy, question, part, n)
);
CREATE TABLE IF NOT EXISTS answers_done (  -- answers the corrector has finished grading
    copy     INTEGER NOT NULL,
    question TEXT NOT NULL, part TEXT NOT NULL,
    PRIMARY KEY (copy, question, part)
);
"""

# Flags recomputed from the whole pages table (after a scan run, and after the user
# assigns or ignores a page): they last as long as their cause
PAGE_FLAGS = ("unrecognised", "missing-page", "duplicate")
# flags of earlier versions, now the reason of an "unrecognised" flag
OLD_UNRECOGNISED = ("no-markers", "qr-unreadable", "qr-unknown", "wrong-exam", "wrong-page", "no-copy")
# a page not ignored by the user
USED = "status != 'ignored'"


class Store:
    def __init__(self, work: Path):
        self.work = work
        work.mkdir(parents=True, exist_ok=True)
        db = results_db(work)   # export/exam_info/ for a working folder
        db.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.executescript(SCHEMA_READ)
        self.db.executescript(SCHEMA_GRADE)
        # columns added after the first version of a table
        for table, column, sql_type in (("flags", "question", "TEXT"), ("flags", "part", "TEXT"),
                                        ("sheets", "reading_id", "INTEGER"),
                                        ("items", "comment_mode", "TEXT NOT NULL DEFAULT 'inline'"),
                                        ("items", "title", "TEXT"), ("items", "areas", "TEXT"),
                                        ("items", "section", "TEXT"), ("pages", "problem", "TEXT"),
                                        ("pages", "assigned", "TEXT"), ("pages", "footer", "TEXT")):
            if column not in {r["name"] for r in self.db.execute(f"PRAGMA table_info({table})")}:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")
                if (table, column) == ("pages", "problem"):
                    self._migrate_unrecognised()
        self.db.commit()

    def _migrate_unrecognised(self) -> None:
        """A store of an earlier version: its flags of unrecognised pages become the pages'
        reasons (the flag itself is recomputed)."""
        kinds = ",".join("?" * len(OLD_UNRECOGNISED))
        for r in self.db.execute(f"SELECT page_id, message FROM flags WHERE kind IN ({kinds})",
                                 OLD_UNRECOGNISED).fetchall():
            reason = r["message"].split(": ", 1)[-1]
            self.db.execute("UPDATE pages SET problem = ? WHERE id = ? AND copy IS NULL", (reason, r["page_id"]))
        self.db.execute(f"DELETE FROM flags WHERE kind IN ({kinds})", OLD_UNRECOGNISED)

    def close(self) -> None:
        self.db.close()

    # -- exam -----------------------------------------------------------------
    def bind_exam(self, layout: Layout) -> None:
        """Record the exam on first use; refuse a different exam afterwards."""
        meta = dict(self.db.execute("SELECT key, value FROM meta").fetchall())
        if not meta:
            with self.db:
                self.db.executemany("INSERT INTO meta VALUES (?, ?)", [
                    ("exam", layout.exam), ("version", layout.version),
                    ("n_pages", str(layout.n_pages)), ("layout", str(layout.path.resolve())),
                    ("created", datetime.now().isoformat(timespec="seconds"))])
        elif meta["exam"] != layout.exam or meta["n_pages"] != str(layout.n_pages):
            raise ValueError(f"{self.work} belongs to exam {meta['exam']} ({meta['n_pages']} pages), "
                             f"not {layout.exam} ({layout.n_pages} pages): use another work folder")
        elif meta.get("layout") != str(layout.path.resolve()):
            # the same exam, its layout file moved (e.g. into the working folder): record where it is now
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO meta VALUES ('layout', ?)", (str(layout.path.resolve()),))

    # -- scan files -----------------------------------------------------------
    def file_done(self, sha: str) -> bool:
        row = self.db.execute("SELECT n_images FROM scan_files WHERE sha256 = ?", (sha,)).fetchone()
        return row is not None and row["n_images"] is not None

    def update_path(self, sha: str, path: Path) -> None:
        """Record where a known file is now (the scans folder may have been moved)."""
        with self.db:
            self.db.execute("UPDATE scan_files SET path = ? WHERE sha256 = ?", (str(path.resolve()), sha))

    def start_file(self, path: Path, sha: str) -> int:
        """Register a file (or restart an interrupted one, dropping its partial pages)."""
        path = path.resolve()
        with self.db:
            row = self.db.execute("SELECT id FROM scan_files WHERE sha256 = ?", (sha,)).fetchone()
            if row:
                ids = [r["id"] for r in self.db.execute("SELECT id FROM pages WHERE file_id = ?", (row["id"],))]
                self.db.executemany("DELETE FROM flags WHERE page_id = ?", [(i,) for i in ids])
                self.db.execute("DELETE FROM pages WHERE file_id = ?", (row["id"],))
                self.db.execute("UPDATE scan_files SET path = ? WHERE id = ?", (str(path), row["id"]))
                return row["id"]
            cur = self.db.execute("INSERT INTO scan_files (path, sha256, added) VALUES (?, ?, ?)",
                                  (str(path), sha, datetime.now().isoformat(timespec="seconds")))
            return cur.lastrowid

    def finish_file(self, file_id: int, n_images: int) -> None:
        with self.db:
            self.db.execute("UPDATE scan_files SET n_images = ? WHERE id = ?", (n_images, file_id))

    # -- pages ----------------------------------------------------------------
    def add_page(self, file_id: int, idx: int, status: str, *, copy=None, page=None, qr_text=None,
                 image=None, aligned=False, markers=None, method=None, warp_error_mm=None,
                 rotation_deg=None, transform=None, ink=None, problem=None,
                 flags: list[tuple[str, str]] = ()) -> int:
        with self.db:
            cur = self.db.execute(
                """INSERT INTO pages (file_id, idx, status, copy, page, qr_text, image, aligned, markers,
                       method, warp_error_mm, rotation_deg, transform, ink, problem)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (file_id, idx, status, copy, page, qr_text, image, int(aligned),
                 ",".join(map(str, markers)) if markers is not None else None, method,
                 warp_error_mm, rotation_deg,
                 json.dumps(transform.tolist()) if transform is not None else None, ink, problem))
            page_id = cur.lastrowid
            self.db.executemany("INSERT INTO flags (page_id, copy, page, kind, message) VALUES (?, ?, ?, ?, ?)",
                                [(page_id, copy, page, kind, msg) for kind, msg in flags])
        return page_id

    def image_taken(self, image: str) -> bool:
        return self.db.execute("SELECT 1 FROM pages WHERE image = ?", (image,)).fetchone() is not None

    def pages(self) -> list[sqlite3.Row]:
        return self.db.execute(
            """SELECT p.*, f.path AS file FROM pages p JOIN scan_files f ON f.id = p.file_id
               ORDER BY p.copy IS NULL, p.copy, p.page, f.path, p.idx""").fetchall()

    # -- copies and flags -----------------------------------------------------
    def recompute_page_flags(self, n_pages: int | None = None) -> None:
        """Unrecognised, missing and duplicated pages, from all the pages not ignored."""
        if n_pages is None:
            n_pages = int(self.db.execute("SELECT value FROM meta WHERE key = 'n_pages'").fetchone()[0])
        kinds = ",".join("?" * len(PAGE_FLAGS))
        with self.db:
            self.db.execute(f"DELETE FROM flags WHERE kind IN ({kinds})", PAGE_FLAGS)
            new: list[tuple] = []
            for r in self.db.execute(f"""SELECT p.id, p.idx, p.problem, f.path FROM pages p
                                         JOIN scan_files f ON f.id = p.file_id
                                         WHERE p.copy IS NULL AND p.status NOT IN ('blank', 'ignored')
                                         ORDER BY f.path, p.idx"""):
                new.append((r["id"], None, None, "unrecognised", f"{Path(r['path']).name} page {r['idx'] + 1}: "
                            f"not recognised ({r['problem'] or 'reason unknown'})"))
            read = self.db.execute(f"SELECT id, copy, page FROM pages WHERE copy IS NOT NULL AND {USED}").fetchall()
            by_key: dict[tuple[int, int], list[int]] = {}
            for r in read:
                by_key.setdefault((r["copy"], r["page"]), []).append(r["id"])
            for (copy, page), ids in by_key.items():
                if len(ids) > 1:
                    for i in ids:
                        new.append((i, copy, page, "duplicate",
                                    f"copy {copy} page {page} was scanned {len(ids)} times: keep one, "
                                    "ignore the others"))
            for copy in sorted({c for c, _ in by_key}):
                for page in range(1, n_pages + 1):
                    if (copy, page) not in by_key:
                        new.append((None, copy, page, "missing-page", f"copy {copy} has no page {page}"))
            self.db.executemany("INSERT INTO flags (page_id, copy, page, kind, message) VALUES (?, ?, ?, ?, ?)", new)

    # -- pages the user assigns or ignores, scan files gone ---------------------
    def invalidate(self, copy: int | None, page: int | None) -> None:
        """What was read from the image of (copy, page), which changed: bubbles, automatic
        marks, crops (and their transcriptions), and for page 1 the identification (unless
        confirmed). The next Read reads it again."""
        if copy is None or page is None:
            return
        with self.db:
            self.db.execute("DELETE FROM bubbles WHERE copy = ? AND page = ?", (copy, page))
            self.db.execute("DELETE FROM marks WHERE copy = ? AND page = ? AND source = 'auto'", (copy, page))
            for r in self.db.execute("SELECT * FROM crops WHERE copy = ? AND page = ?", (copy, page)).fetchall():
                (self.work / r["image"]).unlink(missing_ok=True)
                self.db.execute("DELETE FROM transcriptions WHERE copy = ? AND question = ? AND part = ? AND n = ?",
                                (copy, r["question"], r["part"], r["n"]))
            self.db.execute("DELETE FROM crops WHERE copy = ? AND page = ?", (copy, page))
            for cached in (self.work / "gui").glob(f"*/**/c{copy:03d}.png"):   # the app's crops of this copy
                cached.unlink(missing_ok=True)
            if page == 1:
                self.db.execute("DELETE FROM id_readings WHERE copy = ?", (copy,))
                self.db.execute("DELETE FROM candidates WHERE copy = ?", (copy,))
                self.db.execute("DELETE FROM sheets WHERE copy = ? AND status != 'confirmed'", (copy,))

    def free_image(self, copy: int, page: int, page_id: int) -> str:
        """Image path for a page of (copy, page), not used by another page."""
        image = f"pages/c{copy:03d}-p{page:02d}.png"
        row = self.db.execute("SELECT id FROM pages WHERE image = ?", (image,)).fetchone()
        if row and row["id"] != page_id:
            image = f"pages/c{copy:03d}-p{page:02d}_id{page_id:04d}.png"
        return image

    def set_page(self, page_id: int, copy: int, page: int, *, assigned: str | None, qr_text=None) -> None:
        """File a page under (copy, page): its image renamed, what was read from both the old
        and the new place invalidated."""
        row = self.db.execute("SELECT * FROM pages WHERE id = ?", (page_id,)).fetchone()
        image = self.free_image(copy, page, page_id)
        if row["image"] and row["image"] != image and (self.work / row["image"]).exists():
            (self.work / image).parent.mkdir(parents=True, exist_ok=True)
            (self.work / row["image"]).replace(self.work / image)
        others = self.db.execute("SELECT 1 FROM flags WHERE page_id = ? AND kind NOT IN "
                                 f"({','.join('?' * len(PAGE_FLAGS))})", (page_id, *PAGE_FLAGS)).fetchone()
        self.invalidate(row["copy"], row["page"])
        with self.db:
            self.db.execute("""UPDATE pages SET copy = ?, page = ?, image = ?, problem = NULL, assigned = ?,
                                   qr_text = COALESCE(?, qr_text), status = ? WHERE id = ?""",
                            (copy, page, image, assigned, qr_text, "flagged" if others else "ok", page_id))
            self.db.execute("UPDATE flags SET copy = ?, page = ? WHERE page_id = ?", (copy, page, page_id))
        self.invalidate(copy, page)

    def ignore_page(self, page_id: int, ignore: bool = True) -> None:
        """Leave a page out of everything (or take it back): its own flags go with it."""
        row = self.db.execute("SELECT * FROM pages WHERE id = ?", (page_id,)).fetchone()
        self.invalidate(row["copy"], row["page"])
        with self.db:
            if ignore:
                self.db.execute("UPDATE pages SET status = 'ignored' WHERE id = ?", (page_id,))
                self.db.execute("DELETE FROM flags WHERE page_id = ?", (page_id,))
            else:
                self.db.execute("UPDATE pages SET status = ? WHERE id = ?",
                                ("ok" if row["copy"] is not None else "flagged", page_id))

    def drop_files_except(self, shas: set[str]) -> int:
        """Forget the scan files not among `shas` (deleted from the scans folder, or replaced
        by an edited version): their pages, flags and page images. Returns how many."""
        gone = [r for r in self.db.execute("SELECT id, sha256 FROM scan_files").fetchall() if r["sha256"] not in shas]
        for f in gone:
            pages = self.db.execute("SELECT * FROM pages WHERE file_id = ?", (f["id"],)).fetchall()
            for p in pages:
                self.invalidate(p["copy"], p["page"])
                if p["image"]:
                    (self.work / p["image"]).unlink(missing_ok=True)
            with self.db:
                self.db.executemany("DELETE FROM flags WHERE page_id = ?", [(p["id"],) for p in pages])
                self.db.execute("DELETE FROM pages WHERE file_id = ?", (f["id"],))
                self.db.execute("DELETE FROM scan_files WHERE id = ?", (f["id"],))
        return len(gone)

    def replace_flags(self, kinds: tuple[str, ...], new: list[dict], copies: set[int] | None = None) -> None:
        """Replace the open flags of these kinds (for these copies, or all) with `new`
        (dicts with kind, message and optionally copy, page, question, part, page_id).
        A flag the user already resolved is not raised again."""
        marks = ",".join("?" * len(kinds))
        where = f"resolved = {{}} AND kind IN ({marks})"
        args: list = list(kinds)
        if copies is not None:
            where += f" AND copy IN ({','.join('?' * len(copies))})"
            args += sorted(copies)
        key = lambda f: (f.get("kind"), f.get("copy"), f.get("page"), f.get("question"), f.get("part"))
        with self.db:
            self.db.execute(f"DELETE FROM flags WHERE {where.format(0)}", args)
            resolved = {key(dict(r)) for r in self.db.execute(
                f"SELECT kind, copy, page, question, part FROM flags WHERE {where.format(1)}", args)}
            self.db.executemany(
                "INSERT INTO flags (page_id, copy, page, question, part, kind, message) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(f.get("page_id"), f.get("copy"), f.get("page"), f.get("question"), f.get("part"),
                  f["kind"], f["message"]) for f in new if key(f) not in resolved])

    # -- part 3 ---------------------------------------------------------------
    def page_images(self) -> dict[tuple[int, int], Path]:
        """Aligned image of each (copy, page), ignored pages left out; for a page scanned
        twice, the first one."""
        found: dict[tuple[int, int], Path] = {}
        for r in self.db.execute(f"""SELECT copy, page, image FROM pages
                                     WHERE copy IS NOT NULL AND aligned = 1 AND {USED} ORDER BY id"""):
            found.setdefault((r["copy"], r["page"]), self.work / r["image"])
        return found

    def copies(self) -> list[int]:
        return [r[0] for r in self.db.execute(
            f"SELECT DISTINCT copy FROM pages WHERE copy IS NOT NULL AND {USED} ORDER BY copy")]

    def open_flags(self) -> list[sqlite3.Row]:
        return self.db.execute(
            """SELECT fl.*, f.path AS file, p.idx FROM flags fl
               LEFT JOIN pages p ON p.id = fl.page_id LEFT JOIN scan_files f ON f.id = p.file_id
               WHERE fl.resolved = 0 ORDER BY fl.copy IS NULL, fl.copy, fl.page, fl.kind""").fetchall()
