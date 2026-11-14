"""The Import Exam dialog (plan/13-conversion.md): used by the Exam editor (questions appended to the
exam being edited) and by the Import tab of Generate's card 2 (a new exam)."""

from pathlib import Path

from nicegui import run, ui

from . import app as A, settings, theme
from .. import convert
from .common import open_once, pick_path
from ..ollama import Ollama, OllamaCancelled, OllamaError

ANSWER_CSS = (".omr-convert-answer .cm-editor { height: 12rem; font-size: 12px; border: 1px solid #e0e0e0; "
              "border-radius: 4px; }")


def convert_dialog(source: Path, on_append, base_text, browse: Path | None = None) -> ui.dialog:
    """Convert an existing exam into the OCRAM syntax (plan/13-conversion.md): a Chat tab (the
    prompts to copy, the syntax guides to download: the user gives the exam to a chat model
    themselves), an Offline model tab (a file or pasted text, an Ollama model chosen and
    remembered, one call), then the answer, shared: pasted or written by the model, Check (the
    review: each question ✓ or ✗ with its reason, built after `base_text()`, the editor's text) and
    Append (`on_append(text)`)."""
    s = A.CTX.settings
    state: dict = {"exam": "", "file": None, "tab": "chat"}
    ui.add_css(ANSWER_CSS)

    with theme.dialog("Import an exam", "xl") as dialog:
        dialog.props("persistent")   # a conversion takes minutes: not lost by a click outside
        with ui.tabs(on_change=lambda e: state.update(tab=e.value)).props("dense no-caps align=left") \
                .classes("w-full") as tab_bar:
            chat_tab = ui.tab("chat", "Chat", icon="forum")
            ui.tab("offline", "Offline model", icon="computer")
        with ui.tab_panels(tab_bar, value=chat_tab).classes("w-full"):
            with ui.tab_panel("chat").classes("p-2 gap-2"):
                with ui.column().classes("gap-0"):
                    for n, step in enumerate(("Copy the prompt into a chat.",
                                 "Give the chat your exam (paste it or attach the file).",
                                 "Paste its answer below."), 1):
                        ui.label(f"{n}. {step}").classes("text-sm")
                with ui.row().classes("items-center gap-6"):
                    with ui.row().classes("items-center gap-1 no-wrap"):
                        ui.label("Reply:").classes("text-sm text-grey-8")
                        ui.toggle({False: "In the chat", True: "As a file"}, value=s["conversion_file"],
                                  on_change=lambda e: (s.update(conversion_file=bool(e.value)), settings.save(s))) \
                            .props("dense no-caps").mark("convert-output") \
                            .tooltip("In the copied prompt: the answer in the chat (one code block to copy), or as a "
                                     "file to download (a .typ file: drop it onto the answer field)")
                    ui.switch("Ask the model to write the solutions", value=s["conversion_solutions"],
                              on_change=lambda e: (s.update(conversion_solutions=bool(e.value)), settings.save(s))) \
                        .classes("text-sm").mark("convert-solutions") \
                        .tooltip("In the copied prompt: a short solution written by the model for every open question "
                                 "and drawing the exam gives none (off: those stay empty)")
                    details = ui.switch("Update the exam's details (course, title, running header, date)", value=True).classes("text-sm") \
                        .mark("convert-details") \
                        .tooltip("The complete prompt asks for the exam's header: on Append, its course, title, "
                                 "running header and date written into the exam's header; the codes of the exam "
                                 "identifier and the rest unchanged")
                for complete, label, tip, use in (
                        (True, "Complete", "Also tables, images, code listings, page breaks: for large "
                                           "online models", "(requires a strong AI chatbot)"),):
                    with ui.row().classes("items-center gap-3 no-wrap"):
                        ui.button("Copy prompt", icon="content_copy",
                                  on_click=lambda c=complete: (ui.clipboard.write(convert.prompt(c, solutions=s["conversion_solutions"],
                                                                                     file=s["conversion_file"])),
                                                               ui.notify("Prompt copied"))) \
                            .props("outline no-caps").classes("w-56").mark(f"copy-{label.lower()}").tooltip(tip)
                        name, _ = convert.guide_file(complete)
                        ui.button(name, icon="download",
                                  on_click=lambda c=complete: ui.download.content(*reversed(convert.guide_file(c)))) \
                            .props("flat dense no-caps").mark(f"guide-{label.lower()}") \
                            .tooltip("The syntax guide alone, as Markdown, to attach to a chat")
                        ui.label(use).classes("text-sm text-grey-8")
            with ui.tab_panel("offline").classes("p-2 gap-2"):
                with ui.row().classes("items-center gap-2 w-full no-wrap"):
                    ui.icon("science", color="orange")
                    ui.html("This is an <b>Experimental feature</b>. Import does not work well with small models.") \
                        .classes("text-sm").mark("convert-experimental")
                with ui.row().classes("items-center gap-3 w-full no-wrap"):
                    ui.button("Browse…", icon="folder_open",
                              on_click=lambda: pick_path(str(browse or source.parent), chosen, set(convert.FILE_TYPES))) \
                        .props("outline no-caps").mark("convert-browse")
                    file_label = ui.label("or paste the exam's text:").classes("text-sm text-grey-8")
                    ui.space()
                    # the prompt the local model gets, to read it or try it in a chat of a small model
                    ui.label("Simplified-syntax prompt").classes("text-sm text-grey-8")
                    ui.button(icon="content_copy",
                              on_click=lambda: (ui.clipboard.write(convert.prompt(False)), ui.notify("Prompt copied"))) \
                        .props("flat dense round").mark("copy-basic") \
                        .tooltip("Copy the basic prompt (the questions' functions only), the one the local model gets")
                    ui.button(icon="download",
                              on_click=lambda: ui.download.content(*reversed(convert.guide_file(False)))) \
                        .props("flat dense round").mark("guide-basic") \
                        .tooltip(f"The basic syntax guide alone, as Markdown ({convert.guide_file(False)[0]})")
                exam_box = ui.textarea(placeholder="The exam's text", on_change=lambda e: state.update(exam=e.value)) \
                    .props("outlined dense rows=6").classes("w-full font-mono text-xs").mark("convert-exam")
                with ui.row().classes("items-center gap-3 w-full no-wrap"):
                    try:
                        installed = sorted(A.ollama().models())
                    except OllamaError as e:
                        installed = []
                        ui.icon("warning", color="orange")
                        ui.label(str(e)).classes("text-sm text-orange-9")
                    model = s["conversion_model"] or convert.default_model()
                    options = installed + ([model] if model not in installed else [])
                    ui.select(options, value=model, label="Model",
                              on_change=lambda e: remember_model(e.value)).classes("w-56").mark("convert-model") \
                        .tooltip("The largest qwen3.5 the memory allows: 9b with 16 GB, 4b with 8 GB")
                    ui.switch("Discard the model's solutions", value=s["conversion_discard"],
                              on_change=lambda e: (s.update(conversion_discard=bool(e.value)), settings.save(s))) \
                        .classes("text-sm").mark("convert-discard") \
                        .tooltip("The solutions of open questions and drawings emptied: small models invent them "
                                 "when the exam has none. The right options and the gaps' answers stay (needed)")
                    convert_button = ui.button("Convert", icon="auto_fix_high", on_click=lambda: run_model()) \
                        .props("color=primary no-caps").mark("convert-run")
                    spinner = ui.spinner(size="sm")
                    spinner.set_visibility(False)
                    stop = ui.button("Stop", icon="stop", on_click=A.stop_job).props("flat no-caps")
                    stop.set_visibility(False)
        ui.separator()
        ui.label("The answer of the model:").classes("font-bold")
        ui.label("Paste text or drag and drop a file.").classes("text-xs text-grey-7")
        # a fixed height, scrolling inside: the questions are read in the editor once appended
        answer = ui.codemirror("", line_wrapping=True).classes("w-full omr-convert-answer").mark("convert-answer")
        with ui.row().classes("w-full items-center"):
            check_button = ui.button("Check", icon="fact_check", on_click=lambda: check()) \
                .props("outline no-caps").mark("convert-check")
            checking = ui.spinner(size="sm")
            checking.set_visibility(False)
            ui.space()
            ui.button("Cancel", on_click=lambda: (A.stop_job() if running["model"] else None, dialog.close())) \
                .props("flat")
            ui.button("Append to exam", icon="playlist_add", on_click=lambda: append_unchecked()) \
                .props("color=primary no-caps").mark("convert-append-now") \
                .tooltip("Append without Check: the answer's Typst only, the comment blocks of #fill-gaps removed")
        A.model_buttons([convert_button])   # inside the dialog: its timer goes with it
    running = {"model": False}

    def use_details() -> bool:
        """The exam's details from the answer's header: from a chat only (the local model isn't asked)."""
        return state["tab"] == "chat" and details.value

    def remember_model(value: str) -> None:
        s["conversion_model"] = value or ""
        settings.save(s)

    def chosen(path: str) -> None:
        try:
            text = convert.read_exam(Path(path))
        except (convert.ConvertError, OSError) as e:
            ui.notify(str(e), type="negative", multi_line=True)
            return
        state.update(exam=text, file=Path(path))
        exam_box.value = text
        file_label.set_text(f"{Path(path).name}: its text below")

    async def run_model() -> None:
        exam = (state["exam"] or "").strip()
        if not exam:
            ui.notify("Choose a file or paste the exam's text first", type="warning")
            return
        model = s["conversion_model"] or convert.default_model()
        job = A.claim_model("convert", state["file"].name if state["file"] else "the pasted exam", 1)
        if job is None:
            return
        client = Ollama(A.CTX.ollama_url, timeout=float(s["conversion_timeout"]),
                        num_predict=s["conversion_tokens"], num_ctx=convert.NUM_CTX)
        running["model"] = True
        convert_button.set_enabled(False)
        spinner.set_visibility(True)
        stop.set_visibility(True)
        try:
            text, seconds = await run.io_bound(convert.convert, client, model, exam)
            job["done"] = 1
        except OllamaCancelled:
            ui.notify("Stopped")
            return
        except OllamaError as e:
            job["error"] = str(e)
            ui.notify(str(e), type="negative", multi_line=True)
            return
        finally:
            job["running"] = running["model"] = False
            if not dialog.is_deleted:   # closed meanwhile: Cancel stops the model
                convert_button.set_enabled(True)
                spinner.set_visibility(False)
                stop.set_visibility(False)
        if dialog.is_deleted:
            return
        text = convert.answer_typst(text)
        answer.value = convert.discard_solutions(text) if s["conversion_discard"] else text
        ui.notify(f"Converted in {seconds:.0f} s: check the answer")
        await check()

    def append_unchecked() -> None:
        text = convert.clean(answer.value or "")
        if not text.strip():
            ui.notify("Paste the chat's answer first, or convert with the local model", type="warning")
            return
        on_append(text, convert.answer_header(answer.value or "") if use_details() else None)
        dialog.close()

    async def check() -> None:
        if not (answer.value or "").strip():
            ui.notify("Paste the chat's answer first, or convert with the local model", type="warning")
            return
        check_button.set_enabled(False)
        checking.set_visibility(True)
        try:   # trial builds of the whole exam: off the event loop
            r = await run.io_bound(convert.review, source, answer.value, base_text())
        finally:
            if not dialog.is_deleted:
                check_button.set_enabled(True)
                checking.set_visibility(False)
        if dialog.is_deleted:
            return
        if r.text != answer.value:
            answer.value = r.text   # cleaned: fence, header, chatter, #fill-gaps comments
        show_review(r)

    def show_review(r: convert.Review) -> None:
        """The check's results in a popup over the dialog: each block ✓ or ✗ with its reason; Back,
        or Append (both dialogs closed)."""
        with theme.dialog("Check of the answer", "lg") as popup:
            with ui.column().classes("w-full gap-1 max-h-[60vh] overflow-y-auto no-wrap").mark("convert-review"):
                if r.error:
                    theme.status("error", r.error)
                for row in r.rows:
                    with ui.row().classes("items-start gap-2 no-wrap w-full"):
                        ui.icon("check_circle" if row.ok else "cancel", color="positive" if row.ok else "negative",
                                size="sm")
                        with ui.column().classes("gap-0"):
                            name = {"question": "", "section": "Section: ", "pagebreak": "Page break",
                                    "free": "Free content: ", "raw": "Typst: "}[row.kind]
                            ui.label(name + (row.title if row.kind != "pagebreak" else "")) \
                                .classes("text-sm font-medium")
                            if row.reason:
                                ui.label(row.reason).classes("text-xs text-red-8 whitespace-pre-wrap")
                            for note in row.notes:
                                ui.label(note).classes("text-xs text-grey-7")
            broken = sum(not row.ok for row in r.rows)
            if r.rows and broken:
                ui.label(f"{broken} to fix: Back to fix them in the answer, or append them and fix them in the "
                         "editor").classes("text-sm text-orange-9")
            if r.header:   # the exam's details from the answer's header (the complete prompt)
                ui.separator()
                ui.label(("Exam details to write: " if use_details() else "Exam details in the answer (not written: "
                          "Update the exam's details is off, or not in the Chat tab): ") + ", ".join(f"{name} “{value}”" for name, value in r.header.items())) \
                    .classes("text-sm").mark("convert-details-found")
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Back", on_click=popup.close).props("flat no-caps")
                ui.button("Append to the exam", icon="playlist_add",
                          on_click=lambda: (on_append(r.text, r.header if use_details() else None),
                                            popup.close(), dialog.close())) \
                    .props("color=primary no-caps").mark("convert-append").set_enabled(bool(r.rows))
        open_once(popup)

    open_once(dialog)
    return dialog
