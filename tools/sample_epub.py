"""Build and parse a small EPUB without leaving a file on disk."""

import os
import tempfile

from ebooklib import epub

from ttos.ingestion.epub_parser import parse_epub


def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "sample.epub")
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
        epub.write_epub(path, book)

        chapters = parse_epub(path)
        for ch in chapters:
            print(ch.index, repr(ch.title), repr(ch.text[:40]))


if __name__ == "__main__":
    main()
