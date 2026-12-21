from __future__ import annotations

import sys
from pathlib import Path


def get_app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def get_models_path() -> Path:
    """Return the base models directory for both source and frozen builds.

    Prefer the real application root (where models typically ship) but fall back to
    the PyInstaller extraction directory when necessary.
    """
    app_root = get_app_root()
    candidates = [app_root]

    if getattr(sys, "frozen", False):  # Frozen by PyInstaller
        meipass = Path(getattr(sys, "_MEIPASS", app_root))
        if meipass not in candidates:
            candidates.append(meipass)

    for base in candidates:
        models_dir = Path(base) / "models"
        if models_dir.exists():
            return models_dir

    # As a final fallback, assume models should live beside the detected app root
    return Path(candidates[0]) / "models"
