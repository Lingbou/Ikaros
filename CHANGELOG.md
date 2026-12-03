# Changelog

All notable changes to Freehand are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Linux x86_64 RPM desktop packages for installation with dnf on Fedora, built and published alongside AppImage and deb.

### Fixed
- Desktop updates explicitly discover preview/stable releases, retain postponed downloads, and validate macOS updates
  before stopping the local service. Unsigned Mac previews offer the matching official installer instead.
- Desktop publishing joins all native builds into one verified release draft with both Mac architectures in the update
  manifest, Linux AppImage/deb/RPM entries and desktop checksums, without overwriting existing releases.

## [0.1.1] - 2026-12-03

### Added
- README translations in Japanese, Korean, French and Spanish, next to the existing Simplified Chinese one. The English
  README remains the reference.
- PyPI package `freehand-ai` installation instructions and badge in the READMEs.

### Changed
- Fake API servers used by offline tests close promptly instead of waiting for the default half-second server poll.
- CI separates cross-platform core tests from sharded browser tests, gives documentation-only changes a quick path,
  reports one required result, and avoids rerunning the full suite during desktop packaging.

### Fixed
- Linux deb packaging supplies the required project homepage and maintainer metadata.
- Updating the background server tolerates an incomplete HTTP response from the exiting older process.
- Office attachments (`.docx`, `.xlsx`, `.pptx`) are no longer mistaken for text files; the desktop app sends their
  local file references. Failed or unsupported attachments stay visible and must be removed or reattached before
  sending.
- macOS CI preserves Chrome's application bundle and verifies renderer startup before running browser tests.
- CI routes imported and renamed browser fixtures to jobs with Chrome and math fonts, and diagnoses stalled tests.
- Terminal `/theme auto` follows appearance notifications where supported, and running it again rechecks the background.
  Theme changes repaint the conversation without losing the input draft or scroll position.
- Web settings now apply notification preference updates as soon as saving completes, even if Settings is closed before
  the request finishes.

## [0.1.0] - 2026-12-01

The first public release.

### Added
- An agent harness that leaves the decisions to the model: a runtime description of about 200 words, one `bash` tool
  whose timeout the model sets, and a transcript (`transcript.json`) the model edits to manage its own context. The
  model sees its context size, tokens, cost and elapsed time after every turn.
- Providers: ChatGPT sign-in (Plus or Pro), OpenAI, Anthropic, and OpenAI-compatible services and gateways, with
  presets for OpenRouter, Gemini, DeepSeek, Kimi, Qwen, Z.ai, MiniMax, xAI, Groq and Mistral; `freehand check` tests
  any of them.
- A terminal interface: streaming Markdown, interrupt and steering, sessions and resume, per-turn undo, model
  switching, cost and context display, and HTML export.
- Headless runs (`freehand -p`) with activity on stderr and the final summary on stdout.
- `freehand web`: the same sessions in a browser, with a workbench for files, changes, Git, worktrees, a terminal,
  bundled model brand icons, streamed reply images, and a web preview.
- A beta desktop app (Electron, identifier `com.microsoft.freehand`) around the browser interface, built from source
  (macOS Apple Silicon/Intel and Linux x64; Node 22.12 or later; native Windows coming soon).
- Skills, your own slash commands, `freehand mcp` for MCP servers reached from bash, and a `pre_bash` hook that can
  refuse a command.
- Folder trust: `AGENTS.md`, `CLAUDE.md` and project skills are loaded only in a folder you have trusted.
- Progress updates (on by default in interactive sessions, off in headless runs), optional fixed-threshold context
  compaction and optional next-question suggestions (off by default).
- Installation from GitHub source via `install.sh` and `freehand update` while PyPI publication is pending.
- English and Simplified Chinese READMEs (`README.md`, `README.zh-CN.md`) and third-party license notices
  (`THIRD_PARTY_NOTICES.md`).

### Security
- Freehand has no sandbox and no approval prompt: commands run with your permissions. See the
  [security model](docs/security.md), and [docs/container.md](docs/container.md) to run it in a container.
- Shared macOS/Linux tests, browser tests, Python 3.9 runtime checks, install checks, pinned workflow actions and
  desktop dependency audits gate PyPI and desktop releases.
