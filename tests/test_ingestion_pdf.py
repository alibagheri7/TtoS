import os
import tempfile
import unittest

try:
    import fitz  # PyMuPDF
    HAS_FITZ = True
except Exception:  # pragma: no cover
    HAS_FITZ = False

from ttos.ingestion.pdf_parser import parse_pdf


@unittest.skipUnless(HAS_FITZ, "PyMuPDF not available")
class TestPDFParser(unittest.TestCase):
    def test_parse_pdf_basic(self):
        # Create a tiny temporary PDF with 2 pages
        with tempfile.TemporaryDirectory() as td:
            pdf_path = os.path.join(td, "sample.pdf")
            doc = fitz.open()
            page1 = doc.new_page()
            page1.insert_text((72, 72), "Hello PDF World")
            page2 = doc.new_page()
            page2.insert_text((72, 72), "Second Page Text")
            doc.save(pdf_path)
            doc.close()

            chapters = parse_pdf(pdf_path, page_limit=2)
            self.assertEqual(len(chapters), 1)
            self.assertIn("Hello PDF World", chapters[0].text)
            self.assertIn("Second Page Text", chapters[0].text)
            self.assertEqual(chapters[0].index, 0)
            self.assertIsInstance(chapters[0].source_range, tuple)

