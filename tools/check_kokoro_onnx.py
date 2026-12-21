"""Generate a short test utterance with the same model files as the desktop reader."""

from ttos.paths import get_models_path
from ttos.synthesis import kokoro_paths


def main() -> None:
    model, voices = kokoro_paths(get_models_path() / "kokoro")
    print(f"Model: {model}")
    print(f"Voices: {voices}")
    import numpy as np
    from kokoro_onnx import Kokoro

    k = Kokoro(model_path=str(model), voices_path=str(voices))
    y, sr = k.create(
        "Hello world! This is a kokoro-onnx test.", voice="af_sarah", speed=1.0, lang="en-us"
    )
    print(type(y), getattr(y, "dtype", None), sr)
    # ensure float32 array
    y = np.asarray(y, dtype=np.float32)
    print("audio shape:", y.shape, "min/max:", float(y.min()), float(y.max()))


if __name__ == "__main__":
    main()
