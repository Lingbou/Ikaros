"""Deterministic browser storage failures and retries; no service or model credentials."""
from pathlib import Path
import shutil
import subprocess

import pytest

from freehand import server


@pytest.mark.parametrize("case", [
    "unicode", "keepalive_only_when_leaving", "no_op", "serialized_events", "leaving_supersedes",
    "retry_latest", "timeout",
])
def test_storage_recovery(case):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    result = subprocess.run(
        [node, str(Path(__file__).with_name("web_storage.js")), case,
         str(Path(server.__file__).parent / "web" / "state.js")],
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "ok\n", "the storage operation did not settle"
