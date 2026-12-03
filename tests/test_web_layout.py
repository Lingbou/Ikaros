"""The simplified navigation keeps project tools reachable, including in narrow windows; no model APIs."""
from __future__ import annotations

import json

import test_web_e2e as e2e
import test_workbench as wb
from test_web_workbench import start

chrome_page = e2e.chrome_page
client = wb.client


def menu_item(page, label):
    page.eval("[...document.querySelectorAll('.pop button')].find(b => "
              "(b.querySelector('.menu-label') || b).textContent === "
              + json.dumps(label) + ").click()")


def workspace_menu(page):
    page.eval("document.querySelector('.workspace-menu').click()")
    page.wait_for("Boolean(document.querySelector('.pop [role=menuitem]'))")


def pointer(page, x, y, kind):
    page.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})


def click_at(page, x, y):
    pointer(page, x, y, "mousePressed")
    pointer(page, x, y, "mouseReleased")


def click_control(page, selector):
    x, y = page.eval("(() => {const r = document.querySelector(" + json.dumps(selector)
                     + ").getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]})()")
    click_at(page, x, y)


def press_enter(page):
    page.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter",
                                         "windowsVirtualKeyCode": 13, "text": "\r"})
    page.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter",
                                         "windowsVirtualKeyCode": 13})


def assert_three_header_icons(page):
    assert page.eval("(() => {const buttons = [...document.querySelectorAll('.head-tools button')]; "
                     "const boxes = buttons.map(b => b.getBoundingClientRect()); "
                     "return buttons.length === 3 && buttons.every(b => b.checkVisibility() && !b.textContent) "
                     "&& boxes.every(b => b.width === 30 && b.height === 30 && b.top === boxes[0].top) "
                     "&& boxes[1].left - boxes[0].right === boxes[2].left - boxes[1].right "
                     "&& boxes[2].right <= innerWidth && $('title').getBoundingClientRect().right <= boxes[0].left})()")


def test_menu_triggers_toggle_with_real_pointer_and_keyboard_events(client, chrome_page):
    sid = wb.create(client)
    start(chrome_page, client, sid)
    for selector in ["#more", ".workspace-menu", "#model"]:
        for _ in range(2):
            click_control(chrome_page, selector)
            chrome_page.wait_for("Boolean(document.querySelector('.pop'))")
            click_control(chrome_page, selector)
            assert chrome_page.eval("!document.querySelector('.pop')")
            assert chrome_page.eval(f"document.querySelector({json.dumps(selector)}).getAttribute('aria-expanded')") \
                == "false"
        press_enter(chrome_page)
        chrome_page.wait_for("Boolean(document.querySelector('.pop'))")
        chrome_page.eval(f"document.querySelector({json.dumps(selector)}).focus()")
        press_enter(chrome_page)
        assert chrome_page.eval("!document.querySelector('.pop')")
    click_control(chrome_page, "#more")
    assert chrome_page.eval("[...document.querySelectorAll('.pop button')].map(b => b.textContent)") == [
        "Rename", "Pin to the top", "Archive", "More actions…", "Delete"]
    menu_item(chrome_page, "More actions…")
    assert {"Undo those changes", "Go back to an earlier message", "Look inside the model's context",
            "Copy the last reply", "Copy working directory", "Export as Markdown", "Export as a web page"} <= set(
        chrome_page.eval("[...document.querySelectorAll('.pop button')].map(b => b.textContent)"))
    click_control(chrome_page, "#more")
    assert chrome_page.eval("!document.querySelector('.pop')")
    workspace_menu(chrome_page)
    click_control(chrome_page, "#input")
    assert chrome_page.eval("!document.querySelector('.pop')")
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_menu_focus_is_quiet_for_pointer_and_visible_for_keyboard(client, chrome_page):
    sid = wb.create(client)
    start(chrome_page, client, sid)

    def focus_style():
        return chrome_page.eval("(() => { const s = getComputedStyle(document.activeElement); "
                                "return {outline: s.outlineStyle, color: s.outlineColor, "
                                "background: s.backgroundColor, border: s.borderTopColor} })()")

    for theme, neutral in [("light", "rgb(113, 113, 122)"), ("dark", "rgb(155, 155, 164)")]:
        chrome_page.eval(f"applyTheme({json.dumps(theme)})")
        click_control(chrome_page, "#input")
        chrome_page.call("Input.insertText", {"text": "draft"})
        for selector in ["#more", ".workspace-menu"]:
            click_control(chrome_page, selector)
            chrome_page.wait_for("document.activeElement.matches('.pop')")
            assert focus_style()["outline"] == "none"
            e2e._press(chrome_page, "ArrowDown", 40)
            assert chrome_page.eval("document.activeElement.matches('.pop [role=menuitem]:focus-visible')")
            assert focus_style()["outline"] == "none"
            assert focus_style()["background"] != "rgba(0, 0, 0, 0)"
            e2e._press(chrome_page, "Escape", 27)
            assert chrome_page.eval(f"document.activeElement === document.querySelector({json.dumps(selector)})")
            assert focus_style()["outline"] == "solid"
            assert focus_style()["color"] == neutral
            press_enter(chrome_page)
            chrome_page.wait_for("document.activeElement.matches('.pop')")
            assert focus_style()["outline"] == "none"
            click_control(chrome_page, selector)
            assert chrome_page.eval("!document.querySelector('.pop')")
            assert focus_style()["outline"] == "none"
        click_control(chrome_page, "#model")
        chrome_page.wait_for("document.activeElement.matches('.pop.models input')")
        assert focus_style()["outline"] == "none"
        assert focus_style()["border"] == neutral
        click_control(chrome_page, "#model")
        assert chrome_page.eval("!document.querySelector('.pop')")
        assert focus_style()["outline"] == "none"
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_panel_opens_immediately_and_ignores_closed_or_outdated_requests(client, chrome_page):
    sid = wb.create(client)
    start(chrome_page, client, sid)
    chrome_page.eval("window.changesFetch = fetch; window.changesReplies = []; "
                     "window.fetch = (url, opts) => String(url).includes('/changes') "
                     "? new Promise(resolve => changesReplies.push(resolve)) : changesFetch(url, opts); "
                     "keep('freehand.panelTab', 'changes')")
    click_control(chrome_page, ".panel-toggle")
    assert chrome_page.eval("!$('drawer').hidden && $('drawer-body').textContent === 'Loading changes…'")
    assert chrome_page.eval("document.querySelector('.panel-toggle').getAttribute('aria-pressed')") == "true"
    click_control(chrome_page, ".panel-toggle")
    chrome_page.eval("changesReplies.splice(0).forEach(done => done(new Response(JSON.stringify({files:[]}))))")
    assert chrome_page.eval("$('drawer').hidden")
    click_control(chrome_page, ".panel-toggle")
    chrome_page.eval("freehandPanels.openPanel('files')")
    chrome_page.eval("changesReplies.splice(0).forEach(done => done(new Response(JSON.stringify({files:[]}))))")
    assert chrome_page.eval("Boolean(document.querySelector('.workbench[data-section=files]'))")
    chrome_page.eval("closeDrawer(); keep('freehand.panelTab', 'changes')")
    click_control(chrome_page, ".panel-toggle")
    chrome_page.eval("changesReplies.splice(0).forEach(done => done(new Response("
                     "JSON.stringify({error:'Changes unavailable'}), {status:503})))")
    chrome_page.wait_for("$('drawer-body').textContent.includes('Changes unavailable')")
    click_control(chrome_page, "#drawer-body button")
    chrome_page.eval("changesReplies.splice(0).forEach(done => done(new Response(JSON.stringify({files:[]}))))")
    chrome_page.wait_for("$('drawer-body').textContent.includes('No file has changed')")
    chrome_page.eval("window.fetch = changesFetch; closeDrawer(); keep('freehand.panelTab', 'old-panel')")
    click_control(chrome_page, ".panel-toggle")
    assert chrome_page.eval("Boolean(document.querySelector('.workbench[data-section=files]'))")
    chrome_page.eval("clearSession(); view.cwd = null; keep('freehand.panelTab', 'changes'); "
                     "dispatchEvent(new Event('freehand-state'))")
    click_control(chrome_page, ".panel-toggle")
    assert chrome_page.eval("!$('drawer').hidden && Boolean(document.querySelector('.workbench[data-section=files]'))")
    assert chrome_page.eval("$('drawer-body').textContent.includes('Start a conversation')")
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_settings_dismisses_only_a_complete_backdrop_click(client, chrome_page):
    sid = wb.create(client)
    start(chrome_page, client, sid)
    chrome_page.set_viewport(1440, 900)
    chrome_page.eval("window.settingsFinished = false; "
                     "void openSettings('appearance').then(() => { settingsFinished = true })")
    chrome_page.wait_for("Boolean(document.querySelector('dialog.settings .card select'))")
    x, y = chrome_page.eval("(() => {const r = dialog.getBoundingClientRect(); return [r.left + 5, r.top + 5]})()")
    click_at(chrome_page, x, y)
    assert chrome_page.eval("dialog.open")
    pointer(chrome_page, x, y, "mousePressed")
    chrome_page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 4, "y": 4, "buttons": 1})
    pointer(chrome_page, 4, 4, "mouseReleased")
    assert chrome_page.eval("dialog.open")
    chrome_page.eval("void confirmDialog('Test confirmation', 'Keep settings open underneath', 'Continue')")
    chrome_page.wait_for("Boolean(document.querySelector('dialog.stacked[open]'))")
    click_at(chrome_page, 4, 4)
    assert chrome_page.eval("dialog.open && !document.querySelector('dialog.stacked')")
    click_at(chrome_page, 4, 4)
    chrome_page.wait_for("!dialog.open && settingsFinished")
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_header_has_three_aligned_icons_with_and_without_a_project(client, chrome_page):
    project = wb.create(client)
    conversation = wb.create(client, True)
    start(chrome_page, client, project)
    for sid in [project, conversation]:
        chrome_page.eval(f"openSession({json.dumps(sid)})")
        chrome_page.eval("setChanges({files:[{path:'example.txt'}], label:'Current turn'})")
        for width, height in [(1440, 900), (800, 700), (390, 700), (320, 620)]:
            chrome_page.set_viewport(width, height)
            assert_three_header_icons(chrome_page)
        workspace_menu(chrome_page)
        assert chrome_page.eval("document.querySelector('.overview-changes .overview-hint').textContent") == "1 file"
        menu_item(chrome_page, "Terminal")
        chrome_page.wait_for("!document.querySelector('.termdock').hidden")
        workspace_menu(chrome_page)
        menu_item(chrome_page, "Hide terminal")
        assert chrome_page.eval("document.querySelector('.termdock').hidden")
        chrome_page.set_viewport(1440, 900)
        chrome_page.eval("document.querySelector('.panel-toggle').click()")
        chrome_page.wait_for("!$('drawer').hidden")
        assert_three_header_icons(chrome_page)
        assert chrome_page.eval("document.querySelector('.panel-toggle').getAttribute('aria-pressed')") == "true"
        chrome_page.eval("document.querySelector('.panel-toggle').click(); clearSession()")
        assert_three_header_icons(chrome_page)
        assert chrome_page.eval("$('more').disabled && view.changes === null")
        if sid == project:
            chrome_page.eval("keep('freehand.panelTab', 'changes'); document.querySelector('.panel-toggle').click()")
            chrome_page.wait_for("Boolean(document.querySelector('.workbench[data-section=files]'))")
            chrome_page.eval("closeDrawer()")
    assert not chrome_page.exceptions


def test_sidebar_section_titles_and_add_buttons_share_alignment(client, chrome_page):
    sid = wb.create(client)
    start(chrome_page, client, sid)
    chrome_page.set_viewport(1440, 900)
    chrome_page.eval("$('input').focus()")
    assert chrome_page.eval("$('conversations').hidden")              # no heading over an empty list
    chrome_page.eval("const now = Date.now() / 1000; view.overview.no_project = {...view.overview.no_project, "
                     "sessions: [{id: 'loose', title: 'A loose one', updated: now, asked: now}], count: 1}; "
                     "drawSessions()")
    assert not chrome_page.eval("$('conversations').hidden")
    for language in ["en", "zh"]:
        chrome_page.eval(f"freehandLanguage({json.dumps(language)})")
        assert chrome_page.eval("(() => {const titles = [...document.querySelectorAll("
                                "'section:not([hidden]) > .side-head h2')]"
                                ".map(e => e.getBoundingClientRect()); "
                                "const add = [$('new-conversation'), $('add-project')]; "
                                "const boxes = add.map(e => e.getBoundingClientRect()); "
                                "return titles[0].left === titles[1].left && boxes[0].right === boxes[1].right "
                                "&& boxes.every((b,i) => Math.abs(b.top + b.height/2 "
                                "- titles[i].top - titles[i].height/2) < 1) "
                                "&& add.every(e => e.checkVisibility({checkOpacity:true}))})()")
    x, y = chrome_page.eval("(() => {const r = $('conversations-heading').getBoundingClientRect(); "
                            "return [r.x + r.width / 2, r.y + r.height / 2]})()")
    chrome_page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    assert chrome_page.eval("document.querySelectorAll('#conversations .side-head button').length") == 1
    assert chrome_page.eval("!$('search') && !$('conversations-menu')")
    chrome_page.eval("$('new-conversation').click()")
    chrome_page.wait_for("view.session === null && view.cwd === null")
    assert not chrome_page.exceptions


def test_sidebar_search_and_inbox_are_reachable_without_project_tabs(client, chrome_page):
    sid = wb.create(client, True)
    start(chrome_page, client, sid)
    chrome_page.eval("$('quick').click()")
    chrome_page.wait_for("Boolean(document.querySelector('.palette-search'))")
    e2e._press(chrome_page, "Escape", 27)
    chrome_page.eval("$('inbox').click()")
    chrome_page.wait_for("Boolean(document.querySelector('.workbench[data-section=tasks]'))")
    assert chrome_page.eval("$('inbox').getAttribute('aria-current')") == "page"
    assert chrome_page.eval("document.querySelector('.drawer-tabs').hidden")
    chrome_page.eval("closeDrawer(); $('quick').click()")
    chrome_page.eval("[...document.querySelectorAll('.palette-option')].find(b => "
                     "b.querySelector('.name').textContent === 'Filter sessions').click()")
    assert chrome_page.eval("document.activeElement.id") == "find"
    assert chrome_page.eval("$('inbox').hasAttribute('aria-current')") is False
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_workspace_menu_retains_git_editor_scripts_and_panels(client, chrome_page):
    sid = wb.create(client)
    cwd = client.hub.cwd
    wb.git(cwd, "init", "-b", "main")
    (cwd / "notes.md").write_text("First draft\n")
    wb.git(cwd, "add", ".")
    wb.git(cwd, "commit", "-m", "Initial")
    (cwd / "notes.md").write_text("Updated draft\n")
    start(chrome_page, client, sid)
    chrome_page.eval("freehandPanels.refresh({pr:false})")
    workspace_menu(chrome_page)
    labels = chrome_page.eval("[...document.querySelectorAll('.pop button')]"
                              ".map(b => (b.querySelector('.menu-label') || b).textContent)")
    # one flat list, no "More tools…"; the web preview is a tab of the side panel, not repeated here
    assert labels == ["Files", "Changes", "Terminal", "Open in VS Code", "Commit", "Git actions…", "Project scripts…"]
    mark = ".overview-editor svg.fi-vscode"
    assert chrome_page.eval(f"getComputedStyle(document.querySelector('{mark}')).color") in (
        "rgb(26, 133, 212)", "rgb(105, 177, 255)")                      # VS Code's blue, light or dark theme
    menu_item(chrome_page, "Git actions…")
    assert "Commit all changes…" in chrome_page.eval("document.querySelector('.pop').textContent")
    menu_item(chrome_page, "Open the Git panel")
    chrome_page.wait_for("Boolean(document.querySelector('.git-files'))")
    assert chrome_page.eval("document.querySelector('.git-selection').hidden")
    chrome_page.eval("document.querySelector('.git-options').click()")
    assert {"Fetch", "Pull", "Push", "Stash (including untracked)", "Pop stash"} <= set(chrome_page.eval(
        "[...document.querySelectorAll('.pop button')].map(b => b.textContent)"))
    e2e._press(chrome_page, "Escape", 27)
    chrome_page.eval("document.querySelector('.git-files input[type=checkbox]').click()")
    assert chrome_page.eval("document.querySelector('.git-selection').checkVisibility()")
    chrome_page.eval("document.querySelector('.git-selection button').click()")
    chrome_page.wait_for("[...document.querySelectorAll('.git-files button')].some(b => b.textContent === 'Staged')")
    assert wb.git(cwd, "diff", "--cached", "--name-only").strip() == "notes.md"
    workspace_menu(chrome_page)
    menu_item(chrome_page, "Files")
    chrome_page.wait_for("Boolean(document.querySelector('.workbench[data-section=files]'))")
    chrome_page.eval("closeDrawer(); window.openedEditor = null; "
                     "freehandWorkbench.editor = async path => {openedEditor = path}")
    workspace_menu(chrome_page)
    menu_item(chrome_page, "Open in VS Code")
    assert chrome_page.eval("openedEditor") == "."
    chrome_page.eval("localStorage.setItem('freehand.editor', JSON.stringify('cursor'))")
    workspace_menu(chrome_page)
    assert not chrome_page.eval("document.querySelector('.overview-editor svg.fi-vscode')")
    menu_item(chrome_page, "Open in Cursor")
    assert chrome_page.eval("openedEditor") == "."
    workspace_menu(chrome_page)
    menu_item(chrome_page, "Project scripts…")
    menu_item(chrome_page, "Add script…")
    chrome_page.wait_for("Boolean(document.querySelector('dialog.scripts .script-row'))")
    chrome_page.eval("(() => {const inputs = document.querySelectorAll('.script-row input'); "
                     "inputs[0].value='Quick check'; inputs[1].value='printf layout-script-ok'; "
                     "inputs[0].dispatchEvent(new Event('input')); inputs[1].dispatchEvent(new Event('input')); "
                     "document.querySelector('dialog.scripts .primary').click()})()")
    chrome_page.wait_for("!dialog.open && $('toasts').textContent.includes('Scripts saved')")
    chrome_page.eval("freehandPanels.refresh({pr:false})")
    workspace_menu(chrome_page)
    menu_item(chrome_page, "Project scripts…")
    menu_item(chrome_page, "Quick check")
    chrome_page.wait_for("document.querySelector('.terminal-screen').textContent.includes('layout-script-ok')")
    chrome_page.eval("freehandPanels.terminal.hide()")
    # The same overview stays usable in narrow windows.
    chrome_page.set_viewport(390, 844)
    workspace_menu(chrome_page)
    assert "Git actions…" in chrome_page.eval("document.querySelector('.pop').textContent")
    assert "Commit" in chrome_page.eval("document.querySelector('.pop').textContent")
    e2e._press(chrome_page, "Escape", 27)
    assert chrome_page.eval("document.activeElement.matches('.workspace-menu')")
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_start_page_keeps_project_and_composer_together_without_suggestions(client, chrome_page):
    sid = wb.create(client)
    start(chrome_page, client, sid)
    chrome_page.set_viewport(1440, 960)
    chrome_page.eval("clearSession(); view.overview.ready = true; log.replaceChildren(welcome())")
    assert chrome_page.eval("document.querySelector('.welcome .ideas')") is None
    assert chrome_page.eval("document.querySelector('.welcome .where').firstElementChild.outerHTML").count("<svg") == 1
    assert chrome_page.eval("input.value") == ""
    assert chrome_page.eval("view.session") is None
    assert chrome_page.eval("(() => {const w = document.querySelector('.welcome').getBoundingClientRect(); "
                            "const c = $('composer').getBoundingClientRect(); "
                            "return c.top >= w.bottom && c.top - w.bottom < 65 && c.bottom < innerHeight - 100})()")
    for width, height in [(1100, 800), (800, 700), (390, 700), (320, 620)]:
        chrome_page.set_viewport(width, height)
        assert chrome_page.eval("document.documentElement.scrollWidth <= innerWidth")
        assert chrome_page.eval("$('composer').getBoundingClientRect().bottom <= innerHeight")
        assert chrome_page.eval("$('title').getBoundingClientRect().right <= "
                                "document.querySelector('.head-tools').getBoundingClientRect().left")
        assert chrome_page.eval("$('send').getBoundingClientRect().right <= innerWidth")
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_long_workspace_menu_and_script_editor_fit_small_windows(client, chrome_page):
    sid = wb.create(client)
    items = [{"name": f"Project check {i}", "command": "true", "setup": False} for i in range(30)]
    assert client.request("/api/workbench/scripts", {"session": sid, "items": items})[0] == 200
    start(chrome_page, client, sid)
    chrome_page.eval("freehandPanels.refresh({pr:false})")
    chrome_page.set_viewport(390, 600)
    workspace_menu(chrome_page)
    menu_item(chrome_page, "Project scripts…")
    assert chrome_page.eval("(() => {const m = document.querySelector('.pop'); "
                            "return m.scrollHeight > m.clientHeight && m.getBoundingClientRect().bottom <= innerHeight"
                            " && m.getBoundingClientRect().right <= innerWidth})()")
    chrome_page.wait_for("document.activeElement.matches('.pop')")
    e2e._press(chrome_page, "ArrowUp", 38)
    assert chrome_page.eval("document.activeElement.textContent") == "Edit scripts…"
    press_enter(chrome_page)
    chrome_page.wait_for("Boolean(document.querySelector('dialog.scripts[open]'))")
    assert chrome_page.eval("document.querySelector('.script-row').scrollWidth <= "
                            "document.querySelector('.script-row').clientWidth")
    assert chrome_page.eval("document.querySelector('.script-list').scrollHeight > "
                            "document.querySelector('.script-list').clientHeight")
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_grouped_settings_mobile_picker_shortcuts_and_chinese_labels(client, chrome_page):
    sid = wb.create(client)
    start(chrome_page, client, sid)
    chrome_page.eval("void openSettings('appearance')")
    chrome_page.wait_for("Boolean(document.querySelector('dialog.settings .card select'))")
    assert chrome_page.eval("document.querySelectorAll('.settings-group').length") == 3
    assert chrome_page.eval("[...document.querySelectorAll('.settings-select option')].map(o => o.value)") == [
        "defaults", "appearance", "shortcuts", "account", "context", "mcp", "skills", "usage",
        "workspaces", "trash", "about"]
    # the keys have a page of their own, each shortcut a row with its keys to press
    chrome_page.eval("document.querySelector('.settings nav button[data-tab=shortcuts]').click()")
    chrome_page.wait_for("Boolean(document.querySelector('.keys-button'))")
    assert chrome_page.eval("document.querySelector('.keys-button').checkVisibility()")
    chrome_page.eval("document.querySelector('.settings nav button[data-tab=appearance]').click()")
    chrome_page.wait_for("Boolean(document.querySelector('dialog.settings select[aria-label=Language]'))")
    chrome_page.eval("(() => {const s = document.querySelector('dialog.settings select[aria-label=Language]'); "
                     "s.value='zh'; s.dispatchEvent(new Event('change'))})()")
    chrome_page.wait_for("$('quick').textContent.includes('搜索') && input.placeholder.includes('问个问题')")
    assert chrome_page.eval("document.querySelector('.workspace-menu').getAttribute('aria-label')") == "工作区总览"
    chrome_page.set_viewport(390, 700)
    assert chrome_page.eval("document.querySelector('.settings-select').checkVisibility()")
    assert not chrome_page.eval("document.querySelector('dialog.settings nav').checkVisibility()")
    chrome_page.eval("(() => {const s = document.querySelector('.settings-select'); s.value='trash'; "
                     "s.dispatchEvent(new Event('change'))})()")
    chrome_page.wait_for("Boolean(document.querySelector('.workbench[data-section=trash]'))")
    assert chrome_page.eval("$('dialog').scrollWidth <= $('dialog').clientWidth")
    assert chrome_page.eval("$('dialog').getBoundingClientRect().bottom <= innerHeight")
    chrome_page.eval("document.querySelector('.settings-close').click()")
    assert not chrome_page.eval("dialog.open")
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_sidebar_resize_handle_hover_shows_only_a_thin_line(client, chrome_page):
    sid = wb.create(client)
    start(chrome_page, client, sid)
    chrome_page.set_viewport(1440, 900)
    x, y = chrome_page.eval("(() => {const r = document.querySelector('.resize-side').getBoundingClientRect(); "
                            "return [r.x + r.width / 2, r.y + r.height / 2]})()")
    chrome_page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    chrome_page.wait_for("getComputedStyle(document.querySelector('.resize-side'), '::after').opacity === '1'")
    style = chrome_page.eval("(() => {const h = document.querySelector('.resize-side'); "
                             "return [getComputedStyle(h).backgroundColor, "
                             "getComputedStyle(h, '::after').width]})()")
    assert style == ["rgba(0, 0, 0, 0)", "1px"]
    assert not chrome_page.exceptions
