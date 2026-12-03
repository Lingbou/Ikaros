# Browser and desktop interface

The browser and desktop share the same interface. These controls are for the person using Freehand; they do not
add model tools, change messages, or introduce automatic agent workflows.

## Composer and appearance

- New installations open in **Dark**. **Settings → Appearance → Theme** still offers Light and System;
  an explicit choice is preserved, including on the first frame of the opening animation.
- **Enter** sends a message; while working it steers the current task (live where the service supports it,
  otherwise at the next model step). **Cmd-Enter** on macOS, **Ctrl-Enter** elsewhere queues a separate follow-up
  until the current turn finishes. When idle, either sends immediately. **Shift-Enter** inserts a new line.
  The shortcuts appear beside the composer. Queued text and images can be taken back before delivery;
  stopping or a failed turn returns unstarted follow-ups to the input.
- The new-conversation page uses the README's outlined handwritten tagline beneath a large Freehand logo.

## Files and code

- Clicking a file link, sent file attachment or local reply image opens the read-only side preview. Right-click a
  link, file tab or filename (or use **…**) for **Open with default app**, **Show in Finder** / **Show in folder**,
  **Download** and **Copy path**. On macOS, supported PDFs and images also offer **Open in Preview**.
- Compact file tabs and a breadcrumb leave the panel to the document; the full path stays in its tooltip/menu.
  PDFs fit the panel width with the native toolbar and thumbnails hidden. **… → Show PDF controls** brings back
  the browser's page/zoom/print controls. The folder icon returns to the file browser.
- Text/code use escaped source; Markdown can switch between
  **Source** and **Rendered**; PNG, JPEG, GIF and WebP use the existing image endpoint. HTML and SVG never run.
- Preview tabs preserve their individual view and scroll position. Arrow keys move between tabs. **Refresh** rereads
  a file after it changes; closing a tab does not delete the file. At most twelve previews are kept in page memory.
- Text previews accept UTF-8 up to 2 MB; supported images are limited to 4 MB. Unsupported documents, binary data,
  unreadable files and oversized files show an explanation. Use the existing native-open/download actions instead.
  The API retains the session working-directory, session-directory and temporary-directory boundaries.
- Each fenced code block has independent wrap and copy controls. Wrapping does not alter what is copied or sent.
  Copy feedback appears on the clicked control, including message copy buttons.

## Navigation and panels

- The sidebar starts with **New conversation**, **Search** (Cmd/Ctrl-K), and **Activity**, which counts the
  conversations working or finished since you looked and opens the list of them. Below come **Pinned** (every pinned
  conversation, from any project, once there is one), **Conversations** and **Projects**. Their headings stay in
  sight: one whose list is scrolled out of view waits at the top or bottom of the sidebar and scrolls to it when
  clicked; in its place, clicking a heading folds its list. Conversations is shown once there is one outside a
  project.
  Global Search also offers conversation filtering and archives. The version is in Settings → About.
- The header has three icons: **Session menu**, **Workspace overview**, and **Side panel**. Overview lists Files,
  Changes, Terminal, Open in the editor chosen in Settings (VS Code with its own mark), Git actions and a project
  scripts submenu in one menu. The web preview is a tab of the side panel.
  Session management stays in the first menu, with history, context, copy and export under More actions.
  Click an open menu's trigger again to close it. Side panels open immediately, including while changes load.
- Conversations and Projects each have one aligned add button, without extra hover controls. Global Search also
  provides Filter sessions and Archived conversations. Clicking the Settings backdrop dismisses Settings;
  clicks inside it and confirmations stacked above it keep the window open.
  Its live Changes count uses the current message's checkpoint, including after Undo.
  Terminal also opens with Cmd/Ctrl-J.
- The start page keeps the project picker, suggestions and composer together; the picker lists every project, the
  one in use ticked. During a conversation the composer returns to the bottom.
- The side panel's tabs (Changes, Files, Git, Preview) are a segmented control in its header; Activity opens from the
  sidebar. Opened from the header, the panel shows the tab last chosen while it has something to show (Preview only
  where a site was opened), else the conversation's changes, else its files. Empty tabs say what would be there.
  In Files, the folder is a path of steps; a row's ⋯ button (or a right-click) has its actions, and the ⋯ beside the
  path has the list's options and the folder's actions. A file opened from the list has a back button.
- Preview has a browser's bar: reload, the address (a local one only), panel or phone width, and open in your
  browser. The page fills the panel; until one is opened, the panel says how to start a dev server.
- A right-click on a session or project in the sidebar opens the same menu as its ⋯ button.
- Settings is one window with a sidebar of pages: General, Appearance, Shortcuts, Models, Context; Tools (MCP
  servers, Skills); Data (Usage, Workspaces, Trash); and Freehand (Advanced, About, with the service's health). Each
  page has a title and a line on what it is for; its settings are rows grouped into cards, a name on the left and
  the control on the right. Settings opens on General once a model is connected, on Models before. Small windows
  use a section picker above the content.

- **Conversations** lists sessions without a project directly, separate from **Projects**, which contains only
  folders and their sessions. Its **+** starts a conversation without selecting a folder. Archived conversations
  are reachable through Search. Pinning, search and **Show more** work in both lists. Workspace files are unchanged.

- **Cmd/Ctrl-K**, or **Search** in the sidebar, searches sessions, projects and existing interface actions.
  Use Up/Down and Enter to choose, Escape to close. Search includes conversation contents using the existing search
  API. The **Filter sessions** action opens the sidebar filter.
- **Back to latest** resumes following the conversation. **New content** means content arrived while you were
  reading above the bottom, not a count of streaming tokens.
- Drag the separator beside Sessions or Details to resize it. Focus a separator and use Left/Right for 20-pixel
  steps, Home/End for its limits, or double-click to reset. Widths are stored in this browser; narrow windows use
  overlays instead of squeezing all panels into columns.
- Changes supports **Side by side** and **Wrap long lines** (icons in the header), per-file folding and a current-file
  marker; **Undo these** sits beside the summary of what it would undo. Background
  refresh preserves folds and reading position. **Undo these** retains its existing confirmation and checkpoint
  behavior; previewing or rearranging the diff never changes files.
- While the model works, its Working line stays at the foot of the turn and what it says comes in above it, the
  words at an even pace; when the turn ends, that folds into the line, which heads the turn as Worked for…, and
  the answer glides into place under it.
- When **Settings → General → Progress updates** is enabled, bash requires a brief description, shown as the
  running status instead of Working and in Activity. It does not depend on reasoning summaries; the command and
  output are still available by expanding the work. The latest description stays through subsequent model calls,
  until another description or the turn ends; turns without descriptions keep the usual fallback.
- Web and desktop do not display intermediate reasoning summaries, either live or in historical work. Work uses
  bash descriptions instead. This does not disable model reasoning, change requests, or remove stored session data;
  the terminal's `/thinking` setting remains independent.
- Inside expanded work, each bash step uses its description as its title when available. Open the step to inspect
  the complete original command and its output. Described steps start collapsed, including while running; failed
  steps still open automatically. Older steps without descriptions continue to show the command as their title.
- Work does not show “Ran X commands” group headers or command totals after Working/Worked. Opening a turn
  goes directly to the readable steps; elapsed time remains visible.
- Working/Worked summaries include failed and stopped command counts even when collapsed. A stopped command is
  not counted as failed.

## Composer and model picker

- **Settings → General → Next question** optionally suggests your next message in grey after a reply. Off by
  default, with a cost warning: each suggestion is a separate model request. Only Tab or Right fills the editor,
  never sends. Clicking the hint only focuses the editor. Clearing the editor after accepting restores the same
  suggestion, without another request.
  Escape explicitly dismisses it; attachments and IME composition also dismiss it. Switching sessions preserves
  already-generated suggestions: returning restores the cached result without another model request. Results are
  cached per completed turn, including failures and cancellations;
  see [configuration](config.md#optional-next-question-suggestions-web-and-desktop).

- Images and text files attach their contents. Other desktop files (including spreadsheets and PDFs) appear as
  removable cards with a filename, type and size; macOS/Windows add a system thumbnail when available. They send
  a local file reference, not the thumbnail or binary contents. The full path is in the card's tooltip, not the
  editable message; hold Shift while dropping to insert the path as text instead. Browser-only drops of binary
  files still require placing the file in the project and mentioning it with **@**.
- Sent local-file references appear as filename/type pills above the message text, including older conversations
  and after a reload. Only standalone absolute file references are collapsed; prose, shell commands and code blocks
  stay as written. Copy and retry retain the original text/paths; editing and rewinding restore attachment controls.
- A pending content read blocks sending; remove its chip to cancel it. Native thumbnails never block sending.
  Attachments stay with their original draft when switching conversations and are restored after a reload.
- The model picker groups **Favorites**, **Recent** and **All models**. The star on a model's row (shown under the
  pointer, and always on a favorite) adds or removes it; Cmd/Ctrl-D does the same for the highlighted model. Recent
  choices and favorites are local browser preferences, not model configuration or additional API calls. Search,
  custom model names and reasoning effort remain available.
- A model's brand icon comes before its name in the composer and the picker. The icons and the index that says
  whose model a name is ship with Freehand (`model-icons.json`, written by `scripts/model-icons.py` from the
  [models.dev](https://models.dev) catalog and the [LobeHub icon set](https://github.com/lobehub/lobe-icons)), so
  nothing is fetched to draw them. A name the index does not know gets the icon of a brand word in it, or none.

## Interaction checks

Run the same UI gate as CI from the repository root:

```bash
FREEHAND_UI_ARTIFACTS=/tmp/freehand-ui/failures \
FREEHAND_UI_SCREENSHOTS=/tmp/freehand-ui/screenshots \
uv run pytest --require-browser -q \
  tests/test_browser_harness.py tests/test_web_*.py tests/test_desktop_*.py
```

Chrome/Chromium must be installed; `FREEHAND_CHROME` can name its executable. `--require-browser` fails early if
none is available, so skipped browser tests cannot silently pass this gate. Tests use an isolated Freehand home,
temporary projects and fake responses, never the person's chats, credentials or a real model API.

| Contract | Coverage |
| --- | --- |
| Menus | Same trigger toggles, one popup at a time, outside click, Escape restores focus, Tab dismisses |
| Keyboard | Arrows, Home/End and typeahead stay in the menu; drafts are unchanged; panel focus survives redraws |
| Overlays | Search Escape affects only Search; opening dialogs clears menus; Settings backdrop vs. inside clicks |
| Async panels | Immediate loading, retry after failure, late responses cannot reopen or replace another panel |
| Settings | Immediate loading, close during loading, failure/retry, superseded requests, external dialog closure |
| Terminal | Repeated opens, hide during list/start, switch during list/start, retry, input scoped to selected session |
| Suggestions | Delayed file suggestions after ordinary text, a slash command, Escape, or conversation switch |
| Send/stop | Late acknowledgements cannot restore finished spinners; Escape during shell startup is retained |
| Search | Async results cannot remove a pressed row between pointer down and click |
| Sidebar | Hidden controls excluded from Tab; Escape closes the top overlay; native shortcuts respect modals |
| Layout | Three header buttons, compact first-level menus, aligned sidebar controls, narrow widths, both themes |
| Sequences | A fixed seed combines 42 real pointer/keyboard actions and checks popup, panel and draft invariants |
| Daily journey | Draft + attachment → tools/settings → other chat → new draft → original chat → terminal → reload |

`browser_ui.py` sends actual browser input and checks whether a control is hit-testable; a covered or hidden button
cannot pass just because calling its JavaScript `.click()` would work. New menus should join the common parameterized
contracts instead of only getting a test of their action handler. Slow requests use controlled promises,
not timing guesses.

The dedicated `ui` CI job installs a browser, runs these suites and uploads its report, light/dark review images,
and failure screenshots with operation/focus metadata. Screenshots contain test fixtures only. Startup failures stop
the job; they are not retried until green. State failures are captured before closing the test browser when possible.

Screenshots are review artifacts, not automatic pixel comparisons. Geometry and interaction assertions catch mechanical
regressions; visual review still checks hierarchy, menu density, hover surprises, labels and empty/loading/error states.
For UI changes, inspect the menu, Settings, preview and narrow-window images, then walk through opening a conversation,
using workspace tools, switching panels and returning to the draft. Once an expectation is agreed, make it an assertion.
