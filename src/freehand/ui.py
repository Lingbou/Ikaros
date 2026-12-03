"""Interactive terminal session and the activity display shared with headless runs.

The display is an observer on the runtime: it never changes what the model sees. What happened scrolls up as items:
your messages (`> …`), the model's replies (`● …`, rendered Markdown), each tool call as `● Bash(…)` with its output
under `⎿`, edits as coloured diffs, and the model's context edits. Interactively, the input area at the bottom
(tui.InputArea) shows what the model is doing right now; Esc or Ctrl-C stops the turn and Ctrl-D quits.
"""
from __future__ import annotations

import contextlib
import difflib
import json
import math
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from rich import box
from rich._loop import loop_first
from rich.console import COLOR_SYSTEMS, Console, Group
from rich.markdown import (
    CodeBlock,
    Heading,
    HorizontalRule,
    ListItem,
    Markdown,
    TableElement,
)
from rich.padding import Padding
from rich.segment import Segment
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from freehand import __version__, brand, cli, export, hooks, inputs, meter, session, style, tui, usercommands
from freehand.runtime import auth, providers
from freehand.runtime.agent import Agent, Cancelled, SessionBusy, image_mime, image_part, plan_signs
from freehand.snapshots import SnapshotError, Snapshots
from freehand.terminal_theme import TerminalTheme

EFFORTS = ("low", "medium", "high", "xhigh", "max")
# the commands as /help groups them; the `/` menu lists them in this order
COMMAND_GROUPS = [
    ("Conversation", {
        "/diff": "file changes since your last message (/diff all: since the first; /diff PATH: one file)",
        "/undo": "put the files back as they were before your last message",
        "/copy": "copy the model's last reply (/copy 2: the one before it; /copy code: a code block in it)",
        "/fork": "copy this conversation into a new session and go on there (also /branch)",
        "/context": "open the model's editable transcript in $EDITOR",
        "/thinking": "show the model's reasoning summaries (full) or leave them out",
        "/export": "save this session as a web page (or Markdown: /export notes.md)",
    }),
    ("Session", {
        "/new": "start a new session in this directory",
        "/resume": "switch to an earlier session (ctrl+a: every folder's; ctrl+r renames, ctrl+d deletes)",
        "/rename": "give this session a title",
        "/status": "model, credentials, context and cost of this session",
        "/quit": "leave (Ctrl-D also works)",
    }),
    ("Model", {
        "/model": "switch the model",
        "/effort": "reasoning effort: low, medium, high, xhigh or max",
        "/usage": "this session's tokens and cost (and your ChatGPT plan's page)",
    }),
    ("Setup", {
        "/login": "sign in with ChatGPT, or save an OpenAI or Anthropic API key",
        "/logout": "remove the ChatGPT sign-in or a saved API key",
        "/mcp": "your MCP servers and their tools",
        "/skills": "the skills a new session here is told about",
        "/theme": "dark or light colours, or auto (the terminal's)",
        "/vim": "vim keys in the input, or back to the usual ones",
        "/mouse": "turn mouse capture off (the terminal selects) or back on (wheel scrolls, drag copies)",
        "/help": "commands and keys",
    }),
]
COMMANDS = {name: about for _, group in COMMAND_GROUPS for name, about in group.items()}
NEEDS_ARG = {"/rename"}
SCROLLBACK_LINES = 5000                   # of the conversation, written to the terminal on leaving the full screen
# the words other coding agents use for these, so that habit does not end in "no command"; not in the menu
ALIASES = {"/exit": "/quit", "/clear": "/new", "/branch": "/fork"}
GATEWAY_DOC = "https://github.com/microsoft/FreeHand/blob/main/docs/gateway.md"
# the thread: a turn hangs off one vertical line; each step is a branch, the turn's receipt closes it
DOT, PIPE, BRANCH, CLOSE = "●", " │", " ├─ ", " ╰─ "
ELBOW = INDENT = " │    "                              # tool output and diffs, under the thread
FRAMES = tui.SPIN
FAILED_LINES, FAILED_SHOWN = 8, 3                      # of a failed command's output; failed commands per run
TAIL_LINES = 4                                         # of a running command's output, under the activity line
WAIT_NOTE_S = 5.0                                      # seconds without a byte back before "Waiting for …"
MCP_TIMEOUT_S = 30.0                                   # for a server to list its tools when /mcp asks
PERMISSION_KEYS = ("project_instructions",)
DIFF_LINES = 400                                       # of /diff before it says how to narrow it
REPLAY_STEPS = 40                                      # of a resumed session drawn at first (ctrl+o: all of them)
IRREGULAR = {
    "being": "was", "beginning": "began", "breaking": "broke", "bringing": "brought", "building": "built",
    "buying": "bought", "catching": "caught", "choosing": "chose", "coming": "came", "cutting": "cut",
    "dealing": "dealt", "digging": "dug", "doing": "did", "drawing": "drew", "feeling": "felt", "finding": "found",
    "getting": "got", "giving": "gave", "going": "went", "having": "had", "hitting": "hit", "holding": "held",
    "keeping": "kept", "knowing": "knew", "laying": "laid", "leading": "led", "leaving": "left", "letting": "let",
    "losing": "lost", "making": "made", "meaning": "meant", "meeting": "met", "paying": "paid", "putting": "put",
    "reading": "read", "running": "ran", "saying": "said", "seeing": "saw", "seeking": "sought", "selling": "sold",
    "sending": "sent", "setting": "set", "shooting": "shot", "showing": "showed", "sitting": "sat",
    "speaking": "spoke", "spending": "spent", "splitting": "split", "standing": "stood", "sticking": "stuck",
    "taking": "took", "teaching": "taught", "telling": "told", "thinking": "thought", "understanding": "understood",
    "winning": "won", "writing": "wrote",
}
NOT_VERBS = {"anything", "billing", "ceiling", "evening", "everything", "morning", "nothing", "pricing", "something",
             "spring", "string", "thing", "things"}


def compaction_note(data: dict[str, Any]) -> str:
    if data.get("error"):
        return "Context compaction skipped: " + str(data["error"])
    return (f"Context compacted: {int(data.get('tokens_before') or 0):,} → "
            f"~{int(data.get('estimated_tokens_after') or 0):,} tokens; original transcript archived")


def past_tense(title: str) -> str:
    """"Clarifying the task" -> "Clarified the task": a reasoning step's title once the step is over. Only a leading
    -ing word changes (and one joined to it by "and" or "or"); anything else is left as it is."""
    words = title.split(" ")

    def past(word: str) -> str | None:
        low = word.lower()
        if not low.endswith("ing") or len(low) < 5 or not low.isalpha() or low in NOT_VERBS:
            return None
        for prefix in ("", "re", "un", "over", "out", "mis", "under"):
            if low.startswith(prefix) and low[len(prefix):] in IRREGULAR:
                done = prefix + IRREGULAR[low[len(prefix):]]
                break
        else:
            stem = low[:-3]
            done = (stem[:-1] + "ied" if stem.endswith("y") and stem[-2:-1] not in "aeiou" else
                    stem + "d" if stem.endswith("e") else stem + "ed")
        return done.capitalize() if word[0].isupper() else done

    first = past(words[0]) if words else None
    if first is None:
        return title
    words[0] = first
    for i in range(1, len(words) - 1):
        if words[i] in ("and", "or") and (joined := past(words[i + 1])):
            words[i + 1] = joined
    return " ".join(words)


def size_text(n: int) -> str:
    """A file's size as people read it: "512 bytes", "12 KB", "3.4 MB" (an image under a kilobyte read "0 KB")."""
    return f"{n} bytes" if n < 1024 else f"{n // 1024} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


def kfmt(n: float) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.1f}K" if n >= 1e3 else f"{int(n)}"


def edit_note(data: dict[str, Any]) -> str:
    """What a context edit did, in tokens: "48.2K → ≈9.6K tokens (-80%)"; in items when no request has reported
    usage yet."""
    t0, t1 = int(data.get("tokens_before") or 0), data.get("tokens_after_est")
    if t0 and t1 is not None:
        note = f"{kfmt(t0)} → ≈{kfmt(t1)} tokens ({100 * (t1 - t0) / t0:+.0f}%)"
    else:
        note = f"{data['before']} → {data['after']} items"
    images = int(data.get("images_after") or 0) - int(data.get("images_before") or 0)
    if images:
        note += f" · {images:+d} image{'s' if abs(images) != 1 else ''}"
    return note


def viewed_note(viewed: list[dict[str, Any]]) -> str:
    """The images a model put into its context to view them: "2 images · 1400×954, 1400×954"."""
    sizes = [f"{v['w']}×{v['h']}" if v.get("w") else f"{v.get('kb', 0)} KB" for v in viewed]
    shown = ", ".join(sizes[:3]) + (f", +{len(sizes) - 3}" if len(sizes) > 3 else "")
    return f"{len(viewed)} image{'s' if len(viewed) != 1 else ''} · {shown}"


def cost_text(agent: Agent, long: bool = True) -> str:
    m = agent.meta
    if not m.get("cost_known", True) or not m["input_tokens"]:
        return ""
    if m.get("auth") == "chatgpt":
        return f"≈${m['cost_usd']:.2f}" + (" at API prices" if long else "")
    return f"${m['cost_usd']:.2f}"


def status_text(agent: Agent) -> str:
    m, cfg = agent.meta, agent.cfg
    cached = f" ({100 * m['cached_tokens'] / m['input_tokens']:.0f}% cached)" if m["input_tokens"] else ""
    cost = f" · {cost_text(agent)}" if cost_text(agent) else ""
    window = cfg.get("context_window")
    used = (f"{kfmt(m['last_context_tokens'])}/{kfmt(window)} ({100 * m['last_context_tokens'] / window:.0f}%)"
            if window else kfmt(m["last_context_tokens"]))
    return (f"{cfg['model']} · {cfg.get('reasoning_effort')} · context {used} · "
            f"session in {kfmt(m['input_tokens'])}{cached} out {kfmt(m['output_tokens'])}{cost}")


def context_share(agent: Agent) -> float | None:
    """The share of the context window the last request used, or None before the first one."""
    window, used = agent.cfg.get("context_window"), agent.meta.get("last_context_tokens") or 0
    return min(1.0, used / window) if window and used else None


def footer_parts(agent: Agent) -> tuple[str, str]:
    """The footer around its context bar: model and effort before it, cost after."""
    m, cfg = agent.meta, agent.cfg
    after = []
    if cost_text(agent, long=False) and m.get("cost_usd", 0) >= 0.01:
        after.append(cost_text(agent, long=False))
    return f"{cfg.get('model')} · {cfg.get('reasoning_effort')}", " · ".join(after)


def key_text(env: str) -> str:
    """The key a session signs with, named as /status lists the credentials: "NAME saved" or "NAME in the
    environment" ("" for none)."""
    return f"{env} in the environment" if env and os.environ.get(env) else f"{env} saved" if \
        env and providers.api_key(env) else ""


def plan_text(agent: Agent) -> str:
    """How this session signs its requests: which credential, and the service when it is not the provider's own
    (a gateway). Its words match /status's list of credentials, so the two never seem to disagree."""
    provider = str(agent.cfg.get("provider") or "openai-responses")
    env = str(agent.cfg.get("api_key_env") or "")
    base = str(agent.cfg.get("api_base") or "").rstrip("/")
    own = str(getattr(providers.get(provider), "api_base", "") or "").rstrip("/")
    via = f" via {urlparse_host(base)}" if base and own and base != own else ""
    if provider == "anthropic":
        key = key_text(env)
        return f"Anthropic API{via} · {key}" if key else "Anthropic API · no key: freehand login anthropic"
    if provider == "openai-chat":
        return f"{agent.cfg.get('api_base') or 'set api_base'} · {key_text(env) or 'no API key'}"
    kind = agent.meta.get("auth") or ""
    if kind == "chatgpt" or (not kind and plan_signs(agent.cfg)):
        return f"Using ChatGPT plan · Manage usage: {auth.USAGE_URL}"
    if key_text(env):
        return f"Using {key_text(env)}{via}"
    if kind == "api_key":
        return f"Using an API key{via}"
    return "Not signed in: /login, or set OPENAI_API_KEY"


def user_item_text(item: Any) -> str:
    """The text of a message the person sent (any provider's format); "" for other items."""
    if not isinstance(item, dict) or item.get("role") != "user":
        return ""
    content = item.get("content")
    if isinstance(content, str):
        return content
    return " ".join(str(b.get("text", "")) for b in content or [] if isinstance(b, dict))


def short_path(p: Path) -> str:
    home = str(Path.home())
    s = str(p)
    return "~" + s[len(home):] if s == home or s.startswith(home + os.sep) else s


# ---- Markdown in the terminal ------------------------------------------------------------------------------------- #
# headings bold (the first level also italic and underlined) without their #s; code blocks unindented and unboxed;
# "-" and "1." for list items; tables in full boxes; a rule is "---"
class _Heading(Heading):
    def __rich_console__(self, console: Console, options: Any) -> Any:
        self.text.justify = "left"
        yield self.text


class _CodeBlock(CodeBlock):
    def __rich_console__(self, console: Console, options: Any) -> Any:
        code = str(self.text).rstrip()
        if self.lexer_name in ("", "text", "default", "plaintext"):
            yield Text(code, style="markdown.code")
            return
        yield Syntax(code, self.lexer_name, theme=self.theme, word_wrap=True, background_color="default")


class _ListItem(ListItem):
    def render_bullet(self, console: Console, options: Any) -> Any:
        lines = console.render_lines(self.elements, options.update(width=options.max_width - 2), style=self.style)
        for first, line in loop_first(lines):
            yield Segment("- " if first else "  ", console.get_style("markdown.item.bullet", default="none"))
            yield from line
            yield Segment("\n")

    def render_number(self, console: Console, options: Any, number: int, last_number: int) -> Any:
        width = len(str(last_number)) + 2
        lines = console.render_lines(self.elements, options.update(width=options.max_width - width), style=self.style)
        for first, line in loop_first(lines):
            yield Segment(f"{number}.".ljust(width) if first else " " * width,
                          console.get_style("markdown.item.number", default="none"))
            yield from line
            yield Segment("\n")


class _Table(TableElement):
    def __rich_console__(self, console: Console, options: Any) -> Any:
        table = Table(box=box.SQUARE, show_lines=True, style="markdown.table.border")
        if self.header is not None and self.header.row is not None:
            for column in self.header.row.cells:
                heading = column.content.copy()
                heading.justify = "center"
                table.add_column(heading)
        if self.body is not None:
            for row in self.body.rows:
                table.add_row(*[cell.content for cell in row.cells])
        yield table


class _Rule(HorizontalRule):
    def __rich_console__(self, console: Console, options: Any) -> Any:
        yield Text("---", style="markdown.hr")


class Md(Markdown):
    elements = {**Markdown.elements, "heading_open": _Heading, "fence": _CodeBlock, "code_block": _CodeBlock,
                "list_item_open": _ListItem, "table_open": _Table, "hr": _Rule}

    def __init__(self, text: str, code_theme: Any = "ansi_dark") -> None:
        # show links as text and address: terminal hyperlinks (OSC 8) came out of the full screen as "8;id=…;https://…"
        super().__init__(text, code_theme=code_theme, hyperlinks=False)


class Deferred:
    """A renderable built when it is drawn, at the width it is drawn at: the full screen draws its log again when
    the terminal's width changes (a resize, Cmd+/Cmd-), and what was fitted to the old width is fitted anew."""

    def __init__(self, build: Any, tag: str = "") -> None:
        self.build = build
        self.redraw: Any = None              # set by the full screen's log once printed there
        self.tag = tag                       # "user": a message of yours, which Alt-↑ and Alt-↓ move between

    def bind(self, redraw: Any) -> None:
        self.redraw = redraw

    def changed(self) -> None:
        """Draw it again where it was printed (the full screen only; elsewhere it is printed once, when final)."""
        if self.redraw:
            self.redraw()

    def __rich_console__(self, console: Console, options: Any) -> Any:
        yield self.build()


# a run of shell commands is summed up by kind: what it searched, read and listed, and what else it ran
KINDS = {"search": ("Searching for", "Searched for", "pattern", "patterns"),
         "read": ("Reading", "Read", "file", "files"),
         "list": ("Listing", "Listed", "directory", "directories"),
         "run": ("Running", "Ran", "shell command", "shell commands")}
SEARCH = {"grep", "rg", "ag", "ack", "find", "fd", "git grep"}
READ = {"cat", "head", "tail", "less", "more", "nl", "wc", "bat"}
LIST = {"ls", "tree", "du", "exa", "eza"}


# writes to a file (not to /dev/null or another descriptor): `cat > f << EOF` writes, it does not read
WRITES = re.compile(r"(?<![0-9&])>>?\s*(?!/dev/null\b|&)\S|\btee\b|\bsed\s+(?:-\w+\s+)*-i|\s-(?:delete|exec)\b")


def command_kind(command: str) -> str:
    """search, read, list or run, from the first command that is not a cd or an export. What writes a file is run."""
    if WRITES.search(command):
        return "run"
    for seg in re.split(r"\s*(?:&&|\|\||;|\||\n)\s*", command.strip()):
        words = seg.split()
        if not words or words[0] in ("cd", "export", "set", "source", ".", "pushd", "popd"):
            continue
        first = "git grep" if words[:2] == ["git", "grep"] else words[0]
        return "search" if first in SEARCH else "read" if first in READ else "list" if first in LIST else "run"
    return "run"


def summary_text(commands: list[str], active: bool) -> Text:
    """ "Read 2 files, ran 1 shell command", or while one runs "Reading 2 files, running 1 shell command…"."""
    counts: dict[str, int] = {}
    for c in commands:
        k = command_kind(c)
        counts[k] = counts.get(k, 0) + 1
    t = Text()
    for i, kind in enumerate(k for k in KINDS if k in counts):
        doing, did, one, many = KINDS[kind]
        verb = doing if active else did
        n = counts[kind]
        t.append((verb if i == 0 else ", " + verb[0].lower() + verb[1:]) + " ")
        t.append(str(n), style="bold")
        t.append(" " + (one if n == 1 else many))
    if active:
        t.append("…")
    return t


ESCAPES = re.compile(r"\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][A-Z0-9]"
                     r"|[\x00-\x08\x0b-\x1f\x7f]")


def plain_line(line: str) -> str:
    """A line of a command's output as text to show in a cell grid: its colours and other escapes left out."""
    return ESCAPES.sub("", line.expandtabs(4))


def paste_lines(data: str) -> int:
    """Lines in pasted text as an editor counts them: a newline at the end starts no line of its own."""
    return data.rstrip("\n").count("\n") + 1


STOPPED = "[stopped]"     # the result of a command the person stopped with Esc, which never sent one


def bash_parts(result: str) -> tuple[str, bool, str]:
    """A bash result as (output, succeeded, status such as "2.0s" or "exit 1 · 2.0s")."""
    body, _, tail = result.rpartition("\n")
    if not tail.startswith("["):
        body, tail = result, ""
    ok = tail.startswith("[exit 0")
    parts = tail.strip("[]").split(", ") if tail else ["not run"]
    return body, ok, " · ".join(parts[1:] if ok else parts)


class Commands:
    """The shell commands between two other things on the thread, shown as one summary line once they are done."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []      # command, result (None while it runs)
        self.done = False
        self.block: Deferred | None = None
        self.printed = False


def tail_lines(body: str, limit: int, hint: str = "") -> list[str]:
    """The last *limit* lines of a command's output, where a failure says why; what is left out is counted first."""
    lines = body.rstrip("\n").splitlines()
    if len(lines) <= limit:
        return lines
    return [f"… +{len(lines) - limit + 1} earlier lines{hint}"] + lines[-(limit - 1):]


def gutter(console: Console, mark: Text, body: Any, rest: Text | None = None) -> Text:
    """*body* rendered beside *mark* (before its first line) and *rest* (before the others; blank by default),
    without padding: no trailing spaces, and no blank lines above or below (rich puts them around lists and tables)."""
    rest = rest if rest is not None else Text(" " * mark.cell_len)
    rows = []
    for line in console.render_lines(body, console.options.update(width=max(console.width - mark.cell_len, 10)), pad=False):
        segs = [seg for seg in line if not seg.control]
        while segs and not segs[-1].text.rstrip() and not _shaded(segs[-1]):
            segs.pop()
        if segs and not _shaded(segs[-1]):
            segs[-1] = Segment(segs[-1].text.rstrip(), segs[-1].style)
        rows.append(segs)
    while rows and not rows[0]:
        rows.pop(0)
    while rows and not rows[-1]:
        rows.pop()
    out = Text()
    for i, segs in enumerate(rows):
        if i:
            out.append("\n")
        out.append_text(mark if i == 0 else rest)
        for seg in segs:
            out.append(seg.text, seg.style)
    return out


def _shaded(seg: Segment) -> bool:
    bg = seg.style.bgcolor if seg.style else None
    return bg is not None and not bg.is_default


def shimmer(text: str, now: float, p: dict[str, str], theme: str) -> list[tuple[str, str]]:
    """*text* with a slow band of light running along it, in the accent's own hue."""
    return [(f"fg:{c}", ch) for c, ch in zip(meter.shimmer(len(text), now, p, theme == "dark"), text)]


# ----------------------------------------------------------------------------------------------------------------- #
class Spinner:
    """The activity line for headless runs on a terminal (stderr); interactively the input area shows it instead."""

    def __init__(self, stream: Any, draw: bool = True, paint: Any = None) -> None:
        self.stream = stream
        # (frame, words) as the text to write, colours included; without one, the terminal's own magenta and faint
        self.paint = paint or (lambda frame, words: f"\033[35m{frame}\033[0m \033[2m{words}\033[0m")
        self.enabled = draw and bool(getattr(stream, "isatty", lambda: False)())
        self._stop: threading.Event | None = None
        self._thread: threading.Thread | None = None
        self.label: str | None = None
        self.t0 = 0.0

    def start(self, label: str) -> None:
        self.stop()
        self.label, self.t0 = label, time.time()
        if not self.enabled:
            return
        stop, t0 = threading.Event(), self.t0

        def spin() -> None:
            i = 0
            while not stop.wait(0.12):
                self.stream.write("\r" + self.paint(FRAMES[i % len(FRAMES)],
                                                    f"{label}… {tui.duration(time.time() - t0)}") + "\033[K")
                self.stream.flush()
                i += 1
        self._stop, self._thread = stop, threading.Thread(target=spin, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.label = None
        if self._thread and self._stop:
            self._stop.set()
            self._thread.join()
            self._thread = self._stop = None
            self.stream.write("\r\033[K")
            self.stream.flush()


class Renderer:
    """Shows what the agent does. *live* (interactive): a tool call is printed once it ends, with its outcome, while
    the input area shows it running; otherwise its header is printed when it starts."""

    THINKING = ("titles", "full", "off")
    TITLE = re.compile(r"^\s*\*\*(.+?)\*\*\s*", re.S)

    def __init__(self, console: Console, thinking: str = "titles", draw_spinner: bool = True, *, live: bool = False,
                 workdir: Path | None = None, theme: str | None = None) -> None:
        self.c = console
        self.live = live
        self.workdir = Path(workdir) if workdir else Path.cwd()
        self.spinner = Spinner(console.file, draw=draw_spinner and not live, paint=self.paint_spinner)
        self.open: str | None = None        # "text" or "reasoning" while streamed lines are in progress
        self.partial = ""                    # the streamed line not yet complete
        self.md: list[str] = []              # reply lines waiting for the end of their Markdown block
        self.fence = False                   # inside a ``` code block
        self.in_reply = False                # the current reply already has its bullet
        self.thinking = thinking if thinking in self.THINKING else "titles"
        self.summary = ""                    # the reasoning summary part being streamed
        self.summary_shown = 0               # where the paragraph after its title starts
        self.printed = False                 # anything on screen yet (items are separated by a line)
        self.in_turn = False                 # inside a turn: items hang off the thread, gaps are " │"
        self.last_kind: str | None = None
        self.phase: str | None = None        # thinking | writing | tool, for the live activity line
        self.phase_t0 = 0.0
        self.tool: tuple[str, dict[str, Any]] | None = None
        self.title: str | None = None        # the reasoning step under way, shown in the activity line until it ends
        self.last_output: tuple[Any, str] | None = None
        self.group: Commands | None = None      # the shell commands under way (live)
        self.live_blocks = False             # the console can draw a printed block again (the full screen)
        self.expanded = False                # ctrl+o on the full screen: every command with its whole output
        self.stream_chars = 0                # streamed this turn, for the status line's token count
        self.retrying: str | None = None     # why the model call is being tried again, for the activity line
        self.retry_until = 0.0               # when it is tried again, for the line's countdown
        self.heard = False                   # a byte of this model call has come back
        self.server = "the server"           # who is waited for, by its host name
        self.tool_file: str | None = None    # where the running command's output is being written
        self._tail: tuple[Any, list[str]] = (None, [])
        self.logc: Any = None                # the full screen's LogConsole: lets a retry take a cut reply back
        self.call_state: tuple[Any, ...] | None = None
        self.set_theme(style.detect(theme))

    def paint_spinner(self, frame: str, words: str) -> str:
        """The headless activity line in the theme's colours, as far as this terminal can show them."""
        system = COLOR_SYSTEMS.get(self.c.color_system or "")
        return (self.c.get_style("accent").render(frame, color_system=system) + " "
                + self.c.get_style("dim").render(words, color_system=system))

    def doing(self) -> str:
        """What the model is doing right now, for the activity line: the reasoning step under way by its title,
        else writing, running a command, or thinking. A call tried again counts down to its next attempt and says
        why; a call nothing has come back for yet says it waits for the server (no model thinks without a byte)."""
        if self.tool and self.tool[0] == "bash":
            return "Running"
        if self.retrying:
            left = math.ceil(self.retry_until - time.time())
            return f"Retrying in {left}s · {self.retrying}" if left > 0 else f"Retrying now · {self.retrying}"
        if self.phase == "thinking" and not self.heard and time.time() - self.phase_t0 > WAIT_NOTE_S:
            return f"Waiting for {self.server} to answer"
        return self.title or {"writing": "Writing"}.get(self.phase or "", "Thinking")

    def live_tail(self, limit: int) -> list[str]:
        """The last lines the running command has written so far (read from its output file, at most every 0.2s)."""
        path = self.tool_file
        if not path or limit <= 0:
            return []
        try:
            st = os.stat(path)
        except OSError:
            return []
        key = (path, st.st_size, int(time.time() * 5))
        if self._tail[0] != key:
            with open(path, "rb") as f:
                f.seek(max(st.st_size - 16384, 0))
                text = f.read().decode("utf-8", "replace")
            if st.st_size <= 16384 and self.tool:                  # the file starts with the "$ command" line
                prefix = f"$ {self.tool[1].get('command', '')}\n"
                text = text[len(prefix):] if text.startswith(prefix) else text
            lines = [line.rsplit("\r", 1)[-1] for line in text.replace("\r\n", "\n").rstrip("\n").split("\n")]
            self._tail = (key, [line for line in lines if line.strip()] if text.strip() else [])
        return self._tail[1][-limit:]

    def output_so_far(self) -> str:
        """All the running command has written, for ctrl+o."""
        path = self.tool_file
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace") if path else ""
        except OSError:
            return ""
        return text.split("\n", 1)[1] if text.startswith("$ ") and "\n" in text else text

    def set_theme(self, name: str) -> None:
        if getattr(self, "theme", None) == name:
            return
        if hasattr(self, "theme"):
            self.c.pop_theme()
        self.theme = name
        self.p = style.PALETTES[name]
        self.syntax = style.syntax_theme(self.p)
        self.c.push_theme(style.rich_theme(self.p))

    # ---- layout helpers ----------------------------------------------------------------------------------------- #
    def gap(self, kind: str, aside: bool = False) -> None:
        # Something said aside (a command typed mid-turn, a notice) leaves a running command's line to finish where it
        # is: ended here it stayed "Running …" for good and the command's output was printed again below.
        if not (aside and self.group and any(c["result"] is None for c in self.group.calls)):
            self.end_group()
        if kind != "reply":
            self.in_reply = False
        if self.printed:
            self.c.print(Text(PIPE, style="rule") if self.in_turn else "")
        self.printed, self.last_kind = True, kind

    def close_turn(self, text: Text) -> None:
        """End the thread with its closing branch: the turn's receipt, or what went wrong."""
        self.close_line()
        self.gap("done")
        self.c.print(Deferred(lambda: gutter(self.c, Text(CLOSE, style="rule"), text)), no_wrap=True, crop=False)
        self.in_turn = False

    def lead(self) -> Text:
        """What a line under the thread starts with: the thread while a turn is open, the same room without one."""
        return Text(PIPE + "  ", style="rule") if self.in_turn else Text("  ")

    def threaded(self, text: Text, lead: Text | None = None) -> Deferred:
        """*text* under the thread, wrapped to the width with the thread running down beside every line of it."""
        lead = lead or self.lead()
        return Deferred(lambda: gutter(self.c, lead, text, lead.copy()))

    def fit(self, text: str, margin: int = 7) -> str:
        return tui.fit(text, max(self.c.width - margin, 20))

    def rel(self, path: str) -> str:
        try:
            p = Path(path)
            return str(p.relative_to(self.workdir)) if p.is_absolute() and p.is_relative_to(self.workdir) else path
        except ValueError:
            return path

    def elbow(self, lines: list[str], style_: str = "dim", indent: str = INDENT) -> Text:
        t = Text()
        for i, line in enumerate(lines):
            t.append("\n" if i else "")
            t.append(indent, style="rule")
            t.append(self.fit(line, len(INDENT) + 1), style=style_)
        return t

    # ---- streamed text ------------------------------------------------------------------------------------------ #
    def close_line(self) -> None:
        self.spinner.stop()
        if self.open:
            if self.partial:
                self.emit(self.partial, self.open)
            self.partial, self.open = "", None
        self.flush_md()

    def flush_md(self) -> None:
        if not self.md:
            return
        text, self.md, self.fence = "\n".join(self.md), [], False
        self.reply(text)

    def reply(self, text: str, mark_style: str = "") -> None:
        rest = Text(PIPE + "  ", style="rule")
        if self.in_reply:
            self.c.print(Text(PIPE, style="rule"))
            mark = rest
        else:
            self.gap("reply")
            self.in_reply = True
            mark = Text(BRANCH, style="rule")
            if mark_style:
                mark.append("✓ ", style=mark_style)
        self.c.print(Deferred(lambda: gutter(self.c, mark, Md(text, self.syntax), rest)), no_wrap=True, crop=False)
        self.last_kind = "reply"

    def write(self, text: str, kind: str) -> None:
        """Streamed text is shown a line at a time, as each line completes."""
        if self.open != kind:
            self.close_line()
            self.open = kind
        if kind == "text":
            self.phase = "writing"
        if not self.spinner.enabled:
            self.spinner.label = self.spinner.label or ("writing" if kind == "text" else "thinking")
        else:
            self.spinner.stop()
        self.partial += text
        while "\n" in self.partial:
            line, self.partial = self.partial.split("\n", 1)
            self.emit(line, kind)

    def emit(self, line: str, kind: str) -> None:
        """Reply text is rendered as Markdown a block at a time: at a blank line, or when a code fence closes."""
        if kind == "reasoning":
            self.flush_md()
            if line.strip():
                self.c.print(self.threaded(Text(line, style="dim italic"), Text(PIPE + " ", style="rule")))
            return
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            self.md.append(line)
            self.fence = not self.fence
            if not self.fence:
                self.flush_md()
        elif self.fence:
            self.md.append(line)
        elif not stripped:
            self.flush_md()
        else:
            self.md.append(line)

    def retry(self, data: dict[str, Any], *, fallback: bool = False) -> None:
        """A model call is tried again. What the failed attempt had already streamed comes off the screen (the
        retry streams the whole reply again); on the full screen the activity line says why, elsewhere a line."""
        self.spinner.stop()
        streamed = self.partial or self.md or self.open
        self.partial, self.open, self.md, self.fence = "", None, [], False
        self.summary, self.summary_shown, self.title = "", 0, None
        if self.call_state is not None:
            mark, self.printed, self.last_kind, self.in_reply, self.stream_chars = self.call_state
            if self.logc is not None:
                self.logc.drop_from(mark)
                streamed = False
        reason = str(data.get("reason") or "")
        status = (f"HTTP {data['status']}" if data.get("status") else "connection cut" if "cut" in reason
                  else "connection refused" if "refused" in reason
                  else "no answer" if "answer" in reason or "reach" in reason else reason or "failed")
        detail = str(data.get("detail") or "")
        if "refused" in reason and not data.get("status"):
            detail = f"is the server running at {self.server}?"
        self.retrying = f"{status}: {detail}" if detail else status
        attempt, maximum = data.get("attempt", 1), data.get("max_retries")
        if data.get("waiting_for_network"):
            self.retrying = "Waiting for network · " + self.retrying
        if not fallback:
            self.retrying += (f" · {data.get('layer', 'stream')} retry {attempt}/{maximum}" if maximum is not None
                              else f" · attempt {attempt + 1}")
        self.retry_until = data.get("retry_at") or time.time() + float(data.get("wait_s") or 0)
        if fallback:
            self.notice(self.retrying, "warn")
        elif not self.live:
            said = f": {data['detail']}" if data.get("detail") else ""
            count = f"retry {attempt}/{maximum}" if maximum is not None else f"attempt {attempt + 1}"
            self.notice(f"⚠ {data.get('reason')}{said}; retrying in {data.get('wait_s', 0):.1f}s ({count})", "warn")
        if streamed:                               # printed where it cannot be taken back
            self.notice("The reply was cut off; it starts again below.", "dim")
        self.spinner.start("thinking")

    def __call__(self, kind: str, data: dict[str, Any]) -> None:
        if kind == "model_call":
            self.settle()
            self.in_reply = False
            self.retrying, self.heard = None, False
            self.phase, self.phase_t0 = "thinking", time.time()
            self.call_state = (self.logc.mark() if self.logc is not None else 0, self.printed, self.last_kind,
                               self.in_reply, self.stream_chars)
            self.spinner.start("thinking")
        elif kind == "retry":
            self.retry(data)
        elif kind == "transport_fallback":
            self.retry({"reason": data["message"], "detail": data.get("detail", ""), "wait_s": 0}, fallback=True)
        elif kind == "stream":
            self.retrying, self.heard = None, True
            event, d = data["event"], data["data"]
            if event == "response.output_text.delta":
                self.settle()
                self.stream_chars += len(d.get("delta", ""))
                self.write(d.get("delta", ""), "text")
            elif event == "response.reasoning_summary_part.added":
                self.settle()
            elif event == "response.reasoning_summary_text.delta":
                self.stream_chars += len(d.get("delta", ""))
                self.summary += d.get("delta", "")
                self.find_title(final=False)
            elif event == "response.reasoning_summary_part.done":
                self.find_title(final=True)
            elif event in ("response.output_item.done", "response.completed"):
                self.settle()
                if self.open:
                    self.close_line()
                    if event != "response.completed":
                        self.spinner.start("thinking")
        elif kind == "tool_start":
            self.settle()
            self.tool_file, self._tail = data.get("output"), (None, [])
            self.tool_start(data["name"], data["args"])
        elif kind == "tool_end":
            self.tool_end(data["name"], data["args"], str(data["result"]))
        elif kind == "compaction_start":
            self.spinner.start("compacting context")
        elif kind in ("compaction", "compaction_failed"):
            self.notice(compaction_note(data), "warn" if data.get("error") else "dim")
            self.spinner.start("thinking")
        elif kind == "transcript_edit":
            self.images_viewed(data) if data.get("viewed") else self.context_edit(data)
        elif kind == "delivered":
            self.user(str(data.get("text", "")))

    def find_title(self, final: bool) -> None:
        """Reasoning summaries arrive as "**Title**" followed by a paragraph. While the step is under way its title is
        the activity line; a summary without a bold title gets its first line once complete."""
        if self.title is not None:
            return
        match = self.TITLE.match(self.summary)
        if match:
            self.title, self.summary_shown = match.group(1).strip(), match.end()
        elif final and self.summary.strip():
            first = self.summary.strip().splitlines()[0]
            self.title, self.summary_shown = first[:100], self.summary.index(first) + len(first)

    def settle(self, finished: bool = True) -> None:
        """A reasoning step has ended: titles mode leaves one line in the past tense ("◇ Clarified …"), full mode
        adds the paragraph, off shows nothing. A step cut short keeps its -ing title. The full text stays in the
        transcript either way."""
        self.find_title(final=True)
        title, body = self.title, self.summary[self.summary_shown:].strip()
        self.title, self.summary, self.summary_shown = None, "", 0
        # the interactive conversation leaves thinking out unless /thinking full is set
        if title is None or self.thinking == "off" or (self.live and self.thinking != "full"):
            return
        self.close_line()
        self.gap("reasoning")
        self.c.print(Text(" ◇ " + (past_tense(title) if finished else title)))
        if self.thinking == "full":
            for line in body.splitlines():
                if line.strip():                          # under its title, which starts a cell left of a reply
                    self.c.print(self.threaded(Text(line, style="dim italic"), Text(PIPE + " ", style="rule")))
        self.spinner.start("thinking")

    # ---- people ------------------------------------------------------------------------------------------------- #
    def user(self, text: str, attachments: list[str] | None = None) -> None:
        self.close_line()
        self.gap("user")
        lines = text.splitlines() or [""]
        if len(lines) > 12:            # the end stays in sight: a question asked after a long paste is there
            lines = lines[:6] + [f"… {len(lines) - 9} more lines"] + lines[-3:]
        body = Text("\n".join(lines), style="bold")
        for label in attachments or []:
            body.append("\n⎿  " + label, style="dim")
        # a shaded band across the full width sets what you sent apart from the thread (the input stays clear)
        def band_() -> Text:
            band = Text(style="band")
            for i, line in enumerate(gutter(self.c, Text(" › ", style="accent.bold"), body).split("\n")):
                line.pad_right(max(self.c.width - line.cell_len, 0))
                band.append_text(Text("\n") + line if i else line)
            return band
        self.c.print(Deferred(band_, tag="user"), no_wrap=True, crop=True)
        self.in_turn = True

    def command(self, text: str) -> None:
        """A slash command as it was typed. Not on a band and not the start of a turn: it is a word to Freehand,
        not to the model, and its answer follows right under it."""
        self.close_line()
        self.gap("command", aside=True)
        self.c.print(Deferred(lambda: gutter(self.c, Text(" › ", style="accent.bold"), Text(text))))

    def shell(self, command: str, rc: int, output: str) -> None:
        self.gap("shell")
        head = Text(" ! ", style="shell.bold")
        head.append(command, style="shell")
        self.c.print(head)
        # your own command between turns has no thread to hang on
        # you ran it to see it: most of a screen of it stays in sight, not the model's six lines
        self.output_lines(output, "" if rc == 0 else f"exit {rc}", INDENT if self.in_turn else " " * len(INDENT),
                          keep=max(self.c.height - 12, 20) if self.live else 40)
        self.last_output = (head, output)

    def info(self, renderable: Any, kind: str = "info") -> None:
        """A command's answer, indented under the command (beside the thread when a turn is under way)."""
        self.close_line()
        lead = self.lead()
        self.c.print(Deferred(lambda: gutter(self.c, lead, renderable, lead.copy())), no_wrap=True, crop=False)
        self.printed, self.last_kind = True, kind

    def notice(self, text: str, style_: str = "dim") -> None:
        self.close_line()
        self.gap("notice", aside=True)
        self.c.print(self.threaded(Text(text, style=style_)))

    def interrupted(self) -> None:
        if self.group and self.group.calls and self.group.calls[-1]["result"] is None:
            self.group.calls[-1]["result"] = STOPPED      # its run reads "Ran …", not "Running …", from here on
        self.settle(finished=False)
        t = Text("Interrupted", style="err")
        t.append(" · tell the model what to do instead", style="dim")
        self.close_turn(t)

    # ---- tools -------------------------------------------------------------------------------------------------- #
    def header_parts(self, name: str, args: dict[str, Any], room: int) -> list[tuple[str, str]]:
        """A tool call as (style, text) pieces that fit in *room* cells: $ and the command (its first line, cut
        where the room ends), or the tool's name and arguments."""
        if name == "bash":
            lines = str(args.get("command", "")).strip().splitlines() or [""]
            notes = []
            if len(lines) > 1:
                notes.append(("dim", f" +{len(lines) - 1} line{'s' * (len(lines) > 2)}"))
            try:
                if args.get("timeout_s"):
                    notes.append(("dim", f" · timeout {tui.duration(float(args['timeout_s']))}"))
            except (TypeError, ValueError):
                pass
            room -= 2 + sum(len(text) for _, text in notes)
            return [("shell", "$ "), ("", tui.fit(lines[0], max(room, 12))), *notes]
        shown = tui.fit(json.dumps(args, ensure_ascii=False), max(room - len(str(name)) - 2, 12))
        return [("bold", str(name)), ("", f"({shown})")]

    def header(self, name: str, args: dict[str, Any], meta: Text | None = None,
               parts: list[tuple[str, str]] | None = None, lead: str = BRANCH) -> Text:
        """A branch of the thread: the tool call, and on its right what came of it. On a very wide terminal the
        right edge is taken as column 110, so the outcome stays within sight of the call."""
        edge = min(self.c.width, 110) - 1
        t = Text()
        t.append(lead, style="rule")
        room = edge - len(lead) - (meta.cell_len + 2 if meta else 0)
        for st, piece in parts or self.header_parts(name, args, room):
            t.append(piece, style=st or None)
        if meta:
            t.append(" " * max(2, edge - t.cell_len - meta.cell_len))
            t.append_text(meta)
        return t

    def tool_start(self, name: str, args: dict[str, Any]) -> None:
        self.close_line()
        self.tool, self.phase, self.phase_t0 = (name, args), "tool", time.time()
        if self.live and name == "bash":
            g = self.group
            if g is None:
                self.gap("tool")
                g = self.group = Commands()
                g.block = Deferred(lambda: self.group_text(g))
                if self.live_blocks:
                    self.c.print(g.block, no_wrap=True, crop=False)
                    g.printed = True
            g.calls.append({"command": str(args.get("command", "")), "args": args, "result": None})
            g.block.changed()
            return
        if self.live:
            return
        self.gap("tool")
        self.c.print(Deferred(lambda: self.header(name, args)))
        if name == "bash":
            self.spinner.start("running")

    def tool_end(self, name: str, args: dict[str, Any], result: str) -> None:
        self.spinner.stop()
        self.tool, self.phase, self.phase_t0 = None, "thinking", time.time()
        self.tool_file, self.heard = None, True
        if name == "bash" and self.live and self.group:
            g = self.group
            running = [c for c in g.calls if c["result"] is None]
            if running:
                running[0]["result"] = result
            body, ok, status = bash_parts(result)
            self.last_output = (Deferred(lambda: self.header(name, args, Text(status, style="dim" if ok else "err"))),
                                result)
            g.block.changed()
        elif name == "bash":
            body, ok, status = bash_parts(result)
            head = Deferred(lambda: self.header(name, args, Text(status, style="dim" if ok else "err")))
            if self.live:
                self.gap("tool")
                self.c.print(head)
            self.output_lines(body, "" if self.live or ok else status)
            self.last_output = (head, result)
        else:
            self.result(name, args, False, result.splitlines()[:3])

    def end_group(self) -> None:
        """The run of commands is over: it becomes its summary line (printed now where it could not be drawn live)."""
        g, self.group = self.group, None
        if g is None or g.block is None:
            return
        g.done = True
        if g.printed:
            g.block.changed()
        else:
            self.c.print(g.block, no_wrap=True, crop=False)

    def group_text(self, g: Commands) -> Text:
        """Summary line: "Ran 2 shell commands" once done, "Running …" while one runs (the activity line names
        it and times it). A command that failed stays in sight under the summary, with the end of its output; with
        ctrl+o every command is there, with its status and its whole output."""
        if self.expanded:
            return self.group_detail(g)
        commands = [c["command"] for c in g.calls]
        running = bool(g.calls) and g.calls[-1]["result"] is None
        line = summary_text(commands, active=running)
        failed = [c for c in g.calls if c["result"] not in (None, STOPPED) and not bash_parts(c["result"])[1]]
        if not running:
            line.stylize("dim")
        if failed:
            line.append(f" · {len(failed)} failed", style="err")
        if any(c["result"] == STOPPED for c in g.calls):
            line.append(" · stopped", style="dim")
        t = gutter(self.c, Text(BRANCH, style="rule"), line, Text(PIPE + "  ", style="rule"))
        for c in failed[:FAILED_SHOWN]:
            t.append("\n")
            t.append_text(self.failure(c))
        if len(failed) > FAILED_SHOWN:
            more = f"… and {len(failed) - FAILED_SHOWN} more failed"
            more += " (ctrl+o for every command)" if self.live else ""
            lead = Text(PIPE + "    ", style="rule")
            t.append("\n")
            t.append_text(gutter(self.c, lead, Text(more, style="dim"), lead))
        return t

    def failure(self, c: dict[str, Any]) -> Text:
        """A failed command under its run's summary: the command, how it ended, and the end of its output, which is
        where the reason usually is."""
        body, _, status = bash_parts(c["result"])
        t = self.header("bash", c["args"], Text(status, style="err"), lead=PIPE + "    ")
        hint = "" if not self.live else " (ctrl+o for all of it)" if self.c.width >= 56 else " (ctrl+o)"
        for line in tail_lines(body, FAILED_LINES, hint):
            t.append("\n")
            t.append(PIPE + "      ", style="rule")
            t.append(self.fit(line, 9), style="dim")
        return t

    def group_detail(self, g: Commands) -> Text:
        """ctrl+o: each command whole (a heredoc's every line), how it ended and all of its output; the one running
        with what it has written so far."""
        t = Text()
        for i, c in enumerate(g.calls):
            if i:
                t.append("\n")
                t.append(PIPE, style="rule")
                t.append("\n")
            if c["result"] is None:
                t.append_text(self.header("bash", c["args"], Text("running", style="accent")))
                body, ok = (self.output_so_far() if c is g.calls[-1] else ""), True
            else:
                body, ok, status = bash_parts(c["result"])
                t.append_text(self.header("bash", c["args"], Text(status, style="dim" if ok else "err")))
            for line in str(c["args"].get("command", "")).strip().splitlines()[1:]:
                t.append("\n")
                t.append(PIPE + "  ", style="rule")
                t.append(self.fit("  " + line.expandtabs(4), 5))
            if c["result"] is None and not body.strip():
                continue
            lines = body.rstrip("\n").splitlines() or ["(no output)"]
            if len(lines) > 500:
                lines = lines[:500] + [f"… +{len(lines) - 500} lines"]
            for line in lines:
                t.append("\n")
                t.append(INDENT, style="rule")
                t.append(self.fit(line, len(INDENT) + 1), style="dim")
        return t

    def result(self, name: str, args: dict[str, Any], ok: bool, lines: list[str]) -> None:
        if self.live:
            self.gap("tool")
            self.c.print(Deferred(lambda: self.header(name, args, None if ok else Text("failed", style="err"))))
        self.c.print(Deferred(lambda: self.elbow(lines, "dim" if ok else "err")))

    def output_lines(self, body: str, status: str = "", indent: str = INDENT, keep: int = 6) -> None:
        lines = body.rstrip("\n").splitlines()
        if len(lines) > keep:
            head, tail = keep // 2, keep - keep // 2 - 1
            more = f"… +{len(lines) - head - tail} lines" + (" (ctrl+o for all of it)" if self.live else "")
            lines = lines[:head] + [more] + lines[-tail:]

        def build() -> Text:
            out = self.elbow(lines or ["(no output)"], "dim", indent)
            if status:
                out.append("\n")
                out.append(indent, style="rule")
                out.append(status, style="err")
            return out
        self.c.print(Deferred(build))

    def expand_last(self) -> None:
        if not self.last_output:
            return
        head, text = self.last_output
        self.close_line()
        self.gap("expand")
        self.c.print(head)
        self.c.print(Deferred(lambda: self.elbow(text.rstrip("\n").splitlines() or [""])), no_wrap=True, crop=False)

    def context_edit(self, data: dict[str, Any]) -> None:
        """The line the context-edit stage ends on, printed the same way (meter.Slam.line)."""
        self.close_line()
        self.gap("edit")
        t = Text(" ◆ ")
        t.append("You edited the context" if data.get("when") == "between turns" else "The model edited its own context",
                 style="bold")
        t.append(" · ", style="dim")
        t.append(edit_note(data))
        self.c.print(t)

    def images_viewed(self, data: dict[str, Any]) -> None:
        """A transcript edit that only put images in, the way the prompt tells the model to view one: a branch of the
        thread like a tool call, not the context-edit stage."""
        self.close_line()
        self.gap("tool")
        t0, t1 = int(data.get("tokens_before") or 0), data.get("tokens_after_est")
        meta = Text(f"≈{'+' if t1 >= t0 else '-'}{kfmt(abs(t1 - t0))} tokens", style="dim") if t0 and t1 is not None else None
        self.c.print(self.header("view_image", {}, meta, parts=[("accent", "◉ "), ("", "Viewed " + viewed_note(data["viewed"]))]))

    # ---- replay of a resumed session ---------------------------------------------------------------------------- #
    def cut_note(self) -> None:
        self.c.print(self.threaded(Text("… the rest of this reply was not kept in the log (sessions before this "
                                        "version cut long replies)", style="dim"), Text(PIPE + "  ", style="rule")))

    def replay(self, entry: dict[str, Any]) -> None:
        k = entry["kind"]
        if k == "user":
            n = int(entry.get("images") or 0)
            self.user(entry["text"], [f"{n} image{'s' * (n != 1)}"] if n else None)
        elif k == "assistant":
            self.close_line()
            self.in_reply = False
            self.write(entry["text"] + "\n", "text")        # the same Markdown blocks as when it streamed
            self.close_line()
            if entry.get("partial"):
                self.cut_note()
        elif k == "finish":
            self.in_reply = False
            if entry["summary"].strip():
                self.reply(entry["summary"], mark_style="ok")
            if entry.get("partial"):
                self.cut_note()
        elif k == "edit":
            data = {"when": "between turns" if entry["you"] else "", "before": entry["before"], "after": entry["after"],
                    "tokens_before": entry.get("tokens_before"), "tokens_after_est": entry.get("tokens_after_est"),
                    "images_before": entry.get("images_before"), "images_after": entry.get("images_after"),
                    "viewed": entry.get("viewed")}
            self.images_viewed(data) if data["viewed"] else self.context_edit(data)
        elif k in ("compaction", "compaction_failed"):
            self.notice(compaction_note(entry), "warn" if entry.get("error") else "dim")
        elif k == "interrupt":
            self.interrupted()
        elif k == "turn_end" and entry.get("status") not in (None, "replied", "done"):
            self.close_turn(Text(f"{entry['status']}: {entry.get('summary') or ''}".rstrip(": "), style="err"))
        elif k == "bash" and entry.get("stopped") and not entry.get("result") and "_truncated" not in entry["args"]:
            self.tool_start("bash", entry["args"])          # stopped with Esc: "Ran … · stopped", as it read live
            self.tool_end("bash", entry["args"], STOPPED)
        elif k == "bash" and entry.get("result") and "_truncated" not in entry["args"]:
            # as it looked live: the call, its status, and the head and tail of the output
            r = entry["result"]
            tail = (f"[killed after {r.get('duration_s')}s timeout]" if r.get("killed")
                    else f"[exit {r.get('exit_code')}, {float(r.get('duration_s') or 0):.1f}s]")
            self.tool_start("bash", entry["args"])
            self.tool_end("bash", entry["args"], export.bash_output(entry).rstrip("\n") + "\n" + tail)
        elif k in ("bash", "apply_patch", "view_image"):
            r = entry.get("result") or {}
            ok = (r.get("exit_code") == 0 and not r.get("killed")) if k == "bash" else r.get("ok", True) is not False
            self.gap("tool")
            args = entry["args"] if "_truncated" not in entry["args"] else {"command": entry["args"]["_truncated"]}
            self.c.print(Deferred(lambda: self.header(k, args, None if ok and r else Text("failed", style="err"))))


# ----------------------------------------------------------------------------------------------------------------- #
def said_item(provider: str, text: str) -> dict[str, Any] | None:
    """What the model had written of a reply when it was stopped, as an item of its transcript in *provider*'s
    format (None for one this does not know): the model reads on from there, as the person saw it."""
    if provider == providers.RESPONSES:
        return {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}
    if provider == providers.CHAT:
        return {"role": "assistant", "content": text}
    if provider == providers.ANTHROPIC:
        return {"role": "assistant", "content": [{"type": "text", "text": text}]}
    return None


class Interactive:
    """The input stays at the bottom while the model works in a background thread. Enter while it works sends a
    message for its next step; Esc or Ctrl-C stops the turn; Ctrl-D quits when idle."""

    BUSY_OK = {"/help", "/status", "/usage", "/thinking", "/theme", "/skills", "/diff", "/copy", "/quit", "/vim",
               "/mouse"}

    def __init__(self, session_dir: Path, cwd: Path, *, console: Console | None = None,
                 pt_input: Any = None, pt_output: Any = None, first: str | None = None,
                 overrides: dict[str, Any] | None = None) -> None:
        self.cwd = cwd
        # --model, --effort and the rest as given to this process: /new and /fork keep them, as the first one had
        self.overrides = dict(overrides or {})
        self.hidden_steps = 0                            # of a resumed session, not drawn (ctrl+o draws them)
        # in a terminal the session runs on one fixed full screen: what it prints goes to a log
        # shown above the input, which stays at the bottom; scrolling moves through the log, never the terminal
        self.log: tui.ScreenLog | None = None
        self.logc: tui.LogConsole | None = None
        if console is None and sys.stdout.isatty() and sys.stdin.isatty():
            self.log = tui.ScreenLog(on_change=lambda: self.refresh())
            probe = Console()
            console = Console(file=self.log, force_terminal=True, color_system=probe.color_system,  # type: ignore[arg-type]
                              width=probe.width, highlight=False)
            self.logc = tui.LogConsole(console, self.log)   # keeps every print, to draw the log again
        self.c = console or Console(highlight=False)
        settings = session.load_settings()
        self.renderer = Renderer(self.c, thinking=str(settings.get("show_thinking", "titles")), draw_spinner=False,
                                 live=True, workdir=cwd, theme=settings.get("theme"))
        self.theme_setting = str(settings.get("theme") or "auto")
        self.terminal_theme: TerminalTheme | None = None
        tui.mouse_capture[0] = settings.get("mouse", True) is not False
        self.renderer.live_blocks = self.logc is not None
        self.renderer.logc = self.logc
        self.pt_input, self.pt_output = pt_input, pt_output
        self.prompt: tui.InputArea | None = None
        self.worker: threading.Thread | None = None
        self.busy = False
        self.stopping = False
        self.quit_requested = False
        self.turns_started = 0
        self.turn_t0 = 0.0
        self.queued: list[str] = []
        self.queue_lock = threading.RLock()
        self.sent_as: dict[str, str] = {}       # a queued message as typed -> as the model gets it (@ expanded)
        self.images: dict[int, tuple[str, bytes]] = {}
        self.image_paths: dict[int, str] = {}          # an image pasted as a file: its path, for the history
        self.pastes: dict[int, str] = {}
        self.prefill = ""
        self.model_cache: dict[tuple[Any, Any], list[str]] = {}
        self.resumed = False
        self.context_estimate: tuple[float, Any] | None = None
        self.hold_lock = threading.RLock()
        self.held: list[tuple[str, dict[str, Any]]] | None = None   # events printed after the stage's line
        self.stage_closed = threading.Event()
        self.snap_lock = threading.Lock()                 # one git at a time in the snapshot repository
        self._last_snap: threading.Event | None = None    # latest background snapshot, awaited by undo/rewind/diff
        self.asking: str | None = None                    # the question on screen in place of the input, by its title
        self.open(session_dir)
        self.setup_due = session.credentials_problem(self.agent.cfg) is not None   # the sign-in is offered once
        # `freehand "task"`: sent at once, or waiting in the input while the person signs in first
        self.first = None if self.setup_due else first
        if first and self.setup_due:
            self.prefill = first

    def open(self, session_dir: Path) -> None:
        self.dir = session_dir
        self.agent = Agent(session_dir)
        self.agent.log_to_stderr = False
        self.agent.login_hint = "/login"           # a failed sign-in is fixed from here, without leaving
        self.agent.observer = self.observe
        self.agent.steerable = True                # someone types here: a message can steer a running response
        hooks.attach(self.agent, session_dir, self.cwd)
        self.resumed = bool(self.agent.start())
        self.fresh = not self.resumed or not self.agent.items
        self.renderer.workdir = Path(self.agent.cfg.get("workdir") or self.cwd)
        self.renderer.server = urlparse_host(self.agent.cfg.get("api_base"))
        self.snaps = Snapshots(session_dir, Path(self.agent.cfg.get("workdir") or self.cwd))
        self.snap_warned = False
        self._said, self._said_at = "", -1                # the reply being streamed, and the items before it

    def observe(self, kind: str, data: dict[str, Any]) -> None:
        if kind == "delivered":
            with self.queue_lock:
                if self.queued:
                    self.queued.pop(0)
        if kind == "model_call":
            self._said, self._said_at = "", len(self.agent.items)
        elif kind == "stream" and data.get("event") == "response.output_text.delta":
            self._said += (data.get("data") or {}).get("delta", "")
        elif kind in ("retry", "transport_fallback", "compaction_start", "compaction", "compaction_failed"):
            self._said = ""                               # the call streams the whole reply again
        with self.hold_lock:
            if kind == "transcript_edit" and self.held is None and self.context_edited(data):
                return
            if kind == "transcript_edit":                 # one stage at a time: a second edit just moves the bar
                self.context_edited(data, play=False)
            if self.held is not None:                     # the stage is up: the scrollback waits for its line
                self.held.append((kind, data))
                return
        self.renderer(kind, data)

    def context_edited(self, data: dict[str, Any], play: bool = True) -> bool:
        """Until the next request reports real usage, the bar shows the runtime's token estimate of the edited
        context (not its byte size: an image is hundreds of KB of base64 but only a couple thousand tokens). When the
        move is big enough to see it plays on the stage, and the stage's last line goes to the scrollback when it
        closes, with whatever the model printed meanwhile after it (True)."""
        before, window, t1 = self.context_level(), self.agent.cfg.get("context_window"), data.get("tokens_after_est")
        if before is None or not window or t1 is None:
            return False
        after = min(1.0, t1 / window)
        self.context_estimate = (after, self.agent.meta.get("last_context_tokens"))
        if not play or not self.prompt or data.get("viewed") or abs(after - before) <= 0.005:
            return False
        self.held = []
        self.stage_closed.clear()
        self.prompt.play_slam(before, after, edit_note(data), by_model=data.get("when") != "between turns",
                              on_done=lambda: self.release(("transcript_edit", data)))
        return True

    def release(self, first: tuple[str, dict[str, Any]] | None = None) -> None:
        """The stage has closed: print its line, then what was held back behind it, in order."""
        with self.hold_lock:
            held, self.held = self.held or [], None
            for kind, data in ([first] if first else []) + held:
                self.renderer(kind, data)
            self.stage_closed.set()

    def wait_stage(self, cut: bool = False) -> None:
        """Before a turn's last lines: let the context-edit stage close (or cut it short) so its line comes first."""
        if self.held is None:
            return
        if cut and self.prompt:
            self.prompt.slam = None                       # its ticker stops and releases what it held
        self.stage_closed.wait(meter.TOTAL / meter.FPS + 1)

    @property
    def style(self) -> Any:
        return style.pt_style(self.renderer.p)

    def apply_theme(self, name: str) -> None:
        if name == self.renderer.theme:
            return
        with self.logc.lock if self.logc else contextlib.nullcontext():
            self.renderer.set_theme(name)
            if self.logc:
                self.logc.redraw_from(0, preserve_view=True)
        if self.prompt:
            self.prompt.app.style = self.style
        for question in list(tui._questions):
            if question.input is self.pt_input:
                question.style = self.style
        self.refresh()

    def terminal_appearance(self, name: str) -> None:
        if self.theme_setting not in style.PALETTES:
            style._asked[:] = [name]
            self.apply_theme(name)

    # ---- what the input area shows ---------------------------------------------------------------------------------- #
    def activity(self) -> tui.Fragments:
        """While the model works: a dot that breathes in the accent; what the model is doing (the reasoning
        step by its title, writing, running a command) with a band of light running along it; how long the turn
        has taken, how much has streamed and the key that stops it (here, since a narrow footer has no room for
        it). Under it the command that is running, with its own clock, and the messages waiting for the model's
        next step."""
        r, p, now, width = self.renderer, self.renderer.p, time.time(), self.c.width
        pulse = 0.5 + 0.5 * math.sin(now * 2 * math.pi / meter.BREATH)
        out: tui.Fragments = [(f"fg:{meter.tint(p['dim'], p['accent'], 0.35 + 0.65 * pulse)}", " " + DOT + " ")]
        parts = [tui.duration(now - self.turn_t0)]
        tokens = round(r.stream_chars / 4)
        if tokens:
            parts.append(f"↓ {kfmt(tokens).lower()} tokens")
        if not self.stopping:
            parts.append("esc to interrupt")
        doing = "Stopping" if self.stopping else r.doing()
        while len(parts) > 1 and tui.get_cwidth(doing) + len("  " + " · ".join(parts)) + 5 > width:
            parts.pop()                                   # what is being done comes before the key and the count
        tail = "  " + " · ".join(parts)
        doing = tui.fit(doing, max(width - len(tail) - 6, 12))
        out += shimmer(doing if doing.endswith("…") else doing + "…", now, p, r.theme)
        out.append(("class:dim", tail))
        tool, started = r.tool, r.phase_t0
        if tool and tool[0] == "bash":
            clock = " · " + tui.duration(now - started)
            first = (str(tool[1].get("command", "")).strip().splitlines() or [""])[0]
            out += [("class:rule", "\n" + PIPE + "  "), ("class:shell", "$ "),
                    ("", tui.fit(first, max(width - 8 - len(clock), 12))), ("class:dim", clock)]
            # the tail of what it has written so far (ctrl+o shows all of it, above)
            for line in [] if r.expanded and self.logc is not None else r.live_tail(TAIL_LINES):
                out += [("class:rule", "\n" + PIPE + "    "),
                        ("class:dim", tui.fit(plain_line(line), max(width - 8, 12)))]
        for n, text in enumerate(self.queued):
            first = text.splitlines()[0] if text else ""
            note = " · at the next step"
            if n == len(self.queued) - 1 and tui.get_cwidth(first) + len(note) + 26 <= width:   # only where it fits
                note += " · ↑ takes it back"
            out += [("class:rule", "\n" + PIPE + "  "), ("class:accent", "↳ "),
                    ("class:dim", tui.fit(first, max(width - 8 - len(note), 12)) + note)]
        return out

    @property
    def palette(self) -> dict[str, str]:
        return self.renderer.p

    def context_level(self) -> float | None:
        if self.context_estimate and self.context_estimate[1] == self.agent.meta.get("last_context_tokens"):
            return self.context_estimate[0]
        return context_share(self.agent)

    def footer_parts(self) -> tuple[str, float | None, str]:
        head, tail = footer_parts(self.agent)
        return head, self.context_level(), tail

    def interrupt(self) -> None:
        if self.busy:
            self.stopping = True
            self.refresh()
            self.agent.cancel()

    def _wait_snapshot(self) -> None:
        snap = self._last_snap
        if snap is not None:
            snap.wait()

    def add_image(self, data: bytes, label: str) -> str:
        limit = int(self.agent.cfg.get("image_max_bytes") or 4_000_000)
        if not image_mime(data):
            self.flash(f"{label} is not a png, jpeg, gif or webp image")
            return ""
        if len(data) > limit:
            self.flash(f"{label} is {size_text(len(data))}, above the {size_text(limit)} limit")
            return ""
        n = len(self.images) + 1
        self.images[n] = (label, data)
        return f"[Image #{n}]"

    def expand_pastes(self, text: str) -> str:
        for n, body in self.pastes.items():
            text = text.replace(f"[Pasted text #{n} +{paste_lines(body)} lines]", body)
        return text

    def for_history(self, text: str) -> str:
        """What ↑ brings back of a sent message: pasted text whole, an image file by its path (it attaches again);
        a clipboard image, which nothing can bring back, is left out."""
        text = self.expand_pastes(text)
        for n, path in self.image_paths.items():
            text = text.replace(f"[Image #{n}]", shlex.quote(path))
        return re.sub(r"\[Image #\d+\] ?", "", text)

    def paste_image(self) -> str | None:
        data = inputs.clipboard_image()
        if not data:
            self.flash("No image on the clipboard (Cmd+V pastes text)")
            return None
        token = self.add_image(data, "clipboard")
        return token + " " if token else None

    def on_paste(self, data: str) -> str:
        path = inputs.image_path(data, self.cwd)
        if path:
            token = self.add_image(path.read_bytes(), path.name)
            if token:
                self.image_paths[len(self.images)] = str(path)
                return token + " "
        lines = paste_lines(data)
        if len(data) > 1500 or lines > 20:
            n = len(self.pastes) + 1
            self.pastes[n] = data
            return f"[Pasted text #{n} +{lines} lines] "
        return data

    def expand_last(self) -> None:
        """ctrl+o: on the full screen, every run of commands opens up to each command and its whole output (again to
        fold them back); inline, the last command's whole output is printed."""
        if self.logc is None:
            self.renderer.expand_last()
            return
        self.renderer.expanded = not self.renderer.expanded
        if self.renderer.expanded and self.hidden_steps and not self.busy:
            self.redraw_conversation(every=True)          # the earlier steps of a resumed session too
            self.flash("Showing every step and command · ctrl+o to fold the commands")
            return
        self.logc.reflow(self.c.width, force=True)
        self.flash("Showing every command and its output · ctrl+o to fold" if self.renderer.expanded
                   else "Commands folded · ctrl+o to show them")

    def flash(self, text: str) -> None:
        if self.prompt:
            self.prompt.flash(text)

    # ---- loop ------------------------------------------------------------------------------------------------------- #
    def make_prompt(self) -> tui.InputArea:
        auth.home().mkdir(parents=True, exist_ok=True)
        settings = session.load_settings()
        area = tui.InputArea(self, commands=COMMANDS, files=inputs.FileIndex(self.cwd),
                             history=inputs.ProjectHistory(str(auth.home() / "history"), self.cwd), style=self.style,
                             needs_arg=NEEDS_ARG, input=self.pt_input, output=self.pt_output, log=self.log,
                             vim=settings.get("editor_mode") == "vim")
        kind = settings.get("context_bar")
        area.bar_kind = kind if kind in meter.KINDS else "wide"
        return area

    def banner(self) -> None:
        """The welcome at the top of a clean page, then the resumed conversation if there is one."""
        if self.log is not None:
            pass                                   # the full screen starts empty
        elif self.c.is_terminal:
            # start on a clean page: clear the screen and the scrollback, so the shell
            # commands that came before are gone and the welcome sits at the top
            self.c.file.write("\x1b[2J\x1b[3J\x1b[H")
            self.c.file.flush()
        else:
            self.c.print()
        self.print_banner(self.c)
        self.renderer.printed, self.renderer.last_kind = True, "banner"
        if self.resumed and self.agent.items:
            self.replay()

    def print_banner(self, c: Console) -> None:
        """The logo's f with the name and the slogan beside it, then what this session is: the model and the
        sign-in, and the folder. Where the row is too short the sign-in goes first, then the provider: the model is
        what a glance is for. A long folder keeps its end, which is what tells it apart."""
        cfg, plan = self.agent.cfg, plan_text(self.agent).split(" · Manage")[0].removeprefix("Using ")
        provider = str(cfg.get("provider") or "openai-responses")
        drawn = not c.options.ascii_only and c.width >= brand.WIDTH + 24      # the f needs braille, and some room
        room = c.width - (brand.WIDTH + 5 if drawn else 2) - 1
        parts = [str(cfg.get("model")), str(cfg.get("reasoning_effort"))]
        extra = ([provider] if provider != "openai-responses" else []) + [plan]
        while extra and tui.get_cwidth(" · ".join(parts + extra)) > room:
            extra.pop()
        about = Text(" · ".join(parts + extra), style="dim")
        where = short_path(self.cwd)
        if tui.get_cwidth(where) > room:
            where = "…" + tui.cells(where, tui.get_cwidth(where) - room + 1, tui.get_cwidth(where))
        lines = [about, Text(where, style="dim")]
        c.print(Deferred(lambda: Group(*brand.banner(self.renderer.p, __version__, lines, drawn=drawn))),
                overflow="ellipsis", no_wrap=True)

    def replay(self, resumed: bool = True, every: bool = False) -> None:
        """The conversation so far, drawn as it looked live: each turn closed by its receipt ("Worked for …", as
        long as it took from your message to its last step), or by how it ended. The last REPLAY_STEPS steps, unless
        *every* (ctrl+o draws them all)."""
        entries = [e for e in export.timeline(self.dir) if e["kind"] not in ("step", "shared", "refusal")]
        r = self.renderer
        self.hidden_steps = 0 if every else max(len(entries) - REPLAY_STEPS, 0)
        if self.hidden_steps:
            r.notice(f"… {self.hidden_steps} earlier steps · ctrl+o shows them (/export the whole session)")
            entries = entries[-REPLAY_STEPS:]
            while entries and entries[0]["kind"] != "user":     # from the start of a turn, not halfway into one
                self.hidden_steps += 1
                entries.pop(0)
        started = last = None

        def close() -> None:
            if r.in_turn:
                took = f"Worked for {tui.duration(last - started)}" if started and last and last >= started else "Done"
                r.close_turn(Text.assemble(("✓ ", "ok"), (took, "dim")))

        for e in entries:
            if e["kind"] == "user" and not e.get("queued"):
                close()
                started = e.get("ts")
            r.replay(e)
            last = e.get("ts") or (e.get("result") or {}).get("ts") or last
        r.end_group()
        close()
        if not resumed:
            return
        head, tail = footer_parts(self.agent)
        share = context_share(self.agent)
        self.renderer.notice(f"Resumed · {self.agent.meta['turn']} model calls so far · {head}"
                             + (f" · {share:.0%} context" if share else "") + (f" · {tail}" if tail else ""))

    def refresh_models_later(self) -> None:
        def work() -> None:
            try:
                if session.models_stale() and auth.Store().has_login():
                    session.refresh_models(auth.Store().access_token(), self.agent.cfg["api_base"])
                    window = session.context_window(str(self.agent.cfg["model"]))
                    if window and window != self.agent.cfg.get("context_window"):
                        self.set_session_config("context_window", window)
            except Exception:  # noqa: BLE001  (offline or signed out: the built-in table stays in use)
                pass
        threading.Thread(target=work, name="freehand-models", daemon=True).start()

    def run(self) -> int:
        from prompt_toolkit.patch_stdout import patch_stdout
        if self.log is not None:
            sys.stdout.write("\x1b[?1049h")    # the alternate screen, left once at the end
            sys.stdout.flush()
        self.banner()
        self.refresh_models_later()
        warm_models(self.agent.cfg)                  # /model and Alt-P then open at once
        self.prompt = self.make_prompt()
        self.pt_input, self.pt_output = self.prompt.app.input, self.prompt.app.output
        self.terminal_theme = TerminalTheme(self.pt_input, self.pt_output, self.terminal_appearance)
        threading.Thread(target=self.follow_output, name="freehand-follow", daemon=True).start()
        try:
            # Replies can arrive between prompts too; cooked mode would echo them into the conversation.
            with self.pt_input.raw_mode():
                try:
                    self.terminal_theme.set_auto(self.theme_setting not in style.PALETTES)
                    return self.loop(patch_stdout)
                finally:
                    self.terminal_theme.close()
        finally:
            if self.log is not None:
                # prompt_toolkit turns line wrapping off while it draws and back on only in a "done" frame, which
                # hold_screen skips; left off, every long line in the shell afterwards is cut at the edge.
                sys.stdout.write("\x1b[?1049l\x1b[?7h\x1b[?25h")
                # the conversation stays in the terminal's scrollback, as other coding agents leave it: on the
                # alternate screen it went with it, and nothing of the session was left to scroll back to or find
                for line in self.log.lines[-SCROLLBACK_LINES:]:
                    sys.stdout.write(line.rsplit("\r", 1)[-1] + "\x1b[0m\n")
                sys.stdout.flush()
                Console(highlight=False).print(Text(self.goodbye(), style="dim"), soft_wrap=True)

    def goodbye(self) -> str:
        """The line left in the terminal: what the session used, and how to come back to it."""
        m = self.agent.meta
        used = [f"{kfmt(m['input_tokens'])} in · {kfmt(m['output_tokens'])} out"] if m.get("input_tokens") else []
        cost = cost_text(self.agent, long=False)
        return " · ".join(["Session saved", *used, *([cost] if cost else []),
                           f"freehand -c resumes it here (or --resume {self.dir.name})"])

    def follow_output(self) -> None:
        """With ctrl+o open, the running command's whole output grows in the log as it comes."""
        while True:
            time.sleep(0.5)
            r = self.renderer
            g = r.group
            if r.expanded and g is not None and g.block is not None and g.printed and r.tool_file \
                    and g.calls and g.calls[-1]["result"] is None:
                g.block.changed()

    def loop(self, patch_stdout: Any) -> int:
        assert self.prompt is not None
        # inline, output from the working thread appears above the input; on the full screen it goes to the log
        with patch_stdout(raw=True) if self.log is None else contextlib.nullcontext():
            while True:
                if self.setup_due:                      # nothing to sign a request with: offer the ways to get it
                    self.setup_due = False
                    self.login()
                    continue
                prefill, self.prefill = self.prefill, ""
                try:
                    self.prompt.commands = self.menu_commands()
                except Exception:  # noqa: BLE001  (a command file that cannot be read: the built-ins stay)
                    self.prompt.commands = COMMANDS
                try:
                    text, self.first = (self.first, None) if self.first else (self.prompt.read(prefill), None)
                except KeyboardInterrupt:
                    continue
                except EOFError:                        # (while the model works the input asked first, in a flash)
                    break
                if text == tui.REWIND:
                    self.rewind()
                    continue
                if text == tui.HISTORY:
                    self.search_history()
                    continue
                if text == tui.MODEL:                   # Alt-P
                    self.prefill = self.prompt.left
                    self.handle("/model")
                    continue
                if not text.strip():
                    continue
                try:
                    if self.handle(text) == "quit":
                        break
                except KeyboardInterrupt:
                    continue
            if self.busy:
                self.interrupt()
                if self.worker:
                    self.worker.join(30)
            self.wait_stage(cut=True)
            self.release()
        if self.log is None:
            self.renderer.notice("Session saved · freehand -c resumes it here")
        return 0

    def compose(self, text: str) -> tuple[str, list[tuple[str, bytes]], list[str], list[str]]:
        """What the model receives: pasted text expanded, `[Image #n]` and named image files attached. Returns
        (text, images as (label, bytes), attachment labels to show, problems)."""
        text = self.expand_pastes(text)
        images: list[tuple[str, bytes]] = []
        labels: list[str] = []
        for n in dict.fromkeys(int(x) for x in re.findall(r"\[Image #(\d+)\]", text)):
            if n in self.images:
                label, data = self.images[n]
                images.append((label, data))
                labels.append(f"[Image #{n}] {label} · {size_text(len(data))}")
        found, problems = inputs.find_images(text, self.cwd, int(self.agent.cfg.get("image_max_bytes") or 4_000_000))
        for path, _ in found:
            data = path.read_bytes()
            images.append((path.name, data))
            labels.append(f"{short_path(path)} · {size_text(len(data))}")
        return text, images, labels, problems

    def handle(self, text: str) -> str | None:
        stripped = text.strip()
        literal = bool(text[:1].isspace())
        if not literal and stripped.startswith("!"):
            self.shell(stripped)
            return None
        cmd = stripped.split()[0] if stripped and not literal else ""
        if cmd in ALIASES:
            stripped = ALIASES[cmd] + stripped[len(cmd):]
            cmd = ALIASES[cmd]
        if stripped.startswith("/") and cmd in COMMANDS:
            self.renderer.command(stripped)
            if self.busy and cmd not in self.BUSY_OK:
                # it cannot run mid-turn; back in the input, Enter runs it once the model is done
                self.prefill = stripped
                self.renderer.info(Text(f"{cmd} runs once the model is done; it is back in the input (esc stops "
                                        "the model)", style="dim"))
                return None
            try:
                return self.command(stripped)
            except session.SettingsError as exc:      # config.json broke while the session was open
                self.say(f"Not saved as a default: {exc}", "err")
                return None
            except OSError as exc:                    # a path that is not there, an editor that is not: said, not fatal
                where = f": {exc.filename}" if exc.filename else ""
                self.say(f"{cmd} failed, {exc.strerror or exc}{where}", "err")
                return None
        model_text: str | None = None
        if re.fullmatch(r"/[a-z0-9][a-z0-9_-]*", cmd):
            # a command of your own, a skill by name, /init or /review: its text is the message
            model_text = usercommands.expand(self.cwd, stripped, project=self.trusted(), taken=COMMANDS)
        if model_text is None and re.fullmatch(r"/[a-z0-9_-]+", cmd):
            near = difflib.get_close_matches(cmd, list(self.menu_commands()), n=1)
            self.renderer.command(stripped)
            meant = f" Did you mean {near[0]}?" if near else ""
            self.say(f"No command {cmd}.{meant} /help lists them; a space first sends it to the model.", "warn")
            self.prefill = stripped                   # to correct: a guess put there, Enter would run it (/quit)
            return None
        if not self.busy and session.credentials_problem(self.agent.cfg):
            self.prefill = text                       # the message waits in the input while the person signs in
            if self.login():
                self.say("Your message is back in the input: Enter sends it.", "dim")
            return None
        model_text, images, labels, problems = self.compose(model_text or text)
        with self.queue_lock:
            if self.busy:
                if images:
                    self.renderer.notice("Images go with a new message once the model is done (esc stops it); your "
                                         "message is back in the input.", "warn")
                    self.prefill = text
                    return None
                self.queued.append(text)
                self.sent_as[text] = model_text
                self.agent.queue_message(model_text)
                return None
        self.renderer.user(stripped, labels)
        for note in problems:
            self.renderer.info(Text(note, style="warn"))
        self.start_turn(model_text, images)
        return None

    def shell(self, text: str) -> None:
        """`!command` runs in your shell and the model gets the output with your next message; `!!command` only runs."""
        share = not text.startswith("!!")
        command = text[1:].strip() if share else text[2:].strip()
        if not command:
            return
        limit = int(self.agent.cfg.get("tool_output_max_chars") or 40000)
        procs: list[Any] = []
        try:
            if self.prompt is None:                       # no screen to keep alive (a test, a pipe)
                rc, output = inputs.run_shell(command, self.cwd, limit)
            else:
                # in a thread, with a line saying it runs: the screen froze, and Esc could not stop it
                # (it has no keyboard: an editor or a password prompt waits until Esc)
                chunks: list[bytes] = []
                done, got = self.wait(f"Running {command.splitlines()[0][:48]}",
                                      lambda: inputs.run_shell(command, self.cwd, limit, started=procs.append,
                                                               output=chunks),
                                      tail=lambda: inputs.shown_so_far(chunks))
                if not done:
                    if procs:
                        inputs.stop_shell(procs[0])
                    self.renderer.notice(f"stopped: {command.splitlines()[0][:60]}", "warn")
                    return
                rc, output = got
        except KeyboardInterrupt:
            self.renderer.notice("stopped", "warn")
            return
        self.renderer.shell(command, rc, output)
        if not share:
            return
        shared = f"I ran this command myself:\n$ {command}\n{output.rstrip()}\n[exit {rc}]"
        if self.busy:
            self.agent.queue_message(shared)
        else:
            self.agent.add_user_context(shared)
        later = "at its next step" if self.busy else "with your next message"
        self.renderer.info(Text(f"The model will see this output {later} (!! runs without sharing).", style="dim"))

    def trusted(self) -> bool:
        """Whether this folder's own instructions, skills and commands are used (decided when the session began)."""
        return self.agent.cfg.get("project_instructions", True) is not False

    def menu_commands(self) -> dict[str, str]:
        """The `/` menu: Freehand's commands, then the ones that are messages (yours, the project's when it is
        trusted, the skills by name, /init and /review)."""
        mine = {"/" + c["name"]: c["description"] + (" (skill)" if c["kind"] == "skill" else "")
                for c in usercommands.available(self.cwd, project=self.trusted(), taken=COMMANDS)}
        return {**COMMANDS, **mine}

    def start_turn(self, text: str, images: list[tuple[str, bytes]] | None = None) -> None:
        self.agent.reset_cancel()
        self.busy, self.stopping, self.quit_requested = True, False, False
        self.turns_started += 1
        self.turn_t0 = time.time()
        self.renderer.stream_chars = 0

        def work() -> None:
            try:
                message: str | None = text
                attached = images or []
                while message:
                    if not self.send(message, attached):
                        break
                    attached = []
                    with self.queue_lock:
                        leftovers = self.agent.take_inbox()   # sent after the model's last step: the next message
                        if leftovers:
                            self.queued.clear()
                    message = "\n\n".join(leftovers) if leftovers else None
                    if message:
                        self.renderer.user(message)
            finally:
                with self.queue_lock:
                    self.return_pending()
                    self.stopping = False
                    self.renderer.close_line()
                    self.busy = False
                self.refresh()

        self.worker = threading.Thread(target=work, name="freehand-turn", daemon=True)
        self.worker.start()

    def return_pending(self) -> None:
        """A failed or stopped turn must leave no invisible messages for the next request."""
        with self.queue_lock:
            pending = self.agent.take_inbox()
            queued = list(self.queued)
            self.queued.clear()
            restored = []
            for message in pending:
                index = next((i for i, text in enumerate(queued) if self.sent_as.get(text, text) == message), None)
                restored.append(queued.pop(index) if index is not None else message)
            self.sent_as.clear()
            if restored:
                self.renderer.info(Text("Not sent: " + " / ".join(t.splitlines()[0][:60] for t in restored)
                                        + " · back in the input", style="dim"))
                if self.prompt is not None and self.prompt.app.is_running:
                    self.prompt.give_back("\n\n".join(restored))
                else:
                    # A picker has closed read(); its next read resets the buffer from prefill.
                    self.prefill = "\n\n".join([*restored, *([self.prefill] if self.prefill else [])])

    def search_history(self) -> None:
        """Ctrl-R: what was sent, newest first, filtered by typing; the pick goes in the input, else what was there."""
        assert self.prompt is not None
        left = self.prompt.left
        sent = list(dict.fromkeys(reversed(list(self.prompt.buffer.history.get_strings()))))
        if not sent:
            self.prompt.flash("Nothing sent yet", 1.5)
            self.prefill = left
            return
        rows = [(t.splitlines()[0][:200], f"+{len(t.splitlines()) - 1} lines" if "\n" in t else "") for t in sent]
        pick = self.select("Search what you sent", rows, subtitle="Type to filter · Enter puts it in the input")
        if pick is not None and left.strip() and left != sent[pick]:
            self.prompt.buffer.history.append_string(left)        # replaced, not lost: ↑ brings it back
        self.prefill = sent[pick] if pick is not None else left

    def take_back(self) -> str | None:
        """↑ while the model works: the last queued message back into the input, if the model has not read it."""
        with self.queue_lock:
            if not self.queued or not self.agent.unqueue(self.sent_as.get(self.queued[-1], self.queued[-1])):
                return None
            self.refresh()
            return self.queued.pop()

    def notify(self, elapsed: float, status: str) -> None:
        """After a turn longer than 30 s: the terminal bell, or a macOS notification with "notify": "system"."""
        mode = str(session.load_settings().get("notify", "bell"))
        if elapsed < 30 or mode == "off":
            return
        if mode == "system" and sys.platform == "darwin":
            message = "Turn finished" if status in ("replied", "done") else f"Turn ended: {status}"
            subprocess.run(["osascript", "-e", f'display notification "{message}" with title "Freehand"'],
                           capture_output=True, timeout=5)
        else:
            sys.stdout.write("\a")
            sys.stdout.flush()

    def refresh(self) -> None:
        app = getattr(self.prompt, "app", None)
        if app is not None and app.is_running:
            app.invalidate()
        tui.redraw_questions()                    # a picker open over the log draws it too, as it grows

    def send(self, text: str, images: list[tuple[str, bytes]] | None = None) -> bool:
        """Run one turn (in the working thread). Returns False when the turn was interrupted or failed."""
        self.agent.sync()                    # turns run meanwhile by another Freehand on this session come first
        asked, at, sent = text, len(self.agent.items), time.time()

        def record(commit: str | None) -> None:
            with self.snap_lock:
                self.save_messages(self.messages()
                                   + [{"items": at, "commit": commit, "text": asked[:4000], "time": sent}])
        # the snapshot of the files is taken while the model is first called: commands wait for it, the model does not
        ready = self.snaps.checkpoint_async(tui.fit((asked.strip().splitlines() or [""])[0], 80), record,
                                            lock=self.snap_lock)
        self._last_snap = ready
        self.agent.tools_gate = ready
        parts = []
        for _, data in images or []:
            export.store_image(self.dir, data)
            parts.append(image_part(data))
        if self.fresh:
            text = session.context_block(self.cwd, project=self.trusted()) + text
            self.fresh = False
        t0 = time.time()
        try:
            status, summary = self.agent.submit(text, [p for p in parts if p], clear_cancel=False)
        except (Cancelled, KeyboardInterrupt):
            self.agent.tools_gate = None
            # what the person read of a stopped reply is what the model goes on from, as in the browser
            cut = self._said.strip() if len(self.agent.items) == self._said_at else ""
            kept = said_item(self.agent.provider.name, cut) if cut else None
            if kept:
                self.agent.journal("assistant", text=cut)
            self.agent.interrupted()
            if kept:
                self.agent.items.append(kept)
                self.agent.save_transcript()
                self.agent.save_meta()
            self._said = ""
            self.wait_stage(cut=True)
            self.renderer.interrupted()
            self.return_pending()
            return False
        except SessionBusy as exc:
            ready.wait()
            self.agent.tools_gate = None
            self.wait_stage(cut=True)
            self.renderer.settle(finished=False)
            self.renderer.close_turn(Text(str(exc), style="err"))
            return False
        except Exception as exc:  # noqa: BLE001
            ready.wait()
            self.agent.tools_gate = None
            self.wait_stage(cut=True)
            self.renderer.settle(finished=False)
            self.renderer.close_turn(Text(f"error: {exc!r}", style="err"))
            return False
        ready.wait()
        self.agent.tools_gate = None
        if self.snaps.disabled and not self.snap_warned:
            self.renderer.notice(self.snaps.disabled, "warn")
            self.snap_warned = True
        self.wait_stage()                                 # a context edit just before the end plays out first
        self.renderer.settle()
        self.renderer.close_line()
        elapsed = time.time() - t0
        hooks.run_event("post_turn", {"session": self.dir.name, "cwd": str(self.cwd), "status": status,
                                      "elapsed_s": round(elapsed, 1)}, cwd=self.cwd, blocking=False)
        if status == "context_full":
            self.renderer.close_turn(Text(f"The conversation no longer fits: {summary}. /context opens the transcript so "
                                          "you can cut it down (the model's own edits work the same way), /new starts a "
                                          "fresh session, /model can switch to a model with a larger window.", style="err"))
        elif status not in ("replied", "done"):
            self.renderer.close_turn(Text(f"{status}: {summary}", style="err"))
        else:
            self.renderer.close_turn(Text.assemble(("✓ ", "ok"), (f"Worked for {tui.duration(elapsed)}", "dim")))
            if not getattr(self, "titling", False) and session.auto_titles():
                self.titling = True                       # one try per session opened: a failed one is not repeated
                threading.Thread(target=session.auto_title, args=(self.dir,), name="freehand-title", daemon=True).start()
        self.notify(elapsed, status)
        window = self.agent.cfg.get("context_window")
        if window and self.agent.meta["last_context_tokens"] >= 0.85 * window and status != "context_full":
            self.renderer.notice(f"The context is {100 * self.agent.meta['last_context_tokens'] / window:.0f}% full. "
                                 "The model sees this too and can trim its transcript; /context lets you do it.", "warn")
        return status in ("replied", "done")

    # ---- commands --------------------------------------------------------------------------------------------------- #
    def set_session_config(self, key: str, value: Any) -> None:
        self.agent.cfg[key] = value
        path = self.dir / "config.json"
        cfg = json.loads(path.read_text(encoding="utf-8"))
        cfg[key] = value
        path.write_text(json.dumps(cfg, indent=1) + "\n", encoding="utf-8")

    def set_config(self, key: str, value: Any) -> None:
        self.set_session_config(key, value)
        session.save_session_setting(self.agent.cfg, key, value)
        if key in self.overrides:                       # picked since --model/--effort: /new keeps the pick
            self.overrides[key] = value

    def select(self, title: str, rows: list[tuple[str, str]], initial: int = 0, subtitle: str = "",
               filterable: bool = True, **more: Any) -> Any:
        self.asking = title
        try:
            return tui.select(title, rows, style=self.style, subtitle=subtitle, initial=initial, filterable=filterable,
                              input=self.pt_input, output=self.pt_output, log=self.log, **more)
        finally:
            self.asking = None

    def secret(self, title: str, subtitle: str = "") -> str | None:
        """Something typed without being shown (an API key). It is returned to the caller and kept nowhere here."""
        self.asking = title
        try:
            return tui.secret(title, style=self.style, subtitle=subtitle, input=self.pt_input, output=self.pt_output,
                              log=self.log)
        finally:
            self.asking = None

    def wait(self, label: str, work: Any, tail: Any = None) -> tuple[bool, Any]:
        """Run *work* (the network, a browser, a server starting) while the screen says what is being waited for;
        *tail* gives what a command has written so far, shown under it."""
        self.asking = label
        try:
            return tui.wait(label, work, style=self.style, input=self.pt_input, output=self.pt_output, log=self.log,
                            tail=tail)
        finally:
            self.asking = None

    def ask(self, title: str, subtitle: str = "", default: str = "") -> str | None:
        self.asking = title
        try:
            return tui.ask(title, style=self.style, subtitle=subtitle, default=default, input=self.pt_input,
                           output=self.pt_output, log=self.log)
        finally:
            self.asking = None

    def say(self, text: str, style_: str = "") -> None:
        self.renderer.info(Text(text, style=style_))

    # ---- rewind (Esc Esc) ------------------------------------------------------------------------------------------ #
    def messages(self) -> list[dict[str, Any]]:
        """Each message that started a turn: where the transcript stood before it, and the files' checkpoint."""
        try:
            return json.loads((self.dir / "messages.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return []

    def save_messages(self, records: list[dict[str, Any]]) -> None:
        (self.dir / "messages.json").write_text(json.dumps(records, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    def cut_point(self, record: dict[str, Any] | None, text: str, nth: int) -> int | None:
        """Where the transcript goes back to: before the message's item (and any notes sent with it). None when the
        message is no longer in the transcript (a context edit took it out)."""
        items, snippet = self.agent.items, text.strip()[:200]
        found = [i for i, item in enumerate(items) if snippet and snippet in user_item_text(item)]
        if record is not None:
            at = int(record.get("items") or 0)
            if any(at <= i <= at + 2 for i in found):
                return at
        return found[min(nth, len(found) - 1)] if found else None

    def rewind(self) -> None:
        """Esc Esc: rewind to before one of your messages, with the conversation, the files or
        both; the message goes back into the input."""
        self._wait_snapshot()
        shown = [e for e in export.timeline(self.dir) if e["kind"] == "user" and not e.get("queued")]
        if not shown:
            self.say("Nothing to rewind yet.", "dim")
            return
        records = self.messages()
        offset = len(shown) - len(records)                 # records line up with the newest messages
        firsts = [(e["text"].strip().splitlines() or [""])[0] for e in shown]
        rows = [(first, tui.ago(records[i - offset]["time"]) if 0 <= i - offset < len(records) else "")
                for i, first in enumerate(firsts)]
        pick = self.select("Rewind", rows, initial=len(rows) - 1,
                           subtitle="Go back to before one of your messages: the conversation, the files, or both")
        if pick is None:
            return
        record = records[pick - offset] if 0 <= pick - offset < len(records) else None
        text = shown[pick]["text"]
        cut = self.cut_point(record, text, sum(1 for f in firsts[:pick] if f == firsts[pick]))
        changes: list[tuple[str, str]] = []
        if record and record.get("commit") and not self.snaps.disabled:
            try:
                changes = self.snaps.changes_since(record["commit"])
            except SnapshotError:
                changes = []
        files = f"{len(changes)} file{'s' * (len(changes) != 1)}"
        options = ([("Restore code and conversation", f"{files} and everything from this message on")]
                   if changes and cut is not None else [])
        options += [("Restore conversation", "keep the files as they are")] if cut is not None else []
        options += [("Restore code", f"{files}; keep the conversation")] if changes else []
        if not options:
            self.say("Nothing to restore: the files have not changed since, and a context edit took this message "
                     "out of the transcript.", "dim")
            return
        options.append(("Never mind", ""))
        choice = self.select(f"Rewind to before “{tui.fit(firsts[pick], 50)}”", options, filterable=False)
        if choice is None or options[choice][0] == "Never mind":
            return
        what = options[choice][0]
        listing = ", ".join(p for _, p in changes[:20]) + (f" and {len(changes) - 20} more" if len(changes) > 20 else "")
        if "code" in what and record:
            self.snaps.restore_to(record["commit"])
        if "conversation" in what and cut is not None:
            self.agent.items = self.agent.items[:cut]
            self.agent.save_transcript()
            self.agent.journal("rewind", users=pick)
            self.agent.save_meta()
            self.save_messages(records[:max(pick - offset, 0)])
            self.fresh = self.fresh or cut == 0
            self.context_estimate = None
            if "code" not in what and changes:
                self.agent.notes.append("[harness] the user rewound the conversation to before one of their messages; "
                                        f"the files kept the changes made after it: {listing}.")
            self.prefill = text
            self.redraw_conversation()
        elif "code" in what:
            self.agent.notes.append(f"[harness] the user put the files back as they were before their message "
                                    f"“{firsts[pick][:80]}”: {listing}.")
        self.say(f"Rewound to before “{tui.fit(firsts[pick], 60)}”: " + {
            "Restore code and conversation": f"the conversation and {files}",
            "Restore conversation": "the conversation; the files stay as they are",
            "Restore code": f"{files}; the conversation stays"}[what] + ".", "ok")

    def redraw_conversation(self, every: bool = False) -> None:
        """After a rewind, the full screen shows the conversation as it now is (*every*: all of its steps)."""
        if self.logc is None:
            return
        self.logc.clear()
        r = self.renderer
        r.printed, r.in_turn, r.in_reply, r.group, r.last_kind = False, False, False, None, None
        self.c.print()
        self.print_banner(self.c)
        r.printed, r.last_kind = True, "banner"
        if self.agent.items:
            self.replay(resumed=False, every=every)

    def undo(self) -> None:
        self._wait_snapshot()
        if self.snaps.disabled:
            self.say(self.snaps.disabled, "warn")
            return
        entries = self.snaps.entries()
        if not entries:
            self.say("Nothing to undo in this session.", "dim")
            return
        last = entries[-1]
        changes = self.snaps.changes_since(last["commit"])
        if not changes:
            self.snaps._save(entries[:-1])
            self.say(f"No file changes since before “{label_text(last)}”. /undo again to go further back.", "dim")
            return
        names = {"A": "remove (added)", "M": "restore", "D": "restore (deleted)"}
        listing = Text(f"Restore the files to how they were before “{label_text(last)}”:")
        for status, path in changes[:30]:
            listing.append(f"\n  {names.get(status, status):<18}", style="dim")
            listing.append(path)
        if len(changes) > 30:
            listing.append(f"\n  … {len(changes) - 30} more", style="dim")
        self.renderer.info(listing)
        # No first: Enter by habit must not put files back
        if self.select("Undo these changes?", [("No, keep them", ""), ("Yes, restore these files", "")],
                       filterable=False) != 1:
            self.say("Kept.", "dim")
            return
        _, done = self.snaps.undo() or (None, [])
        files = ", ".join(p for _, p in done[:20]) + (f" and {len(done) - 20} more" if len(done) > 20 else "")
        self.agent.notes.append(f"[harness] the user undid the file changes made since their message "
                                f"“{last['label']}”; these files are back to their earlier state: {files}.")
        files = f"{len(done)} file{'s' * (len(done) != 1)}"
        self.say(f"Undone: {files} restored. The model will be told with your next message.", "ok")

    def help(self) -> None:
        """The commands by what they are for, then the keys in as many columns as the width takes."""
        def build() -> Any:
            room = self.c.width - 4                      # beside the margin and the keys' own indent
            table = Table.grid(padding=(0, 2))
            table.add_column(no_wrap=True)
            table.add_column(style="dim")
            for n, (title, group) in enumerate(COMMAND_GROUPS):
                if n:
                    table.add_row("", "")
                table.add_row(Text(title, style="title"), "")
                for name, about in group.items():
                    table.add_row(Text("  " + name, style="accent"), about)
            keys = tui.SHORTCUTS + [("\\ enter", "new line"), ("?", "these keys")]
            key_w, what_w = max(len(k) for k, _ in keys), max(len(w) for _, w in keys)
            cols = max(1, min(3, (room + 2) // (key_w + what_w + 4)))
            rows = -(-len(keys) // cols)
            grid = Table.grid(padding=(0, 2))
            for _ in range(cols):
                grid.add_column(style="accent", no_wrap=True, min_width=key_w)
                grid.add_column(style="dim", no_wrap=True, min_width=what_w)
            for r in range(rows):                        # down the columns, as the footer's `?` lists them
                cells: list[str] = []
                for c in range(cols):
                    i = c * rows + r
                    cells += list(keys[i]) if i < len(keys) else ["", ""]
                grid.add_row(*cells)
            return Group(table, Text(""), Text("Keys", style="title"), Padding(grid, (0, 0, 0, 2)))
        self.renderer.info(Deferred(build))

    def credentials(self) -> list[str]:
        """Every credential Freehand could use, by name only: the sign-in, and keys saved or in the environment;
        the one this session signs with is marked."""
        store = auth.Store()
        acct = store.active()
        found = []
        chatgpt = self.agent.meta.get("auth") == "chatgpt" or plan_signs(self.agent.cfg)
        env = str(self.agent.cfg.get("api_key_env") or "")
        if acct and acct.get("refresh_token"):
            found.append(f"ChatGPT sign-in ({acct.get('email') or acct.get('subject')})"
                         + ("" if acct.get("plan_usage") else ", plan usage not enabled") + (" (in use)" * chatgpt))
        saved = store.api_keys()
        for name in sorted({v[2] for v in cli.KEY_SERVICES.values()} | set(saved)):
            used = " (in use)" if name == env and not chatgpt else ""
            if os.environ.get(name):
                found.append(f"{name} in the environment{used}")
            elif name in saved:
                found.append(f"{name} saved{used}")
        return found

    def status(self) -> None:
        from freehand import mcp
        m, cfg = self.agent.meta, self.agent.cfg
        grid = Table.grid(padding=(0, 3))
        grid.add_column(style="dim", no_wrap=True)
        grid.add_column()
        window = cfg.get("context_window")
        used = m["last_context_tokens"]
        cached = f" ({100 * m['cached_tokens'] / m['input_tokens']:.0f}% cached)" if m["input_tokens"] else ""
        grid.add_row("Model", f"{cfg['model']} · {cfg.get('reasoning_effort')} · {cfg.get('provider') or 'openai-responses'}")
        grid.add_row("Account", plan_text(self.agent))
        grid.add_row("Credentials", " · ".join(self.credentials()) or Text("none: /login", style="warn"))
        grid.add_row("Context", f"{used:,} tokens" + (f" of {window:,} ({100 * used / window:.0f}%)" if window else ""))
        grid.add_row("This session", f"model calls {m['model_calls']} · tool calls {m['tool_calls']} · context edits "
                                     f"{m['transcript_edits']}")
        grid.add_row("Tokens", f"in {m['input_tokens']:,}{cached} · out {m['output_tokens']:,}" +
                     (f" · {cost_text(self.agent)}" if cost_text(self.agent) else ""))
        servers = len(mcp.servers(session.load_settings()))
        skills = len(session.skills(self.cwd, cfg.get("project_instructions", True) is not False))
        grid.add_row("Extras", f"{servers} MCP server{'s' * (servers != 1)} (/mcp) · "
                               f"{skills} skill{'s' * (skills != 1)} (/skills)")
        grid.add_row("Session", short_path(self.dir))
        self.renderer.info(grid)

    def command(self, text: str) -> str | None:
        cmd, _, arg = text.partition(" ")
        arg = arg.strip()
        if cmd == "/quit":
            return "quit"
        if cmd == "/undo":
            self.undo()
        elif cmd == "/help":
            self.help()
        elif cmd == "/model":
            if not arg:
                models = self.models()
                current = str(self.agent.cfg["model"])
                if models:
                    rows = [(m, "current" if m == current else "") for m in models]
                    pick = self.select("Model", rows, initial=models.index(current) if current in models else 0,
                                       subtitle="Used for this session and new ones · type a name the list "
                                                "does not have to use it",
                                       typed=("Use “{}”", "a name the service did not list"))
                    # a typed name was asked for as it is: not asked about again
                    arg = pick if isinstance(pick, str) else models[pick] if pick is not None else ""
                    if isinstance(pick, str):
                        self.model_cache.setdefault(
                            (self.agent.cfg.get("provider"), self.agent.cfg.get("api_base")), []).append(pick)
                else:
                    self.say("/model NAME switches to another model.", "dim")
            elif arg != self.agent.cfg.get("model"):
                # a typo was taken as is, saved as the default for new sessions, and the next call failed
                known = self.models()
                if known and arg not in known:
                    close = difflib.get_close_matches(arg, known, n=3, cutoff=0.4)
                    rows = [(m, "") for m in close] + [(f"Use {arg} anyway", "the service did not list it"),
                                                       ("Keep " + str(self.agent.cfg["model"]), "")]
                    pick = self.select(f"{arg} is not a model this service lists", rows,
                                       subtitle="Did you mean one of these?" if close else "")
                    arg = (close[pick] if pick is not None and pick < len(close)
                           else arg if pick == len(close) else "")
            gw = self.agent.cfg.get("gateway")
            route = session.gateway_route(arg, gw) if arg and gw else None
            if route and route["provider"] != self.agent.provider.name:
                had_items = bool(self.agent.items)
                try:                                     # e.g. GPT -> Claude: the transcript changes format
                    self.agent.switch_api(arg, **route)
                except ValueError as exc:
                    self.say(str(exc), "err")
                    arg = ""
                else:
                    for k, v in route.items():
                        self.set_session_config(k, v)
                    if had_items:
                        self.say(f"Switched to the {providers.FORMAT_NAMES[route['provider']]} API; the transcript "
                                 "was converted and earlier reasoning left out.", "dim")
            if arg:
                self.set_config("model", arg)
                for key, value in session.model_changes(self.agent.cfg, arg).items():
                    self.set_session_config(key, value)
                self.renderer.server = urlparse_host(self.agent.cfg.get("api_base"))
                self.set_session_config("context_window", self.agent.cfg["context_window"])
            self.say(f"Model: {self.agent.cfg['model']}")
        elif cmd == "/effort":
            if not arg:
                current = str(self.agent.cfg.get("reasoning_effort"))
                pick = self.select("Reasoning effort", [(e, "current" if e == current else "") for e in EFFORTS],
                                   initial=EFFORTS.index(current) if current in EFFORTS else 2, filterable=False)
                arg = EFFORTS[pick] if pick is not None else ""
            if arg in EFFORTS:
                self.set_config("reasoning_effort", arg)
            elif arg:
                self.say(f"effort must be one of {', '.join(EFFORTS)}", "err")
            self.say(f"Reasoning effort: {self.agent.cfg.get('reasoning_effort')}")
        elif cmd == "/thinking":
            modes = Renderer.THINKING
            if not arg:
                about = {"titles": "not in the conversation (the default; -p prints one line per step)",
                         "full": "each step's whole summary in the conversation", "off": "nothing anywhere"}
                pick = self.select("Reasoning summaries", [(m, about[m]) for m in modes],
                                   initial=modes.index(self.renderer.thinking), filterable=False)
                arg = modes[pick] if pick is not None else self.renderer.thinking
            if arg not in modes:
                self.say(f"use one of: {', '.join(modes)}", "err")
                arg = self.renderer.thinking
            self.renderer.thinking = arg
            session.save_setting("show_thinking", arg)
            self.say(f"Reasoning summaries: {arg} (the full text is always kept in the transcript)")
        elif cmd == "/theme":
            names = list(style.THEMES)
            about = {"auto": "follow terminal appearance; /theme auto refreshes the background"}
            current = self.theme_setting if self.theme_setting in names else "auto"
            if not arg:
                pick = self.select("Theme", [(n, " · ".join(t for t in ("current" if n == current else "",
                                                                         about.get(n, "")) if t))
                                             for n in names], initial=names.index(current), filterable=False)
                arg = names[pick] if pick is not None else ""
            if arg in names:
                self.theme_setting = arg
                if arg in style.PALETTES:
                    self.apply_theme(arg)
                session.save_setting("theme", arg)
                if self.terminal_theme:
                    self.terminal_theme.set_auto(arg == "auto")
                    if arg == "auto":
                        self.terminal_theme.refresh()
            elif arg:
                self.say(f"/theme takes one of: {', '.join(names)}", "err")
            shown = self.theme_setting if self.theme_setting in names else "auto"
            self.say(f"Theme: {shown}")
        elif cmd == "/vim":
            on = (arg == "on") if arg in ("on", "off") else not (self.prompt is not None and self.prompt.vim)
            if self.prompt is not None:
                self.prompt.set_vim(on)
            session.save_setting("editor_mode", "vim" if on else "emacs")
            self.say("Vim keys in the input: Esc for normal mode (Esc there stops the model), i to type again. "
                     "/vim turns them off." if on else "The usual keys in the input again.", "dim")
        elif cmd == "/mouse":
            on = (arg == "on") if arg in ("on", "off") else not tui.mouse_capture[0]
            tui.mouse_capture[0] = on
            session.save_setting("mouse", on)
            self.refresh()
            self.say("Mouse on: the wheel scrolls the conversation and a drag copies (Option-drag selects as the "
                     "terminal does). /mouse turns it off." if on else
                     "Mouse off: select and copy as the terminal does; PgUp and PgDn scroll. /mouse turns it on.",
                     "dim")
        elif cmd == "/fork":
            self.fork()
        elif cmd == "/status":
            self.status()
        elif cmd == "/context":
            editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
            path = self.dir / "transcript.json"
            before = path.read_bytes() if path.exists() else b""
            subprocess.call(shlex.split(editor) + [str(path)])
            if self.log is not None:              # the editor may have left the alternate screen
                sys.stdout.write("\x1b[?1049h")
                sys.stdout.flush()
            if (path.read_bytes() if path.exists() else b"") == before:
                self.say("The context is unchanged.", "dim")
            else:
                self.say("Your edits are sent with the next message (an invalid edit is reported and ignored).", "dim")
        elif cmd == "/skills":
            found = session.skills(self.cwd, self.agent.cfg.get("project_instructions", True) is not False)
            grid = Table.grid(padding=(0, 2))
            grid.add_column(style="accent", no_wrap=True)
            grid.add_column(style="dim")
            for s in found:
                grid.add_row(s["name"], s["description"])
            self.renderer.info(grid if found else Text("No skills: `freehand skills` says where they go.", style="dim"))
        elif cmd == "/new":
            self.open(session.create(self.cwd, interactive=True, overrides={**self.overrides, **self.permissions()}))
            self.forget_inputs()
            self.start_over()
            self.say(f"New session {self.dir.name}", "dim")
        elif cmd == "/resume":
            self.resume()
        elif cmd == "/rename":
            if arg:
                session.set_title(self.dir, arg)
                self.say(f"Renamed: {arg}", "dim")
            else:
                self.say("Usage: /rename <title>", "dim")
        elif cmd == "/export":
            target = Path(arg).expanduser() if arg else self.cwd / f"freehand-{self.dir.name}.html"
            text = session.export_markdown(self.dir) if target.suffix.lower() in (".md", ".markdown") else export.export_html(self.dir)
            target.write_text(text, encoding="utf-8")
            link = Text("Saved ")
            link.append(short_path(target), style=f"accent link file://{target.resolve()}")
            self.renderer.info(link)
        elif cmd == "/usage":
            m = self.agent.meta
            cached = f" ({100 * m['cached_tokens'] / m['input_tokens']:.0f}% cached)" if m["input_tokens"] else ""
            cost = f" · {cost_text(self.agent)}" if cost_text(self.agent) else ""
            calls = m["model_calls"]
            self.say(f"This session: {calls} model call{'s' * (calls != 1)} · in {m['input_tokens']:,}{cached} · "
                     f"out {m['output_tokens']:,}{cost}")
            if m.get("auth") == "chatgpt":           # the plan's limits are ChatGPT's to show
                self.say(f"Your ChatGPT plan's usage: {auth.USAGE_URL}", "dim")
        elif cmd == "/login":
            self.login()
        elif cmd == "/logout":
            self.logout()
        elif cmd == "/mcp":
            self.mcp(arg)
        elif cmd == "/diff":
            self.diff(arg)
        elif cmd == "/copy":
            self.copy(arg)
        return None

    def permissions(self) -> dict[str, Any]:
        """The boundary this session runs in, for a session that takes its place (/new, a new sign-in)."""
        return {k: self.agent.cfg.get(k) for k in PERMISSION_KEYS if k in self.agent.cfg}

    # ---- signing in and out ---------------------------------------------------------------------------------------- #
    def login(self) -> bool:
        """The ways to give Freehand something to sign its requests with, as a list to pick from. Returns whether
        this session has it afterwards."""
        missing = session.credentials_problem(self.agent.cfg) is not None
        rows = [("Continue with ChatGPT", "your Plus or Pro plan; opens the browser"),
                ("Paste an OpenAI API key", "kept in auth.json, never shown"),
                ("Paste an Anthropic API key", "for Claude models; kept the same way"),
                ("Another service: OpenRouter, DeepSeek, Gemini…", "paste its API key; or a gateway or local server")]
        pick = self.select("Set up Freehand" if missing else "Sign in", rows, filterable=False,
                           subtitle=("Nothing to sign requests with yet. " if missing else "")
                           + "Pick how the model is reached; /login brings this list back.")
        if pick == 3:
            other = [k for k in cli.KEY_SERVICES if k not in ("openai", "anthropic")]
            rows = [(cli.KEY_SERVICES[k][0], str(session.SERVICES.get(k, {}).get("model") or "")) for k in other]
            rows.append(("A gateway or a local server", "LiteLLM, Ollama, vLLM: how to set one up"))
            got = self.select("Which service?", rows, subtitle="Its API key is asked for next and kept in auth.json.")
            if got is None:
                return not missing
            if got < len(other):
                self.login_key(other[got], default=True)
                return self.adopt_credentials()
            self.say("A gateway (LiteLLM, OpenRouter) or a local server (Ollama, vLLM) is named in "
                     f"{short_path(session.settings_path())}: \"api_base\" and \"provider\", or \"gateway\" for one "
                     "that serves several model families. `freehand login --key-env NAME` saves its key.\n"
                     f"How to: docs/gateway.md · {GATEWAY_DOC}")
            return not missing
        if pick == 0:
            self.login_chatgpt()
        elif pick in (1, 2):
            self.login_key(("openai", "anthropic")[pick - 1])
        ready = self.adopt_credentials() if pick is not None else not missing
        if missing and not ready:
            self.say("Nothing to sign requests with yet: /login brings the choices back.", "warn")
        return ready

    def login_chatgpt(self) -> None:
        store = auth.Store()
        hint = cli.remote_sign_in()

        def notify(text: str) -> None:
            words, _, url = text.partition("\n")
            self.say(words)
            # The link as one line of its own with nothing before it: copied from the screen, it still opens.
            self.c.print(Text(url, style="accent"), overflow="fold", crop=False)
            if url and self.prompt is not None:
                tui.copy_to_clipboard(url, self.prompt.app.output)
                self.say("The link is on the clipboard too.", "dim")
            if hint:
                self.say(hint, "warn")

        try:
            done, got = self.wait("Waiting for the sign-in in your browser",
                                  lambda: auth.login(store, notify=notify,
                                                     open_browser=(lambda url: None) if hint else None))
        except auth.AuthError as exc:
            self.say(f"Sign-in failed: {exc}", "err")
            return
        if not done:
            self.say("Stopped waiting for the browser; nothing was changed.", "dim")
            return
        acct, first = got
        if not acct.get("plan_usage"):
            self.say("Plan usage was not granted, so Freehand cannot use your ChatGPT plan with this sign-in. "
                     "/login again and allow it, or save an API key.", "warn")
            return
        self.say(f"Signed in with ChatGPT as {acct.get('email') or acct.get('subject')}.", "ok")
        if first:
            self.say("You're using your ChatGPT plan — Freehand's requests count toward your ChatGPT plan "
                     f"usage. Manage usage: {auth.USAGE_URL}", "bold")

    def login_key(self, service: str, default: bool = False) -> None:
        """Ask for an API key without showing it and save it in auth.json: it goes from the masked field to the
        store and is never printed, logged or put in the input's history. *default*: the service was picked by
        name, so new sessions use it without a second question."""
        label, provider, name = cli.KEY_SERVICES[service]
        where = short_path(auth.Store().path)
        key = self.secret(f"{label} API key", f"Paste or type it; it is not shown. It is saved in {where}, which "
                                              "only your account can read.")
        if not key:
            self.say("No key given; nothing was saved.", "dim")
            return
        said, other_default = cli.save_key(label, provider, name, key, default=default, service=service)
        del key
        self.say(f"{label} API key saved in {where}.", "ok")
        for line in said[1:]:
            self.say(line, "dim")
        if os.environ.get(name):
            self.say(f"{name} is set in the environment and comes first; the saved key is used when it is not.", "dim")
        if other_default and self.select(f"Use {label} for new sessions?", [
                ("Yes", f"new sessions use {label} and its models"),
                ("No", f"keep the provider you have; `freehand --provider {provider}` uses this key")],
                filterable=False) == 0:
            preset = session.SERVICES.get(service) or {}
            extra = {k: preset[k] for k in ("api_base", "api_key_env", "model")
                     if k in preset and provider == providers.CHAT}
            dropped = session.set_default_provider(str(provider), extra)
            where = short_path(session.settings_path())
            gone = f" (removed the previous provider's {', '.join(dropped)} from {where})" if dropped else ""
            self.say(f"New sessions use {label}{gone}.", "dim")

    def adopt_credentials(self) -> bool:
        """After a sign-in: can this session use it? One that has not said anything yet and was made for another
        provider gives way to a session for the provider new sessions now use, in the same folder."""
        if session.credentials_problem(self.agent.cfg) is None:
            return True
        if self.agent.items or self.busy:
            return False
        before = self.dir
        d = session.create(self.cwd, interactive=True, overrides=self.permissions())
        cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
        usable = session.credentials_problem(cfg) is None
        discard(before if usable else d)
        if usable:
            self.open(d)
            self.say(f"This session now uses {cfg.get('model')} ({cfg.get('provider')}).", "dim")
        return usable

    def logout(self) -> None:
        """Remove a credential: the one there is, or the one picked when there are several."""
        store = auth.Store()
        acct = store.active()
        found: list[tuple[str, str, str]] = []            # (what to remove, label, detail)
        if acct and acct.get("refresh_token"):
            found.append(("chatgpt", "ChatGPT sign-in", str(acct.get("email") or "")))
        for name in sorted(store.api_keys()):
            service = next((v[0] for v in cli.KEY_SERVICES.values() if v[2] == name), None)
            found.append((name, f"{service} API key" if service else f"API key {name}", f"saved as {name}"))
        if not found:
            self.say("Nothing to remove: no ChatGPT sign-in and no saved API key."
                     + (" A key in the environment is not Freehand's to remove." if self.credentials() else ""), "dim")
            return
        chosen = found
        if len(found) > 1:
            rows = [(label, detail) for _, label, detail in found]
            rows.append(("All of them", "the sign-in and every saved key"))
            pick = self.select("Remove which credential?", rows, filterable=False,
                               subtitle="It is removed from auth.json; a key in the environment is not touched.")
            if pick is None:
                return
            chosen = found if pick == len(found) else [found[pick]]
        for what, label, _ in chosen:
            if what == "chatgpt":
                done, revoked = self.wait("Revoking the ChatGPT sign-in", lambda: auth.logout(store))
                self.say("Signed out of ChatGPT." if done and revoked else
                         "Signed out of ChatGPT here; revocation was not confirmed." if done else
                         "Still revoking the ChatGPT sign-in in the background.")
            else:
                store.set_api_key(what, None)
                self.say(f"Removed the saved {label}." + (f" {what} is still set in the environment and stays in use."
                                                           if os.environ.get(what) else ""))
        if session.credentials_problem(self.agent.cfg):
            self.say("This session has nothing to sign requests with now: /login.", "warn")

    # ---- /mcp, /diff, /copy ---------------------------------------------------------------------------------------- #
    def mcp(self, arg: str = "") -> None:
        """The person's MCP servers; one of them, asked for its tools. Looking only: the model reaches a server from
        bash, and servers are added and removed with `freehand mcp`."""
        from freehand import mcp
        known = mcp.servers(session.load_settings())
        if not known:
            self.say("No MCP servers. Add one from a shell: `freehand mcp add NAME -- COMMAND [ARGS...]` or "
                     "`freehand mcp add NAME --url URL`.", "dim")
            return
        names = list(known)
        if arg and arg not in known:
            self.say(f"No MCP server is called {arg!r}; there are: {', '.join(names)}.", "err")
            return
        if not arg:
            pick = self.select("MCP servers", [(n, mcp.describe(known[n])) for n in names],
                               subtitle="Enter asks a server for its tools. The model reaches them from bash "
                                        "(freehand mcp tools, freehand mcp call).")
            if pick is None:
                return
            arg = names[pick]
        spec = known[arg]

        def ask() -> list[dict[str, Any]]:
            with mcp.open_client(arg, spec, timeout=MCP_TIMEOUT_S) as client:
                return client.tools()
        try:
            done, tools = self.wait(f"Asking {arg} for its tools", ask)
        except mcp.McpError as exc:
            self.say(f"{arg}: {exc}", "err")
            return
        if not done:
            return
        head = Text(arg, style="title")
        head.append(f" · {mcp.describe(spec)} · {len(tools)} tool{'s' * (len(tools) != 1)}", style="dim")
        grid = Table.grid(padding=(0, 2))
        grid.add_column(style="accent", no_wrap=True)
        grid.add_column(style="dim", no_wrap=True, overflow="ellipsis")
        for tool in tools:
            grid.add_row(str(tool["name"]), (str(tool.get("description") or "").strip().splitlines() or [""])[0])
        self.renderer.info(Group(head, grid) if tools else head)

    def diff(self, arg: str = "") -> None:
        """What the files changed since the last message (/diff all: since the first one this session still has a
        checkpoint for): which files, by how much, and the diff itself; the first line says which range it is. It
        reads the checkpoints /undo goes back to and changes nothing."""
        self._wait_snapshot()
        if self.snaps.disabled:
            self.say(self.snaps.disabled.replace("undo is off", "there are no file checkpoints"), "warn")
            return
        entries = self.snaps.entries()
        if not entries:
            self.say("Nothing to compare with yet: the files are recorded when you send a message.", "dim")
            return
        every = arg == "all" or arg.startswith("all ")
        path = arg[3:].strip() if every else arg
        base = entries[0] if every else entries[-1]
        try:
            with self.snap_lock:
                files, text = file_changes(self.snaps, base["commit"], path)
        except SnapshotError as exc:
            self.say(f"Could not compare the files: {exc}", "err")
            return
        which = "your first message" if every and len(entries) > 1 else "your last message"
        since = f"since {which}, “{tui.fit(label_text(base), 50)}”"
        if not every and len(entries) > 1:
            since += " (/diff all: the whole session)"
        if not files:
            self.say(f"No file changes {since}" + (f" in {path}." if path else "."), "dim")
            return
        self.renderer.info(Deferred(lambda: diff_view(files, text, since, self.c.width - 4)))

    def replies(self) -> list[str]:
        """What the model said, a reply each, oldest first."""
        out = []
        for e in export.timeline(self.dir):
            said = e.get("text") if e["kind"] == "assistant" else e.get("summary") if e["kind"] == "finish" else ""
            if said and str(said).strip():
                out.append(str(said))
        return out

    def copy(self, arg: str = "") -> None:
        """/copy: the model's last reply; /copy N: the Nth from the end; /copy code: a code block of the last reply
        (asked which, when it has several)."""
        replies = self.replies()
        what, _, rest = arg.partition(" ")
        code = what == "code"
        nth = rest if code else what
        if nth and not nth.isdigit():
            self.say("Use /copy, /copy N (the Nth reply from the end) or /copy code.", "err")
            return
        n = int(nth or 1)
        if not replies:
            self.say("No reply to copy yet.", "dim")
            return
        if not 1 <= n <= len(replies):
            self.say(f"There {'is' if len(replies) == 1 else 'are'} {len(replies)} "
                     f"repl{'y' if len(replies) == 1 else 'ies'} to copy from.", "dim")
            return
        text, which = replies[-n], "last reply" if n == 1 else f"reply {n} from the end"
        if code:
            blocks = code_blocks(text)
            if not blocks:
                self.say(f"No code block in the model's {which}.", "dim")
                return
            pick = 0
            if len(blocks) > 1:
                rows = [(tui.fit((b.strip().splitlines() or [""])[0], 70),
                         f"{lang or 'text'} · {b.count(chr(10)) + 1} lines") for lang, b in blocks]
                pick = self.select("Copy which code block?", rows, subtitle=f"From the model's {which}")
                if pick is None:
                    return
            text, which = blocks[pick][1], f"code block from the {which}"
        tui.copy_to_clipboard(text, self.prompt.app.output if self.prompt else self.pt_output)
        self.say(f"Copied the model's {which} ({len(text):,} characters).", "ok")

    def forget_inputs(self) -> None:
        self.images.clear()
        self.image_paths.clear()
        self.pastes.clear()

    def start_over(self) -> None:
        """Another session on the screen (/new, /resume, /fork): the last one's conversation goes; this one's welcome
        and, when it has one, its conversation. Inline (no full screen) the terminal keeps what it printed, so a
        rule sets the new one apart."""
        r = self.renderer
        r.close_line()
        r.end_group()
        r.in_turn = r.in_reply = False
        r.last_output = None
        self.context_estimate = None
        if self.logc is not None:
            self.logc.clear()
            r.printed, r.last_kind = False, None
            self.c.print()
        else:
            self.c.print()
            self.c.print(Text("─" * max(self.c.width - 1, 10), style="rule"))
        self.print_banner(self.c)
        r.printed, r.last_kind = True, "banner"
        if self.resumed and self.agent.items:
            self.replay()

    def fork(self) -> None:
        """/fork (/branch): this conversation, up to now, copied into a new session that goes on from here; this
        one stays as it is, to come back to with /resume. The files are not copied: both work on the folder."""
        self._wait_snapshot()
        if not self.agent.items:
            self.say("Nothing to fork yet: send a message first.", "dim")
            return
        before = self.dir.name
        d = session.fork(self.dir, items=list(self.agent.items), messages=self.messages())
        self.open(d)
        self.forget_inputs()
        self.start_over()
        self.say(f"Forked into {d.name}; the conversation goes on here. {before} is kept as it was: "
                 f"/resume or freehand --resume {before}.", "dim")

    def resume(self) -> None:
        """This folder's sessions to switch to; ctrl+a every folder's. ctrl+r renames the one marked, ctrl+d moves
        it to the trash (asked first)."""
        everywhere = False
        while True:
            found = [s for s in (session.all_sessions() if everywhere else session.for_cwd(self.cwd))
                     if s["path"] != self.dir]
            if not found and not everywhere and not [s for s in session.all_sessions() if s["path"] != self.dir]:
                self.say("No earlier sessions.", "dim")
                return
            keys = ("ctrl+a this folder" if everywhere else "ctrl+a every folder") + " · ctrl+r rename · ctrl+d delete"
            pick = self.select("Resume a session" + (" · every folder" if everywhere else ""),
                               session_rows(found, folders=everywhere),
                               subtitle="" if found else "None in this folder: ctrl+a shows every folder's.",
                               actions={"c-a": "all", "c-r": "rename", "c-d": "delete"}, keys=keys)
            if pick is None:
                return
            if isinstance(pick, tuple):
                what, at = pick
                if what == "all":
                    everywhere = not everywhere
                elif at is not None and what == "rename":
                    title = self.ask("Rename the session", default=str(found[at].get("title") or ""))
                    if title:
                        session.set_title(found[at]["path"], title)
                elif at is not None and what == "delete":
                    title = tui.fit(str(found[at].get("title") or found[at]["path"].name), 50)
                    trash = short_path(auth.home() / "trash")
                    sure = self.select(f"Delete “{title}”?", [("No, keep it", ""), (
                        "Yes, delete it", f"moved to {trash}, from where it can come back")], filterable=False)
                    if sure == 1:
                        try:
                            session.trash(found[at]["path"])
                        except (OSError, RuntimeError) as exc:
                            self.say(f"Not deleted: {exc}", "err")
                continue
            chosen = found[pick]
            self.open(chosen["path"])
            self.forget_inputs()
            where = Path(str(chosen.get("cwd") or self.cwd))
            moved = where != self.cwd and where.is_dir()
            if moved:                                        # its folder: commands and @ files are there
                self.cwd = where
                if self.prompt is not None:
                    self.prompt.files = inputs.FileIndex(where)
                    history = self.prompt.buffer.history
                    if isinstance(history, inputs.ProjectHistory):
                        history.cwd = str(where)
            self.start_over()
            if moved:
                self.say(f"This session works in {short_path(where)}: commands and @ files are from there now.",
                         "dim")
            return

    def models(self) -> list[str]:
        """The models to pick from. A gateway's list can take seconds: the screen says it is being fetched (and
        what is typed meanwhile does not end up in the picker's filter); it is fetched once per API."""
        key = (self.agent.cfg.get("provider"), self.agent.cfg.get("api_base"))
        if self.model_cache.get(key):
            return self.model_cache[key]
        if models_key(self.agent.cfg) in _models_seen:           # fetched at the start, in the background
            self.model_cache[key] = models_now(self.agent.cfg)
            return list(self.model_cache[key])
        try:
            done, got = self.wait("Listing the models", lambda: list_models(self.agent.cfg))
        except Exception as exc:  # noqa: BLE001
            self.say(str(exc) if isinstance(exc, LookupError) else f"Could not list models: {exc}", "err")
            return []
        if not done:
            return []
        self.model_cache[key] = list(got)
        return list(got)


def label_text(entry: dict[str, Any]) -> str:
    """A checkpoint's label (the start of the message it was taken for), with … where it was cut: labels written
    before they were cut that way stopped at 80 characters, mid-word."""
    label = str(entry.get("label") or "")
    return label + "…" if len(label) >= 80 and not label.endswith("…") else label


def urlparse_host(api_base: Any) -> str:
    from urllib.parse import urlparse
    return urlparse(str(api_base or "")).netloc or "the server"


# A gateway's model list takes seconds to fetch, and a picker that waits for it feels broken: what was fetched is
# kept for the process (per service, not per key value) and shown at once, and fetched again behind it when old.
MODELS_FRESH_S = 600
WARM = True                                          # off in tests: a fetch nobody asked for would reach fake servers
_models_seen: dict[tuple[str, ...], tuple[float, list[str]]] = {}
_models_warming: set[tuple[str, ...]] = set()
_models_lock = threading.Lock()


def models_key(cfg: dict[str, Any]) -> tuple[str, ...]:
    gw = cfg.get("gateway")
    if gw:
        return ("gateway", str(gw.get("api_base") or ""), str(gw.get("api_key_env") or ""),
                json.dumps(gw, sort_keys=True))
    return (str(cfg.get("provider") or "openai-responses"), str(cfg.get("api_base") or ""),
            str(cfg.get("api_key_env") or ""), str(cfg.get("auth") or "auto"))


def list_models(cfg: dict[str, Any]) -> list[str]:
    """The models a session with this config can switch to, fetched now (and kept for models_now). Raises
    LookupError (with what to do) without a key."""
    got = _fetch_models(cfg)
    with _models_lock:
        _models_seen[models_key(cfg)] = (time.time(), list(got))
    return got


def models_now(cfg: dict[str, Any]) -> list[str]:
    """The list at once when it was fetched before (fetched again in the background when old), else fetched now."""
    hit = _models_seen.get(models_key(cfg))
    if hit is None:
        return list_models(cfg)
    warm_models(cfg)
    return list(hit[1])


def warm_models(cfg: dict[str, Any]) -> None:
    """Fetch the list in the background unless it is fresh or on its way, so a picker opens without waiting."""
    key = models_key(cfg)
    with _models_lock:
        hit = _models_seen.get(key)
        if not WARM or key in _models_warming or (hit and time.time() - hit[0] < MODELS_FRESH_S):
            return
        _models_warming.add(key)

    def fetch() -> None:
        try:
            list_models(cfg)
        except Exception:  # noqa: BLE001  (no key, no network: the picker says so when it is opened)
            pass
        finally:
            with _models_lock:
                _models_warming.discard(key)
    threading.Thread(target=fetch, name="freehand-models", daemon=True).start()


def _fetch_models(cfg: dict[str, Any]) -> list[str]:
    provider = str(cfg.get("provider") or "openai-responses")
    gw = cfg.get("gateway")
    if gw:                                           # every model the gateway serves, whichever API it takes
        return [m["slug"] for m in auth.list_models(providers.api_key(str(gw.get("api_key_env") or "")),
                                                    str(gw["api_base"]))]
    official = str(cfg.get("api_base") or "").rstrip("/") == providers.get(providers.RESPONSES).api_base
    if provider == "openai-responses" and official and plan_signs(cfg):
        token = auth.Store().access_token()
        try:
            session.refresh_models(token, cfg["api_base"])     # keeps context windows current
        except Exception:  # noqa: BLE001
            pass
        return [m["slug"] for m in auth.list_models(token, cfg["api_base"])]
    key = None if cfg.get("auth") == "none" else providers.api_key(str(cfg.get("api_key_env") or ""))
    if provider == "anthropic":
        if not key:
            raise LookupError("No Anthropic API key: `freehand login anthropic` saves one "
                              f"(or set ${cfg.get('api_key_env')}).")
        return [m["slug"] for m in session.refresh_models(key, cfg["api_base"], provider)]
    can_list = key or provider == "openai-chat" or cfg.get("auth") == "none"
    return [m["slug"] for m in auth.list_models(key, cfg["api_base"])] if can_list else []


def discard(d: Path) -> None:
    """Remove a session that was never used, with its call trace."""
    import shutil

    from freehand.runtime import calltrace
    shutil.rmtree(d, ignore_errors=True)
    shutil.rmtree(calltrace.trace_dir(d), ignore_errors=True)


def file_changes(snaps: Snapshots, commit: str, path: str = "") -> tuple[list[tuple[str, str, str, str]], str]:
    """The files that differ between the checkpoint *commit* and now, as (status, path, lines added, lines removed;
    "-" for a binary file), and the unified diff. *path* narrows both to a file or a folder."""
    found = snaps.diff(commit, max_chars=10_000_000, path=path)
    count = lambda f, key: "-" if f["binary"] else str(f[key])
    return [(f["status"], f["path"], count(f, "added"), count(f, "deleted")) for f in found["files"]], found["patch"]


def diff_view(files: list[tuple[str, str, str, str]], text: str, since: str, width: int) -> Any:
    """The answer to /diff: a line of totals, a row per file, then the diff with added and removed lines shaded."""
    count = lambda xs: sum(int(x) for x in xs if x.isdigit())                # noqa: E731
    head = Text(f"{len(files)} file{'s' * (len(files) != 1)} changed {since} · ", style="dim")
    head.append(f"+{count(f[2] for f in files)}", style="ok")
    head.append(" ")
    head.append(f"−{count(f[3] for f in files)}", style="err")
    grid = Table.grid(padding=(0, 2))
    grid.add_column(no_wrap=True)
    grid.add_column(no_wrap=True, overflow="ellipsis", max_width=max(width - 22, 20))
    grid.add_column(justify="right", style="ok", no_wrap=True)
    grid.add_column(justify="right", style="err", no_wrap=True)
    marks = {"A": ("A", "ok"), "D": ("D", "err")}
    for status, name, added, removed in files:
        mark, colour = marks.get(status, (status, "warn"))
        binary = not added.isdigit()
        grid.add_row(Text(mark, style=colour), name, "binary" if binary else f"+{added}" if added != "0" else "",
                     "" if binary or removed == "0" else f"−{removed}")
    body = Text()
    shown = 0
    lines = text.splitlines()
    for line in lines:
        if line.startswith("diff --git "):
            body.append("\n" + line.split(" b/", 1)[-1] + "\n", style="diff.file")
            continue
        if line.startswith(("index ", "--- ", "+++ ", "new file mode", "deleted file mode", "old mode", "new mode",
                            "similarity index")):
            continue
        shown += 1
        if shown > DIFF_LINES:
            left = sum(1 for rest in lines if rest[:1] in "+- @") - DIFF_LINES
            body.append(f"… about {max(left, 1)} more lines · /diff PATH shows one file or folder\n", style="dim")
            break
        cut = tui.fit(line.expandtabs(4), max(width, 20))
        if line.startswith("@@"):
            body.append(cut + "\n", style="diff.hunk")
        elif line.startswith(("+", "-")):
            kind = "diff.add" if line[0] == "+" else "diff.del"
            row = Text(cut[0], style=kind + ".sign")
            row.append(cut[1:], style=kind)
            row.pad_right(max(width - row.cell_len, 0))          # the shading runs to the edge, as one block
            row.stylize(kind, len(cut))
            body.append_text(row)
            body.append("\n")
        else:
            body.append(cut + "\n", style="dim" if line.startswith("\\") or line.startswith("Binary") else "")
    body.right_crop(1)                                           # the last line's break, not its shading
    return Group(head, grid, body)


def code_blocks(text: str) -> list[tuple[str, str]]:
    """The fenced code blocks of a reply, as (language, code)."""
    return [(m.group(2).strip(), m.group(3).rstrip("\n"))
            for m in re.finditer(r"^ {0,3}(```|~~~)[ \t]*([^\n`]*)\n(.*?)^ {0,3}\1[ \t]*$", text, re.M | re.S)]


def session_rows(found: list[dict[str, Any]], folders: bool = False) -> list[tuple[str, str]]:
    rows = []
    for s in found:
        m = s.get("meta") or {}
        cost = ""
        if m.get("cost_known", True) and float(m.get("cost_usd") or 0) >= 0.01:
            cost = f" · {'≈' if m.get('auth') == 'chatgpt' else ''}${float(m.get('cost_usd') or 0):.2f}"
        calls = f"{s['turns']} call{'s' * (s['turns'] != 1)}"
        title = s["title"] or "(no title)"
        if folders:                                  # the folder first, and a title short enough to leave it room
            where = short_path(Path(str(s.get("cwd") or "?")))
            where = where if len(where) <= 40 else "…" + where[-39:]          # its end tells folders apart
            rows.append((tui.fit(title, 44), f"{where} · {tui.ago(s['updated'])} · {calls}{cost}"))
        else:
            rows.append((title, f"{tui.ago(s['updated'])} · {calls}{cost}"))
    return rows


class JsonEvents:
    """`freehand -p --json`: one JSON object per line on stdout for what the agent does."""

    STREAM = {"response.output_text.delta": "text", "response.reasoning_summary_text.delta": "reasoning"}

    def __init__(self, out: Any) -> None:
        self.out = out

    def emit(self, obj: dict[str, Any]) -> None:
        self.out.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self.out.flush()

    def __call__(self, kind: str, data: dict[str, Any]) -> None:
        if kind == "stream":
            name = self.STREAM.get(data["event"])
            if name:
                self.emit({"type": name, "delta": data["data"].get("delta", "")})
        elif kind == "model_call":
            self.emit({"type": "model_call", "turn": data.get("turn")})
        elif kind == "tool_start":
            self.emit({"type": "tool_start", "name": data["name"], "args": data["args"]})
        elif kind == "tool_end":
            self.emit({"type": "tool_end", "name": data["name"], "result": str(data["result"])})
        elif kind == "transcript_edit":
            self.emit({"type": "context_edit", **{k: v for k, v in data.items()}})
        elif kind in ("retry", "transport_fallback", "compaction_start", "compaction", "compaction_failed"):
            self.emit({"type": kind, **data})

    def close_line(self) -> None:
        pass

    def settle(self, finished: bool = True) -> None:
        pass


JSON_SCHEMA = 1          # of the events `-p --json` prints; raised when an event changes its meaning or loses a field


def run_headless(session_dir: Path, *, console: Console, json_out: Any = None, message: str | None = None,
                 overrides: dict[str, Any] | None = None) -> tuple[int, str]:
    """Run a session without the interface. A new one works on its task.md; with *message* an earlier one gets that
    as its next message (*overrides*: the model and effort for this run) and ends when the model replies."""
    agent = Agent(session_dir)
    agent.log_to_stderr = False
    workdir = Path(agent.cfg.get("workdir") or Path.cwd())
    hooks.attach(agent, session_dir, workdir)
    renderer: Any = (JsonEvents(json_out) if json_out is not None else
                     Renderer(console, workdir=workdir,
                              theme=session.load_settings().get("theme")))
    agent.observer = renderer
    if json_out is not None:
        renderer.emit({"type": "session", "schema": JSON_SCHEMA, "id": session_dir.name, "path": str(session_dir),
                       "version": __version__, "resumed": message is not None})
    try:
        if message is None:
            rc = agent.run()
            status, summary = str(agent.meta["status"]), agent.meta.get("finish_summary")
        else:
            agent.start()
            agent.cfg.update(overrides or {})
            problem = session.credentials_problem(agent.cfg)
            if problem:
                console.print(Text(problem))
                if json_out is not None:
                    renderer.emit({"type": "result", "status": "error", "summary": problem,
                                   "session": str(session_dir)})
                return 2, ""
            status, summary = agent.submit(message)       # leaves the session idle, for the next message
            rc = 1 if status in ("error", "stopped_usage_limit") else 0
    except KeyboardInterrupt:
        renderer.settle(finished=False)
        renderer.close_line()
        agent.interrupted()
        agent.finish("interrupted", "interrupted by the user")
        return 130, ""
    renderer.settle()
    renderer.close_line()
    meta = agent.meta
    if json_out is not None:
        renderer.emit({"type": "result", "status": status, "summary": summary,
                       "session": str(session_dir), "model": agent.cfg.get("model"),
                       "usage": {k: meta.get(k) for k in ("model_calls", "tool_calls", "input_tokens", "cached_tokens",
                                                          "cache_write_tokens", "output_tokens", "cost_usd")}})
        return rc, ""
    renderer.gap("done")
    # one line, which the terminal wraps if it must: rich broke it before "session", leaving a " ·" at the end
    console.print(Text(f"{status_text(agent)} · {status} · session {session_dir}", style="dim"), soft_wrap=True)
    return rc, str(summary or "")
