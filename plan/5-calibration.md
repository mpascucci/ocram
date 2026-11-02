# Part 5: print and scan calibration

Status: implemented (2026-10-24), tested on synthetic scans (`tests/test_calibration.py`, `tests/test_gui.py`); not yet on a real print. Decisions taken with the user. See "As built" at the end. Overview in [`optical_reading.md`](optical_reading.md).

Why: the first real test (2026-10-24) printed every Libertinus glyph as an empty box (the code font was fine), and the bubble and box outlines came out barely visible. Every viewer and Ghostscript render the PDF correctly: the printer's own interpreter fails on those fonts. The reading thresholds have also only been tuned on synthetic sheets. A calibration sheet, printed and scanned once, measures all of this on the real printer and scanner.

## Decisions

- **One setup**, in a user config file: `~/.config/omr/print.toml` (`%APPDATA%\omr\print.toml` on Windows), next to `gui.toml`. Printer and scanner names are optional, entered by hand.
- **The app doesn't print or scan.** It offers the calibration sheet as a download (a link); the user prints it however they print exams, fills it in, scans it however they scan, and tells the app where the scan file is.
- **In the correction app's Settings tab**, a section of its own (steps: download, scan file, read, review, save). The generation app reads the same file and shows whether a calibration exists.
- **Benchmark only the identification models selected in Settings** (first and second), on both handwriting samples.

## The calibration sheet

A prebuilt PDF shipped with the package (`omr/calibration/`: source, PDF, layout file; rebuilt by a developer script when the style changes), so no LaTeX is needed to calibrate. It uses the package style: corner markers, page QR (`omr-calibration`), the real identification block, answer lines; positions are in its layout file like an exam's.

One page (until 2026-10-25 two; the first real print showed that a second page and the banner were not needed):
- a one-line banner "Calibration Page", then the identification block (no printed email domain: the whole address, @gmail.com included, is handwritten on a full-width line), with a given name and email to write in capitals, the instruction above the boxes;
- an answer area of two lines with a given sentence to copy in normal handwriting;
- bubbles to fill, to fill and cross out, and to leave empty: circles and, since 2026-10-28, the checkbox squares (`cal-square`);
- outline samples: circles, squares and answer lines at several greys and thicknesses (the current one first);
- a font table: each candidate font set (Libertinus, TeX Gyre, Latin Modern; serif and sans, regular and bold) and the code font, one row each, in two columns: as built by pdfTeX, and rewritten by Ghostscript (embedded as CFF, which often gets around printer font bugs without changing the look; layout labels `gs-...`).
- All other text (instructions, labels) is an image at 600 dpi, so it prints whatever the printer does with fonts (on the first real print, Libertinus as built came out as boxes, rewritten it printed well); only the samples are fonts. `omr/make_calibration.py` puts the page together: the pdfTeX build with its text removed except the "as built" column, the "rewritten" column pasted from a Ghostscript copy, the text image on top. Markers, QR code, boxes, bubbles and outline samples stay vector graphics.

## Reading the scan

The scan is aligned like an exam page (markers, QR), then:

- **Fonts:** each sample is compared with its rendering from the PDF (correlation, small shifts allowed): printed correctly or not.
- **Outlines:** the darkness of each sample's printed outline in the scan; the lightest one that is clearly visible is chosen for bubbles and boxes, and the same for answer lines.
- **Bubbles:** fill and outside ink of the filled, crossed and empty bubbles give the reading thresholds (between the classes, kept within sane limits).
- **Geometry:** marker residuals, rotation, and the printed scale when the scan has a known paper size (warns about "fit to page").
- The result opens in a dialog (report, warnings, the crops of the font table, outlines and bubbles; Save these print settings, Close); the Settings page keeps the steps, the saved calibration and a Show the results button to reopen it.
- 2026-11-02: the procedure is a wizard (a dialog with vertical steps, from the Calibration wizard button of the calibration page): name the setup, print the sheet, fill it in, scan it, read the scan (the results in a dialog over the wizard: Save these print settings, Close; Show the results in the step), benchmark (optional; its table in the step); the page keeps the saved calibration and the Last benchmark results dialog. Later the same day the page and the `omr calibrate-gui` command were removed: the saved calibration, the Calibrate button (in its title) and Last Handwriting benchmark are in the home screen's Printer and scanner calibration card.

## What the settings change

- **Font and embedding** (rule chosen 2026-10-25, after the first real calibration): the first font set of the sheet (Libertinus, TeX Gyre, Latin Modern) that prints as built; else the first that prints once rewritten by Ghostscript (if installed); else the pages printed as images (always works, larger file). A set counts only with the code font of the same column.
- **Outline colours and thickness** (bubbles, identification boxes, answer frames; answer lines).
- **Bubble thresholds.**

How they are applied:

- **Build** (generation app, `omr build`): gives the font, colours and thickness to the style as Typst `sys.inputs` (`printconfig.typst_inputs`; until the Typst branch, `build/latex/omr-print.tex`), and records them in the items file, so that Make exam copies PDF warns when the calibration changed since the build.
- **Make exam copies PDF:** fonts rewritten by Ghostscript, or pages rasterized, if the calibration says so; the settings used are recorded in `build/exam.json` (so in the snapshot).
- **Read:** bubble thresholds from the snapshot's `exam.json`, else the defaults.

## Benchmark

For each identification model of Settings: the identification prompt on the identification block, and the transcription prompt on the cursive sample; character error rate against the given texts, and seconds. Stored in `print.toml`; shown as a table in a dialog, at the end of a benchmark and from **Benchmark results** at the top of the Settings card (the latest benchmark, also in a later session; 2026-10-25).

## Command line

`omr calibrate sheet [--out file.pdf]`, `omr calibrate read <scan> [--save]`, `omr calibrate benchmark <scan>`.

## As built

- **Sheet:** `omr/calibration/calibration.tex`, built by `omr/make_calibration.py` into `calibration.pdf` and `calibration.omr.csv` (row kinds `cal-font`, `cal-outline`, `cal-line`, `cal-bubble`, `cal-square`, plus the identification block and one answer area). The instructions are in the code font, so they print even when the text font doesn't.
- **Fonts:** correlation with the PDF rendering, ok from 0.6 (on synthetic scans: 0.99 printed, 0.24–0.30 as boxes). Font sets: Libertinus (current), TeX Gyre (Pagella + Heros), Latin Modern; a set counts only if its four samples and the code font print. The identification block's domain line now takes the rest of the line (at most 50 mm), since fonts differ in width (since 2026-10-25 exams have no domain line: one email line, as on this sheet).
- **Outlines:** contrast of the printed outline in the scan (paper minus the darkest pixels around it); the lightest sample at 90% of the default's on-screen contrast is chosen. On a clean synthetic scan the default 0.4pt outline loses about 40% to blur, so the same grey at 0.8pt is proposed.
- **Bubbles:** `filled_min` = 0.6 × the lightest filled circle (0.15–0.5), `empty_max` just above the empty ones, `cross_outside` halfway between the crossed circles and the others; defaults kept, with a warning, when the marks don't separate. Since 2026-10-28 circles and squares together (one set of thresholds, as the reading uses), each relative to the empty ones of its shape; squares filled with much less ink than the circles (ticked?) give a warning, and `filled_min` comes from the circles only, not lowered to accept a tick.
- **Scale:** checked only for PDF scans of a standard paper size (phone scan apps crop the page).
- **Applied:** `gui/common.build` writes `build/latex/omr-print.tex`; Make exam copies PDF rewrites fonts (`printconfig.rewrite_fonts`, Ghostscript) or rasterizes the pages at 400 dpi, warns if the calibration changed since the build, and records the settings in `exam.json` (`print`); Read in the correction app passes `print.bubbles` to `bubbles.classify`. `omr read` on the command line keeps the default thresholds.
- **Benchmark:** the identification prompt on the identification block (error over first name, last name and email user name together) and the transcription prompt on the cursive sample; error = edit distance / length, ignoring case and spacing.

## Typst (2026-10-26, branch `typst`)

- **Sheet:** `omr/calibration/calibration.typ`, made of the exam style's pieces; `omr/make_calibration.py` compiles it with the samples and texts as `sys.inputs` (`printconfig.FONTS`, `CODE_FONT`, `OUTLINES`, `LINES`, `calibrate.TRUTH`: one source, no copy to keep in sync), writes the layout file with `omr.build.write_layout`, and draws the QR code into the square the style leaves empty. Text other than the samples is still an image.
- **Fonts:** only those bundled with Typst, so exams never depend on the computer's fonts: Libertinus Serif and New Computer Modern (regular and bold), and DejaVu Sans Mono for code; samples `<font>`, `<font>-bold`, `code`, `code-bold`, and `gs-` for the rewritten column (12). Typst embeds CFF (CID) and TrueType fonts, not Type 1 as pdfTeX did (the likely cause of the empty boxes of the first real print); Ghostscript keeps those formats and writes the font objects again, so the rewritten column may print like the other one. A saved calibration with an older font (`texgyre`, `latinmodern`) loads as Libertinus: calibrate again.
- **QR code:** when it doesn't read, the sheet is still found by its corner markers (one page), with a warning: exam pages printed and scanned like this would not be recognised, so print darker or scan better.

## Ghostscript removed (2026-10-27)

Ghostscript is no longer used (not installed on Windows; the rewritten column was a workaround for pdfTeX's Type 1 fonts, and both real Typst calibrations printed every font as built). Two embeddings are left: as built, and pages as images (PyMuPDF, 400 dpi).

- **Sheet:** one column of font samples, as built (labels `<font>`, `<font>-bold`, `code`, `code-bold`: 6); no `gs-` labels. The layout changed: print a new sheet.
- **Rule:** the first font set (Libertinus, New Computer Modern) that prints as built, together with the code font; else the pages as images.
- **Saved settings:** a `print.toml` with an embedding no longer offered (`ghostscript`) loads as pages as images (as built had failed on that printer): calibrate again to print with fonts.

