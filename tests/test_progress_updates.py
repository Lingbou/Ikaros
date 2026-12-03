"""Optional communication changes neither the default prompt nor the loop's stopping decision."""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from fake_providers import FakeAnthropic, FakeChat, text, tool_use
from fakes import FakeResponses, call, expected_prompt, load_runtime, make_session, say, transcript
from freehand.runtime import progress, providers


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_reminders_wait_for_silence_rearm_and_stop_after_three():
    clock = Clock()
    r = progress.Reminder(clock)
    clock.now = 100
    assert r.note() is None                       # no reminder before the first response
    r.observe("")
    assert r.note() == progress.REMINDER          # elapsed time after at least one silent response
    assert r.note() is None
    for n in range(2):
        for _ in range(4):
            r.observe("  ")
            assert r.note() is None
        r.observe("")
        assert r.note() == progress.REMINDER
        assert r.sent == n + 2
    for _ in range(10):
        r.observe("")
        clock.now += 60
        assert r.note() is None
    r.observe("Found the cause; checking the fix.")
    assert r.sent == r.silent == 0
    clock.now += 59
    r.observe("")
    assert r.note() is None
    clock.now += 1
    assert r.note() == progress.REMINDER


def fake(provider, steps):
    """One entry per response: None for tool-only, text for text plus a tool; the last entry is final text."""
    script = []
    for i, update in enumerate(steps):
        final = i == len(steps) - 1
        args = {"command": "printf tool-output"}
        if provider == providers.RESPONSES:
            script.append(([say(update)] if update else []) + ([] if final else [call("bash", i, **args)]))
        elif provider == providers.ANTHROPIC:
            script.append(([text(update)] if update else []) + ([] if final else [tool_use("bash", i, **args)]))
        else:
            entry = {"content": update}
            if not final:
                entry["tool_calls"] = [("bash", args)]
            script.append(entry)
    return {providers.RESPONSES: FakeResponses, providers.ANTHROPIC: FakeAnthropic,
            providers.CHAT: FakeChat}[provider](script)


def agent(tmp_path, srv, provider=providers.RESPONSES, **cfg):
    h = make_session(tmp_path, srv.url, provider=provider, status_line=False, **cfg)
    a = load_runtime(h).Agent(h)
    a.log_to_stderr = False
    a.start()
    a.credentials = lambda force_refresh=False: ("test-key", "api_key")
    return a


@pytest.mark.parametrize("provider", [providers.RESPONSES, providers.CHAT, providers.ANTHROPIC])
@pytest.mark.parametrize("enabled", [False, True])
def test_opt_in_prompt_and_reminder_reach_all_providers_without_extra_calls(tmp_path, provider, enabled):
    srv = fake(provider, [None] * 6 + ["Done."])
    try:
        a = agent(tmp_path, srv, provider, progress_updates=enabled)
        original = expected_prompt(a.h, a.provider.image_part)
        assert a.prompt == original + (progress.PROMPT if enabled else "")
        assert a.submit("check it") == ("replied", "Done.")
        assert len(srv.requests) == 7
        assert ("## Progress updates" in json.dumps(srv.requests[0])) is enabled
        for i, request in enumerate(srv.requests):
            assert (progress.REMINDER in json.dumps(request)) is (enabled and i >= 5)
        notes = json.dumps(transcript(a.h))
        assert notes.count(progress.REMINDER) == int(enabled)
        records = [json.loads(line) for line in (a.log_dir / "journal.jsonl").read_text().splitlines()]
        assert len([r for r in records if r["kind"] == "progress_reminder"]) == int(enabled)
    finally:
        srv.close()


def test_unset_preserves_prompt_and_a_final_reply_does_not_trigger_continuation(tmp_path):
    srv = fake(providers.RESPONSES, ["Done."])
    try:
        a = agent(tmp_path, srv)
        assert a.cfg["progress_updates"] is False
        assert a.prompt == expected_prompt(a.h)
        assert a.submit("hi") == ("replied", "Done.")
        assert len(srv.requests) == 1
        assert progress.REMINDER not in json.dumps(transcript(a.h))
    finally:
        srv.close()


def test_updates_and_new_user_turns_reset_silence(tmp_path):
    srv = fake(providers.RESPONSES, [None] * 4 + ["Found it."] + [None] * 4 + ["Done."])
    try:
        a = agent(tmp_path, srv, progress_updates=True)
        assert a.submit("check") == ("replied", "Done.")
        assert progress.REMINDER not in json.dumps(srv.requests)
        assert a.submit("another question") == ("replied", "script exhausted")
        assert progress.REMINDER not in json.dumps(srv.requests[-1])
    finally:
        srv.close()


def test_elapsed_time_counts_tool_work_but_never_interrupts_it(tmp_path, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(progress.time, "monotonic", clock)
    srv = fake(providers.RESPONSES, [None, "Done."])
    try:
        a = agent(tmp_path, srv, progress_updates=True)
        completed = []

        def tool(args, n):
            assert progress.REMINDER not in json.dumps(a.items)
            clock.now += 61
            completed.append(True)
            return "the long operation finished"

        a.tool_bash = tool
        assert a.submit("long job") == ("replied", "Done.")
        assert completed == [True] and len(srv.requests) == 2
        assert progress.REMINDER in json.dumps(srv.requests[1])
        assert "the long operation finished" in json.dumps(srv.requests[1])
    finally:
        srv.close()


def test_prompt_reloads_do_not_duplicate_and_disabling_restores_original(tmp_path):
    srv = fake(providers.RESPONSES, ["Done."])
    try:
        a = agent(tmp_path, srv, progress_updates=True)
        a.load_prompt()
        assert a.prompt.count("## Progress updates") == 1
        assert "## Progress updates" not in (a.h / "prompt.md").read_text()
        a.cfg["progress_updates"] = False
        a.load_prompt()
        assert a.prompt == expected_prompt(a.h)
    finally:
        srv.close()


def test_progress_module_parses_on_python_39():
    ast.parse(Path(progress.__file__).read_text(), feature_version=(3, 9))
