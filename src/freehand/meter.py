"""The context bar in the footer, and the slam it plays when the model shrinks its own context.

At rest the bar sits in the footer, filled with the accent. When the model edits its context the bar moves up
to a stage between the activity line and the input, sliding to the left edge with its length unchanged (TRAVEL
frames). There "The model is editing its own context" shimmers behind a breathing diamond for a while (WAIT), the
slam plays, the result line holds (HOLD) and the bar slides back down; the result line then stays in the scrollback
exactly as it was on the stage.

The slam follows a 30 fps keyframe plan (drawn at 60 fps, positions interpolated): the edge pulls back a little
(frames 16-30), slams back to the new level with a light trail (30-44), and on impact (44) the number turns white,
sparks fly above and below and the stage shakes by a column, before a damped wobble settles it. Glow and scaling,
which a terminal cannot draw, become brighter cells and round font-dot sparks; backgrounds stay untouched so the effect
works on any terminal colours.
"""
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass

FPS, ARM, GO, HIT, END = 30, 16, 30, 44, 90           # keyframes, in frames of a 30 fps clock
TRAVEL = 10                                           # frames to move between the footer and the stage, each way
WAIT, HOLD = 60, 45                                   # frames on the stage before the slam starts and after it ends
TOTAL = 2 * TRAVEL + WAIT + END + HOLD
BREATH, SWEEP = 2.6, 3.0                              # seconds: one pulse of the working dot; the shortest light sweep
PULSE = 1.2                                           # seconds: one breath of the diamond while the edit is under way
REFRESH = 60                                          # redraws a second while a slam plays
STAGE_ROWS = 4                                        # sparks, the label, the bar, sparks
WHITE = "#ffffff"


def blend(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    x, y = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(u + (v - u) * t):02x}" for u, v in zip(x, y))


def _oklch(c: str) -> tuple[float, float, float]:
    r, g, b = [(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for v in
               (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))]
    l, m, s = [(x ** (1 / 3)) for x in (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b,
                                        0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b,
                                        0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)]
    L, a, bb = (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s, 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
                0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)
    return L, math.hypot(a, bb), math.atan2(bb, a)


def _hex(L: float, C: float, h: float) -> str | None:
    a, b = C * math.cos(h), C * math.sin(h)
    l, m, s = [x ** 3 for x in (L + 0.3963377774 * a + 0.2158037573 * b, L - 0.1055613458 * a - 0.0638541728 * b,
                                L - 0.0894841775 * a - 1.2914855480 * b)]
    rgb = (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
           -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)
    if any(v < -1e-4 or v > 1 + 1e-4 for v in rgb):
        return None
    return "#" + "".join(f"{round(255 * (12.92 * v if v <= 0.0031308 else 1.055 * max(v, 0) ** (1 / 2.4) - 0.055)):02x}"
                         for v in (min(max(v, 0.0), 1.0) for v in rgb))


def tint(grey: str, colour: str, t: float, lift: float = 0.0) -> str:
    """From *grey* (its lightness only) to *colour* along that colour's own hue, so every step in between is the same
    colour, only greyer, never drifting toward yellow or blue the way a plain RGB blend does. *lift* moves the far end's
    lightness; chroma is trimmed where the terminal's sRGB cannot show it."""
    t = max(0.0, min(1.0, t))
    l0, (l1, c1, h) = _oklch(grey)[0], _oklch(colour)
    L, C = l0 + (l1 + lift - l0) * t, c1 * t
    while C > 0 and _hex(L, C, h) is None:
        C -= 0.005
    return _hex(L, max(C, 0.0), h) or blend(grey, colour, t)


def shimmer(n: int, secs: float, p: dict[str, str], dark: bool) -> list[str]:
    """Colours for n letters with a band of light sweeping slowly along them: grey letters lit toward white on a dark
    terminal, toward the text colour on a light one. No hue at all, so nothing in between can look muddy."""
    peak = WHITE if dark else p["text"]
    period = max(SWEEP, (n + 8) / 9)                  # about nine letters a second, at least SWEEP seconds a pass
    centre = ((secs % period) / period) * (n + 8) - 4
    out = []
    for i in range(n):
        lit = max(0.0, 1 - abs(i - centre) / 5) ** 1.2
        out.append(blend(p["dim"], peak, 0.9 * lit))
    return out


def is_dark(p: dict[str, str]) -> bool:
    return _oklch(p["text"])[0] > 0.6


def hot(p: dict[str, str]) -> str:
    """What a flash of light heads for: white on a dark terminal; on a light one white would vanish, so the text."""
    return WHITE if is_dark(p) else p["text"]


def ease(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


KINDS = ("line", "wide", "block")                     # a thin line; a longer thin line; a solid bar in 1/8 cells
PARTS = " ▏▎▍▌▋▊▉█"


def bar_width(columns: int, kind: str = "line") -> int:
    """How many cells the footer's bar gets in a footer this wide (0: no room for a bar)."""
    if columns < 72:
        return 0
    if kind == "wide":
        return 16 if columns < 90 else 24 if columns < 100 else 40 if columns < 140 else 48
    return 12 if columns < 90 else 16 if columns < 100 else 24 if columns < 140 else 32


@dataclass
class Cell:
    ch: str
    fg: str | None = None
    bg: str | None = None
    bold: bool = False

    def style(self) -> str:
        return " ".join(s for s in (f"fg:{self.fg}" if self.fg else "", f"bg:{self.bg}" if self.bg else "",
                                    "bold" if self.bold else "") if s)


class Slam:
    """One context edit, from the share of the window in use before it to the share after (0..1). `note` follows
    the label once it lands, e.g. "48.2K → ≈9.6K tokens (-80%)"; `by_model` is False when the user edited it."""

    def __init__(self, before: float, after: float, note: str = "", start: float | None = None,
                 by_model: bool = True) -> None:
        self.a, self.b, self.note = max(0.0, min(1.0, before)) * 100, max(0.0, min(1.0, after)) * 100, note
        self.doing, self.done_label = (("The model is editing its own context", "The model edited its own context")
                                       if by_model else ("Loading your edited context", "You edited the context"))
        self.t0 = time.monotonic() if start is None else start
        rnd = random.Random(44)
        self.sparks = []                                  # (columns per frame, rows per frame, life, delay)
        for _ in range(24):
            ang, v = math.radians(rnd.random() * 360), 0.5 + rnd.random() * 1.2
            self.sparks.append((math.cos(ang) * v * 1.3, math.sin(ang) * v * 0.22, 14 + rnd.random() * 16, rnd.random() * 3))
        self.top_speed = max(abs(self.edge(f) - self.edge(f - 1)) for f in range(GO, HIT + 1)) or 1.0

    def clock(self, now: float | None = None) -> float:
        """Frames since the bar started moving up: travel, wait, slam, hold and travel back."""
        return ((time.monotonic() if now is None else now) - self.t0) * FPS

    def done(self, now: float | None = None) -> bool:
        return self.clock(now) >= TOTAL

    def line(self, p: dict[str, str]) -> list[Cell]:
        """The result line, cell for cell as the scrollback prints it once the stage closes."""
        cells = [Cell(" "), Cell("◆", p["text"]), Cell(" ")] + [Cell(ch, p["text"], bold=True) for ch in self.done_label]
        if self.note:
            cells += [Cell(ch, p["dim"]) for ch in " · "] + [Cell(ch, p["text"]) for ch in self.note]
        return cells

    def edge(self, f: float) -> float:
        """Where the bar ends at slam frame f (travel excluded), in percent."""
        if f < ARM:
            return self.a
        pull = min(2.5, (100 - self.a) / 2)
        if f < GO:
            return self.a + pull * (1 - (1 - (f - ARM) / (GO - ARM)) ** 3)
        if f < HIT:
            return self.a + pull + (self.b - self.a - pull) * ((f - GO) / (HIT - GO)) ** 4
        t = f - HIT
        return max(0.0, self.b + 2.6 * math.exp(-t / 5) * math.sin(t * 0.8))


def ramp(stops: list[str], t: float) -> str:
    """The colour at t (0..1) along *stops*, which are spread evenly."""
    t = max(0.0, min(1.0, t)) * (len(stops) - 1)
    i = min(int(t), len(stops) - 2)
    return blend(stops[i], stops[i + 1], t - i)


def spectrum(p: dict[str, str]) -> list[str]:
    """The logo's spectrum in this palette, from the ribbon's left tip to its right one (drawn in brand.mark only)."""
    return [p[f"s{i}"] for i in range(1, 9)]


def gradient(p: dict[str, str], k: int, n: int) -> str:
    """The fill of cell k of an n-cell bar: the accent, the same in every cell. The logo's spectrum is kept for the
    mark in the welcome; a bar that is on screen all day stays one calm colour."""
    return p["accent"].lower()                            # as blend() writes colours, which is what cells hold


def bar(pct: float, n: int, p: dict[str, str], heat: float = 0.0, head: float = 0.0, trail: float = 0.0,
        glint: float = 0.0, afterglow: float = 0.0, freed: float = 0.0, kind: str = "line") -> list[Cell]:
    """n cells filled to pct percent with the gradient, plus the slam's light: heat whitens the fill toward its end,
    head the end itself, trail lights cells behind a moving edge, glint the cells around it at impact.
    A line ends on a whole cell; a block bar ends to an eighth of a cell, its edge cell split between the fill
    (foreground of a partial block) and the track (background)."""
    if kind == "block":
        return _block(pct, n, p, heat, head, trail, glint, afterglow, freed)
    ke = pct / 100 * n
    ek, fr = min(n - 1, int(ke)), ke - int(ke)
    last = max(ek if fr >= 0.5 or ke >= n else ek - 1, 0 if pct >= 0.5 else -1)   # any use at all shows one cell
    cells: list[Cell] = []
    for k in range(n):
        if k <= last:                                     # the bar always ends on a whole cell
            toward = min(1.0, (k + 0.5) / max(ke, 1))
            c = blend(gradient(p, k, n), WHITE, heat * (0.2 + 0.65 * toward * toward))
            if k == last and head > 0.02:
                c = blend(c, WHITE, head)
            cells.append(Cell("━", c))
            continue
        c, d = p["rule"], k + 0.5 - ke
        if trail > 0.5 and d < trail:
            c = blend(c, blend(gradient(p, k, n), WHITE, 0.55 + heat * 0.4), (1 - d / trail) ** 1.1)
        elif afterglow > 0 and k < freed:
            c = blend(c, gradient(p, k, n), 0.4 * afterglow * max(0.0, 1 - d / max(2.0, (freed - ke) * 0.7)))
        cells.append(Cell("━", c))
    if glint > 0.05:
        for k, cell in enumerate(cells):
            g = glint * max(0.0, 1 - abs(k + 0.5 - ke) / 4)
            if g > 0.05 and cell.fg:
                cell.fg = blend(cell.fg, WHITE, g)
    return cells


def _block(pct: float, n: int, p: dict[str, str], heat: float, head: float, trail: float, glint: float,
           afterglow: float, freed: float) -> list[Cell]:
    ke = max(pct / 100 * n, 1 / 8 if pct > 0.25 else 0.0)  # any use at all shows a sliver
    edge = max(0, min(n - 1, math.ceil(ke) - 1))
    cells: list[Cell] = []
    for k in range(n):
        toward = min(1.0, (k + 0.5) / max(ke, 1))
        fill = blend(gradient(p, k, n), WHITE, heat * (0.2 + 0.65 * toward * toward))
        if k == edge and head > 0.02:
            fill = blend(fill, WHITE, head)
        g = glint * max(0.0, 1 - abs(k + 0.5 - ke) / 4)
        if g > 0.05:
            fill = blend(fill, WHITE, g)
        track, d = p["rule"], k + 0.5 - ke
        if trail > 0.5 and 0 < d < trail:
            track = blend(track, blend(gradient(p, k, n), WHITE, 0.55 + heat * 0.4), (1 - d / trail) ** 1.1)
        elif afterglow > 0 and k < freed and d > 0:
            track = blend(track, gradient(p, k, n), 0.4 * afterglow * max(0.0, 1 - d / max(2.0, (freed - ke) * 0.7)))
        eighths = round(min(1.0, max(0.0, ke - k)) * 8)
        cells.append(Cell("█", fill) if eighths >= 8 else Cell("█", track) if eighths <= 0
                     else Cell(PARTS[eighths], fill, track))
    return cells


def footer(level: float, n: int, p: dict[str, str], kind: str = "line") -> list[Cell]:
    """The footer's bar at rest, then a space and the percentage."""
    return bar(level * 100, n, p, kind=kind) + [Cell(" ")] + [Cell(ch, p["dim"]) for ch in f"{round(level * 100):>3}%"]


def stage(slam: Slam, width: int, p: dict[str, str], origin: tuple[int, int], now: float | None = None,
          kind: str = "line") -> list[list[Cell]]:
    """The rows between the activity line and the input while a slam plays: sparks, the label, the bar, sparks.
    `origin` is (column, cells) of the bar in the footer, where it travels from and back to."""
    g = slam.clock(now)
    f = g - TRAVEL - WAIT                                 # the slam's own frame; negative while it waits
    rows = [[Cell(" ") for _ in range(width)] for _ in range(STAGE_ROWS)]
    tx, tn = 10, origin[1]                                # slides to the left edge; its length never changes
    pct, heat, head, trail, glint, afterglow, hit = slam.a, 0.0, 0.0, 0.0, 0.0, 0.0, False
    if g < TRAVEL:                                        # rising from the footer
        u = ease(g / TRAVEL)
        x, n = round(origin[0] + (tx - origin[0]) * u), max(4, round(origin[1] + (tn - origin[1]) * u))
    elif f < END + HOLD:                                  # waiting, slamming, then holding the result
        x, n, hit, ht = tx, tn, f >= HIT, f - HIT
        pct = slam.edge(f)
        span = max(slam.a / max(slam.b, 0.1) - 1, 0.01)
        fade = max(0.0, 1 - ht / (END - HIT - 6)) if hit else 1.0
        heat = fade * (math.exp(-ht / 14) if hit else 0.12 * min(1.0, max(0.0, (f - ARM) / (GO - ARM))) if f < GO
                       else max(0.12, (slam.a / max(pct, slam.b, 0.1) - 1) / span))
        speed = 0 if hit else abs(slam.edge(f) - slam.edge(f - 1)) / slam.top_speed
        head = fade * (math.exp(-ht / 5) if hit else 0.3 * min(1.0, max(0.0, (f - ARM) / (GO - ARM)))
                       + 0.7 * min(1.0, speed * 1.5))
        trail = min(n * 0.5, speed * n * 0.6)
        glint = math.exp(-ht / 2.2) if hit and ht < 9 else 0.0
        afterglow = 1.0 if (not hit and f >= GO) else 0.0
    else:                                                 # going back down
        u = ease((g - TRAVEL - WAIT - END - HOLD) / TRAVEL)
        pct = slam.b
        x, n = round(tx + (origin[0] - tx) * u), max(4, round(tn + (origin[1] - tn) * u))
    x = max(0, min(x, width - n - 6))

    if f >= HIT:                                          # the result line, the diamond flashing white as it lands
        label = slam.line(p)
        label[1] = Cell("◆", blend(p["text"], hot(p), math.exp(-(f - HIT) / 4)), bold=f - HIT < 12)
    else:                                                 # under way: a breathing diamond, the words shimmering
        secs = g / FPS
        pulse = 0.5 - 0.5 * math.cos(2 * math.pi * secs / PULSE)
        mark = Cell("◇◈◆"[min(2, int(pulse * 3))], blend(p["dim"], hot(p), 0.2 + 0.8 * pulse), bold=pulse > 0.66)
        label = [Cell(" "), mark, Cell(" ")] + [Cell(ch, c) for ch, c in
                                                zip(slam.doing, shimmer(len(slam.doing), secs, p, is_dark(p)))]
    for i, cell in enumerate(label[:width]):
        rows[1][i] = cell
    if x >= 8:                                            # the label sits where it sits in the footer
        for i, ch in enumerate("context"):
            rows[2][x - 8 + i] = Cell(ch, p["dim"])
    for i, cell in enumerate(bar(pct, n, p, heat, head, trail, glint, afterglow, slam.a / 100 * n, kind)):
        rows[2][x + i] = cell
    number = f"{round(pct):>3}%"
    ns = [Cell(ch, blend(p["dim"], hot(p), heat), bold=heat > 0.3) for ch in number]
    for i, cell in enumerate(ns):
        if x + n + 1 + i < width:
            rows[2][x + n + 1 + i] = cell

    if hit:                                               # sparks: round font dots with a short fading tail
        ht, tip = f - HIT, x + slam.b / 100 * n
        lit_at: dict[tuple[int, int], tuple[float, str]] = {}
        for vx, vy, life, delay in slam.sparks:
            lt = ht - delay
            if lt < 0.5 or lt > life:
                continue
            for back, dim in ((0.0, 1.0), (1.0, 0.5), (2.0, 0.22)):
                u = lt - back
                if u < 0:
                    continue
                k = (1 - 0.86 ** u) / 0.14
                sx, sy = tip + vx * k, 2.5 + vy * k + 0.006 * u * u
                cx, cy = int(sx), math.floor(sy)
                if not (0 <= cy < STAGE_ROWS and 0 <= cx < width):
                    continue
                lit = (1 - lt / life) * dim
                glyph = "˙" if sy - cy < 0.36 else "·" if sy - cy < 0.64 else "."
                if lit > lit_at.get((cx, cy), (0.0, ""))[0]:
                    lit_at[(cx, cy)] = (lit, glyph)
        text_end = len(label) + 1
        for (cx, cy), (lit, glyph) in lit_at.items():
            if rows[cy][cx].ch == " " and not (cy == 1 and cx < text_end):     # never between the label's words
                rows[cy][cx] = Cell(glyph, blend(blend(p["rule"], p["accent"], 0.4), blend(p["accent"], hot(p), lit),
                                                 0.3 + 0.7 * lit), bold=lit > 0.7)
        if ht < 8:                                        # the impact shakes the stage by a column
            shake = max(-1, min(1, round((random.Random(int(f)).random() - 0.5) * 3.2 * math.exp(-ht / 3.5))))
            for r, row in enumerate(rows):
                rows[r] = [Cell(" ")] + row[:-1] if shake > 0 else row[1:] + [Cell(" ")] if shake < 0 else row
    return rows
