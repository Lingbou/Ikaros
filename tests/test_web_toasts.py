"""Notices remain visible and interactive above native modals, without changing their theme or stealing focus."""
from __future__ import annotations

import browser_ui as ui
import test_web_timeline as timeline

page = timeline.page


def above_modal(page):
    page.wait_for("$('toasts').matches(':popover-open')")
    assert page.eval("(() => { const n = document.querySelector('.toast'); const r = n.getBoundingClientRect(); "
                     "return n.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); })()")


def test_notification_stays_above_settings_and_nested_questions_and_survives_removal(page):
    page.eval("void openSettings('defaults')")
    page.wait_for("Boolean(document.querySelector('.progress-setting'))")
    page.eval("toast('Saved', ['Undo', () => { window.toastUndone = true; }])")
    above_modal(page)
    assert page.eval("$('toasts').parentElement === dialog")
    ui.click(page, ".toast button")
    assert page.eval("window.toastUndone") is True
    page.eval("void confirmDialog('A question', 'Keep the notice visible?', 'Confirm')")
    page.wait_for("Boolean(document.querySelector('dialog.stacked[open]'))")
    page.eval("toast('Still visible', ['Undo', () => {}])")
    above_modal(page)
    assert page.eval("$('toasts').parentElement === document.querySelector('dialog.stacked')")
    ui.review_screenshots(page, "toast-above-question")
    ui.key(page, "Escape")
    page.wait_for("!document.querySelector('dialog.stacked') && $('toasts').parentElement === dialog")
    above_modal(page)
    page.eval("dialog.close()")
    page.wait_for("$('toasts').parentElement === document.body")
    above_modal(page)


def test_existing_toast_is_raised_when_a_modal_opens_and_does_not_take_focus(page):
    page.eval("input.focus(); toast('A notice', ['Undo', () => {}])")
    assert page.eval("document.activeElement === input")
    page.eval("void openSettings('defaults')")
    page.wait_for("Boolean(document.querySelector('.progress-setting'))")
    above_modal(page)
    assert page.eval("dialog.contains(document.activeElement) && !toastHost.contains(document.activeElement)")
    ui.review_screenshots(page, "toast-above-settings")


def test_default_notice_has_three_seconds_to_read_and_follows_theme(page):
    page.eval("window.noticeStarted = performance.now(); window.timedNotice = toast('Settings saved'); "
              "window.noticeLeft = null; new MutationObserver(() => { "
              "if (timedNotice.classList.contains('out') && noticeLeft === null) "
              "noticeLeft = performance.now() - noticeStarted; }).observe(timedNotice, {attributes:true})")
    for theme in ("light", "dark"):
        page.eval(f"applyTheme('{theme}')")
        # a dark capsule with light text in either theme, set apart from the page (lighter in the dark one)
        back = page.eval("getComputedStyle(timedNotice).backgroundColor.match(/[\\d.]+/g).slice(0, 3).map(Number)")
        ink = page.eval("getComputedStyle(timedNotice).color.match(/[\\d.]+/g).slice(0, 3).map(Number)")
        page_back = page.eval("getComputedStyle(document.body).backgroundColor.match(/[\\d.]+/g).slice(0, 3)"
                              ".map(Number)")
        assert sum(back) / 3 < 60 and sum(ink) / 3 > 230, (back, ink)
        assert abs(sum(back) - sum(page_back)) > 30, (theme, back, page_back)
    page.wait_for("noticeLeft !== null", timeout=5)
    assert page.eval("noticeLeft") >= 2950
    page.wait_for("!timedNotice.isConnected")
    assert page.eval("!toastHost.matches(':popover-open')")


def test_hover_and_keyboard_focus_pause_notifications(page):
    page.eval("window.realToastTimeout = setTimeout; window.toastTimers = []; "
              "setTimeout = (fn, delay, ...args) => { if (delay === 3000 || delay === 6000) { "
              "toastTimers.push({fn, delay}); return 999999; } return realToastTimeout(fn, delay, ...args); }; "
              "window.noticeNode = toast('Saved', ['Undo', () => {}])")
    assert page.eval("toastTimers.at(-1).delay") == 6000
    ui.click(page, ".toast button")
    page.eval("window.noticeNode = toast('Read this'); noticeNode.dispatchEvent(new PointerEvent('pointerenter'))")
    assert page.eval("toastTimers.at(-1).delay") == 3000
    page.eval("noticeNode.dispatchEvent(new PointerEvent('pointerleave'))")
    assert page.eval("toastTimers.filter(x => x.delay === 3000).length") == 2
    page.eval("noticeNode.dispatchEvent(new FocusEvent('focusin')); "
              "noticeNode.dispatchEvent(new FocusEvent('focusout', {relatedTarget:input}))")
    assert page.eval("toastTimers.filter(x => x.delay === 3000).length") == 3
    page.eval("setTimeout = realToastTimeout")


def test_long_notification_fits_mobile_and_is_visible_above_settings(page):
    page.set_viewport(390, 844)
    page.eval("freehandLanguage('zh'); void openSettings('defaults')")
    page.wait_for("Boolean(document.querySelector('.progress-setting'))")
    page.eval("toast('保存失败：本地服务暂时不可用，请稍后重试。设置没有更改。'.repeat(3), ['重试', () => {}])")
    above_modal(page)
    assert page.eval("(() => { const n = document.querySelector('.toast'); const r = n.getBoundingClientRect(); "
                     "return r.left >= 16 && r.right <= innerWidth - 16 && n.scrollWidth <= n.clientWidth; })()")
    ui.review_screenshots(page, "toast-mobile")


def test_a_finished_session_notice_leads_with_a_check_and_offers_to_open_it(page):
    page.eval("window.opened = false; window.doneNotice = toast('“Fix the build” is done', "
              "['Open', () => { opened = true; }], 'done')")
    assert page.eval("doneNotice.firstElementChild.matches('.toast-mark') "
                     "&& Boolean(doneNotice.querySelector('.toast-mark svg'))")
    assert page.eval("doneNotice.querySelector('.toast-mark').getAttribute('aria-hidden')") == "true"
    assert page.eval("doneNotice.querySelector('.toast-message').textContent") == "“Fix the build” is done"
    page.eval("doneNotice.querySelector('button').click()")
    assert page.eval("opened && !doneNotice.isConnected")
    assert not page.eval("Boolean(toast('plain').querySelector('.toast-mark'))")
