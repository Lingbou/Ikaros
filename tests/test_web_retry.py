"""Retry presentation in Chromium, including closed blocks, reconnects and untrusted diagnostics."""
from __future__ import annotations

import json

from freehand import control, session
import test_web_timeline as timeline

page = timeline.page


def begin(page):
    page.eval("drawHistory([]); view.state = {busy:true}; "
              "show({type:'user',n:0,text:'Check this'}); show({type:'model_call',turn:1})")


def show(page, event):
    page.eval(f"show({json.dumps(event)})")


def test_retry_removes_all_failed_blocks_and_preserves_completed_tools(page):
    begin(page)
    show(page, {"type": "tool_start", "name": "bash", "args": {"command": "echo checked"}})
    show(page, {"type": "tool_end", "name": "bash", "ok": True, "output": "checked", "status": "exit 0"})
    show(page, {"type": "model_call", "turn": 2})
    for event in [
        {"type": "reasoning", "delta": "Failed thought"}, {"type": "block_end"},
        {"type": "text", "delta": "Failed first paragraph"}, {"type": "block_end"},
        {"type": "text", "delta": "Failed second paragraph"},
    ]:
        show(page, event)
    show(page, {"type": "retry", "reason": "stream cut", "detail": "Unexpected end of stream",
                "layer": "stream", "attempt": 1, "max_retries": 5, "wait_s": 10})
    page.wait_for("Boolean(log.querySelector('.retry-status'))")
    assert "Failed" not in page.eval("log.textContent")
    assert page.eval("log.querySelectorAll('[data-kind=tool]').length") == 1
    assert "1/5" in page.eval("log.querySelector('.retry-status').textContent")
    show(page, {"type": "text", "delta": "Recovered answer"})
    assert not page.eval("Boolean(log.querySelector('.retry-status'))")
    assert page.eval("log.querySelectorAll('.say:not(.think)').length") == 1


def test_diagnostics_are_visible_escaped_and_countdown_does_not_duplicate(page):
    begin(page)
    detail = '<img src=x onerror="window.attacked=true"> upstream busy'
    show(page, {"type": "retry", "status": 503, "reason": "HTTP 503", "detail": detail,
                "layer": "request", "attempt": 2, "max_retries": 4, "wait_s": 10})
    page.eval("drawRetry(); foldLive(); drawRetry()")
    assert page.eval("log.querySelectorAll('.retry-status').length") == 1
    assert detail in page.eval("log.querySelector('.diagnostic').textContent")
    assert not page.eval("Boolean(log.querySelector('.diagnostic img'))")
    assert "2/4" in page.eval("log.querySelector('.retry-status').textContent")
    assert page.eval("log.querySelector('.retry-status button').textContent") == "Stop"
    page.eval("view.retry.until = Date.now()-1; drawRetry()")
    assert page.eval("log.querySelector('.retry-countdown').textContent") == "Retrying now"
    show(page, {"type": "retry_end"})
    assert not page.eval("Boolean(log.querySelector('.retry-status'))")


def test_network_status_restores_from_hello_and_is_translated(page):
    begin(page)
    page.eval("show({type:'hello',state:{busy:true,project:null,cwd:'/work',queued:[],pending:{},retry:{"
              "layer:'connection',waiting_for_network:true,attempt:7,max_retries:null,"
              "reason:'DNS lookup failed',detail:'DNS lookup failed',retry_at:Date.now()/1000+60}}})")
    page.wait_for("log.querySelector('.retry-status')?.textContent.includes('Waiting for network')")
    assert "7/" not in page.eval("log.querySelector('.retry-status').textContent")
    page.eval("freehandLanguage('zh')")
    page.wait_for("log.querySelector('.retry-status')?.textContent.includes('正在等待网络恢复')")
    assert "DNS lookup failed" in page.eval("log.querySelector('.diagnostic').textContent")
    assert "秒后重试" in page.eval("log.querySelector('.retry-countdown').textContent")
    page.eval("drawHistory([])")
    assert not page.eval("Boolean(view.retry || log.querySelector('.retry-status'))")


def test_transport_fallback_is_visible_and_clears_failed_output(page):
    begin(page)
    show(page, {"type": "text", "delta": "Old transport output"})
    show(page, {"type": "block_end"})
    show(page, {"type": "transport_fallback", "message": "Falling back from WebSockets to HTTPS transport.",
                "detail": "The connection closed"})
    assert "Old transport output" not in page.eval("log.textContent")
    assert "HTTPS" in page.eval("log.querySelector('.transport-warning').textContent")
    show(page, {"type": "text", "delta": "New transport output"})
    assert page.eval("log.querySelectorAll('.transport-warning').length") == 1


def test_final_errors_clear_retry_and_keep_provider_guidance(page):
    begin(page)
    show(page, {"type": "retry", "reason": "busy", "wait_s": 10, "attempt": 1, "max_retries": 5})
    show(page, {"type": "turn_end", "status": "stopped_usage_limit",
                "summary": "Usage limit reached. Manage usage: https://example.com/usage"})
    assert not page.eval("Boolean(log.querySelector('.retry-status'))")
    assert page.eval("log.querySelector('.receipt a').href") == "https://example.com/usage"


def test_terminal_failure_discards_unaccepted_streamed_blocks(page):
    for status in ("error", "stopped_usage_limit", "stopped_refusal", "context_full"):
        begin(page)
        show(page, {"type": "reasoning", "delta": "Unaccepted thought"})
        show(page, {"type": "block_end"})
        show(page, {"type": "text", "delta": "Unaccepted answer"})
        show(page, {"type": "block_end"})
        show(page, {"type": "turn_end", "status": status, "summary": "The provider rejected the response."})
        assert "Unaccepted" not in page.eval("log.textContent")
        assert "The provider rejected the response." in page.eval("log.querySelector('.receipt').textContent")


def test_controller_snapshot_keeps_retry_until_progress_or_turn_end(tmp_path):
    c = control.Controller(session.create(tmp_path, interactive=True), tmp_path)
    try:
        c.busy = True
        data = {"attempt": 2, "max_retries": 5, "retry_at": 2000, "reason": "cut", "detail": "explanation"}
        c.observe("retry", data)
        assert c.state()["retry"]["detail"] == "explanation"
        c.observe("stream", {"event": "response.created", "data": {}})
        assert c.state()["retry"] is None and c.buffer[-1]["type"] == "retry_end"
        c.observe("retry", data)
        c.emit({"type": "turn_end", "status": "error"})
        assert c.state()["retry"] is None
    finally:
        c.closed = True
