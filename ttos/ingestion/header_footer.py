from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Iterable, Tuple
import random


@dataclass
class AutoBands:
    top_pct: float
    bottom_pct: float
    confidence: float
    repeated_samples: int
    total_samples: int
    left_pct: float = 0.0
    right_pct: float = 0.0


def _normalize_line(s: str) -> str:
    s = (s or "").strip().lower()
    # Remove common page number patterns
    import re
    s = re.sub(r"\bpage\s+\d+(\s+of\s+\d+)?\b", "", s)
    s = re.sub(r"^\d{1,4}$", "", s)
    s = " ".join(s.split())
    return s


def detect_header_footer_bands(doc, sample_pages: int = 12, max_pct: float = 0.15) -> Optional[AutoBands]:
    """
    Inspect up to `sample_pages` pages using PyMuPDF `get_text('blocks')` to find stable
    header and footer bands. Pages are selected randomly (unique indices); if the document
    has fewer pages than `sample_pages`, all pages are used. Returns normalized top/bottom
    percentages or None if low confidence.
    """
    try:
        import fitz  # type: ignore
    except Exception:
        return None

    n = len(doc)
    if n <= 0:
        return None
    k = max(1, int(sample_pages))
    k = min(k, n)
    if n <= k:
        pages = list(range(n))
    else:
        # Choose k unique random pages; sort for stable processing order
        pages = sorted(random.sample(range(n), k))

    # Collect candidate positions and repeated strings
    top_edges = []
    bot_edges = []
    left_edges = []
    right_edges = []
    line_freq_top = {}
    line_freq_bot = {}
    line_freq_left = {}
    line_freq_right = {}
    sampled = 0
    for p in pages:
        try:
            page = doc[p]
            rect = page.rect
            H = float(rect.height)
            if H <= 0:
                continue
            blocks = page.get_text("blocks") or []
            if not blocks:
                continue
            # Sort blocks by y0 for vertical, and by x0 for horizontal
            blocks_by_y = sorted(blocks, key=lambda b: b[1])
            blocks_by_x = sorted(blocks, key=lambda b: b[0])
            # Find top-most and bottom-most text blocks (with some text)
            top_block = None
            bottom_block = None
            for b in blocks_by_y:
                if len(b) >= 5 and isinstance(b[4], str) and b[4].strip():
                    top_block = b
                    break
            for b in reversed(blocks_by_y):
                if len(b) >= 5 and isinstance(b[4], str) and b[4].strip():
                    bottom_block = b
                    break
            if not top_block or not bottom_block:
                continue
            _, y0_t, _, y1_t, text_top = top_block[:5]
            _, y0_b, _, y1_b, text_bot = bottom_block[:5]
            # y of edges
            top_edges.append(float(y1_t) / H)  # lower edge of top block
            bot_edges.append(1.0 - float(y0_b) / H)  # distance from bottom to upper edge of bottom block

            # Track repeated normalized strings (short ones)
            nt = _normalize_line(text_top)
            nb = _normalize_line(text_bot)
            if 0 < len(nt) <= 80:
                line_freq_top[nt] = line_freq_top.get(nt, 0) + 1
            if 0 < len(nb) <= 80:
                line_freq_bot[nb] = line_freq_bot.get(nb, 0) + 1

            # Horizontal: find left-most and right-most blocks with text
            left_block = None
            right_block = None
            for b in blocks_by_x:
                if len(b) >= 5 and isinstance(b[4], str) and b[4].strip():
                    left_block = b
                    break
            for b in reversed(blocks_by_x):
                if len(b) >= 5 and isinstance(b[4], str) and b[4].strip():
                    right_block = b
                    break
            if left_block and right_block:
                x0_l, _, x1_l, _, text_left = left_block[:5]
                x0_r, _, x1_r, _, text_right = right_block[:5]
                left_edges.append(float(x1_l) / float(page.rect.width))
                right_edges.append(1.0 - float(x0_r) / float(page.rect.width))
                nl = _normalize_line(text_left)
                nr = _normalize_line(text_right)
                if 0 < len(nl) <= 80:
                    line_freq_left[nl] = line_freq_left.get(nl, 0) + 1
                if 0 < len(nr) <= 80:
                    line_freq_right[nr] = line_freq_right.get(nr, 0) + 1
            sampled += 1
        except Exception:
            continue

    if sampled < 3:
        return None

    # Compute quantile-based bands; cap by max_pct
    def quantile(vals, q: float) -> float:
        if not vals:
            return 0.0
        vs = sorted(vals)
        idx = max(0, min(len(vs) - 1, int(q * (len(vs) - 1))))
        return float(vs[idx])

    top_pct = min(max_pct, max(0.0, quantile(top_edges, 0.8)))
    bot_pct = min(max_pct, max(0.0, quantile(bot_edges, 0.8)))
    left_pct = min(max_pct, max(0.0, quantile(left_edges, 0.8))) if left_edges else 0.0
    right_pct = min(max_pct, max(0.0, quantile(right_edges, 0.8))) if right_edges else 0.0

    # Repetition score: fraction of pages sharing a top/bottom line
    rep_top = max([c for s, c in line_freq_top.items() if s], default=0)
    rep_bot = max([c for s, c in line_freq_bot.items() if s], default=0)
    rep_lr = max([c for s, c in line_freq_left.items() if s], default=0)
    rep_rr = max([c for s, c in line_freq_right.items() if s], default=0)
    rep_pages = max(rep_top, rep_bot, rep_lr, rep_rr)
    conf_geom = 0.0
    try:
        # Confidence heuristic combining presence of edges and repetition
        presence_v = (1.0 if top_pct > 0.0 else 0.0) + (1.0 if bot_pct > 0.0 else 0.0)
        presence_h = (1.0 if left_pct > 0.0 else 0.0) + (1.0 if right_pct > 0.0 else 0.0)
        presence = 0.5 * (0.5 * min(1.0, presence_v) + 0.5 * min(1.0, presence_h))
        repetition = min(1.0, rep_pages / max(1, sampled))
        conf_geom = max(0.0, min(1.0, 0.5 * presence + 0.5 * repetition))
    except Exception:
        pass

    if conf_geom < 0.5:
        return None

    # Ensure minimal content gap
    min_gap = 0.05
    if top_pct + bot_pct > 1.0 - min_gap:
        total = 1.0 - min_gap
        s = top_pct + bot_pct
        if s > 0:
            scale = total / s
            top_pct *= scale
            bot_pct *= scale
    if left_pct + right_pct > 1.0 - min_gap:
        total = 1.0 - min_gap
        s = left_pct + right_pct
        if s > 0:
            scale = total / s
            left_pct *= scale
            right_pct *= scale

    return AutoBands(
        top_pct=top_pct,
        bottom_pct=bot_pct,
        left_pct=left_pct,
        right_pct=right_pct,
        confidence=conf_geom,
        repeated_samples=rep_pages,
        total_samples=sampled,
    )

