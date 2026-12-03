import argparse
import hashlib
import os
import warnings

import pytest


def shard(value):
    try:
        index, count = (int(part) for part in value.split("/"))
        if 1 <= index <= count:
            return index, count
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("shard must be INDEX/COUNT with 1 <= INDEX <= COUNT")


def pytest_addoption(parser):
    parser.addoption("--suite", choices=("all", "core", "browser"), default="all",
                     help="Run all tests, non-browser tests, or real-browser tests")
    parser.addoption("--shard", type=shard, help="Run one deterministic shard, e.g. 1/3")
    parser.addoption("--require-browser", action="store_true", help="Fail instead of skipping missing browser tests")


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    suite, partition = config.getoption("--suite"), config.getoption("--shard")
    selected, deselected = [], []
    for item in items:
        if "chrome_binary" in item.fixturenames:
            item.add_marker(pytest.mark.browser)
        browser = item.get_closest_marker("browser") is not None
        keep = suite == "all" or browser == (suite == "browser")
        if keep and partition:
            index, count = partition
            bucket = int.from_bytes(hashlib.sha256(item.nodeid.encode()).digest()[:8], "big") % count
            keep = bucket == index - 1
        (selected if keep else deselected).append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected


@pytest.fixture
def chrome_binary():
    # The dependency follows a page fixture when another module imports or renames it.
    from test_web_e2e import _find_chrome
    chrome = _find_chrome()
    if not chrome:
        pytest.skip("Chrome/Chromium not installed")
    return chrome


def pytest_sessionstart(session):
    # A shell without job control starts a background job (`pytest &`) with SIGINT ignored, and every process the
    # tests start would inherit that: the tests that interrupt one would then wait for an exit that never comes.
    import signal
    if signal.getsignal(signal.SIGINT) is signal.SIG_IGN:
        signal.signal(signal.SIGINT, signal.default_int_handler)
    if session.config.getoption("--require-browser"):
        from test_web_e2e import _find_chrome
        if not _find_chrome():
            raise pytest.UsageError("UI tests require Chrome/Chromium. Install it or set FREEHAND_CHROME.")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    directory = os.environ.get("FREEHAND_UI_ARTIFACTS")
    if report.failed and directory:
        from test_web_e2e import CDPPage
        for index, page in enumerate(CDPPage.live):
            try:
                page.capture_failure(directory, f"{item.nodeid}-{index}")
            except Exception as error:
                warnings.warn(f"Could not capture UI failure artifacts: {type(error).__name__}")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Never read or write the real ~/.freehand (a real sign-in must not reach the fake servers)."""
    home = tmp_path / "freehand-home"
    monkeypatch.setenv("FREEHAND_HOME", str(home))
    monkeypatch.delenv("FREEHAND_AUTH_BASE", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)      # tests talk to fake servers only
    # naming a session takes a model call of its own, which scripted fake servers do not expect; tests of it turn it on
    monkeypatch.setattr("freehand.session.auto_titles", lambda: False)
    # nor a model list fetched ahead of a picker (the tests of it turn it on); each test starts with none kept
    monkeypatch.setattr("freehand.ui.WARM", False)
    monkeypatch.setattr("freehand.ui._models_seen", {})
    return home
