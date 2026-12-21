# Document ingestion

The parsers extract text without opening a Qt window. The reader uses these results to build selectable sections.

| Function | Result |
| --- | --- |
| [`parse_epub(path)`](epub_parser.py) | A list of nonempty chapters in reading order. Titles come from the table of contents or the document itself. |
| [`parse_pdf(path)`](pdf_parser.py) | One `Chapter` containing the extracted text and a zero-based page range. Use `page_limit` to read a prefix or `auto_header_footer=True` to detect repeated margins. |
| [`parse_docx(path)`](docx_parser.py) | A list of text sections built from Word paragraphs. Tables and images are omitted. |

[`basic_clean`](cleaners.py) normalizes whitespace, ligatures, and hyphenated line breaks. [EPUB chunking](epub_chunking.py) estimates reading times and splits long chapters into shorter sections. PDF extraction requires a text layer and does not perform OCR.

From the repository root, run `python -m tools.sample_epub` to generate and parse a temporary two-chapter book.
