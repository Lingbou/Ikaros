"""User-level browser input: hit-test real controls before sending pointer and keyboard events."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path


def click(page, selector):
    page.actions.append({"click": selector})
    point = page.eval("""(async () => {
      let node = document.querySelector(SELECTOR);
      if (!node || !node.checkVisibility() || node.disabled) return null;
      // Wait only for short transform animations (e.g. drawer slide-in) so the control does not move under the pointer.
      const settling = document.getAnimations().filter(a => {
        const end = a.effect?.getComputedTiming().endTime;
        const target = a.effect?.target;
        return a.playState === 'running' && Number.isFinite(end) && end <= 1000
          && target?.contains?.(node) && getComputedStyle(target).transform !== 'none';
      });
      if (settling.length) await Promise.all(settling.map(a => a.finished.catch(() => {})));
      node = document.querySelector(SELECTOR);
      if (!node || !node.checkVisibility() || node.disabled) return null;
      node.scrollIntoView({block: 'nearest', inline: 'nearest'});
      const r = node.getBoundingClientRect();
      for (const fx of [.5, .1, .9]) for (const fy of [.5, .1, .9]) {
        const x = r.x + r.width * fx, y = r.y + r.height * fy;
        if (node.contains(document.elementFromPoint(x, y))) return [x, y];
      }
      return null;
    })()""".replace("SELECTOR", json.dumps(selector)))
    assert point, f"Control is hidden, disabled or covered: {selector}"
    x, y = point
    page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    for kind in ("mousePressed", "mouseReleased"):
        page.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})


def key(page, name, modifiers=0):
    page.actions.append({"key": name, "modifiers": modifiers})
    special = {"Tab": 9, "Enter": 13, "Escape": 27, "Home": 36, "End": 35,
               "ArrowLeft": 37, "ArrowUp": 38, "ArrowRight": 39, "ArrowDown": 40}
    code = special.get(name, ord(name.upper()) if len(name) == 1 else 0)
    physical = f"Key{name.upper()}" if len(name) == 1 and name.isalpha() else name
    for kind in ("keyDown", "keyUp"):
        event = {"type": kind, "key": name, "code": physical, "windowsVirtualKeyCode": code, "modifiers": modifiers}
        if kind == "keyDown" and not modifiers & (2 | 4 | 1):
            if name == "Enter":
                event["text"] = "\r"
            elif len(name) == 1:
                event["text"] = name
        page.call("Input.dispatchKeyEvent", event)


def review_screenshots(page, name):
    directory = os.environ.get("FREEHAND_UI_SCREENSHOTS")
    if not directory:
        return
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    theme = page.eval("document.documentElement.dataset.theme || 'system'")
    try:
        for variant in ("light", "dark"):
            page.eval(f"applyTheme({json.dumps(variant)})")
            page.eval("Promise.all(document.getAnimations().filter(a => a.playState === 'running' "
                      "&& Number.isFinite(a.effect?.getComputedTiming().endTime))"
                      ".map(a => a.finished.catch(() => {}))).then(() => true)")
            image = page.call("Page.captureScreenshot", {"format": "png"})
            (folder / f"{name}-{variant}.png").write_bytes(base64.b64decode(image["data"]))
    finally:
        page.eval(f"applyTheme({json.dumps(theme)})")
