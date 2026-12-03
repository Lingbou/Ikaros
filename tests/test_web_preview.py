"""Document-first previews and explicit native actions, using only generated local fixtures."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import pytest

from freehand import server
from repl_driver import wait_until
import test_web_e2e as e2e
import test_web_files as files
from browser_ui import click, key
from test_web_images import assert_fitted, picture_rect

client = files.client
launches = files.launches
chrome_page = e2e.chrome_page


def sample_pdf():
    stream = (b"0.12 0.30 0.32 rg 48 736 500 3 re f\n"
              b"BT /F1 11 Tf 48 709 Td (FREEHAND  /  DOCUMENT PREVIEW) Tj ET\n"
              b"0.10 0.12 0.14 rg BT /F1 26 Tf 48 653 Td (Room for the work.) Tj ET\n"
              b"BT /F1 12 Tf 48 621 Td (A quiet workspace for your ideas, files and finished work.) Tj ET\n"
              b"0.94 0.96 0.96 rg 48 445 500 130 re f\n"
              b"0.10 0.12 0.14 rg BT /F1 16 Tf 68 542 Td (Built around the document) Tj ET\n"
              b"BT /F1 12 Tf 68 510 Td (Open files beside the conversation. Stay in the flow.) Tj ET\n"
              b"BT /F1 12 Tf 68 486 Td (Native apps are one right-click away.) Tj ET\n"
              b"BT /F1 17 Tf 48 391 Td (01    Less interface. More focus.) Tj ET\n"
              b"BT /F1 12 Tf 48 359 Td (Compact tabs. A clear breadcrumb. Your work, front and centre.) Tj ET\n"
              b"BT /F1 17 Tf 48 291 Td (02    The details, when you need them.) Tj ET\n"
              b"BT /F1 12 Tf 48 259 Td (Preview, reveal, download or open with your favourite app.) Tj ET\n"
              b"0.45 0.48 0.49 rg BT /F1 10 Tf 48 45 Td (Freehand - generated test document) Tj ET")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 792] /Resources << /Font << /F1 4 0 R >> >> "
               b"/Contents 5 0 R >>", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"]
    data = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data += str(i).encode() + b" 0 obj\n" + obj + b"\nendobj\n"
    start = len(data)
    data += b"xref\n0 6\n0000000000 65535 f \n"
    data += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    return data + f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode()


@pytest.fixture()
def preview(client, chrome_page):
    sid = client.request('/api/sessions', {})[1]['id']
    cwd = client.hub.cwd
    (cwd / 'report.pdf').write_bytes(sample_pdf())
    (cwd / 'notes.md').write_text('# Preview notes\n\n' + 'A little room for the work.\n\n' * 100)
    (cwd / 'budget.xlsx').write_bytes(b'Not read as text or opened automatically')
    (cwd / 'figure.png').write_bytes(base64.b64decode(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='))
    c = client.hub.controller(sid)
    c.agent.journal('user', text=f'Can you review this document?\n\n{cwd / "report.pdf"}')
    c.agent.journal('assistant', text='The document is ready. Open it beside our conversation to take a look.\n\n'
                    '- [Report](report.pdf)\n- [Notes](notes.md)\n- [Spreadsheet](budget.xlsx)\n\n'
                    '![Figure](figure.png)')
    c.mine()
    page = chrome_page
    page.navigate(server.address(client.httpd, client.hub))
    page.eval(f'openSession({json.dumps(sid)})')
    page.wait_for("Boolean(log.querySelector('.file-open'))")
    return page, sid, cwd


def open_pdf(page):
    page.eval("log.querySelector('.file-open').click()")
    page.wait_for("activeFile?.data?.kind === 'pdf' && Boolean(document.querySelector('.preview-pdf'))")


def menu_item(page, label):
    page.wait_for("Boolean(document.querySelector('.pop'))")
    page.eval(f"[...document.querySelectorAll('.pop button')].find(b => b.textContent === {json.dumps(label)}).click()")


def test_preview_default_and_context_actions(preview, launches):
    page, sid, cwd = preview
    # Sent attachments use the same keyboard-accessible entry point as reply file links.
    page.eval("log.querySelector('.sent-file').click()")
    page.wait_for("activeFile?.data?.kind === 'pdf'")
    assert not launches
    assert page.eval("document.querySelector('.sent-file').tagName") == 'BUTTON'
    page.eval("document.querySelector('.tab-name').dispatchEvent(new MouseEvent('contextmenu', "
              "{bubbles:true, cancelable:true}))")
    menu_item(page, 'Open in Preview')
    wait_until(lambda: len(launches) == 1, what='explicit Preview action')
    assert launches[-1][0] == ['/usr/bin/open', '-a', 'Preview', str(cwd / 'report.pdf')]
    page.eval("document.querySelector('.preview-breadcrumb').dispatchEvent(new MouseEvent('contextmenu', "
              "{bubbles:true, cancelable:true}))")
    menu_item(page, 'Show in Finder')
    wait_until(lambda: len(launches) == 2, what='explicit Finder action')
    assert launches[-1][0] == ['/usr/bin/open', '-R', str(cwd / 'report.pdf')]
    page.eval("document.querySelector('.preview-tools [aria-haspopup]').click()")
    menu_item(page, 'Open with default app')
    wait_until(lambda: len(launches) == 3, what='explicit default application action')
    assert launches[-1][0] == ['/usr/bin/open', str(cwd / 'report.pdf')]
    assert not page.exceptions


def test_tabs_keep_pdf_mounted_scroll_refresh_and_keyboard(preview, launches):
    page, sid, cwd = preview
    open_pdf(page)
    page.eval("window.pdfFrame = document.querySelector('.preview-pdf'); "
              "window.pdfWindow = pdfFrame.contentWindow; true")
    page.eval("log.querySelector('[data-file=\"notes.md\"]').click()")
    page.wait_for("activeFile?.data?.name === 'notes.md'")
    page.eval("activeFile.panel.scrollTop = 320; window.textScroll = activeFile.panel.scrollTop")
    assert page.eval('textScroll') == 320
    page.eval("document.querySelector('.tab-name').focus()")
    e2e._press(page, 'ArrowRight', 39)
    assert page.eval("document.activeElement.getAttribute('aria-selected')") == 'true'
    page.eval("document.querySelector('.tab-name').click()")
    assert page.eval('pdfFrame.isConnected && pdfFrame.contentWindow === pdfWindow && !activeFile.panel.hidden')
    page.eval("document.querySelectorAll('.tab-name')[1].click()")
    assert page.eval('activeFile.panel.scrollTop') == 320
    (cwd / 'notes.md').write_text('# Updated notes\n\n' + 'Changed on disk.\n\n' * 100)
    page.eval("document.querySelector('.preview-toolbar [aria-label=Refresh]').click()")
    page.wait_for("document.querySelector('.file-preview:not([hidden]) h1')?.textContent === 'Updated notes'")
    assert page.eval('activeFile.panel.scrollTop') == 320
    assert page.eval("document.querySelectorAll('.file-preview').length") == 2
    assert page.eval('pdfFrame.isConnected && pdfFrame.contentWindow === pdfWindow')
    page.eval("document.querySelector('[aria-label=\"Close notes.md\"]').click()")
    assert page.eval("activeFile.path === 'report.pdf' && document.activeElement.matches('.tab-name')")
    assert page.eval('pdfFrame.isConnected && pdfFrame.contentWindow === pdfWindow')
    page.eval("document.querySelector('.preview-tools [aria-haspopup]').click()")
    menu_item(page, 'Show PDF controls')
    assert '#toolbar=1&' in page.eval("document.querySelector('.preview-pdf').src")
    assert not launches and not page.exceptions


def test_unsupported_document_stays_inline_and_file_browser_has_context_menu(preview, launches):
    page, sid, cwd = preview
    page.eval("log.querySelector('[data-file=\"budget.xlsx\"]').click()")
    page.wait_for("Boolean(document.querySelector('.preview-unavailable'))")
    assert not launches
    assert 'Open with default app' in page.eval("document.querySelector('.preview-unavailable').textContent")
    page.eval("document.querySelector('[aria-label=\"Browse files\"]').click()")
    page.wait_for("Boolean(document.querySelector('.file-row .file-name'))")
    assert page.eval("!$('drawer').classList.contains('document-preview')")
    page.eval("[...document.querySelectorAll('.file-row .file-name')].find(b => b.textContent === 'report.pdf')"
              ".dispatchEvent(new MouseEvent('contextmenu', {bubbles:true, cancelable:true}))")
    menu_item(page, 'Show in Finder')
    wait_until(lambda: len(launches) == 1, what='file tree Finder action')
    assert launches[-1][0] == ['/usr/bin/open', '-R', str(cwd / 'report.pdf')]
    assert not page.exceptions


@pytest.mark.parametrize('with_document', [False, True])
def test_reply_image_opens_popup_with_keyboard_without_changing_sidebar(preview, launches, with_document):
    page, sid, cwd = preview
    if with_document:
        open_pdf(page)
        page.eval("window.originalPanel = activeFile.panel; "
                  "window.originalFrame = originalPanel.querySelector('iframe')")
    page.eval("window.originalDrawer = view.drawer; window.originalFile = activeFile")
    page.wait_for("Boolean(log.querySelector('img.md-img')?.naturalWidth)")
    page.eval("log.querySelector('img.md-img').focus()")
    e2e._press(page, 'Enter', 13)
    picture_rect(page)
    assert_fitted(page)
    assert page.eval("dialog.open && view.drawer === originalDrawer && activeFile === originalFile")
    assert page.eval("!fileTabs.some(t => t.path === 'figure.png')")
    click(page, '.picture-zoom-in')
    assert picture_rect(page)['width'] > 1
    key(page, 'Escape')
    assert page.eval("document.activeElement === log.querySelector('img.md-img')")
    if with_document:
        assert page.eval("activeFile.panel === originalPanel && originalFrame.isConnected")
    assert not launches and not page.exceptions


@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_document_layout_and_responsive_chrome(preview, launches, theme):
    page, sid, cwd = preview
    page.eval(f"applyTheme({theme!r})")
    page.set_viewport(1440, 960)
    open_pdf(page)
    assert '#toolbar=0&navpanes=0&pagemode=none&view=FitH' in page.eval("document.querySelector('.preview-pdf').src")
    assert page.eval("getComputedStyle(document.querySelector('.drawer-tabs')).display") == 'none'
    assert page.eval("Boolean($('drawer-tools').querySelector('[role=tablist]'))")
    assert str(cwd) not in page.eval("$('drawer-body').textContent")
    # The entire remaining height goes to the document, not a 70vh card with a second outer scrollbar.
    for width in [1440, 390, 320]:
        page.set_viewport(width, 960 if width > 1000 else 700)
        assert page.eval("""(() => {
          const drawer = $('drawer').getBoundingClientRect();
          const frame = document.querySelector('.preview-pdf').getBoundingClientRect();
          return frame.height >= drawer.height - 100 && Math.abs(frame.bottom - drawer.bottom) < 2
            && document.documentElement.scrollWidth <= innerWidth
            && $('drawer-body').scrollHeight <= $('drawer-body').clientHeight + 1;
        })()""")
        if os.environ.get('FREEHAND_PREVIEW_ARTIFACTS'):
            folder = Path(os.environ['FREEHAND_PREVIEW_ARTIFACTS'])
            folder.mkdir(parents=True, exist_ok=True)
            # Native PDF paint completes independently of the surrounding app's DOM.
            page.eval('new Promise(resolve => setTimeout(resolve, 700))')
            shot = page.call('Page.captureScreenshot', {'format': 'png'})
            (folder / f'preview-{theme}-{width}.png').write_bytes(base64.b64decode(shot['data']))
    assert not launches and not page.exceptions


@pytest.mark.parametrize('entry', ['link', 'attachment', 'file-browser', 'context-menu'])
def test_image_file_entry_points_share_popup(preview, launches, entry):
    page, sid, cwd = preview
    if entry == 'link':
        page.eval("log.append(sayNode('[Image file](figure.png)'))")
        click(page, '[data-file="figure.png"]')
    elif entry == 'attachment':
        page.eval('log.append(userNode({text:' + json.dumps(str(cwd / 'figure.png')) + '}))')
        click(page, '.sent-file[data-file$="figure.png"]')
    elif entry == 'file-browser':
        page.eval("freehandWorkbench.open('files')")
        page.wait_for("Boolean(document.querySelector('.file-row .file-name'))")
        page.eval("[...document.querySelectorAll('.file-row .file-name')]"
                  ".find(b => b.textContent === 'figure.png').click()")
    else:
        page.eval("log.querySelector('img.md-img').dispatchEvent(new MouseEvent('contextmenu', "
                  "{bubbles:true, cancelable:true}))")
        menu_item(page, 'Preview image')
    picture_rect(page)
    assert_fitted(page)
    assert page.eval("dialog.open && !fileTabs.some(t => t.path.endsWith('figure.png')) && !activeFile")
    if entry == 'file-browser':
        assert page.eval("Boolean(document.querySelector('.file-row')) "
                         "&& !$('drawer').classList.contains('document-preview')")
    key(page, 'Escape')
    assert not launches and not page.exceptions


def test_image_symlink_with_document_name_uses_server_type(preview, launches):
    page, sid, cwd = preview
    (cwd / 'alias.txt').symlink_to(cwd / 'figure.png')
    open_pdf(page)
    page.eval("log.append(sayNode('[Image alias](alias.txt)'))")
    click(page, '[data-file="alias.txt"]')
    picture_rect(page)
    assert page.eval("dialog.open && activeFile.path === 'report.pdf' && fileTabs.length === 1")
    assert page.eval("dialog.querySelector('img').src.endsWith('figure.png')")
    key(page, 'Escape')
    assert page.eval("Boolean(document.querySelector('.preview-pdf')) && !document.querySelector('.preview-image')")
    assert not launches and not page.exceptions
