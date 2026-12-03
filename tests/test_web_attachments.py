"""Native document drops stay out of the editable message; all model/desktop APIs are local fakes."""
from __future__ import annotations

import json

import pytest

from browser_ui import click, key, review_screenshots
from fakes import FakeResponses, say
import test_web_e2e_more as e2e

page = e2e.page
PREFIX = "/Users/example/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files/temp/drag/"
NAME = "考勤统计-1.xls"


@pytest.fixture()
def attachments(tmp_path, isolated_home, page):
    model = FakeResponses([[say("Read the file reference.")]])
    stub = """
      window.previewCalls = 0;
      window.makePreview = async () => '';
      window.freehandDesktop = {platform: 'darwin', pathFor: f => PREFIX + f.name,
        thumbnailFor: f => { previewCalls++; return makePreview(f); }};
    """.replace("PREFIX", json.dumps(PREFIX))
    httpd, hub = e2e.serve(tmp_path, model.url, page, before=stub)
    try:
        yield page, model
        assert not page.exceptions
    finally:
        e2e.stop(httpd, model)


def drop(page, name=NAME, shift=False):
    return page.eval("""(() => {
      const transfer = new DataTransfer();
      transfer.items.add(new File(['spreadsheet bytes'], NAME, {type: 'application/vnd.ms-excel'}));
      transfer.setData('text/plain', PREFIX + NAME);
      const event = new DragEvent('drop', {dataTransfer: transfer, bubbles: true, cancelable: true, shiftKey: SHIFT});
      input.dispatchEvent(event);
      return event.defaultPrevented;
    })()""".replace("NAME", json.dumps(name)).replace("PREFIX", json.dumps(PREFIX))
                     .replace("SHIFT", json.dumps(shift)))


def test_wechat_drop_is_a_removable_card_and_sends_the_original_reference(attachments):
    page, model = attachments
    page.eval("setInput('帮我分析考勤'); grow()")
    assert drop(page)
    assert page.eval("input.value") == "帮我分析考勤"
    assert page.eval("$('thumbs').textContent").startswith(NAME)
    assert PREFIX not in page.eval("$('thumbs').textContent")
    assert page.eval("document.querySelector('.file-card').title") == PREFIX + NAME
    assert page.eval("Boolean(document.querySelector('.file-card .type-spreadsheet'))")
    assert "XLS · 17 B" in page.eval("document.querySelector('.file-card-meta').textContent")
    assert page.eval("document.querySelector('.file-card-preview').hidden")
    assert drop(page)  # apps sometimes repeat a drag; one reference is enough
    assert page.eval("view.files.length") == 1
    page.eval("attach([new File(['Notes'], 'notes.txt', {type:'text/plain'})])")
    page.wait_for("view.files.length === 2")
    page.eval("send()")
    page.wait_for("document.body.textContent.includes('Read the file reference.')")
    sent = model.requests[0]["input"][0]["content"][0]["text"]
    assert sent.endswith(f"帮我分析考勤\n\n{PREFIX}{NAME}\n\nnotes.txt:\n```txt\nNotes\n```")
    assert "spreadsheet bytes" not in sent and "data:image" not in sent
    assert page.eval("input.value === '' && view.files.length === 0 && $('thumbs').hidden")


def test_document_only_send_does_not_run_a_slash_command(attachments):
    page, model = attachments
    drop(page, '月度考勤 "final" 1.xlsx')
    assert page.eval("input.value") == ""
    page.eval("send()")
    page.wait_for("document.body.textContent.includes('Read the file reference.')")
    sent = model.requests[0]["input"][0]["content"][0]["text"]
    assert sent.endswith(json.dumps(PREFIX + '月度考勤 "final" 1.xlsx', ensure_ascii=False))


def test_shift_drop_remains_an_explicit_editable_path(attachments):
    page, _ = attachments
    assert drop(page, "my paper.pdf", shift=True)
    assert page.eval("input.value") == json.dumps(PREFIX + "my paper.pdf") + " "
    assert page.eval("!view.files.length && $('thumbs').hidden && previewCalls === 0")


def test_previews_do_not_block_send_or_cross_drafts_and_removal_wins(attachments):
    page, _ = attachments
    page.eval("window.makePreview = () => new Promise(resolve => window.finishPreview = resolve)")
    drop(page)
    page.wait_for("typeof finishPreview === 'function'")
    assert page.eval("pendingAttachments().length") == 0
    page.eval("keepDraft(); view.session = 'other'; bringDraft()")
    assert page.eval("view.files.length") == 0
    page.eval("finishPreview('data:image/png;base64,invalid')")
    assert page.eval("view.files.length") == 0
    page.eval("keepDraft(); view.session = null; bringDraft()")
    page.wait_for("Boolean(document.querySelector('.file-card'))")
    assert page.eval("document.querySelector('.file-card-preview').hidden")  # broken images use the icon
    click(page, '.file-card-remove')
    assert page.eval("view.files.length === 0 && $('thumbs').hidden && document.activeElement === input")
    drop(page)
    page.eval("document.querySelector('.file-card-remove').click(); finishPreview('data:image/png;base64,late')")
    assert page.eval("!view.files.length && !draftFiles[draftKey()] && $('thumbs').hidden")


def test_failed_send_restores_the_card_and_draft(attachments):
    page, _ = attachments
    drop(page)
    page.eval("setInput('Keep my question'); grow(); window.originalApi = api; "
              "api = (path, body) => path.endsWith('/message') ? Promise.reject(Error('Offline test')) "
              ": originalApi(path, body); send()")
    page.wait_for("!view.sending && Boolean(document.querySelector('.file-card'))")
    assert page.eval("input.value") == "Keep my question"
    assert page.eval("view.files[0].path") == PREFIX + NAME
    assert 'Offline test' in page.eval("$('notice').textContent")


def test_cards_and_brand_copy_survive_reload_and_fit_small_windows(attachments):
    page, _ = attachments
    page.eval("window.makePreview = async () => { const canvas = document.createElement('canvas'); "
              "canvas.width = 320; canvas.height = 180; const ctx = canvas.getContext('2d'); "
              "ctx.fillStyle = '#e9f8ef'; ctx.fillRect(0,0,320,180); ctx.strokeStyle = '#83bca0'; "
              "for(let y=20;y<180;y+=20) { ctx.beginPath(); ctx.moveTo(0,y); ctx.lineTo(320,y); ctx.stroke(); } "
              "for(let x=40;x<320;x+=40) { ctx.beginPath(); ctx.moveTo(x,0); ctx.lineTo(x,180); ctx.stroke(); } "
              "return canvas.toDataURL(); }")
    drop(page)
    page.wait_for("Boolean(document.querySelector('.file-card-preview')?.naturalWidth)")
    page.eval("window.makePreview = async () => { throw Error('No Quick Look provider'); }")
    drop(page, "A very long document filename — 中文资料.pdf")
    page.eval("keepDraft(); saveDrafts(); window.freehandStorage?.flush()")
    page.call("Page.reload")
    page.wait_for("typeof view !== 'undefined' && view.files.length === 2 && "
                  "Boolean(document.querySelector('.file-card-preview')?.naturalWidth)")
    assert page.eval("input.value") == ""
    page.wait_for("Boolean(document.querySelector('.welcome-tagline img')?.naturalWidth)")
    assert page.eval("document.querySelector('.welcome-title img').alt") == "Give the model a freehand!"
    for language in ("en", "zh"):
        page.eval(f"freehandLanguage({json.dumps(language)})")
        if language == "zh":
            assert page.eval("document.querySelector('.welcome-title img').alt") == "Give the model a freehand!"
            assert "本地文件" in page.eval("document.querySelector('.file-card-meta').textContent")
        for width, height in [(1440, 900), (390, 844), (320, 620)]:
            page.set_viewport(width, height)
            assert page.eval("document.documentElement.scrollWidth <= innerWidth")
            assert page.eval("$('composer').getBoundingClientRect().bottom <= innerHeight")
            assert page.eval("[...document.querySelectorAll('.file-card')].every(c => "
                             "c.getBoundingClientRect().right <= $('thumbs').getBoundingClientRect().right + 1)")
            review_screenshots(page, f"document-cards-{language}-{width}")
    click(page, '.file-card-remove')
    assert page.eval("view.files.length") == 1
    click(page, '.file-card-remove')
    assert page.eval("$('thumbs').hidden && document.activeElement === input")


def test_queued_file_reference_can_be_taken_back_as_a_card(attachments):
    page, model = attachments
    drop(page)
    page.eval("window.originalApi = api; window.unqueuedText = null; "
              "api = async (path, body) => { "
              "if (path.endsWith('/message')) { show({type:'queue_changed',state:{...view.state,"
              "queued_messages:[{id:'file-queue',text:body.text,mode:body.mode,images:[]}]}}); "
              "return {result:'queued'}; } "
              "if (path.endsWith('/unqueue')) { unqueuedText = body.text; "
              "show({type:'unqueued',text:body.text}); return {}; } "
              "return originalApi(path, body); }; send()")
    page.wait_for("Boolean(document.querySelector('.note.queued'))")
    assert NAME in page.eval("document.querySelector('.note.queued').textContent")
    assert page.eval("document.querySelector('.note.queued').dataset.text") == PREFIX + NAME
    page.eval("setInput('New thought'); grow()")
    click(page, '.note.queued > .link')
    page.wait_for("view.files.length === 1")
    assert page.eval("unqueuedText") == PREFIX + NAME
    assert page.eval("input.value") == 'New thought'
    assert page.eval("!document.querySelector('.note.queued') && Boolean(document.querySelector('.file-card'))")
    assert not model.requests


@pytest.mark.parametrize(("extension", "mime"), [
    ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ("pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
])
def test_office_documents_send_local_references_not_text(attachments, extension, mime):
    page, model = attachments
    name = f"带批注的文案.{extension}"
    page.eval("setInput('按批注修改'); grow(); "
              f"attach([new File([new Uint8Array([80,75,3,4,0])], {json.dumps(name)}, "
              f"{{type:{json.dumps(mime)}}})])")
    assert page.eval("view.files.map(f => f.path)") == [PREFIX + name]
    assert page.eval("attachmentReads.length") == 0
    assert page.eval("document.querySelector('.file-card-name').textContent") == name
    page.eval("send()")
    page.wait_for("document.body.textContent.includes('Read the file reference.')")
    sent = model.requests[0]["input"][0]["content"][0]["text"]
    assert sent.endswith(f"按批注修改\n\n{PREFIX}{name}")


def test_text_mime_types_still_attach_contents_without_a_text_extension(attachments):
    page, _ = attachments
    types = ["text/plain", "application/json", "application/ld+json", "application/xml",
             "application/xhtml+xml", "application/yaml", "application/x-yaml", "application/toml",
             "application/javascript", "application/typescript", "application/x-sh", "application/sql"]
    page.eval(f"attach({json.dumps(types)}.map((type, i) => new File(['contents'], 'file-' + i, {{type}})))")
    page.wait_for(f"view.files.length === {len(types)} && !pendingAttachments().length")
    assert page.eval("view.files.every(f => f.text === 'contents' && !f.path)")


@pytest.mark.parametrize("failure", ["binary", "unreadable", "large"])
def test_failed_attachment_blocks_click_enter_and_queue_without_losing_draft(attachments, failure):
    page, model = attachments
    bad = {
        "binary": "new File([new Uint8Array([0])], 'bad.txt', {type:'text/plain'})",
        "unreadable": "{name:'bad.txt',type:'text/plain',size:1,text:async () => {throw Error('Unreadable')}}",
        "large": "new File(['x'.repeat(200001)], 'bad.txt', {type:'text/plain'})",
    }[failure]
    page.eval("setInput('Keep my question'); grow(); "
              f"attach([new File(['Notes'], 'notes.txt', {{type:'text/plain'}}), {bad}])")
    page.wait_for("Boolean(document.querySelector('#thumbs .bad')) && view.files.length === 1")
    click(page, '#send')
    page.wait_for("$('notice').textContent.includes('Remove or reattach')")
    key(page, 'Enter')
    page.eval("send('queue')")
    assert page.eval("view.session") is None
    assert page.eval("input.value") == "Keep my question"
    assert page.eval("view.files[0].text") == "Notes"
    assert page.eval("Boolean(document.querySelector('#thumbs .bad'))")
    assert not model.requests
    page.eval("freehandLanguage('zh')")
    page.wait_for("$('notice').textContent.includes('移除或重新添加')")
    page.eval("freehandLanguage('en')")
    click(page, '#thumbs .bad button')
    click(page, '#send')
    page.wait_for("document.body.textContent.includes('Read the file reference.')")
    sent = model.requests[0]["input"][0]["content"][0]["text"]
    assert sent.endswith("Keep my question\n\nnotes.txt:\n```txt\nNotes\n```")
    assert 'bad.txt' not in sent


def test_browser_office_document_stays_visible_as_failed_and_blocks_send(attachments):
    page, model = attachments
    page.eval("desktop.pathFor = () => ''; setInput('Read the document'); grow(); "
              "attach([new File([new Uint8Array([80,75,3,4,0])], 'paper.docx', "
              "{type:'application/vnd.openxmlformats-officedocument.wordprocessingml.document'})])")
    page.wait_for("Boolean(document.querySelector('#thumbs .bad'))")
    assert 'Requires a local file path' in page.eval("$('thumbs').textContent")
    page.eval("send()")
    assert page.eval("view.session") is None
    assert page.eval("input.value") == 'Read the document'
    assert not model.requests
    # An error in another conversation must not block this draft.
    page.eval("keepDraft(); view.session = 'other'; bringDraft(); "
              "attach([new File([new Uint8Array([0])], 'bad.txt', {type:'text/plain'})])")
    page.wait_for("Boolean(document.querySelector('#thumbs .bad'))")
    page.eval("keepDraft(); view.session = null; bringDraft()")
    click(page, '#thumbs .bad button')
    page.eval("send()")
    page.wait_for("document.body.textContent.includes('Read the file reference.')")
    assert model.requests[0]["input"][0]["content"][0]["text"].endswith('Read the document')
