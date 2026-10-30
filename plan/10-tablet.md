# Part 10: grading on a tablet

**Status: scenario 1 done (2026-10-29, Windows PC), on by default; not yet tried on a real tablet.** Done: pairing, the gate, touch Grading (T1, without stylus/finger separation), Open page from the tablet (T2), one grader at a time (in place of T4). T3 (handwriting over the answer): done, to check on the tablet. Not done: HTTPS, scenario 2. Implementation notes: `no_git/TABLET_NOTES.md`.

Discussed with the user on 2026-10-29. Two scenarios: **1**, the app runs on the corrector's PC and a tablet connects to it; **2**, the server of `plan/8-server.md` exists, and a PC or a tablet connect to it alike. Both share the touch interface and the handwriting.

## Why

Grading paper exams with a stylus, on the answer image, the way one corrects on paper, sitting away from the desk: a tablet grading on the teacher's own machine (or the university's server), nothing leaving it.

## Starting point (before the work, 2026-10-29)

- The Grading page (`gui/app.py`, `grade_page`) places X / ~ marks, comments and erasures with a **click** on the answer image (`ui.interactive_image`, `events=["click"]`): a tap of a finger or a stylus is a click, so the marking itself works on a tablet already.
- Grading's place is in the URL (`/grade?item=…&copy=…`); every mark, comment and confirmation is written to the store at once (`build/read/results.sqlite`); the working folder is remembered in `gui.toml` (`exam_dir`).
- What doesn't suit a tablet: fixed widths (`w-72` columns beside the image, rows sized in mm, `DISPLAY` px per mm), the keyboard shortcuts (0, Enter / c, m, ↑ ↓ ← →, h, n, p, v: no keyboard on a tablet), small dense buttons, tooltips (no hover).
- `common.open_path` opens files with the system viewer **of the machine running the app**: from a tablet it would open them on the PC.
- `app.CTX` is one global state (working folder, store, model job): every browser sees the same exam.
- The app listened on `127.0.0.1` (`gui/main.py`): no other device could reach it.

## Shared by both scenarios

### T1. Touch interface for Grading — done (except 3)
Done: Grading in touch mode on a paired device, or previewed on the PC at `/grade?touch=1` ("Leave tablet view" goes back): a reduced header (no tabs, Process or settings), larger buttons (`size=lg`), the answer header wrapping onto two rows, the transcription and comment boxes below the image when it is wide, no Points/Weight boxes, no keyboard button. The keyboard shortcuts stay for the PC.

Not done:
3. **Stylus and finger apart**: marks placed by the stylus (`pointerType == "pen"`), the finger scrolls and zooms; a setting "a finger also marks" for tablets without a stylus. Needs pointer events (a small JavaScript handler on the image), `interactive_image` gives mouse events only. Waits for a test on a real tablet: taps are clicks today, which may be enough.
4. Other pages (Identification, Flags, Results) are not for the tablet: a paired device is led back to Grading. The tablet is only for grading (the user, 2026-10-29): the other pages, the exam editor included, needn't work by touch (the editor's drag and drop is mouse only).

### T2. Open page from the tablet — done (Grading only)
On the tablet, Open page is a link to `/grade/page/<copy>/<page>.pdf` (a route of `app.py`), opened by the browser in a new tab: Safari blocks tabs opened from the server. The general version (every Open on a remote client: PDFs and images in a tab, other files and folders downloaded) is still for `plan/8-server.md` step 3.

### T3. Handwriting over the answer — done 2026-10-29, to check on the tablet
Decisions (the user, 2026-10-29; tested on Android, Firefox):
1. **A dialog of its own**: the pen tool opens the answer at full width with a canvas over it; no stroke options. The stylus writes (`pointerType == "pen"`), fingers never write: one finger pans, two fingers zoom (as in the zoom dialog).
2. **Ink**: always red, a constant width fixed in page mm, 0.5 mm (about the stem of a bold letter of the question text, 11 pt): it keeps its size on paper whatever the zoom.
3. **In the dialog, until Save**: a fine eraser (pixels), undo stroke by stroke (the strokes kept and replayed, not canvas copies: memory), earlier handwriting of the answer shown under the canvas (not editable).
4. **Saved as one object**, a transparent PNG cropped to the ink, at twice the scan resolution, with its place and size in page mm: table `handwriting` in the store, **the PNG as a BLOB** (the snapshot, its restore and the export fingerprint cover it with no change); served by a route `/grade/handwriting/<id>.png` (cached by the browser, not sent again at each redraw).
4b. **Half a line more** (4.5 mm, half the line gap) of the page above and below every answer, in Grading on the PC and the tablet (and so in the dialog): room to write, and the ink always shown (the user, 2026-10-29; display only, the model still gets the crop).
5. **Grading's eraser removes a handwriting whole** when the tap touches its ink (within 2 mm); undo removes the last action on the answer, a mark or a handwriting.
6. Drawn in the GUI overlay (`svg_overlay`: Grading, Compare, the zoom dialog) and in the annotated PDFs. Feedback, not points.
7. Later, maybe: a handwritten comment turned into text by the local model.

### T4. Two devices on the same answer — replaced by one grader at a time (done)
Grading is open on one page at a time (`tablet.GRADING`): the last page opened takes it, PC, tablet or another tab. The others show a dialog that stays open, "Grading continues on the tablet (iPad · address)", with the keyboard shortcuts off, until **Grade here**, which takes it back and redraws the answer from the store, so the marks made on the other device show. Chosen over a hard lock: a tablet forgotten or switched off can't block the PC. Live sync between devices (a broadcast when the store changes an answer) is not needed for one grader.

## Scenario 1: a tablet connects to the app on the PC — done

### Decisions (taken)
1. **On by default** (the user, 2026-10-29, option B): the app listens on the network (`0.0.0.0`, the same port); `--local-only` on the gui commands turns it off. At the start the console lists the PC's addresses. Earlier drafts had a `--tablet` switch, then a Settings switch: dropped.
2. **The network is closed until the PC opens the pairing dialog**: an unpaired device gets nothing, `/pair` included, unless a code is valid; closing the dialog cancels the code (`tablet.cancel_code`). Paired devices pass.
3. **Pairing by one-time code.** The Tablet button, in the Grading header only, opens the dialog: a QR code (`segno`) of `http://<PC address>:<port>/pair?code=…`, below it "Can't scan the QR code? Use this address on the tablet:" with that address, a countdown, the PC's addresses if it has several, the paired devices with Revoke. The code: 8 characters without 0/O/1/I, valid 5 minutes, used once; 10 wrong codes cancel it. The `/pair` form (served by the gate) still takes a typed code.
4. **Sessions**: a random token in an HttpOnly, SameSite=Lax cookie `omr_tablet`, kept in memory: a restart forgets every device. Revoke ends the session at once: the tablet's pages reload and are refused.
5. **Every request checked** by `tablet.Gate`, a pure ASGI middleware added by `main.start`, the websocket included: from localhost, everything; from a paired device, Grading only (`/grade`, NiceGUI's files, the work folder's files, the page PDFs; `tablet.TABLET_PATHS`), every other page leading back to Grading; otherwise refused. A tablet that opens Grading before it's ready on the PC is told what to do there.
6. **Network**: plain HTTP on a network the corrector trusts (the home Wi-Fi, or the laptop's own hotspot, encrypted by the Wi-Fi). The code and the cookie keep strangers out; the traffic isn't encrypted (traffic readable, cookie stealable on an untrusted network). University Wi-Fi (eduroam) often blocks devices from reaching each other. Encryption in JavaScript isn't possible: WebCrypto needs a secure context (HTTPS or localhost), and NiceGUI sends the whole UI over its websocket. The dialog says so, and what to answer to the Windows firewall at the first start.
7. **"Offline" still holds**: nothing goes to the internet; a port is open on the local network unless `--local-only`. `tests/test_offline.py` unchanged.

### Risks of being on by default (explained to the user before option B)
1. Anyone on the same network reaches the port: closed unless the pairing dialog is open; guessing the code isn't realistic (only while the dialog is open, 5 minutes, 10 tries, 32⁸ codes). What's left: a bug in the gate or the web server, reachable before any check (none on 127.0.0.1).
2. The Windows firewall prompt at the first start (allowing public networks opens it everywhere; refusing makes the tablet fail without a message; IT may block it on managed PCs).
3. An app with student data listening on all networks by default may be questioned by IT.
4. Plain HTTP while paired, on an untrusted network: only HTTPS fixes it.

### Steps
1. Listening on the network, the gate and the pairing — done.
2. T2 — done (Grading).
3. T1 — done, except stylus/finger.
4. Tests — done: `tests/test_tablet.py` (codes: wrong, expired, reused, cancelled; the gate: unpaired requests refused; revoke; the lock), `test_gui.py` (`test_grading_tablet_view`, `test_tablet_pairing_dialog`). Checked in the real app with the PC's LAN address standing for a tablet: unpaired requests refused (pages, PDFs, socket.io), `/pair` form, wrong code refused.
5. Guide — in `docs/workflow.md` (Grade); a separate `docs/tablet.md` (the network, the hotspot, pairing) if it grows.
6. **Still open**: look at the pairing dialog in a browser; a real tablet (iPad and Android: QR pairing, pen marks, Open page, the comment dialog with the on-screen keyboard; the Windows firewall prompt).

## Scenario 2: the server, PC and tablet alike — not started

`plan/8-server.md` stage 1 done (server mode, kept inside the root, downloads, uploads) and the reverse proxy with the university's login in front of each teacher's omr process.

### Decisions (proposed)
1. **No pairing**: the proxy's login is the authentication; a tablet logs in as a PC does. omr keeps listening on `127.0.0.1` behind the proxy (`plan/8-server.md`, decision 3); scenario 1's network listening and pairing aren't used on the server (`--local-only`).
2. **The device doesn't matter**: the same pages for both; the layout follows the screen width (T1), not the kind of device.
3. **Resuming a session after login.** The data already persists (the store, the settings in the root, the process keeps running, model jobs too while logged out). What to add: the last place (section, working folder, Grading's item and copy), saved at each change in the root's settings; after login, the home screen offers "Continue: grading Q3, copy 12" (small). Logged in on the PC, then on the tablet: the same place.
4. **Uploads from the tablet**: scans are uploaded from the PC (the scanner is there); a tablet doesn't upload.
5. The proxy must pass WebSockets (NiceGUI needs them) and keep them open long enough: in `docs/server.md`.

### Steps
1. The "continue" place, saved and offered after login (small).
2. T1 by screen width rather than by pairing, T2 for every Open, T3.
3. Tests: the server-mode GUI tests at a tablet width (small).

Size: half a session beyond `plan/8-server.md` and T1–T3.

## Order

Scenario 1 is done; next, a real tablet, then use on real exams before T3 (handwriting) and stylus/finger separation. Scenario 2 comes with `plan/8-server.md`.

## Open questions

- HTTPS in scenario 1: a self-signed certificate made locally (the `cryptography` package, not installed), a one-time browser warning, the fingerprint shown on the PC to compare. Later.
- Marks by stylus only, or also by finger (a setting): after a real tablet.
- T3: colours, stroke width, whether strokes count towards "commented".
