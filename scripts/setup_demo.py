"""Prepare a disposable, offline demo library from bundled public images."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from PIL import Image
from PIL.PngImagePlugin import PngInfo

from scan_media import scan


def prepare_demo(output: Path, *, ai: bool = False, device: str = "auto") -> Path:
    """Create a new workspace only; never overwrite or clean an existing one."""
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    library = output / "library"
    library.mkdir()
    assets = Path(__file__).resolve().parents[1] / "demo" / "assets"
    # Identical pixels, different PNG metadata: visual duplicates with different hashes.
    for name, description in (("cat-original.png", "Original"), ("cat-export.png", "Exported copy")):
        with Image.open(assets / "cat.png") as image:
            metadata = PngInfo()
            metadata.add_text("Description", description)
            exif = Image.Exif()
            exif[306] = "2024:06:15 10:30:00"
            image.save(library / name, pnginfo=metadata, exif=exif)
    with Image.open(assets / "coffee.png") as image:
        exif = Image.Exif()
        exif[306] = "2025:03:08 09:15:00"
        image.save(library / "coffee-original.jpg", quality=90, exif=exif)
    shutil.copyfile(library / "coffee-original.jpg", library / "coffee-copy.jpg")
    shutil.copyfile(assets / "rocket.jpg", library / "rocket.jpg")
    database = output / "catalogue.db"
    scan(library, database, output / "inventory.md", hash_contents=True)
    if ai:
        # Keep the base demo usable without NumPy, Torch, or OpenCLIP.
        from embed_images import embed
        from build_ai_cleanup import build_recommendation
        from build_cleanup_page import build_page

        embed(database, batch_size=4, limit=None, device_name=device)
        manifest = output / "cleanup_manifest.json"
        build_recommendation(database, manifest, output / "recommendation.md")
        build_page(manifest, output / "approval")
    return output


def main() -> None:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=project / "data" / "demo")
    parser.add_argument("--ai", action="store_true", help="Also run real local AI and build the approval page (vision extra)")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    args = parser.parse_args()
    try:
        output = prepare_demo(args.output, ai=args.ai, device=args.device)
    except FileExistsError:
        parser.error("Output already exists. Choose a fresh --output directory; existing demo files are preserved.")
    run = "uv run --extra vision python" if args.ai else "uv run python"
    print(f'\nBrowse: {run} scripts/catalog_server.py --database "{output / "catalogue.db"}"')
    if args.ai:
        print(f'Review: {run} scripts/cleanup_server.py --manifest "{output / "cleanup_manifest.json"}" --directory "{output / "approval"}"')


if __name__ == "__main__":
    main()
