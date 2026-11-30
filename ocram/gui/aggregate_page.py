"""Aggregate page (/aggregate, green): the exams to join are chosen (working folders with complete grading),
and their percent scores shown in one table, students in rows and exams in columns (N/A: no score), to save as
CSV, Excel or OpenDocument. The logic is in aggregate.py."""

import json
import math
import re
import statistics
from dataclasses import replace
from html import escape
from pathlib import Path

from nicegui import background_tasks, run, ui

from .. import aggregate as agg, grades
from ..scan import check_data_location
from . import settings, theme
from .app import CTX
from .attendance_import import import_dialog, report_dialog
from .common import ROSTER_EXT, open_path, pick_path, settings_button
from .grading_scale import LETTER_COLORS, grading_editor, grading_letters
from .page_helpers import remember
from .theme import GREEN


def evolution_svg(names: list[str], scores: list[float | None]) -> str:
    """A dot-line plot of one student's scores (%, unweighted): the exams along x, 0 to 100 up y. An exam with
    no score is a gap in the line (a dot only where there is a score)."""
    w, h, left, right, top, bottom = 560, 300, 44, 16, 16, 64
    n = len(names)
    x = lambda k: left + (w - left - right) * (k + 0.5) / n
    y = lambda v: top + (h - top - bottom) * (1 - v / 100)
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" font-size="12" fill="currentColor">']
    for v in range(0, 101, 20):   # the grid, with its labels
        out.append(f'<line x1="{left}" x2="{w - right}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="currentColor" opacity="0.15"/>')
        out.append(f'<text x="{left - 6}" y="{y(v) + 4:.1f}" text-anchor="end" opacity="0.7">{v}</text>')
    for k, name in enumerate(names):
        label = name if len(name) <= 14 else name[:13] + "…"
        out.append(f'<text x="{x(k):.1f}" y="{h - bottom + 16}" text-anchor="end" opacity="0.8" '
                   f'transform="rotate(-30 {x(k):.1f} {h - bottom + 16})"><title>{escape(name)}</title>{escape(label)}</text>')
    points = [(x(k), y(v), v, names[k]) for k, v in enumerate(scores) if v is not None]
    run_, runs = [], []   # the line in pieces: consecutive exams with a score
    for k, v in enumerate(scores):
        if v is None:
            if run_:
                runs.append(run_)
            run_ = []
        else:
            run_.append(f"{x(k):.1f},{y(v):.1f}")
    if run_:
        runs.append(run_)
    for piece in runs:
        if len(piece) > 1:
            out.append(f'<polyline points="{" ".join(piece)}" fill="none" stroke="{GREEN}" stroke-width="2"/>')
    for px, py, v, name in points:
        out.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="5" fill="{GREEN}"><title>{escape(name)}: {v:.2f}%</title></circle>')
    out.append("</svg>")
    return "".join(out)


def _bar(x: float, y: float, w: float, h: float, r: float = 4) -> str:
    """The path of a bar standing on the baseline, its top corners rounded."""
    r = min(r, h, w / 2)
    return f"M{x:.1f},{y + h:.1f}V{y + r:.1f}Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f}H{x + w - r:.1f}Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f}V{y + h:.1f}Z"


def histogram_svg(counts: list[int], mean: float | None = None, sd: float | None = None) -> str:
    """A histogram of the final scores: one bar per interval of 100/len(counts) percent, the number of students
    up the y axis (whole numbers); the hovered bar says its interval and count. With `mean` and `sd` (> 0), the
    normal curve of that mean and spread is drawn over the bars, scaled to the students and the interval width
    (the expected count in an interval); the y axis makes room for its top, up to half again the tallest bar."""
    w, h, left, right, top, bottom = 560, 280, 40, 16, 16, 40
    bins, peak = len(counts), max(max(counts), 1)
    fit = mean is not None and sd is not None and sd > 0 and sum(counts) > 1
    scale = sum(counts) * (100 / bins) / (sd * math.sqrt(2 * math.pi)) if fit else 0.0   # the curve's top is `scale`
    if fit:
        peak = max(peak, min(math.ceil(scale), math.ceil(peak * 1.5)))
    step = 1 if peak <= 6 else 2 if peak <= 12 else 5 if peak <= 30 else 10
    top_tick = -(-peak // step) * step   # the y axis ends on a tick, above the tallest bar
    x = lambda v: left + (w - left - right) * v / 100
    y = lambda c: top + (h - top - bottom) * (1 - c / top_tick)
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" font-size="12" fill="currentColor">']
    for c in range(0, top_tick + 1, step):   # the grid, with its labels
        out.append(f'<line x1="{left}" x2="{w - right}" y1="{y(c):.1f}" y2="{y(c):.1f}" stroke="currentColor" opacity="0.15"/>')
        out.append(f'<text x="{left - 6}" y="{y(c) + 4:.1f}" text-anchor="end" opacity="0.7">{c}</text>')
    width = 100 / bins
    for k, c in enumerate(counts):
        lo, hi = k * width, (k + 1) * width
        label = f"{lo:g}–{hi:g}%" + ("" if k < bins - 1 else " (100 included)")
        if c:   # a gap of 2 px between bars
            out.append(f'<path d="{_bar(x(lo) + 1, y(c), x(hi) - x(lo) - 2, y(0) - y(c))}" fill="{GREEN}">'
                       f'<title>{label}: {c} student{"s" * (c != 1)}</title></path>')
        out.append(f'<rect x="{x(lo):.1f}" y="{top}" width="{x(hi) - x(lo):.1f}" height="{h - top - bottom}" fill="none" pointer-events="all">'
                   f'<title>{label}: {c} student{"s" * (c != 1)}</title></rect>')   # a wide hit target, empty bins too
    if fit:   # the normal curve, cut at the top of the plot
        pts = " ".join(f"{x(v):.1f},{y(scale * math.exp(-0.5 * ((v - mean) / sd) ** 2)):.1f}" for v in range(0, 101))
        out.append(f'<clipPath id="omr-hist-clip"><rect x="{left}" y="{top}" width="{w - left - right}" '
                   f'height="{h - top - bottom}"/></clipPath>'
                   f'<polyline points="{pts}" fill="none" stroke="#f57c00" stroke-width="2.5" stroke-dasharray="6 3" '
                   f'clip-path="url(#omr-hist-clip)" pointer-events="none"/>')
    for v in range(0, 101, max(int(width), 10)):   # the edges of the intervals, labelled every 10%
        out.append(f'<text x="{x(v):.1f}" y="{h - bottom + 16}" text-anchor="middle" opacity="0.7">{v}</text>')
    out.append(f'<line x1="{left}" x2="{w - right}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="currentColor" opacity="0.5"/>')
    out.append("</svg>")
    return "".join(out)


def grades_svg(counts: list[tuple[str, int]]) -> str:
    """The grade distribution: one bar per letter, in the order given (the dialog passes the worst first) in the
    colour of the grade column, the number of students up the y axis (whole numbers) and over each bar; the hovered bar says its
    count and share."""
    w, h, left, right, top, bottom = 560, 280, 40, 16, 22, 40
    total = sum(n for _, n in counts)
    peak = max([n for _, n in counts] + [1])
    step = 1 if peak <= 6 else 2 if peak <= 12 else 5 if peak <= 30 else 10
    top_tick = -(-peak // step) * step
    y = lambda c: top + (h - top - bottom) * (1 - c / top_tick)
    slot = (w - left - right) / max(len(counts), 1)
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" font-size="12" fill="currentColor">']
    for c in range(0, top_tick + 1, step):
        out.append(f'<line x1="{left}" x2="{w - right}" y1="{y(c):.1f}" y2="{y(c):.1f}" stroke="currentColor" opacity="0.15"/>')
        out.append(f'<text x="{left - 6}" y="{y(c) + 4:.1f}" text-anchor="end" opacity="0.7">{c}</text>')
    for k, (letter, n) in enumerate(counts):
        x0, width = left + k * slot, slot
        colour = LETTER_COLORS.get(letter.rstrip("+-"), GREEN)
        label = f"{letter}: {n} student{'s' * (n != 1)}" + (f" ({100 * n / total:.0f}%)" if total else "")
        if n:
            out.append(f'<path d="{_bar(x0 + 3, y(n), width - 6, y(0) - y(n))}" fill="{colour}"><title>{label}</title></path>')
            out.append(f'<text x="{x0 + width / 2:.1f}" y="{y(n) - 5:.1f}" text-anchor="middle" opacity="0.8">{n}</text>')
        out.append(f'<rect x="{x0:.1f}" y="{top}" width="{width:.1f}" height="{h - top - bottom}" fill="none" '
                   f'pointer-events="all"><title>{label}</title></rect>')   # a wide hit target, empty letters too
        out.append(f'<text x="{x0 + width / 2:.1f}" y="{h - bottom + 16}" text-anchor="middle" font-weight="bold" '
                   f'fill="{colour}">{escape(letter)}</text>')
    out.append(f'<line x1="{left}" x2="{w - right}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="currentColor" opacity="0.5"/>')
    out.append("</svg>")
    return "".join(out)


def trend_svg(names: list[str], mean: list[float | None], sd: list[float | None], n: list[int]) -> str:
    """The class trend: the mean score (%) of each exam as a line with dots, and the area of one standard
    deviation around it (cut at 0 and 100). An exam nobody has a score for is a gap in the line; one student is a dot
    with no spread."""
    w, h, left, right, top, bottom = 560, 300, 44, 16, 16, 64
    count = len(names)
    x = lambda k: left + (w - left - right) * (k + 0.5) / count
    y = lambda v: top + (h - top - bottom) * (1 - min(max(v, 0), 100) / 100)
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" font-size="12" fill="currentColor">']
    for v in range(0, 101, 20):
        out.append(f'<line x1="{left}" x2="{w - right}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="currentColor" opacity="0.15"/>')
        out.append(f'<text x="{left - 6}" y="{y(v) + 4:.1f}" text-anchor="end" opacity="0.7">{v}</text>')
    for k, name in enumerate(names):
        label = name if len(name) <= 14 else name[:13] + "…"
        out.append(f'<text x="{x(k):.1f}" y="{h - bottom + 16}" text-anchor="end" opacity="0.8" '
                   f'transform="rotate(-30 {x(k):.1f} {h - bottom + 16})"><title>{escape(name)}</title>{escape(label)}</text>')
    runs, run_ = [], []   # the consecutive exams that have a mean
    for k, m in enumerate(mean):
        if m is None:
            if run_:
                runs.append(run_)
            run_ = []
        else:
            run_.append(k)
    if run_:
        runs.append(run_)
    for run in runs:
        if len(run) > 1:   # the area: along the top (mean + sd), back along the bottom (mean - sd)
            top_edge = [f"{x(k):.1f},{y(mean[k] + sd[k]):.1f}" for k in run]
            low_edge = [f"{x(k):.1f},{y(mean[k] - sd[k]):.1f}" for k in reversed(run)]
            out.append(f'<polygon points="{" ".join(top_edge + low_edge)}" fill="{GREEN}" fill-opacity="0.18"/>')
            out.append(f'<polyline points="{" ".join(f"{x(k):.1f},{y(mean[k]):.1f}" for k in run)}" fill="none" '
                       f'stroke="{GREEN}" stroke-width="2"/>')
        else:   # an exam alone keeps its spread: a narrow band of the same faint area
            k = run[0]
            out.append(f'<rect x="{x(k) - 8:.1f}" y="{y(mean[k] + sd[k]):.1f}" width="16" '
                       f'height="{y(mean[k] - sd[k]) - y(mean[k] + sd[k]):.1f}" fill="{GREEN}" fill-opacity="0.18"/>')
    for k, m in enumerate(mean):
        if m is None:
            continue
        out.append(f'<circle cx="{x(k):.1f}" cy="{y(m):.1f}" r="5" fill="{GREEN}" stroke="Canvas" stroke-width="2">'
                   f'<title>{escape(names[k])}: mean {m:.1f}% ± {sd[k]:.1f} ({n[k]} student{"s" * (n[k] != 1)})</title></circle>')
    out.append("</svg>")
    return "".join(out)


def attendance_svg(points: list[tuple[str, float, float]]) -> str:
    """Final score against attendance as box plots: attendance along x in bins of 10%, the final scores of the
    students of a bin as a box (first to third quartile) with the median line and whiskers from the lowest to
    the highest score; a bin with one student is a dot. The hovered box says its bin, its students' number and
    the five values."""
    bins, step = 10, 10
    w, h, left, right, top, bottom = 400, 340, 40, 12, 14, 44
    cw = (w - left - right) / bins
    x = lambda v: left + v / step * cw
    y = lambda v: top + (h - top - bottom) * (1 - v / 100)
    groups: dict[int, list[float]] = {}
    for _, attendance, final in points:   # 100 belongs to the last bin
        groups.setdefault(min(int(attendance // step), bins - 1), []).append(final)
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" font-size="10" fill="currentColor">']
    for v in range(0, 101, 20):   # the grid and the labels of y
        out.append(f'<line x1="{left}" x2="{w - right}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="currentColor" opacity="0.15"/>')
        out.append(f'<text x="{left - 5}" y="{y(v) + 3.5:.1f}" text-anchor="end" opacity="0.7">{v}</text>')
    for v in range(0, 101, step):   # the bins' edges
        out.append(f'<text x="{x(v):.1f}" y="{h - bottom + 14}" text-anchor="middle" opacity="0.7">{v}</text>')
    for ix, finals in sorted(groups.items()):
        finals.sort()
        centre, half = x(ix * step + step / 2), cw * 0.3
        label = f"Attendance {ix * step}-{(ix + 1) * step}%: {len(finals)} student{'s' * (len(finals) != 1)}"
        if len(finals) == 1:
            out.append(f'<circle cx="{centre:.1f}" cy="{y(finals[0]):.1f}" r="4" fill="{GREEN}"><title>{label}, final '
                       f'{finals[0]:.1f}%</title></circle>')
            continue
        q1, median, q3 = statistics.quantiles(finals, n=4, method="inclusive")
        low, high = finals[0], finals[-1]
        out.append(f'<g><title>{label}. Final score: min {low:.1f}, Q1 {q1:.1f}, median {median:.1f}, Q3 {q3:.1f}, '
                   f'max {high:.1f}</title>'
                   f'<line x1="{centre:.1f}" x2="{centre:.1f}" y1="{y(high):.1f}" y2="{y(low):.1f}" stroke="{GREEN}" '
                   f'stroke-width="1.5"/>'
                   f'<line x1="{centre - half / 2:.1f}" x2="{centre + half / 2:.1f}" y1="{y(high):.1f}" y2="{y(high):.1f}" '
                   f'stroke="{GREEN}" stroke-width="1.5"/>'
                   f'<line x1="{centre - half / 2:.1f}" x2="{centre + half / 2:.1f}" y1="{y(low):.1f}" y2="{y(low):.1f}" '
                   f'stroke="{GREEN}" stroke-width="1.5"/>'
                   f'<rect x="{centre - half:.1f}" y="{y(q3):.1f}" width="{2 * half:.1f}" height="{max(y(q1) - y(q3), 1):.1f}" '
                   f'fill="{GREEN}" fill-opacity="0.35" stroke="{GREEN}" stroke-width="1.5"/>'
                   f'<line x1="{centre - half:.1f}" x2="{centre + half:.1f}" y1="{y(median):.1f}" y2="{y(median):.1f}" '
                   f'stroke="{GREEN}" stroke-width="2.5"/></g>')
    out.append(f'<text x="{(left + w - right) / 2:.1f}" y="{h - 6}" text-anchor="middle" font-size="12" opacity="0.8">'
               'Attendance (%)</text>')
    out.append(f'<text transform="translate(10 {(top + h - bottom) / 2:.1f}) rotate(-90)" text-anchor="middle" '
               'font-size="12" opacity="0.8">Final score (%)</text>')
    out.append("</svg>")
    return "".join(out)


EXAM_HEADS = ("", "Code", "Title", "Exam", "Term", "Date", "Weight", "")   # the first: the drag handle
EXAM_COLUMNS = "1.5rem 7rem minmax(8rem, 1fr) 9rem 7rem 6.5rem 7rem 5rem"   # the grid of each row of the list


def listed() -> list[tuple[Path, float]]:
    """The exams in the list: (working folder, weight in % of the final score)."""
    out = []
    for line in CTX.settings["aggregate_exams"].splitlines():
        weight, _, folder = line.partition("\t")
        try:
            out.append((Path(folder), float(weight)))
        except ValueError:
            pass
    return out


def folders() -> list[Path]:
    return [f for f, _ in listed()]


def grading_spec() -> dict:
    """The grading of the aggregate (grades.SPEC_KEYS): its own, else the default grading of Settings."""
    try:
        spec = json.loads(CTX.settings["aggregate_grading"])
        if spec.get("grade_method") in grades.METHODS:
            return {k: str(spec.get(k, grades.DEFAULT_SPEC[k])) for k in grades.SPEC_KEYS}
    except (ValueError, AttributeError):
        pass
    return {k: CTX.settings[k] for k in grades.SPEC_KEYS}


def overrides() -> dict[str, str]:
    """The letters chosen by hand over the computed ones: {student (`agg.key_text`): letter}."""
    out = {}
    for line in CTX.settings["aggregate_overrides"].splitlines():
        letter, _, key = line.partition("\t")
        if letter and key:
            out[key] = letter
    return out


def keep_overrides(chosen: dict[str, str]) -> None:
    remember("aggregate_overrides", "\n".join(f"{letter}\t{key}" for key, letter in chosen.items()))


def keep(exams: list[tuple[Path, float]]) -> None:
    remember("aggregate_exams", "\n".join(f"{w:g}\t{f}" for f, w in exams))


# The cells are text ("9.5", "N/A"), which Quasar sorts alphabetically ("9.5" after "50.0"): the score columns
# compare them as numbers, a missing score (N/A) below every number.
NUMERIC_SORT = ("(a, b) => { const x = parseFloat(a), y = parseFloat(b); "
                "if (isNaN(x) || isNaN(y)) return isNaN(x) && isNaN(y) ? 0 : (isNaN(x) ? -1 : 1); return x - y }")


def duration(seconds: float) -> str:
    """Active time as text: 45 s, 12 min, 1 h 05 min."""
    seconds = round(seconds)
    if seconds < 60:
        return f"{seconds} s"
    minutes = round(seconds / 60)
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d} min"


def one_decimal(score: str) -> str:
    """A score of the table as shown: rounded to 0.1 (N/A as it is). The exports keep two decimals."""
    try:
        return f"{float(score):.1f}"
    except ValueError:
        return score


def items() -> list[agg.Item]:
    """The weighted items that aren't exams, in the order added."""
    out = []
    for line in CTX.settings["aggregate_items"].splitlines():
        try:
            weight, default, name, charted, attendance, date = line.split("\t")
            out.append(agg.Item(name, float(weight), float(default), charted == "1", attendance == "1", date))
        except ValueError:
            pass
    return out


def keep_items(chosen: list[agg.Item]) -> None:
    remember("aggregate_items", "\n".join(
        f"{i.weight:g}\t{i.default:g}\t{i.name}\t{int(i.charted)}\t{int(i.attendance)}\t{i.date}" for i in chosen))


def order() -> list[str]:
    """The columns' order saved: `agg.source_of_exam` and `agg.source_of_item` texts."""
    return [line for line in CTX.settings["aggregate_order"].splitlines() if line]


def keep_order(sources: list[str]) -> None:
    remember("aggregate_order", "\n".join(sources))


def entries() -> list[str]:
    """The list's rows in order (the exams and the items that aren't attendance: that one is fixed at the end of
    the table and isn't in the list), as `agg.source_of_*` texts."""
    fixed = {agg.source_of_item(i.name) for i in items() if i.attendance}
    return [s for s in agg.arranged_sources(order(), [agg.source_of_exam(f) for f in folders()], items())
            if s not in fixed]


def values() -> dict[tuple[str, str], float]:
    """The scores typed for students in the items' columns: {(item name, student `agg.key_text`): percent}."""
    out = {}
    for line in CTX.settings["aggregate_values"].splitlines():
        name, key, score = (line.split("\t") + ["", ""])[:3]
        try:
            out[name, key] = float(score)
        except ValueError:
            pass
    return out


def keep_values(typed: dict[tuple[str, str], float]) -> None:
    remember("aggregate_values", "\n".join(f"{name}\t{key}\t{score:g}" for (name, key), score in typed.items()))


@ui.page("/aggregate")
def aggregate_page() -> None:
    theme.apply("aggregate")
    with theme.header("aggregate", "Aggregate results", "the scores of several exams in one table"):
        settings_button()
    result: dict = {"table": None}
    # the Override drop-down as in Results: no override grey, an override bold; as low as the text
    ui.add_css(".omr-clickable tbody tr { cursor: pointer; }")   # a click on a student: their plot
    ui.add_css(".omr-drop-before { box-shadow: 0 -3px 0 0 var(--q-primary); }"   # the line where a dragged exam lands
               ".omr-drop-after { box-shadow: 0 3px 0 0 var(--q-primary); }")
    ui.add_css(".omr-chart { height: 26vh; } .omr-chart svg { width: 100%; height: 100%; }")   # the summary charts: 2 x 2 without scrolling
    ui.add_css(".omr-item-input { width: 4.5rem; text-align: right; border: 1px solid #ddd; border-radius: 4px;"
               " padding: 0 4px; background: transparent; }"   # an item's score typed for a student
               ".omr-item-default { color: #9e9e9e; } .omr-item-edited { font-weight: bold; }")
    ui.add_css(""".omr-override-none .q-field__native { color: #9e9e9e; }
                  .omr-override-set .q-field__native { color: #000; font-weight: bold; }
                  .q-table .q-field__control, .q-table .q-field__marginal,
                  .q-table .q-field__native { min-height: 0; height: 22px; padding-top: 0; padding-bottom: 0; }""")

    async def update() -> None:
        """Build the table again from the listed exams (each one checked again: its grading may have changed)."""
        result["table"] = await run.io_bound(agg.aggregate, folders(), CTX.settings["aggregate_by_name"])
        exams.refresh()
        table.refresh()

    def arranged() -> agg.Aggregate | None:
        """The table with the items' columns, in the list's order; None while no exam is in it."""
        r = result["table"]
        if r is None or not r.exams:
            return None
        return agg.with_items(r, items(), values(), order())

    def weights(r: agg.Aggregate | None = None) -> list[float]:
        """The weights of the columns of the table (`arranged`), in its order."""
        r = r or arranged()
        weight = {agg.source_of_exam(f): w for f, w in listed()} | {agg.source_of_item(i.name): i.weight for i in items()}
        return [weight.get(s, 0.0) for s in r.sources]

    def shown() -> agg.Aggregate | None:
        """The table with the items' columns, its w.sum and grade columns; None while no exam is in it."""
        r = arranged()
        if r is None:
            return None
        return agg.with_grades(agg.weighted(r, weights(r)), grading_spec(), weights(r))

    def date_of(source: str) -> str:
        """The date of a row of the list ("" without one)."""
        kind, _, ref = source.partition(":")
        if kind == "exam":
            return agg.exam_details(Path(ref)).date
        return next((i.date for i in items() if i.name == ref), "")

    def put_by_date(source: str, date: str) -> None:
        """A row of the list added: before the first one with a later date, else last, the attendance item always
        after all of them."""
        current = [s for s in entries() if s != source]
        attendance = {agg.source_of_item(i.name) for i in items() if i.attendance}
        rest = [s for s in current if s not in attendance]
        at = agg.chronological_index(date, [date_of(s) for s in rest])
        keep_order(rest[:at] + [source] + rest[at:] + [s for s in current if s in attendance])

    async def add(value: str) -> None:
        folder = Path(value)
        if folder in folders():
            ui.notify("Already in the list")
            return
        why = await run.io_bound(agg.exam_problem, folder)
        if why:
            ui.notify(f"{folder.name}: {why}", type="negative", multi_line=True)
            return
        details = await run.io_bound(agg.exam_details, folder)
        keep(listed() + [(folder, agg.DEFAULT_WEIGHT)])
        await run.io_bound(put_by_date, agg.source_of_exam(folder), details.date)
        await update()

    async def add_all(chosen: list[str]) -> None:
        """The folders chosen in the picker, one after another (each checked, put in date order)."""
        for value in chosen:
            await add(value)

    async def move(i: int, j: int) -> None:
        """The row at place `i` of the list (an exam or an item) dragged to place `j`: the table's columns follow."""
        rows = entries()
        rows.insert(j, rows.pop(i))
        keep_order(rows)
        exams.refresh()
        table.refresh()

    async def remove(folder: Path) -> None:
        keep([(f, w) for f, w in listed() if f != folder])
        await update()

    async def switch(value: bool) -> None:
        remember("aggregate_by_name", value)
        await update()

    boxes: list = []   # the weight controls of the list

    def reweigh(folder: Path, value) -> None:
        """A weight changed: remembered, the w.sum column drawn again (the exams are not read again)."""
        keep([(f, float(value or 0) if f == folder else w) for f, w in listed()])
        check_total()
        table.refresh()

    def reweigh_item(name: str, value) -> None:
        keep_items([replace(i, weight=float(value or 0)) if i.name == name else i for i in items()])
        check_total()
        table.refresh()

    def redefault_item(name: str, value) -> None:
        """The default score of an item changed: the students without one typed of their own follow it."""
        score = min(max(float(value or 0), 0.0), 100.0)
        keep_items([replace(i, default=score) if i.name == name else i for i in items()])
        table.refresh()

    def chart_item(name: str, value: bool) -> None:
        """Show the item in the charts (the class trend, a student's scores) or not."""
        keep_items([replace(i, charted=bool(value)) if i.name == name else i for i in items()])

    def remove_item(name: str) -> None:
        keep_items([i for i in items() if i.name != name])
        keep_values({k: v for k, v in values().items() if k[0] != name})
        keep_order([s for s in order() if s != agg.source_of_item(name)])
        exams.refresh()
        table.refresh()

    def add_item_dialog(what: str = "grades", existing: agg.Item | None = None) -> None:
        """A weighted item: its name, the score every student starts with, its weight, and a button to import
        the scores of the students from a file (kept when Add is pressed). `what`: "attendance" (the name starts
        as Attendance) or "grades" (a graded item): the texts of the dialogs differ, nothing else. With `existing`,
        the dialog edits that item: its values are loaded and Save changes it (its typed scores follow a new name)."""
        imported: dict[str, float] = {}   # student key -> score read from a file

        def import_scores() -> None:
            r = result["table"]
            if r is None or not r.rows:
                ui.notify(f"Add an exam first: the {what} are matched with the students of the Scores table",
                          type="warning")
                return

            def done(found: agg.ValuesImport) -> None:
                imported.clear()
                imported.update(found.values)
                # Confirm adds the item at once (the dialog closes, no coming back to it); Cancel drops the import
                report_dialog(found, (name.value or "").strip() or "the item", confirm, imported.clear, what)

            pick_path("", lambda p: import_dialog(Path(p), [tuple(row[:3]) for row in r.rows], list(r.keys), done, what),
                      files=ROSTER_EXT)

        def confirm() -> None:
            label = (name.value or "").replace("\t", " ").strip()
            taken = {i.name for i in items() if existing is None or i.name != existing.name} | set(
                result["table"].exams if result["table"] else [])
            if not label:
                ui.notify("Give the item a name", type="warning")
            elif label in taken:
                ui.notify(f"{label}: there is already a column of that name", type="warning")
            else:
                score = min(max(float(default.value or 0), 0), 100)
                when = (date.value or "").strip() if date is not None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", date.value or "") else ""
                now = values()
                if existing is None:
                    keep_items(items() + [agg.Item(label, float(weight.value or 0), score, attendance=what == "attendance",
                                                   date=when)])
                    put_by_date(agg.source_of_item(label), when)   # among the exams by its date; the attendance item last
                else:
                    old = existing.name
                    changed = replace(existing, name=label, weight=float(weight.value or 0), default=score, date=when)
                    keep_items([changed if i.name == old else i for i in items()])
                    if label != old:   # the scores typed for students and the place in the list follow the new name
                        now = {((label if n == old else n), k): v for (n, k), v in now.items()}
                        keep_order([agg.source_of_item(label) if s == agg.source_of_item(old) else s for s in order()])
                    if when != existing.date:
                        put_by_date(agg.source_of_item(label), when)
                if imported:   # the scores read from a file: kept as scores typed for those students
                    now.update({(label, key): v for key, v in imported.items() if v != score})
                keep_values(now)
                dialog.close()
                exams.refresh()
                table.refresh()
        with ui.dialog() as dialog, ui.card().classes("w-[26rem] max-w-full"):
            ui.label(f"{'Edit' if existing else 'Add'} attendance" if what == "attendance"
                     else f"{'Edit' if existing else 'Add'} graded item").classes("text-lg font-bold")
            ui.label("A column of the table with a score for every student (participation, homework...): the default "
                     "one, which you can change for each student.").classes("text-sm text-grey-7")
            name = ui.input("Name", value=existing.name if existing else "Attendance" if what == "attendance" else "") \
                .props("outlined dense autofocus").classes("w-full").mark("aggregate-item-name")
            with ui.row().classes("w-full gap-3 no-wrap"):
                default = ui.number("Default score", value=existing.default if existing else 100, min=0, max=100, step=1,
                                    suffix="%", format="%g").props("outlined dense").classes("grow") \
                    .mark("aggregate-item-default")
                weight = ui.number("Weight", value=existing.weight if existing else agg.DEFAULT_WEIGHT, min=0, max=100,
                                   step=1, suffix="%", format="%g").props("outlined dense").classes("grow") \
                    .mark("aggregate-item-weight")
            date = None
            if what != "attendance":   # optional: it puts the item among the exams by date; attendance is fixed at the end
                date = ui.input("Date (optional)", value=existing.date if existing else "") \
                    .props("outlined dense clearable mask='####-##-##'") \
                    .classes("w-full").mark("aggregate-item-date")
                with date:
                    with date.add_slot("append"):
                        with ui.icon("event").classes("cursor-pointer"):
                            with ui.menu() as menu:
                                ui.date(mask="YYYY-MM-DD").bind_value(date).on_value_change(lambda: menu.close())
            ui.button(f"Import {what}", icon="upload_file", on_click=import_scores) \
                .props("outline").mark(f"aggregate-import-{what}") \
                .tooltip(f"Read the {what} of the students from a CSV or Excel file")
            with ui.row().classes("w-full justify-end"):   # on a line of their own, at the right
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Save" if existing else "Add", on_click=confirm).props("color=primary") \
                    .mark("aggregate-item-save" if existing else "aggregate-item-add")
        dialog.open()

    def edit_item(item: agg.Item) -> None:
        """The edit button of an item's row: its dialog, with the item's values loaded. Made at page level: the row
        is drawn again when the list refreshes, which would take a dialog made inside it away."""
        with ui.context.client.layout:
            add_item_dialog("attendance" if item.attendance else "grades", item)

    def check_total() -> None:
        """Weights adding up to more than 100%: the controls get a faint red background and a warning shows."""
        total = sum(w for _, w in listed()) + sum(i.weight for i in items())
        over = total > 100 + 1e-9
        for box in boxes:
            box.props(add="bg-color=red-1") if over else box.props(remove="bg-color")
        warning.set_text(f"The weights add up to {total:g}%, more than 100%" if over else "")
        warning.set_visibility(over)

    with ui.column().classes("w-full max-w-5xl mx-auto gap-4"):
        with theme.fold_card("Exams", "playlist_add", CTX.settings["aggregate_exams_open"],
                             lambda v: remember("aggregate_exams_open", v),
                             hint="Working folders of exams whose grading is complete: no flags, every student "
                                  "confirmed, no answer left to grade. Scores are read from each folder when the "
                                  "table is built."):
            async def reread() -> None:
                """The Update button: the exams' folders read again (a grade changed in Results, say)."""
                reload.props("loading")
                try:
                    await update()
                    ui.notify("Scores read again from the exams' folders")
                finally:
                    reload.props(remove="loading")

            with ui.row().classes("w-full items-center gap-4"):
                ui.button("Add exam", icon="add", on_click=lambda: pick_path(
                    str(folders()[-1].parent) if folders() else "",
                    lambda chosen: background_tasks.create(add_all(chosen)), multiple=True)).props("color=primary") \
                    .tooltip("Choose one or several working folders of graded exams")
                ui.button("Add attendance", icon="how_to_reg", on_click=lambda: add_item_dialog("attendance")) \
                    .props("outline").mark("aggregate-add-attendance") \
                    .tooltip("A weighted item for attendance, a column with a score for every student")
                ui.button("Add graded item", icon="playlist_add", on_click=lambda: add_item_dialog()).props("outline") \
                    .mark("aggregate-add-item") \
                    .tooltip("A weighted item that isn't an exam: a column with a score for every student")
                ui.space()   # Update at the right end of the row
                reload = ui.button("Update", icon="refresh", on_click=reread).props("outline") \
                    .mark("aggregate-update") \
                    .tooltip("Read the scores again from the exams' folders (their grading may have changed)")
            warning = ui.label().classes("text-sm font-bold text-negative")

            @ui.refreshable
            def exams() -> None:
                boxes.clear()

                def row_grid() -> ui.element:   # one grid per row, all with the same columns
                    return ui.element("div").classes("w-full items-center gap-x-3 omr-exam-row") \
                        .style(f"display: grid; grid-template-columns: {EXAM_COLUMNS}")

                def item_cells(item: agg.Item) -> None:
                    """The cells of an item's row, after its first cell (the grip, or nothing), in the columns of the
                    exams: the code (a sheet icon, or the attendance icon), the name as the title, the default score,
                    the charts switch, the date, the weight, remove."""
                    if item.attendance:   # the attendance item shows its icon instead of the code
                        ui.icon("how_to_reg", size="sm", color="grey-8").tooltip("Attendance")
                    else:   # a sheet of paper: a graded item that isn't an exam
                        ui.icon("description", size="sm", color="grey-8").tooltip("Graded item")
                    ui.label(item.name).classes("truncate").tooltip(item.name)   # in the Title column
                    score = ui.number(value=item.default, min=0, max=100, step=1, suffix="%", format="%g",
                                      label="Default score").props("dense outlined stack-label").classes("w-36") \
                        .mark("aggregate-item-score") \
                        .tooltip("The score of every student without one typed in the table")
                    score.on_value_change(lambda e, n=item.name: redefault_item(n, e.value))
                    ui.switch("In charts", value=item.charted,
                              on_change=lambda e, n=item.name: chart_item(n, e.value)) \
                        .props("dense").classes("text-sm").mark("aggregate-item-charts") \
                        .tooltip("Show this item in the charts: the class trend and a student's scores")
                    ui.label(item.date).classes("truncate")   # empty without a date
                    box = ui.number(value=item.weight, min=0, max=100, step=1, suffix="%", format="%g") \
                        .props("dense outlined").classes("w-28").mark("aggregate-weight") \
                        .tooltip("The item's weight in the final score (w.sum)")
                    box.on_value_change(lambda e, n=item.name: reweigh_item(n, e.value))
                    boxes.append(box)
                    with ui.row().classes("gap-0 no-wrap justify-end"):   # edit, left of remove
                        ui.button(icon="edit", on_click=lambda: edit_item(item)).props("flat dense round") \
                            .mark("aggregate-item-edit").tooltip("Edit the item")
                        ui.button(icon="close", on_click=lambda n=item.name: remove_item(n)).props("flat dense round") \
                            .tooltip("Take it off the list")

                rows = entries()   # the exams and the items in one list; the attendance item isn't in it
                if not rows:
                    ui.label("No exam yet.").classes("text-sm text-grey-7")
                else:
                    drag = {"from": None}   # the row being dragged

                    async def drop(j: int) -> None:
                        i, drag["from"] = drag["from"], None
                        if i is not None and i != j:
                            await move(i, j)

                    def handle(i: int) -> None:
                        """The grip of row `i`: drag it to put the row somewhere else."""
                        ui.icon("drag_indicator", color="grey-6").classes("cursor-grab") \
                            .props('draggable="true"').tooltip("Drag to reorder").mark("aggregate-drag") \
                            .on("dragstart", lambda i=i: drag.update({"from": i}),
                                js_handler=f"""(e) => {{ e.dataTransfer.setData('text/plain', '');
                                    e.dataTransfer.effectAllowed = 'move'; window.omrExamFrom = {i}; emit(); }}""") \
                            .on("dragend", js_handler="""() => { window.omrExamFrom = null;
                                document.querySelectorAll('.omr-drop-before, .omr-drop-after')
                                    .forEach(r => r.classList.remove('omr-drop-before', 'omr-drop-after')); }""")

                    def drop_target(row: ui.element, i: int) -> None:
                        # a line where it lands: above the row when moving up, below it when moving down
                        row.on("dragover", js_handler=f"""(e) => {{ if (window.omrExamFrom == null) return;
                                e.preventDefault(); if (window.omrExamFrom === {i}) return;
                                e.currentTarget.classList.add({i} < window.omrExamFrom ? 'omr-drop-before' : 'omr-drop-after'); }}""") \
                            .on("dragleave", js_handler="""(e) => { if (!e.currentTarget.contains(e.relatedTarget))
                                e.currentTarget.classList.remove('omr-drop-before', 'omr-drop-after'); }""") \
                            .on("drop", lambda i=i: drop(i),
                                js_handler="""(e) => { if (window.omrExamFrom == null) return; e.preventDefault();
                                    e.currentTarget.classList.remove('omr-drop-before', 'omr-drop-after'); emit(); }""")

                    with row_grid():
                        for head in EXAM_HEADS:
                            ui.label(head).classes("text-xs font-bold text-grey-7 uppercase")
                    by_name, weight_of = {it.name: it for it in items()}, dict(listed())
                    for i, source in enumerate(rows):
                        kind, _, ref = source.partition(":")
                        item = by_name.get(ref) if kind == "item" else None
                        with row_grid().classes("rounded").mark("aggregate-item-row" if item else "aggregate-row") as row:
                            handle(i)
                            if item is None:
                                f = Path(ref)
                                d = agg.exam_details(f)
                                code = f"{d.code}-{d.session}" if d.code and d.session else d.code   # CP1-2
                                ui.label(code or f.name).classes("font-bold truncate").tooltip(str(f))   # no header: the folder
                                kind_no = f"{d.kind} n.{d.number}" if d.kind and d.number else d.kind or (
                                    f"n.{d.number}" if d.number else "")   # Quiz n.2
                                for text in (d.title, kind_no, d.term, d.date):
                                    ui.label(text).classes("truncate").tooltip(text) if text else ui.label()
                                box = ui.number(value=weight_of.get(f, 0), min=0, max=100, step=1, suffix="%", format="%g") \
                                    .props("dense outlined").classes("w-28").mark("aggregate-weight") \
                                    .tooltip("The exam's weight in the final score (w.sum)")
                                box.on_value_change(lambda e, f=f: reweigh(f, e.value))
                                boxes.append(box)
                                with ui.row().classes("gap-0 no-wrap justify-end"):   # as the items': the X on the right
                                    ui.button(icon="close", on_click=lambda f=f: remove(f)).props("flat dense round") \
                                        .tooltip("Take it off the list")
                            else:
                                item_cells(item)
                        drop_target(row, i)
                fixed = [it for it in items() if it.attendance]   # attendance: fixed at the end, outside the list
                if fixed:
                    ui.separator().classes("my-1")
                    for item in fixed:
                        with row_grid().classes("rounded").mark("aggregate-item-row"):
                            ui.label()   # no grip: it can't be moved
                            item_cells(item)
                check_total()
            exams()

        def merge_switch() -> None:   # in the title row of the Scores card; a click on it doesn't fold the card
            ui.switch("Merge by name", value=CTX.settings["aggregate_by_name"], on_change=lambda e: switch(e.value)) \
                .props("dense").classes("pl-4").mark("aggregate-merge") \
                .on("click", js_handler="(e) => e.stopPropagation()") \
                .tooltip("On: the same student is the one with the same first and last name (accents, case, "
                         "spaces and hyphens ignored). Off: the one with the same identifier.")

        with theme.fold_card("Scores (%)", "table_chart", CTX.settings["aggregate_scores_open"],
                             lambda v: remember("aggregate_scores_open", v), extra=merge_switch):
            @ui.refreshable
            def table() -> None:
                r = shown()
                if r is None:
                    ui.label("Add at least one exam.").classes("text-sm text-grey-7")
                    return
                columns = [{"name": f"c{k}", "label": h.replace("_", " "), "field": f"c{k}", "align": "left",
                            "sortable": h != "grade"} | ({":sort": NUMERIC_SORT} if 3 <= k < len(r.head) - 1 else {})
                           for k, h in enumerate(r.head) if k != 2]   # no identifier column; the scores sort as numbers
                columns.append({"name": "override", "label": "override", "field": "override", "align": "left"})
                spec = grading_spec()
                chosen = overrides()
                choices = [{"label": "no", "value": ""}] + [{"label": n, "value": n} for n in grading_letters(spec)]
                known = {c["value"] for c in choices}
                rows = []
                typed = values()
                by_name = {i.name: i for i in items()}
                placed = [(3 + k, by_name[s.partition(":")[2]]) for k, s in enumerate(r.sources)
                          if s.startswith("item:")]   # the items' columns (the table's column, the item), wherever they are
                for row, key in zip(r.rows, r.keys):   # the letter chosen over the computed one; one the grading no longer has: kept, grey
                    letter = chosen.get(key, "")
                    rows.append({f"c{k}": one_decimal(v) if 3 <= k < len(row) - 1 else v for k, v in enumerate(row)} | {
                        "key": key, "override": letter, "stale": letter not in known,
                        "color": LETTER_COLORS.get(row[-1].rstrip("+-"), ""),
                        "choices": choices + ([{"label": letter, "value": letter}] if letter not in known else [])} | {
                        f"e{col}": (item.name, key) in typed for col, item in placed})   # typed for this student
                grid = ui.table(columns=columns, rows=rows, row_key="key", pagination=0).props("dense flat") \
                    .classes("w-full omr-clickable").mark("aggregate-table")
                last = f"c{len(r.head) - 1}"   # the grade, in the colours of Results
                grid.add_slot(f"body-cell-{last}", """<q-td :props="props" class="text-bold"
                    :style="{color: props.row.color}">{{ props.value }}</q-td>""")
                grid.add_slot("body-cell-override", """<q-td :props="props"
                    :title="props.row.stale ? 'Not a letter of the grading method: choose another one' : ''">
                    <q-select dense borderless options-dense emit-value map-options :options="props.row.choices"
                      :model-value="props.value" style="width: 3.5rem" @click.stop
                      :class="props.value && !props.row.stale ? 'omr-override-set' : 'omr-override-none'"
                      @update:model-value="v => $parent.$emit('override', {key: props.row.key, letter: v})"/></q-td>""")

                def override(e) -> None:
                    now = overrides()
                    if e.args["letter"]:
                        now[e.args["key"]] = e.args["letter"]
                    else:
                        now.pop(e.args["key"], None)
                    keep_overrides(now)

                grid.on("override", override)

                for i, (col, _) in enumerate(placed):   # an item's column: a number to type for each student
                    grid.add_slot(f"body-cell-c{col}", """<q-td :props="props">
                        <input type="number" min="0" max="100" step="0.5" :value="props.value" @click.stop
                          :class="'omr-item-input ' + (props.row.eEDITED ? 'omr-item-edited' : 'omr-item-default')"
                          @change="e => $parent.$emit('item_value', {key: props.row.key, index: INDEX, value: e.target.value})"/>
                        </q-td>""".replace("EDITED", str(col)).replace("INDEX", str(i)))

                def item_value(e) -> None:
                    """A score typed for a student in an item's column (the default one back: nothing kept)."""
                    item, key = placed[e.args["index"]][1], e.args["key"]
                    now = values()
                    try:
                        score = min(max(float(e.args["value"]), 0.0), 100.0)
                    except ValueError:
                        score = item.default
                    if score == item.default:
                        now.pop((item.name, key), None)
                    else:
                        now[item.name, key] = score
                    keep_values(now)
                    table.refresh()

                grid.on("item_value", item_value)

                def evolution(e) -> None:
                    """A click on a student: the plot of their scores in the exams."""
                    row = e.args[1]
                    if row["key"] not in r.keys:
                        return
                    scores = r.percents[r.keys.index(row["key"])]
                    shown_columns = agg.chart_columns(r.exams, items())   # the exams, and the items to show in charts
                    with ui.dialog() as dialog, ui.card().classes("w-[40rem] max-w-full"):
                        ui.label(f"{row['c0']} {row['c1']}".strip()).classes("text-lg font-bold")
                        ui.label("Score in each exam (%, unweighted)").classes("text-sm text-grey-7")
                        ui.html(evolution_svg([r.exams[k] for k in shown_columns], [scores[k] for k in shown_columns]),
                                sanitize=False).classes("w-full")
                        with ui.row().classes("w-full"):
                            ui.space()
                            ui.button("Close", on_click=dialog.close).props("flat")
                    dialog.open()

                grid.on("rowClick", evolution)   # args: the event, the row, its index
                for name in ("c0", "c1"):   # the identifier (c2) shown on hovering a name
                    grid.add_slot(f"body-cell-{name}", """<q-td :props="props">{{ props.value }}
                        <q-tooltip v-if="props.row.c2">{{ props.row.c2 }}</q-tooltip></q-td>""")
                def statistics_dialog() -> None:
                    """The charts of the class: the final scores and the trend over the exams."""
                    stats = agg.class_stats(r, weights())
                    with ui.dialog() as dialog, ui.card().classes("w-[64rem] max-h-[95vh] overflow-auto") \
                            .style("max-width: 95vw"):
                        ui.label("Summary charts").classes("text-lg font-bold")
                        with ui.element("div").classes("w-full grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-3"):   # a grid of 2 x 2
                            with ui.column().classes("min-w-0 gap-0"):
                                ui.label("Final weighted scores").classes("font-bold")
                                finals = stats.finals
                                if finals:
                                    mean, std = statistics.fmean(finals), statistics.stdev(finals) if len(finals) > 1 else 0.0
                                    ui.label(f"{len(finals)} student{'s' * (len(finals) != 1)} - mean {mean:.1f}% - std "
                                             f"{std:.1f}" + (" - dashed line: normal fit" if std > 0 else "")) \
                                        .classes("text-sm text-grey-7")
                                    ui.html(histogram_svg(agg.histogram(finals, 20), mean, std), sanitize=False) \
                                        .classes("w-full omr-chart")
                                else:
                                    ui.label("No student has a score yet.").classes("text-sm text-grey-7")
                            # the grades from the worst on the left to the best, as the scores of the histogram
                            counts = agg.grade_counts(r, overrides(), grading_letters(grading_spec()))[::-1]
                            with ui.column().classes("min-w-0 gap-0"):
                                ui.label("Grade distribution").classes("font-bold")
                                ui.label("Students per letter of the grade column (the letters chosen by hand count).") \
                                    .classes("text-sm text-grey-7")
                                ui.html(grades_svg(counts), sanitize=False).classes("w-full omr-chart")
                            points = agg.attendance_points(r, weights(), items())   # the item made by Add attendance
                            if points:
                                with ui.column().classes("min-w-0 gap-0"):
                                    ui.label("Final score vs attendance").classes("font-bold")
                                    ui.label(f"{len(points)} student{'s' * (len(points) != 1)}").classes("text-sm text-grey-7")
                                    ui.html(attendance_svg(points), sanitize=False).classes("w-full omr-chart")
                            with ui.column().classes("min-w-0 gap-0"):
                                ui.label("Class trend").classes("font-bold")
                                ui.label("Mean score in each exam. The area is one standard deviation around it.") \
                                    .classes("text-sm text-grey-7")
                                trend = agg.chart_columns(stats.exams, items())   # the final scores above count every item
                                ui.html(trend_svg([stats.exams[k] for k in trend], [stats.mean[k] for k in trend],
                                                  [stats.sd[k] for k in trend], [stats.n[k] for k in trend]),
                                        sanitize=False).classes("w-full omr-chart")
                        with ui.row().classes("w-full"):
                            ui.space()
                            ui.button("Close", on_click=dialog.close).props("flat")
                    dialog.open()

                async def insights_dialog() -> None:
                    """The best, the worst and the most zeroed question across the exams, and the grading time."""
                    n = ui.notification("Reading the exams...", spinner=True, timeout=None)
                    try:
                        found = agg.insights(await run.io_bound(lambda: [agg.exam_insights(f) for f in result["table"].folders]))
                    finally:
                        n.dismiss()

                    def question(title: str, q: agg.QuestionStat | None, detail: str, marker: str) -> None:
                        ui.label(title).classes("font-bold mt-2")
                        if q is None:
                            ui.label("None.").classes("text-sm text-grey-7")
                            return
                        with ui.column().classes("gap-0").mark(marker):
                            ui.label(f"{q.exam} - {q.label}" + (f" - {q.title}" if q.title else "")).classes("text-sm")
                            ui.label(detail).classes("text-sm text-grey-7")
                            if q.text:   # the beginning of the question, to recognise it
                                ui.label(q.text).classes("text-sm italic")

                    with ui.dialog() as dialog, ui.card().classes("w-[36rem] max-w-full max-h-[95vh] overflow-auto"):
                        ui.label("Insights").classes("text-lg font-bold")
                        ui.label("Over the questions of all the exams in the list; the scores are a percent of each question's "
                                 "weight.").classes("text-sm text-grey-7")
                        b, w, z = found.best, found.worst, found.most_zeros
                        question("Best answered question", b, b and f"{b.mean:.1f}% on average ({b.n} answers)" or "",
                                 "aggregate-insight-best")
                        question("Worst answered question", w,
                                 w and f"{w.mean_nonzero:.1f}% on average over the answers that got points ("
                                       f"{w.n - w.zeros} of {w.n}; the 0-point answers are left out)" or "",
                                 "aggregate-insight-worst")
                        question("Most 0-point answers", z,
                                 z and f"{z.zeros} of {z.n} answers got 0 points ({100 * z.zeros / z.n:.0f}%)" or "",
                                 "aggregate-insight-zeros")
                        ui.label("Grading time").classes("font-bold mt-2")
                        for e in found.exams:
                            ui.label(f"{e.name}: " + (duration(e.grading_seconds) if e.grading_seconds is not None
                                                      else "not recorded")).classes("text-sm")
                        total = found.grading_seconds
                        if total is None:
                            ui.label("Not recorded: turn on the grading statistics of an exam (Scan and read) before "
                                     "grading it.").classes("text-sm text-grey-7")
                        else:
                            ui.label(f"Total: {duration(total)}"
                                     + ("" if all(e.grading_seconds is not None for e in found.exams)
                                        else " (only the exams that recorded it)")).classes("text-sm font-bold") \
                                .mark("aggregate-insight-time")
                        with ui.row().classes("w-full"):
                            ui.space()
                            ui.button("Close", on_click=dialog.close).props("flat")
                    dialog.open()

                with ui.row().classes("items-center gap-4"):
                    ui.label(f"{len(r.rows)} students, {len(r.exams)} exam{'s' * (len(r.exams) > 1)}") \
                        .classes("text-sm text-grey-7")
                    ui.button("Show Charts", icon="bar_chart", on_click=statistics_dialog) \
                        .props("flat dense no-caps").mark("aggregate-statistics")
                    ui.button("Insights", icon="lightbulb", on_click=insights_dialog) \
                        .props("flat dense no-caps").mark("aggregate-insights")
                for p in r.problems:
                    theme.status("warning", p)
            table()

        with theme.fold_card("Grading scale", "grade", CTX.settings["aggregate_grading_open"],
                             lambda v: remember("aggregate_grading_open", v),
                             hint="The letter of the grade column, from the w.sum as a percent of the total "
                                  "weight: a scale or a curve, as in Results."):
            def on_grading(new: dict) -> None:
                remember("aggregate_grading", json.dumps(new))
                table.refresh()

            def use_default() -> None:
                remember("aggregate_grading", "")
                ui.navigate.reload()

            grading_editor(grading_spec(), on_grading)
            ui.button("Use the default grading", icon="restart_alt", on_click=use_default).props("flat dense") \
                .tooltip("The grading of Settings")

        with theme.card("Save", "save"):
            with ui.row().classes("items-center gap-2"):
                ui.label("Format").classes("text-sm")
                fmt = ui.toggle(settings.EXPORT_FORMATS, value=CTX.settings["export_format"],
                                on_change=lambda e: remember("export_format", e.value)).props("dense no-caps")
                ui.button("Save as...", icon="save", on_click=lambda: choose()).props("color=primary")

            def save(value: str) -> None:
                folder = Path(value)
                warnings: list[str] = []
                try:   # student data: not in the project folder, a warning in OneDrive
                    check_data_location(folder, "folder", False, warnings.append)
                except SystemExit as e:
                    ui.notify(str(e), type="negative", multi_line=True)
                    return
                for w in warnings:
                    ui.notify(w, type="warning", multi_line=True)
                path = folder / f"aggregate_scores.{fmt.value}"
                try:
                    agg.write_aggregate(agg.final_grades(shown(), overrides()), path)
                except (ValueError, OSError) as e:
                    ui.notify(f"Not saved: {e}", type="negative", multi_line=True)
                    return
                ui.notify(f"Saved {path.name}")
                open_path(path)

            def choose() -> None:
                if shown() is None:
                    ui.notify("Add an exam first", type="warning")
                    return
                pick_path(str(settings.exams_root(CTX.settings)), save)

    ui.timer(0.1, update, once=True)   # the remembered exams, read after the page shows
