"""Aggregate (ocram/aggregate.py): the scores of several exams in one table, on the part 3 scenario's store."""

import shutil

import pytest

from ocram import aggregate as agg
from ocram import grading as g
from ocram.store import Store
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
    from ocram import grades
    result = agg.with_grades(agg.weighted(agg.aggregate([exam_folder(read_run, tmp_path, "midterm")]), [40]),
                             dict(grades.DEFAULT_SPEC), [40])
    assert result.head[-2:] == [agg.SUM, "grade"]
    scale = grades.parse(grades.DEFAULT_SPEC["grade_scale"])
    # graded on the w.sum over the total weight (40), not on the w.sum
    assert all(r[-1] == grades.letter(float(r[-2]) / 40 * 100, scale) for r in result.rows)


def test_final_grades(read_run, tmp_path, monkeypatch):
    monkeypatch.setattr(g, "export_blocked", lambda store: "")
    from ocram import grades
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
    from ocram.gui.aggregate_page import evolution_svg
    svg = evolution_svg(["midterm", "final", "oral"], [80.0, None, 55.5])
    assert svg.count("<circle") == 2 and "<polyline" not in svg   # a gap between the two scores: no line
    assert svg.count("<polyline") == 0 and evolution_svg(["a", "b"], [10.0, 20.0]).count("<polyline") == 1


def test_exam_codes():
    """The kinds and terms in one module: codes written and read back the same way."""
    from ocram import exam_codes as c
    from ocram.examfolder import ExamInfo
    assert c.exam_code("Quiz", 2) == "Q2" and c.exam_code("Midterm") == "M"
    assert c.term_code("Fall", 2026) == "F26"
    assert c.split_exam_code("Q2") == ("Quiz", 2) and c.split_exam_code("M") == ("Midterm", None)
    assert c.split_exam_code("A") == ("In-class assignment", None) and c.split_exam_code("Z3") == ("Z", 3)
    assert c.split_exam_code("") == ("", None)
    assert c.split_term_code("F26") == ("Fall", 2026) and c.split_term_code("S27") == ("Spring", 2027)
    assert c.split_term_code("X") == ("X", None)
    info = ExamInfo("CP1", "Computer Programming 1", "Quiz", "Fall", 2026, 2)
    assert info.exam_id == "CP1-F26-Q2"
    assert c.split_exam_code(info.exam_code) == ("Quiz", 2) and c.split_term_code(info.term_code) == ("Fall", 2026)


def test_exam_details(tmp_path):
    """The list of exams reads its columns from the header of the source in the snapshot (nothing changed in the folder)."""
    import json, zipfile
    from ocram import aggregate as agg
    header = ('#import "build/omr.typ": *\n#show: exam.with(\n  course: "Course Title",\n'
              '  title: "Quiz · Fall 2026",\n  date: "2026-11-11",\n  course-code: "ABC1",\n'
              '  term-code: "F26",  // the term\n  exam-code: "Q2",\n  session: 3,\n  instructions: auto,\n)\n')
    assert agg.exam_details(tmp_path) == agg.ExamDetails()   # no snapshot
    with zipfile.ZipFile(tmp_path / "quiz_snapshot_20261111-100000.zip", "w") as z:
        z.writestr("quiz.typ", header)
        z.writestr("build/exam.json", json.dumps({"source": "quiz.typ"}))
    before = sorted(p.name for p in tmp_path.iterdir())
    assert agg.exam_details(tmp_path) == agg.ExamDetails("ABC1", "3", "Course Title", "Quiz", "2", "Fall 2026", "2026-11-11")
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_class_stats_and_histogram():
    """The mean and spread per exam, the final scores of the students with a score, the intervals of the histogram."""
    from ocram import aggregate as agg
    result = agg.Aggregate(["a", "b"], [], [], percents=[[80.0, 60.0], [60.0, None], [None, None], [100.0, 0.0]])
    stats = agg.class_stats(result, [50.0, 50.0])
    assert stats.mean == [80.0, 30.0] and stats.n == [3, 2]
    assert round(stats.sd[0], 6) == 20.0 and round(stats.sd[1], 6) == round(42.42640687, 6)
    assert stats.finals == [70.0, 30.0, 50.0]   # w.sum / total weight; the student with no score at all is left out
    assert agg.class_stats(agg.Aggregate(["a"], [], [], percents=[[None]]), [100.0]).mean == [None]
    assert agg.class_stats(agg.Aggregate(["a"], [], [], percents=[[55.0]]), [100.0]).sd == [0.0]
    assert agg.histogram([0, 9.99, 10, 55, 99.9, 100]) == [2, 1, 0, 0, 0, 1, 0, 0, 0, 2]


def test_chart_svgs():
    from ocram.gui.aggregate_page import histogram_svg, trend_svg
    svg = histogram_svg([0, 1, 3, 5, 2, 0, 0, 0, 0, 1])
    assert svg.startswith("<svg") and svg.count("<path") == 5 and "3 students" in svg and "1 student<" in svg
    assert "<svg" in histogram_svg([0] * 10)   # nobody: an empty frame, no failure
    trend = trend_svg(["quiz", "midterm", "final"], [80.0, None, 55.5], [10.0, None, 20.0], [14, 0, 12])
    assert trend.count("<circle") == 2 and trend.count("<polygon") == 0 and trend.count("<rect") == 2   # no run of two: a band each
    trend = trend_svg(["a", "b", "c"], [80.0, 70.0, 95.0], [10.0, 15.0, 5.0], [9, 9, 9])
    assert trend.count("<polygon") == 1 and trend.count("<polyline") == 1 and "mean 70.0% ± 15.0 (9 students)" in trend


def test_chronological_index():
    """A new exam goes before the first one with a later date; without a date, or without later ones, last."""
    from ocram.aggregate import chronological_index as at
    assert at("2026-10-28", ["2026-09-30", "2026-12-15"]) == 1
    assert at("2026-01-01", ["2026-09-30", "2026-12-15"]) == 0
    assert at("2027-01-01", ["2026-09-30", "2026-12-15"]) == 2
    assert at("2026-10-28", ["2026-09-30", "", "2026-12-15"]) == 2   # an exam without a date is skipped
    assert at("", ["2026-09-30"]) == 1 and at("2026-10-28", []) == 0 and at("2026-10-28", ["", ""]) == 2


def test_weighted_items():
    """A weighted item is a column after the exams' with the default score, or the one typed for the student;
    it counts in w.sum with its weight."""
    from ocram import aggregate as agg
    result = agg.Aggregate(["a"], ["first_name", "last_name", "identifier", "a"],
                           [["Ann", "Lee", "x", "80.00"], ["Bo", "Kim", "y", "60.00"]], percents=[[80.0], [60.0]],
                           keys=["k1", "k2"])
    assert agg.with_items(result, [], {}).rows == result.rows   # no item: the same table
    item = agg.Item("Participation", 10.0, 100.0)
    table = agg.with_items(result, [item], {("Participation", "k2"): 40.0, ("Other", "k1"): 1.0})
    assert table.head[-1] == "Participation" and table.exams == ["a", "Participation"]
    assert [r[-1] for r in table.rows] == ["100.00", "40.00"] and table.percents == [[80.0, 100.0], [60.0, 40.0]]
    summed = agg.weighted(table, [50.0, 10.0])
    assert [r[-1] for r in summed.rows] == ["50.00", "34.00"]   # (50 * 80 + 10 * 100) / 100, (50 * 60 + 10 * 40) / 100
    assert agg.with_items(result, [agg.Item("x", 1.0, 150.0)], {}).percents[0][-1] == 100.0   # kept between 0 and 100


def test_chart_columns():
    """The charts of the exams' scores show every exam, and an item only when it is marked to show."""
    from ocram import aggregate as agg
    items = [agg.Item("Participation", 10.0, 100.0), agg.Item("Homework", 10.0, 80.0, charted=True)]
    assert agg.chart_columns(["a", "b", "Participation", "Homework"], items) == [0, 1, 3]
    assert agg.chart_columns(["a"], []) == [0]


def test_import_values_matches_names_and_id_exactly():
    from ocram import aggregate as agg
    people = [("Ana", "Lopez", "ana.lopez26@example.edu"), ("Bob", "Marino", "bob.marino26@example.edu"),
              ("Chiara", "De Santis", "")]
    keys = [agg.key_text(p) for p in people]
    cols = {"first_name": 0, "last_name": 1, "identifier": 2, "value": 3}
    rows = [["first", "last", "id", "att"],
            ["ana", "LOPEZ", "Ana.Lopez26@other.org", "80%"],   # case, accents, the domain after @ ignored
            ["Bob", "Marino", "someone.else", "90"],            # same name, other id: no match
            ["Dario", "Rossi", "dario.rossi26", "70"],          # not in the table
            ["Eve", "X", "eve", "abc"],                         # not a number: skipped
            ["Ana", "Lopez", "ana.lopez26", "50"],              # twice: skipped
            ["", "Y", "y", "10"]]                               # missing first name: skipped
    got = agg.import_values(rows, 0, cols, people, keys)
    assert got.read == 3 and got.values == {keys[0]: 80.0}
    assert got.not_matched == ["Bob Marino (someone.else)", "Dario Rossi (dario.rossi26)"]
    assert got.without_value == ["Bob Marino", "Chiara De Santis"]
    assert len(got.errors) == 3


def test_attendance_points_found_by_flag_not_by_name():
    from ocram import aggregate as agg
    result = agg.Aggregate(["a", "Presence"], ["first_name", "last_name", "identifier", "a", "Presence"],
                           [["Ann", "Lee", "x", "80.00", "50.00"], ["Bo", "Kim", "y", "N/A", "90.00"],
                            ["Cy", "Poe", "z", "60.00", "100.00"]],
                           percents=[[80.0, 50.0], [None, 90.0], [60.0, 100.0]], keys=["k1", "k2", "k3"],
                           sources=["exam:a", "item:Presence"])
    renamed = [agg.Item("Presence", 20.0, 100.0, attendance=True)]   # renamed by the user: the flag stays
    points = agg.attendance_points(result, [80.0, 20.0], renamed)
    assert points == [("Ann Lee", 50.0, 74.0), ("Cy Poe", 100.0, 68.0)]   # Bo has no exam score: left out
    assert agg.attendance_points(result, [80.0, 20.0], [agg.Item("Attendance", 20.0, 100.0)]) is None   # no flag


def test_with_items_follow_the_order_and_attendance_is_last():
    from pathlib import Path
    from ocram import aggregate as agg
    result = agg.Aggregate(["a", "b"], ["first_name", "last_name", "identifier", "a", "b"],
                           [["Ann", "Lee", "x", "80.00", "70.00"]], percents=[[80.0, 70.0]], keys=["k1"],
                           folders=[Path("A"), Path("B")])
    items = [agg.Item("Present", 10.0, 90.0, attendance=True), agg.Item("Quiz", 10.0, 50.0)]
    order = [agg.source_of_exam(Path("A")), agg.source_of_item("Quiz"), agg.source_of_exam(Path("B"))]
    table = agg.with_items(result, items, {}, order)
    assert table.exams == ["a", "Quiz", "b", "Present"]   # the item between the exams, attendance last
    assert table.percents == [[80.0, 50.0, 70.0, 90.0]]
    assert table.sources == ["exam:A", "item:Quiz", "exam:B", "item:Present"]
    default = agg.with_items(result, items, {})   # no order: the exams, then the items, attendance last
    assert default.exams == ["a", "b", "Quiz", "Present"]
    points = agg.attendance_points(table, [10.0, 10.0, 10.0, 10.0], items)
    assert points == [("Ann Lee", 90.0, 72.5)]


def test_attendance_box_plots_by_ten_percent():
    from ocram.gui.aggregate_page import attendance_svg
    svg = attendance_svg([("Ann Lee", 100.0, 92.0), ("Bo Kim", 62.5, 40.0), ("Cy Poe", 69.9, 50.0), ("Di", 0.0, 0.0)])
    assert svg.count("<rect") == 1 and svg.count("<circle") == 2   # a box for the two in 60-70%; Ann and Di alone: dots
    assert "Attendance 60-70%: 2 students. Final score: min 40.0, Q1 42.5, median 45.0, Q3 47.5, max 50.0" in svg
    assert "Attendance 90-100%: 1 student, final 92.0%" in svg   # 100 is in the last bin
    assert attendance_svg([]).count("<rect") == 0


def test_grade_counts_use_the_letters_chosen_by_hand():
    from ocram import aggregate as agg
    from ocram.gui.aggregate_page import grades_svg
    table = agg.Aggregate(["a"], ["first_name", "last_name", "identifier", "a", "grade"],
                          [["Ann", "Lee", "x", "90.00", "A"], ["Bo", "Kim", "y", "70.00", "C"],
                           ["Cy", "Poe", "z", "65.00", "C"]], keys=["k1", "k2", "k3"])
    assert agg.grade_counts(table, {}, ["A", "B", "C"]) == [("A", 1), ("B", 0), ("C", 2)]
    assert agg.grade_counts(table, {"k2": "B", "k3": "Z"}, ["A", "B", "C"]) == [("A", 1), ("B", 1), ("C", 0), ("Z", 1)]
    svg = grades_svg([("A", 1), ("B", 1), ("C", 0), ("Z", 1)])
    assert svg.count("<path") == 3 and "B: 1 student (33%)" in svg and "C: 0 students (0%)" in svg


def test_histogram_in_5_percent_bins_with_a_normal_fit():
    import statistics
    from ocram import aggregate as agg
    from ocram.gui.aggregate_page import histogram_svg
    scores = [3.0, 4.0, 6.0, 52.0, 55.0, 58.0, 61.0, 62.0, 70.0, 98.0, 100.0]
    counts = agg.histogram(scores, 20)
    assert len(counts) == 20 and counts[0] == 2 and counts[1] == 1 and counts[19] == 2   # 100 is in the last bin
    plain = histogram_svg(counts)
    fitted = histogram_svg(counts, statistics.fmean(scores), statistics.stdev(scores))
    assert "<polyline" not in plain and fitted.count("<polyline") == 1   # the normal curve, only when asked
    assert "0–5%: 2 students" in plain and "95–100% (100 included): 2 students" in plain
    assert "<polyline" not in histogram_svg(counts, 50.0, 0.0)   # no spread: no curve
    assert "<polyline" not in histogram_svg([1] + [0] * 19, 50.0, 10.0)   # one student: no curve


def test_insights_best_worst_and_most_zeros_across_exams():
    from ocram import aggregate as agg
    q = lambda exam, label, mean, nonzero, zeros, n: agg.QuestionStat(exam, label, "", mean, nonzero, zeros, n)
    a = agg.ExamInsights("quiz", [q("quiz", "Q1", 90.0, 90.0, 0, 10), q("quiz", "Q2", 30.0, 60.0, 5, 10)], 600.0)
    b = agg.ExamInsights("final", [q("final", "Q1", 50.0, 62.5, 2, 10), q("final", "Q2", 0.0, None, 10, 10),
                                   q("final", "Q3", None, None, 0, 0)], None)
    found = agg.insights([a, b])
    assert (found.best.exam, found.best.label) == ("quiz", "Q1")
    assert (found.worst.exam, found.worst.label) == ("quiz", "Q2")   # 60 over those with points; the all-zero Q2 isn't there
    assert (found.most_zeros.exam, found.most_zeros.label, found.most_zeros.zeros) == ("final", "Q2", 10)
    assert found.grading_seconds == 600.0   # only the exam that recorded it
    empty = agg.insights([agg.ExamInsights("x")])
    assert empty.best is empty.worst is empty.most_zeros is None and empty.grading_seconds is None
