"""Brand icons for model names (modelicons.py), worked out from a scripted catalog and icon set: no network."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from freehand import modelicons, session
from test_server import Client

CATALOG = {
    "anthropic": {"models": {"claude-opus-4-5": {"family": "claude-opus"},
                             "claude-sonnet-4-5-20250929": {"family": "claude-sonnet"}}},
    "openai": {"models": {"gpt-5.2": {"family": "gpt"}, "o3-mini": {"family": "o"},
                          "gpt-oss-120b": {"family": "gpt-oss"}}},
    "openrouter": {"models": {"anthropic/claude-opus-4.5": {"family": "claude-opus"},
                              "openai/gpt-5.2": {"family": "gpt"}, "openai/o3-mini": {"family": "o"},
                              "meta-llama/llama-4-maverick": {"family": "llama"},
                              "x-ai/grok-4": {"family": "grok"}, "qwen/qwen3-coder": {"family": "qwen3"},
                              "mistralai/mistral-large": {"family": "mistral-large"}}},
    "vercel": {"models": {"anthropic/claude-sonnet-4.5": {"family": "claude-sonnet"},
                          "meta/llama-3.3-70b": {"family": "llama"}, "xai/grok-4": {"family": "grok"}}},
    # a host serving a model under its own name is not who made it
    "groq": {"models": {"llama-3.3-70b-versatile": {"family": "llama"}}},
}
ICONS = ["claude", "claude-color", "anthropic", "openai", "meta", "meta-color", "grok", "xai", "qwen", "qwen-color",
         "mistral", "mistral-color", "groq", "codex", "codex-color"]
SVG = b'<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="M0 0h24v24H0z"/></svg>'


@pytest.fixture()
def index():
    return modelicons.build(CATALOG, ICONS, "1.0.0")


@pytest.mark.parametrize("name, icon", [
    ("claude-opus-4-5", "claude-color"),                          # a family's own mark before its maker's
    ("claude-opus-9-1", "claude-color"),                          # newer than the catalog: its family is known
    ("acme-dev-anthropic-claude-opus-4-5-20260101", "claude-color"),   # a gateway's words and a date around it
    ("us.anthropic.claude-sonnet-4-5-20250929-v1:0", "claude-color"),
    ("gpt-5.2", "openai"), ("gpt-6.1-codex", "openai"), ("acme-gpt-6.1-sol", "openai"), ("o3-mini", "openai"),
    ("gpt-oss-120b", "openai"),
    ("llama-3.3-70b-versatile", "meta-color"),                    # served by groq, made by meta ("meta-llama")
    ("grok-4", "grok"), ("qwen3-coder-plus", "qwen-color"), ("mistral-large-latest", "mistral-color"),
    ("openrouter/anthropic/claude-opus-4.5", "claude-color"),
    ("totally-unknown-model", ""), ("", ""),
])
def test_a_model_name_gets_the_icon_of_its_family_or_maker(index, name, icon):
    assert modelicons.icon_for(name, index) == icon


def test_without_a_catalog_a_brand_named_in_the_model_name_is_used():
    index = modelicons.build({}, ICONS, "1.0.0")
    assert modelicons.icon_for("claude-opus-4-5", index) == "claude-color"
    assert modelicons.icon_for("mystery-7b", index) == ""
    assert modelicons.icon_for("gpt-5", modelicons.build(CATALOG, [], "1.0.0")) == ""   # no icon set, no icons


def test_the_bundled_icons_are_served_to_the_page_without_the_network(tmp_path, monkeypatch):
    source = Path(modelicons.__file__).read_text()
    assert not re.search(r"urllib|http\.client|socket|https?://", source)      # nothing here can reach a server
    monkeypatch.setattr(modelicons, "_index", None)
    c = Client(tmp_path)
    try:
        status, data = c.request("/api/model-icons", {"models": ["claude-opus-4-5", "gpt-5.2", "nobody-1"]},
                                 headers={"Origin": c.base})
        assert status == 200
        assert data["icons"] == {"claude-opus-4-5": "claude-color", "gpt-5.2": "openai", "nobody-1": ""}
        headers, body = c.raw("/api/model-icons/claude-color.svg")
        assert body.startswith(b"<svg") and headers["Content-Type"] == "image/svg+xml"
        assert "sandbox" in headers["Content-Security-Policy"]
        assert c.request("/api/model-icons/not-an-icon.svg")[0] == 404
        assert c.request("/api/model-icons/..%2Fauth.svg")[0] == 404
    finally:
        c.close()


# what the pages ask for besides model names: a service's brand (serviceBrand in web/app.js)
@pytest.mark.parametrize("word", ["openai", "claude", "moonshot", "ollama", "lmstudio",
                                  *sorted({k.removesuffix("-cn") for k in session.SERVICES} - {"kimi"})])
def test_every_service_offered_has_a_bundled_brand(word):
    slug = modelicons.icon_for(word)
    assert slug and modelicons.svg(slug).startswith(b"<svg")


def test_every_icon_the_index_can_name_is_bundled_and_draws_nothing_but_shapes():
    data = modelicons.index()
    assert data["icons"] and set(data["icons"]) == set(data["svg"])
    for slug, body in data["svg"].items():
        assert body.startswith("<svg") and not re.search(r"<script|\son[a-z]+=|javascript:|<foreignObject", body,
                                                         re.I), slug
    assert "MIT License" in (Path(modelicons.__file__).parent / "model-icons.LICENSE").read_text()
