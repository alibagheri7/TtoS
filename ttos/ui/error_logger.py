"""Error logging utility for TtoS application."""
from __future__ import annotations
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any


def log_error_to_file(
    error: Exception,
    context: dict[str, Any] | None = None,
    app_root: Path | None = None
) -> Path | None:
    """
    Write detailed error information to a log file.
    
    Args:
        error: The exception that occurred
        context: Additional context information (paths, variables, etc.)
        app_root: Directory where to write the log file (defaults to exe directory)
    
    Returns:
        Path to the created log file, or None if logging failed
    """
    try:
        # Determine log file location
        if app_root is None:
            if getattr(sys, 'frozen', False):
                app_root = Path(sys.executable).parent
            else:
                app_root = Path(__file__).resolve().parents[2]
        
        # Create log filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_file = app_root / f"TtoS_error_{timestamp}.log"
        
        # Gather system information
        frozen = getattr(sys, 'frozen', False)
        python_version = sys.version
        executable = sys.executable
        
        # Build log content
        log_lines = [
            "=" * 80,
            "TtoS Error Log",
            "=" * 80,
            f"Timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Python Version: {python_version}",
            f"Frozen (PyInstaller): {frozen}",
            f"Executable: {executable}",
            "",
            "=" * 80,
            "EXCEPTION DETAILS",
            "=" * 80,
            f"Exception Type: {type(error).__name__}",
            f"Exception Message: {str(error)}",
            "",
            "Full Traceback:",
            traceback.format_exc(),
            "",
        ]
        
        # Add context information if provided
        if context:
            log_lines.extend([
                "=" * 80,
                "CONTEXT INFORMATION",
                "=" * 80,
            ])
            for key, value in context.items():
                if isinstance(value, Path):
                    log_lines.append(f"{key}: {value}")
                    log_lines.append(f"  -> exists: {value.exists()}")
                    if value.exists() and value.is_file():
                        log_lines.append(f"  -> size: {value.stat().st_size} bytes")
                else:
                    log_lines.append(f"{key}: {value}")
            log_lines.append("")
        
        # Add sys.path for debugging import issues
        log_lines.extend([
            "=" * 80,
            "PYTHON PATH (sys.path)",
            "=" * 80,
        ])
        for path in sys.path:
            log_lines.append(f"  {path}")
        log_lines.append("")
        
        # Write to file
        log_content = "\n".join(log_lines)
        log_file.write_text(log_content, encoding='utf-8')
        
        # Also print to console if available
        print(f"\n{'=' * 80}")
        print(f"ERROR LOG WRITTEN TO: {log_file}")
        print(f"{'=' * 80}\n")
        
        return log_file
        
    except Exception as log_error:
        # If logging itself fails, at least try to print to console
        print(f"CRITICAL: Failed to write error log: {log_error}")
        print(f"Original error: {error}")
        return None


def log_info_to_file(
    message: str,
    context: dict[str, Any] | None = None,
    app_root: Path | None = None,
    filename: str = "TtoS_info.log"
) -> Path | None:
    """
    Write informational message to a log file (for debugging).
    
    Args:
        message: The info message to log
        context: Additional context information
        app_root: Directory where to write the log file
        filename: Name of the log file
    
    Returns:
        Path to the created log file, or None if logging failed
    """
    try:
        # Determine log file location
        if app_root is None:
            if getattr(sys, 'frozen', False):
                app_root = Path(sys.executable).parent
            else:
                app_root = Path(__file__).resolve().parents[2]
        
        log_file = app_root / filename
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        
        log_lines = [
            f"[{timestamp}] {message}",
        ]
        
        if context:
            log_lines.append("Context:")
            for key, value in context.items():
                log_lines.append(f"  {key}: {value}")
        
        log_lines.append("")  # Empty line
        
        # Append to file
        with open(log_file, 'a', encoding='utf-8') as f:
            f.write("\n".join(log_lines))
        
        return log_file
        
    except Exception:
        return None

