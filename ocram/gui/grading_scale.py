"""The grading scale editor (letters and thresholds, the score curve and histogram) shown on Results, Export
and Settings; the edits stay in `PENDING` until they are exported."""

import colorsys
import html
from collections.abc import Callable
from dataclasses import field
from pathlib import Path
from statistics import NormalDist

from nicegui import ui
from nicegui.element import Element

from .. import grades, grading as g, snapshot
from ..examfolder import exam_folder_of
from ..export import EXPORT_KEYS
from ..store import Store
from .app import CTX


PENDING: dict = {}   # {"folder": Path, "config": dict}: grading edits not exported yet (in memory only)


def grading_config(folder: Path) -> dict:
    """The exam.toml the correction side reads: the snapshot's copy (grading only reads the snapshot and
    scans/), with the grading edits made since the last export."""
    if PENDING.get("folder") == folder:
        return PENDING["config"]
    return snapshot.exam_config(folder)


def exam_grading() -> tuple[dict, bool]:
    """The grading of the open exam (grades.SPEC_KEYS): its own (set in Results, kept with the Export), else
    the default of the user settings (Settings); and whether it is the exam's own."""
    return grades.exam_spec(grading_config(exam_folder_of(CTX.work)), CTX.settings)


def export_options(folder: Path) -> dict:
    """What the export is made with besides the store: the grading and the Export tab's choices
    (in the export fingerprint: changing them marks the export changed)."""
    return {**grades.exam_spec(grading_config(folder), CTX.settings)[0], **{k: CTX.settings[k] for k in EXPORT_KEYS}}


def save_exam_grading(spec: dict | None) -> None:
    """The exam's own grading; None: back to the default of Settings. With a snapshot it is kept in
    memory until an Export puts it in the snapshot's exam.toml (a grading never exported is not
    remembered)."""
    folder = exam_folder_of(CTX.work)
    values = {k: v for k, v in grading_config(folder).items() if k not in grades.SPEC_KEYS} | (spec or {})
    PENDING.clear()
    PENDING.update(folder=folder, config=values)


# the letter grades in the Sheets table, by the letter without its + or - (others: the text colour):
# F black, E dark red, D red, C yellow (dark enough to read on white), B yellowish green, A bright green
LETTER_COLORS = {"A": "#00c853", "B": "#8bc34a", "C": "#e6b800", "D": "#d32f2f", "E": "#6a1818", "F": "#000000"}


def sheet_letters(spec: dict, scores: dict) -> dict:
    """{copy: letter}: every sheet, by a scale or on a curve, from its score so far (the answers
    still to grade count 0)."""
    return grades.assign(spec, {c: s.graded_percent for c, s in scores.items()})


def grading_letters(spec: dict) -> list[str]:
    """The letters of a grading, the best first: the scale's, or the curve's then F."""
    if spec["grade_method"] == "distribution":
        return list(letter_ranks(spec))
    return [name for name, _ in grades.parse(spec["grade_scale"])]


def absent_letter(spec: dict) -> str:
    """The letter of an absent student's 0%: the scale's, or F on a curve (they are outside the curve)."""
    if spec["grade_method"] == "distribution":
        return grades.FAIL
    return grades.letter(0.0, grades.parse(spec["grade_scale"]))


def final_letters(store: Store, spec: dict, scores: dict) -> dict:
    """{copy: letter} as exported: the letter chosen in Results' Override column, else the computed one;
    `scores` are the graded sheets, the absent students' sheets are added (`absent_letter`)."""
    absent = {c: absent_letter(spec) for c in store.absent_copies()}
    overrides = {c: m for c, m in g.grade_overrides(store).items() if c in scores or c in absent}
    return sheet_letters(spec, scores) | absent | overrides


def pairs_editor(text: str, on_change: Callable[[str], None], shares: bool) -> None:
    """A grade scale (letter, lowest percentage) or a curve (letter, the percentile where it starts:
    the share of the students below it, as on the plot): one row per letter, best first;
    `on_change(text)` at each change. A curve is kept as shares (best first), so they always add up
    to 100%: each letter starts between the letters below and above it, the last one at 0."""
    if shares:
        pairs_in = grades.parse_pairs(text)
        # where each letter starts: the shares of the letters below it
        rows = [[name, round(sum(s for _, s in pairs_in[k + 1:]), 1)] for k, (name, _) in enumerate(pairs_in)]
    else:
        rows = [[name, n] for name, n in grades.parse(text)]
    numbers: list = []        # the boxes of a curve, to show a value kept within its limits
    syncing = {"on": False}   # a box set by the code: its on_change is not an edit

    def pairs() -> list[tuple[str, float]]:
        named = [(name.strip(), float(n or 0)) for name, n in rows if name and name.strip() and n is not None]
        if not shares:
            return named
        # back to shares: from where a letter starts to where the one above starts (100 for the first)
        return [(name, round((named[k - 1][1] if k else 100.0) - start, 1)) for k, (name, start) in enumerate(named)]

    def show(k: int) -> None:
        if k < len(numbers):
            syncing["on"] = True
            numbers[k].set_value(rows[k][1])
            syncing["on"] = False

    def changed() -> None:
        on_change(grades.format_pairs(pairs()) if shares else grades.format_scale(pairs()))

    def edit(k: int, field: int, value) -> None:
        if syncing["on"]:
            return
        if shares and field == 1:
            # between where the letter below starts and where the one above does; the last one at 0
            low = float(rows[k + 1][1] or 0) if k + 1 < len(rows) else 0.0
            high = float(rows[k - 1][1] or 0) if k else 100.0
            value = 0.0 if k == len(rows) - 1 else round(max(low, min(high, float(value or 0))), 1)
        rows[k][field] = value
        if shares and field == 1:
            show(k)   # the value kept, when it was outside its limits
        changed()

    def preset(name: str | None) -> None:
        if name:
            rows[:] = [[n, low] for n, low in grades.parse(grades.PRESETS[name])]
            table.refresh()

    def add() -> None:
        rows.append(["", 0])
        table.refresh()

    def remove(k: int) -> None:
        """A letter removed; on a curve the letter above takes its place (it starts where the removed
        one did), the last one starting at 0."""
        if shares and 0 < k:
            rows[k - 1][1] = rows[k][1]
        del rows[k]
        if shares and rows:
            rows[-1][1] = 0.0
        table.refresh()

    if not shares:
        ui.select(list(grades.PRESETS), label="Preset", on_change=lambda e: preset(e.value)) \
            .props("dense").classes("w-56")

    @ui.refreshable
    def table() -> None:
        numbers.clear()
        # a scale, shown by upper bounds: each letter below where the one above starts (the stored lowest
        # percentage of the letter above), the first with no bound; below the last: the last letter.
        # A curve: each letter from the percentile of the students where it starts, the last one at 0
        with ui.grid().classes("items-center gap-x-3 gap-y-0").style(
                "grid-template-columns: repeat(3, auto)"):
            for k, (name, n) in enumerate(rows):
                ui.input(value=name, on_change=lambda e, k=k: edit(k, 0, e.value)).props("dense").classes("w-16")
                if not shares:
                    if k == 0:   # the best letter: no upper bound (100%, and above with bonus points)
                        ui.element("div").classes("w-28")
                    else:
                        ui.number(value=rows[k - 1][1], min=0, step=1, prefix="below", suffix="%",
                                  on_change=lambda e, k=k: edit(k - 1, 1, e.value)).props("dense").classes("w-28") \
                            .tooltip(f"Where {rows[k - 1][0] or 'the letter above'} starts")
                    ui.button(icon="close", on_click=lambda k=k: remove(k)).props("flat dense round size=sm") \
                        .tooltip("Remove this grade")
                    continue
                box = ui.number(value=n, min=0, max=100, step=1, prefix="from", suffix="%",
                                on_change=lambda e, k=k: edit(k, 1, e.value)).props("dense").classes("w-28")
                if shares:
                    numbers.append(box)
                    box.tooltip("The percentile of the students where this letter starts")
                    if k == len(rows) - 1:   # the lowest letter (F only below its own threshold)
                        box.props("readonly").tooltip("The lowest letter starts at 0")
                ui.button(icon="close", on_click=lambda k=k: remove(k)).props("flat dense round size=sm") \
                    .tooltip("Remove this grade")
        ui.button("Add a grade", icon="add", on_click=add).props("flat dense")
        changed()

    table()


class DragPlot(Element, component="drag_plot.js"):
    """An SVG plot drawn in Python whose tagged lines are dragged in the browser (drag_plot.js);
    `on_moved(key, value)` when one is released."""

    def __init__(self, svg: str, on_moved: Callable[[str, float], None]) -> None:
        super().__init__()
        self._props["svg"] = svg
        self.on("moved", lambda e: on_moved(e.args["key"], float(e.args["value"])))

    def set_svg(self, svg: str) -> None:
        self._props["svg"] = svg
        self.update()


PLOT_W, PLOT_H = 420, 230              # the plots of a curve, in px
PLOT_VW, PLOT_VH = 170, 230            # the scale plot (vertical), in px


PLOT_INK, PLOT_MUTED, PLOT_BAR = "#37474f", "#90a4ae", "#1565c0"   # text and lines; the data (section blue)


def staggered(labels: list[tuple[float, str]], gap: float = 18) -> list[tuple[float, str, int]]:
    """Labels at x positions, each on the first row (0, 1, 2) where it doesn't touch the previous one."""
    last: dict[int, float] = {}
    out = []
    for x, text in sorted(labels):
        row = next((r for r in range(3) if x - last.get(r, -1e9) >= gap), 2)
        last[row] = x + 6 * max(0, len(text) - 2)
        out.append((x, text, row))
    return out


def grade_color(rank: float, lightness: float = 0.6) -> str:
    """From red (rank 0, the lowest letter) to green (1, the highest), as hex (every SVG reader knows it)."""
    r, g_, b = colorsys.hls_to_rgb(rank / 3, lightness, 0.65)   # hue 0 (red) to 1/3 (green)
    return f"#{round(r * 255):02x}{round(g_ * 255):02x}{round(b * 255):02x}"


def grading_svg(spec: dict, scores: dict | None, full: bool = False) -> str:
    """A grade scale as a vertical picture: a colour bar from 0 (bottom) to 100% (top), red (the lowest
    letter) to green, the letters beside it, the sheets' scores as ticks (every sheet, as its letter: the
    answers to grade count 0), its boundaries to drag up and down (the plot of a curve: to rebuild, TO_DO)."""
    percents = [s.graded_percent for s in scores.values()] if scores else []
    top = max([100.0] + [p for p in percents if p > 100])
    scale = grades.parse(spec["grade_scale"])
    # the axis starts 10% under the F threshold (where F begins: the lowest boundary); the full plot: at 0
    bottom = 0.0 if full or len(scale) < 2 else max(0.0, scale[-2][1] - 10)
    y_top, y_base = 22, PLOT_VH - 8        # the pixels of `top` and of `bottom`
    axis_x, bar_x0, bar_x1 = 38, 46, 76    # the axis, the colour bar

    def y(p: float) -> float:   # a score under the axis is drawn at its bottom
        return y_base - (y_base - y_top) * (max(p, bottom) - bottom) / (top - bottom)

    # the axis for the lines dragged in the browser (drag_plot.js): pixels of `bottom` and of `top`, vertical;
    # a height of 28.8rem (at least 16rem), as wide as its proportions give
    out = [f'<svg class="omr-plot" viewBox="0 0 {PLOT_VW} {PLOT_VH}" '
           f'style="display: block; height: 28.8rem; min-height: 16rem; width: auto" '
           f'font-family="sans-serif" font-size="11" data-vertical="1" data-y0="{y_base}" data-y1="{y_top}" '
           f'data-bottom="{bottom:g}" data-top="{top:g}">']

    def draggable(key: str, value: float, low: float, high: float, drawn: str) -> str:
        """`drawn` (a line) to drag up and down between `low` and `high`, with a wider invisible
        line to catch the pointer."""
        return (f'<g data-drag="{key}" data-value="{value:g}" data-min="{low:g}" data-max="{high:g}" '
                f'style="cursor: ns-resize">{drawn}<line x1="{bar_x0 - 4}" y1="{y(value):.1f}" x2="{bar_x1 + 4}" '
                f'y2="{y(value):.1f}" stroke="#000" stroke-opacity="0" stroke-width="12"/>'
                f'<title>drag to move</title></g>')
    for p in range(-(-int(bottom) // 10) * 10, int(top) + 1, 10):   # the axis, a tick every 10 %
        out.append(f'<line x1="{axis_x - 4}" y1="{y(p):.1f}" x2="{axis_x}" y2="{y(p):.1f}" stroke="{PLOT_MUTED}"/>'
                   f'<text x="{axis_x - 7}" y="{y(p) + 4:.1f}" text-anchor="end" fill="{PLOT_MUTED}">{p}</text>')
    out.append(f'<line x1="{axis_x}" y1="{y_top}" x2="{axis_x}" y2="{y_base}" stroke="{PLOT_MUTED}"/>'
               f'<text x="6" y="11" fill="{PLOT_MUTED}">score %</text>')
    labels, colors = [], {}   # the letters, and the colour of each one's band
    for k, (name, low) in enumerate(scale):
        high = top if k == 0 else scale[k - 1][1]
        low = max(0.0, min(low, top)) if k < len(scale) - 1 else 0.0
        if high <= low:
            continue
        # from red (the lowest letter) to green (the highest)
        colors[name] = grade_color(1 - k / max(1, len(scale) - 1))
        out.append(f'<rect x="{bar_x0}" y="{y(high):.1f}" width="{bar_x1 - bar_x0}" '
                   f'height="{max(0.0, y(low) - y(high)):.1f}" fill="{colors[name]}">'
                   f'<title>{html.escape(name)}: from {low:g}%</title></rect>')
        labels.append(((y(low) + y(high)) / 2, name))
    for ly, name, row in staggered(labels, 13):   # right of the bar, in more columns where they are close
        lx, tip = bar_x1 + 24 + 22 * row, bar_x1 + 2
        out.append(f'<text x="{lx}" y="{ly + 4:.1f}" fill="{colors[name]}" '
                   f'font-size="9.9" font-weight="bold">{html.escape(name)}</text>'
                   # a tiny arrow from the letter to the middle of its area
                   f'<line x1="{lx - 3}" y1="{ly:.1f}" x2="{tip + 4}" y2="{ly:.1f}" stroke="{colors[name]}"/>'
                   f'<polygon points="{tip},{ly:.1f} {tip + 5},{ly - 2.5:.1f} {tip + 5},{ly + 2.5:.1f}" '
                   f'fill="{colors[name]}"/>')
    # each boundary between two letters, to drag between its neighbours (the last letter starts at 0)
    for k, (name, low) in enumerate(scale[:-1]):
        if 0 < low < top:
            high = scale[k - 1][1] if k else top
            out.append(draggable(f"scale:{k}", low, max(scale[k + 1][1] + 0.1, bottom), high - 0.1,
                                 f'<line x1="{bar_x0 - 4}" y1="{y(low):.1f}" x2="{bar_x1 + 4}" y2="{y(low):.1f}" '
                                 f'stroke="{PLOT_INK}" stroke-width="1.5"/>'))
    for p in percents:   # each sheet, beside the bar
        out.append(f'<line x1="{bar_x1 + 4}" y1="{y(p):.1f}" x2="{bar_x1 + 14}" y2="{y(p):.1f}" stroke="{PLOT_INK}"/>')
    out.append("</svg>")
    return "".join(out)


CURVE_H, HIST_H = 150, 190   # the two plots of a curve, in px (PLOT_W wide), scaled to their place


def letter_ranks(spec: dict) -> dict[str, float]:
    """Each letter of a curve, best first then F, from 1 (green) to 0 (red)."""
    order = [name for name, _ in grades.parse_pairs(spec["grade_shares"])] + [grades.FAIL]
    return {name: 1 - k / max(1, len(order) - 1) for k, name in enumerate(order)}


def svg_open(height: int) -> str:
    """An SVG as wide as its place, keeping its proportions."""
    return (f'<svg class="omr-plot" width="100%" viewBox="0 0 {PLOT_W} {height}" style="display: block" '
            f'font-family="sans-serif" font-size="11">')


def curve_svg(spec: dict) -> str:
    """A curve's shares as a picture (not the class's scores): a Gaussian, the area under it split
    into the letters' shares, worst on the left, red to green, the cumulative percentile under each
    boundary. Each boundary is dragged (drag_plot.js, its axis in standard deviations from -3 to 3,
    the value given the cumulative percentile there) between the boundaries next to it."""
    shares = grades.parse_pairs(spec["grade_shares"])
    ranks = letter_ranks(spec)
    left, right, base, top_y = 10, PLOT_W - 10, CURVE_H - 34, 14
    z_max = 3.0
    normal = NormalDist()
    peak = normal.pdf(0)

    def x(z: float) -> float:
        return left + (right - left) * (z + z_max) / (2 * z_max)

    def y(z: float) -> float:
        return base - (base - top_y) * normal.pdf(z) / peak

    def z_at(cumulative: float) -> float:   # the z of a cumulative share (%), within the plot
        return max(-z_max, min(z_max, normal.inv_cdf(min(max(cumulative / 100, 1e-6), 1 - 1e-6))))

    out = [svg_open(CURVE_H).replace(
        "<svg ", f'<svg data-x0="{left}" data-x1="{right}" data-top="{2 * z_max:g}" data-normal="1" ', 1)]
    labels, ticks = [], []
    total = sum(s for _, s in shares) or 100
    cumulative = 0.0
    for k in range(len(shares) - 1, -1, -1):   # worst first, from the left
        name, share = shares[k]
        z0, z1 = z_at(cumulative * 100 / total), z_at((cumulative + share) * 100 / total)
        cumulative += share
        if z1 > z0:
            steps = [z0 + (z1 - z0) * i / 40 for i in range(41)]
            points = " ".join(f"{x(z):.1f},{y(z):.1f}" for z in steps)
            out.append(f'<polygon points="{x(z0):.1f},{base} {points} {x(z1):.1f},{base}" '
                       f'fill="{grade_color(ranks.get(name, 0), 0.62)}">'
                       f'<title>{html.escape(name)}: {share:g}% of the students</title></polygon>')
            centre = x((z0 + z1) / 2)
            if len(shares) > 1 and k == len(shares) - 1:   # the leftmost letter (a wide tail): near its line
                centre = max(centre, x(z1) - 12)
            elif len(shares) > 1 and k == 0:               # the rightmost letter (a wide tail): near its line
                centre = min(centre, x(z0) + 12)
            labels.append((centre, name))
        if k > 0:   # the boundary with the letter above: between the boundaries next to it
            low = z_at((cumulative - share) * 100 / total) + z_max
            high = z_at((cumulative + shares[k - 1][1]) * 100 / total) + z_max
            ticks.append((z1, cumulative * 100 / total, k, low, high))
    for z, _, k, low, high in ticks:   # each boundary, dragged (its cumulative percentile below)
        out.append(f'<g data-drag="share:{k}" data-value="{z + z_max:.4f}" data-min="{low:.4f}" '
                   f'data-max="{high:.4f}" style="cursor: ew-resize">'
                   f'<line x1="{x(z):.1f}" y1="{y(z):.1f}" x2="{x(z):.1f}" y2="{base + 3}" stroke="#000"/>'
                   f'<line x1="{x(z):.1f}" y1="{top_y}" x2="{x(z):.1f}" y2="{base + 3}" stroke="#000" '
                   f'stroke-opacity="0" stroke-width="12"/><title>drag to move</title></g>')
    for tx, text, row in staggered([(x(t[0]), f"{t[1]:g}%") for t in ticks], gap=26):
        out.append(f'<text x="{tx:.1f}" y="{base + 14 + 11 * row}" text-anchor="middle" fill="{PLOT_MUTED}" '
                   f'font-size="9">{text}</text>')
    points = " ".join(f"{x(z_max * (i / 50 - 1)):.1f},{y(z_max * (i / 50 - 1)):.1f}" for i in range(101))
    out.append(f'<polyline points="{points}" fill="none" stroke="#000" stroke-width="2"/>'
               f'<line x1="{left}" y1="{base}" x2="{right}" y2="{base}" stroke="#000"/>')
    for lx, name, row in staggered(labels):   # above the curve where they are close
        out.append(f'<text class="omr-letter" x="{lx:.1f}" y="{base - 6 - 12 * row}" text-anchor="middle" '
                   f'fill="{PLOT_INK}" font-weight="bold">{html.escape(name)}</text>')
    out.append("</svg>")
    return "".join(out)


def histogram_svg(spec: dict, scores: dict | None) -> str:
    """The class's scores on a curve (fully graded sheets): bars of 5%, each stacked by letter in the
    letter's colour, the Gaussian of the same mean and standard deviation, the hard thresholds."""
    percents = {c: s.percent for c, s in scores.items() if not s.to_grade} if scores else {}
    letters = sheet_letters(spec, scores) if scores else {}
    ranks = letter_ranks(spec)
    top = max([100.0] + list(percents.values()))
    left, right, base, top_y = 28, PLOT_W - 10, HIST_H - 28, 16
    width = 5

    def x(p: float) -> float:
        return left + (right - left) * p / top

    out = [svg_open(HIST_H)]
    for p in range(0, int(top) + 1, 10):   # the axis: 0 to 100 %
        out.append(f'<line x1="{x(p):.1f}" y1="{base}" x2="{x(p):.1f}" y2="{base + 4}" stroke="{PLOT_MUTED}"/>'
                   f'<text x="{x(p):.1f}" y="{base + 16}" text-anchor="middle" fill="{PLOT_MUTED}">{p}</text>')
    out.append(f'<text x="{right}" y="{base + 27}" text-anchor="end" fill="{PLOT_MUTED}">score %</text>')
    if not percents:
        note = "no sheet fully graded yet" if scores is not None else "each exam's scores show in its Results"
        out.append(f'<line x1="{left}" y1="{base}" x2="{right}" y2="{base}" stroke="#000"/>'
                   f'<text x="{(left + right) / 2}" y="{base / 2}" text-anchor="middle" fill="{PLOT_MUTED}">'
                   f'{note}</text></svg>')
        return "".join(out)
    bins: dict[int, list[str]] = {}
    for c, p in percents.items():
        bins.setdefault(min(int(p // width), int(top // width) - 1), []).append(letters.get(c, ""))
    n = len(percents)
    values = list(percents.values())
    fit = NormalDist.from_samples(values) if n > 1 and len(set(values)) > 1 else None
    peak = max([len(v) for v in bins.values()] + ([n * width * fit.pdf(fit.mean)] if fit else []))

    def y(count: float) -> float:
        return base - (base - top_y) * count / peak

    for k, names in sorted(bins.items()):
        level = 0
        # stacked, the worst letter at the bottom
        for name in sorted(set(names), key=lambda m: ranks.get(m, 0)):
            count = names.count(name)
            out.append(f'<rect x="{x(k * width) + 1:.1f}" y="{y(level + count):.1f}" '
                       f'width="{x(width) - x(0) - 2:.1f}" height="{y(level) - y(level + count):.1f}" '
                       f'fill="{grade_color(ranks.get(name, 0), 0.62)}" stroke="#fff" stroke-width="1">'
                       f'<title>{k * width}–{k * width + width}%: {count} {html.escape(name or "?")}</title></rect>')
            if name and y(level) - y(level + count) >= 12:   # the letter at the bottom of its part, if it fits
                out.append(f'<text class="omr-letter" x="{x(k * width + width / 2):.1f}" y="{y(level) - 3:.1f}" '
                           f'text-anchor="middle" fill="{PLOT_INK}" font-size="10" pointer-events="none">{html.escape(name)}</text>')
            level += count
    if fit:   # the Gaussian of the same mean and standard deviation, scaled to the counts
        points = " ".join(f"{x(top * i / 100):.1f},{y(n * width * fit.pdf(top * i / 100)):.1f}" for i in range(101))
        out.append(f'<polyline points="{points}" fill="none" stroke="#000" stroke-width="2">'
                   f'<title>Gaussian fit: mean {fit.mean:.1f}%, standard deviation {fit.stdev:.1f}</title></polyline>')
    out.append(f'<line x1="{left}" y1="{base}" x2="{right}" y2="{base}" stroke="#000"/>')
    for p, label in ((grades.number(spec["grade_f_below"], 0), "F below"),
                     (grades.number(spec["grade_a_from"], 101), "A from")):
        if 0 <= p <= top:
            out.append(f'<line x1="{x(p):.1f}" y1="{base}" x2="{x(p):.1f}" y2="{top_y - 2}" stroke="#000" '
                       f'stroke-dasharray="4 3"/><text x="{x(p):.1f}" y="{top_y - 5}" text-anchor="middle" '
                       f'fill="{PLOT_INK}" font-size="10">{label} {p:g}</text>')
    out.append("</svg>")
    return "".join(out)


def grading_editor(spec: dict, on_change: Callable[[dict], None], scores: dict | None = None) -> None:
    """The grading method, exclusive: a scale (fixed thresholds) or the distribution (hard thresholds
    for A and F, then shares of the other students); `on_change(spec)` at each change. Given the
    sheets' `scores`, the plots show them (a scale: its colour bar; a curve: its shares on a Gaussian,
    then the histogram of the scores)."""
    spec = dict(spec)
    drawn: dict = {}   # the plot beside the settings, drawn again at each change
    full_plot = {"on": False}   # the scale plot's axis from 0% (not kept: the plot opens zoomed again)

    def full_changed(on: bool) -> None:
        full_plot["on"] = on
        if "plot" in drawn:
            drawn["plot"].set_svg(grading_svg(spec, scores, on))

    def set_value(key: str, value) -> None:
        spec[key] = value
        on_change(dict(spec))
        if "plot" in drawn:
            drawn["plot"].set_svg(grading_svg(spec, scores, full_plot["on"]))
        if "curve" in drawn:
            drawn["curve"].set_svg(curve_svg(spec))
            if "histogram" in drawn:
                drawn["histogram"].set_content(histogram_svg(spec, scores))

    @ui.refreshable
    def body() -> None:
        """The method's explanation, then its settings on the left and the plot taking the rest of the
        width (a scale: its colour bar, its boundaries to drag; a curve: two plots, not interactive)."""
        scale = spec["grade_method"] == "scale"
        drawn.clear()
        if not scale:   # a scale needs no explanation
            ui.label("Grade based on the exam result fixing the grades distribution.") \
                .classes("text-sm text-grey-7")
        with ui.row().classes("w-full items-start gap-8 no-wrap"):
            with ui.column().classes("gap-2 shrink-0"):
                if scale:
                    pairs_editor(spec["grade_scale"], lambda text: set_value("grade_scale", text), False)
                else:
                    ui.label("Rigid thresholds (outliers):").classes("text-sm text-grey-7")
                    with ui.row().classes("items-center gap-4"):
                        ui.number("A from", value=grades.number(spec["grade_a_from"], 95), min=0, step=1,
                                  suffix="%", on_change=lambda e: e.value is not None
                                  and set_value("grade_a_from", f"{e.value:g}")).props("dense").classes("w-28")
                        ui.number("F below", value=grades.number(spec["grade_f_below"], 50), min=0, step=1,
                                  suffix="%", on_change=lambda e: e.value is not None
                                  and set_value("grade_f_below", f"{e.value:g}")).props("dense").classes("w-28")
                    ui.label("Distribution shares:").classes("text-sm text-grey-7")
                    pairs_editor(spec["grade_shares"], lambda text: set_value("grade_shares", text), True)
            if scale:
                with ui.column().classes("shrink-0 gap-1"):
                    drawn["plot"] = DragPlot(grading_svg(spec, scores, full_plot["on"]), moved)
                    ui.switch("Full plot", value=full_plot["on"], on_change=lambda e: full_changed(e.value)) \
                        .props("dense").mark("full-plot") \
                        .tooltip("The axis from 0%; off: from 10% under the F threshold")
            else:
                with ui.column().classes("grow min-w-0 gap-1"):
                    ui.label("The shares on a Gaussian").classes("text-xs text-grey-7")
                    drawn["curve"] = DragPlot(curve_svg(spec), moved).classes("w-full")
                    if scores is not None:   # no sheets (the user settings): the histogram has nothing to show
                        ui.label("The scores of the sheets fully graded, by letter, and their Gaussian fit") \
                            .classes("text-xs text-grey-7 mt-2")
                        drawn["histogram"] = ui.html(histogram_svg(spec, scores), sanitize=False).classes("w-full")

    def moved(key: str, value: float) -> None:
        """A boundary dragged on a plot and released: of the scale (its letter's lowest percentage), or
        of the curve (the cumulative percentile up to its letter: the share of that letter and of the
        letter above change, the total stays 100%); the settings shown again."""
        if key.startswith("scale:"):
            scale = grades.parse(spec["grade_scale"])
            k = int(key.split(":")[1])
            scale[k] = (scale[k][0], value)
            set_value("grade_scale", grades.format_scale(scale))
        elif key.startswith("share:"):
            shares = grades.parse_pairs(spec["grade_shares"])
            k = int(key.split(":")[1])
            if 0 < k < len(shares):
                below = sum(s for _, s in shares[k:])   # the cumulative percentile at the boundary now
                delta = max(-shares[k][1], min(shares[k - 1][1], value - below))
                shares[k] = (shares[k][0], round(shares[k][1] + delta, 1))
                shares[k - 1] = (shares[k - 1][0], round(shares[k - 1][1] - delta, 1))
                set_value("grade_shares", grades.format_pairs(shares))
        # drawn again once this event is over (the plot that sent it is replaced)
        ui.timer(0.05, body.refresh, once=True)

    ui.toggle(grades.METHODS, value=spec["grade_method"],
              on_change=lambda e: (set_value("grade_method", e.value), body.refresh()))
    body()
