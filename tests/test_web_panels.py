"""The browser's terminal screen, the model names in the composer and the numbered diff lines a review comment is
made on: plain JavaScript run in node, no browser and no model."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from freehand import server

WEB = Path(server.__file__).parent / "web"


def run(script: str, *files: str) -> object:
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    js = ("const fs=require('fs'), vm=require('vm'); const ctx={console}; vm.createContext(ctx); "
          + "".join(f"vm.runInContext(fs.readFileSync({str(WEB / f)!r}, 'utf8'), ctx); " for f in files)
          + f"process.stdout.write(JSON.stringify(vm.runInContext({json.dumps(script)}, ctx)));")
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=20)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def screen(data: str, cols: int = 20, rows: int = 4, then: str = "s.text()") -> object:
    return run(f"(() => {{ const s = new FreehandTerminal.Screen({rows}, {cols}); s.write({json.dumps(data)}); "
               f"return {then}; }})()", "terminal.js")


def test_the_terminal_moves_its_cursor_erases_and_overwrites_as_a_shell_expects():
    assert screen("hello\r\nworld\x1b[1;3HX\x1b[2;1H\x1b[K") == "heXlo"
    assert screen("abc\x1b[2D\x1b[1P") == "ac"                                   # delete a character
    assert screen("abc\x1b[1G\x1b[2@") == "  abc"                                # insert blanks


def test_colours_and_attributes_are_kept_per_cell():
    cells = screen("\x1b[1;31mR\x1b[0m\x1b[38;5;208mO\x1b[38;2;1;2;3mT\x1b[7mI",
                   then="s.lines[0].slice(0, 4).map((c) => [c.ch, c.attr.fg, c.attr.bold, c.attr.inverse])")
    assert cells == [["R", "#cd3131", True, False], ["O", "rgb(255,135,0)", False, False],
                     ["T", "rgb(1,2,3)", False, False], ["I", "rgb(1,2,3)", False, True]]


def test_wide_characters_take_two_cells_and_lines_wrap_at_the_edge():
    assert screen("中文ab", cols=5, then="[s.text(), s.x, s.y]") == ["中文a\nb", 1, 1]


def test_full_screen_programs_get_their_alternate_screen_and_scroll_region_back():
    assert screen("shell\x1b[?1049h\x1b[2Jvim\x1b[?1049l", then="[s.text(), s.lines === s.main]") == ["shell", True]
    # a scroll region scrolls only its own lines
    data = "top\r\n1\r\n2\r\nbottom\x1b[2;3r\x1b[3;1H\n"
    assert screen(data, then="s.lines.map((l) => l.map((c) => c.ch).join('').trimEnd())") == \
        ["top", "2", "", "bottom"]


def test_lines_scrolled_off_stay_in_the_scrollback_and_resizing_keeps_the_last_lines():
    data = "\r\n".join(f"line{i}" for i in range(8))
    then = "[s.scrollback.length, (s.resize(2, 20), s.lines.map((l) => l.map((c) => c.ch).join('').trim()))]"
    assert screen(data, then=then) \
        == [4, ["line6", "line7"]]


def test_the_shell_s_questions_are_answered_and_keys_follow_its_cursor_mode():
    assert run("(() => { const got = []; const s = new FreehandTerminal.Screen(10, 3, (r) => got.push(r)); "
               "s.write('ab\\x1b[6n\\x1b[c'); return got; })()", "terminal.js") == ["\x1b[1;3R", "\x1b[?1;2c"]
    keys = run("(() => { const s = new FreehandTerminal.Screen(3, 10); const k = (key, extra = {}) => "
               "FreehandTerminal.keyInput({ key, ...extra }, s); const out = [k('ArrowUp')]; "
               "s.write('\\x1b[?1h'); out.push(k('ArrowUp'), k('c', { ctrlKey: true }), k('b', { altKey: true }));"
               " return out; })()", "terminal.js")
    assert keys == ["\x1b[A", "\x1bOA", "\x03", "\x1bb"]


def model_label(name: str) -> str:
    source = (WEB / "app.js").read_text(encoding="utf-8")
    start = source.index("function modelLabel(")
    end = source.index("\n}\n", start) + 3
    return run(f"{source[start:end]}; modelLabel({json.dumps(name)})")  # type: ignore[return-value]


@pytest.mark.parametrize("name, label", [
    ("acme-dev-anthropic-claude-opus-5-5", "Claude Opus 5.5"),
    ("claude-sonnet-4-5-20250929", "Claude Sonnet 4.5"),
    ("gpt-5.1-codex", "GPT-5.1 Codex"),
    ("o4-mini", "o4-mini"),
    ("gemini-2.5-pro", "Gemini 2.5 Pro"),
    ("kimi-k2-0905-preview", "Kimi K2 0905"),
    ("my-own-model", "My Own Model"),
])
def test_the_composer_names_a_model_as_people_say_it(name, label):
    assert model_label(name) == label


def test_diff_lines_carry_their_numbers_and_file_for_a_review_comment_and_are_coloured():
    patch = ("diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -3,2 +3,3 @@\n"
             " keep = 1\n-old = 2\n+new = 2  # changed\n+added = 3\n")
    html = run(f"diffHtml({json.dumps(patch)})", "md.js")
    assert 'data-path="app.py"' in html
    numbers = [int(n) for n in __import__("re").findall(r'class="d-num" data-line="(\d+)"', html)]
    assert numbers == [3, 4, 4, 5]                    # kept 3; old line 4 removed; new lines 4 and 5 added
    assert '<span class="t-c"># changed</span>' in html                     # coloured as Python
    assert "d-ctx" in html and not html.rstrip().endswith('<span class="d-num">0</span>')
