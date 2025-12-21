from __future__ import annotations

"""
Model downloader for Kokoro (English) and Piper (Persian only).

Requirements:
  pip install huggingface_hub

Outputs:
  models/
    kokoro/
      82M-latest/  (ONNX community release)
      82M-v1.0/    (ONNX v1.0 release)
    piper/
      fa/          (Persian voices; first 1-2 medium/high voices by default)

Notes:
  - This downloads only English Kokoro (82M) variants available as ONNX.
  - "Large" vs "Small": we treat fp16 (or unquantized) as large and int8 quantized as small
    when present in the release. Exact filenames vary by release; this script snapshots
    the repos and lets your runtime pick files later.
  - Piper Persian voices are discovered dynamically from Hugging Face (rhasspy/piper-voices
    catalog); we filter for fa|fa-IR and download top matches.
"""

import argparse
import os
from pathlib import Path
from typing import Iterable, List

from huggingface_hub import HfApi, snapshot_download, hf_hub_download


DEFAULT_DEST = Path(__file__).resolve().parents[2] / "models"


def ensure_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


def download_kokoro(dest: Path, include_latest: bool = True, include_v1: bool = True) -> List[Path]:
    """Download Kokoro English ONNX variants (82M). Returns list of local paths."""
    results: List[Path] = []
    # ONNX community mirrors (widely used)
    entries = []
    if include_latest:
        entries.append(("onnx-community/Kokoro-82M-ONNX", dest / "kokoro" / "82M-latest"))
    if include_v1:
        entries.append(("onnx-community/Kokoro-82M-v1.0-ONNX", dest / "kokoro" / "82M-v1.0"))

    for repo_id, out_dir in entries:
        ensure_dir(out_dir)
        print(f"Downloading Kokoro from {repo_id} -> {out_dir}")
        local_dir = snapshot_download(
            repo_id=repo_id,
            local_dir=str(out_dir),
            local_dir_use_symlinks=False,
            resume_download=True,
        )
        results.append(Path(local_dir))
    # Also fetch shared voices pack for kokoro-onnx if available
    try:
        voices_out = dest / "kokoro"
        ensure_dir(voices_out)
        print("Downloading Kokoro voices pack -> voices-v1.0.bin")
        path = hf_hub_download(
            repo_id="thewh1teagle/kokoro-onnx",
            filename="voices-v1.0.bin",
            local_dir=str(voices_out),
            local_dir_use_symlinks=False,
            resume_download=True,
        )
        print(f"Voices saved to: {path}")
    except Exception as e:
        print(f"Warning: could not download voices pack: {e}")
        # Try to fallback to copying from local dev models if available
        try:
            # Try to find voices file in the bundle or local dev environment
            possible_voices_paths = [
                Path(__file__).parent.parent.parent / "models" / "kokoro" / "voices-v1.0.bin",
                voices_out.parent / "models" / "kokoro" / "voices-v1.0.bin"
            ]
            for src_path in possible_voices_paths:
                if src_path.exists():
                    voices_dest = voices_out / "voices-v1.0.bin"
                    import shutil
                    shutil.copy2(src_path, voices_dest)
                    print(f"Copied voices from local source: {voices_dest}")
                    break
            else:
                print("No local voices-v1.0.bin found as fallback")
        except Exception as fallback_e:
            print(f"Fallback copy also failed: {fallback_e}")
    return results


def find_persian_piper_repos(limit: int = 2) -> List[str]:
    """Search HF for Piper Persian voices. Returns repo_ids (limit results)."""
    api = HfApi()
    # Search broad terms; filter to rhasspy/piper-voices catalog when possible.
    candidates = api.list_models(search="piper voices fa fa-IR persian")
    repo_ids: List[str] = []
    for m in candidates:
        rid = m.modelId
        rid_low = rid.lower()
        # Prefer rhasspy/piper-voices… repos or similar curated ones
        if ("piper" in rid_low) and ("fa" in rid_low or "persian" in rid_low or "fa-ir" in rid_low):
            repo_ids.append(rid)
        if len(repo_ids) >= limit * 3:  # collect a few extra, we'll dedupe and trim later
            break
    # Deduplicate and keep first N distinct voices
    seen = set()
    filtered: List[str] = []
    for rid in repo_ids:
        base = rid.split("/")[-1]
        stem = base.lower().replace("-medium", "").replace("-high", "").replace("-low", "")
        if stem in seen:
            continue
        seen.add(stem)
        filtered.append(rid)
        if len(filtered) >= limit:
            break
    return filtered


def download_piper_persian(dest: Path, max_voices: int = 2) -> List[Path]:
    """Download up to N Persian Piper voices."""
    out_root = ensure_dir(dest / "piper" / "fa")
    repos = find_persian_piper_repos(limit=max_voices)
    if not repos:
        print("No Persian Piper voices found via search. You can specify repos manually with --piper-repo.")
        return []
    results: List[Path] = []
    for rid in repos:
        subdir = out_root / rid.replace("/", "_")
        ensure_dir(subdir)
        print(f"Downloading Piper Persian voice {rid} -> {subdir}")
        local_dir = snapshot_download(
            repo_id=rid,
            local_dir=str(subdir),
            local_dir_use_symlinks=False,
            resume_download=True,
        )
        results.append(Path(local_dir))
    return results


def download_piper_voice_files(dest: Path, voice_name: str = "ganji", quality: str = "medium") -> Path:
    """Download a specific Persian Piper voice from rhasspy/piper-voices.

    voice_name may be either just the voice (e.g., "ganji") or include the language
    directory (e.g., "fa_IR/ganji"). Files on HF follow the structure:
      fa/<lang>/<voice>/<quality>/<lang>-<voice>-<quality>.onnx
      fa/<lang>/<voice>/<quality>/<lang>-<voice>-<quality>.onnx.json

    Saved locally under:
      models/piper/fa/<lang>/<voice>/
    """
    if "/" in voice_name:
        lang, voice = voice_name.split("/", 1)
    else:
        lang, voice = "fa_IR", voice_name
    out_dir = ensure_dir(dest / "piper" / "fa" / lang / voice)
    print(f"Downloading Piper voice files for {lang}/{voice} ({quality}) -> {out_dir}")
    repo_id = "rhasspy/piper-voices"
    base = f"fa/{lang}/{voice}/{quality}/{lang}-{voice}-{quality}.onnx"
    paths = [
        base,
        base + ".json",
    ]
    for fn in paths:
        path = hf_hub_download(
            repo_id=repo_id,
            filename=fn,
            # Place under models/piper/<hf path>
            local_dir=str(dest / "piper"),
            local_dir_use_symlinks=False,
            resume_download=True,
        )
        print(f"  saved: {path}")
    print("Done.")
    return out_dir


def download_specific_repos(dest: Path, repos: Iterable[str], subdir: str) -> List[Path]:
    out_root = ensure_dir(dest / subdir)
    results: List[Path] = []
    for rid in repos:
        leaf = rid.split("/")[-1]
        out = out_root / leaf
        ensure_dir(out)
        print(f"Downloading {rid} -> {out}")
        local_dir = snapshot_download(
            repo_id=rid,
            local_dir=str(out),
            local_dir_use_symlinks=False,
            resume_download=True,
        )
        results.append(Path(local_dir))
    return results


def human_size(path: Path) -> str:
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except Exception:
                pass
    units = ["B", "KB", "MB", "GB", "TB"]
    i = 0
    while total >= 1024 and i < len(units) - 1:
        total /= 1024.0
        i += 1
    return f"{total:.2f} {units[i]}"


def main():
    ap = argparse.ArgumentParser(description="Download Kokoro (EN) and Piper (FA) models")
    ap.add_argument("--dest", type=Path, default=DEFAULT_DEST, help="Destination models folder")
    ap.add_argument("--kokoro", choices=["all", "large", "small", "none"], default="all",
                    help="Kokoro variants to fetch (large=latest fp16/unquantized, small=v1.0/quantized if present)")
    ap.add_argument("--piper-fa", type=int, default=2, help="How many Persian Piper voices to fetch (0 for none)")
    ap.add_argument("--piper-repo", action="append", default=[], help="Explicit Piper repo_id(s) to download (overrides count)")
    ap.add_argument("--piper-fa-voice", default=None, help="Download a Persian voice (e.g., ganji or fa_IR/ganji)")
    args = ap.parse_args()

    dest = ensure_dir(args.dest)
    print(f"Download destination: {dest}")

    # Kokoro
    if args.kokoro != "none":
        include_latest = args.kokoro in ("all", "large")
        include_v1 = args.kokoro in ("all", "small")
        kokoro_paths = download_kokoro(dest, include_latest=include_latest, include_v1=include_v1)
        for p in kokoro_paths:
            print(f"Kokoro saved to: {p}  (size: {human_size(p)})")
    else:
        print("Skipping Kokoro downloads.")

    # Piper Persian
    if args.piper_fa_voice:
        p = download_piper_voice_files(dest, voice_name=args.piper_fa_voice)
        piper_paths = [p]
    elif args.piper_repo:
        piper_paths = download_specific_repos(dest, args.piper_repo, subdir="piper/fa")
    elif args.piper_fa and args.piper_fa > 0:
        piper_paths = download_piper_persian(dest, max_voices=args.piper_fa)
    else:
        piper_paths = []
        print("Skipping Piper Persian downloads.")

    for p in piper_paths:
        print(f"Piper (fa) saved to: {p}  (size: {human_size(p)})")

    print("Done.")


if __name__ == "__main__":
    main()

