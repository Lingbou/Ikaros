"""Per-turn snapshots of the working directory, for /undo.

Every folder worked in has one private git repository under ~/.freehand/snapshots/, shared by all its sessions: its
work tree is the folder, and before every turn the current files are committed there; /undo compares that
checkpoint with the files now and restores what the turn changed. A session only keeps the list of its own
checkpoints (snapshots.json), so a second session in a folder adds what changed, not another copy of everything.
In a git repository the private one borrows the project's object store (objects/info/alternates): files the project
has committed are already there and are not stored again. Nothing is ever written
to the project's own repository, index or branches. Files the project's .gitignore excludes are not snapshotted (and
so not restored). Sessions from before this keep their own <session>/snapshots.git.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

TIMEOUT_S = 30
# Left out of snapshots: a file larger than this (data, media, archives: rarely what a turn edits, and copying them
# into every session cost seconds before the first model call and hundreds of megabytes per session), and what
# can be made again. A file once left out stays out for the session, so undo never mistakes it for a new file.
MAX_FILE_BYTES = 1024 * 1024
ALWAYS_LEFT_OUT = ["node_modules/", ".venv/", "venv/", "__pycache__/", "*.pyc", ".mypy_cache/", ".pytest_cache/",
                   ".ruff_cache/", ".tox/", ".DS_Store"]
# The project's own .git/config is read by rev-parse here, and core.fsmonitor there would run a command it names.
GIT = ("git", "-c", "core.fsmonitor=false", "-c", "core.quotePath=false")   # paths as they are: 说明.md, not "\350…"
IDENTITY = ["-c", "user.name=freehand", "-c", "user.email=freehand@localhost", "-c", "commit.gpgsign=false"]


class SnapshotError(Exception):
    pass


def store_for(workdir: Path) -> Path:
    """The folder's snapshot repository, shared by every session that works in it."""
    try:
        from freehand.runtime.auth import home
        root = home()
    except ImportError:                              # pragma: no cover  (the runtime copied without its package)
        root = Path.home() / ".freehand"
    key = hashlib.sha256(str(workdir.resolve()).encode("utf-8")).hexdigest()[:16]
    return root / "snapshots" / f"{workdir.resolve().name or 'root'}-{key}"


class Snapshots:
    def __init__(self, session_dir: Path, workdir: Path) -> None:
        own = session_dir / "snapshots.git"          # a session from before the shared store keeps its own
        self.git_dir = own if (own / "HEAD").exists() else store_for(workdir)
        self.index = session_dir / "snapshots.json"
        self.workdir = workdir
        self.disabled: str | None = None
        self.lock = threading.RLock()                # a diff asked for from another thread while a turn checkpoints
        self._held = 0                               # how deep this process is inside the file lock
        home = Path.home().resolve()
        if workdir.resolve() in (home, Path("/")):
            self.disabled = f"undo is off when working directly in {workdir}"

    @contextlib.contextmanager
    def _locked(self) -> Any:
        """One git at a time in the repository: across threads (the lock) and across processes (a file lock, as the
        terminal and the browser may work in the same folder at once)."""
        with self.lock:
            if self._held:
                self._held += 1
                try:
                    yield
                finally:
                    self._held -= 1
                return
            self.git_dir.mkdir(parents=True, exist_ok=True)
            with open(self.git_dir / "freehand.lock", "a+") as f:
                try:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX)
                except (ImportError, OSError):   # pragma: no cover  (no flock: the thread lock still holds)
                    pass
                self._held = 1
                try:
                    yield
                finally:
                    self._held = 0

    def _git(self, *args: str, check: bool = True) -> str:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        try:
            with self._locked():
                out = subprocess.run(
                    [*GIT, f"--git-dir={self.git_dir}", f"--work-tree={self.workdir}", *IDENTITY, *args],
                    cwd=self.workdir, capture_output=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_S,
                    env=env)
        except FileNotFoundError:
            raise SnapshotError("git is not installed") from None
        except subprocess.TimeoutExpired:
            raise SnapshotError(f"snapshot took longer than {TIMEOUT_S}s (too many files?)") from None
        if check and out.returncode != 0:
            raise SnapshotError((out.stderr or out.stdout).strip()[:500])
        return out.stdout

    def entries(self) -> list[dict[str, Any]]:
        try:
            return json.loads(self.index.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return []

    def _save(self, entries: list[dict[str, Any]]) -> None:
        self.index.write_text(json.dumps(entries, indent=1) + "\n", encoding="utf-8")

    def _commit(self, message: str) -> str:
        with self._locked():
            if not (self.git_dir / "HEAD").exists():
                self._git("init", "-q")
                (self.git_dir / "info").mkdir(exist_ok=True)
                with open(self.git_dir / "info" / "exclude", "a", encoding="utf-8") as f:
                    f.write("\n".join(ALWAYS_LEFT_OUT) + "\n")
                (self.git_dir / "workdir").write_text(str(self.workdir.resolve()) + "\n", encoding="utf-8")
                self._borrow_objects()
            self._leave_out_large()
            self._git("add", "-A")
            self._git("commit", "-q", "--allow-empty", "--no-verify", "-m", message)
            return self._git("rev-parse", "HEAD").strip()

    def _borrow_objects(self) -> None:
        """In a git repository: read the project's objects instead of storing a copy (never written to)."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        try:
            out = subprocess.run([*GIT, "rev-parse", "--git-common-dir"], cwd=self.workdir, capture_output=True,
                                 text=True, timeout=TIMEOUT_S, env=env)
        except (OSError, subprocess.SubprocessError):
            return
        common = out.stdout.strip() if out.returncode == 0 else ""
        objects = (self.workdir / common).resolve() / "objects" if common else None
        if objects and objects.is_dir() and objects.resolve() != (self.git_dir / "objects").resolve():
            (self.git_dir / "objects" / "info").mkdir(parents=True, exist_ok=True)
            (self.git_dir / "objects" / "info" / "alternates").write_text(str(objects) + "\n", encoding="utf-8")

    def _leave_out_large(self) -> None:
        """Files not in the snapshots yet that are larger than MAX_FILE_BYTES: excluded for good (see above)."""
        big = []
        for path in self._git("ls-files", "--others", "--exclude-standard", "-z").split("\0"):
            try:
                if path and (self.workdir / path).stat().st_size > MAX_FILE_BYTES:
                    big.append(path)
            except OSError:
                continue
        if big:
            with open(self.git_dir / "info" / "exclude", "a", encoding="utf-8") as f:
                f.write("".join("/" + _literal(p) + "\n" for p in big))
        self.left_out = getattr(self, "left_out", 0) + len(big)

    def checkpoint_async(self, label: str, then: Any, lock: Any = None) -> threading.Event:
        """checkpoint() in a thread of its own, so a turn's first model call does not wait for it; *then* gets the
        commit. The event is set once both are done: the agent runs no command before (Agent.tools_gate)."""
        done = threading.Event()

        def run() -> None:
            commit = None
            try:
                if lock is not None:
                    with lock:
                        commit = self.checkpoint(label)
                else:
                    commit = self.checkpoint(label)
            finally:
                try:
                    then(commit)
                finally:
                    done.set()
        threading.Thread(target=run, name="freehand-snapshot", daemon=True).start()
        return done

    def checkpoint(self, label: str) -> str | None:
        """Record the files as they are before a turn. Returns the commit, or None when undo is unavailable."""
        if self.disabled:
            return None
        try:
            commit = self._commit(f"before: {label[:200]}")
        except SnapshotError as exc:
            self.disabled = f"undo is off for this session: {exc}"
            return None
        entries = self.entries()
        entries.append({"commit": commit, "label": label[:200], "time": time.time(),
                        "owner": self.index.parent.name})
        self._save(entries)
        return commit

    def finish(self, commit: str, end: str) -> None:
        """Record the end of a turn, so undo cannot claim later edits as that turn's work."""
        with self._locked():
            entries = self.entries()
            for entry in entries:
                if entry["commit"] == commit:
                    entry.update(end=end, end_time=time.time())
            self._save(entries)

    def safe_changes(self, entries: list[dict[str, Any]]) -> list[tuple[str, str]] | None:
        if not entries or not all(e.get("end") for e in entries):
            return None  # Older snapshots have no end boundary; their original semantics are retained.
        first, last = entries[0], entries[-1]
        # Checkpoints can overlap across processes. A whole-folder snapshot cannot establish authorship then.
        root = self.index.parent.parent
        for index in root.glob("*/snapshots.json"):
            if index == self.index:
                continue
            try:
                others = json.loads(index.read_text(encoding="utf-8"))
                cfg = json.loads((index.parent / "config.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if Path(cfg.get("workdir") or "/").resolve() != self.workdir.resolve():
                continue
            for other in others:
                if other.get("owner") != index.parent.name or other.get("commit") in {e["commit"] for e in entries}:
                    continue
                if other.get("time", 0) < last["end_time"] and other.get("end_time", float("inf")) > first["time"]:
                    raise SnapshotError("Another session overlapped this turn in the same folder. Authorship is "
                                        "ambiguous; review the diff and restore individual changes in Git, or use "
                                        "separate worktrees for parallel work.")
        owned = set()
        for entry in entries:
            owned.update(p for _, p in self._pairs(self._git(
                "diff", "--name-status", "--no-renames", "-z", entry["commit"], entry["end"])))
        now = self._commit("before safe restore")
        changed = {p for _, p in self._pairs(self._git(
            "diff", "--name-status", "--no-renames", "-z", last["end"], now))}
        conflict = owned & changed
        if conflict:
            raise SnapshotError("These files changed after this session's turn: " + ", ".join(sorted(conflict)[:10])
                                + ". Nothing was restored. Review the current diff first.")
        return [(status, path) for status, path in self._pairs(self._git(
            "diff", "--name-status", "--no-renames", "-z", first["commit"], now)) if path in owned]

    def changes_since(self, commit: str) -> list[tuple[str, str]]:
        """(status, path) for every file that differs between *commit* and the files now: A added, M modified,
        D deleted since the checkpoint."""
        now = self._commit("now")
        out = self._git("diff", "--name-status", "--no-renames", "-z", commit, now)
        parts = [p for p in out.split("\0") if p]
        return [(parts[i], parts[i + 1]) for i in range(0, len(parts) - 1, 2)]

    def diff(self, commit: str, to: str | None = None, max_chars: int = 400_000, path: str = "") -> dict[str, Any]:
        """What changed between *commit* and *to* (the files now when None): each file with its status and line
        counts, and the unified diff (cut at *max_chars*). *path* narrows it to a file or a folder."""
        spec = ["--", path] if path else []
        with self._locked():
            to = to or self._commit("now")
            status = dict(reversed(pair) for pair in self._pairs(
                self._git("diff", "--name-status", "--no-renames", "-z", commit, to, *spec)))
            files = []
            for row in self._git("diff", "--numstat", "--no-renames", "-z", commit, to, *spec).split("\0"):
                added, _, rest = row.partition("\t")
                deleted, _, path = rest.partition("\t")
                if path:
                    files.append({"path": path, "status": status.get(path, "M"), "binary": added == "-",
                                  "added": int(added) if added.isdigit() else 0,
                                  "deleted": int(deleted) if deleted.isdigit() else 0})
            patch = (self._git("diff", "--no-renames", "--no-color", "--no-ext-diff", "--unified=3", commit, to, *spec)
                     if max_chars else "")
        cut = len(patch) > max_chars
        return {"commit": commit, "to": to, "files": files, "patch": patch[:max_chars], "cut": cut}

    @staticmethod
    def _pairs(out: str) -> list[tuple[str, str]]:
        parts = [p for p in out.split("\0") if p]
        return [(parts[i], parts[i + 1]) for i in range(0, len(parts) - 1, 2)]

    def undo(self, require_end: bool = False) -> tuple[dict[str, Any], list[tuple[str, str]]] | None:
        """Restore the files to the last checkpoint and drop it. Returns (checkpoint, changes undone), or None."""
        entries = self.entries()
        if not entries:
            return None
        last = entries[-1]
        with self._locked():
            safe = self.safe_changes([last])
            if require_end and safe is None:
                raise SnapshotError("This checkpoint has no recorded turn end. Its authorship cannot be established; "
                                    "inspect the diff and restore individual files in Git instead.")
            changes = self._restore(last["commit"], safe)
            self._save(entries[:-1])
        return last, changes

    def preview_restore_to(self, commit: str) -> list[dict[str, Any]]:
        """The same ownership checks as rewind, without restoring files or dropping checkpoints."""
        with self._locked():
            entries = self.entries()
            at = next((i for i, e in enumerate(entries) if e["commit"] == commit), len(entries))
            safe = self.safe_changes(entries[at:])
            if safe is None:
                raise SnapshotError("These checkpoints have no recorded turn end. Use Git to restore reviewed files.")
            paths = {path for _, path in safe}
            return [file for file in self.diff(commit, max_chars=0)["files"] if file["path"] in paths]

    def restore_to(self, commit: str, require_end: bool = False) -> list[tuple[str, str]]:
        """Rewind: the files as they were at *commit*, which and the later checkpoints are dropped."""
        with self._locked():
            entries = self.entries()
            at = next((i for i, e in enumerate(entries) if e["commit"] == commit), len(entries))
            safe = self.safe_changes(entries[at:])
            if require_end and safe is None:
                raise SnapshotError("These checkpoints have no recorded turn end. Use Git to restore reviewed files.")
            changes = self._restore(commit, safe)
            self._save(entries[:at])
        return changes

    def restore_paths(self, commit: str, paths: list[str]) -> list[tuple[str, str]]:
        """Put back only *paths*, of the files that changed since *commit*; the checkpoint stays."""
        wanted = set(paths)
        with self._locked():
            return self._restore(commit, [c for c in self.changes_since(commit) if c[1] in wanted])

    def restore(self, commit: str) -> list[tuple[str, str]]:
        """Put back every file that changed since *commit*. Returns those changes."""
        with self._locked():
            return self._restore(commit)

    def _restore(self, commit: str, changes: list[tuple[str, str]] | None = None) -> list[tuple[str, str]]:
        import shutil
        if changes is None:
            changes = self.changes_since(commit)
        to_checkout: list[str] = []
        for status, path in changes:
            target = self.workdir / path
            if status == "A":
                try:
                    if target.is_dir() and not target.is_symlink():
                        shutil.rmtree(target)
                    else:
                        target.unlink()
                except FileNotFoundError:
                    pass
                parent = target.parent
                while parent != self.workdir and parent.is_dir() and not any(parent.iterdir()):
                    parent.rmdir()
                    parent = parent.parent
            else:
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                to_checkout.append(path)
        for i in range(0, len(to_checkout), 200):
            self._git("checkout", commit, "--", *to_checkout[i:i + 200])
        return changes


def _literal(path: str) -> str:
    """A path as a gitignore pattern that matches only itself."""
    out = "".join("\\" + ch if ch in "*?[]\\!#" else ch for ch in path)
    return out[:-1] + "\\ " if out.endswith(" ") else out
