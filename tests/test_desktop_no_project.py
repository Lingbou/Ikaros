"""The native shell remembers No project without pretending it is a directory."""
from pathlib import Path
import shutil
import subprocess

import pytest


def test_desktop_folder_bridge():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    result = subprocess.run([node, str(Path(__file__).with_name("desktop_no_project.js"))],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "ok\n"
