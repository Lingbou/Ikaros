"""Fake model services should clean up promptly without weakening their HTTP or shutdown contracts."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import threading

import pytest

from fake_providers import FakeAnthropic, FakeChat, text
from fakes import FakeAuth, FakeResponses, SERVER_POLL_INTERVAL, say


@pytest.mark.parametrize('factory', [
    pytest.param(lambda: FakeResponses([[say('fixture reply')]]), id='responses'),
    pytest.param(FakeAuth, id='auth'),
    pytest.param(lambda: FakeAnthropic([[text('fixture reply')]]), id='anthropic'),
    pytest.param(lambda: FakeChat([{'content': 'fixture reply'}]), id='chat'),
])
def test_fake_server_responds_then_releases_its_socket_and_thread(monkeypatch, factory):
    polls, threads = [], []
    original = ThreadingHTTPServer.serve_forever

    def serve(httpd, poll_interval=0.5):
        polls.append(poll_interval)
        threads.append(threading.current_thread())
        original(httpd, poll_interval=poll_interval)

    monkeypatch.setattr(ThreadingHTTPServer, 'serve_forever', serve)
    server = factory()
    connection = HTTPConnection(*server.httpd.server_address, timeout=5)
    try:
        if isinstance(server, FakeAuth):
            connection.request('GET', '/.well-known/openid-configuration')
        else:
            connection.request('POST', '/', json.dumps({'model': 'fake', 'input': [], 'messages': []}),
                               {'Content-Type': 'application/json'})
        response = connection.getresponse()
        assert response.status == 200 and response.read()
    finally:
        connection.close()
        server.close()
    assert polls == [SERVER_POLL_INTERVAL]
    assert 0 < SERVER_POLL_INTERVAL <= 0.05
    assert server.httpd.fileno() == -1
    assert len(threads) == 1
    threads[0].join(timeout=5)
    assert not threads[0].is_alive()
