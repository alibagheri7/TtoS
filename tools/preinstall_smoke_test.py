from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
APP_DIST = DIST / "TtoS"
DL_CANDIDATES = [
    DIST / "TtoSDownloader.exe",
    DIST / "TtoSDownloader" / "TtoSDownloader.exe",
]
SMOKE = ROOT / "build" / "smoke_install"
APP_DIR = SMOKE / "TtoS"
MODELS_DIR = APP_DIR / "models"
WARN_FILE = ROOT / "build" / "TtoS" / "TtoS" / "warn-TtoS.txt"


def fail(msg: str, code: int = 1) -> None:
    print(f"FAIL: {msg}")
    sys.exit(code)


def info(msg: str) -> None:
    print(f"[info] {msg}")


def stage_app() -> None:
    if not APP_DIST.exists():
        fail(f"Missing dist app at {APP_DIST}. Build first.")
    if APP_DIR.exists():
        shutil.rmtree(APP_DIR, ignore_errors=True)
    shutil.copytree(APP_DIST, APP_DIR)
    (APP_DIR / "models").mkdir(parents=True, exist_ok=True)
    info(f"Staged app to {APP_DIR}")


def run_downloader() -> None:
    dl = next((p for p in DL_CANDIDATES if p.exists()), None)
    if not dl:
        fail(f"Missing downloader. Tried: {', '.join(map(str, DL_CANDIDATES))}. Build it first.")
    cmd = [
        str(dl),
        "--app-dir",
        str(APP_DIR),
        "--models-dir",
        str(MODELS_DIR),
        "--piper-voices",
        "2",
    ]
    info(f"Running downloader: {' '.join(cmd)}")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    print(proc.stdout)
    if proc.returncode != 0:
        print(proc.stderr)
        fail(f"Downloader exited with code {proc.returncode}")
    log_file = APP_DIR / "installer_download.log"
    if log_file.exists():
        info(f"Downloader log: {log_file}")
        print(log_file.read_text(encoding="utf-8", errors="ignore"))


def check_kokoro_models() -> list[str]:
    errs: list[str] = []
    mroot = MODELS_DIR / "kokoro"
    voices_bin = mroot / "voices-v1.0.bin"
    onnx_dir = mroot / "82M-v1.0" / "onnx"
    if not voices_bin.exists():
        errs.append(f"Kokoro voices pack missing: {voices_bin}")
    if not (onnx_dir / "model.onnx").exists():
        errs.append(f"Kokoro ONNX model missing: {onnx_dir / 'model.onnx'}")
    return errs


def check_kokoro_package_data() -> list[str]:
    errs: list[str] = []
    pkg_dir = APP_DIR / "_internal" / "kokoro_onnx"
    if not pkg_dir.exists():
        errs.append(f"kokoro_onnx package not found in frozen app: {pkg_dir}")
        return errs
    # Check for essential Python files instead of tokenizer.json (which may not exist)
    if not (pkg_dir / "tokenizer.py").exists():
        errs.append(
            "kokoro_onnx package data missing (tokenizer.py not found). Update PyInstaller spec to collect kokoro_onnx data."
        )
    if not (pkg_dir / "__init__.py").exists():
        errs.append(
            "kokoro_onnx package data missing (__init__.py not found). Update PyInstaller spec to collect kokoro_onnx data."
        )
    return errs


def check_piper() -> list[str]:
    errs: list[str] = []
    piper_exe = APP_DIR / "piper.exe"
    if not piper_exe.exists():
        errs.append(f"piper.exe missing next to app: {piper_exe}")
    fa_dir = MODELS_DIR / "piper" / "fa"
    if not fa_dir.exists():
        errs.append(f"Piper fa folder missing: {fa_dir}")
    else:
        any_models = any(p.suffix.lower() == ".onnx" for p in fa_dir.rglob("*.onnx"))
        if not any_models:
            errs.append(
                f"Piper Persian voices not found in {fa_dir} (folder empty). Downloader may need explicit repo."
            )
    return errs


def show_warnings() -> None:
    if WARN_FILE.exists():
        info(f"PyInstaller warnings file: {WARN_FILE}")
        # Show last ~200 lines for brevity
        lines = WARN_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()
        tail = "\n".join(lines[-200:])
        print(tail)


def main() -> None:
    info("Staging frozen app into a temp install directory (no system install)...")
    stage_app()
    run_downloader()

    errs: list[str] = []
    errs += check_kokoro_models()
    errs += check_kokoro_package_data()
    errs += check_piper()

    show_warnings()

    if errs:
        print("\n=== PRE-INSTALL SMOKE TEST: FAIL ===")
        for e in errs:
            print(" - ", e)
        sys.exit(1)
    else:
        print("\n=== PRE-INSTALL SMOKE TEST: PASS ===")
        print(f"App dir: {APP_DIR}")
        print(f"Models dir: {MODELS_DIR}")


if __name__ == "__main__":
    main()
