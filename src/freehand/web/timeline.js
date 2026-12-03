/* The rail is outside the transcript: folding work and streaming output must not move its hit targets. */
function conversationTimeline(log, beforeJump) {
  const make = (tag, cls, text = "") => {
    const node = document.createElement(tag);
    node.className = cls;
    node.textContent = text;
    return node;
  };
  const rail = make("nav", "timeline");
  rail.setAttribute("aria-label", "Conversation turns");
  const marks = make("div", "timeline-marks");
  rail.append(marks);
  const preview = make("aside", "timeline-preview");
  preview.id = "timeline-preview";
  preview.setAttribute("aria-label", "Conversation preview");
  rail.hidden = preview.hidden = true;
  log.after(rail, preview);
  let turns = [], active = -1, shape = "", anchor = null, frame = 0, closeTimer = 0, dirty = true;
  // Pixel pitch of a dot and of a bar (kept in step with app.css), and the most height the rail may take: a short
  // column reads as one control, where marks spread over the whole window read as scattered noise.
  const DOT = 10, BAR = 16, REACH = 168;
  const date = (turn, options) => turn.at ? new Date(turn.at).toLocaleString(undefined, options) : "";
  const time = (turn) => date(turn, { hour: "numeric", minute: "2-digit" });
  const engaged = () => rail.matches(":hover") || preview.matches(":hover")
    || rail.contains(document.activeElement) || preview.contains(document.activeElement);

  function hide() {
    clearTimeout(closeTimer);
    if (anchor) anchor.setAttribute("aria-expanded", "false");
    preview.hidden = true;
    anchor = null;
  }
  function leave() {
    clearTimeout(closeTimer);
    closeTimer = setTimeout(() => { if (!engaged()) { hide(); schedule(); } }, 160);
  }
  function placePreview() {
    if (!anchor || preview.hidden) return;
    const bounds = log.getBoundingClientRect(), mark = anchor.getBoundingClientRect();
    preview.style.maxHeight = `${Math.max(0, bounds.height - 16)}px`;
    preview.style.width = `${Math.min(340, Math.max(0, bounds.width - 48))}px`;
    preview.style.left = `${bounds.left + 36}px`;
    const height = preview.getBoundingClientRect().height;
    preview.style.top = `${Math.max(bounds.top + 8, Math.min(mark.top - height / 2,
      bounds.bottom - height - 8))}px`;
  }
  function jump(index) {
    const turn = turns[index];
    if (!turn) return;
    hide();
    beforeJump();
    turn.node.tabIndex = -1;
    turn.node.focus({ preventScroll: true });
    log.scrollTo({ top: log.scrollTop + turn.node.getBoundingClientRect().top
      - log.getBoundingClientRect().top - 16,
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
  }
  function show(button, start, end) {
    clearTimeout(closeTimer);
    hide();
    anchor = button;
    button.setAttribute("aria-expanded", "true");
    const first = turns[start], last = turns[end];
    preview.replaceChildren(make("div", "timeline-title", first.text));
    const meta = make("div", "timeline-meta");
    if (start === end) {
      meta.append(make("span", "", `${start + 1} of ${turns.length}`), make("span", "", date(first)));
    } else {
      const day = date(first, { month: "short", day: "numeric" });
      const lastDay = date(last, { month: "short", day: "numeric" });
      const range = first.at && last.at ? `${day}, ${time(first)} – `
        + `${day === lastDay ? "" : lastDay + ", "}${time(last)} · ` : "";
      meta.textContent = `${range}${end - start + 1} turns · ${start + 1}–${end + 1} of ${turns.length}`;
    }
    preview.append(meta);
    if (start !== end) {
      const list = make("div", "timeline-list");
      for (let i = start; i <= end; i++) {
        const row = make("button", "timeline-row");
        row.type = "button";
        row.append(make("span", "timeline-time", time(turns[i]) || `${i + 1}`),
          make("span", "timeline-excerpt", turns[i].text));
        row.setAttribute("aria-label", `Turn ${i + 1}: ${turns[i].text}`);
        row.addEventListener("click", () => jump(i));
        list.append(row);
      }
      preview.append(list);
    }
    preview.hidden = false;
    placePreview();
  }
  function marker(start, end) {
    const button = make("button", "timeline-mark" + (start !== end ? " group" : ""));
    button.type = "button";
    button.dataset.start = start;
    button.dataset.end = end;
    button.setAttribute("aria-label", start === end ? `Turn ${start + 1}: ${turns[start].text}`
      : `Turns ${start + 1}–${end + 1}: ${turns[start].text}`);
    button.setAttribute("aria-controls", preview.id);
    button.setAttribute("aria-expanded", "false");
    button.addEventListener("mouseenter", () => show(button, start, end));
    button.addEventListener("focus", () => show(button, start, end));
    button.addEventListener("click", () => jump(start));
    return button;
  }
  // When every turn cannot have a dot, the earliest fold into bars of equal size, counted from the first turn so
  // that a new turn rarely moves them. The latest turns keep their own dots: they are where a reader goes most.
  function layout(count, room) {
    if (count * DOT <= room) return { size: 1, bars: 0 };
    for (let size = 2; size < count; size++) {
      for (let bars = 1; bars * size <= count - 2; bars++) {
        if ((count - bars * size) * DOT + bars * BAR <= room) return { size, bars };
      }
    }
    return { size: 1, bars: 0 };
  }
  function draw(plan) {
    hide();
    marks.replaceChildren();
    // There are no model-generated topics in Freehand. Consecutive runs of turns keep long chats navigable instead.
    for (let b = 0; b < plan.bars; b++) marks.append(marker(b * plan.size, (b + 1) * plan.size - 1));
    for (let i = plan.bars * plan.size; i < turns.length; i++) marks.append(marker(i, i));
  }
  function update() {
    frame = 0;
    let changed = false;
    if (dirty) {
      dirty = false;
      const nodes = [...log.querySelectorAll(":scope > .you:not(.queued)")];
      changed = nodes.length !== turns.length || nodes.some((node, i) => node !== turns[i]?.node);
      if (changed) {
        turns = nodes.map((node) => ({ node,
          text: node.querySelector(".text")?.textContent.trim().replace(/\s+/g, " ").slice(0, 240) || "Attached image",
          at: Number(node.dataset.at) || 0 }));
      }
    }
    // One turn is all in sight already: a lone mark beside it would be a stray dot, not navigation.
    rail.hidden = turns.length < 2;
    if (turns.length < 2) { active = -1; shape = ""; marks.replaceChildren(); hide(); return; }
    const bounds = log.getBoundingClientRect();
    rail.style.top = `${log.offsetTop + 8}px`;
    rail.style.height = `${Math.max(0, bounds.height - 16)}px`;
    // Binary search avoids measuring every message on each scroll or streamed chunk.
    let low = 0, high = turns.length;
    while (low < high) {
      const mid = (low + high) >>> 1;
      if (turns[mid].node.getBoundingClientRect().top <= bounds.top + 64) low = mid + 1;
      else high = mid;
    }
    active = log.scrollHeight - log.clientHeight - log.scrollTop < 2 ? turns.length - 1 : Math.max(0, low - 1);
    const plan = layout(turns.length, Math.min(REACH, bounds.height - 24));
    const nextShape = `${turns.length}:${plan.size}:${plan.bars}`;
    // A resize may refold the marks, but not under a pointer or focus that is using them.
    if (changed || (nextShape !== shape && !engaged())) {
      shape = nextShape;
      draw(plan);
    }
    for (const button of marks.children) {
      const current = active >= Number(button.dataset.start) && active <= Number(button.dataset.end);
      if (current) button.setAttribute("aria-current", "step"); else button.removeAttribute("aria-current");
      button.tabIndex = current ? 0 : -1;
      if (current && !engaged()) {
        const top = button.offsetTop;
        if (top < marks.scrollTop || top + button.offsetHeight > marks.scrollTop + marks.clientHeight) {
          marks.scrollTop = top - marks.clientHeight / 2;
        }
      }
    }
    placePreview();
  }
  function schedule() { if (!frame) frame = requestAnimationFrame(update); }
  rail.addEventListener("keydown", (event) => {
    const buttons = [...marks.children], index = buttons.indexOf(document.activeElement);
    let next;
    if (event.key === "ArrowDown") next = Math.min(buttons.length - 1, index + 1);
    if (event.key === "ArrowUp") next = Math.max(0, index - 1);
    if (event.key === "Home") next = 0;
    if (event.key === "End") next = buttons.length - 1;
    if (next !== undefined) { event.preventDefault(); event.stopPropagation(); buttons[next]?.focus(); }
    if (event.key === "ArrowRight" && !preview.hidden) {
      event.preventDefault(); preview.querySelector("button")?.focus();
    }
  });
  for (const node of [rail, preview]) {
    node.addEventListener("mouseenter", () => clearTimeout(closeTimer));
    node.addEventListener("mouseleave", leave);
    node.addEventListener("focusout", leave);
  }
  // Escape dismisses a preview rather than reaching the application's stop-working shortcut.
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.isComposing || event.keyCode === 229 || preview.hidden) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (preview.contains(document.activeElement)) anchor?.focus({ preventScroll: true });
    hide();
  }, true);
  document.addEventListener("pointerdown", (event) => {
    if (!rail.contains(event.target) && !preview.contains(event.target)) hide();
  });
  marks.addEventListener("scroll", placePreview, { passive: true });
  log.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", schedule);
  new ResizeObserver(schedule).observe(log);
  new MutationObserver((changes) => {
    if (changes.some((change) => change.target === log)) dirty = true;
    schedule();
  }).observe(log, { childList: true, subtree: true, characterData: true });
  log.addEventListener("load", schedule, true);
  log.addEventListener("toggle", schedule, true);
  schedule();
}
