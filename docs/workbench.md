# Workbench

The browser and desktop interfaces pair the conversation with a side workbench for files, changes, Git, web preview
and an integrated terminal. Settings and workspace management are also available through **Cmd/Ctrl-K**. Every panel
here serves the person using Freehand; none of them add model tools, alter the prompt, or introduce automatic planning
or approval prompts.

See [web-ui.md](web-ui.md) for general interface behaviour and keyboard interactions, and
[desktop/README.md](../desktop/README.md) for building and running the desktop app.

## Layout and navigation

- **Sidebar:** starts with **New conversation**, **Search** (`Cmd/Ctrl-K`), and **Activity** (running, failed and
  unread conversations), followed by **Pinned**, **Conversations** (sessions without a project) and **Projects**.
  Archived conversations and session filters are reachable from Search.
- **Header:** three controls—**Session menu**, **Workspace overview** and **Side panel**. Workspace overview lists
  Files, Changes, Terminal, Open in editor (using the editor chosen in Settings), Git actions and project scripts in
  one menu. Its Changes count follows the active message's checkpoint.
- **Side panel:** **Changes**, **Files**, **Git** and **Preview**.
- **Terminal drawer:** opens below the conversation (`Cmd/Ctrl-J`). Opening a terminal when no session is open creates
  an empty session without calling the model.
- **Branches and worktrees:** the branch chip beneath the composer switches or creates branches. Choosing **New
  worktree** on the start page creates an isolated branch and working tree under `~/.freehand/worktrees/` while
  keeping the conversation listed under its parent project. **Merge into…** in the Git menu merges the branch back;
  creating a pull request uses `gh` when installed, otherwise opens GitHub's compare page.
- **Settings:** one window grouped into General, Appearance, Shortcuts, Models, Context, Tools (MCP servers, Skills),
  Data (Usage, Workspaces, Trash) and Freehand (Advanced, About / Service health).

## Capabilities and boundaries

| Area | What it does and its boundaries |
|---|---|
| Worktrees | List, create and open isolated branches/folders, and remove clean worktrees. Dirty worktrees are never force-removed, and conversations are not copied automatically. |
| Git | Status, working-tree and staged diffs, per-file stage/unstage, commit, commit inspection, branch switch/create/merge/safe delete, remotes, fetch/pull/push and stash. Pull is fast-forward only; force push is not offered. |
| Merge conflicts | Displays Git's conflict state so you can resolve files in an editor and stage them. Not a built-in three-way merge editor. |
| Integrated terminal | Independent PTYs, multiple tabs, keyboard/paste, `Ctrl-C`, resize and exit status. Terminal output is never sent to the model automatically. |
| Diff review | Add file references, selected lines and review comments from Git or turn diffs into the composer draft; nothing is sent until you send it. |
| External editors | Open a file (at line) or folder with VS Code, Cursor, Windsurf or Zed CLIs when the chosen editor's CLI is installed. |
| Files and artifacts | Full project file tree and session data directory, modified filter, recent-modified sort, copy path, download, reveal/open in system app and Save As. |
| Inline preview | Images, Markdown (source or rendered), UTF-8 text, PDF (up to 30 MB) and CSV/TSV (up to 2 MB, first 1,000 rows × 100 columns). HTML and SVG are shown as source text and never executed. |
| Web preview | Connects to a local port you started in a terminal, with desktop/mobile widths and an open-in-browser link. Does not start servers automatically. |
| Project migration | Copy or move files from a **No project** workspace into a project folder. The original conversation and context remain unchanged; the target project starts a fresh conversation. |
| Storage and cleanup | Shows size, file count and owners (including empty chats, forks and Trash) for each workspace; only unreferenced directories can be removed. |
| Desktop packaging | Self-contained CLI bundling, macOS signing/notarization config, explicit release workflow and `electron-updater`; see [desktop/README.md](../desktop/README.md). |
| Startup and recovery | Automatically reconnects to the local service while keeping sessions intact; offers retry, CLI selection, data-folder access and backup-before-reset for invalid config files. |
| Drafts and preferences | Persisted in server-side SQLite rather than port-bound `localStorage` alone, saving draft text, completed attachments and UI preferences together. |
| Service health | Shows process status, version, disk, Git, draft storage status, copyable diagnostics, draft export and desktop service restart. |
| Connections | Named profiles with protocol, endpoint, key variable, private credential storage, gateways, retry/timeout limits, extra request parameters and environment policy. |
| Skills | Import, paste, edit, confirm replacement and remove user `SKILL.md` files. Manages user skills only and never runs install scripts. |
| Usage | Aggregates local session tokens and costs by model and period, with unknown-price indicators and custom budgets. Not a provider billing or subscription-balance API. |
| Activity | Lists running, failed/stopped and unread conversations with open, stop and mark-read actions. Never retries tasks automatically. |
| Trash and recovery | Lists deleted sessions, restores them, or permanently deletes them after typing the session ID. Deleting a conversation does not delete workspace files. |
| Personalization | English and Simplified Chinese interface labels, font size, font family, density and remappable shortcuts synced with the desktop menu. Model output, diagnostics and Git output are not translated. |

## Files and context boundaries

- **No-project workspaces are persistent:** each **No project** session has its own directory under
  `~/.freehand/workspaces/`. Deleting a conversation does not delete files in its workspace.
- **Copying vs. moving files:** **Copy to project** leaves the original files intact. **Move files** keeps the
  original conversation but empties its workspace, which can break older file links; moving is disabled while other
  sessions or Trash entries still reference the workspace. Neither action rewrites existing model context.
- **Worktrees:** worktrees share Git history while keeping working trees and indexes separate. Parallel conversations
  editing the same folder can still conflict; use a worktree for reliable isolation.
- **Git safety:** write operations use your Git configuration, identity, credentials and hooks. Diff reads disable
  external diff drivers and `textconv` filters, and pass paths literally. Remote operations run only when explicitly
  triggered. A timeout does not guarantee an operation did not finish—check Git status before retrying.
- **Symlink boundaries:** the file tree does not traverse symlinks outside the workspace, directory exports do not
  follow symlinks to external files, and exports never overwrite existing destinations.

## Undo and rewind safety

Completed turns in the browser and desktop interfaces record both start and end snapshots. Undo restores only the
files touched within that turn's interval and leaves other files untouched:

- If a file from that turn was modified afterwards, the undo is refused rather than partially overwriting changes.
- If another conversation overlapped in the same folder, one-click undo is refused because edits cannot be reliably
  attributed; use a worktree when working in parallel.
- Older snapshots without an end boundary are also refused.

Code rewind enforces the same safeguards; conversation-only rewind leaves files untouched. Directory snapshots cannot
identify arbitrary external editors or provide filesystem-level transactions. The terminal's snapshot interface keeps
its existing behaviour.

## Storage, terminal and preview isolation

- **UI state and drafts:** stored in `~/.freehand/workbench.sqlite3` (mode `0600`). Drafts merge per session key with
  sequence numbers so stale unload requests cannot overwrite newer edits. Attachments persist once read, with a 96 MB
  total cap for drafts and state. Failed saves warn explicitly and allow exporting drafts from Service health. The
  desktop app also keeps a `0600` write-ahead copy and replays unacknowledged edits after a service restart.
- **Integrated terminals:** terminals survive panel switches and window closes/reopens, and stop when the background
  service restarts (restarting the service is refused while a model turn is running). The built-in terminal renderer
  (`src/freehand/web/terminal.js`) supports 16/256/true colour, text attributes, cursor movement, scroll regions,
  line/character insert and delete, alternate screen, bracketed paste, application cursor keys, wide CJK characters
  and 3,000 lines of scrollback. Mouse reporting and terminal graphics protocols are not supported; use an external
  terminal for programs that require them. Terminal output never executes HTML or OSC clipboard sequences.
- **Local web preview:** uses a loopback hostname distinct from Freehand's own origin so Freehand's session cookie is
  never sent to your dev server. Freehand's own port is refused and top-level navigation from the iframe is blocked.
  Servers that send restrictive `CSP` or `X-Frame-Options` headers cannot be embedded—use **Open in browser** instead.
  Similarly, if browser policy blocks inline PDF rendering, download the file or open it in the default application.
