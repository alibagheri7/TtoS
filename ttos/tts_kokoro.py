from __future__ import annotations

import asyncio
from typing import Any

import numpy as np


def _run_coro_sync(coro: Any) -> Any:
    """Run an asyncio coroutine to completion, even if no loop is active."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        # Execute in a dedicated thread to avoid interfering with the active loop
        result: dict[str, Any] = {}
        exc: list[BaseException] = []

        def _runner() -> None:
            new_loop = asyncio.new_event_loop()
            try:
                asyncio.set_event_loop(new_loop)
                result["value"] = new_loop.run_until_complete(coro)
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
        return result.get("value")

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
) -> tuple[np.ndarray, int]:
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
) -> tuple[np.ndarray, int]:
    """Generate audio via kokoro-onnx, with a streaming fallback for concat bugs."""
    try:
        audio, sr = ko.create(text, voice=voice, speed=speed, lang=lang, trim=trim)
        return np.asarray(audio, dtype=np.float32).reshape(-1), sr
    except ValueError as exc:
        msg = str(exc)
        if "all the input array dimensions" not in msg:
            raise
    # Fallback to streaming path which yields already-sized chunks
    audio, sr = _run_coro_sync(_collect_stream_audio(ko, text, voice, speed, lang, trim))
    return audio, sr
