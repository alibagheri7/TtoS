from __future__ import annotations

"""Utilities for language/script detection used by the UI layer."""


def detect_text_script(text: str) -> str:
    """Detect whether *text* is primarily Persian/Arabic, English, mixed, or unknown.

    Returns one of ``"persian"``, ``"english"``, ``"mixed"``, or ``"unknown"``.
    ``"mixed"`` indicates that neither script clearly dominates the text.
    """
    if not text:
        return "unknown"

    persian_chars = sum(
        1
        for c in text
        if "\u0600" <= c <= "\u06FF" or "\uFB50" <= c <= "\uFDFF"
    )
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


def auto_select_compatible_model(text: str, model_combo) -> str | None:
    """Given *text* and a ``QComboBox`` of models, auto-select a compatible voice.

    Returns a human-readable message describing the switch when a change is made,
    otherwise ``None``.
    """
    try:
        from PySide6.QtWidgets import QComboBox  # type: ignore
    except Exception:  # pragma: no cover
        QComboBox = object  # type: ignore

    if model_combo is None:
        return None
    # Avoid circular import at module import time
    try:
        count = model_combo.count()  # type: ignore[attr-defined]
    except Exception:
        return None

    script = detect_text_script(text)
    try:
        current_model = (model_combo.currentText() or "").lower()  # type: ignore[attr-defined]
    except Exception:
        current_model = ""

    def _find_and_select(predicate) -> bool:
        try:
            for idx in range(count):
                item_text = (model_combo.itemText(idx) or "").lower()  # type: ignore[attr-defined]
                if predicate(item_text):
                    model_combo.setCurrentIndex(idx)  # type: ignore[attr-defined]
                    return True
        except Exception:
            return False
        return False

    if script == "persian" and "kokoro" in current_model:
        if _find_and_select(lambda t: "persian" in t or "ganji" in t):
            return "Switched to Persian model for Persian text"
    elif script == "english" and "persian" in current_model:
        if _find_and_select(lambda t: "kokoro" in t and "persian" not in t):
            return "Switched to Kokoro for English text"

    return None


def validate_model_for_text(model_name: str, text: str) -> tuple[bool, str, str]:
    """
    Validate if the selected model is appropriate for the text script.
    Returns (is_valid, error_message, suggestion).
    """
    script = detect_text_script(text)
    model_lower = model_name.lower()

    if script == "persian" and "kokoro" in model_lower:
        return (
            False,
            "Selected model (Kokoro) does not support Persian text.",
            "Switch to a Persian model (e.g. Piper)",
        )

    if script == "english" and "persian" in model_lower:
        return (
            False,
            "Selected model (Persian) does not support English text.",
            "Switch to Kokoro",
        )

    return True, "", ""


