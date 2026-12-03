"""Brand icons for model names in the browser interface: Claude's spark before claude-opus-5-5, OpenAI's mark before
gpt-6.1, without a table of models kept here.

The index and the icons ship with Freehand in model-icons.json, which scripts/model-icons.py writes from two public
sources, so nothing is fetched while Freehand runs:
- the models.dev catalog: gateways list models as "<maker>/<model>" ("anthropic/claude-opus-4.5", "meta-llama/llama-4")
  and give each model a family, so the catalog says who made a model and what its family is called;
- the LobeHub icon set (@lobehub/icons-static-svg): a model's family ("claude", "gemini", "qwen") or its maker
  ("openai", "xai", "meta"), in colour where there is one. Only the icons some name leads to are kept.
A name neither knows gets no icon.
"""
from __future__ import annotations

import json
import re
import threading
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

BUNDLED = Path(__file__).with_name("model-icons.json")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
DATED = re.compile(r"-(\d{8}|\d{4}-\d{2}-\d{2}|\d{4}|latest|preview|free|thinking|exp)$")

_lock = threading.Lock()
_index: dict[str, Any] | None = None


def norm(name: str) -> str:
    """"Claude-Opus-4.5" and "claude_opus_4_5" are one name: lower case, words joined by "-"."""
    return "-".join(w for w in re.split(r"[^a-z0-9]+", str(name).lower()) if w)


def base(name: str) -> str:
    """A model's own name, without the date, a "latest" or the ":free" a service adds."""
    name = norm(str(name).split("/")[-1].split(":")[0].lstrip("~"))
    while DATED.search(name):
        name = DATED.sub("", name)
    return name


def _vote(table: dict[str, Counter], key: str, maker: str, weight: int = 1) -> None:
    if key and maker:
        table[key][maker] += weight


def build(catalog: dict[str, Any], icons: list[str], version: str) -> dict[str, Any]:
    """The index the names are looked up in: model -> maker, family -> maker, model -> family, and the icons."""
    models: dict[str, Counter] = defaultdict(Counter)
    families: dict[str, Counter] = defaultdict(Counter)
    family_of: dict[str, Counter] = defaultdict(Counter)
    providers = {norm(k): v for k, v in catalog.items() if isinstance(v, dict) and isinstance(v.get("models"), dict)}
    # who makes models: the words gateways put before them
    makers = Counter(norm(k.lstrip("~").split("/")[0]) for p in providers.values() for k in p["models"]
                     if "/" in k and not k.startswith("@"))
    for pid, prov in providers.items():
        for key, info in prov["models"].items():
            info = info if isinstance(info, dict) else {}
            maker = norm(key.lstrip("~").split("/")[0]) if "/" in key and not key.startswith("@") else ""
            # a maker's own service names its models without a prefix: "anthropic" lists "claude-opus-4-5"
            own = pid if not maker and makers[pid] >= 2 else ""
            name, family = base(key), norm(info.get("family") or "")
            for who, weight in ((maker, 1), (own, 3)):
                _vote(models, name, who, weight)
                _vote(families, family, who, weight)
            if family:
                family_of[name][family] += 1
    pick = lambda table: {k: v.most_common(1)[0][0] for k, v in table.items() if v}  # noqa: E731
    heads = {f.split("-")[0] for f in families} | {f.split("-")[0] for v in family_of.values() for f in v}
    return {"version": version, "icons": sorted(set(icons)),
            "models": pick(models), "families": pick(families), "family_of": pick(family_of),
            "heads": sorted(h for h in heads if re.search(r"[a-z]{3}", h))}


def index() -> dict[str, Any]:
    """The bundled index, read once."""
    global _index
    with _lock:
        if _index is None:
            try:
                _index = json.loads(BUNDLED.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                _index = {}
        return _index


def _brand(word: str, icons: set[str], loose: bool = False) -> str:
    """The icon of a family or maker word: "qwen3" is qwen, "x-ai" xai, "mistralai" mistral, "meta-llama" meta;
    *loose*, for a maker, also an icon named after it ("xiaomi" is xiaomimimo)."""
    word = norm(word)
    tries = [word, re.sub(r"\d+$", "", word), word.replace("-", ""), word.split("-")[0]]
    tries += [t[:-2] for t in tries if t.endswith("ai") and len(t) > 4]
    for t in dict.fromkeys(t for t in tries if t):
        if t + "-color" in icons:
            return t + "-color"
        if t in icons:
            return t
    if loose and len(word) >= 4:
        return next((i for i in sorted(icons) if i.startswith(word.replace("-", "")) and i.endswith("-color")),
                    next((i for i in sorted(icons) if i.startswith(word.replace("-", ""))), ""))
    return ""


def icon_for(model: str, data: dict[str, Any] | None = None) -> str:
    """The icon's name for a model's name, or "" when neither source knows it.

    "acme-dev-anthropic-claude-opus-5-5-20260101": the longest end of the name the catalog knows (or a family it
    knows, for a model newer than the catalog) is the model, and what comes before it a gateway's words."""
    data = index() if data is None else data
    icons = set(data.get("icons") or [])
    if not icons or not model:
        return ""
    models, families = data.get("models") or {}, data.get("families") or {}
    family_of = data.get("family_of") or {}
    hints = [norm(p) for p in str(model).split("/")[:-1]]
    words = base(model).split("-")
    found_at, maker, family = -1, "", ""
    for i in range(len(words)):
        name = "-".join(words[i:])
        if name in models:
            found_at, maker, family = i, models[name], family_of.get(name, "")
            break
        fam = next(("-".join(words[i:j]) for j in range(min(len(words), i + 3), i, -1)
                    if "-".join(words[i:j]) in families), "")
        if fam:
            found_at, maker, family = i, families[fam], fam
            break
    heads = set(data.get("heads") or [])
    named = [w for w in words if re.sub(r"\d+$", "", w) in heads]
    if found_at < 0:
        # neither knows it (or there is no catalog): a word of the name that is a brand, a family's first
        for w in (*named, *words):
            got = _brand(w, icons) if re.search(r"[a-z]{3}", w) else ""
            if got:
                return got
        return next((g for g in (_brand(h, icons) for h in hints) if g), "")
    # a family's own icon (Claude's spark, Gemini's) before its maker's (Anthropic's, Google's); a host that serves
    # a model under its own name (groq's llama-3.3-70b-versatile) is not its maker, the family's maker is
    tries = [(words[found_at], False), *((w, False) for w in named), (family.split("-")[0], False),
             (families.get(family, ""), True), (maker, True), *((h, True) for h in hints)]
    for word, loose in tries:
        got = _brand(word, icons, loose) if word and re.search(r"[a-z]{2}", word) else ""
        if got:
            return got
    return ""


def icons_for(names: list[str]) -> dict[str, str]:
    data = index()
    return {n: icon_for(n, data) for n in names}


def svg(slug: str) -> bytes | None:
    """The icon's SVG, as bundled."""
    body = (index().get("svg") or {}).get(slug) if SLUG.match(slug) else None
    return body.encode("utf-8") if isinstance(body, str) else None
