# Ebook Reader

A PySide6-based reader with text-to-speech. The project is organized for clarity: all UI under `scripts/ui`, a single ingestion package under `scripts/ingestion`, and developer utilities under `scripts/dev`.

## Project layout

- `scripts/ui/` — App UI and helpers (Qt/PySide6)
  - `app.py` main window; `selection_manager.py` page-range logic
  - `tts_kokoro.py` synthesis integration; `synthesis_worker.py` background TTS
  - `dev_test_selection.py` headless UI behavior test
- `scripts/ingestion/` — Canonical ingestion package
  - `pdf_parser.py`, `epub_parser.py`, `cleaners.py`, `models.py` (`Chapter`, etc.)
- `scripts/dev/` — Developer tools and demos
  - `smoke_test_pdf.py` quick ingestion sanity-check
- `models/` — Local model assets (e.g., Kokoro ONNX + voices, Piper)
- `github/` — Roadmap and meta files

## Quick run (VS Code tasks)

- Headless UI test (validates selection persistence):
  - Run Task → “run headless selection test”
  - Uses `QT_QPA_PLATFORM=offscreen` and prints a success line when passing.
- Ingestion smoke test (requires a sample PDF path):
  - Run Task → “smoke test: parse PDF”
  - Enter the absolute path to a small PDF; the script prints title/length/preview.

## Supported document formats

The “Open Document” action in the UI understands multiple formats:

- **PDF** via PyMuPDF (`fitz`) with cropping support and per-page rendering.
- **DOCX** via `python-docx`, chunked into pseudo-pages for selection.
- **EPUB** via `ebooklib` + `beautifulsoup4`, producing chapter-based selections.

## Notes on models

Kokoro (English):

- Expected layout under `models/kokoro/`:
  - `82M-v1.0/onnx/model.onnx` (preferred for voices-v1.0)
  - or `82M-latest/onnx/model.onnx`
  - `voices-v1.0.bin` either at `models/kokoro/voices-v1.0.bin` or within a version subfolder
- The UI uses `scripts/ui/tts_kokoro.py::find_kokoro_onnx_files()` to locate these.
- If `voices-v1.0.bin` is found but `82M-v1.0/onnx/model.onnx` is missing, you’ll be prompted to fetch it.

Piper (Persian):

- Models live under `models/piper/...`. Current UI wiring treats Piper as optional and not yet enabled in the synth flow.

Quick check:

- Ensure `models/kokoro/82M-v1.0/onnx/model.onnx` exists and `models/kokoro/voices-v1.0.bin` exists.
- If missing, use your existing downloader in `scripts/dev` or place files manually.

## Development conventions

- Single canonical ingestion module is `scripts/ingestion` (UI and tools import from here).
- All UI code is in `scripts/ui`; test harnesses live in `scripts/ui/dev_test_selection.py`.
- Dev-only utilities and ad-hoc scripts live in `scripts/dev`.

## Troubleshooting

- Offscreen font warning (benign): you may see `Unknown font family 'Times New Roman'` in headless runs; it can be ignored or overridden by setting a default Qt font.
- If Qt fails to initialize in headless mode, confirm `QT_QPA_PLATFORM=offscreen` is set (the VS Code task handles this).
