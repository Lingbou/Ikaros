"""User-operated UI enhancements: offline API boundaries, real Chromium, and delayed local file reads."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from urllib.parse import quote

import pytest

from freehand import server
import test_web_e2e as e2e
import test_web_files as files
from test_web_math import markdown
import test_web_timeline as timeline

client = files.client
page = timeline.page
chrome_page = e2e.chrome_page


@pytest.mark.parametrize("name,kind,icon", [
    ("说明.txt", "text", "text"), ("README.md", "markdown", "markdown"), ("app.py", "code", "python"),
    ("data.json", "json", "json"), ("photo.png", "image", "image"), ("report.pdf", "pdf", "pdf"),
    ("saved.zip", "archive", "zip"), ("unknown.xyz", "file", "default"), ("Dockerfile", "file", "docker"),
    ("src/App.TSX", "code", "react"), ("a.test.ts", "code", "typescript"), ("book.xlsx", "spreadsheet", "table"),
])
def test_local_link_type_icons_are_escaped_local_svg(name, kind, icon):
    html = markdown(f"[document]({name})")
    assert f'class="i file-type type-{kind} fi-{icon}"' in html and 'aria-hidden="true"' in html
    assert "style=" not in html                       # the page's CSP allows no style attribute
    css = (Path(server.__file__).parent / "web" / "file-icons.css").read_text()
    assert f".fi-{icon} {{ --fi-light: #" in css
    assert '<svg' in html and 'data-file=' in html
    assert 'src=' not in html


def test_preview_is_readonly_capped_authenticated_and_root_restricted(client):
    sid = client.request("/api/sessions", {})[1]["id"]
    prefix = f"/api/sessions/{sid}/file-preview?path="
    html = '<script>window.pwned=1</script><img src=x onerror=alert(1)>'
    (client.hub.cwd / "source.html").write_text(html)
    code, data = client.request(prefix + "source.html")
    assert code == 200 and data["text"] == html and data["kind"] == "text" and not data["can_open"]
    assert client.request(prefix + "source.html", token=False)[0] == 403
    assert client.request(f"/api/sessions/{sid}/file-action", {"path": "source.html", "action": "open"})[0] == 415
    (client.hub.cwd / "report.pdf").write_bytes(b"%PDF-1.4\nplain example")
    code, pdf = client.request(prefix + "report.pdf")
    assert code == 200 and pdf["kind"] == "pdf"
    headers, _ = client.raw(f"/api/sessions/{sid}/pdf?path=report.pdf")
    assert "sandbox" in headers["Content-Security-Policy"]
    (client.hub.cwd / "binary.bin").write_bytes(b"abc\x00\xff")
    assert client.request(prefix + "binary.bin")[0] == 415
    (client.hub.cwd / "large.txt").write_bytes(b"x" * (server.TEXT_PREVIEW_MAX + 1))
    assert client.request(prefix + "large.txt")[0] == 413
    (client.hub.cwd / "escape.txt").symlink_to("/etc/hosts")
    for path in ("escape.txt", "/etc/hosts", "missing.txt", "file://remote/etc/hosts", "", "%00"):
        assert client.request(prefix + quote(path, safe=""))[0] in (400, 404)
    (client.hub.cwd / "中文.md").write_text("# 标题\n\n**正文**")
    assert client.request(prefix + quote("中文.md"))[1]["text"].startswith("# 标题")
    (client.hub.cwd / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    assert client.request(prefix + "image.png")[1]["kind"] == "image"


def test_code_toolbar_preserves_wrap_focus_scroll_selection_and_original_copy(page):
    source = "```python\n" + "print('hello') " * 100 + "\n```\n\n```text\nsecond\n```"
    page.eval(f"log.replaceChildren(sayNode({json.dumps(source)})); window.source = {json.dumps(source)}")
    page.eval("window.copiedText = ''; Object.defineProperty(navigator, 'clipboard', "
              "{configurable:true, value:{writeText: async t => {window.copiedText=t}}})")
    page.eval("log.querySelector('[data-wrap]').click(); log.querySelector('[data-wrap]').focus(); "
              "renderMarkdown(log.firstChild, source + '\\nmore')")
    assert page.eval("log.querySelector('.code').classList.contains('wrap')")
    assert not page.eval("log.querySelectorAll('.code')[1].classList.contains('wrap')")
    assert page.eval("document.activeElement.hasAttribute('data-wrap')")
    page.eval("log.querySelector('[data-copy]').click()")
    page.wait_for("log.querySelector('[data-copy]').getAttribute('aria-label') === 'Copied'")
    assert page.eval("copiedText") == "print('hello') " * 100
    page.eval("renderMarkdown(log.firstChild, source + '\\nnewer')")
    assert page.eval("log.querySelector('[data-copy]').title") == "Copied"
    page.wait_for("log.querySelector('[data-copy]').title === 'Copy code'")
    page.eval("log.querySelector('[data-wrap]').click(); log.querySelector('pre').scrollLeft=150; "
              "renderMarkdown(log.firstChild, source+'\\nlast')")
    assert page.eval("log.querySelector('pre').scrollLeft") == 150
    page.eval("window.r = document.createRange(); r.selectNodeContents(log.querySelector('code')); "
              "getSelection().removeAllRanges(); getSelection().addRange(r); "
              "fillSay(log.firstChild, source+'\\nafter selection')")
    assert page.eval("getSelection().toString()") == "print('hello') " * 100
    page.eval("window.realImageBinder = bindReplyImages; window.imageBinds = 0; "
              "bindReplyImages = node => { imageBinds++; realImageBinder(node) }; "
              "getSelection().removeAllRanges()")
    page.wait_for("log.firstChild.textContent.includes('after selection')")
    assert page.eval("imageBinds") == 1
    page.eval("bindReplyImages = realImageBinder")
    page.eval("Object.defineProperty(navigator, 'clipboard', "
              "{value:{writeText:async () => {throw Error('denied')}}}); log.querySelector('[data-copy]').click()")
    page.wait_for("$('toasts').textContent.includes('Could not reach the clipboard')")


def test_work_summary_distinguishes_failed_from_stopped(page):
    timeline.draw(page, [
        {"type": "user", "n": 0, "at": 100, "text": "Run checks"},
        {"type": "tool", "name": "bash", "args": {"command": "false"}, "ok": False,
         "status": "exit 1", "output": "failed", "at": 101},
        {"type": "tool", "name": "bash", "args": {"command": "sleep 5"}, "ok": False,
         "status": "stopped", "output": "", "at": 102},
        {"type": "assistant", "text": "Stopped", "at": 103},
        {"type": "turn_end", "status": "done", "at": 104},
    ])
    assert "1 failed" in page.eval("log.querySelector('.turn > summary').textContent")
    assert "1 stopped" in page.eval("log.querySelector('.turn > summary').textContent")
    # a failed command is a step on the way, not an alarm: the count is quiet and waits for the end of the turn
    assert page.eval("(() => { const probe = document.body.appendChild(document.createElement('i'));"
                     " probe.style.color = 'var(--red)'; const red = getComputedStyle(probe).color; probe.remove();"
                     " return [...document.querySelectorAll('.turn > summary span')]"
                     ".every((s) => getComputedStyle(s).color !== red); })()")
    assert page.eval("getComputedStyle(log.querySelector('.cmds > summary')).display") == "none"
    page.eval("(() => { const t = log.querySelector('.turn'); t.classList.add('live'); foldRun([t], 0, true); })()")
    live = page.eval("log.querySelector('.turn > summary').textContent")
    assert live.startswith("Working") and "1 stopped" in live and "failed" not in live, live
    assert "failed" not in page.eval("log.querySelector('.cmds > summary').textContent")
    assert page.eval("Boolean(log.querySelector('.step.failed'))")           # the command itself is still marked
    assert page.eval("log.querySelectorAll('.step .cmd > svg').length") == 2
    page.eval("log.querySelector('.turn').open = false; foldLive()")
    assert not page.eval("log.querySelector('.turn').open")


def test_preview_tabs_markdown_source_html_and_stale_requests(client, chrome_page):
    page = chrome_page
    sid = client.request("/api/sessions", {})[1]["id"]
    (client.hub.cwd / "readme.md").write_text("# Hello\n\n[file](source.html)")
    (client.hub.cwd / "source.html").write_text('<script>window.pwned=true</script>')
    page.navigate(server.address(client.httpd, client.hub))
    page.eval(f"openSession({json.dumps(sid)})")
    page.eval(f"previewFile({json.dumps(sid)}, 'readme.md')")
    page.wait_for("document.querySelector('.preview-markdown h1')?.textContent === 'Hello'")
    page.eval("document.querySelector('[aria-label=\"Show Markdown source\"]').click()")
    assert "# Hello" in page.eval("document.querySelector('.file-preview:not([hidden]) .preview-source code').textContent")
    page.eval(f"previewFile({json.dumps(sid)}, 'source.html')")
    page.wait_for("document.querySelector('.file-preview:not([hidden]) .preview-source code')?.textContent.includes('<script>')")
    assert not page.eval("window.pwned || document.querySelector('.file-preview script')")
    assert page.eval("document.querySelectorAll('.file-tabs [role=tab]').length") == 2
    assert page.eval("document.querySelector('.preview-tools').textContent.includes('Open in app')") is False
    page.eval("document.querySelector('.file-tabs [role=tab]').click()")
    assert "# Hello" in page.eval("document.querySelector('.file-preview:not([hidden]) .preview-source code').textContent")
    # Closing or switching while an asynchronous read is in flight must not reopen an old file.
    page.eval("window.realApi = api; api = (path, body) => path.includes('file-preview') ? "
              "new Promise(resolve => window.finishPreview = resolve) : realApi(path, body)")
    page.eval(f"previewFile({json.dumps(sid)}, 'late.txt'); clearSession()")
    page.eval("finishPreview({kind:'text',name:'late.txt',path:'late.txt',text:'late',size:4,can_open:true})")
    page.wait_for("activeFile.loading === false")
    assert page.eval("view.drawer === null && $('drawer').hidden")
    page.eval("api = realApi")
    assert not page.exceptions


def test_attachment_reads_stay_with_drafts_and_block_send(page):
    page.eval("window.readA = null; attach([{name:'delayed.txt',type:'text/plain',size:4,"
              "text:() => new Promise(resolve => window.readA=resolve)}])")
    assert "Reading contents" in page.eval("$('thumbs').textContent")
    assert page.eval("$('send').disabled")
    page.eval("send()")
    assert page.eval("view.session") is None
    page.eval("keepDraft(); view.session='other'; bringDraft(); window.otherFiles = view.files; readA('text')")
    page.wait_for("attachmentReads.length === 0")
    assert page.eval("view.files.length") == 0
    page.eval("keepDraft(); view.session=null; bringDraft()")
    assert page.eval("view.files[0].text") == "text"
    assert not page.eval("$('send').disabled")
    assert "Contents" in page.eval("$('thumbs').textContent")
    page.eval("$('thumbs').querySelector('button').click(); "
              "attach([{name:'cancel.txt',type:'text/plain',size:1,"
              "text:() => new Promise(resolve => window.readB=resolve)}]); "
              "$('thumbs').querySelector('button').click(); readB('x')")
    assert page.eval("view.files.length") == 0
    page.eval("attach([{name:'bad.txt',type:'text/plain',size:1,text:async () => {throw Error('Unreadable')}}])")
    page.wait_for("$('thumbs').textContent.includes('Unreadable')")
    assert not page.eval("$('send').disabled")


def test_slow_attachment_survives_switch_away_and_back_before_completion(page):
    page.eval("attach([{name:'slow.txt',type:'text/plain',size:2,"
              "text:() => new Promise(resolve => window.readSlow=resolve)}]); "
              "keepDraft(); view.session='elsewhere'; bringDraft(); keepDraft(); view.session=null; bringDraft(); "
              "readSlow('ok')")
    page.wait_for("view.files[0]?.text === 'ok'")
    assert not page.eval("$('send').disabled")


def test_palette_keyboard_groups_search_race_and_no_model_command(page):
    page.eval("view.overview.projects = [{name:'Garden',path:'/garden',sessions:[{id:'one',title:'Plant trees'}]}]; "
              "window.realApi=api; window.queries=[]; api=(url,body) => url.startsWith('/api/search') "
              "? new Promise(resolve=>queries.push({url,resolve})) : realApi(url,body); commandPalette()")
    page.wait_for("document.activeElement.classList.contains('palette-search')")
    assert page.eval("[...document.querySelectorAll('.palette .model-heading')].map(n=>n.textContent)") \
        == ["Sessions", "Projects", "Actions"]
    page.eval("document.activeElement.value='first'; document.activeElement.dispatchEvent(new Event('input'))")
    page.wait_for("queries.length===1")
    page.eval("document.activeElement.value='second'; document.activeElement.dispatchEvent(new Event('input'))")
    page.wait_for("queries.length===2")
    page.eval("queries[1].resolve({hits:[{id:'two',title:'Second result'}],projects:[]}); "
              "queries[0].resolve({hits:[{id:'one',title:'Stale result'}],projects:[]})")
    page.wait_for("document.querySelector('.palette-results').textContent.includes('Second result')")
    assert not page.eval("document.querySelector('.palette-results').textContent.includes('Stale result')")
    e2e._press(page, "Escape", 27)
    assert not page.eval("dialog.open")
    page.eval("api=realApi; commandPalette()")
    page.wait_for("document.activeElement.classList.contains('palette-search')")
    page.eval("document.activeElement.value='/new'; document.activeElement.dispatchEvent(new Event('input'))")
    e2e._press(page, "Enter", 13)
    assert not page.eval("dialog.open")
    assert page.eval("view.session") is None  # /new uses the existing UI action; nothing is sent to a model


def test_model_recent_and_favorites_keep_effort_and_custom_names(page):
    page.eval("view.models=['alpha','beta','gamma']; prefetchModels=async()=>{}; chooseModel('beta')")
    page.eval("pickModelAndEffort()")
    assert page.eval("document.querySelector('.model-heading').textContent") == "Recent"
    # the name as the chip says it, the service's own spelling in the row's tooltip
    assert page.eval("document.querySelector('.model-list button .name').textContent") == "Beta"
    assert page.eval("document.querySelector('.model-list button').title") == "beta"
    page.eval("document.querySelector('.model-list .star').click()")          # the row's star, not the row
    assert page.eval("recall('freehand.favoriteModels',[])") == ["beta"] and page.eval("view.models") is not None
    assert page.eval("document.querySelector('.model-heading').textContent") == "Favorites"
    assert page.eval("document.querySelector('.model-list .star').classList.contains('on')")
    assert page.eval("document.querySelector('.pop.models')") is not None       # still open: nothing was picked
    # from the keyboard: Mod-D stars the highlighted model and unstars it again
    page.eval("document.querySelector('.models input').dispatchEvent(new KeyboardEvent('keydown', "
              "{key: 'd', metaKey: true, ctrlKey: true, bubbles: true}))")
    assert page.eval("recall('freehand.favoriteModels',[])") == []
    assert page.eval("document.querySelector('.efforts .seg button') !== null")
    page.eval("closeMenus(); pickModelAndEffort(); document.querySelector('.models input').value='custom'; "
              "document.querySelector('.models input').dispatchEvent(new Event('input'))")
    assert page.eval("document.querySelector('.model-list button').textContent") == "Use “custom”"


def diff_fixture():
    patch = ""
    for name in ("one.py", "two.py", "三.txt"):
        patch += f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n@@ -1,40 +1,40 @@\n"
        patch += "-old text\n+new text\n" + " context line\n" * 40
    return {"files": [{"path": name, "status": "M", "added": 1, "deleted": 1}
                      for name in ("one.py", "two.py", "三.txt")],
            "patch": patch, "label": "Improve the interface"}


def test_diff_split_wrap_folds_current_file_and_live_refresh_position(page):
    data = diff_fixture()
    page.eval(f"window.changeData={json.dumps(data)}; window.realApi=api; "
              "api=async()=>changeData; view.session='fixture'; showChanges()")
    assert page.eval("document.querySelectorAll('.d-file').length") == 3
    page.eval("document.querySelector('.d-file').open=false; "
              "document.querySelector('[aria-label=\"Side-by-side diff\"]').click(); "
              "document.querySelector('[aria-label=\"Wrap diff lines\"]').click()")
    assert page.eval("document.querySelector('.diff').classList.contains('wrap')")
    assert page.eval("document.querySelector('.d-pair .d-del') !== null")
    assert not page.eval("document.querySelector('.d-file').open")
    page.eval("document.querySelectorAll('.d-list button')[1].click(); window.beforeScroll=$('drawer-body').scrollTop")
    page.wait_for("document.querySelector('.d-list button[aria-current]').dataset.path === 'two.py'")
    page.eval("showChanges(null,null,true)")
    assert abs(page.eval("$('drawer-body').scrollTop - beforeScroll")) < 2
    assert not page.eval("document.querySelector('.d-file').open")
    # taking it all back is beside what it would take back, not among the ways to look at it
    assert page.eval("document.querySelector('#drawer-body .d-summary .undo-these').textContent") == "Undo these"
    assert not page.eval("document.querySelector('#drawer-tools').textContent.includes('Undo these')")
    page.eval("api=realApi; view.session=null")


def test_reading_position_resize_latest_and_mobile_layout(page):
    timeline.draw(page, timeline.history(12))
    page.eval("view.session='fixture'; log.scrollTop=650; view.stuck=false")
    page.wait_for("log.scrollTop > 600")
    page.eval("window.anchor=readingPosition(); openDrawer('test','Details',[],[el('p','','Read only')])")
    assert abs(page.eval("anchor.range.getBoundingClientRect().top - anchor.top")) < 3
    page.eval("show({type:'text',delta:'New content below the fold'}); scheduleRender()")
    page.wait_for("!view.pendingRender")
    assert "New content" in page.eval("$('latest').textContent")
    page.eval("closeDrawer(); window.anchor=readingPosition(); "
              "document.querySelector('.resize-side').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight'}))")
    assert page.eval("recall('freehand.sideWidth',0)") == 284
    assert abs(page.eval("anchor.range.getBoundingClientRect().top - anchor.top")) < 3
    page.eval("toBottom()")
    assert not page.eval("view.unseenContent")
    for width in (390, 740, 1280, 1700):
        page.set_viewport(width, 800)
        page.eval("openDrawer('test','Details',[],[el('p','','Read only')])")
        assert page.eval("document.documentElement.scrollWidth <= innerWidth")
        assert page.eval("$('drawer').getBoundingClientRect().width <= innerWidth")
    page.eval("view.session=null")


def test_interface_visual_fixtures(page):
    # Optional artifacts are test fixtures only; no real chat, account information or model requests.
    directory = os.environ.get("FREEHAND_UI_SCREENSHOTS")
    if not directory:
        return
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    page.set_viewport(1440, 1000)
    timeline.draw(page, [
        {"type": "user", "n": 0, "at": 1732500000, "text": "整理这些改动，并给我看看相关文件。"},
        {"type": "tool", "name": "bash", "args": {"command": "python -m pytest -q"}, "ok": False,
         "status": "exit 1", "output": "1 failed, 12 passed", "at": 1732500001},
        {"type": "assistant", "at": 1732500005, "text": "## 界面改进\n\n已更新 [说明文档](README.md)、"
         "[hello.txt](hello.txt) 和 [配置](config.json)。\n\n```python\ndef preview(path):\n    return read_only(path)\n```"
         "\n\n文件默认仍由系统打开；预览保持只读。"},
        {"type": "turn_end", "at": 1732500006, "status": "done"},
    ])
    page.eval(f"view.session='fixture'; diffData={{data:{json.dumps(diff_fixture())},key:'fixture'}}; "
              "drawChanges(false)")
    for theme in ("light", "dark"):
        page.eval(f"applyTheme('{theme}')")
        image = page.call("Page.captureScreenshot", {"format": "png"})
        (folder / f"freehand-ui-{theme}.png").write_bytes(base64.b64decode(image["data"]))
    page.eval("applyTheme('light'); fileTabs.length=0; "
              "activeFile={sid:'fixture',path:'docs/README.md',loading:false,scroll:0,"
              "data:{kind:'text',name:'README.md',size:128,text:'# Read-only preview\\n\\n**Markdown** and code.\\n'},"
              "info:{name:'README.md',path:'/workspace/docs/README.md',can_open:true}}; "
              "fileTabs.push({sid:'fixture',path:'app.py'},activeFile); drawFilePreview()")
    image = page.call("Page.captureScreenshot", {"format": "png"})
    (folder / "freehand-ui-preview.png").write_bytes(base64.b64decode(image["data"]))
    page.eval("closeDrawer(); commandPalette()")
    page.wait_for("document.activeElement.classList.contains('palette-search')")
    image = page.call("Page.captureScreenshot", {"format": "png"})
    (folder / "freehand-ui-switcher.png").write_bytes(base64.b64decode(image["data"]))
    page.eval("dialogResolve(null)")
    page.set_viewport(390, 844)
    page.eval("closeDrawer(); applyTheme('light')")
    image = page.call("Page.captureScreenshot", {"format": "png"})
    (folder / "freehand-ui-mobile.png").write_bytes(base64.b64decode(image["data"]))
    page.eval("view.session=null")


def test_pointer_panel_resize_persists_and_keyboard_reset(page):
    page.set_viewport(1700, 900)
    page.eval("openDrawer('test','Details',[],[el('p','','Read only')])")
    x, y = page.eval("(() => {const r=document.querySelector('.resize-drawer').getBoundingClientRect(); "
                     "return [r.left+r.width/2,r.top+120]})()")
    original = page.eval("$('drawer').getBoundingClientRect().width")
    page.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
    page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x - 70, "y": y, "button": "left", "buttons": 1})
    page.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x - 70, "y": y,
                                          "button": "left", "clickCount": 1})
    assert abs(page.eval("recall('freehand.drawerWidth',0)") - original - 70) < 2
    page.wait_for("!document.body.classList.contains('resizing')")
    page.eval("document.querySelector('.resize-drawer').dispatchEvent(new KeyboardEvent('keydown',{key:'Home'}))")
    assert page.eval("$('drawer').getBoundingClientRect().width") == 340
    page.eval("document.querySelector('.resize-drawer').dispatchEvent(new MouseEvent('dblclick'))")
    assert page.eval("recall('freehand.drawerWidth',null)") is None


def test_file_link_style_does_not_style_type_icons_as_code_or_reserve_menu_space(page):
    page.eval("log.replaceChildren(sayNode('[code](app.py) and [txt](hello.txt)'))")
    assert page.eval("log.querySelectorAll('.code').length") == 0
    assert page.eval("getComputedStyle(log.querySelector('.file-more')).position") == "absolute"
    assert page.eval("getComputedStyle(log.querySelector('.file-more')).pointerEvents") == "none"
    assert page.eval("getComputedStyle(log.querySelector('.file-open')).textDecorationColor") == "rgba(0, 0, 0, 0)"
    page.eval("log.querySelector('.file-more').focus()")
    assert page.eval("getComputedStyle(log.querySelector('.file-more')).pointerEvents") == "auto"
    page.call("Emulation.setTouchEmulationEnabled", {"enabled": True})
    page.wait_for("matchMedia('(pointer:coarse)').matches")
    assert page.eval("getComputedStyle(log.querySelector('.file-more')).position") == "static"


def test_restored_images_wait_and_belong_to_original_draft(page):
    page.eval("view.session='original'; window.realFetch=fetch; "
              "fetch=()=>new Promise(resolve=>window.finishImage=resolve); "
              "window.restoreImages=attachStored(['0000.png']); void 0")
    assert page.eval("$('send').disabled")
    page.eval("keepDraft(); view.session='other'; bringDraft(); "
              "finishImage(new Response(new Blob(['image'],{type:'image/png'})))")
    page.eval("restoreImages")
    assert page.eval("view.images.length") == 0
    page.eval("view.session='original'; bringDraft()")
    assert page.eval("view.images.length") == 1
    assert not page.eval("$('send').disabled")
    page.eval("fetch=realFetch; view.session=null")


def test_switcher_does_not_offer_no_project_as_a_project(page):
    page.eval("view.overview.projects=[{name:'Atlas',path:'/atlas',sessions:[]}]; "
              "view.overview.no_project.sessions=[{id:'loose',title:'Independent conversation'}]; commandPalette()")
    names = page.eval("[...document.querySelectorAll('.palette-option .name')].map(n => n.textContent)")
    assert names[:2] == ["Independent conversation", "Atlas"]
    assert "New conversation" in names
    assert not page.eval("[...document.querySelectorAll('.palette-option .name')]"
                         ".some(n => n.textContent === 'No project')")
    page.wait_for("document.activeElement.matches('.palette-search')")
    page.eval("document.activeElement.value='New conversation'; "
              "document.activeElement.dispatchEvent(new Event('input'))")
    e2e._press(page, "Enter", 13)
    page.wait_for("!dialog.open && view.cwd === null && view.session === null")
    assert page.eval("$('conversations').hidden")         # no heading over an empty list
    assert page.eval("document.querySelector('#projects .none').textContent") == "No projects yet"


def test_new_conversation_closes_the_mobile_sidebar_and_preserves_project_draft(page):
    page.set_viewport(390, 844)
    folder = page.eval("view.cwd")
    page.eval("setInput('draft in project'); $('menu').click()")
    assert page.eval("$('app').classList.contains('nav')")
    page.eval("$('new-conversation').click()")
    page.wait_for("view.cwd === null && !view.session && !$('app').classList.contains('nav')")
    assert page.eval("$('menu').getAttribute('aria-expanded')") == "false"
    assert page.eval("$('input').value") == ""
    assert page.eval("document.documentElement.scrollWidth <= innerWidth")
    page.eval(f"void openFolder({json.dumps(folder)})")
    page.wait_for("$('input').value === 'draft in project'")


@pytest.mark.parametrize("motion", ["reduce", "no-preference"])
def test_streamed_text_blocks_share_markdown_fences(page, motion):
    page.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": motion}]})
    parts = ["## 提醒机制\n\n```js\n", "notify();\n", "```\n\n## 终端界面\n\n- bell\n- off"]
    source = "".join(parts)
    page.eval("log.replaceChildren(); view.replaying = true; "
              "show({type: 'user', n: 0, text: '解释提醒机制', at: 100}); view.replaying = false")
    for part in parts:
        page.eval(f"show({{type: 'text', delta: {json.dumps(part)}}}); show({{type: 'block_end'}})")
    page.eval("show({type:'turn_end', status:'done'}); view.replaying = false")
    page.wait_for("view.paced.size === 0 && log.querySelectorAll('.say.final h2').length === 2")
    assert page.eval("log.querySelectorAll('.say.final').length") == 1
    assert page.eval("log.querySelectorAll('.say.final h2').length") == 2
    assert page.eval("log.querySelectorAll('.say.final .code').length") == 1
    assert page.eval("log.querySelector('.say.final pre code').textContent") == "notify();"
    assert page.eval("log.querySelectorAll('.say.final li').length") == 2
    assert page.eval("log.querySelector('.say.final').dataset.raw") == source


def test_welcome_tagline_is_valid_svg():
    from xml.etree import ElementTree

    root = ElementTree.parse(server.WEB / "welcome-tagline.svg").getroot()
    assert root.tag == "{http://www.w3.org/2000/svg}svg"
    assert root.get("viewBox")
