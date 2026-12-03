"""Recovery budgets and cancellation, using scripted sends rather than a model API."""
from __future__ import annotations

import json
import socket
import ssl
import urllib.error
from email.utils import formatdate

import pytest

from fakes import load_runtime, make_session


@pytest.fixture()
def runner(tmp_path, monkeypatch):
    mod = load_runtime(make_session(tmp_path, "https://example.invalid/v1", auth="none"))
    agent = mod.Agent(tmp_path / "session")
    agent.start()
    agent.log_to_stderr = False
    waits, events, sends = [], [], []
    monkeypatch.setattr(mod.random, "uniform", lambda a, b: 1.0)
    agent._sleep = waits.append
    agent.observer = lambda kind, data: events.append((kind, data))

    def script(outcomes):
        sequence = iter(outcomes)

        def send(agent, token, kind):
            sends.append(list(agent.items))
            out = next(sequence)
            if callable(out):
                out = out(agent)
            if isinstance(out, Exception):
                raise out
            return out
        monkeypatch.setattr(agent.provider, "send", send)

    return mod, agent, waits, events, sends, script


def test_http_retries_end_without_spending_the_stream_budget(runner):
    mod, agent, waits, events, sends, script = runner
    script([mod._providers.HTTPStatusError(503, '{"error":{"message":"busy"}}')] * 5)
    with pytest.raises(mod.ModelError):
        agent.call_model()
    assert len(sends) == 5
    assert waits == pytest.approx([.2, .4, .8, 1.6])
    assert [(e["layer"], e["attempt"], e["max_retries"]) for k, e in events if k == "retry"] == [
        ("request", n, 4) for n in range(1, 5)]


def test_interrupted_stream_has_five_reconnections_and_preserves_input(runner):
    mod, agent, waits, events, sends, script = runner
    script([mod.StreamInterrupted("cut")] * 6)
    with pytest.raises(mod.ModelError):
        agent.call_model()
    assert len(sends) == 6 and all(items == sends[0] for items in sends)
    assert waits == pytest.approx([.2, .4, .8, 1.6, 3.2])
    assert all(e["layer"] == "stream" and e["max_retries"] == 5 for k, e in events if k == "retry")


@pytest.mark.parametrize("code,status", [("insufficient_quota", 429), ("quota_exceeded", 503),
                                        ("invalid_request_error", 400), ("invalid_api_key", 401)])
def test_terminal_errors_do_not_retry_even_with_server_advice(runner, code, status):
    mod, agent, waits, events, sends, script = runner
    script([mod._providers.HTTPStatusError(status, json.dumps({"error": {"code": code}}), 10)])
    with pytest.raises(mod.ModelError):
        agent.call_model()
    assert len(sends) == 1 and waits == []


@pytest.mark.parametrize("error", [ConnectionError("offline"), urllib.error.URLError(socket.gaierror("DNS"))])
def test_remote_network_waits_past_stream_limit_and_eventually_recovers(runner, error):
    mod, agent, waits, events, sends, script = runner
    agent.cfg.update(request_max_retries=0, stream_max_retries=1)
    script([error] * 6 + [{"output": []}])
    assert agent.call_model()["output"] == []
    assert waits == [5, 10, 20, 40, 60, 60]
    assert all(e["waiting_for_network"] and e["max_retries"] is None for k, e in events if k == "retry")


def test_unbounded_recovery_can_be_disabled_and_timeouts_are_bounded(runner):
    mod, agent, waits, events, sends, script = runner
    agent.cfg.update(request_max_retries=0, stream_max_retries=1, unbounded_connection_retries=False)
    script([ConnectionError("offline")] * 2)
    with pytest.raises(mod.ModelError):
        agent.call_model()
    agent.cfg["unbounded_connection_retries"] = True
    script([TimeoutError("silent server")] * 2)
    with pytest.raises(mod.ModelError):
        agent.call_model()
    assert waits == [.2, .2]


def test_cancel_interrupts_the_network_wait(runner):
    mod, agent, waits, events, sends, script = runner
    agent.cfg["request_max_retries"] = 0
    script([ConnectionError("offline")])
    agent._sleep = lambda seconds: (agent.cancel(), mod.Agent._sleep(agent, seconds))
    with pytest.raises(mod.Cancelled):
        agent.call_model()
    assert len(sends) == 1


def test_certificate_errors_are_terminal(runner):
    mod, agent, waits, events, sends, script = runner
    script([urllib.error.URLError(ssl.SSLCertVerificationError("untrusted certificate"))])
    with pytest.raises(mod.ModelError):
        agent.call_model()
    assert len(sends) == 1 and waits == []


def test_cancellation_takes_precedence_over_a_concurrent_stream_failure(runner):
    mod, agent, waits, events, sends, script = runner

    def cancelled(agent):
        agent.cancel()
        return mod.StreamFailure("insufficient_quota", '{"error":{"code":"insufficient_quota"}}')

    script([cancelled])
    with pytest.raises(mod.Cancelled):
        agent.call_model()
    assert len(sends) == 1 and waits == []


def test_local_io_errors_are_not_retried_as_network_failures(runner):
    mod, agent, waits, events, sends, script = runner
    script([PermissionError("cannot write the call trace")])
    with pytest.raises(PermissionError):
        agent.call_model()
    assert len(sends) == 1 and waits == []


def test_server_advice_is_not_clamped_and_has_a_bounded_retry_count(runner):
    mod, agent, waits, events, sends, script = runner
    agent.cfg.update(request_max_retries=0, stream_max_retries=2)
    script([mod._providers.HTTPStatusError(429, '{"error":{"message":"busy"}}', 600)] * 3)
    with pytest.raises(mod.ModelError):
        agent.call_model()
    assert waits == [600, 600] and len(sends) == 3


def test_explicit_wait_cap_overrides_network_recovery(runner):
    mod, agent, waits, events, sends, script = runner
    agent.cfg.update(request_max_retries=0, retry_budget_s=6)
    script([ConnectionError("offline")] * 2)
    with pytest.raises(mod.ModelError) as failed:
        agent.call_model()
    assert waits == [5] and failed.value.retried_s == 5


def test_websocket_exhaustion_switches_transport_once(runner):
    mod, agent, waits, events, sends, script = runner
    agent.cfg["stream_max_retries"] = 1

    def broken(agent):
        agent._last_transport = "http" if getattr(agent, "_ws_off", False) else "websocket"
        return mod.StreamInterrupted("dropped")
    script([broken] * 4)
    with pytest.raises(mod.ModelError):
        agent.call_model()
    assert agent._ws_off and len(sends) == 4
    assert len([e for k, e in events if k == "transport_fallback"]) == 1
    assert waits == [.2, .2]


@pytest.mark.parametrize("error", [ConnectionResetError("stream reset"), ssl.SSLEOFError("stream reset")])
def test_failure_after_http_headers_uses_stream_retries(runner, error):
    mod, agent, waits, events, sends, script = runner
    agent.cfg["stream_max_retries"] = 1

    def broken(agent):
        agent._response_started = True
        return error
    script([broken] * 2)
    with pytest.raises(mod.ModelError):
        agent.call_model()
    assert len(sends) == 2 and waits == [.2]
    assert [e["layer"] for k, e in events if k == "retry"] == ["stream"]


def test_retry_after_accepts_dates_and_rejects_nonfinite_values(runner, monkeypatch):
    mod, *_ = runner
    provider = mod._providers
    monkeypatch.setattr(provider.time, "time", lambda: 1000)
    assert provider._retry_after({"Retry-After": formatdate(1600, usegmt=True)}) == 600
    assert provider._retry_after({"retry-after": "0"}) == 0
    assert provider._retry_after({"Retry-After": formatdate(900, usegmt=True)}) == 0
    for value in ("nan", "inf", "invalid"):
        assert provider._retry_after({"Retry-After": value}) is None
    assert provider.StreamFailure("busy", '{"error":{"retry_after_ms":0}}').retry_after == 0
    assert provider.StreamFailure("busy", '{"error":{"retry_after_ms":650000}}').retry_after == 650


def test_backoff_jitter_and_retry_configuration_limits(runner, monkeypatch):
    mod, agent, *_ = runner
    monkeypatch.setattr(mod.random, "uniform", lambda a, b: 1.1)
    assert mod.retry_delay(1) == pytest.approx(.44)
    agent.cfg["stream_max_retries"] = 900
    assert agent._retry_limit("stream_max_retries") == 100
    agent.cfg["stream_max_retries"] = 0
    assert agent._retry_limit("stream_max_retries") == 0


def test_failed_reasoning_does_not_return_after_reloading_history(runner):
    mod, agent, waits, events, sends, script = runner

    def thinking(agent, text):
        agent._on_stream("response.reasoning_summary_text.delta", {"delta": text})
        agent._on_stream("response.reasoning_summary_part.done", {})

    def cut(agent):
        thinking(agent, "failed thought")
        return mod.StreamInterrupted("cut")

    def done(agent):
        thinking(agent, "accepted thought")
        return {"output": []}

    script([cut, done])
    agent.call_model()
    records = [json.loads(line) for line in (agent.log_dir / "journal.jsonl").read_text().splitlines()]
    assert [r["text"] for r in records if r["kind"] == "reasoning"] == ["accepted thought"]


def test_retry_settings_validate_and_apply_to_new_sessions_only(tmp_path):
    from freehand import session
    from test_server import Client

    client = Client(tmp_path / "project")
    values = {"request_max_retries": 0, "stream_max_retries": 2, "unbounded_connection_retries": False,
              "stream_idle_timeout_ms": 60000, "retry_budget_s": None}
    try:
        existing = session.create(client.hub.cwd, interactive=True)
        before = (existing / "config.json").read_bytes()
        assert client.request("/api/workbench/advanced", {"values": values})[0] == 200
        new = session.create(client.hub.cwd, interactive=True)
        config = json.loads((new / "config.json").read_text())
        assert {k: config[k] for k in values} == values
        assert (existing / "config.json").read_bytes() == before
        for key, value in [("request_max_retries", -1), ("stream_max_retries", 101),
                           ("request_max_retries", True), ("stream_idle_timeout_ms", 0),
                           ("unbounded_connection_retries", "false")]:
            assert client.request("/api/workbench/advanced", {"values": {key: value}})[0] == 400
        assert {k: session.read_settings().get(k) for k in values} == values
    finally:
        client.close()


@pytest.mark.parametrize("message", [
    "input_image image_url normalization error: must be a base64 data URL",
    "The image data you provided does not represent a valid image.",
    "invalid_image_url",
])
def test_image_validation_in_a_successful_stream_is_not_blindly_retried(runner, message):
    mod, agent, waits, events, sends, script = runner
    script([mod.StreamFailure("unknown_error", json.dumps({"error": {"message": message}}))])
    with pytest.raises(mod.ModelError) as failed:
        agent.call_model()
    assert failed.value.status == 200 and len(sends) == 1 and waits == []
    assert not [data for kind, data in events if kind == "retry"]


def test_a_transient_image_service_failure_keeps_the_normal_stream_retry_budget(runner):
    mod, agent, waits, events, sends, script = runner
    script([mod.StreamFailure("unknown_error", '{"error":{"message":"image service temporarily unavailable"}}'),
            {"output": []}])
    assert agent.call_model()["output"] == []
    assert len(sends) == 2 and waits == [.2]
    assert len([data for kind, data in events if kind == "retry"]) == 1
