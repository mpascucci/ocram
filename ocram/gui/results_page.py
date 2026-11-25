"""Results page (/results): the sheets' scores, the score distribution and the per-question averages."""

import html
import statistics
from statistics import NormalDist

from nicegui import ui

from .. import grades, grading as g, stats
from . import settings, theme
from .app import blocked_card, CTX, db, header, need_work
from .grading_scale import (
    absent_letter, exam_grading, grading_editor, grading_letters, LETTER_COLORS, PLOT_BAR, PLOT_MUTED, save_exam_grading,
    sheet_letters
)
from .page_helpers import remember


# the bubbles of Skewness and Kurtosis (Score distribution): title, what it says, (value, reading), rule of thumb
SHAPE_HELP = {
    "Skewness": ("Skewness: is the distribution lopsided?", "0 for a perfect Gaussian.", (
        ("0", "symmetric around the mean."),
        ("negative", "a long tail on the low side: most students score high, a few very low (an easy exam). "
                     "The mean sits below the median."),
        ("positive", "a long tail on the high side: most score low, a few very high (a hard exam). The mean sits "
                     "above the median.")),
        "Rule of thumb: |skewness| < 0.5 is roughly symmetric; above 1 is strongly lopsided."),
    "Kurtosis": ("Excess kurtosis: tails and peak, compared with a Gaussian", "0 for a perfect Gaussian.", (
        ("0", "Gaussian."),
        ("positive", "a sharp peak with heavy tails: most students very close to the mean, plus a few outliers "
                     "far away."),
        ("negative", "flatter, with thin tails: scores spread evenly over a range, or two groups (bimodal, e.g. "
                     "those who studied and those who didn't).")),
        "Rule of thumb: within about ±1 is close to a Gaussian. A strong skew or a negative kurtosis (a bimodal "
        "class) means a Gaussian curve doesn't describe the class well, a hint against grading on a curve."),
    "Q-Q r": ("Q-Q correlation: how Gaussian are the scores?", "The sorted scores against where a Gaussian would "
              "put them (the same position in the class): their correlation.", (
        ("1", "exactly Gaussian: the points of a Q-Q plot on a straight line."),
        ("< 0.96", "a clear departure for a class of about 30 (tails, skew, two groups); skewness and kurtosis "
                   "say which.")),
        "Few scores give a rough value: with under 10 sheets, read it with care."),
    "Q-Q plot": ("Q-Q plot: the scores against a Gaussian", "Each dot is a sheet. Y: its score. X: the score a "
                 "Gaussian of the exam's mean and standard deviation puts at the same position in the exam.", (
        ("on the line", "Gaussian."),
        ("low end below", "a long tail of low scores: a few students far behind (negative skew)."),
        ("S shape", "tails heavier or thinner than a Gaussian's (kurtosis)."),
        ("a step", "two groups (bimodal).")),
        "Q-Q r sums it up in one number."),
}


def shape_bubble(title: str, intro: str, rows: tuple, rule: str) -> None:
    """An (i) whose click opens a bubble explaining a statistic of the distribution's shape."""
    button = ui.button(icon="info_outline").props("flat dense round size=xs color=grey-7").tooltip("What it means (click)")
    with button, ui.menu().props("anchor='bottom left' self='top left'"), \
            ui.column().classes("gap-2 p-3 text-sm max-w-sm"):
        ui.label(title).classes("font-medium")
        ui.label(intro).classes("text-grey-8")
        with ui.grid(columns="auto 1fr").classes("gap-x-3 gap-y-1 items-baseline"):
            for key, text in rows:
                ui.label(key).classes("font-mono text-xs whitespace-nowrap bg-grey-2 px-1 rounded")
                ui.label(text).classes("text-grey-8")
        ui.label(rule).classes("text-grey-8")


def qq_svg(ordered: list[float], expected: list[float], mean: float, std: float) -> str:
    """The Q-Q plot: each sorted score (y) against where a Gaussian of the same mean and standard deviation
    puts it (x), and the line where they are equal; points on it: Gaussian."""
    gauss = [mean + std * z for z in expected]
    low, high = min(ordered + gauss), max(ordered + gauss)
    pad = (high - low) * 0.05 or 1
    low, high = low - pad, high + pad
    width = height = 180   # px of the viewBox: square, the two axes on one scale
    left, bottom = 30, 24   # room for the axes

    def x(v: float) -> float:
        return left + (width - left - 6) * (v - low) / (high - low)

    def y(v: float) -> float:
        return height - bottom - (height - bottom - 6) * (v - low) / (high - low)

    out = [f'<svg class="omr-plot" width="100%" viewBox="0 0 {width} {height}" style="display: block" font-family="sans-serif" '
           f'font-size="9"><line x1="{x(low):.1f}" y1="{y(low):.1f}" x2="{x(high):.1f}" y2="{y(high):.1f}" '
           f'stroke="{PLOT_MUTED}" stroke-dasharray="4 3"/>',
           f'<line x1="{left}" y1="{height - bottom}" x2="{width - 6}" y2="{height - bottom}" stroke="{PLOT_MUTED}"/>'
           f'<line x1="{left}" y1="6" x2="{left}" y2="{height - bottom}" stroke="{PLOT_MUTED}"/>']
    for v in (low + pad, high - pad):   # the lowest and highest values on each axis
        out.append(f'<text x="{x(v):.1f}" y="{height - bottom + 10}" text-anchor="middle" fill="{PLOT_MUTED}">{v:.0f}</text>'
                   f'<text x="{left - 3}" y="{y(v) + 3:.1f}" text-anchor="end" fill="{PLOT_MUTED}">{v:.0f}</text>')
    out.append(f'<text x="{(left + width) / 2:.0f}" y="{height - 2}" text-anchor="middle" fill="{PLOT_MUTED}">'
               f'Gaussian %</text><text x="8" y="{(height - bottom) / 2:.0f}" text-anchor="middle" fill="{PLOT_MUTED}" '
               f'transform="rotate(-90 8 {(height - bottom) / 2:.0f})">score %</text>')
    for g, v in zip(gauss, ordered):
        out.append(f'<circle cx="{x(g):.1f}" cy="{y(v):.1f}" r="2.5" fill="{PLOT_BAR}">'
                   f'<title>{v:.1f}% (a Gaussian: {g:.1f}%)</title></circle>')
    out.append("</svg>")
    return "".join(out)


def question_averages(averages: list[tuple[str, float, float, int, str, str, str]]) -> None:
    """Score distribution, a row of its own (folds): how well the class did on each question, its average
    score as a % of its weight, one horizontal bar per question in exam order, its value at its end, then
    its title (blue) and the start of its text (grey; the part's letter, "(a)", blue)."""
    if not averages:
        return
    with ui.expansion(value=CTX.settings["averages_open"],
                      on_value_change=lambda e: remember("averages_open", e.value)).classes("w-full mt-2") \
            .props("dense switch-toggle-side header-class='px-0'") as fold:
        with fold.add_slot("header"):
            ui.label("Average score per question").classes("font-medium")
        with ui.grid().classes("w-full items-center gap-x-2 gap-y-1").style("grid-template-columns: auto minmax(0, 1fr)"):
            for label, avg, std, n, title, text, letter in averages:
                ui.label(label).classes("text-xs text-grey-7 text-right font-mono whitespace-nowrap")
                with ui.row().classes("items-center gap-2 no-wrap min-w-0"):
                    # 0 to 100% over 45% of the row, the value right after the bar's end
                    ui.element("div").classes("h-3 bg-primary shrink-0").style(
                        f"width: {0.45 * min(avg, 100):.1f}%; border-radius: 0 4px 4px 0") \
                        .tooltip(f"{label}: {avg:.1f}% on average, standard deviation {std:.1f} "
                                 f"({n} answer{'s' * (n > 1)} graded)")
                    ui.label(f"{avg:.0f}%").classes("text-xs font-bold shrink-0")
                    with ui.element("div").classes("text-xs truncate min-w-0") \
                            .tooltip(" — ".join(t for t in (title, text) if t)):   # cut to the room left
                        if title:
                            ui.html(html.escape(title), sanitize=False).classes("inline text-primary")
                        if text:
                            before, mark, after = text.partition(letter) if letter else (text, "", "")
                            ui.html(("&ensp;" if title else "") + html.escape(before)
                                    + (f'<span class="text-primary">{html.escape(mark)}</span>' if mark else "")
                                    + html.escape(after), sanitize=False).classes("inline text-grey-7")   # cut to the room left


def distribution(percents: list[float], n_sheets: int, averages: list | None = None) -> None:
    """Results: mean, median, standard deviation, min, max and a histogram of the final scores (bands of 10%, the best
    first, one above 100% if bonus points put someone there), of the sheets fully graded."""
    with ui.card().classes("w-full"), \
            ui.expansion(value=CTX.settings["distribution_open"],
                         on_value_change=lambda e: remember("distribution_open", e.value)).classes("w-full") \
            .props("dense switch-toggle-side header-class='px-0'") as fold:
        with fold.add_slot("header"), ui.row().classes("w-full items-center"):
            ui.label("Score distribution").classes("font-bold")
            ui.space()
            ui.label(f"{len(percents)} of {n_sheets} sheets fully graded").classes("text-sm text-grey-7")
        if not percents:
            ui.label("No sheet is fully graded yet.").classes("text-sm text-grey-7")
            question_averages(averages or [])   # the answers graded so far
            return
        ordered = sorted(percents)
        mid = len(ordered) // 2
        median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
        # the standard deviation of the sample (as the curve's Gaussian fit), in percentage points
        std = statistics.stdev(ordered) if len(ordered) > 1 else 0.0
        # the shape against a Gaussian (both 0 for one): moments of the scores about their mean
        mean = sum(ordered) / len(ordered)
        m2, m3, m4 = (sum((p - mean) ** k for p in ordered) / len(ordered) for k in (2, 3, 4))
        skew = m3 / m2 ** 1.5 if m2 else 0.0
        kurt = m4 / m2 ** 2 - 3 if m2 else 0.0
        # Q-Q: each sorted score against the Gaussian's quantile at its position in the class
        expected = [NormalDist().inv_cdf((k + 0.5) / len(ordered)) for k in range(len(ordered))]
        qq = statistics.correlation(expected, ordered) if len(ordered) > 2 and m2 else 1.0
        tips = {"Std dev": "Standard deviation of the scores, in percentage points"}
        # against a Gaussian: green close to one, yellow past the bubbles' thresholds, red far past them
        def level(warn: bool, bad: bool) -> str:
            return "text-negative" if bad else "text-amber-9" if warn else "text-positive"
        colour = {"Skewness": level(abs(skew) > 0.5, abs(skew) > 1), "Kurtosis": level(abs(kurt) > 1, abs(kurt) > 2),
                  "Q-Q r": level(qq < 0.96, qq < 0.94)}
        bands = [(f"{k * 10}–{k * 10 + 10}", sum(1 for p in percents if k * 10 <= p < k * 10 + 10 or
                                                  (k == 9 and p == 100))) for k in range(10)]
        above = sum(1 for p in percents if p > 100)
        if above:
            bands.append((">100", above))
        bands.reverse()   # the best scores first
        top = max(n for _, n in bands)
        # the histogram, the statistics in a column on its right
        with ui.row().classes("w-full items-start gap-6 no-wrap"):
            # one series: one colour, thin bars with rounded ends, the count beside each bar (text colour)
            with ui.grid().classes("grow items-center gap-x-2 gap-y-1").style("grid-template-columns: auto 1fr"):
                for label, n in bands:
                    ui.label(label).classes("text-xs text-grey-7 text-right font-mono")
                    with ui.row().classes("items-center gap-2 no-wrap"):
                        if n:
                            ui.element("div").classes("h-3 bg-primary").style(
                                f"width: {70 * n / top:.1f}%; border-radius: 0 4px 4px 0") \
                                .tooltip(f"{n} sheet{'s' * (n > 1)} scored {label}%")
                            ui.label(str(n)).classes("text-xs")
            if len(ordered) > 2 and m2:   # the Q-Q plot, between the histogram and the statistics
                side = len(bands) * 20 - 4   # as tall as the histogram: rows of 16 px, 4 px apart
                with ui.column().classes("shrink-0 mr-4 gap-0 items-center"):
                    ui.html(qq_svg(ordered, expected, mean, std), sanitize=False).style(f"width: {side}px")
                    with ui.row().classes("items-center gap-0 no-wrap"):   # its caption
                        ui.label("Q-Q plot").classes("text-xs text-grey-7")
                        shape_bubble(*SHAPE_HELP["Q-Q plot"])
            with ui.grid().classes("items-baseline gap-x-3 gap-y-1").style("grid-template-columns: auto auto"):
                for name, value, unit, digits in (("Mean", mean, "%", 1), ("Median", median, "%", 1),
                                                  ("Std dev", std, "", 1), ("Min", ordered[0], "%", 1),
                                                  ("Max", ordered[-1], "%", 1), ("Skewness", skew, "", 2),
                                                  ("Kurtosis", kurt, "", 2), ("Q-Q r", qq, "", 3)):
                    with ui.row().classes("items-center gap-0 no-wrap"):
                        ui.label(name).classes("text-sm text-grey-7")
                        if name in SHAPE_HELP:
                            shape_bubble(*SHAPE_HELP[name])
                    ui.label(f"{value:.{digits}f}{unit}").classes("font-bold text-right") \
                        .classes(colour.get(name, "")).tooltip(tips.get(name, ""))
        question_averages(averages or [])


@ui.page("/results")
def results_page() -> None:
    theme.apply("correct")
    header("Results")
    if not need_work():
        return
    store = db()
    why = g.ident_blocked(store)
    if why:   # a link or bookmark to /results while the tab is greyed
        blocked_card("badge", "Results aren't open yet", f"{why}: they open once that is done.",
                     "Go to Identification", "/ident")
        return
    stats.record(store, "shown")
    items = g.items(store)
    copies = store.graded_copies()   # the statistics and the curve: without the absent students
    absent = store.absent_copies()   # listed with 0%
    scores = {c: g.sheet_score(store, c, items) for c in copies}
    absent_scores = {c: g.absent_score(store, c, items) for c in absent}
    sheets = {c: g.sheet(store, c) for c in copies + absent}

    # two columns: the sheets on the left, the score distribution and the grading on the right
    # (one under the other when the window is narrow)
    # (the page's width: the sheets 48%, the right column takes the rest)
    # when the two columns wrap (the row is under 24 + 24 + the gap = 49.5 rem), the sheets take the full width,
    # like the cards under them (a container query: the row's own width, not the window's)
    ui.add_css(".omr-results-row { container-type: inline-size; }"
               "@container (max-width: 49.5rem) { .omr-results-left { width: 100% !important; } }")
    with ui.row().classes("w-full items-start gap-6 omr-results-row"):
        left = ui.column().classes("w-[48%] shrink-0 min-w-[24rem] gap-2 omr-results-left")
        right = ui.column().classes("flex-1 min-w-[24rem] gap-4")
    with right:
        # each question's average, % of its weight, over its answers graded (not to grade, not on a missing page)
        averages = []
        for it in items:
            done = [scores[c].items[it.key] / it.weight * 100 for c in copies
                    if scores[c].status[it.key] not in ("todo", "started", "absent")] if it.weight else []
            if done:
                title, text = " ".join(it.title.split()), " ".join(it.text.split())
                if title and text.startswith(title):   # the item text starts with the title: shown once, in blue
                    text = text[len(title):].lstrip(" .:")
                averages.append((it.label, sum(done) / len(done), statistics.pstdev(done), len(done), title, text,
                                 f"({it.part})" if it.part else ""))
        distribution([scores[c].percent for c in copies if not scores[c].to_grade], len(copies), averages)

    with left:
        left_over = sum(scores[c].to_grade for c in copies)
        if left_over:   # the scores and letters are not final yet
            sheets_left = sum(1 for c in copies if scores[c].to_grade)
            with ui.row().classes("items-center gap-2 no-wrap"):
                ui.icon("warning", color="negative")
                ui.label(f"{left_over} answer{'s' * (left_over > 1)} left to grade on {sheets_left} "
                         f"sheet{'s' * (sheets_left > 1)}: they count 0 in the scores and letters below.") \
                    .classes("text-sm text-negative")
    ui.add_css(".omr-striped tbody tr:nth-child(even) { background: rgba(0, 0, 0, 0.09); }")   # alternate rows
    # no horizontal scroll: the names take the room left (max-width 0 + a width lets the cell shrink) and are cut
    # with an ellipsis; the headers may wrap onto two lines
    ui.add_css(""".omr-striped .q-table__middle { overflow-x: hidden; }
                  .omr-striped th { white-space: normal; }
                  .omr-striped .omr-name-cell { max-width: 0; width: 22%; overflow: hidden; text-overflow: ellipsis;
                                                white-space: nowrap; }""")
    # the Override drop-down: its value in the colour and weight of the cell (no override grey, an override bold)
    ui.add_css(""".omr-override-none .q-field__native { color: #9e9e9e; }
                  .omr-override-set .q-field__native { color: #000; font-weight: bold; }
                  /* the drop-down as low as the text: the rows as low as the other tables' */
                  .omr-striped .q-field__control, .omr-striped .q-field__marginal,
                  .omr-striped .q-field__native { min-height: 0; height: 22px; padding-top: 0; padding-bottom: 0; }""")

    @ui.refreshable
    def sheet_table() -> None:
        spec = exam_grading()[0]
        letters = sheet_letters(spec, scores) | {c: absent_letter(spec) for c in absent}
        chosen = g.grade_overrides(store)
        choices = [{"label": "no", "value": ""}] + [{"label": n, "value": n} for n in grading_letters(spec)]
        known = {c["value"] for c in choices}

        rows = []
        added = store.added_copies()   # empty copies of late students: an "ADDED" badge by the name
        for c in copies + absent:
            s = sheets[c]
            st = g.student(store, s["identifier"]) if s else None
            if c in absent_scores:   # absent: 0%, not graded
                graded, incomplete, graded_text, percent = 0, False, "absent", 0.0
            else:
                answers = sum(1 for status in scores[c].status.values() if status != "absent")   # pages scanned
                graded = answers - scores[c].to_grade
                incomplete, graded_text, percent = (graded != len(items), f"{graded}/{len(items)}",
                                                    scores[c].calculated_graded_percent)
            rows.append({"copy": c, "name": st["last_name"] if st else "", "first_name": st["first_name"] if st else "",
                         "graded": graded_text,   # of the exam's questions
                         "incomplete": incomplete, "absent": c in absent_scores, "added": c in added,
                         "score": round(percent, 1),   # the calculated one; the typed one beside it
                         "score_override": scores[c].override if c in scores and scores[c].override is not None else "",
                         "grade": letters.get(c, ""),
                         "color": LETTER_COLORS.get(letters.get(c, "").rstrip("+-"), ""),
                         # the letter chosen over the computed one ("" none); one the grading no longer has: kept, grey
                         "override": chosen.get(c, ""), "stale": chosen.get(c, "") not in known,
                         "choices": choices + ([{"label": chosen[c], "value": chosen[c]}]
                                               if chosen.get(c, "") not in known else [])})
        # the score a number (sorted as one, shown with %), the best first; no sorting by the letters
        # (alphabetical: B+ before B)
        table = ui.table(columns=[{"name": k, "label": {"name": "Last name", "override": "Grade override"}.get(k, k.replace("_", " ").capitalize()),
                                   "field": k, "sortable": k not in ("grade", "override"), "align": "right" if k == "graded" else "left",
                                   **({"classes": "omr-name-cell", "headerClasses": "omr-name-cell"} if k in ("name", "first_name") else {})}
                                  for k in ("copy", "first_name", "name", "graded", "score", "score_override", "grade", "override")],
                 rows=rows, row_key="copy",
                 pagination={"rowsPerPage": 50, "sortBy": "score", "descending": True}) \
            .classes("w-full omr-striped").props("dense flat bordered")
        # cut with an ellipsis, the whole name as a tooltip
        table.add_slot("body-cell-first_name", """<q-td :props="props" :title="props.value">{{ props.value }}</q-td>""")
        # the last name, with "ADDED" for the empty copy of a late student (no paper answers)
        table.add_slot("body-cell-name", """<q-td :props="props" :title="props.value">{{ props.value }}
            <q-badge v-if="props.row.added" outline color="grey-7" label="ADDED" class="q-ml-xs omr-added-badge"
              title="ADDED copy: an empty copy for a late student, graded question by question"/></q-td>""")
        table.add_slot("body-cell-score","""<q-td :props="props">{{ props.value.toFixed(1) }}%</q-td>""")
        table.add_slot("body-cell-grade", """<q-td :props="props" class="text-bold" :style="{color: props.row.color}">
            {{ props.value }}</q-td>""")
        # the letter exported instead of the computed one: chosen from the grading's letters
        table.add_slot("body-cell-override", """<q-td :props="props"
            :title="props.row.stale ? 'Not a letter of the grading method: choose another one' : ''">
            <q-select dense borderless options-dense emit-value map-options :options="props.row.choices"
              :model-value="props.value" style="width: 3.5rem"
              :class="props.value && !props.row.stale ? 'omr-override-set' : 'omr-override-none'"
              @update:model-value="v => $parent.$emit('override', {copy: props.row.copy, letter: v})"/></q-td>""")

        def override(e) -> None:
            g.set_grade_override(store, int(e.args["copy"]), e.args["letter"] or None)
            sheet_table.refresh()

        table.on("override", override)
        # the score typed instead of the calculated one: final, so the letters, the distribution, the exports and
        # the Aggregate follow; the page is drawn again from the store. Absent students have none (0%, not graded)
        table.add_slot("body-cell-score_override", """<q-td :props="props">
            <input v-if="!props.row.absent" type="number" min="0" step="0.1" :value="props.value" placeholder="-"
              :style="{fontWeight: props.value !== '' ? 'bold' : 'normal'}"
              style="width: 4.5rem; text-align: right; border: 1px solid #ddd; border-radius: 4px; padding: 0 4px; background: transparent"
              @change="e => $parent.$emit('score_override', {copy: props.row.copy, value: e.target.value})"/></q-td>""")

        def score_override(e) -> None:
            text = str(e.args["value"]).strip().replace(",", ".")
            try:
                value = float(text) if text else None
            except ValueError:
                ui.notify("A score is a number, in percent", type="warning")
                return
            g.set_score_override(store, int(e.args["copy"]), value)
            ui.navigate.reload()

        table.on("score_override", score_override)
        # an incomplete grading in red
        table.add_slot("body-cell-graded", """<q-td :props="props" :class="{'text-negative': props.row.incomplete}">
            {{ props.value }}</q-td>""")

    with left:
        sheet_table()

    # the grading of this exam (remembered in its exam.toml), from the default of Settings
    spec = exam_grading()[0]
    with right, ui.card().classes("w-full"), \
            ui.expansion(value=CTX.settings["grading_open"],
                         on_value_change=lambda e: remember("grading_open", e.value)).classes("w-full").props("dense switch-toggle-side header-class='px-0'") as fold:
        with fold.add_slot("header"), ui.row().classes("w-full items-center"):
            ui.label("Grading method").classes("font-bold")
            # folded: the method chosen, beside the title
            chosen = ui.label(f'({grades.METHODS[spec["grade_method"]]})').classes("text-sm text-grey-7") \
                .bind_visibility_from(fold, "value", backward=lambda v: not v)

        def on_grading(new: dict) -> None:
            if new != exam_grading()[0]:
                save_exam_grading(new)
                chosen.set_text(f'({grades.METHODS[new["grade_method"]]})')
                sheet_table.refresh()

        def use_default() -> None:
            save_exam_grading(None)
            ui.navigate.reload()

        def make_default() -> None:
            CTX.settings.update(exam_grading()[0])
            settings.save(CTX.settings)
            ui.notify("This grading is now the default for the other exams")

        grading_editor(spec, on_grading, scores)
        with ui.row().classes("gap-2"):
            ui.button("Use the default grading", icon="restart_alt", on_click=use_default).props("flat dense") \
                .tooltip("Forget this exam's own grading: the one of Settings")
            ui.button("Make it the default", icon="star", on_click=make_default).props("flat dense") \
                .tooltip("This grading for the other exams too (Settings)")
