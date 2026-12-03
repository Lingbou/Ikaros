"""Reply images load during streaming and survive redraws, using only local files and scripted text events."""
from __future__ import annotations

import base64
import json
import threading

import pytest

from browser_ui import key
from freehand import session
from freehand.control import Controller
from test_web_images import assert_fitted
import test_web_timeline as timeline

page = timeline.page
IMAGE = "图&chart.png"


@pytest.fixture()
def reply_images(page, tmp_path, monkeypatch):
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")
    for name in (IMAGE, "second.png"):
        (tmp_path / name).write_bytes(png)
    requests = []
    original = Controller.image_file

    def read_image(controller, path):
        requests.append(path)
        return original(controller, path)

    monkeypatch.setattr(Controller, "image_file", read_image)
    session.set_trust(tmp_path, True)
    page.eval("api('/api/sessions', {}).then(made => openSession(made.id)).then(() => true)")
    page.wait_for("Boolean(view.session && view.state)")
    page.eval("view.replaying = true; show({type: 'user', n: 0, text: 'Show the charts'}); view.replaying = false")
    return requests


def stream(page, text):
    page.eval(f"show({{type: 'text', delta: {json.dumps(text)}}})")
    page.wait_for("view.text.drawn === view.text.raw.length")


@pytest.mark.parametrize("motion", ["reduce", "no-preference"])
def test_reply_image_loads_before_stream_ends_and_keeps_its_node(page, reply_images, motion):
    page.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": motion}]})
    stream(page, f"![Chart]({IMAGE}")
    assert page.eval("log.querySelector('img.md-img')") is None
    assert reply_images == []
    stream(page, ")\n\nHere is the chart.")
    page.wait_for("Boolean(log.querySelector('img.md-img')?.naturalWidth)", timeout=5)
    assert page.eval("!view.text.closed && !log.querySelector('.copy-all')")
    page.eval("window.replyImage = log.querySelector('img.md-img'); replyImage.focus(); "
              "window.srcChanges = 0; new MutationObserver(changes => srcChanges += changes.length)"
              ".observe(replyImage, {attributes: true, attributeFilter: ['src']})")
    for text in (" More", " explanation", " follows."):
        stream(page, text)
        assert page.eval("log.querySelector('img.md-img') === replyImage && replyImage.complete "
                         "&& replyImage.naturalWidth > 0 && document.activeElement === replyImage")
    assert page.eval("srcChanges") == 0
    assert reply_images == [IMAGE]
    # The preview works before block_end, including keyboard activation and returning focus.
    key(page, "Enter")
    assert_fitted(page)
    key(page, "Escape")
    assert page.eval("document.activeElement === replyImage")
    requests_before_end = len(reply_images)
    page.eval("show({type: 'block_end'}); show({type: 'turn_end', status: 'done'})")
    page.wait_for("view.paced.size === 0 && Boolean(log.querySelector('.say.final .copy-all'))")
    assert page.eval("log.querySelector('img.md-img') === replyImage && replyImage.naturalWidth > 0")
    assert page.eval("srcChanges") == 0
    assert len(reply_images) == requests_before_end


def test_image_already_shown_at_block_end_does_not_revert_when_text_resumes(page, reply_images):
    stream(page, f"![Chart]({IMAGE})")
    page.eval("show({type: 'block_end'})")
    page.wait_for("Boolean(log.querySelector('img.md-img')?.naturalWidth)")
    page.eval("window.replyImage = log.querySelector('img.md-img')")
    stream(page, "\n\nThe next text block continues the same reply.")
    assert page.eval("log.querySelector('img.md-img') === replyImage && replyImage.naturalWidth > 0")
    assert reply_images == [IMAGE]


def test_multiple_and_repeated_images_keep_their_own_nodes(page, reply_images):
    source = f"![Chart]({IMAGE})\n\n![Other](second.png)\n\n![Chart]({IMAGE})"
    stream(page, source)
    page.wait_for("log.querySelectorAll('img.md-img').length === 3 && "
                  "[...log.querySelectorAll('img.md-img')].every(img => img.naturalWidth > 0)", timeout=5)
    page.eval("window.replyImages = [...log.querySelectorAll('img.md-img')]")
    stream(page, "\n\nAll three pictures are ready.")
    assert page.eval("[...log.querySelectorAll('img.md-img')].every((img, i) => img === replyImages[i])")
    # A changed destination must never inherit the old picture, even at the same position in the reply.
    page.eval("renderMarkdown(view.text.node, '![Changed](second.png)')")
    page.wait_for("log.querySelector('img.md-img')?.naturalWidth > 0")
    assert page.eval("log.querySelectorAll('img.md-img').length === 1 && "
                     "log.querySelector('img.md-img').dataset.path === 'second.png' && "
                     "log.querySelector('img.md-img').alt === 'Changed'")


def test_pending_image_request_survives_more_streamed_text(page, reply_images, monkeypatch):
    started, release = threading.Event(), threading.Event()
    original = Controller.image_file

    def delayed(controller, path):
        started.set()
        assert release.wait(10), "test did not release the image request"
        return original(controller, path)

    monkeypatch.setattr(Controller, "image_file", delayed)
    try:
        stream(page, f"![Chart]({IMAGE})")
        assert started.wait(3), "image was not requested during streaming"
        page.eval("window.replyImage = log.querySelector('img.md-img')")
        stream(page, "\n\nText arriving while the picture is loading.")
        assert page.eval("log.querySelector('img.md-img') === replyImage")
    finally:
        release.set()
    page.wait_for("replyImage.naturalWidth > 0")
    assert reply_images == [IMAGE]


def test_failed_image_fallback_stays_stable_during_streaming(page, reply_images):
    stream(page, "![Missing](missing.png)")
    page.wait_for("!log.querySelector('img.md-img') && log.querySelector('.say code')?.textContent === 'missing.png'",
                  timeout=5)
    page.eval("window.fallback = log.querySelector('.say code')")
    for text in ("\n\nStill", " writing."):
        stream(page, text)
        assert page.eval("log.querySelector('.say code') === fallback && !log.querySelector('img.md-img')")
    page.eval("show({type: 'block_end'})")
    assert page.eval("log.querySelector('.say code') === fallback")
    assert reply_images == ["missing.png"]
