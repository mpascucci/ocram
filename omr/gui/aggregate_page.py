"""Aggregate page (/aggregate, green): the exams to join are chosen (working folders with complete grading),
and their percent scores shown in one table, students in rows and exams in columns (N/A: no score), to save as
CSV, Excel or OpenDocument. The logic is in aggregate.py."""

import json
from html import escape
from pathlib import Path

from nicegui import background_tasks, run, ui

from .. import aggregate as agg, grades
from ..scan import check_data_location
from . import settings, theme
from .app import CTX
from .common import open_path, pick_path, settings_button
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


@ui.page("/aggregate")
def aggregate_page() -> None:
    theme.apply("aggregate")
    with theme.header("aggregate", "Aggregate", "the scores of several exams in one table"):
        settings_button()
    result: dict = {"table": None}
    # the Override drop-down as in Results: no override grey, an override bold; as low as the text
    ui.add_css(".omr-clickable tbody tr { cursor: pointer; }")   # a click on a student: their plot
    ui.add_css(""".omr-override-none .q-field__native { color: #9e9e9e; }
                  .omr-override-set .q-field__native { color: #000; font-weight: bold; }
                  .q-table .q-field__control, .q-table .q-field__marginal,
                  .q-table .q-field__native { min-height: 0; height: 22px; padding-top: 0; padding-bottom: 0; }""")

    async def update() -> None:
        """Build the table again from the listed exams (each one checked again: its grading may have changed)."""
        result["table"] = await run.io_bound(agg.aggregate, folders(), CTX.settings["aggregate_by_name"])
        exams.refresh()
        table.refresh()

    def weights() -> list[float]:
        """The weights of the exams in the table (an exam that couldn't be read is not in it)."""
        by_folder = dict(listed())
        return [by_folder[f] for f in result["table"].folders]

    def shown() -> agg.Aggregate | None:
        """The table with its w.sum and grade columns; None while no exam is in it."""
        r = result["table"]
        return agg.with_grades(agg.weighted(r, weights()), grading_spec(), weights()) if r is not None and r.exams else None

    async def add(value: str) -> None:
        folder = Path(value)
        if folder in folders():
            ui.notify("Already in the list")
            return
        why = await run.io_bound(agg.exam_problem, folder)
        if why:
            ui.notify(f"{folder.name}: {why}", type="negative", multi_line=True)
            return
        keep(listed() + [(folder, agg.DEFAULT_WEIGHT)])
        await update()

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

    def check_total() -> None:
        """Weights adding up to more than 100%: the controls get a faint red background and a warning shows."""
        total = sum(w for _, w in listed())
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
            with ui.row().classes("items-center gap-4"):
                ui.button("Add exam", icon="add", on_click=lambda: pick_path(
                    str(folders()[-1].parent) if folders() else "",
                    lambda value: background_tasks.create(add(value)))).props("color=primary")
                ui.switch("Merge by name", value=CTX.settings["aggregate_by_name"], on_change=lambda e: switch(e.value)) \
                    .tooltip("On: the same student is the one with the same first and last name (accents, case, "
                             "spaces and hyphens ignored). Off: the one with the same identifier.")
            warning = ui.label().classes("text-sm font-bold text-negative")

            @ui.refreshable
            def exams() -> None:
                boxes.clear()
                for f, w in listed():
                    with ui.row().classes("items-center gap-2 w-full no-wrap"):
                        ui.icon("fact_check", size="sm", color="primary")
                        ui.label(f.name).classes("font-bold").tooltip(str(f))
                        ui.space()
                        box = ui.number(value=w, min=0, max=100, step=1, suffix="%", format="%g")                             .props("dense outlined").classes("w-28").mark("aggregate-weight")                             .tooltip("The exam's weight in the final score (w.sum)")
                        box.on_value_change(lambda e, f=f: reweigh(f, e.value))
                        boxes.append(box)
                        ui.button(icon="close", on_click=lambda f=f: remove(f)).props("flat dense round") \
                            .tooltip("Take it off the list")
                if not folders():
                    ui.label("No exam yet.").classes("text-sm text-grey-7")
                check_total()
            exams()

        with theme.fold_card("Scores (%)", "table_chart", CTX.settings["aggregate_scores_open"],
                             lambda v: remember("aggregate_scores_open", v)):
            @ui.refreshable
            def table() -> None:
                r = shown()
                if r is None:
                    ui.label("Add at least one exam.").classes("text-sm text-grey-7")
                    return
                columns = [{"name": f"c{k}", "label": h.replace("_", " "), "field": f"c{k}", "align": "left",
                            "sortable": h != "grade"} for k, h in enumerate(r.head) if k != 2]   # no identifier column
                columns.append({"name": "override", "label": "override", "field": "override", "align": "left"})
                spec = grading_spec()
                chosen = overrides()
                choices = [{"label": "no", "value": ""}] + [{"label": n, "value": n} for n in grading_letters(spec)]
                known = {c["value"] for c in choices}
                rows = []
                for row, key in zip(r.rows, r.keys):   # the letter chosen over the computed one; one the grading no longer has: kept, grey
                    letter = chosen.get(key, "")
                    rows.append({f"c{k}": v for k, v in enumerate(row)} | {
                        "key": key, "override": letter, "stale": letter not in known,
                        "color": LETTER_COLORS.get(row[-1].rstrip("+-"), ""),
                        "choices": choices + ([{"label": letter, "value": letter}] if letter not in known else [])})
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

                def evolution(e) -> None:
                    """A click on a student: the plot of their scores in the exams."""
                    row = e.args[1]
                    if row["key"] not in r.keys:
                        return
                    scores = r.percents[r.keys.index(row["key"])]
                    with ui.dialog() as dialog, ui.card().classes("w-[40rem] max-w-full"):
                        ui.label(f"{row['c0']} {row['c1']}".strip()).classes("text-lg font-bold")
                        ui.label("Score in each exam (%, unweighted)").classes("text-sm text-grey-7")
                        ui.html(evolution_svg(r.exams, scores), sanitize=False).classes("w-full")
                        with ui.row().classes("w-full"):
                            ui.space()
                            ui.button("Close", on_click=dialog.close).props("flat")
                    dialog.open()

                grid.on("rowClick", evolution)   # args: the event, the row, its index
                for name in ("c0", "c1"):   # the identifier (c2) shown on hovering a name
                    grid.add_slot(f"body-cell-{name}", """<q-td :props="props">{{ props.value }}
                        <q-tooltip v-if="props.row.c2">{{ props.row.c2 }}</q-tooltip></q-td>""")
                ui.label(f"{len(r.rows)} students, {len(r.exams)} exam{'s' * (len(r.exams) > 1)}") \
                    .classes("text-sm text-grey-7")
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
            ui.button("Use the default grading", icon="restart_alt", on_click=use_default).props("flat dense")                 .tooltip("The grading of Settings")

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
