import os
import sys
from pathlib import Path

# Fix Qt platform plugin path for frozen apps
if getattr(sys, 'frozen', False):
    # PyInstaller frozen app
    app_dir = Path(sys.executable).parent
    qt_plugins = app_dir / '_internal' / 'PySide6' / 'plugins'
    if qt_plugins.exists():
        os.environ['QT_PLUGIN_PATH'] = str(qt_plugins)
    # Also try platforms specifically
    platforms = qt_plugins / 'platforms'
    if platforms.exists():
        os.environ['QT_QPA_PLATFORM_PLUGIN_PATH'] = str(platforms)

# Ensure console/stdout streams tolerate non-ASCII debug output even on
# Windows "charmap" terminals (common when running the portable build).
for stream_name in ("stdout", "stderr"):
    stream = getattr(sys, stream_name, None)
    try:
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    except Exception:
        # Ignore – logging is best-effort and should never block startup
        pass

try:
    from ttos.ui.app import run
except ModuleNotFoundError:
    project_root = Path(__file__).resolve().parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from ttos.ui.app import run

if __name__ == "__main__":
    run()

