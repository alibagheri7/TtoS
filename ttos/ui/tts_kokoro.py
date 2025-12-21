from __future__ import annotations
from pathlib import Path
import asyncio
import re
from typing import Any, Tuple
import time

import numpy as np

try:
    from kokoro_onnx import Kokoro as BaseKokoro
    from kokoro_onnx.config import MAX_PHONEME_LENGTH, SAMPLE_RATE
    from kokoro_onnx.log import log
except ImportError:
    BaseKokoro = object
    MAX_PHONEME_LENGTH = 510
    SAMPLE_RATE = 24000
    log = None


class SafeKokoro(BaseKokoro):
    """
    A subclass of Kokoro that robustly handles input types for the ONNX model,
    specifically checking if 'speed' expects float or int.
    """
    def _create_audio(
        self, phonemes: str, voice: np.ndarray, speed: float
    ) -> tuple[np.ndarray, int]:
        if log:
            log.debug(f"Phonemes: {phonemes}")
        if len(phonemes) > MAX_PHONEME_LENGTH:
            if log:
                log.warning(
                    f"Phonemes are too long, truncating to {MAX_PHONEME_LENGTH} phonemes"
                )
        phonemes = phonemes[:MAX_PHONEME_LENGTH]
        start_t = time.time()
        tokens = np.array(self.tokenizer.tokenize(phonemes), dtype=np.int64)
        assert len(tokens) <= MAX_PHONEME_LENGTH, (
            f"Context length is {MAX_PHONEME_LENGTH}, but leave room for the pad token 0 at the start & end"
        )

        voice = voice[len(tokens)]
        tokens = [[0, *tokens, 0]]
        
        # Determine expected speed type by inspecting ONNX input metadata
        speed_dtype = np.float32
        input_names = [i.name for i in self.sess.get_inputs()]
        for inp in self.sess.get_inputs():
            if inp.name == "speed":
                # Check the actual type string from ONNX
                type_str = str(inp.type).lower()
                if "int32" in type_str or "tensor(int32)" in type_str:
                    speed_dtype = np.int32
                elif "int64" in type_str or "tensor(int64)" in type_str:
                    speed_dtype = np.int64
                else:
                    speed_dtype = np.float32
                print(f"DEBUG: Speed input type detected as {type_str}, using dtype {speed_dtype}")
                break

        if "input_ids" in input_names:
            # Newer export versions
            inputs = {
                "input_ids": tokens,
                "style": np.array(voice, dtype=np.float32),
                "speed": np.array([speed], dtype=speed_dtype),
            }
        else:
            inputs = {
                "tokens": tokens,
                "style": voice,
                "speed": np.ones(1, dtype=speed_dtype) * speed,
            }

        audio = self.sess.run(None, inputs)[0]
        audio_duration = len(audio) / SAMPLE_RATE
        create_duration = time.time() - start_t
        rtf = create_duration / audio_duration
        if log:
            log.debug(
                f"Created audio in length of {audio_duration:.2f}s for {len(phonemes)} phonemes in {create_duration:.2f}s (RTF: {rtf:.2f}"
            )
        return audio, SAMPLE_RATE


def split_text_chunks(text: str, max_chars: int = 400) -> list[str]:

    text = (text or "").strip()
    if not text:
        return []
    parts = re.split(r'(?:([.!?]+["\']?)\s+)', text)
    sentences: list[str] = []
    i = 0
    while i < len(parts):
        seg = parts[i]
        sep = parts[i+1] if i + 1 < len(parts) else ""
        s = (seg or "") + (sep or "")
        if s:
            sentences.append(s)
        i += 2
    chunks: list[str] = []
    cur = ""
    for s in sentences if sentences else [text]:
        if not cur:
            cur = s
        elif len(cur) + 1 + len(s) <= max_chars:
            cur += (" " if not cur.endswith(" ") else "") + s
        else:
            chunks.append(cur.strip())
            cur = s
    if cur:
        chunks.append(cur.strip())
    if not chunks:
        chunks = [text[i:i+max_chars] for i in range(0, len(text), max_chars)]
    return [c for c in chunks if c]


def _run_coro_sync(coro):
    """Run an asyncio coroutine to completion, even if no loop is active."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        # Execute in a dedicated thread to avoid interfering with the active loop
        result: dict[str, Any] = {}
        exc: list[BaseException] = []

        def _runner():
            new_loop = asyncio.new_event_loop()
            try:
                asyncio.set_event_loop(new_loop)
                result['value'] = new_loop.run_until_complete(coro)
            except BaseException as e:  # noqa: BLE001
                exc.append(e)
            finally:
                asyncio.set_event_loop(None)
                new_loop.close()

        import threading

        t = threading.Thread(target=_runner, daemon=True)
        t.start()
        t.join()
        if exc:
            raise exc[0]
        return result.get('value')

    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(coro)
    finally:
        asyncio.set_event_loop(None)
        loop.close()


async def _collect_stream_audio(
    ko: Any,
    text: str,
    voice: Any,
    speed: float,
    lang: str,
    trim: bool,
) -> Tuple[np.ndarray, int]:
    parts: list[np.ndarray] = []
    sample_rate = 24000
    async for audio_part, sr in ko.create_stream(
        text,
        voice=voice,
        speed=speed,
        lang=lang,
        trim=trim,
    ):
        arr = np.asarray(audio_part, dtype=np.float32).reshape(-1)
        if arr.size:
            parts.append(arr)
        sample_rate = sr
    if not parts:
        return np.zeros(0, dtype=np.float32), sample_rate
    return np.concatenate(parts), sample_rate


def kokoro_create_audio(
    ko: Any,
    text: str,
    *,
    voice: Any = "af_sarah",
    speed: float = 1.0,
    lang: str = "en-us",
    trim: bool = True,
) -> Tuple[np.ndarray, int]:
    """Generate audio via kokoro-onnx, with a streaming fallback for concat bugs."""
    try:
        audio, sr = ko.create(text, voice=voice, speed=speed, lang=lang, trim=trim)
        return np.asarray(audio, dtype=np.float32).reshape(-1), sr
    except ValueError as exc:
        msg = str(exc)
        if "all the input array dimensions" not in msg:
            raise
    # Fallback to streaming path which yields already-sized chunks
    audio, sr = _run_coro_sync(
        _collect_stream_audio(ko, text, voice, speed, lang, trim)
    )
    return audio, sr


def find_kokoro_onnx_files(project_root: Path) -> tuple[bool, str, Path | None, Path | None]:
    """Locate Kokoro-ONNX model and voices files beneath the project models dir.

    Looks for:
    - model: models/kokoro/82M-v1.0/onnx/model.onnx
    - voices: models/kokoro/voices-v1.0.bin (or inside the 82M-v1.0 subfolder)

    Returns: (ok, message, model_path, voices_path)
    """
    models_root = project_root / "models" / "kokoro"
    model_path = models_root / "82M-v1.0" / "onnx" / "model.onnx"
    
    if not model_path.exists():
        model_path = None
    
    voices_candidates = [
        models_root / "voices-v1.0.bin",
        models_root / "82M-v1.0" / "voices-v1.0.bin",
    ]
    voices_path = next((p for p in voices_candidates if p.exists()), None)
    if not model_path:
        return (
            False,
            (
                "Kokoro-ONNX model not found "
                "(expected under models/kokoro/**/onnx/)."
            ),
            None,
            None,
        )
    if not voices_path:
        return (
            False,
            "Kokoro-ONNX voices file not found (voices-v1.0.bin).",
            None,
            None,
        )
    return True, "", model_path, voices_path

