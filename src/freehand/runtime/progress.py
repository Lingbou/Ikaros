"""Opt-in progress communication; reminders ride existing model requests, never start their own."""
from __future__ import annotations

import time
from typing import Callable

PROMPT = """
## Progress updates
Before your first tool call, state in one sentence what you are about to do. While working, give short updates at
key moments: when you find something, change direction, or hit a blocker. Brief is good; silent is not. One sentence
per update is almost always enough. Use the person's language.
Share useful findings, decisions and next steps, not your internal deliberation. Group related operations into one
update rather than narrating each tool call. Do not invent progress or repeat an update when nothing has changed.
Before a lengthy operation, briefly say what you are doing and why. If work remains, include your update with the
next tool call in the same response: a reply without a tool call ends your turn. Finish with the result, not a promise
to keep working.
"""
REMINDER = ("[harness] The user hasn't heard from you in a while. As you continue, keep them updated when there's "
            "something to tell: a finding, a change of plan, or a blocker. One short sentence is enough; don't "
            "narrate internal deliberation or invent progress. If work remains, include the update with your next "
            "tool call in the same response.")
SILENT_RESPONSES = 5
SILENT_SECONDS = 60
MAX_REMINDERS = 3


class Reminder:
    """One user turn's silence budget. Tool output and reasoning are not user-facing progress reports."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self.clock = clock or time.monotonic
        self.since = self.clock()
        self.silent = 0
        self.sent = 0

    def observe(self, text: str) -> None:
        if text.strip():
            self.since = self.clock()
            self.silent = self.sent = 0
        else:
            self.silent += 1

    def note(self) -> str | None:
        if not self.silent or self.sent >= MAX_REMINDERS:
            return None
        if self.silent < SILENT_RESPONSES and self.clock() - self.since < SILENT_SECONDS:
            return None
        self.sent += 1
        # Re-arm from this reminder, not from the original update, so time-based reminders cannot pile up.
        self.silent = 0
        self.since = self.clock()
        return REMINDER
