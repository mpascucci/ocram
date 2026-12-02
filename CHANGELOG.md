# Changelog

What changed in each release, from the user's point of view. The version is the one in `pyproject.toml`; each release is a git tag `vX.Y.Z`. Versions below 1.0 are an alpha: anything may change between minor versions.

## Unreleased

## 0.1.0 (2026-12-02)

The first public release, an alpha. OCRam writes an exam in Typst, prints numbered copies with QR codes, reads the scanned copies (multiple choice read automatically, handwritten answers graded question by question on a computer or a tablet), exports the results and aggregates the scores of several exams. Students can be identified from their handwriting, and answers transcribed, by local Ollama models. Everything runs offline, on your computer.