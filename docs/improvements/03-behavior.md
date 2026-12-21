# Application behavior

Verified with offscreen Qt tests and temporary documents in [test_application_behavior.py](../../tests/test_application_behavior.py) and range tests in [test_selection_manager.py](../../tests/test_selection_manager.py).

- [x] **16. Selection feedback**  
  Typing, Select All, Clear Selection, Select Pages and double-clicks keep the range field, highlights, selected count and saved pages in sync.

- [x] **17. Per-page crops**  
  Each PDF starts with its own saved margins and page overrides, falling back to the app defaults. Crop restoration works even without saved selections.

- [x] **18. Failed PDF imports**  
  The reader opens and reads the new PDF before replacing the active document. If opening or reading a page fails, the current preview and selections remain usable.

- [x] **19. Large page ranges**  
  Typed and button-added ranges are limited to the document before expansion, including reversed ranges.

- [x] **20. Output folder safety**  
  The write check creates and cleans up a unique temporary file. Existing files, including `.__write_test__.tmp`, remain untouched.

- [x] **21. Saved crop margins**  
  All four margins survive a restart. Older two-value settings use zero for left and right.

- [x] **22. Automatic header and footer detection**  
  When enabled, detection runs on each PDF load and preserves page-specific overrides.

- [x] **23. Selection autosave**  
  Highlights and counts update immediately. Typing saves after a 350 ms pause. Finishing an edit, switching parts or documents, and closing the window flush pending changes.

- [x] **24. Import diagnostics**  
  PDF, DOCX and EPUB failures report the error in the status bar and log the document path and exception traceback.

- [x] **25. Preview navigation**  
  The wheel scrolls a zoomed preview. Ctrl+wheel zooms from the displayed scale.
