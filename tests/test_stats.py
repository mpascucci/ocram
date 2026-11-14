"""Grading statistics (plan/15-grading-statistics.md): the events recorded while the exam's switch
is on, nothing while it is off, grading results the same either way (stage 1); the aggregates
and the exported file (stage 2)."""

import csv
import json
import shutil
from datetime import datetime, timedelta

import pytest

from ocram import grading as g, stats
from ocram.export import EXPORTED, layout_of
from ocram.store import Store
from test_part3 import ROSTER, read_run  # noqa: F401  (module fixture: scan + read)


def exam(read_run, tmp_path, name: str, on: bool) -> Store:
    """A copy of the read exam in its own working folder (<name>/build/read), the switch on or off."""
    _, work, *_ = read_run
    folder = tmp_path / name
    shutil.copytree(work, folder / "build" / "read")
    stats.set_on(folder, on)
    return Store(folder / "build" / "read")


def item(store, key):
    return next(i for i in g.items(store) if i.key == key)


def grade(store: Store) -> None:
    """The same grading session, whatever the switch."""
    q2, q4a, q5a = item(store, "2"), item(store, "4a"), item(store, "5a")
    g.confirm_student(store, 2, ROSTER[1][2])
    g.confirm_student(store, 1, ROSTER[2][2])
    mid = g.add_mark(store, 1, q2, 1, 150, 160, "X")
    g.delete_mark(store, mid)
    auto = [m for m in g.marks_of(store, 3, q5a) if m["source"] == "auto"]
    g.delete_mark(store, auto[0]["id"])
    g.set_zero(store, 2, q2, True)
    g.set_manual_score(store, 3, q2, 4)
    g.set_draft(store, 1, q4a, 1, "Slicing excludes the end", suggestion=("qwen3.5:4b", "Slicing excludes the end"))
    g.add_comment(store, 1, q4a, 2, 60, 80, "Slicing excludes the end", suggestion=("qwen3.5:4b",
                  json.dumps({"correct": False, "comment": "Slicing excludes the end"})))
    g.add_comment(store, 2, q4a, 2, 60, 80, "Off by one.", suggestion=("qwen3.5:4b", "Slicing is wrong"))
    g.edit_transcription(store, 1, q4a, 1, "s[1:3]")
    g.edit_transcription(store, 1, q4a, 1, "s[1:4]")   # typing: one event within THROTTLE_S
    g.set_done(store, 1, q2)
    g.set_grade_override(store, 1, "A")


def test_off_by_default_records_nothing(read_run, tmp_path):
    store = exam(read_run, tmp_path, "off", False)
    assert not stats.is_on(store.work)
    grade(store)
    assert stats.events(store) == []


def test_events_recorded_when_on(read_run, tmp_path):
    store = exam(read_run, tmp_path, "on", True)
    assert stats.is_on(store.work)
    grade(store)
    rows = stats.events(store)
    kinds = [r["kind"] for r in rows]
    assert kinds.count("confirm") == 2 and kinds.count("transcription-edited") == 1
    assert {"mark", "mark-removed", "manual-score", "suggestion", "comment", "done", "grade"} <= set(kinds)
    assert {r["device"] for r in rows} == {"pc"} and {r["page"] for r in rows} == {""}   # outside a page
    data = [json.loads(r["data"]) if r["data"] else {} for r in rows]
    confirms = [d for r, d in zip(rows, data) if r["kind"] == "confirm"]
    assert all(d["proposed"] for d in confirms) and [d["changed"] for d in confirms] == [False, True]
    removed = [d for r, d in zip(rows, data) if r["kind"] == "mark-removed"]
    assert {d["source"] for d in removed} == {"manual", "auto"}
    comments = [d for r, d in zip(rows, data) if r["kind"] == "comment"]
    assert [d["edited"] for d in comments] == [False, True] and comments[0]["model"] == "qwen3.5:4b"
    # never an identifier, a name or a text
    dump = json.dumps([dict(r) for r in rows])
    for first, last, identifier in ROSTER:
        assert identifier not in dump and last not in dump
    assert "Slicing" not in dump and "s[1:" not in dump


def test_page_and_device_from_the_gui(read_run, tmp_path):
    store = exam(read_run, tmp_path, "where", True)
    stats.set_where(lambda: ("tablet", "grading"))
    try:
        g.set_done(store, 1, item(store, "2"))
        stats.record(store, "read", at=("pc", "read"), seconds=12)
    finally:
        stats.set_where(stats._nowhere)
    rows = stats.events(store)
    assert [(r["device"], r["page"], r["kind"]) for r in rows] == [("tablet", "grading", "done"), ("pc", "read", "read")]


def test_same_results_with_and_without_statistics(read_run, tmp_path):
    on, off = exam(read_run, tmp_path, "a", True), exam(read_run, tmp_path, "b", False)
    grade(on)
    grade(off)
    assert stats.events(on) and not stats.events(off)
    # every table the export reads (results_hash also covers the image paths: two folders here),
    # the comments without their time stamp
    for sql in EXPORTED:
        sql = sql.replace("SELECT * FROM comments", "SELECT copy, question, part, page, x, y, text, mode, source, "
                                                    "model, raw FROM comments")
        assert sorted(map(tuple, on.db.execute(sql))) == sorted(map(tuple, off.db.execute(sql))), sql
    assert [g.sheet_score(on, c).raw for c in on.copies()] == [g.sheet_score(off, c).raw for c in off.copies()]


def test_delete_events_keeps_grading(read_run, tmp_path):
    store = exam(read_run, tmp_path, "del", True)
    grade(store)
    scores = [g.sheet_score(store, c).raw for c in store.copies()]
    assert stats.delete_events(store) > 0
    assert stats.events(store) == [] and [g.sheet_score(store, c).raw for c in store.copies()] == scores


def test_switch_in_exam_toml(tmp_path):
    stats.set_on(tmp_path, True)
    assert stats.is_on(tmp_path / "build" / "read")
    stats.set_on(tmp_path, False)
    assert not stats.is_on(tmp_path / "build" / "read")


# -- stage 2: the aggregates ----------------------------------------------------------

T0 = datetime(2026, 11, 4, 9, 0, 0)


def event(store: Store, seconds: float, device: str, page: str, kind: str, copy=None, key=(None, None), **data):
    """An event at T0 + seconds (written directly: the times are the test's)."""
    with store.db:
        store.db.execute("INSERT INTO events (time, device, page, kind, copy, question, part, data) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         ((T0 + timedelta(seconds=seconds)).isoformat(timespec="seconds"), device, page, kind,
                          copy, *key, json.dumps(data) if data else None))


def measures(rows, section, measure, device="", qtype=""):
    return [r for r in rows if (r["section"], r["measure"], r["device"], r["question_type"])
            == (section, measure, device, qtype)]


def test_timings_per_device_capped_and_paused(read_run, tmp_path):
    store = exam(read_run, tmp_path, "times", True)
    q2 = ("2", "")
    event(store, 0, "pc", "identification", "shown")
    event(store, 30, "pc", "identification", "confirm", 1)          # 30 s identification
    event(store, 40, "pc", "grading", "shown", 1, q2)               # 10 s more identification
    event(store, 50, "tablet", "grading", "shown", 2, q2)           # the tablet: a stream of its own
    event(store, 60, "pc", "grading", "mark", 1, q2)                # copy 1: 20 s
    event(store, 70, "tablet", "grading", "done", 2, q2)            # copy 2 (tablet): 20 s
    event(store, 80, "pc", "grading", "done", 1, q2)                # copy 1: + 20 s
    event(store, 600, "pc", "grading", "shown", 3, q2)              # a long break: capped, 120 s for copy 1
    event(store, 610, "pc", "grading", "pause")                     # copy 3: 10 s
    event(store, 2000, "pc", "grading", "resume")                   # paused: zero
    event(store, 2015, "pc", "results", "shown")                    # copy 3: + 15 s
    event(store, 2020, "pc", "results", "export")                   # results: 5 s
    t = stats.timings(stats.events(store))
    assert t["pages"] == {("pc", "identification"): 40, ("pc", "grading"): 20 + 20 + 120 + 10 + 15,
                          ("tablet", "grading"): 20, ("pc", "results"): 5}
    assert t["answers"] == {("pc", 1, "2", ""): 160, ("tablet", 2, "2", ""): 20, ("pc", 3, "2", ""): 25}
    assert t["pauses"] == 1
    # switching pages back and forth adds each stretch to its page
    store2 = exam(read_run, tmp_path, "switch", True)
    for k, page in enumerate(["grading", "results", "grading", "results", "grading"]):
        event(store2, 10 * k, "pc", page, "shown")
    event(store2, 50, "pc", "grading", "mark", 1, q2)
    assert stats.timings(stats.events(store2))["pages"] == {("pc", "grading"): 30, ("pc", "results"): 20}


def test_summary_and_csv(read_run, tmp_path):
    store = exam(read_run, tmp_path, "sum", True)
    stats.set_where(lambda: ("pc", "grading"))
    try:
        grade(store)
    finally:
        stats.set_where(stats._nowhere)
    stats.record(store, "read", at=("pc", "read"), seconds=95)
    rows = stats.summary(store, layout_of(store), {"course_code": "Course A", "grader_code": "Grader 1",
                                                   "term": "Fall 2026", "exam_type": "midterm"})
    assert {r["format_version"] for r in rows} == {stats.FORMAT_VERSION}
    assert measures(rows, "context", "course_code")[0]["value"] == "Course A"
    assert measures(rows, "context", "copies_included")[0]["value"] == 3
    assert sum(r["value"] for r in rows if r["measure"] == "questions") == len(g.items(store))
    assert measures(rows, "context", "class_list_used")[0]["value"] == "yes"
    # grade() confirmed one answer and two students, all recorded
    assert measures(rows, "context", "recording_complete")[0]["value"] == "yes"
    assert measures(rows, "reading", "boxes_false_marks_removed")[0]["value"] == 1   # Q5a's auto mark
    ident = {r["measure"].split(":")[0]: r["value"] for r in rows if r["section"] == "identification"}
    assert ident == {"proposal_confirmed": 1, "proposal_changed": 1, "not_proposed": 0}
    assert measures(rows, "transcriptions", "edited:corrector") == []   # typed by the corrector: not offered
    comments = {r["measure"]: r["value"] for r in rows if r["section"] == "comments"}
    assert comments == {"offered:qwen3.5:4b": 1, "added_unchanged:qwen3.5:4b": 1, "added_edited:qwen3.5:4b": 1,
                        "not_added:qwen3.5:4b": 0}
    assert measures(rows, "time", "read_machine_seconds")[0]["value"] == 95
    assert {r["small_group"] for r in rows} == {"yes"}                   # 3 copies: fewer than 10
    path = stats.write_csv(rows, tmp_path / "export" / "statistics.csv")
    with path.open(encoding="utf-8") as f:
        read = list(csv.DictReader(f))
    assert tuple(read[0]) == stats.COLUMNS and len(read) == len(rows)
    text = path.read_text(encoding="utf-8")
    for first, last, identifier in ROSTER:   # never a name or an identifier
        assert identifier not in text and last not in text and first not in text


def test_summary_leaves_out_copies(read_run, tmp_path):
    store = exam(read_run, tmp_path, "out", True)
    q2 = ("2", "")
    # Confirm opens the next answer at once: copy 1 30 s, copy 2 60 s (left out)
    event(store, 0, "pc", "grading", "shown", 1, q2)
    event(store, 30, "pc", "grading", "done", 1, q2)
    event(store, 30, "pc", "grading", "shown", 2, q2)
    event(store, 90, "pc", "grading", "done", 2, q2)
    event(store, 90, "pc", "results", "shown")
    event(store, 100, "pc", "results", "export")
    rows = stats.summary(store, layout_of(store), exclude={2})
    assert measures(rows, "context", "copies_included")[0]["value"] == 2
    (per_answer,) = [r for r in rows if r["measure"] == "seconds_per_answer" and not r["device"]]
    assert per_answer["n"] == 1 and per_answer["median"] == 30 and per_answer["n_copies"] == 1
    assert measures(rows, "time", "active_seconds:grading")[0]["value"] == 30   # copy 2's minute dropped
    assert measures(rows, "time", "active_seconds:results")[0]["value"] == 10


def test_recording_switched_on_late(read_run, tmp_path):
    store = exam(read_run, tmp_path, "late", False)
    g.set_done(store, 1, item(store, "2"))          # before the switch: no event
    stats.set_on(store.work.parent.parent, True)
    g.set_done(store, 2, item(store, "2"))
    rows = stats.summary(store, layout_of(store))
    assert measures(rows, "context", "recording_complete")[0]["value"] == "no"


def test_delete_clears_the_snapshot_copy(read_run, tmp_path):
    """The snapshot's copy of the store (restored by Read when build/read/ is gone) loses its events
    too, nothing else."""
    import sqlite3
    import zipfile
    from ocram import snapshot

    store = exam(read_run, tmp_path, "snap", True)
    grade(store)
    folder = tmp_path / "snap"
    snap = folder / "CP1_snapshot_2026-11-04.zip"
    with zipfile.ZipFile(snap, "w") as z:
        z.write(store.work / "results.sqlite", snapshot.RESULTS)
        z.writestr("build/exam.json", "{}")
    assert snapshot.clear_events(folder)
    with zipfile.ZipFile(snap) as z:
        assert sorted(z.namelist()) == sorted([snapshot.RESULTS, "build/exam.json"])
        db = tmp_path / "copy.sqlite"
        db.write_bytes(z.read(snapshot.RESULTS))
    con = sqlite3.connect(db)
    try:
        assert con.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM marks").fetchone()[0] > 0
    finally:
        con.close()
