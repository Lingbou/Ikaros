"""Offline language-specific highlighting; tokens may add colour but never change copied code."""
from __future__ import annotations

import html
import json
import re

import pytest

from test_web_panels import run


def highlight(code, language):
    return run(f"highlight({json.dumps(code)}, {json.dumps(language)})", "md.js")


def token(kind, text):
    return f'<span class="t-{kind}">{html.escape(text, quote=True).replace("&#x27;", "&#39;")}</span>'


@pytest.mark.parametrize("language,source,kind,text", [
    ("python", 'def answer(x):\n  return "yes" # note', "k", "def"),
    ("py", 'print("# not a comment")', "s", '"# not a comment"'),
    ("python3", 'x = f"hello {name}"', "s", 'f"hello {name}"'),
    ("python", 'x = """first\n# second"""', "s", '"""first\n# second"""'),
    ("javascript", 'const f = `hi\n${name}`; // note', "k", "const"),
    ("js", 'console.log("hello")', "f", "log"),
    ("ts", 'interface Item { value: number }', "k", "interface"),
    ("typescript", 'const x: number = 1', "k", "number"),
    ("bash", 'if true; then echo "$HOME"; fi # done', "k", "then"),
    ("sh", 'echo $HOME', "a", "$HOME"),
    ("C++", '#include <vector>\nnamespace demo {}', "k", "namespace"),
    ("c", 'int main() { return 0xFF; }', "n", "0xFF"),
    ("c#", 'public async Task Run() {}', "k", "public"),
    ("java", 'import java.util.List;', "k", "import"),
    ("go", 'func main() { defer close(ch) }', "k", "defer"),
    ("rust", 'pub fn main() { let x = 1; }', "k", "pub"),
    ("ruby", 'def hello\n  puts "hi"\nend', "k", "end"),
    ("swift", 'guard let name = value else { return }', "k", "guard"),
    ("kotlin", 'suspend fun work() {}', "k", "suspend"),
    ("sql", 'SELECT * FROM users -- comment', "k", "SELECT"),
    ("lua", '--[[multi\nline]]\nlocal x = 1', "c", '--[[multi\nline]]'),
    ("r", 'if (TRUE) print(1)', "k", "TRUE"),
    ("php", '<?php echo $value; ?>', "a", "$value"),
    ("json", '{"name": "text", "enabled": true}', "a", '"name"'),
    ("jsonc", '{// comment\n"value": 1}', "c", '// comment'),
    ("yaml", 'name: "demo"\nenabled: true # note', "a", "name"),
    ("toml", '[project]\nname = "demo"', "a", "[project]"),
    ("ini", '[server]\nport = 80', "a", "port"),
    ("css", '.card { color: #aabbcc; }', "a", "color"),
    ("html", '<div class="card">Text</div>', "k", "<div"),
    ("xml", '<node key="value"/>', "a", "key"),
    ("dockerfile", 'FROM python:3\nRUN echo ok', "k", "FROM"),
    ("make", 'include settings.mk\nall:\n\techo $(VALUE)', "a", "$(VALUE)"),
    ("latex", r'\section{Related Work}\label{sec:related}', "k", r'\section'),
    ("tex", r'\label{sec:related}', "a", 'sec:related'),
    ("latex", r'Cost is 50\% % actual comment', "c", '% actual comment'),
    ("bibtex", '@article{key,\n title = {Title},\n year = 2026\n}', "a", "title"),
])
def test_languages_have_their_own_tokens_and_preserve_every_character(language, source, kind, text):
    out = highlight(source, language)
    assert token(kind, text) in out
    assert html.unescape(re.sub(r"</?span[^>]*>", "", out)) == source


def test_keywords_and_comment_syntax_do_not_leak_between_languages():
    assert highlight("def function const True true", "python") == (
        token("k", "def") + " function const " + token("k", "True") + " true")
    assert highlight("def function const True true", "js") == (
        "def " + token("k", "function") + " " + token("k", "const") + " " + token("t", "True")
        + " " + token("k", "true"))
    assert 'class="t-c"' not in highlight("a // b # c", "sql")
    assert 'class="t-c"' not in highlight("a // b", "python")
    assert 'class="t-c"' not in highlight('"// text"', "js")
    assert 'class="t-c"' not in highlight('"# text"', "python")
    prose = "Since SWE-agent's interface and its class of models are not new, return to prior work."
    assert highlight(prose, "latex") == html.escape(prose).replace("&#x27;", "&#39;")


@pytest.mark.parametrize("language", ["", "plain", "text", "markdown", "console", "diff", "unknown", "__proto__"])
def test_unknown_or_plain_languages_are_not_guessed(language):
    assert highlight('<script>alert("x")</script>', language) == (
        '&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;')


def test_large_blocks_are_plain_and_unfinished_strings_are_safe():
    assert 'class="t-' not in highlight("x " * 31000, "python")
    out = highlight('const x = "<img onerror=alert(1)>', "js")
    assert "<img" not in out and "&lt;img" in out
    assert html.unescape(re.sub(r"</?span[^>]*>", "", out)) == 'const x = "<img onerror=alert(1)>'
    # Long runs with no tag attributes must not force quadratic rescanning in the markup lexer.
    assert run("highlight('x'.repeat(59000), 'html').length", "md.js") == 59000


def test_file_previews_and_diffs_use_the_same_language_selection():
    assert run("['a.tex','refs.bib','a.JSON','a.cpp','a.xml','a.tsx'].map(langOf)", "md.js") == [
        "latex", "bibtex", "json", "cpp", "xml", "ts"]
    patch = "diff --git a/paper.tex b/paper.tex\n@@ -1 +1 @@\n+\\section{Related Work}"
    assert token("k", r"\section") in run(f"diffHtml({json.dumps(patch)})", "md.js")
