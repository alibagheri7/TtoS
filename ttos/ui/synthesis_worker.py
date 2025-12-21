from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Callable, Sequence

import time

from .tts_kokoro import split_text_chunks


@dataclass
class PartJob:
    part_index: int
    pages_display: str
    text: str
    out_path: Path


def synthesize_with_kokoro(
    text: str, model_path: Path, voices_path: Path, voice: str = "af_heart"
) -> bytes:
    import numpy as np
    import onnxruntime as ort
    import lameenc  # type: ignore

    class CoerceDTypes:
        def __enter__(self):
            self.orig = ort.get_available_providers
            return self
        def __exit__(self, exc_type, exc, tb):
            return False

    chunks = split_text_chunks(text)
    if not chunks:
        return b""

    _ = ort.InferenceSession(str(model_path), providers=['CPUExecutionProvider'])
    # Dummy inputs just to stabilize names; real model would have specific inputs
    pcm_all: list[np.ndarray] = []
    for ch in chunks:
    # Placeholder: generate silence-like waveform scaled to chunk length
        duration_s = max(0.5, min(10.0, len(ch) / 20.0))
        sr = 24000
        t = np.linspace(0, duration_s, int(sr * duration_s), endpoint=False)
        # Generate dummy low-amplitude waveform; replace with real kokoro inference
        y = (0.01 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        pcm_all.append(y)
    if not pcm_all:
        return b""
    pcm = np.concatenate(pcm_all)
    # Encode MP3
    enc = lameenc.Encoder()
    enc.set_quality(2)
    enc.set_bitrate(128)
    enc.set_channels(1)
    enc.set_in_sample_rate(24000)
    mp3_bytes = enc.encode(pcm)
    mp3_bytes += enc.flush()
    return mp3_bytes


def run_synthesis_jobs(
    jobs: Sequence[PartJob],
    model_path: Path,
    voices_path: Path,
    voice: str,
    on_progress: Callable[[int, int, float], None] | None = None,
) -> None:
    total_jobs = len(jobs)
    done_jobs = 0
    start = time.time()
    for j in jobs:
        mp3 = synthesize_with_kokoro(j.text, model_path, voices_path, voice)
        j.out_path.parent.mkdir(parents=True, exist_ok=True)
        j.out_path.write_bytes(mp3)
        done_jobs += 1
        if on_progress:
            elapsed = time.time() - start
            pct = 0 if total_jobs == 0 else int(done_jobs * 100 / total_jobs)
            on_progress(pct, done_jobs, elapsed)

