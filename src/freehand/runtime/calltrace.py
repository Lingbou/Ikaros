"""A lossless record of what the model was sent and what came back, cheap enough to keep for every call.

The trace lives outside every directory the model reads or edits (trace_dir()): it holds the context the model
removed, so the model must not be able to look it up there. Two files:

    blobs.jsonl      every distinct JSON value once, keyed by the sha256 of its JSON: {"h": ..., "v": ...}
    requests.jsonl   per attempt to call the model, a request line and then its outcome:
        {"n": 7, "kind": "request", "ts": ..., "turn": 5, "frame": h, "key": "input", "keep": 41, "add": [h, ...],
         "items": 43, "sha": ..., "bytes": ...}
        {"n": 7, "kind": "response", "ts": ..., "ok": true, "latency_s": ..., "output": [h, ...], "usage": {...}}
        {"n": 8, "kind": "response", "ts": ..., "ok": false, "status": 429, "error": "<the whole error body>"}
                     per context edit, the hashes it removed, added (what the model wrote) and the list after it:
        {"kind": "edit", "ts": ..., "turn": 9, "when": "mid-turn", "removed": [h, ...], "added": [h, ...], "after": [...]}
                     and notes about a request, such as a streamed reasoning summary:
        {"n": 7, "kind": "summary", "ts": ..., "text": "**Checking the tests** ..."}
    A Claude request line may also carry "cache_points": [i, ...]: the items that were sent with a
    prompt-cache breakpoint on their last block. The items are stored unmarked, so a breakpoint that moves from call
    to call does not make an unchanged item look edited; body() puts the breakpoints back.

A request is its frame (everything but the item list: model, instructions, tools, settings) with the item list put
back under `key`; the list is the first `keep` items of the previous request's list followed by `add`. Retries and
the usual append-only growth therefore cost a few hashes per call, and the transcript's items are stored once however
often they are sent. `sha` is the sha256 of json.dumps(request), the bytes sent over HTTP, so rebuild() can be checked.

Nothing here is shown to the model; the record only grows (resumed sessions continue it).
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Iterator

HOLE = "<items>"                                       # where the item list sits in a stored frame


def trace_dir(root: Path) -> Path:
    """Where the trace of a run rooted at *root* goes: beside it, never inside. A Freehand session
    ($FREEHAND_HOME/sessions/<id>) uses $FREEHAND_HOME/trace/<id>; anything else a hidden sibling, .<name>.trace."""
    root = Path(root)
    if root.parent.name == "sessions":
        return root.parent.parent / "trace" / root.name
    return root.parent / f".{root.name}.trace"


def _json(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))   # key order kept: a rebuilt request is exact


def _sha(text: str | bytes) -> str:
    return hashlib.sha256(text.encode("utf-8") if isinstance(text, str) else text).hexdigest()


def mark_cache_points(items: list[Any], points: list[int] | None) -> list[Any]:
    """*items* with a prompt-cache breakpoint on the last content block of each item in *points*; the items passed in
    are not changed."""
    if not points:
        return items
    out = list(items)
    for i in points:
        content = list(out[i]["content"])
        content[-1] = {**content[-1], "cache_control": {"type": "ephemeral"}}
        out[i] = {**out[i], "content": content}
    return out


class Trace:
    def __init__(self, directory: Path) -> None:
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.blobs, self.requests = self.dir / "blobs.jsonl", self.dir / "requests.jsonl"
        self.seen: set[str] = set()
        self.n, self.last = 0, []                       # the last request's number and item hashes
        if self.blobs.exists():
            with open(self.blobs, encoding="utf-8") as f:
                for line in f:
                    if line.startswith('{"h":"'):
                        self.seen.add(line[6:70])
        for rec in _lines(self.requests):
            if rec.get("kind") == "request":
                self.n, self.last = rec["n"], self.last[:rec["keep"]] + rec["add"]

    def put(self, value: Any) -> str:
        text = _json(value)
        h = _sha(text)
        if h not in self.seen:
            with open(self.blobs, "a", encoding="utf-8") as f:
                f.write(f'{{"h":"{h}","v":{text}}}\n')
            self.seen.add(h)
        return h

    def request(self, body: dict[str, Any], key: str, turn: int, cache_points: list[int] | None = None) -> int:
        """Record a request about to be sent (its items unmarked, *cache_points* beside them); returns its number for
        response()."""
        hs = [self.put(it) for it in body.get(key) or []]
        keep = 0
        while keep < min(len(hs), len(self.last)) and hs[keep] == self.last[keep]:
            keep += 1
        sent = {**body, key: mark_cache_points(body.get(key) or [], cache_points)} if cache_points else body
        raw = json.dumps(sent).encode("utf-8")
        self.n += 1
        self._write({"n": self.n, "kind": "request", "ts": round(time.time(), 3), "turn": turn,
                     "frame": self.put({k: HOLE if k == key else v for k, v in body.items()}), "key": key,
                     "keep": keep, "add": hs[keep:], "items": len(hs), "sha": _sha(raw), "bytes": len(raw),
                     **({"cache_points": list(cache_points)} if cache_points else {})})
        self.last = hs
        return self.n

    def response(self, n: int, ok: bool, **fields: Any) -> None:
        if isinstance(fields.get("output"), list):
            fields["output"] = [self.put(it) for it in fields["output"]]
        self._write({"n": n, "kind": "response", "ts": round(time.time(), 3), "ok": ok, **fields})

    def note(self, n: int | None, kind: str, **fields: Any) -> None:
        """Something else about request n, e.g. a streamed reasoning summary ("summary", text=...)."""
        self._write({"n": n, "kind": kind, "ts": round(time.time(), 3), **fields})

    def edit(self, turn: int, when: str, old: list[dict[str, Any]], new: list[dict[str, Any]]) -> None:
        """A context edit: the items before it (`old`, without this turn's tail) and after it (`new`)."""
        before, after = [self.put(it) for it in old], [self.put(it) for it in new]
        in_before, in_after = set(before), set(after)
        self._write({"kind": "edit", "ts": round(time.time(), 3), "turn": turn, "when": when,
                     "removed": [h for h in before if h not in in_after], "added": [h for h in after if h not in in_before],
                     "after": after})

    def _write(self, rec: dict[str, Any]) -> None:
        with open(self.requests, "a", encoding="utf-8") as f:
            f.write(_json(rec) + "\n")


# ---- reading ---------------------------------------------------------------------------------------------------- #
def _lines(path: Path) -> Iterator[dict[str, Any]]:
    try:
        f = open(path, encoding="utf-8")
    except FileNotFoundError:
        return
    with f:
        for line in f:
            try:
                yield json.loads(line)
            except ValueError:                        # a line cut by a crash mid-write
                continue


class Reader:
    """Rebuilds what a run's model calls sent and received, and what its context edits did, from its trace dir."""

    def __init__(self, directory: Path) -> None:
        d = Path(directory)
        self.blobs = {rec["h"]: rec["v"] for rec in _lines(d / "blobs.jsonl")}
        self.requests: dict[int, dict[str, Any]] = {}
        self.responses: dict[int, list[dict[str, Any]]] = {}
        self.edits: list[dict[str, Any]] = []
        self.notes: list[dict[str, Any]] = []             # e.g. reasoning summaries
        last: list[str] = []
        for rec in _lines(d / "requests.jsonl"):
            if rec.get("kind") == "request":
                rec["list"] = last = last[:rec["keep"]] + rec["add"]
                self.requests[rec["n"]] = rec
            elif rec.get("kind") == "edit":
                self.edits.append(rec)
            elif rec.get("kind") == "response":
                self.responses.setdefault(rec["n"], []).append(rec)
            else:
                self.notes.append(rec)

    def body(self, n: int) -> dict[str, Any]:
        """Request n exactly as it was sent."""
        rec = self.requests[n]
        frame = dict(self.blobs[rec["frame"]])
        frame[rec["key"]] = mark_cache_points([self.blobs[h] for h in rec["list"]], rec.get("cache_points"))
        return frame

    def check(self, n: int) -> bool:
        return _sha(json.dumps(self.body(n)).encode("utf-8")) == self.requests[n]["sha"]

    def output(self, n: int) -> list[Any] | None:
        for rec in self.responses.get(n, []):
            if rec.get("ok") and isinstance(rec.get("output"), list):
                return [self.blobs[h] for h in rec["output"]]
        return None
