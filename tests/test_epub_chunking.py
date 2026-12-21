import math

from ttos.ingestion.epub_chunking import (
    BookChunkingOverrides,
    ChunkingConfig,
    analyze_book,
    analyze_chapter,
    build_chunk_segments,
    chunk_analysis_to_segments,
    clear_overrides,
    extract_overrides,
    store_overrides,
)
from ttos.ingestion.models import Chapter


def make_sentence(word_count: int, idx: int) -> str:
    words = [f"w{idx}_{i}" for i in range(max(word_count, 1))]
    if not words:
        return ""
    words[-1] = words[-1] + "."
    return " ".join(words)


def make_chapter(text: str, idx: int = 0, title: str | None = None) -> Chapter:
    return Chapter(title=title or f"Chapter {idx + 1}", text=text, index=idx)


def test_short_chapter_single_chunk():
    sentences = [make_sentence(35, i) for i in range(3)]
    chapter = make_chapter(" ".join(sentences))
    analysis = analyze_chapter(chapter)

    assert analysis.total_words >= 100
    assert analysis.suggested_chunk_count == 1
    assert len(analysis.chunks) == 1
    assert analysis.chunks[0].word_count == analysis.total_words
    assert analysis.chunks[0].preview.startswith("w0_0")


def test_long_chapter_multiple_chunks_respect_limits():
    cfg = ChunkingConfig(
        target_words_per_chunk=320, min_words_per_chunk=180, max_words_per_chunk=420
    )
    sentences = [make_sentence(45, i) for i in range(30)]  # ~1350 words
    chapter = make_chapter(" ".join(sentences), idx=2)

    analysis = analyze_chapter(chapter, config=cfg)

    assert analysis.total_words > cfg.max_words_per_chunk
    assert analysis.suggested_chunk_count == len(analysis.chunks) >= 3
    assert math.isclose(
        sum(chunk.word_count for chunk in analysis.chunks),
        analysis.total_words,
        rel_tol=1e-6,
    )
    for chunk in analysis.chunks[:-1]:
        assert cfg.min_words_per_chunk <= chunk.word_count <= cfg.max_words_per_chunk
    assert analysis.estimated_total_seconds > 0


def test_no_punctuation_fallback_chunks_by_words():
    words = [f"word{i}" for i in range(450)]  # no terminators
    chapter = make_chapter(" ".join(words), idx=3)
    cfg = ChunkingConfig(
        target_words_per_chunk=200, max_words_per_chunk=300, min_words_per_chunk=120
    )

    analysis = analyze_chapter(chapter, config=cfg)

    assert analysis.total_words == 450
    assert len(analysis.chunks) >= 2
    assert all(chunk.word_count <= cfg.max_words_per_chunk for chunk in analysis.chunks)


def test_non_english_punctuation_detected():
    text = "这是第一句。 这是第二句！ 这是第三句？"
    chapter = make_chapter(text, idx=4)
    analysis = analyze_chapter(chapter)

    assert len(analysis.sentences) == 3
    assert analysis.suggested_chunk_count == 1
    assert analysis.chunks[0].word_count == analysis.total_words


def test_empty_chapter_produces_no_chunks():
    chapter = make_chapter("", idx=5)
    analysis = analyze_chapter(chapter)

    assert analysis.total_words == 0
    assert analysis.suggested_chunk_count == 0
    assert analysis.chunks == []


def test_tail_sentence_merges_into_previous_chunk():
    cfg = ChunkingConfig(
        target_words_per_chunk=250, min_words_per_chunk=150, max_words_per_chunk=320
    )
    sentences = [make_sentence(200, 0), make_sentence(30, 1)]
    chapter = make_chapter(" ".join(sentences), idx=6)

    analysis = analyze_chapter(chapter, config=cfg)

    assert len(analysis.chunks) == 1
    assert analysis.chunks[0].word_count == analysis.total_words


def test_analyze_book_applies_overrides():
    cfg = ChunkingConfig(target_words_per_chunk=200, max_words_per_chunk=300)
    sentences = [make_sentence(120, i) for i in range(5)]
    chapters = [make_chapter(" ".join(sentences), idx=idx) for idx in range(2)]

    overrides = BookChunkingOverrides(
        file_hash="XYZ", chapter_overrides={1: 5}, target_words_per_chunk=150
    )
    analyses = analyze_book(chapters, config=cfg, overrides=overrides)

    assert len(analyses) == 2
    assert analyses[0].override_chunk_count is None
    assert analyses[1].override_chunk_count == 5
    assert all(analysis.total_words > 0 for analysis in analyses)


def test_chunk_analysis_to_segments_respects_override_count():
    sentences = [make_sentence(60, i) for i in range(6)]
    chapter = make_chapter(" ".join(sentences))
    cfg = ChunkingConfig(target_words_per_chunk=180)
    analysis = analyze_chapter(chapter, config=cfg)
    analysis.override_chunk_count = 3
    segments = chunk_analysis_to_segments(analysis, cfg)

    assert len(segments) == 3
    assert sum(seg.word_count for seg in segments) == analysis.total_words
    assert all(seg.text for seg in segments)
    assert segments[0].chunk_index == 1
    assert segments[0].total_chunks == 3
    assert segments[1].title.endswith("chunk 2/3")


def test_build_chunk_segments_combines_chapters():
    sentences_a = [make_sentence(45, i) for i in range(4)]
    sentences_b = [make_sentence(90, i) for i in range(8)]
    chapters = [
        make_chapter(" ".join(sentences_a), idx=0, title="Intro"),
        make_chapter(" ".join(sentences_b), idx=1, title="Main"),
    ]
    cfg = ChunkingConfig(target_words_per_chunk=150)
    analyses = analyze_book(chapters, config=cfg)
    analyses[1].override_chunk_count = 2
    segments = build_chunk_segments(analyses, cfg)

    assert len(segments) >= 3
    assert segments[0].title.startswith("Intro")
    assert any(seg.title.startswith("Main") for seg in segments)
    assert sum(seg.word_count for seg in segments) == sum(
        analysis.total_words for analysis in analyses
    )
    assert all(seg.total_chunks >= 1 for seg in segments)


def test_store_and_extract_overrides_roundtrip():
    settings: dict = {}
    overrides = BookChunkingOverrides(
        file_hash="hash123",
        chapter_overrides={2: 4},
        target_words_per_chunk=420,
        words_per_minute=155,
    )
    store_overrides(settings, overrides)
    restored = extract_overrides(settings, "hash123")
    assert restored is not None
    assert restored.file_hash == "hash123"
    assert restored.chapter_overrides == {2: 4}
    assert restored.target_words_per_chunk == 420
    assert restored.words_per_minute == 155

    # Clearing removes the entry entirely
    clear_overrides(settings, "hash123")
    assert extract_overrides(settings, "hash123") is None


def test_persistence_ignores_invalid_overrides():
    settings: dict = {
        "epub_chunking": {
            "hashXYZ": {
                "file_hash": "hashXYZ",
                "chapter_overrides": {"a": "not-int", "3": 0, "4": 2},
                "target_words_per_chunk": -1,
                "words_per_minute": 0,
            },
        }
    }
    restored = extract_overrides(settings, "hashXYZ")
    assert restored is not None
    assert restored.chapter_overrides == {4: 2}
    assert restored.target_words_per_chunk is None
    assert restored.words_per_minute is None


def test_chunk_segments_preserve_sentence_boundaries():
    sentences = [make_sentence(30, i) for i in range(6)]
    chapter = make_chapter(" ".join(sentences))
    cfg = ChunkingConfig(target_words_per_chunk=120)
    analysis = analyze_chapter(chapter, config=cfg)
    segments = chunk_analysis_to_segments(analysis, cfg)

    assert len(segments) == analysis.suggested_chunk_count
    for seg in segments:
        assert seg.text.strip()
        assert seg.text[-1] in cfg.sentence_terminators
