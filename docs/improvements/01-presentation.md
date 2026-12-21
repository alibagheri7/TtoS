# Repository presentation

- [x] **01. README accuracy**  
  The [README](../../README.md) covers installation, a first text export, local voice setup, and development commands.

- [x] **02. Project name**  
  The repository, README, Python package metadata, Qt application, and main window all use **TtoS**.

- [x] **03. Folder layout**  
  [Application code](../../ttos/), [artwork](../../logo/), [developer tools](../../tools/), and [automated tests](../../tests/) have separate directories.

- [x] **04. Project metadata**  
  [pyproject.toml](../../pyproject.toml) declares Python 3.11 or later, the reader dependencies, and separate extras for Kokoro, Piper, tools, and development.

- [x] **05. Obsolete code**  
  The unreachable crop and Kokoro implementations have been removed. The active paths use the [PDF parser](../../ttos/ingestion/pdf_parser.py) and [speech backends](../../ttos/synthesis.py).

- [x] **06. Development leftovers**  
  Speech synthesis no longer prints document excerpts or generates placeholder tones. The sample EPUB and manual diagnostics live in `tools/`. The [window selection test](../../tests/test_window_selection.py) runs under pytest.

- [x] **07. Code style**  
  Ruff checks imports and formatting across the application, tools, and tests. The [development instructions](../../README.md#development) include both checks.
