# Part 16: HTML export of the corrected exams for the students

**Status (2026-11-15): built on 2026-11-12** (stages 1a, 1, 2, 3 and 4: the page, the encryption, the export `ocram/export/htmlexport.py`; `plan/HISTORY.md`, 2026-11-12); the SharePoint stage still waits for the admin. First status: **proposal, drafted 2026-11-12, reordered the same day (settled with the user in conversation, nothing built).** To be confirmed before any code. Order change: the SharePoint test (stage 0) is postponed (the admin restricts site creation, a request is pending), so the **password-encrypted bundle is built first**; SharePoint permissions and the printed password come later.

Students check their corrected exam on a web page instead of receiving the annotated PDF. The export makes **one self-contained HTML file per student**. Two ways to keep a student out of another's page, independent of each other:

- **A password** (built first): the page is encrypted in the file; the student types a password to open it. Works on any host, or by email, even one with no access control.
- **Host permissions** (later): a manifest for a host that controls access per file, SharePoint first (`no_git/Microsoft_SharePoint.md`).

**Done so far (2026-11-12):** stages 1a, 1 and 2. `omr/export/html.py` (the bands from the layout, with the grading crops' margin; page 1 starts under the instructions box, found in the proof-reading exam PDF; pages 2+ under the running header, `HEADER_MM`), `page.js`/`page.css`, `omr/export/protect.py` with `shell.html/js/css` (PBKDF2-SHA256 1,000,000 iterations, AES-256-GCM with the label `omr-html-1` as associated data, the container, the images as `Blob` URLs). `cryptography` added (requires `cffi` only; no telemetry or network). The shell was tried in Edge (headless, DevTools protocol): right password in any case with spaces opens in about 0.5 s, a wrong one is refused, the images are drawn as they scroll into view. Not tried: Firefox, Safari, a phone, and the shell inside Moodle's download. **Stage 3 done (2026-11-12)**: `omr/export/htmlexport.py` (`export_html`, `select`, `html_export_state`, `password_of`; `protect.derive_password`), tests in `tests/test_html_export.py`. Left for stage 4 (the GUI, as it needs the folder and the settings): the snapshot update after the export (`snapshot.add_results(folder, work, None, None)` keeps the key with the store), the confirmation before `new_key=True`, the size warning (`summary.too_big`), and a **progress bar** (`export_html` takes `progress(done, total, text)`). **Stage 4 done (2026-11-12)**: the Export tab is three tabs (Documents: one card with the summary table, the annotated PDFs and both at once; HTML; Statistics when recorded). The HTML card: file names Student ID (the default) / Token, the password, percent and letter switches (`gui.toml` keys `html_names`, `html_password`, `html_percent`, `html_letters`; not in `EXPORT_KEYS`, which would mark every PDF export "changed"), a warning for ID names without a password, the state line, Preview (the first student's page, not encrypted), Passwords (the last report again: `read_report`), Open folder, Export (a step with the progress dialog and Stop, then the report with the skipped students, the 10 MB warning, Show/Hide password; the results go into the snapshot; a confirmation before a new key: `needs_new_key`). Left out: the email setting (identifier / template / table), needed only with the host-permission manifest. **Stage 5 done (2026-11-13)**: `docs/workflow.md` (Export step and an HTML section with the honest notes on screenshots and the password), `README.md`, `no_git/COMMANDS.md`, `ARCHITECTURE.md`; no figure quoted for the guessing speed (not measured).

## Principles

- **omr stays offline**: it writes files into the export folder; it never uploads or calls a service. Student data stays out of the cloud until the teacher uploads or sends the files by hand.
- **Content, protection and hosting are separate.** The page is built once; encryption is a switch; the host-permission manifest is a side file.
- **No new column or table in the store, nothing new on the printed copies in the first version.** The token key and the password key live in the store's `meta` table; passwords are derived, never stored. Working folders and snapshots made by earlier versions keep working; no `TEMPORARY` fallback is needed. (Printing the password on the copies is a later step: see below.)
- **A wrong match is worse than a missing one**: only students whose identification is confirmed are exported.
- **Discourage, never claim to prevent**: a student who opens their page can screenshot it or share the password. The page and the docs say so.

## The page (one `<name>.html` per student, the name a token or the student's ID)

- Self-contained: inline CSS and JS, no external library, no network call, no `localStorage`/IndexedDB, no web worker (SharePoint's sandbox may allow none of them).
- **Under 10 MB** (SharePoint's limit per file; a sensible size anywhere). The export checks each file and reports those over the limit; the image quality (JPEG/WebP, width) is the lever.
- **A lighter layout, in English** (decided 2026-11-12): not a copy of the annotated PDF's look. A short summary at the top (exam title and course, the student's name, the total: the score with the percent when `export_percent_pdfs` says so, and the **letter grade only when its own switch "Show the letter grade" is on**, default off, saved in `gui.toml` and in `EXPORT_KEYS`). Scores and letters are the final values (Score override, Grade override), as in the PDFs. Then **the questions one after another**, each a light card: a header line (question label, points), the image, and the text of its numbered comments below. The page's fixed texts are in English, like the app.
- **The image of a question** is a crop of the annotated scan (handwriting, marks, the item's points, and the comments as the annotated PDF draws them on the scan, with the `[n]` markers). Comments numbered `[n]` keep their number; their text is also listed under the question, since the marker points to it (as the PDF's feedback sheet does).
- **Discouraging copying**: no full-page image and no PDF; one image per question, with generous vertical space between questions in a scroll container, so one screenshot cannot take the whole exam; images drawn on a `<canvas>` and loaded when they scroll into view; no right-click menu; a print stylesheet that prints nothing. All of it can be bypassed with the browser's dev tools; the docs say so.
- Accessible: question labels as headings, comments as real text, a text alternative for each image (question label and points).

## Making the images (reuse of `omr/export/pdfs.py`)

`annotated_pdf` already draws everything on the scanned pages. It saves straight to a path, so **stage 1a is a move-only commit** (no logic change) that splits it into building the document and saving it. The HTML export then builds that document in memory (no file written), renders each page with pymupdf, and cuts it **per question as the full-width vertical band** from the question's start to the next one (the question text, the points in the right margin and the comments are in it; not the answer area, which would drop them). A question spanning two pages becomes two stacked images. A `separate-sheet` question shows its band with its manual score. With the letter grade switch off the build gets `grade_letter=""`, or it would be drawn in the page-1 total band. The feedback sheet is not rendered: its comments are real text in the page.

## The password (built first)

A switch in the Export tab, **"Protect each page with a password"**, default on and remembered in the user settings (`gui.toml`, as the other Export choices; decided 2026-11-12), because the files may land on a host with no access control. Off: the plain page, for a host that controls access.

**The file.** A small shell page: a password form, a generic title (nothing about the student or the course before the page is open), and the encrypted payload, salt, IV and KDF settings as base64. In the browser, Web Crypto (`crypto.subtle`) derives the key and decrypts; a wrong password fails the AES-GCM tag, so no password hash is stored or compared; the decrypted page replaces the shell. A message if the browser has no Web Crypto (it needs https or a local file).

**The cryptography** (standard, nothing home-made):
- PBKDF2-SHA256 with **1,000,000 iterations** (above the OWASP figure of 600,000, to make up for the short password; about 0.5 s in a browser; the browser's built-in, no library), AES-256-GCM, a fresh random salt and IV per file, never an IV reused with a key.
- The key comes from the password alone (the identifier is guessable and adds nothing). The ciphertext is as public as the file: guessing is offline and unlimited, so the strength is the password's entropy plus the KDF's cost.
- **A 6-character password** (decided 2026-11-12: the students copy it by hand, and a long code means mistakes). The alphabet has 35 characters, about 30.8 bits (it had 39, with `& + = ?` too; those were dropped 2026-11-13 as hard to tell apart when read or copied): the capitals without the look-alikes I, O and Q (23), the digits 2 to 9 (8), and the symbols `# $ % @` (4); written `K7#M4R`, no dashes, **typed case-insensitively**. The honest cost, estimated and not measured (check it against hashcat's published benchmark for PBKDF2-HMAC-SHA256, mode 10900, scaled to this cost, before the docs quote a figure): a GPU at this cost tries on the order of a thousand guesses a second, so searching one file takes days to weeks (every file has its own salt, so a second file starts again). That keeps out a classmate, not a determined attacker with many GPUs: the files should not be public (sent to the student, or on a host that controls access), and the docs say it. A student who loses the password cannot open the page; the teacher re-sends it from `passwords.csv`.
- Python side: the `cryptography` package for AES-GCM (the standard library has PBKDF2 but no AES): **a new dependency**, to check against the offline and no-telemetry rule before adding it (its declared requirements; `requirements.txt`, `pyproject.toml`; `tests/test_offline.py` fails if an omr import loads a package that does).

**The payload** is a binary container (a JSON header, then the images as raw bytes), not the page's HTML with base64 images inside: base64 inside a base64 ciphertext would make a file 78% larger than the images, a single base64 33%. The shell turns the images into `Blob` URLs and draws them.

**The passwords.** `password = HMAC-SHA256(password_key, copy number)`: the first 8 bytes as a number, taken modulo 35^6 (the bias is negligible: 2^64 against 1.8 billion) and written in base 35 with the alphabet above (6 characters, leading ones kept); the key is a random secret in `meta` (`html_password_key`, made on first use). Derived, not stored: no store column; a re-export gives the same password. Derived from the **copy number**, not the identifier, so that the same password can later be printed on the copy, where only the copy number is known at print time (a student is identified after the scan). They are written to `html_access/passwords.csv` (file, student, email, password) and never into `html/`: **the teacher sends each student their password** (email, in class), the first version's way to deliver it.

## Delivery to the students (partly settled 2026-11-12)

The files are shared on **Moodle or in a OneDrive folder**, not sent by email. Both usually serve an `.html` as a download, so the student **downloads the file and opens it from their disk** (a local file, opened by the browser). Consequences:

- Everything the page needs runs from a local `file://` page: Web Crypto must be available there (browsers treat local files as a secure context; to confirm), and the shell must not need a network.
- On a shared folder every student may see every file: hence the encryption, and the choice of file names (2026-11-12): **with ID names the student finds their own file by their ID in the shared folder** (no upload to each student's private Moodle space, the long task this option avoids); with token names a student has to be told which file is theirs (the file name, or, on Moodle, the file attached to their own entry). How the file name and the password reach each student is **not decided yet**; `passwords.csv` carries the file name, the student, the email and the password, so a mail merge or a Moodle upload script can be done by hand.
- A phone may not open a downloaded `.html` at all (some file viewers show it as text). The test below tells.
- **Result of the Moodle test (2026-11-12, a PC, Edge 157 on Windows, a downloaded file opened from disk): Moodle accepts the `.html` and serves it unchanged; the downloaded page opened from `file://` (a secure context: true), the inline script ran, the data-URI image drew on a canvas, right-click was blocked, PBKDF2 then AES-GCM encrypted and decrypted, and a wrong password was rejected. `localStorage`, blob web workers and IndexedDB are allowed there (the plan still uses none of them).** The same on Firefox 159 (all tests pass). Not tested: a phone (the students use PCs, so left out on purpose), Safari, and a Moodle page that shows the file in the browser instead of downloading it.
- **The test that replaced stage 0 for this path (done)** (the user, before stage 3): upload `Downloads/omr-sharepoint-test/omr-test.html` to Moodle (the OneDrive folder test is left out for now, 2026-11-12: Moodle is the channel to settle first), download it from a second account, open the downloaded file on a laptop and on a phone, and report which lines pass (the file in its folder was updated 2026-11-12 to 1,000,000 iterations and a 6-character password).

## Who may open which file: identifier, email and the manifest

Used by the password step to fill the `email` column of `passwords.csv`, and by the host-permission manifest (later). Access control needs an **email per student**. In the author's institution the identifier is the email; in others it is a student ID. Setting (Export tab, saved in `gui.toml`; per exam in `exam.toml` if it must differ):

| `email_from` | meaning |
|---|---|
| `identifier` (default) | the identifier is the email (class list with an email column) |
| `template` | an email built from the identifier, e.g. `{id}@uni.edu` |
| `table` | a CSV/Excel lookup table (identifier, email), read with the same dialog as the class list (`gui/common.class_list_dialog`) and kept in the export folder |

The template takes `{id}`, `{first_name}` and `{last_name}`. A user-written function is not accepted (decided 2026-11-12: it would run code from a setting); a template plus a table cover the cases.

**The manifest** `access.csv` in `html_access/` (not uploaded), written for the host-permission path (later): `file,email` for the exported students only. A script for the first host, `omr/hosting/sharepoint_permissions.ps1` (PnP PowerShell, run by the teacher after the upload), reads it, breaks the inheritance of each file and grants Read to the matching user. The script is a package data file, documented, with a dry-run option. Another host uses the manifest or ignores it.

## What is exported and what is skipped

Exported: copies in `store.graded_copies()` whose sheet is `confirmed`, with a student that has an identifier. Skipped, each with its reason in a **report dialog** (like the Aggregate import report) and in `export_report.csv`:

- identification not confirmed (`unidentified`, `proposed`), or unassigned (`g.assign_none`);
- absent students (they have no exam to see; `store.absent_copies()`, listed apart in the report; unassigned copies are out of `graded_copies()` already);
- typed students with no identifier (`students.row` NULL, key `copy:<n>`);
- no email, **only when the host-permission manifest is asked for**: the identifier is not an address and the template/table gives none. With the password step alone, a student with no email is exported and the `email` column of `passwords.csv` is empty.

The report offers: go to Identification, or open the class list. After a fix, export again. Nothing is guessed or filled in.

## Files in the export folder

```
export/
  html/                          what is uploaded or sent: the pages only
    <name>.html                  one per exported student: a token (k7q2...) or the ID (ana.lopez26)
  html_access/                   stays on the teacher's computer
    passwords.csv                file, student, email, password (password step)
    access.csv                   file, email (host permissions, later)
    export_report.csv            every copy: exported or skipped and why, with the student and the file name
    sharepoint_permissions.ps1   copied from the package, with a short README.txt (later)
```

**The file name: a token or the student's ID, an option at export** (changed 2026-11-12; first decided as the token only). Why both: uploading one file to each student's private Moodle space is a long task, so the teacher may prefer **one shared folder where each student finds their own file by their ID**; a random token suits a host or a mail where the list of file names must not show who took the exam. The Export tab has a choice **"File names: Token / Student ID"** (remembered in `gui.toml`, in `EXPORT_KEYS`; the default is still to settle: the user's use is the shared folder, the safer default is the token).

- **Student ID names**: the identifier normalised as the class-list matching does (lower case, trimmed, cut at the `@`), with the characters a file name cannot hold replaced (`_safe`): `ana.lopez26.html`. Two students with the same name after that (the same part before the `@`) are **both skipped, with the reason in the report** (nothing is guessed); the corrector fixes the identifier or picks the token. The file list of the shared folder then names every student who took the exam, and a page's address does too: the password is what keeps a student out of another's page, so **the Export tab warns when ID names are chosen with the password switch off** (a folder anyone can read, files anyone can open), and the docs say that the names are public to whoever sees the folder.
- **Token names** are as follows; the rest of this list holds for both names.
- **The name is stable** (both kinds): re-exporting a student gives the same file name, so a host's permissions on an uploaded file still apply and the page is replaced, not duplicated. Changing from one kind of name to the other replaces the pages of the export folder (`html/` only holds the last export's); the old files on a host are removed by hand.
- **The token** is `HMAC-SHA256(token_key, identifier)` cut to 16 base32 characters (80 bits, not guessable); the identifier is normalised first (lower case, trimmed, as the class-list matching does), or a class list re-imported with another casing would give new tokens, duplicate pages and lost permissions. The key is a random secret kept in `meta` (`html_token_key`), **made only when a token export is first made** (an ID-named export needs only the password key): no new table or column, and it travels in the snapshot with the store. Without the key, a token cannot be linked to a student.
- **A student with no identifier cannot be exported** (already a skip reason), so every name, token or ID, comes from an identifier.
- **The mapping lives only in `html_access/`**, never in `html/`: the passwords, `access.csv` and the report name students (with token names, the file name does not), so the teacher uploads `html/` and keeps the other folder. The README says so.
- **Deleting an old page** from a host (a student no longer exported, a key lost) is by hand; the report lists the file names of the last export.

## Key safety (decided 2026-11-12)

Every password (and every token, with token file names) comes from a key in `meta`. If the store is lost or rebuilt, a re-export would make a new key and every password already given out would stop working. So: when `html_access/passwords.csv` (or a `html/` page) already exists and the key is missing, the export **warns and asks for confirmation** before making a new key, saying that the earlier passwords and file names stop working; without a yes, nothing is written. The HTML export also updates the snapshot, so that the key is saved with the results store (the snapshot copy of the store is otherwise made only at an Export). The later copy-ID printing needs the same key before any results store exists (the store is made at Read): where the key then lives (the exam's `exam.toml`, a file in `build/`) is to settle in that step, with the `TEMPORARY` rules for the stores that already hold a key.

## Fingerprint, snapshot, packaging

The HTML export reads the same tables as the annotated PDFs (`export.EXPORTED`); the test that checks the tables (`test_part4`, SQLite authorizer) still applies. **It has its own fingerprint**, `html_export_hash` in `meta`: the Export tab exports each output on its own, and the one `export_hash` would mark the PDFs current after an HTML export. The choices that only the HTML export has (email mapping, image quality, the letter grade switch, the password switch, the kind of file names) go into its options (`EXPORT_KEYS`). The keys `html_token_key` and `html_password_key` live in `meta`, which cannot join `EXPORTED` (it holds the hashes): they are read outside the authorized export path, so the authorizer test is not tripped. **Neither `html/` nor `html_access/` goes into the snapshot zip** (decided 2026-11-12: the pages are larger than the PDFs and are rebuilt by exporting again; `html_access/` holds the passwords in clear, and they are derived from the key in the store, which the snapshot keeps, so they are rebuilt too: the snapshot holds no plaintext password). A forgotten password is answered from the app: the export report has a **"Show password"** action per student (derived on the spot, nothing stored).

Packaging: `omr/hosting/*.ps1` and any static file (a `.js` or `.css` kept as a file) need `package-data` in `pyproject.toml`: Windows uses a plain `pip install .`. New dependency: `cryptography` (see above); `hmac` and `base64` are the standard library, cv2 does JPEG/WebP.

## Stages

1a. **Split `annotated_pdf`** into building and saving (move-only commit, no logic change; the PDF tests stay green).
1. **The page**: a function that takes a store, a copy and the options and returns the page (`omr/export/html.py`), tested on the test exam (file size, no network reference, question count). No GUI. The plain page; the browser script is a file in the package, tried by hand in a browser.
2. **The encryption**: check `cryptography` first (declared requirements, `test_offline`); then the container, the key derivation, the shell page with its form; a Python test that decrypts a file with the same parameters the browser uses (a known-answer test, since the tests have no browser; Python and the browser script both **uppercase and strip the spaces** of the typed password before PBKDF2, and the test feeds a mixed-case input with spaces to prove it); the user opens one file in a browser.
3. **The export**: `export_html(store, out_dir, ...)` with the selection rules, the file names (token or ID, the collision skip), the passwords, `passwords.csv`, the report, the size check; tests for every skip reason and for both kinds of name (stable on re-export, no token key made for ID names).
4. **The Export tab**: a section HTML export (an "HTML for students" switch, the password and letter grade switches, the "File names: Token / Student ID" choice with its warning when ID names have no password, the email setting with its table dialog, a Preview of one student's page opened in the system's browser, the report dialog with its "Show password" action, the confirmation before a new key).
5. **Docs**: `docs/workflow.md`, `no_git/COMMANDS.md`, `ARCHITECTURE.md`; the honest note on screenshots and on the password's strength.

**Later, each its own step**
- **The "copy ID" on the copies**: the password printed silently on every copy (below).
- **SharePoint**: stage 0, the user uploads a hand-made test page (inline script, a data-URI image on a canvas, a blocked right-click, a `crypto.subtle` call) and opens it from a second account (`Downloads/omr-sharepoint-test/omr-test.html`, written 2026-11-12); then the `access.csv` manifest and `sharepoint_permissions.ps1` (tried on a real library: omr cannot test it). Stage 0 also tells whether Web Crypto runs in SharePoint's sandbox; the encrypted bundle is the same file there.

## The "copy ID" printed on the copies (later)

The user's idea (2026-11-12): the password printed **silently, on every copy, as a "copy ID"** that goes unnoticed when placed well in the layout, for example just before the info bubble or above the header, with no instruction wording on the sheet (the earlier wording "Write down this password..." in the instructions space is dropped). It is the same value as the derived password (`HMAC` of the copy number), so the students of exams already printed get theirs by `passwords.csv` and nothing changes for them. To settle when planned: how the students learn that the code is their password (told in class, or on the page that asks for it); that the scan reads and ignores it; where the key is made (at the first print, or when the exam is created, since it must exist before the copies are printed); the style and layout change, a risk for copies already printed (the `TEMPORARY` rules of `CLAUDE.md`).

**Settled 2026-11-13 (the user):**
- The text is **"Copy ID: XXXXXX"**, aligned to the right, on page 1 only, in the empty band by the header, stamped by `printing.py` on the exam copies PDF (like the footer and the QR codes), so `omr.typ` and the layout file do not change. It must stay clear of the markers, the QR square and every answer area.
- Printed by default.
- The students are told by their teachers, the day of the exam, to write the code down: nothing about it on the sheet.
- Read ignores it completely (it reads by the layout's positions and the QR codes).
- The key is made when the copies are first printed, the first time the snapshot is made (the store does not exist before the first Read), and written to its own file `build/exam.key`, which the snapshot keeps; from then on only the snapshot's copy is read (the snapshot is the truth). The store's `meta` key (`html_password_key`) of exams exported before stays as a `TEMPORARY` fallback, and is copied to `build/exam.key` at the next print, so the passwords given out stay valid.

## Open points

- Regenerating the keys (new tokens or passwords for everyone, e.g. after a leak; a button in the Export tab, with the warning that the old pages must be removed from the host): left out for now, cheap to add later.
- (Settled 2026-11-12: the password switch is on by default and remembered in the user settings, `gui.toml`, like the other Export tab choices.)
- (Settled 2026-11-12: the password has 6 characters from a 39-character alphabet without look-alikes, case-insensitive, PBKDF2 at 1,000,000 iterations.)
- (Settled 2026-11-12, stage 4: the default kind of file name is the student ID, the user's use being a shared Moodle folder; the warning shows when ID names have no password.)
- (Settled 2026-11-12: the file name is a token or the student's ID, an option at export; the letter grade is optional; the layout is light cards; the texts are English; the email comes from the identifier, a template or a table; comments stay drawn on the image; `html/` stays out of the snapshot.)
