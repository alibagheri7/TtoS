from __future__ import annotations
import sys
from pathlib import Path

def find_kokoro_files() -> tuple[Path, Path]:
    root = Path(__file__).resolve().parents[2] / "models" / "kokoro"
    # prefer v1.0 when voices-v1.0.bin exists
    voices_candidates = [
        root / "voices-v1.0.bin",
        root / "82M-v1.0" / "voices-v1.0.bin",
        root / "82M-latest" / "voices-v1.0.bin",
    ]
    voices = next((p for p in voices_candidates if p.exists()), None)
    if voices is None:
        raise FileNotFoundError("voices-v1.0.bin not found under models/kokoro")

    model_candidates = [
        root / "82M-v1.0" / "onnx" / "model.onnx",
        root / "82M-latest" / "onnx" / "model.onnx",
    ]
    model = next((p for p in model_candidates if p.exists()), None)
    if model is None:
        raise FileNotFoundError("ONNX model not found under models/kokoro/**/onnx/")

    # enforce version matching for v1.0 voices
    if 'v1.0' in voices.name and '82M-v1.0' not in str(model):
        fallback = root / "82M-latest" / "onnx" / "model.onnx"
        if fallback.exists():
            model = fallback
        else:
            raise RuntimeError("voices-v1.0.bin requires either the 82M-v1.0 or 82M-latest model.onnx")
    return model, voices


def main():
    model, voices = find_kokoro_files()
    print(f"Model: {model}")
    print(f"Voices: {voices}")
    from kokoro_onnx import Kokoro
    import numpy as np
    k = Kokoro(model_path=str(model), voices_path=str(voices))
    try:
        y, sr = k.create("Hello world! This is a kokoro-onnx test.", voice='af_sarah', speed=1.0, lang='en-us')
    except Exception as e:
        print("ERROR:", e)
        sys.exit(2)
    print(type(y), getattr(y, 'dtype', None), sr)
    # ensure float32 array
    y = np.asarray(y, dtype=np.float32)
    print("audio shape:", y.shape, "min/max:", float(y.min()), float(y.max()))


if __name__ == "__main__":
    main()

