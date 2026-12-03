"""Chinese and Japanese text fills its lines: rich wraps at spaces, and a run of CJK text has none."""
from __future__ import annotations

from rich.cells import cell_len
from rich.console import Console
from rich.markdown import Markdown

import rich._wrap

from freehand import style

TEXT = ("刚才我按你的要求执行了 sleep 30; echo done（超时设置为 60 秒），但这个命令还没跑完就被你中断了。"
        "因此这次它并没有输出 done，我目前也没法告诉你它已经完成。如果需要，我可以重新运行一次。")


def lines(text, width):
    c = Console(width=width, force_terminal=False, record=True)
    c.print(Markdown(text))
    return [ln.rstrip() for ln in c.export_text().splitlines() if ln.strip()]


def test_a_chinese_paragraph_fills_every_line_but_its_last():
    for width in (40, 60, 100):
        shown = lines(TEXT, width)
        assert "".join(shown).replace(" ", "") == TEXT.replace(" ", "")
        for line in shown[:-1]:
            assert cell_len(line) >= width - 4, (width, line)


def test_no_line_starts_with_closing_punctuation_or_ends_with_opening():
    for width in range(30, 90):
        for line in lines(TEXT, width):
            assert not line.startswith(("，", "。", "）", "、")) and not line.endswith("（"), (width, line)


def test_importing_freehand_style_is_what_teaches_rich():
    assert rich._wrap.words is style._words


def test_english_still_wraps_at_spaces():
    text = "Plain English text wraps as before, at spaces and never inside a word like supercalifragilistic."
    for line in lines(text, 40):
        assert not line.endswith(("supercalifr", "insi"))
    assert lines(text, 40)[0] == "Plain English text wraps as before, at"
