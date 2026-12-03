"""Compact rewind confirmation and consistent modal dismissal with real browser input."""
from __future__ import annotations

import json

import pytest

from browser_ui import click, key, review_screenshots
from test_web_images import attach_images
from test_web_daily import hold_requests
import test_web_timeline as timeline

page = timeline.page


def pointer(page, x, y, kind, button="left"):
    page.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": button, "clickCount": 1})


def click_at(page, x, y):
    pointer(page, x, y, "mousePressed")
    pointer(page, x, y, "mouseReleased")


def preview(page, files=None):
    page.eval("view.session = 'fixture'; window.answer = 'waiting'; "
              "void confirmRewind('fixture', 0).then(value => answer = value)")
    page.wait_for("held.length === 1")
    data = files if files is not None else [
        {"path": "fig1_and_fig6_design_options.md", "status": "M", "added": 38, "deleted": 53},
        {"path": "build_4_fig6.py", "status": "A"},
        {"path": "build_4_score_cost.py", "status": "A"},
        {"path": "build_figs_3_4_5.py", "status": "A"},
    ]
    page.eval("held[0].resolve(" + json.dumps({"files": data}) + ")")
    page.wait_for("!dialog.querySelector('.rewind-confirm').disabled")


@pytest.mark.parametrize("files", [True, False])
def test_compact_rewind_confirmation_and_file_toggle(page, files):
    hold_requests(page, "path.includes('/rewind-preview?')")
    preview(page)
    assert page.eval("dialog.querySelectorAll('.rewind-file').length") == 4
    assert page.eval("dialog.querySelector('[name=revert-files]').checked")
    assert page.eval("!dialog.querySelector('.choices') && dialog.textContent.includes('+38')")
    for width, height in [(1440, 900), (390, 700), (320, 620)]:
        page.set_viewport(width, height)
        assert page.eval("dialog.scrollWidth === dialog.clientWidth && dialog.getBoundingClientRect().left >= 0")
        review_screenshots(page, f"rewind-confirm-{width}")
    if not files:
        click(page, '[name=revert-files]')
        assert page.eval("dialog.querySelector('.rewind-files').classList.contains('not-restoring')")
    click(page, '.rewind-confirm')
    page.wait_for("!dialog.open")
    assert page.eval("answer") == ("both" if files else "conversation")


@pytest.mark.parametrize("method", ["cancel", "close", "outside", "escape"])
def test_rewind_cancellation_never_confirms(page, method):
    hold_requests(page, "path.includes('/rewind-preview?')")
    preview(page)
    if method == "cancel":
        click(page, '.rewind-dialog .row button:first-child')
    elif method == "close":
        click(page, '.rewind-close')
    elif method == "outside":
        click_at(page, 4, 4)
    else:
        page.eval("dialog.querySelector('[name=revert-files]').focus()")
        key(page, 'Escape')
    page.wait_for("!dialog.open && answer === null")


def test_rewind_preview_failure_retry_and_late_result(page):
    hold_requests(page, "path.includes('/rewind-preview?')")
    page.eval("view.session = 'fixture'; window.answer = 'waiting'; "
              "void confirmRewind('fixture', 0).then(value => answer = value)")
    page.wait_for("held.length === 1")
    assert page.eval("dialog.querySelector('.rewind-confirm').disabled")
    page.eval("held[0].reject(new Error('Preview unavailable'))")
    page.wait_for("Boolean(dialog.querySelector('.rewind-status button'))")
    assert page.eval("!dialog.querySelector('.rewind-confirm').disabled && "
                     "!dialog.querySelector('[name=revert-files]').disabled && "
                     "dialog.querySelector('[name=revert-files]').checked")
    click(page, '.rewind-status button')
    page.wait_for("held.length === 2")
    click(page, '.rewind-close')
    page.eval("void confirmDialog('New question', 'Leave this alone', 'Continue'); held[1].resolve({files:[]})")
    assert page.eval("dialog.open && dialog.textContent.includes('New question') "
                     "&& !dialog.querySelector('.rewind-file')")
    key(page, 'Escape')


def test_rewind_without_file_changes_and_enter_confirmation(page):
    hold_requests(page, "path.includes('/rewind-preview?')")
    preview(page, [])
    page.eval("freehandLanguage('zh')")
    assert page.eval("dialog.querySelector('h2').textContent") == '确认回退'
    assert page.eval("dialog.querySelector('[name=revert-files]').disabled")
    key(page, 'Enter')
    page.wait_for("answer === 'conversation' && !dialog.open")


@pytest.mark.parametrize("area", ["stage", "header", "gap", "native"])
def test_image_preview_all_empty_space_closes_and_restores_focus(page, area):
    attach_images(page, [(100, 60, 'small.png')])
    click(page, '.image-preview')
    page.wait_for("Boolean(dialog.querySelector('img')?.naturalWidth)")
    point = page.eval("(() => { const r = dialog.getBoundingClientRect(); "
                      "const s = dialog.querySelector('.picture-stage').getBoundingClientRect(); "
                      "const h = dialog.querySelector('.picture-header').getBoundingClientRect(); "
                      "return {stage:[s.left+2,s.top+2],header:[h.left+4,h.top+4],"
                      "gap:[r.left+4,(h.bottom+s.top)/2],native:[4,4]}; })()")
    click_at(page, *point[area])
    page.wait_for("!dialog.open")
    assert page.eval("view.images.length === 1 && document.activeElement.matches('.image-preview')")


def test_image_drag_does_not_close_and_stacked_preview_only_closes_itself(page):
    attach_images(page, [(100, 60, 'small.png')])
    click(page, '.image-preview')
    page.wait_for("Boolean(dialog.querySelector('img')?.naturalWidth)")
    x, y = page.eval("(() => { const r=dialog.querySelector('img').getBoundingClientRect(); "
                     "return [r.left+r.width/2,r.top+r.height/2]; })()")
    pointer(page, x, y, 'mousePressed')
    pointer(page, 4, 4, 'mouseReleased')
    assert page.eval("dialog.open")
    pointer(page, 4, 4, 'mousePressed')
    pointer(page, 4, 80, 'mouseReleased')
    assert page.eval("dialog.open")
    key(page, 'Escape')
    page.eval("void openDialog(box => box.append(el('button', 'open-picture', 'Preview')), 'settings')")
    page.eval("document.querySelector('.open-picture').addEventListener('click', () => "
              "viewPicture({target:document.querySelector('.image-preview')}))")
    click(page, '.open-picture')
    page.wait_for("Boolean(document.querySelector('dialog.stacked.picture[open]'))")
    click_at(page, 4, 4)
    assert page.eval("dialog.open && !document.querySelector('dialog.stacked')")
    assert page.eval("document.activeElement.matches('.open-picture')")
    key(page, 'Escape')


def test_generic_dialog_outside_click_cancels_but_padding_and_drags_do_not(page):
    page.eval("window.answer = 'waiting'; void confirmDialog('Confirm', 'Keep the draft', 'Continue')"
              ".then(value => answer = value)")
    x, y = page.eval("(() => {const r=dialog.getBoundingClientRect();return [r.left+4,r.top+4]})()")
    click_at(page, x, y)
    assert page.eval("dialog.open")
    pointer(page, x, y, 'mousePressed')
    pointer(page, 4, 4, 'mouseReleased')
    assert page.eval("dialog.open")
    click_at(page, 4, 4)
    page.wait_for("!dialog.open && answer === null")


def test_closing_parent_settles_its_nested_question(page):
    page.eval("window.parentDone=false;window.childDone=false; "
              "void openDialog(box => box.append(el('h2', '', 'Settings')), 'settings')"
              ".then(() => parentDone=true); "
              "void confirmDialog('Nested', 'A question', 'Continue').then(() => childDone=true)")
    page.wait_for("Boolean(document.querySelector('dialog.stacked[open]'))")
    page.eval("dialog.close()")
    page.wait_for("parentDone && childDone && !document.querySelector('dialog[open]')")


def test_preview_failure_and_retry_keep_the_explicit_conversation_only_choice(page):
    hold_requests(page, "path.includes('/rewind-preview?')")
    page.eval("view.session='fixture';void confirmRewind('fixture',0)")
    page.wait_for("held.length === 1")
    page.eval("held[0].reject(Object.assign(new Error('The local service rejected the preview'),{httpStatus:500}))")
    page.wait_for("Boolean(dialog.querySelector('.rewind-status button'))")
    assert page.eval("dialog.textContent.includes('The local service rejected the preview')")
    click(page, '[name=revert-files]')
    click(page, '.rewind-status button')
    page.wait_for("held.length === 2")
    page.eval("held[1].resolve({files:[{path:'sample.txt',status:'A'}]})")
    page.wait_for("Boolean(dialog.querySelector('.rewind-file'))")
    assert page.eval("!dialog.querySelector('[name=revert-files]').checked")
    assert page.eval("!dialog.querySelector('.rewind-error-detail') && !dialog.querySelector('.rewind-status button')")
    key(page, 'Escape')


def test_conversation_only_does_not_wait_for_a_file_preview(page):
    hold_requests(page, "path.includes('/rewind-preview?')")
    page.eval("view.session='fixture';window.answer='waiting';void confirmRewind('fixture',0).then(v=>answer=v)")
    page.wait_for("held.length === 1")
    click(page, '[name=revert-files]')
    click(page, '.rewind-confirm')
    page.wait_for("answer === 'conversation' && !dialog.open")
    page.eval("held[0].resolve({files:[{path:'late.txt',status:'A'}]})")
    assert page.eval("!dialog.open")
