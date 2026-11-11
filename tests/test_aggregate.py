"""Aggregate (omr/aggregate.py): the scores of several exams in one table, on the part 3 scenario's store."""

import shutil

import pytest

from omr import aggregate as agg
from omr import grading as g
from omr.store import Store
from test_part3 import read_run  # noqa: F401  (module fixture: scan + read)


def exam_folder(read_run, tmp_path, name):
    """A copy of the scenario's results store laid out as a working folder (build/read/ and a snapshot stub)."""
    _, work, *_ = read_run
    folder = tmp_path / name
    (folder / "build" / "read").mkdir(parents=True)
    shutil.copy(work / "results.sqlite", folder / "build" / "read" / "results.sqlite")
    (folder / f"{name}_snapshot_20261111-000000.zip").write_bytes(b"")
    return folder


def test_incomplete_exam_is_refused(read_run, tmp_path):
    folder = exam_folder(read_run, tmp_path, "midterm")
    assert agg.exam_problem(folder)   # answers still to grade, or students to confirm
    result = agg.aggregate([folder])
    assert result.exams == [] and "midterm" in result.problems[0]
    assert "no exam" in agg.exam_problem(tmp_path)   # not a working folder


def test_table_by_name_and_na(read_run, tmp_path, monkeypatch):
    monkeypatch.setattr(g, "export_blocked", lambda store: "")   # as if fully graded
    a = exam_folder(read_run, tmp_path, "midterm")
    b = exam_folder(read_run, tmp_path, "final")
    store = Store(b / "build" / "read")
    with store.db:   # in the second exam one student has no sheet, another is a new one
        store.db.execute("DELETE FROM sheets WHERE copy = 1")
        store.db.execute("INSERT INTO students VALUES ('new1', 'Nora', 'Zed', NULL)")
    store.close()
    result = agg.aggregate([a, b])
    assert result.head[3:] == ["midterm", "final"]
    names = {(r[0], r[1]): r[3:] for r in result.rows}
    assert names[("Nora", "Zed")] == [agg.NA, agg.NA]   # a student of one exam only: N/A where missing
    sheets = {r[0] for r in result.rows if r[3] != agg.NA}
    assert sheets and all(r[3].count(".") == 1 and len(r[3].split(".")[1]) == 2 for r in result.rows if r[3] != agg.NA)
    # the same students in both exams are one row each
    assert len(result.rows) == len({(r[0], r[1]) for r in result.rows})


def test_write_formats(read_run, tmp_path, monkeypatch):
    monkeypatch.setattr(g, "export_blocked", lambda store: "")
    result = agg.aggregate([exam_folder(read_run, tmp_path, "midterm")])
    for ext in (".csv", ".xlsx", ".ods"):
        out = tmp_path / f"aggregate{ext}"
        agg.write_aggregate(result, out)
        assert out.stat().st_size > 0
    with pytest.raises(ValueError):
        agg.write_aggregate(result, tmp_path / "x.txt")


def test_weighted_sum(read_run, tmp_path, monkeypatch):
    monkeypatch.setattr(g, "export_blocked", lambda store: "")
    a = exam_folder(read_run, tmp_path, "midterm")
    b = exam_folder(read_run, tmp_path, "final")
    store = Store(b / "build" / "read")
    with store.db:   # in the second exam copy 1 has no sheet: its student has no score there
        store.db.execute("DELETE FROM sheets WHERE copy = 1")
    store.close()
    result = agg.weighted(agg.aggregate([a, b]), [30, 20])
    assert result.head[-1] == agg.SUM
    for row, numbers in zip(result.rows, result.percents):
        expected = (30 * (numbers[0] or 0) + 20 * (numbers[1] or 0)) / 100
        assert row[-1] == f"{expected:.2f}"
    assert any(n[1] is None for n in result.percents)   # a missing score counts 0 in the sum


def test_grade_column(read_run, tmp_path, monkeypatch):
    monkeypatch.setattr(g, "export_blocked", lambda store: "")
    from omr import grades
    result = agg.with_grades(agg.weighted(agg.aggregate([exam_folder(read_run, tmp_path, "midterm")]), [40]),
                             dict(grades.DEFAULT_SPEC), [40])
    assert result.head[-2:] == [agg.SUM, "grade"]
    scale = grades.parse(grades.DEFAULT_SPEC["grade_scale"])
    # graded on the w.sum over the total weight (40), not on the w.sum
    assert all(r[-1] == grades.letter(float(r[-2]) / 40 * 100, scale) for r in result.rows)


def test_final_grades(read_run, tmp_path, monkeypatch):
    monkeypatch.setattr(g, "export_blocked", lambda store: "")
    from omr import grades
    result = agg.with_grades(agg.weighted(agg.aggregate([exam_folder(read_run, tmp_path, "midterm")]), [10]),
                             dict(grades.DEFAULT_SPEC), [10])
    assert len(result.keys) == len(result.rows) and len(set(result.keys)) == len(result.keys)
    final = agg.final_grades(result, {result.keys[0]: "Z"})
    assert final.rows[0][-1] == "Z" and [r[-1] for r in final.rows[1:]] == [r[-1] for r in result.rows[1:]]


def test_same_name_other_identifier_is_not_merged(read_run, tmp_path, monkeypatch):
    monkeypatch.setattr(g, "export_blocked", lambda store: "")
    a = exam_folder(read_run, tmp_path, "midterm")
    b = exam_folder(read_run, tmp_path, "final")
    store = Store(a / "build" / "read")
    first = g.students(store)[0]
    store.close()
    store = Store(b / "build" / "read")
    with store.db:   # in the second exam a student with the same name and another identifier
        store.db.execute("INSERT INTO students VALUES ('other-id', ?, ?, NULL)", (first["first_name"], first["last_name"]))
    store.close()
    for by_name in (True, False):
        result = agg.aggregate([a, b], by_name)
        same = [r for r in result.rows if (r[0], r[1]) == (first["first_name"], first["last_name"])]
        assert len(same) == 2 and {r[2] for r in same} == {agg.g.shown_identifier(first["identifier"]), "other-id"}
        assert len(set(result.keys)) == len(result.keys)


def test_evolution_plot():
    from omr.gui.aggregate_page import evolution_svg
    svg = evolution_svg(["midterm", "final", "oral"], [80.0, None, 55.5])
    assert svg.count("<circle") == 2 and "<polyline" not in svg   # a gap between the two scores: no line
    assert svg.count("<polyline") == 0 and evolution_svg(["a", "b"], [10.0, 20.0]).count("<polyline") == 1
