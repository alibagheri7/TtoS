"""Speech synthesis backends. Optional dependencies are loaded only on demand."""

from __future__ import annotations

import os
import subprocess
import sys
import wave
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from .paths import get_models_path

KOKORO = "Kokoro English (82M)"
PIPER = "Piper Persian – ganji (medium)"
MODELS = (KOKORO, PIPER)
Progress = Callable[[int, int], None]


def detect_text_script(text: str) -> str:
    """Detect whether *text* is primarily Persian/Arabic, English, mixed, or unknown.

    Returns one of ``"persian"``, ``"english"``, ``"mixed"``, or ``"unknown"``.
    ``"mixed"`` indicates that neither script clearly dominates the text.
    """
    if not text:
        return "unknown"

    persian_chars = sum(1 for c in text if "\u0600" <= c <= "\u06ff" or "\ufb50" <= c <= "\ufdff")
    latin_chars = sum(1 for c in text if "a" <= c.lower() <= "z")

    total_alpha = persian_chars + latin_chars
    if total_alpha == 0:
        return "unknown"

    threshold = total_alpha * 0.3
    if persian_chars > threshold:
        return "persian"
    if latin_chars > threshold:
        return "english"
    return "mixed"


def compatible_model(text: str, model: str) -> str:
    if model not in MODELS:
        raise ValueError(f"Unknown model: {model}")
    script = detect_text_script(text)
    return {"english": KOKORO, "persian": PIPER}.get(script, model)


def split_text_chunks(text: str, max_chars: int = 400) -> list[str]:
    """Prefer sentence boundaries, then whitespace, then a hard character limit."""
    if max_chars < 1:
        raise ValueError("Chunk size must be positive")
    chunks = []
    start = 0
    while start < len(text):
        end = start + max_chars
        if end < len(text):
            cut = max(text.rfind(c, start, end) for c in (". ", "! ", "? ", "؟ "))
            if cut == -1:
                cut = text.rfind(" ", start, end)
            if cut > start:
                end = cut + 1
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        start = end
    return chunks


def kokoro_paths(root: Path) -> tuple[Path, Path]:
    version = root / "82M-v1.0"
    model = version / "onnx" / "model.onnx"
    if not model.is_file():
        model = next(model.parent.glob("*.onnx"), model)
    voices = version / "voices-v1.0.bin"
    if not voices.is_file():
        voices = root / voices.name
    for path in (model, voices):
        if not path.is_file():
            raise FileNotFoundError(f"Missing Kokoro file: {path}")
    return model, voices


def piper_paths(root: Path) -> tuple[Path, Path]:
    candidates = []
    for model in root.rglob("*.onnx"):
        name = str(model.relative_to(root)).lower()
        if "fa" not in name and "persian" not in name:
            continue
        sibling = model.with_suffix(".onnx.json")
        config = sibling if sibling.is_file() else next(model.parent.glob("*.json"), None)
        if config:
            score = 2 * ("ganji" in name) + ("medium" in name)
            candidates.append((score, model, config))
    if not candidates:
        raise FileNotFoundError(f"No Persian Piper model and JSON configuration found in {root}")
    _, model, config = max(candidates)
    return model, config


def _piper_audio(text: str, model: Path, config: Path):
    import numpy as np

    # A UTF-8 file avoids console encoding issues on Windows.
    with TemporaryDirectory() as tmp:
        source, output = Path(tmp) / "text.txt", Path(tmp) / "audio.wav"
        source.write_text(text + "\n", encoding="utf-8")
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "piper",
                "--model",
                str(model),
                "--config",
                str(config),
                "--output_file",
                str(output),
                "--input-file",
                str(source),
            ],
            capture_output=True,
            env={**os.environ, "PYTHONUTF8": "1", "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8"},
        )
        if result.returncode:
            raise RuntimeError(
                f"Piper failed ({result.returncode}): {result.stderr.decode('utf-8', 'replace').strip()}"
            )
        with wave.open(str(output), "rb") as wav:
            pcm = (
                np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16).astype(np.float32)
                / 32768
            )
            if wav.getnchannels() == 2:
                pcm = pcm.reshape(-1, 2).mean(axis=1)
            return pcm, wav.getframerate()


def synthesize(text: str, model: str, device: str, progress: Progress) -> bytes:
    """Produce one mono MP3, reporting completed characters after each chunk."""
    root = get_models_path()
    if model == KOKORO:
        model_path, voices = kokoro_paths(root / "kokoro")
        from kokoro_onnx import Kokoro

        from .tts_kokoro import kokoro_create_audio

        engine = Kokoro(str(model_path), str(voices))
        if device == "GPU":
            import onnxruntime as ort

            providers = ort.get_available_providers()
            gpu = next(
                (p for p in ("CUDAExecutionProvider", "DmlExecutionProvider") if p in providers),
                None,
            )
            if not gpu:
                raise RuntimeError("No CUDA or DirectML provider is available. Select CPU.")
            engine.sess.set_providers([gpu, "CPUExecutionProvider"])
        else:
            engine.sess.set_providers(["CPUExecutionProvider"])

        def generate(chunk):
            return kokoro_create_audio(engine, chunk, voice="af_sarah")
    elif model == PIPER:
        model_path, config = piper_paths(root / "piper")

        def generate(chunk):
            return _piper_audio(chunk, model_path, config)
    else:
        raise ValueError(f"Unknown model: {model}")

    import lameenc
    import numpy as np

    encoder = lameenc.Encoder()
    encoder.set_bit_rate(192 if model == KOKORO else 128)
    encoder.set_quality(2)
    encoder.set_channels(1)
    chunks = split_text_chunks(text, 400 if model == KOKORO else 300)
    total = sum(map(len, chunks))
    done = 0
    mp3 = bytearray()
    sample_rate = None
    for chunk in chunks:
        audio, rate = generate(chunk)
        if not audio.size:
            raise RuntimeError(f"{model} returned no audio")
        if sample_rate is None:
            sample_rate = rate
            encoder.set_in_sample_rate(rate)
        if sample_rate != rate:
            raise RuntimeError("Speech sample rate changed between chunks")
        pcm = np.clip(audio * 32767, -32768, 32767).astype(np.int16)
        mp3.extend(encoder.encode(pcm.tobytes()))
        done += len(chunk)
        progress(done, total)
    if not done:
        raise ValueError("No text to synthesize")
    mp3.extend(encoder.flush())
    return bytes(mp3)
