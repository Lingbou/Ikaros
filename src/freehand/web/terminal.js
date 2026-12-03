// A terminal screen for the integrated shell: enough of xterm (colours, cursor movement, scroll regions, the
// alternate screen, wide characters) for shells, git, test runners and full-screen programs like less, vim or htop.
// Plain JavaScript with no dependency, like the rest of the page. The screen model has no DOM in it, so it is
// tested on its own; render() draws it.
(() => {
  const BASE16 = ["#1e1e1e", "#cd3131", "#0dbc79", "#e5e510", "#2472c8", "#bc3fbc", "#11a8cd", "#e5e5e5",
    "#666666", "#f14c4c", "#23d18b", "#f5f543", "#3b8eea", "#d670d6", "#29b8db", "#ffffff"];
  const palette = (n) => {
    if (n < 16) return BASE16[n];
    if (n < 232) {
      const v = [0, 95, 135, 175, 215, 255], i = n - 16;
      return `rgb(${v[Math.floor(i / 36)]},${v[Math.floor(i / 6) % 6]},${v[i % 6]})`;
    }
    const g = 8 + (n - 232) * 10;
    return `rgb(${g},${g},${g})`;
  };
  // the characters that take two columns: CJK, Hangul, fullwidth forms and most emoji
  const wide = (code) => code >= 0x1100 && (code <= 0x115f || code === 0x2329 || code === 0x232a
    || (code >= 0x2e80 && code <= 0xa4cf && code !== 0x303f) || (code >= 0xac00 && code <= 0xd7a3)
    || (code >= 0xf900 && code <= 0xfaff) || (code >= 0xfe30 && code <= 0xfe4f) || (code >= 0xff00 && code <= 0xff60)
    || (code >= 0xffe0 && code <= 0xffe6) || (code >= 0x1f300 && code <= 0x1f64f) || (code >= 0x1f900 &&
      code <= 0x1f9ff)
    || (code >= 0x20000 && code <= 0x3fffd));
  const blank = (attr) => ({ ch: " ", attr });
  const PLAIN = Object.freeze({ fg: null, bg: null, bold: false, dim: false, italic: false, underline: false,
    inverse: false });

  class Screen {
    constructor(rows = 24, cols = 80, respond = () => {}) {
      this.respond = respond;                 // what the terminal answers (cursor position, device attributes)
      this.scrollbackMax = 3000;
      this.rows = rows; this.cols = cols;
      this.reset();
    }
    reset() {
      this.attr = PLAIN;
      this.main = this.grid(this.rows);
      this.alt = null;
      this.lines = this.main;
      this.scrollback = [];
      this.x = 0; this.y = 0; this.pendingWrap = false;
      this.top = 0; this.bottom = this.rows - 1;
      this.saved = { x: 0, y: 0, attr: PLAIN };
      this.cursorVisible = true; this.appCursor = false; this.bracketedPaste = false;
      this.state = "text"; this.params = ""; this.osc = "";
      this.title = "";
      this.version = (this.version || 0) + 1;
    }
    grid(n) { return Array.from({ length: n }, () => this.row()); }
    row() { return Array.from({ length: this.cols }, () => blank(PLAIN)); }
    resize(rows, cols) {
      rows = Math.max(2, rows | 0); cols = Math.max(10, cols | 0);
      if (rows === this.rows && cols === this.cols) return;
      const fit = (lines) => {
        for (const line of lines) {
          if (line.length > cols) line.length = cols;
          while (line.length < cols) line.push(blank(PLAIN));
        }
      };
      this.cols = cols;
      fit(this.main); fit(this.scrollback); if (this.alt) fit(this.alt);
      const adjust = (lines, isMain) => {
        while (lines.length > rows) {
          // keep the cursor's line in sight: the lines above it go to the scrollback first
          if (this.lines === lines && this.y > 0) {
            const gone = lines.shift();
            if (isMain) this.scrollback.push(gone);
            this.y -= 1;
          } else lines.pop();
        }
        while (lines.length < rows) {
          if (isMain && this.lines === lines &&
            this.scrollback.length) { lines.unshift(this.scrollback.pop()); this.y++; }
          else lines.push(this.row());
        }
      };
      adjust(this.main, true); if (this.alt) adjust(this.alt, false);
      this.rows = rows; this.top = 0; this.bottom = rows - 1;
      this.x = Math.min(this.x, cols - 1); this.y = Math.min(this.y, rows - 1); this.pendingWrap = false;
      this.version++;
    }
    scrollUp(n = 1, top = this.top, bottom = this.bottom) {
      for (let i = 0; i < n; i++) {
        const gone = this.lines.splice(top, 1)[0];
        if (this.lines === this.main && top === 0) {
          this.scrollback.push(gone);
          if (this.scrollback.length > this.scrollbackMax) this.scrollback.shift();
        }
        this.lines.splice(bottom, 0, this.row().map(() => blank(this.bgOnly())));
      }
    }
    scrollDown(n = 1, top = this.top, bottom = this.bottom) {
      for (let i = 0; i < n; i++) {
        this.lines.splice(bottom, 1);
        this.lines.splice(top, 0, this.row().map(() => blank(this.bgOnly())));
      }
    }
    bgOnly() { return this.attr.bg === null ? PLAIN : { ...PLAIN, bg: this.attr.bg }; }
    newline() {
      if (this.y === this.bottom) this.scrollUp();
      else if (this.y < this.rows - 1) this.y++;
    }
    put(ch) {
      const code = ch.codePointAt(0), width = wide(code) ? 2 : 1;
      if (this.pendingWrap || this.x + width > this.cols) {
        if (this.pendingWrap || this.x + width > this.cols) { this.x = 0; this.newline(); }
        this.pendingWrap = false;
      }
      const line = this.lines[this.y];
      line[this.x] = { ch, attr: this.attr };
      if (width === 2 && this.x + 1 < this.cols) line[this.x + 1] = { ch: "", attr: this.attr };
      this.x += width;
      if (this.x >= this.cols) { this.x = this.cols - 1; this.pendingWrap = true; }
    }
    write(data) {
      for (const ch of String(data)) this.step(ch);
      this.version++;
    }
    step(ch) {
      const state = this.state;
      if (state === "esc") return this.escape(ch);
      if (state === "csi") {
        if (/[0-9;?>=!:<]/.test(ch)) { this.params += ch; return; }
        if (ch >= " " && ch <= "/") { this.params += ch; return; }   // intermediate bytes, as in CSI ! p
        this.state = "text";
        return this.csi(ch, this.params);
      }
      if (state === "osc") {
        if (ch === "\x07") { this.endOsc(); return; }
        if (ch === "\x1b") { this.state = "osc-esc"; return; }
        if (this.osc.length < 4000) this.osc += ch;
        return;
      }
      if (state === "osc-esc") { this.endOsc(); if (ch !== "\\") this.step(ch); return; }
      if (state === "charset") { this.state = "text"; return; }
      switch (ch) {
        case "\x1b": this.state = "esc"; return;
        case "\r": this.x = 0; this.pendingWrap = false; return;
        case "\n": case "\x0b": case "\x0c": this.pendingWrap = false; this.newline(); return;
        case "\b": if (this.x > 0) this.x--; this.pendingWrap = false; return;
        case "\t": this.x = Math.min(this.cols - 1, (Math.floor(this.x / 8) + 1) * 8); return;
        case "\x07": case "\x00": case "\x0e": case "\x0f": return;
        default:
          if (ch < " " || ch === "\x7f") return;
          this.put(ch);
      }
    }
    endOsc() {
      const [code, ...rest] = this.osc.split(";");
      if (code === "0" || code === "2") this.title = rest.join(";");
      this.osc = ""; this.state = "text";
    }
    escape(ch) {
      this.state = "text";
      switch (ch) {
        case "[": this.state = "csi"; this.params = ""; return;
        case "]": this.state = "osc"; this.osc = ""; return;
        case "(": case ")": case "*": case "+": this.state = "charset"; return;
        case "7": this.saved = { x: this.x, y: this.y, attr: this.attr }; return;
        case "8": ({ x: this.x, y: this.y, attr: this.attr } = this.saved); this.pendingWrap = false; return;
        case "D": this.newline(); return;
        case "E": this.x = 0; this.newline(); return;
        case "M": if (this.y === this.top) this.scrollDown(); else if (this.y > 0) this.y--; return;
        case "c": this.reset(); return;
        default:
      }
    }
    clear(line, from, to) {
      for (let i = from; i < to; i++) line[i] = blank(this.bgOnly());
    }
    csi(final, raw) {
      const priv = raw.startsWith("?");
      const args = raw.replace(/^[?>=!]/, "").split(";").map((v) => parseInt(v, 10));
      const n = (i = 0, d = 1) => (Number.isFinite(args[i]) && args[i] > 0 ? args[i] : d);
      const line = this.lines[this.y];
      this.pendingWrap = false;
      switch (final) {
        case "A": this.y = Math.max(this.y < this.top ? 0 : this.top, this.y - n()); break;
        case "B": case "e": this.y = Math.min(this.y > this.bottom ? this.rows - 1 : this.bottom, this.y + n()); break;
        case "C": case "a": this.x = Math.min(this.cols - 1, this.x + n()); break;
        case "D": this.x = Math.max(0, this.x - n()); break;
        case "E": this.x = 0; this.y = Math.min(this.rows - 1, this.y + n()); break;
        case "F": this.x = 0; this.y = Math.max(0, this.y - n()); break;
        case "G": case "`": this.x = Math.min(this.cols - 1, n() - 1); break;
        case "d": this.y = Math.min(this.rows - 1, n() - 1); break;
        case "H": case "f": this.y = Math.min(this.rows - 1, n(0) - 1); this.x = Math.min(this.cols - 1,
          n(1) - 1); break;
        case "J": {
          const mode = args[0] || 0;
          if (mode === 0) { this.clear(line, this.x,
            this.cols); for (let r = this.y + 1; r < this.rows; r++) this.clear(this.lines[r], 0, this.cols); }
          else if (mode === 1) { this.clear(line, 0,
            this.x + 1); for (let r = 0; r < this.y; r++) this.clear(this.lines[r], 0, this.cols); }
          else if (mode === 2 || mode === 3) {
            for (let r = 0; r < this.rows; r++) this.clear(this.lines[r], 0, this.cols);
            if (mode === 3) this.scrollback = [];
          }
          break;
        }
        case "K": {
          const mode = args[0] || 0;
          if (mode === 0) this.clear(line, this.x, this.cols);
          else if (mode === 1) this.clear(line, 0, this.x + 1);
          else this.clear(line, 0, this.cols);
          break;
        }
        case "L": if (this.y >= this.top && this.y <= this.bottom) this.scrollDown(n(), this.y, this.bottom); break;
        case "M": if (this.y >= this.top && this.y <= this.bottom) this.scrollUp(n(), this.y, this.bottom); break;
        case "P": line.splice(this.x, Math.min(n(), this.cols - this.x));
          while (line.length < this.cols) line.push(blank(this.bgOnly())); break;
        case "@": for (let i = 0; i < n() && this.x < this.cols; i++) line.splice(this.x, 0, blank(this.bgOnly()));
          line.length = this.cols; break;
        case "X": this.clear(line, this.x, Math.min(this.cols, this.x + n())); break;
        case "S": this.scrollUp(n()); break;
        case "T": this.scrollDown(n()); break;
        case "r": {
          const top = n(0) - 1, bottom = (Number.isFinite(args[1]) && args[1] > 0 ? args[1] : this.rows) - 1;
          if (top < bottom && bottom < this.rows) { this.top = top; this.bottom = bottom; this.x = 0; this.y = 0; }
          break;
        }
        case "s": this.saved = { x: this.x, y: this.y, attr: this.attr }; break;
        case "u": ({ x: this.x, y: this.y, attr: this.attr } = this.saved); break;
        case "m": this.sgr(raw === "" ? [0] : args); break;
        case "n": if (args[0] === 6) this.respond(`\x1b[${this.y + 1};${this.x + 1}R`);
          else if (args[0] === 5) this.respond("\x1b[0n"); break;
        case "c": if (!raw.startsWith(">")) this.respond("\x1b[?1;2c"); break;
        case "h": case "l": if (priv) this.mode(args, final === "h"); break;
        default:
      }
    }
    mode(args, on) {
      for (const m of args) {
        if (m === 25) this.cursorVisible = on;
        else if (m === 1) this.appCursor = on;
        else if (m === 2004) this.bracketedPaste = on;
        else if (m === 1049 || m === 1047 || m === 47) {
          if (on && !this.alt) {
            if (m === 1049) this.saved = { x: this.x, y: this.y, attr: this.attr };
            this.alt = this.grid(this.rows); this.lines = this.alt;
            this.top = 0; this.bottom = this.rows - 1;
          } else if (!on && this.alt) {
            this.alt = null; this.lines = this.main;
            this.top = 0; this.bottom = this.rows - 1;
            if (m === 1049) ({ x: this.x, y: this.y, attr: this.attr } = this.saved);
          }
        }
      }
    }
    sgr(args) {
      const a = { ...this.attr };
      for (let i = 0; i < args.length; i++) {
        const v = Number.isFinite(args[i]) ? args[i] : 0;
        if (v === 0) Object.assign(a, PLAIN);
        else if (v === 1) a.bold = true;
        else if (v === 2) a.dim = true;
        else if (v === 3) a.italic = true;
        else if (v === 4) a.underline = true;
        else if (v === 7) a.inverse = true;
        else if (v === 22) { a.bold = false; a.dim = false; }
        else if (v === 23) a.italic = false;
        else if (v === 24) a.underline = false;
        else if (v === 27) a.inverse = false;
        else if (v >= 30 && v <= 37) a.fg = palette(v - 30);
        else if (v >= 90 && v <= 97) a.fg = palette(v - 90 + 8);
        else if (v === 39) a.fg = null;
        else if (v >= 40 && v <= 47) a.bg = palette(v - 40);
        else if (v >= 100 && v <= 107) a.bg = palette(v - 100 + 8);
        else if (v === 49) a.bg = null;
        else if (v === 38 || v === 48) {
          const key = v === 38 ? "fg" : "bg";
          if (args[i + 1] === 5 && Number.isFinite(args[i + 2])) { a[key] = palette(args[i + 2] & 255); i += 2; }
          else if (args[i + 1] === 2) {
            const [r, g, b] = [args[i + 2], args[i + 3], args[i + 4]].map((c) => (Number.isFinite(c) ? c & 255 : 0));
            a[key] = `rgb(${r},${g},${b})`; i += 4;
          }
        }
      }
      this.attr = Object.freeze(a);
    }
    // the visible text, for tests and for copying the screen
    text(withScrollback = false) {
      const rows = withScrollback && this.lines === this.main ? [...this.scrollback, ...this.lines] : this.lines;
      return rows.map((l) => l.map((c) => c.ch).join("").replace(/\s+$/, "")).join("\n").replace(/\n+$/, "");
    }
    // the screen as HTML-free rows of runs: [{text, style}] per line, the cursor marked
    runs(withScrollback = true) {
      const lines = withScrollback && this.lines === this.main ? [...this.scrollback, ...this.lines] : this.lines;
      const offset = lines.length - this.rows;
      return lines.map((line, r) => {
        const out = [];
        line.forEach((cell, c) => {
          if (cell.ch === "") return;
          const cursor = this.cursorVisible && r - offset === this.y && c === this.x;
          const style = styleOf(cell.attr, cursor);
          const last = out[out.length - 1];
          if (last && last.style === style && !cursor && !last.cursor) last.text += cell.ch;
          else out.push({ text: cell.ch, style, cursor });
        });
        return out;
      });
    }
  }

  function styleOf(a, cursor) {
    let fg = a.fg, bg = a.bg;
    if (a.inverse !== cursor) { const f = fg; fg = bg || "var(--term-bg)"; bg = f || "var(--term-fg)"; }
    const parts = [];
    if (fg) parts.push(`color:${fg}`);
    if (bg) parts.push(`background:${bg}`);
    if (a.bold) parts.push("font-weight:700");
    if (a.dim) parts.push("opacity:.65");
    if (a.italic) parts.push("font-style:italic");
    if (a.underline) parts.push("text-decoration:underline");
    return parts.join(";");
  }

  // Keys as a terminal sends them.
  function keyInput(event, screen) {
    if (event.metaKey || event.isComposing) return "";
    const app = screen && screen.appCursor;
    const arrows = { ArrowUp: "A", ArrowDown: "B", ArrowRight: "C", ArrowLeft: "D", Home: "H", End: "F" };
    const keys = { Enter: "\r", Backspace: "\x7f", Tab: event.shiftKey ? "\x1b[Z" : "\t", Escape: "\x1b",
      Delete: "\x1b[3~", PageUp: "\x1b[5~", PageDown: "\x1b[6~", Insert: "\x1b[2~",
      F1: "\x1bOP", F2: "\x1bOQ", F3: "\x1bOR", F4: "\x1bOS", F5: "\x1b[15~", F6: "\x1b[17~", F7: "\x1b[18~",
      F8: "\x1b[19~", F9: "\x1b[20~", F10: "\x1b[21~", F11: "\x1b[23~", F12: "\x1b[24~" };
    let value = arrows[event.key] ? (app ? "\x1bO" : "\x1b[") + arrows[event.key]
      : keys[event.key] || (event.key.length === 1 || /^\p{L}$/u.test(event.key) ? event.key : "");
    if (event.ctrlKey && !event.altKey) {
      const k = event.key;
      if (/^[a-z]$/i.test(k)) value = String.fromCharCode(k.toUpperCase().charCodeAt(0) - 64);
      else if (k === " " || k === "@") value = "\x00";
      else if (k === "[") value = "\x1b";
      else if (k === "\\") value = "\x1c";
      else if (k === "]") value = "\x1d";
      else if (k === "/" || k === "_") value = "\x1f";
    }
    if (event.altKey && value && !event.ctrlKey) value = "\x1b" + value;
    return value;
  }

  // Draws a Screen into an element: one div per line, spans per run of the same look. Only lines that changed are
  // written again.
  function render(screen, node) {
    const atEnd = node.scrollHeight - node.scrollTop - node.clientHeight < 30;
    const lines = screen.runs(true);
    while (node.childElementCount > lines.length) node.lastElementChild.remove();
    while (node.childElementCount < lines.length) node.append(document.createElement("div"));
    lines.forEach((runs, i) => {
      const key = JSON.stringify(runs);
      const div = node.children[i];
      if (div._key === key) return;
      div._key = key;
      div.replaceChildren(...runs.map((run) => {
        if (!run.style && !run.cursor) return document.createTextNode(run.text);
        const span = document.createElement("span");
        span.textContent = run.text;
        if (run.style) span.style.cssText = run.style;
        if (run.cursor) span.className = "cursor";
        return span;
      }));
      if (!runs.length) div.append(document.createTextNode(" "));
    });
    if (atEnd) node.scrollTop = node.scrollHeight;
  }

  const api = { Screen, keyInput, render, wide };
  if (typeof module !== "undefined") module.exports = api;
  else globalThis.FreehandTerminal = api;
})();
