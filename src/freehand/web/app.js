// The page of `freehand web` and of the desktop app. No dependencies: it talks to server.py with fetch and one
// EventSource per open session, and draws what control.py reports. md.js turns text into markup.
"use strict";

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};
const ICONS = {
  menu: "M4 7h16M4 12h16M4 17h16", more: "M5 12h.01M12 12h.01M19 12h.01", send: "M12 19V5M5 12l7-7 7 7",
  moreVertical: "M12 5h.01M12 12h.01M12 19h.01", overview: "M5 4h14v16H5zM8 8h8M8 12h8M8 16h5",
  stop: "M8.5 8.5h7v7h-7z", close: "M6 6l12 12M18 6L6 18", check: "M5 12.5l4.5 4.5L19 7.5",
  plus: "M12 5v14M5 12h14", search: "M17.5 11a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0zM20 20l-4.4-4.4",
  chev: "M9 6l6 6-6 6", down: "M7 10l5 5 5-5", up: "M7 14l5-5 5 5", back: "M15 6l-6 6 6 6",
  external: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
  phone: "M8.5 3h7A1.5 1.5 0 0 1 17 4.5v15a1.5 1.5 0 0 1-1.5 1.5h-7A1.5 1.5 0 0 1 7 19.5v-15A1.5 1.5 0 0 1 8.5 3z"
    + "M11 18h2",
  monitor: "M4 5h16v11H4zM9 20h6M12 16v4",
  sun: "M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 2.5v2M12 19.5v2M4.6 4.6L6 6M18 18l1.4 1.4M2.5 12h2M19.5 12h2"
    + "M4.6 19.4L6 18M18 6l1.4-1.4",
  moon: "M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z",
  globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3.5 9h17M3.5 15h17M12 3c2.4 2.5 3.6 5.5 3.6 9s-1.2 6.5-3.6 9"
    + "c-2.4-2.5-3.6-5.5-3.6-9S9.6 5.5 12 3z",
  trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
  pencil: "M4 20l4.5-1 10-10a2.1 2.1 0 0 0-3-3l-10 10L4 20zM14 7l3 3",
  copy: "M9 9h10v10H9zM5 15V5h10",
  rewind: "M4.5 9.5A8 8 0 1 1 6 16.5M4 4.5v5h5",
  branch: "M6 4v10M6 20a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM18 9.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM18 9.5c0 5-6 4-11 7",
  pin: "M9 4h6M10 4v5.5L7 13h10l-3-3.5V4M12 13v7",
  side: "M4 5h16v14H4zM9.5 5v14",
  file: "M7 3h7l4 4v14H7zM14 3v4h4",
  folder: "M3 7V5h6l2 2h10v13H3z", folderOpen: "M3 20V5h6l2 2h8v3M3 20l3-10h15l-3 10z", refresh: "M20 5v5h-5M20 10a8 8 0 1 0-1 7",
  terminal: "M3 5h18v14H3zM6 9l3 3-3 3M12 15h5",
  play: "M8 5.5v13l10.5-6.5z", panel: "M4 5h16v14H4zM14.5 5v14", code: "M8.5 7.5L4 12l4.5 4.5M15.5 7.5L20 12l-4.5 4.5",
  gitbranch: "M6.5 3.5v10.5M6.5 20.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM17.5 8.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z"
    + "M17.5 8.5a8.5 8.5 0 0 1-8.6 8.4",
  gear: "M10.2 5.3L10.6 2.9h2.8l.4 2.4L15.5 6l1.9-1.4 2 2L18 8.5l.7 1.7 2.4.4v2.8l-2.4.4-.7 1.7 1.4 1.9-2 2L15.5 18"
    + "l-1.7.7-.4 2.4h-2.8l-.4-2.4L8.5 18l-1.9 1.4-2-2L6 15.5l-.7-1.7-2.4-.4v-2.8l2.4-.4.7-1.7-1.4-1.9 2-2L8.5 6z"
    + "M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0z",
  star: "M12 3.8l2.5 5.1 5.6.8-4.05 3.95.95 5.6L12 16.6l-5 2.65.95-5.6L3.9 9.7l5.6-.8z",
  git: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM3 12h6M15 12h6",
  inbox: "M4 13h4.5l1.5 2.5h4l1.5-2.5H20M4 13l2.5-8h11L20 13v6H4z",
  activity: "M3 12h4l3-7 4 14 3-7h4",
  prompt: "M5 7.5l4.5 4.5L5 16.5M12 17h7", columns: "M4 5h16v14H4zM12 5v14",
  wrap: "M4 6h16M4 12h12.5a3 3 0 0 1 0 6H13M15 16l-2 2 2 2M4 18h5",
  checkCircle: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM8.5 12.5l2.5 2.5 4.5-5",
};
const icon = (name) => {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "i");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", ICONS[name]);
  if (name === "more" || name === "moreVertical") path.setAttribute("stroke-width", "2.6");
  svg.append(path);
  return svg;
};
// Activity's trace, and the logo's colours it takes while something works: drawn twice over its width, mirrored,
// and slid along by that much so the loop has no seam
const activityGlyph = () => {
  const ns = "http://www.w3.org/2000/svg", svg = icon("activity");
  const node = (name, attrs) => {
    const n = document.createElementNS(ns, name);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    return n;
  };
  const grad = node("linearGradient", { id: "activity-flow", gradientUnits: "userSpaceOnUse", spreadMethod: "reflect",
                                        x1: "3", y1: "0", x2: "21", y2: "0" });
  const colors = ["#ffc42e", "#ff8a2a", "#ff4a4a", "#ff4d8d", "#d43dd0", "#7a4dff", "#3a78ff", "#22c3f3"];
  colors.forEach((c, n) => grad.append(node("stop", { offset: String(n / (colors.length - 1)), "stop-color": c })));
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
    grad.append(node("animateTransform", { attributeName: "gradientTransform", type: "translate", from: "0 0",
                                           to: "36 0", dur: "4s", repeatCount: "indefinite" }));
  }
  const defs = node("defs", {});
  defs.append(grad);
  svg.prepend(defs);
  return svg;
};
const desktop = window.freehandDesktop || null;
const MOD = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl+";
const view = {
  cwd: undefined, overview: null, session: null, state: null, stream: null, text: null, tool: null,
  group: null, working: null, pendingRender: false, paced: new Set(), waiting: [], images: [], turnStart: 0,
  label: "", workDescription: "", filter: "",
  editing: null, popupItems: [], popupAt: 0, popupPick: null, drawer: null,
  userMessages: new Set(), sending: false, diag: [], sent: [], files: [], commands: [], projectsShown: 0,
  busyIds: null, changes: null, retry: null, retryTimer: null, callNodes: new Set(),
};
// What only this browser needs to remember (which projects are folded): gone in a private window, and that is fine.
const recall = (key, fallback) => {
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
};
const keep = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* not kept */ } };
view.folded = new Set(recall("folded", []));
view.sectionsFolded = new Set(recall("sectionsFolded", []));   // Pinned, Conversations or Projects, folded
view.unfolded = new Set();                            // projects showing every session, not only the latest few
view.next = recall("next", null);                     // the model and effort picked before there is a session

async function api(path, body) {
  const options = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" },
                                              body: JSON.stringify(body) };
  let response;
  try {
    response = await fetch(path, options);
  } catch {                                           // the browser's "Failed to fetch" says nothing to act on
    throw Object.assign(new Error(GONE), { code: "gone" });
  }
  const data = await response.json().catch(() => ({ error: `The server answered ${response.status}.` }));
  if (response.status === 401 || response.status === 403) throw Object.assign(new Error(STALE), { code: "stale" });
  if (!response.ok) {
    throw Object.assign(new Error(data.error || "The request failed."), data, { httpStatus: response.status });
  }
  return data;
}
const GONE = "Freehand's server cannot be reached. Is `freehand web` still running? What you typed is kept.";
const STALE = "This page is from a server that has since restarted. Open the address `freehand web` printed "
  + "(running it again prints it); what you typed is kept.";
const at = (path) => `/api/sessions/${view.session}/${path}`;
const locationBody = () => view.cwd === null ? { project: null } : { cwd: view.cwd };
const withCwd = (path) => view.cwd === undefined ? path
  : `${path}${path.includes("?") ? "&" : "?"}${view.cwd === null ? "no_project=1"
    : `cwd=${encodeURIComponent(view.cwd)}`}`;

// ---- small things -------------------------------------------------------------------------------------------------
const cap = (text) => text.charAt(0).toUpperCase() + text.slice(1);

// A popover shares the browser's top layer with modal dialogs; z-index alone cannot put a notice above them.
const toastHost = $("toasts");
let toastObserver = null;
function placeToasts() {
  const host = toastHost;
  const parent = host.childElementCount
    ? [...document.querySelectorAll("dialog[open]")].at(-1) || document.body : document.body;
  const popover = typeof host.showPopover === "function";
  if (popover) host.setAttribute("popover", "manual");
  if (host.parentElement !== parent || !host.childElementCount) {
    if (popover && host.matches(":popover-open")) host.hidePopover();
    if (host.parentElement !== parent) parent.append(host);
  }
  // Keeping the host inside the active dialog also keeps Undo buttons out of the modal's inert subtree.
  if (popover && host.childElementCount && !host.matches(":popover-open")) host.showPopover();
}

// *mark* "done": a finished session's notice, led by the same check as its notification
function toast(text, action = null, mark = null) {
  const host = toastHost, node = el("div", "toast");
  if (mark === "done") {
    const badge = el("span", "toast-mark");
    badge.setAttribute("aria-hidden", "true");
    badge.append(icon("check"));
    node.append(badge);
  }
  node.append(el("span", "toast-message", cap(text)));
  let timer;
  const pause = () => clearTimeout(timer);
  const leave = () => {
    if (!node.isConnected) return;
    node.classList.add("out");
    setTimeout(() => node.remove(), 200);
  };
  const arm = () => { pause(); timer = setTimeout(leave, action ? 6000 : 3000); };
  node.addEventListener("pointerenter", pause);
  node.addEventListener("pointerleave", arm);
  node.addEventListener("focusin", pause);
  node.addEventListener("focusout", (event) => { if (!node.contains(event.relatedTarget)) arm(); });
  if (action) {
    const button = el("button", "", action[0]);
    button.type = "button";
    button.addEventListener("click", () => { pause(); node.remove(); action[1](); });
    node.append(button);
  }
  if (!toastObserver) {
    toastObserver = new MutationObserver((records) => {
      if (records.some((r) => r.target === host || r.target instanceof HTMLDialogElement
        || [...r.addedNodes, ...r.removedNodes].some((n) => n instanceof HTMLDialogElement))) placeToasts();
    });
    toastObserver.observe(document.body, { childList: true, subtree: true, attributes: true,
      attributeFilter: ["open"] });
  }
  host.append(node);
  placeToasts();
  arm();
  return node;
}

// For a screen reader: said once, politely (the conversation itself is not a live region, or every word of a
// streaming reply would be read out as it comes).
function announce(text) {
  const box = $("announce");
  box.textContent = "";
  setTimeout(() => { box.textContent = text; }, 50);
}

function recordDiag(where, detail) {
  view.diag.push({ at: new Date().toISOString(), where, detail: String(detail || "").slice(0, 500) });
  if (view.diag.length > 30) view.diag.shift();
}

function notice(text, { copyDiag = false } = {}) {
  const box = $("notice");
  box.replaceChildren();
  if (!text) { box.hidden = true; return; }
  box.append(el("span", "", text));
  const close = el("button", "icon close", "✕");
  close.type = "button";
  close.setAttribute("aria-label", "Dismiss");
  close.addEventListener("click", () => { notice(""); input.focus(); });
  if (copyDiag && view.diag.length) {
    const btn = el("button", "btn", "Copy diagnostics");
    btn.type = "button";
    btn.style.marginLeft = "10px";
    btn.addEventListener("click", () => {
      const payload = { version: view.overview?.version, platform: desktop?.platform || "web",
                        session: view.session, errors: view.diag };
      copy(JSON.stringify(payload, null, 2), "diagnostics copied");
    });
    box.append(btn);
  }
  box.append(close);
  box.hidden = false;
}

const guard = (fn, scoped = false) => async (...args) => {
  const load = sessionLoad;
  try {
    return await fn(...args);
  } catch (err) {
    recordDiag("ui", err?.stack || err?.message || err);
    if (!scoped || load === sessionLoad) {
      notice(err?.message || "Something went wrong.", { copyDiag: !(err && err.code) });
    }
    return undefined;
  }
};

window.addEventListener("error", (event) => {
  recordDiag("error", event.error?.stack || event.message);
  notice(`Unexpected interface error: ${event.message || "unknown"}`, { copyDiag: true });
});
// A site icon that does not load (offline, blocked, no icon) becomes the local globe, now and in later renders.
document.addEventListener("error", (event) => {
  const img = event.target;
  if (!(img instanceof HTMLImageElement) || !img.classList.contains("web-favicon")) return;
  faviconFailed.add(img.dataset.host);
  img.outerHTML = glyph("globe", "i web-icon");
}, true);
window.addEventListener("unhandledrejection", (event) => {
  const msg = event.reason?.message || String(event.reason || "unhandled promise rejection");
  recordDiag("rejection", event.reason?.stack || msg);
  notice(`Unexpected error: ${msg}`, { copyDiag: true });
});

async function copy(text, said = "copied", button = null) {
  try {
    await navigator.clipboard.writeText(text);
    if (button) {
      if (!button._copyOriginal) button._copyOriginal = [button.innerHTML, button.title,
                                                        button.getAttribute("aria-label")];
      clearTimeout(button._copyTimer);
      button.replaceChildren(icon("check"));
      button.classList.add("copied");
      button.title = "Copied";
      button.setAttribute("aria-label", "Copied");
      button._copyTimer = setTimeout(() => {
        const [html, title, label] = button._copyOriginal;
        button.innerHTML = html;
        button.title = title;
        if (label === null) button.removeAttribute("aria-label"); else button.setAttribute("aria-label", label);
        button.classList.remove("copied");
        button._copyOriginal = null;
      }, 1600);
      announce(said);
    } else toast(said);
  } catch {
    toast("could not reach the clipboard");
  }
}

const tokens = (n) => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1000 ? `${(n / 1000).toFixed(n >= 1e5 ? 0 : 1)}K`
  : String(n || 0);
const short = (path) => path === null ? "No project" : view.overview && path.startsWith(view.overview.home)
  ? "~" + path.slice(view.overview.home.length) : path;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

function duration(s) {
  s = Math.round(s);
  return s >= 3600 ? `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`
    : s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`;
}

const when = (ts) => {
  const s = Math.max(Date.now() / 1000 - ts, 0);
  return s < 90 ? "now" : s < 3600 ? `${Math.round(s / 60)}m` : s < 86400 ? `${Math.round(s / 3600)}h`
    : s < 7 * 86400 ? `${Math.round(s / 86400)}d`
      : new Date(ts * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
};
const baseName = (path) => path.split("/").filter(Boolean).pop() || "/";
const effortName = (effort) => ({ xhigh: "Extra high" })[effort] || cap(effort);

function applyTheme(theme = "dark") {
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
}

// A small menu next to what was clicked: [label, action, cls] rows, "-" for a rule, a bare string for a heading.
function closeMenus() {
  document.querySelectorAll(".pop").forEach((p) => { if (p._cleanup) p._cleanup(); p.remove(); });
  document.querySelectorAll("[data-menu].open").forEach((b) => b.classList.remove("open"));
  view.menuFrom?.setAttribute("aria-expanded", "false");
  view.menuFrom = null;
}

function sameMenu(anchor) {
  return view.menuFrom === anchor
    || Boolean(anchor.dataset.menu && anchor.dataset.menu === view.menuFrom?.dataset.menu);
}

function toggleMenuClosed(anchor) {
  if (!document.querySelector(".pop") || !sameMenu(anchor)) return false;
  leaveMenu();
  return true;
}

// Esc out of a menu: back to the button that opened it (or the one drawn in its place since), else the input.
function leaveMenu() {
  const from = view.menuFrom;
  closeMenus();
  const again = from && !from.isConnected && from.dataset.menu
    ? document.querySelector(`[data-menu="${CSS.escape(from.dataset.menu)}"]`) : from;
  // a row's button shows only while the row is hovered or focused: shown for the focus to land, then kept by it
  if (again && again.isConnected) again.classList.add("open");
  if (again && again.isConnected && again.offsetParent !== null) again.focus(); else input.focus();
  if (again) again.classList.remove("open");
}

function watchMenu(pop, anchor) {
  const away = (event) => {
    const trigger = event.target.closest?.("[data-menu]");
    if (pop.contains(event.target) || anchor.contains(event.target) || (trigger && sameMenu(trigger))) return;
    closeMenus();
  };
  const resized = () => {
    if (pop.contains(document.activeElement)) leaveMenu(); else closeMenus();
  };
  pop._cleanup = () => {
    document.removeEventListener("pointerdown", away, true);
    document.removeEventListener("focusin", away);
    removeEventListener("resize", resized);
  };
  document.addEventListener("pointerdown", away, true);
  document.addEventListener("focusin", away);
  addEventListener("resize", resized);
}

// A menu grows out of its control: from the side it opened on, at the control's middle.
function growFrom(pop, box, left, below) {
  const x = Math.min(Math.max(box.left + box.width / 2 - left, 0), pop.offsetWidth);
  pop.style.transformOrigin = `${Math.round(x)}px ${below ? "top" : "bottom"}`;
}

function popMenu(anchor, rows, cls = "") {
  if (toggleMenuClosed(anchor)) return;
  closeMenus();
  view.menuFrom = anchor;
  anchor.setAttribute("aria-expanded", "true");
  if (anchor.dataset.menu) anchor.classList.add("open");      // its row's button stays in sight while it is open
  const pop = el("div", `pop ${cls}`.trim());
  for (const row of rows) {
    if (row === "-") { pop.append(el("hr")); continue; }
    if (typeof row === "string") { pop.append(el("div", "sub", row)); continue; }
    const [label, action, cls] = row;
    const button = el("button", cls || "");
    button.append(label);
    button.type = "button";
    button.addEventListener("click", () => { closeMenus(); action(); });
    pop.append(button);
  }
  pop.tabIndex = -1;
  pop.setAttribute("role", "menu");
  pop.querySelectorAll("button").forEach((b) => b.setAttribute("role", "menuitem"));
  let prefix = "", typedAt = 0;
  pop.addEventListener("keydown", (event) => {
    if (composing(event) || event.ctrlKey || event.metaKey || event.altKey) return;
    // Let the browser move from the trigger to its next/previous control after dismissing the menu.
    if (event.key === "Tab") { leaveMenu(); return; }
    const items = [...pop.querySelectorAll('button:not(:disabled)')];
    const at = items.indexOf(document.activeElement);
    if (event.key.length === 1 && event.key.trim()) {
      event.preventDefault();
      const letter = event.key.toLocaleLowerCase(), now = Date.now();
      prefix = now - typedAt < 700 ? prefix + letter : letter;
      typedAt = now;
      if ([...prefix].every((c) => c === letter)) prefix = letter;
      [...items.slice(at + 1), ...items.slice(0, at + 1)].find((b) =>
        (b.querySelector(".menu-label") || b).textContent.trim().toLocaleLowerCase().startsWith(prefix))?.focus();
    } else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1
        : (at + (event.key === "ArrowDown" ? 1 : items.length - 1)
           + (at < 0 && event.key === "ArrowUp" ? 1 : 0)) % items.length;
      items[next]?.focus();
    }
  });
  document.body.append(pop);
  setTimeout(() => { if (pop.isConnected) pop.focus({ preventScroll: true }); });
  const box = anchor.getBoundingClientRect();
  const left = Math.min(Math.max(box.right - pop.offsetWidth, 8), innerWidth - pop.offsetWidth - 8);
  const below = box.bottom + 6 + pop.offsetHeight < innerHeight;
  pop.style.left = `${left}px`;
  pop.style.top = `${below ? box.bottom + 6 : Math.max(box.top - pop.offsetHeight - 6, 8)}px`;
  growFrom(pop, box, left, below);
  watchMenu(pop, anchor);
  return pop;
}

// ---- dialogs ------------------------------------------------------------------------------------------------------
const dialog = $("dialog");
let dialogResolve = null;
// A dismissal is a click on the backdrop, not a drag that happens to end there.
function dismissOnOutside(box, done) {
  let down = null;
  const outside = (event) => {
    if (!box.open || [...document.querySelectorAll("dialog[open]")].at(-1) !== box) return false;
    if (box.classList.contains("picture")) {
      return !event.target.closest("img,button,a,input,select,textarea,.picture-controls");
    }
    if (event.target !== box) return false;
    const r = box.getBoundingClientRect();
    return event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom;
  };
  const start = (event) => {
    down = event.button === 0 && outside(event) ? { id: event.pointerId, x: event.clientX, y: event.clientY } : null;
  };
  const finish = (event) => {
    const dismiss = down && down.id === event.pointerId && outside(event)
      && Math.hypot(event.clientX - down.x, event.clientY - down.y) < 6;
    down = null;
    if (dismiss) { event.preventDefault(); event.stopPropagation(); done(null); }
  };
  const cancel = () => { down = null; };
  box.addEventListener("pointerdown", start);
  box.addEventListener("pointerup", finish);
  box.addEventListener("pointercancel", cancel);
  return () => {
    box.removeEventListener("pointerdown", start);
    box.removeEventListener("pointerup", finish);
    box.removeEventListener("pointercancel", cancel);
  };
}

function openDialog(build, cls = "") {
  if (document.querySelector(".pop")) leaveMenu();
  // Settings stays open under a question it asks (remove this? which name?): that one gets a dialog of its own,
  // on top, and the settings page is there as it was when it is answered.
  if (dialog.open && dialog.classList.contains("settings") && !cls.includes("settings")) {
    return stackedDialog(build, cls);
  }
  if (dialog.open) {                                  // never throw InvalidStateError on nested/repeated open
    const prev = dialogResolve;
    dialogResolve = null;
    dialog.close();
    if (prev) prev(null);
  }
  return new Promise((resolve) => {
    dialog.className = cls;
    dialog.onkeydown = null;
    dialog.removeAttribute("aria-label");
    dialog.removeAttribute("aria-labelledby");
    dialog.replaceChildren();
    let settled = false, cleanOutside = () => {};
    const done = (value) => {
      if (settled) return;
      settled = true;
      cleanOutside();
      dialog.removeEventListener("close", closed);
      if (dialogResolve === done) dialogResolve = null;
      document.querySelectorAll("dialog.stacked[open]").forEach(box => box.close());
      if (dialog.open) dialog.close();
      resolve(value);
      setTimeout(() => {                              // back to the message, unless what was chosen moved it
        if (!dialog.open && (!document.activeElement || document.activeElement === document.body)) input.focus();
      });
    };
    // Native menu commands and callers can close the element without using this dialog's buttons.
    const closed = () => { if (!dialog.open) done(null); };
    dialog.addEventListener("close", closed);
    dialogResolve = done;
    build(dialog, done);
    dialog.oncancel = cancelling(dialog, done);
    cleanOutside = dismissOnOutside(dialog, done);
    dialog.showModal();
    dialog.focus();                                   // not its first button: nothing is chosen until the person does
  });
}

function cancelling(box, done) {
  return (event) => {
    event.preventDefault();
    const field = document.activeElement;
    // a key half pasted into a field: Esc leaves the field, a second Esc the dialog
    if (field && box.contains(field) && field.tagName === "INPUT" && field.value
        && ["text", "password", "search", "email", "url", "tel", "number"].includes(field.type)) {
      field.blur(); return;
    }
    done(null);
  };
}

function stackedDialog(build, cls) {
  document.querySelector("dialog.stacked")?.close();
  const box = el("dialog", `${cls} stacked`.trim());
  box.tabIndex = -1;
  document.body.append(box);
  return new Promise((resolve) => {
    let settled = false, cleanOutside = () => {};
    const done = (value) => {
      if (settled) return;
      settled = true;
      cleanOutside();
      if (box.open) box.close();
      box.remove();
      resolve(value);
    };
    box.addEventListener("close", () => done(null));
    build(box, done);
    box.oncancel = cancelling(box, done);
    cleanOutside = dismissOnOutside(box, done);
    box.showModal();
    box.focus();
  });
}

function choose(title, text, options) {
  return openDialog((box, done) => {
    box.append(el("h2", "", title));
    if (text) box.append(typeof text === "string" ? el("p", "", text) : text);
    const list = el("div", "choices");
    for (const option of options) {
      const button = el("button", option.current ? "current" : "", option.label);
      button.type = "button";
      if (option.detail) button.append(el("small", "", option.detail));
      button.addEventListener("click", () => done(option.value));
      list.append(button);
    }
    box.append(list);
  });
}

function askText(title, text, value = "", { secret = false, action = "OK" } = {}) {
  return openDialog((box, done) => {
    const form = el("form");
    const input = el("input");
    input.type = secret ? "password" : "text";
    input.value = value;
    input.autocomplete = "off";
    input.spellcheck = false;
    const row = el("div", "row");
    const cancel = el("button", "btn", "Cancel"), ok = el("button", "btn ink", action);
    cancel.type = "button";
    cancel.addEventListener("click", () => done(null));
    row.append(cancel, ok);
    form.append(el("h2", "", title), el("p", "", text), input, row);
    form.addEventListener("submit", (event) => { event.preventDefault(); done(input.value.trim() || null); });
    box.append(form);
    setTimeout(() => input.select());
  });
}

function confirmDialog(title, text, action, { danger = false, extra = null } = {}) {
  return openDialog((box, done) => {
    box.append(el("h2", "", title), el("p", "", text));
    if (extra) box.append(extra);
    const row = el("div", "row");
    const cancel = el("button", "btn", "Cancel"), ok = el("button", danger ? "btn danger" : "btn ink", action);
    cancel.addEventListener("click", () => done(false));
    ok.addEventListener("click", () => done(true));
    row.append(cancel, ok);
    box.append(row);
  });
}

// ---- the conversation ---------------------------------------------------------------------------------------------
const log = $("log");
// Following the newest lines until the person scrolls up, by any amount; back at the bottom, following again.
const fromBottom = () => log.scrollHeight - log.scrollTop - log.clientHeight;
const nearBottom = () => view.stuck !== false;
const syncLatest = () => {
  const b = $("latest");
  if (b) {
    b.hidden = (nearBottom() && fromBottom() < 140) || !view.session;
    b.textContent = view.unseenContent ? "New content · Back to latest ↓" : "Back to latest ↓";
  }
};
let lastScrollTop = 0;                                // where the page last put it, or the person did
const toBottom = () => {
  view.stuck = true;
  view.unseenContent = false;
  log.scrollTop = log.scrollHeight;
  lastScrollTop = log.scrollTop;
  syncLatest();
};
function followScroll() {
  if (log.scrollTop < lastScrollTop - 1) view.stuck = fromBottom() < 8;      // up: let go, unless at the bottom
  else if (fromBottom() < 24) { view.stuck = true; view.unseenContent = false; }
  lastScrollTop = log.scrollTop;
  syncLatest();
}

function add(node, where) {
  if (!node.dataset.seq) node.dataset.seq = String(view.seq = (view.seq || 0) + 1);   // the order things came in
  const stick = nearBottom();
  const parent = where || log;
  // while the model works its line stays last, at the foot of the turn: what comes in goes in above it
  const line = parent === log ? view.working || (log.lastElementChild?.matches(".turn.live") ? log.lastElementChild
    : null) : null;
  if (line && line !== node) log.insertBefore(node, line); else parent.appendChild(node);
  if (stick) toBottom(); else syncLatest();
  return node;
}

// A first line as a title, as the server makes one (session.clip_title): ended at a word, with an ellipsis, instead
// of cut in the middle of one until the server's comes.
function clipTitle(text, limit = 80) {
  const line = String(text || "").trim().split("\n")[0];
  if (line.length <= limit) return line;
  const cut = line.slice(0, limit - 1), space = cut.lastIndexOf(" ");
  return (space > limit / 2 ? cut.slice(0, space) : cut).replace(/[\s,.;:!?-]+$/, "") + "…";
}

const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// what just came in settles into place, once; history read back is simply there
function freshly(node) {
  node.classList.add("fresh");
  setTimeout(() => node.classList.remove("fresh"), 450);
}

function scheduleRender() {
  if (view.pendingRender) return;
  view.pendingRender = true;
  requestAnimationFrame(() => {
    view.pendingRender = false;
    const stick = nearBottom();
    if (stick) toBottom(); else syncLatest();
  });
}

/* What the model writes is shown at a pace a person can read, not in the bursts it arrives in: a steady flow of a
   few characters a frame, a little behind the stream. The further behind, the faster it goes (it catches up in about
   PACE.catchup seconds), within a floor and a ceiling, so a long burst neither crawls nor lands all at once. A block
   that has ended keeps flowing to its end before it is finished off. Read back, or with reduced motion, it is simply
   there. */
const PACE = { min: 45, max: 900, catchup: 1.2 };     // characters a second; seconds
let pacer = 0, pacedAt = 0;

function paced(node, draw, end) {
  const p = { node, draw, end, raw: "", shown: 0, drawn: 0, budget: 0, closed: false };
  view.paced.add(p);
  return p;
}

function feed(p, delta) {
  p.closed = false;
  view.paced.add(p);
  p.raw += delta;
  if (view.replaying || calm()) p.shown = p.raw.length;
  pace();
}

// *now*: shown in full at once, as when a reply is stopped
function closePaced(p, now = false) {
  p.closed = true;
  if (now || view.replaying || calm()) {
    view.paced.delete(p);
    p.shown = p.drawn = p.raw.length;
    p.end();
  } else pace();
}

function pace() {
  if (!pacer) pacer = requestAnimationFrame(paceFrame);
}

function paceFrame(now) {
  pacer = 0;
  // a frame long in coming (a tab in the background) does not turn into a burst
  const dt = pacedAt ? Math.min(now - pacedAt, 100) : 1000 / 60;
  pacedAt = now;
  const stick = nearBottom();
  const picked = getSelection();
  let more = false;
  for (const p of [...view.paced]) {
    if (!p.node.isConnected) { view.paced.delete(p); continue; }
    const behind = p.raw.length - p.shown;
    if (!picked.isCollapsed && p.node.contains(picked.anchorNode)) { more ||= behind > 0 || p.closed; continue; }
    if (behind > 0 && (view.replaying || calm() || p.node.closest("details:not([open])"))) p.shown = p.raw.length;
    else if (behind > 0) {
      p.budget += Math.min(PACE.max, Math.max(PACE.min, behind / PACE.catchup)) * dt / 1000;
      const step = Math.floor(p.budget);
      p.budget -= step;
      let next = Math.min(p.shown + step, p.raw.length);
      if (next < p.raw.length && /[\uD800-\uDBFF]/.test(p.raw[next - 1])) next += 1;   // not half a character
      p.shown = next;
    }
    if (p.shown >= p.raw.length && p.closed) {
      view.paced.delete(p);
      p.drawn = p.shown;
      p.end();
      continue;
    }
    if (p.shown !== p.drawn) { p.drawn = p.shown; p.draw(p.raw.slice(0, p.shown)); }
    more ||= p.shown < p.raw.length;
  }
  if (stick) toBottom(); else syncLatest();
  if (more) pace(); else pacedAt = 0;
}

function closeBlocks(now = false) {
  if (view.text) {
    view.text.node.dataset.raw = view.text.raw;       // its copy button has it all while the rest flows in
    closePaced(view.text, now);
  }
  view.text = null;
}

// Group related commands for the work thread, without another disclosure row between the turn and its steps.
function group() {
  if (!view.group) {
    const box = el("details", "work live");
    box.open = true;
    box.append(el("summary"));
    view.group = add(box);
  }
  return view.group;
}

function endGroup() {
  const box = view.group;
  view.group = null;
  if (!box) return;
  box.classList.remove("live");
  const plain = !box.classList.contains("cmds") || box.classList.contains("mine");
  box.classList.toggle("plain", plain);
  if (plain) box.open = true;                         // else it stays as the person left it
}

function step(kind, cls) {
  const box = el("details", `step ${cls || ""}`);
  box.dataset.kind = kind;
  return add(box, group());
}

function toolDescription(args) {
  return typeof args?.description === "string" ? args.description.replace(/\s+/g, " ").trim().slice(0, 120) : "";
}

function liveDescription() {
  return toolDescription(view.tool?.args) || view.workDescription;
}

function liveLabel() {
  return view.state?.stopping ? "Stopping…" : liveDescription() || "Working";
}

function addTool(name, args) {
  const box = step("tool", "running");
  const run = box.parentNode;
  if (!run.classList.contains("cmds")) {
    run.classList.add("cmds");
    run.open = true;
  }
  const summary = el("summary");
  const description = name === "bash" ? toolDescription(args) : "";
  const cmd = el("span", description ? "cmd description" : "cmd");
  if (description) cmd.textContent = description;
  else if (name === "bash") cmd.append(icon("prompt"), String(args.command ?? ""));
  else cmd.textContent = `${name} ${JSON.stringify(args)}`;
  const status = el("span", "status", "running");
  summary.append(cmd, status);
  box.append(summary);
  if (description) {
    box.dataset.description = description;
    summary.title = description;
    // Keep the executed source separate from its human-facing title, never replace or abbreviate it.
    const source = el("pre", "raw-command", String(args.command ?? ""));
    source.tabIndex = 0;
    source.setAttribute("aria-label", "Bash command");
    box.append(source);
  }
  const output = el("pre", "tool-output");
  output.tabIndex = 0;
  output.setAttribute("aria-label", "Command output");
  box.append(output);
  box.open = !description;
  return { box, output, status, args, command: String(args.command ?? name), started: Date.now(), live: "" };
}

function endTool(tool, data) {
  tool.box.classList.remove("running");
  const stopped = data.status === "stopped";
  tool.box.classList.toggle("stopped", stopped);
  tool.box.classList.toggle("failed", data.ok === false && !stopped);
  tool.status.textContent = data.status || "";
  tool.output.textContent = data.output || (data.done === false ? "" : "(no output)");
  tool.box.open = data.ok === false;
}

// A turn that is over keeps its answer in sight. Its commands and context edits fold into one line above the
// answer, which opens on a click. A message the person sent while
// the model worked stays in sight too, so the turn folds in a stretch on each side of it.
const WORK = ".work.cmds:not(.mine), .ctx.own, .ctx.live, .note.viewed, .note.logline";

// *live*: the turn is still going. Its work (commands, context edits) folds into the Working line as it
// comes; what the model says on the way stays in sight above that line, and what it writes after its last command
// below it (it may be the answer). Once the turn is over, everything before the answer folds, in the order it came.
// Notes and questions for the person stay out of the fold.
const seqOf = (n) => Number(n.dataset.seq || Number.MAX_SAFE_INTEGER);

function workBody() {
  const body = el("div", "body");
  body.tabIndex = 0;
  body.setAttribute("role", "region");
  body.setAttribute("aria-label", "Work details");
  return body;
}

function foldRun(nodes, took, live = false) {
  let box = nodes.find((n) => n.matches(".turn.live")) || null;
  const all = [...(box ? box.lastChild.children : []), ...nodes.filter((n) => n !== box)]
    .sort((a, b) => seqOf(a) - seqOf(b));
  const lastOf = (selector) => all.reduce((at, node, i) => (node.matches(selector) ? i : at), -1);
  const work = lastOf(WORK);
  const answer = lastOf(".say:not(.think)");
  const inside = live ? all.filter((n) => n.matches(WORK))
    : work < 0 ? [] : all.slice(0, answer > work ? answer : work + 1)
      .filter((n) => !n.matches(".note:not(.viewed):not(.logline)"));
  if (!live && !inside.length) { box?.remove(); return; }   // a reply and nothing else
  if (!box) {
    box = el("details", "turn");
    box.append(el("summary"), workBody());
  }
  // While the model works, its line stays at the foot of the turn, and what the model says goes in above it as it
  // comes (add). The line used to move below each thing said once a command followed it: a sentence came in under
  // "Working" and a moment later jumped above it. Once the turn is over the line heads it, over its answer.
  const first = nodes.find((n) => n !== box);
  if (live) { if (!box.isConnected || box.nextElementSibling) log.append(box); }
  else if (first && first !== box) first.before(box);
  if (inside.some((node, i) => box.lastChild.children[i] !== node)) box.lastChild.append(...inside);
  // The turn is the only group disclosure; its steps remain individually inspectable.
  for (const run of box.lastChild.children) if (run.matches(".work.cmds")) run.open = true;
  box.classList.toggle("live", live);
  const head = box.firstChild;
  const label = el("span", live ? "shimmer" : "", live ? liveLabel()
    : took >= 1 ? `Worked for ${duration(took)}` : "Worked");
  if (live) {
    label.dataset.label = liveLabel();
    label.classList.toggle("model-status", Boolean(liveDescription() && !view.state?.stopping));
  }
  head.replaceChildren(label);
  const failed = box.querySelectorAll('[data-kind="tool"].failed').length;
  const stopped = box.querySelectorAll('[data-kind="tool"].stopped').length;
  // Failed checks are steps along the way: keep the aggregate quiet until the turn is over.
  if (failed && !live) head.append(el("span", "n", `${failed} failed`));
  if (stopped) head.append(el("span", "n", `${stopped} stopped`));
  if (live) head.append(el("span", "took", view.turnStart ? duration((Date.now() - view.turnStart) / 1000) : ""));
  if (live) drawRetry();
}

// While the model works: the stretch since the person's latest message folds as it grows.
function foldLive() {
  if (view.replaying) return;
  const nodes = [];
  for (let n = log.lastElementChild; n && !n.matches(".you"); n = n.previousElementSibling) {
    if (n.matches(".turn:not(.live)")) return;
    if (n !== view.working) nodes.unshift(n);
  }
  const stick = nearBottom();
  foldRun(nodes, 0, true);
  if (stick) toBottom();
}

// The line a turn's work folds into, there from the moment the model starts: it says the model is working and for
// how long, so nothing else needs to.
function ensureLive() {
  if (view.replaying) return;
  for (let n = log.lastElementChild; n && !n.matches(".you"); n = n.previousElementSibling) {
    if (n.matches(".turn")) return;                   // there already, or the turn is over
  }
  const box = el("details", "turn live");
  box.append(el("summary"), workBody());
  log.appendChild(box);
  foldRun([box], 0, true);
}

// Keep diagnostics outside the folded work so an outage never looks like silent thinking.
function drawRetry() {
  clearTimeout(view.retryTimer);
  const heads = log.querySelectorAll(".turn.live > summary");
  const head = heads[heads.length - 1];
  head?.querySelector(".retry")?.remove();
  let box = log.querySelector(".retry-status");
  if (!view.retry) { box?.remove(); return; }
  const r = view.retry;
  const left = Math.max(0, Math.ceil((r.until - Date.now()) / 1000));
  const label = r.waiting_for_network ? "Waiting for network" : r.layer === "request" ? "Retrying request"
    : r.layer === "empty" ? "Retrying empty reply" : "Reconnecting";
  const count = r.max_retries == null ? "" : ` ${r.attempt}/${r.max_retries}`;
  if (head) head.append(el("span", "retry", label + count));
  if (!box) {
    box = el("div", "retry-status");
    const title = el("div", "retry-title");
    const label = el("span", "retry-label");
    label.setAttribute("role", "status");
    title.append(label, el("span", "retry-count"), el("span", "retry-countdown"));
    const stopButton = el("button", "link", "Stop");
    stopButton.type = "button";
    stopButton.addEventListener("click", () => stop());
    title.append(stopButton);
    box.append(title, el("div", "diagnostic"));
    add(box);
  }
  const name = box.querySelector(".retry-label");
  if (name.textContent !== label) name.textContent = label;
  box.querySelector(".retry-count").textContent = count;
  box.querySelector(".retry-countdown").textContent = left ? `Retrying in ${left}s` : "Retrying now";
  const reason = r.status ? `HTTP ${r.status}` : r.reason || "";
  box.querySelector(".diagnostic").textContent = reason + (r.detail && r.detail !== reason ? `: ${r.detail}` : "");
  if (left) view.retryTimer = setTimeout(() => { if (view.retry === r) drawRetry(); }, 1000);
}

function rollbackCall() {
  // Nodes may already be closed and moved into a folded turn; retain their identities until the call succeeds.
  for (const node of view.callNodes || []) { clearTimeout(node._renderTimer); node.remove(); }
  view.callNodes = new Set();
  if (view.text) view.text.node.remove();
  view.text = null;
}

function retryState(ev) {
  view.retry = { ...ev, attempt: ev.attempt || 1,
    until: ev.retry_at ? ev.retry_at * 1000 : Date.now() + (ev.wait_s || 0) * 1000 };
  ensureLive();
  drawRetry();
}

function transportNotice(ev) {
  if (!log.querySelector(".transport-warning")) {
    const note = el("div", "note transport-warning");
    note.append(el("span", "", ev.message), el("div", "diagnostic", ev.detail || ""));
    add(note);
  }
}



// A turn that ends settles instead of jumping: what the model said on the way folds into the turn's line, and what
// stays in sight (the answer, a note under it) glides up to where it now is. Positions are taken before the change
// and after it, and each is moved from the old to the new (the FLIP way).
function settle(change) {
  if (view.replaying || document.hidden || calm()) {
    change();
    return;
  }
  const kept = [...log.children].slice(-12).filter((n) => !n.matches(".you"));
  const before = new Map(kept.map((n) => [n, n.getBoundingClientRect().top]));
  change();
  for (const [node, top] of before) {
    if (node.parentNode !== log) continue;            // folded away into the turn's line
    const dy = top - node.getBoundingClientRect().top;
    if (Math.abs(dy) < 1) continue;
    // the turn's line goes from the foot of the turn to its head: it fades in there, instead of sliding up past the
    // answer; what stays in sight moves to its place
    if (node.matches(".turn")) node.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 260, easing: "ease-out" });
    else node.animate([{ transform: `translateY(${dy}px)` }, { transform: "none" }],
                      { duration: 340, easing: "cubic-bezier(.2, .8, .2, 1)" });
  }
}

// *end*: when the turn's last event happened.
function foldTurn(end = view.clock) {
  const stick = nearBottom();
  const anchor = view.replaying ? null : log.lastElementChild;
  const top = anchor ? anchor.getBoundingClientRect().top : 0;
  const finished = end;
  let nodes = [];
  let last = null;                                    // the nodes after the turn's last message from the person
  let start = null;                                   // the message that started the turn
  for (let n = log.lastElementChild; n && !n.matches(".turn:not(.live)"); n = n.previousElementSibling) {
    if (n === view.working) continue;
    if (!n.matches(".you")) { nodes.unshift(n); continue; }
    last = last || nodes;
    foldRun(nodes, (end - Number(n.dataset.at)) / 1000);
    if (!n.matches(".queued")) { start = n; break; }
    end = Number(n.dataset.at);
    nodes = [];
  }
  // the turn's answer is what it said last, if nothing came after it (not folded away with the work)
  const answer = start && last && [...last].reverse().find((x) => x.parentNode === log && x.matches(".say:not(.think)"));
  if (answer && !answer.querySelector(".foot")) {
    answerFoot(answer, Number(start.dataset.n), finished);
    // what the turn changed is part of its answer: above the answer's copy and time, not under them
    const changed = answer.nextElementSibling;
    if (changed?.matches(".note") && changed.querySelector(":scope > .chip.files")) {
      changed.classList.add("changed");
      answer.querySelector(":scope > .foot").before(changed);
    }
  }
  if (stick) toBottom();                              // else what the person is reading stays where it is
  else if (anchor) log.scrollTop += anchor.getBoundingClientRect().top - top;
}

function setWorking(on) {
  if (on) view.turnStart = view.turnStart || Date.now();
  else view.turnStart = 0;
  tick();
}

function tick() {
  const titles = log.querySelectorAll(".turn.live > summary > .shimmer");
  const title = titles[titles.length - 1];
  if (title && title.dataset.label !== liveLabel()) {
    title.dataset.label = liveLabel();
    title.classList.toggle("model-status", Boolean(liveDescription() && !view.state?.stopping));
    title.textContent = liveLabel();
  }
  const boxes = log.querySelectorAll(".turn.live > summary > .took");
  const took = boxes[boxes.length - 1];
  if (took && view.turnStart) took.textContent = duration((Date.now() - view.turnStart) / 1000);
  if (view.tool) view.tool.status.textContent = `running · ${duration((Date.now() - view.tool.started) / 1000)}`;
}
setInterval(tick, 1000);
const working = (label) => { view.label = label; tick(); };

const ENDINGS = {
  interrupted: "Stopped",
  stopped_refusal: "The provider's safety classifier stopped this response; nothing from it was kept.",
  context_full: "The conversation no longer fits the model's context window.",
  stopped_usage_limit: "Usage limit reached.",
  stopped_max_turns: "Stopped at the limit of model calls for one turn.",
  stopped_max_cost: "Stopped at this session's cost limit.",
};

function filesChip(ev) {
  const added = ev.files.reduce((n, f) => n + (f.added || 0), 0);
  const deleted = ev.files.reduce((n, f) => n + (f.deleted || 0), 0);
  const chip = el("button", "chip files");
  chip.type = "button";
  chip.append(icon("pencil"), el("span", "", plural(ev.files.length, "file") + " changed"),
              el("span", "plus", `+${added}`), el("span", "minus", `−${deleted}`));
  chip.addEventListener("click", () => showChanges(ev.commit, ev.to));
  return chip;
}

// Recognize the standalone references already stored in conversations, so old messages and other windows
// render identically without changing the model transcript. Prose, commands and code blocks stay verbatim.
function messageFile(token) {
  let path = token;
  if (token.startsWith('"')) {
    try { path = JSON.parse(token); } catch { return null; }
  } else if (/[\s"'`|<>;$]/.test(token)) return null;
  if (typeof path !== "string" || /[\x00-\x1f\x7f]/.test(path)
    || !/^(?:\/(?!\/)|[a-z]:[\\/]|\\\\[^\\]+\\[^\\]+\\)/i.test(path)) return null;
  const name = path.startsWith("/") ? path.split("/").pop() : path.split(/[\\/]/).pop();
  if (!name || !/\.[a-z0-9]{1,12}$/i.test(name)) return null;
  return { name, path };
}
function splitMessageFiles(text) {
  const chunks = String(text || "").split(/(\r?\n[ \t]*\r?\n)/), files = [];
  let fence = null;
  for (let i = 0; i < chunks.length; i += 2) {
    const block = chunks[i], inCode = Boolean(fence);
    for (const line of block.split(/\r?\n/)) {
      const m = line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
      if (!m) continue;
      if (!fence) fence = m[1];
      else if (m[1][0] === fence[0] && m[1].length >= fence.length && !m[2].trim()) fence = null;
    }
    if (inCode || fence || /^(?: {4}|\t)/m.test(block)) continue;
    const source = block.trim(), tokens = [];
    // Sticky matching requires whitespace between complete tokens, without touching spaces inside JSON quotes.
    const token = /(?:"(?:[^"\\]|\\.)*"|[^\s"]+)(?:\s+|$)/gy;
    let match, end = 0;
    while ((match = token.exec(source))) { tokens.push(match[0].trim()); end = token.lastIndex; }
    if (!tokens.length || end !== source.length) continue;
    const refs = tokens.map(messageFile);
    if (refs.some((f) => !f)) continue;
    files.push(...refs);
    chunks[i] = "";
    if (i) chunks[i - 1] = "";
    else if (i + 1 < chunks.length) chunks[i + 1] = "";
  }
  return { text: files.length ? chunks.join("").trim() : String(text || ""), files };
}
function sentFileList(files, remove) {
  const list = el("div", "sent-files");
  list.setAttribute("role", "group");
  list.setAttribute("aria-label", "Attached files");
  for (const [i, file] of files.entries()) {
    const pill = el(remove ? "span" : "button", "sent-file");
    if (!remove) { pill.type = "button"; pill.dataset.file = file.path; }
    pill.title = file.path;
    const type = el("span", "sent-file-type");
    type.innerHTML = fileIcon(file.name);
    pill.append(type, el("span", "sent-file-name file-name", file.name));
    if (remove) {
      const button = el("button", "icon sent-file-remove");
      button.type = "button";
      button.title = "Remove";
      button.setAttribute("aria-label", `Remove ${file.name}`);
      button.append(icon("close"));
      button.addEventListener("click", () => remove(i));
      pill.append(button);
    }
    list.append(pill);
  }
  return list;
}
function userNode(ev) {
  const node = el("div", "you" + (ev.queued ? " queued" : ""));
  if (ev.queued) node.append(el("span", "tag", "Sent while the model worked"));
  const message = splitMessageFiles(ev.text);
  if (message.files.length) {
    node.classList.add("has-files");
    node.append(sentFileList(message.files));
  }
  if (message.text) node.append(el("span", "text", message.text));
  if (ev.pics && ev.pics.length) {
    const pics = el("div", "pics");
    for (const url of ev.pics) { const img = el("img"); img.src = url; img.alt = "attached image"; pics.append(img); }
    pics.addEventListener("click", viewPicture);
    node.append(pics);
  } else if (ev.pictures && ev.pictures.length && view.session) {
    const pics = el("div", "pics");
    for (const name of ev.pictures) {
      const img = el("img");
      img.src = `/api/sessions/${view.session}/images/${name}`;
      img.alt = "attached image";
      img.loading = "lazy";
      pics.append(img);
    }
    pics.addEventListener("click", viewPicture);
    node.append(pics);
  } else if (ev.images) {
    node.append(el("span", "tag", cap(plural(ev.images, "image")) + " attached"));
  }
  // under the message, when the pointer is over it: copy it, or rewind to before it
  const actions = el("div", "acts");
  const action = (name, title, act, cls = "") => {
    const b = el("button", "act " + cls);
    b.type = "button";
    b.title = title;
    b.setAttribute("aria-label", title);
    b.append(icon(name));
    b.addEventListener("click", act);
    actions.append(b);
  };
  action("copy", "Copy", (e) => copy(ev.text, "message copied", e.currentTarget));
  if (ev.n !== undefined) {
    node.dataset.n = ev.n;
    action("rewind", "Go back to before this message", () => rewind(ev.n, ev.text), "back");
  }
  node.append(actions);
  return node;
}

// Keep the session with the click: opening a menu or waiting for the OS must not follow a later session switch.
async function fileAction(sid, path, action) {
  try { await api(`/api/sessions/${sid}/file-action`, { path, action }); }
  catch (err) { toast(err.message); }
}

async function fileMenu(anchor, sid, path, extra = []) {
  try {
    const info = await api(`/api/sessions/${sid}/file-info?path=${encodeURIComponent(path)}`);
    if (view.session !== sid || !anchor.isConnected) return;
    popMenu(anchor, [
      info.name,
      [isImagePath(info.name) || anchor.matches("img.md-img") ? "Preview image" : "Preview in sidebar", () => {
        if (anchor.matches("img.md-img")) viewPicture({ target: anchor });
        else previewFile(sid, path);
      }],
      ...(info.can_open ? [["Open with default app", () => fileAction(sid, path, "open")]] : []),
      ...(info.can_preview ? [["Open in Preview", () => fileAction(sid, path, "preview")]] : []),
      [info.reveal_label, () => fileAction(sid, path, "reveal")],
      ...extra,
      "-",
      ["Download", () => {
        const a = el("a");
        a.href = `/api/sessions/${sid}/download?path=${encodeURIComponent(path)}`;
        a.download = info.name;
        document.body.append(a);
        a.click();
        a.remove();
      }],
      ["Copy path", () => copy(info.path, "file path copied")],
    ]);
  } catch (err) { toast(err.message); }
}

function fileClick(event) {
  const target = event.target.closest("[data-file], img.md-img[data-path]");
  if (!target) return;
  event.preventDefault();
  if (!view.session) { toast("Open a session to use this file."); return; }
  const sid = view.session, path = target.dataset.file || target.dataset.path;
  if (event.type === "contextmenu" || target.classList.contains("file-more")) void fileMenu(target, sid, path);
  else if (target.matches("img.md-img")) viewPicture({ target });
  else previewFile(sid, path);
}

// Every image entry point shares the same fitted, zoomable viewer; documents keep their side-panel tabs.
const isImagePath = (path) => /\.(png|jpe?g|gif|webp)$/i.test(path);
function viewPicture(event) {
  const source = event.target.closest(".image-preview")?.querySelector("img")
    || (event.target.tagName === "IMG" ? event.target : null);
  if (source) showPicture(source.currentSrc || source.src, source.alt);
}

function showPicture(url, title) {
  let cleanup = () => {};
  return openDialog((box, done) => {
    box.setAttribute("aria-label", "Image preview");
    const header = el("div", "picture-header");
    const name = el("span", "picture-name file-name", title);
    name.title = title;
    const controls = el("div", "picture-controls");
    const button = (cls, text, label, action) => {
      const b = el("button", `picture-control ${cls}`, text);
      b.type = "button";
      b.title = label;
      b.setAttribute("aria-label", label);
      b.addEventListener("click", action);
      return b;
    };
    const less = button("picture-zoom-out", "−", "Zoom out", () => zoom(scale / 1.25));
    const more = button("picture-zoom-in", "+", "Zoom in", () => zoom(scale * 1.25));
    const percent = el("span", "picture-scale", "—");
    percent.setAttribute("aria-label", "Zoom level");
    const actual = button("picture-actual", "100%", "Actual size", () => zoom(1));
    const fit = button("picture-fit", "Fit", "Fit to window", () => { fitted = true; x = y = 0; paint(); });
    controls.append(less, percent, more, actual, fit);
    const close = button("icon picture-close", "", "Close", () => done(null));
    close.append(icon("close"));
    header.append(name, controls, close);
    const stage = el("div", "picture-stage");
    stage.title = "Scroll to zoom · Drag to pan · Double-click to fit";
    const img = el("img");
    img.alt = title;
    img.draggable = false;
    stage.append(img);
    box.append(header, stage);

    let scale = 1, x = 0, y = 0, fitted = true, loaded = false, alive = true, pinched = false;
    const pointers = new Map();
    const fitScale = () => Math.min(1, stage.clientWidth / img.naturalWidth, stage.clientHeight / img.naturalHeight);
    const minScale = () => Math.min(.05, fitScale());
    const clamp = (n, low, high) => Math.min(high, Math.max(low, n));
    const paint = () => {
      for (const b of [less, more, actual, fit]) b.disabled = !loaded;
      if (!loaded || !alive || !stage.clientWidth || !stage.clientHeight) return;
      if (fitted) scale = fitScale();
      const width = img.naturalWidth * scale, height = img.naturalHeight * scale;
      const maxX = Math.max(0, (width - stage.clientWidth) / 2);
      const maxY = Math.max(0, (height - stage.clientHeight) / 2);
      x = clamp(x, -maxX, maxX); y = clamp(y, -maxY, maxY);
      img.style.maxWidth = img.style.maxHeight = "none";
      img.style.width = `${width}px`;
      img.style.height = `${height}px`;
      img.style.transform = `translate(${x}px, ${y}px)`;
      stage.classList.toggle("pannable", maxX > 0 || maxY > 0);
      percent.textContent = `${Math.max(1, Math.round(scale * 100))}%`;
      less.disabled = scale <= minScale();
      more.disabled = scale >= 8;
    };
    // Keep the image point under the pointer fixed, including a moving two-finger pinch centre.
    const zoom = (next, cx, cy, dx = 0, dy = 0) => {
      if (!loaded) return;
      const r = stage.getBoundingClientRect();
      const px = cx === undefined ? 0 : cx - r.left - r.width / 2;
      const py = cy === undefined ? 0 : cy - r.top - r.height / 2;
      next = clamp(next, minScale(), 8);
      x = px - (px - x) * next / scale + dx;
      y = py - (py - y) * next / scale + dy;
      scale = next; fitted = false;
      paint();
    };
    stage.addEventListener("wheel", (event) => {
      event.preventDefault();
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? stage.clientHeight : 1;
      const delta = clamp(event.deltaY * unit, -300, 300);
      zoom(scale * Math.exp(-delta * (event.ctrlKey ? .01 : .002)), event.clientX, event.clientY);
    }, { passive: false });
    stage.addEventListener("dblclick", (event) => {
      if (event.target !== img && !stage.classList.contains("pannable")) return;
      event.preventDefault();
      if (fitted) zoom(Math.max(1, scale * 2), event.clientX, event.clientY);
      else { fitted = true; x = y = 0; paint(); }
    });
    const gesture = () => {
      const [a, b = a] = [...pointers.values()];
      return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, distance: Math.hypot(a.x - b.x, a.y - b.y) };
    };
    stage.addEventListener("pointerdown", (event) => {
      if (!loaded || event.button !== 0 || (event.pointerType !== "touch" && !stage.classList.contains("pannable"))) {
        return;
      }
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      stage.setPointerCapture(event.pointerId);
      stage.classList.add("dragging");
      if (pointers.size > 1) { pinched = true; event.stopPropagation(); }
    });
    stage.addEventListener("pointermove", (event) => {
      if (!pointers.has(event.pointerId)) return;
      const before = gesture();
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      const after = gesture(), dx = after.x - before.x, dy = after.y - before.y;
      if (pointers.size > 1 && before.distance > 0) {
        zoom(scale * after.distance / before.distance, before.x, before.y, dx, dy);
      } else { x += dx; y += dy; paint(); }
    });
    const release = (event) => {
      if (!pointers.delete(event.pointerId)) return;
      if (pinched) event.stopPropagation();
      if (!pointers.size) { stage.classList.remove("dragging"); pinched = false; }
    };
    for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) stage.addEventListener(type, release);
    box.onkeydown = (event) => {
      if (composing(event) || event.ctrlKey || event.metaKey || event.altKey || !loaded) return;
      if (["+", "="].includes(event.key)) zoom(scale * 1.25);
      else if (event.key === "-") zoom(scale / 1.25);
      else if (event.key === "0") { fitted = true; x = y = 0; paint(); }
      else if (event.key === "1") zoom(1);
      else if (event.key.startsWith("Arrow") && stage.classList.contains("pannable")) {
        x += event.key === "ArrowLeft" ? 40 : event.key === "ArrowRight" ? -40 : 0;
        y += event.key === "ArrowUp" ? 40 : event.key === "ArrowDown" ? -40 : 0;
        paint();
      } else return;
      event.preventDefault(); event.stopPropagation();
    };
    img.addEventListener("load", () => {
      if (!alive) return;
      loaded = true; paint();
    }, { once: true });
    img.addEventListener("error", () => {
      if (alive) stage.replaceChildren(el("p", "picture-error", "Could not load this image."));
    }, { once: true });
    const resize = new ResizeObserver(paint);
    resize.observe(stage);
    cleanup = () => { alive = false; resize.disconnect(); pointers.clear(); };
    paint();
    img.src = url;
  }, "picture").finally(() => cleanup());
}

function bindReplyImages(node) {
  for (const img of node.querySelectorAll("img.md-img:not([src])")) {
    if (!view.session) { img.replaceWith(img.alt || img.dataset.path); continue; }
    img.loading = "lazy";
    img.title = img.dataset.path;
    img.tabIndex = 0;
    img.setAttribute("role", "button");
    img.setAttribute("aria-label", `Preview ${img.alt || baseName(img.dataset.path)}`);
    img.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); img.click(); }
    });
    img.addEventListener("error", () => {
      const fallback = el("code", "md-img-error", img.dataset.path);
      fallback.dataset.path = img.dataset.path;
      fallback.dataset.alt = img.alt;
      img.replaceWith(fallback);
    }, { once: true });
    img.src = `/api/sessions/${view.session}/file?path=${encodeURIComponent(img.dataset.path)}`;
  }
}

function fillSay(node, text) {
  renderMarkdown(node, text);
  node.dataset.raw = text;
  node.querySelector(":scope > .copy-all")?.remove();
  const button = el("button", "copy-all act");
  button.type = "button";
  button.title = "Copy reply";
  button.setAttribute("aria-label", "Copy reply");
  button.append(icon("copy"));
  button.addEventListener("click", () => copy(text, "reply copied", button));
  node.prepend(button);
  return node;
}
const sayNode = (text, cls = "say") => fillSay(el("div", cls), text);

function clockTime(ms) {
  const d = new Date(ms);
  const options = { hour: "2-digit", minute: "2-digit" };
  return d.toDateString() === new Date().toDateString() ? d.toLocaleTimeString([], options)
    : d.toLocaleString([], { month: "short", day: "numeric", ...options });
}

// Under a turn's answer: copy it, branch the conversation from here into a new chat, and when the turn ended.
function answerFoot(node, n, ended) {
  node.classList.add("final");
  const foot = el("div", "foot");
  const button = (name, title, act) => {
    const b = el("button", "act");
    b.type = "button";
    b.title = title;
    b.setAttribute("aria-label", title);
    b.append(icon(name));
    b.addEventListener("click", act);
    foot.append(b);
  };
  button("copy", "Copy", (e) => copy(node.dataset.raw || "", "reply copied", e.currentTarget));
  if (Number.isInteger(n) && n >= 0) button("branch", "Branch in new chat", () => branch(n));
  if (ended > 0) {
    const time = el("time", "", clockTime(ended));
    time.dateTime = new Date(ended).toISOString();
    time.title = new Date(ended).toLocaleString();
    foot.append(time);
  }
  node.append(foot);
}

function contextLine(what, note, cls = "") {
  const live = cls === "live";
  const line = el("div", `ctx ${cls}`);
  const words = el("span", "what");
  words.append(el("span", live ? "shimmer" : "", what));
  if (note) words.append(el("span", "n", note));
  line.append(words);
  return line;
}

// Whether the model works on this session: here, or in another Freehand process (the terminal, another window).
const atWork = (state) => Boolean(state && (state.busy || state.elsewhere));

const FOLDS_LIVE = new Set(["model_call", "tool_start", "tool_end", "context_edit"]);

const CALL_THROUGH = new Set(["reasoning", "text", "tool_start", "assistant", "context_edit", "turn_end", "interrupt",
  "retry_end", "transport_fallback"]);

function show(ev) {
  if (ev.type === "user") {
    // History and a live echo can name the same message; identical text in another turn is still a new one.
    const key = !ev.queued && Number.isSafeInteger(ev.n) ? `turn:${ev.n}`
      : Number.isSafeInteger(ev.seq) ? `event:${ev.seq}` : null;
    if (key !== null) {
      if (view.userMessages.has(key)) return;
      view.userMessages.add(key);
    }
  }
  if (!view.replaying && !nearBottom() && (ev.delta || ev.text || ev.type.startsWith("tool_"))
      && ["text", "assistant", "user", "tool_start", "tool_end", "tool_output", "reasoning"].includes(ev.type)) {
    view.unseenContent = true;
    syncLatest();
  }
  if (view.retry && CALL_THROUGH.has(ev.type)) { view.retry = null; drawRetry(); }
  showEvent(ev);
  const busy = atWork(view.state);
  if ((ev.type === "user" || ev.type === "model_call") && (busy || ev.type === "model_call")) ensureLive();
  if (FOLDS_LIVE.has(ev.type) && busy) foldLive();
}

function showEvent(ev) {
  if (view.editing && !["tool_output", "tool_end", "context_edit"].includes(ev.type)) {
    view.editing.remove();                            // the command did not edit the context after all
    view.editing = null;
  }
  const before = view.clock;                        // when the turn before a message from the person ended
  // when this happened: now, or, for a session read back from its journal, when the journal says
  if (ev.at) view.clock = ev.at * 1000; else if (!view.replaying) view.clock = Date.now();
  switch (ev.type) {
    case "deleted":                                   // in another tab or window
      if (view.deleting === view.session) break;
      toast("this session was deleted (moved to Freehand's trash folder)");
      clearSession();
      loadOverview().catch(() => {});
      break;
    case "suggestion":
      if (!view.replaying) window.freehandSuggestions?.display(ev);
      break;
    case "hello":
    case "idle":
      setState(ev.state);
      if (!ev.state?.retry) { view.retry = null; drawRetry(); }
      if (ev.state?.retry && atWork(ev.state)) retryState(ev.state.retry);
      if (ev.state?.transport_notice && atWork(ev.state)) transportNotice(ev.state.transport_notice);
      if (ev.type === "idle") { loadOverview().catch(() => {}); refreshChanged(); }
      if (ev.problem) notice(ev.problem);           // a model chosen mid-turn that could not be set
      break;
    case "user":
      log.querySelector(".welcome")?.remove();
      closeBlocks();
      endGroup();
      if (!view.replaying) removeWaiting(ev);
      if (view.sentPics && !ev.queued && !ev.pics) { ev = { ...ev, pics: view.sentPics }; view.sentPics = null; }
      if (!ev.queued) {
        foldTurn(before);
        view.workDescription = "";
      }
      if (!ev.queued && !view.replaying && view.state && !view.state.busy) {   // sent from another tab
        view.turnStart = Date.now();
        setState({ ...view.state, busy: true, stopping: false });
      }
      if (!ev.queued) {                               // the one "Try again" sends, and only the newest failure has it
        view.asked = { n: ev.n, text: ev.text };
        log.querySelectorAll(".again").forEach((b) => b.remove());
        if (!view.replaying) setChanges(null);        // a new message: nothing has changed since it yet
      }
      view.sent.push(ev.text);
      const mine = add(userNode(ev));
      mine.dataset.at = view.clock;
      if (!view.replaying) {                          // just sent: it settles into place; history is simply there
        mine.classList.add("fresh");
        setTimeout(() => mine.classList.remove("fresh"), 400);
      }
      if (view.state && !view.state.title && !$("title").isContentEditable) {
        $("title").textContent = clipTitle(ev.text);
      }
      toBottom();
      break;
    case "returned": {
      if (view.replaying) break;
      restoreUserMessage(ev.texts.join("\n\n"));
      view.images.push(...(ev.images || []).map((image) => ({
        ...image, url: image.url || `data:image/png;base64,${image.data}`,
      })));
      drawThumbs();
      for (const text of ev.texts) {
        const i = view.waiting.findIndex((n) => n.dataset.text === text);
        if (i !== -1) view.waiting.splice(i, 1)[0].remove();
      }
      syncOutbox();
      notice("Queued messages were not sent; they are back in the input.");
      break;
    }
    case "queue_changed":
      if (!view.replaying) setState(ev.state);
      break;
    case "unqueued":
      if (ev.state) setState(ev.state); else removeWaiting(ev);
      break;
    case "shared":
      closeBlocks();
      endGroup();
      add(el("div", "note", "Shared with the model: " + (ev.text.split("\n")[1] || ev.text.split("\n")[0])));
      break;
    case "title":                                     // named after its first exchange
      if (document.activeElement !== $("title")) setState({ ...view.state, title: ev.title });
      loadOverview().catch(() => {});
      break;
    case "shell_start":
      if (view.replaying) break;
      view.shelling = ev.command;
      notice(`Running ${ev.command.split("\n")[0].slice(0, 80)} in your shell · Esc stops it`);
      break;
    case "shell": {
      if (view.shelling) { view.shelling = null; notice(""); }
      closeBlocks();
      const tool = addTool("bash", { command: ev.command });
      tool.box.classList.add("shell");
      endTool(tool, { ok: ev.rc === 0, status: ev.rc === 0 ? "you ran this" : `you ran this · exit ${ev.rc}`,
                      output: ev.output });
      tool.box.open = true;
      tool.box.append(el("div", "shared", ev.shared ? "The model sees this with your next message"
        : "Not shared with the model"));
      view.group.classList.add("mine");               // the person's own command: no summary line over it
      endGroup();
      toBottom();
      break;
    }
    case "model_call":
      view.callNodes = new Set();
      view.retry = null;
      drawRetry();
      // the message is on disk by now (the request is being made), so the sidebar can list and order it
      if (view.relist) { view.relist = false; loadOverview().catch(() => {}); }
      closeBlocks();
      working("thinking");
      break;
    case "text":
      if (!view.text) {
        endGroup();
        const node = add(el("div", "say"));
        view.text = paced(node, (raw) => renderMarkdown(node, raw), () => fillSay(node, node.dataset.raw));
        view.callNodes?.add(node);
        if (!view.replaying) freshly(node);           // it comes in softly, then grows as it is written
      }
      feed(view.text, ev.delta);
      working("writing");
      break;
    case "assistant":
      closeBlocks();
      endGroup();
      add(sayNode(ev.text, ev.cut ? "say cut" : "say"));
      break;
    case "reasoning":
    case "thought":
      // Work is described by tool titles; keep reasoning in session data, not in the conversation UI.
      break;
    case "block_end":
      // Providers can split one reply across text items, even inside a Markdown fence.
      // Finish the pacing, but let the next text item resume the same Markdown source and node.
      if (view.text) {
        view.text.node.dataset.raw = view.text.raw;
        closePaced(view.text);
      }
      break;
    case "tool_start":
      view.callNodes = new Set();
      closeBlocks();
      view.tool = addTool(ev.name, ev.args);
      // Fast commands finish before the next status tick; keep their purpose through the following model call.
      view.workDescription = toolDescription(ev.args) || view.workDescription;
      working(toolDescription(ev.args) || "working");
      // The model edits its context with a command like any other, and the edit is only known once the command
      // has ended. A command that names the transcript is the best sign of one under way; if it was only a look,
      // the line goes away again.
      if (/transcript\.json/.test(view.tool.command)) {
        endGroup();
        view.editing = add(contextLine("The model is editing its context", "", "live"));
      }
      break;
    case "tool_output":
      if (view.tool) {
        const output = view.tool.output;
        const follow = output.scrollHeight - output.clientHeight - output.scrollTop < 24;
        view.tool.live = (view.tool.live + ev.delta).slice(-6000);
        output.textContent = view.tool.live;
        if (follow) output.scrollTop = output.scrollHeight;
      }
      break;
    case "tool_end":
      if (view.tool) endTool(view.tool, ev);
      view.tool = null;
      working("thinking");
      if (!view.replaying) refreshChangedSoon();      // workspace overview follows files changed by commands
      break;
    case "tool":
      closeBlocks();
      view.workDescription = toolDescription(ev.args) || view.workDescription;
      endTool(addTool(ev.name, ev.args), ev);
      break;
    case "compaction_start":
      closeBlocks();
      add(el("div", "note", "Compacting context…"));
      break;
    case "compaction":
      closeBlocks();
      endGroup();
      add(el("div", "note", ev.note));
      if (ev.state) setState(ev.state);
      break;
    case "context_edit": {
      closeBlocks();
      endGroup();
      if (ev.viewed) {
        add(el("div", "note viewed", `The model looked at ${ev.note}`));
      } else {
        const line = ev.you ? contextLine("You edited the context", ev.note)
          : contextLine("The model edited its context", ev.note, "own");
        if (view.editing) {                           // in its place, and in its place in the order of things
          line.dataset.seq = view.editing.dataset.seq;
          view.editing.replaceWith(line);
        } else add(line);
      }
      if (view.editing) view.editing.remove();
      view.editing = null;
      if (ev.state) setState(ev.state);
      break;
    }
    case "finish":
      closeBlocks();
      endGroup();
      if (ev.summary.trim()) add(sayNode(ev.summary, "say finish"));
      break;
    case "changes":
      closeBlocks();
      endGroup();
      add(el("div", "note")).append(filesChip(ev));
      if (!view.replaying) refreshChanged();
      break;
    case "external": {                                // another Freehand process works on this session
      if (view.replaying) break;
      const top = log.scrollTop, stick = nearBottom();
      drawHistory(ev.history, atWork(ev.state));
      setState(ev.state);
      if (!stick) { view.stuck = false; log.scrollTop = top; syncLatest(); }   // where the person was reading
      // "send it once that turn is done": it is done, and the note would stay to say otherwise
      if (!ev.state.elsewhere && $("notice").textContent.includes("another Freehand window or terminal")) notice("");
      refreshChanged();
      loadOverview().catch(() => {});
      if (ev.done) {
        announce("The model is done.");
        ended(view.session, view.state && view.state.title, "The model is done.");
      }
      break;
    }
    case "flags":                                     // pinned or archived in another tab
      setState(ev.state);
      break;
    case "interrupt":
      closeBlocks();
      endGroup();
      add(el("div", "receipt", "Stopped"));
      break;
    case "stopping":
      setStopping(true);
      break;
    case "retry":
      rollbackCall();
      retryState(ev);
      working("thinking");
      break;
    case "retry_end":
      break;
    case "transport_fallback":
      rollbackCall();
      transportNotice(ev);
      working("thinking");
      break;
    case "turn_end": {
      if (ev.state && !view.replaying) setState(ev.state);
      if (["error", "stopped_usage_limit", "stopped_refusal", "context_full"].includes(ev.status)) rollbackCall();
      view.callNodes = new Set();
      const cut = ev.status === "interrupted" && view.text && !view.replaying ? view.text.node : null;
      closeBlocks(Boolean(cut));                      // stopped: what it had is there at once, not still flowing
      if (cut) {                                      // what it had written stays in the conversation, for it too
        cut.classList.add("cut");
        cut.after(el("div", "note", ev.kept ? "Stopped mid-reply: the model has what it wrote so far."
          : "Stopped mid-reply: the model does not keep this part, and it is gone on a reload."));
      }
      if (view.tool) { endTool(view.tool, { ok: false, status: "stopped", output: view.tool.live }); view.tool = null; }
      endGroup();
      const good = ev.status === "replied" || ev.status === "done";
      if (!Array.isArray(view.state?.queued_messages)) {
        view.waiting = view.waiting.filter((note) => {
          if (good && note.dataset.mode === "queue") return true;
          note.remove();
          return false;
        });
      }
      syncOutbox();
      settle(foldTurn);
      view.workDescription = "";
      const text = good ? "" : ev.summary || ENDINGS[ev.status] || "The turn failed.";
      if (text) {
        const receipt = add(withLinks(el("div", "receipt " + (ev.status === "interrupted" ? "" : "err")), text));
        if (ev.status === "error" && view.asked) {      // as ChatGPT has it: the same message once more
          const again = el("button", "link again", "Try again");
          again.type = "button";
          again.title = "Rewind the conversation to before your last message and send it again";
          const { n, text: asked } = view.asked;
          again.addEventListener("click", () => tryAgain(n, asked));
          receipt.append(again);
        }
      }
      if (ev.not_sent && ev.not_sent.length) {
        const back = !view.replaying && ev.give_back && ev.give_back.length;
        add(el("div", "note", "Not sent: " + ev.not_sent.join(" / ") + (back ? " · back in the input" : "")));
        if (back) {
          restoreUserMessage(ev.give_back.join("\n\n"));
          view.images.push(...(ev.returned_images || []));
          drawThumbs();
        }
      }
      if (!view.replaying) {
        announce(good ? "The model is done." : text);
        ended(view.session, view.state && view.state.title, good ? "The model is done." : text);
      }
      break;
    }
    default:
      break;
  }
}

// A turn ended in session *id*: while the person is elsewhere the Dock (or taskbar) says so, and with notifications
// on, the system does; a click on it brings the window up on that session.
function ended(id, title, body) {
  const away = document.hidden || !document.hasFocus();
  if (away && desktop && desktop.attention) desktop.attention();
  if (view.notify !== "system") return;
  if (!away) {                                        // in sight: only one the person is not looking at is said
    if (id !== view.session) {
      toast(`“${title || "a session"}” is done`, ["Open", () => guard(openSession)(id)], "done");
    }
    return;
  }
  if (desktop && desktop.notify) {                    // the app's own card (desktop/notice.js), in the page's look
    desktop.notify(title || "Freehand", body, id, { ok: body === "The model is done.",
      dark: getComputedStyle(document.documentElement).colorScheme === "dark", lang: document.documentElement.lang });
    return;
  }
  if (!window.Notification || Notification.permission !== "granted") return;
  try {
    const note = new Notification(title || "Freehand", { body, tag: `freehand-${id}` });
    note.onclick = () => {
      window.focus();
      if (desktop && desktop.focus) desktop.focus();
      note.close();
      if (id && id !== view.session) guard(openSession)(id);
    };
  } catch { /* a browser that only shows them from a service worker */ }
}

// An error often names the page that fixes it (credits, keys, status): its links can be followed.
function withLinks(node, text) {
  for (const [i, part] of text.split(/(https?:\/\/[^\s<>"']+[^\s<>"'.,;:!?)])/).entries()) {
    if (i % 2 === 0) { if (part) node.append(part); continue; }
    const a = el("a", "", part);
    a.href = part;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    node.append(a);
  }
  return node;
}

function drawHistory(history, busy = false) {
  clearTimeout(view.retryTimer);
  view.retry = null;
  view.callNodes = new Set();
  view.text = view.tool = view.group = view.editing = null;
  view.workDescription = "";
  view.paced = new Set();
  view.waiting = [];
  syncOutbox();
  view.userMessages = new Set();
  view.sent = [];
  view.asked = null;
  view.clock = 0;
  setWorking(false);
  log.replaceChildren();
  if (!history.length) { log.append(welcome()); toBottom(); return; }
  const last = history[history.length - 1];
  const running = busy && last.type === "tool" && !last.done;     // opened mid-turn: this command is still going
  view.replaying = true;
  for (const ev of running ? history.slice(0, -1) : history) show(ev);
  closeBlocks();
  if (running) view.tool = addTool(last.name, last.args);
  if (!busy) { endGroup(); foldTurn(); }
  view.replaying = false;
  if (busy) { ensureLive(); foldLive(); }             // opened while the model works
  if (busy) view.clock = Date.now();
  toBottom();
  log.classList.add("arriving");
  clearTimeout(view.arriving);
  view.arriving = setTimeout(() => log.classList.remove("arriving"), 260);
}

// Toolbars and images have state of their own: keep focus, loaded pixels and pending requests as tokens arrive.
function renderMarkdown(node, text) {
  const selected = getSelection();
  if (!selected.isCollapsed && node.contains(selected.anchorNode)) {
    clearTimeout(node._renderTimer);
    node._renderTimer = setTimeout(() => { if (node.isConnected) renderMarkdown(node, text); }, 200);
    return;
  }
  clearTimeout(node._renderTimer);
  const template = document.createElement("template");
  template.innerHTML = markdown(text);
  // Moving a live image into a template's inert document restarts its load, even if its src is unchanged.
  const content = document.adoptNode(template.content);
  const focus = node.contains(document.activeElement) ? document.activeElement : null;
  const old = [...node.querySelectorAll(".code")];
  const scrolls = old.map((block) => block.querySelector("pre").scrollLeft);
  content.querySelectorAll(".code").forEach((block, i) => {
    const previous = old[i];
    if (!previous) return;
    const code = previous.querySelector("code"), next = block.querySelector("code");
    if (code.innerHTML !== next.innerHTML) code.innerHTML = next.innerHTML;
    previous.querySelector(".code-bar > span").textContent = block.querySelector(".code-bar > span").textContent;
    block.replaceWith(previous);
  });
  const images = new Map();
  const imageKey = (img) => JSON.stringify([img.dataset.path, img.alt ?? img.dataset.alt]);
  for (const img of node.querySelectorAll("img.md-img, code.md-img-error")) {
    const key = imageKey(img), matches = images.get(key) || [];
    matches.push(img);
    images.set(key, matches);
  }
  content.querySelectorAll("img.md-img").forEach((img) => {
    // Each occurrence owns a node, including failed loads so each token cannot start another failing request.
    const previous = images.get(imageKey(img))?.shift();
    if (previous) img.replaceWith(previous);
  });
  const foot = node.querySelector(":scope > .foot"), copyButton = node.querySelector(":scope > .copy-all");
  const changed = node.querySelector(":scope > .note.changed");   // folded in by foldTurn while it still flowed
  node.replaceChildren(content);
  old.forEach((block, i) => { block.querySelector("pre").scrollLeft = scrolls[i]; });
  if (copyButton) node.prepend(copyButton);
  if (changed) node.append(changed);
  if (foot) node.append(foot);
  if (focus?.isConnected) focus.focus({ preventScroll: true });
  bindReplyImages(node);
}

// Keep a character at the same screen height when wrapping changes, not merely the old scrollTop in pixels.
function readingPosition() {
  if (nearBottom()) return { bottom: true };
  const bounds = log.getBoundingClientRect();
  const x = Math.min(bounds.right - 28, bounds.left + Math.max(50, bounds.width * .4));
  const y = bounds.top + 32;
  const range = document.caretRangeFromPoint?.(x, y);
  if (range && log.contains(range.startContainer) && range.startContainer.nodeType === Node.TEXT_NODE) {
    const count = range.startContainer.length;
    if (count) {
      const at = Math.min(range.startOffset, count - 1);
      range.setStart(range.startContainer, at);
      range.setEnd(range.startContainer, at + 1);
      return { range, top: range.getBoundingClientRect().top };
    }
  }
  const element = [...log.children].find((n) => n.getBoundingClientRect().bottom > bounds.top + 4);
  return element ? { element, top: element.getBoundingClientRect().top } : null;
}
function restoreReading(position) {
  if (!position) return;
  if (position.bottom) { if (nearBottom()) toBottom(); return; }
  const target = position.range || position.element;
  const connected = position.range ? log.contains(position.range.startContainer) : position.element.isConnected;
  if (!connected) return;
  const rect = target.getBoundingClientRect();
  if (!rect.height) return;                           // its fold was intentionally closed
  log.scrollTop += rect.top - position.top;
  lastScrollTop = log.scrollTop;
}

let drawerRequest = 0;
const fileTabs = [];
let activeFile = null, fileTabSequence = 0;
const savePreviewScroll = () => {
  if (activeFile?.panel && !activeFile.panelLoading && !activeFile.panel.hidden) {
    activeFile.scroll = activeFile.panel.scrollTop;
  }
};
function refreshFile(tab) {
  if (tab.sid !== view.session) return;
  if (activeFile === tab) savePreviewScroll();
  tab.panel?.remove();
  tab.panel = null;
  delete tab.data;
  delete tab.error;
  tab.requested = false;
  tab.loading = true;
  previewFile(tab.sid, tab.path);
}
function previewIcon(name, label, action) {
  const button = el("button", "icon");
  button.type = "button";
  button.title = label;
  button.setAttribute("aria-label", label);
  button.append(icon(name));
  button.addEventListener("click", action);
  return button;
}
function previewFile(sid, path) {
  if (sid !== view.session) return;
  if (isImagePath(path)) {
    void showPicture(`/api/sessions/${sid}/file?path=${encodeURIComponent(path)}`, baseName(path));
    return;
  }
  drawerRequest++;
  let tab = fileTabs.find((t) => t.sid === sid && t.path === path);
  if (!tab) {
    tab = { sid, path, loading: true, source: false, scroll: 0, id: ++fileTabSequence };
    fileTabs.push(tab);
    if (fileTabs.length > 12) fileTabs.shift().panel?.remove();
  }
  if (activeFile === tab && view.drawer === "files" && tab.panel?.isConnected && !tab.loading) return;
  if (view.drawer === "files") savePreviewScroll();
  activeFile = tab;
  drawFilePreview();
  if (tab.data || tab.error || tab.requested) return;
  tab.requested = true;
  api(`/api/sessions/${sid}/file-preview?path=${encodeURIComponent(path)}`).then((data) => {
    tab.data = tab.info = data;
  }).catch((err) => { tab.error = err.message; tab.info = err.file; }).finally(() => {
    tab.loading = false;
    if (view.session === sid && view.drawer === "files" && activeFile === tab) drawFilePreview();
  });
}
function drawFilePreview() {
  const tab = activeFile;
  if (!tab || tab.sid !== view.session) return;
  // A document-looking symlink can resolve to an image; the server's classification takes precedence.
  if (tab.data?.kind === "image") {
    fileTabs.splice(fileTabs.indexOf(tab), 1);
    tab.panel?.remove();
    activeFile = fileTabs.filter((t) => t.sid === tab.sid).at(-1) || null;
    if (activeFile) drawFilePreview(); else closeDrawer();
    void showPicture(`/api/sessions/${tab.sid}/file?path=${encodeURIComponent(tab.data.path)}`, tab.data.name);
    return;
  }
  const focusTabs = $("drawer-tools").contains(document.activeElement);
  const previewKey = `${tab.sid}:${tab.path}`;
  if (view.drawer === "files" && $("drawer-body").dataset.previewKey === previewKey) {
    savePreviewScroll();
  }
  const tabs = el("div", "file-tabs");
  tabs.setAttribute("role", "tablist");
  tabs.setAttribute("aria-label", "Previewed files");
  const available = fileTabs.filter((t) => t.sid === tab.sid);
  available.forEach((t, i) => {
    const item = el("span", "file-tab" + (t === tab ? " current" : ""));
    const select = el("button", "tab-name");
    select.innerHTML = fileIcon(t.path);
    select.append(el("span", "file-name", baseName(t.path)));
    select.type = "button";
    select.title = t.path;
    select.setAttribute("role", "tab");
    select.id = `file-tab-${t.id}`;
    select.setAttribute("aria-controls", `file-preview-panel-${t.id}`);
    select.setAttribute("aria-selected", String(t === tab));
    select.tabIndex = t === tab ? 0 : -1;
    select.addEventListener("click", () => previewFile(t.sid, t.path));
    select.addEventListener("contextmenu", (event) => {
      event.preventDefault(); void fileMenu(select, t.sid, t.path);
    });
    select.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const n = event.key === "Home" ? 0 : event.key === "End" ? available.length - 1
        : (i + (event.key === "ArrowLeft" ? available.length - 1 : 1)) % available.length;
      previewFile(available[n].sid, available[n].path);
      $("drawer-tools").querySelector('[role="tab"][aria-selected="true"]')?.focus();
    });
    const close = el("button", "icon", "×");
    close.type = "button";
    close.setAttribute("aria-label", `Close ${baseName(t.path)}`);
    close.addEventListener("click", () => {
      savePreviewScroll();
      fileTabs.splice(fileTabs.indexOf(t), 1);
      t.panel?.remove();
      if (t === activeFile) activeFile = available[i + 1] || available[i - 1] || null;
      if (activeFile) {
        drawFilePreview();
        $("drawer-tools").querySelector('[role="tab"][aria-selected="true"]')?.focus();
      } else closeDrawer();
    });
    item.append(select, close);
    tabs.append(item);
  });
  const toolbar = el("div", "preview-toolbar");
  const files = previewIcon("folder", "Browse files", () => window.freehandWorkbench?.open("files"));
  const breadcrumb = el("div", "preview-breadcrumb");
  const fullPath = tab.info?.path || tab.path;
  breadcrumb.title = fullPath;
  const parent = baseName(fullPath.replaceAll("\\", "/").split("/").slice(0, -1).join("/"));
  if (parent && parent !== "/") breadcrumb.append(el("span", "preview-parent file-name", parent),
    el("span", "preview-separator", "›"));
  const filename = el("span", "preview-filename file-name", baseName(tab.path));
  breadcrumb.append(filename);
  breadcrumb.addEventListener("contextmenu", (event) => {
    event.preventDefault(); void fileMenu(breadcrumb, tab.sid, tab.path);
  });
  const tools = el("div", "preview-tools");
  const refresh = previewIcon("refresh", "Refresh", () => refreshFile(tab));
  refresh.disabled = tab.loading;
  const more = previewIcon("more", "File actions", () => {
    const extra = tab.data?.kind === "pdf" ? ["-", [tab.pdfControls ? "Hide PDF controls" : "Show PDF controls", () => {
      tab.pdfControls = !tab.pdfControls;
      tab.panel?.remove();
      tab.panel = null;
      drawFilePreview();
    }]] : [];
    void fileMenu(more, tab.sid, tab.path, extra);
  });
  more.setAttribute("aria-haspopup", "menu");
  tools.append(refresh, more);
  toolbar.append(files, breadcrumb, tools);
  if (!tab.panel || tab.panelLoading !== tab.loading) {
    tab.panelLoading = tab.loading;
    tab.panel?.remove();
    const panel = tab.panel = el("div", "file-preview");
    panel.id = `file-preview-panel-${tab.id}`;
    panel.setAttribute("aria-labelledby", `file-tab-${tab.id}`);
    panel.setAttribute("role", "tabpanel");
    panel.tabIndex = 0;
    panel.setAttribute("aria-label", baseName(tab.path));
    panel.setAttribute("aria-busy", String(tab.loading));
    if (tab.loading) panel.append(el("p", "lede", "Loading file…"));
    else if (tab.error) {
      const empty = el("div", "preview-unavailable");
      const type = el("span", "preview-file-icon");
      type.innerHTML = fileIcon(tab.path);
      empty.append(type, el("h3", "", "Preview unavailable"), el("p", "preview-error", tab.error));
      const actions = el("div", "preview-fallback-actions");
      if (tab.info?.can_open) {
        const open = el("button", "btn", "Open with default app");
        open.type = "button";
        open.addEventListener("click", () => fileAction(tab.sid, tab.path, "open"));
        actions.append(open);
      }
      if (tab.info) {
        const download = el("a", "btn", "Download");
        download.href = `/api/sessions/${tab.sid}/download?path=${encodeURIComponent(tab.path)}`;
        download.download = tab.info.name;
        actions.append(download);
      }
      empty.append(actions);
      panel.append(empty);
    } else if (tab.data.kind === "pdf") {
      const frame = el("iframe", "preview-pdf");
      frame.title = tab.data.name;
      // Keep Chromium's native, selectable PDF renderer; its navigation chrome is opt-in, not another nested app.
      frame.src = `/api/sessions/${tab.sid}/pdf?path=${encodeURIComponent(tab.path)}`
        + `#toolbar=${tab.pdfControls ? 1 : 0}&navpanes=0&pagemode=none&view=FitH`;
      panel.classList.add("pdf-document");
      panel.append(frame);
    } else if (tab.data.kind === "csv") {
      const table = el("table", "data-table");
      for (const [i, row] of tab.data.rows.entries()) {
        const tr = el("tr");
        tr.append(el("th", "", i + 1), ...row.map((cell) => el(i === 0 ? "th" : "td", "", cell)));
        table.append(tr);
      }
      panel.append(el("p", "lede", "Read only · first 1,000 rows / 100 columns"), table);
      if (tab.data.cut) panel.append(el("p", "lede", "More rows available in the downloaded file."));
    } else {
      const md = /\.(md|markdown)$/i.test(tab.data.name);
      const body = el("div", md && !tab.source ? "say preview-markdown" : "preview-source");
      if (md && !tab.source) {
        body.innerHTML = markdown(tab.data.text);
        bindReplyImages(body);
      } else body.innerHTML = codeBlock(tab.data.text, tab.data.name.split(".").pop());
      panel.append(el("p", "lede", `Read only · ${fileSize(tab.data.size)}`), body);
    }
  }
  if (tab.data?.kind === "text" && /\.(md|markdown)$/i.test(tab.data.name)) {
    const mode = el("button", "preview-mode", tab.source ? "Rendered" : "Source");
    mode.type = "button";
    mode.setAttribute("aria-label", tab.source ? "Show rendered Markdown" : "Show Markdown source");
    mode.addEventListener("click", () => {
      savePreviewScroll();
      tab.source = !tab.source;
      tab.panel?.remove();
      tab.panel = null;
      drawFilePreview();
    });
    tools.prepend(mode);
  }
  // Inactive documents stay mounted: detaching a PDF iframe loses its page, selection and zoom.
  const host = $("drawer-body").querySelector(".preview-content") || el("div", "preview-content");
  for (const t of fileTabs) {
    if (!t.panel || t.sid !== tab.sid) { t.panel?.remove(); continue; }
    if (t.panel.parentNode !== host) host.append(t.panel);
    t.panel.hidden = t !== tab;
  }
  openDrawer("files", "File preview", [tabs], [toolbar, host]);
  tab.panel.scrollTop = tab.scroll;
  $("drawer-body").dataset.previewKey = previewKey;
  const selectedTab = tabs.querySelector('[aria-selected="true"]');
  if (focusTabs) selectedTab?.focus({ preventScroll: true });
  selectedTab?.scrollIntoView({ block: "nearest", inline: "nearest" });
}

function commandPalette() {
  closeMenus();
  openDialog((box, done) => {
    box.setAttribute("aria-label", "Quick switcher");
    box.append(el("h2", "", "Go anywhere"));
    const search = el("input", "palette-search");
    search.type = "search";
    search.placeholder = "Search sessions, projects and actions…";
    search.setAttribute("aria-label", search.placeholder);
    search.setAttribute("role", "combobox");
    search.setAttribute("aria-expanded", "true");
    search.setAttribute("aria-autocomplete", "list");
    search.setAttribute("aria-controls", "palette-results");
    search.autocomplete = "off";
    const results = el("div", "palette-results");
    results.id = "palette-results";
    results.setAttribute("role", "listbox");
    results.setAttribute("aria-label", "Quick switcher results");
    const status = el("p", "lede");
    status.setAttribute("role", "status");
    let choices = [], at = 0, generation = 0, timer;
    let pressing = false, redraw = false, pendingFound = null;
    results.addEventListener("pointerdown", () => { pressing = true; });
    const release = () => {
      pressing = false;
      // Preserve the pressed row until its click fires, even if a search finishes between down and up.
      setTimeout(() => {
        if (redraw && box.open && search.isConnected) draw(pendingFound);
        redraw = false; pendingFound = null;
      });
    };
    box.addEventListener("pointerup", release);
    box.addEventListener("pointercancel", release);
    const run = (item) => { done(null); item.run(); };
    const mark = () => {
      results.querySelectorAll('[role="option"]').forEach((row, i) => {
        row.classList.toggle("on", i === at);
        row.setAttribute("aria-selected", String(i === at));
        if (i === at) {
          search.setAttribute("aria-activedescendant", row.id);
          row.scrollIntoView({ block: "nearest" });
        }
      });
      if (!choices.length) search.removeAttribute("aria-activedescendant");
    };
    const draw = (found = null) => {
      if (pressing) { redraw = true; pendingFound = found; return; }
      const q = search.value.trim().toLowerCase();
      const matches = (text) => text.toLowerCase().includes(q);
      const projects = view.overview?.projects || [];
      const sessions = found ? found.hits : sessionGroups(view.overview).flatMap((p) => p.sessions || [])
        .sort((a, b) => (b.updated || 0) - (a.updated || 0));
      const groups = [
        ["Sessions", sessions.filter((s) => found || matches(s.title || "")).slice(0, 40).map((s) => ({
          label: s.title || "(no title)", detail: s.project || "No project",
          run: () => guard(openSession)(s.id),
        }))],
        ["Projects", (found ? found.projects : projects.filter((p) => matches(p.name))).filter((p) => !p.missing)
          .slice(0, 20).map((p) => ({ label: p.name, detail: short(p.path), run: () => guard(openFolder)(p.path) }))],
        ["Actions", [
          ...(matches("Filter sessions") ? [{ label: "Filter sessions", detail: "Search in the sidebar",
            run: filterSessions }] : []),
          ...(view.overview?.no_project?.archived && matches("Archived conversations")
            ? [{ label: "Archived conversations", detail: String(view.overview.no_project.archived),
              run: () => showArchived(view.overview.no_project) }] : []),
          ...(matches("New conversation Start without a project") ? [{ label: "New conversation",
            detail: "Start without a project", run: () => newConversation() }] : []),
          ...(window.freehandWorkbench?.actions() || []).filter((a) => matches(a.label + " " + a.detail)),
          ...COMMANDS.filter(([name, desc]) => matches(name + " " + desc)).map(([name, detail]) => ({
            label: name, detail, hint: name === "/new" ? `${MOD}N` : "", run: () => runCommand(name),
          })),
        ]],
      ];
      choices = [];
      results.replaceChildren();
      for (const [title, items] of groups) {
        if (!items.length) continue;
        results.append(el("h3", "model-heading", title));
        for (const item of items) {
          const i = choices.length;
          choices.push(item);
          const button = el("button", "palette-option");
          button.type = "button";
          button.tabIndex = -1;
          button.id = `palette-option-${i}`;
          button.setAttribute("role", "option");
          // a row's own shortcut is always shown; the Enter mark only on the row Enter would open
          button.append(el("span", "name", item.label), el("small", "", item.detail),
                        el("kbd", item.hint ? "" : "enter", item.hint || "↵"));
          button.addEventListener("click", () => run(item));
          button.addEventListener("pointermove", () => { at = i; mark(); });
          results.append(button);
        }
      }
      at = 0;
      status.textContent = choices.length ? "↑ ↓ to choose · Enter to open · Esc to close" : "No matches";
      mark();
    };
    search.addEventListener("input", () => {
      const mine = ++generation, q = search.value.trim();
      clearTimeout(timer);
      draw();
      if (!q) return;
      status.textContent = "Searching conversations…";
      timer = setTimeout(async () => {
        try {
          const found = await api(withCwd(`/api/search?q=${encodeURIComponent(q)}`));
          if (mine === generation && box.open && search.isConnected) draw(found);
        } catch (err) { if (mine === generation && search.isConnected) status.textContent = err.message; }
      }, 160);
    });
    search.addEventListener("keydown", (event) => {
      if (event.isComposing) return;
      if (["ArrowDown", "ArrowUp"].includes(event.key)) {
        event.preventDefault();
        at = (at + (event.key === "ArrowDown" ? 1 : choices.length - 1)) % Math.max(1, choices.length);
        mark();
      } else if (event.key === "Enter") { event.preventDefault(); if (choices[at]) run(choices[at]); }
      else if (event.key === "Escape") { event.preventDefault(); done(null); }
    });
    box.append(search, results, status);
    draw();
    setTimeout(() => search.focus());
  }, "palette");
}

function initPanelResize() {
  for (const [id, prop, min, max, direction] of [
    ["side", "--sidebar-width", 210, 420, 1], ["drawer", "--drawer-width", 340, 900, -1],
  ]) {
    const panel = $(id), handle = el("div", `resize-handle resize-${id}`);
    handle.tabIndex = 0;
    handle.setAttribute("role", "separator");
    handle.setAttribute("aria-label", `Resize ${id === "side" ? "sessions sidebar" : "details panel"}`);
    handle.setAttribute("aria-orientation", "vertical");
    const set = (size, save = true) => {
      const reading = readingPosition();
      const limit = id === "drawer" ? Math.min(max, innerWidth - 350) : max;
      size = Math.round(Math.max(min, Math.min(limit, size)));
      $("app").style.setProperty(prop, `${size}px`);
      handle.setAttribute("aria-valuemin", String(min));
      handle.setAttribute("aria-valuemax", String(Math.max(min, limit)));
      handle.setAttribute("aria-valuenow", String(size));
      if (save) keep(`freehand.${id}Width`, size);
      restoreReading(reading);
    };
    const stored = recall(`freehand.${id}Width`, null);
    if (typeof stored === "number") set(stored, false);
    else {
      handle.setAttribute("aria-valuemin", String(min));
      handle.setAttribute("aria-valuemax", String(max));
      handle.setAttribute("aria-valuenow", String(id === "side" ? 264 : 500));
    }
    handle.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      const start = event.clientX, width = panel.getBoundingClientRect().width;
      handle.setPointerCapture(event.pointerId);
      document.body.classList.add("resizing");
      const move = (e) => set(width + direction * (e.clientX - start));
      const end = () => {
        document.body.classList.remove("resizing");
        handle.removeEventListener("pointermove", move);
        handle.removeEventListener("lostpointercapture", end);
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("lostpointercapture", end);
    });
    handle.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      set(event.key === "Home" ? min : event.key === "End" ? max
        : panel.getBoundingClientRect().width + (event.key === "ArrowLeft" ? -20 : 20) * direction);
    });
    handle.addEventListener("dblclick", () => {
      const reading = readingPosition();
      $("app").style.removeProperty(prop);
      keep(`freehand.${id}Width`, null);
      handle.setAttribute("aria-valuenow", String(Math.round(panel.getBoundingClientRect().width)));
      restoreReading(reading);
    });
    panel.append(handle);
  }
  let reading = null;
  log.addEventListener("scroll", () => { reading = readingPosition(); }, { passive: true });
  log.addEventListener("load", () => restoreReading(reading), true);
  log.addEventListener("click", (event) => {
    const summary = event.target.closest("summary");
    if (summary) {
      const before = readingPosition(), fold = summary.parentElement;
      requestAnimationFrame(() => {
        restoreReading(before); reading = readingPosition();
        if (fold.open) {                              // only what the person opened: live work is never animated
          fold.classList.add("unfolding");
          setTimeout(() => fold.classList.remove("unfolding"), 260);
        }
      });
    }
  }, true);
  const resized = new ResizeObserver(() => { restoreReading(reading); reading = readingPosition(); });
  resized.observe(log);
}

// ---- state: the header, the composer's bar ------------------------------------------------------------------------
// One button: send; while the model works and the input is empty, stop. With something typed it sends that to the
// model as it works (steering it where the service can, else for its next step).
function drawSendButton() {
  const busy = Boolean(view.state && view.state.busy);
  const stopping = Boolean(busy && view.state && view.state.stopping);
  const typed = Boolean($("input").value.trim() || view.images.length || view.files.length
                        || pendingAttachments().length);
  const stop = busy && !typed;
  const send = $("send");
  send.disabled = (stop && stopping) || Boolean(pendingAttachments().length);
  send.classList.toggle("stopping", stop && stopping);
  send.classList.toggle("empty", !busy && !typed);
  if (send.classList.contains("stop") !== stop || !send.firstChild) {
    send.classList.toggle("stop", stop);
    send.replaceChildren(icon(stop ? "stop" : "send"));
  }
  send.title = stop ? (stopping ? "Stopping…" : "Stop (Esc)")
    : busy ? "Steer (Enter)"
      : view.state && view.state.elsewhere ? "The model works on this session elsewhere; send once it is done"
        : "Send (Enter)";
  send.setAttribute("aria-label", stop ? (stopping ? "Stopping…" : "Stop") : "Send");
}
function drawStopping() {
  // State refreshes must use the same label path as tool events, not overwrite a model-provided description.
  tick();
  drawSendButton();
  hint();
}
function setStopping(on) {
  if (!view.state) return;
  view.state = { ...view.state, stopping: Boolean(on && view.state.busy) };
  drawStopping();
}
function setState(state) {
  view.state = state;
  syncWaiting(state);
  queueMicrotask(() => dispatchEvent(new Event("freehand-state")));   // workspace tools follow the current session
  const busy = atWork(state);
  if (!$("title").isContentEditable) {                // being renamed: what the person types stays
    $("title").textContent = state?.title || (document.documentElement.lang === "zh-CN" ? "新建会话" : "New conversation");
  }
  $("title").classList.toggle("archived", Boolean(state && state.archived));
  drawTitle();
  drawStopping();
  // how long the turn has run, from when it started (the server knows; a page opened mid-turn does not)
  if (busy && state.since) view.turnStart = state.since * 1000;
  setWorking(busy);
  $("composer").classList.toggle("busy", busy);
  $("crumb").textContent = state ? (state.project === null ? "No project" : baseName(state.project || state.cwd)) : "";
  $("crumb").title = state?.cwd || "";
  drawModel();
  $("more").disabled = !state;
  if (state) $("new").removeAttribute("aria-current"); else $("new").setAttribute("aria-current", "page");
  if (!state) { setChanges(null); hint(); return; }
  hint();
}

// The tab's title: the session's, after a mark while a session works (● ) or one finished unseen (✓ ).
function drawTitle() {
  const st = view.state;
  const rows = sessionGroups(view.overview).flatMap((p) => p.sessions);
  const looking = (id) => id === view.session && !document.hidden;
  // the open session by its live state: its row is only as fresh as the last overview
  const busy = atWork(st) || rows.some((r) => r.busy && r.id !== view.session);
  const unseen = rows.some((r) => !r.busy && r.id in seen && r.updated > seen[r.id] + 1 && !looking(r.id));
  document.title = (busy ? "● " : unseen ? "✓ " : "") + (st && st.title ? `${st.title} · Freehand` : "Freehand");
}

// The model and the effort of this session. Before there is one: those a session started here would get, or those
// chosen for it (kept here, and set once the first message makes the session).
// A model's name as people say it: "claude-opus-5-5" is Claude Opus 5.5, a gateway's prefix ("acme-dev-anthropic-")
// and a date suffix dropped. The full name stays in the chip's tooltip and in the picker.
function modelLabel(id) {
  let name = String(id || "").split("/").pop();
  if (/^o\d/i.test(name)) return name;                                   // o3, o4-mini: their own spelling
  const family = name.match(/(claude|gpt|gemini|deepseek|qwen|kimi|grok|llama|mistral|glm|o\d)(?=[-.\d]|$)/i);
  if (family) name = name.slice(family.index);
  name = name.replace(/-(\d{8}|\d{4}-\d{2}-\d{2}|latest|preview)$/i, "");
  const words = name.split("-").filter(Boolean);
  const out = [];
  for (const word of words) {
    const prev = out[out.length - 1];
    if (/^\d{1,2}$/.test(word) && prev && /(^|\D)\d{1,2}$/.test(prev) && !/^gpt$/i.test(prev)) {
      out[out.length - 1] += "." + word;                                   // opus-4-1 is 4.1, k2-0905 a date
    } else out.push(word);
  }
  const brand = { gpt: "GPT", glm: "GLM", deepseek: "DeepSeek", qwen: "Qwen" };
  const label = out.map((w, i) => i === 0 && /^o\d/i.test(w) ? w.toLowerCase()
    : i === 0 && brand[w.toLowerCase()] ? brand[w.toLowerCase()]
    : /^gpt$/i.test(out[i - 1] || "") && /^\d/.test(w) ? w : w.charAt(0).toUpperCase() + w.slice(1)).join(" ")
    .replace(/^GPT (\d)/, "GPT-$1");
  return label || String(id || "");
}

// where a model's name comes from, when a gateway puts its own word before it: "acme" for
// acme-gpt-6.1-sol. Two services offering a model of one name are told apart by it.
function modelSource(id) {
  const name = String(id || "").split("/").pop();
  const family = name.match(/(claude|gpt|gemini|deepseek|qwen|kimi|grok|llama|mistral|glm|o\d)(?=[-.\d]|$)/i);
  const prefix = family ? name.slice(0, family.index).replace(/[-_.]+$/, "") : "";
  return prefix.split(/[-_.]/)[0] || (id.includes("/") ? id.split("/")[0] : "");
}

// A model's brand icon before its name: Claude's spark, OpenAI's mark. The server works out which (modelicons.py,
// from public catalogs, not a list here); names are asked for in one batch and kept for the page's life.
const modelIcons = new Map();                         // name -> icon ("" for none), once answered
const iconsWanted = new Set(), iconWaiters = new Set();
let iconsAsking = false;
function wantIcons(names, redraw) {
  names.forEach((n) => { if (n && !modelIcons.has(n)) iconsWanted.add(n); });
  if (!iconsWanted.size) return;
  if (redraw) iconWaiters.add(redraw);
  if (iconsAsking) return;
  iconsAsking = true;
  queueMicrotask(async () => {
    const asked = [...iconsWanted];
    iconsWanted.clear();
    const data = await api("/api/model-icons", { models: asked }).catch(() => ({}));
    asked.forEach((n) => modelIcons.set(n, (data.icons && data.icons[n]) || ""));
    iconsAsking = false;
    const waiting = [...iconWaiters];
    iconWaiters.clear();
    waiting.forEach((f) => f());
    wantIcons([]);                                    // what was asked for meanwhile
  });
}

function modelLogo(name, redraw) {
  if (!modelIcons.has(name)) { wantIcons([name], redraw); return null; }
  const slug = modelIcons.get(name);
  if (!slug) return null;
  // a one-colour mark takes the text's colour (light and dark themes); a coloured one keeps its own
  const logo = el("span", slug.endsWith("-color") ? "model-logo" : "model-logo mono");
  logo.style.setProperty("--logo", `url("/api/model-icons/${encodeURIComponent(slug)}.svg")`);
  logo.setAttribute("aria-hidden", "true");
  return logo;
}

function modelName(name, text) {
  const span = el("span", "name");
  const logo = name ? modelLogo(name, () => { if (span.isConnected) span.prepend(modelLogo(name) || ""); }) : null;
  if (logo) span.append(logo);
  span.append(text);
  return span;
}

function drawModel() {
  const from = view.state || (view.overview && view.overview.ready ? view.overview : {});
  const chip = $("model");
  // what was chosen while the model works shows as what the next message gets
  const next = (view.state ? view.state.pending : view.next) || {};
  const model = next.model || from.model || "", effort = next.reasoning_effort || from.reasoning_effort;
  chip.replaceChildren(modelName(model, modelLabel(model)));
  if (effort) chip.append(el("span", "effort", effortName(effort)));
  chip.title = [model, !(next.model || next.reasoning_effort) ? "Model and reasoning effort"
    : view.state ? "Set when the model is done, for your next message" : "For the session your message starts",
  view.state?.account || ""].filter(Boolean).join("\n");          // which key and endpoint: asked, not always said
  chip.append(icon("down"));
  chip.hidden = !from.model;
}

function hint() {
  const busy = view.state && view.state.busy;
  const stopping = busy && view.state && view.state.stopping;
  const left = stopping ? "Stopping…"
    : busy ? (view.state && view.state.steer ? `Enter steers · ${MOD}Enter queues · Esc stops`
      : `Enter sends for the next step · ${MOD}Enter queues · Esc stops`)
    : view.state && view.state.elsewhere ? "Working in another Freehand window or terminal: followed here as it goes"
      : `Enter sends · ${MOD}Enter queues · Shift+Enter new line`;
  $("hint").replaceChildren(el("span", "", left));
}

// ---- the sidebar --------------------------------------------------------------------------------------------------
// Projects past the first few dozen, and the sessions of a project past its first few dozen, are asked for when the
// person asks to see them ("Show more"): the list is complete, and what is polled stays small.
async function loadOverview(cwd, current = () => true) {
  const req = (loadOverview.req = (loadOverview.req || 0) + 1);
  const where = cwd === undefined ? view.cwd : cwd;
  const query = new URLSearchParams();
  if (where === null) query.set("no_project", "1");
  else if (where) query.set("cwd", where);
  if (view.projectsShown) query.set("projects", String(view.projectsShown));
  if (view.unfolded.size) query.set("all", [...view.unfolded].filter((p) => p !== null).join("\n"));
  if (view.unfolded.has(null)) query.set("all_no_project", "1");
  const data = await api("/api/state" + (String(query) ? `?${query}` : ""));
  if (req !== loadOverview.req || !current()) return data;
  noticeFinished(data);
  if (view.cwd !== data.cwd) loadCommands(data.cwd);
  view.overview = data;
  const moved = view.cwd !== data.cwd;
  view.cwd = data.cwd;
  if (moved) queueMicrotask(() => dispatchEvent(new Event("freehand-state")));
  if (!view.models) prefetchModels();               // so the model picker opens with its list
  try { localStorage.setItem("freehand.cwd", data.cwd); } catch { /* not kept */ }
  applyTheme(data.theme);
  if (!view.state) drawModel();
  $("about").textContent = "";                        // the version is in Settings, About
  drawSessions();
  return data;
}

function sessionGroups(data) {
  return [...(data?.no_project ? [data.no_project] : []), ...(data?.projects || [])];
}

// Sessions that worked when the sidebar was last drawn and do not now: finished, here or elsewhere. The open one
// says so itself (its turn_end); the others, with notifications on, through the system.
function noticeFinished(data) {
  const rows = sessionGroups(data).flatMap((p) => p.sessions);
  const busy = new Set(rows.filter((r) => r.busy).map((r) => r.id));
  const before = view.busyIds;
  view.busyIds = busy;
  if (!before) return;
  for (const id of before) {
    const row = rows.find((r) => r.id === id);
    if (!busy.has(id) && row && id !== view.session) ended(id, row.title, "The model is done.");
  }
}

// The slash commands that are messages (the person's own, the project's, the skills), for the / menu.
async function loadCommands(cwd = view.cwd) {
  const query = new URLSearchParams(cwd === null ? { no_project: "1" } : { cwd: cwd || "" });
  if (view.session) query.set("session", view.session);
  try {
    view.commands = (await api(`/api/commands?${query}`)).commands || [];
  } catch {
    view.commands = [];
  }
}

const SHOWN = 6;                                      // leave room for both conversations and projects

// Which sessions the person has seen finished, kept in this browser: a session that ends while they are elsewhere
// gets a green dot until they open it. One met for the first time counts as seen as it is.
const seen = (() => { try { return JSON.parse(localStorage.getItem("freehand.seen") || "{}"); } catch { return {}; } })();
function markSeen(id, at) {
  seen[id] = Math.max(seen[id] || 0, at || Date.now() / 1000);
  try { localStorage.setItem("freehand.seen", JSON.stringify(seen)); } catch { /* private mode: in memory only */ }
}

// Undoing "Mark reviewed" in Activity: the time it was seen goes back to what it was (0, never, makes it unread).
function unmarkSeen(id, at) {
  seen[id] = at || 0;
  try { localStorage.setItem("freehand.seen", JSON.stringify(seen)); } catch { /* private mode: in memory only */ }
}

// what sessionRow is about to show: a session met for the first time, or open in sight, counts as seen
const unreadRow = (s) => !s.busy && s.id in seen && s.updated > seen[s.id] + 1
  && !(s.id === view.session && !document.hidden);

// Something left in a session's input, kept in this browser (the server does not know of it)
function hasDraft(id) {
  return Boolean((drafts[id] || "").trim() || draftImages[id]?.length || draftFiles[id]?.length);
}

// Status takes precedence over recency, so a finished or reviewed session cannot split the working ones.
// Within each status, keep pinned sessions first and otherwise retain the server's order.
function orderSessions(sessions) {
  const rank = (s) => s.busy ? 0 : unreadRow(s) ? 1 : hasDraft(s.id) ? 2 : 3;
  return [...sessions].sort((a, b) => rank(a) - rank(b) || Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)));
}

function sessionRow(s, meta) {
  if (!(s.id in seen) || (s.id === view.session && !document.hidden)) markSeen(s.id, s.updated);
  const unread = !s.busy && s.updated > seen[s.id] + 1;
  const drafted = !s.busy && !unread && hasDraft(s.id);
  const row = el("div", "row" + (s.id === view.session ? " current" : "") + (s.busy ? " busy" : "")
    + (s.pinned ? " pinned" : ""));
  row.setAttribute("role", "button");
  if (s.id === view.session) row.setAttribute("aria-current", "page");
  row.classList.toggle("unread", unread);
  row.tabIndex = 0;
  if (s.busy || unread) {
    const dot = el("span", "dot " + (s.busy ? "working" : "unread"));
    // the sidebar is drawn again every few seconds: the flow keeps its phase from the clock, so it never jumps
    if (s.busy) dot.style.animationDelay = `-${(Date.now() % 5200) / 1000}s`;
    dot.title = s.busy ? "working" : "finished since you last looked";
    dot.setAttribute("role", "img");
    dot.setAttribute("aria-label", dot.title);
    row.append(dot);
  } else if (drafted) {                              // in the dot's place: the dots say more, and win
    const pen = icon("pencil");
    pen.classList.add("draft");
    pen.setAttribute("role", "img");
    pen.setAttribute("aria-label", "draft in its input");
    pen.removeAttribute("aria-hidden");
    row.append(pen);
  }
  row.classList.toggle("drafted", drafted);
  const more = el("button", "icon x");
  more.type = "button";
  more.setAttribute("aria-label", `Menu of ${s.title || "this session"}`);
  more.dataset.menu = `session:${s.id}`;
  if (document.querySelector(".pop") && view.menuFrom?.dataset.menu === more.dataset.menu) more.classList.add("open");
  more.append(icon("more"));
  more.addEventListener("click", (event) => {
    event.stopPropagation();
    popMenu(more, sessionMenu(s.id, s.title, s, more));
  });
  const name = el("span", "name", s.title || "(no title)");
  if (s.pinned) {
    const pin = icon("pin");
    pin.setAttribute("aria-label", "pinned");
    pin.setAttribute("role", "img");
    name.prepend(pin);
  }
  // the dot already says a conversation is working: the row keeps its time rather than repeating it in words
  row.append(name, el("span", "meta", s.archived ? `archived · ${meta}` : meta), more);
  const open = () => { $("app").classList.remove("nav"); drawSideButtons(); guard(openSession)(s.id); };
  row.addEventListener("click", open);
  // a right-click (or the keyboard's menu key) opens the row's own menu, where a desktop app has it
  row.addEventListener("contextmenu", (event) => {
    event.preventDefault();
    closeMenus();
    popMenu(more, sessionMenu(s.id, s.title, s, more));
  });
  row.title = s.title || "";                          // the whole name, where the row cuts it
  row.addEventListener("keydown", (event) => {
    if (event.target !== row) return;
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); open(); }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {    // through the list, as in a menu
      event.preventDefault();
      const rows = [...$("sessions").querySelectorAll(".row")];
      const next = rows[rows.indexOf(row) + (event.key === "ArrowDown" ? 1 : -1)];
      if (next) next.focus(); else if (event.key === "ArrowUp" && !find.parentNode.hidden) find.focus();
    }
  });
  return row;
}

function projectHead(p, open) {
  const head = el("div", "proj-head");
  head.setAttribute("role", "button");
  head.tabIndex = 0;
  head.title = short(p.path) + (p.missing ? " (this folder is gone)" : "");
  const tools = el("span", "tools");
  const tool = (name, label, action) => {
    const button = el("button", "icon");
    button.type = "button";
    button.title = label;
    button.setAttribute("aria-label", label);
    button.append(icon(name));
    button.addEventListener("click", (event) => { event.stopPropagation(); action(button); });
    tools.append(button);
  };
  tool("more", "Project menu", (button) => popMenu(button, [
    ...(p.missing ? [] : [["New conversation here", () => openFolder(p.path)]]),
    ["Copy its path", () => copy(p.path, "path copied")],
    ...(p.archived ? [[`Archived sessions (${p.archived})…`, () => showArchived(p)]] : []),
    "-", ["Remove from the sidebar", () => removeProject(p)],
  ]));
  tools.querySelector("button").dataset.menu = `project:${p.path}`;
  if (!p.missing) tool("plus", `New conversation in ${p.name}`, () => openFolder(p.path));
  // a closed folder for a folded project, an open one for a project whose conversations show
  const mark = icon(open ? "folderOpen" : "folder");
  mark.classList.add("fold-mark");
  head.append(mark, el("span", "name", p.name), tools);
  // folded, a project still says that a conversation in it is working, or has finished since it was looked at:
  // its rows, which say so, are out of sight
  if (!open) {
    const working = p.sessions.filter((s) => s.busy).length;
    const fresh = p.sessions.filter((s) => !s.busy && s.id in seen && s.updated > seen[s.id] + 1).length;
    if (working || fresh) {
      const dot = el("span", "dot " + (working ? "working" : "unread"));
      if (working) dot.style.animationDelay = `-${(Date.now() % 5200) / 1000}s`;
      dot.title = working ? `${plural(working, "conversation")} working`
        : `${plural(fresh, "conversation")} finished since you last looked`;
      dot.setAttribute("role", "img");
      dot.setAttribute("aria-label", dot.title);
      head.querySelector(".name").after(dot);
    }
  }
  const fold = () => {
    if (open) view.folded.add(p.path); else view.folded.delete(p.path);
    keep("folded", [...view.folded]);
    drawSessions();
  };
  head.addEventListener("click", fold);
  head.addEventListener("contextmenu", (event) => {
    event.preventDefault();
    closeMenus();
    tools.querySelector("button").click();
  });
  head.addEventListener("keydown", (event) => {
    if ((event.key === "Enter" || event.key === " ") && event.target === head) { event.preventDefault(); fold(); }
  });
  return head;
}

function appendSessions(box, group) {
  const sessions = orderSessions(group.sessions);
  const at = sessions.findIndex((s) => s.id === view.session);
  const count = view.unfolded.has(group.path) ? sessions.length : Math.max(SHOWN, at + 1);
  for (const s of sessions.slice(0, count)) box.append(sessionRow(s, when(s.updated)));
  if (!group.sessions.length) {
    const kind = group.path === null ? "conversations" : "sessions";
    box.append(el("div", "none", group.archived ? `Only archived ${kind}` : `No ${kind} yet`));
  }
  if (group.count > count) {
    const all = el("button", "all", `Show ${group.count - count} more`);
    all.type = "button";
    all.addEventListener("click", guard(async () => {
      const had = view.unfolded.has(group.path);
      view.unfolded.add(group.path);
      if (had || group.sessions.length >= group.count) drawSessions();
      else { all.disabled = true; await loadOverview(); }      // the rest of them, from the server
    }));
    box.append(all);
  } else if (view.unfolded.has(group.path) && group.count > SHOWN) {
    const fewer = el("button", "all", "Show fewer");
    fewer.type = "button";
    fewer.addEventListener("click", () => { view.unfolded.delete(group.path); drawSessions(); });
    box.append(fewer);
  }
}

function drawSessions() {
  const active = document.activeElement, root = $("sessions"), scroll = root.scrollTop;
  const focused = root.contains(active) ? active.closest?.(".row") : null;
  const menu = focused?.querySelector("[data-menu]")?.dataset.menu;
  drawSessionLists();
  if (menu) {
    const button = [...root.querySelectorAll("[data-menu]")].find((b) => b.dataset.menu === menu);
    const target = active.tagName === "BUTTON" ? button : button?.closest(".row");
    target?.focus({ preventScroll: true });
    root.scrollTop = scroll;
  }
}

function drawSessionLists() {
  const conversations = $("conversation-list"), list = $("project-list"), results = $("session-search");
  const pinnedList = $("pinned-list");
  pinnedList.replaceChildren();
  conversations.replaceChildren();
  list.replaceChildren();
  results.replaceChildren();
  const q = view.filter.trim().toLowerCase();
  // conversations outside a project are listed once there are some: an empty heading is not worth its room
  const loose = view.overview?.no_project;
  const none = !loose || (!loose.sessions.length && !loose.archived);
  const pinned = view.overview?.pinned || [];
  $("pinned").hidden = Boolean(q) || !pinned.length;
  $("conversations").hidden = Boolean(q) || none;
  $("projects").hidden = Boolean(q);
  results.hidden = !q;
  stackHeads();
  const projects = view.overview?.projects || [];
  if (q) {                                            // search spans both lists, including their archived sessions
    const found = view.found && view.found.q === q ? view.found : null;
    const named = found ? found.projects : projects.filter((p) => p.name.toLowerCase().includes(q) && !p.missing);
    for (const p of named) {
      const row = el("div", "row project");
      row.setAttribute("role", "button");
      row.tabIndex = 0;
      row.title = short(p.path);
      row.append(icon("chev"), el("span", "name", p.name), el("span", "meta", plural(p.count || 0, "session")));
      const go = () => { search(false); openFolder(p.path); };
      row.addEventListener("click", go);
      row.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); go(); } });
      results.append(row);
    }
    const hits = found ? found.hits.map((s) => [s, s.project])
      : sessionGroups(view.overview).flatMap((p) => p.sessions.filter((s) => (s.title || "").toLowerCase().includes(q)
        || p.name.toLowerCase().includes(q)).map((s) => [s, p.name])).sort((a, b) => b[0].asked - a[0].asked);
    for (const [s, name] of hits) {
      const row = results.appendChild(sessionRow(s, name));
      if (s.line) { row.classList.add("hit"); row.querySelector(".name").after(el("span", "line", s.line)); }
    }
    if (!hits.length && !named.length) results.append(el("div", "empty", found ? "No session matches." : "Searching…"));
    drawActivity();
    return;
  }
  for (const s of orderSessions(pinned)) pinnedList.append(sessionRow(s, s.project));
  if (!none) appendSessions(conversations, loose);
  for (const p of projects) {
    const open = !view.folded.has(p.path);
    const box = el("section", "proj" + (open ? " open" : "") + (p.path === view.cwd ? " here" : ""));
    box.append(projectHead(p, open));
    if (open) appendSessions(box, p);
    list.append(box);
  }
  if (!projects.length) list.append(el("div", "none", "No projects yet"));
  const more = (view.overview?.projects_total || 0) - projects.length;
  if (more > 0) {                                     // the projects past the first ones
    const all = el("button", "all projects", `Show ${plural(more, "more project")}`);
    all.type = "button";
    all.addEventListener("click", guard(async () => {
      all.disabled = true;
      view.projectsShown = projects.length + 60;
      await loadOverview();
    }));
    list.append(all);
  }
  drawActivity();
  drawTitle();
  markStuck();
}

// The sidebar's three headings stay in sight: one whose list is above the fold stacks at the top, one whose list is
// below it at the bottom. Clicked there it scrolls to its list; in its place it folds the list away.
const SECTIONS = ["pinned", "conversations", "projects"];
function stackHeads() {
  const shown = SECTIONS.filter((id) => !$(id).hidden);
  for (const id of SECTIONS) {
    const head = $(id).querySelector(".side-head"), at = shown.indexOf(id);
    head.style.setProperty("--above", String(Math.max(at, 0)));
    head.style.setProperty("--below", String(Math.max(shown.length - 1 - at, 0)));
  }
}

// where a heading is now against where it would be without sticking: "top", "bottom" or ""
function stuck(id) {
  const head = $(id).querySelector(".side-head"), mark = $(id).querySelector(".side-mark");
  if (!mark || $(id).hidden) return "";
  const at = head.getBoundingClientRect().top, natural = mark.getBoundingClientRect().bottom;
  return natural > at + 1 ? "bottom" : natural < at - 1 ? "top" : "";
}

function markStuck() {
  for (const id of SECTIONS) {
    if ($(id).hidden) continue;
    const where = stuck(id), head = $(id).querySelector(".side-head");
    head.classList.toggle("stuck-top", where === "top");
    head.classList.toggle("stuck-bottom", where === "bottom");
  }
}

function setupSection(id) {
  const box = $(id), head = box.querySelector(".side-head"), root = $("sessions");
  head.before(el("div", "side-mark"));
  head.querySelector("h2").after(icon("chev"));    // after the name, as a hint: the name keeps its place
  head.setAttribute("role", "button");
  head.tabIndex = 0;
  const fold = (on) => {
    box.classList.toggle("folded", on);
    head.setAttribute("aria-expanded", String(!on));
    if (on) view.sectionsFolded.add(id); else view.sectionsFolded.delete(id);
    keep("sectionsFolded", [...view.sectionsFolded]);
  };
  const act = () => {
    const where = stuck(id);
    if (where) {                                      // out of its place: bring its list into sight, unfolded
      if (box.classList.contains("folded")) fold(false);
      const above = Number(head.style.getPropertyValue("--above") || 0);
      const offset = box.querySelector(".side-mark").getBoundingClientRect().bottom - root.getBoundingClientRect().top;
      root.scrollTo({ top: root.scrollTop + offset - above * head.offsetHeight, behavior: "smooth" });
    } else fold(!box.classList.contains("folded"));
    markStuck();
  };
  head.addEventListener("click", (event) => { if (!event.target.closest(".side-tools")) act(); });
  head.addEventListener("keydown", (event) => {
    if ((event.key === "Enter" || event.key === " ") && event.target === head) { event.preventDefault(); act(); }
  });
  box.classList.toggle("folded", view.sectionsFolded.has(id));
  head.setAttribute("aria-expanded", String(!view.sectionsFolded.has(id)));
}

// Activity, in the navigation, counts what may want a look: conversations working, or finished since they were
// seen. With none it says nothing.
function drawActivity() {
  const ids = new Set();
  let busy = false;
  for (const s of [...sessionGroups(view.overview).flatMap((g) => g.sessions), ...(view.overview?.pinned || [])]) {
    if (s.busy || (s.id in seen && s.updated > seen[s.id] + 1)) ids.add(s.id);
    busy ||= Boolean(s.busy);
  }
  const link = $("inbox");
  let badge = link.querySelector(".badge");
  if (!badge) { badge = el("span", "badge"); link.append(badge); }
  badge.textContent = ids.size > 99 ? "99+" : String(ids.size || "");
  badge.hidden = !ids.size;
  link.classList.toggle("quiet-nav", !ids.size);
  // something working: the logo's colours flow along the trace and round the count; only finished ones waiting to
  // be read: green and still, as their dots in the sidebar
  link.classList.toggle("live", busy);
  link.classList.toggle("unread", !busy && ids.size > 0);
}

// Archived sessions stay out of both lists until restored from their menu.
const showArchived = guard(async (p) => {
  const { hits } = await api(p.path === null ? "/api/archived?no_project=1"
    : `/api/archived?path=${encodeURIComponent(p.path)}`);
  const title = p.path === null ? "Archived conversations" : `Archived in ${p.name}`;
  const id = await choose(title, "Open one, then Unarchive it from its menu to list it again.",
    hits.map((s) => ({ value: s.id, label: s.title || "(no title)", detail: when(s.updated) })));
  if (id) await openSession(id);
});

function sessionMenu(id, title, flags = {}, anchor = $("more"), extra = []) {
  return [
    ["Rename", () => renameSession(id, title)],
    ...(flags.archived ? [] : [[flags.pinned ? "Unpin" : "Pin to the top", () => flagSession(id, "pinned",
                                                                                         !flags.pinned)]]),
    [flags.archived ? "Unarchive" : "Archive", () => flagSession(id, "archived", !flags.archived)],
    [extra.length ? "More actions…" : "Export…", () => popMenu(anchor, [
      ...extra,
      ["Export as a web page", () => { location.href = `/api/sessions/${id}/export`; }],
      ["Export as Markdown", () => { location.href = `/api/sessions/${id}/export?format=md`; }],
    ])],
    "-",
    ["Delete", () => deleteSession(id, title), "danger"],
  ];
}

const flagSession = guard(async (id, name, on, undone = false) => {
  const data = await api(`/api/sessions/${id}/flag`, { name, on });
  if (id === view.session) setState(data.state);
  await loadOverview();
  if (view.found) find.dispatchEvent(new Event("input"));     // a search showing it: found again, as it now is
  // archiving takes the session out of sight: one click brings it back, without a search for it
  toast(name === "pinned" ? (on ? "pinned to the top of the list" : "unpinned")
    : on ? "archived: out of the list, and found by search" : "back in the list",
  name === "archived" && on && !undone ? ["Undo", () => flagSession(id, name, false, true)] : null);
});

const renameSession = guard(async (id, title) => {
  const name = await askText("Rename", "A title for this session.", title || "", { action: "Rename" });
  if (!name) return;
  const data = await api(`/api/sessions/${id}/title`, { title: name });
  if (id === view.session) setState(data.state);
  await loadOverview();
});

const deleteSession = guard(async (id, title) => {
  const sure = await confirmDialog("Delete this session?", `“${title || id}”\nIt is moved to the trash folder in `
    + "Freehand's home, not erased. The files it changed stay as they are.", "Delete", { danger: true });
  if (!sure) return;
  view.deleting = id;                                 // its "deleted" event is this tab's own doing
  await api(`/api/sessions/${id}/delete`, {});
  const wasOpen = id === view.session;
  if (wasOpen) clearSession();
  await loadOverview();
  toast("moved to the trash", ["Undo", guard(async () => {
    const back = await api("/api/workbench/restore", { session: null, id });
    await loadOverview();
    if (wasOpen && !view.session) await openSession(back.id);
    toast("restored");
  })]);
});

const NEEDS_MODEL = "Connect a model to send this. Your message stays here until you do.";

// *still*: the same page drawn again in place (after Settings changed), not a new session arriving: it does not write
// itself again
function welcome(still = false) {
  const box = el("div", "welcome");
  const brand = el("div", "welcome-brand");
  for (const theme of ["light", "dark"]) {
    const logo = el("img", `on-${theme}`);
    logo.src = `logo-on-${theme}.svg`;
    logo.alt = "Freehand";
    brand.append(logo);
  }
  box.append(brand);
  const ready = !view.overview || view.overview.ready;
  if (ready && $("notice").querySelector("[data-needs-model]")) notice("");   // connected: said and done
  if (!ready) {
    box.append(el("h2", "welcome-title", "Welcome to Freehand"));
    // the services as Models offers them, each with its brand; one opens Models on adding it
    const setup = el("div", "setup");
    setup.append(el("p", "setup-lede", "Pick the service you have an account with to start."));
    const tiles = el("div", "setup-tiles");
    for (const [name, detail, tab] of [
      ["ChatGPT", "Use your ChatGPT plan", "chatgpt"],
      ["OpenAI", "API key", "openai"],
      ["Anthropic", "Claude models", "anthropic"],
      ["More services", "DeepSeek, OpenRouter, Gemini, Kimi, Qwen…", "more"]]) {
      const tile = el("button", "setup-tile");
      tile.type = "button";
      tile.dataset.service = tab;
      let mark;
      if (tab === "more") {
        mark = el("span", "svc-mark");
        mark.append(icon("plus"));
      } else mark = serviceTile(tab, name.slice(0, 1));
      const words = el("span", "words");
      words.append(el("b", "", name), el("span", "", detail));
      tile.append(mark, words, icon("chev"));
      tile.addEventListener("click", () => connect(tab));
      tiles.append(tile);
    }
    setup.append(tiles, el("p", "setup-note", "Freehand talks to the service directly, with your own account or key."));
    box.append(setup);
    return box;
  }
  const title = el("h2", "welcome-title welcome-tagline");
  const lettering = el("img");
  lettering.src = "welcome-tagline.svg";
  lettering.alt = "Give the model a freehand!";
  title.append(lettering);
  box.append(title);
  if (!still) window.freehandWelcomeMotion?.(box);
  if (view.overview) {                                // the next session's project, or its own persistent folder
    const where = el("button", "chip where");
    where.type = "button";
    where.title = view.cwd === null ? "Each conversation has its own local folder" : short(view.cwd);
    // no project is just a conversation, not a place to "work in"
    if (view.cwd === null) where.append(icon("folder"), el("b", "", "Conversation"), icon("chev"));
    else where.append(icon("folder"), el("span", "", "Work in"), el("b", "", baseName(view.cwd)), icon("chev"));
    where.addEventListener("click", () => pickProject(where));
    box.append(where);
  }
  return box;
}

// The welcome page's project picker: a panel of its own, as the model picker is, so that a long list scrolls under
// a search while "Add a project…" stays in reach, and it opens on whichever side of the chip has room.
function pickProject(anchor) {
  if (toggleMenuClosed(anchor)) return;
  closeMenus();
  view.menuFrom = anchor;
  anchor.setAttribute("aria-expanded", "true");
  const projects = sessionGroups(view.overview).filter((p) => !p.missing);
  const pop = el("div", "pop projects-menu");
  pop.setAttribute("role", "dialog");
  pop.setAttribute("aria-label", "Choose a project");
  pop.tabIndex = -1;
  const search = el("input");
  search.type = "search";
  search.placeholder = "Search projects";
  search.setAttribute("aria-label", "Search projects");
  search.autocomplete = "off";
  const list = el("div", "project-list");
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", "Projects");
  const add = el("button", "project-add");
  add.type = "button";
  add.append(icon("plus"), el("span", "menu-label", "Add a project…"));
  add.addEventListener("click", () => { closeMenus(); addProject(); });
  let shown = [], at = -1;
  const pick = (p) => { closeMenus(); openFolder(p.path); };
  const mark = () => list.querySelectorAll("button").forEach((b, i) => {
    b.classList.toggle("on", i === at);
    if (i === at) b.scrollIntoView({ block: "nearest" });
  });
  const draw = () => {
    const q = search.value.trim().toLowerCase();
    shown = projects.filter((p) => !q || `${p.name} ${p.path || ""}`.toLowerCase().includes(q));
    list.replaceChildren();
    shown.forEach((p, i) => {
      const current = p.path === view.cwd;
      const row = el("button", (current ? "current" : "") + (p.path === null ? " loose" : ""));
      row.type = "button";
      row.tabIndex = -1;
      row.setAttribute("role", "option");
      row.setAttribute("aria-selected", String(current));
      row.title = p.path === null ? "Each conversation has its own local folder" : p.path;
      const text = el("span", "project-text");
      text.append(el("span", "menu-label", p.path === null ? "Conversation" : p.name),
                  el("span", "overview-hint", p.path === null ? "Its own folder" : short(p.path)));
      row.append(icon("folder"), text);
      if (current) row.append(icon("check"));
      row.addEventListener("click", () => pick(p));
      row.addEventListener("pointermove", () => { if (at !== i) { at = i; mark(); } });
      list.append(row);
    });
    if (!shown.length) list.append(el("p", "empty", "No project matches"));
    at = q ? (shown.length ? 0 : -1) : shown.findIndex((p) => p.path === view.cwd);
    mark();
  };
  const keys = (event) => {
    if (event.isComposing) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (shown.length) at = (at + (event.key === "ArrowDown" ? 1 : shown.length - 1 + (at < 0 ? 1 : 0)))
        % shown.length;
      mark();
    } else if (event.key === "Enter" && shown[at] && !event.target.closest?.(".project-add")) {
      event.preventDefault();
      pick(shown[at]);
    }
  };
  pop.addEventListener("keydown", keys);
  search.addEventListener("input", draw);
  const searchable = projects.length > 6;             // a handful is read at a glance; a search would only crowd it
  if (searchable) pop.append(search);
  pop.append(list, add);
  draw();
  document.body.append(pop);
  const box = anchor.getBoundingClientRect();
  const chrome = pop.offsetHeight - list.offsetHeight;
  const want = Math.min(list.scrollHeight, 320);
  const roomBelow = innerHeight - box.bottom - 16, roomAbove = box.top - 16;
  // below the chip, as its chevron says, over the composer, when a fair part of the list fits there: above, it
  // would cover the page's title
  const below = roomBelow >= Math.min(want + chrome, 260) || roomBelow >= roomAbove;
  list.style.maxHeight = `${Math.max(96, Math.min(want, (below ? roomBelow : roomAbove) - chrome))}px`;
  const left = Math.min(Math.max(box.left + box.width / 2 - pop.offsetWidth / 2, 8), innerWidth - pop.offsetWidth - 8);
  pop.style.left = `${left}px`;
  pop.style.top = `${below ? box.bottom + 6 : Math.max(box.top - pop.offsetHeight - 6, 8)}px`;
  growFrom(pop, box, left, below);
  mark();
  (searchable ? search : pop).focus({ preventScroll: true });
  watchMenu(pop, anchor);
  return pop;
}

// ---- sessions -----------------------------------------------------------------------------------------------------
let sessionLoad = 0;
let sessionReady = null;

function stopListening() {
  sessionLoad += 1;                                  // even two loads of the same session can finish out of order
  notice("");
  if (dialog.open && dialog.classList.contains("rewind-dialog")) dialogResolve?.(null);
  view.reconnecting = false;
  if (view.stream) view.stream.close();
  view.stream = null;
  if (sessionReady) sessionReady();                   // close() does not settle a wait for the first event
  return sessionLoad;
}

// What is typed (and the images attached) belongs to the session it was typed in, a new session included: switching
// keeps it there and brings back the other one's. The text outlives a reload (localStorage), the images do not.
const drafts = (() => { try { return JSON.parse(localStorage.getItem("freehand.drafts") || "{}"); } catch { return {}; } })();
const draftImages = recall("freehand.draftImages", {}), draftFiles = recall("freehand.draftFiles", {});
for (const images of Object.values(draftImages)) {
  for (const image of images) image.url = `data:image/${/\.png$/i.test(image.name) ? "png" : "jpeg"};base64,${image.data}`;
}
const draftKey = () => view.session || `new:${view.cwd || ""}`;
let draftTimer = 0;
const draftsTouched = new Set();                      // only these are this tab's to write: another tab has its own
function saveDrafts() {
  clearTimeout(draftTimer);
  try {
    const stored = JSON.parse(localStorage.getItem("freehand.drafts") || "{}");
    for (const key of draftsTouched) { if (key in drafts) stored[key] = drafts[key]; else delete stored[key]; }
    draftsTouched.clear();
    const keys = Object.keys(stored);
    for (const key of keys.slice(0, Math.max(0, keys.length - 40))) delete stored[key];   // bounded
    localStorage.setItem("freehand.drafts", JSON.stringify(stored));
    keep("freehand.draftImages", draftImages);
    keep("freehand.draftFiles", draftFiles);
  } catch { /* full or private */ }
}
addEventListener("storage", (event) => {               // typed in another tab: known here, for a switch to it
  if (event.key !== "freehand.drafts") return;
  try {
    const stored = JSON.parse(event.newValue || "{}");
    for (const key of Object.keys(drafts)) if (!(key in stored) && !draftsTouched.has(key)) delete drafts[key];
    for (const [key, text] of Object.entries(stored)) {
      if (!draftsTouched.has(key) && key !== draftKey()) drafts[key] = text;
    }
    if (view.overview) drawSessions();               // a pen may have come or gone
  } catch { /* not ours to read */ }
});
// a reload or a closed window within the wait would lose the last words typed
addEventListener("pagehide", saveDrafts);
function keepDraft() {
  window.freehandSuggestions?.draftChanged();
  const key = draftKey(), had = hasDraft(key);
  if ((drafts[key] || "") !== input.value) draftsTouched.add(key);
  if (input.value) drafts[key] = input.value; else delete drafts[key];
  if (view.images.length || pendingAttachments().some((r) => r.image)) draftImages[key] = view.images;
  else delete draftImages[key];
  if (view.files.length || pendingAttachments().some((r) => !r.image)) draftFiles[key] = view.files;
  else delete draftFiles[key];
  clearTimeout(draftTimer);
  draftTimer = setTimeout(saveDrafts, 300);
  // the first character typed, or the last one taken out, moves the session in the sidebar and puts its pen on or off
  if (view.session && view.overview && had !== hasDraft(key)) drawSessions();
}
function bringDraft() {
  hidePopup();
  const key = draftKey();
  backlog.at = -1;
  input.value = drafts[key] || "";
  view.images = draftImages[key] || [];
  view.files = draftFiles[key] || [];
  drawThumbs();
  grow();
}

// Text that comes back to the input (a rewound message, messages a stop left unsent) goes before what is being
// typed there, never in its place.
function putInInput(text) {
  const typed = input.value;
  setInput(text + (typed.trim() ? "\n\n" + typed : ""), text.length);
  backlog.at = -1;
  grow();
}

// *loading*: the page has just loaded, and the input is empty because nothing has been brought to it yet, not
// because the draft of the new session was taken out
function clearSession(loading = false) {
  window.freehandSuggestions?.leave();
  if (!loading) keepDraft();
  keep("freehand.lastSession", "");
  stopListening();
  clearTimeout(view.retryTimer);
  Object.assign(view, { retry: null, callNodes: new Set(), session: null, stream: null,
    text: null, tool: null, group: null, waiting: [],
                       userMessages: new Set(), sent: [], workDescription: "" });
  bringDraft();
  setWorking(false);
  closeDrawer();
  if (location.hash) history.pushState(null, "", location.pathname);
  log.replaceChildren(welcome());
  toBottom();
  setState(null);
  window.freehandSuggestions?.resume();
  if (view.overview) drawSessions();
  // drawn again under a menu opened meanwhile (a project that has loaded): the menu keeps the focus, and stays open
  if (!document.querySelector(".pop")) $("input").focus();
}

// carry: the session is being made for what is in the input (picking a model, sending): the text and the images
// stay where they are, instead of the input showing the new session's empty draft
async function openSession(id, carry = false) {
  window.freehandSuggestions?.leave();
  const focusStart = typeof document === "undefined" ? null : document.activeElement;
  const load = stopListening();
  const current = () => load === sessionLoad;
  let data;
  try {
    data = await api(`/api/sessions/${id}`);
  } catch (err) {
    if (!current()) return false;
    window.freehandSuggestions?.resume();
    throw err;
  }
  if (!current()) return false;
  if (view.session !== id) {
    closeDrawer();
    if (carry) {
      const from = draftKey();
      delete drafts[from];
      draftsTouched.add(from);
      delete draftImages[from];
      delete draftFiles[from];
      view.session = id;
      keepDraft();
    } else {
      keepDraft();
      view.session = id;
      bringDraft();
    }
  }
  markSeen(id);
  keep("freehand.lastSession", id);
  if (location.hash !== `#${id}`) history.pushState(null, "", `#${id}`);    // Back goes to the one before
  setState(null);
  drawHistory(data.history, atWork(data.state));
  setState(data.state);
  window.freehandSuggestions?.resume();
  // Focus the loaded conversation now, not after the stream handshake: the person may navigate while it connects.
  if (typeof document === "undefined" || document.activeElement === focusStart
    || document.activeElement === document.body) $("input").focus();
  const project = data.state.project === undefined ? data.state.cwd : data.state.project;
  loadCommands(project);
  // a session whose folder is gone still opens: the sidebar then stays where it was
  if (project !== view.cwd) {
    await loadOverview(project, current).catch(() => { if (current()) drawSessions(); });
  }
  else drawSessions();
  if (!current()) return false;
  refreshChanged();
  await new Promise((resolve) => {                // the stream is listening before anything is sent to the session
    const stream = new EventSource(`/api/sessions/${id}/events`);
    view.stream = stream;
    const ready = () => {
      if (sessionReady === ready) sessionReady = null;
      resolve();
    };
    sessionReady = ready;
    let greeted = false;
    stream.onmessage = (message) => {
      if (!current() || view.session !== id || view.stream !== stream) {
        stream.close();
        ready();
        return;
      }
      const ev = JSON.parse(message.data);
      if (typeof notice === "function" && view.reconnecting) { view.reconnecting = false; notice(""); }
      if (ev.type === "hello" && greeted) {
        if (ev.resumed) {                             // server replayed missed events via Last-Event-ID
          show(ev);
          ready();
          return;
        }
        guard(openSession)(id);                       // gap exceeded buffer: reload history cleanly
        return;
      }
      if (ev.type === "hello") greeted = true;
      show(ev);
      ready();
    };
    stream.onerror = () => {
      if (greeted && current() && view.stream === stream && typeof notice === "function") {
        view.reconnecting = true;
        notice("Connection interrupted — reconnecting…");
        // The browser gives up when the server refuses (it restarted with a new address) and keeps trying while it
        // is gone: either way, ask the server, and say what the person can do, or pick up again once it is back.
        if (stream.readyState === EventSource.CLOSED) watchServer(id, stream);
      }
      ready();
    };
  });
  if (!current()) return false;
  return true;
}

function watchServer(id, stream) {
  const check = async () => {
    if (view.stream !== stream || view.session !== id) return;
    try {
      await api("/api/ping");
      if (view.stream !== stream || view.session !== id) return;
      view.reconnecting = false;
      notice("");
      guard(openSession)(id);                         // back: the session again, as it now is
    } catch (err) {
      if (view.stream !== stream || view.session !== id) return;
      notice(err.message);
      if (err.code === "gone") setTimeout(check, 3000);
    }
  };
  setTimeout(check, 1000);
}

async function createSession() {
  const extra = window.freehandNewSession?.() || {};      // a worktree of its own, chosen under the message
  const made = (id) => {
    dispatchEvent(new CustomEvent("freehand-session-created", { detail: { id, ...extra } }));
    return id;
  };
  try {
    return made((await api("/api/sessions", { ...locationBody(), ...extra })).id);
  } catch (err) {
    if (err.code !== "needs_trust") throw err;
    // the folder on a line of its own, where it can be read, and what trusting it does and does not mean
    const about = el("div");
    const folder = el("div", "trust-folder");
    folder.title = err.project;
    folder.append(icon("folder"), el("span", "", short(err.project)));
    about.append(folder, el("p", "", "Either way, commands run with your permissions: Freehand has no sandbox. "
      + "Use a container for code you do not trust."));
    const trusted = await choose("Do you trust the files in this folder?", about, [
      { value: true, label: "Yes, I trust this folder", detail: "Its AGENTS.md and project skills are loaded" },
      { value: false, label: "No", detail: "Its AGENTS.md and project skills are left out" }]);
    if (trusted === null) return null;
    await api("/api/trust", { cwd: view.cwd, trusted });
    return made((await api("/api/sessions", { ...locationBody(), ...extra })).id);
  }
}

async function ensureSession() {
  if (view.session) return true;
  if (view.opening) await view.opening.catch(() => {});   // the project just chosen, not the one before it
  if (view.session) return true;
  const id = await createSession();
  if (!id) return false;
  if (!(await openSession(id, true))) return false;
  const chosen = view.next || {};                     // picked on the new-session page: now the session's
  view.next = null;
  keep("next", null);
  for (const key of ["model", "reasoning_effort"]) {
    if (chosen[key] && chosen[key] !== view.state[key]) {
      setState((await api(at("config"), { key, value: chosen[key] })).state);
    }
  }
  return true;
}

// ---- the composer -------------------------------------------------------------------------------------------------
const input = $("input");

// ↑ and ↓ go through what you sent, as in a shell and in the terminal: this session's messages first (read back from
// the session, so in any browser), then what this browser sent in other sessions. Past the newest, ↓ brings back
// what you were typing.
const SENT_KEY = "freehand.sent";
const backlog = { at: -1, list: [], draft: "" };
function sentElsewhere() {
  try {
    const all = JSON.parse(localStorage.getItem(SENT_KEY) || "[]");
    return Array.isArray(all) ? all.filter((t) => typeof t === "string") : [];
  } catch {
    return [];
  }
}
function rememberSent(text) {
  const all = sentElsewhere().filter((t) => t !== text);
  all.push(text);
  try { localStorage.setItem(SENT_KEY, JSON.stringify(all.slice(-100))); } catch { /* full or private */ }
}
// Returns whether it moved through the history; when not, the key moves the caret as usual.
function backlogStep(older) {
  const before = input.value.slice(0, input.selectionStart), after = input.value.slice(input.selectionEnd);
  // a draft is left only from its very start (a long line wraps: ↑ first goes up its rows); a recalled message
  // from its first line, as before
  if (older && backlog.at < 0 && before) return false;
  if (older ? before.includes("\n") : backlog.at < 0 || after.includes("\n")) return false;
  if (backlog.at < 0) {
    backlog.list = [...new Set([...view.sent.slice().reverse(), ...sentElsewhere().reverse()])];
    backlog.draft = input.value;
  }
  const next = backlog.at + (older ? 1 : -1);
  if (next >= backlog.list.length) return false;
  backlog.at = next;
  setInput(next < 0 ? backlog.draft : backlog.list[next]);
  grow();
  backlog.at = next;
  return true;
}
// What the page puts in the input, through the editing commands, so Cmd+Z takes it back.
function setInput(text, caret = text.length) {
  window.freehandSuggestions?.editing();
  view.settingInput = true;
  input.focus();
  input.setSelectionRange(0, input.value.length);
  const done = text ? document.execCommand("insertText", false, text) : document.execCommand("delete");
  if (!done) input.value = text;
  view.settingInput = false;
  input.setSelectionRange(caret, caret);
}

function grow() {
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, innerHeight * 0.4)}px`;
  $("composer").classList.toggle("shell", input.value.startsWith("!"));
  drawSendButton();
  keepDraft();
}

// Shift+Enter inside a list: the next line starts with the next marker ("1. " -> "2. ", "- " -> "- "), and on an
// item left empty it ends the list instead, as text editors do. Returns null outside a list.
function continueList(text, at) {
  const start = text.lastIndexOf("\n", at - 1) + 1;
  const end = text.indexOf("\n", at) < 0 ? text.length : text.indexOf("\n", at);
  const m = /^(\s*)(?:(\d{1,3})([.)])|([-*•]))( +)/.exec(text.slice(start, end));
  if (!m || at < start + m[0].length) return null;
  if (!text.slice(start + m[0].length, end).trim()) {
    return { text: text.slice(0, start) + text.slice(start + m[0].length), at: start };
  }
  const marker = m[2] !== undefined ? `${Number(m[2]) + 1}${m[3]}` : m[4];
  const insert = `\n${m[1]}${marker}${m[5]}`;
  return { text: text.slice(0, at) + insert + text.slice(at), at: at + insert.length };
}

function drawThumbs() {
  drawSendButton();
  keepDraft();
  const box = $("thumbs");
  box.replaceChildren();
  box.hidden = !view.images.length && !view.files.length && !attachmentReads.some((r) => r.key === draftKey());
  view.files.forEach((file, i) => {
    if (file.path) { box.append(localFileCard(file, i)); return; }
    const chip = el("span", "file");
    chip.title = `${file.name} · ${file.text.length.toLocaleString()} characters, sent with the message`;
    const type = el("span", "attachment-type");
    type.innerHTML = fileIcon(file.name);
    chip.append(type, el("span", "", file.name),
                el("small", "sub", `Contents · ${file.size ? fileSize(file.size) : file.text.length + " chars"}`));
    const remove = el("button", "", "×");
    remove.type = "button";
    remove.setAttribute("aria-label", `Remove ${file.name}`);
    remove.addEventListener("click", () => { view.files.splice(i, 1); drawThumbs(); input.focus(); });
    chip.append(remove);
    box.append(chip);
  });
  view.images.forEach((image, i) => {
    const figure = el("figure", "image-thumb");
    const preview = el("button", "image-preview");
    preview.type = "button";
    preview.title = image.name + (image.size ? " · " + fileSize(image.size) : "");
    preview.setAttribute("aria-haspopup", "dialog");
    const img = el("img");
    img.src = image.url;
    img.alt = image.name;
    preview.append(img);
    preview.addEventListener("click", viewPicture);
    const remove = el("button", "icon image-remove");
    remove.type = "button";
    remove.title = "Remove";
    remove.setAttribute("aria-label", `Remove the image ${image.name}`);
    remove.append(icon("close"));
    remove.addEventListener("click", () => {
      const [gone] = view.images.splice(i, 1);
      if (gone?.url?.startsWith("blob:")) URL.revokeObjectURL(gone.url);
      drawThumbs();
      input.focus();
    });
    figure.append(preview, remove);
    box.append(figure);
  });
  for (const read of attachmentReads.filter((r) => r.key === draftKey())) {
    const chip = el("span", "file" + (read.error ? " bad" : " reading"));
    chip.append(el("span", "", read.name), el("small", "", read.error || "Reading contents…"));
    const remove = el("button", "", "×");
    remove.type = "button";
    remove.setAttribute("aria-label", `Remove ${read.name}`);
    remove.addEventListener("click", () => {
      read.cancelled = true;
      attachmentReads.splice(attachmentReads.indexOf(read), 1);
      drawThumbs();
    });
    chip.append(remove);
    box.append(chip);
  }
}

// Local file cards keep paths out of the editable message. Only the path goes to the model, not the thumbnail;
// images and text keep their existing content-attachment behavior. Shift-drop explicitly inserts editable paths.
const filePreviews = new WeakMap();
function localFileCard(file, index) {
  const card = el("figure", "file-card");
  card.title = file.path;
  const preview = el("img", "file-card-preview");
  preview.alt = "";
  preview.hidden = true;
  const showPreview = (url) => {
    if (!/^data:image\/png;base64,/.test(url || "")) return;
    preview.onload = () => { preview.hidden = false; };
    preview.onerror = () => { preview.hidden = true; };
    preview.src = url;
  };
  showPreview(file.preview);
  filePreviews.get(file)?.then(showPreview);
  const caption = el("figcaption", "file-card-caption");
  const type = el("span", "file-card-type");
  type.innerHTML = fileIcon(file.name);
  const info = el("div", "file-card-info");
  const ext = (file.name.match(/\.([a-z0-9]{1,10})$/i) || [])[1];
  const meta = el("small", "file-card-meta");
  const details = [ext?.toUpperCase(), Number.isFinite(file.size) ? fileSize(file.size) : ""].filter(Boolean);
  meta.append(el("span", "", "Local file"), document.createTextNode(details.length ? " · " + details.join(" · ") : ""));
  info.append(el("span", "file-card-name file-name", file.name), meta);
  const remove = el("button", "icon file-card-remove");
  remove.type = "button";
  remove.title = "Remove";
  remove.setAttribute("aria-label", `Remove ${file.name}`);
  remove.append(icon("close"));
  remove.addEventListener("click", () => { view.files.splice(index, 1); drawThumbs(); input.focus(); });
  caption.append(type, info, remove);
  card.append(preview, caption);
  return card;
}

// A browser cannot tell the page where a binary file lives. Desktop references never read it as text or upload it.
const TEXT_MAX = 200_000;
const TEXTISH = new RegExp("\\.(txt|md|markdown|rst|log|csv|tsv|json|jsonl|ya?ml|toml|ini|cfg|conf|env|xml|html?|css|"
  + "scss|less|js|mjs|cjs|jsx|ts|tsx|py|rb|go|rs|java|kt|kts|swift|c|h|cc|cpp|hpp|cs|m|mm|php|pl|lua|r|sql|sh|bash|"
  + "zsh|fish|ps1|bat|vue|svelte|tex|bib|diff|patch|proto|graphql|gradle|make|mk|cmake|dockerfile|gitignore|lock)$",
                         "i");
// Match text media types, not substrings: Office ZIP containers also have "openxmlformats" in their MIME type.
const TEXT_MIME =
  /^application\/(?:(?:[\w.-]+\+)?(?:json|xml)|(?:x-)?(?:yaml|toml|javascript|typescript|sh|sql))(?:;|$)/i;
const isText = (file) => /^text\//.test(file.type)
  || TEXT_MIME.test(file.type) || TEXTISH.test(file.name)
  || /^(Makefile|Dockerfile|LICENSE|README|Gemfile|Procfile)$/i.test(file.name);
const pathOf = (file) => (desktop && desktop.pathFor ? desktop.pathFor(file) : "");

const quotePath = (path) => /\s/.test(path) ? JSON.stringify(path) : path;
function insertPaths(paths) {
  const at = input.selectionStart, text = paths.map(quotePath).join(" ");
  const before = input.value.slice(0, at), after = input.value.slice(input.selectionEnd);
  const pad = before && !/\s$/.test(before) ? " " : "";
  setInput(before + pad + text + (after.startsWith(" ") ? "" : " ") + after, (before + pad + text).length + 1);
  grow();
}

const attachmentReads = [];
const pendingAttachments = () => attachmentReads.filter((r) => r.key === draftKey() && !r.error);
const fileSize = (n) => n < 1000 ? `${n} B` : n < 1e6 ? `${(n / 1000).toFixed(1)} KB` : `${(n / 1e6).toFixed(1)} MB`;
function attach(files, asPaths = false) {
  const paths = [], key = draftKey(), texts = view.files, images = view.images;
  // Hold the original draft's arrays, not view: a slow file read must never land in another conversation.
  draftFiles[key] = texts;
  draftImages[key] = images;
  for (const file of files) {
    const path = pathOf(file);
    if (path && asPaths) { paths.push(path); continue; }
    const image = /^image\/(png|jpeg|gif|webp)$/.test(file.type);
    const text = !/^image\//.test(file.type) && isText(file);
    if (!text && !image) {
      if (path) {
        if (texts.some((f) => f.path === path)) continue;
        const attached = { name: file.name, size: file.size, path };
        texts.push(attached);
        if (desktop?.thumbnailFor) {
          // A slow/unavailable system preview must not block sending, move drafts, or resurrect a removed file.
          const preview = Promise.resolve().then(() => desktop.thumbnailFor(file)).catch(() => "").then((url) => {
            if (texts.includes(attached) && /^data:image\/png;base64,/.test(url || "")) {
              attached.preview = url;
              saveDrafts();
            }
            return url;
          });
          filePreviews.set(attached, preview);
        }
        continue;
      }
      attachmentReads.push({ key, name: file.name, error: "Requires a local file path" });
      toast(`${file.name}: only images and text files go with a message here. Put it in the project and mention `
        + "it with @, or attach it as a local file in the desktop app");
      continue;
    }
    const read = { key, name: file.name || "image", image };
    attachmentReads.push(read);
    const limit = image ? 4e6 : TEXT_MAX;
    if (file.size > limit) { read.error = `Too large · limit ${fileSize(limit)}`; continue; }
    if (image && images.length + pendingAttachments().filter((r) => r.image).length > 8) {
      read.error = "Eight images at most";
      continue;
    }
    const promise = text ? file.text() : new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = () => reject(new Error("Could not read this image"));
      reader.readAsDataURL(file);
    });
    promise.then((data) => {
      if (read.cancelled) return;
      if (text && data.includes("\u0000")) throw new Error("Not a text file");
      if (text) texts.push({ name: file.name, size: file.size, text: data });
      else images.push({ name: read.name, size: file.size, data: data.split(",")[1], url: URL.createObjectURL(file) });
      draftFiles[key] = texts;
      draftImages[key] = images;
      attachmentReads.splice(attachmentReads.indexOf(read), 1);
    }).catch((err) => { if (!read.cancelled) read.error = err.message || "Could not read this file"; })
      .finally(() => { saveDrafts(); if (draftKey() === key) drawThumbs(); });
  }
  if (paths.length) { insertPaths(paths); toast("Paths inserted only — file contents are not attached"); }
  drawThumbs();
}

// Keep the existing model-facing representation: local paths, or text contents fenced under their name.
function withFiles(text, files) {
  const blocks = files.map((f) => {
    if (f.path) return quotePath(f.path);
    const longest = Math.max(2, ...[...f.text.matchAll(/`+/g)].map((m) => m[0].length));
    const fence = "`".repeat(longest + 1);
    const lang = (f.name.match(/\.(\w+)$/) || [])[1] || "";
    return `${f.name}:\n${fence}${lang.toLowerCase()}\n${f.text.replace(/\n$/, "")}\n${fence}`;
  });
  return [text, ...blocks].filter(Boolean).join("\n\n");
}

// Images kept with the session (a message's, given back by a rewind) into the input again.
async function attachStored(names) {
  const sid = view.session, key = draftKey(), images = view.images;
  const reads = (names || []).map((name) => ({ name, key, image: true }));
  attachmentReads.push(...reads);
  draftImages[key] = images;
  drawThumbs();
  for (const read of reads) {
    try {
      const response = await fetch(`/api/sessions/${sid}/images/${read.name}`);
      if (!response.ok) throw new Error("This image could not be read back");
      const blob = await response.blob();
      const data = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result).split(",")[1]);
        reader.onerror = reject;
        reader.readAsDataURL(blob);
      });
      if (!read.cancelled) {
        images.push({ name: read.name, data, size: blob.size, url: URL.createObjectURL(blob) });
        draftImages[key] = images;
        attachmentReads.splice(attachmentReads.indexOf(read), 1);
      }
    } catch { if (!read.cancelled) read.error = "This image could not be read back"; }
    if (draftKey() === key) drawThumbs();
  }
}

function syncOutbox() {
  const box = $("outbox");
  // Keep focused controls and expanded details attached across routine state refreshes.
  for (const node of [...box.children]) if (!view.waiting.includes(node)) node.remove();
  view.waiting.forEach((node, i) => { if (box.children[i] !== node) box.insertBefore(node, box.children[i] || null); });
  box.hidden = !view.waiting.length;
}

function removeWaiting(ev) {
  const i = view.waiting.findIndex((n) => ev.queue_id ? n.dataset.id === ev.queue_id
    : n.dataset.text === ev.text && (!ev.queued || n.dataset.mode !== "queue"));
  if (i !== -1) {
    const note = view.waiting.splice(i, 1)[0];
    note.remove();
    if (view.state) {
      const queued = [...(view.state.queued || [])], at = queued.indexOf(ev.text);
      if (at !== -1) queued.splice(at, 1);
      view.state = { ...view.state, queued };
      if (view.state.queued_messages) {
        view.state.queued_messages = view.state.queued_messages.filter((e) => e.id !== note.dataset.id);
      }
    }
  }
  syncOutbox();
}

function waitingNode(entry) {
  const sid = view.session;
  const node = el("div", "note queued");
  node.dataset.text = entry.text;
  node.dataset.mode = entry.mode || "";
  if (entry.id) node.dataset.id = entry.id;
  const details = el("details"), summary = el("summary");
  const how = entry.mode === "queue" ? "Queued for after this turn" : "Waiting to be sent";
  const message = splitMessageFiles(entry.text);
  const preview = message.text.split("\n")[0]
    || [...message.files, ...(entry.images || [])].map((file) => file.name).join(", ") || "Attached files";
  summary.append(el("span", "queue-preview", preview));
  summary.setAttribute("aria-label", how + ": " + preview);
  details.addEventListener("toggle", () => {
    summary.setAttribute("aria-label", details.open ? "Collapse queued message" : how + ": " + preview);
  });
  details.append(summary);
  const body = el("div", "queue-body", message.text);
  if (message.files.length) body.append(sentFileList(message.files));
  if (entry.images?.length) {
    const pics = el("div", "pics");
    for (const image of entry.images) {
      const img = el("img");
      img.src = image.url || `/api/sessions/${sid}/queued-images/${image.picture}`;
      img.alt = image.name;
      pics.append(img);
    }
    pics.addEventListener("click", viewPicture);
    body.append(pics);
  }
  details.append(body);
  const back = el("button", "link", "take back");
  back.type = "button";
  back.title = "Back into the input, before the model reads it";
  back.addEventListener("click", guard(async () => {
    back.disabled = true;
    try {
      // Read attachments before withdrawing: a failed read must leave the message safely in the queue.
      const images = await Promise.all((entry.images || []).map(async (image) => {
        if (image.data) return image;
        const response = await fetch(`/api/sessions/${sid}/queued-images/${image.picture}`);
        if (!response.ok) throw new Error("This image could not be read back");
        const blob = await response.blob();
        const url = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result));
          reader.onerror = reject;
          reader.readAsDataURL(blob);
        });
        return { name: image.name, data: url.split(",")[1], url, size: blob.size };
      }));
      const result = await api(`/api/sessions/${sid}/unqueue`, { text: entry.text, queue_id: entry.id });
      if (view.session === sid) {
        if (result.state) setState(result.state); else removeWaiting({ text: entry.text, queue_id: entry.id });
        restoreUserMessage(entry.text);
        view.images.push(...images);
        drawThumbs();
        keepDraft();
        input.focus();
      } else {
        // A navigation during the request must return input to its own conversation, not discard it.
        drafts[sid] = message.text + (drafts[sid] ? "\n\n" + drafts[sid] : "");
        draftFiles[sid] = [...(draftFiles[sid] || []), ...message.files];
        draftImages[sid] = [...(draftImages[sid] || []), ...images];
        draftsTouched.add(sid);
        saveDrafts();
      }
    } finally { back.disabled = false; }
  }));
  node.append(details, back);
  return node;
}

function syncWaiting(state) {
  if (state && !Array.isArray(state.queued_messages) && !Array.isArray(state.queued)) return;
  const entries = state?.queued_messages || (state?.queued || []).map((text) => ({ text }));
  const previous = [...view.waiting];
  view.waiting = entries.map((entry) => {
    const i = previous.findIndex((n) => entry.id ? n.dataset.id === entry.id : n.dataset.text === entry.text);
    return i < 0 ? waitingNode(entry) : previous.splice(i, 1)[0];
  });
  syncOutbox();
}

async function send(mode = "steer") {
  if (view.sending) return;                           // prevent duplicate turns on rapid double-Enter
  if (pendingAttachments().length) { toast("Wait for the attached files to finish reading"); return; }
  if (attachmentReads.some((r) => r.key === draftKey() && r.error)) {
    notice("Some attachments could not be added. Remove or reattach the failed files before sending.");
    return;
  }
  const text = input.value.trim();
  if (!text && !view.images.length && !view.files.length) return;
  if (text) rememberSent(text);
  backlog.at = -1;
  notice("");
  hidePopup();
  if (text.startsWith("!")) return runShell(text);
  if (input.value.startsWith("/")) {                 // " /like this" goes to the model as it is
    const ran = runCommand(text);
    if (ran === "ran") { setInput(""); grow(); return; }
    if (ran === "unknown") return;
  }
  // nothing to send it with yet: the way to connect comes first, before any question about the folder, and what
  // was written stays where it is
  if (!view.session && view.overview && view.overview.ready === false) {
    notice(NEEDS_MODEL);
    $("notice").firstChild.dataset.needsModel = "";  // the language of the page may change its words
    connect("chatgpt");
    return;
  }
  // Development windows can load new UI files against an older service that silently ignores mode.
  if (mode === "queue" && !view.overview?.message_modes?.includes("queue")) {
    notice("This running service cannot queue a separate turn. Your message has not been sent. "
      + "Wait for running tasks to finish, then restart the local service; reloading the window is not enough.");
    return;
  }
  view.sending = true;
  view.sentAt = Date.now();
  const images = view.images, files = view.files;
  const giveBack = () => { input.value = text; view.images = images; view.files = files; drawThumbs(); grow(); };
  input.value = "";
  view.images = [];
  view.files = [];
  drawThumbs();
  grow();
  try {
    if (!(await ensureSession())) { giveBack(); return; }
    log.querySelector(".welcome")?.remove();
    view.sentPics = images.length ? images.map((i) => i.url) : null;
    const body = { mode, text: withFiles(text, files), images: images.map(({ name, data }) => ({ name, data })) };
    const sentSession = view.session, sentState = view.state;
    const { result } = await api(at("message"), body);
    if (view.session !== sentSession) return;
    if (result === "queued") {
      view.sentPics = null;
      // New services publish the authoritative queue over SSE, including to other tabs. Never add a
      // receipt from a late HTTP acknowledgement: the model may already have consumed that message.
      if (!Array.isArray(view.state?.queued_messages)) {
        const entry = { text: body.text || "(see the image)", mode, images };
        view.waiting.push(waitingNode(entry));
        syncOutbox();
      }
    } else {
      view.turnStart = Date.now();
      // The event stream can finish a fast turn before its HTTP acknowledgement reaches this window.
      if (view.state === sentState) setState({ ...view.state, busy: true, stopping: false });
      loadOverview().catch(() => {});                 // on the sidebar's list from its first message
      view.relist = true;                             // and again once it is on disk: see model_call
    }
  } catch (err) {
    view.sentPics = null;
    giveBack();
    notice(err.message);
    if (/freehand login/.test(err.message)) connect("chatgpt");
  } finally {
    view.sending = false;
  }
}

const runShell = async (text) => {
  const share = !text.startsWith("!!");
  const command = text.slice(share ? 1 : 2).trim();
  if (!command) {
    notice("Write a command after ! to run it in your shell (!! keeps its output from the model).");
    return;
  }
  try {
    if (!(await ensureSession())) return;
    input.value = "";
    grow();
    log.querySelector(".welcome")?.remove();
    await api(at("shell"), { command, share });
  } catch (err) {
    if (!input.value.trim()) putInInput(text);       // not run: the command back, to try again
    notice(err.message);
  }
};

// What typing "/" offers. Each does its thing here, in the page; nothing of it goes to the model.
const COMMANDS = [
  ["/new", "start a new session in this folder", () => clearSession()],
  ["/model", "switch the model", () => pickModelAndEffort()],
  ["/effort", "reasoning effort", () => pickEffort($("model"))],
  ["/diff", "what the files changed since your last message", () => showChanges()],
  ["/undo", "put the files back as they were before your last message", () => undo()],
  ["/rewind", "go back to before one of your messages", () => pickRewind()],
  ["/context", "look inside the model's context", () => showContext()],
  ["/rename", "give this session a title",
   () => (view.session ? renameSession(view.session, view.state.title) : toast("there is no session yet"))],
  ["/export", "save this session as a web page",
   () => (view.session ? (location.href = at("export")) : toast("there is no session yet"))],
  ["/copy", "copy the model's last reply", () => copyLast()],
  ["/pin", "pin this session to the top of its project, or unpin it",
   () => (view.session ? flagSession(view.session, "pinned", !view.state.pinned) : toast("there is no session yet"))],
  ["/archive", "archive this session (search still finds it)",
   () => (view.session ? flagSession(view.session, "archived", !view.state.archived)
     : toast("there is no session yet"))],
  ["/mcp", "MCP servers", () => openSettings("mcp")],
  ["/skills", "the skills a session here is told about", () => openSettings("skills")],
  ["/login", "sign in, or add an API key", () => openSettings("account")],
  ["/settings", "theme, notifications and the rest", () => openSettings("defaults")],
  ["/help", "keys and commands", () => help()],
];

// "ran", "unknown" (said so, the text stays in the input), or "message": a command that is a message (the server
// puts in its text), or a path such as /usr/local/bin, sent as it is.
function runCommand(text) {
  const name = text.split(/\s/)[0];
  const found = COMMANDS.find((c) => c[0] === name);
  if (found) { found[2](); return "ran"; }
  if (view.commands.some((c) => `/${c.name}` === name.toLowerCase())) return "message";
  if (name.slice(1).includes("/") || name === "/") return "message";
  const near = [...COMMANDS.map((c) => c[0]), ...view.commands.map((c) => `/${c.name}`)]
    .find((c) => c.slice(1, 3) === name.slice(1, 3));
  notice(`${name} is not a command here${near ? ` (${near}?)` : ""}. Type / to see them; `
    + "start with a space to send it to the model as it is.");
  return "unknown";
}

let fileQuery = 0, fileSuggestPending = false;
function showPopup(items, pick) {
  if (items.length) window.freehandSuggestions?.cancel();
  const popup = $("popup");
  view.popupItems = items;
  view.popupPick = pick;
  view.popupAt = Math.min(view.popupAt, Math.max(items.length - 1, 0));
  popup.replaceChildren();
  popup.hidden = !items.length;
  items.forEach((item, i) => {
    const button = el("button", i === view.popupAt ? "on" : "");
    button.type = "button";
    button.setAttribute("role", "option");
    button.setAttribute("aria-selected", String(i === view.popupAt));
    button.append(el("span", "k", item.key), el("span", "d", item.detail || ""));
    button.addEventListener("mousedown", (event) => { event.preventDefault(); pick(item); });
    popup.append(button);
  });
  popup.querySelector(".on")?.scrollIntoView({ block: "nearest" });
}

function hidePopup() {
  fileQuery += 1;
  fileSuggestPending = false;
  $("popup").hidden = true;
  view.popupItems = [];
  view.popupAt = 0;
}

async function suggest() {
  const mine = ++fileQuery, draft = draftKey();
  fileSuggestPending = false;
  const before = input.value.slice(0, input.selectionStart);
  if (/^\/[\w-]*$/.test(before)) {
    const word = before.toLowerCase();
    const items = [...COMMANDS.filter((c) => c[0].startsWith(word)).map(([key, detail, run]) => ({ key, detail, run })),
                   ...view.commands.filter((c) => `/${c.name}`.startsWith(word))
                     .map((c) => ({ key: `/${c.name}`, detail: c.description, message: true }))];
    showPopup(items, (item) => {
      hidePopup();
      if (item.message) {                             // a command that is a message: written out, for its words
        const rest = input.value.slice(input.selectionStart).replace(/^\s+/, "");
        setInput(`${item.key} ${rest}`, item.key.length + 1);
        grow();
        return;
      }
      // the command's word goes; what was written after it stays
      setInput(input.value.slice(input.selectionStart).replace(/^\s+/, ""), 0);
      grow();
      item.run();
    });
    return;
  }
  const mention = before.match(/(^|\s)@([^\s@]*)$/);
  const workdir = view.state?.cwd || view.cwd;
  if (mention && workdir) {
    fileSuggestPending = true;
    const { files } = await api(`/api/files?cwd=${encodeURIComponent(workdir)}&q=${encodeURIComponent(mention[2])}`)
      .catch(() => ({ files: [] }));
    if (mine !== fileQuery) return;
    fileSuggestPending = false;
    if (draft !== draftKey() || document.activeElement !== input
        || input.value.slice(0, input.selectionStart) !== before) return;
    showPopup(files.map((f) => ({ key: f })), (item) => {
      const start = before.length - mention[2].length - 1;
      setInput(input.value.slice(0, start) + item.key + " " + input.value.slice(input.selectionStart),
               start + item.key.length + 1);
      hidePopup();
      grow();
    });
    return;
  }
  hidePopup();
}

function copyLast() {
  const says = log.querySelectorAll(".say:not(.think)");
  if (says.length) copy(says[says.length - 1].dataset.raw || says[says.length - 1].textContent, "reply copied");
  else toast("nothing to copy yet");
}

function help() {
  openDialog((box, done) => {
    box.append(el("h2", "", "Keys and commands"));
    const list = el("div", "list");
    const rows = [["Enter", "send; while working, steer"], [`${MOD}Enter`, "queue until the current turn finishes"],
      ["Shift+Enter", "a new line"],
                  ["↑ ↓", "what you sent before"], ["Esc", "stop the model; close a menu or panel"],
                  [NEW_KEY, "new session"], [`${MOD}K`, "sessions, projects and actions"],
                  [`${MOD}B`, "show or hide the sidebar"],
                  [`${MOD},`, "settings"], [`${MOD}/`, "this list"], ["F2", "rename this session"],
                  ...(desktop ? [[`${MOD}F`, "find in this conversation"]] : []),
                  ["@", "mention a file"], ["!command", "run in your own shell and share it"],
                  ["!!command", "run without sharing"], ...COMMANDS.map(([k, d]) => [k, d]),
                  ...view.commands.map((c) => [`/${c.name}`, `${c.description} (sent to the model)`])];
    for (const [key, detail] of rows) {
      const row = el("button");
      row.type = "button";
      row.append(el("span", "k", key), el("span", "d", detail));
      list.append(row);
    }
    box.append(list);
    const row = el("div", "row");
    const ok = el("button", "btn ink", "Close");
    ok.addEventListener("click", () => done(null));
    row.append(ok);
    box.append(row);
  });
}

// ---- model and effort ---------------------------------------------------------------------------------------------
// Before there is a session, what is picked is kept here and set when the first message makes one: picking a model
// does not start a session (nor ask whether the folder is trusted).
const nextModel = () => ({ model: view.next?.model || view.overview?.model,
                           reasoning_effort: view.next?.reasoning_effort || view.overview?.reasoning_effort });
const chooseNext = (key, value) => {
  view.next = { ...(view.next || {}), [key]: value };
  keep("next", view.next);
  drawModel();
};

// One panel from the chip, as model pickers go: a search, the models, and the reasoning effort under them. It opens
// at once with the list fetched last (the server keeps it too: a gateway's takes seconds), and a fresh list, fetched
// as it opens, takes its place.
const fetchModels = () => (view.session ? api(at("models"))
  : api(withCwd("/api/models")).then((got) => ({ ...got, current: nextModel().model })));

function prefetchModels() {
  if (view.modelsLoading) return view.modelsLoading;
  view.modelsLoading = fetchModels()
    .then((got) => { view.models = got.models || []; view.modelsError = null; })
    .catch((err) => { if (!view.models) view.modelsError = err.message; })
    .finally(() => { view.modelsLoading = null; });
  return view.modelsLoading;
}

const modelNow = () => (view.state ? view.state.pending?.model || view.state.model : nextModel().model);

const chooseModel = guard(async (picked) => {
  closeMenus();
  input.focus();                                      // back to writing the message the model was picked for
  if (!view.session) {
    chooseNext("model", picked);
    toast(`model: ${picked}, for this new session`);
  } else if (picked !== modelNow() || view.state.pending?.model) {
    setState((await api(at("config"), { key: "model", value: picked })).state);
    toast(view.state.busy ? `model: ${picked}, from your next message` : `model: ${picked}`);
  }
  const recent = recall("freehand.recentModels", []).filter((n) => n !== picked);
  keep("freehand.recentModels", [picked, ...recent].slice(0, 8));
});

const setEffort = guard(async (effort) => {
  if (!view.session) chooseNext("reasoning_effort", effort);
  else setState((await api(at("config"), { key: "reasoning_effort", value: effort })).state);
  input.focus();
});
const effortNow = () => (view.state ? view.state.pending?.reasoning_effort || view.state.reasoning_effort
  : nextModel().reasoning_effort);

function pickModelAndEffort() {
  const anchor = $("model");
  if (toggleMenuClosed(anchor)) return;
  closeMenus();
  view.menuFrom = anchor;
  anchor.setAttribute("aria-expanded", "true");
  const pop = el("div", "pop models");
  pop.setAttribute("role", "dialog");
  pop.setAttribute("aria-label", "Model and reasoning effort");
  const search = el("input");
  search.type = "search";
  search.placeholder = "Search models";
  search.setAttribute("aria-label", "Search models");
  search.autocomplete = "off";
  const list = el("div", "model-list");
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", "Models");
  let shown = [], at = -1;
  // a star on each model, as bookmarks have it: on the row under the pointer, and kept in sight once starred.
  // From the keyboard, Mod-D stars the highlighted one.
  const favorites = new Set(recall("freehand.favoriteModels", []));
  const toggleFavorite = (name) => {
    if (favorites.has(name)) favorites.delete(name); else favorites.add(name);
    keep("freehand.favoriteModels", [...favorites]);
    draw();
    at = shown.indexOf(name);
    mark();
    search.focus();
  };
  const mark = () => {
    list.querySelectorAll("button").forEach((b, i) => {
    b.classList.toggle("on", i === at);
    if (i === at) b.scrollIntoView({ block: "nearest" });
    });
  };
  const draw = () => {
    const typed = search.value.trim(), q = typed.toLowerCase(), now = modelNow();
    const matches = (name) => `${name} ${modelLabel(name)}`.toLowerCase().includes(q);
    list.replaceChildren();
    if (!view.models) {
      list.append(el("p", "empty", view.modelsError || "Loading models…"));
      shown = [...new Set([...favorites, ...recall("freehand.recentModels", [])])].filter(matches);
      if (typed && !shown.length) shown.push(typed);
    } else {
      // where the service names none (a gateway without /models), the model in use is still there to see
      shown = [...new Set([...favorites, ...recall("freehand.recentModels", []), ...view.models,
                           ...(now && !view.models.length ? [now] : [])])].filter(matches);
      // a name the service does not list can still be used, as the terminal's /model takes it
      if (typed && !shown.length) shown.push(typed);
    }
    let section = "";
    const recent = recall("freehand.recentModels", []);
    shown.forEach((name, i) => {
      const group = favorites.has(name) ? "Favorites" : recent.includes(name) ? "Recent" : "All models";
      if (group !== section) { list.append(el("h3", "model-heading", group)); section = group; }
      const listed = view.models?.includes(name) || favorites.has(name) || recent.includes(name) || name === now;
      const button = el("button", name === now ? "current" : "");
      button.type = "button";
      button.tabIndex = -1;
      button.setAttribute("role", "option");
      button.setAttribute("aria-selected", String(name === now));
      button.append(listed ? modelName(name, modelLabel(name)) : el("span", "name", `Use “${name}”`));
      if (name === now) button.append(icon("check"));  // by the name, so the sources stay in one column
      const source = listed ? modelSource(name) : "";
      if (source) button.append(el("span", "source", source));
      button.title = name;
      if (listed) {                                   // a name only typed is not one to keep
        const starred = favorites.has(name);
        const star = el("span", starred ? "star on" : "star");
        star.title = `${starred ? "Remove from favorites" : "Add to favorites"} (${MOD}D)`;
        star.append(icon("star"));
        button.append(star);
      }
      button.addEventListener("click", (event) => {
        if (event.target.closest(".star")) toggleFavorite(name); else chooseModel(name);
      });
      button.addEventListener("pointermove", () => { if (at !== i) { at = i; mark(); } });
      list.append(button);
    });
    if (view.models && !view.models.length && !typed) {
      list.append(el("p", "empty", "This service does not list its models. Type a model's name to use it."));
    }
    at = q ? (shown.length ? 0 : -1) : Math.max(shown.indexOf(now), shown.length ? 0 : -1);
    mark();
  };
  search.addEventListener("input", draw);
  search.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (shown.length) at = (at + (event.key === "ArrowDown" ? 1 : shown.length - 1)) % shown.length;
      mark();
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (shown[at]) chooseModel(shown[at]);
    } else if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "d") {
      event.preventDefault();
      if (shown[at] && list.querySelectorAll("button")[at]?.querySelector(".star")) toggleFavorite(shown[at]);
    }
  });
  const efforts = el("div", "efforts");
  efforts.append(el("span", "sub", "Reasoning effort"));
  {
    const row = el("div", "seg");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", "Reasoning effort");
    for (const effort of view.overview.efforts) {
      const button = el("button", effort === effortNow() ? "on" : "", effortName(effort));
      button.type = "button";
      button.setAttribute("aria-pressed", String(effort === effortNow()));
      button.addEventListener("click", () => { closeMenus(); setEffort(effort); });
      row.append(button);
    }
    efforts.append(row);
  }
  pop.append(search, list, efforts);
  draw();
  document.body.append(pop);
  const place = () => {
    const box = anchor.getBoundingClientRect();
    const room = Math.max(box.top, innerHeight - box.bottom) - 16;
    list.style.maxHeight = `${Math.max(120, Math.min(340, room - (pop.offsetHeight - list.offsetHeight)))}px`;
    const below = box.bottom + 6 + pop.offsetHeight < innerHeight;
    const left = Math.min(Math.max(box.right - pop.offsetWidth, 8), innerWidth - pop.offsetWidth - 8);
    pop.style.left = `${left}px`;
    pop.style.top = `${below ? box.bottom + 6 : Math.max(box.top - pop.offsetHeight - 6, 8)}px`;
    growFrom(pop, box, left, below);
  };
  place();
  search.focus({ preventScroll: true });
  watchMenu(pop, anchor);
  prefetchModels().then(() => { if (pop.isConnected) { draw(); place(); } });
}

function pickEffort(anchor) {
  popMenu(anchor, ["reasoning effort", ...view.overview.efforts.map((effort) => [
    effort + (effort === effortNow() ? "  ✓" : ""), () => setEffort(effort)])]);
}

// ---- the drawer: changes, context ---------------------------------------------------------------------------------
let drawerFocusFrom = null;
function openDrawer(kind, title, tools, body) {
  if (!view.drawer) drawerFocusFrom = document.activeElement;
  const reading = readingPosition();
  if (view.drawer === "files" && kind !== "files") savePreviewScroll();
  if (view.drawer !== kind) drawerRequest++;
  view.drawer = kind;
  $("drawer-title").textContent = title;
  $("drawer-tools").replaceChildren(...tools);
  const container = $("drawer-body");
  if (kind === "files") {
    // Replace the header without moving the still-connected document host (PDF viewers reload on reparenting).
    for (const node of [...container.childNodes]) if (!body.includes(node)) node.remove();
    body.forEach((node, i) => { if (container.childNodes[i] !== node) container.insertBefore(node,
      container.childNodes[i] || null); });
  } else container.replaceChildren(...body);
  $("drawer").classList.toggle("document-preview", kind === "files");
  $("drawer-body").scrollTop = 0;
  $("drawer").hidden = false;
  $("app").classList.add("drawer");
  window.freehandPanels?.drawTabs(kind);
  restoreReading(reading);
  $("app").classList.remove("nav");
  drawSideButtons();
}

// an empty panel says what would be there, and how it gets there, in the middle of the space it would fill
function panelEmpty(glyph, title, detail, ...actions) {
  const box = el("div", "panel-empty");
  const mark = el("span", "mark");
  mark.append(icon(glyph));
  box.append(mark, el("h3", "", title));
  if (detail) box.append(el("p", "", detail));
  if (actions.length) {
    const row = el("div", "actions");
    row.append(...actions);
    box.append(row);
  }
  return box;
}

function closeDrawer() {
  const returnFocus = $("drawer").contains(document.activeElement);
  const reading = readingPosition();
  if (view.drawer === "files") savePreviewScroll();
  drawerRequest++;
  view.drawer = null;
  view.drawerCommit = null;
  $("drawer").hidden = true;
  $("app").classList.remove("drawer", "nav");
  window.freehandPanels?.drawTabs(null);
  restoreReading(reading);
  drawSideButtons();
  if (returnFocus) {
    const target = drawerFocusFrom?.isConnected && drawerFocusFrom.checkVisibility()
      && drawerFocusFrom !== document.body ? drawerFocusFrom : document.querySelector(".panel-toggle");
    target?.focus({ preventScroll: true });
  }
  drawerFocusFrom = null;
}

// Overview counts use the same checkpoint as Undo and the Changes panel, not the repository's working-tree count.
const since = (label) => (label ? `since “${label.length > 60 ? label.slice(0, 59) + "…" : label}”`
  : "since your last message");
let changesRequest = 0;
function setChanges(data) {
  changesRequest += 1;
  view.changes = data;
  dispatchEvent(new Event("freehand-changes"));
}
const refreshChanged = guard(async () => {
  if (!view.session) { setChanges(null); return; }
  const load = sessionLoad, request = ++changesRequest;
  const data = await api(at("changes")).catch(() => ({ files: [] }));
  if (load !== sessionLoad || request !== changesRequest) return;
  setChanges({ files: data.files, label: data.label });
  if (view.drawer === "changes" && !view.drawerCommit) showChanges(null, null, true);
});
let changedTimer = 0;
const refreshChangedSoon = () => { clearTimeout(changedTimer); changedTimer = setTimeout(refreshChanged, 700); };

const diffPreferences = { split: recall("freehand.diffSplit", false), wrap: recall("freehand.diffWrap", false) };
let diffKey = "", diffData = null;
const showChanges = guard(async (commit, to, background = false) => {
  if (!view.session) { toast("no session yet"); return; }
  const load = sessionLoad;
  const query = commit ? `?commit=${encodeURIComponent(commit)}${to ? `&to=${encodeURIComponent(to)}` : ""}` : "";
  const key = `${view.session}:${commit || ""}:${to || ""}`;
  const same = view.drawer === "changes" && diffKey === key;
  if (!background && !same) {
    view.drawerCommit = commit || null;
    openDrawer("changes", "Changes", [], [el("p", "lede", "Loading changes…")]);
  }
  const request = ++drawerRequest;
  let data;
  try { data = await api(at("changes") + query); }
  catch (error) {
    if (load !== sessionLoad || request !== drawerRequest || view.drawer !== "changes") return;
    if (!background) {
      const retry = el("button", "btn", "Try again");
      retry.addEventListener("click", () => showChanges(commit, to));
      $("drawer-body").replaceChildren(el("p", "lede", error.message), retry);
    }
    return;
  }
  if (load !== sessionLoad || request !== drawerRequest || view.drawer !== "changes") return;
  diffData = { data, commit, to, key };
  drawChanges(same);
});
async function revertFiles(paths) {
  const sure = await confirmDialog(`Revert ${paths.length === 1 ? paths[0] : plural(paths.length, "file")}?`,
    `Back as ${paths.length === 1 ? "it was" : "they were"} ${since(diffData?.data?.label)}. The other files keep `
    + "their changes; the model is told with your next message.", "Revert", { danger: true });
  if (!sure) return;
  const done = await api(at("revert-files"), { paths });
  toast(done.files.length ? `Reverted ${plural(done.files.length, "file")}` : "Nothing to revert");
  showChanges(null, null, true);
}

function drawChanges(preserve = true) {
  const { data, commit, key } = diffData;
  const pane = $("drawer-body"), scroll = preserve ? pane.scrollTop : 0;
  const folded = preserve ? new Set([...pane.querySelectorAll(".d-file:not([open])")].map((n) => n.dataset.path))
    : new Set();
  const horizontal = new Map([...pane.querySelectorAll(".d-file")].map((n) =>
    [n.dataset.path, n.querySelector(".d-body").scrollLeft]));
  const top = pane.getBoundingClientRect().top;
  const old = preserve && [...pane.querySelectorAll(".d-file")].find((n) => n.getBoundingClientRect().bottom > top);
  const anchor = old ? { path: old.dataset.path, y: old.getBoundingClientRect().top } : null;
  const body = [];
  if (data.off) body.push(panelEmpty("pencil", "Changes are not tracked here", data.off));
  else if (!data.files.length) body.push(panelEmpty("pencil", commit ? "Nothing changed" : "No changes yet",
    "No file has changed" + (commit ? " in that turn." : ` ${since(data.label)}. What the model edits shows up `
      + "here, to review before you keep it.")));
  else {
    const added = data.files.reduce((n, f) => n + f.added, 0), deleted = data.files.reduce((n, f) => n + f.deleted, 0);
    const lede = el("p", "lede", `${plural(data.files.length, "file")} · `);
    lede.append(el("span", "plus", `+${added}`), " ", el("span", "minus", `−${deleted}`),
                commit ? " in that turn" : ` ${since(data.label)}`);
    const list = el("div", "d-list");
    const diff = el("div", "diff" + (diffPreferences.wrap ? " wrap" : ""));
    diff.innerHTML = diffHtml(data.patch, diffPreferences.split);
    diff.querySelectorAll(".d-file").forEach((n) => {
      n.open = !folded.has(n.dataset.path);
      n.querySelector(".d-body").scrollLeft = horizontal.get(n.dataset.path) || 0;
      const tools = el("div", "d-tools");
      if (window.freehandWorkbench) {
        const comment = el("button", "quiet review-feedback", "Comment / feedback");
        comment.addEventListener("click", () => window.freehandWorkbench.feedback(n.dataset.path));
        tools.append(comment);
      }
      // one file back as it was before your message; the others stay (undo puts back all of them)
      if (!commit && !(view.state && atWork(view.state))) {
        const back = el("button", "quiet danger", "Revert this file…");
        back.addEventListener("click", () => guard(revertFiles)([n.dataset.path]));
        tools.append(back);
      }
      n.append(tools);
      n.querySelector(".d-body").addEventListener("click", (event) => {
        const num = event.target.closest(".d-num");
        if (!num || !window.freehandWorkbench) return;
        const text = num.parentElement.querySelector(".d-text")?.textContent || "";
        window.freehandWorkbench.feedback(n.dataset.path, num.dataset.line, text);
      });
    });
    const names = { A: "Added", M: "Changed", D: "Removed" };
    for (const f of data.files) {
      const row = el("button");
      row.type = "button";
      row.dataset.path = f.path;
      row.append(el("span", `st ${f.status}`, names[f.status] || f.status), el("span", "path", "\u200e" + f.path),
                 el("span", "plus", f.binary ? "" : `+${f.added}`),
                 el("span", "minus", f.binary ? "bin" : `−${f.deleted}`));
      row.addEventListener("click", () => {
        const target = [...diff.querySelectorAll(".d-file")].find((n) => n.dataset.path === f.path);
        if (target) { target.open = true; target.scrollIntoView({ block: "start" }); }
      });
      list.append(row);
    }
    // what changed, in one line, with the way to take all of it back beside it
    const summary = el("div", "d-summary");
    summary.append(lede);
    if (!commit && !(view.state && atWork(view.state))) {
      const button = el("button", "btn undo-these", "Undo these");
      button.type = "button";
      button.title = `Put every file back as it was ${since(data.label)}`;
      button.addEventListener("click", () => undo());
      summary.append(button);
    }
    // one file needs no list of files: its diff says which it is
    body.push(...(data.files.length > 1 ? [summary, list] : [summary]), diff);
    if (data.cut) body.push(el("p", "lede", "The diff is long; only its beginning is shown."));
  }
  const tools = [];
  for (const [key, label, glyph] of [["split", "Side by side", "columns"], ["wrap", "Wrap long lines", "wrap"]]) {
    const button = el("button", "icon toggle");
    button.type = "button";
    button.append(icon(glyph));
    button.title = label;
    button.setAttribute("aria-pressed", String(diffPreferences[key]));
    button.setAttribute("aria-label", key === "split" ? "Side-by-side diff" : "Wrap diff lines");
    button.addEventListener("click", () => {
      diffPreferences[key] = !diffPreferences[key];
      keep(key === "split" ? "freehand.diffSplit" : "freehand.diffWrap", diffPreferences[key]);
      drawChanges();
      $("drawer-tools").querySelectorAll("button")[key === "split" ? 0 : 1]?.focus({ preventScroll: true });
    });
    if (data.files.length) tools.push(button);
  }
  openDrawer("changes", commit ? "What that turn changed" : cap(`changes ${since(data.label)}`), tools, body);
  view.drawerCommit = commit || null;
  diffKey = key;
  pane.scrollTop = scroll;
  pane.querySelectorAll(".d-file").forEach((n) => {
    n.querySelector(".d-body").scrollLeft = horizontal.get(n.dataset.path) || 0;
  });
  if (anchor) {
    const target = [...pane.querySelectorAll(".d-file")].find((n) => n.dataset.path === anchor.path);
    if (target) pane.scrollTop += target.getBoundingClientRect().top - anchor.y;
  }
  const mark = () => {
    if (view.drawer !== "changes") return;
    const edge = pane.getBoundingClientRect().top + 8;
    const files = [...pane.querySelectorAll(".d-file")];
    const current = files.find((n) => n.getBoundingClientRect().bottom > edge) || files.at(-1);
    pane.querySelectorAll(".d-list button").forEach((n) => {
      if (n.dataset.path === current?.dataset.path) n.setAttribute("aria-current", "true");
      else n.removeAttribute("aria-current");
    });
  };
  pane.onscroll = mark;
  mark();
}

const undo = guard(async () => {
  if (!view.session || !view.state) { toast("no session yet"); return; }
  if (view.state.busy) { toast("this waits until the model is done"); return; }
  const data = await api(at("changes"));
  if (data.off) { notice(data.off); return; }
  if (!data.files.length) { toast("no file has changed since your last message"); return; }
  const verbs = { A: "remove ", M: "restore", D: "restore" };
  const lines = data.files.map((f) => `${verbs[f.status] || f.status}  ${f.path}`);
  const listing = el("div", "files-list", lines.join("\n"));
  listing.style.whiteSpace = "pre";
  const about = `The files go back to how they were before “${data.label}”. `
    + "The model is told with your next message.";
  const sure = await confirmDialog("Undo these changes?", about, "Yes, restore these files", { extra: listing });
  if (!sure) return;
  const done = await api(at("undo"), {});
  setState(done.state);
  toast(`${plural(done.files.length, "file")} restored`);
  await refreshChanged();
  if (view.drawer === "changes" && !view.drawerCommit) showChanges();   // what is left to undo, if anything
});

async function rewindPreview(id, n) {
  const base = `/api/sessions/${id}`;
  try { return await api(`${base}/rewind-preview?n=${n}`); }
  catch (error) { if (error.httpStatus !== 404) throw error; }
  // Source-mode desktop can show new UI while an older service keeps a turn alive. Its existing diff API
  // can preview a recorded checkpoint; never substitute the latest turn for the message the person chose.
  const { history, state } = await api(base);
  if (state && atWork(state)) throw new Error("This waits until the model is done.");
  const start = history.findIndex(event => event.type === "user" && event.n === n);
  if (start < 0) throw new Error("There is no such message to go back to.");
  const later = history.slice(start + 1);
  const next = later.findIndex(event => event.type === "user" && Number.isInteger(event.n));
  const turn = next < 0 ? later : later.slice(0, next);
  const checkpoint = turn.find(event => event.type === "changes" && /^[a-f0-9]{7,64}$/.test(event.commit || ""));
  if (!checkpoint) {
    if (next < 0) {
      const current = await api(`${base}/changes`);
      if (!current.off && current.label === history[start].text.slice(0, 200) && !current.files.length) return current;
    }
    throw Object.assign(new Error("This running service cannot preview this message. "
      + "You can still choose whether to revert files; they will be checked when you confirm."),
      { code: "preview_unsupported" });
  }
  const owned = new Set(later.filter(event => event.type === "changes")
    .flatMap(event => (event.files || []).map(file => file.path)));
  const data = await api(`${base}/changes?commit=${encodeURIComponent(checkpoint.commit)}`);
  if (!Array.isArray(data.files)) throw new Error("The service returned an invalid file preview.");
  return { ...data, files: data.files.filter(file => owned.has(file.path)), legacy: true,
    partial: later.some(event => event.type === "changes" && event.files?.length >= 200) };
}

function confirmRewind(id, n) {
  return openDialog((box, done) => {
    const form = el("form"), header = el("div", "rewind-header");
    const title = el("h2", "", "Confirm Undo");
    title.id = "rewind-title";
    box.setAttribute("aria-labelledby", title.id);
    const close = el("button", "icon rewind-close");
    close.type = "button";
    close.setAttribute("aria-label", "Close");
    close.append(icon("close"));
    close.addEventListener("click", () => done(null));
    header.append(title, close);
    const about = el("p", "", "The conversation will go back to before this message.");
    const label = el("label", "rewind-option"), files = el("input");
    files.type = "checkbox";
    files.name = "revert-files";
    files.checked = true;
    let desiredFiles = true, loading = true;
    label.append(files, el("span", "", "Revert file changes"));
    const listing = el("div", "rewind-files");
    const status = el("p", "rewind-status", "Loading changes…");
    status.setAttribute("role", "status");
    const actions = el("div", "row"), cancel = el("button", "btn", "Cancel");
    cancel.type = "button";
    cancel.addEventListener("click", () => done(null));
    const confirm = el("button", "btn rewind-confirm", "Confirm");
    confirm.type = "submit";
    confirm.disabled = true;
    const enter = el("kbd", "", "↵");
    enter.setAttribute("aria-hidden", "true");
    confirm.append(enter);
    actions.append(cancel, confirm);
    form.append(header, about, label, listing, status, actions);
    box.append(form);
    const active = () => box.open && form.isConnected && view.session === id;
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (!confirm.disabled && active()) done(files.checked && !files.disabled ? "both" : "conversation");
    });
    box.onkeydown = (event) => {
      if (event.key === "Enter" && event.target === box && !composing(event)) {
        event.preventDefault();
        if (!confirm.disabled) form.requestSubmit();
      }
    };
    files.addEventListener("change", () => {
      desiredFiles = files.checked;
      listing.classList.toggle("not-restoring", !files.checked);
      confirm.disabled = loading && desiredFiles;
    });
    const load = async () => {
      status.textContent = "Loading changes…";
      status.hidden = false;
      loading = true;
      confirm.disabled = desiredFiles;
      try {
        const data = await rewindPreview(id, n);
        if (!Array.isArray(data.files)) throw new Error("The service returned an invalid file preview.");
        if (!active()) return;
        listing.replaceChildren();
        for (const file of data.files) {
          const row = el("div", "rewind-file");
          const mark = el("span", "rewind-file-icon");
          mark.innerHTML = fileIcon(file.path);
          mark.setAttribute("aria-hidden", "true");
          const name = el("span", "file-name", file.path);
          name.title = file.path;
          row.append(mark, name);
          if (file.status === "A") row.append(el("span", "removed", "Delete"));
          else if (file.status === "D") row.append(el("span", "added", "Restore"));
          else if (file.binary) row.append(el("span", "", "Restore"));
          else row.append(el("span", "added", `+${file.added}`), el("span", "removed", `−${file.deleted}`));
          listing.append(row);
        }
        files.disabled = Boolean(data.off) || !data.files.length;
        files.checked = desiredFiles && !files.disabled;
        listing.classList.toggle("not-restoring", !files.checked);
        status.textContent = data.off || (data.partial
          ? "Some file changes may not be listed. Files are checked again when you confirm."
          : data.files.length ? (data.legacy ? "Files are checked again when you confirm." : "")
            : "No file changes to revert.");
        status.hidden = !status.textContent;
      } catch (error) {
        if (!active()) return;
        // A missing preview is not a failed safety check and must not silently change the person's choice.
        files.disabled = false;
        files.checked = desiredFiles;
        recordDiag("rewind-preview", error.message);
        status.replaceChildren(el("span", "", "File preview unavailable. Your selection has not changed."),
          el("span", "rewind-error-detail", error.message));
        const retry = el("button", "btn", "Try again");
        retry.type = "button";
        retry.addEventListener("click", load);
        status.append(retry);
        if (error.code === "preview_unsupported" && window.freehandWorkbench) {
          const health = el("button", "btn", "Service health");
          health.type = "button";
          health.addEventListener("click", () => { done(null); window.freehandWorkbench.open("health"); });
          status.append(health);
        }
      }
      loading = false;
      if (active()) confirm.disabled = false;
    };
    void load();
  }, "rewind-dialog");
}

function restoreUserMessage(text) {
  const message = splitMessageFiles(text);
  if (message.text) putInInput(message.text);
  for (const file of message.files) {
    if (!view.files.some((f) => f.path === file.path)) view.files.push(file);
  }
  drawThumbs();
}

const rewind = guard(async (n, text) => {
  if (!view.state) return;
  const id = view.session, load = sessionLoad;
  const current = () => load === sessionLoad && view.session === id;
  // The event stream can lag behind Stop (or a turn started in another window).
  const latest = await api(`/api/sessions/${id}`);
  if (!current()) return;
  setState(latest.state);
  if (atWork(latest.state)) {
    toast(latest.state.stopping ? "still stopping — try again in a moment" : "this waits until the model is done");
    return;
  }
  notice("");
  const what = await confirmRewind(id, n);
  if (!what || !current()) return;
  const done = await api(`/api/sessions/${id}/rewind`, { n, what });
  if (!current()) return;
  if (done.conversation) drawHistory(done.history);
  setState(done.state);
  if (done.text) restoreUserMessage(done.text);
  if (done.pictures && done.pictures.length) await attachStored(done.pictures);   // its images, back with it
  if (!current()) return;
  keepDraft();
  toast(done.conversation ? "rewound" : `${plural(done.files, "file")} restored`);
  refreshChanged();
  loadOverview().catch(() => {});
}, true);

// "Try again": the conversation back to before the person's message *n*, and *text* sent in its place with the
// message's images. Not sent, the words and images go to the input.
const tryAgain = guard(async (n, text) => {
  if (view.state && atWork(view.state)) { toast("this waits until the model is done"); return; }
  const id = view.session, load = sessionLoad;
  const current = () => view.session === id && sessionLoad === load;
  const done = await api(at("rewind"), { n, what: "conversation" });
  if (!current()) return;
  drawHistory(done.history);
  setState(done.state);
  const pictures = done.pictures || [];
  view.sentPics = pictures.length ? pictures.map((name) => `/api/sessions/${view.session}/images/${name}`) : null;
  const sentState = view.state;
  try {
    await api(at("message"), { text, pictures });
  } catch (err) {
    if (!current()) return;
    view.sentPics = null;
    restoreUserMessage(text);                        // rewound but not sent: keep its files out of the editable text
    await attachStored(pictures);
    throw err;
  }
  if (!current()) return;
  view.turnStart = Date.now();
  if (view.state === sentState) setState({ ...view.state, busy: true, stopping: false });
  input.focus();
});

const branch = guard(async (n) => {
  if (view.state && view.state.busy) { toast("this waits until the model is done"); return; }
  const done = await api(at("branch"), { n });
  await openSession(done.id);
  loadOverview();
  toast("branched into a new chat");
});

function pickRewind() {
  const mine = [...log.querySelectorAll(".you .back")];
  if (!mine.length) { toast("nothing to go back to yet"); return; }
  mine[mine.length - 1].click();
}

const KINDS = { user: ["You", "#3a78ff"], assistant: ["The model", "#7a4dff"], reasoning: ["Thinking", "#d43dd0"],
                call: ["Commands", "#ff4d8d"], result: ["Output", "#ff8a2a"], note: ["Notes", "#9aa0a8"] };

const showContext = guard(async () => {
  if (!view.session) { toast("no session yet"); return; }
  const load = sessionLoad;
  const request = ++drawerRequest;
  const data = await api(at("context"));
  if (load !== sessionLoad || request !== drawerRequest) return;
  const used = data.tokens || data.items.reduce((n, i) => n + i.tokens, 0);
  const lede = el("p", "lede", `${plural(data.items.length, "item")}, about ${tokens(used)} tokens`
    + (data.window ? ` of ${tokens(data.window)}. ` : ". ")
    + "This is the transcript the model reads on every step and edits itself: when something is no longer needed, "
    + "it cuts it out. Nothing here changes it.");
  const strip = el("div", "strip");
  const legend = el("div", "legend");
  const sums = {};
  for (const item of data.items) {
    sums[item.kind] = (sums[item.kind] || 0) + item.tokens;
    const last = strip.lastChild;
    if (last && last.dataset.kind === item.kind && data.items.length > 160) {   // too many to draw one by one
      last.style.flexGrow = String(Number(last.style.flexGrow) + item.tokens);
      continue;
    }
    const block = el("i");
    block.dataset.kind = item.kind;
    block.style.background = KINDS[item.kind][1];
    block.style.flexGrow = String(Math.max(item.tokens, 1));
    block.title = `${KINDS[item.kind][0]} · ${tokens(item.tokens)}`;
    strip.append(block);
  }
  for (const [kind, [label, colour]] of Object.entries(KINDS)) {
    if (!sums[kind]) continue;
    const entry = el("span");
    const dot = el("i");
    dot.style.background = colour;
    entry.append(dot, `${label} ${tokens(sums[kind])}`);
    legend.append(entry);
  }
  const table = el("table", "items");
  data.items.forEach((item) => {
    const row = el("tr");
    const kind = el("td", "kind", KINDS[item.kind][0]);
    kind.style.color = KINDS[item.kind][1];
    row.append(kind, el("td", "size", tokens(item.tokens)),
               el("td", "prev", item.preview + (item.images ? `  [${plural(item.images, "image")}]` : "")));
    table.append(row);
  });
  const path = el("button", "btn", "Copy the file's path");
  path.addEventListener("click", () => copy(data.path, "path copied"));
  openDrawer("context", "The model's context", [path], [lede, strip, legend, table]);
});

// ---- settings -----------------------------------------------------------------------------------------------------
const TABS = [["defaults", "General"], ["appearance", "Appearance"], ["shortcuts", "Shortcuts"],
              ["account", "Models"], ["context", "Context"], ["mcp", "MCP servers"], ["skills", "Skills"],
              ["usage", "Usage"], ["workspaces", "Workspaces"], ["trash", "Trash"], ["about", "About"]];
const SETTINGS_GROUPS = { mcp: "Tools", usage: "Data", about: "Freehand" };
// what each page is for, under its title: one line, in the person's terms
const SETTINGS_HEADS = {
  defaults: ["General", "How conversations behave, and when Freehand asks for your attention."],
  appearance: ["Appearance", "Theme, type and spacing. The theme follows you to every window."],
  shortcuts: ["Shortcuts", "Keys for what you do most. Choose one and press the new keys."],
  account: ["Models", "The model new conversations use, and how Freehand reaches it. Open conversations keep theirs."],
  context: ["Context", "What happens when a long conversation outgrows the model's context window."],
  mcp: ["MCP servers", "Tools from MCP servers. The model reaches them from bash with freehand mcp."],
  skills: ["Skills", "Instructions you keep for particular kinds of task, read by the model when one matches."],
  usage: ["Usage", "What your conversations cost, estimated from the tokens they used."],
  workspaces: ["Workspaces", "Folders Freehand made so a conversation could work apart from your checkout."],
  trash: ["Trash", "Deleted conversations, with their history, until you delete them for good."],
  about: ["About", ""],
};
// the pages the workbench draws (its panels), in the one settings window rather than in a second one of their own
const WORKBENCH_TABS = { context: "compaction", appearance: "appearance", shortcuts: "shortcuts",
  usage: "usage", workspaces: "workspaces", trash: "trash" };

// an option with a glyph shows only the glyph; its words stay in the button, for a screen reader and a tooltip
function seg(options, current, change) {
  const box = el("div", "seg");
  for (const [value, label, glyph] of options) {
    const button = el("button", value === current ? "on" : "", glyph ? "" : label);
    button.type = "button";
    if (glyph) {
      button.classList.add("glyph");
      button.title = label;
      button.append(icon(glyph), el("span", "vh", label));
    }
    button.addEventListener("click", () => change(value));
    box.append(button);
  }
  return box;
}

// a service's or a model's brand mark on a quiet tile, the first of *names* that has one, or its initial while
// none does (the marks come from the server, once asked for, as before a model's name)
function brandTile(names, initial) {
  const tile = el("span", "svc-mark");
  tile.setAttribute("aria-hidden", "true");
  const fill = () => {
    let logo = null;
    for (const n of names) if (n && (logo = modelLogo(n, fill))) break;
    tile.replaceChildren(logo || el("span", "initial", initial));
    tile.classList.toggle("has-logo", Boolean(logo));
  };
  fill();
  return tile;
}
// the brand of a service as the icon catalog names it: ChatGPT is OpenAI's, Anthropic shows Claude's spark (what
// people know it by), a mainland endpoint its maker's
// Kimi's coloured mark has a black K lost on a dark page: Moonshot's one-colour mark takes the text's colour
const serviceBrand = (id) => ({ chatgpt: "openai", anthropic: "claude", kimi: "moonshot", "kimi-cn": "moonshot" })[id]
  || String(id || "").replace(/-cn$/, "");
// a service's tile: its brand, with the service named on it for styles that want it
function serviceTile(id, initial) {
  const tile = brandTile([serviceBrand(id)], initial);
  tile.classList.add(`svc-${id}`);
  return tile;
}

function card(title, detail, ...controls) {
  const row = el("div", "card");
  const what = el("div", "what");
  what.append(el("b", "", title));
  if (detail) what.append(el("span", "", detail));
  row.append(what, ...controls);
  return row;
}

// an on/off choice, drawn as the system draws one
function toggle(on, change, label) {
  const button = el("button", "switch");
  button.type = "button";
  button.setAttribute("role", "switch");
  button.setAttribute("aria-checked", String(Boolean(on)));
  if (label) button.setAttribute("aria-label", label);
  button.addEventListener("click", () => {
    const next = button.getAttribute("aria-checked") !== "true";
    button.setAttribute("aria-checked", String(next));
    change(next);
  });
  return button;
}

// *adding*: open Models on adding a connection, to that service ("pick" for the list of them)
async function openSettings(tab = null, adding = null) {
  // the models page while there is none to talk to; the general one after
  // the old Advanced page is each connection's Advanced settings now; a page there is not, General
  if (tab === "connections") { tab = "account"; adding = "advanced"; }
  tab = { health: "about" }[tab] || tab || (view.overview && !view.overview.ready ? "account" : "defaults");
  if (!SETTINGS_HEADS[tab]) tab = "defaults";
  let data = null, loadError = null;
  const settingsUrl = withCwd("/api/settings"), settingsLocation = locationBody();
  let poll = 0;
  // a question asked in place (a dialog cannot open over this one): what would be removed or replaced
  let confirming = null, notifyNote = "";
  window.freehandWorkbench?.resetModels(adding);
  const progressSession = view.session;
  const communicationScopes = {progress_updates: progressSession ? "current" : "defaults",
    next_question: progressSession ? "current" : "defaults"};
  const mcpDraft = { name: "", target: "", pairs: "" };
  await openDialog((box, done) => {
    const alive = () => dialog.open && dialogResolve === done;
    const close = el("button", "icon settings-close");
    close.type = "button";
    close.setAttribute("aria-label", "Close settings");
    close.title = "Close (Esc)";
    close.append(icon("close"));
    close.addEventListener("click", () => done(null));
    const shell = el("div", "tabs");
    const nav = el("nav");
    nav.setAttribute("aria-label", "Settings sections");
    nav.append(el("div", "settings-caption", "Settings"));
    const select = el("select", "settings-select");
    select.setAttribute("aria-label", "Settings section");
    const page = el("div", "settings-page");
    const head = el("header", "page-head");
    const pane = el("div", "pane");
    page.append(head, pane);
    const post = async (path, body) => {
      try {
        data = await api(path, { ...body, ...settingsLocation });
        if (data?.values) view.notify = data.values.notify;
        draw();
        loadOverview().then(() => { if (!view.session) log.replaceChildren(welcome(true)); });
        return true;
      } catch (err) {
        toast(err.message);
        return false;
      }
    };
    const set = (key, value) => post("/api/settings", { key, value });
    // "Remove" asks first, in place: the button becomes the question
    const ask = (key, question, action, run) => {
      if (confirming !== key) {
        const button = el("button", "btn danger", action);
        button.type = "button";
        button.addEventListener("click", () => { confirming = key; draw(); });
        return [button];
      }
      const q = el("span", "ask", question);
      const yes = el("button", "btn danger", action), no = el("button", "btn", "Cancel");
      yes.type = no.type = "button";
      yes.addEventListener("click", () => { confirming = null; run(); });
      no.addEventListener("click", () => { confirming = null; draw(); });
      setTimeout(() => no.focus());
      return [q, no, yes];
    };
    let modelConnection = null;
    const panes = {
      account() {
        const modelSettings = el("div", "settings-more model-settings");
        pane.append(modelSettings);
        window.freehandWorkbench?.render("models", modelSettings, {connectionId: modelConnection,
          selected: (id) => { modelConnection = id; }, saved: async () => {
          if (!alive()) return;
          data = await api(settingsUrl);
          if (alive()) draw();
        }});
      },
      defaults() {
        const v = data.values;
        pane.append(el("h3", "", "Conversation"));
        const communicationSetting = (key, words) => {
          const cls = key === "progress_updates" ? "progress" : "suggestion";
          const current = communicationScopes[key] === "current" && progressSession === view.session && view.state;
          const has = (obj) => Object.prototype.hasOwnProperty.call(obj, key);
          const supported = has(v) && (!current || has(view.state));
          const on = current ? (view.state.pending?.[key] ?? view.state[key]) === true
            : (v[key] ?? words.default) === true;
          const control = toggle(on, async (enabled) => {
            // Consent, where asked, precedes persistence: cancelling, Esc or a failed save leave the switch as it was.
            control.setAttribute("aria-checked", String(on));
            control.disabled = true;
            try {
              if (enabled && words.warning && !await confirmDialog(words.question, words.warning, words.enable)) return;
              if (!alive()) return;
              if (current) {
                if (view.session !== progressSession) return;
                const result = await api(`/api/sessions/${progressSession}/config`, {key, value: enabled});
                if (view.session === progressSession) setState(result.state);
                data.values[key] = enabled;
                toast(result.state.busy ? "Applies after the current turn" : words.saved);
                draw();
              } else {
                await post("/api/settings", {key, value: enabled});
              }
            } catch (err) { toast(err.message); }
            finally {
              control.disabled = false;
              if (alive()) pane.querySelector(`.${cls}-setting .switch`)?.focus();
            }
          }, words.title);
          let shown = control, detail = words.detail;
          if (!supported) {
            detail = words.restart;
            if (window.freehandDesktop?.restartService) {
              shown = el("button", "btn", "Restart service…");
              shown.type = "button";
              shown.addEventListener("click", async () => {
                if (!await confirmDialog("Restart local service?", "Running agent tasks block restart. Local terminals "
                  + "will be closed. Conversations and saved drafts are kept.", "Restart")) return;
                shown.disabled = true;
                try {
                  keepDraft(); saveDrafts(); await window.freehandStorage.flush();
                  await window.freehandDesktop.restartService();
                } catch (err) { toast(err.message); }
                finally { shown.disabled = false; }
              });
            } else {
              shown = el("span", "hand", "Restart required");
              detail += " Stop and restart freehand web, then reopen its address.";
            }
          }
          const row = card(words.title, detail, shown);
          row.classList.add(`${cls}-setting`);
          pane.append(row);
          if (supported && progressSession && progressSession === view.session) {
            const scope = el("select");
            for (const [value, label] of [["current", "This conversation and new ones"],
              ["defaults", "New conversations"]]) {
              const option = el("option", "", label);
              option.value = value;
              scope.append(option);
            }
            scope.value = communicationScopes[key];
            scope.setAttribute("aria-label", words.apply);
            scope.addEventListener("change", () => { communicationScopes[key] = scope.value; draw(); });
            const scopeCard = card(words.apply, "", scope);
            scopeCard.classList.add(`${cls}-scope`);
            pane.append(scopeCard);
            if (current && Object.prototype.hasOwnProperty.call(view.state.pending || {}, key)) {
              pane.append(el("p", "lede", "Applies after the current turn"));
            }
          }
        };
        communicationSetting("progress_updates", {
          title: "Progress updates", default: true,
          saved: "Progress updates saved", apply: "Apply progress updates to",
          detail: "Brief updates before tools, at key findings and when work goes quiet. On by default.",
          restart: "Restart the local service to use progress updates. Reloading the window only refreshes "
            + "the interface.",
        });
        communicationSetting("next_question", {
          title: "Next question", question: "Enable next-question suggestions?", enable: "Enable suggestions",
          saved: "Next-question suggestions saved", apply: "Apply next-question suggestions to",
          detail: "A suggested next message after a reply. Tab or → accepts; nothing is sent automatically. Off by default.",
          warning: "This may increase your costs. Each suggestion sends recent conversation text to this conversation's "
            + "model in a separate request, not included in its cost counter. Cancelling cannot undo tokens already "
            + "billed. Suggestions never send themselves.",
          restart: "Restart the local service to use next-question suggestions. Reloading the window only refreshes "
            + "the interface.",
        });
        const editors = el("select");
        for (const [value, name] of [["code", "VS Code"], ["cursor", "Cursor"], ["windsurf", "Windsurf"],
          ["zed", "Zed"]]) {
          const option = el("option", "", name);
          option.value = value;
          editors.append(option);
        }
        editors.value = recall("freehand.editor", "code");
        editors.setAttribute("aria-label", "Open files in");
        editors.addEventListener("change", () => keep("freehand.editor", editors.value));
        pane.append(card("Open files in", "The editor that Open in editor uses", editors));
        pane.append(el("h3", "", "Notifications"));
        const blocked = "Notifications are blocked for this page: allow them in the browser's settings for this "
          + "site, then turn this on again.";
        // the desktop app notifies through its own process, not the page's permission (which an unsigned build denies)
        const web = !(desktop && desktop.notify);
        if (web && v.notify === "system" && window.Notification && Notification.permission === "denied") {
          notifyNote = blocked;
        }
        pane.append(card("When a reply is ready", "A notification, while you are in another window or conversation",
          toggle(v.notify === "system", async (on) => {
            notifyNote = "";
            if (on && !web) set("notify", "system");
            else if (on) {
              if (!window.Notification) { notifyNote = "This browser cannot show notifications."; draw(); return; }
              const answer = Notification.permission === "default" ? await Notification.requestPermission()
                : Notification.permission;
              if (answer === "denied") { notifyNote = blocked; draw(); return; }
              set("notify", "system");
            } else if (v.notify === "system") set("notify", null);  // the terminal's own choice (a bell) is left
            else draw();
          }, "Notify when a reply is ready")));
        if (notifyNote) pane.append(el("p", "lede warn", notifyNote));
        const limits = el("div", "settings-more");
        pane.append(limits);
        window.freehandWorkbench?.render("limits", limits);
      },
      mcp() {
        pane.append(el("h3", "", "Servers"));
        for (const server of data.mcp) {
          const tools = el("div", "tools");
          const check = el("button", "btn", "Check");
          check.type = "button";
          check.title = "Ask the server which tools it offers";
          check.addEventListener("click", async () => {
            tools.textContent = "Asking…";
            try {
              const found = await api(`/api/mcp/${encodeURIComponent(server.name)}/tools`);
              const lines = found.tools.map((t) => `${t.name}: ${(t.description || "").split("\n")[0]}`);
              tools.textContent = lines.length ? lines.join("\n") : "It answers, and offers no tools.";
            } catch (err) {
              tools.textContent = err.message;
            }
          });
          const remove = ask(`mcp:${server.name}`, `Remove ${server.name}?`, "Remove", async () => {
            if (await post("/api/mcp", { name: server.name, remove: true })) toast(`${server.name} removed`);
          });
          const row = card(server.name, server.target, ...(confirming === `mcp:${server.name}` ? [] : [check]),
                           ...remove);
          row.querySelector(".what span")?.classList.add("mono");
          pane.append(row, tools);
        }
        if (!data.mcp.length) pane.append(el("div", "card empty", "No MCP servers yet."));
        pane.append(el("h3", "", "Add a server"));
        const form = el("form");
        const field = (label, detail, placeholder, key) => {
          const wrap = el("label", "wb-field"), node = el("input"), name = el("span", "", label);
          if (detail) name.append(el("small", "", detail));
          node.type = "text";
          node.placeholder = placeholder;
          node.spellcheck = false;
          node.value = mcpDraft[key];                 // kept while the pane is drawn again (a question, an error)
          node.addEventListener("input", () => { mcpDraft[key] = node.value; });
          wrap.append(name, node);
          form.append(wrap);
          return node;
        };
        field("Name", "How the model refers to it", "files", "name");
        field("Command or address", "What starts it, or its http(s) address", "npx -y some-mcp-server ~/notes",
              "target");
        field("Environment", "NAME=VALUE pairs (headers, for an address)", "TOKEN=${MY_TOKEN}", "pairs");
        const add = async () => {
          const value = mcpDraft.target.trim(), named = mcpDraft.name.trim();
          const ok = await post("/api/mcp", { name: named, pairs_line: mcpDraft.pairs,
            ...(/^https?:\/\//.test(value) ? { url: value } : { command_line: value }) });
          if (ok) {
            Object.assign(mcpDraft, { name: "", target: "", pairs: "" });
            draw();
            toast(`${named} added`);
          }
        };
        const row = el("div", "row settings-actions");
        const taken = data.mcp.some((m) => m.name === mcpDraft.name.trim());
        if (confirming === "mcp-replace" && taken) {
          row.append(el("span", "ask note", `There is a server named ${mcpDraft.name.trim()} already. Replace it?`));
          const no = el("button", "btn", "Cancel"), yes = el("button", "btn danger", "Replace");
          no.type = yes.type = "button";
          no.addEventListener("click", () => { confirming = null; draw(); });
          yes.addEventListener("click", () => { confirming = null; add(); });
          row.append(no, yes);
          setTimeout(() => no.focus());
        } else {
          row.append(el("button", "btn ink", "Add server"));
        }
        form.append(row);
        form.addEventListener("submit", (event) => {
          event.preventDefault();
          if (data.mcp.some((m) => m.name === mcpDraft.name.trim())) { confirming = "mcp-replace"; draw(); return; }
          add();
        });
        pane.append(form);
      },
      skills() {
        // the person's own skills are listed (and edited) above, by the workbench; a project's come from its folder
        const mine = `${data.home}/skills/`;
        const project = data.skills.filter((skill) => !skill.path.startsWith(mine));
        if (project.length) {
          pane.append(el("h3", "", "From this project"));
          for (const skill of project) pane.append(card(skill.name, skill.description || short(skill.path)));
        }
        pane.append(el("h3", "", "Instructions for every conversation"));
        const where = data.instructions || `${data.home}/AGENTS.md`;
        const copyPath = el("button", "btn", "Copy path");
        copyPath.type = "button";
        copyPath.addEventListener("click", () => copy(where, "path copied"));
        pane.append(card("AGENTS.md", data.instructions ? `${short(data.instructions)}, given to the model at the `
          + "start of every conversation" : `Not written yet. Write ${short(where)} and the model reads it at the `
          + "start of every conversation.", copyPath));
      },
      about() {
        const hero = el("div", "about-hero");
        const mark = el("img");
        mark.src = "favicon.svg";
        mark.alt = "";
        const words = el("div");
        words.append(el("b", "", `Freehand ${data.version}`),
                     el("span", "", "One loop, one bash tool, and a transcript the model edits itself."));
        hero.append(mark, words);
        pane.append(hero, el("h3", "", "Where things are"));
        for (const [label, path] of [["Settings", data.paths.config], ["Conversations", data.paths.sessions]]) {
          const button = el("button", "btn", "Copy path");
          button.type = "button";
          button.addEventListener("click", () => copy(path, "path copied"));
          const row = card(label, short(path), button);
          row.querySelector(".what span")?.classList.add("mono");
          pane.append(row);
        }
        pane.append(el("p", "lede", "The terminal has the same conversations: freehand -c continues the latest one "
          + "here, freehand --resume picks one."));
      },
    };

    const draw = () => {
      if (dialogResolve !== done) return;
      pane.replaceChildren();
      pane.dataset.tab = tab;
      const [title, detail] = SETTINGS_HEADS[tab];
      head.replaceChildren(el("h2", "", title));
      if (detail) head.append(el("p", "", detail));
      select.value = tab;
      nav.querySelectorAll("button").forEach((b) => {
        b.classList.toggle("on", b.dataset.tab === tab);
        if (b.dataset.tab === tab) b.setAttribute("aria-current", "page");
        else b.removeAttribute("aria-current");
      });
      if (!data) {
        pane.append(el("p", "lede", loadError || "Loading…"));
        if (loadError) {
          const retry = el("button", "btn settings-retry", "Try again");
          retry.type = "button";
          retry.addEventListener("click", load);
          pane.append(retry);
        }
        return;
      }
      if (WORKBENCH_TABS[tab]) { window.freehandWorkbench?.render(WORKBENCH_TABS[tab], pane); return; }
      panes[tab]();
      // a page of the workbench's with this one's own part: the person's skills above the rest, the service's
      // health below what this is
      const extra = { skills: "skills", about: "health" }[tab];
      if (extra && window.freehandWorkbench) {
        const more = el("div", "settings-more");
        if (tab === "skills") pane.prepend(more); else pane.append(more);
        window.freehandWorkbench.render(extra, more);
      }
    };
    for (const [id, label] of TABS) {
      if (SETTINGS_GROUPS[id]) nav.append(el("h3", "settings-group", SETTINGS_GROUPS[id]));
      const button = el("button", "", label);
      button.type = "button";
      button.dataset.tab = id;
      button.addEventListener("click", () => { tab = id; confirming = null; page.scrollTop = 0; draw(); });
      nav.append(button);
      const option = el("option", "", label);
      option.value = id;
      select.append(option);
    }
    select.addEventListener("change", () => { tab = select.value; confirming = null; page.scrollTop = 0; draw(); });
    shell.append(nav, page);
    box.append(select, shell, close);
    draw();
    const load = async () => {
      loadError = null;
      draw();
      pane.setAttribute("aria-busy", "true");
      try {
        const next = await api(settingsUrl);
        if (!alive()) return;
        data = next;
        draw();
      } catch (error) {
        if (!alive()) return;
        loadError = error.message;
        draw();
      } finally { pane.removeAttribute("aria-busy"); }
    };
    void load();
  }, "wide settings");
  clearInterval(poll);
  if (data) view.notify = data.values.notify;
}

function connect(which) {
  openSettings("account", which === "more" || !which ? "pick" : which);
}

// ---- wiring -------------------------------------------------------------------------------------------------------
$("menu").append(icon("menu"));
$("more").append(icon("moreVertical"));
$("attach").append(icon("plus"));
$("new").prepend(icon("plus"));
$("add-project").append(icon("plus"));
$("new-conversation").append(icon("plus"));
for (const id of SECTIONS) setupSection(id);
$("sessions").addEventListener("scroll", markStuck, { passive: true });
new ResizeObserver(markStuck).observe($("sessions"));
$("drawer-close").append(icon("close"));
$("hide-side").append(icon("side"));
$("settings").prepend(icon("gear"));
const NEW_KEY = desktop ? `${MOD}N` : `⇧${MOD}O`;
$("new").querySelector("kbd").textContent = NEW_KEY;
if (desktop) document.documentElement.classList.add("desktop", desktop.platform === "darwin" ? "mac" : "other");

// Safari/WebKit can emit keyCode 229 with isComposing === false when confirming an IME candidate.
const composing = (event) => Boolean(event.isComposing || event.keyCode === 229);

$("composer").addEventListener("submit", (event) => { event.preventDefault(); send(); });
input.addEventListener("input", () => {
  if (view.settingInput) return;
  window.freehandSuggestions?.editing();
  backlog.at = -1;
  grow();
  suggest();
});
input.addEventListener("keydown", (event) => {
  if (composing(event)) return;
  const menu = view.popupItems.length > 0;
  if (!menu && !fileSuggestPending && !event.shiftKey && !event.altKey && !event.metaKey && !event.ctrlKey
      && (event.key === "Tab" || event.key === "ArrowRight") && window.freehandSuggestions?.accept()) {
    event.preventDefault();
  } else if (!menu && !fileSuggestPending && event.key === "Escape" && !$("next-question").hidden) {
    event.preventDefault();
    event.stopPropagation();
    window.freehandSuggestions?.cancel();
  } else if (menu && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
    event.preventDefault();
    const n = view.popupItems.length;
    view.popupAt = (view.popupAt + (event.key === "ArrowDown" ? 1 : n - 1)) % n;
    showPopup(view.popupItems, view.popupPick);
  } else if (menu && (event.key === "Tab" || (event.key === "Enter" && !event.shiftKey))) {
    event.preventDefault();
    view.popupPick(view.popupItems[view.popupAt]);
  } else if ((menu || fileSuggestPending) && event.key === "Escape") {
    event.stopPropagation();
    hidePopup();
  } else if ((event.key === "ArrowUp" || event.key === "ArrowDown") && !event.shiftKey && !event.altKey
             && !event.metaKey && !event.ctrlKey && input.selectionStart === input.selectionEnd
             && backlogStep(event.key === "ArrowUp")) {
    event.preventDefault();
  } else if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    send(event.metaKey || event.ctrlKey ? "queue" : "steer");
  } else if (event.key === "Enter" && event.shiftKey && input.selectionStart === input.selectionEnd) {
    const next = continueList(input.value, input.selectionStart);
    if (!next) return;
    event.preventDefault();
    // Through the editing command, so Cmd+Z takes the marker back; setRangeText where that is not available.
    input.setSelectionRange(0, input.value.length);
    if (!document.execCommand("insertText", false, next.text)) input.setRangeText(next.text, 0, input.value.length);
    input.setSelectionRange(next.at, next.at);
    grow();
  }
});
input.addEventListener("paste", (event) => {
  const files = [...(event.clipboardData?.files || [])];
  if (files.length) { event.preventDefault(); attach(files); }
});
input.addEventListener("blur", () => setTimeout(hidePopup, 150));
$("attach").addEventListener("click", () => $("file").click());
$("file").addEventListener("change", (event) => { attach([...event.target.files]); event.target.value = ""; });
// Files dropped anywhere on the window attach to the message (the input lights up while they are over it).
const carriesFiles = (event) => [...(event.dataTransfer?.types || [])].includes("Files");
let dragDepth = 0;
document.addEventListener("dragenter", (event) => {
  if (!carriesFiles(event)) return;
  event.preventDefault();
  dragDepth += 1;
  $("composer").classList.add("drop");
});
document.addEventListener("dragover", (event) => { if (carriesFiles(event)) event.preventDefault(); });
document.addEventListener("dragleave", (event) => {
  if (!carriesFiles(event)) return;
  dragDepth = Math.max(dragDepth - 1, 0);
  if (!dragDepth) $("composer").classList.remove("drop");
});
document.addEventListener("drop", (event) => {
  if (!carriesFiles(event)) return;
  event.preventDefault();                             // never let the window navigate to the file
  dragDepth = 0;
  $("composer").classList.remove("drop");
  attach([...event.dataTransfer.files], event.shiftKey);    // with Shift, in the desktop app: their paths
  input.focus();
});
const stop = () => {
  if (!view.state || !view.state.busy || view.state.stopping) return;
  const load = sessionLoad;
  setStopping(true);
  api(at("interrupt"), {}).catch((err) => {
    if (load !== sessionLoad) return;
    setStopping(false);
    notice(err.message);
  });
};
$("send").addEventListener("click", (event) => {
  if (!$("send").classList.contains("stop")) { setTimeout(() => input.focus()); return; }   // the form sends
  event.preventDefault();
  // the second click of a double click, or one just after sending, would stop the turn it has just started
  if (event.detail > 1 || Date.now() - view.sentAt < 700) { input.focus(); return; }
  stop();
  input.focus();
});
$("new").addEventListener("click", () => {
  $("app").classList.remove("nav"); drawSideButtons(); clearSession();
});

// The sidebar: in its column on a wide window (⌘B or its button hides it, and the choice is kept), else over the
// page, opened from the header and closed by a tap beside it. On a window too narrow for three columns the drawer
// takes the sidebar's place while it is open.
const app = $("app");
// over the page: on a phone, and beside the drawer on a window too narrow for three columns
const sideOver = () => innerWidth <= 1000 || (app.classList.contains("drawer") && innerWidth <= 1320);
function toggleSide() {
  if (sideOver()) app.classList.toggle("nav");
  else {
    const hide = !app.classList.contains("noside");
    app.classList.toggle("noside", hide);
    keep("noside", hide);
    $("side").classList.toggle("entering", !hide);
    if (!hide) setTimeout(() => $("side").classList.remove("entering"), 320);
  }
  drawSideButtons();
  if (sideOver() && app.classList.contains("nav")) $("quick").focus();
}
function drawSideButtons() {
  const docked = !sideOver();
  const hidden = docked && app.classList.contains("noside");
  const overlay = !docked && app.classList.contains("nav");
  const sideHidden = docked ? hidden : !overlay;
  const focusWasInside = $("side").contains(document.activeElement);
  $("side").inert = sideHidden;
  $("side").setAttribute("aria-hidden", String(sideHidden));
  document.querySelector("main").inert = overlay;
  $("drawer").inert = overlay;
  if (sideHidden && focusWasInside && !dialog.open) $("menu").focus();
  $("hide-side").title = docked ? `Hide the sidebar (${MOD}B)` : "Close the sidebar";
  $("menu").title = hidden ? `Show the sidebar (${MOD}B)` : "Sessions";
  $("menu").setAttribute("aria-label", hidden ? "Show the sidebar" : "Sessions");
  $("menu").setAttribute("aria-expanded", String(docked ? !hidden : app.classList.contains("nav")));
}
if (recall("noside", false)) app.classList.add("noside");
drawSideButtons();
addEventListener("resize", drawSideButtons);
$("menu").addEventListener("click", toggleSide);
$("hide-side").addEventListener("click", () => {
  if (sideOver()) { app.classList.remove("nav"); drawSideButtons(); } else toggleSide();
});
$("scrim").addEventListener("click", () => {
  if (app.classList.contains("nav")) { app.classList.remove("nav"); drawSideButtons(); } else closeDrawer();
});
$("settings").addEventListener("click", () => openSettings());
$("model").addEventListener("click", () => pickModelAndEffort());
$("drawer-close").addEventListener("click", closeDrawer);
$("latest").addEventListener("click", () => {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) { toBottom(); return; }
  view.stuck = true;                                  // what streams in meanwhile keeps to the bottom
  view.unseenContent = false;
  lastScrollTop = log.scrollTop;
  log.scrollTo({ top: log.scrollHeight, behavior: "smooth" });
});
const find = $("find");
function search(on) {
  find.parentNode.hidden = !on;
  if (on) { $("app").classList.add("nav"); drawSideButtons(); find.focus(); find.select(); return; }
  find.value = view.filter = "";
  drawSessions();
}
const filterSessions = () => search(true);
$("quick").replaceChildren(icon("search"), el("span", "", "Search"), el("kbd", "", `${MOD}K`));
$("quick").title = `Sessions, projects and actions (${MOD}K)`;
$("quick").addEventListener("click", commandPalette);
let searchTimer = 0;
find.addEventListener("input", () => {
  view.filter = find.value;
  drawSessions();
  clearTimeout(searchTimer);
  const q = find.value.trim().toLowerCase();
  if (!q) return;
  searchTimer = setTimeout(async () => {
    try {
      const { hits, projects } = await api(withCwd(`/api/search?q=${encodeURIComponent(q)}`));
      if (view.filter.trim().toLowerCase() !== q) return;      // typed on meanwhile
      view.found = { q, hits, projects: projects || [] };
      drawSessions();
    } catch { /* the names already shown stay */ }
  }, 250);
});
find.addEventListener("keydown", (event) => {
  if (event.key === "Escape") { event.stopPropagation(); search(false); $("input").focus(); }
  if (event.key === "Enter") { event.preventDefault(); $("sessions").querySelector(".row")?.click(); }
  if (event.key === "ArrowDown") { event.preventDefault(); $("sessions").querySelector(".row")?.focus(); }
});
find.addEventListener("blur", () => { if (!find.value) search(false); });
for (const node of [log, $("drawer-body")]) {
  node.addEventListener("click", fileClick);
  node.addEventListener("contextmenu", fileClick);
}
log.addEventListener("scroll", followScroll);
initPanelResize();
conversationTimeline(log, () => { view.stuck = false; syncLatest(); });
for (const node of [log, $("drawer-body")]) node.addEventListener("click", (event) => {
  const button = event.target.closest("[data-copy], [data-wrap]");
  if (!button) return;
  const block = button.closest(".code");
  if (button.hasAttribute("data-copy")) copy(block.querySelector("code").textContent, "code copied", button);
  else {
    const reading = readingPosition();
    const wrapped = block.classList.toggle("wrap");
    button.setAttribute("aria-pressed", String(wrapped));
    button.title = wrapped ? "Unwrap lines" : "Wrap lines";
    button.setAttribute("aria-label", button.title);
    restoreReading(reading);
  }
});
$("more").addEventListener("click", () => {
  if (!view.session || !view.state) return;
  const st = view.state;
  const used = st.context_window ? `${tokens(st.context_tokens)} of ${tokens(st.context_window)} tokens in context`
    : "";
  popMenu($("more"), sessionMenu(view.session, st.title, st, $("more"), [
    ...(used || st.cost ? [[used, st.cost].filter(Boolean).join(" · ")] : []),
    ["Undo those changes", () => undo()],
    ["Go back to an earlier message", () => pickRewind()],
    ["Look inside the model's context", () => showContext()],
    ["Copy the last reply", () => copyLast()],
    "-",
    ["Copy working directory", () => copy(view.state.cwd, "working directory copied")],
    "-",
  ]));
});

// The title is renamed in place: a click, or Enter on it, or F2 anywhere.
$("title").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !$("title").isContentEditable && !composing(event)) {
    event.preventDefault();
    $("title").click();
  }
});
$("title").addEventListener("click", () => {
  const title = $("title");
  if (!view.session || title.isContentEditable) return;
  title.contentEditable = "true";
  title.focus();
  document.getSelection().selectAllChildren(title);
  const finish = guard(async (save) => {
    title.contentEditable = "false";
    title.removeEventListener("keydown", keys);
    const cur = view.state?.title || "";
    const name = title.textContent.trim();
    if (!save || !view.session || !name || name === cur) { title.textContent = cur || "New conversation"; return; }
    setState((await api(at("title"), { title: name })).state);
    loadOverview();
  });
  const keys = (event) => {
    if (composing(event)) return;
    if (event.key === "Enter") { event.preventDefault(); title.blur(); }
    if (event.key === "Escape") {                     // the rename is cancelled; the model is not stopped
      event.preventDefault();
      event.stopPropagation();
      title.textContent = view.state?.title || "";
      title.blur();
      input.focus();
    }
  };
  title.addEventListener("keydown", keys);
  title.addEventListener("blur", () => finish(true), { once: true });
});

// A project chosen takes a moment to load (its sessions, its state). A message sent meanwhile waits for it and goes
// there (ensureSession), and the conversation it opens is left open; what is typed meanwhile stays in the input.
// Before, the message went to the project before, and the page went back to the new one's start, empty.
let folderLoad = 0;
const openFolder = guard(async (folder) => {
  const load = ++folderLoad;
  clearSession();
  const shown = input.value;
  const loading = view.opening = loadOverview(folder);
  try { await loading; } finally { if (view.opening === loading) view.opening = null; }
  if (load !== folderLoad) return;                    // another project was chosen since
  if (desktop && desktop.rememberFolder) desktop.rememberFolder(view.cwd);   // where the app starts next time
  if (view.session || view.sending) return;           // a message sent meanwhile: its conversation is the page
  const typed = input.value !== shown ? input.value : null;
  clearSession(true);                                 // again: the welcome names the folder, its draft back
  if (typed !== null) setInput(typed);
});
const newConversation = () => {
  $("app").classList.remove("nav");
  drawSideButtons();
  return openFolder(null);
};
const addProject = guard(async (folder) => {
  const picked = folder || (desktop ? await desktop.pickFolder()
    : await askText("Add a project", "A folder on this machine to work in, as a path.", view.cwd || "",
                    { action: "Add" }));
  if (!picked) return;
  await openFolder((await api("/api/projects", { path: picked })).path);
});
const removeProject = guard(async (p) => {
  await api("/api/projects", { path: p.path, remove: true });
  const next = sessionGroups(view.overview).find((other) => other.path !== p.path && !other.missing);
  if (p.path !== view.cwd) await loadOverview();
  else if (next) await openFolder(next.path);
  else { toast("this is the folder Freehand was opened in: it stays"); return; }
  toast("removed from the sidebar; its sessions are kept");
});
$("add-project").addEventListener("click", () => addProject());
$("new-conversation").addEventListener("click", newConversation);

// Typing with nothing to type into (after clicking the conversation, say) writes in the message input, as chat apps
// do. Not over a control that takes keys of its own, nor in a dialog.
const takesKeys = (node) => node && (node.isContentEditable || ["INPUT", "TEXTAREA", "SELECT", "BUTTON", "A",
                                                                  "SUMMARY"].includes(node.tagName));
document.addEventListener("keydown", (event) => {
  if (event.defaultPrevented) return;
  const mod = event.metaKey || event.ctrlKey;
  const active = document.activeElement;
  // a button clicked a moment ago (send, copy) takes Space and Enter, not the letters of the next message
  const pressable = active && (["BUTTON", "A", "SUMMARY"].includes(active.tagName)
                               || active.getAttribute("role") === "button");
  const typing = pressable ? event.key !== " " : !takesKeys(active);
  if (!mod && !event.altKey && !dialog.open && !active?.closest(".pop") && typing
      && (event.key.length === 1 || event.keyCode === 229)) {
    input.focus();                                    // the key itself then lands in the input
    return;
  }
  if (composing(event)) return;                       // Esc that ends a composition (pinyin, kana) stops nothing
  if (event.key === "Escape" && !dialog.open) {
    if (document.querySelector(".pop")) leaveMenu();
    else if (!$("findbar").hidden) closeFind();
    else if (app.classList.contains("nav") && sideOver()) { app.classList.remove("nav"); drawSideButtons(); }
    else if (view.drawer) closeDrawer();
    else if (view.shelling) api(at("interrupt"), {}).catch(() => {});
    else if (view.state && view.state.busy) stop();
  } else if (dialog.open) {
    // ⌘N or ⌘K behind Settings changed the page under it
  } else if (mod && ((event.key.toLowerCase() === "n" && !event.shiftKey)
                     || (event.key.toLowerCase() === "o" && event.shiftKey))) {   // ⇧⌘O, as ChatGPT: browsers keep ⌘N
    event.preventDefault();
    clearSession();
  } else if (mod && event.key.toLowerCase() === "k") {
    event.preventDefault();
    commandPalette();
  } else if (mod && event.key === ",") {
    event.preventDefault();
    openSettings();
  } else if (mod && event.key.toLowerCase() === "b" && !event.shiftKey && !event.altKey) {
    event.preventDefault();
    toggleSide();
  } else if (mod && (event.key === "/" || event.code === "Slash")) {
    event.preventDefault();
    help();
  } else if (event.key === "F2" && view.session && !$("title").isContentEditable) {
    event.preventDefault();
    $("title").click();
  }
});

// ---- find in the conversation -------------------------------------------------------------------------------------
// The desktop app has no find of its own; the browser's does not open folded work. Matches are marked with the CSS
// highlight API, so the page itself is not changed, and a match in folded work opens its fold.
const finder = { ranges: [], at: -1 };
function findMatches() {
  const q = $("findtext").value.toLowerCase();
  finder.ranges = [];
  if (q) {
    const walk = document.createTreeWalker(log, NodeFilter.SHOW_TEXT);
    for (let node = walk.nextNode(); node; node = walk.nextNode()) {
      const text = node.data.toLowerCase();
      for (let i = text.indexOf(q); i >= 0; i = text.indexOf(q, i + q.length)) {
        const range = new Range();
        range.setStart(node, i);
        range.setEnd(node, i + q.length);
        finder.ranges.push(range);
      }
    }
  }
  finder.at = finder.ranges.length ? Math.min(Math.max(finder.at, 0), finder.ranges.length - 1) : -1;
  showMatch();
}
function showMatch() {
  const marks = window.CSS && CSS.highlights;
  const here = finder.ranges[finder.at];
  if (marks) {
    marks.set("find", new Highlight(...finder.ranges));
    if (here) marks.set("find-here", new Highlight(here)); else marks.delete("find-here");
  }
  $("findcount").textContent = !$("findtext").value ? "" : here ? `${finder.at + 1} of ${finder.ranges.length}`
    : "none";
  if (!here) return;
  for (let n = here.startContainer.parentElement; n && n !== log; n = n.parentElement) {
    if (n.tagName === "DETAILS" && !n.open) n.open = true;
  }
  // A match can sit deep inside command output, itself inside the bounded work panel. Centre the text, not
  // its containing <pre>, from the innermost scrollport out so it is visible through every clipping edge.
  for (let n = here.startContainer.parentElement; n; n = n.parentElement) {
    const style = getComputedStyle(n);
    const rect = here.getClientRects()[0] || here.getBoundingClientRect();
    const box = n.getBoundingClientRect();
    if (/auto|scroll/.test(style.overflowY) && n.scrollHeight > n.clientHeight) {
      n.scrollTop += rect.top + rect.height / 2 - box.top - n.clientTop - n.clientHeight / 2;
    }
    if (/auto|scroll/.test(style.overflowX) && n.scrollWidth > n.clientWidth) {
      n.scrollLeft += rect.left + rect.width / 2 - box.left - n.clientLeft - n.clientWidth / 2;
    }
    if (n === log) break;
  }
  view.stuck = false;
  syncLatest();
}
function stepMatch(by) {
  if (!finder.ranges.length) return findMatches();
  finder.at = (finder.at + by + finder.ranges.length) % finder.ranges.length;
  showMatch();
}
function openFind() {
  $("findbar").hidden = false;
  $("findtext").focus();
  $("findtext").select();
  findMatches();
}
function closeFind() {
  $("findbar").hidden = true;
  finder.ranges = [];
  if (window.CSS && CSS.highlights) { CSS.highlights.delete("find"); CSS.highlights.delete("find-here"); }
  input.focus();
}
$("findtext").addEventListener("input", () => { finder.at = 0; findMatches(); });
$("findtext").addEventListener("keydown", (event) => {
  if (event.key === "Enter") { event.preventDefault(); stepMatch(event.shiftKey ? -1 : 1); }
  if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); closeFind(); }
});
$("findprev").addEventListener("click", () => stepMatch(-1));
$("findnext").addEventListener("click", () => stepMatch(1));
$("findclose").addEventListener("click", closeFind);
document.addEventListener("keydown", (event) => {
  if (event.defaultPrevented || dialog.open) return;
  const mod = event.metaKey || event.ctrlKey;
  if (!mod || event.altKey) return;
  const key = event.key.toLowerCase();
  if (key === "f" && !event.shiftKey && desktop) { event.preventDefault(); openFind(); }   // a browser has its own
  else if (key === "g" && !$("findbar").hidden) { event.preventDefault(); stepMatch(event.shiftKey ? -1 : 1); }
});

if (desktop && desktop.onCommand) {                   // the application menu's items
  desktop.onCommand((name, value) => {
    if (dialog.open) {
      if (name === "settings" && dialog.classList.contains("settings")
          && !document.querySelector("dialog.stacked[open]")) dialog.focus();
      return;
    }
    if (name === "new") clearSession();
    else if (name === "settings") openSettings();
    else if (name === "find") commandPalette();
    else if (name === "findtext") openFind();
    else if (name === "findnext" || name === "findprev") {
      if ($("findbar").hidden) openFind(); else stepMatch(name === "findnext" ? 1 : -1);
    }
    else if (name === "folder" && value) addProject(value);
    else if (name === "sidebar") toggleSide();
    else if (name === "workbench") window.freehandWorkbench?.open(value);
    else if (name === "session" && value && value !== view.session) guard(openSession)(value);   // its notification
  });
}

// Back to the page: the session open is seen now (the tab's mark goes), and what changed meanwhile is drawn.
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && view.overview) drawSessions();
});

// A session's address pasted into a tab that has the page open, or Back and Forward, change the hash: that session
// opens. (The page's own pushState fires no hashchange.)
const missing = () => { clearSession(); notice("That session is not here: deleted, or from another machine."); };
window.addEventListener("hashchange", () => {
  const id = location.hash.slice(1);
  if (id && id !== view.session) openSession(id).catch(missing);
  else if (!id && view.session) clearSession();
});

(async function start() {
  const initialLoad = sessionLoad;
  const wanted = location.hash.slice(1) || recall("freehand.lastSession", "");             // read now: a first message sent meanwhile sets the hash too
  try {
    // the folder last looked at (a server kept in the background was started in some other one)
    const last = (() => { try { return localStorage.getItem("freehand.cwd"); } catch { return null; } })();
    const saved = desktop?.lastFolder ? await desktop.lastFolder() : desktop ? null : undefined;
    const folder = last === "null" ? null : last || saved;
    await loadOverview(folder).catch(() => loadOverview(desktop ? null : undefined));
    if (sessionLoad !== initialLoad || view.session) {
      // Navigation may still be loading; startup must not cancel the person's selection.
    } else if (wanted) await openSession(wanted).catch(missing); else clearSession(true);
    // The overview makes the controls usable; a slow settings response must not reset them afterwards.
    const initialNotify = (await api(withCwd("/api/settings")).catch(() => ({ values: {} }))).values.notify;
    if (view.notify === undefined) view.notify = initialNotify;
  } catch (err) {
    notice(err.message);
  }
  // the sidebar follows sessions working elsewhere: often while any works, rarely otherwise
  // (and, while one works, in a tab out of sight too: its end is what a notification says)
  let last = Date.now();
  setInterval(() => {
    const working = sessionGroups(view.overview).some((p) => p.sessions.some((s) => s.busy));
    if (document.hidden && !working) return;
    if (!document.hidden && ($("sessions").contains(document.activeElement) || document.querySelector(".pop"))) return;
    if (!working && Date.now() - last < 20000) return;
    last = Date.now();
    loadOverview().catch(() => {});
  }, 3000);
})();
