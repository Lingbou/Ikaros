"""The live bottom of the interactive screen and the arrow-key pickers, built on prompt_toolkit.

Everything the agent prints scrolls above. Below it, while the model works, the thread's live end: an activity line
(what it is doing, for how long, what is queued); then the input between two rules; then either suggestions for `/`
commands and `@` files, the shortcut list (`?`), or a footer with the model, the context bar and cost on the left and
hints on the right.
When the model shrinks its context the bar moves up to a stage above the input, plays a slam there (meter.py) and
moves back.
"""
from __future__ import annotations

import os
import re
import textwrap
import threading
import time
from typing import Any, Callable, Protocol

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.clipboard import ClipboardData
from prompt_toolkit.document import Document
from prompt_toolkit.enums import EditingMode
from prompt_toolkit.filters import Condition, vi_navigation_mode, vi_waiting_for_text_object_mode
from prompt_toolkit.formatted_text import ANSI, to_formatted_text
from prompt_toolkit.history import History
from prompt_toolkit.input.ansi_escape_sequences import ANSI_SEQUENCES
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.key_binding.bindings.vi import TextObjectType, create_operator_decorator, vi_register_names
from prompt_toolkit.key_binding.vi_state import InputMode
from prompt_toolkit.keys import Keys
from prompt_toolkit.layout import ConditionalContainer, HSplit, Layout, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl, UIContent, UIControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType
from prompt_toolkit.layout.processors import (
    AfterInput,
    ConditionalProcessor,
    PasswordProcessor,
    Processor,
    Transformation,
    TransformationInput,
)
from prompt_toolkit.layout.utils import explode_text_fragments
from prompt_toolkit.selection import PasteMode, SelectionState, SelectionType
from prompt_toolkit.utils import get_cwidth

from freehand import meter

Fragments = list[tuple[str, str]]
SHORTCUTS = [("/", "commands"), ("@", "mention a file"), ("!", "shell command"),
             ("enter", "send"), ("alt+enter", "new line"), ("↑ ↓", "history"), ("ctrl+r", "search history"),
             ("ctrl+g", "edit in $EDITOR"), ("alt+p", "switch model"),
             ("esc", "stop the model"), ("esc esc", "rewind, or clear"), ("ctrl+o", "command output"),
             ("ctrl+v", "paste an image"), ("pgup pgdn", "scroll"), ("ctrl+f", "search"),
             ("alt+↑ ↓", "your messages"), ("ctrl+l", "redraw"), ("ctrl+d", "quit")]
MENU_ROWS = 8
OSC = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
# Shift-, Ctrl- and Alt-Enter as terminals that tell them apart send them (CSI u, xterm's modifyOtherKeys): insert a
# new line. prompt_toolkit reads the xterm ones as a plain Enter, which sent a half-written message.
for _mod in "235":
    ANSI_SEQUENCES[f"\x1b[13;{_mod}u"] = ANSI_SEQUENCES[f"\x1b[27;{_mod};13~"] = Keys.ControlJ
BAR_MIN = 8                                           # cells: a context bar shorter than this is a percentage instead
SPIN = "◜◠◝◞◡◟"                                       # a pen going round, for something being waited for
REWIND = "\x00rewind"                                 # what read() returns for Esc Esc on an empty input
HISTORY = "\x00history"                               # for Ctrl-R: search what was sent (self.left holds the input)
MODEL = "\x00model"                                   # Alt-P: open the model picker
# what pasted text and images stand for in the input until it is sent: removed whole, never in part
PLACEHOLDER = re.compile(r"\[Pasted text #\d+ \+\d+ lines\]|\[Image #\d+\]")
# the thread's marks at the start of a log line: left out of what a drag copies
GUTTER = re.compile(r"^ (?:[├╰]─ |│ {0,2}| › )")
WORD = re.compile(r"[\w./~:@%+=-]+")                  # what a double click selects
mouse_capture = [True]                                # off (/mouse): the terminal's own selection works
_questions: list[Application[Any]] = []                # the questions (pickers, waits) on screen, newest last


def pad(text: str, width: int) -> str:
    """*text* padded with spaces to *width* terminal cells: str.ljust counts characters, and a row with CJK or an
    emoji in it came out wider than the rest."""
    return text + " " * max(width - get_cwidth(text), 0)


def redraw_questions() -> None:
    """A question on screen draws the log above it again: what the model prints while a picker is open shows."""
    for app in list(_questions):
        if app.is_running:
            app.invalidate()


def run_question(app: Application[Any], **kwargs: Any) -> Any:
    _questions.append(app)
    try:
        return app.run(**kwargs)
    finally:
        if app in _questions:
            _questions.remove(app)


class Host(Protocol):
    busy: bool
    palette: dict[str, str]

    def activity(self) -> Fragments: ...
    def footer_parts(self) -> tuple[str, float | None, str]: ...
    def interrupt(self) -> None: ...
    def on_paste(self, data: str) -> str: ...
    def paste_image(self) -> str | None: ...
    def expand_last(self) -> None: ...
    def take_back(self) -> str | None: ...


def fit(text: str, width: int) -> str:
    """Cut *text* to *width* terminal cells, ending with … when cut."""
    if get_cwidth(text) <= width:
        return text
    out, used = "", 0
    for ch in text:
        w = get_cwidth(ch)
        if used + w > width - 1:
            break
        out, used = out + ch, used + w
    return out + "…"


def hold_screen(app: Application[Any]) -> None:
    """Keep the alternate screen when `app` ends: the session's apps run one after another on one fixed screen,
    and the host leaves it once, at the end. Erasing goes to the top left by absolute position: after a resize the
    terminal may have moved the cursor, and prompt_toolkit's relative moves would then draw everything askew."""
    renderer = app.renderer
    reset, render = renderer.reset, renderer.render

    def render_unless_done(app: Any, layout: Any, is_done: bool = False) -> None:
        if is_done:                    # the "done" frame moves the cursor below the screen, which scrolls it a line
            renderer.output.cursor_goto(0, 0)
            renderer.output.flush()
            return
        render(app, layout, is_done)

    def erase(leave_alternate_screen: bool = True) -> None:
        out = renderer.output
        out.reset_attributes()
        out.cursor_goto(0, 0)
        out.erase_screen()
        out.flush()
        reset(False, False)

    renderer.render = render_unless_done  # type: ignore[method-assign]
    renderer.reset = lambda _scroll=False, leave_alternate_screen=True: reset(_scroll, False)  # type: ignore[method-assign]
    renderer.erase = erase  # type: ignore[method-assign]


Pos = tuple[int, int]                          # (line in the log, cell in the line)


class ScreenLog:
    """Everything the session prints, for the full screen: the Console writes here as to a terminal and the pane
    above the input shows the newest lines, or earlier ones while scrolled back (wheel, PgUp/PgDn). Dragging over
    it selects text, copied when the button is released."""

    def __init__(self, on_change: Callable[[], None] = lambda: None) -> None:
        self.lines: list[str] = [""]
        self.offset = 0                        # lines scrolled back from the newest
        self.page = 10
        self.top = 0                           # the log line at the pane's first row, as last drawn
        self.height = 0
        self.width = 0                         # of the pane, as last drawn
        self.on_change = on_change
        self.on_width: Callable[[int], None] = lambda w: None
        self.on_copy: Callable[[str], None] = lambda text: None
        self.lock = threading.RLock()
        self.sel: tuple[Pos, Pos] | None = None   # (where the drag started, where it is)
        self._parsed: dict[str, Fragments] = {}
        self.query = ""                        # Ctrl-F: what is searched for, marked wherever it is shown
        self.found: Pos | None = None          # the match moved to last
        self.marks: Callable[[], list[int]] = lambda: []   # the lines your messages start on (LogConsole)
        self._pressed = (0.0, (-1, -1))        # the last press, to tell a double click

    # a file for rich's Console
    def write(self, text: str) -> int:
        with self.lock:
            parts = text.split("\n")
            self.lines[-1] += parts[0]
            self.lines.extend(parts[1:])
            if self.offset:                    # reading earlier output: keep it where it is
                self.offset += len(parts) - 1
        self.on_change()
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return True

    def mark(self) -> int:
        """The line the next print starts on."""
        with self.lock:
            return len(self.lines) - 1

    def splice(self, start: int, text: str, whole: bool = False) -> None:
        """The log from line *start* on, drawn again: all of it (*whole*: a new width, or ctrl+o), which starts at
        the newest lines, or its end, which keeps the view where it is while scrolled back."""
        with self.lock:
            before = len(self.lines)
            self.lines = self.lines[:start] + text.split("\n")
            if whole:
                self.offset, self.sel = 0, None
            elif self.offset:
                self.offset = max(0, self.offset + len(self.lines) - before)
        self.on_change()

    def scroll(self, lines: int) -> None:
        with self.lock:
            self.offset = max(0, self.offset + lines)
        self.on_change()

    def _count(self) -> int:
        """The lines there are to show: a last line still empty is where the next print goes, not a line."""
        return len(self.lines) - 1 if self.lines[-1] == "" else len(self.lines)

    def view(self, height: int) -> list[Fragments]:
        with self.lock:
            lines = self.lines[:self._count()]
            self.page, self.height = max(height - 2, 1), height
            self.offset = min(self.offset, max(len(lines) - height, 0))
            end = len(lines) - self.offset
            self.top = max(end - height, 0)
            shown = lines[self.top:end]
            sel, query, found = self._ordered(), self.query.lower(), self.found
        out = []
        for n, line in enumerate(shown, self.top):
            frags = self._parse(line)
            if query:
                text = "".join(t for _, t in frags).lower()
                at = text.find(query)
                while at >= 0:
                    start = get_cwidth(text[:at])
                    current = found == (n, start)
                    frags = highlight(frags, start, start + get_cwidth(query),
                                      " class:search.current" if current else " class:search")
                    at = text.find(query, at + len(query))
            if sel and sel[0][0] <= n <= sel[1][0]:
                frags = highlight(frags, sel[0][1] if n == sel[0][0] else 0,
                                  sel[1][1] if n == sel[1][0] else 10**6)
            out.append(frags)
        if self.offset and out:
            out[-1] = [("class:dim", f"  ↓ {self.offset} newer lines · scroll down, PgDn or End")]
        return out

    def plain(self, n: int) -> str:
        return "".join(t for _, t in self._parse(self.lines[n]))

    def show_line(self, line: int, row: int = 0) -> None:
        """Scroll so that log line *line* is on the pane's row *row* (as far as the log goes)."""
        with self.lock:
            height = self.height or 20
            self.offset = max(0, self._count() - (line - row) - height)
        self.on_change()

    def bottom(self) -> None:
        with self.lock:
            self.offset = 0
        self.on_change()

    # ---- Ctrl-F, and moving between your messages -------------------------------------------------------------- #
    def search(self, query: str, step: int = 0) -> tuple[int, int]:
        """Mark *query* everywhere and scroll to a match: the one moved to last while it still matches (as more is
        typed), else the nearest above it (*step* -1, as `less` searches up a log read from its end) or below it
        (+1). From the newest output at first; at either end it goes round. Returns (which match, how many)."""
        with self.lock:
            self.query = query
            q = query.lower()
            hits: list[Pos] = []
            if q:
                for n in range(self._count()):
                    text = self.plain(n).lower()
                    at = text.find(q)
                    while at >= 0:
                        hits.append((n, get_cwidth(text[:at])))
                        at = text.find(q, at + len(q))
            if not hits:
                self.found = None
                self.on_change()
                return 0, 0
            here = self.found or (self._count(), 0)
            if step == 0 and here in hits:
                pick = hits.index(here)
            elif step <= 0:
                before = [i for i, h in enumerate(hits) if h < here]
                pick = before[-1] if before else len(hits) - 1
            else:
                after = [i for i, h in enumerate(hits) if h > here]
                pick = after[0] if after else 0
            self.found = hits[pick]
        self.show_line(self.found[0], max((self.height or 20) // 2 - 1, 0))
        return pick + 1, len(hits)

    def end_search(self) -> None:
        with self.lock:
            self.query, self.found = "", None
        self.on_change()

    def to_mark(self, step: int) -> bool:
        """Scroll to the start of your message before (*step* -1) or after (+1) the one at the top of the pane; past
        the last one, to the newest output. False when there is none that way."""
        with self.lock:
            marks, top = sorted(self.marks()), self.top           # the pane's first line, as last drawn
        ahead = [m for m in marks if m < top] if step < 0 else [m for m in marks if m > top]
        if not ahead:
            if step > 0 and self.offset:
                self.bottom()
                return True
            return False
        self.show_line(ahead[-1] if step < 0 else ahead[0])
        return True

    def _parse(self, line: str) -> Fragments:
        if line not in self._parsed:
            if len(self._parsed) > 5000:
                self._parsed.clear()
            text = OSC.sub("", line.rsplit("\r", 1)[-1])     # prompt_toolkit's ANSI reads no OSC: its words stay
            self._parsed[line] = [(st, t) for st, t, *_ in to_formatted_text(ANSI(text))]
        return self._parsed[line]

    # ---- selection -------------------------------------------------------------------------------------------- #
    def _ordered(self) -> tuple[Pos, Pos] | None:
        if not self.sel or self.sel[0] == self.sel[1]:
            return None
        return (min(self.sel), max(self.sel))

    def press(self, row: int, col: int) -> None:
        with self.lock:
            at = (self.top + row, col)
            last, self._pressed = self._pressed, (time.time(), at)
            self.sel = (at, at)
            if self._pressed[0] - last[0] < 0.4 and last[1] == at and at[0] < len(self.lines):
                text = self.plain(at[0])               # a double click: the word under it
                for m in WORD.finditer(text):
                    start = get_cwidth(text[:m.start()])
                    end = start + get_cwidth(m.group(0))
                    if start <= col < end:
                        self.sel = ((at[0], start), (at[0], end))
                        break
        self.on_change()

    def drag(self, row: int, col: int) -> None:
        with self.lock:
            if self.sel is None:
                return
            if row <= 0 and self.top > 0:                       # at an edge, the log scrolls under the drag
                self.offset += 1
            elif row >= self.height - 1 and self.offset:
                self.offset -= 1
            self.sel = (self.sel[0], (self.top + max(0, min(row, self.height - 1)), col))
        self.on_change()

    def release(self) -> None:
        text = self.selected()
        if text:
            self.on_copy(text)
        else:
            with self.lock:
                self.sel = None
        self.on_change()

    def selected(self) -> str:
        with self.lock:
            sel = self._ordered()
            if not sel:
                return ""
            lines = self.lines[sel[0][0]:sel[1][0] + 1]
        out = []
        for n, line in enumerate(lines, sel[0][0]):
            text = "".join(t for _, t in self._parse(line))
            mark = GUTTER.match(text)                  # the thread beside the text is not part of it
            start = max(sel[0][1] if n == sel[0][0] else 0, mark.end() if mark else 0)
            out.append(cells(text, start, sel[1][1] if n == sel[1][0] else 10**6).rstrip())
        return textwrap.dedent("\n".join(out)) if len(out) > 1 else "\n".join(out)

    def window(self) -> Window:
        return Window(LogControl(self), wrap_lines=False)


def cells(text: str, start: int, end: int) -> str:
    """The characters of *text* that sit in terminal cells start..end (end not included)."""
    out, col = [], 0
    for ch in text:
        if start <= col < end:
            out.append(ch)
        col += get_cwidth(ch)
    return "".join(out)


def highlight(frags: Fragments, start: int, end: int, mark: str = " reverse") -> Fragments:
    """*frags* with cells start..end shown reversed (a selection), or in the style *mark* (a match)."""
    out: Fragments = []
    col = 0
    for st, text in frags:
        for ch in text:
            out.append((st + mark if start <= col < end else st, ch))
            col += get_cwidth(ch)
    return out


class LogConsole:
    """Wraps the session's rich Console on the full screen: every print is kept, with the log line it starts on, so
    the log can be drawn again from any print on: all of it at a new width, or from a block that changed (a run of
    commands growing, then folding into its summary line)."""

    def __init__(self, console: Any, log: ScreenLog) -> None:
        self.console, self.log = console, log
        self.blocks: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.starts: list[int] = []
        self.lock = threading.RLock()
        original = console.print

        def print_(*objects: Any, **kwargs: Any) -> None:
            with self.lock:
                n = len(self.blocks)
                self.blocks.append((objects, kwargs))
                self.starts.append(log.mark())
                original(*objects, **kwargs)
                for obj in objects:
                    if hasattr(obj, "bind"):
                        obj.bind(lambda n=n: self.redraw_from(n))
        self.print = original
        console.print = print_
        log.on_width = self.reflow
        log.marks = self.marks

    def clear(self) -> None:
        with self.lock:
            self.blocks, self.starts = [], []
            self.log.splice(0, "", whole=True)

    def mark(self) -> int:
        """The print the next one will be, for drop_from."""
        with self.lock:
            return len(self.blocks)

    def drop_from(self, n: int) -> None:
        """Take every print from *n* on off the screen: the part of a reply a cut connection left, before the
        retry writes the reply again."""
        with self.lock:
            if n >= len(self.blocks):
                return
            line = self.starts[n]
            del self.blocks[n:], self.starts[n:]
            self.log.splice(line, "")

    def marks(self) -> list[int]:
        """The log lines your messages start on."""
        with self.lock:
            return [self.starts[i] for i, (objects, _) in enumerate(self.blocks)
                    if any(getattr(o, "tag", "") == "user" for o in objects)]

    def reflow(self, width: int, force: bool = False) -> None:
        """Draw it all again at a new *width*. While scrolled back the print at the top of the pane stays there (a
        resize jumped to the newest output); ctrl+o (*force*) shows the newest."""
        with self.lock:
            if width == self.console.width and not force:
                return
            self.console.width = width
            anchor = None
            if self.log.offset and not force and self.starts:
                top = self.log.top
                n = max((i for i, start in enumerate(self.starts) if start <= top), default=0)
                anchor = (n, top - self.starts[n])
            self.redraw_from(0)
            if anchor is not None:
                n, within = anchor
                end = self.starts[n + 1] if n + 1 < len(self.starts) else self.log._count()
                self.log.show_line(min(self.starts[n] + within, max(end - 1, self.starts[n])))

    def redraw_from(self, n: int, *, preserve_view: bool = False) -> None:
        with self.lock:
            if n >= len(self.blocks):
                return
            texts = []
            for objects, kwargs in self.blocks[n:]:
                with self.console.capture() as cap:
                    self.print(*objects, **kwargs)
                texts.append(cap.get())
            line = self.starts[n]
            for i, text in enumerate(texts):
                self.starts[n + i] = line
                line += text.count("\n")
            self.log.splice(self.starts[n], "".join(texts), whole=n == 0 and not preserve_view)


class LogControl(UIControl):
    def __init__(self, log: ScreenLog) -> None:
        self.log = log

    def create_content(self, width: int, height: int) -> UIContent:
        if width != self.log.width:
            self.log.width = width
            self.log.on_width(width)
        lines = self.log.view(height)
        return UIContent(get_line=lambda i: lines[i], line_count=len(lines))

    def mouse_handler(self, mouse_event: MouseEvent) -> Any:
        kind, at = mouse_event.event_type, mouse_event.position
        if kind == MouseEventType.SCROLL_UP:
            self.log.scroll(3)
        elif kind == MouseEventType.SCROLL_DOWN:
            self.log.scroll(-3)
        elif kind == MouseEventType.MOUSE_DOWN and mouse_event.button == MouseButton.LEFT:
            self.log.press(at.y, at.x)
        elif kind == MouseEventType.MOUSE_MOVE and mouse_event.button == MouseButton.LEFT:
            self.log.drag(at.y, at.x)
        elif kind == MouseEventType.MOUSE_UP:
            self.log.release()
        else:
            return NotImplemented
        return None

    def is_focusable(self) -> bool:
        return False


def copy_to_clipboard(text: str, output: Any) -> None:
    """pbcopy, xclip or wl-copy when there is one; otherwise OSC 52, which asks the terminal itself (also over ssh)."""
    import base64
    import shutil
    import subprocess
    for cmd in (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"]):
        if shutil.which(cmd[0]) and not os.environ.get("SSH_CONNECTION"):
            try:
                subprocess.run(cmd, input=text.encode(), timeout=2, check=True)
                return
            except (OSError, subprocess.SubprocessError):
                break
    output.write_raw("\x1b]52;c;" + base64.b64encode(text.encode()).decode() + "\x07")
    output.flush()


class ShellMark(Processor):
    """In shell mode the `!` (or `!!`) the input starts with is the prompt: coloured, and set off from the command
    by a space where the `› ` was. Drawn after a mark of its own as well, it read "! !ls"."""

    def apply_transformation(self, ti: TransformationInput) -> Transformation:
        text = ti.document.text
        if ti.lineno != 0 or not text.startswith("!"):
            return Transformation(ti.fragments)
        n = 2 if text.startswith("!!") else 1
        frags = explode_text_fragments(ti.fragments)
        return Transformation([("class:prompt.shell", "!" * n + " ")] + list(frags[n:]),
                              source_to_display=lambda i: i if i < n else i + 1,
                              display_to_source=lambda i: min(i, n) if i <= n else i - 1)


def editor_command(path: str, text: str) -> list[str]:
    """$VISUAL or $EDITOR (else nano or vi) on *path*, told to put the cursor at the end of *text* where its
    command line takes a place to start at: going on from where the input left off."""
    import shlex
    import shutil
    raw = os.environ.get("VISUAL") or os.environ.get("EDITOR") or ("nano" if shutil.which("nano") else "vi")
    argv = shlex.split(raw) or ["vi"]
    lines = text.split("\n")
    line, col = len(lines), len(lines[-1]) + 1
    found = shutil.which(argv[0])
    # by what it is: macOS's nano is pico under another name, and takes a line but no column
    name = os.path.basename(os.path.realpath(found) if found else argv[0]).split(".")[0]   # vim.basic is vim
    if name in ("vim", "nvim", "gvim", "mvim"):
        argv.append("+normal! G$")
    elif name in ("vi", "nvi", "pico"):
        argv.append(f"+{line}")
    elif name in ("nano", "rnano"):
        argv.append(f"+{line},{col}")
    elif name in ("emacs", "emacsclient", "micro"):
        argv.append(f"+{line}:{col}")
    return argv + [path]


class InputBuffer(Buffer):
    """Collapsed pastes and images are single editable units, including vi edits and the kill ring."""

    _restoring = False

    def span(self, start: int, end: int) -> tuple[int, int]:
        for token in PLACEHOLDER.finditer(self.text):
            if start == end and token.start() < start < token.end():
                return token.end(), token.end()
            if start < token.end() and end > token.start():
                start, end = min(start, token.start()), max(end, token.end())
        return start, end

    def set_document(self, value: Document, bypass_readonly: bool = False) -> None:
        old, new = self.text, value.text
        if not self._restoring and old != new and PLACEHOLDER.search(old):
            start = 0
            while start < min(len(old), len(new)) and old[start] == new[start]:
                start += 1
            end, tail = len(old), len(new)
            while end > start and tail > start and old[end - 1] == new[tail - 1]:
                end, tail = end - 1, tail - 1
            left, right = self.span(start, end)
            if (left, right) != (start, end):
                replacement = new[start:tail]
                text = old[:left] + replacement + old[right:]
                cursor = value.cursor_position
                cursor = (cursor + len(text) - len(new) if cursor > tail else
                          left + len(replacement) if cursor >= start else min(cursor, left))
                value = Document(text, max(0, min(cursor, len(text))))
        super().set_document(value, bypass_readonly=bypass_readonly)

    @Buffer.text.setter
    def text(self, value: str) -> None:
        self.set_document(Document(value, min(self.cursor_position, len(value))))

    def restore_document(self, value: Document) -> None:
        """Known complete input (history, an editor or a returned message) is not a partial token edit."""
        super().set_document(value)

    def insert_text(self, data: str, overwrite: bool = False, move_cursor: bool = True,
                    fire_event: bool = True) -> None:
        if overwrite:
            super().insert_text(data, overwrite=True, move_cursor=move_cursor, fire_event=fire_event)
            return
        self.cursor_position, _ = self.span(self.cursor_position, self.cursor_position)
        self._restoring = True
        try:
            super().insert_text(data, move_cursor=move_cursor, fire_event=fire_event)
        finally:
            self._restoring = False

    def paste_clipboard_data(self, data: ClipboardData, paste_mode: PasteMode = PasteMode.EMACS,
                             count: int = 1) -> None:
        original = self.document
        if data.type == SelectionType.CHARACTERS:
            pos = min(len(self.text), self.cursor_position + (paste_mode == PasteMode.VI_AFTER))
            pos, _ = self.span(pos, pos)
            text = self.text[:pos] + data.text * count + self.text[pos:]
            cursor = pos + len(data.text) * count - (paste_mode != PasteMode.EMACS)
            self.restore_document(Document(text, max(0, cursor)))
        else:
            self.restore_document(original.paste_clipboard_data(data, paste_mode=paste_mode, count=count))
        self.document_before_paste = original

    def undo(self) -> None:
        self._restoring = True
        try:
            super().undo()
        finally:
            self._restoring = False

    def redo(self) -> None:
        self._restoring = True
        try:
            super().redo()
        finally:
            self._restoring = False

    def cut_tokens(self, document: Document) -> tuple[Document, ClipboardData]:
        ranges = list(document.selection_ranges())
        if not any(self.span(start, end) != (start, end) for start, end in ranges if start != end):
            return document.cut_selection()
        remaining, copied, last = [], [], 0
        for start, end in ranges:
            start, end = self.span(start, end) if start != end else (start, end)
            remaining.append(self.text[last:start])
            copied.append(self.text[start:end])
            last = end
        remaining.append(self.text[last:])
        kind = document.selection.type
        text = "\n".join(copied)
        if kind == SelectionType.LINES:
            text = text.removesuffix("\n")
        start, _ = self.span(*ranges[0])
        return Document("".join(remaining), start), ClipboardData(text, kind)

    def copy_selection(self, _cut: bool = False) -> ClipboardData:
        document, data = self.cut_tokens(self.document)
        if _cut:
            self.restore_document(document)
        self.selection_state = None
        return data

    def delete_before_cursor(self, count: int = 1) -> str:
        if count <= 0:
            return ""
        start, end = self.span(max(0, self.cursor_position - count), self.cursor_position)
        deleted = self.text[start:end]
        self.restore_document(Document(self.text[:start] + self.text[end:], start))
        return deleted

    def delete(self, count: int = 1) -> str:
        if count <= 0:
            return ""
        start, end = self.span(self.cursor_position, min(len(self.text), self.cursor_position + count))
        deleted = self.text[start:end]
        self.restore_document(Document(self.text[:start] + self.text[end:], start))
        return deleted


class InputArea:
    """One Application, run once per message: `read()` returns the text when Enter sends it."""

    def __init__(self, host: Host, *, commands: dict[str, str], files: Any, history: History, style: Any,
                 needs_arg: set[str] = frozenset(), input: Any = None, output: Any = None,
                 log: "ScreenLog | None" = None, vim: bool = False) -> None:
        self.host, self.commands, self.files, self.needs_arg = host, commands, files, needs_arg
        self.buffer = InputBuffer(history=history, multiline=True, on_text_changed=lambda _: self._text_changed())
        self.find = Buffer(multiline=False, on_text_changed=lambda _: self._find_changed())   # Ctrl-F's query
        self.finding: str | None = None        # Ctrl-F: "typing" the query, or "moving" between its matches
        self.found = (0, 0)                    # (which match, how many)
        self.left = ""                         # what was in the input when Ctrl-R left it
        self.last_ctrl_d = 0.0
        self.menu: list[tuple[str, str, str]] = []      # (text to insert, label, description)
        self.menu_at = 0
        self.menu_closed = False
        self.help = False
        self.help_page = 0
        self.flash_text, self.flash_until = "", 0.0
        self.last_ctrl_c = 0.0
        self.last_esc = 0.0
        self.slam: meter.Slam | None = None
        self.bar_origin = (0, 12)                          # where the footer's bar is: (column, cells)
        self.bar_kind = "wide"                             # meter.KINDS
        self.log = log
        self.app = Application(layout=Layout(self._layout() if log is None else HSplit([log.window(), self._layout()]),
                                             focused_element=self.input_window),
                               key_bindings=self._bindings(), style=style, erase_when_done=log is None,
                               full_screen=log is not None, refresh_interval=0.12, input=input, output=output,
                               mouse_support=Condition(lambda: log is not None and mouse_capture[0]),
                               editing_mode=EditingMode.VI if vim else EditingMode.EMACS)
        if log is not None:
            hold_screen(self.app)

            def copied(text: str) -> None:
                copy_to_clipboard(text, self.app.output)
                self.flash(f"Copied {len(text)} characters", 2.0)
            log.on_copy = copied
        self.app.ttimeoutlen = 0.1            # a lone Esc acts at once; Esc then Enter still adds a line
        self.app.timeoutlen = 0.15            # (Esc is also the start of Esc-Enter: wait for that only briefly)
        threading.Thread(target=self._animate, daemon=True).start()

    def _animate(self) -> None:
        """While the model works the activity line's light moves: redraw it often enough to look smooth."""
        while True:
            if self.host.busy and self.app.is_running:
                self.app.invalidate()
                time.sleep(1 / 30)
            else:
                time.sleep(0.1)

    # ---- state ------------------------------------------------------------------------------------------------- #
    def read(self, prefill: str = "") -> str:
        self.buffer.reset(Document(prefill, len(prefill)))
        self.menu_closed, self.help = False, False
        self._text_changed()
        if self.finding:
            self.end_find()
        if self.log is not None:
            self.log.offset = 0                # back to the newest output
        return self.app.run()

    @property
    def vim(self) -> bool:
        return self.app.editing_mode == EditingMode.VI

    def set_vim(self, on: bool) -> None:
        self.app.editing_mode = EditingMode.VI if on else EditingMode.EMACS
        self.app.vi_state.input_mode = InputMode.INSERT

    # ---- Ctrl-F: search what is on the full screen ----------------------------------------------------------- #
    def start_find(self) -> None:
        if self.log is None:
            self.flash("Search works on the full screen; scroll the terminal back instead", 2.0)
            return
        self.finding = "typing"
        self.find.reset()
        self.found = (0, 0)
        self.app.layout.focus(self.find)

    def _find_changed(self) -> None:
        if self.finding and self.log is not None:
            self.finding = "typing"
            self.found = self.log.search(self.find.text)

    def step_find(self, step: int) -> None:
        if self.log is not None and self.find.text:
            self.found = self.log.search(self.find.text, step)

    def end_find(self) -> None:
        """Esc: the marks go; the log stays where the search left it (End or PgDn goes back to the newest)."""
        self.finding = None
        if self.log is not None:
            self.log.end_search()
        try:
            self.app.layout.focus(self.buffer)
        except ValueError:                     # not on the screen (a test without one)
            pass

    def edit_in_editor(self) -> None:
        """Ctrl-G: the message in $VISUAL or $EDITOR, the cursor at its end where the editor takes a line; what is
        saved comes back into the input to read over and send. On the full screen the editor draws on the terminal's
        own screen; it is taken back after, and drawn whole (nano left a blank page until Ctrl-L)."""
        import shlex
        import subprocess
        import tempfile
        from prompt_toolkit.application import run_in_terminal

        expand = getattr(self.host, "expand_pastes", lambda text: text)
        text = expand(self.buffer.text)
        fd, path = tempfile.mkstemp(prefix="freehand-", suffix=".md")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        argv = editor_command(path, text)
        out = self.app.output

        def run() -> int | None:
            try:
                return subprocess.call(argv)
            except OSError:
                return None
            finally:
                if self.log is not None:
                    out.write_raw("\x1b[?1049h\x1b[2J")   # back to the full screen, whichever screen the editor left
                    out.flush()

        async def edit() -> None:
            try:
                code = await run_in_terminal(run, in_executor=True)
                if code is None:
                    self.flash(f"Could not start the editor {shlex.join(argv[:1])}: set $VISUAL or $EDITOR", 4.0)
                elif code == 0:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        new = f.read()
                    new = new[:-1] if new.endswith("\n") else new
                    self.buffer.restore_document(Document(new, len(new)))
            finally:
                os.unlink(path)
                self.app.renderer.clear()
                self.app.invalidate()
        self.app.create_background_task(edit())

    def play_slam(self, before: float, after: float, note: str = "", by_model: bool = True,
                  on_done: Callable[[], None] | None = None) -> None:
        """Animate the context bar from `before` to `after` (shares of the window), redrawing at the slam's rate;
        `on_done` runs as the stage closes, also when it is cut short."""
        slam = self.slam = meter.Slam(before, after, note, by_model=by_model)

        def tick() -> None:
            try:
                while self.slam is slam and not slam.done():
                    self.app.invalidate()
                    time.sleep(1 / meter.REFRESH)
            finally:
                if on_done:
                    on_done()
                if self.slam is slam:
                    self.slam = None
                self.app.invalidate()
        threading.Thread(target=tick, daemon=True).start()

    def clear_input(self) -> None:
        """Esc Esc or Ctrl-C on what is typed: cleared, not lost; ↑ brings it back, as it does a sent message."""
        self.buffer.history.append_string(self.buffer.text)
        self.buffer.reset()
        self.flash("Cleared · ↑ brings it back", 2.0)

    def give_back(self, text: str) -> None:
        """From the working thread: put *text* in the input, before whatever is being typed there."""
        def put() -> None:
            typed = self.buffer.text
            joined = text + ("\n\n" + typed if typed.strip() else "")
            self.buffer.restore_document(Document(joined, len(text)))
            self.app.invalidate()
        loop = getattr(self.app, "loop", None)
        if self.app.is_running and loop is not None:
            loop.call_soon_threadsafe(put)
        else:
            put()

    def flash(self, text: str, seconds: float = 4.0) -> None:
        self.flash_text, self.flash_until = text, time.time() + seconds
        self.app.invalidate()

    def shell_mode(self) -> bool:
        return self.buffer.text.startswith("!")

    def _text_changed(self) -> None:
        self.menu_closed = False
        self.help = False
        self.menu, self.menu_at = self._suggest(self.buffer.document.text_before_cursor), 0

    def _suggest(self, before: str) -> list[tuple[str, str, str]]:
        if before.startswith("/") and " " not in before and "\n" not in before:
            starts = [c for c in self.commands if c.startswith(before)]
            inside = [c for c in self.commands if before[1:] and before[1:] in c[1:] and c not in starts]
            return [(c, c, self.commands[c]) for c in starts + inside]
        word = before.split()[-1] if before and not before[-1].isspace() else ""
        if word.startswith("@") and self.files is not None:
            # a folder goes in without the space after it, and the menu stays open on what is inside it
            return [("@" + p + ("" if p.endswith("/") else " "), p, "folder" if p.endswith("/") else "")
                    for p in self.files.matches(word[1:], 30)]
        return []

    def menu_visible(self) -> bool:
        return bool(self.menu) and not self.menu_closed

    def _accept_menu(self) -> str:
        insert = self.menu[self.menu_at][0]
        before = self.buffer.document.text_before_cursor
        token = before if insert.startswith("/") else before.split()[-1]
        self.buffer.delete_before_cursor(len(token))
        self.buffer.insert_text(insert)
        self.menu_closed = not insert.endswith("/")
        return insert

    def _submit(self) -> None:
        text = self.buffer.text
        if text.strip():
            # what a placeholder stands for: recalled later, "[Pasted text #1 +60 lines]" pointed at nothing
            keep = getattr(self.host, "for_history", None)
            kept = keep(text) if keep else text
            strings = self.buffer.history.get_strings()
            if kept.strip() and (not strings or strings[-1] != kept):
                self.buffer.history.append_string(kept)
        self.app.exit(result=text)

    def _placeholder(self, before: bool) -> tuple[int, int] | None:
        """The span of the paste or image placeholder that Backspace (*before* the cursor) or Delete would cut."""
        doc = self.buffer.document
        pos = doc.cursor_position
        for m in PLACEHOLDER.finditer(doc.text):
            if (m.start() < pos <= m.end()) if before else (m.start() <= pos < m.end()):
                return m.span()
        return None

    # ---- keys -------------------------------------------------------------------------------------------------- #
    def _bindings(self) -> KeyBindings:
        kb = KeyBindings()
        menu = Condition(self.menu_visible)
        empty = Condition(lambda: not self.buffer.text)
        finding = Condition(lambda: self.finding is not None)
        moving = Condition(lambda: self.finding == "moving")
        helping = Condition(lambda: self.help)
        typing = ~finding                                   # the message input has the keys
        operator = create_operator_decorator(kb)

        def token_operator(action: str, registered: bool) -> None:
            keys = ('"', Keys.Any, action) if registered else (action,)
            tokens = typing & Condition(lambda: bool(PLACEHOLDER.search(self.buffer.text)))

            @operator(*keys, filter=tokens)
            def apply(event: Any, text_object: Any, register: str | None = None) -> None:
                # Vi builds its own selection instead of calling Buffer.cut_selection.
                start, end = text_object.operator_range(self.buffer.document)
                start, end = start + self.buffer.cursor_position, end + self.buffer.cursor_position
                if text_object.type != TextObjectType.LINEWISE:
                    end -= 1
                selection = SelectionState(start, text_object.selection_type)
                document, data = self.buffer.cut_tokens(Document(self.buffer.text, end, selection))
                if action != "y":
                    self.buffer.restore_document(document)
                if data.text:
                    if registered:
                        name = register if register is not None else event.key_sequence[1].data
                        if name in vi_register_names:
                            event.app.vi_state.named_registers[name] = data
                    else:
                        event.app.clipboard.set_data(data)
                if action == "c":
                    event.app.vi_state.input_mode = InputMode.INSERT

            if registered:
                @kb.add(*keys, filter=tokens & vi_navigation_mode & ~vi_waiting_for_text_object_mode)
                def begin(event: Any) -> None:
                    # The following motion has a different key sequence; keep the chosen register here.
                    name = event.key_sequence[1].data
                    event.app.vi_state.operator_func = lambda ev, obj: apply(ev, obj, name)
                    event.app.vi_state.operator_arg = event.arg

        for action in ("d", "c", "y"):
            token_operator(action, False)
            token_operator(action, True)
        scrolled = Condition(lambda: self.log is not None and self.log.offset > 0)
        # vi: Esc in insert mode goes to normal mode, as in vi; in normal mode it does what Esc does here
        vi_insert = Condition(lambda: self.vim and self.app.vi_state.input_mode == InputMode.INSERT)

        @kb.add("enter", filter=menu & typing)
        def _(event: Any) -> None:
            insert = self.menu[self.menu_at][0]
            if insert.startswith("/"):
                if insert in self.needs_arg:
                    self._accept_menu()
                    self.buffer.insert_text(" ")
                    return
                self._accept_menu()
                self._submit()
            else:
                self._accept_menu()

        @kb.add("enter", filter=~menu & typing)
        def _(event: Any) -> None:
            if self.buffer.document.text_before_cursor.endswith("\\"):   # a backslash before the cursor: a new line
                self.buffer.delete_before_cursor(1)
                self.buffer.insert_text("\n")
            else:
                self._submit()

        @kb.add("tab", filter=menu & typing)
        def _(event: Any) -> None:
            self._accept_menu()

        # with messages queued while the model works, ↑ on an empty input takes the last one back
        taking = Condition(lambda: self.host.busy and bool(getattr(self.host, "queued", None)))

        @kb.add("up", filter=~menu & empty & taking & typing)
        def _(event: Any) -> None:
            text = self.host.take_back()
            if text is None:
                self.flash("The model has read it already", 2.0)
            else:
                self.buffer.document = Document(text, len(text))

        @kb.add("up", filter=menu & typing)
        @kb.add("c-p", filter=menu & typing)
        def _(event: Any) -> None:
            self.menu_at = (self.menu_at - 1) % len(self.menu)

        @kb.add("down", filter=menu & typing)
        @kb.add("c-n", filter=menu & typing)
        def _(event: Any) -> None:
            self.menu_at = (self.menu_at + 1) % len(self.menu)

        @kb.add("up", filter=~menu & ~(empty & taking) & typing & ~helping)
        def _(event: Any) -> None:
            self.buffer.auto_up(count=event.arg)

        @kb.add("down", filter=~menu & typing & ~helping)
        def _(event: Any) -> None:
            self.buffer.auto_down(count=event.arg)

        @kb.add("escape", "enter", filter=typing)
        @kb.add("c-j", filter=typing)
        def _(event: Any) -> None:
            self.buffer.insert_text("\n")

        # a paste or an image stands in the input as one placeholder: Backspace or Delete takes it out whole (cut
        # in part, its text went to the model as it stood)
        @kb.add("backspace", filter=typing & Condition(lambda: self._placeholder(True) is not None))
        @kb.add("delete", filter=typing & Condition(lambda: self._placeholder(False) is not None))
        def _(event: Any) -> None:
            start, end = self._placeholder(event.key_sequence[0].key == Keys.ControlH) or (0, 0)
            text = self.buffer.text
            self.buffer.restore_document(Document(text[:start] + text[end:], start))

        @kb.add("c-z")
        def _(event: Any) -> None:
            # to the shell, as every terminal program goes (`fg` brings it back); it put a ^Z in the input
            if hasattr(__import__("signal"), "SIGTSTP"):
                event.app.suspend_to_background()

        @kb.add("c-g", filter=~menu & typing)
        @kb.add("c-x", "c-e", filter=~menu & typing)
        def _(event: Any) -> None:
            # edit a long message in $VISUAL or $EDITOR; what is saved comes back to send
            self.edit_in_editor()

        @kb.add("escape", filter=typing & ~vi_insert)
        def _(event: Any) -> None:
            if self.menu_visible():
                self.menu_closed = True
            elif self.help:
                self.help = False
            elif self.host.busy:
                self.host.interrupt()
            elif time.time() - self.last_esc < 1.0:      # Esc Esc: clear the input, or rewind
                self.last_esc = 0.0
                if self.buffer.text:
                    self.clear_input()
                else:
                    self.app.exit(result=REWIND)
            else:
                self.last_esc = time.time()
                self.flash("Esc again to clear the input" if self.buffer.text else "Esc again to rewind", 1.0)

        @kb.add("c-r", filter=~menu & typing)
        def _(event: Any) -> None:
            # also while the model works: looking through what was sent changes nothing it is doing
            self.left = self.buffer.text
            self.app.exit(result=HISTORY)

        @kb.add("escape", "p", filter=typing)
        @kb.add("escape", "P", filter=typing)
        def _(event: Any) -> None:
            if self.host.busy:
                self.flash("Alt-P switches the model once it is done (esc stops it)", 2.0)
            else:
                self.left = self.buffer.text
                self.app.exit(result=MODEL)

        @kb.add("c-c")
        def _(event: Any) -> None:
            if self.finding:
                self.end_find()
            elif self.host.busy:
                self.host.interrupt()
            elif self.buffer.text:
                self.clear_input()
            elif time.time() - self.last_ctrl_c < 1.5:
                self.app.exit(exception=EOFError())
            else:
                self.last_ctrl_c = time.time()
                self.flash("Press Ctrl-C again to quit", 1.5)

        @kb.add("c-d", filter=typing)
        def _(event: Any) -> None:
            if self.buffer.text:
                self.buffer.delete(1)
            elif self.host.busy and time.time() - self.last_ctrl_d > 3.0:
                # said here, not in the conversation: it is about this key, not about the work
                self.last_ctrl_d = time.time()
                self.flash("The model is working: Esc stops the turn; Ctrl-D again stops it and quits", 3.0)
            else:
                self.app.exit(exception=EOFError())

        @kb.add("?", filter=empty & typing & ~Condition(lambda: self.vim and not vi_insert()))
        def _(event: Any) -> None:
            self.help = not self.help
            self.help_page = 0

        @kb.add("up", filter=helping)
        def _(event: Any) -> None:
            self.help_page = max(0, self.help_page - 1)

        @kb.add("down", filter=helping)
        def _(event: Any) -> None:
            self.help_page += 1

        @kb.add("c-v", filter=typing)
        def _(event: Any) -> None:
            token = self.host.paste_image()
            if token:
                self.buffer.insert_text(token)

        @kb.add("c-o")
        def _(event: Any) -> None:
            self.host.expand_last()

        @kb.add("c-l")
        def _(event: Any) -> None:
            event.app.renderer.clear()                  # whatever drew over the screen (a crash, another program)
            event.app.invalidate()

        @kb.add("pageup")
        def _(event: Any) -> None:
            if self.help:
                self.help_page = max(0, self.help_page - 1)
            elif self.log is not None:
                self.log.scroll(self.log.page)

        @kb.add("pagedown")
        def _(event: Any) -> None:
            if self.help:
                self.help_page += 1
            elif self.log is not None:
                self.log.scroll(-self.log.page)

        @kb.add("end", filter=scrolled)
        @kb.add("c-end", filter=scrolled)
        def _(event: Any) -> None:
            self.log.bottom()                           # type: ignore[union-attr]

        @kb.add("escape", "up")
        @kb.add("c-up")
        def _(event: Any) -> None:
            if self.log is not None and not self.log.to_mark(-1):
                self.flash("No earlier message of yours", 1.5)

        @kb.add("escape", "down")
        @kb.add("c-down")
        def _(event: Any) -> None:
            if self.log is not None:
                self.log.to_mark(1)

        # ---- Ctrl-F -------------------------------------------------------------------------------------------- #
        @kb.add("c-f", filter=~finding)
        def _(event: Any) -> None:
            self.start_find()

        @kb.add("c-f", filter=finding)
        @kb.add("enter", filter=finding)
        @kb.add("up", filter=finding)
        @kb.add("c-p", filter=finding)
        @kb.add("n", filter=moving)
        def _(event: Any) -> None:
            self.finding = "moving"                     # n and N move from here on, as in less
            self.step_find(-1)

        @kb.add("down", filter=finding)
        @kb.add("c-n", filter=finding)
        @kb.add("N", filter=moving)
        def _(event: Any) -> None:
            self.finding = "moving"
            self.step_find(1)

        @kb.add("escape", filter=finding, eager=True)
        def _(event: Any) -> None:
            self.end_find()

        @kb.add(Keys.BracketedPaste)
        def _(event: Any) -> None:
            if self.finding:
                self.find.insert_text(event.data.replace("\n", " "))
                return
            self.buffer.insert_text(self.host.on_paste(event.data.replace("\r\n", "\n").replace("\r", "\n")))

        return kb

    # ---- layout ------------------------------------------------------------------------------------------------ #
    def _layout(self) -> HSplit:
        busy = Condition(lambda: self.host.busy)
        staging = Condition(lambda: self.slam is not None)

        def prefix(line: int, wrap: int) -> Fragments:
            if line == 0 and wrap == 0:                 # in shell mode the typed ! is the mark (ShellMark)
                return [] if self.shell_mode() else [("class:accent.bold", "› ")]
            return [("", "  ")]

        def placeholder() -> Fragments:
            if self.host.busy:
                return [("class:placeholder", "Write to the model; it reads this before its next step")]
            return [("class:placeholder", "Ask anything · / commands · @ files")]

        control = BufferControl(buffer=self.buffer, input_processors=[ConditionalProcessor(
            AfterInput(placeholder), filter=Condition(lambda: not self.buffer.text)), ShellMark()])
        self.input_window = Window(control, height=Dimension(min=1, max=12), wrap_lines=True,
                                   get_line_prefix=prefix, dont_extend_height=True)
        self.find_window = Window(BufferControl(buffer=self.find), height=1,
                                  get_line_prefix=lambda line, wrap: [("class:accent.bold", "⌕ "),
                                                                      ("class:dim", "search: ")])
        finding = Condition(lambda: self.finding is not None)
        rule = lambda: "class:rule.shell" if self.shell_mode() else "class:rule"     # noqa: E731
        return HSplit([
            Window(FormattedTextControl(lambda: [("class:rule", " ┆")] if self.host.busy else []), height=1),
            ConditionalContainer(HSplit([Window(FormattedTextControl(self.host.activity), dont_extend_height=True,
                                                wrap_lines=False),
                                         Window(height=1)]), filter=busy & ~staging),
            ConditionalContainer(Window(FormattedTextControl(self._stage), height=meter.STAGE_ROWS), filter=staging),
            Window(char="─", height=1, style=rule),
            ConditionalContainer(self.input_window, filter=~finding),
            ConditionalContainer(self.find_window, filter=finding),
            Window(char="─", height=1, style=rule),
            ConditionalContainer(Window(FormattedTextControl(self._menu), dont_extend_height=True),
                                 filter=Condition(self.menu_visible)),
            ConditionalContainer(Window(FormattedTextControl(self._help), dont_extend_height=True),
                                 filter=Condition(lambda: self.help and not self.menu_visible())),
            ConditionalContainer(Window(FormattedTextControl(self._footer), height=1),
                                 filter=Condition(lambda: not self.menu_visible() and not self.help)),
        ])

    def _width(self) -> int:
        try:
            return self.app.output.get_size().columns
        except Exception:  # noqa: BLE001
            return 80

    def _menu(self) -> Fragments:
        """The commands or files that match what is typed: the row Enter takes is marked and in the accent."""
        if not self.menu:
            return []
        start = max(0, min(self.menu_at - MENU_ROWS // 2, len(self.menu) - MENU_ROWS))
        rows = self.menu[start:start + MENU_ROWS]
        width = self._width()
        # as wide as the longest label of the whole list, so the descriptions do not shift while it scrolls
        label_w = min(max(get_cwidth(r[1]) for r in self.menu) + 3, 40, max(width - 4, 10))
        out: Fragments = []
        for i, (_, label, desc) in enumerate(rows, start):
            sel = i == self.menu_at
            out.append(("class:suggest.mark", " ❯ ") if sel else ("", "   "))
            out.append(("class:suggest.selected" if sel else "class:suggest", pad(fit(label, label_w - 1), label_w)))
            if desc and width - label_w - 4 >= 12:
                out.append(("class:suggest.desc.selected" if sel else "class:suggest.desc",
                            fit(desc, width - label_w - 4)))
            out.append(("", "\n"))
        if len(self.menu) > MENU_ROWS:
            return out + [("class:dim", f"   {self.menu_at + 1} of {len(self.menu)} · ↑↓ for more")]
        return out[:-1]

    def _help(self) -> Fragments:
        """The shortcuts in as many columns as fit, each key in its own column so the eye can run down them."""
        width = self._width()
        key_w = max(get_cwidth(k) for k, _ in SHORTCUTS) + 1
        what_w = max(get_cwidth(w) for _, w in SHORTCUTS) + 1
        cols = max(1, min(3, (width - 1) // (2 + key_w + what_w)))
        rows = -(-len(SHORTCUTS) // cols)
        lines: list[Fragments] = []
        for r in range(rows):                                   # filled down the columns: related keys stay together
            line: Fragments = []
            for c in range(cols):
                i = c * rows + r
                if i < len(SHORTCUTS):
                    key, what = SHORTCUTS[i]
                    line += [("class:key", "  " + pad(key, key_w)), ("class:dim", pad(what, what_w))]
            lines.append(line)
        available = max(2, _rows(self.app) - 5 - (2 if self.host.busy else 0))
        paged = len(lines) > available
        count = available - 1 if paged else available
        pages = max(1, (len(lines) + count - 1) // count)
        self.help_page = min(self.help_page, pages - 1)
        shown = lines[self.help_page * count:(self.help_page + 1) * count]
        out: Fragments = []
        for line in shown:
            out += line + [("", "\n")]
        if paged:
            out.append(("class:dim", f" {self.help_page + 1}/{pages} · ↑↓ more · esc close"))
        elif out:
            out.pop()
        return out

    def _hints(self) -> Fragments:
        if self.finding:
            which, count = self.found
            got = (f"{which} of {count}" if count else "no match") if self.find.text else "type to search"
            return [("class:accent", got), ("class:dim", " · enter/n older · N newer · esc close")]
        if self.vim and self.app.vi_state.input_mode != InputMode.INSERT:
            return [("class:accent", "-- NORMAL --"), ("class:dim", " · i or a to type")]
        if self.shell_mode():
            return [("class:prompt.shell", "! shell"),
                    ("class:dim", " · the model sees the output · !! keeps it private")]
        if self.host.busy:
            return [("class:dim", "enter queues a message")]
        return [("class:dim", "? for shortcuts")]

    def _footer(self) -> Fragments:
        """The model and a hint on the left; context and cost on the right. A row too short for all of it first
        shortens the bar, then gives things up in this order: the bar (a percentage stays), the cost, the hint, the
        rest of the right side. Something just said (a flash) takes the hint's place and is never given up. While a
        slam plays the bar is up on the stage, so its place here stays empty."""
        width = self._width()
        model, level, tail = self.host.footer_parts()
        flash = time.time() < self.flash_until
        hint: Fragments = [("class:flash", self.flash_text)] if flash and not self.finding else self._hints()
        flash = flash or bool(self.finding)                 # the search's count is never given up either
        pieces = [t for t in tail.split(" · ") if t]
        cost = [t for t in pieces if "$" in t]
        box = [t for t in pieces if "$" not in t]
        size = lambda frags: sum(get_cwidth(t) for _, t in frags)            # noqa: E731
        nominal = meter.bar_width(width, self.bar_kind) if level is not None else 0

        def build(n: int, with_cost: bool, with_hint: bool, with_box: bool) -> tuple[Fragments, Fragments, int, str]:
            label = "context " if n else f"{round(level * 100)}% context" if level is not None else ""
            right: Fragments = [("class:dim", label)] if label else []
            if n:
                cells = meter.footer(level or 0.0, n, self.host.palette, self.bar_kind)
                right += [("", " " * len(cells))] if self.slam else [(c.style(), c.ch) for c in cells]
            for text in (cost if with_cost else []) + (box if with_box else []):
                right.append(("class:dim", ("   " if right else "") + text))
            right.append(("", "  "))
            left: Fragments = [("class:dim", "  " + model)] + ([("", "   ")] + hint if with_hint else [])
            return left, right, n, label

        for bar, with_cost, with_hint, with_box in ((True, True, True, True), (False, True, True, True),
                                                    (False, False, True, True), (False, False, flash, True),
                                                    (False, False, flash, False)):
            left, right, n, label = build(nominal if bar else 0, with_cost, with_hint, with_box)
            over = size(left) + size(right) + 2 - width
            if over > 0 and n - over >= BAR_MIN:
                left, right, n, label = build(n - over, with_cost, with_hint, with_box)
                over = 0
            if over <= 0:
                break
        else:                                                   # narrower still: what was just said, or the model
            left, right = ([("", "  ")] + hint if flash else [("class:dim", "  " + fit(model, max(width - 4, 1)))]), []
        self.bar_origin = (max(0, width - size(right)) + get_cwidth(label), n or 12)
        return left + [("", " " * max(0, width - size(left) - size(right)))] + right

    def _stage(self) -> Fragments:
        if not self.slam:
            return []
        rows = meter.stage(self.slam, self._width(), self.host.palette, self.bar_origin, kind=self.bar_kind)
        out: Fragments = []
        for i, row in enumerate(rows):
            if i:
                out.append(("", "\n"))
            out += [(c.style(), c.ch) for c in row]
        return out


# ---- pickers ---------------------------------------------------------------------------------------------------- #
PICKER_ROWS = 10
PICKER_SHORT = 6                                      # rows: a list this short is shown whole, wrapped if need be
PICKER_LABEL = 36                                     # cells: beside labels longer than this, details drift too far


def wrap(text: str, width: int) -> list[str]:
    """*text* in lines of at most *width* cells, broken at spaces where there are some: a command the person is
    asked about has to be readable to its end, however narrow the window."""
    lines, line = [], ""
    for word in text.split(" "):
        while get_cwidth(word) > width:                      # a word longer than the line is cut where the line ends
            room = width - get_cwidth(line) - (1 if line else 0)
            head = cells(word, 0, room) if room > 0 else ""
            lines.append((line + " " if line and head else line) + head)
            line, word = "", word[len(head):]
        if line and get_cwidth(line) + 1 + get_cwidth(word) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    return lines + [line] if line or not lines else lines


def picker_body(title: str, rows: list[tuple[str, str]], shown: list[int], at: int, width: int, *,
                subtitle: str = "", hint: str = "", height: int | None = None) -> Fragments:
    """What a picker draws: the question, what it is about, the rows (the chosen one marked, in the accent, on a
    band) and the keys. A short list is read whole: its labels wrap, and details that do not fit beside them (or
    would sit far from a short label) go under them. A long list keeps a row each and cuts what does not fit.
    Widths are in terminal cells, so rows with CJK or emoji in them line up with the rest."""
    out: Fragments = [("class:title", f" {fit(title, max(width - 2, 8))}\n")]
    for para in subtitle.splitlines():
        for line in wrap(para.strip(), max(width - 2, 8)):
            out.append(("class:dim", f" {line}\n"))
    out.append(("", "\n"))
    if not shown:
        out.append(("class:dim", "   nothing matches\n"))
    pos = shown.index(at) if at in shown else 0
    start = max(0, min(pos - PICKER_ROWS // 2, len(shown) - PICKER_ROWS))
    room = max(width - 4, 12)                                 # after the mark, and a cell free at the right edge
    label_max = max([get_cwidth(rows[i][0]) for i in shown] or [0])
    detail_max = max([get_cwidth(rows[i][1]) for i in shown] or [0])
    short = len(rows) <= PICKER_SHORT
    stacked = bool(detail_max) and short and (label_max + 2 + detail_max > room or label_max > PICKER_LABEL)
    label_w = min(label_max, room if stacked or not detail_max else max(room - 14, 10))
    detail_w = 0 if stacked else max(min(detail_max, room - label_w - 2), 0)
    for i in shown[start:start + PICKER_ROWS]:
        sel = i == at
        label, detail = rows[i]
        band = " class:band" if sel else ""
        desc = ("class:suggest.desc.selected" if sel else "class:suggest.desc") + band
        first, *more = wrap(label, label_w) if short else [fit(label, label_w)]
        line: Fragments = [("class:suggest.mark" + band, " ❯ ") if sel else ("", "   "),
                           (("class:suggest.selected" if sel else "class:suggest") + band, pad(first, label_w))]
        if detail_w:
            line.append((desc, "  " + pad(fit(detail, detail_w), detail_w)))
        used = sum(get_cwidth(t) for _, t in line)
        out += line + [(band.strip(), " " * max(width - used, 0) if sel else ""), ("", "\n")]
        for extra in more:
            out += [(("class:suggest.selected" if sel else "class:suggest") + band,
                     pad("   " + extra, width if sel else 0)), ("", "\n")]
        if stacked and detail:
            for extra in wrap(detail, room - 2):
                out += [(desc, pad("     " + extra, width if sel else 0)), ("", "\n")]
    if len(shown) > PICKER_ROWS:
        out.append(("class:dim", f"   {pos + 1} of {len(shown)}\n"))
    out.append(("class:dim", "\n " + fit(hint, max(width - 2, 8))))
    if height is not None and sum(text.count("\n") for _, text in out) + 1 > height:
        # A compact page keeps the selected choice and cancel key visible even in a split terminal.
        out = [("class:title", f" {fit(title, max(width - 2, 1))}\n")]
        if subtitle and height >= 6:
            out.append(("class:dim", " " + fit(" ".join(subtitle.split()), max(width - 2, 1)) + "\n"))
        count = max(1, height - len(out) - 2)
        start = max(0, min(pos - count // 2, len(shown) - count))
        for i in shown[start:start + count]:
            selected = i == at
            out += [("class:suggest.mark" if selected else "", " ❯ " if selected else "   "),
                    ("class:suggest.selected" if selected else "class:suggest",
                     fit(rows[i][0], max(width - 4, 1))), ("", "\n")]
        if not shown:
            out.append(("class:dim", "   nothing matches\n"))
        out.append(("class:dim", f" {pos + 1 if shown else 0} of {len(shown)}\n"))
        out.append(("class:dim", " " + fit(hint, max(width - 2, 1))))
    return out


def _modal(parts: list[Any], kb: KeyBindings, *, style: Any, input: Any, output: Any, log: ScreenLog | None,
           focus: Any = None, refresh: float | None = None) -> Application[Any]:
    """One question on the screen in place of the input: under the log on the full screen, else where the input was."""
    @kb.add("c-l")
    def _(event: Any) -> None:
        event.app.renderer.clear()

    app: Application[Any] = Application(
        layout=Layout(HSplit(parts if log is None else [log.window(), Window(height=1), *parts]),
                      focused_element=focus),
        key_bindings=kb, style=style, erase_when_done=log is None, full_screen=log is not None,
        mouse_support=Condition(lambda: log is not None and mouse_capture[0]), refresh_interval=refresh,
        input=input, output=output)
    if log is not None:
        hold_screen(app)
    app.ttimeoutlen = 0.05
    return app


def _columns(app: Application[Any]) -> int:
    try:
        return app.output.get_size().columns
    except Exception:  # noqa: BLE001
        return 80


def select(title: str, rows: list[tuple[str, str]], *, style: Any, subtitle: str = "", initial: int = 0,
           filterable: bool = True, input: Any = None, output: Any = None, log: ScreenLog | None = None,
           typed: tuple[str, str] | None = None, actions: dict[str, str] | None = None, keys: str = "") -> Any:
    """An arrow-key list: ↑/↓ move, Enter picks, Esc cancels, typing filters. Returns the picked row's index.
    *typed* ("Use “{}”", detail): what was typed is offered as a row of its own when no label is exactly it, and
    returned as a str when picked. *actions* {key: name}: a key that ends the question with (name, index of the
    row it was on, or None); *keys* says them in the hint."""
    state = {"at": max(0, min(initial, len(rows) - 1)), "filter": ""}
    extra = len(rows)                                        # the index of the typed row

    def offered() -> bool:
        q = state["filter"].strip()
        return bool(typed and q and q not in [label for label, _ in rows])

    def every() -> list[tuple[str, str]]:
        return rows + [(typed[0].format(state["filter"].strip()), typed[1])] if typed and offered() else rows

    def shown() -> list[int]:
        q = state["filter"].lower()
        found = [i for i, (label, detail) in enumerate(rows) if q in label.lower() or q in detail.lower()]
        return found + [extra] if offered() else found

    def body() -> Fragments:
        hint = "↑↓ move · enter select · esc cancel" + (f" · {keys}" if keys else "")
        if filterable:
            hint += f" · filter: {state['filter']}" if state["filter"] else " · type to filter"
        return picker_body(title, every(), shown(), int(state["at"]), _columns(app), subtitle=subtitle, hint=hint,
                           height=max(4, _rows(app) - (2 if log is not None else 0)))

    kb = KeyBindings()

    def move(step: int) -> None:
        idx = shown()
        if idx:
            pos = idx.index(state["at"]) if state["at"] in idx else 0
            state["at"] = idx[max(0, min(len(idx) - 1, pos + step))]

    kb.add("up")(lambda e: move(-1))
    kb.add("c-p")(lambda e: move(-1))
    kb.add("down")(lambda e: move(1))
    kb.add("c-n")(lambda e: move(1))
    kb.add("pageup")(lambda e: move(-PICKER_ROWS))
    kb.add("pagedown")(lambda e: move(PICKER_ROWS))

    @kb.add("enter")
    def _(event: Any) -> None:
        idx = shown()
        at = state["at"] if state["at"] in idx else (idx[0] if idx else None)
        event.app.exit(result=state["filter"].strip() if at == extra and offered() else at)

    for key, name in (actions or {}).items():
        def act(event: Any, name: str = name) -> None:
            idx = shown()
            at = state["at"] if state["at"] in idx and state["at"] != extra else None
            event.app.exit(result=(name, at))
        kb.add(key, eager=True)(act)

    @kb.add("escape", eager=True)                            # at once: no Alt-key is bound here to wait for
    @kb.add("c-c")
    def _(event: Any) -> None:
        event.app.exit(result=None)

    if "c-d" not in (actions or {}):
        kb.add("c-d")(lambda event: event.app.exit(result=None))

    @kb.add("backspace")
    def _(event: Any) -> None:
        state["filter"] = state["filter"][:-1]

    if filterable:
        @kb.add(Keys.Any)
        def _(event: Any) -> None:
            ch = event.data
            if ch.isprintable():
                state["filter"] += ch
                idx = shown()
                if idx and state["at"] not in idx:
                    state["at"] = idx[0]

    app = _modal([Window(FormattedTextControl(body), dont_extend_height=True)], kb, style=style, input=input,
                 output=output, log=log)
    try:
        return run_question(app)
    except (KeyboardInterrupt, EOFError):
        return None


def confirm(question: str, *, style: Any, yes: str = "Yes", no: str = "No", input: Any = None,
            output: Any = None) -> bool:
    return select(question, [(yes, ""), (no, "")], style=style, filterable=False, input=input, output=output) == 0


def secret(title: str, *, style: Any, subtitle: str = "", input: Any = None, output: Any = None,
           log: ScreenLog | None = None) -> str | None:
    """A line typed or pasted without being shown, a dot per character: Enter returns it, Esc gives it up (None).
    It is held in this one buffer only, which has no history and is gone when the question closes."""
    return ask(title, style=style, subtitle=subtitle, input=input, output=output, log=log, hidden=True)


def ask(title: str, *, style: Any, subtitle: str = "", default: str = "", input: Any = None, output: Any = None,
        log: ScreenLog | None = None, hidden: bool = False) -> str | None:
    """A line to type (*hidden*: shown as dots, its spaces dropped, as a key's are): Enter returns it, Esc gives it
    up (None)."""
    buffer = Buffer(multiline=False, document=Document(default, len(default)))

    def head() -> Fragments:
        out: Fragments = [("class:title", f" {title}\n")]
        for para in subtitle.splitlines():
            out += [("class:dim", f" {line}\n") for line in wrap(para.strip(), max(_columns(app) - 2, 8))]
        return out

    def foot() -> Fragments:
        count = f"{len(buffer.text)} characters · " if buffer.text and hidden else ""
        return [("class:dim", f"\n {count}enter {'save' if hidden else 'done'} · esc cancel")]

    kb = KeyBindings()

    @kb.add("enter")
    def _(event: Any) -> None:
        text = "".join(buffer.text.split()) if hidden else buffer.text.strip()
        event.app.exit(result=text or None)

    # eager: the line editor's Alt bindings made a lone Esc wait a second for the key after it
    @kb.add("escape", eager=True)
    @kb.add("c-c")
    @kb.add("c-d")
    def _(event: Any) -> None:
        event.app.exit(result=None)

    @kb.add(Keys.BracketedPaste)
    def _(event: Any) -> None:
        # a copied key often brings a line break along
        buffer.insert_text("".join(event.data.split()) if hidden else " ".join(event.data.split()))

    field = Window(BufferControl(buffer=buffer, input_processors=[PasswordProcessor(char="•")] if hidden else []),
                   height=1, get_line_prefix=lambda line, wrap_count: [("class:accent.bold", " › ")])
    app = _modal([Window(FormattedTextControl(head), dont_extend_height=True), field,
                  Window(FormattedTextControl(foot), dont_extend_height=True)], kb, style=style, input=input,
                 output=output, log=log, focus=field)
    try:
        return run_question(app)
    except (KeyboardInterrupt, EOFError):
        return None
    finally:
        buffer.reset()


TAIL_LINES = 5                                        # of a running command's output, while it runs


def wait(label: str, work: Callable[[], Any], *, style: Any, input: Any = None, output: Any = None,
         log: ScreenLog | None = None, tail: Callable[[], str] | None = None) -> tuple[bool, Any]:
    """Run *work* in a thread while a line says what is being waited for, so the screen stays alive (and on the
    full screen, what work prints to the log is seen). Returns (True, what work returned); an exception in work is
    raised here. Esc stops waiting and returns (False, None): the work is left to end by itself, unheard.
    *tail* gives the output so far (a command's): its last lines show under the line, all of it with ctrl+o."""
    box: dict[str, Any] = {}
    t0 = time.time()
    whole = [False]

    def body() -> Fragments:
        secs = time.time() - t0
        width = _columns(app)
        keys = " · esc to stop waiting" + (" · ctrl+o all of it" if tail else "")
        out: Fragments = [("class:accent", f" {SPIN[int(secs * 8) % len(SPIN)]} "), ("", label),
                          ("class:dim", f"  {duration(secs)}{keys}")]
        lines = (tail() if tail else "").rstrip("\n").splitlines()
        rows = _rows(app)
        keep = max(rows - 6, 3) if whole[0] else TAIL_LINES
        if len(lines) > keep:
            lines = [f"… +{len(lines) - keep + 1} lines"] + lines[-(keep - 1):]
        for line in lines:
            out += [("", "\n"), ("class:rule", "   │ "),
                    ("class:dim", fit(OSC.sub("", line).expandtabs(4), max(width - 6, 10)))]
        return out

    kb = KeyBindings()

    @kb.add("escape", eager=True)
    @kb.add("c-c")
    @kb.add("c-d")
    def _(event: Any) -> None:
        event.app.exit(result=False)

    @kb.add("c-o")
    def _(event: Any) -> None:
        whole[0] = not whole[0]

    app = _modal([Window(FormattedTextControl(body), dont_extend_height=True, wrap_lines=False)], kb, style=style,
                 input=input, output=output, log=log, refresh=0.12)

    def finish() -> None:
        if app.is_running and not app.is_done:
            app.exit(result=True)

    def run() -> None:
        try:
            box["result"] = work()
        except BaseException as exc:  # noqa: BLE001  -- handed to the caller, in its own thread
            box["error"] = exc
        finally:
            try:
                app.loop.call_soon_threadsafe(finish)        # type: ignore[union-attr]
            except (AttributeError, RuntimeError):           # the question has already closed
                pass

    try:
        done = run_question(app, pre_run=lambda: threading.Thread(target=run, name="freehand-wait",
                                                                   daemon=True).start())
    except (KeyboardInterrupt, EOFError):
        done = False
    if not done:
        return False, None
    if "error" in box:
        raise box["error"]
    return True, box.get("result")


def _rows(app: Application[Any]) -> int:
    try:
        return app.output.get_size().rows
    except Exception:  # noqa: BLE001
        return 24


def ago(ts: float, now: Callable[[], float] = time.time) -> str:
    s = max(0, int(now() - ts))
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{s // 60}m ago"
    if s < 86400:
        return f"{s // 3600}h ago"
    if s < 2 * 86400:
        return "yesterday"
    return f"{s // 86400}d ago" if s < 30 * 86400 else time.strftime("%Y-%m-%d", time.localtime(ts))


def duration(seconds: float) -> str:
    s = int(seconds)
    return f"{s}s" if s < 60 else f"{s // 60}m {s % 60:02d}s" if s < 3600 else f"{s // 3600}h {s % 3600 // 60:02d}m"
