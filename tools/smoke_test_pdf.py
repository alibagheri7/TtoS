"""Print a short preview of a local PDF."""

import sys

from ttos.ingestion.pdf_parser import parse_pdf


def main(pdf_path: str, page_limit: int | None = None) -> None:
    chapters = parse_pdf(pdf_path, page_limit=page_limit)
    ch = chapters[0]
    print("Title:", ch.title[:120])
    print("Chars:", len(ch.text))
    print("Preview:\n", ch.text[:800])


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m tools.smoke_test_pdf <path-to-pdf> [page_limit]")
        sys.exit(1)
    pl = int(sys.argv[2]) if len(sys.argv) >= 3 else None
    main(sys.argv[1], page_limit=pl)
