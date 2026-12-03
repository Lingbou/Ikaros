"""Colours for the terminal, shared by the scrollback (rich) and the input area (prompt_toolkit).

Two palettes: dark (the default) and light. `"theme": "light"` in ~/.freehand/config.json (or /theme) picks one;
without a setting the terminal is asked for its background colour (OSC 11), and COLORFGBG is the fallback.

The roles follow the logo (logo/script-f-sunset), sparingly: its sunset spectrum is drawn once, on the f in the
welcome; what a person acts on, the context bar and the working dot are violet; the shell's `$` and `!` are pink;
green, red and amber mean ok, error and warning and nothing else. The rest is ink on paper, in greys.
"""
from __future__ import annotations

import os
import re
import sys
import time

import rich._wrap
from rich.style import Style
from rich.theme import Theme

# rich wraps at spaces, so a run of Chinese or Japanese text, which has none, is one "word": a sentence that does
# not fit the rest of a line moves to the next one whole and leaves the line half empty. Here every CJK character is
# a word of its own, with closing punctuation kept on its character and opening punctuation on the next one, so a
# line never starts with "，" or ends with "（".
_CJK = "\u2e80-\u2fff\u3040-\u30ff\u3100-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff"
_OPEN = "（「『【《〈〔［｛“‘"
_CLOSE = "，。、；：！？）」』】》〉〕］｝”’…—·％"
_WORD = re.compile(f"\\s*(?:[{_OPEN}]*[{_CJK}][{_CLOSE}]*|[{_OPEN}{_CLOSE}]+"
                   f"|[^\\s{_CJK}{_OPEN}{_CLOSE}]+[{_CLOSE}]*)\\s*")


def _words(text: str):
    position = 0
    match = _WORD.match(text, position)
    while match is not None and match.end() > position:
        yield match.start(), match.end(), match.group(0)
        position = match.end()
        match = _WORD.match(text, position)


rich._wrap.words = _words

def _with_spectrum(roles: dict[str, str], stops: str) -> dict[str, str]:
    """A palette with the logo's ribbon in it as s1..s8, from its left tip to its right one (meter.spectrum)."""
    return {**roles, **{f"s{i}": c for i, c in enumerate(stops.split(), 1)}}


PALETTES: dict[str, dict[str, str]] = {
    "dark": _with_spectrum({
        "accent": "#A48BFF", "text": "#F5F5F2", "dim": "#9C9CA1", "rule": "#55555C", "ok": "#5CC98B",
        "err": "#FF6B6B", "warn": "#F2B84B", "code": "#8FB6FF", "shell": "#FF4D8D", "str": "#9AD9AE", "num": "#EDC27A",
        "add_bg": "#14361F", "del_bg": "#451A20", "add": "#7EE2A8", "del": "#FFA8B4", "band": "#26262B",
    }, "#FFC42E #FF8A2A #FF4A4A #FF4D8D #D43DD0 #7A4DFF #3A78FF #22C3F3"),
    # on paper the stops are a little deeper, so that a thin stroke in the lightest of them does not vanish
    "light": _with_spectrum({
        "accent": "#6B3FF2", "text": "#0B0B0C", "dim": "#66666B", "rule": "#B4B4AE", "ok": "#1A7F37",
        "err": "#CF222E", "warn": "#8F5F00", "code": "#2A5FD1", "shell": "#D92A5E", "str": "#22723F", "num": "#8A5300",
        "add_bg": "#DCF3E0", "del_bg": "#FBE2E0", "add": "#1A7F37", "del": "#CF222E", "band": "#E9E9E4",
    }, "#D49400 #E86A0C #EC3B3B #EC3A7C #C232BE #6B3FF2 #2F6BF0 #0FA3D6"),
}


_asked: list[str | None] = []


def ask_background(timeout: float = 0.2) -> str | None:
    """Ask the terminal for its background colour (OSC 11): "dark", "light", or None when it does not answer."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    try:
        import select
        import termios
        import tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
    except Exception:  # noqa: BLE001
        return None
    reply = b""
    try:
        tty.setcbreak(fd)
        sys.stdout.write("\x1b]11;?\x1b\\")
        sys.stdout.flush()
        end = time.monotonic() + timeout
        while time.monotonic() < end and not (reply.endswith(b"\x07") or reply.endswith(b"\x1b\\")):
            if not select.select([fd], [], [], max(0.0, end - time.monotonic()))[0]:
                break
            reply += os.read(fd, 64)
    except Exception:  # noqa: BLE001
        return None
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    m = re.search(rb"rgb:[0-9a-fA-F]+/[0-9a-fA-F]+/[0-9a-fA-F]+", reply)
    return background_theme(m.group().decode("ascii")) if m else None


def background_theme(reply: str) -> str | None:
    """Decode an OSC 11 RGB reply, whether read at startup or through the interactive input parser."""
    m = re.fullmatch(r"(?:\x1b\]11;)?rgb:([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})"
                     r"(?:\x07|\x1b\\)?", reply)
    if not m:
        return None
    r, g, b = (int(x, 16) / (16 ** len(x) - 1) for x in m.groups())
    return "light" if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.5 else "dark"


THEMES = ("auto", *PALETTES)


def detect(setting: str | None = None) -> str:
    """The palette for *setting*: dark or light as named, else ("auto", or none) by the terminal's background."""
    if setting in PALETTES:
        return str(setting)
    if not _asked:
        _asked.append(ask_background())
    if _asked[0]:
        return str(_asked[0])
    fgbg = os.environ.get("COLORFGBG", "")
    try:
        background = int(fgbg.split(";")[-1])
    except ValueError:
        return "dark"
    return "light" if background in (7, 15) else "dark"


def rich_theme(p: dict[str, str]) -> Theme:
    return Theme({
        "accent": p["accent"], "dim": p["dim"], "rule": p["rule"], "ok": p["ok"], "err": p["err"], "warn": p["warn"],
        "shell": p["shell"], "accent.bold": f"bold {p['accent']}", "shell.bold": f"bold {p['shell']}",
        "band": f"on {p['band']}", "title": "bold", "code": p["code"],
        "diff.add": f"on {p['add_bg']}", "diff.del": f"on {p['del_bg']}", "diff.add.sign": f"{p['add']} on {p['add_bg']}",
        "diff.del.sign": f"{p['del']} on {p['del_bg']}", "diff.hunk": p["accent"], "diff.file": "bold",
        "markdown.code": p["code"], "markdown.code_block": "none", "markdown.h1": "bold italic underline",
        "markdown.h2": "bold", "markdown.h3": "bold", "markdown.h4": "bold", "markdown.h5": "bold", "markdown.h6": "bold",
        "markdown.link": f"underline {p['accent']}", "markdown.link_url": p["dim"], "markdown.block_quote": f"italic {p['dim']}",
        "markdown.item.bullet": "none", "markdown.item.number": "none", "markdown.hr": p["rule"],
        "markdown.table.border": p["rule"], "markdown.table.header": "bold",
    })


def syntax_theme(p: dict[str, str]) -> "object":
    """Code blocks in the palette's own few colours, so they read the same on a dark and on a light terminal (a
    ready-made theme such as monokai is drawn for one background and is unreadable on the other)."""
    from pygments.token import Comment, Error, Generic, Keyword, Name, Number, Operator, String, Token
    from rich.syntax import ANSISyntaxTheme
    return ANSISyntaxTheme({
        Token: Style(), Comment: Style(color=p["dim"], italic=True), Keyword: Style(color=p["accent"]),
        Keyword.Constant: Style(color=p["num"]), Operator.Word: Style(color=p["accent"]),
        Name.Function: Style(color=p["code"]), Name.Class: Style(color=p["code"]),
        Name.Decorator: Style(color=p["code"]), Name.Tag: Style(color=p["accent"]),
        Name.Attribute: Style(color=p["code"]), Name.Builtin.Pseudo: Style(italic=True),
        String: Style(color=p["str"]), Number: Style(color=p["num"]), Error: Style(color=p["err"]),
        Generic.Inserted: Style(color=p["add"]), Generic.Deleted: Style(color=p["del"]),
        Generic.Heading: Style(bold=True), Generic.Subheading: Style(color=p["accent"]),
        Generic.Emph: Style(italic=True), Generic.Strong: Style(bold=True), Generic.Prompt: Style(color=p["shell"]),
    })


def pt_style(p: dict[str, str]) -> "object":
    from prompt_toolkit.styles import Style as PtStyle
    return PtStyle.from_dict({
        "rule": p["rule"], "rule.shell": p["shell"], "prompt": p["dim"], "prompt.shell": f"{p['shell']} bold",
        "placeholder": p["dim"], "dim": p["dim"], "accent": p["accent"], "accent.bold": f"{p['accent']} bold",
        "ok": p["ok"], "err": p["err"], "warn": p["warn"], "bold": "bold", "shell": p["shell"],
        # not "menu": prompt_toolkit's own style gives that class a grey background
        "suggest": "", "suggest.selected": f"{p['accent']} bold", "suggest.desc": p["dim"],
        "suggest.desc.selected": p["accent"], "suggest.mark": p["accent"], "title": "bold", "flash": p["warn"],
        "band": f"bg:{p['band']}", "key": p["accent"],
        # Ctrl-F's matches: every one underlined on a band, the one moved to in the accent
        "search": f"bg:{p['band']} {p['warn']} underline", "search.current": f"bg:{p['accent']} {p['band']} bold",
    })
