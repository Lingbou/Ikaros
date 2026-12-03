"""Local references have one presentation in live messages and replay, without rewriting the model transcript."""
from __future__ import annotations

import json

from browser_ui import click, review_screenshots
from fakes import say
import test_web_attachments as attach

page = attach.page
attachments = attach.attachments
PREFIX, NAME = attach.PREFIX, attach.NAME


def sent(page, text="我测试一下", name=NAME):
    page.eval(f"setInput({json.dumps(text)}); grow()")
    attach.drop(page, name)
    page.eval("send()")
    page.wait_for("document.body.textContent.includes('Read the file reference.') && !view.state.busy")


def assert_message(page, text="我测试一下", name=NAME):
    assert page.eval("document.querySelector('.you .sent-file-name').textContent") == name
    assert PREFIX not in page.eval("document.querySelector('.you').textContent")
    assert page.eval("document.querySelector('.you .sent-file').title") == PREFIX + name
    if text:
        assert page.eval("document.querySelector('.you > .text').textContent") == text
    else:
        assert page.eval("!document.querySelector('.you > .text')")


def test_sent_file_and_text_are_separate_live_after_reload_and_reopening(attachments):
    page, model = attachments
    sent(page)
    assert_message(page)
    original = f"我测试一下\n\n{PREFIX}{NAME}"
    assert model.requests[0]['input'][0]['content'][0]['text'].endswith(original)
    assert page.eval("api(`/api/sessions/${view.session}`)"
                     ".then(data => data.history.find(e => e.type === 'user').text)") == original
    page.eval("window.copied = null; copy = (text) => { copied = text; }")
    click(page, '.you button[title="Copy"]')
    assert page.eval("copied") == original
    sid = page.eval("view.session")
    page.call('Page.reload')
    page.wait_for("Boolean(document.querySelector('.you .sent-file'))")
    assert_message(page)
    page.eval(f"clearSession(); openSession({json.dumps(sid)})")
    page.wait_for("Boolean(document.querySelector('.you .sent-file'))")
    assert_message(page)
    for width, height in [(1440, 900), (390, 844), (320, 620)]:
        page.set_viewport(width, height)
        assert page.eval("document.documentElement.scrollWidth <= innerWidth")
        assert page.eval("""(() => {
          const user = document.querySelector('.you'), file = user.querySelector('.sent-file');
          const bubble = user.querySelector(':scope > .text');
          const u = user.getBoundingClientRect(), f = file.getBoundingClientRect(), b = bubble.getBoundingClientRect();
          return getComputedStyle(user).backgroundColor === 'rgba(0, 0, 0, 0)' && f.bottom < b.top
            && Math.abs(f.right - b.right) < 1 && Math.abs(f.right - u.right) < 1
            && u.left >= 0 && u.right <= innerWidth;
        })()""")
        review_screenshots(page, f'sent-file-{width}')
    page.set_viewport(1440, 900)
    model.script.append([say("Retried with file")])
    page.eval(f"tryAgain(0, {json.dumps(original)})")
    page.wait_for("document.body.textContent.includes('Retried with file') && !view.state.busy")
    assert_message(page)
    assert model.requests[-1]['input'][0]['content'][0]['text'].endswith(original)
    click(page, '.you .back')
    page.wait_for("Boolean(document.querySelector('.rewind-confirm:not(:disabled)'))")
    click(page, '.rewind-confirm')
    page.wait_for("Boolean(document.querySelector('#thumbs .file-card'))")
    assert page.eval("input.value") == '我测试一下'
    assert page.eval("view.files.map(f => f.path)") == [PREFIX + NAME]
    assert page.eval("!document.querySelector('.you')")


def test_file_only_message_has_a_pill_without_an_empty_bubble(attachments):
    page, _ = attachments
    name = '考勤 "final" 1.xlsx'
    sent(page, '', name)
    assert_message(page, '', name)
    page.call('Page.reload')
    page.wait_for("Boolean(document.querySelector('.you .sent-file'))")
    assert_message(page, '', name)


def test_old_messages_multiple_references_and_images_render_without_metadata(attachments):
    page, _ = attachments
    text = '分析资料\n\n' + PREFIX + NAME + '\n\n' + json.dumps('/data/a "quoted" report.pdf')
    # This is the shape of stored messages from before attachment cards existed, not transient composer state.
    page.eval("drawHistory([{type:'user',n:0,text:TEXT,images:1,pics:['data:image/gif;base64,"
              "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7']},"
              "{type:'user',queued:true,text:'More files\\n\\nC:\\\\reports\\\\budget.xlsx'}])"
              .replace('TEXT', json.dumps(text)))
    assert page.eval("[...document.querySelectorAll('.you:first-child .sent-file-name')].map(e=>e.textContent)") == [
        NAME, 'a "quoted" report.pdf']
    assert page.eval("document.querySelector('.you:first-child > .text').textContent") == '分析资料'
    assert page.eval("Boolean(document.querySelector('.you:first-child .pics img'))")
    assert page.eval("document.querySelector('.you.queued .sent-file').title") == r'C:\reports\budget.xlsx'
    assert page.eval("document.querySelector('.you.queued > .text').textContent") == 'More files'
    long_name = '报告' * 100 + '.xls'
    page.eval("drawHistory([{type:'user',text:TEXT}])".replace('TEXT', json.dumps('/data/' + long_name)))
    page.set_viewport(320, 620)
    assert page.eval("document.documentElement.scrollWidth <= innerWidth")
    assert page.eval("document.querySelector('.sent-file-name').scrollWidth > "
                     "document.querySelector('.sent-file-name').clientWidth")


def test_parser_preserves_prose_commands_code_and_whitespace(attachments):
    page, _ = attachments
    unchanged = [
        'A paragraph\n\n\n\nAnother paragraph',
        'Please read /data/report.xls', '/usr/bin/python /data/task.py', '!cat /data/task.py',
        '/data/report.xls; echo ok', '/data/report.xls | cat', '/data/$(whoami).xls',
        '"/data/a.xls""/data/b.xls"', '"/data/a.xls', '/data/no-extension',
        'https://example.test/a.xls', 'file:///data/a.xls', './report.xls',
        '```sh\n\n/data/report.xls\n\n```', '~~~~\n\n/data/report.xls\n\n~~~\n\n/data/also.xls',
        '    /data/report.xls', '\t/data/report.xls', '```\n/data/report.xls\n```',
        'notes.txt:\n````txt\n```\n\n/data/report.xls\n\n```\n````',
        'The path is:\n/data/report.xls\nDo not change this paragraph.',
        json.dumps('/data/control\ncharacter.xls'), '"' * 10000,
    ]
    result = page.eval("INPUT.map(t => splitMessageFiles(t))".replace('INPUT', json.dumps(unchanged)))
    assert result == [{'text': text, 'files': []} for text in unchanged]
    examples = [
        ('Before\n\n/data/a.xls\n\nAfter', 'Before\n\nAfter', ['/data/a.xls']),
        ('/data/a.xls /data/b.pdf', '', ['/data/a.xls', '/data/b.pdf']),
        ('/data/a.xls\n/data/b.pdf', '', ['/data/a.xls', '/data/b.pdf']),
        ('```sh\n\n/data/code.xls\n\n```\n\n/data/real.xls',
         '```sh\n\n/data/code.xls\n\n```', ['/data/real.xls']),
        ('~~~\n\n/data/code.xls\n\n~~~\n\n/data/real.xls',
         '~~~\n\n/data/code.xls\n\n~~~', ['/data/real.xls']),
        ('Question\r\n\r\n/data/a.xls', 'Question', ['/data/a.xls']),
        (json.dumps('/data/space  and "quotes".xlsx'), '', ['/data/space  and "quotes".xlsx']),
        (json.dumps('/data/a\\b.xls'), '', ['/data/a\\b.xls']),
        (r'C:\reports\a.xls', '', [r'C:\reports\a.xls']),
        (json.dumps(r'\\server\share\a b.xls'), '', [r'\\server\share\a b.xls']),
    ]
    for source, text, paths in examples:
        result = page.eval(f"splitMessageFiles({json.dumps(source)})")
        assert result['text'] == text, source
        assert [f['path'] for f in result['files']] == paths, source
    # Filenames are text, never HTML or executable links.
    page.eval("drawHistory([{type:'user',text:TEXT}])".replace(
        'TEXT', json.dumps(json.dumps('/data/<img src=x onerror=alert(1)>.xls'))))
    assert page.eval("document.querySelector('.sent-file-name').textContent") == '<img src=x onerror=alert(1)>.xls'
    assert page.eval("!document.querySelector('.sent-files img, .sent-files a')")


def test_a_message_offers_copy_and_undo_but_no_edit(attachments):
    # Undo puts the message back in the input, files included, so a separate edit-and-resend button is not needed.
    page, _ = attachments
    sent(page)
    assert page.eval("[...document.querySelectorAll('.you .acts .act')].map(b => b.title)") == [
        "Copy", "Go back to before this message"]
    assert page.eval("!document.querySelector('.you .edit') && typeof editInPlace === 'undefined'")


def test_restoring_a_message_keeps_paths_out_of_current_draft(attachments):
    page, _ = attachments
    page.eval("setInput('Keep this draft'); grow()")
    text = f'先前的问题\n\n{PREFIX}{NAME}'
    page.eval(f"restoreUserMessage({json.dumps(text)})")
    assert page.eval("input.value") == '先前的问题\n\nKeep this draft'
    assert page.eval("view.files.map(f => f.path)") == [PREFIX + NAME]
    assert 'NaN' not in page.eval("$('thumbs').textContent")
    page.eval(f"restoreUserMessage({json.dumps(PREFIX + NAME)})")
    assert page.eval("view.files.length") == 1
    assert page.eval("input.value") == '先前的问题\n\nKeep this draft'
