// Human-operated workbench. Nothing here runs an agent turn or silently adds text to the model's context.
"use strict";
(() => {
  const sections = [["files", "Files", "文件"], ["git", "Git", "Git"], ["terminal", "Terminal", "终端"],
    ["preview", "Web preview", "网页预览"], ["tasks", "Activity", "活动"], ["workspaces", "Workspaces", "工作空间"],
    ["usage", "Usage", "用量"], ["trash", "Trash", "废纸篓"],
    ["skills", "Skills", "技能管理"], ["appearance", "Appearance", "外观"],
    ["health", "About", "关于"], ["compaction", "Context", "上下文"], ["shortcuts", "Shortcuts", "快捷键"]];
  const prefs = recall("freehand.appearance", { language: "en", font: "system", size: 14, density: "comfortable" });
  // The active language may change after the startup preferences were loaded.
  const tr = (en, zh) => document.documentElement.lang === "zh-CN" ? zh || en : en;
  const label = (key) => { const s = sections.find((s) => s[0] === key); return tr(s[1], s[2]); };
  const defaultKeys = { new: "Mod+N", switcher: "Mod+K", settings: "Mod+,", sidebar: "Mod+B",
    files: "Alt+1", git: "Alt+2", terminal: "Mod+J", tasks: "Alt+4", health: "Alt+5", panel: "Mod+Alt+B" };
  let recordingKey = false;
  const syncKeys = () => {
    const keys = { ...defaultKeys, ...recall("freehand.keybindings", {}) };
    desktop?.setShortcuts?.(keys).catch(() => toast("Native shortcut settings could not be updated."));
    const hint = $("new").querySelector("kbd");
    if (hint) hint.textContent = keys.new.replace("Mod+", MOD);
  };
  let selected = "files";
  // a commit message being written outlives the Git panel being drawn again (a stage, an unstage, a refresh), one per
  // repository; it is let go once committed
  const commitDrafts = new Map();
  const filesAt = new Map();                          // the Files list's folder and options, per conversation
  // pages of the settings window (the workbench draws them there) and the settings tab each is on
  const settingsTab = { workspaces: "workspaces", usage: "usage", trash: "trash",
    skills: "skills", appearance: "appearance", health: "about", compaction: "context", shortcuts: "shortcuts" };
  const button = (text, run, cls = "") => {
    const node = el("button", "btn " + cls, text);
    node.type = "button";
    node.addEventListener("click", guard(async () => {
      node.disabled = true;
      try { await run(); } finally { node.disabled = false; }
    }));
    return node;
  };
  const text = (value, cls = "lede") => el("p", cls, value);
  // a settings page's pieces: a heading with tools beside it, a box, a box with its unit, a value read out
  const heading = (title, ...tools) => {
    const node = el("div", "section-head"), box = el("span", "section-tools");
    box.append(...tools);
    node.append(el("h3", "", title), box);
    return node;
  };
  const textBox = (value = "", type = "text", placeholder = "") => {
    const node = el("input");
    node.type = type;
    node.value = value ?? "";
    node.placeholder = placeholder;
    node.spellcheck = false;
    return node;
  };
  const iconButton = (glyph, title, run, cls = "") => {
    const node = el("button", `icon ${cls}`.trim());
    node.type = "button";
    node.append(icon(glyph));
    node.title = title;
    node.setAttribute("aria-label", title);
    node.addEventListener("click", guard(async () => {
      node.disabled = true;
      try { await run(); } finally { node.disabled = false; }
    }));
    return node;
  };
  const unit = (node, word) => { const box = el("span", "unit"); box.append(node, word); return box; };
  const value = (words) => el("span", "value", words);
  const actions = (note, ...buttons) => {
    const box = el("div", "settings-actions");
    if (note) box.append(el("span", "note", note));
    box.append(...buttons);
    return box;
  };
  const disclosure = (title, ...content) => {
    const box = el("details", "more-settings"), summary = el("summary");
    summary.append(icon("chev"), title);
    box.append(summary, ...content);
    return box;
  };
  // a shortcut as the system writes it: ⌥⌘B on a Mac, Ctrl+Alt+B elsewhere
  const pretty = (combo) => {
    const parts = combo.split("+"), key = parts.pop();
    if (MOD !== "⌘") return [...parts.map((p) => (p === "Mod" ? "Ctrl" : p)), key].join("+");
    return ["Alt", "Shift", "Mod"].filter((m) => parts.includes(m))
      .map((m) => ({ Alt: "⌥", Shift: "⇧", Mod: "⌘" })[m]).join("") + key;
  };
  const row = (...nodes) => { const n = el("div", "wb-row"); n.append(...nodes); return n; };
  const field = (title, value = "", type = "text") => {
    const wrap = el("label", "wb-field");
    const input = el(type === "textarea" ? "textarea" : "input");
    if (type !== "textarea") input.type = type;
    input.value = value;
    input.spellcheck = false;
    wrap.append(el("span", "", title), input);
    return { wrap, input };
  };
  const select = (options, value, change) => {
    const node = el("select");
    for (const [v, name] of options) { const opt = el("option", "", name); opt.value = v; node.append(opt); }
    node.value = value;
    if (change) node.addEventListener("change", () => change(node.value));
    return node;
  };
  const request = (name, data = {}, sid = view.session) => {
    const query = new URLSearchParams({ ...(sid ? { session: sid } : {}), ...data });
    return api(`/api/workbench/${name}?${query}`);
  };
  const post = (name, data = {}, sid = view.session) => api(`/api/workbench/${name}`, { session: sid, ...data });
  const danger = (title, detail, action = "Continue") => confirmDialog(title, detail, action, { danger: true });
  // Settings overlays a still-usable drawer; each surface owns its attached body independently.
  const active = (body) => body.isConnected
    && (!body.closest("dialog") || body.closest("dialog").open)
    && (!body.closest("#drawer") || !$("drawer").hidden);
  const size = (n) => n >= 1e9 ? `${(n / 1e9).toFixed(2)} GB` : fileSize(n || 0);
  const newSession = async () => { await ensureSession(); return Boolean(view.session); };
  const explainFolder = (body) => body.append(panelEmpty("folder", tr("No conversation yet", "还没有会话"), tr(
    "A conversation's files, Git and preview show here. Starting one does not call a model.",
    "会话的文件、Git 与预览会显示在这里。新建会话不会调用模型。"), button(tr("Start a conversation", "新建会话"),
    async () => { if (await newSession()) open(selected); }, "ink")));
  function feedback(path, lines = "", line = "") {
    guard(async () => {
      const quote = (line || window.getSelection()?.toString() || "").slice(0, 4000);
      const note = await askText(tr("Review feedback", "评审反馈"), tr(
        "Describe the change you want. It will be added to your draft, not sent automatically.",
        "描述需要修改的内容。反馈会加入草稿，不会自动发送给模型。"));
      if (!note) return;
      const reference = `${path}${lines ? ":" + lines : ""}`;
      putInInput(`Review: ${reference}\n${quote ? "```\n" + quote + "\n```\n" : ""}${note}`);
      keepDraft(); saveDrafts(); input.focus();
      toast(tr("Feedback added to draft", "反馈已加入草稿"));
    })();
  }
  async function editor(path = ".", line = 1, sid = view.session) {
    await post("editor", { path, line, editor: recall("freehand.editor", "code") }, sid);
  }
  async function saveAs(path, sid) {
    const name = path.split("/").pop();
    const destination = desktop?.saveAs ? await desktop.saveAs(name) : await askText("Save a copy",
      "Absolute destination path, including the new name. Existing files are never overwritten.");
    if (destination) { await post("save-as", { path, destination }, sid); toast("Copy saved"); }
  }
  // where Models is: a connection open, adding one, or one's advanced settings; forgotten when Settings opens
  const modelsView = {};
  let settingsHost = null, settingsKey = "";
  // A page of the settings window, drawn into *host*; open() of the same page later draws it there again.
  async function render(key, host, options = {}) {
    settingsHost = host; settingsKey = key;
    const body = el("div", "workbench");
    body.dataset.section = key;
    host.replaceChildren(body);
    body.append(text(tr("Loading…", "加载中…")));
    try {
      await panels[key](body, view.session, options);
    } catch (error) {
      if (active(body)) body.replaceChildren(text(error.message, "wb-error"),
        button(tr("Try again", "重试"), () => render(key, host, options)));
    }
  }
  async function open(key = selected) {
    if (key === "terminal") { window.freehandPanels?.terminal.show(); return; }
    if (settingsTab[key]) {
      if (settingsHost?.isConnected && settingsHost.closest("dialog")?.open && settingsKey === key) {
        return render(key, settingsHost);
      }
      openSettings(settingsTab[key]);                 // not awaited: it settles when the window closes
      return;
    }
    if (!sections.some((s) => s[0] === key)) return;
    selected = key;
    const sid = view.session;
    const body = el("div", "workbench");
    body.dataset.section = key;
    openDrawer("workbench", label(key), [iconButton("refresh", tr("Refresh", "刷新"), () => open(key), "refresh")],
      [body]);
    if (["files", "git", "preview"].includes(key) && !sid) { explainFolder(body); return; }
    body.append(text(tr("Loading…", "加载中…")));
    try {
      await panels[key](body, sid);
    } catch (error) {
      if (active(body)) body.replaceChildren(text(error.message, "wb-error"),
        button(tr("Try again", "重试"), () => open(key)));
    }
  }
  // Spending through the period as one rising line: what was spent by each day, each session counted whole on the
  // day it was last used (by month for all time). A shape of the spending, not an invoice.
  const money = (n) => n > 0 && n < 0.01 ? "<$0.01"
    : `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  function usageBuckets(found, period) {
    const byMonth = period === "year";
    const key = (t) => { const d = new Date(t * 1000);
      return byMonth ? `${d.getFullYear()}-${d.getMonth()}` : d.toDateString(); };
    const buckets = [], now = new Date();
    const name = (d) => d.toLocaleDateString(undefined, byMonth ? { month: "short" }
      : { month: "short", day: "numeric" });
    if (byMonth) {                                  // the whole year, the months still to come drawn empty
      for (let m = 0; m < 12; m++) { const d = new Date(now.getFullYear(), m, 1);
        buckets.push({ key: key(d / 1000), label: name(d), cost: 0 }); }
    } else {
      const days = period === "week" ? 7 : now.getDate();
      for (let i = days - 1; i >= 0; i--) { const d = new Date(now); d.setDate(now.getDate() - i);
        buckets.push({ key: key(d / 1000), label: name(d), cost: 0 }); }
    }
    const at = new Map(buckets.map((b) => [b.key, b]));
    for (const s of found) {
      const b = at.get(key(s.updated));
      if (b) b.cost += s.cost || 0;
    }
    let sum = 0;
    for (const b of buckets) { sum += b.cost; b.total = sum; }
    return buckets;
  }
  // a bar for each day (each month, for the year), each painted as the bars of the README's benchmark chart; the
  // hovered one says what was spent then and by then
  function usageChart(found, period) {
    const buckets = usageBuckets(found, period), n = buckets.length;
    const top = Math.max(...buckets.map((b) => b.cost), 0.01);
    const chart = el("div", "usage-chart");
    chart.setAttribute("role", "img");
    chart.setAttribute("aria-label", tr("Estimated cost over time", "预估费用随时间变化"));
    const plot = el("div", "plot"), hits = el("div", "hits"), tip = el("div", "usage-tip");
    const centre = (i) => (i + 0.5) / n * 100;
    const heights = buckets.map((b) => b.cost > 0 ? b.cost / top * 100 : 0);
    const show = (i) => {
      [...hits.children].forEach((slot, k) => slot.classList.toggle("on", k === i));
      const at = centre(i), { label, total } = buckets[i];
      tip.style.left = `${at}%`;
      tip.style.bottom = `calc(${heights[i]}% + 12px)`;
      tip.style.transform = `translateX(${-at}%)`;                  // the first and last stay inside the card
      tip.replaceChildren(el("span", "", label), el("b", "", money(buckets[i].cost)),
        el("span", "", tr(`${money(total)} to date`, `累计 ${money(total)}`)));
      chart.classList.add("reading");
    };
    buckets.forEach((b, i) => {
      const slot = el("div"), bar = el("div", "bar");
      if (heights[i]) { bar.style.height = `${heights[i]}%`; slot.append(bar); } else slot.classList.add("none");
      bar.style.animationDelay = `${Math.min(i * 12, 300)}ms`;
      slot.addEventListener("mouseenter", () => show(i));
      hits.append(slot);
    });
    hits.addEventListener("mouseleave", () => {
      chart.classList.remove("reading");
      for (const slot of hits.children) slot.classList.remove("on");
    });
    plot.append(hits, tip);
    const axis = el("div", "axis");
    for (const i of n > 2 ? [0, Math.floor((n - 1) / 2), n - 1] : [...buckets.keys()]) {
      const label = el("span", "", buckets[i].label);
      label.style.left = `${centre(i)}%`;
      label.style.transform = `translateX(${-centre(i)}%)`;
      axis.append(label);
    }
    chart.append(plot, axis);
    return chart;
  }
  // each model's share of the cost as a stretch of one ring, the ring itself the logo's colours all the way round
  // (yellow at the top, through orange, red, pink and violet, to blue and cyan), parted by a thin gap between
  // models; the total in its middle, a legend beside it, and pointing at either picks out both
  const SPECTRUM = ["#ffc42e", "#ff8a2a", "#ff4a4a", "#ff4d8d", "#d43dd0", "#7a4dff", "#3a78ff", "#22c3f3"];
  const hue = (t) => {
    const x = Math.min(Math.max(t, 0), 1) * (SPECTRUM.length - 1), i = Math.min(Math.floor(x), SPECTRUM.length - 2);
    const rgb = (c) => [1, 3, 5].map((k) => parseInt(c.slice(k, k + 2), 16));
    const [from, to] = [rgb(SPECTRUM[i]), rgb(SPECTRUM[i + 1])];
    return `rgb(${from.map((v, k) => Math.round(v + (to[k] - v) * (x - i))).join(" ")})`;
  };
  function modelRing(models, cost) {
    const box = el("div", "usage-models"), figure = el("div", "usage-ring"), legend = el("div", "usage-legend");
    const paint = el("div", "paint"), ranked = [...models].sort((a, b) => b[1].cost - a[1].cost);
    const middle = el("div", "middle"), centre = (big, small) => middle.replaceChildren(el("b", "", big),
      el("span", "", small));
    const whole = () => centre(money(cost), tr(`${ranked.length} model${ranked.length === 1 ? "" : "s"}`,
      `${ranked.length} 个模型`));
    // where each priced model's stretch starts and ends, as fractions of the way round
    const spans = [];
    let at = 0;
    for (const [, m] of ranked) {
      const part = cost > 0 ? m.cost / cost : 0;
      spans.push(part > 0 ? [at, at + part] : null);
      at += part;
    }
    const parts = spans.filter(Boolean).length, gap = parts > 1 ? 2.5 : 0;
    const draw = (k) => {
      const stops = [];
      spans.forEach((span, i) => {
        if (!span) return;
        const [start, end] = span.map((t) => t * 360), from = start + gap / 2, to = Math.max(end - gap / 2, from);
        const shade = (c) => k === null || k === i ? c : `color-mix(in srgb, ${c} 22%, transparent)`;
        stops.push(`transparent ${start}deg ${from}deg`);
        for (let d = from; d < to; d += 12) stops.push(`${shade(hue(d / 360))} ${d}deg`);
        stops.push(`${shade(hue(to / 360))} ${to}deg`, `transparent ${to}deg ${end}deg`);
      });
      paint.style.background = stops.length ? `conic-gradient(${stops.join(", ")})` : "var(--fill)";
    };
    // two services can offer a model of the same name: then each says which it is
    const names = ranked.map(([m]) => modelLabel(m) || "Unknown model");
    const lines = [];
    ranked.forEach(([name, m], i) => {
      const shown = modelLabel(name) || tr("Unknown model", "未知模型");
      const twin = names.filter((n) => n === shown).length > 1;
      const share = cost > 0 && m.cost > 0 ? Math.max(1, Math.round(m.cost / cost * 100)) : 0;
      const line = el("div", "usage-model"), what = el("div", "what"), dot = el("span", "dot");
      dot.style.background = spans[i] ? hue((spans[i][0] + spans[i][1]) / 2) : "var(--fill-strong)";
      what.append(el("b", "", shown), el("span", "", [twin ? name : "",
        tr(`${m.count} conversation${m.count === 1 ? "" : "s"}`, `${m.count} 个会话`)].filter(Boolean).join(" · ")));
      line.append(dot, what, el("span", "share", share ? `${share}%` : ""),
        el("span", "amount", m.cost > 0 || m.priced ? money(m.cost) : tr("No price", "无价格")));
      line.title = name || "";
      line.addEventListener("mouseenter", () => pick(i));
      legend.append(line);
      lines.push([line, share, shown]);
    });
    let picked = null;
    const pick = (k) => {
      if (k === picked) return;
      picked = k;
      box.classList.toggle("reading", k !== null);
      lines.forEach(([line], i) => line.classList.toggle("on", i === k));
      draw(k);
      if (k === null || !lines[k][1]) whole(); else centre(`${lines[k][1]}%`, lines[k][2]);
    };
    // the ring is one painted circle: which stretch the pointer is on is read from its angle
    figure.addEventListener("mousemove", (event) => {
      const r = figure.getBoundingClientRect(), x = event.clientX - r.left - r.width / 2;
      const y = event.clientY - r.top - r.height / 2, far = Math.hypot(x, y) / (r.width / 2);
      const t = ((Math.atan2(x, -y) / (2 * Math.PI)) + 1) % 1;
      const k = far > 0.72 && far <= 1 ? spans.findIndex((span) => span && t >= span[0] && t < span[1]) : -1;
      pick(k < 0 ? null : k);
    });
    box.addEventListener("mouseleave", () => pick(null));
    draw(null);
    whole();
    figure.append(paint, middle);
    box.append(figure, legend);
    return box;
  }
  const panels = {
    async files(body, sid) {
      // where the list was, per conversation: back from a file, or the tab opened again, it is there still
      let { folder, root, order, mode } = filesAt.get(sid) || { folder: ".", root: "work", order: "name", mode: "all" };
      const tree = el("div", "file-tree"), bread = el("div", "wb-breadcrumb");
      // the filter says what it is in the field itself, as a search field does
      const search = el("input", "wb-filter");
      search.type = "search";
      search.placeholder = tr("Filter this folder", "筛选当前文件夹");
      search.setAttribute("aria-label", search.placeholder);
      search.autocomplete = "off";
      search.spellcheck = false;
      let items = [];
      const select1 = (row) => {
        tree.querySelectorAll(".file-row.selected").forEach((r) => r.classList.remove("selected"));
        row.classList.add("selected");
      };
      // a row's other actions are in its menu, under the pointer, instead of a row of buttons above the list
      const rowMenu = (anchor, item, f) => {
        select1(item);
        if (f.directory) {
          popMenu(anchor, [f.name, ["Open", () => { folder = f.path; guard(load)(); }],
            ["Open in editor", () => editor(f.path, 1, sid)], "-", ["Copy path", () => copy(f.path, "path copied")]]);
        } else {
          void fileMenu(anchor, sid, f.path, [["Open in editor", () => editor(f.path, 1, sid)],
            ["Save as…", () => saveAs(f.path, sid)], ["Feedback", () => feedback(f.path)]]);
        }
      };
      const render = () => {
        tree.replaceChildren();
        const found = items.filter((f) => f.name.toLowerCase().includes(search.value.toLowerCase()));
        found.sort((a, b) => Number(b.directory) - Number(a.directory)
          || (order === "modified" ? b.modified - a.modified : a.name.localeCompare(b.name)));
        for (const f of found) {
          const item = el("div", "file-row");
          const name = button("", async () => {
            select1(item);
            if (f.directory) { folder = f.path; await load(); } else previewFile(sid, f.path);
          }, f.directory ? "file-name folder" : "file-name");
          name.replaceChildren(icon(f.directory ? "folder" : "file"), el("span", "", f.name));
          name.title = f.path;
          name.addEventListener("contextmenu", (event) => { event.preventDefault(); rowMenu(name, item, f); });
          const more = el("button", "icon row-more");
          more.type = "button";
          more.setAttribute("aria-label", `More for ${f.name}`);
          more.append(icon("more"));
          more.addEventListener("click", () => rowMenu(more, item, f));
          item.append(name, el("span", "sub", f.directory ? "" : size(f.bytes)), more);
          tree.append(item);
        }
        if (!found.length) {
          tree.append(text(search.value ? tr("Nothing here matches.", "没有匹配的文件。")
            : tr("This folder is empty.", "此文件夹为空。"), "lede empty"));
        }
      };
      const load = async () => {
        const data = await request("files", { root, path: folder }, sid);
        if (!active(body)) return;
        folder = data.folder;
        filesAt.set(sid, { folder, root, order, mode });
        items = data.items;
        if (mode === "changed") {
          const changes = await api(`/api/sessions/${sid}/changes`);
          const paths = new Set(changes.files.map((f) => data.root + "/" + f.path));
          items = items.filter((f) => f.directory || paths.has(f.path));
        }
        // the folder as the steps from the top one, each a way back up
        const steps = [];
        const inside = folder.startsWith(data.root) ? folder.slice(data.root.length).split("/").filter(Boolean) : [];
        const top = root === "session" ? tr("Conversation data", "会话数据") : baseName(data.root) || data.root;
        [top, ...inside].forEach((name, i) => {
          const target = [data.root, ...inside.slice(0, i)].join("/");
          if (i) steps.push(el("span", "crumb-sep", "/"));
          const step = button(name, () => { folder = target; return load(); }, "crumb");
          step.title = target;
          step.disabled = i === inside.length;
          steps.push(step);
        });
        bread.replaceChildren(...steps);
        bread.title = folder;
        render();
      };
      search.addEventListener("input", render);
      const promote = async () => {
        const destination = await askText("Move to project", "Choose a new absolute project folder. Files will be "
          + "copied or moved there. You will choose how to preserve the original files next.");
        if (!destination) return;
        const mode = await openDialog((box, done) => {
          box.append(el("h2", "", "Copy or move working files?"), text("The original conversation and its context "
            + "stay in place. Moving leaves its working folder empty and old file links may no longer work. "
            + "Shared workspaces can only be copied."), row(button("Cancel", () => done(null)),
            button("Copy (keep original)", () => done("copy")), button("Move files", () => done("move"))));
        });
        if (!mode) return;
        const done = await post("promote", { destination, move: mode === "move", confirm: true }, sid);
        await addProject(done.path);
        toast("Project ready. Start a new conversation there; the original conversation history is preserved.");
      };
      const tools = el("button", "icon");
      tools.type = "button";
      tools.title = tr("View options and actions", "显示选项与操作");
      tools.setAttribute("aria-label", tr("Folder actions", "文件夹操作"));
      tools.setAttribute("aria-haspopup", "menu");
      tools.append(icon("more"));
      const tick = (on, words) => `${on ? "✓ " : ""}${words}`;
      tools.addEventListener("click", () => popMenu(tools, [
        tr("Show", "显示"),
        [tick(root === "work" && mode === "all", tr("All files", "全部文件")), () => {
          root = "work"; mode = "all"; folder = "."; guard(load)(); }],
        [tick(root === "work" && mode === "changed", tr("Changed files", "改动的文件")), () => {
          root = "work"; mode = "changed"; folder = "."; guard(load)(); }],
        [tick(root === "session", tr("Conversation data", "会话数据")), () => {
          root = "session"; mode = "all"; folder = "."; guard(load)(); }],
        "-",
        tr("Sort by", "排序"),
        [tick(order === "name", tr("Name", "名称")), () => { order = "name"; filesAt.set(sid, { folder, root, order,
          mode }); render(); }],
        [tick(order === "modified", tr("Recently modified", "最近修改")), () => { order = "modified";
          filesAt.set(sid, { folder, root, order, mode }); render(); }],
        "-",
        [tr("Open working folder", "打开工作文件夹"), () => post("open-folder", {}, sid)],
        [tr("Open in editor", "在编辑器中打开"), () => editor(".", 1, sid)],
        [tr("Move to project…", "迁移到项目…"), guard(promote)],
      ]));
      const bar = row(bread, tools);
      bar.classList.add("files-bar");
      body.replaceChildren(bar, search, tree);
      await load();
    },
    async git(body, sid) {
      const data = await request("git", {}, sid);
      if (!active(body)) return;
      const content = el("div", "git-content"), tabs = el("div", "wb-tabs");
      const refresh = () => open("git");
      const op = async (action, extra = {}) => {
        const result = await post("git", { action, ...extra }, sid);
        if (result.output) toast(result.output.slice(-300));
        if (result.path) {
          await addProject(result.path);
          toast("Worktree created. New conversations here have an isolated working folder.");
        } else await refresh();
      };
      const remote = async (action) => {
        if (await danger(cap(action), "Use this branch's configured remote? Git credentials and hooks are used. "
          + "Pull is fast-forward only; push never force-pushes.", cap(action))) {
          let upstream = "";
          if (action === "push" && !data.upstream) {
            upstream = await askText("Set upstream", "Remote name for this branch", data.remotes[0] || "origin");
            if (!upstream) return;
          }
          await op(action, { confirm: true, upstream });
        }
      };
      const summary = el("span", "git-branch");
      summary.append(icon("gitbranch"), el("b", "", data.branch || tr("Detached HEAD", "游离 HEAD")));
      const sync = data.ahead || data.behind ? `↑${data.ahead} ↓${data.behind}`
        : data.upstream ? tr("Up to date", "已同步") : tr("No upstream", "未设置上游");
      summary.append(el("span", "git-sync", sync));
      summary.title = [data.root, data.upstream || tr("No upstream", "未设置上游")].join("\n");
      const more = iconButton("more", tr("Git actions", "Git 操作"), () => popMenu(more, [
        ...["fetch", "pull", "push"].map((action) => [tr(cap(action)), () => guard(remote)(action)]),
        [tr("Open in editor", "在编辑器中打开"), () => guard(() => editor(".", 1, sid))()],
        "-",
        [tr("Stash (including untracked)", "贮藏（含未跟踪文件）"), () => guard(op)("stash")],
        [tr("Pop stash", "恢复最近的贮藏"), () => guard(op)("stash-pop")],
      ]), "git-options");
      more.setAttribute("aria-haspopup", "menu");
      const heading = row(summary, more);
      heading.classList.add("git-heading");
      body.replaceChildren(heading, tabs, content);
      const views = {
        Changes() {
          const chosen = new Set(), list = el("div", "git-files"), patch = el("div", "git-patch diff");
          const selection = row();
          selection.hidden = true;
          selection.classList.add("git-selection");
          patch.tabIndex = 0;
          const detail = el("div", "wb-review"), selected = { path: "", staged: false };
          const show = async (file, staged) => {
            selected.path = file.path; selected.staged = staged;
            const diff = await request("git-diff", { path: file.path, staged: staged ? "1" : "0",
              untracked: file.index === "?" ? "1" : "0" }, sid);
            if (!active(body)) return;
            // coloured as the conversation's diffs are, and opened with the file rather than below the fold
            patch.innerHTML = diff.patch ? diffHtml(diff.patch) : "";
            if (!diff.patch) patch.textContent = tr("No textual difference.", "没有文本差异。");
            if (diff.cut) patch.append(text(tr("Diff truncated", "差异已截断")));
            list.querySelectorAll(".wb-row").forEach((r) => r.classList.toggle("on", r.dataset.path === file.path));
            detail.replaceChildren(row(text(tr(staged ? "Staged" : "Working tree", staged ? "已暂存" : "工作目录")),
              button("Preview", () => previewFile(sid, data.root + "/" + file.path)),
              button("Feedback", () => feedback(file.path)),
              button("Editor", () => editor(data.root + "/" + file.path, 1, sid))), patch);
          };
          for (const f of data.files) {
            const check = el("input"); check.type = "checkbox"; check.setAttribute("aria-label", `Select ${f.path}`);
            check.addEventListener("change", () => {
              if (check.checked) chosen.add(f.path); else chosen.delete(f.path);
              selection.hidden = !chosen.size;
            });
            const name = button("", () => show(f, false), "file-name");
            const code = `${f.index}${f.worktree}`.trim() || "M";
            name.replaceChildren(el("span", `git-st st-${code[0] === "?" ? "U" : code[0]}`, code), el("span", "",
              f.path));
            const line = row(check, name);
            line.dataset.path = f.path;
            if (f.index !== " " && f.index !== "?") line.append(button("Staged", () => show(f, true)));
            list.append(line);
          }
          if (!data.files.length) list.append(panelEmpty("checkCircle", tr("Nothing to commit", "没有可提交的内容"),
            tr("Working tree clean", "工作区干净")));
          const message = field("Commit message");
          message.input.value = commitDrafts.get(data.root) || "";
          message.input.addEventListener("input", () => commitDrafts.set(data.root, message.input.value));
          const selectedPaths = () => {
            if (!chosen.size) throw new Error("Select files first.");
            return [...chosen];
          };
          selection.append(button("Stage selected", () => op("stage", { paths: selectedPaths() })),
            button("Unstage", () => op("unstage", { paths: selectedPaths() })),
            button("Discard unstaged…", async () => {
              const paths = selectedPaths();
              if (await danger("Discard unstaged changes?", paths.join("\n"), "Discard"))
                await op("discard", { paths, confirm: true });
            }, "danger"));
          content.replaceChildren(list, selection, detail);
          if (data.files.length) content.append(message.wrap,
            button("Commit staged", async () => {
              if (await confirmDialog("Commit staged files?", "Git hooks and signing run as configured. "
                + "Only the index is committed.", "Commit")) {
                const said = message.input.value;
                commitDrafts.delete(data.root);             // before the panel is drawn again around the commit
                try { await op("commit", { message: said }); }
                catch (err) { commitDrafts.set(data.root, said); throw err; }
              }
            }));
          if (data.files.some((f) => `${f.index}${f.worktree}`.includes("U")
            || ["AA", "DD"].includes(`${f.index}${f.worktree}`))) {
            content.append(text("Resolve conflicting files in your editor, then stage."));
          }
          if (data.files.length) show(data.files[0], false).catch(() => {});
        },
        History() {
          content.replaceChildren();
          const detail = el("pre", "git-patch");
          for (const line of data.log.split("\n").filter(Boolean)) {
            content.append(button(line, async () => {
              const found = await request("git-commit", { commit: line.split("\t")[0] }, sid);
              detail.textContent = found.patch + (found.cut ? "\n[Truncated]" : "");
            }, "commit-row"));
          }
          content.append(detail, el("h3", "", "Stashes"), el("pre", "", data.stashes.join("\n") || "No stashes"));
        },
        Branches() {
          content.replaceChildren();
          for (const branch of data.branches) content.append(row(el("code", "file-name", branch),
            button("Switch", () => op("switch", { branch })), button("Delete…", async () => {
              if (await danger("Delete branch?", "Only merged branches can be deleted here. Worktrees are kept.",
                "Delete"))
                await op("branch-delete", { branch, confirm: true });
            }), button("Merge…", async () => {
              if (await danger("Merge branch?", `Merge ${branch} into ${data.branch}?`, "Merge"))
                await op("merge", { branch });
            })));
          content.append(button("Create & switch branch…", async () => {
            const branch = await askText("New branch", "Branch name");
            if (branch) await op("branch", { branch });
          }));
        },
        Remotes() {
          content.replaceChildren(text("Git uses its own credentials. Do not put passwords in remote URLs."));
          for (const name of data.remotes) content.append(card(name, "", button("Remove…", async () => {
            if (await danger("Remove remote?", "Local branches and commits are kept.", "Remove"))
              await op("remote-remove", { name, confirm: true });
          })));
          content.append(button("Add remote…", async () => {
            const name = await askText("Remote name", "For example: origin");
            if (!name) return;
            const url = await askText("Remote URL", "HTTPS or git@host:repository; no embedded passwords.");
            if (url) await op("remote-add", { name, url, confirm: true });
          }));
        },
        Worktrees() {
          content.replaceChildren(text("Parallel conversations sharing a folder can overlap. A worktree isolates "
            + "files and the Git index while sharing repository history."));
          for (const w of data.worktrees) content.append(card(w.branch || "Detached HEAD", w.worktree,
            button("Open project", () => addProject(w.worktree)), button("Remove…", async () => {
              if (await danger("Remove worktree?", "Only a clean worktree without active conversations can be removed. "
                + "Git refuses dirty trees. The branch and history are kept.", "Remove"))
                await op("worktree-remove", { path: w.worktree, confirm: true });
            }, "danger")));
          content.append(button("New isolated worktree…", async () => {
            const branch = await askText("New worktree",
              "New branch name. The folder is managed under Freehand/worktrees.");
            if (branch) await op("worktree-add", { branch });
          }));
        },
      };
      for (const [name, draw] of Object.entries(views)) {
        const tab = button(name, () => {
          tabs.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.name === name)); draw();
        });
        tab.dataset.name = name; tabs.append(tab);
      }
      tabs.firstChild.classList.add("on"); views.Changes();
    },
    async preview(body, sid) {
      const saved = recall("freehand.previewURLs", {});
      const frame = el("iframe", "dev-preview"); frame.title = "Local development server";
      frame.setAttribute("sandbox", "allow-scripts allow-forms allow-same-origin allow-modals allow-downloads");
      frame.referrerPolicy = "no-referrer";
      const tool = iconButton;
      const address = textBox(saved[sid] || "", "text", "localhost:3000");
      address.className = "preview-address";
      address.setAttribute("aria-label", tr("Development server URL", "开发服务器地址"));
      const stage = el("div", "preview-stage");
      const problem = el("p", "preview-problem");
      // a page as wide as the panel, or as a phone is
      let phone = recall("freehand.previewPhone", false);
      const fit = () => {
        stage.classList.toggle("phone", phone);
        for (const [node, on] of [[wide, !phone], [narrow, phone]]) node.setAttribute("aria-pressed", String(on));
      };
      const load = () => {
        const typed = address.value.trim() || "localhost:3000";
        const u = new URL(/^[a-z]+:\/\//i.test(typed) ? typed : `http://${typed}`);
        if (!["http:", "https:"].includes(u.protocol) || !["127.0.0.1", "localhost"].includes(u.hostname)
          || !u.port || u.username || u.password || u.port === location.port) throw new Error("Use a different local "
            + "development port, not Freehand's own service. Example: http://localhost:3000");
        address.value = typed;
        // Cookies are host-scoped, not port-scoped. Never disclose this app's cookie to a development server.
        u.hostname = location.hostname === "localhost" ? "127.0.0.1" : "localhost";
        frame.src = u.href;
        saved[sid] = typed; keep("freehand.previewURLs", saved);
        stage.replaceChildren(frame);
        problem.textContent = tr("A blank page? The server may refuse to be framed: open it in your browser.",
          "页面空白？服务器可能禁止嵌入，请在浏览器中打开。");
      };
      const connect = () => { try { load(); } catch (error) { problem.textContent = error.message; } };
      const form = el("form", "preview-bar");
      const wide = tool("monitor", tr("As wide as the panel", "与面板同宽"), () => { phone = false;
        keep("freehand.previewPhone", false); fit(); }, "toggle");
      const narrow = tool("phone", tr("As wide as a phone", "手机宽度"), () => { phone = true;
        keep("freehand.previewPhone", true); fit(); }, "toggle");
      const devices = el("span", "preview-devices");
      devices.append(wide, narrow);
      form.append(tool("refresh", tr("Load again", "重新加载"), connect), address, devices,
        tool("external", tr("Open in your browser", "在浏览器中打开"), () => {
          connect(); if (frame.src) window.open(frame.src, "_blank", "noopener,noreferrer");
        }));
      form.addEventListener("submit", (event) => { event.preventDefault(); connect(); });
      const terminal = button(tr("Open a terminal", "打开终端"), () => window.freehandPanels?.terminal.show());
      const go = button(tr("Open", "打开"), connect, "ink");
      stage.append(panelEmpty("globe", tr("Preview a local site", "预览本地网站"), tr("Start your dev server in a "
        + "terminal, then type its address above. Only addresses on this computer open here.", "先在终端里启动开发"
        + "服务器，再在上方输入它的地址。这里只能打开本机地址。"), terminal, go));
      fit();
      body.replaceChildren(form, stage, problem);
      if (saved[sid]) connect();
    },
    async tasks(body) {
      // Cards are kept by conversation and changed in place as the list is fetched again, so a clock keeps
      // running, a button pressed keeps its state, and a card that leaves the tab folds away instead of vanishing.
      let filter = "running", first = true, items = [];
      const cards = new Map(), list = el("div", "act-list"), tabs = el("div", "wb-tabs act-tabs");
      const bar = el("div", "act-bar"), all = el("button", "btn act-all", tr("Mark all reviewed", "全部标为已查看"));
      all.type = "button";
      bar.append(tabs, all);
      body.replaceChildren(bar, list);
      const reviewedAt = (s) => (s.id in seen ? seen[s.id] : s.seen || 0);
      const unread = (s) => !s.busy && s.updated > reviewedAt(s) + 1;
      const failed = (s) => !s.busy && ["error", "failed", "interrupted"].includes(s.status);
      // failed ones wait here until looked at, as the unread do: reviewed, they leave, and All still lists them
      const tests = { running: (s) => s.busy, failed: (s) => failed(s) && unread(s), unread, all: () => true };
      const ago = (ts) => {
        const m = Math.round(Math.max(Date.now() / 1000 - ts, 0) / 60);
        return m < 1 ? tr("just now", "刚刚") : m < 60 ? tr(`${m} min ago`, `${m} 分钟前`)
          : m < 1440 ? tr(`${Math.round(m / 60)} h ago`, `${Math.round(m / 60)} 小时前`)
            : tr(`${Math.round(m / 1440)} d ago`, `${Math.round(m / 1440)} 天前`);
      };
      const clock = (since) => {
        const t = Math.max(0, Math.floor(Date.now() / 1000 - since));
        const pad = (n) => String(n).padStart(2, "0");
        return t < 60 ? `${t}s` : t < 3600 ? `${Math.floor(t / 60)}:${pad(t % 60)}`
          : `${Math.floor(t / 3600)}:${pad(Math.floor(t / 60) % 60)}:${pad(t % 60)}`;
      };
      const doingText = (d) => !d ? tr("Working in another window", "在另一个窗口中运行")
        : { thinking: tr("Working", "工作中"), writing: tr("Writing a reply", "正在写回复"),
          retrying: tr("Retrying…", "正在重试…"), compacting: tr("Compacting the context…", "正在压缩上下文…"),
          tool: tr(`Using ${d.text}…`, `正在使用 ${d.text}…`) }[d.kind] || d.text || tr("Working…", "运行中…");
      const statusText = (s) => ({ replied: tr("Done", "已完成"), error: tr("Failed", "失败"),
        failed: tr("Failed", "失败"), interrupted: tr("Interrupted", "已中断") })[s.status]
        || (s.status ? s.status.replace(/_/g, " ") : tr("Idle", "空闲"));
      const leave = (card) => {                       // fold away, then go; the list says so when it is empty
        if (card.classList.contains("leaving")) return;
        card.style.height = `${card.offsetHeight}px`;
        card.classList.add("leaving");
        requestAnimationFrame(() => { card.style.height = "0px"; });
        setTimeout(() => { card.remove(); drawEmpty(); }, 260);
      };
      const review = (ids) => {
        const before = ids.map((id) => [id, seen[id]]);
        for (const id of ids) markSeen(id);
        drawSessions();
        for (const id of ids) if (cards.get(id) && !tests[filter](items.find((s) => s.id === id) || {})) {
          leave(cards.get(id)); cards.delete(id);
        }
        drawTabs();
        toast(ids.length === 1 ? tr("Marked as reviewed", "已标为已查看")
          : tr(`${ids.length} marked as reviewed`, `已将 ${ids.length} 个标为已查看`), [tr("Undo", "撤销"), () => {
          for (const [id, at] of before) unmarkSeen(id, at);
          drawSessions();
          load().catch(() => {});
        }]);
      };
      const make = (s) => {
        const card = el("div", "act-card");
        card.tabIndex = 0;
        card.setAttribute("role", "button");
        card.dataset.id = s.id;
        const dot = el("span", "act-dot"), main = el("div", "act-main"), side = el("div", "act-side");
        const title = el("div", "act-title"), sub = el("div", "act-sub"), now = el("div", "act-now");
        const actions = el("div", "act-actions");
        main.append(title, sub, now);
        card.append(dot, main, side, actions);
        const go = () => openSession(s.id);
        card.addEventListener("click", (event) => { if (!event.target.closest("button")) go(); });
        card.addEventListener("keydown", (event) => {
          if (event.key === "Enter" && event.target === card) { event.preventDefault(); go(); }
        });
        return card;
      };
      const fill = (card, s) => {
        const [dot, main, side, actions] = card.children;
        const [title, sub, now] = main.children;
        const kind = s.busy ? "working" : failed(s) ? "failed" : unread(s) ? "unread" : "idle";
        if (card.dataset.kind !== kind) {
          card.dataset.kind = kind;
          dot.className = `act-dot ${kind}`;
          if (kind === "working") dot.style.animationDelay = `-${(Date.now() % 5200) / 1000}s`;
          actions.replaceChildren();
          if (s.busy) {
            // a small round stop, there while the row is pointed at or reached by keyboard
            const stop = el("button", "icon act-stop");
            stop.type = "button";
            stop.title = tr("Stop", "停止");
            stop.setAttribute("aria-label", tr("Stop", "停止"));
            stop.append(icon("stop"));
            stop.addEventListener("click", guard(async () => {
              stop.disabled = true;
              stop.title = tr("Stopping…", "正在停止…");
              await api(`/api/sessions/${s.id}/interrupt`, {});
            }));
            actions.append(stop);
          } else if (kind !== "idle") {
            const done = el("button", "icon act-review");
            done.type = "button";
            done.title = tr("Mark reviewed", "标为已查看");
            done.setAttribute("aria-label", done.title);
            done.append(icon("check"));
            done.addEventListener("click", () => review([s.id]));
            actions.append(done);
          }
        }
        title.textContent = s.title || tr("(no title)", "（无标题）");
        // where, with what, and how far it has got: one quiet line
        const project = s.project === "No project" ? tr("Conversation", "对话") : s.project;
        const progress = s.busy ? [s.steps ? tr(`${s.steps} steps`, `${s.steps} 步`) : "",
          s.commands ? tr(`${s.commands} commands`, `${s.commands} 条命令`) : ""] : [];
        sub.textContent = [project, s.branch, modelLabel(s.model), ...progress].filter(Boolean).join(" · ");
        if (s.busy) {
          // what the conversation's own live line says: its latest step's description, kept while the model
          // thinks between steps; a command only when its step has none, as the conversation shows it
          const d = s.doing, raw = d?.kind === "command" && !d.label;
          now.className = "act-now" + (raw ? " cmd" : "");
          now.replaceChildren(...(raw ? [icon("prompt"), el("code", "", d.text)]
            : [el("span", "shimmer", d?.label || doingText(d))]));
          now.title = raw ? d.text : d?.label || "";
          card.dataset.since = String(s.since || s.updated);
          side.replaceChildren(el("span", "act-clock", clock(Number(card.dataset.since))));
        } else {
          now.className = "act-now" + (failed(s) ? " bad" : "");
          now.title = s.summary || "";
          now.textContent = failed(s) && s.summary ? `${statusText(s)}: ${s.summary}` : statusText(s);
          side.replaceChildren(el("span", "act-ago", ago(s.updated)));
        }
      };
      const empty = () => panelEmpty("activity", { running: tr("Nothing running", "没有运行中的会话"),
        failed: tr("Nothing failed", "没有失败的会话"), unread: tr("All caught up", "都看过了"),
        all: tr("No conversations", "没有会话") }[filter], {
        running: tr("Conversations that are working appear here, with what they are doing.",
          "正在运行的会话会显示在这里，以及它们此刻在做什么。"),
        all: "" }[filter] ?? tr("Reviewed ones leave this list; All still has them.",
        "标为已查看后会离开这个列表，“全部”里仍然能找到。"));
      const drawEmpty = () => {
        const none = !list.querySelector(".act-card:not(.leaving)"), shown = list.querySelector(".act-empty");
        if (none && !shown) { const e = empty(); e.classList.add("act-empty"); list.append(e); }
        if (!none && shown) shown.remove();
        all.hidden = !(filter === "failed" || filter === "unread") || none;
      };
      const drawTabs = () => {
        for (const tab of tabs.children) {
          const n = tab.dataset.filter === "all" ? 0 : items.filter(tests[tab.dataset.filter]).length;
          tab.classList.toggle("on", tab.dataset.filter === filter);
          tab.querySelector(".count").textContent = n ? String(n) : "";
        }
      };
      const load = async () => {
        const data = await request("tasks");
        if (!active(body)) return;
        items = data.items;
        // opened with nothing running, it shows what finished since it was looked at: what its badge counted
        if (first && !items.some((s) => s.busy) && items.some(unread)) filter = "unread";
        first = false;
        const shown = items.filter(tests[filter]);
        const ids = new Set(shown.map((s) => s.id));
        for (const [id, card] of cards) if (!ids.has(id)) { leave(card); cards.delete(id); }
        let at = null;                                  // in the order of the list, new ones in their place
        for (const s of shown) {
          let card = cards.get(s.id);
          if (!card) { card = make(s); cards.set(s.id, card); card.classList.add("entering"); }
          fill(card, s);
          const next = at ? at.nextElementSibling : list.firstElementChild;
          if (next !== card) list.insertBefore(card, next);
          at = card;
        }
        drawTabs();
        drawEmpty();
      };
      for (const [key, en, zh] of [["running", "Running", "运行中"], ["failed", "Failed", "失败"],
        ["unread", "Needs review", "待查看"], ["all", "All", "全部"]]) {
        const tab = el("button", "btn", tr(en, zh));
        tab.type = "button";
        tab.dataset.filter = key;
        tab.append(el("span", "count"));
        tab.addEventListener("click", () => {
          if (filter === key) return;
          filter = key;
          for (const card of cards.values()) card.remove();
          cards.clear();
          list.replaceChildren();
          load().catch(() => {});
        });
        tabs.append(tab);
      }
      all.addEventListener("click", () => review(items.filter(tests[filter]).map((s) => s.id)));
      await load();
      if (!active(body)) return;
      let tick = 0;
      const timer = setInterval(() => {
        if (!active(body)) { clearInterval(timer); return; }
        for (const card of cards.values()) {
          const clockNode = card.querySelector(".act-clock");
          if (clockNode) clockNode.textContent = clock(Number(card.dataset.since));
        }
        if (++tick % 3 === 0) load().catch(() => {});
      }, 1000);
    },
    async workspaces(body) {
      const data = await request("workspaces");
      if (!active(body)) return;
      const total = data.items.reduce((n, w) => n + w.bytes, 0);
      body.replaceChildren(card(tr("Space used", "已用空间"), tr(`${size(data.free)} free on this disk`,
        `磁盘剩余 ${size(data.free)}`), value(size(total))), el("h3", "", tr("Folders", "目录")));
      for (const w of data.items) {
        const owners = w.owners.map((o) => o.title || o.id);
        const files = `${w.files}${w.partial ? "+" : ""} ${tr(w.files === 1 ? "file" : "files", "个文件")}`;
        const row = card(owners.length ? owners.join(", ") : tr("Not used by a conversation", "未被会话使用"),
          `${short(w.path)} · ${files}`, value(size(w.bytes)));
        row.querySelector(".what span")?.classList.add("mono");
        const live = w.owners.filter((o) => !o.trash);
        if (live.length === 1) row.append(button(tr("Open", "打开"), () => openSession(live[0].id)));
        if (!w.owners.length) row.append(button(tr("Clean up…", "清理…"), async () => {
          const confirm = await askText(tr("Permanently remove workspace", "永久删除工作空间"), tr(`Type ${w.id} to `
            + "delete these files. This cannot be undone. Export anything important first.",
          `输入 ${w.id} 以删除这些文件。此操作无法撤销，请先导出重要内容。`));
          if (confirm) { await post("cleanup", { id: w.id, confirm }); await open("workspaces"); }
        }, "danger"));
        body.append(row);
      }
      if (!data.items.length) body.append(el("div", "card empty", tr("No workspaces yet.", "还没有工作空间。")));
      body.append(text(tr("A project folder is yours and is never cleaned up here. A workspace of a conversation in "
        + "the Trash stays until that conversation is deleted for good.", "项目目录属于你，这里不会清理。废纸篓中会话"
        + "的工作空间会保留，直到该会话被永久删除。")));
    },
    async usage(body) {
      const data = await request("usage");
      if (!active(body)) return;
      let period = "week";
      const PERIODS = [["week", tr("7 days", "7 天")], ["month", tr("This month", "本月")],
        ["year", tr("This year", "本年")]];
      const periods = seg(PERIODS, period, (v) => { period = v; draw(); });
      periods.setAttribute("role", "group");
      periods.setAttribute("aria-label", tr("Period", "时间范围"));
      const tokens = (n) => n >= 1e9 ? `${(n / 1e9).toFixed(1)}B` : n >= 1e6 ? `${(n / 1e6).toFixed(1)}M`
        : n >= 1e3 ? `${Math.round(n / 1e3)}K` : String(n);
      const since = (p, back = 0) => {
        const d = new Date();
        if (p === "year") d.setFullYear(d.getFullYear() - back, 0, 1);
        else if (p === "month") d.setMonth(d.getMonth() - back, 1);
        else d.setDate(d.getDate() - 7 * (back + 1));
        d.setHours(0, 0, 0, 0);
        return d.getTime() / 1000;
      };
      const result = el("div", "usage-result"), draw = () => {
        periods.querySelectorAll("button").forEach((b, i) => b.classList.toggle("on", PERIODS[i][0] === period));
        const from = since(period);
        const found = data.items.filter((s) => s.updated >= from);
        const cost = found.reduce((n, s) => n + (s.cost || 0), 0);
        // the same stretch of the period before, so "up 30%" compares like with like
        let change = null;
        {
          const start = since(period, 1), stop = period === "week" ? from : start + (Date.now() / 1000 - from);
          const earlier = data.items.filter((s) => s.updated >= start && s.updated < stop)
            .reduce((n, s) => n + (s.cost || 0), 0);
          if (earlier > 0) change = cost / earlier - 1;
        }

        const overview = el("div", "usage-overview"), head = el("div", "usage-head"), total = el("div", "usage-total");
        const whole = money(cost), cents = /^\$[\d,]+\.\d\d$/.test(whole) ? whole.slice(-3) : "";
        const figure = el("b", "", cents ? whole.slice(0, -3) : whole);
        if (cents) figure.append(el("small", "", cents));
        const caption = { month: tr("Spent this month", "本月花费"), week: tr("Spent in the last 7 days",
          "最近 7 天花费"), year: tr("Spent this year", "今年花费") }[period];
        total.append(el("span", "label", caption), figure);
        if (change !== null) {
          const was = { month: tr("the same days last month", "上月同期"), week: tr("the 7 days before",
            "前 7 天"), year: tr("the same days last year", "去年同期") }[period];
          const pct = `${Math.abs(Math.round(change * 100))}%`;
          total.append(el("span", "change", change >= 0
            ? tr(`↑ ${pct} on ${was}`, `较${was}上升 ${pct}`) : tr(`↓ ${pct} on ${was}`, `较${was}下降 ${pct}`)));
        }
        head.append(total, periods);
        overview.append(head);
        // nothing spent in the period: a sentence that says so, not an empty chart that looks broken
        overview.append(cost > 0 ? usageChart(found, period)
          : el("div", "usage-empty", tr("Nothing spent in this period.", "这段时间没有花费。")));
        const figures = el("div", "usage-figures");
        const stat = (label, n) => { const box = el("div", "usage-stat");
          box.append(el("span", "", label), el("b", "", n)); return box; };
        figures.append(stat(tr("Conversations", "会话"), found.length.toLocaleString()),
          stat(tr("Per conversation", "平均每个会话"), found.length ? money(cost / found.length) : "—"),
          stat(tr("Input tokens", "输入 tokens"), tokens(found.reduce((n, s) => n + (s.input || 0), 0))),
          stat(tr("Output tokens", "输出 tokens"), tokens(found.reduce((n, s) => n + (s.output || 0), 0))));
        overview.append(figures);
        result.replaceChildren(overview);

        const models = new Map();
        for (const s of found) {
          const m = models.get(s.model) || { cost: 0, priced: false, count: 0 };
          m.cost += s.cost || 0; m.count += 1; m.priced = m.priced || s.cost_known !== false;
          models.set(s.model, m);
        }
        if (!models.size) return;
        result.append(el("h3", "", tr("By model", "按模型")), modelRing(models, cost));
        if (found.some((s) => s.cost_known === false)) {
          result.append(text(tr("Some models have no known price, so the totals leave them out.",
            "部分模型没有已知价格，总计未包含它们。")));
        }
      };
      body.replaceChildren(result,
        text(data.note, "lede fine-print"),
        text(tr("A conversation counts in the period it was last used in, whole; this is not an invoice. Not every "
          + "service reports its quota, and none is made up here.", "会话按最后使用时间整体计入；这不是账单。并非所有服务"
          + "都会报告额度，这里不会编造。"), "lede fine-print"));
      draw();
    },
    async trash(body) {
      const data = await request("trash");
      if (!active(body)) return;
      body.replaceChildren();
      for (const s of data.items) {
        const forget = button(tr("Delete…", "删除…"), async () => {
          if (!await danger(tr("Delete for good?", "永久删除？"), tr(`“${s.title || s.id}” and its history cannot `
            + "be brought back. The files it changed stay as they are.", `“${s.title || s.id}”及其记录将无法恢复。`
            + "它改动过的文件保持不变。"), tr("Delete", "删除"))) return;
          await post("purge", { id: s.id, confirm: s.id }); await open("trash");
        }, "danger");
        forget.title = tr("Delete permanently", "永久删除");
        body.append(card(s.title || s.id, s.cwd ? short(s.cwd) : tr("No project", "无项目"),
          button(tr("Restore", "恢复"), async () => {
            const done = await post("restore", { id: s.id }); await loadOverview(); await openSession(done.id);
          }), forget));
      }
      if (!data.items.length) body.append(el("div", "card empty", tr("Trash is empty.", "废纸篓是空的。")));
      body.append(text(tr("Restoring brings back the history, attachments and snapshots. Deleting for good does not "
        + "touch the files a conversation changed.", "恢复会带回记录、附件与快照。永久删除不会改动会话改过的文件。")));
    },
    async compaction(body) {
      const data = await request("advanced");
      if (!active(body)) return;
      const sid = view.session;
      let defaults = data.values.compaction || {};
      let scope = sid ? "current" : "defaults";
      const draw = () => {
        const current = scope === "current";
        const saved = current ? view.state.compaction || {} : defaults;
        let enabled = Boolean(saved.enabled);
        const threshold = textBox(saved.threshold_tokens ?? "", "number", tr("Auto", "自动"));
        const reserve = textBox(saved.reserve_tokens ?? 16384, "number");
        const recent = textBox(saved.keep_recent_tokens ?? 20000, "number");
        threshold.min = "1";
        reserve.min = recent.min = "0";
        threshold.setAttribute("aria-label", tr("Start at (tokens)", "触发阈值（tokens）"));
        reserve.setAttribute("aria-label", tr("Headroom (tokens)", "预留空间（tokens）"));
        recent.setAttribute("aria-label", tr("Keep recent (tokens)", "保留最近（tokens）"));
        const overrides = field(tr("Per-model overrides (JSON)", "按模型覆盖（JSON）"),
          saved.model_overrides ? JSON.stringify(saved.model_overrides, null, 2) : "", "textarea");
        overrides.input.placeholder = '{ "model-name": { "threshold_tokens": 150000 } }';
        const tuning = el("div", "settings-block");
        tuning.append(el("h3", "", tr("When to summarize", "何时压缩")),
          card(tr("Start at", "触发阈值"), tr("Tokens in context. Empty: the window, less the headroom",
            "上下文中的 tokens。留空：窗口减去预留空间"), unit(threshold, "tokens")),
          card(tr("Headroom", "预留空间"), tr("Kept free for the model's reply", "为模型回复预留"),
            unit(reserve, "tokens")),
          card(tr("Keep recent", "保留最近"), tr("The newest messages, kept word for word", "最新消息原样保留"),
            unit(recent, "tokens")),
          disclosure(tr("Per-model overrides", "按模型覆盖"), overrides.wrap));
        tuning.hidden = !enabled;
        const target = select([["defaults", tr("New conversations", "新会话")],
          ...(sid ? [["current", tr("This conversation and new ones", "当前会话及新会话")]] : [])], scope,
        (v) => { scope = v; draw(); });
        target.setAttribute("aria-label", tr("Apply to", "应用于"));
        const save = button(tr("Save", "保存"), async () => {
          const next = { enabled, threshold_tokens: threshold.value.trim() ? Number(threshold.value) : null,
            reserve_tokens: Number(reserve.value), keep_recent_tokens: Number(recent.value) };
          if (overrides.input.value.trim()) next.model_overrides = JSON.parse(overrides.input.value);
          if (current) {
            const result = await api(`/api/sessions/${sid}/config`, { key: "compaction", value: next });
            if (view.session === sid) setState(result.state);
            toast(result.state.busy ? tr("Applies after the current turn", "将在当前轮次结束后生效")
              : tr("Context settings saved", "上下文设置已保存"));
          } else {
            await post("advanced", { values: { compaction: next } });
            defaults = next;
            toast(tr("Defaults saved for new conversations", "已保存新会话默认值"));
          }
        }, "ink");
        body.replaceChildren(
          card(tr("Summarize automatically", "自动压缩"), tr("Off: the model manages its own context. On: older "
            + "messages are summarized once the context fills up, and the original is archived.", "关闭：模型自主管理"
            + "上下文。开启：上下文将满时总结较早消息，并归档原文。"), toggle(enabled, (on) => {
            enabled = on; tuning.hidden = !on;
          }, tr("Summarize automatically", "自动压缩"))),
          ...(sid ? [card(tr("Apply to", "应用于"), "", target)] : []),
          tuning,
          actions("", save),
          text(tr("A summary loses detail and costs tokens of its own. A start above the window, less the headroom, "
            + "is capped there.", "摘要会丢失细节，并产生额外用量。超过“窗口减预留”的阈值会被截到该值。")));
      };
      draw();
    },
    // Models, as a newcomer meets it: what new conversations will use and whether it works, the connections as
    // rows that open in place (model from a list, effort from three steps, the key pasted where it is missing),
    // and adding one as two steps: pick a service, then sign in or paste its key. Everything else about a
    // connection (protocol, endpoint, gateway, limits) is under its Advanced settings, the full editor.
    async models(body, sid, options = {}) {
      if (modelsView.advanced === "active") {
        modelsView.advanced = (await request("connections")).active;
        if (!active(body)) return;
      }
      if (modelsView.advanced) {
        const back = button(tr("Back to Models", "返回模型"), () => {
          modelsView.advanced = null; panels.models(body, sid, options);
        }, "quiet-btn back-link");
        back.prepend(icon("back"));
        const inner = el("div", "workbench");
        inner.dataset.section = "models";
        body.replaceChildren(back, inner);
        await panels.connections(inner, sid, { ...options, connectionId: modelsView.advanced,
          selected: (id) => { modelsView.advanced = id; options.selected?.(id); } });
        return;
      }
      let data = await request("connections");
      if (!active(body)) return;
      body.classList.add("models-simple");
      const ordered = [...data.presets.filter((p) => p.id === "chatgpt"),
        ...data.presets.filter((p) => !["chatgpt", "custom", "ollama", "lmstudio"].includes(p.id)),
        ...["ollama", "lmstudio", "custom"].map((id) => data.presets.find((p) => p.id === id)).filter(Boolean)];
      // the service a connection is to; none for a gateway, which routes each model where its name says, whatever
      // the endpoint left beside it
      const serviceOf = (p) => p.config.gateway ? null : data.presets.find((x) => x.name === p.name)
        || data.presets.find((x) => x.id !== "custom" && (x.config.api_base || "") === (p.config.api_base || "")
          && x.config.provider === p.config.provider
          && (x.config.auth === "chatgpt") === (p.config.auth === "chatgpt"));
      const mark = (p) => {
        const initial = ((p.name || "?").trim() || "?").slice(0, 1).toUpperCase(), service = serviceOf(p);
        if (p.config.gateway) return brandTile([], initial);
        return service ? serviceTile(service.id, initial) : brandTile([p.config.model || p.default_model], initial);
      };
      // a model as people say it (Claude Opus 5.5), with the gateway's word for where it comes from (acme);
      // the exact ID stays in the tooltip and in what is saved
      const modelOf = (p) => p.config.model || p.default_model || "";
      const nameOf = (id) => id ? [modelLabel(id), modelSource(id)].filter(Boolean).join(" · ") : "";
      const signs = (p) => p.config.auth === "chatgpt" || (serviceOf(p)?.id === "chatgpt");
      const state = (p) => p.credential?.ready ? ["ok", tr("Ready", "可以使用")]
        : signs(p) ? ["warn", tr("Needs you to sign in", "需要登录")] : ["warn", tr("Needs an API key", "需要 API 密钥")];
      const save = async (p, change, key = null) => {
        await post("connection", { id: p.id, name: p.name, config: { ...p.config, ...change }, key });
        await loadOverview();
        if (!view.session) { view.models = null; drawModel(); }
        data = await request("connections");
        if (active(body)) draw();
      };
      const lists = new Map();                    // connection -> the models its service lists, once asked
      const draw = () => {
        const current = data.items.find((p) => p.id === data.active);
        if (modelsView.open === undefined) {
          const first = current?.credential?.ready ? null : (current || null);
          modelsView.open = first ? first.id : null;
          if (!data.items.some((p) => p.credential?.ready)) modelsView.adding = modelsView.adding || "pick";
        }
        const nodes = [];
        // what new conversations use, and whether it works yet
        const hero = el("div", "models-hero");
        if (current) {
          const [tone, said] = state(current);
          const words = el("div", "what");
          const id = modelOf(current), title = el("b", "raw", id ? modelLabel(id) : current.name);
          title.title = id;
          words.append(el("span", "eyebrow", tr("New conversations use", "新会话将使用")), title,
            el("span", `status ${tone}`, [current.name, modelSource(id), said].filter(Boolean).join(" · ")));
          // the model's brand in the large tile: what new conversations use is a model, not a route
          const tile = brandTile([id], ((current.name || "?").trim() || "?").slice(0, 1).toUpperCase());
          tile.classList.add("large");
          hero.append(tile, words);
        } else {
          hero.append(el("div", "what", tr("No model is set up yet. Pick a service below to start.",
            "还没有可用的模型。在下面选择一个服务开始。")));
        }
        nodes.push(hero);
        if (modelsView.adding) nodes.push(...adding());
        else {
          const add = button(tr("Add connection", "添加连接"), () => { modelsView.adding = "pick"; draw(); }, "quiet-btn");
          add.prepend(icon("plus"));
          nodes.push(heading(tr("Your connections", "你的连接"), add));
          for (const p of data.items) nodes.push(...row(p, p.id === data.active));
        }
        body.replaceChildren(...nodes);
      };
      const row = (p, isDefault) => {
        const open = modelsView.open === p.id;
        const line = el("div", "card svc model-conn");
        line.dataset.connection = p.id;
        line.tabIndex = 0;
        line.setAttribute("role", "button");
        line.setAttribute("aria-expanded", String(open));
        const [tone, said] = state(p), what = el("div", "what"), sub = el("span", "svc-line");
        what.append(el("b", "raw", p.name));
        const shown = el("span", "svc-detail", nameOf(modelOf(p)));
        shown.title = modelOf(p);
        sub.append(shown, el("span", `state ${tone}`, said));
        what.append(sub);
        line.append(mark(p), what);
        if (isDefault) {
          const badge = el("span", "svc-default");
          badge.append(icon("check"), el("span", "", tr("Default", "默认")));
          badge.title = tr("New conversations use this connection", "新会话使用这个连接");
          line.append(badge);
        } else {
          const use = button(tr("Make default", "设为默认"), async () => {
            await post("connection", { id: p.id, operation: "activate" });
            await loadOverview();
            data = await request("connections");
            if (active(body)) draw();
            toast(tr(`New conversations will use ${p.name}`, `新会话将使用 ${p.name}`));
          });
          use.classList.add("reveal");
          line.append(use);
        }
        const chevron = icon("down");
        chevron.classList.add("chevron");
        line.append(chevron);
        const toggleOpen = (event) => {
          if (event.target.closest("button")) return;
          modelsView.open = open ? null : p.id; modelsView.replacing = false; draw();
        };
        line.addEventListener("click", toggleOpen);
        line.addEventListener("keydown", (event) => {
          if (event.target === line && (event.key === "Enter" || event.key === " ")) {
            event.preventDefault(); toggleOpen(event);
          }
        });
        if (!open) return [line];
        line.classList.add("open");
        return [line, ...details(p, isDefault)];
      };
      const details = (p, isDefault) => {
        const rows = [];
        const sub = (title, detail, ...controls) => { const c = card(title, detail, ...controls);
          c.classList.add("conn-sub"); return c; };
        // the key first when it is missing: nothing else works without it
        const keyRow = () => {
          if (p.config.auth === "none") return sub(tr("Key", "密钥"), tr("Not needed for this service.", "这个服务不需要密钥。"));
          if (signs(p)) {
            if (p.credential?.ready) return sub(tr("ChatGPT", "ChatGPT"), tr("Signed in with your ChatGPT plan.",
              "已用你的 ChatGPT 订阅登录。"));
            return sub(tr("ChatGPT", "ChatGPT"), tr("Sign in with your ChatGPT plan to use it.",
              "用你的 ChatGPT 订阅登录后即可使用。"), button(tr("Sign in with ChatGPT", "使用 ChatGPT 登录"),
              () => signIn(() => request("connections").then((d) => { data = d; if (active(body)) draw(); })), "ink"));
          }
          const box = textBox("", "password", tr("Paste your API key", "粘贴 API 密钥"));
          box.autocomplete = "new-password";
          box.setAttribute("aria-label", "API key");
          const keep = button(tr("Save key", "保存密钥"), async () => {
            if (!box.value.trim()) { box.focus(); return; }
            await save(p, {}, box.value.trim());
            toast(tr("Key saved", "密钥已保存"));
          }, "ink");
          const where = { environment: tr("From your environment.", "来自环境变量。"),
            saved: tr("Saved on this computer.", "已保存在本机。") }[p.credential?.source];
          if (where && !modelsView.replacing) {
            const change = button(tr("Replace", "更换"), () => { modelsView.replacing = true; draw(); });
            return sub(tr("API key", "API 密钥"), where, change);
          }
          const r = sub(tr("API key", "API 密钥"), where || tr("Paste the key from your account with this service.",
            "粘贴你在这个服务上的账户密钥。"), box, keep);
          r.classList.add("key-entry");
          box.addEventListener("keydown", (event) => { if (event.key === "Enter") keep.click(); });
          if (!where) setTimeout(() => box.isConnected && box.focus());
          return r;
        };
        rows.push(keyRow());
        // the model, from what the service lists; any other ID can still be typed
        const currentModel = p.config.model || "";
        const listed = lists.get(p.id);
        const picker = select([], "");
        picker.setAttribute("aria-label", tr("Model", "模型"));
        const fillPicker = () => {
          const names = [...new Set([currentModel, ...(listed || [])].filter(Boolean))];
          picker.replaceChildren();
          const option = (value, label) => { const o = el("option", "", label); o.value = value; o.title = value;
            picker.append(o); };
          const fallback = p.default_model ? nameOf(p.default_model) : "";
          option("", fallback ? tr(`Service default (${fallback})`, `服务默认（${fallback}）`)
            : tr("Service default", "服务默认"));
          names.forEach((n) => option(n, nameOf(n)));
          option("\u0000other", tr("Other model…", "其他模型…"));
          picker.value = currentModel;
        };
        fillPicker();
        const custom = textBox(currentModel, "text", tr("Model ID", "模型 ID"));
        custom.setAttribute("aria-label", tr("Model ID", "模型 ID"));
        custom.hidden = true;
        const choose = async (model) => {
          await save(p, { model });
          if (model && modelsView.pendingDefault === p.id) {
            modelsView.pendingDefault = null;
            await post("connection", { id: p.id, operation: "activate" });
            await loadOverview();
            if (!view.session) { view.models = null; drawModel(); }
            data = await request("connections");
            if (active(body)) draw();
            toast(tr(`New conversations will use ${modelLabel(model)}; another can be chosen here`,
              `新会话将使用 ${modelLabel(model)}，可在这里更换`));
          } else toast(tr("Model saved", "模型已保存"));
        };
        picker.addEventListener("change", guard(async () => {
          if (picker.value === "\u0000other") { custom.hidden = false; custom.focus(); return; }
          await choose(picker.value || null);
        }));
        custom.addEventListener("change", guard(async () => {
          if (custom.value.trim() === currentModel) return;
          await choose(custom.value.trim() || null);
        }));
        const modelDetail = modelsView.pendingDefault === p.id && !listed
          ? tr("Choose a model to start using this connection.", "选择一个模型后即可开始使用这个连接。")
          : !p.credential?.ready ? tr("The list appears once the key works.", "密钥可用后会列出可选模型。")
          : listed === undefined ? tr("Loading the models this service offers…", "正在读取这个服务提供的模型…")
            : listed === null ? tr("This service did not list its models; choose Other model to type one.",
              "这个服务没有返回模型列表，可选“其他模型…”手动填写。") : tr("Pick one, or choose Other model to type one.",
              "选择一个，或选“其他模型…”手动填写。");
        rows.push(sub(tr("Model", "模型"), modelDetail, picker, custom));
        if (p.credential?.ready && listed === undefined) {
          lists.set(p.id, undefined);
          post("connection-models", { id: p.id }).then((got) => got.models, () => null).then(guard(async (models) => {
            lists.set(p.id, models && models.length ? models : null);
            // waiting to be the default with no model yet: the first it lists, which the person can change here
            if (models?.length && modelsView.pendingDefault === p.id && !p.config.model) await choose(models[0]);
            else if (active(body) && modelsView.open === p.id) draw();
          }));
        }
        // effort in three steps, with the model's own default first
        const efforts = [["", tr("Default", "默认")], ["low", tr("Low", "低")], ["medium", tr("Medium", "中")],
          ["high", tr("High", "高")]];
        const effortNow = p.config.reasoning_effort || "";
        if (effortNow && !efforts.some(([v]) => v === effortNow)) efforts.push([effortNow, effortNow]);
        rows.push(sub(tr("Thinking", "思考强度"), tr("How hard the model thinks before it answers.",
          "模型回答前思考的深度。"), seg(efforts, effortNow, guard(async (v) => {
          await save(p, { reasoning_effort: v || null });
          toast(tr("Saved", "已保存"));
        }))));
        const more = el("div", "card conn-sub conn-links");
        const advanced = button(tr("Advanced settings", "高级设置"), () => {
          modelsView.advanced = p.id; panels.models(body, sid, options);
        }, "quiet-btn");
        more.append(advanced);
        if (!isDefault) {
          more.append(button(tr("Delete connection", "删除连接"), async () => {
            if (!await danger(tr("Delete connection?", "删除连接？"), tr(
              "Only this saved connection is removed. Existing conversations and saved keys are kept.",
              "仅删除此连接配置；已有会话和已保存的密钥会保留。"), tr("Delete connection", "删除连接"))) return;
            await post("connection", { operation: "delete", id: p.id, confirm: true });
            data = await request("connections");
            if (active(body)) draw();
          }, "quiet-btn danger"));
        }
        rows.push(more);
        return rows;
      };
      // adding a connection: the service first, then how to reach it
      const adding = () => {
        const nodes = [];
        const cancel = data.items.length ? button(tr("Cancel", "取消"), () => { modelsView.adding = null; draw(); },
          "quiet-btn") : null;
        if (modelsView.adding === "pick") {
          nodes.push(heading(tr("Add a connection", "添加连接"), ...(cancel ? [cancel] : [])),
            text(tr("Choose the service you have an account with.", "选择你有账户的服务。")));
          const grid = el("div", "service-grid");
          for (const preset of ordered) {
            const tile = el("button", "service-tile");
            tile.type = "button";
            tile.dataset.service = preset.id;
            const hint = preset.id === "chatgpt" ? tr("Your ChatGPT plan, no key", "用 ChatGPT 订阅，无需密钥")
              : ["ollama", "lmstudio"].includes(preset.id) ? tr("Runs on this computer", "在本机运行")
                : preset.id === "custom" ? tr("Any compatible endpoint", "任意兼容接口") : tr("API key", "API 密钥");
            const words = el("span", "words");
            words.append(el("b", "", preset.id === "chatgpt" ? "ChatGPT" : preset.name.replace(/ \(local\)$/, "")),
              el("span", "", hint));
            tile.append(preset.id === "custom" ? brandTile([], preset.name.slice(0, 1))
              : serviceTile(preset.id, preset.name.slice(0, 1)), words);
            tile.addEventListener("click", () => { modelsView.adding = preset.id; draw(); });
            grid.append(tile);
          }
          nodes.push(grid);
          return nodes;
        }
        const preset = data.presets.find((p) => p.id === modelsView.adding);
        const back = button(tr("Other services", "选择其他服务"), () => { modelsView.adding = "pick"; draw(); },
          "quiet-btn back-link");
        back.prepend(icon("back"));
        const name = preset.id === "chatgpt" ? "ChatGPT" : preset.id === "custom" ? "" : preset.name;
        nodes.push(back, heading(tr(`Connect ${name || "a compatible service"}`,
          `连接 ${name || "兼容服务"}`), ...(cancel ? [cancel] : [])));
        const rows = [];
        const config = { ...preset.config };
        const fieldsOf = {};
        const named = textBox(name, "text", tr("e.g. Work gateway", "例如：工作网关"));
        named.setAttribute("aria-label", tr("Name", "名称"));
        if (preset.id === "custom") {
          rows.push(card(tr("Name", "名称"), tr("How it is listed here.", "在列表中显示的名称。"), named));
          fieldsOf.api_base = textBox("", "url", "https://…/v1");
          fieldsOf.api_base.setAttribute("aria-label", tr("Address", "地址"));
          rows.push(card(tr("Address", "地址"), tr("The service's API address, usually ending in /v1.",
            "服务的 API 地址，通常以 /v1 结尾。"), fieldsOf.api_base));
          const speaks = seg([["openai-chat", tr("OpenAI compatible", "OpenAI 兼容")], ["anthropic", "Anthropic"]],
            config.provider, (v) => {
              config.provider = v;
              speaks.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.value === v));
            });
          speaks.querySelectorAll("button").forEach((b, i) => { b.dataset.value = ["openai-chat", "anthropic"][i]; });
          rows.push(card(tr("Speaks", "接口类型"), "", speaks));
        } else if (config.auth === "none") {
          fieldsOf.api_base = textBox(config.api_base || "", "url", "http://localhost…");
          fieldsOf.api_base.setAttribute("aria-label", tr("Address", "地址"));
          rows.push(card(tr("Address", "地址"), tr("Where it runs on this computer.", "它在本机运行的地址。"),
            fieldsOf.api_base));
        }
        const key = textBox("", "password", tr("Paste your API key", "粘贴 API 密钥"));
        key.autocomplete = "new-password";
        key.setAttribute("aria-label", "API key");
        if (config.auth === "api_key") {
          const known = data.items.find((p) => p.config.api_key_env && p.config.api_key_env === config.api_key_env
            && p.credential?.ready);
          rows.push(card(tr("API key", "API 密钥"), known ? tr("Already on this computer; leave empty to use it.",
            "本机已有这个服务的密钥，留空即可使用。") : tr(`From your ${name || "service"} account.`,
            `在你的 ${name || "服务"} 账户中获取。`), key));
        }
        let asDefault = true;
        rows.push(card(tr("Use for new conversations", "用于新会话"), "", toggle(true, (on) => { asDefault = on; },
          tr("Use for new conversations", "用于新会话"))));
        nodes.push(...rows);
        const unique = (n) => {
          const taken = new Set(data.items.map((p) => p.name));
          if (!taken.has(n)) return n;
          for (let i = 2; ; i++) if (!taken.has(`${n} ${i}`)) return `${n} ${i}`;
        };
        const create = async () => {
          for (const [k, node] of Object.entries(fieldsOf)) config[k] = node.value.trim() || config[k] || null;
          if (preset.id === "custom" && !config.api_base) throw new Error(tr("Enter the service's address.",
            "请填写服务地址。"));
          if (preset.id === "custom") config.auth = key.value.trim() ? "api_key" : "none";
          // a connection to this service that never worked (a new install's own) is finished, not doubled
          const unfinished = preset.id !== "custom" && data.items.find((p) => serviceOf(p)?.id === preset.id
            && !p.credential?.ready);
          // a local server or a custom endpoint has no model anyone could name in advance: it is saved first, and
          // made the default once a model is chosen from what it lists
          const later = asDefault && !config.model && ["ollama", "lmstudio", "custom"].includes(preset.id);
          const result = await post("connection", unfinished
            ? { id: unfinished.id, name: unfinished.name, config: { ...unfinished.config, ...config },
              key: key.value.trim() || null, default: asDefault && !later }
            : { name: unique(named.value.trim() || name || "Custom"), config, key: key.value.trim() || null,
              default: asDefault && !later });
          if (later) modelsView.pendingDefault = result?.id;
          await loadOverview();
          if (!view.session) { view.models = null; drawModel(); }
          data = await request("connections");
          modelsView.adding = null;
          modelsView.open = result?.id || null;
          if (active(body)) draw();
          toast(tr("Connection added", "连接已添加"));
        };
        if (preset.id === "chatgpt") {
          const ready = data.items.some((p) => signs(p) && p.credential?.ready);
          nodes.push(actions(tr("Opens ChatGPT in your browser to sign in.", "将在浏览器中打开 ChatGPT 登录。"),
            button(ready ? tr("Add", "添加") : tr("Sign in with ChatGPT", "使用 ChatGPT 登录"),
              () => ready ? create() : signIn(create), "ink")));
        } else nodes.push(actions("", button(tr("Add connection", "添加连接"), create, "ink")));
        return nodes;
      };
      // ChatGPT's sign-in happens in the browser; this waits for it, then goes on
      const signIn = async (then) => {
        const { signin } = await api("/api/login", { service: "chatgpt" });
        if (signin.error || !signin.url) throw new Error(signin.error || tr("The sign-in could not start.",
          "无法开始登录。"));
        window.open(signin.url, "_blank", "noopener");
        toast(tr("Finish signing in in your browser", "请在浏览器中完成登录"));
        for (let i = 0; i < 400 && active(body); i++) {
          await new Promise((r) => setTimeout(r, 1500));
          const next = await api(withCwd("/api/settings")).catch(() => null);
          if (next?.signin?.error) throw new Error(next.signin.error);
          if (next?.signin?.done) { await then(); return; }
        }
      };
      draw();
    },
    // how commands and requests behave, whatever the model: folded at the foot of General
    async limits(body) {
      const data = await request("advanced");
      if (!active(body)) return;
      const values = data.values, nodes = {};
      const defaults = { request_max_retries: 4, stream_max_retries: 5, stream_idle_timeout_ms: 300000 };
      const number = (key, title, detail, word = "") => {
        const node = textBox(values[key] ?? defaults[key] ?? "", "number", "");
        node.setAttribute("aria-label", title);
        nodes[key] = node;
        return card(title, detail, word ? unit(node, word) : node);
      };
      let network = values.unbounded_connection_retries ?? true;
      const policy = field(tr("Shell environment policy", "Shell 环境策略"), values.shell_environment_policy
        ? JSON.stringify(values.shell_environment_policy, null, 2) : "", "textarea");
      policy.input.setAttribute("aria-label", tr("Shell environment policy", "Shell 环境策略"));
      policy.wrap.querySelector("span").append(el("small", "", tr("Which variables commands see (JSON)",
        "命令可以读取哪些环境变量（JSON）")));
      const save = button(tr("Save", "保存"), async () => {
        const next = { unbounded_connection_retries: network };
        for (const [key, node] of Object.entries(nodes)) next[key] = node.value.trim() ? Number(node.value) : null;
        const typed = policy.input.value.trim();
        try { next.shell_environment_policy = typed ? JSON.parse(typed) : null; }
        catch { throw new Error(tr("The shell environment policy must be JSON.", "Shell 环境策略必须是 JSON。")); }
        await post("advanced", { values: next });
        toast(tr("Saved for new conversations", "已保存，新会话生效"));
      }, "ink");
      body.replaceChildren(disclosure(tr("Commands and network", "命令与网络"),
        number("bash_timeout_s", tr("Command timeout", "命令超时"), tr("How long one shell command may run",
          "单条 shell 命令的最长运行时间"), "s"),
        number("request_max_retries", tr("Request retries", "请求重试"), tr("When a request fails", "请求失败时")),
        number("stream_max_retries", tr("Reconnects", "重连次数"), tr("When a reply's stream breaks", "回复流中断时")),
        number("stream_idle_timeout_ms", tr("Silence before reconnecting", "重连前的静默时长"), "", "ms"),
        number("retry_budget_s", tr("Retry wait budget", "累计重试等待上限"), tr("Optional; excludes request time",
          "可选；不含请求本身的耗时"), "s"),
        card(tr("Wait for the network", "等待网络恢复"), tr("Keep retrying while the connection is down",
          "断网时持续重试"), toggle(network, (on) => { network = on; }, tr("Wait for the network", "等待网络恢复"))),
        policy.wrap,
        actions(tr("New conversations use these.", "新会话使用这些设置。"), save)));
    },
    async connections(body, sid, options = {}) {
      let data = await request("connections");
      if (!active(body)) return;
      let selected = data.items.find((p) => p.id === options.connectionId)
        || data.items.find((p) => p.id === data.active);
      let dirty = false;
      const discard = async () => !dirty || await confirmDialog(tr("Discard unsaved changes?", "放弃未保存的修改？"),
        tr("The saved connection will not change.", "不会修改已保存的连接。"), tr("Discard changes", "放弃修改"));
      const reload = async (id) => {
        options.selected?.(id);
        if (options.saved) await options.saved();
        else {
          data = await request("connections");
          if (active(body)) await redraw(data.items.find((p) => p.id === id)
            || data.items.find((p) => p.id === data.active));
        }
      };
      // what a row says under its name: the model, then whether it can be used yet
      const status = (p) => {
        const source = p.credential?.source, signs = p.config.auth === "chatgpt";
        const said = { environment: tr("Key from environment", "密钥来自环境变量"), saved: tr("Key saved", "密钥已保存"),
          "sign-in": tr("Signed in", "已登录"), none: tr("No key needed", "无需密钥") }[source];
        return [p.config.model || p.default_model || tr("Service default", "服务默认"),
          said || (signs ? tr("Sign in below", "请在下方登录") : tr("Needs a key", "需要密钥")), !said];
      };
      // a connection's mark: its service's brand, or for a gateway or a custom endpoint the brand of its model
      const brands = (p) => {
        const preset = data.presets.find((x) => x.id === p.preset || x.name === p.name);
        return [preset && serviceBrand(preset.id), p.config?.model || p.default_model];
      };
      const redraw = async (profile) => {
        selected = profile; dirty = false;
        options.selected?.(profile.id);
        body.classList.add("connections-panel");
        // Every saved connection in sight, one row each: which is the default and which still needs a key is read
        // at a glance, and the one being edited is the one lit.
        const list = el("div", "connection-list");
        list.setAttribute("role", "list");
        list.setAttribute("aria-label", "Saved connections");
        const pick = async (p) => {
          if (p.id === selected.id) return;
          if (await discard()) await redraw(p);
        };
        const rowOf = (p) => {
          const row = el("div", "card svc connection-row");
          row.setAttribute("role", "listitem");
          row.dataset.connection = p.id || "";
          const isDefault = p.id && p.id === data.active, editing = p === profile || (p.id && p.id === profile.id);
          if (isDefault) row.classList.add("svc-current");
          if (editing) { row.classList.add("selected"); row.setAttribute("aria-current", "true"); }
          const tile = brandTile(brands(p), ((p.name || "+").trim() || "+").slice(0, 1).toUpperCase());
          const what = el("div", "what");
          // a name the person gave is theirs: "Gateway" stays Gateway in Chinese too
          what.append(el("b", p.name ? "raw" : "", p.name || tr("New connection", "新连接")));
          if (p.id) {
            const [model, state, missing] = status(p);
            const line = el("span", "svc-line");
            line.append(el("span", "svc-detail mono", model), el("span", missing ? "state warn" : "state", state));
            what.append(line);
          } else what.append(el("span", "", tr("Not saved yet", "尚未保存")));
          row.append(tile, what);
          if (isDefault) {
            const badge = el("span", "svc-default");
            badge.append(icon("check"), el("span", "", tr("Default", "默认")));
            badge.title = tr("New conversations use this connection", "新会话使用这个连接");
            row.append(badge);
          } else if (p.id) {
            const makeDefault = button(tr("Make default", "设为默认"), async () => {
              if (dirty) throw new Error(tr("Save or cancel your changes first.", "请先保存或取消修改。"));
              await post("connection", { id: p.id, operation: "activate" });
              await loadOverview();
              await reload(p.id);
              toast(tr(`New conversations will use ${p.name}`, `新会话将使用 ${p.name}`));
            });
            makeDefault.classList.add("reveal");
            row.append(makeDefault);
          }
          if (p.id && !editing) {
            row.tabIndex = 0;
            row.title = tr("Edit this connection", "编辑这个连接");
            row.addEventListener("click", guard(async (event) => {
              if (!event.target.closest("button")) await pick(p);
            }));
            row.addEventListener("keydown", guard(async (event) => {
              if (event.target === row && (event.key === "Enter" || event.key === " ")) {
                event.preventDefault(); await pick(p);
              }
            }));
          }
          return row;
        };
        for (const p of data.items) list.append(rowOf(p));
        if (!profile.id) list.append(rowOf(profile));
        const add = button(tr("Add connection", "添加连接"), async () => {
          if (!await discard()) return;
          const preset = data.presets[0];
          await redraw({ name: "", config: { ...preset.config }, preset: preset.id });
        }, "quiet-btn");
        add.prepend(icon("plus"));
        add.disabled = !profile.id;
        const editor = el("div", "connection-editor");
        const title = profile.id ? tr(`Edit ${profile.name}`, `编辑 ${profile.name}`)
          : tr("New connection", "新连接");
        body.replaceChildren(heading(tr("Connections", "连接"), add), list, heading(title), editor);
        const footer = [];
        if (profile.id && profile.id !== data.active) footer.push(button(tr("Delete connection", "删除连接"),
          async () => {
            if (!await danger(tr("Delete connection?", "删除连接？"), tr(
              "Only this saved connection is removed. Existing conversations and saved keys are kept.",
              "仅删除此连接配置；已有会话和已保存的密钥会保留。"), tr("Delete connection", "删除连接"))) return;
            await post("connection", { operation: "delete", id: profile.id, confirm: true });
            await reload(data.active);
          }, "danger quiet-btn delete"));
        footer.push(button(profile.id ? tr("Cancel changes", "取消修改") : tr("Cancel", "取消"), async () => {
          if (await discard()) await redraw(data.items.find((p) => p.id === (profile.id || data.active)));
        }));
        await panels.modelConfiguration(editor, true, { ...options, connection: profile, footer,
          presets: profile.id ? null : data.presets, pickPreset: async (id) => {
            const preset = data.presets.find((p) => p.id === id);
            if (!await discard()) return false;
            await redraw({ name: preset.id === "custom" ? "" : preset.name, config: { ...preset.config },
              preset: preset.id });
            return true;
          },
          isDefault: profile.id === data.active, saved: async (result) => {
            dirty = false;
            await reload(result?.id || profile.id);
          } });
        if (!active(editor)) return;
        editor.addEventListener("input", () => { dirty = true; });
        editor.addEventListener("change", () => { dirty = true; });
        editor.addEventListener("click", (event) => {
          if (event.target.closest('[role="switch"]')) dirty = true;
        });
      };
      await redraw(selected);
    },
    async modelConfiguration(body, modelOnly, options = {}) {
      const data = await request("advanced");
      if (!active(body)) return;
      const profile = options.connection;
      const values = profile ? profile.config : data.values;
      const profileName = textBox(profile?.name || "", "text", tr("e.g. Work gateway", "例如：工作网关"));
      profileName.setAttribute("aria-label", "Connection name");
      let makeDefault = false, removeKey = false;
      const protocols = { "openai-responses": "OpenAI Responses", "openai-chat": "OpenAI Chat Completions",
        anthropic: "Anthropic Messages" };
      const provider = select(data.providers.map((p) => [p, protocols[p] || p]), values.provider || "openai-responses");
      provider.setAttribute("aria-label", "Protocol");
      const authentication = select([["auto", tr("Automatic", "自动")], ["api_key", tr("API key", "API 密钥")],
        ["chatgpt", tr("ChatGPT sign-in", "ChatGPT 登录")], ["none", tr("No authentication", "无需认证")]],
      values.auth || "auto");
      authentication.setAttribute("aria-label", "Authentication");
      const fields = {};
      const numbers = new Set(["bash_timeout_s", "retry_budget_s", "request_max_retries", "stream_max_retries",
        "stream_idle_timeout_ms", "context_window", "max_output_tokens"]);
      const defaults = { request_max_retries: 4, stream_max_retries: 5, stream_idle_timeout_ms: 300000 };
      let network = values.unbounded_connection_retries ?? true;
      const entry = (key, title, detail, placeholder = "", word = "") => {
        const node = textBox(values[key] ?? defaults[key] ?? "", numbers.has(key) ? "number" : "text", placeholder);
        node.setAttribute("aria-label", title);
        fields[key] = node;
        return card(title, detail, word ? unit(node, word) : node);
      };
      const ready = profile?.credential?.ready;
      const key = textBox("", "password", profile && !ready ? tr("Paste your API key", "粘贴 API 密钥")
        : tr("Leave empty to keep the saved key", "留空保留已保存的密钥"));
      key.autocomplete = "new-password";
      key.setAttribute("aria-label", profile ? "API key" : "Endpoint key");
      const jsonField = (name, title, detail) => {
        const f = field(title, values[name] ? JSON.stringify(values[name], null, 2) : "", "textarea");
        f.input.setAttribute("aria-label", title);
        f.wrap.querySelector("span").append(el("small", "", detail));
        fields[name] = f.input;
        return f.wrap;
      };
      const signInHint = text(tr("Use Continue with ChatGPT in Accounts and keys below to sign in. "
        + "Signing in and choosing a default connection are separate steps.",
      "请使用下方“账号和密钥”中的“使用 ChatGPT 继续”完成登录；登录与选择默认连接是两个独立操作。"));
      const showSignIn = () => { signInHint.hidden = authentication.value !== "chatgpt"; };
      authentication.addEventListener("change", showSignIn);
      showSignIn();
      const model = entry("model", profile ? tr("Model", "模型") : tr("Default model", "默认模型"),
        profile ? tr("Any model ID the service offers; empty uses its default.",
          "服务支持的任意模型 ID；留空使用服务默认值。")
          : tr("Exact model ID. Custom IDs are welcome; empty uses the service default.",
            "填写完整模型 ID，也支持自定义模型；留空使用服务默认值。"), data.defaults?.models?.[provider.value] || "");
      model.classList.add("model-row");
      fields.model.setAttribute("aria-label", tr("Default model", "默认模型"));
      provider.addEventListener("change", () => {
        fields.model.placeholder = data.defaults?.models?.[provider.value] || "";
      });
      const effort = entry("reasoning_effort", tr("Reasoning effort", "推理强度"),
        tr("A level your model supports, such as low, medium or high.",
          "填写模型支持的级别，例如 low、medium 或 high。"), data.defaults?.reasoning_effort || "high");
      const connection = [
        card(tr("Protocol", "协议"), tr("How Freehand talks to the service", "Freehand 与服务通信的方式"), provider),
        entry("api_base", tr("Endpoint", "接口地址"), tr("Empty: the service's own. OpenAI APIs usually include /v1.",
          "留空使用服务默认地址。OpenAI 兼容接口通常需要包含 /v1。"), "https://…"),
        card(tr("Authentication", "认证方式"), tr("Automatic prefers ChatGPT on OpenAI's own endpoint. "
          + "Use API key for compatible services, or no authentication for a local server.",
        "自动模式在 OpenAI 官方接口优先使用 ChatGPT 登录；兼容服务选择 API 密钥，本地服务可选择无需认证。"), authentication),
        entry("api_key_env", tr("Key variable", "密钥变量"), tr("Environment first, then saved credentials. "
          + "Use a separate variable for a custom service to avoid reusing another service's key.",
        "优先读取环境变量，其次读取已保存的凭据。自定义服务请使用独立变量名，避免误用其他服务的密钥。"),
        "CUSTOM_API_KEY"),
      ];
      const keyState = { environment: tr("From the environment variable", "来自环境变量"),
        saved: tr("Saved on this computer. Paste a new one to replace it.", "已保存在本机。粘贴新密钥即可替换。") };
      const keyCard = profile
        ? card(tr("API key", "API 密钥"), keyState[profile.credential?.source]
          || tr("Needed before this connection can be used.", "设置后才能使用这个连接。"), key)
        : card(tr("Endpoint key", "接口密钥"), tr("Optional replacement. Stored in auth.json, not config.json. "
          + "A key from the environment takes priority.",
        "可选，用于保存或替换密钥。仅保存在 auth.json，不写入 config.json；环境变量中的密钥优先。"), key);
      if (profile && !ready && profile.id) keyCard.classList.add("needs");
      if (!profile) connection.push(keyCard);
      if (profile?.credential?.saved) connection.push(card(tr("Remove saved key", "移除已保存的密钥"), tr(
        "Applied when saving. Shared key variables affect other connections too; environment variables stay unchanged.",
        "保存时生效。不会删除环境变量；使用同一密钥变量的其他连接也会受影响。"),
      toggle(false, (on) => { removeKey = on; }, tr("Remove saved key", "移除已保存的密钥"))));
      const budgets = [
        entry("context_window", tr("Context window", "上下文窗口"), tr(
          "Optional token limit for context accounting. Empty uses the model catalog.",
          "可选，用于计算上下文容量；留空使用模型目录数据。"), "", "tokens"),
        entry("max_output_tokens", tr("Output token limit", "输出 Token 上限"), tr(
          "Optional request limit; ChatGPT sign-in ignores this setting. Empty uses the runtime default.",
          "可选的请求输出上限；ChatGPT 登录模式不使用此项。留空使用运行时默认值。"), "", "tokens"),
      ];
      const requestFields = [
        jsonField("gateway", tr("Gateway (JSON)", "网关（JSON）"), tr(
          "Uses api_base, api_key_env, accounts and optional anthropic_api_base. Overrides the endpoint; "
            + "routes by model name.",
          "包含 api_base、api_key_env、accounts，可另设 anthropic_api_base。覆盖上面的地址，并按模型名称路由。")),
        jsonField("request_extra", tr("Extra request parameters (JSON)", "额外请求参数（JSON）"), tr(
          "Chat Completions only. For example: {\"temperature\": 0.7}. Not applied to Responses or Anthropic.",
          "仅用于 Chat Completions，例如 {\"temperature\": 0.7}；不作用于 Responses 或 Anthropic。")),
      ];
      const modelOptions = el("div", "model-overrides");
      modelOptions.append(el("h4", "", tr("Per-model overrides", "单模型覆盖")), text(tr(
        "Settings for one model ID of this connection. Empty fields use the connection's own.",
        "按完整模型 ID 单独设置；留空沿用连接的设置。")));
      const modelRows = [];
      const addModel = (id = "", values = {}) => {
        const box = el("div", "connection-model-row");
        const idField = field(tr("Model ID", "模型 ID"), id);
        idField.input.setAttribute("aria-label", "Override model ID");
        const inputs = {};
        for (const [key, title] of [["reasoning_effort", tr("Reasoning effort", "推理强度")],
          ["context_window", tr("Context window", "上下文窗口")],
          ["max_output_tokens", tr("Output token limit", "输出 Token 上限")]]) {
          const f = field(title, values[key] ?? "", key === "reasoning_effort" ? "text" : "number");
          f.input.setAttribute("aria-label", `Override ${key}`);
          inputs[key] = f.input;
          box.append(f.wrap);
        }
        // Request bodies remain opt-in raw JSON; they are never implied to work for every protocol.
        const extra = field(tr("Extra parameters (Chat only, JSON)", "额外参数（仅 Chat，JSON）"),
          values.request_extra ? JSON.stringify(values.request_extra, null, 2) : "", "textarea");
        extra.input.setAttribute("aria-label", "Override request_extra");
        inputs.request_extra = extra.input;
        box.prepend(idField.wrap);
        box.append(extra.wrap, button(tr("Remove model override", "移除模型覆盖"), () => {
          box.remove();
          box.dispatchEvent(new Event("input", { bubbles: true }));
          modelOptions.dispatchEvent(new Event("input", { bubbles: true }));
        }));
        modelRows.push({ box, id: idField.input, inputs });
        modelOptions.insertBefore(box, addOverride);
      };
      const addOverride = el("div", "override-add");
      addOverride.append(button(tr("Add model override", "添加模型覆盖"), () => {
        addModel(); modelOptions.dispatchEvent(new Event("input", { bubbles: true }));
      }));
      modelOptions.append(addOverride);
      for (const [id, config] of Object.entries(values.model_options || {})) addModel(id, config);
      const connectionState = () => JSON.stringify([provider.value, authentication.value, fields.api_base.value,
        fields.api_key_env.value, fields.gateway.value, key.value]);
      let savedConnection = connectionState(), saving = false;
      const choices = select([["", tr("Choose a model…", "选择模型…")]], "", (picked) => {
        if (picked) fields.model.value = picked;
      });
      choices.setAttribute("aria-label", "Available models");
      const available = card(tr("Available models", "可用模型"),
        tr("From this saved connection. You can also type a custom ID below.", "来自当前编辑的已保存连接，也可以在下方填写自定义 ID。"),
        choices);
      const forgetChoices = () => available.remove();
      for (const node of [provider, authentication, fields.api_base, fields.api_key_env, fields.gateway, key]) {
        node.addEventListener("input", forgetChoices);
        node.addEventListener("change", forgetChoices);
      }
      const browse = button(tr("Load models", "加载模型列表"), async () => {
        if (connectionState() !== savedConnection) {
          toast(tr("Save connection changes before loading models.", "请先保存连接配置，再加载模型列表。"));
          return;
        }
        const connection = savedConnection;
        if (profile && !profile.id) {
          toast(tr("Save this connection before loading models.", "请先保存连接，再加载模型列表。"));
          return;
        }
        const got = profile ? await post("connection-models", { id: profile.id }) : await api(withCwd("/api/models"));
        if (!active(body) || saving || connectionState() !== connection) return;
        choices.replaceChildren();
        for (const [id, label] of [["", tr("Choose a model…", "选择模型…")],
          ...got.models.map((id) => [id, id])]) {
          const option = el("option", "", label); option.value = id; choices.append(option);
        }
        if (got.models.length) model.before(available);
        else {
          available.remove();
          toast(tr("No models listed. You can still enter a custom ID.", "服务未返回模型列表，仍可手动填写模型 ID。"));
        }
      });
      // a link under the field it fills, so the box lines up with every other box
      browse.className = "link-btn load-models";
      model.querySelector(".what").append(browse);
      const save = button(profile ? tr("Save", "保存") : tr("Save defaults", "保存默认配置"), async () => {
        const next = { provider: provider.value, auth: authentication.value };
        if (!modelOnly) next.unbounded_connection_retries = network;
        const overrides = Object.create(null);
        for (const entry of modelRows.filter((r) => r.box.isConnected)) {
          const id = entry.id.value.trim();
          if (!id || Object.hasOwn(overrides, id)) throw new Error(tr(
            "Each override needs a unique model ID.", "每项覆盖需要填写不重复的模型 ID。"));
          overrides[id] = {};
          for (const [key, input] of Object.entries(entry.inputs)) {
            const value = input.value.trim();
            if (!value) continue;
            if (key === "request_extra") {
              try { overrides[id][key] = JSON.parse(value); }
              catch { throw new Error(tr("Extra parameters must be valid JSON.", "额外参数必须是有效 JSON。")); }
            } else overrides[id][key] = key === "reasoning_effort" ? value : Number(value);
          }
        }
        next.model_options = Object.keys(overrides).length ? overrides : null;
        for (const [name, node] of Object.entries(fields)) {
          const typed = node.value.trim();
          if (["gateway", "request_extra", "shell_environment_policy"].includes(name) && typed) {
            try {
              next[name] = JSON.parse(typed);
              if (!next[name] || Array.isArray(next[name]) || typeof next[name] !== "object") throw new Error();
            } catch { throw new Error(tr(`${name} must be a JSON object.`, `${name} 必须是 JSON 对象。`)); }
          } else next[name] = !typed ? null : numbers.has(name) ? Number(typed) : typed;
        }
        const name = next.gateway?.api_key_env || next.api_key_env
          || (next.provider === "anthropic" ? "ANTHROPIC_API_KEY" : "OPENAI_API_KEY");
        if (key.value && !/^[A-Z_][A-Z0-9_]{0,100}$/.test(name)) {
          throw new Error(tr("Use an uppercase key variable, such as CUSTOM_API_KEY.",
            "请使用大写密钥变量名，例如 CUSTOM_API_KEY。"));
        }
        if (authentication.value === "chatgpt" && (next.provider !== "openai-responses" || next.gateway
            || next.api_base && next.api_base.replace(/\/+$/, "") !== "https://api.openai.com/v1")) {
          throw new Error(tr("ChatGPT sign-in is only for the official OpenAI Responses endpoint.",
            "ChatGPT 登录仅用于 OpenAI 官方 Responses 接口。"));
        }
        // Lock the submitted draft so a late refresh cannot discard edits made during the save.
        // the whole page, Models' way back included, not only the form
        let lock = body.closest(".connections-panel") || body;
        lock = lock.parentElement?.closest("[data-section]") || lock;
        const controls = [...lock.querySelectorAll("input, select, textarea, button")]
          .map((node) => [node, node.disabled]);
        for (const [node] of controls) node.disabled = true;
        saving = true;
        try {
          let result;
          if (profile) {
            result = await post("connection", { id: profile.id || null, name: profileName.value,
              config: next, key: key.value || null, remove_key: removeKey, default: makeDefault });
            key.value = "";
          } else await post("advanced", { values: next });
          if (!profile && key.value) {
            try { await post("endpoint-key", { name, key: key.value }); }
            catch (error) { throw new Error(tr("Defaults saved, but the key was not saved: ",
              "默认配置已保存，但密钥保存失败：") + error.message); }
            key.value = "";
          }
          savedConnection = connectionState();
          await loadOverview();
          if (!view.session) { view.models = null; drawModel(); log.replaceChildren(welcome()); }
          if (options.saved) await options.saved(result);
          toast(profile && !options.isDefault && !makeDefault ? tr("Connection saved", "连接已保存")
            : tr("Defaults saved for new conversations", "已保存新会话默认值"));
        } finally {
          saving = false;
          for (const [node, disabled] of controls) node.disabled = disabled;
        }
      }, "ink");
      const identity = [];
      if (options.presets) {
        const presets = select(options.presets.map((p) => [p.id, p.name]), profile.preset || "custom");
        presets.setAttribute("aria-label", "Service preset");
        presets.addEventListener("change", guard(async () => {
          if (!await options.pickPreset(presets.value)) presets.value = profile.preset || "custom";
        }));
        identity.push(card(tr("Service", "服务"), tr("A known service, or any compatible endpoint.",
          "选择已知服务，或任意兼容接口。"), presets));
      }
      if (profile) identity.push(card(tr("Name", "名称"), "", profileName));
      const forNew = profile && !profile.id ? [card(tr("Use for new conversations", "用于新会话"), "",
        toggle(false, (on) => { makeDefault = on; }, tr("Use for new conversations", "用于新会话")))] : [];
      // A key means nothing to a ChatGPT sign-in or to a local server without authentication.
      const showKey = () => {
        keyCard.hidden = Boolean(profile) && ["chatgpt", "none"].includes(authentication.value);
      };
      authentication.addEventListener("change", showKey);
      showKey();
      if (modelOnly) {
        body.replaceChildren(...identity, model, effort, keyCard, ...forNew, signInHint,
          disclosure(tr("Endpoint and authentication", "接口与认证"), ...connection, ...requestFields),
          disclosure(tr("Limits and per-model overrides", "限制与单模型覆盖"), ...budgets, modelOptions),
          actions("", ...(options.footer || []), save));
      }
      if (profile && !profile.id && profile.preset === "custom") body.querySelector("details").open = true;
    },
    async skills(body) {
      const data = await request("skills");
      if (!active(body)) return;
      // a skill's own words for what it is for, from the description line of its front matter
      const about = (words) => ((words || "").match(/^description:\s*["']?(.+?)["']?\s*$/m) || [])[1] || "";
      const name = textBox("", "text", "release-notes"), content = field("SKILL.md", "", "textarea");
      name.setAttribute("aria-label", tr("Skill name", "技能名称"));
      content.input.rows = 14;
      content.input.placeholder = "---\nname: release-notes\ndescription: Write release notes from the git log\n---\n";
      let editing = false;
      const sheet = el("div", "settings-block skill-editor");
      sheet.hidden = true;
      const edit = (skill) => {
        name.value = skill ? skill.name : ""; content.input.value = skill ? skill.text : ""; editing = Boolean(skill);
        sheet.hidden = false;
        (skill ? content.input : name).focus();
      };
      const upload = el("input"); upload.type = "file"; upload.accept = ".md,text/markdown"; upload.hidden = true;
      upload.setAttribute("aria-label", "Import SKILL.md");
      upload.addEventListener("change", guard(async () => {
        const file = upload.files[0]; if (!file) return;
        if (file.size > 1e6) throw new Error("Skill files are limited to 1 MB.");
        edit(null);
        content.input.value = await file.text();
        name.value = (about(content.input.value) && (content.input.value.match(/^name:\s*(.+)$/m) || [])[1]?.trim())
          || file.name.replace(/\.md$/i, "").replace(/^SKILL$/i, "");
        upload.value = "";
      }));
      const rows = data.items.map((skill) => card(skill.name, about(skill.text) || short(skill.path),
        button(tr("Edit", "编辑"), () => edit(skill)),
        button(tr("Remove…", "移除…"), async () => {
          if (await danger("Remove skill?", skill.name, "Remove")) {
            await post("skill", { name: skill.name, remove: true, confirm: true }); await open("skills");
          }
        }, "danger")));
      const nameRow = card(tr("Name", "名称"), tr("Letters, digits and dashes", "字母、数字和连字符"), name);
      sheet.append(el("h3", "", tr("Write a skill", "编写技能")), nameRow, content.wrap,
        actions(tr("Review a skill before you save it: conversations follow it.", "保存前请检查：会话会照做。"),
          button(tr("Cancel", "取消"), () => { sheet.hidden = true; }, "quiet-btn"),
          button(tr("Save skill", "保存技能"), async () => {
            const exists = data.items.some((s) => s.name === name.value.trim());
            if (exists && !editing && !await danger("Replace skill?", "New conversations can discover these "
              + "instructions.", "Replace")) return;
            await post("skill", { name: name.value.trim(), text: content.input.value, replace: editing || exists });
            await open("skills"); toast("Skill saved");
          }, "ink")));
      body.replaceChildren(heading(tr("Your skills", "你的技能"),
        button(tr("Import…", "导入…"), () => upload.click()), button(tr("New skill", "新建技能"), () => edit(null))),
      ...rows, ...(rows.length ? [] : [el("div", "card empty", tr("No skills yet. Write one, or import a SKILL.md.",
        "还没有技能。新建一个，或导入 SKILL.md。"))]), upload, sheet);
    },
    async appearance(body) {
      body.replaceChildren();
      // the theme is kept by the server (every page and window shares it); the rest below is this browser's
      const themeNow = ["light", "dark"].includes(document.documentElement.dataset.theme)
        ? document.documentElement.dataset.theme : "system";
      const change = (key, v) => { prefs[key] = v; keep("freehand.appearance", prefs); applyAppearance(); };
      const font = select([["system", tr("System", "系统")], ["serif", tr("Serif", "衬线")],
        ["mono", tr("Monospace", "等宽")]], prefs.font, (v) => change("font", v));
      // a size to pick from a list, as in the system's own settings, not a number to type and check
      const px = Math.min(22, Math.max(12, Number(prefs.size) || 14));
      const sizes = [...new Set([12, 13, 14, 15, 16, 17, 18, 20, 22, px])].sort((a, b) => a - b);
      const fontSize = select(sizes.map((n) => [String(n), `${n} px`]), String(px), (v) => change("size", Number(v)));
      const language = select([["en", "English"], ["zh", "简体中文"]], prefs.language, (v) => change("language", v));
      font.setAttribute("aria-label", "Font"); fontSize.setAttribute("aria-label", "Font size");
      language.setAttribute("aria-label", "Language");
      body.append(el("h3", "", tr("Appearance", "外观")),
        card(tr("Theme", "主题"), tr("System follows your computer's light or dark setting",
          "“系统”跟随电脑的浅色或深色设置"), seg([["system", tr("System", "系统"), "monitor"],
          ["light", tr("Light", "浅色"), "sun"], ["dark", tr("Dark", "深色"), "moon"]], themeNow, async (choice) => {
          applyTheme(choice);                           // at once, before the server has it
          try { await api("/api/settings", { key: "web_theme", value: choice, ...locationBody() }); }
          catch (err) { toast(err.message); }
          if (active(body)) open("appearance");
        })),
        card(tr("Density", "密度"), tr("Room between lines of lists and messages", "列表与消息的间距"),
          seg([["comfortable", tr("Comfortable", "舒适")], ["compact", tr("Compact", "紧凑")]], prefs.density,
            (v) => { change("density", v); open("appearance"); })),
        el("h3", "", tr("Text", "文字")),
        card(tr("Font", "字体"), tr("Of conversations and the message box", "用于对话与输入框"), font),
        card(tr("Font size", "字号"), "", fontSize),
        el("h3", "", tr("Language", "语言")),
        card(tr("Language", "语言"), tr("Of Freehand's own words; the model answers in yours", "界面语言；模型会用你的语言回答"),
          language));
    },
    async shortcuts(body) {
      body.replaceChildren();
      const bindings = recall("freehand.keybindings", {});
      for (const [id, fallback] of Object.entries(defaultKeys)) {
        const title = { new: tr("New conversation", "新建会话"), switcher: tr("Go anywhere", "快速跳转"),
          settings: tr("Settings", "设置"), sidebar: tr("Show or hide the sidebar", "显示或隐藏侧边栏"),
          terminal: tr("Terminal", "终端"), panel: tr("Side panel", "侧边面板"), files: tr("Files", "文件"),
          git: "Git", tasks: tr("Activity", "活动"), health: tr("About", "关于") }[id] || label(id);
        const bind = button(pretty(bindings[id] || fallback), () => {
          bind.textContent = tr("Press keys…", "请按键…");
          bind.classList.add("recording");
          recordingKey = true;
          const capture = (e) => {
            e.preventDefault(); e.stopImmediatePropagation();
            if (["Meta", "Control", "Alt", "Shift"].includes(e.key)) return;
            document.removeEventListener("keydown", capture, true);
            recordingKey = false;
            bind.classList.remove("recording");
            if (!active(body)) return;
            if (e.key === "Escape") { bind.textContent = pretty(bindings[id] || fallback); return; }
            const combo = chord(e);
            if (!(e.altKey || e.ctrlKey || e.metaKey) || e.key.length !== 1
              || ["Mod+Q", "Mod+W", "Mod+R", "Mod+L", "Mod+T", "Mod+C", "Mod+V", "Mod+X", "Mod+Z", "Mod+A"]
                .includes(combo)
              || Object.entries({ ...defaultKeys, ...bindings }).some(([k, v]) => k !== id && v === combo)) {
              toast("Choose a unique modified shortcut. Editing and system shortcuts are reserved.");
              bind.textContent = pretty(bindings[id] || fallback); return;
            }
            bindings[id] = combo; keep("freehand.keybindings", bindings); bind.textContent = pretty(combo); syncKeys();
          };
          document.addEventListener("keydown", capture, true);
        }, "keys-button");
        bind.dataset.combo = bindings[id] || fallback;
        bind.title = tr("Choose, then press the new keys. Esc keeps this one.", "点击后按下新的组合键，Esc 保持不变。");
        body.append(card(title, "", bind));
      }
      body.append(actions("", button(tr("Restore defaults", "恢复默认"), () => { keep("freehand.keybindings", {});
        syncKeys(); open("shortcuts"); }, "quiet-btn")));
    },
    async health(body) {
      const data = await request("health");
      if (!active(body)) return;
      const draftError = window.freehandStorage?.error;
      const help = [];
      help.push(card(tr("Diagnostics", "诊断信息"), tr("The service's state for a bug report, without your files or "
        + "keys", "用于反馈问题的服务状态，不含文件与密钥"), button(tr("Copy diagnostics", "复制诊断信息"),
        () => copy(JSON.stringify({ ...data, home: "[local user directory]", origin: location.origin,
          draft_error: window.freehandStorage?.error || null }, null, 2)))));
      help.push(card(tr("The message box", "输入框"), tr("What you are writing is saved as you type",
        "输入的内容会随时保存"), button(tr("Flush drafts", "立即保存草稿"), async () => {
        keepDraft(); saveDrafts(); await window.freehandStorage.flush(); toast(tr("Drafts saved", "草稿已保存"));
      }), button(tr("Export current draft", "导出当前草稿"), () => {
        const blob = new Blob([JSON.stringify({ text: input.value, files: view.files, images: view.images },
          null, 2)], { type: "application/json" });
        const link = el("a"); link.href = URL.createObjectURL(blob); link.download = "freehand-draft.json";
        link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 5000);
      })));
      if (desktop?.restartService) help.push(card(tr("Restart the service", "重启服务"), tr("Running turns stop a "
        + "restart. Terminals close; conversations and drafts are kept.", "运行中的任务会阻止重启。终端会关闭，会话与草稿"
        + "会保留。"), button(tr("Restart service…", "重启服务…"), async () => {
        if (await danger("Restart local service?", "Running agent tasks block restart. Local terminals will be "
          + "closed. Conversations and saved drafts are kept.", "Restart")) {
          keepDraft(); saveDrafts(); await window.freehandStorage.flush(); await desktop.restartService();
        }
      })));
      if (desktop?.checkUpdates) help.push(card(tr("Updates", "更新"), "", button(tr("Check for updates", "检查更新"),
        async () => { const result = await desktop.checkUpdates(); toast(result.message); })));
      const config = card(tr("Configuration", "配置"), data.config_ok ? "" : data.config_error,
        value(data.config_ok ? tr("Valid", "有效") : tr("Invalid", "无效")));
      if (!data.config_ok) config.append(button(tr("Back up and reset…", "备份并重置…"), async () => {
        if (await danger("Reset invalid configuration?", "The original file is backed up, never discarded.",
          "Back up & reset")) {
          const done = await post("repair-config", { confirm: true }); toast(`Backup: ${done.backup}`); open("health");
        }
      }, "danger"));
      body.replaceChildren(el("h3", "", tr("Local service", "本机服务")),
        card(tr("Status", "状态"), tr(`Started ${new Date(data.started * 1000).toLocaleString()}`,
          `启动于 ${new Date(data.started * 1000).toLocaleString()}`), value(data.busy ? tr("Working", "运行中")
          : tr("Healthy · idle", "正常 · 空闲"))),
        card(tr("Process", "进程"), "", value(`PID ${data.pid}`)),
        card("Git", "", value(data.git ? tr("Available", "可用") : tr("Not found", "未找到"))),
        card(tr("Storage", "存储"), tr(`${size(data.ui_bytes)} of interface data · ${data.terminals} terminals`,
          `界面数据 ${size(data.ui_bytes)} · ${data.terminals} 个终端`), value(tr(`${size(data.disk_free)} free`,
          `剩余 ${size(data.disk_free)}`))),
        config,
        ...(draftError ? [text(draftError, "lede warn")] : []),
        el("h3", "", tr("Help", "帮助")), ...help);
    },
  };

  function chord(e) {
    const key = /^Key[A-Z]$/.test(e.code || "") ? e.code.slice(3)
      : /^Digit[0-9]$/.test(e.code || "") ? e.code.slice(5) : e.key.toUpperCase();
    return [(e.ctrlKey || e.metaKey) ? "Mod" : "", e.altKey ? "Alt" : "", e.shiftKey ? "Shift" : "", key]
      .filter(Boolean).join("+");
  }
  document.addEventListener("keydown", (event) => {
    if (recordingKey || event.isComposing || dialog.open) return;
    const bindings = { ...defaultKeys, ...recall("freehand.keybindings", {}) };
    const combo = chord(event), found = Object.entries(bindings).find(([, key]) => key === combo);
    // in the terminal every key is the shell's, but the ones that hide it or the panel
    if (event.target.closest?.(".termdock") && !(found && ["terminal", "panel"].includes(found[0]))) return;
    if (found) {
      event.preventDefault(); event.stopImmediatePropagation();
      const actions = { new: clearSession, switcher: commandPalette, settings: openSettings, sidebar: toggleSide,
        terminal: () => window.freehandPanels?.terminal.toggle(), panel: () => window.freehandPanels?.togglePanel() };
      if (actions[found[0]]) actions[found[0]](); else open(found[0]);
    } else if (Object.values(defaultKeys).includes(combo)) {
      event.preventDefault(); event.stopImmediatePropagation();
    }
  }, true);
  function applyAppearance() {
    document.documentElement.lang = prefs.language === "zh" ? "zh-CN" : "en";
    document.documentElement.dataset.density = prefs.density;
    document.documentElement.dataset.font = prefs.font;
    document.documentElement.style.setProperty("--user-font-size", `${prefs.size || 14}px`);
    const translations = { "#new span": ["New conversation", "新建会话"], "#settings span": ["Settings", "设置"],
      "#conversations-heading": ["Conversations", "会话"], "#projects-heading": ["Projects", "项目"] };
    for (const [selector, labels] of Object.entries(translations)) {
      const node = document.querySelector(selector); if (node) node.textContent = tr(...labels);
    }
    input.placeholder = tr("Ask anything, or describe a task", "问个问题，或描述你想完成的任务");
    if (!view.state?.title && !$("title").isContentEditable) $("title").textContent = tr("New conversation", "新建会话");
    window.freehandLanguage?.(prefs.language);
  }
  const inbox = $("inbox");
  inbox.prepend(activityGlyph());
  inbox.addEventListener("click", () => open("tasks"));
  const storageStatus = el("button", "draft-storage-status");
  storageStatus.textContent = window.freehandStorage?.error || "";
  storageStatus.hidden = !storageStatus.textContent;
  storageStatus.setAttribute("role", "status");
  storageStatus.addEventListener("click", async () => {
    if (await window.freehandStorage.flush()) return;
    open("health");
  });
  $("dock").prepend(storageStatus);
  addEventListener("freehand-storage", (event) => {
    storageStatus.textContent = event.detail; storageStatus.hidden = !event.detail;
  });
  // Settings opening anew: Models starts from its overview, or from adding *adding* when a page asked for that
  const resetModels = (adding = null) => {
    for (const key of Object.keys(modelsView)) delete modelsView[key];
    if (adding === "advanced") modelsView.advanced = "active";     // the default connection's full editor
    else if (adding) modelsView.adding = adding;
  };
  window.freehandWorkbench = { open, render, feedback, editor, resetModels, selected: () => selected,
    actions: () => sections.map((s) => ({
      label: label(s[0]), detail: settingsTab[s[0]] ? tr("Settings", "设置") : tr("Side panel", "侧边面板"),
      run: () => open(s[0]),
    })) };
  applyAppearance();
  syncKeys();
})();
