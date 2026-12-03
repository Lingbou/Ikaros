"""Optional document thumbnails use native APIs only through a trusted desktop bridge."""
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.parametrize("platform", ["darwin", "linux", "win32"])
def test_desktop_attachment_thumbnails(platform):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not installed")
    result = subprocess.run([node, str(Path(__file__).with_name("desktop_attachments.js")), platform],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "ok\n"
