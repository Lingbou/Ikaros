"""@file completion, image paths in messages, and !command."""
from __future__ import annotations

import re

import subprocess

from prompt_toolkit.document import Document

from fakes import FakeResponses, say
from freehand import inputs, session
from repl_driver import Driver, wait_until

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def completions(completer, text):
    return [c.text for c in completer.get_completions(Document(text), None)]


def test_file_index_in_a_repository_lists_tracked_and_untracked_but_not_ignored(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("out/\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("")
    (tmp_path / "src" / "domain.py").write_text("")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "main.bin").write_text("")
    idx = inputs.FileIndex(tmp_path)
    assert "src/main.py" in idx.list() and "out/main.bin" not in idx.list()
    assert idx.matches("main")[0] == "src/main.py"            # basename prefix beats the substring in domain.py
    assert idx.matches("srcmn")[0] == "src/main.py"            # letters in order; the shorter path first
    c = inputs.InputCompleter(["/model", "/new"], idx)
    assert completions(c, "/mo") == ["/model"]
    assert completions(c, "look at @mai")[0] == "@src/main.py"
    assert completions(c, "plain words") == []


def test_file_index_outside_git_skips_hidden_and_dependency_dirs(tmp_path):
    (tmp_path / "node_modules" / "x").mkdir(parents=True)
    (tmp_path / "node_modules" / "x" / "index.js").write_text("")
    (tmp_path / ".cache").mkdir()
    (tmp_path / ".cache" / "c.txt").write_text("")
    (tmp_path / "notes.md").write_text("")
    assert inputs.FileIndex(tmp_path).list() == ["notes.md"]


def test_images_named_in_a_message_are_found_however_they_are_written(tmp_path):
    (tmp_path / "Screen Shot.png").write_bytes(PNG)
    (tmp_path / "pics").mkdir()
    (tmp_path / "pics" / "a.jpg").write_bytes(b"\xff\xd8\xff" + b"\x00" * 16)
    (tmp_path / "fake.png").write_text("<html>not an image</html>")
    text = (f"compare {tmp_path}/Screen\\ Shot.png with 'pics/a.jpg', and \"{tmp_path}/Screen Shot.png\" again; "
            "also fake.png and missing.png.")
    images, problems = inputs.find_images(text, tmp_path)
    assert [p.name for p, _ in images] == ["Screen Shot.png", "a.jpg"]
    assert images[0][1]["image_url"].startswith("data:image/png;base64,")
    assert len(problems) == 1 and "fake.png was not attached (not a valid image)" in problems[0]


def test_a_macos_screenshot_name_with_its_narrow_no_break_space_is_found(tmp_path):
    # macOS writes "…11.27.37\u202fAM.png"; a terminal escapes a dragged file's plain spaces but not that one
    (tmp_path / "Screenshot 2026-11-03 at 11.27.37\u202fAM.png").write_bytes(PNG)
    (tmp_path / "Screenshot 2026-11-03 at 11.27.50\u202fAM.png").write_bytes(PNG)
    text = (f"{tmp_path}/Screenshot\\ 2026-11-03\\ at\\ 11.27.37\u202fAM.png "
            f"{tmp_path}/Screenshot\\ 2026-11-03\\ at\\ 11.27.50\\ AM.png \n对齐一下")    # the second typed by hand
    images, problems = inputs.find_images(text, tmp_path)
    assert [p.name[-9:] for p, _ in images] == ["37\u202fAM.png", "50\u202fAM.png"] and problems == []
    assert inputs.image_path(f"{tmp_path}/Screenshot\\ 2026-11-03\\ at\\ 11.27.37\u202fAM.png", tmp_path) is not None


def test_bang_shares_output_and_double_bang_does_not(tmp_path):
    srv = FakeResponses([[say("Seen.")]])
    try:
        session.save_setting("api_base", srv.url)
        drv = Driver(session.create(tmp_path, interactive=True), tmp_path)
        drv.send("!echo visible-output\r")
        wait_until(lambda: "The model will see this output" in drv.out, what="the shared command")
        drv.send("!!echo private-output\r")
        wait_until(lambda: "private-output" in drv.out, what="the private command")
        drv.turn("what did my command print?")
        drv.quit()
    finally:
        srv.close()
    texts = [c.get("text", "") for i in srv.requests[0]["input"] if i.get("role") == "user" for c in i["content"]]
    assert any("$ echo visible-output\nvisible-output\n[exit 0]" in t for t in texts)
    assert not any("private-output" in t for t in texts)


def test_an_image_path_in_a_message_is_attached(tmp_path):
    (tmp_path / "shot.png").write_bytes(PNG)
    srv = FakeResponses([[say("A screenshot.")]])
    try:
        session.save_setting("api_base", srv.url)
        drv = Driver(session.create(tmp_path, interactive=True), tmp_path)
        drv.turn("what is in shot.png?")
        drv.quit()
    finally:
        srv.close()
    parts = srv.requests[0]["input"][-1]["content"]
    assert parts[0]["text"].endswith("what is in shot.png?") and parts[1]["type"] == "input_image"
    assert "shot.png·40bytes" in re.sub(r"\s", "", drv.out)              # long paths wrap; under 1 KB in bytes
