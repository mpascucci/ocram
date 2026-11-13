"""Overview page (/overview): progress, each item's error budget and weight, the model over all answers."""

from dataclasses import field

from nicegui import ui

from .. import grading as g, stats
from . import theme
from .app import blocked_card, CTX, db, has_work, header, model_buttons, on_job_end, overview_blocked
from .page_helpers import start_job, weight_change


@ui.page("/overview")
def overview_page() -> None:
    if not has_work():
        ui.navigate.to("/scan")   # the start page until an exam is loaded
        return
    theme.apply("correct")
    header("Overview")
    why = overview_blocked()
    if why:   # a link or bookmark to /overview while the tab is greyed
        blocked_card("flag", "The overview isn't open yet", f"{why}: it opens once they are resolved.",
                     "Go to Flags", "/flags")
        return
    store = db()
    stats.record(store, "shown")
    items = g.items(store)
    copies = store.graded_copies()
    scores = {c: g.sheet_score(store, c, items) for c in copies}
    why = g.grading_blocked(store)

    # a compact table: inputs as small as text, every cell filling its row so the borders line up
    ui.add_css(""".compact .q-field--dense .q-field__control, .compact .q-field--dense .q-field__marginal,
                  .compact .q-field--dense .q-field__native { height: 24px; min-height: 24px; padding: 0; }""")
    # divider rows: sections (orange), questions with parts (blue, then one row
    # per part); a question without parts is one row, with its title before its text.
    # Graded rows alternate white and light gray.
    with_parts = {i.question for i in items if i.part}
    progress_labels: dict[str, tuple] = {}   # item key: (the Transcribed cell's label, its bar)

    def update_progress() -> None:
        """Transcribed cells: a bar of the answers transcribed (– without written answers; hover: the count)."""
        store = db()
        for it in g.items(store):
            if it.key not in progress_labels:
                continue
            total, read, _ = g.model_progress(store, it)
            label, bar = progress_labels[it.key]
            bar.set_value(read / total if total else 0)
            bar.set_visibility(bool(total))
            label.set_text("" if total else "–")   # the bar only; the count is its hover text
            bar.props(f'title="{read} / {total}"' if total else "title=''")

    # while a job runs, its progress shows in the table too
    ui.timer(3.0, lambda: CTX.job and CTX.job["running"] and update_progress())

    def total_text(items: list) -> str:
        return f"Total weight (without bonus): {sum(i.weight for i in items if not i.bonus):g}"
    total: list = []   # the label in the card's title row, updated when a weight changes
    with theme.card("Items", "list_alt",
                    "Error budget: errors that bring the score to 0. Weight: the item's share of the total. "
                    "Score = (error budget − errors) / error budget × weight.",
                    right=lambda: total.append(ui.label(total_text(items)).classes("font-bold"))), \
            ui.grid().classes("compact items-stretch gap-0 w-full border border-grey-4").style(
                "grid-template-columns: repeat(6, auto) 1fr"):
        # Transcribed: answers transcribed by the local model (or by hand); Graded: a bar of the
        # share graded
        for h in ("Item", "Error budget", "Weight", "Transcribed", "Graded", "", "Question"):
            ui.label(h).classes("px-2 py-1 text-sm font-bold bg-grey-3 border-b border-grey-4"
                                + (" text-center" if h in ("Error budget", "Weight") else ""))
        question, section, n = None, None, 0
        for item in items:
            base = "px-2 text-sm flex items-center border-b border-grey-3"
            sub = item.question in with_parts
            if item.section and item.section != section:
                ui.label(item.section).classes(base + " bg-orange-1 py-1 font-bold text-orange-10").style(
                    "grid-column: 1 / -1")
            section = item.section
            if sub and item.question != question:
                head = base + " bg-blue-1 py-1 font-bold"
                ui.label(f"Q{item.question}").classes(head + " whitespace-nowrap")
                for _ in range(5):
                    ui.element("div").classes(head)
                ui.label(item.title).classes(head)
            question = item.question
            cell = base + (" bg-grey-2" if n % 2 else " bg-white")
            n += 1
            done = sum(1 for c in copies if scores[c].status[item.key] in ("done", "auto"))
            ui.label(item.label).classes(cell + " whitespace-nowrap font-bold")

            def save(item=item, field=None, value=None, box=None):
                current = next(i for i in g.items(db()) if i.key == item.key)
                if value == (current.error_budget if field == "error_budget" else current.weight):
                    return

                def apply(rescale: bool = False) -> None:
                    g.set_item_params(db(), current, value if field == "error_budget" else current.error_budget,
                                      value if field == "weight" else current.weight, rescale)
                    total[0].set_text(total_text(g.items(db())))
                if field == "weight":
                    weight_change(current, value, apply, lambda: box.set_value(current.weight))
                else:
                    apply()
            dense = "dense borderless hide-bottom-space"
            with ui.element("div").classes(cell + " justify-center"):   # centred under its header
                ui.number(value=item.error_budget, min=1, step=1,
                          on_change=lambda e, item=item: e.value and save(item, "error_budget", e.value)
                          ).classes("w-16").props(dense + " input-class=text-center")
            with ui.element("div").classes(cell + " justify-center"):
                ui.number(value=item.weight, min=0, step=0.5,
                          on_change=lambda e, item=item: e.value is not None and save(item, "weight", e.value, e.sender)
                          ).classes("w-12").props(dense + " debounce=700 input-class=text-center")
            with ui.element("div").classes(cell + " gap-2 whitespace-nowrap"):   # a bar like Graded's (none without written answers)
                bar = ui.linear_progress(value=0, show_value=False, size="6px", color="positive").classes("w-16")
                progress_labels[item.key] = (ui.label().classes("whitespace-nowrap"), bar)
            share = done / len(copies) if copies else 0
            with ui.element("div").classes(cell + " gap-2 whitespace-nowrap"):
                ui.linear_progress(value=share, show_value=False, size="6px", color="positive").classes("w-16")
                ui.label(f"{done} / {len(copies)}").classes(" text-positive font-bold" if copies and done == len(copies) else "")
            with ui.element("div").classes(cell):
                grade = ui.button("Grade", on_click=lambda item=item: ui.navigate.to(f"/grade?item={item.key}")
                                  ).props("flat dense size=sm")
                if why:
                    grade.disable()
                    grade.tooltip(why)
            with ui.element("div").classes(cell.replace("flex items-center", "py-0.5")):
                if not sub and item.title:
                    ui.label(item.title).classes("inline font-bold mr-2")
                ui.label(item.description.replace("`", "")).classes("inline text-grey-8")

    # local model over all items and students, in the background (written answers only)
    with theme.card("Local model", "auto_awesome",
                    "Over every item and student, in the background, written answers only; the progress "
                    "shows in the header and in the Transcribed column."):
        with ui.row().classes("items-center gap-3"):
            buttons = [ui.button("Transcribe all", icon="subject",
                                 on_click=lambda: start_job("transcribe", g.items(db()), "all items")).props("outline"),
                       ]
            if CTX.settings["ai_comment_tools"]:   # Settings, Offline AI features
                buttons.append(ui.button("Comment all", icon="auto_awesome",
                                         on_click=lambda: start_job("comment", g.items(db()), "all items")).props("outline"))
            model_buttons(buttons)
    on_job_end(lambda: update_progress())
    update_progress()
