"""The Usage page in Settings: the total first, the days as a chart, each model's share; no model APIs."""
from __future__ import annotations

import test_web_e2e as e2e
import test_workbench as wb
from browser_ui import click, review_screenshots
from test_web_workbench import start

chrome_page = e2e.chrome_page
client = wb.client

# sessions over the last weeks and two on the first of last month, three models, one with no known price
FAKE_USAGE = """(() => {
  const now = Date.now() / 1000, day = 86400, items = [];
  const plan = [[0, 'acme-gpt-6-astra', 60], [1, 'claude-opus-5-5', 12], [3, 'acme-gpt-6-astra', 80],
                [5, 'gpt-6.1-sol', 9], [9, 'claude-opus-5-5', 40], [10, 'local-model', 0], [12, 'gpt-6.1-sol', 3]];
  for (const [ago, model, cost] of plan) items.push({ id: `s${items.length}`, updated: now - ago * day, cost,
    cost_known: cost > 0, model, input: cost * 400000, output: cost * 2500 });
  // the first moment of last month: inside "the same days last month" whatever today is
  const d = new Date(), last = new Date(d.getFullYear(), d.getMonth() - 1, 1) / 1000 + 1;
  items.push({ id: 'old1', updated: last, cost: 50, cost_known: true, model: 'acme-gpt-6-astra',
               input: 1, output: 1 },
             { id: 'old2', updated: last, cost: 30, cost_known: true, model: 'claude-opus-5-5', input: 1, output: 1 });
  const real = window.fetch;
  window.fetch = (path, options) => String(path).startsWith('/api/workbench/usage')
    ? Promise.resolve(new Response(JSON.stringify({ items, note: 'Local session estimates.' })))
    : real(path, options);
})()"""


def test_usage_page_leads_with_the_total_and_shows_each_models_share(client, chrome_page):
    sid = wb.create(client)
    start(chrome_page, client, sid)
    chrome_page.set_viewport(1280, 1150)
    chrome_page.eval(FAKE_USAGE)
    chrome_page.eval("void openSettings('usage')")
    chrome_page.wait_for("Boolean(document.querySelector('dialog.settings .usage-model'))")
    # the last 7 days first, then this month and this year
    assert chrome_page.eval("[...document.querySelectorAll('.usage-head .seg button')].map(b => b.textContent)") \
        == ["7 days", "This month", "This year"]
    assert chrome_page.eval("document.querySelector('.usage-head .seg button.on').textContent") == "7 days"
    assert chrome_page.eval("document.querySelector('.usage-total .change').textContent").endswith("the 7 days before")
    # each model's share is an arc of one ring, and its row in the legend says the same
    rows = chrome_page.eval("[...document.querySelectorAll('.usage-model')].map(r => "
                            "[r.querySelector('.share').textContent, r.querySelector('.amount').textContent])")
    assert rows == [["87%", "$140.00"], ["7%", "$12.00"], ["6%", "$9.00"]]
    ring = "getComputedStyle(document.querySelector('.usage-ring .paint')).backgroundImage"
    assert chrome_page.eval(ring).startswith("conic-gradient(") and "color-mix" not in chrome_page.eval(ring)
    assert chrome_page.eval("document.querySelector('.usage-ring .middle b').textContent") == "$161.00"
    chrome_page.eval("document.querySelectorAll('.usage-model')[1].dispatchEvent(new MouseEvent('mouseenter'))")
    assert chrome_page.eval("document.querySelector('.usage-ring .middle').textContent").startswith("7%")
    assert chrome_page.eval("document.querySelectorAll('.usage-model')[1].classList.contains('on')")
    # this month against the same days of the last one
    click(chrome_page, "dialog.settings .usage-head .seg button:nth-child(2)")
    chrome_page.wait_for("document.querySelector('.usage-total .label').textContent === 'Spent this month'")
    assert chrome_page.eval("document.querySelector('.usage-total .change').textContent").endswith("last month")
    review_screenshots(chrome_page, "usage-month")
    click(chrome_page, "dialog.settings .usage-head .seg button:nth-child(3)")
    chrome_page.wait_for("document.querySelectorAll('.usage-chart .hits > div').length === 12")
    # a bar a month, January to December, as tall as what was spent then, each painted as the README's benchmark
    # bars are; no amount is shown until the pointer asks
    paints = chrome_page.eval("[...document.querySelectorAll('.usage-chart .bar')]"
                              ".map(b => getComputedStyle(b).backgroundImage)")
    assert len(set(paints)) == 1 and paints[0].count("radial-gradient(") == 2
    assert chrome_page.eval("getComputedStyle(document.querySelector('.usage-tip')).opacity") == "0"
    # the pointer on this month reads it: what was spent then, and by then all the year's spending
    x, y = chrome_page.eval("(() => {const r = document.querySelectorAll('.usage-chart .hits > div')"
                            "[new Date().getMonth()].getBoundingClientRect();"
                            " return [r.x + r.width / 2, r.bottom - 4]})()")
    chrome_page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    chrome_page.wait_for("document.querySelector('.usage-chart').classList.contains('reading')")
    year = chrome_page.eval("document.querySelector('.usage-total b').textContent")
    assert chrome_page.eval("document.querySelector('.usage-tip').textContent").endswith(f"{year} to date")
    review_screenshots(chrome_page, "usage-year")
    chrome_page.set_viewport(390, 760)
    assert chrome_page.eval("$('dialog').scrollWidth <= $('dialog').clientWidth")
    review_screenshots(chrome_page, "usage-narrow")
    assert not chrome_page.exceptions
