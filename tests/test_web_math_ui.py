"""Native math and source highlighting in Chromium, including streaming, themes, copy and narrow viewports."""
from __future__ import annotations

import json

from browser_ui import click, review_screenshots
import test_web_timeline as timeline

page = timeline.page

SHOWCASE = r"""## Code and LaTeX
```python
# A small, typed example
def normalize(values: list[float]) -> list[float]:
    total = sum(values)
    return [value / total for value in values]
```
```latex
\section{Related Work}\label{sec:related}
Since SWE-agent's interface and its class of models are not new,
we compare prior work~\citep{smith2026}. % Keep source editable
The cost is $\frac{a}{b}$ and the gain is 50\%.
```
## Mathematical notation
Inline $x_i^2 + \alpha$ stays in the sentence; $\mathcal{L}$ is a script letter.
$$\sum_{i=1}^{n} x_i = \frac{n(n+1)}{2},\qquad \int_0^1 x^2\,dx = \frac13$$
$$A = \begin{pmatrix}a & b \\ c & d\end{pmatrix},\qquad
f(x) = \begin{cases}x^2 & \text{if } x \ge 0 \\ -x & \text{otherwise}\end{cases}$$
$$\begin{aligned}(a+b)^2 &= a^2 + 2ab + b^2 \\ \sqrt{x^2+y^2} &= r\end{aligned}$$
"""


def show(page, source):
    page.eval(f"log.replaceChildren(sayNode({json.dumps(source)})); log.scrollTop=0")


def test_native_math_layout_highlighting_and_no_remote_dependencies(page):
    page.set_viewport(1200, 1100)
    show(page, SHOWCASE)
    page.wait_for("log.querySelectorAll('math').length === 5")
    assert page.eval("!log.querySelector('.m-src') && !log.querySelector('code math')")
    assert page.eval("[...log.querySelectorAll('math')].every(m => "
                     "m.namespaceURI === 'http://www.w3.org/1998/Math/MathML')")
    assert page.eval("log.querySelectorAll('.code .t-k').length") >= 5
    assert page.eval("log.querySelectorAll('.code .t-a').length") >= 2
    assert page.eval("log.querySelector('.code:nth-of-type(2) code').textContent.includes(\"agent's\")")
    layout = page.eval("""(() => {
      const frac = log.querySelector('mfrac'), matrix = log.querySelector('mtable');
      const num = frac.children[0].getBoundingClientRect(), den = frac.children[1].getBoundingClientRect();
      const rows = [...matrix.children].map(r => r.firstElementChild.firstElementChild.getBoundingClientRect());
      const cells = [...matrix.children[0].children].map(c => c.firstElementChild.getBoundingClientRect());
      const brace = matrix.previousElementSibling.getBoundingClientRect();
      return [num.bottom <= den.top, rows[0].bottom < rows[1].top, cells[0].right < cells[1].left,
        brace.height >= matrix.getBoundingClientRect().height * .8,
        log.querySelector('munderover').getBoundingClientRect().height > 30];
    })()""")
    assert all(layout), layout
    assert page.eval("""(() => {
      const table = [...log.querySelectorAll('mtable')].at(-1);
      const equals = [...table.children].map(r => r.children[1].querySelector('mo').getBoundingClientRect().left);
      return Math.abs(equals[0] - equals[1]) < 1;
    })()""")
    assert page.eval("!log.querySelector('.math [style]')")
    assert page.eval("performance.getEntriesByType('resource').every(r => new URL(r.name).origin === location.origin)")
    review_screenshots(page, "math-and-syntax-desktop")


def test_streamed_code_recolours_without_losing_wrap_focus_or_copy(page):
    source = 'const answer = "<safe>"; // comment'
    show(page, "```text\n" + source + "\n```")
    page.eval("Object.defineProperty(navigator, 'clipboard', {configurable:true, "
              "value:{writeText: async t => {window.copiedText=t}}})")
    click(page, '[data-wrap]')
    page.eval("log.querySelector('[data-wrap]').focus()")
    page.eval(f"renderMarkdown(log.firstChild, {json.dumps('```javascript' + chr(10) + source + chr(10) + '```')})")
    assert page.eval("log.querySelector('.t-k').textContent") == "const"
    assert page.eval("log.querySelector('.code').classList.contains('wrap')")
    assert page.eval("document.activeElement.hasAttribute('data-wrap')")
    click(page, '[data-copy]')
    page.wait_for("window.copiedText !== undefined")
    assert page.eval("copiedText") == source
    # An incomplete streamed expression stays readable and becomes MathML once complete.
    page.eval(r"renderMarkdown(log.firstChild, '$$\\frac{x}{')")
    assert not page.eval("Boolean(log.querySelector('math'))")
    page.eval(r"renderMarkdown(log.firstChild, '$$\\frac{x}{y}$$')")
    assert page.eval("Boolean(log.querySelector('mfrac'))")
    page.eval(r"renderMarkdown(log.firstChild, '$$\\unsupported{x}$$')")
    assert page.eval("log.querySelector('.m-src').textContent") == r"\unsupported{x}"


def test_math_and_code_themes_and_horizontal_overflow_stay_local(page):
    long_math = "$$" + " + ".join(r"\frac{x_i^2}{1+x_i}" for _ in range(25)) + "$$"
    show(page, SHOWCASE + "\n\n" + long_math)
    colours = []
    for theme in ("light", "dark", "system"):
        page.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "dark"}]})
        page.eval(f"applyTheme({json.dumps(theme)})")
        colours.append(page.eval("getComputedStyle(log.querySelector('.t-k')).color"))
        for width, height in ((1440, 900), (390, 740), (320, 620)):
            page.set_viewport(width, height)
            assert page.eval("document.documentElement.scrollWidth <= innerWidth")
            assert page.eval("""(() => {
              const formula = [...log.querySelectorAll('.math.display')].at(-1);
              const before = formula.scrollLeft;
              formula.scrollLeft += 80;
              return formula.scrollWidth > formula.clientWidth && formula.scrollLeft > before;
            })()""")
            page.eval("[...log.querySelectorAll('.math.display')].at(-1).scrollLeft = 0")
    assert colours[0] != colours[1] and colours[1] == colours[2]
    page.set_viewport(390, 850)
    page.eval("log.querySelector('h2:nth-of-type(2)').scrollIntoView({block:'start'})")
    review_screenshots(page, "math-and-syntax-mobile")


def test_math_in_document_preview_is_not_translated_as_ui_chrome(page):
    page.eval(r"$('dock').innerHTML = '<div class=\"say\">' + markdown('$\\text{Settings}$') + '</div>'")
    page.eval("freehandLanguage('zh')")
    page.wait_for("$('dock').querySelector('mtext')?.textContent === 'Settings'")
    assert page.eval("$('dock').querySelector('annotation').textContent") == r"\text{Settings}"


def test_inline_limits_and_formula_source_copy(page):
    source = r"Inline $\sum\limits_{i=1}^n x_i$ and $\displaystyle\sum_{i=1}^n x_i$."
    latex = r"\section{Related Work}" + "\n" + r"$\frac{x}{y}$ % source"
    message = source + "\n\n```latex\n" + latex + "\n```"
    show(page, message)
    assert page.eval("""[...log.querySelectorAll('munderover')].every(m => {
      const [base, sub, sup] = [...m.children].map(c => c.getBoundingClientRect());
      return sub.top >= base.bottom - 1 && sup.bottom <= base.top + 1;
    })""")
    assert page.eval("log.querySelectorAll('munderover').length") == 2
    page.eval("Object.defineProperty(navigator, 'clipboard', {configurable:true, "
              "value:{writeText: async t => {window.copiedText=t}}})")
    click(page, '[data-copy]')
    page.wait_for("window.copiedText !== undefined")
    assert page.eval("copiedText") == latex
    click(page, '.copy-all')
    assert page.eval("copiedText") == message
