"""Write actionable tracebacks, including exceptions forwarded by Qt workers."""

from __future__ import annotations

import logging
import sys
import traceback
from datetime import datetime
from pathlib import Path

from ttos.paths import get_app_root


def log_error_to_file(
    error: Exception, context: dict | None = None, app_root: Path | None = None
) -> Path | None:
    now = datetime.now()
    target = (app_root or get_app_root()) / f"TtoS_error_{now:%Y%m%d_%H%M%S_%f}.log"
    details = "\n".join(f"{key}: {value}" for key, value in (context or {}).items())
    message = (
        f"TtoS error at {now.isoformat()}\nPython {sys.version}\n"
        f"Executable: {sys.executable}\n{details}\n\n" + "".join(traceback.format_exception(error))
    )
    try:
        target.write_text(message, encoding="utf-8", errors="backslashreplace")
    except OSError:
        logging.getLogger(__name__).exception("Could not write %s\n%s", target, message)
        return None
    return target
