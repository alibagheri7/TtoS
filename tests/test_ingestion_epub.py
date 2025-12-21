import os
import tempfile
import unittest

try:
    from ebooklib import epub  # type: ignore
    HAS_EBOOKLIB = True
except Exception:  # pragma: no cover - dependency missing in CI
    HAS_EBOOKLIB = False

try:
    from bs4 import BeautifulSoup  # type: ignore
    _ = BeautifulSoup  # touch symbol to appease linters
    HAS_BS4 = True
except Exception:  # pragma: no cover - dependency missing in CI
    HAS_BS4 = False

HAS_EPUB_DEPS = HAS_EBOOKLIB and HAS_BS4

from ttos.ingestion.epub_parser import parse_epub


@unittest.skipUnless(HAS_EPUB_DEPS, "EbookLib and BeautifulSoup4 required")
class TestEPUBParser(unittest.TestCase):
    def test_parse_epub_basic(self):
        with tempfile.TemporaryDirectory() as td:
            epub_path = os.path.join(td, "sample.epub")

            book = epub.EpubBook()
            book.set_identifier("id123456")
            book.set_title("Sample Book")
            book.set_language("en")

            intro = epub.EpubHtml(title="Intro", file_name="chap_1.xhtml", lang="en")
            intro.content = "<h1>Intro</h1><p>Hello EPUB World</p>"

            chapter_two = epub.EpubHtml(title="Chapter 2", file_name="chap_2.xhtml", lang="en")
            chapter_two.content = "<h2>Second</h2><p>Second Chapter Text</p>"

            book.add_item(intro)
            book.add_item(chapter_two)
            book.toc = (
                epub.Link("chap_1.xhtml", "Intro", "intro"),
                epub.Link("chap_2.xhtml", "Chapter 2", "chapter_2"),
            )
            book.spine = ["nav", intro, chapter_two]
            book.add_item(epub.EpubNcx())
            book.add_item(epub.EpubNav())

            epub.write_epub(epub_path, book)

            chapters = parse_epub(epub_path)

            self.assertGreaterEqual(len(chapters), 2)
            combined = " ".join(ch.text for ch in chapters)
            self.assertIn("Hello EPUB World", combined)
            self.assertIn("Second Chapter Text", combined)
            titles = [ch.title for ch in chapters]
            self.assertIn("Intro", titles)
            self.assertIn("Chapter 2", titles)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

