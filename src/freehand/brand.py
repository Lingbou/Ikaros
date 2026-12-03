"""The logo in a terminal: the script f drawn as one thin stroke, the name beside it and the slogan under the name.

The mark is the centre line of the logo's ribbon (logo/script-f-sunset) plotted into braille cells, so it stays a
light, hand-drawn line at any font size. The spectrum runs along the stroke as it does in the logo: from the left tip
up over the loop, down the stem, round the lower loop and out to the right tip.
"""
from __future__ import annotations

from rich.style import Style
from rich.text import Text

from freehand import meter

MARK = ["   ⢰⠋⢳",
        "   ⢸ ⡼",
        "   ⣼⠞⠁",
        "⣠⠴⠚⣇⣠⠤⠖⠒⠂",
        " ⡴⢋⡇",
        " ⢧⡼"]
# how far along the stroke each cell is: 0 the left tip, z the right one
ALONG = ["   eca",
         "   g 7",
         "   i55",
         "123wwxyzz",
         " tvv",
         " ro"]
WIDTH = max(len(row) for row in MARK)
NAME = "Freehand"
SLOGAN = "Give the model a freehand!"
_SCALE = "0123456789abcdefghijklmnopqrstuvwxyz"


def mark(p: dict[str, str]) -> list[Text]:
    """The f, a row of the terminal per entry, each padded to WIDTH."""
    stops = meter.spectrum(p)
    rows = []
    for cells, along in zip(MARK, ALONG):
        row = Text()
        for ch, at in zip(cells, along):
            row.append(ch, Style(color=meter.ramp(stops, _SCALE.index(at) / (len(_SCALE) - 1))) if ch != " " else None)
        row.append(" " * (WIDTH - len(cells)))
        rows.append(row)
    return rows


def slogan(p: dict[str, str]) -> Text:
    """The slogan, slanted as the logo sets it and in grey: the mark beside it is the one place the spectrum is."""
    return Text(SLOGAN, style=Style(color=p["dim"], italic=True))


def banner(p: dict[str, str], version: str, lines: list[Text], drawn: bool = True) -> list[Text]:
    """The welcome, a Text per row: the mark with the name, the slogan and *lines* (what this session is) beside it.
    Without *drawn* (a terminal that cannot show braille) the same text stands alone."""
    head = Text()
    head.append(NAME, style="bold")
    head.append(f"  v{version}", style="dim")
    beside = [Text(), head, slogan(p), Text(), *lines]
    if not drawn:
        return [Text("  ") + row for row in beside[1:]]
    drawing = mark(p) + [Text(" " * WIDTH)] * max(0, len(beside) - len(MARK))
    rows = []
    for i, row in enumerate(drawing):
        text = beside[i] if i < len(beside) else Text()
        rows.append((Text("  ") + row + Text("   ") + text) if text.plain else Text("  ") + row)
    return rows
