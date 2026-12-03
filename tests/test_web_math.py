"""The page's math: TeX the model writes between dollars or brackets is set as math by md.js itself (no library),
what it cannot set stays as its source, and dollars that are prices or shell variables stay as they are written."""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
import shutil
import subprocess
from pathlib import Path

import pytest

from freehand import server

MD = Path(server.__file__).parent / "web" / "md.js"
ICONS = MD.with_name("file-icons.js")     # loaded before md.js, as the page does


def markdown(source: str) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    js = (f"const fs=require('fs'), vm=require('vm'); const ctx={{}}; "
          f"vm.runInNewContext(fs.readFileSync({str(ICONS)!r}, 'utf8') + ';\\n' "
          f"+ fs.readFileSync({str(MD)!r}, 'utf8'), ctx); "
          f"process.stdout.write(ctx.markdown({json.dumps(source)}));")
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=10)
    assert out.returncode == 0, out.stderr
    return out.stdout


@pytest.mark.parametrize("source, wanted", [
    ("$x^2$", '<msup><mi>x</mi><mn>2</mn></msup>'),
    (r"\(\alpha\)", '<mi>α</mi>'),
    (r"$$\frac{a}{b}$$", '<mfrac><mrow><mi>a</mi></mrow><mrow><mi>b</mi></mrow></mfrac>'),
    (r"\[\sqrt{2}\]", '<msqrt><mrow><mn>2</mn></mrow></msqrt>'),
    ("$$\na = b\n\\\\\nc\n$$", '<mtable'),
    ("a $x_i^2$ b", '<msubsup><mi>x</mi><mi>i</mi><mn>2</mn></msubsup>'),
    (r"$\mathbb{R}^n$", '<msup><mrow><mi mathvariant="normal">ℝ</mi></mrow><mi>n</mi></msup>'),
    (r"$\sqrt[3]{x}$", '<mroot><mrow><mi>x</mi></mrow><mrow><mn>3</mn></mrow></mroot>'),
    (r"$$\sum_{i=1}^{n} x_i$$", '<munderover>'),
    (r"$\sum_{i=1}^{n} x_i$", '<msubsup>'),
    (r"$\sum\limits_{i=1}^n x_i$", '<munderover><mo movablelimits="false"'),
    (r"$\displaystyle\sum_{i=1}^n x_i$", '<munderover>'),
    (r"$$\textstyle\sum_{i=1}^n x_i$$", '<msubsup>'),
    (r"$$\sum\nolimits_{i=1}^{n} x_i$$", '<msubsup>'),
    (r"$$\int_0^1 x\,dx$$", '<msubsup>'),
    (r"$$\int\limits_0^1 x\,dx$$", '<munderover>'),
    (r"$\binom{n}{k}$", '<mfrac linethickness="0">'),
    (r"$\overline{AB}$", '<mover'),
    (r"$\underline{AB}$", '<munder'),
    (r"$\vec{x} + \hat{y}$", '<mo stretchy="true">→</mo>'),
    (r"$$\lim_{x\to 0}\frac{\sin x}{x}=1$$", '<munder>'),
    (r"$\overset{!}{=} \underset{n}{x}$", '<munder><mrow><mi>x</mi></mrow>'),
    (r"$\mathbf{x} \mathrm{d}x$", 'class="m-mathbf"'),
    (r"$\mathcal{L}$", '<mi mathvariant="normal">ℒ</mi>'),
    (r"$\mathfrak{g}$", '<mi mathvariant="normal">𝔤</mi>'),
    (r"$$\sum_{\substack{i=1\\j>0}}^n x$$", '<mtable'),
    (r"$\underbrace{x+y}_{n}$", '<munder><munder'),
    (r"$x \in \mathbb{R}$", '<mo>∈</mo>'),
    (r"$x'' + y'$", '<msup><mi>x</mi><mo>′′</mo></msup>'),
    (r"$\frac12$", '<mfrac><mn>1</mn><mn>2</mn></mfrac>'),
    (r"$x^12$", '<msup><mi>x</mi><mn>1</mn></msup><mn>2</mn>'),
    (r"$\text{<script>}$", '<mtext>&lt;script&gt;</mtext>'),
    (r"$\text{if } x > 0$", '<mtext>if </mtext>'),
    (r"$\text{50\% and \$5}$", '<mtext>50% and $5</mtext>'),
    (r"$\left\{\frac{a}{b}\right.$", '<mo stretchy="true" fence="true">{</mo>'),
    ("Inline \\(x +\ny\\) and \\[z^2\\] end", '<span class="math display"'),
])
def test_math_is_native_mathml_without_a_library(source, wanted):
    out = markdown(source)
    assert wanted in out
    assert "m-src" not in out
    for part in re.findall(r"<math\b.*?</math>", out, re.S):
        root = ET.fromstring(part)
        assert root.tag == "{http://www.w3.org/1998/Math/MathML}math"
        assert root.find(".//{*}annotation").attrib == {"encoding": "application/x-tex"}
        assert all(node.tag.startswith("{http://www.w3.org/1998/Math/MathML}") for node in root.iter())


@pytest.mark.parametrize("env", ["matrix", "pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix",
                                 "cases", "aligned", "align*", "split", "array"])
def test_environments_have_real_rows_cells_and_alignment(env):
    spec = "{lr}" if env == "array" else ""
    source = rf"\begin{{{env}}}{spec}a & b \\ c & d\end{{{env}}}"
    out = markdown("$$" + source + "$$")
    assert "m-src" not in out
    root = ET.fromstring(re.search(r"<math\b.*?</math>", out, re.S)[0])
    rows = root.findall(".//{*}mtr")
    assert len(rows) == 2
    assert all(len(row.findall("{*}mtd")) == 2 for row in rows)
    assert root.find(".//{*}annotation").text == source
    alignment = root.find(".//{*}mtable").get("columnalign")
    if env in ("aligned", "align*", "split"):
        assert alignment == "right left"
    elif env == "cases":
        assert alignment == "left left"
    elif env == "array":
        assert alignment == "left right"


@pytest.mark.parametrize("source", [
    r"\unknownmacro{x}", r"\frac{a}", r"x_{", r"x^", r"x_a_b", r"\left(x",
    r"\begin{matrix}a&b\end{cases}", r"\begin{matrix}x", r"\begin{document}x\end{document}",
    r"\href{javascript:alert(1)}{x}", r"\htmlClass{evil}{x}", r"\input{/etc/passwd}",
    r"\newcommand{\x}{boom}\x", r"\constructor{x}", "{" * 100 + "x" + "}" * 100,
    r"\sqrt" * 100 + "x", "x" * 12001, r"\begin{matrix}" + "&" * 100 + r"\end{matrix}",
])
def test_unsupported_malformed_and_oversized_tex_remains_escaped_source(source):
    out = markdown("$$" + source + "$$")
    assert 'class="math display m-src"' in out
    assert "<math" not in out
    assert "<script" not in out


def test_latex_code_is_highlighted_not_rendered_and_source_survives():
    source = r"\section{Related Work}" + "\n" + r"$\frac{x}{y}$ % source"
    out = markdown("```latex\n" + source + "\n```")
    assert "<math" not in out
    assert '<span class="t-k">\\section</span>' in out
    assert '<span class="t-c">% source</span>' in out
    out = markdown(r"$\text{\<img src=x onerror=alert(1)>}$")
    assert "<img" not in out
    assert "&lt;img" in out


def test_delimiters_do_not_cross_code_or_eat_markdown_and_comments_end_at_newline():
    out = markdown("before\n" + r"\(x +" + "\n" + r"y\)" + "\nafter")
    assert "before<br>" in out and "<br>after" in out
    assert "<br>" not in re.search(r"<math\b.*?</math>", out, re.S)[0]
    assert "<mo>+</mo>" in out
    out = markdown("$$x % hidden\n+ y$$")
    assert "<mi>y</mi>" in out
    assert '<br>' not in out
    out = markdown("https://example.test/a\nnext")
    assert 'href="https://example.test/a"' in out and '</a><br>next' in out


@pytest.mark.parametrize("source", [
    "costs $5 or $10",
    "echo $HOME and $PATH",
    "price: $5, tax $1.20.",
    "$3.50$ each",
    "`$x$` in code",
    "run `echo $$` for the pid",
    r"\$x\$ and \$5",
    r"\$$x^2$$",
    "an unfinished $x^2",
    "```latex\n$\\frac{x}{y}$\n```",

])
def test_dollars_that_are_not_math_stay_as_written(source):
    html = markdown(source)
    assert "math" not in html
    assert "$" in html


def test_math_style_is_scoped_to_its_group():
    out = markdown(r"$\sum_i^n + {\displaystyle\sum_i^n} + \sum_i^n$")
    assert out.count("<msubsup>") == 2
    assert out.count("<munderover>") == 1
