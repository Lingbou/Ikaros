"""Real settings controls: on by default, no cost question, scoped persistence and errors, without model calls."""
from __future__ import annotations

import json

import browser_ui as ui
import test_web_timeline as timeline
from freehand import session

page = timeline.page
SWITCH = "#dialog .progress-setting .switch"
QUESTION = "dialog.stacked[open]"


def settings(page):
    page.eval("void openSettings('defaults')")
    page.wait_for(f"Boolean(document.querySelector('{SWITCH}'))")


def checked(page):
    return page.eval(f"document.querySelector('{SWITCH}').getAttribute('aria-checked') === 'true'")


def no_question(page):
    return not page.eval(f"Boolean(document.querySelector('{QUESTION}'))")


def test_on_by_default_and_switches_without_a_cost_question(page):
    settings(page)
    assert checked(page) is True
    assert session.read_settings().get("progress_updates") is None
    ui.click(page, SWITCH)
    page.wait_for(f"document.querySelector('{SWITCH}').getAttribute('aria-checked') === 'false'")
    assert session.read_settings()["progress_updates"] is False and no_question(page)
    ui.click(page, SWITCH)
    page.wait_for(f"document.querySelector('{SWITCH}').getAttribute('aria-checked') === 'true'")
    assert session.read_settings()["progress_updates"] is True and no_question(page)
    assert "On by default" in page.eval("document.querySelector('.progress-setting').textContent")
    ui.review_screenshots(page, "progress-settings")


def test_scope_can_change_defaults_without_changing_the_open_conversation(page, tmp_path):
    session.set_trust(tmp_path, True)
    page.eval("api('/api/sessions', {}).then(made => openSession(made.id)).then(() => true)")
    page.wait_for("Boolean(view.session && view.state)")
    sid = page.eval("view.session")
    config = session.sessions_dir() / sid / "config.json"
    assert page.eval("view.state.progress_updates") is True
    settings(page)
    assert page.eval("document.querySelector('.progress-scope select').value") == "current"
    page.eval("const scope = document.querySelector('.progress-scope select'); scope.value = 'defaults'; "
              "scope.dispatchEvent(new Event('change', {bubbles:true}))")
    assert checked(page) is True
    ui.click(page, SWITCH)
    page.wait_for(f"document.querySelector('{SWITCH}').getAttribute('aria-checked') === 'false'")
    assert session.read_settings()["progress_updates"] is False
    assert page.eval("view.state.progress_updates") is True
    assert json.loads(config.read_text())["progress_updates"] is True
    page.eval("const scope2 = document.querySelector('.progress-scope select'); scope2.value = 'current'; "
              "scope2.dispatchEvent(new Event('change', {bubbles:true}))")
    assert checked(page) is True
    ui.click(page, SWITCH)
    page.wait_for("view.state.progress_updates === false")
    assert json.loads(config.read_text())["progress_updates"] is False and no_question(page)
    ui.review_screenshots(page, "progress-current-session")
    page.set_viewport(390, 844)
    assert page.eval("document.querySelector('.progress-scope').scrollWidth "
                     "<= document.querySelector('.progress-scope').clientWidth")
    assert page.eval("document.querySelector('.progress-scope select').getBoundingClientRect().top "
                     ">= document.querySelector('.progress-scope .what').getBoundingClientRect().bottom")
    ui.review_screenshots(page, "progress-current-mobile")


def test_failed_save_leaves_the_switch_as_it_was(page):
    settings(page)
    page.eval("window.progressApi = api; api = async (path, body) => { "
              "if (path === '/api/settings' && body?.key === 'progress_updates') throw new Error('test save failed'); "
              "return progressApi(path, body); }")
    ui.click(page, SWITCH)
    page.wait_for("Boolean(document.querySelector('.toast'))")
    assert checked(page) is True
    assert session.read_settings().get("progress_updates") is None
    assert page.eval(f"!document.querySelector('{SWITCH}').disabled")
    page.eval("api = progressApi")


def test_chinese_label_and_mobile_layout(page):
    page.set_viewport(390, 844)
    page.eval("freehandLanguage('zh')")
    settings(page)
    page.wait_for("document.querySelector('.progress-setting').textContent.includes('进度汇报')")
    assert "默认开启" in page.eval("document.querySelector('.progress-setting').textContent")
    assert page.eval("[...document.querySelectorAll('dialog[open]')].every(node => { "
                     "const r = node.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; })")
    ui.click(page, SWITCH)
    page.wait_for(f"document.querySelector('{SWITCH}').getAttribute('aria-checked') === 'false'")
    assert no_question(page)
    ui.review_screenshots(page, "progress-mobile")


def older_service(page):
    page.eval("window.progressApi = api; window.progressWrites = []; api = async (path, body) => { "
              "if (body?.key === 'progress_updates') progressWrites.push(body); "
              "const data = await progressApi(path, body); "
              "if (path.startsWith('/api/settings')) delete data.values.progress_updates; return data; }")


def test_old_service_explains_restart_instead_of_showing_an_unsupported_switch(page):
    older_service(page)
    page.eval("freehandLanguage('zh'); void openSettings('defaults')")
    page.wait_for("document.querySelector('.progress-setting')?.textContent.includes('重启本地服务')")
    assert page.eval(f"document.querySelector('{SWITCH}')") is None
    assert page.eval("progressWrites") == []
    assert "freehand web" in page.eval("document.querySelector('.progress-setting').textContent")


def test_desktop_restart_is_explicit_and_failure_stays_visible_above_settings(page):
    older_service(page)
    page.eval("window.progressRestarts = 0; window.freehandDesktop = {restartService: async () => { "
              "progressRestarts++; throw new Error('test restart failed'); }}; void openSettings('defaults')")
    page.wait_for("Boolean(document.querySelector('.progress-setting button'))")
    ui.click(page, ".progress-setting button")
    page.wait_for("Boolean(document.querySelector('dialog.stacked'))")
    assert "Local terminals will be closed" in page.eval("document.querySelector('dialog.stacked').textContent")
    ui.key(page, "Escape")
    assert page.eval("progressRestarts") == 0
    ui.click(page, ".progress-setting button")
    page.wait_for("Boolean(document.querySelector('dialog.stacked'))")
    ui.click(page, "dialog.stacked .btn.ink")
    page.wait_for("progressRestarts === 1 && /test restart failed/i.test(toastHost.textContent)")
    assert page.eval("toastHost.parentElement === dialog && toastHost.matches(':popover-open')")
    assert page.eval("progressWrites") == []
    ui.review_screenshots(page, "old-service-restart-error")
