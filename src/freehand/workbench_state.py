"""Human-side UI state, independent of the HTTP port. Never part of a model's context."""
from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterator

from freehand.runtime import auth

KEYS = {"folded", "next", "theme", "sidebar", "drawer", "codeWrap", "wide", "noside"}
LIMIT = 48_000_000


@contextlib.contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    root = auth.home()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = root / "workbench.sqlite3"
    db = sqlite3.connect(path, timeout=10)
    path.chmod(0o600)
    db.execute("CREATE TABLE IF NOT EXISTS ui (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS revisions (key TEXT, client TEXT, seq INTEGER, PRIMARY KEY (key, client))")
    try:
        with db:
            yield db
    finally:
        db.close()


def read() -> dict[str, str]:
    with connect() as db:
        return dict(db.execute("SELECT key, value FROM ui"))


def patch(changes: dict[str, Any], client: str = "", seq: int = 0) -> dict[str, bool]:
    if not isinstance(changes, dict) or len(changes) > 100:
        raise ValueError("Invalid UI state patch.")
    if not isinstance(client, str) or len(client) > 80 or type(seq) is not int or seq < 0:
        raise ValueError("Invalid draft revision.")
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")

        def newer(key: str) -> bool:
            if not client:
                return True
            old = db.execute("SELECT seq FROM revisions WHERE key = ? AND client = ?", (key, client)).fetchone()
            if old and old[0] >= seq:
                return False
            db.execute("INSERT OR REPLACE INTO revisions VALUES (?, ?, ?)", (key, client, seq))
            return True
        for key, value in changes.items():
            if not isinstance(key, str) or len(key) > 200 or not (key.startswith("freehand.") or key in KEYS):
                raise ValueError("Unknown UI state key.")
            if isinstance(value, dict):
                # Patch individual drafts, not the whole dictionary: two tabs can save different sessions safely.
                old = db.execute("SELECT value FROM ui WHERE key = ?", (key,)).fetchone()
                try:
                    merged = json.loads(old[0]) if old else {}
                    if not isinstance(merged, dict):
                        merged = {}
                except ValueError:
                    merged = {}
                for name, item in value.items():
                    if not newer(key + "\x1f" + name):
                        continue
                    if item is None:
                        merged.pop(name, None)
                    else:
                        merged[name] = item
                value = json.dumps(merged, ensure_ascii=False)
            elif not newer(key):
                continue
            if value is None:
                db.execute("DELETE FROM ui WHERE key = ?", (key,))
            elif isinstance(value, str) and len(value.encode()) <= LIMIT:
                db.execute("INSERT OR REPLACE INTO ui VALUES (?, ?)", (key, value))
            else:
                raise ValueError("UI state is too large or invalid.")
        size = db.execute("SELECT COALESCE(SUM(length(CAST(value AS BLOB))), 0) FROM ui").fetchone()[0]
        if size > 96_000_000:
            raise ValueError("Saved drafts exceed 96 MB. Remove some attachments before saving more.")
    return {"ok": True}


def size() -> int:
    path: Path = auth.home() / "workbench.sqlite3"
    return path.stat().st_size if path.exists() else 0
