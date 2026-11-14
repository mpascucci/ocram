"""Grading statistics (plan/15-grading-statistics.md): what the corrector did in the correction
app, where (PC or tablet, which page) and when, kept in the results store's `events` table while
the exam's switch is on (exam.toml `statistics = 'on'`, set on the Scan & Read page; off by
default). Grading never reads the events, nor does the scores export (not in export.EXPORTED):
recording changes no result. They are exported as aggregates only, then deleted.

The identifiers and the texts are never written into an event: only kinds, flags (true/false),
counts and model names.
"""

import csv
import json
import re
import statistics
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from .examfolder import config, exam_folder_of, save_config
from .store import Store

SWITCH = "statistics"   # exam.toml key: 'on' while recording
DEVICES = ("pc", "tablet")
PAGES = ("identification", "flags", "grading", "results", "read")
THROTTLE_S = 10   # typing in a box: one event per box every 10 s at most (its gaps stay well under the cap)
TYPING = ("transcription-edited", "draft-typed")


def _nowhere() -> tuple[str, str] | None:
    return None


# (device, page) of the request being handled: set by the GUI (app.py), None outside a page
# (a background model job, the tests): then ("pc", "")
where: Callable[[], tuple[str, str] | None] = _nowhere


def set_where(fn: Callable[[], tuple[str, str] | None]) -> None:
    global where
    where = fn


def is_on(work: Path) -> bool:
    """Recording is on for the exam of this read folder."""
    return folder_on(exam_folder_of(work))


def folder_on(folder: Path) -> bool:
    """Recording is on for the exam of this working folder."""
    return config(folder).get(SWITCH) == "on"


def set_on(folder: Path, on: bool) -> None:
    """The switch of the exam in this working folder."""
    save_config(folder, config(folder) | {SWITCH: "on" if on else ""})


def record(store: Store, event: str, copy: int | None = None, item=None, *,
           at: tuple[str, str] | None = None, **data) -> None:
    """One event, if the exam's switch is on. `item` is a grading.Item, a (question, part) or None; `at`
    (device, page) when not called from a page; `data` small values only, never a text."""
    if not is_on(store.work):
        return
    try:
        here = at or where()
    except Exception:   # never let the statistics break grading
        here = None
    device, page = here or ("pc", "")
    question, part = (None, None) if item is None else item if isinstance(item, tuple) else (item.question, item.part)
    payload = json.dumps(data, sort_keys=True) if data else None
    now = datetime.now()
    if event in TYPING:
        last = store.db.execute("""SELECT time FROM events WHERE kind = ? AND copy IS ? AND question IS ?
                                   AND part IS ? AND data IS ? ORDER BY id DESC LIMIT 1""",
                                (event, copy, question, part, payload)).fetchone()
        if last and (now - datetime.fromisoformat(last["time"])).total_seconds() < THROTTLE_S:
            return
    with store.db:
        store.db.execute("""INSERT INTO events (time, device, page, kind, copy, question, part, data)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                         (now.isoformat(timespec="seconds"), device, page, event, copy, question, part, payload))


def suggested_text(raw: str | None) -> str:
    """The comment of a raw suggestion (assist.raw_suggestion: the verdict's JSON, or the comment)."""
    try:
        data = json.loads(raw or "")
        if isinstance(data, dict) and isinstance(data.get("comment"), str):
            return data["comment"]
    except ValueError:
        pass
    return raw or ""


def events(store: Store) -> list:
    return store.db.execute("SELECT * FROM events ORDER BY id").fetchall()


def delete_events(store: Store) -> int:
    """Delete the detailed record (after the export), with no trace left in the file (VACUUM);
    grading data are not touched. The snapshot's copy: snapshot.clear_events."""
    with store.db:
        n = store.db.execute("DELETE FROM events").rowcount
    store.db.execute("VACUUM")
    return n


def file_name(context: dict) -> str:
    """The exported file's name, from the neutral codes typed (never the exam's own course code)."""
    parts = [str(context.get(k, "")).strip() for k in ("course_code", "grader_code", "term", "exam_type")]
    name = "_".join(re.sub(r"[^A-Za-z0-9-]+", "-", p).strip("-") for p in parts if p)
    return f"grading_statistics_{name}.csv" if name else "grading_statistics.csv"


# -- the export: aggregates only ---------------------------------------------------------

FORMAT_VERSION = 1
CAP_S = 120          # a gap between two actions counts at most 2 minutes
SMALL_GROUP = 10     # a figure from fewer copies is flagged small_group
COLUMNS = ("format_version", "section", "measure", "question_type", "device", "n_copies", "n", "value",
           "median", "q1", "q3", "min", "max", "small_group")
TIMED_PAGES = ("grading", "identification", "flags", "results")   # each its own time line
TYPES = ("multiple choice", "fill in the gaps", "open answer", "drawing")
# typed by the corrector in the export dialog
CONTEXT_KEYS = ("course_code", "grader_code", "term", "exam_type", "hardware", "scan_resolution",
                "scanning_minutes")


def item_type(store: Store, layout, question: str, part: str) -> str:
    """multiple choice (bubbles), fill in the gaps (a text block in the layout), drawing (sketch
    areas only), else open answer."""
    key = (question, part)
    if store.db.execute("SELECT 1 FROM bubbles WHERE question = ? AND part = ? LIMIT 1", key).fetchone():
        return "multiple choice"
    if layout is not None and any(b.kind == "text-block" and (b.question, b.part) == key for b in layout.boxes):
        return "fill in the gaps"
    sketch = {r[0] for r in store.db.execute("SELECT DISTINCT sketch FROM crops WHERE question = ? AND part = ?",
                                             key)}
    return "drawing" if sketch == {1} else "open answer"


def _data(row) -> dict:
    return json.loads(row["data"]) if row["data"] else {}


def timings(rows: list, exclude=frozenset()) -> dict:
    """Active time from the events: {"pages": {(device, page): s}, "answers": {(device, copy,
    question, part): s}, "pauses": n}. Each device is a stream of its own; a gap goes to the page
    (and, in Grading, the answer shown) of the event that starts it, capped at CAP_S; from a
    pause to the next event (its resume) it counts zero. Events outside the timed pages
    (background jobs, Read) are not part of the streams. The gaps are taken on every event, then
    those of the copies in `exclude` (an event of theirs, or their answer on screen) are dropped:
    leaving out an event would stretch its neighbours' gaps."""
    pages: dict = {}
    answers: dict = {}
    pauses = 0
    for device in DEVICES:
        # a pause counts wherever it was taken (Scan and read too)
        stream = [r for r in rows if r["device"] == device and (r["page"] in TIMED_PAGES or
                                                                 r["kind"] in ("pause", "resume"))]
        shown = None   # the answer on screen in Grading: (copy, question, part)
        for a, b in zip(stream, stream[1:] + [None]):
            if a["kind"] == "pause":
                pauses += 1
            if a["page"] != "grading":
                shown = None
            elif a["kind"] == "shown":
                shown = (a["copy"], a["question"], a["part"]) if a["copy"] is not None else None
            if b is None or a["kind"] == "pause" or a["page"] not in TIMED_PAGES or a["copy"] in exclude                     or (shown and shown[0] in exclude):
                continue
            gap = min(CAP_S, max(0.0, (datetime.fromisoformat(b["time"]) -
                                       datetime.fromisoformat(a["time"])).total_seconds()))
            pages[(device, a["page"])] = pages.get((device, a["page"]), 0.0) + gap
            if shown:
                answers[(device, *shown)] = answers.get((device, *shown), 0.0) + gap
    return {"pages": pages, "answers": answers, "pauses": pauses}


def _quartiles(values: list[float]) -> tuple[float, float, float]:
    """(median, q1, q3)."""
    if len(values) == 1:
        return values[0], values[0], values[0]
    q1, median, q3 = statistics.quantiles(values, n=4, method="inclusive")
    return median, q1, q3


def recording_complete(store: Store, rows: list, keep: set[int]) -> bool:
    """Every confirmed student and every confirmed answer (of the copies kept) has its event:
    the switch was on from the start of the corrector's work."""
    confirmed = {r["copy"] for r in store.db.execute("SELECT copy FROM sheets WHERE status = 'confirmed'")} & keep
    done = {tuple(r) for r in store.db.execute("SELECT copy, question, part FROM answers_done") if r[0] in keep}
    return confirmed <= {r["copy"] for r in rows if r["kind"] == "confirm"} and \
        done <= {(r["copy"], r["question"], r["part"]) for r in rows if r["kind"] == "done"}


def summary(store: Store, layout=None, context: dict | None = None, exclude=frozenset()) -> list[dict]:
    """The rows of the exported file (COLUMNS): counts and distributions over the copies not in
    `exclude` (students who asked to be left out); never an identifier, a copy number, a name or a
    text. `context`: the CONTEXT_KEYS typed by the corrector; `layout` tells fill the gaps apart."""
    out: list[dict] = []
    keep = {c for c in store.graded_copies() if c not in exclude}
    n_all = len(keep)

    def add(section, measure, value=None, *, qtype="", device="", n_copies=n_all, values=None):
        r = {"format_version": FORMAT_VERSION, "section": section, "measure": measure, "question_type": qtype,
             "device": device, "n_copies": n_copies, "n": None, "value": value, "median": None, "q1": None,
             "q3": None, "min": None, "max": None, "small_group": "yes" if n_copies < SMALL_GROUP else "no"}
        if values:
            r["median"], r["q1"], r["q3"] = (round(v, 1) for v in _quartiles(sorted(values)))
            r["min"], r["max"], r["n"] = round(min(values), 1), round(max(values), 1), len(values)
        out.append(r)

    every = events(store)
    rows = [r for r in every if r["copy"] is None or r["copy"] in keep]   # counts; the times from `every`
    types = {(i["question"], i["part"]): item_type(store, layout, i["question"], i["part"])
             for i in store.db.execute("SELECT question, part FROM items")}

    # context
    for k in CONTEXT_KEYS:
        if (context or {}).get(k) not in (None, ""):
            add("context", k, context[k])
    n_pages = store.db.execute("SELECT value FROM meta WHERE key = 'n_pages'").fetchone()
    add("context", "copies_included", n_all)
    add("context", "pages_per_copy", int(n_pages[0]) if n_pages else None)
    for t in TYPES:
        add("context", "questions", sum(1 for v in types.values() if v == t), qtype=t)
    listed = store.db.execute("SELECT 1 FROM students WHERE row IS NOT NULL LIMIT 1").fetchone()
    add("context", "class_list_used", "yes" if listed else "no")
    add("context", "recording_complete", "yes" if recording_complete(store, rows, keep) else "no")

    # reading against the corrector's decisions
    mc = {k for k, t in types.items() if t == "multiple choice"}
    add("reading", "boxes_read", sum(1 for r in store.db.execute("SELECT copy FROM bubbles") if r["copy"] in keep))
    false_marks = missed = 0
    for r in rows:
        if (r["question"], r["part"]) not in mc:
            continue
        d = _data(r)
        if r["kind"] == "mark-removed" and d.get("source") == "auto":
            false_marks += 1                     # an error marked by the reading, removed by the corrector
        elif d.get("kind") == "0":
            continue                             # the 0 points button: not about one box
        elif r["kind"] == "mark":
            missed += 1                          # an error the reading didn't mark
        elif r["kind"] == "mark-removed":
            missed -= 1                          # a mark added by hand, then taken back
    add("reading", "boxes_false_marks_removed", false_marks)
    add("reading", "boxes_missed_marks_added", max(0, missed))
    pages = [r for r in store.db.execute("SELECT copy, assigned FROM pages WHERE status != 'ignored' "
                                         "AND copy IS NOT NULL") if r["copy"] in keep]
    add("reading", "pages_assigned_automatically", sum(1 for p in pages if p["assigned"] != "manual"))
    add("reading", "pages_assigned_by_hand", sum(1 for p in pages if p["assigned"] == "manual"))
    first: dict[int, dict] = {}   # each copy's first confirmation: the decision on the proposal
    for r in rows:
        if r["kind"] == "confirm" and r["copy"] not in first:
            first[r["copy"]] = _data(r)
    for model in sorted({d.get("model") or "" for d in first.values()}):
        ds = [d for d in first.values() if (d.get("model") or "") == model]
        m = model or "none"
        add("identification", f"proposal_confirmed:{m}", sum(1 for d in ds if d["proposed"] and not d["changed"]),
            n_copies=len(ds))
        add("identification", f"proposal_changed:{m}", sum(1 for d in ds if d["proposed"] and d["changed"]),
            n_copies=len(ds))
        add("identification", f"not_proposed:{m}", sum(1 for d in ds if not d["proposed"]), n_copies=len(ds))
    for r in store.db.execute("SELECT kind, COUNT(*) AS n FROM flags GROUP BY kind ORDER BY kind"):
        add("flags", f"raised:{r['kind']}", r["n"])
    flag_events = [_data(r) for r in rows if r["kind"] == "flag"]
    for kind in sorted({d["flag_kind"] for d in flag_events}):
        ds = [d for d in flag_events if d["flag_kind"] == kind]
        add("flags", f"resolved:{kind}", len(ds))
        add("flags", f"resolved_without_change:{kind}",
            sum(1 for d in ds if d.get("as_footer") or d.get("as_suggested")))

    # time (seconds)
    t = timings(every, exclude=set(store.copies()) - keep)
    for page in TIMED_PAGES:
        add("time", f"active_seconds:{page}", round(sum(s for (_, p), s in t["pages"].items() if p == page)))
        for device in DEVICES:
            if (device, page) in t["pages"]:
                add("time", f"active_seconds:{page}", round(t["pages"][(device, page)]), device=device)
    add("time", "active_seconds:total", round(sum(t["pages"].values())))
    add("time", "pauses", t["pauses"])
    reads = [_data(r).get("seconds", 0) for r in every if r["kind"] == "read"]
    add("time", "read_machine_seconds", round(sum(reads)))
    per_answer: dict = {}   # (copy, question, part) -> s, both devices
    for (_, copy, q, p), s in t["answers"].items():
        per_answer[(copy, q, p)] = per_answer.get((copy, q, p), 0.0) + s
    for qtype in TYPES:
        vals = {k: s for k, s in per_answer.items() if types.get(k[1:]) == qtype}
        if vals:
            add("time", "seconds_per_answer", qtype=qtype, n_copies=len({k[0] for k in vals}),
                values=list(vals.values()))
        for device in DEVICES:
            dv = {k: s for k, s in t["answers"].items() if k[0] == device and types.get(k[2:]) == qtype}
            if dv:
                add("time", "seconds_per_answer", qtype=qtype, device=device, n_copies=len({k[1] for k in dv}),
                    values=list(dv.values()))
    per_copy: dict = {}
    for (copy, _, _), s in per_answer.items():
        per_copy[copy] = per_copy.get(copy, 0.0) + s
    if per_copy:
        add("time", "grading_seconds_per_copy", n_copies=len(per_copy), values=list(per_copy.values()))

    # the model's help
    trans = [r for r in store.db.execute("SELECT copy, question, part, n, model FROM transcriptions "
                                         "WHERE model != 'corrector'") if r["copy"] in keep]
    edited = {(r["copy"], r["question"], r["part"], _data(r).get("n")) for r in rows
              if r["kind"] == "transcription-edited"}
    opened = {(r["copy"], r["question"], r["part"], _data(r).get("n")) for r in rows
              if r["kind"] == "transcription-opened" and _data(r).get("offered")}
    for model in sorted({r["model"] for r in trans}):
        keys = {(r["copy"], r["question"], r["part"], r["n"]) for r in trans if r["model"] == model}
        nc = len({k[0] for k in keys})
        add("transcriptions", f"offered:{model}", len(keys), n_copies=nc)
        add("transcriptions", f"edited:{model}", len(keys & edited), n_copies=nc)
        add("transcriptions", f"unchanged:{model}", len(keys - edited), n_copies=nc)
        add("transcriptions", f"opened_in_compact_view:{model}", len(keys & opened), n_copies=nc)
    offered: dict = {}   # each answer area's last suggestion: its model
    for r in rows:
        if r["kind"] == "suggestion":
            offered[(r["copy"], r["question"], r["part"], _data(r).get("n"))] = _data(r).get("model") or ""
    added = [_data(r) for r in rows if r["kind"] == "comment" and _data(r).get("suggested")]
    for model in sorted(set(offered.values()) | {d.get("model") or "" for d in added}):
        n_off = sum(1 for m in offered.values() if m == model)
        mine = [d for d in added if (d.get("model") or "") == model]
        nc = len({k[0] for k, m in offered.items() if m == model})
        add("comments", f"offered:{model}", n_off, n_copies=nc)
        add("comments", f"added_unchanged:{model}", sum(1 for d in mine if not d.get("edited")), n_copies=nc)
        add("comments", f"added_edited:{model}", sum(1 for d in mine if d.get("edited")), n_copies=nc)
        add("comments", f"not_added:{model}", max(0, n_off - len(mine)), n_copies=nc)
    for (model,) in store.db.execute("SELECT DISTINCT model FROM id_readings ORDER BY model"):
        add("models", "identification", model)
    return out


def write_csv(rows: list[dict], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows({k: "" if v is None else v for k, v in r.items()} for r in rows)
    return path
