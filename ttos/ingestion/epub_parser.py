import logging

from .cleaners import basic_clean
from .models import Chapter

logger = logging.getLogger(__name__)


def parse_epub(path: str) -> list[Chapter]:
    """Read nonempty chapters in spine order, preferring titles from the table of contents."""
    try:
        from bs4 import BeautifulSoup
        from ebooklib import ITEM_DOCUMENT, epub
    except ImportError as e:
        raise ImportError("EbookLib and bs4 are required for EPUB parsing") from e

    book = epub.read_epub(path)
    chapters: list[Chapter] = []

    # Build a lookup from href/file name to TOC title so we can prefer author-defined names
    toc_titles: dict[str, str] = {}

    def _collect_toc_titles(entries) -> None:
        for entry in entries or []:
            if isinstance(entry, (list, tuple)):
                _collect_toc_titles(entry)
                continue
            href = getattr(entry, "href", None)
            title_val = getattr(entry, "title", None)
            if href and title_val:
                key = str(href).split("#")[0]
                toc_titles[key] = str(title_val).strip()
            children = getattr(entry, "children", None)
            if children:
                _collect_toc_titles(children)

    _collect_toc_titles(getattr(book, "toc", ()))

    spine_items = []
    for k, _is_linear in book.spine:
        item = book.get_item_with_id(k)
        if item and item.get_type() == ITEM_DOCUMENT:
            spine_items.append(item)

    if not spine_items:
        spine_items = [i for i in book.get_items() if i.get_type() == ITEM_DOCUMENT]

    for idx, item in enumerate(spine_items):
        content = item.get_content()
        html = content.decode("utf-8", errors="replace") if isinstance(content, bytes) else content
        soup = BeautifulSoup(html, "html.parser")
        title = None
        filename = None
        if hasattr(item, "file_name"):
            filename = str(item.file_name)
        elif hasattr(item, "href"):
            filename = str(item.href)
        elif hasattr(item, "get_name"):
            filename = str(item.get_name())
        if filename:
            filename = filename.split("#")[0]

        if filename and filename in toc_titles:
            title = toc_titles.get(filename)
        try:
            if not title:
                meta_titles = (
                    item.get_metadata("DC", "title") if hasattr(item, "get_metadata") else []
                )
                if meta_titles:
                    meta_val = meta_titles[0]
                    if isinstance(meta_val, (list, tuple)) and meta_val:
                        meta_val = meta_val[0]
                    if meta_val:
                        title = str(meta_val).strip() or None
        except (TypeError, ValueError, AttributeError, IndexError):
            logger.warning("Invalid chapter title in %s at %s", path, filename, exc_info=True)
            title = None
        try:
            if not title and hasattr(item, "get_title"):
                title = (item.get_title() or "").strip() or None
            if not title and hasattr(item, "title"):
                raw_title = item.title
                if isinstance(raw_title, (list, tuple)):
                    raw_title = raw_title[0] if raw_title else ""
                title = (raw_title or "").strip() or None
        except (TypeError, ValueError, AttributeError, IndexError):
            logger.warning("Invalid chapter title in %s at %s", path, filename, exc_info=True)
            title = None
        if not title and soup.title and soup.title.string:
            title = soup.title.string.strip()
        if not title:
            h = soup.find(["h1", "h2", "h3"]) or soup.find("title")
            title = h.get_text(strip=True) if h else f"Chapter {idx + 1}"
        for t in soup(["script", "style"]):
            t.decompose()
        text = soup.get_text("\n")
        text = basic_clean(text)
        if text:
            chapters.append(Chapter(title=title, text=text, index=idx))

    if not chapters:
        raise ValueError("No textual chapters found in EPUB")

    return chapters
