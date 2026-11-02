"""The dialog that sets up the local models (`plan/14-model-wizard.md`), from the home screen's card
and from Settings: Ollama found and running (started on Mac and Windows), a model picked from Ollama's
own or downloaded through it (`models.csv`, or a typed name), then set for every task. Also the model size
this computer runs comfortably (the card shows it too). Ollama itself is installed by hand."""

import asyncio
import platform
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable

from nicegui import run, ui

from .. import ollamasetup
from ..convert import ram_gb
from ..ollama import OllamaCancelled, OllamaError
from . import app as A
from . import settings
from .common import open_once

# the tasks the model is set for, all of them: (settings key, label, needs vision)
TASKS = (("ident_model", "Student identification", True), ("transcribe_model", "Answer transcription", True),
         ("comment_model", "Comment suggestions", False), ("conversion_model", "Exam import", False))
LINUX_START = ("Start Ollama: launch it from the applications menu, or type sudo systemctl start ollama "
               "(or ollama serve) in a terminal. Then Check again.")


def gpu_memory_gb() -> float | None:
    """An NVIDIA graphics card's memory, in GB, from nvidia-smi (installed with its driver, run locally);
    None without one (Apple Silicon shares the computer's memory; other cards aren't detected)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout
        return max(float(v) for v in out.split()) / 1024
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def comfortable_size(ram: float | None, gpu: float | None) -> tuple[int, str]:
    """The model size this computer runs comfortably, in billions of parameters, and what it is based on
    with a rough speed of such a model (typical bandwidths: Apple Silicon, an NVIDIA card, a PC's processor):
    Ollama's default (4-bit) versions, about 0.6 GB per billion parameters, with room left for the system,
    the app and the model's context; an NVIDIA card's own memory when there is one, else the computer's."""
    apple = sys.platform == "darwin" and platform.machine() == "arm64"
    # a typical memory bandwidth, GB/s: what limits the speed (each token reads the whole model)
    bandwidth = 400 if gpu else 100 if apple else 40
    if gpu:
        basis, memory = f"{gpu:.0f} GB on the NVIDIA graphics card", gpu + 4   # the card's memory, all for the model
    elif ram is None:
        basis, memory = "memory size unknown, assumed 8 GB", 8.0
    else:
        basis, memory = f"{ram:.0f} GB of memory" + (", shared with the Apple Silicon GPU" if apple else ""), ram
    size = 2 if memory < 7.5 else 4 if memory < 15 else 9 if memory < 31 else 20 if memory < 63 else 30
    speed = 0.6 * bandwidth / (0.6 * size)   # about 60% of the bandwidth used, 0.6 GB per billion parameters
    return size, f"{basis}; est. {max(5, round(speed / 5) * 5)} tokens/s"


def setup_dialog(on_done: Callable[[], None] | None = None) -> None:
    """The two steps; `on_done` once the model is set (the caller draws its page again)."""
    client = A.ollama()
    size, basis = comfortable_size(ram_gb(), gpu_memory_gb())
    st = {"model": "", "vision": False, "installed": {}, "stop": threading.Event(),
          "status": "", "done": 0, "total": 0, "error": ""}

    def client_models() -> set[str]:
        try:
            return client.models()
        except OllamaError:
            return set()

    with ui.dialog() as dialog, ui.card().classes("w-[44rem] max-w-full"):
        with ui.row().classes("w-full items-center"):
            ui.label("Set up a local model").classes("text-lg font-bold")
            ui.space()
            ui.button(icon="close", on_click=dialog.close).props("flat round dense")
        with ui.stepper().props("vertical flat animated").classes("w-full") as stepper:

            # 1. Ollama installed and running
            with ui.step("Ollama", icon="memory"):
                @ui.refreshable
                def ollama_step() -> None:
                    now = ollamasetup.state(client)
                    st["running"] = now == "running"
                    if now == "running":
                        with ui.row().classes("items-center gap-2"):
                            ui.icon("check_circle", color="positive")
                            ui.label("Ollama is running.")
                    elif now == "installed":
                        with ui.row().classes("items-center gap-2"):
                            ui.icon("warning", color="amber-8")
                            ui.label("Ollama is installed but not running.")
                        if ollamasetup.can_start():
                            ui.button("Start Ollama", icon="play_arrow", on_click=start).mark("start-ollama")
                        else:
                            ui.label(LINUX_START).classes("text-sm")
                    else:
                        with ui.row().classes("items-center gap-2"):
                            ui.icon("warning", color="amber-8")
                            ui.label("Ollama isn't installed: install it with its official installer, start it, "
                                     "then Check again.")
                        with ui.row().classes("gap-4 text-sm"):
                            ui.link("Download Ollama", "https://ollama.com/download", new_tab=True)
                            ui.link("Quickstart", "https://docs.ollama.com/quickstart", new_tab=True)
                    with ui.row().classes("gap-2 mt-2"):
                        ui.button("Check again", icon="refresh", on_click=ollama_step.refresh).props("outline")
                        ui.button("Next", on_click=lambda: (model_step.refresh(), stepper.next())) \
                            .mark("next-ollama").set_enabled(now == "running")

                async def start() -> None:
                    n = ui.notification("Starting Ollama...", spinner=True, timeout=None)
                    try:
                        await run.io_bound(ollamasetup.start)
                        for _ in range(40):   # up to 20 s for its server to answer
                            if await run.io_bound(lambda: ollamasetup.state(client)) == "running":
                                break
                            await asyncio.sleep(0.5)
                    except OSError as e:
                        ui.notify(f"Ollama couldn't be started ({e}): start it by hand, then Check again",
                                  type="warning", multi_line=True)
                    finally:
                        n.dismiss()
                    ollama_step.refresh()

                ollama_step()

            # 2. the model: one Ollama has, or one downloaded here
            with ui.step("Model", icon="smart_toy"):
                @ui.refreshable
                def model_step() -> None:
                    if not st.get("running"):
                        return
                    ui.label(f"Recommended size: up to about {size}B parameters on this computer ({basis}).") \
                        .classes("text-sm")
                    caps = {m: client.capabilities(m) for m in sorted(client_models())}
                    # the vision models only (they read images); an older Ollama doesn't say: all of them
                    known = any(caps.values())
                    st["installed"] = {m: "vision" in c or not known for m, c in caps.items()
                                       if "vision" in c or not known}
                    listed, warnings = ollamasetup.load_list()
                    for w in warnings:
                        ui.label(w).classes("text-xs text-orange-9")
                    if st["installed"]:   # Ollama has vision models: choose one of them
                        options = {f"have:{m}": m for m in st["installed"]}
                        first = next(iter(options))
                        heading = "Available vision models"
                    else:   # none yet: the list, the one that best fits this computer proposed
                        options = {f"get:{m.download}": f"{m.name} · {m.size:g}B"
                                   + (" · may be slow" if m.size > size else "") for m in listed if m.vision}
                        options["typed"] = "Another model, by its name"
                        # the largest that runs comfortably (the first of the list among equals)
                        fitting = [m for m in listed if m.vision and m.size <= size]
                        first = f"get:{max(fitting, key=lambda m: m.size).download}" if fitting else next(iter(options))
                        heading = "Proposed models for download"
                    choice = ui.select(options, value=first, label="Model").classes("w-full").mark("model-choice")
                    choice.add_slot("option", f"""
                      <q-item-label header class="q-py-xs" v-if="props.index === 0">{heading}</q-item-label>
                      <q-item v-bind="props.itemProps"><q-item-section>{{{{ props.opt.label }}}}</q-item-section></q-item>""")
                    if not st["installed"]:
                        typed = ui.input("Name to download (as in ollama pull)").classes("w-full").mark("model-name")
                        typed.bind_visibility_from(choice, "value", backward=lambda v: v == "typed")
                        ui.link("Vision models in Ollama's library",
                                f"https://ollama.com/search?c=local&c=vision&s={max(8, size)}", new_tab=True) \
                            .classes("text-sm")

                    def picked() -> bool:
                        """The model chosen, into st; False (and a notice) without a name."""
                        value = choice.value or ""
                        if value == "typed":
                            name = (typed.value or "").strip()
                            if not name:
                                ui.notify("Type the model's name", type="warning")
                                return False
                            st.update(model=name, vision=False)   # known once downloaded
                        elif value.startswith("have:"):
                            st.update(model=value[5:], vision=st["installed"][value[5:]])
                        else:
                            m = next(m for m in listed if m.download == value[4:])
                            st.update(model=m.download, vision=m.vision)
                        return True

                    if st["installed"]:   # Ollama has it: set, done
                        with ui.row().classes("gap-2 mt-2"):
                            ui.button("Back", on_click=stepper.previous).props("flat")
                            ui.button("Use this model", icon="check", on_click=lambda: picked() and finish()) \
                                .mark("next-model")
                        return

                    # none yet: Ollama downloads the one chosen, here
                    ui.label("Ollama downloads it from its library (several GB: minutes).").classes("text-xs text-grey-8")
                    bar = ui.linear_progress(value=0, show_value=False, size="10px").classes("w-full")
                    info = ui.label().classes("text-xs text-grey-8")
                    bar.set_visibility(False)

                    def show() -> None:
                        total, done = st["total"], st["done"]
                        bar.set_value(done / total if total else 0)
                        info.set_text(st["error"] or (f"{st['model']}: {st['status']} · {done / 2 ** 30:.2f} of "
                                                      f"{total / 2 ** 30:.2f} GB" if total else st["status"]))
                        info.classes(replace="text-xs " + ("text-negative" if st["error"] else "text-grey-8"))
                    ui.timer(0.3, show)

                    async def download() -> None:
                        if not picked():
                            return
                        st.update(error="", status="starting", done=0, total=0)
                        st["stop"].clear()
                        get.set_enabled(False)
                        bar.set_visibility(True)
                        try:
                            await run.io_bound(client.pull, st["model"],
                                               lambda status, done, total: st.update(status=status, done=done,
                                                                                     total=total), st["stop"])
                            caps = await run.io_bound(client.capabilities, st["model"])
                            if caps:
                                st["vision"] = "vision" in caps
                        except OllamaCancelled:
                            st["error"] = "Stopped (what was downloaded is kept: Download again resumes it)"
                        except OllamaError as e:
                            st["error"] = str(e)
                        if st["error"]:
                            get.set_enabled(True)
                            show()
                        else:
                            finish()

                    with ui.row().classes("gap-2 mt-2"):
                        ui.button("Back", on_click=lambda: (st["stop"].set(), stepper.previous())).props("flat")
                        get = ui.button("Download", icon="download", on_click=download).mark("download")
                        ui.button("Cancel", on_click=lambda: st["stop"].set()).props("outline")

                model_step()

    def finish() -> None:
        """The model set for every task, silently (one model for all tasks is faster); the tasks that
        read images only with a vision model."""
        for key, _, vision in TASKS:
            if st["vision"] or not vision:
                A.CTX.settings[key] = st["model"]
        settings.save(A.CTX.settings)
        dialog.close()
        ui.notify(f"{st['model']} is ready", type="positive")
        if on_done:
            on_done()

    # closed during a download: it stops (on the close itself: open_once then deletes the dialog, so its
    # "hide" event would come too late)
    dialog.on_value_change(lambda e: None if e.value else st["stop"].set())
    open_once(dialog)
