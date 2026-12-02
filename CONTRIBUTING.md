# Contributing to OCRam

Thank you for your interest. OCRam is meant to grow into a project of its community of teachers: bug reports, ideas, documentation and code are all welcome.

## Never share student data

Before anything else: **do not attach real scans, class lists, results, snapshots or exports** to an issue or a pull request, even partially or blurred. They contain personal data about students. To show a problem, reproduce it on the demo folder (below) or on a blank exam you filled in yourself, and describe the rest in words.

## Reporting a bug or proposing an idea

Open an issue on GitHub. For a bug, say:

- what you did, what you expected and what happened (the error message or the terminal output, if any);
- your system (Windows, macOS, Linux), Python version and OCRam version or commit;
- for reading problems: the printer and scanner, the scan settings (resolution, colour), and whether the calibration was done;
- for the offline AI features: the Ollama version and the models chosen in Settings.

## Setting up for development

```sh
git clone https://github.com/mpascucci/ocram.git && cd ocram
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[test]"
pytest
```

The tests don't need Ollama: they use fakes of the models. `python tests/synth.py --out <new folder>` makes a demo working folder with fake filled-in scans, to try a change in the app (`ocram gui`). `python dev/dev_gui.py gui` runs the app and reloads it when the code changes (`dev/` holds the development helpers: this launcher and `dev_inspector.py`, whose Alt+click copies where an element is made in the code).

### Install from the source

For users too, on a computer where uv can't run (the one-line installer in the [README](README.md#install) is the usual way). Requirements: Python 3.11+ (Typst, which builds the exams, is installed with the package), and, for the offline AI features, [Ollama](https://ollama.com) with a vision model (see [Offline AI features](README.md#offline-ai-features)).

```sh
git clone https://github.com/mpascucci/ocram.git && cd ocram
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install .
```

Try it on fake filled-in scans, then open the app:

```sh
python tests/synth.py --out ~/ocram-demo # a demo exam with 3 scanned copies
ocram gui                                # home screen: create, grade, aggregate, calibration
```

In Grade an exam, choose `~/ocram-demo` in Scan and read, then grade; in Create an exam, start your own exam. `ocram generate-gui` and `ocram correct-gui` open the app on that section.

To start OCRam without a terminal from then on, make a desktop and menu shortcut (or use Settings, Install and update, Shortcuts):

```sh
ocram shortcuts                          # OCRam on the desktop and in the Start menu (Mac: Applications)
```

The shortcut opens the app in a window of its own (Edge or Chrome; otherwise a browser tab), and closing the window stops it. From a terminal, `ocram gui --app-window` does the same.

The design notes (the plans and decisions behind the code, up to 2026-12-01; frozen) are kept in the tag `development-history`: [browse them](https://github.com/mpascucci/ocram/tree/development-history/plan), or copy them into the project, as a plain folder `plan/`, with `git archive development-history plan | tar -x`.

## The rules of the project

A pull request must keep these:

- **Offline only.** OCRam handles student data and never uses the network, except Ollama on the same computer (`localhost` only) and the two requests the user starts, documented in [Student data](docs/student-data.md) (the update check; the download of a Typst package an exam imports). A new network call needs the same decision and a documentation update. No dependency with telemetry or network clients: check a new or upgraded package's own requirements; `tests/test_offline.py` fails if one is loaded. (PyMuPDF stays below version 2 for this reason.)
- **Student data stays out of the repository**, tests included: tests make their own data (`tests/data/`, `tests/synth.py`).
- **Working folders and snapshots must keep opening.** Names written into them (files, keys, the `omr` names such as `build/omr.typ`, `.omr.csv` and the Typst labels `<omr>`) are read back by later versions: don't rename them without reading the old form too.
- **Names of the three PDFs**, in the code, the app and the docs: the *proof-reading exam PDF*, the *solutions PDF* and the *exam copies PDF*.
- **Long work shows a progress bar** in the app, not just a spinner.
- **Tests**: add or update tests with each change, and run the whole suite before opening the pull request.
- **Docs**: update the README, [`docs/`](docs/) and [Writing an exam](ocram/docs/writing-exams.md) when behaviour changes.

Before a large change (a new data format, a change to the working folder, a new dependency), open an issue to discuss it first.

## AI-assisted contributions

OCRam itself was developed with an AI coding assistant (see [DISCLAIMER.md](DISCLAIMER.md)). AI-assisted contributions are welcome on the same terms: you understand, review and test what you submit, and you say in the pull request which tools you used.

## Licence

OCRam is released under the GNU Affero General Public License, version 3 or later ([`LICENSE`](LICENSE)). By contributing, you agree that your contribution is released under the same licence.
