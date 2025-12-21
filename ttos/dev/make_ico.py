"""
Convert a PNG into a multi-size ICO file for Windows.

Usage:
  python -m ttos.dev.make_ico input.png output.ico

Requires Pillow. If Pillow isn't installed, install it with:
  pip install pillow
"""
from __future__ import annotations
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print("Usage: python -m ttos.dev.make_ico input.png output.ico")
        return 2
    src = Path(argv[1])
    dst = Path(argv[2])
    try:
        from PIL import Image
    except Exception:
        print("This tool requires Pillow. Install it with: pip install pillow")
        return 3

    if not src.exists():
        print(f"Input PNG not found: {src}")
        return 4
    dst.parent.mkdir(parents=True, exist_ok=True)

    # Create a multi-resolution ICO with common sizes.
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]

    with Image.open(src) as im:
        # Ensure RGBA for transparency preservation
        im = im.convert("RGBA")
        # Pillow will auto-generate the sizes when saving with sizes=[...]
        im.save(dst, format="ICO", sizes=sizes)
        print(f"Wrote {dst} with sizes: {sizes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

