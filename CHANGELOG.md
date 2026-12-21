# Changelog

What changed in each release, from the user's point of view. The version is the one in `pyproject.toml`; each release is a git tag `vX.Y.Z`. Versions below 1.0 are an alpha: anything may change between minor versions.

## Unreleased

## 0.2.0 (2026-12-21)

- Grading: dragging to draw an error line now behaves the same every time, including a release outside the answer.
- Grading: a mark made near the edge of an answer stays on it, instead of counting out of sight.
- Grading: the manual score can be typed from the keyboard. OK also confirms the answer, reopening edits the score, and a button removes it.
- Printing: choice of one-sided or two-sided copies.
- Import: the parts of a question are more often kept together.
- Editor: fixed the space bar not working in question titles.
- Install: fixed an installation problem on Windows.

## 0.1.0 (2026-12-02)

The first public release, an alpha. OCRam writes an exam in Typst, prints numbered copies with QR codes, reads the scanned copies (multiple choice read automatically, handwritten answers graded question by question on a computer or a tablet), exports the results and aggregates the scores of several exams. Students can be identified from their handwriting, and answers transcribed, by local Ollama models. Everything runs offline, on your computer.