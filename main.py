"""Launch TtoS from a checkout or a PyInstaller bundle."""

import os
import sys
from pathlib import Path


def main() -> None:
    """Set up Qt before importing the desktop application."""
    if getattr(sys, "frozen", False):
        plugins = Path(sys.executable).parent / "_internal" / "PySide6" / "plugins"
        if plugins.is_dir():
            os.environ["QT_PLUGIN_PATH"] = str(plugins)
        platforms = plugins / "platforms"
        if platforms.is_dir():
            os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(platforms)

    from ttos.ui.app import run

    run()


if __name__ == "__main__":
    main()
