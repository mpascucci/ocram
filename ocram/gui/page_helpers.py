"""Small helpers used by two or more pages: remembered display choices, the swipe help, the model job runner
(`start_job`) with the transcription and comment suggestions, the dialog filing an unrecognised page, and the
page thumbnails."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import cv2
from nicegui import background_tasks, run, ui

from .. import grading as g, stats, snapshot
from ..align import crop_mm
from ..assist import raw_suggestion, suggest_comment, suggest_sketch_comment, transcribe
from ..examfolder import exam_folder_of
from ..ident import estimate_timeout
from ..read import identify_again, read_copy
from ..footer import PROMPT as FOOTER_PROMPT, SCHEMA as FOOTER_SCHEMA, footer_crop, parse, save_footer
from ..ollama import OllamaCancelled, OllamaError, OllamaTimeout
from ..scanio import read_png, write_png
from ..store import Store
from . import settings
from .common import open_once, open_path
from .settings import NO_IDENT_MODEL, QUALITY
from .app import claim_model, CTX, db, media
from .answer_views import gaps_answer, page_mode, row_mode, View, views_of
from . import app as A


HEAD_MM, FOOT_MM = 75, 30   # header (name) and footer (QR code, copy number) shown in the page dialog


def page_crops(row) -> tuple[str, str] | None:
    """Header and footer of an aligned scanned page, as images for the dialog."""
    path = CTX.work / row["image"]
    if not row["aligned"] or not path.exists():
        return None
    img = read_png(path)
    w, h = CTX.layout.width, CTX.layout.height
    out = CTX.work / "gui" / "assign"
    head, foot = out / f"p{row['id']:04d}_head.png", out / f"p{row['id']:04d}_foot.png"
    write_png(head, crop_mm(img, 0, 0, w, HEAD_MM))
    write_png(foot, crop_mm(img, 0, h - FOOT_MM, w, FOOT_MM))
    return media(head), media(foot)


def footer_note(reading: str | None) -> str:
    """What the model read on the footer of a page not recognised (pages.footer)."""
    if reading is None:
        return "Footer not read by the model yet."
    if not reading:
        return "The model found no copy and page on the footer."
    copy, page = reading.split("/")
    return f"The model read on the footer: copy {copy}, page {page} (suggested below)."


def read_now(copy: int | None) -> None:
    """Read a copy at once (bubbles, answer crops) after one of its pages changed in Flags, with
    the bubble thresholds of the print calibration recorded in the snapshot, as Read does."""
    if copy is None:
        return
    thresholds = snapshot.info(snapshot.current(exam_folder_of(CTX.work))).get("print", {}).get("bubbles")
    read_copy(db(), CTX.layout, copy, thresholds)


def read_note(copy: int, page: int) -> str:
    """What the confirmation says about reading a page just filed under (copy, page); a first
    page: its student is identified at once, by the local model in the background."""
    if page != 1:
        return f"Copy {copy} read again."
    if g.sheet(db(), copy) and g.sheet(db(), copy)["status"] == "confirmed":
        return f"Copy {copy} read again (its student was already confirmed)."
    if not CTX.settings["ident_model"]:
        return f"Copy {copy} read again. No identification model is chosen (Settings): its student is not identified."
    job = claim_model("ident", f"copy {copy}", 1)
    if not job:
        return f"Copy {copy} read again. Its student is identified at the next Read (Scan and read)."
    background_tasks.create(identify_now(job, copy))
    return f"Copy {copy} read again. Its student is being identified (local model: see the header)."


async def identify_now(job: dict, copy: int) -> None:
    """The identification alone (`read.identify_again`) after `copy`'s first page changed, in a
    thread with its own store connection."""
    work, layout, s = CTX.work, CTX.layout, CTX.settings

    def task() -> None:
        store = Store(work)
        try:
            identify_again(store, layout, [copy], A.ollama("ident"), s["ident_model"], settings.ident_fallback(s),
                           id_timeouts=settings.ident_timeouts(s))
        finally:
            store.close()
    try:
        await run.io_bound(task)
        job["done"] = 1
    except OllamaCancelled:
        job["cancel"] = True
    except OllamaTimeout:
        job["error"] = "timed out"
    except (OllamaError, ValueError):
        job["error"] = "model not available"
    finally:
        job["running"] = False


def assign_dialog(page_id: int, done) -> None:
    """Say which copy and page a scanned page is, or leave it out. `done()` after saving."""
    store = db()
    row = g.scanned_page(store, page_id)
    n_pages = CTX.layout.n_pages
    file = Path(row["file"])
    suggested = g.suggest_assignment(store, page_id, n_pages)
    with ui.dialog() as dialog, ui.card().classes("w-full max-w-5xl"):
        ui.label("Which copy and page is this?").classes("text-lg font-bold")
        flags = store.db.execute("SELECT message FROM flags WHERE page_id = ?", (page_id,)).fetchall()
        for f in flags:
            ui.label(f["message"]).classes("text-sm text-orange-9")
        with ui.row().classes("items-center gap-2"):
            ui.label(f"Page {row['idx'] + 1} of {file.name}").classes("text-sm")
            def open_page() -> None:
                """This page only: its image (as the flag's Open does), else, with none, the scan file."""
                image = CTX.work / row["image"] if row["image"] else None
                if image and image.exists():
                    open_path(image)
                elif file.exists():
                    open_path(file)
                else:
                    ui.notify(f"{file} is no longer there", type="warning")
            ui.button("Open the page", icon="file_open", on_click=open_page).props("flat dense") \
                .tooltip("This page of the scan file, as an image")
        crops = page_crops(row)
        if crops:
            ui.label("Header (the student's name)").classes("text-xs text-grey-8")
            ui.image(crops[0]).classes("w-full border")
            ui.label("Footer (QR code; copy and page printed in the middle)").classes("text-xs text-grey-8")
            ui.image(crops[1]).classes("w-full border")
            with ui.row().classes("items-center gap-2"):
                read_label = ui.label(footer_note(row["footer"])).classes("text-sm")
                read_button = ui.button("Read the footer", icon="smart_toy",
                                        on_click=lambda: read_again()).props("flat dense")
        else:
            ui.label("The page has no corner markers, so it can't be aligned and read: it can only be ignored. "
                     "If it is a page of the exam, scan it again (open the scan file to see it).").classes("text-sm")

        async def read_again() -> None:
            """The model reads the footer again; what it finds goes into Copy and Page."""
            if not CTX.settings["ident_model"]:
                ui.notify(NO_IDENT_MODEL, type="warning")
                return
            job = claim_model("footer", f"page {row['idx'] + 1} of {file.name}", 1)
            if not job:
                return
            read_button.props("loading")
            try:
                image = footer_crop(read_png(CTX.work / row["image"]), CTX.layout)
                raw, _ = await run.io_bound(A.ollama("ident").chat_image, CTX.settings["ident_model"], FOOTER_PROMPT,
                                            image, FOOTER_SCHEMA)
                found = parse(raw, n_pages)
                save_footer(db(), page_id, found)
                job["done"] = 1
                read_label.set_text(footer_note(f"{found[0]}/{found[1]}" if found else ""))
                if found and found[0] in choices:
                    ignore.set_value(False)
                    copy.set_value(found[0])
                    page.set_value(found[1])
            except OllamaCancelled:
                job["cancel"] = True
            except OllamaError as e:
                job["error"] = "model not available"
                ui.notify(f"Model not available: {e}", type="negative")
            finally:
                job["running"] = False
                read_button.props(remove="loading")

        ignore = ui.checkbox("Ignore this page (not part of the exam, or a scan to discard)",
                             # the choice saved, if any; a page not aligned (no crops) suggested ignored
                             value=row["status"] == "ignored" or (not crops and row["copy"] is None))
        with ui.column().classes("gap-1 w-full").bind_visibility_from(ignore, "value", backward=lambda v: not v):
            choices = g.copy_choices(store)
            with ui.row().classes("items-center gap-4"):
                # by student (type to search a name), the copy number in front
                copy = ui.select(choices, label="Copy (student)", with_input=True,
                                 value=suggested[0] if suggested and suggested[0] in choices else None
                                 ).classes("w-96")
                page = ui.select(list(range(1, n_pages + 1)), label="Page",
                                 value=suggested[1] if suggested else None).classes("w-32")
            missing = g.missing_pages(store)
            if missing:
                ui.label("Missing pages: " + ", ".join(f"copy {c} page {p}" for c, p in missing[:20])
                         + (" ..." if len(missing) > 20 else "")).classes("text-xs text-grey-8")

            @ui.refreshable
            def about() -> None:
                if not copy.value:
                    return
                c = int(copy.value)
                ui.label(g.copy_summary(db(), c, n_pages)).classes("text-sm")
                taken = db().db.execute("""SELECT 1 FROM pages WHERE copy = ? AND page = ? AND id != ?
                                           AND status != 'ignored'""", (c, page.value, page_id)).fetchone()
                if taken:
                    ui.label(f"Copy {c} page {page.value} already has a scan: both will be flagged as duplicates "
                             "until you ignore one.").classes("text-sm text-orange-9")
            about()
            copy.on_value_change(about.refresh)
            page.on_value_change(about.refresh)

        def save() -> None:
            s = db()
            footer = s.db.execute("SELECT footer FROM pages WHERE id = ?", (page_id,)).fetchone()["footer"]
            unfiled = None   # the copy of a page filed by hand and now ignored: read again without it
            if ignore.value:
                before = s.db.execute("SELECT copy, assigned FROM pages WHERE id = ?", (page_id,)).fetchone()
                if before["assigned"] == "manual" and before["copy"] is not None:
                    unfiled = before["copy"]
                    s.unfile_page(page_id)   # no longer a scan of that page: no duplicate left
                s.ignore_page(page_id)
                stats.record(s, "flag", flag_kind="unrecognised", action="ignored", footer=bool(footer))
                what = "ignored"
            else:
                if not copy.value or not page.value:
                    ui.notify("Choose the copy and the page", type="warning")
                    return
                if s.db.execute("SELECT status FROM pages WHERE id = ?", (page_id,)).fetchone()["status"] == "ignored":
                    s.ignore_page(page_id, False)
                s.set_page(page_id, int(copy.value), int(page.value), assigned="manual")
                # as_footer: filed where the model's reading of the footer suggested (the tool's proposal)
                stats.record(s, "flag", flag_kind="unrecognised", action="filed", footer=bool(footer),
                             as_footer=footer == f"{int(copy.value)}/{page.value}")
                what = f"filed as copy {int(copy.value)} page {page.value}"
            s.recompute_page_flags(n_pages)
            if not ignore.value:   # used at once: no Read needed
                read_now(int(copy.value))
                what += ". " + read_note(int(copy.value), int(page.value))
            elif unfiled is not None:   # the copy's own scan of that page is read again
                read_now(unfiled)
            # before closing: the closed dialog is deleted, and the notification needs its context
            ui.notify(f"Page {what}", type="positive", multi_line=True)
            dialog.close()
            done()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancel", on_click=dialog.close).props("flat")
            ui.button("Save", icon="save", on_click=save).props("color=primary")
    open_once(dialog)


THUMB_PX = 140   # width of the page thumbnails in Flags (shown at half: sharp on high-density screens)


def thumbnail(image: Path) -> str:
    """URL of a small copy of a page image (made once, in the work folder's gui/thumbs/)."""
    rel = image.resolve().relative_to(CTX.work.resolve()).as_posix().replace("/", "_")
    out = CTX.work / "gui" / "thumbs" / rel
    if not out.exists() or out.stat().st_mtime < image.stat().st_mtime:
        img = read_png(image)
        h = round(img.shape[0] * THUMB_PX / img.shape[1])
        write_png(out, cv2.resize(img, (THUMB_PX, h), interpolation=cv2.INTER_AREA))
    return media(out)


def weight_change(it: g.Item, weight: float, apply: Callable[[bool], None], cancel: Callable[[], None]) -> None:
    """A new weight for an item (Overview, Grading): applied at once without manual scores; with
    some, the corrector chooses: rescale them (apply(True)), keep them, at most the new weight
    (apply(False)), or cancel."""
    copies = g.manual_copies(db(), it)
    if not copies:
        apply(False)
        return
    over = sum(1 for c in copies if g.manual_score(db(), c, it) > weight)
    with ui.dialog().props("persistent") as d, ui.card().classes("w-[36rem] max-w-full"):
        ui.label(f"Change the weight of {it.label} from {it.weight:g} to {weight:g}?").classes("text-lg font-bold")
        ui.label(f"{len(copies)} {'copy has' if len(copies) == 1 else 'copies have'} a manual score for this item: "
                 + ", ".join(map(str, copies)) + ".")
        if over:
            ui.label(f"Without rescaling, {over} of them will be capped at {weight:g}.").classes("text-warning")
        with ui.row().classes("w-full"):
            ui.space()
            ui.button("Cancel", on_click=lambda: (d.close(), cancel())).props("flat")
            ui.button("Just change the weight", on_click=lambda: (d.close(), apply(False))).props("outline")
            if it.weight:
                ui.button("Rescale the manual scores", icon="bolt", on_click=lambda: (d.close(), apply(True))) \
                    .props("color=primary").tooltip(f"Each one × {weight / it.weight:g}")
    open_once(d)


async def transcription_of(copy: int, it: g.Item, view: View, again: bool = False,
                           times: list[float] | None = None) -> str:
    """Transcription of one answer area, made now (with the chosen model and image quality) if missing;
    a fill the gaps: each gap's (made if missing), one line per gap (gaps_answer). `times`: the seconds
    of this question's answers made so far in a batch; with the automatic timeout, once there are enough of
    them the request's timeout is estimated from them (ident.estimate_timeout, even below the configured
    one) and the new time is added."""
    if view.gaps:
        for gap in view.gaps:
            await transcription_of(copy, it, gap, again, times)
        return gaps_answer(copy, it, view)
    t = None if again else g.transcription(db(), copy, it, view.n)
    if t is None:
        model = CTX.settings["transcribe_model"]
        client = A.ollama("transcribe")
        if times is not None and CTX.settings["transcribe_auto_timeout"]:
            client.timeout = estimate_timeout(times, client.timeout)   # the configured one until 3 answers
        t, seconds, version = await run.io_bound(transcribe, client, model,
                                                 read_png(view.image), QUALITY[CTX.settings["quality"]],
                                                 CTX.settings["transcribe_language"])
        g.save_transcription(db(), copy, it, view.n, t, model, version, seconds)
        if times is not None:
            times.append(seconds)
    return t


async def generate_comment(copy: int, it: g.Item, view: View, answer_text: str | None = None) -> tuple[str, str]:
    """Comment from the local model for one answer area, saved in its comment box:
    (comment, transcription it was based on). On `answer_text` if given, else on the saved
    transcription (made now if missing). A sketch: from its image, with the transcription
    model and image size (a vision model), and the comment settings otherwise."""
    if view.sketch:
        model = CTX.settings["transcribe_model"]
        sug, _, correct = await run.io_bound(suggest_sketch_comment, A.ollama("comment"), model, it,
                                             read_png(view.image), QUALITY[CTX.settings["quality"]])
        g.set_draft(db(), copy, it, view.n, sug, suggestion=(model, raw_suggestion(sug, correct)))
        return sug, ""
    if answer_text is None:
        answer_text = await transcription_of(copy, it, view)
    target = it
    all_views = views_of(copy, it)
    if view.gaps:   # a fill the gaps: the model sees each gap's answer and solution
        target = replace(it, solution="\n".join(f"gap {k}: {s}" for k, (_, s) in enumerate(it.areas, 1)))
    elif row_mode(it, all_views) and not page_mode(it, all_views):   # (answer pages: the whole question and solution)
        # one blank of a list: the model sees that line and its own solution
        prompt, solution = it.areas[view.n - 1]
        target = replace(it, text=f"{it.text}\n\nThis answer is for: {prompt}", solution=solution)
    model = CTX.settings["comment_model"]
    sug, _, correct = await run.io_bound(suggest_comment, A.ollama("comment"), model, target, answer_text)
    g.set_draft(db(), copy, it, view.n, sug, suggestion=(model, raw_suggestion(sug, correct)))
    return sug, answer_text


def start_job(what: str, items: list[g.Item], label: str) -> None:
    """Background model job over every student's answers to `items`: "transcribe" the
    answers not transcribed yet, or "comment" (fill the comment box of) the answers
    not commented yet. One job at a time; it can be cancelled between two answers."""
    job = claim_model(what, label, batch=True)
    if not job:
        return

    def todo() -> list:
        store = db()
        out = []
        for it in items:
            for c in store.graded_copies():
                if not g.crops_of(store, c, it):     # multiple choice, missing page
                    continue
                if what == "comment" and g.is_commented(store, c, it):
                    continue
                views = views_of(c, it)
                if what == "comment" and page_mode(it, views):
                    views = views[-1:]   # answer pages: one comment, on the last page, from every page
                out += [(c, it, v) for v in views
                        if what == "comment" or (not v.sketch and any(
                            g.transcription(store, c, it, x.n) is None for x in v.gaps or [v]))]
        return out

    async def work() -> None:
        try:
            answers = await run.io_bound(todo)
            job["total"] = len(answers)
            times: dict[str, list[float]] = {}   # the seconds of each question's answers made so far: its own timeout
            for c, it, v in answers:
                if job["cancel"]:
                    break
                try:
                    if what == "transcribe":
                        await transcription_of(c, it, v, times=times.setdefault(it.key, []))
                    elif not g.draft(db(), c, it, v.n)["text"]:
                        pages = views_of(c, it)
                        if page_mode(it, pages):   # answer pages: the comment is written from every page
                            texts = [await transcription_of(c, it, x) for x in pages if not x.sketch]
                            await generate_comment(c, it, v, "\n\n".join(t.strip() for t in texts if t and t.strip()))
                        else:
                            await generate_comment(c, it, v)
                except OllamaCancelled:
                    break
                except OllamaTimeout:
                    job["timeouts"] += 1   # model too slow: skipped (run again, or raise the timeout)
                job["done"] += 1
        except (OllamaError, ValueError) as e:
            job["error"] = str(e)
        finally:
            job["running"] = False
    background_tasks.create(work())


def settings_select(key: str, label: str, on_change=None) -> ui.select:
    """Selector of a remembered setting with fixed choices (display, quality; ocram/gui/settings.py)."""
    def change(value) -> None:
        if not value or CTX.settings[key] == value:
            return
        CTX.settings[key] = value
        settings.save(CTX.settings)
        if on_change:
            on_change()
    return ui.select(list(settings.CHOICES[key]), value=CTX.settings[key], label=label,
                     on_change=lambda e: change(e.value)).props("dense")


SWIPE_SVG = """<svg viewBox="0 0 260 150" width="260" height="150" style="color: var(--q-primary)">
<g fill="currentColor" opacity="0.85"><circle cx="118" cy="75" r="14"/><circle cx="142" cy="75" r="14"/></g>
<g fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">
<path d="M90 75 H22 M38 59 L22 75 L38 91"/><path d="M170 75 H238 M222 59 L238 75 L222 91"/>
<path d="M130 50 V12 M114 28 L130 12 L146 28"/><path d="M130 100 V138 M114 122 L130 138 L146 122"/></g></svg>"""


def swipe_help() -> None:
    """Grading on a tablet: a dialog on how to swipe with two fingers, unless turned off (Settings)."""
    if not CTX.settings["swipe_help"]:
        return
    with ui.dialog() as dialog, ui.card().classes("items-center text-center gap-2"):
        ui.label("Swipe with two fingers").classes("text-lg font-bold")
        ui.html(SWIPE_SVG)
        ui.label("Sideways: the previous or next answer (swipe left for the next one).") \
            .classes("text-grey-8")
        ui.label("Up or down: the previous or next item (swipe up for the next one).") \
            .classes("text-grey-8")
        again = ui.checkbox("Display this message again in the future", value=True)

        def close() -> None:
            if not again.value:
                remember("swipe_help", False)
            dialog.close()
        ui.button("Got it", on_click=close).classes("mt-2")
    dialog.props("persistent")
    dialog.open()


def remember(key: str, value) -> None:
    """A display choice, remembered in the user settings."""
    CTX.settings[key] = value
    settings.save(CTX.settings)
