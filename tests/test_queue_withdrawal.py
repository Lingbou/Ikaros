"""Withdrawing a queued follow-up must preserve messages with identical text and their images."""
from __future__ import annotations

from freehand import session
import test_server as api

client = api.client


def test_withdraw_a_deferred_message_by_id_keeps_its_identical_neighbor(client):
    session.set_trust(client.hub.cwd, True)
    sid = client.request("/api/sessions", {})[1]["id"]
    c = client.hub.controller(sid)
    c.busy = True
    first, second = b"first picture", b"second picture"
    try:
        c.send("same", [("first.png", first)], mode="queue")
        c.send("same", [("second.png", second)], mode="queue")
        queued = c.state()["queued_messages"]
        status, data = client.request(f"/api/sessions/{sid}/unqueue", {"queue_id": queued[0]["id"]})
        assert status == 200, data
        assert c.deferred == [("same", [("second.png", second)])]
        assert c.state()["queued_messages"] == [queued[1]]
        assert c.queued == ["same"]
        assert client.request(f"/api/sessions/{sid}/unqueue", {"queue_id": queued[1]["id"]})[0] == 200
        assert c.deferred == [] and c.waiting == [] and c.queued == []
    finally:
        c.busy = False
