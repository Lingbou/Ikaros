"""A completed upstream request without an answer must not finish the person's turn."""
from __future__ import annotations

import json

import pytest

from fake_providers import FakeAnthropic, FakeChat, _Server, _sse, text, thinking, tool_use
from fakes import FakeResponses, call, load_runtime, make_session, meta, say, send_json, transcript


@pytest.fixture(params=["chat-null", "chat-space", "chat-thinking", "chat-json", "responses-empty",
                        "responses-space", "anthropic-empty", "anthropic-thinking"])
def upstream(request, monkeypatch):
    case = request.param
    if case.startswith("chat"):
        empty = {"chat-null": {}, "chat-space": {"content": " \n\t"},
                 "chat-thinking": {"reasoning": "Still thinking."}, "chat-json": ("json", {})}[case]
        return (FakeChat, empty, {"content": "Finished."}, {"tool_calls": [("bash", {"command": "echo checked"})]},
                {"provider": "openai-chat", "model": "gw-gemini-4-carbon"}, "messages")
    if case.startswith("responses"):
        empty = [] if case == "responses-empty" else [say(" \n\t")]
        return (FakeResponses, empty, [say("Finished.")], [call("bash", 1, command="echo checked")],
                {"provider": "openai-responses"}, "input")
    empty = [] if case == "anthropic-empty" else [thinking("Still thinking.", "sig")]
    monkeypatch.setenv("FH_EMPTY_TEST_KEY", "test-key")
    return (FakeAnthropic, empty, [text("Finished.")], [tool_use("bash", 1, command="echo checked")],
            {"provider": "anthropic", "model": "claude-opus-5-5", "auth": "api_key",
             "api_key_env": "FH_EMPTY_TEST_KEY"}, "messages")


def agent_for(tmp_path, srv, config):
    h = make_session(tmp_path, srv.url, **{"auth": "none", **config})
    mod = load_runtime(h)
    mod.RETRY_DELAY_S = 0.01
    return h, mod.Agent(h)


def context(request, key):
    # Claude's cache breakpoints move after an accepted request, even when its conversation has not changed.
    items = json.loads(json.dumps(request[key]))
    for item in items:
        if isinstance(item.get("content"), list):
            for part in item["content"]:
                part.pop("cache_control", None)
    return items


def test_empty_reply_after_a_tool_retries_the_same_context_and_keeps_usage(tmp_path, upstream):
    factory, empty, final, tool, config, key = upstream
    srv = factory([tool, empty, final])
    try:
        h, agent = agent_for(tmp_path, srv, config)
        assert agent.run() == 0
    finally:
        srv.close()
    assert len(srv.requests) == 3
    assert context(srv.requests[1], key) == context(srv.requests[2], key)
    saved = meta(h)
    assert saved["status"] == "done" and saved["finish_summary"] == "Finished."
    assert saved["bash_calls"] == 1 and saved["model_calls"] == 3
    journal = [json.loads(line) for line in (h / "log" / "journal.jsonl").read_text().splitlines()]
    calls = [e for e in journal if e["kind"] == "model_call"]
    assert saved["output_tokens"] == sum(e["output_tokens"] for e in calls)
    assert [e["text"] for e in journal if e["kind"] == "assistant"] == ["Finished."]


@pytest.mark.parametrize("interactive", [False, True])
def test_three_empty_replies_fail_instead_of_reporting_success(tmp_path, upstream, interactive):
    factory, empty, final, tool, config, key = upstream
    srv = factory([tool, empty, empty, empty, final])
    try:
        h, agent = agent_for(tmp_path, srv, config)
        if interactive:
            agent.start()
            status, summary = agent.submit("check this")
            assert status == "error" and "no final answer" in summary
        else:
            assert agent.run() == 1
    finally:
        srv.close()
    assert len(srv.requests) == 4
    assert context(srv.requests[1], key) == context(srv.requests[2], key) == context(srv.requests[3], key)
    saved = meta(h)
    assert saved["status"] == "error" and "3 consecutive responses" in saved["finish_summary"]
    assert saved["bash_calls"] == 1 and saved["model_calls"] == 4
    assert "Finished." not in json.dumps(transcript(h))


def test_another_tool_resets_the_empty_reply_count(tmp_path):
    srv = FakeChat([{}, {}, {"tool_calls": [("bash", {"command": "echo checked"})]},
                    {}, {}, {"content": "Finished."}])
    try:
        h, agent = agent_for(tmp_path, srv, {"provider": "openai-chat"})
        assert agent.run() == 0
    finally:
        srv.close()
    assert len(srv.requests) == 6 and meta(h)["bash_calls"] == 1
    assert meta(h)["finish_summary"] == "Finished."


def test_an_empty_response_keeps_a_message_delivered_mid_call(tmp_path, monkeypatch):
    h = make_session(tmp_path, "http://127.0.0.1:9", auth="none")
    mod = load_runtime(h)
    mod.RETRY_DELAY_S = 0.01
    agent = mod.Agent(h)
    agent.start()
    sent = []

    def respond():
        sent.append(list(agent.items))
        if len(sent) == 1:
            agent.queue_message("also check this")
            return {"status": "completed", "_steered": ["also check this"], "output": [
                agent.provider.user([{"type": "input_text", "text": "also check this"}])]}
        return {"status": "completed", "output": [say("Finished.")]}

    monkeypatch.setattr(agent, "call_model", respond)
    assert agent.submit("check this") == ("replied", "Finished.")
    delivered = [item for item in sent[1] if "also check this" in json.dumps(item)]
    assert len(delivered) == 1 and delivered[0]["role"] == "user"
    assert agent.take_inbox() == []


@pytest.mark.parametrize("kind", ["responses", "chat-json", "chat-stream", "chat-filter-json", "chat-filter-stream"])
def test_explicit_refusals_are_not_retried_as_empty_replies(tmp_path, kind):
    if kind == "responses":
        msg = say("")
        msg["content"] = [{"type": "refusal", "refusal": "Declined."}]
        srv = FakeResponses([[msg]])
        config = {"provider": "openai-responses"}
    else:
        finish = "content_filter" if "filter" in kind else "stop"
        delta = {} if "filter" in kind else {"refusal": "Declined."}

        def respond(handler, k, body):
            if kind.endswith("json"):
                send_json(handler, 200, {"choices": [{"finish_reason": finish,
                                                     "message": {"role": "assistant", "content": None, **delta}}]})
            else:
                _sse(handler, [(None, {"choices": [{"delta": delta, "finish_reason": finish}]}), (None, "[DONE]")])

        srv = _Server(respond)
        config = {"provider": "openai-chat"}
    try:
        h, agent = agent_for(tmp_path, srv, config)
        agent.start()
        status, summary = agent.submit("check this")
    finally:
        srv.close()
    assert len(srv.requests) == 1 and status == "stopped_refusal" and "declined" in summary
    assert meta(h)["status"] == "stopped_refusal"
