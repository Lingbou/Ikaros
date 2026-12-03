// Project tools stay together so the conversation has room even when a side panel is open.
// These are the person's actions: none runs a model or adds a tool to its context.
(() => {
  const T = window.FreehandTerminal;
  const zh = () => document.documentElement.lang === "zh-CN";
  const tr = (en, cn) => (zh() && cn ? cn : en);
  let summary = null, summaryFor = "", summaryReq = 0, scripts = [], scriptsFor = "";
  let scriptsRevision = 0;

  // ---- where the controls act: the open conversation, else the project chosen on the new-session page ----------
  const place = () => (view.session ? { session: view.session }
    : view.cwd ? { folder: view.cwd } : null);
  const placeKey = () => (view.session ? `s:${view.session}` : view.cwd ? `f:${view.cwd}` : "");
  const get = (name, data = {}) => {
    const where = place();
    if (!where) return Promise.reject(new Error(tr("Choose a project first.", "请先选择项目。")));
    return api(`/api/workbench/${name}?${new URLSearchParams({ ...where, ...data })}`);
  };
  const post = (name, data = {}) => api(`/api/workbench/${name}`, { ...place(), ...data });
  const button = (cls, title, ...children) => {
    const b = el("button", cls);
    b.type = "button";
    if (title) { b.title = title; b.setAttribute("aria-label", title); }
    b.append(...children);
    return b;
  };
  const openUrl = (url) => { if (url) window.open(url, "_blank", "noopener"); };

  // ---- header ---------------------------------------------------------------------------------------------------
  const workspaceButton = button("icon workspace-menu", "Workspace overview", icon("overview"));
  workspaceButton.setAttribute("aria-haspopup", "menu");
  workspaceButton.dataset.menu = "workspace";
  const panelToggle = button("icon panel-toggle", "", icon("panel"));
  $("more").after(workspaceButton, panelToggle);

  function drawHeader() {
    const hasPlace = Boolean(place());
    workspaceButton.disabled = !hasPlace;
    const panelOpen = !$("drawer").hidden;
    panelToggle.disabled = false;
    panelToggle.title = `${panelOpen ? tr("Hide the side panel", "隐藏侧边面板")
      : tr("Show the side panel: changes, files, Git, preview", "显示侧边面板：改动、文件、Git、预览")} (${MOD}${ALT}B)`;
    panelToggle.setAttribute("aria-label", panelToggle.title);
    panelToggle.setAttribute("aria-pressed", String(panelOpen));
    const terminalLabel = document.querySelector(".workspace-overview .overview-terminal .menu-label");
    if (terminalLabel) terminalLabel.textContent = tr(dock.hidden ? "Terminal" : "Hide terminal",
      dock.hidden ? "终端" : "隐藏终端");
  }
  const overviewRow = (label, action, glyph, hint = "", cls = "") => {
    const row = el("span", "overview-row");
    row.append(typeof glyph === "string" ? icon(glyph) : glyph, el("span", "menu-label", label),
      el("span", "overview-hint", hint));
    return [row, action, cls];
  };
  function drawChangeCount() {
    const row = document.querySelector(".workspace-overview .overview-changes");
    if (!row) return;
    const count = view.changes?.files.length || 0;
    row.querySelector(".overview-hint").textContent = count ? tr(plural(count, "file"), `${count} 个文件`) : "";
    const label = view.changes?.label;
    row.title = tr(`What the files changed ${since(label)}`,
      label ? `自“${label}”以来的文件改动` : "自上一条消息以来的文件改动");
  }
  addEventListener("freehand-changes", drawChangeCount);
  // The editor chosen in Settings, by name and, for VS Code, by its own blue mark.
  const EDITORS = { code: "VS Code", cursor: "Cursor", windsurf: "Windsurf", zed: "Zed" };
  function editorRow() {
    const id = recall("freehand.editor", "code"), name = EDITORS[id];
    let glyph = "code";
    if (id === "code" && typeof FILE_ICONS !== "undefined") {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("class", "i file-type fi-vscode");
      svg.setAttribute("viewBox", "0 0 16 16");
      svg.setAttribute("aria-hidden", "true");
      svg.innerHTML = FILE_ICONS.symbols.vscode;
      glyph = svg;
    }
    return overviewRow(name ? tr(`Open in ${name}`, `在 ${name} 中打开`) : tr("Open in editor", "在编辑器中打开"),
      () => guard(() => window.freehandWorkbench.editor("."))(), glyph, "", "overview-editor");
  }
  // Everything is in this one list, short as it is; the web preview is a tab of the side panel.
  workspaceButton.addEventListener("click", () => {
    const project = view.session ? view.state?.project : view.cwd;
    const quick = summary?.quick;
    popMenu(workspaceButton, [
      overviewRow(tr("Files", "文件"), () => openPanel("files"), "file"),
      ...(view.session ? [overviewRow(tr("Changes", "改动"), () => openPanel("changes"), "pencil", "",
        "overview-changes")] : []),
      overviewRow(tr(dock.hidden ? "Terminal" : "Hide terminal", dock.hidden ? "终端" : "隐藏终端"),
        () => terminal.toggle(), "terminal", `${MOD}J`, "overview-terminal"),
      ...(view.session ? ["-", editorRow()] : []),
      ...(summary?.repo && view.session ? ["-",
        ...(quick?.action ? [overviewRow(tr(quick.label, QUICK_ZH[quick.label]),
          () => guard(runGit)(quick.action), "git", "", "git-action")] : []),
        overviewRow(tr("Git actions…", "Git 操作…"), showGitMenu, "more")] : []),
      ...(project ? ["-", overviewRow(tr("Project scripts…", "项目脚本…"), showScriptsMenu, "terminal")] : []),
    ], "workspace-overview");
    drawChangeCount();
    const quickButton = document.querySelector(".workspace-overview .git-action");
    if (quickButton) quickButton.title = describe(quick.action);
  });
  function showScriptsMenu() {
    popMenu(workspaceButton, [
      ...scripts.map((s) => [s.name, () => guard(runScript)(s)]),
      ...(scripts.length ? ["-"] : []),
      [tr(scripts.length ? "Edit scripts…" : "Add script…", scripts.length ? "编辑脚本…" : "添加脚本…"),
        () => guard(editScripts)()],
    ], "workspace-scripts");
  }
  const ALT = /Mac/.test(navigator.platform) ? "⌥" : "Alt+";
  const QUICK_ZH = { "Commit": "提交", "Commit & push": "提交并推送", "Commit, push & PR": "提交、推送并开 PR",
    "Push": "推送", "Push & create PR": "推送并创建 PR", "Pull": "拉取", "View PR": "查看 PR", "Create PR": "创建 PR",
    "Sync": "同步", "Up to date": "已是最新" };
  function describe(action) {
    const s = summary || {};
    const to = s.upstream || (s.remote ? `${s.remote}/${s.branch}` : "");
    return {
      commit: tr(`Commit all ${s.changes} changed files on ${s.branch}`, `提交 ${s.branch} 上全部 ${s.changes} 个改动文件`),
      "commit-push": tr(`Commit all changes and push to ${to}`, `提交全部改动并推送到 ${to}`),
      "commit-push-pr": tr(`Commit, push to ${to} and open a pull request into ${s.default}`,
        `提交、推送到 ${to}，并向 ${s.default} 发起 PR`),
      push: tr(`Push ${s.ahead} commits to ${to}`, `推送 ${s.ahead} 个提交到 ${to}`),
      "push-pr": tr(`Push and open a pull request into ${s.default}`, `推送并向 ${s.default} 发起 PR`),
      pr: tr(`Open a pull request into ${s.default}`, `向 ${s.default} 发起 PR`),
      pull: tr(`Pull ${s.behind} commits from ${to}`, `从 ${to} 拉取 ${s.behind} 个提交`),
      "view-pr": s.pr?.url || "",
    }[action] || "";
  }

  async function refresh({ pr = true } = {}) {
    const key = placeKey();
    const id = ++summaryReq, revision = scriptsRevision;
    if (!key) { summary = null; scripts = []; drawAll(); return; }
    try {
      const [s, sc] = await Promise.all([get("git-summary", pr ? {} : { pr: "0" }),
        scriptsFor === key ? Promise.resolve({ items: scripts }) : get("scripts")]);
      if (id !== summaryReq) return;
      summary = s; summaryFor = key;
      // A background refresh must not replace scripts just saved through the workspace menu.
      if (revision === scriptsRevision) { scripts = sc.items || []; scriptsFor = key; }
    } catch {
      if (id !== summaryReq) return;
      summary = null;
    }
    drawAll();
  }
  let refreshTimer = 0;
  const soon = (delay = 250) => { clearTimeout(refreshTimer); refreshTimer = setTimeout(() => refresh(), delay); };
  function drawAll() { drawHeader(); drawBranch(); }

  // ---- the Git action ----------------------------------------------------------------------------------------------
  async function commitMessage() {
    // a start the person edits: the conversation's title, or the files it touches (no model writes it)
    const names = (summary?.changed || []).map((p) => p.split("/").pop());
    const title = view.state?.title || (names.length ? `Update ${names.slice(0, 3).join(", ")}`
      + (summary.changes > 3 ? ` and ${summary.changes - 3} more` : "") : "");
    return askText(tr("Commit message", "提交说明"), describe(summary?.quick?.action) || "", title,
      { action: tr("Continue", "继续") });
  }
  async function runGit(action) {
    const s = summary;
    if (!s?.repo) return;
    const to = s.upstream || `${s.remote}/${s.branch}`;
    const sure = (title, detail, act) => confirmDialog(title, detail, act);
    let result = null;
    if (action === "commit") {
      const message = await commitMessage(); if (!message) return;
      result = await post("git", { action: "commit-all", message });
      toast(tr("Committed", "已提交"));
    } else if (action === "commit-push") {
      const message = await commitMessage(); if (!message) return;
      if (!await sure(tr("Commit and push?", "提交并推送？"), tr(`All changes are committed on ${s.branch} and `
        + `pushed to ${to}.`, `全部改动将提交到 ${s.branch} 并推送到 ${to}。`), tr("Commit & push", "提交并推送"))) return;
      result = await post("git", { action: "commit-push", message, confirm: true });
      toast(tr("Committed and pushed", "已提交并推送"));
    } else if (action === "commit-push-pr" || action === "push-pr" || action === "pr") {
      const message = action === "commit-push-pr" ? await commitMessage() : "";
      if (action === "commit-push-pr" && !message) return;
      const how = s.gh ? tr("with the GitHub CLI (gh)", "使用 GitHub CLI（gh）")
        : tr("on the repository's web page, where you write it", "在仓库网页上，由你填写");
      if (!await sure(tr("Open a pull request?", "发起 PR？"), tr(`${s.branch} is pushed to ${s.remote} and a pull `
        + `request into ${s.default} is opened ${how}.`, `${s.branch} 将推送到 ${s.remote}，并${how}向 ${s.default} `
        + "发起 PR。"), tr("Continue", "继续"))) return;
      result = await post("git", { action: "create-pr", message, confirm: true });
      if (result.url) openUrl(result.url);
      toast(result.created ? tr("Pull request opened", "PR 已创建") : tr("Opened the pull request page",
        "已打开 PR 页面"));
    } else if (action === "push") {
      if (!await sure(tr("Push?", "推送？"), tr(`${s.ahead} commits on ${s.branch} go to ${to}.`,
        `${s.branch} 上的 ${s.ahead} 个提交将推送到 ${to}。`), tr("Push", "推送"))) return;
      result = await post("git", { action: "push-auto", confirm: true });
      toast(tr("Pushed", "已推送"));
    } else if (action === "pull") {
      if (!await sure(tr("Pull?", "拉取？"), tr(`Fast-forward ${s.branch} to ${to}.`, `将 ${s.branch} 快进到 ${to}。`),
        tr("Pull", "拉取"))) return;
      result = await post("git", { action: "pull", confirm: true });
      toast(tr("Pulled", "已拉取"));
    } else if (action === "view-pr") {
      openUrl(s.pr?.url);
    } else if (action === "merge-back") {
      const main = summary.main;
      if (!await sure(tr("Merge into the main folder?", "合并回主目录？"), tr(`The commits of ${s.branch} are merged `
        + `into the branch checked out in ${short(main)}. A merge that conflicts is undone.`, `${s.branch} 的提交将合并到 `
        + `${short(main)} 当前检出的分支。若有冲突，将撤销合并。`), tr("Merge", "合并"))) return;
      result = await post("git", { action: "merge-back", confirm: true });
      toast(tr(`Merged into ${result.into}`, `已合并到 ${result.into}`));
    }
    await refresh();
    return result;
  }
  function showGitMenu() {
    const s = summary;
    if (!s?.repo) return;
    const can = (cond, row) => (cond ? [row] : []);
    popMenu(workspaceButton, [
      `${s.branch || "HEAD"}${s.upstream ? ` → ${s.upstream}` : ""}`,
      ...can(s.changes, [tr("Commit all changes…", "提交全部改动…"), () => guard(runGit)("commit")]),
      ...can(s.remote && (s.ahead || !s.upstream), [tr("Push", "推送"), () => guard(runGit)("push")]),
      ...can(s.remote && s.behind, [tr("Pull", "拉取"), () => guard(runGit)("pull")]),
      ...(s.pr?.url ? [[tr("View pull request", "查看 PR"), () => openUrl(s.pr.url)]]
        : s.remote && s.branch && s.branch !== s.default ? [[tr("Create pull request…", "创建 PR…"),
          () => guard(runGit)("pr")]] : []),
      ...can(s.worktree, [tr(`Merge into the main folder…`, "合并回主目录…"), () => guard(runGit)("merge-back")]),
      "-",
      [tr("Open the Git panel", "打开 Git 面板"), () => openPanel("git")],
    ]);
  }

  // ---- project scripts ----------------------------------------------------------------------------------------------
  async function editScripts() {
    let items = scripts.map((s) => ({ ...s }));
    const saved = await openDialog((box, done) => {
      const list = el("div", "script-list");
      const draw = () => {
        list.replaceChildren(...items.map((item, i) => {
          const row = el("div", "script-row");
          const name = el("input"); name.value = item.name; name.placeholder = tr("Name (Dev server)", "名称（开发服务器）");
          const command = el("input"); command.value = item.command; command.placeholder = "npm run dev";
          command.spellcheck = false; name.spellcheck = false;
          name.addEventListener("input", () => { item.name = name.value; });
          command.addEventListener("input", () => { item.command = command.value; });
          const setup = el("label", "setup");
          const box2 = el("input"); box2.type = "checkbox"; box2.checked = item.setup;
          box2.addEventListener("change", () => { item.setup = box2.checked; });
          setup.append(box2, tr("Run in new worktrees", "新工作树中自动运行"));
          const remove = button("icon", tr("Remove", "移除"), icon("close"));
          remove.addEventListener("click", () => { items.splice(i, 1); draw(); });
          row.append(name, command, setup, remove);
          return row;
        }));
      };
      const add = el("button", "btn", tr("Add a script", "添加脚本"));
      add.type = "button";
      add.addEventListener("click", () => { items.push({ name: "", command: "", setup: false }); draw();
        list.lastElementChild?.querySelector("input")?.focus(); });
      const row = el("div", "row");
      const cancel = el("button", "quiet", tr("Cancel", "取消")); cancel.type = "button";
      cancel.addEventListener("click", () => done(null));
      const save = el("button", "primary", tr("Save", "保存")); save.type = "button";
      save.addEventListener("click", () => done(items.filter((i) => i.name.trim() || i.command.trim())));
      row.append(cancel, save);
      box.append(el("h2", "", tr("Project scripts", "项目脚本")), el("p", "", tr("Commands you run often in this "
        + "project. Run starts one in a terminal of the conversation's folder; nothing is sent to the model. They are "
        + "kept in your Freehand settings, not in the repository.", "此项目中常用的命令。点击“运行”会在会话目录的终端中启动，"
        + "不会发送给模型。保存在你的 Freehand 设置中，而不是仓库里。")), list, add, row);
      if (!items.length) items.push({ name: "", command: "", setup: false });
      draw();
    }, "wide scripts");
    if (!saved) return;
    scripts = (await post("scripts", { items: saved })).items;
    scriptsRevision++;
    scriptsFor = placeKey();
    drawHeader();
    toast(tr("Scripts saved", "脚本已保存"));
  }
  async function runScript(item) {
    if (!view.session && !(await ensureSession())) return;
    await terminal.start(item.command, item.name);
  }

  // ---- the branch, under the message --------------------------------------------------------------------------------
  const branchChip = button("chip branch", "");
  $("attach").after(branchChip);
  function drawBranch() {
    const s = summary;
    const next = view.session ? null : view.nextWorktree;
    branchChip.hidden = !s?.repo || (!view.session && !view.cwd);
    if (branchChip.hidden) return;
    const label = next ? `${tr("New worktree", "新工作树")} · ${next.branch}`
      : `${s.branch || tr("detached", "游离 HEAD")}${s.worktree ? ` · ${tr("worktree", "工作树")}` : ""}`;
    branchChip.replaceChildren(icon("gitbranch"), el("span", "", label), icon("down"));
    branchChip.classList.toggle("worktree", Boolean(next || s.worktree));
    branchChip.title = next ? tr(`The conversation starts in a new folder on branch ${next.branch}, from `
      + `${next.base || s.branch}`, `会话将在新目录中开始，分支 ${next.branch}，基于 ${next.base || s.branch}`)
      : s.worktree ? tr(`A worktree of ${short(s.main)}`, `${short(s.main)} 的工作树`)
        : tr("The branch the work is on", "当前工作所在分支");
  }
  const suggestBranch = () => {
    const words = (input.value || "").toLowerCase().match(/[a-z0-9]+/g) || [];
    const slug = words.slice(0, 5).join("-").slice(0, 40);
    return `freehand/${slug || new Date().toISOString().slice(0, 10)}`;
  };
  async function chooseWorktree(base) {
    const branch = await askText(tr("New worktree", "新工作树"), tr(`The conversation gets a folder of its own on a new `
      + `branch from ${base}, so it can work beside others without touching your checkout. Name the branch:`,
    `会话将获得独立目录，基于 ${base} 新建分支，可与其他会话并行而不影响当前检出。分支名：`), suggestBranch(),
    { action: tr("Use worktree", "使用工作树") });
    if (!branch) return;
    view.nextWorktree = { branch: branch.trim(), base };
    drawBranch();
  }
  branchChip.addEventListener("click", () => {
    const s = summary;
    if (!s?.repo) return;
    const others = (s.branches || []).filter((b) => b !== s.branch).slice(0, 8);
    if (!view.session) {
      popMenu(branchChip, [
        tr("Where the conversation works", "会话工作位置"),
        [`${view.nextWorktree ? "" : "✓ "}${tr("Local", "本地")} · ${s.branch || "HEAD"}`, () => {
          view.nextWorktree = null; drawBranch(); }],
        [tr(`New worktree from ${s.branch || "HEAD"}…`, `基于 ${s.branch || "HEAD"} 新建工作树…`),
          () => guard(chooseWorktree)(s.branch || "HEAD")],
        ...(others.length ? ["-", tr("New worktree from another branch", "基于其他分支新建工作树")] : []),
        ...others.map((b) => [b, () => guard(chooseWorktree)(b)]),
      ]);
      return;
    }
    popMenu(branchChip, [
      `${tr("On", "当前")} ${s.branch || "HEAD"}${s.changes ? ` · ${s.changes} ${tr("changed", "个改动")}` : ""}`,
      ...others.map((b) => [`${tr("Switch to", "切换到")} ${b}`, () => guard(async () => {
        await post("git", { action: "switch", branch: b }); toast(tr(`On ${b}`, `已切换到 ${b}`)); await refresh();
      })()]),
      [tr("New branch…", "新建分支…"), () => guard(async () => {
        const name = await askText(tr("New branch", "新建分支"), tr(`From ${s.branch || "HEAD"}; your changes come along.`,
          `基于 ${s.branch || "HEAD"}；未提交的改动会一起带过去。`), suggestBranch(), { action: tr("Create", "创建") });
        if (!name) return;
        await post("git", { action: "branch", branch: name.trim() }); await refresh();
      })()],
      "-",
      [tr("Open the Git panel", "打开 Git 面板"), () => openPanel("git")],
    ]);
  });
  // what a new conversation is created with: its worktree, then the person's setup scripts in it
  window.freehandNewSession = () => (view.nextWorktree && view.cwd ? { worktree: view.nextWorktree } : {});
  addEventListener("freehand-session-created", (event) => {
    if (!event.detail.worktree) return;
    view.nextWorktree = null;
    const setup = scripts.filter((s) => s.setup);
    setTimeout(() => guard(async () => { for (const s of setup) await terminal.start(s.command, s.name); })(), 300);
  });

  // ---- the side panel's tabs ----------------------------------------------------------------------------------------
  const TABS = [["changes", "Changes", "改动"], ["files", "Files", "文件"], ["git", "Git", "Git"],
    ["preview", "Preview", "预览"]];
  // in the panel's header, in its title's place: the tab says what the panel shows
  const tabs = el("nav", "drawer-tabs");
  tabs.setAttribute("aria-label", tr("Side panel", "侧边面板"));
  $("drawer-title").before(tabs);
  // a file opened from the list (or a link) goes back to the list, as a folder does in Finder
  const back = button("icon drawer-back", tr("Files", "文件"), icon("back"));
  back.hidden = true;
  back.addEventListener("click", () => openPanel("files"));
  tabs.before(back);
  function openPanel(key) {
    if (!TABS.some(([tab]) => tab === key) || (key === "changes" && !view.session)) key = "files";
    keep("freehand.panelTab", key);
    if (key === "changes") return guard(showChanges)();
    return window.freehandWorkbench.open(key);
  }
  function drawTabs(kind) {
    const focused = tabs.contains(document.activeElement) ? document.activeElement.dataset.panel : null;
    // a document open from the list is not the list: the panel goes back to it instead
    const active = kind === "workbench" ? window.freehandWorkbench?.selected() : kind === "files" ? null : kind;
    tabs.hidden = !TABS.some(([key]) => key === active);
    back.hidden = kind !== "files";
    $("drawer").classList.toggle("tabbed", !tabs.hidden);
    if (active === "tasks") $("inbox").setAttribute("aria-current", "page");
    else $("inbox").removeAttribute("aria-current");
    tabs.replaceChildren(...TABS.map(([key, en, cn]) => {
      const b = button(key === active ? "on" : "", "", tr(en, cn));
      b.dataset.panel = key;
      b.setAttribute("aria-current", String(key === active));
      b.addEventListener("click", () => openPanel(key));
      return b;
    }));
    if (focused && !tabs.hidden) tabs.querySelector(`[data-panel="${focused}"]`)?.focus({ preventScroll: true });
    drawHeader();
  }
  function togglePanel() {
    if (!$("drawer").hidden) { closeDrawer(); return; }
    // what was looked at last, while it still has something to show: a preview only where a site was opened, and
    // changes only in a conversation; else what this conversation changed, if anything, or its files
    const sid = view.session, saved = recall("freehand.panelTab", null);
    const shows = { changes: Boolean(sid), files: true, git: Boolean(summary?.repo),
      preview: Boolean(sid && recall("freehand.previewURLs", {})[sid]) };
    openPanel(saved && shows[saved] ? saved : sid && view.changes?.files?.length ? "changes" : "files");
  }
  panelToggle.addEventListener("click", togglePanel);

  // ---- the terminal drawer ------------------------------------------------------------------------------------------
  const dock = el("section", "termdock");
  dock.id = "termdock";
  dock.hidden = true;
  dock.setAttribute("aria-label", tr("Terminal", "终端"));
  const grip = el("div", "term-grip");
  const bar = el("div", "term-bar"), termTabs = el("div", "term-tabs");
  const add = button("icon", tr("New terminal", "新建终端"), icon("plus"));
  const interrupt = button("quiet", tr("Send Ctrl-C", "发送 Ctrl-C"), "^C");
  const clear = button("quiet", tr("Clear the screen", "清屏"), tr("Clear", "清屏"));
  const hide = button("icon", tr("Hide the terminal", "隐藏终端"), icon("down"));
  bar.append(termTabs, add, el("span", "grow"), interrupt, clear, hide);
  const screenNode = el("div", "terminal-screen");
  const keys = el("textarea", "term-input");
  keys.setAttribute("aria-label", tr("Terminal input", "终端输入"));
  keys.autocapitalize = "off"; keys.spellcheck = false; keys.setAttribute("autocorrect", "off");
  const status = el("div", "term-status");
  dock.append(grip, bar, screenNode, keys, status);
  $("dock").after(dock);

  const terminal = (() => {
    let list = [], current = null, cursor = 0, polling = null, timer = 0, owner = "", lastOutput = 0;
    let revision = 0, loading = null, creating = null;
    const starting = new Map();
    const live = (version, sid) => version === revision && sid === view.session && !dock.hidden;
    const screen = new T.Screen(24, 80, (reply) => send(reply));
    const send = (text) => current && owner === view.session
      && post("terminal", { action: "input", session: owner, id: current.id, text })
      .catch((err) => { status.textContent = err.message; });
    const name = (t, i) => t.name || `${tr("Terminal", "终端")} ${i + 1}`;
    function drawTermTabs() {
      termTabs.replaceChildren(...list.map((t, i) => {
        const tab = el("span", `term-tab${t.id === current?.id ? " on" : ""}`);
        const pick = button("", "", name(t, i));
        pick.addEventListener("click", () => choose(t));
        const close = button("icon", tr("Close this terminal", "关闭此终端"), icon("close"));
        close.addEventListener("click", () => guard(closeTerminal)(t));
        tab.append(pick, close);
        return tab;
      }));
    }
    function draw() { T.render(screen, screenNode); }
    function choose(t) {
      current = t; cursor = 0; screen.reset(); draw(); drawTermTabs(); fit(true); poll();
      if (!dock.hidden && !dialog.open) keys.focus();
    }
    async function poll() {
      if (!current || dock.hidden) return;
      const id = current.id, sid = owner, version = revision;
      const request = `${version}:${id}`;
      if (polling === request) return;
      polling = request;
      try {
        const found = (await get("terminals", { session: sid, id, after: cursor })).items[0];
        if (!found || !live(version, sid) || current?.id !== id) return;
        if (found.reset) screen.reset();
        if (found.output) { screen.write(found.output); lastOutput = Date.now(); draw(); }
        cursor = found.cursor;
        status.textContent = found.exit === null || found.exit === undefined ? short(found.cwd)
          : `${tr("Exited", "已退出")} (${found.exit}) · ${short(found.cwd)}`;
      } catch (err) { if (live(version, sid)) status.textContent = err.message; }
      finally { if (polling === request) polling = null; }
    }
    const tick = () => {
      clearTimeout(timer);
      if (dock.hidden) return;
      const version = revision;
      poll().finally(() => {
        if (version === revision && !dock.hidden) {
          timer = setTimeout(tick, Date.now() - lastOutput < 2000 ? 60 : 250);
        }
      });
    };
    let cell = null;
    function fit(force = false) {
      if (dock.hidden) return;
      if (!cell) {
        const probe = el("div", "", "W".repeat(10));        // a line as lines are drawn: its height is theirs
        probe.style.cssText = "position:absolute;visibility:hidden;width:max-content";
        screenNode.append(probe);
        const box = probe.getBoundingClientRect();
        cell = { w: box.width / 10 || 8, h: box.height || 17 };
        probe.remove();
      }
      const style = getComputedStyle(screenNode);
      const width = screenNode.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
      const height = screenNode.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
      const rows = Math.max(4, Math.floor(height / cell.h)), cols = Math.max(20, Math.floor(width / cell.w));
      if (!force && rows === screen.rows && cols === screen.cols) return;
      screen.resize(rows, cols);
      draw();
      if (current && owner === view.session) {
        post("terminal", { action: "resize", session: owner, id: current.id, rows, cols }).catch(() => {});
      }
    }
    new ResizeObserver(() => fit()).observe(screenNode);
    async function load(version) {
      // a terminal belongs to a conversation: opened on the new-session page, it makes one (no model call)
      if (!view.session && view.cwd !== undefined) {
        if (!creating) creating = ensureSession().finally(() => { creating = null; });
        await creating;
      }
      const sid = view.session;
      if (!live(version, sid)) return;
      if (!view.session) {
        list = []; current = null; owner = ""; drawTermTabs(); screen.reset(); draw();
        status.textContent = tr("A terminal belongs to a conversation. Send a first message, or create one.",
          "终端属于某个会话。请先发送一条消息，或新建会话。");
        return;
      }
      if (owner !== sid) { owner = sid; current = null; }
      const found = await get("terminals", { session: sid });
      if (!live(version, sid)) return;
      list = found.items;
      if (!list.length) { await start(null, null, version); return; }
      if (!current || !list.some((t) => t.id === current.id)) choose(list[0]); else drawTermTabs();
    }
    async function start(command, label, version = revision) {
      if (!view.session) { return show(); }
      const sid = view.session;
      if (dock.hidden) { dock.hidden = false; layout(); }
      let pending = command ? null : starting.get(sid);
      if (!pending) {
        pending = post("terminal", { action: "start", session: sid,
          ...(command ? { command, name: label || "" } : {}) });
        if (!command) {
          starting.set(sid, pending);
          const clear = () => { if (starting.get(sid) === pending) starting.delete(sid); };
          pending.then(clear, clear);
        }
      }
      const t = await pending;
      if (!live(version, sid)) return;
      owner = sid;
      list = list.filter((x) => x.id !== t.id).concat(t);
      choose(t);
      tick();
    }
    async function closeTerminal(t) {
      const sid = owner, version = revision;
      await post("terminal", { action: "close", session: sid, id: t.id });
      if (!live(version, sid)) return;
      list = list.filter((x) => x.id !== t.id);
      if (current?.id === t.id) { current = null; if (list.length) choose(list[0]); else { screen.reset(); draw(); } }
      drawTermTabs();
      if (!list.length) hideDock();
    }
    function show() {
      dock.hidden = false;
      layout();
      if (loading?.version === revision) return loading.promise;
      const version = revision;
      status.textContent = tr("Loading…", "加载中…");
      const promise = load(version).catch((err) => {
        if (version !== revision || dock.hidden) return;
        const retry = button("quiet", "", tr("Try again", "重试"));
        retry.addEventListener("click", show);
        status.replaceChildren(document.createTextNode(err.message + " "), retry);
      }).finally(() => { if (loading?.version === version) loading = null; });
      loading = { version, promise };
      tick();
      return promise;
    }
    function hideDock() {
      revision += 1;
      dock.hidden = true; layout(); clearTimeout(timer); input.focus();
    }
    function layout() {
      app.classList.toggle("term", !dock.hidden);
      drawHeader();
      requestAnimationFrame(() => fit(true));
    }
    keys.addEventListener("keydown", (event) => {
      if (event.isComposing) return;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "c" &&
        window.getSelection()?.toString()) return;
      if (event.metaKey && event.key.toLowerCase() === "v") return;          // the paste event sends it
      if (event.key.length === 1 && !event.ctrlKey && !event.altKey && !event.metaKey) return;   // the input event
      const value = T.keyInput(event, screen);
      if (value) { event.preventDefault(); event.stopPropagation(); send(value); }
    });
    keys.addEventListener("input", (event) => {
      if (event.isComposing) return;
      if (keys.value) { send(keys.value); keys.value = ""; }
    });
    keys.addEventListener("compositionend", () => { if (keys.value) { send(keys.value); keys.value = ""; } });
    keys.addEventListener("paste", (event) => {
      event.preventDefault();
      const text = event.clipboardData.getData("text");
      send(screen.bracketedPaste ? `\x1b[200~${text}\x1b[201~` : text);
    });
    screenNode.addEventListener("mouseup", () => { if (!window.getSelection()?.toString()) keys.focus(); });
    add.addEventListener("click", () => guard(async () => {
      add.disabled = true;
      try { await start(); } finally { add.disabled = false; }
    })());
    interrupt.addEventListener("click", () => { send("\x03"); keys.focus(); });
    clear.addEventListener("click",
      () => { screen.write("\x1b[H\x1b[2J\x1b[3J"); draw(); send("\x0c"); keys.focus(); });
    hide.addEventListener("click", hideDock);
    // the drawer's height, dragged at its top edge and kept
    const height = recall("freehand.termHeight", 260);
    document.documentElement.style.setProperty("--term-height", `${height}px`);
    grip.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      const startY = event.clientY, from = dock.getBoundingClientRect().height;
      const move = (e) => {
        const h = Math.max(120, Math.min(innerHeight - 200, from + startY - e.clientY));
        document.documentElement.style.setProperty("--term-height", `${h}px`);
      };
      const up = (e) => {
        removeEventListener("pointermove", move); removeEventListener("pointerup", up);
        keep("freehand.termHeight", Math.max(120, Math.min(innerHeight - 200, from + startY - e.clientY)));
        fit();
      };
      addEventListener("pointermove", move); addEventListener("pointerup", up);
    });
    return { show, hide: hideDock, toggle: () => (dock.hidden ? show() : hideDock()), start,
      sessionChanged: () => {
        revision += 1;
        list = []; current = null; owner = ""; drawTermTabs(); screen.reset(); draw();
        if (!dock.hidden) show();
      }, screen };
  })();

  // ---- following the page -------------------------------------------------------------------------------------------
  let lastKey = "", wasBusy = false;
  addEventListener("freehand-state", () => {
    const key = placeKey();
    const busy = Boolean(view.state?.busy);
    if (key !== lastKey) {
      lastKey = key; summary = null; scriptsFor = ""; scripts = [];
      if (!view.session || key.startsWith("s:")) view.nextWorktree = view.session ? null : view.nextWorktree;
      drawAll(); soon(0); terminal.sessionChanged();
    } else if (wasBusy && !busy) soon(400);                 // a turn has ended: what it changed shows
    wasBusy = busy;
    drawHeader();
  });
  addEventListener("focus", () => soon(100));
  window.freehandPanels = { drawTabs, openPanel, togglePanel, terminal, refresh, summary: () => summary };
  drawAll();
})();
