"""Regressions from operating the terminal: atomic pastes, failed queues, literal commands and small screens."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler

import pytest
from prompt_toolkit.document import Document
from prompt_toolkit.key_binding.vi_state import InputMode
from prompt_toolkit.selection import SelectionState

from fakes import say, send_json, send_sse, stream_events
from freehand import session, tui
from repl_driver import Driver, wait_until
from test_runtime import serve
from test_tui_fixes import started, plain


@pytest.mark.parametrize("keys", ["\x17", "\x01\x04", "\x1b[D" * 10 + "\x1bd"])
def test_killing_part_of_a_paste_removes_the_whole_token_and_yanks_it_intact(tmp_path, keys):
    srv, drv = started(tmp_path, [[say("received")]])
    try:
        body = "\n".join(f"重要内容第{i}行" for i in range(30))
        drv.send("\x1b[200~" + body + "\x1b[201~")
        buffer = drv.app.prompt.buffer
        wait_until(lambda: buffer.text == "[Pasted text #1 +30 lines] ")
        drv.send(keys)
        wait_until(lambda: not buffer.text.strip())
        if keys == "\x17":
            drv.send("\x19")
            wait_until(lambda: "[Pasted text #1 +30 lines]" in buffer.text)
            drv.turn("")
            assert body in json.dumps(srv.requests[-1]["input"], ensure_ascii=False).replace("\\n", "\n")
        drv.send("\x03")
        drv.quit()
    finally:
        srv.close()


def test_typing_inside_a_collapsed_paste_preserves_the_original_and_the_new_text(tmp_path):
    srv, drv = started(tmp_path, [[say("received")]])
    try:
        body = "\n".join(f"line {i}" for i in range(30))
        drv.send("\x1b[200~" + body + "\x1b[201~")
        wait_until(lambda: "[Pasted text" in drv.app.prompt.buffer.text)
        drv.send("\x1b[D" * 10 + "additional")
        wait_until(lambda: drv.app.prompt.buffer.text == "[Pasted text #1 +30 lines]additional ")
        drv.turn("")
        sent = srv.requests[0]["input"][-1]["content"][0]["text"]
        assert body + "additional" in sent and "[Pasted text" not in sent
        drv.quit()
    finally:
        srv.close()


def test_editor_receives_the_pasted_body_to_edit_not_its_placeholder(tmp_path, monkeypatch):
    monkeypatch.setenv("VISUAL", "sh -c 'printf EDITED >> \"$0\"'")
    srv, drv = started(tmp_path, [[say("received")]])
    try:
        body = "\n".join(f"line {i}" for i in range(30))
        drv.send("\x1b[200~" + body + "\x1b[201~")
        buffer = drv.app.prompt.buffer
        wait_until(lambda: "[Pasted text" in buffer.text)
        drv.send("\x07")
        wait_until(lambda: buffer.text == body + " EDITED")
        drv.turn("")
        assert srv.requests[0]["input"][-1]["content"][0]["text"].endswith(body + " EDITED")
        drv.quit()
    finally:
        srv.close()


def test_image_tokens_and_multiple_pastes_stay_whole_under_document_edits():
    text = "[Pasted text #1 +30 lines] [Image #1] [Pasted text #2 +40 lines]"
    buffer = tui.InputBuffer(document=Document(text, len(text)))
    removed = buffer.delete_before_cursor(4)
    assert removed == "[Pasted text #2 +40 lines]"
    assert buffer.text == "[Pasted text #1 +30 lines] [Image #1] "
    start = buffer.text.index("Image")
    buffer.document = Document(buffer.text[:start] + buffer.text[start + 1:], start)
    assert buffer.text == "[Pasted text #1 +30 lines]  "


def test_removing_the_first_token_preserves_the_next_and_undo_redo_restore_complete_documents():
    text = "[Image #1] [Image #2]"
    buffer = tui.InputBuffer(document=Document(text, 0))
    buffer.save_to_undo_stack()
    assert buffer.delete(1) == "[Image #1]"
    assert buffer.text == " [Image #2]"
    buffer.undo()
    assert buffer.text == text
    buffer.redo()
    assert buffer.text == " [Image #2]"


def test_cutting_a_partial_selection_copies_the_whole_token_for_yank():
    buffer = tui.InputBuffer(document=Document("[Image #1] [Image #2]", 5))
    buffer.selection_state = SelectionState(1)
    assert buffer.cut_selection().text == "[Image #1]"
    assert buffer.text == " [Image #2]"


def test_returning_a_paste_before_a_pasted_draft_preserves_both_placeholders(tmp_path):
    srv, drv = started(tmp_path, [])
    try:
        first = drv.app.on_paste("first\n" * 30).rstrip()
        second = drv.app.on_paste("second\n" * 30).rstrip()
        drv.send(second)
        wait_until(lambda: drv.app.prompt.buffer.text == second)
        drv.app.prompt.give_back(first)
        wait_until(lambda: drv.app.prompt.buffer.text == first + "\n\n" + second)
        assert drv.app.compose(drv.app.prompt.buffer.text)[0] == "first\n" * 30 + "\n\n" + "second\n" * 30
        drv.send("\x03")
        drv.quit()
    finally:
        srv.close()


@pytest.mark.parametrize("keys", ["dw", '"adw'])
def test_vi_word_delete_and_put_preserve_a_paste_and_the_next_token(tmp_path, keys):
    srv, drv = started(tmp_path, [], editor_mode="vim")
    try:
        token = drv.app.on_paste("pasted line\n" * 30).rstrip()
        other = drv.app.on_paste("other line\n" * 30).rstrip()
        buffer = drv.app.prompt.buffer
        drv.send(token + " " + other)
        wait_until(lambda: buffer.text == token + " " + other)
        drv.send("\x1b")
        wait_until(lambda: drv.app.prompt.app.vi_state.input_mode == InputMode.NAVIGATION)
        drv.send("0" + keys)
        wait_until(lambda: buffer.text == " " + other)
        drv.send('"ap' if keys.startswith('"') else "p")
        wait_until(lambda: buffer.text == " " + token + other)
        drv.send("\x03")
        wait_until(lambda: not buffer.text)
        drv.quit()
    finally:
        srv.close()


@pytest.mark.parametrize("text", ["/quitt now", "/modle gpt", "/notreal\nargument"])
def test_unknown_commands_with_arguments_stay_in_the_input_and_do_not_call_the_model(tmp_path, text):
    srv, drv = started(tmp_path, [])
    try:
        drv.send("\x1b[200~" + text + "\x1b[201~\r")
        wait_until(lambda: "No command " in drv.out and drv.app.prompt.buffer.text == text)
        assert not srv.requests and drv.app.turns_started == 0
        drv.send("\x03")
        drv.quit()
    finally:
        srv.close()


@pytest.mark.parametrize("text", [" /quit", " /review something", " /unknown arg", " !printf ignored",
                                "/usr/local/bin is not on my PATH"])
def test_a_leading_space_sends_literal_text_and_absolute_paths_remain_messages(tmp_path, text):
    srv, drv = started(tmp_path, [[say("literal")]])
    try:
        drv.turn(text)
        assert srv.requests[0]["input"][-1]["content"][0]["text"].endswith(text)
        assert drv.thread.is_alive() and drv.app.turns_started == 1
        drv.quit()
    finally:
        srv.close()


@pytest.mark.parametrize("status", [401, 500])
@pytest.mark.parametrize("picker", [False, True])
def test_a_failed_request_returns_all_pending_messages_before_the_draft_and_clears_the_inbox(tmp_path, status, picker):
    entered, release = threading.Event(), threading.Event()
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if len(requests) == 1:
                entered.set()
                release.wait(10)
                send_json(self, status, {"error": {"message": "test failure"}})
            else:
                send_sse(self, stream_events({"id": "recovered", "status": "completed", "model": "fake",
                                             "output": [say("recovered")], "usage": {}}))

    server, url = serve(Handler)
    session.save_setting("api_base", url)
    d = session.create(tmp_path, interactive=True, overrides={"request_max_retries": 0, "stream_max_retries": 0})
    drv = Driver(d, tmp_path)
    try:
        drv.send("INITIAL\r")
        assert entered.wait(10)
        drv.send("first followup\r")
        wait_until(lambda: drv.app.queued == ["first followup"])
        drv.send("second followup\r")
        wait_until(lambda: drv.app.queued == ["first followup", "second followup"])
        if picker:
            drv.send("/theme\r")
            wait_until(lambda: drv.app.asking == "Theme")
        else:
            drv.send("draft")
            wait_until(lambda: drv.app.prompt.buffer.text == "draft")
        release.set()
        if picker:
            wait_until(lambda: not drv.app.busy)
            drv.send("\x1b")
        drv.wait_idle()
        expected = "first followup\n\nsecond followup" + ("" if picker else "\n\ndraft")
        wait_until(lambda: drv.app.prompt.buffer.text == expected, timeout=3)
        assert not drv.app.queued and not drv.app.agent.take_inbox()
        assert "back in the input" in drv.out
        drv.send("\x03")
        wait_until(lambda: drv.app.prompt.buffer.text == "")
        drv.turn("RECOVER")
        assert len(requests) == 2
        assert "followup" not in json.dumps(requests[-1]["input"])
        drv.quit()
    finally:
        release.set()
        server.shutdown()
        server.server_close()


def test_small_picker_keeps_the_selected_choice_and_cancel_hint_visible():
    rows = [("Continue with ChatGPT", "Open a browser and finish signing in"),
            ("Paste an OpenAI API key", "Kept locally, never shown"),
            ("Paste an Anthropic API key", "Use Claude models"),
            ("Another service or gateway", "Configure the URL and credential")]
    for selected in range(len(rows)):
        body = plain(tui.picker_body("Set up Freehand", rows, list(range(len(rows))), selected, 40,
                                    subtitle="Choose how to reach a model service from this terminal.",
                                    hint="↑↓ move · enter select · esc cancel", height=10))
        assert len(body.splitlines()) <= 10
        assert "❯ " + rows[selected][0] in body
        assert "esc cancel" in body
