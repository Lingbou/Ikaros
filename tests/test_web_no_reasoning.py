"""Work describes tools, not reasoning summaries; the underlying session and terminal settings are untouched."""
from __future__ import annotations

import json

import pytest

import browser_ui as ui
import test_web_timeline as timeline
from freehand import session

page = timeline.page


@pytest.mark.parametrize("legacy_setting", [None, "full", "titles", "off"])
def test_live_reasoning_is_not_rendered_or_used_as_status_regardless_of_old_preferences(page, legacy_setting):
    if legacy_setting is not None:
        session.save_setting("show_thinking", legacy_setting)
    before = session.read_settings()
    page.eval("loadOverview().then(() => true)")
    page.eval("setState({busy:true,model:'fake',project:null}); show({type:'user',text:'Check tests',n:0}); "
              "show({type:'model_call'}); show({type:'reasoning',delta:'**Secret reasoning title**'}); "
              "show({type:'reasoning',delta:'Internal intermediate summary'}); show({type:'block_end'})")
    assert "Secret reasoning" not in page.eval("log.textContent")
    assert "Internal intermediate" not in page.eval("log.textContent")
    assert page.eval("document.querySelector('.turn.live > summary').textContent").startswith("Working")
    page.eval("show({type:'tool_start',name:'bash',args:{command:'pytest -q',description:'检查回归测试'}}); "
              "show({type:'tool_end',ok:true,status:'0.01s',output:'All tests passed'}); "
              "show({type:'model_call'}); show({type:'reasoning',delta:'Another hidden summary'}); "
              "show({type:'block_end'}); show({type:'text',delta:'The tests passed.'}); show({type:'block_end'})")
    assert "检查回归测试" in page.eval("document.querySelector('.turn.live > summary').textContent")
    assert "Another hidden" not in page.eval("log.textContent")
    assert page.eval("document.querySelectorAll('.say.think,.step.thought').length") == 0
    assert page.eval("document.querySelector('.say').textContent").startswith("The tests passed.")
    ui.click(page, ".turn.live > summary")
    assert page.eval("document.querySelector('.step .cmd').textContent") == "检查回归测试"
    assert session.read_settings() == before


def test_history_hides_thoughts_while_preserving_answers_tool_titles_source_and_output(page):
    events = [{"type": "user", "text": "Check tests", "n": 0},
              {"type": "thought", "text": "**Hidden old title**\nHidden old reasoning"},
              {"type": "tool", "name": "bash", "args": {"command": "pytest -q", "description": "Run tests"},
               "ok": True, "done": True, "output": "All tests passed", "status": "0.1s"},
              {"type": "thought", "text": "Another hidden old summary"},
              {"type": "assistant", "text": "Tests pass."},
              {"type": "turn_end", "status": "replied", "summary": ""}]
    page.eval(f"drawHistory({json.dumps(events)})")
    ui.click(page, ".turn > summary")
    assert page.eval("document.querySelectorAll('.say.think,.step.thought').length") == 0
    assert "Hidden old" not in page.eval("log.textContent")
    assert "hidden old summary" not in page.eval("log.textContent")
    assert page.eval("document.querySelector('.say').textContent").startswith("Tests pass.")
    assert page.eval("document.querySelector('.step .cmd').textContent") == "Run tests"
    ui.click(page, "[data-kind=tool] > summary")
    assert page.eval("document.querySelector('.raw-command').textContent") == "pytest -q"
    assert page.eval("document.querySelector('.tool-output').textContent") == "All tests passed"
    ui.review_screenshots(page, "work-without-reasoning")


def test_general_no_longer_offers_reasoning_display_controls(page):
    page.eval("view.overview.ready = true; void openSettings('defaults')")
    page.wait_for("Boolean(document.querySelector('.progress-setting'))")
    assert "The model's thinking" not in page.eval("document.querySelector('#dialog .pane').textContent")
    assert "As text, as a title" not in page.eval("document.querySelector('#dialog .pane').textContent")
    assert page.eval("document.querySelector('.suggestion-setting') !== null")
