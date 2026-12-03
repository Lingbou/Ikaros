# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow==12.3.0", "resvg-py==0.5.0"]
# ///
"""Render desktop assets from the browser's canonical icon; never invoked by the application."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

from PIL import Image, ImageFilter
import resvg_py

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "src/freehand/web/favicon.svg"
OUTPUTS = ("desktop/build/icon.png", "desktop/build/icon-mac.png")


def main():
    data = resvg_py.svg_to_bytes(svg_path=str(ROOT / SOURCE), width=1024, height=1024)
    icon = Image.open(io.BytesIO(data)).convert("RGBA")
    (ROOT / OUTPUTS[0]).parent.mkdir(parents=True, exist_ok=True)
    icon.save(ROOT / OUTPUTS[0])

    # macOS does not add its own safe area; preserve the 824 px tile and its 100 px margins.
    tile = icon.resize((824, 824), Image.Resampling.LANCZOS)
    alpha = Image.new("L", (1024, 1024))
    alpha.paste(tile.getchannel("A"), (100, 110))
    alpha = alpha.filter(ImageFilter.GaussianBlur(14)).point(lambda p: round(p * 0.28))
    dock = Image.new("RGBA", (1024, 1024))
    dock.putalpha(alpha)
    dock.alpha_composite(tile, (100, 100))
    dock.save(ROOT / OUTPUTS[1])

    # Tests can detect stale raster assets without adding image libraries to the application's dependencies.
    hashes = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in (SOURCE, *OUTPUTS)}
    manifest = {"sha256": hashes, "size": 1024, "mac_tile": 824}
    (ROOT / "desktop/build/icons.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print("Rendered", ", ".join(OUTPUTS))


if __name__ == "__main__":
    main()
