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
    scan_problem  TEXT,             -- aligned only approximately: few corner markers, or an alignment error
    ignored_by    TEXT,             -- status 'ignored': 'user', or 'auto' (a better scan of the page kept)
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
    error_budget REAL NOT NULL,
    weight   REAL NOT NULL,
    bonus    INTEGER NOT NULL,
    text     TEXT,                       -- question text (from the items file)
    solution TEXT,
    edited   INTEGER NOT NULL DEFAULT 0, -- error budget/weight changed in the GUI: keep on re-runs
    separate INTEGER NOT NULL DEFAULT 0, -- 1: answered on a separate sheet (no crop: the manual score only)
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
CREATE TABLE IF NOT EXISTS handwriting (  -- ink written over an answer with a stylus (Grading's pen tool)
    id       INTEGER PRIMARY KEY,
    copy     INTEGER NOT NULL,
    question TEXT NOT NULL, part TEXT NOT NULL,
    page     INTEGER NOT NULL,
    x REAL, y REAL, w REAL, h REAL,       -- where the PNG goes, page coordinates (mm)
    png      BLOB NOT NULL                -- red ink on transparency, cropped to the ink
);
CREATE TABLE IF NOT EXISTS crops (
    copy     INTEGER NOT NULL,
    question TEXT NOT NULL, part TEXT NOT NULL,
    n        INTEGER NOT NULL,           -- answer areas of the same item, from 1
    page     INTEGER NOT NULL,
    image    TEXT NOT NULL,
    x REAL, y REAL, w REAL, h REAL,      -- crop rectangle on the page (mm)
    sketch   INTEGER NOT NULL DEFAULT 0, -- 1: a sketch area (a drawing, not transcribed)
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
CREATE TABLE IF NOT EXISTS manual_scores (  -- a score typed by the corrector (the manual score button), over the marks
    copy     INTEGER NOT NULL,
    question TEXT NOT NULL, part TEXT NOT NULL,
    score    REAL NOT NULL,              -- weighted points, 0 to the item's weight
    PRIMARY KEY (copy, question, part)
);
CREATE TABLE IF NOT EXISTS grade_overrides (  -- a letter grade chosen by the corrector (Results), over the computed one
    copy   INTEGER PRIMARY KEY,
    letter TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (       -- grading statistics (omr/stats.py): what the corrector did, when, where
    id       INTEGER PRIMARY KEY,
    time     TEXT NOT NULL,               -- local, to the second
    device   TEXT NOT NULL,               -- pc | tablet
    page     TEXT NOT NULL,               -- identification | flags | grading | results | read ('' outside a page)
    kind     TEXT NOT NULL,
    copy     INTEGER,
    question TEXT, part TEXT,
    data     TEXT                         -- JSON: kinds, true/false, model names; never a text
);
"""

# The flags, all about pages, recomputed from the whole pages table (after a scan run, and
# after the user files, keeps or ignores a page). Flags to resolve: open while their cause
# lasts, resolved (kept, shown in green) once the user dealt with it. Warnings: never
# resolved by hand, gone only with a new scan of the page
PAGE_FLAGS = ("unrecognised", "duplicate", "missing-page", "scan-problem")
WARNINGS = ("missing-page", "scan-problem")
# flags of earlier versions: the scan problem is now a column of the page (pages.scan_problem);
# identification and multiple-choice problems are no longer flags
OLD_FLAGS = ("few-markers", "alignment", "bubble-ambiguous", "multiple-answers",
             "id-unclear", "id-duplicate", "id-failed", "id-no-page")
# flags of earlier versions, now the reason of an "unrecognised" flag
OLD_UNRECOGNISED = ("no-markers", "qr-unreadable", "qr-unknown", "wrong-exam", "wrong-page", "no-copy")
# a page not ignored by the user
USED = "status != 'ignored'"
# of several scans of a page, the best first: aligned, without a scan problem, the smallest
# alignment error
BEST_SCAN = "aligned DESC, scan_problem IS NOT NULL, warp_error_mm IS NULL, warp_error_mm, id"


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
                                        ("pages", "assigned", "TEXT"), ("pages", "footer", "TEXT"),
                                        ("pages", "scan_problem", "TEXT"), ("pages", "ignored_by", "TEXT"),
                                        ("sheets", "note", "TEXT"),
                                        ("crops", "sketch", "INTEGER NOT NULL DEFAULT 0"),
                                        ("items", "separate", "INTEGER NOT NULL DEFAULT 0")):
            if column not in {r["name"] for r in self.db.execute(f"PRAGMA table_info({table})")}:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")
                if (table, column) == ("pages", "problem"):
                    self._migrate_unrecognised()
                if (table, column) == ("pages", "scan_problem"):
                    self._migrate_scan_problems()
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

    def _migrate_scan_problems(self) -> None:
        """A store of an earlier version: its few-markers and alignment flags become the pages'
        scan problems; the other flags that are no longer flags go."""
        for r in self.db.execute("SELECT page_id, message FROM flags WHERE kind IN ('few-markers', 'alignment')"
                                 ).fetchall():
            self.db.execute("UPDATE pages SET scan_problem = ? WHERE id = ?",
                            (r["message"].split(": ", 1)[-1], r["page_id"]))
        self.db.execute(f"DELETE FROM flags WHERE kind IN ({','.join('?' * len(OLD_FLAGS))})", OLD_FLAGS)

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
                 rotation_deg=None, transform=None, ink=None, problem=None, scan_problem=None) -> int:
        with self.db:
            cur = self.db.execute(
                """INSERT INTO pages (file_id, idx, status, copy, page, qr_text, image, aligned, markers,
                       method, warp_error_mm, rotation_deg, transform, ink, problem, scan_problem)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (file_id, idx, status, copy, page, qr_text, image, int(aligned),
                 ",".join(map(str, markers)) if markers is not None else None, method,
                 warp_error_mm, rotation_deg,
                 json.dumps(transform.tolist()) if transform is not None else None, ink, problem, scan_problem))
        return cur.lastrowid

    def image_taken(self, image: str) -> bool:
        return self.db.execute("SELECT 1 FROM pages WHERE image = ?", (image,)).fetchone() is not None

    def pages(self) -> list[sqlite3.Row]:
        return self.db.execute(
            """SELECT p.*, f.path AS file FROM pages p JOIN scan_files f ON f.id = p.file_id
               ORDER BY p.copy IS NULL, p.copy, p.page, f.path, p.idx""").fetchall()

    # -- copies and flags -----------------------------------------------------
    def keep_good_scans(self) -> None:
        """A page scanned more than once, some scans with a scan problem (or not aligned, filed
        by hand) and some without: the good ones are kept, the others ignored (by 'auto': no flag)."""
        groups: dict[tuple[int, int], list] = {}
        for r in self.db.execute(f"SELECT * FROM pages WHERE copy IS NOT NULL AND {USED} ORDER BY id"):
            groups.setdefault((r["copy"], r["page"]), []).append(r)
        for (copy, page), rows in groups.items():
            bad = [r for r in rows if r["scan_problem"] or not r["aligned"]]
            if bad and len(bad) < len(rows):
                self.invalidate(copy, page)   # read again, from the good scan
                with self.db:
                    self.db.executemany("UPDATE pages SET status = 'ignored', ignored_by = 'auto' WHERE id = ?",
                                        [(r["id"],) for r in bad])

    def recompute_page_flags(self, n_pages: int | None = None) -> None:
        """The flags, open and resolved, from all the pages (first keeping the good scan of a
        page scanned again after a scan problem):
        - unrecognised: a page without copy and page; resolved once filed by hand or ignored;
        - duplicate: one per (copy, page) with several scans in use, on the scan suggested
          (BEST_SCAN); resolved once one is kept;
        - missing-page (a warning): a page of a copy with no scan, or only a scan that couldn't be
          aligned (filed by hand: nothing can be read from it);
        - scan-problem (a warning): a page in use aligned only approximately."""
        if n_pages is None:
            n_pages = int(self.db.execute("SELECT value FROM meta WHERE key = 'n_pages'").fetchone()[0])
        self.keep_good_scans()
        name = lambda r: f"{Path(r['path']).name} page {r['idx'] + 1}"
        new: list[tuple] = []   # (page_id, copy, page, kind, message, resolved)
        groups: dict[tuple[int, int], list] = {}
        for r in self.db.execute("""SELECT p.*, f.path FROM pages p JOIN scan_files f ON f.id = p.file_id
                                    WHERE p.status != 'blank' ORDER BY f.path, p.idx"""):
            ignored = r["status"] == "ignored"
            if r["copy"] is None and not ignored:
                new.append((r["id"], None, None, "unrecognised", f"{name(r)}: {r['problem'] or 'reason unknown'}", 0))
            elif r["assigned"] == "manual" or (ignored and r["ignored_by"] == "user" and r["copy"] is None):
                what = (f"set aside: a better scan of copy {r['copy']} page {r['page']} was found"
                        if ignored and r["ignored_by"] == "auto" else
                        "ignored" if ignored else f"filed as copy {r['copy']} page {r['page']}")
                new.append((r["id"], r["copy"], r["page"], "unrecognised", f"{name(r)}: {what}", 1))
            if r["scan_problem"] and r["copy"] is not None and not ignored:
                new.append((r["id"], r["copy"], r["page"], "scan-problem", f"{name(r)}: {r['scan_problem']}", 0))
            if r["copy"] is not None and r["ignored_by"] != "auto":
                groups.setdefault((r["copy"], r["page"]), []).append(r)
        for (copy, page), rows in sorted(groups.items()):
            used = [r for r in rows if r["status"] != "ignored"]
            scans = ", ".join(name(r) for r in rows)
            if len(used) > 1:
                best = next(r for r in used if r["id"] == self.best_scan(copy, page))
                new.append((best["id"], copy, page, "duplicate",
                            f"copy {copy} page {page}: {scans}; suggested {name(best)}", 0))
            elif used and len(rows) > 1:
                new.append((used[0]["id"], copy, page, "duplicate",
                            f"copy {copy} page {page}: {scans}; kept {name(used[0])}", 1))
        in_use = {key: [r for r in rows if r["status"] != "ignored"] for key, rows in groups.items()}
        found = {key for key, rows in in_use.items() if any(r["aligned"] for r in rows)}
        for copy in sorted({c for (c, _), rows in in_use.items() if rows}):
            for page in range(1, n_pages + 1):
                if (copy, page) not in found:
                    unaligned = in_use.get((copy, page))
                    new.append((unaligned[0]["id"] if unaligned else None, copy, page, "missing-page",
                                f"copy {copy} page {page}" + (f": {name(unaligned[0])} is filed there but couldn't "
                                                              "be aligned (no corner markers), so nothing is read "
                                                              "from it" if unaligned else ""), 0))
        with self.db:
            self.db.execute(f"DELETE FROM flags WHERE kind IN ({','.join('?' * len(PAGE_FLAGS))})", PAGE_FLAGS)
            self.db.executemany("INSERT INTO flags (page_id, copy, page, kind, message, resolved) "
                                "VALUES (?, ?, ?, ?, ?, ?)", new)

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
        self.invalidate(row["copy"], row["page"])
        with self.db:
            self.db.execute("""UPDATE pages SET copy = ?, page = ?, image = ?, problem = NULL, assigned = ?,
                                   qr_text = COALESCE(?, qr_text), status = ? WHERE id = ?""",
                            (copy, page, image, assigned, qr_text, "flagged" if row["scan_problem"] else "ok",
                             page_id))
        self.invalidate(copy, page)

    def ignore_page(self, page_id: int, ignore: bool = True) -> None:
        """Leave a page out of everything, by the user's choice (or take it back)."""
        row = self.db.execute("SELECT * FROM pages WHERE id = ?", (page_id,)).fetchone()
        self.invalidate(row["copy"], row["page"])
        with self.db:
            if ignore:
                self.db.execute("UPDATE pages SET status = 'ignored', ignored_by = 'user' WHERE id = ?", (page_id,))
            else:
                ok = row["copy"] is not None and not row["scan_problem"]
                self.db.execute("UPDATE pages SET status = ?, ignored_by = NULL WHERE id = ?",
                                ("ok" if ok else "flagged", page_id))

    def keep_page(self, page_id: int) -> None:
        """Of the scans of a page, keep this one: the others are ignored."""
        row = self.db.execute("SELECT * FROM pages WHERE id = ?", (page_id,)).fetchone()
        for other in self.db.execute("SELECT id, status FROM pages WHERE copy = ? AND page = ? AND id != ?",
                                     (row["copy"], row["page"], page_id)).fetchall():
            if other["status"] != "ignored":
                self.ignore_page(other["id"])
        if row["status"] == "ignored":
            self.ignore_page(page_id, False)

    def best_scan(self, copy: int, page: int) -> int | None:
        """Of the scans in use of (copy, page), the one suggested (BEST_SCAN): its page id."""
        row = self.db.execute(f"SELECT id FROM pages WHERE copy = ? AND page = ? AND {USED} ORDER BY {BEST_SCAN}",
                              (copy, page)).fetchone()
        return row["id"] if row else None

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

    # -- part 3 ---------------------------------------------------------------
    def page_images(self) -> dict[tuple[int, int], Path]:
        """Aligned image of each (copy, page), ignored pages left out; for a page scanned
        twice (a duplicate not resolved yet), the scan suggested."""
        found: dict[tuple[int, int], Path] = {}
        for r in self.db.execute(f"""SELECT copy, page, image FROM pages
                                     WHERE copy IS NOT NULL AND aligned = 1 AND {USED} ORDER BY {BEST_SCAN}"""):
            found.setdefault((r["copy"], r["page"]), self.work / r["image"])
        return found

    def copies(self) -> list[int]:
        return [r[0] for r in self.db.execute(
            f"SELECT DISTINCT copy FROM pages WHERE copy IS NOT NULL AND {USED} ORDER BY copy")]

    def flags(self) -> list[sqlite3.Row]:
        """All the flags and warnings, open first."""
        return self.db.execute(
            """SELECT fl.*, f.path AS file, p.idx FROM flags fl
               LEFT JOIN pages p ON p.id = fl.page_id LEFT JOIN scan_files f ON f.id = p.file_id
               ORDER BY fl.resolved, fl.copy IS NULL, fl.copy, fl.page, fl.kind""").fetchall()

    def open_flags(self) -> list[sqlite3.Row]:
        """The flags to resolve still open (warnings left out)."""
        return [f for f in self.flags() if not f["resolved"] and f["kind"] not in WARNINGS]

    def warnings(self) -> list[sqlite3.Row]:
        return [f for f in self.flags() if f["kind"] in WARNINGS]
