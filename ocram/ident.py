"""Student identification (plan/3, Student identification).

The local vision model transcribes the identification block of page 1 (name
boxes and identifier line); the transcription is matched to the roster with a
deterministic edit distance. Two passes: the fast model on every sheet (low
resolution, then full resolution if the reading matches nobody), then the
strong model, loaded once, on the sheets that still fail. Every proposal is
confirmed by the instructor in the GUI.
"""

import csv
import re
import json
import statistics
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import cv2
import numpy as np

from .align import REF_DPI, crop_mm
from .layout import Layout
from .ollama import OllamaTimeout
from .prompts import PROMPTS
from .roster import Student, identifier_key, normalize_name
from .store import Store

FIELDS = ["first_name", "last_name", "identifier"]
ID_KINDS = ("firstname", "lastname", "identifier")

MISMATCH = 0.40     # best distance above this: the reading matches nobody, read again
CLEAR_MAX = 0.25    # proposal is clear if its distance is at most this...
CLEAR_MARGIN = 0.15 # ...and the second candidate is at least this much further
# the same in percent, the defaults of the app settings (a good match: at least GOOD_MIN % match, the
# runner-up at least MARGIN_MIN points lower); the GUI judges a sheet from its stored distance and margin
GOOD_MIN = round((1 - CLEAR_MAX) * 100)
MARGIN_MIN = round(CLEAR_MARGIN * 100)
PERFECT_MIN = 95   # a perfect match (the only one confirmed all at once): at least this match (%), the runner-up far enough

AUTO_TIMEOUT_MIN = 3   # automatic timeout: readings made with the configured timeout before the times are trusted

PROMPT = PROMPTS["identification"]["text"]
SCHEMA = {"type": "object", "properties": {f: {"type": "string"} for f in FIELDS}, "required": FIELDS}

# (copy, image, model) -> (raw answer, seconds)
Transcriber = Callable[[int, np.ndarray, str], tuple[str, float]]


# -- crop ------------------------------------------------------------------------

def id_block(layout: Layout) -> tuple[float, float, float, float]:
    """Rectangle (mm) around the identification boxes of page 1, with their labels."""
    boxes = [b for b in layout.boxes_on(1) if b.kind in ID_KINDS]
    x0 = min(b.x for b in boxes) - 3
    y0 = min(b.y for b in boxes) - 6   # labels above the name boxes
    x1 = max(b.x + b.w for b in boxes) + 3
    y1 = max(b.y + b.h for b in boxes) + 3
    return x0, y0, x1 - x0, y1 - y0


def id_crop(aligned: np.ndarray, layout: Layout, dpi: int) -> np.ndarray:
    crop = crop_mm(aligned, *id_block(layout))
    if dpi != REF_DPI:
        crop = cv2.resize(crop, None, fx=dpi / REF_DPI, fy=dpi / REF_DPI, interpolation=cv2.INTER_AREA)
    return crop


# -- matching --------------------------------------------------------------------

def levenshtein(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def distance(a: str, b: str) -> float:
    """Normalized edit distance: 0 identical, 1 nothing in common."""
    if not a and not b:
        return 0.0
    return levenshtein(a, b) / max(len(a), len(b))


@dataclass
class Candidate:
    student: Student
    distance: float
    d_first: float | None
    d_last: float | None
    d_identifier: float | None


def match_percent(distance: float) -> int:
    """A candidate's distance (0 identical, 1 nothing in common) as a match in percent."""
    return round((1 - distance) * 100)


def rank(reading: dict, students: list[Student]) -> list[Candidate]:
    """Roster ranked by distance to a transcription (fields left empty are ignored)."""
    first = normalize_name(reading.get("first_name", ""))
    last = normalize_name(reading.get("last_name", ""))
    ident = identifier_key(reading.get("identifier", ""))
    ranked = []
    for s in students:
        d_first = distance(first, normalize_name(s.first_name)) if first else None
        d_last = distance(last, normalize_name(s.last_name)) if last else None
        d_ident = distance(ident, identifier_key(s.identifier)) if ident else None
        ds = [d for d in (d_first, d_last, d_ident) if d is not None]
        if ds:
            ranked.append(Candidate(s, sum(ds) / len(ds), d_first, d_last, d_ident))
    return sorted(ranked, key=lambda c: (c.distance, c.student.identifier))


def parse_reading(raw: str) -> dict | None:
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or not all(isinstance(data.get(f, ""), str) for f in FIELDS):
        return None
    reading = {f: data.get(f, "").strip() for f in FIELDS}
    return reading if any(reading.values()) else None


# -- passes ----------------------------------------------------------------------

@dataclass
class IdTimeouts:
    """The timeouts of the identification's requests, seconds: `downscaled` for the fast model's first reading (the
    reduced-resolution crop), `full_sized` for the full-resolution readings; with `auto`, once a model has made
    AUTO_TIMEOUT_MIN readings at a resolution they are replaced by `estimate_timeout` of its times so far."""
    downscaled: float
    full_sized: float
    auto: bool = False


def estimate_timeout(times: list[float], configured: float) -> float:
    """The timeout of the next request from the seconds of the successful ones so far (timeouts left out): the
    mean plus three standard deviations, never below twice the mean; `configured` until there are
    AUTO_TIMEOUT_MIN of them."""
    if len(times) < max(AUTO_TIMEOUT_MIN, 2):   # (a standard deviation needs two)
        return configured
    mean = statistics.mean(times)
    return max(mean + 3 * statistics.stdev(times), 2 * mean)


@dataclass
class IdSummary:
    sheets: int = 0
    calls: int = 0
    seconds: float = 0.0
    clear: int = 0
    unclear: int = 0
    failed: int = 0
    timeouts: int = 0   # model calls that timed out (the sheet is left, to be read again by the next Read)
    absent: list[Student] | None = None


def _best(store: Store, copy: int, students: list[Student]) -> tuple[dict | None, list[Candidate]]:
    """Best valid reading of a sheet over all attempts, with its ranking."""
    best: tuple[dict | None, list[Candidate]] = (None, [])
    for r in store.db.execute("SELECT * FROM id_readings WHERE copy = ? AND ok = 1 ORDER BY id", (copy,)):
        reading = {f: r[f] or "" for f in FIELDS} | {"id": r["id"]}
        ranked = rank(reading, students)
        if ranked and (not best[1] or ranked[0].distance < best[1][0].distance):
            best = (reading, ranked)
    return best


def _matches(ranked: list[Candidate]) -> bool:
    return bool(ranked) and ranked[0].distance <= MISMATCH


def _last_reading(store: Store, copy: int) -> dict | None:
    """Without a class list: the latest valid reading with something in it (the strong
    model's when it ran)."""
    for r in store.db.execute("SELECT * FROM id_readings WHERE copy = ? AND ok = 1 ORDER BY id DESC", (copy,)):
        reading = {f: r[f] or "" for f in FIELDS} | {"id": r["id"]}
        if any(reading[f] for f in FIELDS):
            return reading
    return None


def _done(store: Store, copy: int, students: list[Student]) -> bool:
    """Read well enough: matched to a student of the class list; without one, read at all."""
    return _matches(_best(store, copy, students)[1]) if students else _last_reading(store, copy) is not None


def identify(store: Store, layout: Layout, students: list[Student], transcribe: Transcriber,
             read_image: Callable[[object], np.ndarray],
             fast: str, strong: str, low_dpi: int, full_dpi: int = REF_DPI,
             unload: Callable[[str], None] = lambda model: None,
             log: Callable[[str], None] = print,
             progress: Callable[[str, int, int], None] | None = None,
             timeouts: IdTimeouts | None = None,
             set_timeout: Callable[[float], None] | None = None) -> IdSummary:
    """Run the two passes, then write proposals, candidates and flags. Without a class list
    (`students` empty) the proposal is what the model read, to be typed in the GUI.
    `progress(phase, done, total)` is called after each sheet (GUI progress bar).
    `timeouts` with `set_timeout(seconds)` (sets the model client's timeout) give each request its timeout
    (without them the client keeps its own)."""
    summary = IdSummary()
    images = store.page_images()
    confirmed = {r["copy"] for r in store.db.execute("SELECT copy FROM sheets WHERE status IN ('confirmed', 'unassigned')")}
    copies = [c for c in store.copies() if c not in confirmed]
    with_page1 = [c for c in copies if (c, 1) in images]
    summary.sheets = len(with_page1)
    aligned_cache: dict[int, np.ndarray] = {}

    def page1(copy: int) -> np.ndarray:
        if copy not in aligned_cache:
            aligned_cache.clear()
            aligned_cache[copy] = read_image(images[(copy, 1)])
        return aligned_cache[copy]

    timed_out: set[tuple[int, str]] = set()   # (copy, model)
    times: dict[tuple[str, int], list[float]] = {}   # (model, dpi) -> seconds of its successful readings in this run

    def attempt(copy: int, model: str, dpi: int) -> None:
        """One reading of the sheet. A timeout is not stored (the next Read tries again) and the sheet is
        left for this Read: no more attempts at it
        with that model (the strong model still tries it)."""
        if (copy, model) in timed_out or store.db.execute("SELECT 1 FROM id_readings WHERE copy = ? AND model = ? AND dpi = ?",
                                                 (copy, model, dpi)).fetchone():
            return
        if timeouts and set_timeout:
            configured = timeouts.downscaled if dpi == low_dpi else timeouts.full_sized
            set_timeout(estimate_timeout(times.get((model, dpi), []), configured) if timeouts.auto else configured)
        try:
            raw, seconds = transcribe(copy, id_crop(page1(copy), layout, dpi), model)
        except OllamaTimeout as e:
            timed_out.add((copy, model))
            summary.timeouts += 1
            log(f"  copy {copy}: {e}; left for now")
            return
        times.setdefault((model, dpi), []).append(seconds)
        reading = parse_reading(raw)
        summary.calls += 1
        summary.seconds += seconds
        with store.db:
            store.db.execute(
                """INSERT INTO id_readings (copy, model, dpi, ok, first_name, last_name, identifier,
                       raw, seconds, time) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (copy, model, dpi, int(reading is not None),
                 *((reading or {}).get(f) for f in FIELDS), raw, round(seconds, 2),
                 datetime.now().isoformat(timespec="seconds")))

    # pass 1: fast model, low resolution, then full resolution if needed
    if progress:
        progress("identification, pass 1", 0, len(with_page1))
    for n, copy in enumerate(with_page1, 1):
        if _done(store, copy, students):
            continue
        attempt(copy, fast, low_dpi)
        if not _done(store, copy, students):
            attempt(copy, fast, full_dpi)
        if n % 10 == 0:
            log(f"  identification, pass 1 ({fast}): {n}/{len(with_page1)} sheets")
        if progress:
            progress("identification, pass 1", n, len(with_page1))

    # pass 2: strong model, loaded once, on the sheets that still match nobody
    failed = [c for c in with_page1 if not _done(store, c, students)]
    if failed and strong and strong != fast:
        log(f"  identification, pass 2 ({strong}): {len(failed)} sheets")
        unload(fast)
        if progress:
            progress("identification, pass 2", 0, len(failed))
        for n, copy in enumerate(failed, 1):
            attempt(copy, strong, full_dpi)
            if progress:
                progress("identification, pass 2", n, len(failed))

    # proposals, each sheet with a note when it needs a look (shown in the Identification tab)
    with store.db:
        for copy in copies:
            store.db.execute("DELETE FROM candidates WHERE copy = ?", (copy,))
            if copy not in with_page1:
                store.db.execute("INSERT OR REPLACE INTO sheets (copy, status, note) VALUES (?, 'unidentified', ?)",
                                 (copy, "page 1 missing: no name to read"))
                continue
            if students:
                reading, ranked = _best(store, copy, students)
            else:   # no class list: the reading itself, to be typed in
                reading, ranked = _last_reading(store, copy), []
                if reading:
                    store.db.execute("INSERT OR REPLACE INTO sheets (copy, status, reading_id) VALUES (?, 'proposed', ?)",
                                     (copy, reading["id"]))
                    summary.unclear += 1
                    continue
            if not ranked:
                summary.failed += 1
                store.db.execute("INSERT OR REPLACE INTO sheets (copy, status, note) VALUES (?, 'unidentified', ?)",
                                 (copy, "the model timed out: read again" if any(c == copy for c, _ in timed_out)
                                  else "the name couldn't be read"))
                continue
            store.db.executemany(
                "INSERT INTO candidates VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(copy, i + 1, c.student.identifier, round(c.distance, 4), c.d_first, c.d_last, c.d_identifier)
                 for i, c in enumerate(ranked[:10])])
            best = ranked[0]
            margin = ranked[1].distance - best.distance if len(ranked) > 1 else 1.0
            clear = best.distance <= CLEAR_MAX and margin >= CLEAR_MARGIN
            note = None   # the unclear wording is made when shown (sheet_note), from the stored distances
            store.db.execute(
                """INSERT OR REPLACE INTO sheets (copy, identifier, status, distance, margin, clear, reading_id, note)
                   VALUES (?, ?, 'proposed', ?, ?, ?, ?, ?)""",
                (copy, best.student.identifier, round(best.distance, 4), round(margin, 4), int(clear),
                 reading["id"], note))
            summary.clear += clear
            summary.unclear += not clear

    taken = {r["identifier"] for r in store.db.execute("SELECT identifier FROM sheets WHERE identifier IS NOT NULL")}
    summary.absent = [s for s in students if s.identifier not in taken]
    return summary


def same_student(store: Store) -> dict[int, list[int]]:
    """Sheets proposed or confirmed for the same student: copy -> the other copies."""
    by_student: dict[str, list[int]] = {}
    for r in store.db.execute("SELECT copy, identifier FROM sheets WHERE identifier IS NOT NULL ORDER BY copy"):
        by_student.setdefault(r["identifier"], []).append(r["copy"])
    return {c: [x for x in cs if x != c] for cs in by_student.values() if len(cs) > 1 for c in cs}


UNCLEAR = "unclear match"


def is_clear(sheet, good_min: float = GOOD_MIN, margin_min: float = MARGIN_MIN) -> bool:
    """Whether a proposed sheet is a good match: its match at least `good_min` % and the runner-up's at least
    `margin_min` points lower (judged from the stored distance and margin, so a change of the settings applies
    at once)."""
    if sheet is None or sheet["distance"] is None or sheet["margin"] is None:
        return False
    eps = 1e-9
    return (1 - sheet["distance"]) * 100 >= good_min - eps and sheet["margin"] * 100 >= margin_min - eps


def is_perfect(sheet, perfect_min: float = PERFECT_MIN, margin_min: float = MARGIN_MIN) -> bool:
    """Whether a proposed sheet is a perfect match: a match of at least `perfect_min` % (distance up to 0.05 by
    default) and the runner-up at least `margin_min` points lower."""
    return is_clear(sheet, perfect_min, margin_min)


def sheet_note(store: Store, sheet, good_min: float = GOOD_MIN, margin_min: float = MARGIN_MIN) -> str:
    """Why a sheet not yet confirmed needs a look ("" if it doesn't); the thresholds as `is_clear`."""
    if sheet is None or sheet["status"] in ("confirmed", "unassigned"):
        return ""
    others = same_student(store).get(sheet["copy"])
    if others:
        return f"same student as copy {', '.join(map(str, others))}"
    note = sheet["note"] or ""
    if note.startswith(UNCLEAR):   # (an older folder stored the wording: it is made again below)
        note = ""
    if sheet["status"] == "proposed" and not is_clear(sheet, good_min, margin_min):
        # the best candidates, as match percentages (the distances stay stored)
        top = store.db.execute("""SELECT s.first_name, s.last_name, c.distance FROM candidates c
                                  LEFT JOIN students s ON s.identifier = c.identifier
                                  WHERE c.copy = ? ORDER BY c.rank LIMIT 2""", (sheet["copy"],)).fetchall()
        if top:
            names = [f"{r['first_name']} {r['last_name']} ({match_percent(r['distance'])}%)" for r in top]
            return f"{UNCLEAR}: best {names[0]}" + (f", then {names[1]}" if len(names) > 1 else "")
    return note


ID_COLUMNS = ["copy", "check", "status", "first_name", "last_name", "identifier", "distance",
              "read_first_name", "read_last_name", "read_identifier",
              "runner_up", "runner_up_identifier", "runner_up_distance", "model", "dpi", "page_image"]


def export_identification(store: Store, path) -> int:
    """identification.csv: copy -> proposed student, for a quick check against the
    sheets. One row per copy (sorted like the paper stack), then the roster
    students with no sheet. `check` says why a row deserves a look. Returns the
    number of rows needing a check."""
    students = {r["identifier"]: r for r in store.db.execute("SELECT * FROM students")}
    images = store.page_images()
    to_check = 0
    taken = set()
    with open(path, "w", newline="", encoding="utf-8-sig") as f:  # BOM: Excel shows accents right
        w = csv.writer(f)
        w.writerow(ID_COLUMNS)
        for s in store.db.execute("SELECT * FROM sheets ORDER BY copy").fetchall():
            st = students.get(s["identifier"]) if s["identifier"] else None
            reading = store.db.execute("SELECT * FROM id_readings WHERE id = ?", (s["reading_id"],)).fetchone() \
                if s["reading_id"] else None
            second = store.db.execute("SELECT * FROM candidates WHERE copy = ? AND rank = 2", (s["copy"],)).fetchone()
            second_st = students.get(second["identifier"]) if second else None
            check = sheet_note(store, s)
            to_check += bool(check)
            taken.add(s["identifier"])
            image = images.get((s["copy"], 1))
            w.writerow([
                s["copy"], check, s["status"],
                st["first_name"] if st else "", st["last_name"] if st else "", s["identifier"] or "",
                s["distance"] if s["distance"] is not None else "",
                *((reading["first_name"], reading["last_name"], reading["identifier"]) if reading else ("", "", "")),
                f"{second_st['first_name']} {second_st['last_name']}" if second_st else "",
                second["identifier"] if second else "", second["distance"] if second else "",
                reading["model"] if reading else "", reading["dpi"] if reading else "",
                str(image) if image else ""])
        for identifier, st in sorted(students.items(), key=lambda kv: (kv[1]["last_name"], kv[1]["first_name"])):
            if identifier not in taken:
                w.writerow(["", "no sheet", "", st["first_name"], st["last_name"], identifier]
                           + [""] * (len(ID_COLUMNS) - 6))
    return to_check
