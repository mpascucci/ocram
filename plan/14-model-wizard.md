# 14. A dialog to set up the local models

Status: planned and done 2026-11-02 (`omr/ollamasetup.py`, `omr/models.csv`, `omr/gui/modelsetup.py`;
to try in the app).

The home screen's Local language models card explains how to install Ollama and download a model
by hand (a terminal, `ollama pull`). A dialog with steps does the parts the app can do safely:
start Ollama when it is installed, download a model through Ollama, and set it for the tasks.
**Installing Ollama stays manual** (the official installer, link and Quickstart): an installer run
by omr would need administrator rights on many computers (Applications on a Mac for a standard
user, the command-line tool's link, Linux's `sudo` and service), is often blocked on managed PCs
(the Windows work PC already blocks the `omr` launchers), and would make omr download and run code
from the internet, against its offline rule.

omr still talks only to Ollama on `127.0.0.1`: Ollama itself downloads the model. No student data
is involved.

## The dialog

Opened from the card (a **Set up** button in its header, beside the flag; and from the yellow
status line). A Quasar stepper (`ui.stepper`), vertical, one step open at a time; each step checks
its own condition and Next is enabled only when it holds. The dialog can be closed at any step
(nothing to undo: a download already made stays in Ollama).

1. **Ollama.** The app looks for it (`ollama_state()`):
   - **running** (`/api/tags` answers): ✓, Next.
   - **installed, not running**: **Start Ollama**, the app without its window (the user, 2026-11-02;
     not `ollama serve`): Mac `open -g -j` the app; Windows the `ollama app.exe`
     of `%LOCALAPPDATA%\Programs\Ollama`; on Linux no button: decision 2), then the app
     waits up to 20 s for `/api/tags` (a spinner); a failure (blocked by the system...) says so and
     points to starting it by hand.
   - **not found**: the official links (Download Ollama · Quickstart), "Install it, start it, then
     Check again", and a **Check again** button.
   Found: the app on Mac (`/Applications/Ollama.app`, `~/Applications/Ollama.app`), Windows (the
   path above), and the `ollama` command on the PATH (every system).
2. **Model.** The recommended size (the card's `comfortable_size`, with the speed estimate). The
   vision models already in Ollama are listed (from `/api/tags` and `/api/show`, whose
   `capabilities` say "vision"), to pick one without downloading; or a **name to download**, typed
   or picked from `models.csv` (decision 1), with the link to Ollama's vision models filtered by size.
3. **Download** (skipped when an installed model was picked). `Ollama.pull(name)`: `POST /api/pull`
   with `stream: true`, read line by line (status, `completed` / `total` bytes) into a progress bar
   (MB of MB, percent); **Cancel** closes the connection (the existing `_Call` / `abort_all`
   mechanism). Errors in plain words: an unknown name (Ollama's "file does not exist"), no
   internet ("Ollama couldn't reach its library"), not enough disk space.
4. **Tasks.** Which tasks use the model: a checkbox per task (identification, transcription,
   comments, conversion: the `*_model` keys of `gui.toml`), all ticked by default ("one model for
   all tasks is faster", as the card says); a model without vision can't be ticked for
   identification and transcription. **Finish** saves them (`settings.save`) and the card's flag
   turns green (the check runs again).

## Code

- `omr/ollama.py`: `pull(name, progress, cancelled)` (streamed), `show(name)` (capabilities),
  `vision_models()`; `ollama_state()` and `start_ollama()` (subprocess, no shell) in a small
  module of their own, `omr/ollamasetup.py`, or in `ollama.py` (to decide while writing).
- `omr/gui/main.py`: the dialog `setup_dialog()`, the Set up button in the card's header.
- Tests (`tests/test_ollama.py`, `tests/test_gui.py`): the pull's progress and cancel against a fake
  HTTP server (the module's existing fakes), `ollama_state` with a fake file system and PATH, the
  dialog's steps with a fake client; no real download in the tests.
- Docs: the README's Local language models section (the dialog as the easy way, the terminal as
  the other), `no_git/ARCHITECTURE.md`.

Cost: about one session.

## Decisions (the user, 2026-11-02)

1. **The models to download: a list in a CSV file**, with a typed name as the alternative. Columns
   `name`, `size`, `vision`, `download name`: the name shown, the size in billions of parameters
   (filtering by the recommended size: the list shows those up to it, the others greyed with "may
   be slow"), `yes` / `no`, and what `ollama pull` takes (e.g. `qwen3.5:4b`). The package's file
   `omr/models.csv` (package data, updated with each release; not a user setting: no copy next to
   `gui.toml`, the user, 2026-11-02). A row it can't read is skipped with a warning in the dialog.

2. **Linux: no Start Ollama button.** The official Linux install runs Ollama as a service started at
   boot; when it doesn't answer, the step says how to start it (launch the Ollama app from the applications menu, or
   `sudo systemctl start ollama`, or `ollama serve` in a terminal) and offers Check again. omr never starts it there (an Ollama tied
   to omr's lifetime would surprise).

3. **The dialog opens from the home card and from Settings**: the card's **Set up** button (its
   header) and its yellow status line; Settings' models page, a **Set up a model…** button (where
   the models are chosen; the dialog's last step writes those settings, the page redrawn after).
4. **Step 4 removed (the user, 2026-11-02, after the implementation): the model is set for every
   task silently** (the image tasks only with a vision model), the dialog closing once it is ready.
   Was: **every task ticked by default** (one model for all tasks, the fastest), whatever is set
   already; the user unticks what should keep its model before Finish (a model without vision is
   never ticked for identification and transcription).

Every choice is settled: ready to implement (about one session).
