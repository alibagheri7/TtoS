import re

LIGATURES = {
    "\x06": "",
    "\x0b": "",
    "\x0c": "",
    "\ufeff": "",
    "\u00a0": " ",
    "\ufb01": "fi",
    "\ufb02": "fl",
}

LINE_HYPHEN_RE = re.compile(r"(?<=\w)-\n(?=\w)")
MULTISPACE_RE = re.compile(r"[ \t\x0b\x0c\u00A0]+")
MULTINEWLINE_RE = re.compile(r"\n{3,}")


def basic_clean(text: str) -> str:
    """Normalize whitespace, ligatures, and words split across lines."""
    for k, v in LIGATURES.items():
        text = text.replace(k, v)
    text = LINE_HYPHEN_RE.sub("", text)
    text = MULTISPACE_RE.sub(" ", text)
    text = MULTINEWLINE_RE.sub("\n\n", text)
    return text.strip()
