from __future__ import annotations

import sys
from pathlib import Path
from PIL import Image


def make_square(src: Image.Image, size: int, pad_ratio: float = 0.78) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    inner = max(1, int(round(size * pad_ratio)))
    resized = src.resize((inner, inner), Image.Resampling.LANCZOS)
    offset = ((size - inner) // 2, (size - inner) // 2)
    canvas.paste(resized, offset, resized)
    return canvas


def make_wide(src: Image.Image, width: int = 310, height: int = 150) -> Image.Image:
    canvas = Image.new("RGBA", (width, height), (9, 11, 16, 255))
    inner = int(round(height * 0.68))
    resized = src.resize((inner, inner), Image.Resampling.LANCZOS)
    offset = ((width - inner) // 2, (height - inner) // 2)
    canvas.paste(resized, offset, resized)
    return canvas


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit("Usage: generate_store_assets.py <source_png> <out_assets_dir>")
    src_path = Path(sys.argv[1])
    out_dir = Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)

    src = Image.open(src_path).convert("RGBA")
    make_square(src, 50, 0.86).save(out_dir / "StoreLogo.png")
    make_square(src, 44, 0.86).save(out_dir / "Square44x44Logo.png")
    make_square(src, 48, 0.86).save(out_dir / "Square44x44Logo.targetsize-48.png")
    make_square(src, 256, 0.86).save(out_dir / "Square44x44Logo.targetsize-256.png")
    make_square(src, 150, 0.72).save(out_dir / "Square150x150Logo.png")
    make_wide(src, 310, 150).save(out_dir / "Wide310x150Logo.png")
    print(f"Generated Store assets in {out_dir}")


if __name__ == "__main__":
    main()
