from __future__ import annotations

from pathlib import Path

import onnxruntime as ort


def find_model() -> Path:
    root = Path(__file__).resolve().parents[1] / "models" / "kokoro"
    cands = [
        root / "82M-v1.0" / "onnx" / "model.onnx",
        root / "82M-latest" / "onnx" / "model.onnx",
        root / "82M-latest" / "onnx" / "model_fp16.onnx",
    ]
    for p in cands:
        if p.exists():
            return p
    raise FileNotFoundError("No kokoro ONNX model found under models/kokoro/**/onnx/")


def main() -> None:
    m = find_model()
    print("Model:", m)
    sess = ort.InferenceSession(str(m), providers=["CPUExecutionProvider"])  # type: ignore
    print("inputs:")
    for i in sess.get_inputs():
        print(" -", i.name, i.type, i.shape)
    print("outputs:")
    for o in sess.get_outputs():
        print(" -", o.name, o.type, o.shape)


if __name__ == "__main__":
    main()
