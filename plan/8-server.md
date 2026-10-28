# Part 8: running the app on a server

**Status: plan (2026-10-28), not started.** Discussed with the user on 2026-10-28: option B below chosen as the goal; the app keeps running locally, unchanged, by default.

## Why

Colleagues should be able to use omr without installing anything (Python, the venv, Ollama, a GPU), and a teacher may want their exams on a more powerful machine than their laptop. `no_git/TO_DO.md`, "Running app on a remote server".

## Where we are

The app is already a web page served by NiceGUI, bound to `127.0.0.1` (`gui/main.py`): only the browser is the screen; files, Typst, OpenCV and Ollama all run on the machine running `omr`. What assumes that this machine is the user's own:

- **Files**: `common.pick_path` browses the whole disk of that machine; scans are copied into `scans/` by hand, exports taken from `export/` by hand.
- **Open**: `common.open_path` (~20 buttons) opens files with the system viewer (`os.startfile`), on the machine running the app.
- **One user**: `app.CTX` is one global state (working folder, results store, model job).
- **No login**.
- **The model**: Ollama on `127.0.0.1:11434` (`CTX.ollama_url`, fixed).
- **Settings**: `gui.toml`, `print.toml` in the user's config folder.

## Options considered

| Option | What | Code | Verdict |
|---|---|---|---|
| A | Your own machine (office PC, lab workstation), reached through an SSH tunnel (`ssh -L 8080:127.0.0.1:8080 …`) | almost none (Open → download) | works today; one user |
| **B** | A department server, **one omr process per teacher**, behind the university's login | moderate (below) | **chosen** |
| C | One multi-user web service (sessions, per-user state, logins, a model queue) | large refactor of `app.py`'s global state, plus hosting and security | not at this stage |

B keeps `CTX` as it is: each process has one user.

## Decisions

1. **Local stays the default**: `python -m omr gui` works exactly as today (the whole disk, Open in the system viewer, local Ollama). Server mode is an option: `python -m omr gui --server --root /srv/omr/<user>`.
2. **One code base**: a few places check the mode (`open_path`: open or download; `pick_path`: anywhere or inside the root). Upload and download work in both modes (locally a convenience).
3. **The process still listens on `127.0.0.1`** in server mode: the reverse proxy on the same host is the only way in, and it does the login. omr gets no login of its own.
4. **Tests run the GUI in both modes.**

## Steps

Steps 1–4 and 6 are a first stage, usable with option A (an SSH tunnel to the user's own PC) before any server exists.

1. **Server mode** (small): `--server` and `--root` (`main.py`, `run.py`, `__main__`); in server mode the settings files in the root (`settings.py`, `printconfig.py`); the Ollama address configurable (a setting, or `OLLAMA_HOST`).
2. **Kept inside the root** (small–medium): `pick_path` can't go above the root (no Home, Downloads buttons); every path chosen or typed is checked against it (`examfolder`, `choose_exam_dir`); the OneDrive / project-folder warnings (`scan.check_data_location`) skipped in server mode.
3. **Open becomes Download** (small): `common.open_path`: a file as a download (`ui.download`), a folder as a zip; PDFs could open in a browser tab instead.
4. **Uploads** (medium): scans (Scans card, `ui.upload` into `scans/`; large PDFs: check NiceGUI's upload size limit), the class list (`common.class_list_dialog` takes a path today), the exam source and the files it includes (images), a new working folder made inside the root (Initialize).
5. **Editing the exam source** (to decide after trying stage 1):
   - 5a, upload and download only: cheap, but every correction is a round trip;
   - 5b, an editor in the browser: `ui.codemirror` in generation card 2, with Save and Build; medium; joins the TODO items "omr build command / a preview" and "a guide for writing exams".
6. **Tests** (small–medium): `test_gui.py` in server mode: no path outside the root, uploads, downloads; the local mode unchanged.
7. **Install guide** (small): `docs/server.md`: the venv and Ollama on the server, one systemd unit per teacher (a template unit `omr@<user>`: its port and root), the reverse proxy with the university's login (one path or subdomain per teacher, each to its port), TLS.

Size: steps 1–4 and 6, about 3–4 working sessions; with 5b, about 5.

## The server (the university's side, not code)

- **GPU for Ollama**: shared by every teacher's model jobs; at busy times they queue, and the timeouts in Settings may need raising. One Ollama for all the processes.
- **Login**: the university's single sign-on in the reverse proxy; the omr ports must not be reachable from the network.
- **Storage**: scans, grades and class lists on a shared server: backups, how long the data is kept, who can read it. Ask the data-protection office / IRB first (with the IRB request in `no_git/DISTRIBUTION.md`); `plan/student-data.md` to update. On an institutional server, "offline" still holds: no data leaves hardware the university controls.
- **Upkeep**: updates of omr, users (a root and a port each), disk space.

## Open questions

- 5a or 5b.
- Who runs the server (IT, the department), and which login the proxy uses.
- Ports per teacher by hand, or a small launcher that starts a teacher's process on first login (later; would replace the systemd unit per teacher).
