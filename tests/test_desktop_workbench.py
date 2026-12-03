"""Desktop recovery and packaging contracts; no update server or user credentials."""
from pathlib import Path
import json
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_desktop_source_ui_and_cli_selection():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not installed")
    result = subprocess.run([node, str(Path(__file__).with_name("desktop_development.js"))], capture_output=True,
                            text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "ok\n"


def test_desktop_write_ahead_recovery():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not installed")
    result = subprocess.run([node, str(Path(__file__).with_name("desktop_recovery.js"))], capture_output=True,
      text=True)
    assert result.returncode == 0, result.stderr


def test_packaging_includes_cli_and_signed_release_configuration():
    data = json.loads((ROOT / "desktop" / "package.json").read_text())
    assert data["build"]["extraResources"][0]["to"] == "freehand"
    # released under Microsoft's name: installed copies update in place only while this stays the same
    assert data["build"]["appId"] == "com.microsoft.freehand"
    assert data["build"]["mac"]["notarize"] and data["build"]["mac"]["hardenedRuntime"]
    assert data["build"]["mac"].get("identity") != "-"
    assert data["dependencies"]["electron-updater"]
    assert "bundle:cli" in data["scripts"]["dist"]
    source = (ROOT / "desktop" / "main.js").read_text()
    assert source.index('"freehand", "freehand"') < source.index('const dirs =')
    updates = (ROOT / "desktop" / "updates.js").read_text()
    assert "updates.js" in data["build"]["files"]
    assert 'autoUpdater.autoDownload = false' in updates
    assert 'autoUpdater.autoInstallOnAppQuit = false' in updates
    assert 'event.sender === win?.webContents' in source
    assert 'if (DEVELOPMENT) return' in source
    assert 'extraMetadata.freehandDevelopment=true' in (ROOT / "desktop/scripts/dev-app.js").read_text()


def test_the_window_appears_with_its_first_frame_not_as_an_empty_window_before_it():
    main = (ROOT / "desktop/main.js").read_text()
    assert "show: false" in main and 'win.once("ready-to-show", reveal)' in main
    assert 'once("did-fail-load", reveal)' in main               # a page that failed still gets its window
    assert "nativeTheme?.shouldUseDarkColors" in main            # and its colour until then is the system's
