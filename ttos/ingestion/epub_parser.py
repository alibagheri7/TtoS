from typing import Dict, List
from .models import Chapter
from .cleaners import basic_clean


def parse_epub(path: str) -> List[Chapter]:
    try:
        from ebooklib import epub, ITEM_DOCUMENT  # type: ignore
        from bs4 import BeautifulSoup  # type: ignore
    except Exception as e:
        raise ImportError("EbookLib and bs4 are required for EPUB parsing") from e

    book = epub.read_epub(path)
    chapters: List[Chapter] = []

    # Build a lookup from href/file name to TOC title so we can prefer author-defined names
    toc_titles: Dict[str, str] = {}

    def _collect_toc_titles(entries):
        for entry in entries or []:
            try:
                href = getattr(entry, "href", None)
                title_val = getattr(entry, "title", None)
                if href and title_val:
                    key = str(href).split("#")[0]
                    toc_titles[key] = str(title_val).strip()
            except Exception:
                pass
            children = getattr(entry, "children", None)
            if children:
                _collect_toc_titles(children)

    try:
        _collect_toc_titles(book.toc if hasattr(book, "toc") else [])
    except Exception:
        pass

    spine_items = []
    for k, is_linear in book.spine:
        item = book.get_item_with_id(k)
        if item and item.get_type() == ITEM_DOCUMENT:
            spine_items.append(item)

    if not spine_items:
        spine_items = [i for i in book.get_items() if i.get_type() == ITEM_DOCUMENT]

    for idx, item in enumerate(spine_items):
        html = item.get_content().decode("utf-8", errors="ignore")
        soup = BeautifulSoup(html, "html.parser")
        title = None
        filename = None
        try:
            if hasattr(item, "file_name"):
                filename = str(item.file_name)
            elif hasattr(item, "href"):
                filename = str(item.href)
            elif hasattr(item, "get_name"):
                filename = str(item.get_name())
            if filename:
                filename = filename.split("#")[0]
        except Exception:
            filename = None

        if filename and filename in toc_titles:
            title = toc_titles.get(filename)
        try:
            if not title:
                meta_titles = item.get_metadata("DC", "title") if hasattr(item, "get_metadata") else []
                if meta_titles:
                    meta_val = meta_titles[0]
                    if isinstance(meta_val, (list, tuple)) and meta_val:
                        meta_val = meta_val[0]
                    if meta_val:
                        title = str(meta_val).strip() or None
        except Exception:
            title = None
        try:
            if not title and hasattr(item, "get_title"):
                title = (item.get_title() or "").strip() or None
            if not title and hasattr(item, "title"):
                raw_title = item.title
                if isinstance(raw_title, (list, tuple)):
                    raw_title = raw_title[0] if raw_title else ""
                title = (raw_title or "").strip() or None
        except Exception:
            title = None
        if not title and soup.title and soup.title.string:
            title = soup.title.string.strip()
        if not title:
            h = soup.find(["h1", "h2", "h3"]) or soup.find("title")
            title = h.get_text(strip=True) if h else f"Chapter {idx+1}"
        for t in soup(["script", "style"]):
            t.decompose()
        text = soup.get_text("\n")
        text = basic_clean(text)
        if text:
            chapters.append(Chapter(title=title, text=text, index=idx))

    if not chapters:
        raise ValueError("No textual chapters found in EPUB")

    return chapters

