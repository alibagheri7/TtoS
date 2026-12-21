<img src="logo/TtoS-logo.png" alt="" width="88" align="right">

# TtoS

TtoS is a desktop reader that turns selected text into MP3 files. Open a PDF, EPUB, or DOCX, group pages or chapters into parts, and use **Kokoro** for English or **Piper** for Persian. Speech runs locally once you install a voice.

## Run from source

Use Python 3.11 or later. The commands below use Python 3.11 and start in the repository root.

```sh
python -m venv .venv
```

Activate the environment with `.\.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` on macOS and Linux. Then run

```sh
python -m pip install -e .
python main.py
```

Choose **Open Document** (`Ctrl+O`), enter a range such as `1-3,5`, and select **Export Text PDF** to try the reader without a voice. Use **Add** beside **Part** to start another selection.

| Format | What you can select |
| --- | --- |
| PDF | Pages with extractable text. Adjust the crop to exclude margins. Scanned pages require OCR before import. |
| EPUB | Chapters or shorter sections from the chunking dialog. |
| DOCX | Sections made from paragraph text. The page numbers can differ from Word's print layout. |

## Create an MP3

Install the engine for your document language in the same environment. The model files are separate downloads. Keep them under `models/` at the repository root.

### English with Kokoro

```sh
python -m pip install -e ".[kokoro]"
```

Download the two files from the [Kokoro model release](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1). Create the folders below and rename the ONNX file to `model.onnx`.

| Download | Save as |
| --- | --- |
| `kokoro-v1.0.onnx` | `models/kokoro/82M-v1.0/onnx/model.onnx` |
| `voices-v1.0.bin` | `models/kokoro/voices-v1.0.bin` |

### Persian with Piper

```sh
python -m pip install -e ".[piper,tools]"
python -m tools.download_models --kokoro none --piper-fa-voice ganji
```

This downloads the [Ganji medium voice](https://huggingface.co/rhasspy/piper-voices/tree/main/fa/fa_IR/ganji/medium) and its matching `.onnx.json` configuration into `models/piper/fa/fa_IR/ganji/medium/`. Keep both files together.

### Export

Restart TtoS with `python main.py`. Open the document, select the pages or sections, check **Model** and **Output folder**, then choose **Synthesize to MP3**. Enable **One file per page** to split a part into separate files.

## Repository guide

| Path | Contents |
| --- | --- |
| [main.py](main.py) | Desktop launcher |
| [ttos/](ttos/) | Document handling, page selections, settings, export, and speech synthesis |
| [ttos/ui/](ttos/ui/) | PySide6 main window, controls, and dialogs |
| [ttos/ingestion/](ttos/ingestion/) | Document parsers, text cleanup, and EPUB chunking |
| [logo/](logo/) | Application artwork and Windows icon |
| [tools/](tools/) | Model downloads, sample documents, and manual diagnostics |
| [tests/](tests/) | Automated tests, including offscreen Qt checks |

Local models and settings stay in `models/` and `.settings/`. Git ignores both directories.

## Development

Run the following commands in the activated environment. The automated tests run without voice models or a visible desktop.

```sh
python -m pip install -e ".[dev]"
python -m pytest
python -m ruff check .
python -m ruff format --check .
```

For a quick parser check, run `python -m tools.sample_epub` or `python -m tools.smoke_test_pdf "path/to/book.pdf" 3`. The latter previews text from the first three pages. The installer and bundle checks in `tools/` require a separate Windows build.
