"""The UI gate must fail without a browser and retain useful, bounded failure evidence."""
import json
from types import SimpleNamespace

import pytest

import conftest
import test_web_e2e as e2e

chrome_page = e2e.chrome_page


def test_required_browser_rejects_missing_chrome(monkeypatch):
    monkeypatch.setattr(e2e, "_find_chrome", lambda: None)
    config = SimpleNamespace(getoption=lambda name: True)
    with pytest.raises(pytest.UsageError, match="require Chrome/Chromium"):
        conftest.pytest_sessionstart(SimpleNamespace(config=config))


def test_browser_failure_artifacts_keep_structure_without_field_values(chrome_page, tmp_path):
    chrome_page.eval("document.body.innerHTML = '<input id=fixture>'; "
                     "document.querySelector('input').value = 'Unsent fixture text'; "
                     "document.querySelector('input').focus()")
    chrome_page.actions.append({"click": "#fixture"})
    chrome_page.capture_failure(str(tmp_path), "test_ui.py::fixture[light]")
    images, states = list(tmp_path.glob("*.png")), list(tmp_path.glob("*.json"))
    assert len(images) == len(states) == 1
    assert images[0].read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    state = json.loads(states[0].read_text())
    assert state["focus"] == ["INPUT", "fixture"]
    assert state["actions"] == [{"click": "#fixture"}]
    assert "Unsent fixture text" not in states[0].read_text()
    assert "url" not in state
