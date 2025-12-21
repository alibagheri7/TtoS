import sys
from pathlib import Path

# Allow running from repo root or this folder
if __name__ == "__main__":
    repo_root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(repo_root))

from ttos.ingestion.pdf_parser import parse_pdf  # type: ignore


def main(pdf_path: str, page_limit: int | None = None):
    chapters = parse_pdf(pdf_path, page_limit=page_limit)
    ch = chapters[0]
    print("Title:", ch.title[:120])
    print("Chars:", len(ch.text))
    print("Preview:\n", ch.text[:800])


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python smoke_test_pdf.py <path-to-pdf> [page_limit]")
        sys.exit(1)
    pl = int(sys.argv[2]) if len(sys.argv) >= 3 else None
    main(sys.argv[1], page_limit=pl)

