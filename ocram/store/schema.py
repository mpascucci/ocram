"""The results store's SQL tables and the names of its flags (data only; the class is in `__init__`)."""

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
    ignored_by    TEXT,             -- status 'ignored': 'user'
    assigned      TEXT,             -- 'manual': copy and page chosen by the user
    footer        TEXT,             -- "copy/page" read by the model on the footer of a page not
                                    -- recognised ("" nothing usable): ocram/footer.py
    UNIQUE (file_id, idx)
);
CREATE TABLE IF NOT EXISTS flags (
    id       INTEGER PRIMARY KEY,
    page_id  INTEGER REFERENCES pages(id),
    copy     INTEGER,
    page     INTEGER,
    kind     TEXT NOT NULL,
    message  TEXT NOT NULL,
    resolved INTEGER NOT NULL DEFAULT 0,
    question TEXT,
    part     TEXT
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
CREATE TABLE IF NOT EXISTS extra_students (  -- a student added in Identification for a late exam (ocram/extrastudents.py); kept when the class list is read again
    identifier TEXT PRIMARY KEY,
    first_name TEXT NOT NULL,
    last_name  TEXT NOT NULL,
    copy       INTEGER,                  -- the copy printed for them afterwards, confirmed for them when scanned (NULL: none made)
    added_sha  TEXT                      -- sha256 of their empty copy in scans/ (no QR code: Read gives its pages this copy number); NULL: a printed copy
);
CREATE TABLE IF NOT EXISTS made_copies (  -- a copy made in Identification for a late student (ocram/extrastudents.py); kept if the student is removed, so the copy can be given to another
    copy INTEGER PRIMARY KEY,
    pdf  TEXT NOT NULL,                  -- its PDF, relative to the exam folder
    name TEXT NOT NULL                   -- the name printed on it ("Last, First")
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
    comment_mode TEXT NOT NULL DEFAULT 'inline',
    title    TEXT,
    areas    TEXT,
    section  TEXT,
    PRIMARY KEY (question, part)
);
CREATE TABLE IF NOT EXISTS sheets (
    copy     INTEGER PRIMARY KEY,
    identifier TEXT,                     -- proposed or confirmed student
    status   TEXT NOT NULL,              -- unidentified | proposed | confirmed
    distance REAL,                       -- of the proposed student (0 = perfect)
    margin   REAL,                       -- distance gap to the second candidate
    clear    INTEGER,                    -- proposal good and well ahead of the second
    reading_id INTEGER,                  -- the id_readings row the proposal comes from
    note     TEXT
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
    comment  TEXT,
    x1 REAL, y1 REAL, x2 REAL, y2 REAL   -- a dragged mark's dashed segment (its ends, mm); the mark is at its middle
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
CREATE TABLE IF NOT EXISTS bookmarks (   -- answers the corrector marked to look at again (bookmarks PDF)
    copy     INTEGER NOT NULL,
    question TEXT NOT NULL, part TEXT NOT NULL,
    PRIMARY KEY (copy, question, part)
);
CREATE TABLE IF NOT EXISTS math (
    formula  TEXT PRIMARY KEY,           -- a formula of a question or solution text, Typst's math
    mathml   TEXT NOT NULL               -- its MathML (ocram/mathtext.py); '' if Typst can't compile it
);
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
CREATE TABLE IF NOT EXISTS gap_reviews (  -- a gap whose blue zigzag the corrector dealt with (marked or removed): never shown again
    copy     INTEGER NOT NULL,
    question TEXT NOT NULL, part TEXT NOT NULL,
    n        INTEGER NOT NULL,           -- gap number
    mark_id  INTEGER,                    -- the X or ~ the corrector placed from the bar; NULL: the green tick. Erasing either brings the zigzag back
    PRIMARY KEY (copy, question, part, n)
);
CREATE TABLE IF NOT EXISTS absent_sheets (  -- a sheet whose student was absent (Identification): left out of grading, 0% in Results and export; nothing graded is changed
    copy INTEGER PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS grade_overrides (  -- a letter grade chosen by the corrector (Results), over the computed one
    copy   INTEGER PRIMARY KEY,
    letter TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS score_overrides (  -- a score (% of the exam) typed by the corrector (Results), final instead of the calculated one
    copy    INTEGER PRIMARY KEY,
    percent REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (       -- grading statistics (ocram/stats.py): what the corrector did, when, where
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
# a page not ignored by the user
USED = "status != 'ignored'"
# of several scans of a page, the best first: aligned, without a scan problem, the smallest
# alignment error
BEST_SCAN = "aligned DESC, scan_problem IS NOT NULL, warp_error_mm IS NULL, warp_error_mm, id"
