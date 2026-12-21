# Code structure and responsibilities

- [x] **08. Main window**  
  [MainWindow](../../ttos/ui/app.py) coordinates actions and displays results. [ReaderView](../../ttos/ui/ui_components.py) owns the controls. The [Qt worker](../../ttos/ui/synthesis_worker.py) runs an immutable audio export and passes progress and failures back to the window.

- [x] **09. UI independence**  
  [Document processing](../../ttos/documents.py), [export](../../ttos/export.py), and [speech synthesis](../../ttos/synthesis.py) run without Qt. Audio jobs capture text, output paths, model, and device before the worker starts.

- [x] **10. PDF handling**  
  [PdfDocument](../../ttos/ingestion/pdf_parser.py) owns the open file, rendering, page layout, and text extraction. The reader and `parse_pdf` share this implementation. Margin detection uses the same page layout data.

- [x] **11. Document formats**  
  [open_document](../../ttos/documents.py) prepares sections and restores selections before the reader switches documents. One window method displays all three formats. PDFs support cropping, EPUBs support chapter and chunk selection, and DOCX files use paragraph-based sections.

- [x] **12. Settings**  
  [AppSettings and SettingsStore](../../ttos/settings.py) manage defaults, validation, legacy crop values, and atomic JSON saves. Clearing the output folder restores the document folder as the default.

- [x] **13. Dialog organization**  
  Both dialogs live in [ttos.ui.dialogs](../../ttos/ui/dialogs/). Import them with `from ttos.ui.dialogs import CpuSettingsDialog, EpubChunkDialog`.

- [x] **14. Document state**  
  [Document](../../ttos/documents.py) owns the path, format, sections, and selection manager. PDF handles and crops belong to the individual PDF. A failed or canceled import leaves the active document usable.

- [x] **15. Error handling**  
  Failed actions display a message. [Error logs](../../ttos/ui/error_logger.py) include the operation, relevant path, and traceback. Recoverable failures such as unavailable chunk analysis produce a warning and preserve readable content.

## Using the reader without Qt

The same selections drive text and audio exports. Page numbers start at one. Closing the document releases the PDF handle and leaves prepared audio jobs usable.

```python
from pathlib import Path

from ttos.documents import open_document
from ttos.export import export_text_pdf, prepare_audio
from ttos.synthesis import KOKORO

with open_document("book.pdf") as book:
    book.selection.update_selection_from_text(1, "1-3,5")
    review = export_text_pdf(book, Path("output"))
    audio = prepare_audio(book, Path("output"), KOKORO)

# Requires the local speech engine and voice files described in the README.
audio.run()
```

[Workflow tests](../../tests/test_document_workflow.py) cover headless use, format changes, EPUB choices, export snapshots, and worker failures. [Settings tests](../../tests/test_settings.py) cover recovery and persistence, including failed writes. [Window tests](../../tests/test_application_behavior.py) exercise selection, cropping, previews, and failed imports.
