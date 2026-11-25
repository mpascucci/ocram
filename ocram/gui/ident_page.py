"""Identification page (/ident): confirm the proposed student of each sheet."""

from nicegui import context, ui

from .. import extrastudents, grading as g, stats
from ..examfolder import EXPORT
from ..ident import id_crop, is_clear, is_perfect, match_percent, sheet_note
from ..scanio import read_png, write_png
from ..store import Store
from . import theme
from .common import open_once, open_path, run_step, step_dialog
from .app import CTX, db, header, media, need_work, on_job_end
from .page_helpers import remember
from .scanread import read_class_list, scan_and_read

IDENT_MIN_WINDOW_PX = 768  # the header (never wraps) sets the floor; below the `lg` breakpoint (1024), where the columns stack

ID_COLOR = {
    "confirmed": "positive",
    "proposed": "orange",
    "unidentified": "negative",
    "unassigned": "grey-7",
}


def id_image(copy: int) -> str | None:
    """Crop of the identification block of page 1 (made once, kept in the work folder)."""
    path = CTX.work / "gui" / "id" / f"c{copy:03d}.png"
    if not path.exists():
        page1 = g.page_image(db(), copy, 1)
        if page1 is None:
            return None
        write_png(path, id_crop(read_png(page1), CTX.layout, 150))
    return media(path)


def open_copy(copy: int) -> None:
    """The whole copy (every page found), as scanned, in the system's viewer."""
    pdf = g.copy_pdf(
        db(), copy, CTX.work / "gui" / "pages" / f"c{copy:03d}-all.pdf"
    )
    if pdf is None:
        ui.notify(f"Copy {copy} wasn't scanned", type="warning")
    else:
        open_path(pdf)


def status_switches(copy: int, status: str, absent: bool):
    """At the right of the card: the "Absent" switch (the student did not come: 0%, left out of grading and
    of the statistics), the "Blank / not assigned" switch and a small button that opens the copy in the
    system's viewer (Preview); returns the two switches."""
    with ui.row().classes("self-end items-center gap-1 no-wrap"):
        absent_switch = ui.switch("Absent", value=absent).tooltip(
            "The student was absent: the sheet is left out of grading and of the statistics, and scores 0%. "
            "Nothing graded is lost: switch it off to grade the sheet again"
        )
        blank = ui.switch(
            "Blank / not assigned", value=status == "unassigned"
        ).tooltip(
            "The sheet belongs to no student: it is left out of grading, results and export"
        )
        ui.button(icon="file_open", on_click=lambda: open_copy(copy)).props(
            "flat dense round size=sm"
        ).tooltip(
            "Open the whole copy in the viewer (to check the sheet)"
        ).mark(
            f"open-copy-{copy}"
        )
    return absent_switch, blank


@ui.page("/ident")
def ident_page() -> None:
    theme.apply("correct")
    theme.min_window(
        IDENT_MIN_WINDOW_PX
    )  # this page stacks its columns below `lg` (1024 px): the default minimum would only make it scroll sideways
    header("Identification")
    if not need_work():
        return
    store = db()
    stats.record(store, "shown")
    students = g.students(store)
    # without a class list: each student typed in, from what the model read (or from the scan)
    listed = g.has_class_list(store)

    def thresholds() -> tuple[int, int]:
        """What a good match is (Settings): the least match in percent, the least gap to the runner-up in points."""
        return CTX.settings["ident_good_min"], CTX.settings["ident_margin_min"]

    def perfect(s) -> bool:
        """A perfect match (Settings): the least match in percent (higher than a good one's), the same gap."""
        return is_perfect(
            s,
            CTX.settings["ident_perfect_min"],
            CTX.settings["ident_margin_min"],
        )

    def confirm_clear() -> None:
        n = 0
        store = db()
        for s in store.db.execute(
            "SELECT * FROM sheets WHERE status = 'proposed'"
        ).fetchall():
            if perfect(s) and not sheet_note(
                store, s, *thresholds()
            ):  # not proposed for another sheet too
                g.confirm_student(db(), s["copy"], s["identifier"])
                n += 1
        ui.notify(f"{n} perfect matches confirmed")
        sheet_list.refresh()

    def set_filter(value: str) -> None:
        """The sheets listed: to confirm, confirmed or all; remembered in the user settings."""
        remember("ident_filter", value)
        sheet_list.refresh()

    options = {
        s["identifier"]: f"{s['first_name']} {s['last_name']}".upper()
        + f"  ({s['identifier']})"
        for s in students
    }
    shown: set[int] = set()  # confirmed sheets opened in full (Show)

    def students_changed() -> None:
        """An extra student was added or removed: the students offered on the cards and the list, drawn again
        (a page reload from a dialog that closes does not always happen)."""
        students[:] = g.students(db())
        options.clear()
        options.update(
            {
                s["identifier"]: f"{s['first_name']} {s['last_name']}".upper()
                + f"  ({s['identifier']})"
                for s in students
            }
        )
        sheet_list.refresh()

    def match_stars(store, copy: int, s, short: bool = False) -> None:
        """A read-only star bar, 0 to 5 in half stars: how well the sheet's student (the selected one, else the
        best candidate) matches what the model read: 5 identical, 0 nothing in common. With a class list only.
        """
        cands = (
            g.candidates(store, copy)
            if listed and not (s and s["status"] == "unassigned")
            else []
        )
        if not cands:
            return
        chosen = s["identifier"] if s and s["identifier"] else None
        best = next(
            (c for c in cands if c["identifier"] == chosen),
            None if chosen else cands[0],
        )
        if (
            best is None
        ):  # a student picked from the whole list, not ranked for this sheet
            return
        ui.rating(
            value=round((1 - best["distance"]) * 10) / 2,
            max=5,
            size="sm",
            color="amber",
        ).props("readonly icon-half=star_half").classes(
            "flex-nowrap shrink-0"
        ).style(
            "white-space: nowrap"
        ).mark(
            f"match-stars-{copy}"
        ).tooltip(
            f"Match with {best['last_name']}, {best['first_name']}: {match_percent(best['distance'])}%"
        )
        ui.label(
            f"{match_percent(best['distance'])}%"
            if short
            else f"match {match_percent(best['distance'])}%"
        ).classes("text-xs text-grey-7")

    def confirmed_row(store, copy: int, s) -> None:
        """A confirmed sheet in one line: the student, Show (the full card) and Undo."""
        who = g.student(store, s["identifier"]) if s["identifier"] else None
        unassigned = s["status"] == "unassigned"
        name = (
            "Blank / not assigned (left out)"
            if unassigned
            else f"{who['first_name']} {who['last_name']}" if who else "?"
        )
        with ui.card().classes("w-full py-1"):
            with ui.row().classes("w-full items-center gap-3 no-wrap"):
                ui.icon(
                    "block" if unassigned else "check_circle",
                    color="grey-7" if unassigned else "positive",
                    size="sm",
                )
                ui.label(str(copy)).classes("font-bold")
                match_stars(store, copy, s, short=True)
                ui.label(name).classes("truncate min-w-0").tooltip(
                    name
                )  # cut with an ellipsis, never wrapped
                if copy in store.absent_copies():  # right of the student's name
                    ui.icon("person_off", color="negative", size="sm").tooltip(
                        "Absent: scores 0%"
                    ).mark(f"absent-icon-{copy}")
                ui.space()
                ui.button(
                    "Show",
                    icon="expand_more",
                    on_click=lambda: (shown.add(copy), sheet_list.refresh()),
                ).props("flat dense no-wrap").classes(
                    "shrink-0 whitespace-nowrap"
                )  # never wrapped: the name is cut instead

    def group_of(s, note: str, added=frozenset()) -> str:
        """The group of a sheet: no name read (or page 1 missing), a match to check (unclear, or
        the same student as another sheet; without a class list: a reading to type in), a good
        match, confirmed, or added later (the copy of a student added for a late exam: `added`)."""
        status = s["status"] if s else "unidentified"
        if status == "confirmed" and s["copy"] in added:
            return "added"
        if status in ("confirmed", "unidentified"):
            return status
        if status == "unassigned":
            return "confirmed"  # settled: listed with the confirmed sheets
        if listed and not note and is_clear(s, *thresholds()):
            return "perfect" if perfect(s) else "good"
        return "unclear"

    # group: heading, colour; in this order
    groups = {
        "unidentified": ("Missing identification data", "negative"),
        "unclear": ("Unclear match" if listed else "To type in", "orange"),
        "good": ("Good match", "light-green-8"),
        "perfect": ("Perfect match", "positive"),
        "confirmed": ("Confirmed", "grey-7"),
        "added": ("Added later", "blue-grey-6"),
    }

    @ui.refreshable
    def sheet_list() -> None:
        store = db()
        # why a sheet needs a look (unreadable, unclear match, same student as another sheet)
        notes = {
            c: sheet_note(store, g.sheet(store, c), *thresholds())
            for c in store.copies()
        }
        # the copies of the students added for a late exam: listed after the confirmed ones
        added = {
            r["copy"]
            for r in store.db.execute(
                "SELECT copy FROM extra_students WHERE copy IS NOT NULL"
            )
        }
        members = {k: [] for k in groups}
        for c in store.copies():
            members[group_of(g.sheet(store, c), notes[c], added)].append(c)
        # students already confirmed on a sheet are not offered for the others
        taken = {
            r["identifier"]: r["copy"]
            for r in store.db.execute(
                "SELECT copy, identifier FROM sheets WHERE status = 'confirmed' AND identifier IS NOT NULL"
            )
        }
        # the instructions, and the filter with its counts
        shown_filter = CTX.settings["ident_filter"]
        n_confirmed = len(members["confirmed"]) + len(members["added"])
        n_open = len(store.copies()) - n_confirmed
        with ui.row().classes("w-full items-center gap-4"):
            if listed:
                ui.label(
                    "Check each name against the proposed student, then confirm."
                )
            else:
                ui.label(
                    "No class list: type each student's name as written, starting from what the model read "
                    "(the ID only if the student wrote one), then confirm."
                ).classes("text-orange-9")
            ui.space()
            ui.toggle(
                {
                    "to_confirm": f"To confirm ({n_open})",
                    "confirmed": f"Confirmed ({n_confirmed})",
                    "all": "All",
                },
                value=shown_filter,
                on_change=lambda e: set_filter(e.value),
            ).props("no-caps dense")
        with ui.row().classes("w-full items-center gap-2"):
            ui.button(
                "Add a student for a late exam",
                icon="person_add",
                on_click=lambda: late_dialog(),   # not the bare function: NiceGUI would pass the event as `locked`
            ).props("flat dense no-caps").mark("late-student").tooltip(
                "A student who sits the exam later: from the class list or typed in; then their copy"
            )
        # the added students still without an assigned copy: badges in the Added later section, until their copy
        # is confirmed (then its card takes their place)
        extras_now = [
            e for e in extrastudents.extras(store) if e["identifier"] not in taken
        ]
        if listed:  # the class list's students without a confirmed sheet yet
            unassigned = [
                s for s in g.students(store) if s["identifier"] not in taken
            ]
            with ui.row().classes("w-full items-center gap-2"):
                ui.icon(
                    "group_off" if unassigned else "groups",
                    size="sm",
                    color="orange-9" if unassigned else "positive",
                )
                if unassigned:
                    ui.button(
                        f"{len(unassigned)} student{'s' * (len(unassigned) > 1)} not yet assigned to a copy",
                        on_click=lambda: unassigned_dialog(unassigned),
                    ).props("flat dense no-caps").mark("unassigned-students")
                else:
                    ui.label(
                        "Every student of the class list is assigned to a copy."
                    ).classes("text-sm text-grey-8")
        if shown_filter == "to_confirm" and not n_open:
            ui.label("Every student is confirmed.").classes(
                "text-positive mt-3"
            )
        elif shown_filter == "confirmed" and not n_confirmed:
            ui.label("No sheet confirmed yet.").classes("text-grey-7 mt-3")
        for group, (title, color) in groups.items():
            if group == "added":  # always shown while there is an added student, whatever the filter
                if not members[group] and not extras_now:
                    continue
            elif (
                not members[group]
                or (shown_filter == "to_confirm" and group == "confirmed")
                or (shown_filter == "confirmed" and group != "confirmed")
            ):
                continue
            with ui.row().classes("items-center gap-3 mt-3"):
                ui.icon("circle", color=color, size="xs")
                ui.label(
                    f"{title} ({len(extras_now) + len(members[group]) if group == 'added' else len(members[group])})"
                ).classes("text-lg font-bold")
                if group == "perfect":
                    ui.button(
                        f"Confirm all {len(members[group])}",
                        icon="done_all",
                        on_click=confirm_clear,
                    ).props("outline color=positive dense").tooltip(
                        "Confirm every perfect match"
                    )
            if group == "added":  # a badge per added student (their copy, if one was made), with a cross to remove
                with ui.row().classes("w-full items-center gap-2"):
                    for e in extras_now:
                        ui.chip(
                            f"{e['last_name']} {e['first_name']}".strip().upper()
                            + (
                                f" · {'empty ' if e['added_sha'] else ''}copy {e['copy']}"
                                if e["copy"]
                                else ""
                            ),
                            icon="schedule",
                            removable=True,
                            on_value_change=lambda ev, e=e: remove_late(
                                e["identifier"], ev
                            ),
                        ).props("dense outline").mark(f"late-{e['identifier']}")
            # two vertical columns on wide screens (from lg, every group), the sheets dealt
            # in turn (1st left, 2nd right...): a card that opens only moves those below it in its own column
            bp = "lg"
            gap = "gap-2" if group in ("confirmed", "added") else "gap-4"
            with ui.element("div").classes(
                f"w-full flex flex-col {bp}:flex-row {gap} items-start"
            ):
                for column in (members[group][0::2], members[group][1::2]):
                    with ui.column().classes(
                        f"w-full {gap} min-w-0 {bp}:flex-1"
                    ):
                        for copy in column:
                            sheet_card(store, copy, notes[copy], taken)
        if listed:
            without_scan(store, taken)

    def without_scan(store, taken: dict) -> None:
        """At the end of the page: the class list's students with no scanned copy, a card each, whatever the
        filter. Absent (0%, on a copy of theirs, an unused one or the next number: `set_absent_without_scan`; they
        stay here, so that it can be undone) or Make a copy (the late-student dialog, the student locked). The
        students added for a late exam are not here: they are the chips of Added later."""
        absent_ids = extrastudents.absent_without_scan(store)
        extra_ids = {e["identifier"] for e in extrastudents.extras(store)}
        rows = [
            s for s in g.students(store)
            if (s["identifier"] not in taken or s["identifier"] in absent_ids)
            and s["identifier"] not in extra_ids
        ]
        if not rows:
            return
        with ui.row().classes("items-center gap-3 mt-3"):
            ui.icon("circle", color="orange-9", size="xs")
            ui.label(f"Without a scanned copy ({len(rows)})").classes(
                "text-lg font-bold"
            ).mark("without-scan")
        with ui.element("div").classes("w-full flex flex-col lg:flex-row gap-2 items-start"):
            for column in (rows[0::2], rows[1::2]):
                with ui.column().classes("w-full gap-2 min-w-0 lg:flex-1"):
                    for s in column:
                        without_scan_card(s, absent_ids.get(s["identifier"]))

    def without_scan_card(s, absent_copy: int | None) -> None:
        """One student with no scanned copy: name and ID, the Absent switch, Make a copy."""
        identifier = s["identifier"]
        name = f"{s['first_name']} {s['last_name']}".strip()
        shown_id = g.shown_identifier(identifier)
        with ui.card().classes("w-full py-1"):
            with ui.row().classes("w-full items-center gap-3 no-wrap"):
                ui.icon(
                    "person_off" if absent_copy is not None else "schedule",
                    color="negative" if absent_copy is not None else "orange-9",
                    size="sm",
                )
                label = name + (f" · {shown_id}" if shown_id else "")
                ui.label(label).classes("truncate min-w-0").tooltip(label)
                if absent_copy is not None:
                    ui.label(f"absent · copy {absent_copy}").classes(
                        "text-sm text-negative shrink-0 whitespace-nowrap"
                    )
                ui.space()
                ui.switch(
                    "Absent",
                    value=absent_copy is not None,
                    on_change=lambda e, identifier=identifier: absent_without_scan(identifier, e.value),
                ).props("dense color=negative").classes("shrink-0").tooltip(
                    "The student did not come: 0% in Results, the export and Aggregate, on their own copy, "
                    "an unused one or the next number"
                ).mark(f"absent-noscan-{identifier}")
                make = ui.button(
                    "Make a copy",
                    icon="note_add",
                    on_click=lambda identifier=identifier: late_dialog(locked=identifier),
                ).props("flat dense no-caps no-wrap").classes("shrink-0").mark(f"make-copy-{identifier}")
                if absent_copy is not None:
                    make.disable()
                    make.tooltip("Switch Absent off first")
                else:
                    make.tooltip("The student sits the exam later: a copy for them (the dialog of late students)")

    def absent_without_scan(identifier: str, on: bool) -> None:
        try:
            extrastudents.set_absent_without_scan(
                db(), CTX.work.parent.parent, identifier, on
            )
        except ValueError as e:   # only a refusal is announced: the card shows the copy used
            ui.notify(str(e), type="warning")
        students_changed()

    def unassigned_dialog(students: list) -> None:
        """The class list's students that no confirmed sheet belongs to (yet)."""
        with (
            ui.dialog() as dialog,
            ui.card()
            .classes("gap-2")
            .style("min-width: 22rem; max-width: 92vw"),
        ):
            ui.label(
                f"{len(students)} student{'s' * (len(students) > 1)} not yet assigned to a copy"
            ).classes("text-lg font-bold")
            with ui.column().classes("gap-0 max-h-[60vh] overflow-auto w-full"):
                for s in students:
                    ui.label(
                        f"{s['last_name']} {s['first_name']}".strip().upper()
                        + (
                            f"  ({g.shown_identifier(s['identifier'])})"
                            if g.shown_identifier(s["identifier"])
                            else ""
                        )
                    ).classes("text-sm")
            with ui.row().classes("w-full justify-end"):
                ui.button("Close", on_click=dialog.close).props("flat")
        open_once(dialog)

    def remove_late(identifier: str, event) -> None:
        """The chip's cross: forget the extra student (not while a confirmed copy belongs to them)."""
        if event.value:
            return
        try:
            extrastudents.remove_extra(db(), identifier)
        except ValueError as e:
            ui.notify(str(e), type="warning")
        students_changed()  # the students offered on every card

    def late_dialog(locked: str | None = None) -> None:
        """A student who sits the exam later: picked from the class list or typed in (first name, last name and
        ID, each a combo box with the names already known), then what to do about their copy. `locked`: a class
        list student given by Make a copy (Without a scanned copy): picked, and the picker and fields not editable.
        """
        store = db()
        folder = CTX.work.parent.parent
        # not the students who already have a confirmed copy: they came, nothing is late for them
        taken = {
            r["identifier"]
            for r in store.db.execute(
                "SELECT identifier FROM sheets WHERE status = 'confirmed' AND identifier IS NOT NULL"
            )
        }
        free = [s for s in students if s["identifier"] not in taken]
        names = {
            f: sorted(
                {
                    s[f]
                    for s in free
                    if s[f] and not s[f].startswith(g.NO_ID)
                }
            )
            for f in ("first_name", "last_name", "identifier")
        }
        by_id = {s["identifier"]: s for s in free}
        # the printed copies nobody used: {copy: label}, the student's name if printed with one
        # only the copies printed without a name: one with a name is a student's, who may still come
        unused = {
            c: f"Copy {c}"
            for c, n in extrastudents.unused_copies(store, folder)
            if not n
        }
        with (
            context.client.layout,  # not inside the list: its redraw would delete the dialog in use
            ui.dialog() as dialog,
            ui.card()
            .classes("gap-2")
            .style("min-width: 26rem; max-width: 92vw"),
        ):
            ui.label("Add a student for a late exam").classes(
                "text-lg font-bold"
            )
            fields: dict = {}
            printed_copy: dict = {}
            if listed:
                pick = (
                    ui.select(
                        {k: v for k, v in options.items() if k in by_id},
                        with_input=True,
                        clearable=True,
                        label="From the class list",
                    )
                    .classes("w-full")
                    .mark("late-pick")
                )

                def picked(e) -> None:
                    s = by_id.get(e.value)
                    printed = (
                        extrastudents.printed_copy_of(db(), e.value)
                        if s
                        else None
                    )
                    # a copy was printed with this student's name: only the way to print it again is offered
                    named_box.set_visibility(printed is not None)
                    rest.set_visibility(printed is None)
                    add_button.set_visibility(printed is None)
                    use_button.set_visibility(printed is not None)  # only here: the student has a printed copy
                    if s:  # the fields hold the student (hidden when a copy was printed)
                        for f in fields:
                            fields[f].set_value(s[f])
                    elif not e.value:  # the picker was cleared (its cross): the typed fields are emptied too
                        for f in fields:
                            fields[f].set_value("")
                    if printed is not None:
                        named_text.set_text(
                            f"A copy was created for this student (copy {printed}).\n"
                            "If you need to print it again, open the file:"
                        )
                        printed_copy["n"] = printed

                pick.on_value_change(picked)
                with ui.column().classes("w-full gap-1") as named_box:
                    named_text = ui.label().classes("text-sm whitespace-pre-line")   # the line break of the text
                    ui.button(
                        "Open copy", icon="file_open", on_click=lambda: reprint_one()
                    ).props("flat dense").tooltip(
                        "Open the PDF of this copy"
                    ).mark("late-open-copy")
                named_box.set_visibility(False)
            with ui.column().classes("w-full gap-2") as rest:
                if listed:
                    ui.label(
                        "Not in the class list? Type the student below."
                    ).classes("text-sm text-grey-8")
                for f, label in (
                    ("first_name", "First name"),
                    ("last_name", "Last name"),
                    ("identifier", "ID"),
                ):
                    fields[f] = (
                        ui.input(label, autocomplete=names[f])
                        .classes("w-full")
                        .mark(f"late-{f}")
                    )
                ui.label("Their copy").classes("font-bold mt-2")
                # the choices: a printed copy nobody used (only if there is one), or a new copy
                choice = (
                    ui.radio(
                        {
                            **(
                                {"existing": "Use an existing copy not used yet"}
                                if unused
                                else {}
                            ),
                            "new": "Make a new copy for them",
                        },
                        value="existing" if unused else "new",
                    )
                    .classes("w-full")
                    .mark("late-choice")
                )
                with ui.row().classes("w-full items-center gap-2 no-wrap") as existing_row:
                    existing = (
                        ui.select(
                            unused,
                            value=min(unused) if unused else None,  # the lowest number by default
                            label="Available copies",
                        )
                        .classes("grow")
                        .mark("late-existing")
                    )
                    ui.button(
                        "Open copy",
                        icon="file_open",
                        on_click=lambda: reprint_one(existing.value),
                    ).props("flat dense").tooltip(
                        "Open the PDF of this copy"
                    ).mark("late-open-existing")
                existing_row.bind_visibility_from(
                    choice, "value", backward=lambda v: v == "existing"
                )

            def reprint_one(copy: int | None = None) -> None:
                """A printed copy (by default the one printed with the picked student's name), alone in a PDF,
                opened."""
                copy = copy or printed_copy["n"]
                made = extrastudents.made_pdf(db(), folder, copy)  # a copy made here has its own PDF
                if made:
                    open_path(made)
                    return
                out = folder / EXPORT / (
                    CTX.layout.path.name.removesuffix(".omr.csv")
                    + f"_copy_{copy}.pdf"
                )
                try:
                    extrastudents.reprint_pdf(folder, [copy], out)
                except ValueError as err:
                    ui.notify(str(err), type="warning")
                    return
                open_path(out)

            def values() -> tuple[str, str, str]:
                return tuple(
                    (fields[f].value or "")
                    for f in ("first_name", "last_name", "identifier")
                )

            def go() -> None:
                first, last, identifier = values()
                try:
                    if choice.value == "new":
                        start_new_copy(first, last, identifier, folder)
                        dialog.close()
                        return
                    # an existing copy: confirmed for the student when it is scanned (Read)
                    extrastudents.add_extra(db(), first, last, identifier, existing.value)
                except ValueError as e:
                    ui.notify(str(e), type="warning")
                    return
                # closing the dialog deletes it with this button (`open_once`): what needs the button's
                # context (the notification) is done first, the dialog is closed last
                students_changed()
                ui.notify(
                    f"Added: copy {existing.value} is theirs, identified when it is scanned"
                )
                dialog.close()

            def use_empty() -> None:
                """No copy to scan: an empty copy of the exam goes to the scans folder, for this student."""
                first, last, identifier = values()
                try:
                    copy, _ = extrastudents.use_empty_copy(
                        db(), folder, CTX.layout, first, last, identifier
                    )
                except ValueError as err:
                    ui.notify(str(err), type="warning")
                    return
                students_changed()
                # an empty copy needs no model: Read, with no identification, only aligns it and cuts its
                # answers (the files already read are skipped), and confirms the student for it
                run_step(
                    "Empty copy",
                    scan_and_read(folder, read_class_list(folder), False),
                    lambda: (
                        students_changed(),
                        ui.notify(f"Empty copy {copy} ready for {first} {last}: grade it in Grading"),
                    ),
                )
                dialog.close()

            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=dialog.close).props("flat")
                use_button = (
                    ui.button("Use existing copy", icon="insert_drive_file", on_click=use_empty)
                    .props("outline")
                    .tooltip(
                        "The student has no copy to scan: an empty copy of the exam, marked ADDED copy, "
                        "goes to the scans folder and is read at once, ready to grade for them"
                    )
                    .mark("late-use-empty")
                )
                use_button.set_visibility(False)  # shown with the student's printed copy only
                add_button = (
                    ui.button("Add", icon="person_add", on_click=go)
                    .props("color=positive")
                    .mark("late-add")
                )
            # Make a copy (Without a scanned copy): the student given, nothing to edit; after the buttons,
            # whose visibility `picked` sets
            if locked and listed and locked in by_id:
                pick.set_value(locked)   # fills the fields (`picked`)
                pick.disable()
                for f in fields.values():
                    f.disable()
        open_once(dialog)

    def start_new_copy(first: str, last: str, identifier: str, folder) -> None:
        """Make the student's copy (a one-copy PDF to print), with a progress bar."""
        if not (first or last) or not identifier:
            raise ValueError("write the student's name and ID")
        made: dict = {}

        def work(log, progress) -> None:
            store = Store(CTX.work)
            try:
                made["copy"], made["pdf"] = extrastudents.new_copy_pdf(
                    store, folder, CTX.layout, first, last, identifier, progress
                )
            finally:
                store.close()

        def after() -> None:
            students_changed()
            # the copy was made: where it is, and the PDF to print (not opened by itself)
            with (
                context.client.layout,
                ui.dialog() as dialog,
                ui.card()
                .classes("gap-2")
                .style("min-width: 24rem; max-width: 92vw"),
            ):
                ui.label("New copy created").classes("text-lg font-bold")
                ui.label(
                    f"A new copy (copy {made['copy']}) was created for {first} {last}.\n"
                    "Print it for the student: they are identified when it is scanned."
                ).classes("text-sm whitespace-pre-line")
                with ui.row().classes("w-full justify-end"):
                    ui.button("Close", on_click=dialog.close).props("flat")
                    ui.button(
                        "Open copy",
                        icon="file_open",
                        on_click=lambda: open_path(made["pdf"]),
                    ).props("color=primary").mark("late-new-open")
            open_once(dialog)

        run_step("New copy", work, after)

    def big_crop(src: str, copy: int) -> None:
        """The name crop larger, in a dialog (Close or Escape)."""
        with (
            ui.dialog() as dialog,
            ui.card().classes("gap-2").style("width: 1100px; max-width: 92vw"),
        ):
            ui.label(f"Copy {copy}: name and identifier").classes(
                "text-lg font-bold"
            )
            ui.image(src).classes("w-full border")
            with ui.row().classes("w-full justify-end"):
                ui.button("Close", on_click=dialog.close).props("flat")
        open_once(dialog)

    def sheet_card(store, copy: int, note: str, taken: dict) -> None:
        """One sheet: the name crop, what the model read, the student to confirm (a confirmed
        sheet: one line, unless opened with Show)."""
        s = g.sheet(store, copy)
        status = s["status"] if s else "unidentified"
        settled = status in ("confirmed", "unassigned")
        if settled and copy not in shown:
            confirmed_row(store, copy, s)
            return
        # the name crop on top, what to check and confirm below it
        with ui.card().classes("w-full gap-1"):
            with ui.row().classes("w-full items-center gap-2 no-wrap"):
                ui.label(f"Copy {copy}").classes("text-lg font-bold")
                ui.badge(status, color=ID_COLOR.get(status, "grey"))
                if copy in store.absent_copies():
                    ui.icon("person_off", color="negative", size="sm").tooltip(
                        "Absent: scores 0%"
                    ).mark(f"absent-icon-{copy}")
                match_stars(store, copy, s)
                if settled:
                    ui.space()
                    ui.button(
                        "Hide",
                        icon="expand_less",
                        on_click=lambda copy=copy: (
                            shown.discard(copy),
                            sheet_list.refresh(),
                        ),
                    ).props("flat dense")
            src = id_image(copy)
            if src:
                ui.image(src).classes(
                    "w-full max-w-[640px] border cursor-pointer"
                ).on(
                    "click", lambda src=src, copy=copy: big_crop(src, copy)
                ).tooltip(
                    "Click to enlarge"
                )
            else:
                ui.label("page 1 missing").classes("text-negative")
            if note:
                ui.label(note).classes("text-sm text-orange-9")
            reading = (
                store.db.execute(
                    "SELECT * FROM id_readings WHERE id = ?", (s["reading_id"],)
                ).fetchone()
                if s and s["reading_id"]
                else None
            )
            if reading:
                ui.label(
                    f"Read: {reading['first_name']} {reading['last_name']} · {reading['identifier']}"
                ).classes("text-sm text-grey-8")
            if not listed:
                typed_student(store, copy, s, reading, status)
                return
            cands = g.candidates(store, copy)
            free = lambda identifier: taken.get(identifier, copy) == copy
            cand_opts = {
                c["identifier"]: f"{c['first_name']} {c['last_name']}".upper()
                + f"  ({match_percent(c['distance'])}%)"
                for c in cands
                if free(c["identifier"])
            }
            current = s["identifier"] if s and s["identifier"] else None
            if current and current not in cand_opts and current not in options:
                current = None
            absent_switch, blank = status_switches(
                copy, status, copy in store.absent_copies()
            )
            # the switch confirms at once: the sheet is blank (its student is freed for the other cards), or back
            blank.on_value_change(
                lambda e, copy=copy: assign(copy) if e.value else undo(copy)
            )
            with ui.row().classes("w-full items-center gap-2 no-wrap"):
                select = ui.select(
                    {
                        **cand_opts,
                        **{
                            k: v
                            for k, v in options.items()
                            if k not in cand_opts and free(k)
                        },
                    },
                    value=current if current and free(current) else None,
                    with_input=True,
                    label="Best Matching student",
                ).classes("grow font-bold")
                if settled:
                    ui.button(
                        "Undo", on_click=lambda copy=copy: undo(copy)
                    ).props("flat")
                select.bind_enabled_from(
                    blank, "value", backward=lambda v: not v
                )
                absent_switch.on_value_change(
                    lambda e, copy=copy, select=select, status=status, sw=absent_switch: absent(
                        copy, e.value, sw, status != "confirmed", select.value
                    )
                )
                ui.button(
                    "Confirm",
                    icon="check",
                    on_click=lambda copy=copy, select=select, blank=blank: (
                        assign(copy)
                        if blank.value
                        else confirm(copy, select.value)
                    ),
                ).props("color=positive")

    def typed_student(store, copy: int, s, reading, status: str) -> None:
        """Without a class list: first name, last name and ID to type, filled with the confirmed
        student or what the model read; the other readings as suggestions."""
        who = (
            g.student(store, s["identifier"]) if s and s["identifier"] else None
        )
        # suggestions while typing: what the model read on any sheet, and the students typed in
        names = {
            f: sorted(
                {
                    r[f]
                    for r in store.db.execute(
                        f"SELECT {f} FROM id_readings WHERE ok = 1 "
                        f"UNION SELECT {f} FROM students"
                    )
                    if r[f] and not r[f].startswith(g.NO_ID)
                }
            )
            for f in ("first_name", "last_name", "identifier")
        }
        start = (
            {
                "first_name": who["first_name"],
                "last_name": who["last_name"],
                "identifier": g.shown_identifier(who["identifier"]),
            }
            if who
            else (
                {
                    f: reading[f] or ""
                    for f in ("first_name", "last_name", "identifier")
                }
                if reading
                else {}
            )
        )
        fields = {
            f: ui.input(
                label, value=start.get(f, ""), autocomplete=names[f]
            ).classes("w-full")
            for f, label in (
                ("first_name", "First name"),
                ("last_name", "Last name"),
                ("identifier", "ID (optional)"),
            )
        }
        others = store.db.execute(
            """SELECT DISTINCT first_name, last_name, identifier FROM id_readings
                                     WHERE copy = ? AND ok = 1 ORDER BY id DESC""",
            (copy,),
        ).fetchall()
        for r in others:
            values = {f: r[f] or "" for f in fields}
            if any(values.values()) and values != {
                f: fields[f].value for f in fields
            }:
                ui.button(
                    f"Use: {values['first_name']} {values['last_name']} · {values['identifier']}",
                    on_click=lambda values=values: [
                        fields[f].set_value(v) for f, v in values.items()
                    ],
                ).props("flat dense no-caps").classes("text-sm")
        absent_switch, blank = status_switches(
            copy, status, copy in store.absent_copies()
        )
        absent_switch.on_value_change(
            lambda e, copy=copy, status=status, sw=absent_switch: absent(
                copy,
                e.value,
                sw,
                status != "confirmed",
                None,
                lambda: g.confirm_typed_student(
                    db(),
                    copy,
                    *(
                        fields[f].value or ""
                        for f in ("first_name", "last_name", "identifier")
                    ),
                ),
            )
        )
        # the switch confirms at once: the sheet is blank (its student is freed for the other cards), or back
        blank.on_value_change(
            lambda e, copy=copy: assign(copy) if e.value else undo(copy)
        )
        for f in fields.values():
            f.bind_enabled_from(blank, "value", backward=lambda v: not v)
        with ui.row().classes("items-center"):
            ui.button(
                "Confirm",
                icon="check",
                on_click=lambda: (
                    assign(copy)
                    if blank.value
                    else confirm_typed(
                        copy,
                        *(
                            fields[f].value or ""
                            for f in ("first_name", "last_name", "identifier")
                        ),
                    )
                ),
            ).props("color=positive")
            if status in ("confirmed", "unassigned"):
                ui.button("Undo", on_click=lambda: undo(copy)).props("flat")

    def confirm_typed(
        copy: int, first_name: str, last_name: str, identifier: str
    ) -> None:
        try:
            g.confirm_typed_student(
                db(), copy, first_name, last_name, identifier
            )
        except ValueError as e:
            ui.notify(str(e), type="warning")
            return
        shown.discard(copy)  # back to one line
        sheet_list.refresh()

    def confirm(copy: int, identifier: str | None) -> None:
        if not identifier:
            ui.notify("Choose a student first")
            return
        g.confirm_student(db(), copy, identifier)
        shown.discard(copy)  # back to one line
        sheet_list.refresh()

    def absent(
        copy: int,
        on: bool,
        switch,
        needs_student: bool,
        chosen: str | None,
        typed=None,
    ) -> None:
        """The Absent switch: the student of the sheet did not come. A sheet not confirmed yet is confirmed first
        with the student of its card (selected, or typed); without one the switch goes back off.
        """
        if on and needs_student:
            try:
                if typed is not None:
                    typed()
                elif chosen:
                    g.confirm_student(db(), copy, chosen)
                else:
                    raise ValueError("Choose a student first")
            except ValueError as e:
                ui.notify(str(e), type="warning")
                switch.set_value(False)
                return
        g.set_absent(db(), copy, on)
        if on:
            shown.discard(copy)  # back to one line
        sheet_list.refresh()

    def assign(copy: int) -> None:
        g.assign_none(db(), copy)
        shown.discard(copy)  # back to one line
        sheet_list.refresh()

    def undo(copy: int) -> None:
        g.unconfirm_student(db(), copy)
        sheet_list.refresh()

    on_job_end(
        lambda: sheet_list.refresh()
    )  # a first page filed in Flags, identified meanwhile
    step_dialog(
        [], close_after=0.2, every=0.2, show_button=False
    )  # the progress of a new copy (short)
    sheet_list()
