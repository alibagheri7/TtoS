from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Iterable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .cleaners import basic_clean
from .models import Chapter

# ---------------------------------------------------------------------------
# Chunking configuration defaults
# ---------------------------------------------------------------------------

DEFAULT_TARGET_WORDS_PER_CHUNK = 380
DEFAULT_MIN_WORDS_PER_CHUNK = 220
DEFAULT_MAX_WORDS_PER_CHUNK = 560
DEFAULT_WORDS_PER_MINUTE = 160
TARGET_WORDS_RANGE = (100, 6000)
WPM_RANGE = (80, 300)

_WHITESPACE_RE = re.compile(r"[\t\f\r]+")
_SQUEEZE_SPACES_RE = re.compile(r" {2,}")


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ChunkingConfig:
    """Configuration knobs used when generating chunk suggestions for EPUBs."""

    target_words_per_chunk: int = DEFAULT_TARGET_WORDS_PER_CHUNK
    min_words_per_chunk: int = DEFAULT_MIN_WORDS_PER_CHUNK
    max_words_per_chunk: int = DEFAULT_MAX_WORDS_PER_CHUNK
    words_per_minute: int = DEFAULT_WORDS_PER_MINUTE
    sentence_terminators: tuple[str, ...] = (
        ".",
        "!",
        "?",
        "…",
        "。",
        "！",
        "？",
        "؟",
        "；",
        "؛",
        "۔",
    )

    def with_overrides(self, **kwargs: Any) -> ChunkingConfig:
        """Return a copy of the config with selective overrides."""

        return replace(self, **kwargs)

    def with_reading_preferences(self, target: int, wpm: int) -> ChunkingConfig:
        """Use identical chunk bounds for interactive edits and saved preferences."""
        minimum = max(100, int(target * 0.6))
        maximum = max(minimum + 50, int(target * 1.5))
        return replace(
            self,
            target_words_per_chunk=target,
            words_per_minute=wpm,
            min_words_per_chunk=minimum,
            max_words_per_chunk=maximum,
        )


@dataclass
class ChunkSuggestion:
    """Represents a single synthetic chunk derived from a chapter."""

    chunk_index: int
    start_sentence: int
    end_sentence: int
    word_count: int
    estimated_seconds: float
    preview: str = ""


@dataclass
class ChapterAnalysis:
    """Summary of a chapter plus the automatically generated chunk suggestions."""

    chapter_index: int
    title: str
    raw_text: str
    sentences: list[str] = field(default_factory=list)
    sentence_word_counts: list[int] = field(default_factory=list)
    total_words: int = 0
    suggested_chunk_count: int = 1
    chunks: list[ChunkSuggestion] = field(default_factory=list)
    average_words_per_chunk: float = 0.0
    estimated_total_seconds: float = 0.0
    override_chunk_count: int | None = None

    def effective_chunk_count(self) -> int:
        """Return the chunk count that should be used (override > suggested)."""

        if self.override_chunk_count and self.override_chunk_count > 0:
            return self.override_chunk_count
        return self.suggested_chunk_count or max(1, len(self.chunks)) or 1


def _tokenize_words(text: str) -> list[str]:
    return [tok for tok in re.split(r"\s+", text.strip()) if tok]


def normalize_chapter_text(text: str) -> str:
    """Apply shared cleaners and normalize whitespace for analysis."""

    normalized = basic_clean(text or "")
    if not normalized:
        return ""
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    normalized = _WHITESPACE_RE.sub(" ", normalized)
    # tighten multiple spaces but keep intentional paragraph breaks
    normalized = _SQUEEZE_SPACES_RE.sub(" ", normalized)
    normalized = re.sub(r" ?\n ?", "\n", normalized)
    return normalized.strip()


def _unique_preserved(seq: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in seq:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _split_sentence_by_length(sentence: str, max_words: int) -> list[str]:
    tokens = _tokenize_words(sentence)
    if not tokens:
        return []
    if max_words <= 0 or len(tokens) <= max_words:
        return [" ".join(tokens)]
    chunks: list[str] = []
    for i in range(0, len(tokens), max_words):
        segment_tokens = tokens[i : i + max_words]
        if segment_tokens:
            chunks.append(" ".join(segment_tokens))
    return chunks


def split_sentences(text: str, config: ChunkingConfig | None = None) -> list[str]:
    """Split text into sentences using configured terminators with fallbacks."""

    cfg = config or ChunkingConfig()
    if not text:
        return []
    clean_text = text.strip()
    if not clean_text:
        return []

    terminators = _unique_preserved(cfg.sentence_terminators)
    if not terminators:
        terminators = list(ChunkingConfig().sentence_terminators)

    # Sort longest first so multi-character terminators win
    terminators.sort(key=len, reverse=True)

    sentences: list[str] = []
    start = 0
    i = 0
    length = len(clean_text)
    while i < length:
        matched = None
        for term in terminators:
            if clean_text.startswith(term, i):
                matched = term
                break
        if matched:
            end = i + len(matched)
            segment = clean_text[start:end].strip()
            if segment:
                sentences.append(segment)
            i = end
            while i < length and clean_text[i].isspace():
                i += 1
            start = i
            continue
        i += 1

    if start < length:
        tail = clean_text[start:].strip()
        if tail:
            sentences.append(tail)

    expanded: list[str] = []
    for sentence in sentences:
        expanded.extend(_split_sentence_by_length(sentence, cfg.max_words_per_chunk))

    if not expanded:
        # Fallback: chunk by max words if no terminators were found
        words = _tokenize_words(clean_text)
        if not words:
            return []
        expanded.extend(
            " ".join(words[i : i + cfg.max_words_per_chunk or len(words)])
            for i in range(0, len(words), max(cfg.max_words_per_chunk, 1))
        )
    return [s.strip() for s in expanded if s and s.strip()]


def sentence_word_counts(sentences: Sequence[str]) -> list[int]:
    return [len(_tokenize_words(s)) for s in sentences]


def _build_preview(sentences: Sequence[str], limit: int = 160) -> str:
    if not sentences:
        return ""
    combined = " ".join(sentences).strip()
    if len(combined) <= limit:
        return combined
    return combined[: limit - 1].rstrip() + "…"


def generate_chunk_suggestions(
    sentences: Sequence[str],
    word_counts: Sequence[int],
    config: ChunkingConfig | None = None,
) -> list[ChunkSuggestion]:
    cfg = config or ChunkingConfig()
    if not sentences or not word_counts:
        return []
    if len(sentences) != len(word_counts):
        raise ValueError("Sentence list and word counts must align")

    chunks: list[ChunkSuggestion] = []
    start_idx = 0
    current_words = 0

    def finalize(end_idx: int) -> None:
        nonlocal start_idx, current_words
        if end_idx < start_idx:
            return
        chunk_sentences = sentences[start_idx : end_idx + 1]
        chunk_words = sum(word_counts[start_idx : end_idx + 1])
        if chunk_words <= 0:
            start_idx = end_idx + 1
            current_words = 0
            return
        preview = _build_preview(chunk_sentences)
        suggestion = ChunkSuggestion(
            chunk_index=len(chunks) + 1,
            start_sentence=start_idx,
            end_sentence=end_idx,
            word_count=chunk_words,
            estimated_seconds=estimate_audio_seconds(chunk_words, cfg.words_per_minute),
            preview=preview,
        )
        if suggestion.word_count < cfg.min_words_per_chunk and chunks:
            prev = chunks[-1]
            prev.end_sentence = suggestion.end_sentence
            prev.word_count += suggestion.word_count
            prev.estimated_seconds = estimate_audio_seconds(prev.word_count, cfg.words_per_minute)
            prev.preview = _build_preview(
                sentences[prev.start_sentence : suggestion.end_sentence + 1]
            )
        else:
            chunks.append(suggestion)
        start_idx = end_idx + 1
        current_words = 0

    for idx, words in enumerate(word_counts):
        if current_words == 0:
            start_idx = idx
        current_words += words
        next_words = word_counts[idx + 1] if idx + 1 < len(word_counts) else 0
        # Decide whether to close the chunk at this sentence
        should_close = False
        if current_words >= cfg.target_words_per_chunk:
            should_close = True
        if current_words >= cfg.max_words_per_chunk:
            should_close = True
        # If adding the next sentence would exceed the max, close now (provided we have content)
        if not should_close and current_words > 0 and next_words:
            if current_words + next_words > cfg.max_words_per_chunk:
                should_close = True
        if should_close:
            finalize(idx)

    if start_idx < len(sentences):
        finalize(len(sentences) - 1)

    # Ensure at least one chunk if there were words but all were merged away
    if not chunks:
        total_words = sum(word_counts)
        if total_words > 0:
            preview = _build_preview(sentences)
            chunks.append(
                ChunkSuggestion(
                    chunk_index=1,
                    start_sentence=0,
                    end_sentence=len(sentences) - 1,
                    word_count=total_words,
                    estimated_seconds=estimate_audio_seconds(total_words, cfg.words_per_minute),
                    preview=preview,
                )
            )

    # Re-number indices in case merges removed entries
    for i, chunk in enumerate(chunks, start=1):
        chunk.chunk_index = i
    return chunks


def analyze_chapter(
    chapter: Chapter,
    *,
    config: ChunkingConfig | None = None,
    override_chunk_count: int | None = None,
) -> ChapterAnalysis:
    cfg = config or ChunkingConfig()
    normalized = normalize_chapter_text(chapter.text)
    sentences = split_sentences(normalized, cfg)
    counts = sentence_word_counts(sentences)
    total_words = sum(counts)
    if not sentences or total_words <= 0:
        logger.warning(
            "EPUB chunking: Chapter '%s' (index=%s) produced no sentences after normalization",
            chapter.title or f"Chapter {chapter.index + 1}",
            chapter.index,
        )
    chunks = generate_chunk_suggestions(sentences, counts, cfg)
    analysis = ChapterAnalysis(
        chapter_index=chapter.index,
        title=chapter.title,
        raw_text=normalized,
        sentences=sentences,
        sentence_word_counts=counts,
        total_words=total_words,
        suggested_chunk_count=len(chunks) if chunks else (1 if total_words > 0 else 0),
        chunks=chunks,
        average_words_per_chunk=(
            float(total_words) / len(chunks) if chunks else float(total_words or 0)
        ),
        estimated_total_seconds=sum(chunk.estimated_seconds for chunk in chunks),
        override_chunk_count=override_chunk_count
        if override_chunk_count and override_chunk_count > 0
        else None,
    )
    return analysis


def analyze_book(
    chapters: Iterable[Chapter],
    *,
    config: ChunkingConfig | None = None,
    overrides: BookChunkingOverrides | None = None,
) -> list[ChapterAnalysis]:
    cfg = config or ChunkingConfig()
    if overrides:
        overrides_target = overrides.target_words_per_chunk
        overrides_wpm = overrides.words_per_minute
        cfg = cfg.with_overrides(
            target_words_per_chunk=(
                overrides_target
                if overrides_target and overrides_target > 0
                else cfg.target_words_per_chunk
            ),
            words_per_minute=(
                overrides_wpm if overrides_wpm and overrides_wpm > 0 else cfg.words_per_minute
            ),
        )
    analyses: list[ChapterAnalysis] = []
    mapping = overrides.chapter_overrides if overrides else {}
    for chapter in chapters:
        override = mapping.get(chapter.index) if isinstance(mapping, Mapping) else None
        analyses.append(
            analyze_chapter(
                chapter,
                config=cfg,
                override_chunk_count=override
                if isinstance(override, int) and override > 0
                else None,
            )
        )
    return analyses


@dataclass
class BookChunkingOverrides:
    """User persisted overrides for a specific EPUB file."""

    file_hash: str
    chapter_overrides: dict[int, int] = field(default_factory=dict)
    target_words_per_chunk: int | None = None
    words_per_minute: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_hash": self.file_hash,
            "chapter_overrides": self.chapter_overrides,
            "target_words_per_chunk": self.target_words_per_chunk,
            "words_per_minute": self.words_per_minute,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> BookChunkingOverrides | None:
        if not isinstance(data, Mapping):
            return None
        file_hash = str(data.get("file_hash") or "").strip()
        if not file_hash:
            return None
        overrides = data.get("chapter_overrides") or {}
        if not isinstance(overrides, Mapping):
            overrides = {}
        cleaned: dict[int, int] = {}
        for key, value in overrides.items():
            if type(value) not in (str, int):
                continue
            try:
                idx = int(key)
                count = int(value)
            except (TypeError, ValueError):  # pragma: no cover - defensive
                continue
            if idx >= 0 and count > 0:
                cleaned[idx] = count
        target = data.get("target_words_per_chunk")
        wpm = data.get("words_per_minute")
        return cls(
            file_hash=file_hash,
            chapter_overrides=cleaned,
            target_words_per_chunk=target
            if type(target) is int and TARGET_WORDS_RANGE[0] <= target <= TARGET_WORDS_RANGE[1]
            else None,
            words_per_minute=wpm
            if type(wpm) is int and WPM_RANGE[0] <= wpm <= WPM_RANGE[1]
            else None,
        )


@dataclass
class ChunkedChapterSegment:
    """Concrete chunk of text ready for presentation or synthesis."""

    chapter_index: int
    chunk_index: int
    title: str
    text: str
    word_count: int
    estimated_seconds: float
    total_chunks: int = 1


def _segment_sentences_evenly(
    sentences: Sequence[str],
    word_counts: Sequence[int],
    desired_chunks: int,
) -> list[tuple[int, int]]:
    if desired_chunks <= 0 or not sentences:
        return []
    total_sentences = len(sentences)
    actual_chunks = min(max(desired_chunks, 1), total_sentences)
    if actual_chunks <= 1:
        return [(0, total_sentences - 1)]
    total_words = sum(word_counts) if word_counts else 0
    if total_words <= 0:
        total_words = total_sentences
    target_words = total_words / float(actual_chunks)
    boundaries: list[tuple[int, int]] = []
    start = 0
    accumulated = 0.0
    threshold = target_words
    for idx in range(total_sentences):
        words = word_counts[idx] if idx < len(word_counts) else len(sentences[idx].split())
        accumulated += max(words, 1)
        if len(boundaries) < actual_chunks - 1 and accumulated >= threshold:
            boundaries.append((start, idx))
            start = idx + 1
            threshold += target_words
    if start >= total_sentences:
        start = total_sentences - 1
    boundaries.append((start, total_sentences - 1))
    if len(boundaries) != actual_chunks:
        # fallback: evenly distribute by sentence count to guarantee chunk total
        boundaries.clear()
        base_size = total_sentences // actual_chunks
        remainder = total_sentences % actual_chunks
        cursor = 0
        for chunk_idx in range(actual_chunks):
            size = base_size + (1 if chunk_idx < remainder else 0)
            if size <= 0:
                size = 1
            start_idx = cursor
            end_idx = min(total_sentences - 1, cursor + size - 1)
            boundaries.append((start_idx, end_idx))
            cursor = end_idx + 1
    return boundaries


def chunk_analysis_to_segments(
    analysis: ChapterAnalysis,
    config: ChunkingConfig,
) -> list[ChunkedChapterSegment]:
    sanitized_text = (analysis.raw_text or "").strip()
    if not sanitized_text and not analysis.sentences:
        return []
    base_title = analysis.title or f"Chapter {analysis.chapter_index + 1}"
    desired_chunks = analysis.override_chunk_count or (
        len(analysis.chunks) if analysis.chunks else 1
    )
    desired_chunks = max(desired_chunks or 1, 1)
    sentences = analysis.sentences or []
    word_counts = analysis.sentence_word_counts or []

    if sentences:
        if analysis.override_chunk_count is None and analysis.chunks:
            segments: list[ChunkedChapterSegment] = []
            total_chunks = max(len(analysis.chunks), 1)
            for idx, chunk in enumerate(analysis.chunks, start=1):
                start = max(0, chunk.start_sentence)
                end = min(len(sentences) - 1, chunk.end_sentence)
                if start > end:
                    continue
                segment_sentences = sentences[start : end + 1]
                text = " ".join(segment_sentences).strip() or sanitized_text
                if not text:
                    continue
                segment_word_count = (
                    sum(word_counts[start : end + 1]) if word_counts else chunk.word_count
                )
                if segment_word_count <= 0:
                    segment_word_count = chunk.word_count or len(text.split())
                est_seconds = estimate_audio_seconds(segment_word_count, config.words_per_minute)
                title = (
                    base_title
                    if total_chunks == 1
                    else f"{base_title} – chunk {idx}/{total_chunks}"
                )
                segments.append(
                    ChunkedChapterSegment(
                        chapter_index=analysis.chapter_index,
                        chunk_index=idx,
                        title=title,
                        text=text,
                        word_count=segment_word_count,
                        estimated_seconds=est_seconds,
                        total_chunks=total_chunks,
                    )
                )
            if segments:
                return segments

        boundaries = _segment_sentences_evenly(sentences, word_counts, desired_chunks)
        segments = []
        total_segments = len(boundaries) if boundaries else 0
        for idx, (start, end) in enumerate(boundaries, start=1):
            if start < 0 or end < start or end >= len(sentences):
                continue
            segment_sentences = sentences[start : end + 1]
            text = " ".join(segment_sentences).strip() or sanitized_text
            if not text:
                continue
            segment_word_count = (
                sum(word_counts[start : end + 1]) if word_counts else len(text.split())
            )
            est_seconds = estimate_audio_seconds(segment_word_count, config.words_per_minute)
            title = (
                base_title
                if total_segments <= 1
                else f"{base_title} – chunk {idx}/{total_segments}"
            )
            segments.append(
                ChunkedChapterSegment(
                    chapter_index=analysis.chapter_index,
                    chunk_index=idx,
                    title=title,
                    text=text,
                    word_count=segment_word_count,
                    estimated_seconds=est_seconds,
                    total_chunks=max(total_segments, 1),
                )
            )
        if segments:
            return segments

    if sanitized_text:
        word_count = analysis.total_words or len(sanitized_text.split())
        est_seconds = estimate_audio_seconds(word_count, config.words_per_minute)
        return [
            ChunkedChapterSegment(
                chapter_index=analysis.chapter_index,
                chunk_index=1,
                title=base_title,
                text=sanitized_text,
                word_count=word_count,
                estimated_seconds=est_seconds,
                total_chunks=1,
            )
        ]
    return []


def build_chunk_segments(
    analyses: Sequence[ChapterAnalysis],
    config: ChunkingConfig,
) -> list[ChunkedChapterSegment]:
    segments: list[ChunkedChapterSegment] = []
    for analysis in analyses:
        segments.extend(chunk_analysis_to_segments(analysis, config))
    return segments


def compute_file_hash(path: Path | str) -> str:
    """Return a stable SHA256 hash for the EPUB file, used for persistence keys."""

    p = Path(path)
    if not p.exists() or not p.is_file():
        return ""
    h = hashlib.sha256()
    try:
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
    except OSError:
        logger.exception("Could not read %s to identify saved EPUB preferences", path)
        return ""
    return h.hexdigest()


def extract_overrides(
    settings: MutableMapping[str, Any],
    file_hash: str,
) -> BookChunkingOverrides | None:
    """Pull stored overrides for a file hash from the app settings structure."""

    if not file_hash:
        return None
    root = settings.get("epub_chunking") or {}
    raw = root.get(file_hash) if isinstance(root, Mapping) else None
    return BookChunkingOverrides.from_dict(raw)


def store_overrides(
    settings: MutableMapping[str, Any],
    overrides: BookChunkingOverrides,
) -> None:
    """Persist overrides back onto the shared settings mapping."""

    if not overrides.file_hash:
        return
    root = settings.setdefault("epub_chunking", {})
    root[overrides.file_hash] = overrides.to_dict()


def clear_overrides(settings: MutableMapping[str, Any], file_hash: str) -> None:
    """Remove persisted overrides for a given EPUB file."""

    if not file_hash:
        return
    root = settings.get("epub_chunking")
    if isinstance(root, MutableMapping) and file_hash in root:
        root.pop(file_hash, None)


def estimate_audio_seconds(word_count: int, words_per_minute: int) -> float:
    """Return an approximate audio duration in seconds for a chunk."""

    if word_count <= 0 or words_per_minute <= 0:
        return 0.0
    minutes = word_count / float(words_per_minute)
    return minutes * 60.0


__all__ = [
    "ChunkingConfig",
    "ChunkSuggestion",
    "ChapterAnalysis",
    "BookChunkingOverrides",
    "ChunkedChapterSegment",
    "normalize_chapter_text",
    "split_sentences",
    "sentence_word_counts",
    "generate_chunk_suggestions",
    "analyze_chapter",
    "analyze_book",
    "chunk_analysis_to_segments",
    "build_chunk_segments",
    "DEFAULT_TARGET_WORDS_PER_CHUNK",
    "DEFAULT_MIN_WORDS_PER_CHUNK",
    "DEFAULT_MAX_WORDS_PER_CHUNK",
    "DEFAULT_WORDS_PER_MINUTE",
    "compute_file_hash",
    "extract_overrides",
    "store_overrides",
    "clear_overrides",
    "estimate_audio_seconds",
]
