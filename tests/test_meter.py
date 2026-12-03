"""The context bar in the footer and the slam it plays when the model shrinks its context."""
from __future__ import annotations

import pytest
from prompt_toolkit.output import DummyOutput

from freehand import meter, session, style, ui

P = style.PALETTES["dark"]


def test_slam_pulls_back_then_slams_to_the_new_level_and_settles():
    s = meter.Slam(0.78, 0.16, start=0.0)
    at = lambda f: s.edge(f)                                           # noqa: E731
    assert at(0) == 78 and at(meter.GO) > 78                           # the pull-back
    assert abs(at(meter.HIT) - 16) < 0.01 and abs(at(meter.END) - 16) < 0.3
    total = 2 * meter.TRAVEL + meter.WAIT + meter.END + meter.HOLD
    assert not s.done(now=(total - 1) / meter.FPS) and s.done(now=total / meter.FPS)


def test_the_bar_at_rest_and_on_the_stage():
    rest = meter.footer(0.25, 20, P)
    assert [c.ch for c in rest].count("━") == 20 and "".join(c.ch for c in rest[-4:]) == " 25%"
    fills = [c.fg for c in meter.footer(0.27, 20, P)[:20]]
    assert fills[:5] == [meter.gradient(P, k, 20) for k in range(5)]                         # the logo's gradient
    assert set(fills[5:]) == {P["rule"]}
    assert [c.fg for c in meter.footer(0.01, 20, P)[:1]] == [meter.gradient(P, 0, 20)]       # any use shows a cell
    s = meter.Slam(0.78, 0.16, "48.2K → ≈9.6K tokens (-80%)", start=0.0)
    at = lambda f: meter.stage(s, 80, P, (50, 12), now=f / meter.FPS)                      # noqa: E731
    text = lambda rows: ["".join(c.ch for c in r) for r in rows]                           # noqa: E731
    rising = text(at(meter.TRAVEL / 2))
    assert 10 < rising[2].index("━") < 50 and rising[2].count("━") == 12 and "editing" in rising[1]   # sliding left
    slam = meter.TRAVEL + meter.WAIT                                                        # the slam's frame 0
    waiting = at(meter.TRAVEL + meter.WAIT // 2)
    assert text(waiting)[1].startswith(" ") and text(waiting)[1][1] in "◇◈◆" and "is editing" in text(waiting)[1]
    assert len({c.fg for c in waiting[1][3:]}) > 3                                          # the words shimmer
    assert abs(sum(1 for c in waiting[2] if c.fg and c.fg != P["rule"] and c.ch == "━") - round(0.78 * 12)) <= 1  # not yet
    hit = text(at(slam + meter.HIT + 4))
    assert "edited its own context · 48.2K → ≈9.6K tokens (-80%)" in hit[1] and "context" in hit[2]
    assert any(ch in "˙·." for row in hit for ch in row)                                  # sparks around the stage
    assert not any(c.bg for c in at(slam + meter.HIT + 2)[2])                               # no badge behind the number
    assert hit[2].index("━") == 10 and hit[2].count("━") == 12 and hit[2][2:9] == "context"   # left, same length
    held = at(slam + meter.END + meter.HOLD - 1)
    assert [c.ch for c in held[1][:len(s.line(P))]] == [c.ch for c in s.line(P)]           # the line the scrollback gets
    assert text(held)[2].index("━") == 10                                                   # still up there
    assert not s.done(now=(meter.TOTAL - 1) / meter.FPS) and s.done(now=meter.TOTAL / meter.FPS)
    assert meter.bar_width(70) == 0 and meter.bar_width(110) == 24


def test_the_footer_gives_its_bar_up_while_the_stage_plays():
    from types import SimpleNamespace

    from prompt_toolkit.history import InMemoryHistory
    from prompt_toolkit.input import create_pipe_input
    from freehand import tui
    host = SimpleNamespace(busy=False, palette=P, footer_parts=lambda: ("gpt-6.1-sol · high", 0.5, ""),
                           activity=lambda: [], interrupt=lambda: None, on_paste=lambda d: d, paste_image=lambda: None,
                           expand_last=lambda: None)
    with create_pipe_input() as inp:
        area = tui.InputArea(host, commands={}, files=None, history=InMemoryHistory(), style=style.pt_style(P),
                             input=inp, output=DummyOutput())
        assert "━" in "".join(t for _, t in area._footer()) and area._stage() == []
        area.slam = meter.Slam(0.5, 0.1)
        assert "━" not in "".join(t for _, t in area._footer())
        assert "editing its own context" in "".join(t for _, t in area._stage())


def test_a_context_edit_plays_the_slam_and_the_bar_shows_the_estimate(tmp_path):
    app = ui.Interactive(session.create(tmp_path, interactive=True), tmp_path, pt_output=DummyOutput())
    app.agent.cfg["context_window"] = 10_000
    app.agent.meta["last_context_tokens"] = 7_800
    played = []
    app.prompt = type("Prompt", (), {"play_slam": lambda self, a, b, note="", by_model=True, on_done=None:
                                     played.append((a, b, note, on_done))})()
    edit = {"when": "mid-turn", "before": 60, "after": 20, "bytes_before": 200_000, "bytes_after": 40_000,
            "tokens_before": 7_800, "tokens_after_est": 1_560}
    app.observe("transcript_edit", edit)
    assert len(played) == 1 and played[0][0] == 0.78 and abs(played[0][1] - 0.156) < 1e-9
    assert played[0][2] == "7.8K → ≈1.6K tokens (-80%)"
    printed = []
    app.renderer = lambda kind, data: printed.append(kind)
    app.observe("stream", {"event": "response.output_text.delta", "data": {"delta": "next"}})
    assert printed == []                                                             # held behind the stage
    played[0][3]()                                                                   # the stage closes
    assert printed == ["transcript_edit", "stream"] and app.held is None
    head, level, tail = app.footer_parts()
    assert head.endswith(" high") and abs(level - 0.156) < 1e-9
    app.agent.meta["last_context_tokens"] = 2_000                                    # the next request's real usage
    assert app.context_level() == 0.2


def test_a_context_edit_that_adds_images_moves_the_bar_by_tokens_not_bytes(tmp_path):
    # a session that put two screenshots into its own context: 13 KB -> 1.2 MB of transcript, but ~5K -> ~8K tokens;
    # the bar used to scale by bytes and jump from 0.5% to 49% of a 1M window
    app = ui.Interactive(session.create(tmp_path, interactive=True), tmp_path, pt_output=DummyOutput())
    app.agent.cfg["context_window"] = 1_000_000
    app.agent.meta["last_context_tokens"] = 5_232
    played = []
    app.prompt = type("Prompt", (), {"play_slam": lambda self, a, b, note="", by_model=True, on_done=None:
                                     played.append((a, b, note, on_done))})()
    app.observe("transcript_edit", {"when": "mid-turn", "before": 11, "after": 11, "bytes_before": 13_317,
                                    "bytes_after": 1_248_446, "tokens_before": 5_232, "tokens_after_est": 8_280,
                                    "images_before": 0, "images_after": 2})
    assert app.context_level() == pytest.approx(0.00828)
    assert played == []                                               # too small a move to play the stage
    assert ui.edit_note({"before": 11, "after": 11, "tokens_before": 5_232, "tokens_after_est": 8_280,
                         "images_before": 0, "images_after": 2}) == "5.2K → ≈8.3K tokens (+58%) · +2 images"


def test_a_model_viewing_images_shows_a_view_line_not_the_context_edit_stage(tmp_path):
    app = ui.Interactive(session.create(tmp_path, interactive=True), tmp_path, pt_output=DummyOutput())
    app.agent.cfg["context_window"] = 100_000
    app.agent.meta["last_context_tokens"] = 5_232
    played, printed = [], []
    app.prompt = type("Prompt", (), {"play_slam": lambda self, *a, **k: played.append(a)})()
    edit = {"when": "mid-turn", "before": 11, "after": 11, "bytes_before": 13_317, "bytes_after": 1_248_446,
            "tokens_before": 5_232, "tokens_after_est": 22_000, "images_before": 0, "images_after": 2,
            "viewed": [{"kb": 420, "w": 1400, "h": 954}, {"kb": 400, "w": 1400, "h": 954}]}
    app.renderer.c.print = lambda *a, **k: printed.append("".join(str(x) for x in a))
    app.observe("transcript_edit", edit)
    assert played == []                                                # a big move, but no stage
    assert app.context_level() == pytest.approx(0.22)                  # the bar still follows
    assert any("◉ Viewed 2 images · 1400×954, 1400×954" in p and "≈+16.8K tokens" in p for p in printed)
    assert not any("edited" in p for p in printed)
