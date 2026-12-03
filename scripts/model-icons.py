"""Writes src/freehand/model-icons.json: the brand icons of model names and the index they are looked up in.

Run from the repository's root when the catalog or the icon set has moved on: uv run python scripts/model-icons.py
Sources: the models.dev catalog (who makes a model, its family) and the LobeHub icon set (@lobehub/icons-static-svg),
both MIT licensed; their notices are in src/freehand/model-icons.LICENSE. Only icons some name leads to are kept.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from freehand import modelicons, session  # noqa: E402

PACKAGE = "@lobehub/icons-static-svg"
RESOLVE_URL = f"https://data.jsdelivr.com/v1/packages/npm/{PACKAGE}/resolved"
LISTING_URL = "https://data.jsdelivr.com/v1/packages/npm/{package}@{version}?structure=flat"
ICON_URL = "https://cdn.jsdelivr.net/npm/{package}@{version}/icons/{slug}.svg"
CATALOG_URL = "https://models.dev/api.json"
# what the pages ask for besides model names: a service's brand (serviceBrand in web/app.js)
SERVICE_WORDS = ["openai", "claude", "moonshot", "ollama", "lmstudio"]


def fetch(url: str, timeout: float = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "freehand", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def main() -> None:
    version = json.loads(fetch(RESOLVE_URL))["version"]
    listing = json.loads(fetch(LISTING_URL.format(package=PACKAGE, version=version)))
    icons = [f["name"][len("/icons/"):-len(".svg")] for f in listing.get("files") or []
             if str(f.get("name", "")).startswith("/icons/") and f["name"].endswith(".svg")]
    icons = [i for i in icons if modelicons.SLUG.match(i) and not re.search(r"-(text|brand)", i)]
    catalog = json.loads(fetch(CATALOG_URL))
    full = modelicons.build(catalog, icons, version)
    names = {f"{pid}/{key}" for pid, prov in catalog.items() if isinstance(prov, dict)
             for key in (prov.get("models") or {})}
    names |= {n.split("/", 1)[1] for n in names}
    names |= set(SERVICE_WORDS) | {k.removesuffix("-cn") for k in session.SERVICES}
    wanted = {n: modelicons.icon_for(n, full) for n in sorted(names)}
    kept = sorted(set(wanted.values()) - {""})
    index = {**full, "icons": kept, "catalog": f"models.dev, {date.today().isoformat()}"}
    # the same answers from the icons kept as from the whole set
    assert all(modelicons.icon_for(n, index) == icon for n, icon in wanted.items())
    svgs = {}
    for slug in kept:
        body = fetch(ICON_URL.format(package=PACKAGE, version=version, slug=slug)).decode("utf-8")
        assert body.lstrip().startswith("<svg") and len(body) < 200_000, slug
        svgs[slug] = re.sub(r">\s+<", "><", body.strip())
    out = ROOT / "src" / "freehand" / "model-icons.json"
    out.write_text(json.dumps({**index, "svg": svgs}, separators=(",", ":"), sort_keys=True) + "\n", encoding="utf-8")
    print(f"{out.relative_to(ROOT)}: {len(kept)} icons from {PACKAGE}@{version}, {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
