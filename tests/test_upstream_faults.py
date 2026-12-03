"""Faulty upstream replies, whatever the service: a reply that is not a finished response is retried, never kept, and
what a transcript cannot send (e.g. left by such a reply in an older session) stays out of the request."""
from __future__ import annotations

import json

from fake_providers import FakeAnthropic, _Server, text, thinking, tool_use
from fakes import load_runtime, make_session, meta, send_json, transcript


def anthropic_session(tmp_path, url, monkeypatch):
    monkeypatch.setenv("FH_ANTHROPIC_KEY", "sk-ant-test")
    return make_session(tmp_path, url, provider="anthropic", api_key_env="FH_ANTHROPIC_KEY", model="claude-opus-5-5",
                        pricing_per_token=None)


def fast(h):
    mod = load_runtime(h)
    mod.RETRY_DELAY_S = 0.01
    return mod


def test_a_claude_stream_cut_before_message_stop_is_retried_not_kept(tmp_path, monkeypatch):
    srv = FakeAnthropic([("cut", [thinking("I'm thinking through how to", "")]),
                         [text("Done."), text("ok")]])
    try:
        h = anthropic_session(tmp_path, srv.url, monkeypatch)
        assert fast(h).Agent(h).run() == 0
    finally:
        srv.close()
    assert len(srv.requests) == 2 and meta(h)["status"] == "done"
    blocks = [b for i in transcript(h) if isinstance(i.get("content"), list) for b in i["content"]]
    assert not any(b.get("type") == "thinking" for b in blocks)           # the cut reply never reached the transcript
    assert all(m["role"] != "assistant" or m["content"] for m in srv.requests[1]["messages"])


def test_claude_requests_leave_out_what_the_api_rejects(tmp_path, monkeypatch):
    """The sequence a cut stream left in a real session (2026-11-03): a status note, then an assistant message with only
    an unsigned thinking block, then the person's messages. Sent as it was, every later request failed with HTTP 400
    ("messages.94: role 'system' must precede an 'assistant' message")."""
    h = anthropic_session(tmp_path, "http://127.0.0.1:9", monkeypatch)
    agent = load_runtime(h).Agent(h)
    agent.start()
    agent.items = [
        {"role": "user", "content": [text("task")]},
        {"role": "assistant", "content": [thinking("plan", "sig-1"), tool_use("bash", 1, command="ls")]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_bash_1", "content": "a"}]},
        {"role": "system", "content": "[harness] turn 1"},
        {"role": "assistant", "content": [thinking("I'm thinking through", "")]},
        {"role": "user", "content": [text("[harness] turn 2")]},
        {"role": "user", "content": [text(""), text("continue")]},
        {"role": "assistant", "content": [{"type": "redacted_thinking", "data": ""}, text("")]},
        {"role": "user", "content": []},
        {"role": "user", "content": [text("continue")]},
    ]
    sent = agent.provider.params(agent)["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user", "user", "user", "user", "user"]
    assert sent[3] == {"role": "user", "content": "[harness] turn 1"}     # no assistant follows it any more
    assert sent[5]["content"] == [text("continue")]
    blocks = [b for m in sent if isinstance(m["content"], list) for b in m["content"]]
    assert not any(b.get("type") in ("thinking", "redacted_thinking") and not (b.get("signature") or b.get("data"))
                   for b in blocks)
    assert not any(b.get("type") == "text" and not b.get("text") for b in blocks)
    assert agent.items[4]["content"] == [thinking("I'm thinking through", "")]   # the transcript keeps it as it is


def finished(k):
    return {"id": f"resp{k}", "status": "completed", "model": "fake", "output": [
        {"type": "message", "id": f"msg{k}", "role": "assistant", "status": "completed",
         "content": [{"type": "output_text", "text": "ok", "annotations": []}]}],
        "usage": {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 5}}


def test_responses_200_bodies_that_are_not_a_finished_response_are_retried(tmp_path):
    replies = [{"error": {"code": "server_error", "message": "upstream failed"}},   # failure reported with HTTP 200
               {"id": "resp1", "status": "in_progress", "output": []},           # not finished
               ["not", "a", "response"],
               finished(3)]
    srv = _Server(lambda handler, k, body: send_json(handler, 200, replies[k]))
    try:
        h = make_session(tmp_path, srv.url, stream=False)
        assert fast(h).Agent(h).run() == 0
    finally:
        srv.close()
    assert len(srv.requests) == 4 and meta(h)["status"] == "done"


def test_responses_requests_leave_out_reasoning_that_cannot_verify(tmp_path):
    h = make_session(tmp_path, "http://127.0.0.1:9")
    agent = load_runtime(h).Agent(h)
    agent.start()
    agent.items = [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "task"}]},
                   {"type": "reasoning", "id": "rs1", "summary": [], "encrypted_content": "enc"},
                   {"type": "reasoning", "id": "rs2", "summary": []},
                   {"type": "reasoning", "summary": [], "encrypted_content": ""}]
    sent = agent.provider.body(agent, False)["input"]
    assert [i.get("encrypted_content") for i in sent if i.get("type") == "reasoning"] == ["enc"]
    assert len(agent.items) == 4


def chat_session(tmp_path, url, monkeypatch):
    monkeypatch.setenv("FH_CHAT_KEY", "k")
    return make_session(tmp_path, url, provider="openai-chat", api_base=url + "/v1", api_key_env="FH_CHAT_KEY",
                        model="some-model")


def test_chat_json_replies_that_are_not_finished_are_retried(tmp_path, monkeypatch):
    done = {"model": "m", "usage": {"prompt_tokens": 10, "completion_tokens": 2}, "choices": [
        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}]}
    replies = [{"error": "upstream timed out"},
               {"model": "m", "choices": [{"index": 0, "finish_reason": None,
                                           "message": {"role": "assistant", "content": "partial"}}]},
               {"model": "m", "choices": []},
               done]
    srv = _Server(lambda handler, k, body: send_json(handler, 200, replies[k]))
    try:
        h = chat_session(tmp_path, srv.url, monkeypatch)
        assert fast(h).Agent(h).run() == 0
    finally:
        srv.close()
    assert len(srv.requests) == 4 and meta(h)["status"] == "done"
    assert not any("partial" in json.dumps(i) for i in transcript(h))


def test_chat_requests_leave_out_empty_assistant_messages(tmp_path, monkeypatch):
    h = chat_session(tmp_path, "http://127.0.0.1:9", monkeypatch)
    agent = load_runtime(h).Agent(h)
    agent.start()
    agent.items = [{"role": "user", "content": "task"},
                   {"role": "assistant", "content": None, "reasoning_content": "cut off"},
                   {"role": "assistant", "content": ""},
                   {"role": "assistant", "content": "ok"},
                   {"role": "user", "content": "continue"}]
    sent = agent.provider.body(agent)["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "user"]
    assert sent[2]["content"] == "ok"
