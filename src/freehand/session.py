"""Sessions on disk, user settings, and the context the first message carries (environment, AGENTS.md).

A session is a runtime directory under $FREEHAND_HOME/sessions/<id>/ with the runtime's usual layout (prompt.md,
config.json, transcript.json, log/, .state/) plus session.json (cwd, created, mode).
"""
from __future__ import annotations

import contextlib
import json
import os
import platform
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment]

from freehand.runtime import auth, providers
from freehand.runtime.agent import DEFAULT_CONFIG, base_model

PROMPT = Path(__file__).resolve().parent / "prompt.md"
DEFAULT_MODEL = "gpt-6.1-sol"
DEFAULT_MODELS = {providers.RESPONSES: DEFAULT_MODEL, providers.ANTHROPIC: "claude-opus-5-5", providers.CHAT: None}
DEFAULT_CATALOG_URL = "https://models.dev/api.json"
# Appended to the system prompt in web and desktop sessions only, the interfaces that render Markdown images; the
# terminal interface and headless runs keep prompt.md as the paper gives it.
DISPLAY_NOTE = ("\n## Displaying images\n\n"
                "In the web and desktop interfaces, show a local image in your reply with "
                "`![description](path/to/image.png)`.\n"
                "Paths can be absolute or relative to the working directory. Images must be in the working directory, "
                "session directory,\n"
                "or system temporary directory. Adding an image to your transcript lets you inspect it; it does not "
                "display it in your\nreply.\n")
# Appended to the system prompt in interactive sessions only; headless runs use prompt.md unchanged.
INTERACTIVE_NOTE = ("\nThis is an interactive session with a person. A reply without a tool call ends your turn and is "
                    "shown to them; their next message continues the session.\n")
USER_SETTINGS = ("model", "reasoning_effort", "api_base", "auth", "api_key_env", "bash_timeout_s", "request_extra",
                 "shell_environment_policy", "retry_budget_s", "request_max_retries", "stream_max_retries",
                 "unbounded_connection_retries", "stream_idle_timeout_ms", "compaction", "progress_updates",
                 "next_question",
                 "context_window", "max_output_tokens", "model_options")
RETRY_BUDGET_S = None
PROVIDER_SETTINGS = ("model", "api_base", "auth", "api_key_env", "request_extra", "context_window",
                     "max_output_tokens", "model_options")
PROJECT_FILES = ("AGENTS.md", "CLAUDE.md")     # per directory, the first that exists
# Context windows reported by GET /v1/models on the ChatGPT plan, 2026-10-11; the cache in models.json is preferred.
# Built-in service presets for `freehand login <service>` (label, provider, api_key_env, api_base, default_model).
SERVICES: dict[str, dict[str, Any]] = {
    "openai": {"label": "OpenAI", "provider": providers.RESPONSES, "api_key_env": "OPENAI_API_KEY"},
    "anthropic": {"label": "Anthropic", "provider": providers.ANTHROPIC, "api_key_env": "ANTHROPIC_API_KEY"},
    "openrouter": {"label": "OpenRouter", "provider": providers.CHAT, "api_key_env": "OPENROUTER_API_KEY",
                   "api_base": "https://openrouter.ai/api/v1", "model": "anthropic/claude-opus-5.5"},
    "gemini": {"label": "Google Gemini", "provider": providers.CHAT, "api_key_env": "GEMINI_API_KEY",
               "api_base": "https://generativelanguage.googleapis.com/v1beta/openai",
               "model": "gemini-4-neon"},
    "deepseek": {"label": "DeepSeek", "provider": providers.CHAT, "api_key_env": "DEEPSEEK_API_KEY",
                 "api_base": "https://api.deepseek.com/v1", "model": "deepseek-v4-pro"},
    "kimi": {"label": "Moonshot Kimi", "provider": providers.CHAT, "api_key_env": "MOONSHOT_API_KEY",
             "api_base": "https://api.moonshot.ai/v1", "model": "kimi-k3.1-pro"},
    "kimi-cn": {"label": "Moonshot Kimi (CN)", "provider": providers.CHAT, "api_key_env": "MOONSHOT_API_KEY",
                "api_base": "https://api.moonshot.cn/v1", "model": "kimi-k3.1-pro"},
    "qwen": {"label": "Alibaba Qwen", "provider": providers.CHAT, "api_key_env": "DASHSCOPE_API_KEY",
             "api_base": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "model": "qwen3.8-max"},
    "qwen-cn": {"label": "Alibaba Qwen (CN)", "provider": providers.CHAT, "api_key_env": "DASHSCOPE_API_KEY",
                "api_base": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen3.8-max"},
    "zai": {"label": "Z.ai GLM", "provider": providers.CHAT, "api_key_env": "ZAI_API_KEY",
            "api_base": "https://api.z.ai/api/paas/v4", "model": "glm-5.3"},
    "zhipu": {"label": "Zhipu GLM (CN)", "provider": providers.CHAT, "api_key_env": "ZHIPU_API_KEY",
              "api_base": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-5.3"},
    "minimax": {"label": "MiniMax", "provider": providers.CHAT, "api_key_env": "MINIMAX_API_KEY",
                "api_base": "https://api.minimax.io/v1", "model": "MiniMax-M3"},
    "minimax-cn": {"label": "MiniMax (CN)", "provider": providers.CHAT, "api_key_env": "MINIMAX_API_KEY",
                   "api_base": "https://api.minimax.cn/v1", "model": "MiniMax-M3"},
    "xai": {"label": "xAI", "provider": providers.CHAT, "api_key_env": "XAI_API_KEY",
            "api_base": "https://api.x.ai/v1", "model": "grok-4.7"},
    "groq": {"label": "Groq", "provider": providers.CHAT, "api_key_env": "GROQ_API_KEY",
             "api_base": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-120b"},
    "mistral": {"label": "Mistral", "provider": providers.CHAT, "api_key_env": "MISTRAL_API_KEY",
                "api_base": "https://api.mistral.ai/v1", "model": "mistral-large-4"},
}
# Context windows reported by GET /v1/models on the ChatGPT plan, 2026-10-11; the cache in models.json is preferred.
CONTEXT_WINDOWS = {"gpt-6.2-astra": 1050000, "gpt-6.2-sol": 1050000, "gpt-6.1-terra": 1050000,
                   "gpt-6.1-sol": 500000, "gpt-6-astra": 272000, "gpt-6-sol": 272000, "gpt-6-luna": 272000,
                   "gpt-5.6-sol": 272000, "gpt-5.6-terra": 272000, "gpt-5.6-luna": 272000,
                   # Anthropic documented model context windows, 2026-11
                   "claude-fable-5-2": 1000000, "claude-fable-5-1": 1000000, "claude-fable-5": 1000000,
                   "claude-opus-5-5": 1000000,
                   "claude-opus-5": 1000000, "claude-opus-4-8": 1000000, "claude-opus-4-7": 1000000,
                   "claude-opus-4-6": 1000000, "claude-sonnet-4-6": 1000000, "claude-sonnet-5-5": 1000000,
                   "claude-sonnet-5": 1000000, "claude-haiku-5-5": 1000000, "claude-haiku-4-5": 200000,
                   "claude-sonnet-4-5": 200000, "claude-opus-4-5": 200000,
                   # Mainstream third-party models when GET /models omits a context window.
                   "gemini-4-neon": 1048576, "gemini-4-hydrogen": 1048576, "gemini-4-carbon": 1048576,
                   "gemini-4-argon": 1048576, "gemini-3.8-flash": 1048576, "gemini-3.1-pro-preview": 1048576,
                   "gemini-2.5-pro": 1048576, "gemini-2.5-flash": 1048576,
                   "deepseek-v4-pro": 1048576, "deepseek-v4.1-flash": 1048576, "deepseek-v4-flash": 1048576,
                   "deepseek-chat": 128000, "deepseek-reasoner": 128000,
                   "kimi-k3.1-pro": 1048576, "kimi-k3": 1048576, "kimi-k2.7-code": 262144, "kimi-k2.6": 262144,
                   "qwen4-max": 1000000, "qwen3.8-max": 1000000, "qwen3.8-flash": 1000000,
                   "glm-5.3": 1048576, "glm-5.3-flash": 1048576, "glm-5": 200000, "glm-4.7": 200000,
                   "MiniMax-M3": 1000000, "MiniMax-M3.1-Flash": 1048576, "minimax-m3": 1000000,
                   "minimax-m3.1-flash": 1048576, "mistral-large-4": 1048576, "mistral-large-4-0": 1048576,
                   "devstral-2512": 262144, "gpt-oss-120b": 131072,
                   "grok-4.7": 500000, "grok-4.6": 500000, "grok-4.5": 500000, "grok-4": 256000}
MODELS_TTL_S = 24 * 3600


def sessions_dir() -> Path:
    return auth.home() / "sessions"


class SettingsError(ValueError):
    """config.json is there but cannot be used; the message says where and why."""


def settings_path() -> Path:
    return auth.home() / "config.json"


def read_settings() -> dict[str, Any]:
    """The person's settings; {} when there is no file. A file that is not a JSON object raises SettingsError, so
    that nothing goes on as if the settings were the defaults (and nothing writes over what is in the file)."""
    path = settings_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        raise SettingsError(f"{path} cannot be read ({exc}).") from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SettingsError(f"{path} is not valid JSON (line {exc.lineno}, column {exc.colno}: {exc.msg}). Fix it, or "
                            "move the file away to start from the defaults.") from None
    if not isinstance(data, dict):
        raise SettingsError(f"{path} must hold a JSON object ({{...}}), not {type(data).__name__}. Fix it, or move "
                            "the file away to start from the defaults.")
    from freehand.runtime.compaction import validate
    try:
        validate(data.get("compaction"))
    except ValueError as exc:
        raise SettingsError(f"{path}: {exc}") from None
    return data


def load_settings() -> dict[str, Any]:
    """The settings, or {} when the file cannot be used: the command line refuses to start with such a file
    (cli.main), so this only happens when it breaks while a session is open."""
    try:
        return read_settings()
    except SettingsError:
        return {}


def gateway() -> dict[str, Any] | None:
    """The "gateway" setting: one service that serves GPT through the Responses API and Claude through the Messages
    API with one key (such as LiteLLM), e.g. {"api_base": "http://127.0.0.1:4000/v1", "api_key_env": "..."}.
    With it, the model's name picks the API, for new sessions and for /model."""
    gw = load_settings().get("gateway")
    return gw if isinstance(gw, dict) and gw.get("api_base") else None


def gateway_route(model: str, gw: dict[str, Any]) -> dict[str, Any]:
    """Provider settings for *model* through the gateway: Claude models (a name containing "claude-") take the
    Messages API at the base without /v1 (the SDK adds it), or at gw["anthropic_api_base"]; Gemini models (a name
    containing "gemini-") Chat Completions at the base, since some gateways serve them only there; the rest the
    Responses API. gw["accounts"] (prefix -> account) goes along: the runtime pins those models to that account."""
    base = str(gw["api_base"]).rstrip("/")
    route = {"api_key_env": gw.get("api_key_env"), "auth": "api_key", "accounts": gw.get("accounts")}
    if "claude-" in model:
        return {"provider": providers.ANTHROPIC, **route,
                "api_base": gw.get("anthropic_api_base") or (base[:-3] if base.endswith("/v1") else base)}
    if "gemini-" in model:
        return {"provider": providers.CHAT, "api_base": base, **route}
    return {"provider": providers.RESPONSES, "api_base": base, **route}


@contextlib.contextmanager
def _settings_lock() -> Iterator[None]:
    """Serialize config.json / models.json read-modify-write across concurrent CLI and Web processes."""
    home = auth.home()
    home.mkdir(parents=True, exist_ok=True)
    with open(home / "config.lock", "a+") as f:
        if fcntl:
            fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl:
                fcntl.flock(f, fcntl.LOCK_UN)


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def write_settings(data: dict[str, Any]) -> None:
    """Through a temporary file, so that an interrupted write leaves the old settings."""
    _atomic_write_json(settings_path(), data)


CONNECTION_SETTINGS = ("provider", "gateway", "reasoning_effort", *PROVIDER_SETTINGS)


def sync_connection(data: dict[str, Any]) -> None:
    """Keep the active profile in step with older CLI and Advanced settings writers."""
    cid = data.get("active_connection")
    profiles = data.get("connections", {})
    if cid and isinstance(profiles, dict) and isinstance(profiles.get(cid), dict):
        profiles[cid]["config"] = {k: data[k] for k in CONNECTION_SETTINGS if k in data}


def model_changes(config: dict[str, Any], model: str) -> dict[str, Any]:
    """Only explicitly configured per-model options override connection defaults."""
    options = config.get("model_options") or {}
    if not options:
        window = (config.get("model_defaults") or {}).get("context_window")
        return {"context_window": window or context_window(model)}
    defaults = config.get("model_defaults") or {}
    changed = {k: defaults.get(k) for k in ("context_window", "max_output_tokens", "request_extra")}
    changed["reasoning_effort"] = defaults.get("reasoning_effort", DEFAULT_CONFIG["reasoning_effort"])
    changed.update({k: v for k, v in (options.get(model) or {}).items() if v is not None})
    if not changed.get("context_window"):
        changed["context_window"] = context_window(model)
    return changed


def save_setting(key: str, value: Any) -> None:
    """Set one key. Raises SettingsError rather than replace a file it could not read."""
    with _settings_lock():
        data = read_settings()
        data[key] = value
        sync_connection(data)
        write_settings(data)


def save_session_setting(config: dict[str, Any], key: str, value: Any) -> None:
    """A model selected in an older connection must not overwrite a different new-session default."""
    with _settings_lock():
        data = read_settings()
        if data.get("active_connection") and config.get("connection_id") != data["active_connection"]:
            return
        if config.get("gateway") != data.get("gateway"):
            return
        if not config.get("gateway"):
            from freehand.connections import identity
            if identity(config) != identity(data):
                return
        data[key] = value
        sync_connection(data)
        write_settings(data)


def set_default_provider(name: str, extra: dict[str, Any] | None = None) -> list[str]:
    """Make *name* the provider of new sessions (with optional preset keys like api_base / api_key_env / model).
    Prior connections are retained as profiles; removed active keys are returned for the CLI notice."""
    from freehand import connections
    with _settings_lock():
        data = read_settings()
        updated, dropped = connections.switch_provider(data, name, extra or {})
        write_settings(updated)
        return dropped


def credentials_problem(cfg: dict[str, Any]) -> str | None:
    """Why a session with this config has nothing to sign its requests with, in words for the person. None when it
    has, and for any service but the two public ones: a gateway or a local server may need no key at all."""
    name = str(cfg.get("provider") or providers.RESPONSES)
    prov = providers.get(name)
    mode = str(cfg.get("auth") or "auto")
    env = str(cfg.get("api_key_env") or prov.api_key_env)
    if mode == "none" or name == providers.CHAT:
        return None
    if str(cfg.get("api_base") or prov.api_base).rstrip("/") != prov.api_base.rstrip("/"):
        return None
    if name == providers.RESPONSES and mode in ("auto", "chatgpt") and auth.Store().has_login():
        return None                         # (only OpenAI's own address gets the sign-in: agent.plan_signs)
    if mode in ("auto", "api_key") and providers.api_key(env):
        return None
    if name == providers.ANTHROPIC:
        return (f"No Anthropic API key. Save one with `freehand login anthropic`, or set {env}.\n"
                "(Claude subscriptions cannot be used; Claude models need an API key.)")
    if mode == "chatgpt":
        return "Not signed in with ChatGPT. Run `freehand login`."
    return ("Not signed in. One of these sets Freehand up:\n"
            "  freehand login             sign in with ChatGPT (uses your Plus or Pro plan)\n"
            f"  freehand login openai      save an OpenAI API key (or set {env})\n"
            "  freehand login anthropic   save an Anthropic API key and use Claude models")


def models_cache() -> dict[str, Any]:
    try:
        data = json.loads((auth.home() / "models.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def refresh_models(token: str, api_base: str, provider: str = providers.RESPONSES) -> list[dict[str, Any]]:
    """Fetch the model list with its metadata (context windows) and cache it in $FREEHAND_HOME/models.json."""
    if provider == providers.ANTHROPIC:
        client = providers.anthropic_client(token, api_base, max_retries=1)
        models = [{"slug": m.id, "display_name": m.display_name, "context_window": m.max_input_tokens,
                   "visibility": "list"} for m in client.models.list()]
    else:
        data = auth.get_json(f"{api_base.rstrip('/')}/models", token)
        models = data.get("models") or [
            {"slug": m.get("id"), "display_name": m.get("name") or m.get("display_name"),
             "context_window": (m.get("context_window") or m.get("context_length") or m.get("max_model_len")
                                or m.get("input_token_limit") or (m.get("top_provider") or {}).get("context_length"))}
            for m in data.get("data") or [] if isinstance(m, dict)
        ]
    with _settings_lock():
        known = models_cache().get("models") or {}         # one cache for every provider: keep the others' entries
        for m in models:
            if not m.get("slug"):
                continue
            prev = known.get(m["slug"]) if isinstance(known.get(m["slug"]), dict) else {}
            merged = {**prev, **{k: m.get(k) for k in ("display_name", "context_window", "visibility",
                                                       "input_modalities") if m.get(k) is not None}}
            known[m["slug"]] = merged
        cache = {"fetched": time.time(), "models": known}
        _atomic_write_json(auth.home() / "models.json", cache)
    return models


def sync_catalog(url: str | None = None, timeout: float = 15.0) -> int:
    """Sync model context windows and per-token pricing from an external JSON catalog (default: models.dev/api.json)
    into models.json. Returns how many model entries were updated; returns 0 if catalog sync is disabled."""
    settings = load_settings()
    target = url if url is not None else settings.get("model_catalog_url", DEFAULT_CATALOG_URL)
    if not target:
        return 0
    raw = auth.get_json(str(target), timeout=timeout)
    if not isinstance(raw, dict):
        return 0
    updates: dict[str, dict[str, Any]] = {}
    for prov in raw.values():
        models = prov.get("models") if isinstance(prov, dict) else None
        if not isinstance(models, dict):
            continue
        for slug, info in models.items():
            if not isinstance(info, dict):
                continue
            entry: dict[str, Any] = {}
            if info.get("name"):
                entry["display_name"] = str(info["name"])
            ctx = (info.get("limit") or {}).get("context") if isinstance(info.get("limit"), dict) else None
            if isinstance(ctx, (int, float)) and ctx > 0:
                entry["context_window"] = int(ctx)
            cost = info.get("cost") if isinstance(info.get("cost"), dict) else None
            if cost and isinstance(cost.get("input"), (int, float)) and isinstance(cost.get("output"), (int, float)):
                inp = float(cost["input"]) / 1e6
                out = float(cost["output"]) / 1e6
                cr = float(cost.get("cache_read") if isinstance(cost.get("cache_read"), (int, float)) else 0.0) / 1e6
                cw_raw = cost.get("cache_write")
                cw = float(cw_raw) / 1e6 if isinstance(cw_raw, (int, float)) else inp
                entry["pricing"] = {"input": inp, "cached_input": cr, "cache_write": cw, "output": out}
            if entry:
                for key in dict.fromkeys((str(slug), str(slug).rsplit("/", 1)[-1])):
                    updates[key] = entry
    if not updates:
        return 0
    with _settings_lock():
        cache = models_cache()
        known = cache.get("models") if isinstance(cache.get("models"), dict) else {}
        for slug, entry in updates.items():
            prev = known.get(slug) if isinstance(known.get(slug), dict) else {}
            known[slug] = {**prev, **entry}
        _atomic_write_json(auth.home() / "models.json", {"fetched": time.time(), "catalog_synced": time.time(),
                                                          "models": known})
    return len(updates)


def models_stale() -> bool:
    return time.time() - float(models_cache().get("fetched") or 0) > MODELS_TTL_S


def context_window(model: str) -> int | None:
    cached = (models_cache().get("models") or {}).get(model) or {}
    bm = base_model(model)
    return (cached.get("context_window") or CONTEXT_WINDOWS.get(model)
            or CONTEXT_WINDOWS.get(bm) or CONTEXT_WINDOWS.get(bm.lower()))


def new_config(cwd: Path, *, interactive: bool, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """The config.json a session started in *cwd* now would get: the settings, the gateway's route, the overrides."""
    settings = load_settings()
    gw = settings.get("gateway")
    gw = gw if isinstance(gw, dict) and gw.get("api_base") else None
    if (overrides or {}).get("provider"):
        gw = None
    route = None
    if gw:
        model = str((overrides or {}).get("model") or settings.get("model") or DEFAULT_MODEL)
        route = {"model": model, **gateway_route(model, gw)}
    name = ((route or {}).get("provider") or (overrides or {}).get("provider")
            or settings.get("provider") or providers.RESPONSES)
    prov = providers.get(name)
    config: dict[str, Any] = {"provider": name, "model": DEFAULT_MODELS.get(name),
                              "reasoning_effort": DEFAULT_CONFIG["reasoning_effort"], "workdir": str(cwd),
                              "auth": "auto",
                              "api_key_env": prov.api_key_env, "retry_budget_s": RETRY_BUDGET_S}
    if prov.api_base:
        config["api_base"] = prov.api_base
    same = bool(route) or (settings.get("provider") or providers.RESPONSES) == name
    config.update({k: v for k, v in settings.items() if k in USER_SETTINGS and (same or k not in PROVIDER_SETTINGS)})
    config.update(route or {})
    if interactive:
        config.update(max_turns=None, reasoning_summary="auto")   # no turn cap: the person can interrupt any time
        # Someone is watching: tell them what is happening unless they said no. Headless runs keep the runtime's off.
        config.setdefault("progress_updates", True)
    config["gateway"] = gw
    config["connection_id"] = settings.get("active_connection") or "current"
    config["model_defaults"] = {k: (overrides or {}).get(k, config.get(k)) for k in
                                ("reasoning_effort", "context_window", "max_output_tokens", "request_extra")}
    model = str((overrides or {}).get("model") or config.get("model") or "")
    config.update(model_changes(config, model))
    config.update(overrides or {})
    config.setdefault("context_window", context_window(str(config["model"])) if config.get("model") else None)
    return config


def create(cwd: Path | None, *, interactive: bool, overrides: dict[str, Any] | None = None,
           project: bool = True, worktree: dict[str, Any] | None = None, web: bool = False) -> Path:
    sid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    d = sessions_dir() / sid
    d.mkdir(parents=True)
    if cwd is None:
        project = False
        # Outside the session: trashing its conversation must not remove files a branch still works on.
        cwd = (auth.home() / "workspaces" / sid).resolve()
        cwd.mkdir(parents=True)
    prompt = PROMPT.read_text(encoding="utf-8")
    prompt += DISPLAY_NOTE if web else ""
    (d / "prompt.md").write_text(prompt + (INTERACTIVE_NOTE if interactive else ""), encoding="utf-8")
    config = new_config(cwd, interactive=interactive, overrides=overrides)
    # Decided once, when the session starts: a folder the person has not said they trust keeps its AGENTS.md and
    # project skills out of the context, wherever the session was started from.
    # a worktree of a project (its own branch and folder) is trusted as the project's main folder is
    trusted_in = Path(worktree["project"]) if worktree else cwd
    config.setdefault("project_instructions", trust(trusted_in) is True if project else False)
    if not project:
        config.update(workdir=str(cwd), project_instructions=False)
    (d / "config.json").write_text(json.dumps(config, indent=1) + "\n", encoding="utf-8")
    info = {"id": sid, "cwd": str(cwd), "project": str(cwd) if project else None,
            "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "interactive": interactive}
    if worktree and project:
        info.update(project=str(worktree["project"]), worktree={k: str(worktree.get(k) or "")
                                                                 for k in ("branch", "base")})
    (d / "session.json").write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    return d


def project_path(info: dict[str, Any]) -> str | None:
    """The selected folder, not the working directory; older sessions were always started in a project."""
    return info.get("project", info.get("cwd"))


def info(d: Path) -> dict[str, Any]:
    try:
        data = json.loads((d / "session.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    try:
        meta = json.loads((d / ".state" / "meta.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        meta = {}
    data["turns"] = meta.get("turn", 0)
    data["updated"] = (d / ".state" / "meta.json").stat().st_mtime if meta else (d / "session.json").stat().st_mtime
    # when the person last sent a message: what lists are ordered by, so a session does not move while it works
    try:
        records = json.loads((d / "messages.json").read_text(encoding="utf-8"))
        data["asked"] = float(records[-1]["time"]) if records else 0.0
        data["has_messages"] = bool(records)
    except (FileNotFoundError, ValueError, KeyError, TypeError, IndexError):
        data["asked"], data["has_messages"] = 0.0, False
    data["asked"] = data["asked"] or data["updated"]
    data["title"] = data.get("title") or first_user_text(d)
    data["path"] = d
    data["meta"] = meta
    return data


def first_user_text(d: Path) -> str:
    """The person's first words in the session, without the context block that precedes them."""
    try:
        items = json.loads((d / "transcript.json").read_text(encoding="utf-8"))["items"]
    except (FileNotFoundError, ValueError, KeyError):
        return ""
    for it in items:
        if it.get("role") == "user":
            content = it.get("content") or []
            # Chat Completions keeps a message without images as a bare string, the other APIs as a list of parts
            text = content if isinstance(content, str) else "".join(
                c.get("text", "") for c in content if isinstance(c, dict))
            return clip_title(text.rsplit("</context>", 1)[-1].strip().splitlines()[0]) if text.strip() else ""
    return ""


def clip_title(line: str, limit: int = 80) -> str:
    """A first line too long to be a title, ended at a word with an ellipsis: cut mid-word, it reads as a fault."""
    if len(line) <= limit:
        return line
    cut = line[:limit - 1]
    space = cut.rfind(" ")
    if space > limit // 2:                            # text without spaces (Chinese, a path) is cut where it is
        cut = cut[:space]
    return cut.rstrip(" ,;:-") + "…"


def all_sessions() -> list[dict[str, Any]]:
    """Every session the person has sent a message in, or that has run a model call; the one they wrote to last
    first."""
    root = sessions_dir()
    if not root.is_dir():
        return []
    found = [info(d) for d in root.iterdir() if d.is_dir() and (d / "session.json").exists()]
    return sorted((s for s in found if s.get("turns") or s.get("has_messages")), key=lambda s: s["asked"],
                  reverse=True)


def find(prefix: str) -> Path | None:
    root = sessions_dir()
    matches = [d for d in root.iterdir() if d.is_dir() and d.name.startswith(prefix)] if root.is_dir() else []
    return matches[0] if len(matches) == 1 else None


def fork(d: Path, items: list[dict[str, Any]] | None = None, messages: list[dict[str, Any]] | None = None,
         rewind_users: int | None = None) -> Path:
    """A new session in *d*'s folder holding its conversation: the transcript (or *items*, the part of it kept),
    the journal it is shown from (with a rewind of every message from number *rewind_users* on), the message
    records (or *messages*), the images and the file snapshots; titled "… (branch)". *d* is left as it is, and so
    are the files in the folder: both sessions work on them. (/fork in the terminal, `--resume ID --fork`.)"""
    import shutil

    from freehand.runtime.agent import Agent
    if items is None:
        try:
            items = json.loads((d / "transcript.json").read_text(encoding="utf-8"))["items"]
        except (FileNotFoundError, ValueError, KeyError):
            items = []
    src = info(d)
    new = create(Path(src.get("cwd") or Path.cwd()), interactive=bool(src.get("interactive", True)),
                 project=project_path(src) is not None)
    for name in ("config.json", "prompt.md", "snapshots.json"):
        if (d / name).exists():
            shutil.copy2(d / name, new / name)
    for name in ("images", "snapshots.git"):
        if (d / name).is_dir():
            shutil.copytree(d / name, new / name)
    (new / "log").mkdir(exist_ok=True)
    if (d / "log" / "journal.jsonl").exists():
        shutil.copy2(d / "log" / "journal.jsonl", new / "log" / "journal.jsonl")
    meta = {}
    try:
        meta = json.loads((d / ".state" / "meta.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        pass
    if rewind_users is not None:                    # what came after, taken back as a rewind takes it back
        with open(new / "log" / "journal.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": round(time.time(), 3), "turn": meta.get("turn", 0), "kind": "rewind",
                                "users": rewind_users}) + "\n")
    if messages is None:
        try:
            messages = json.loads((d / "messages.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            messages = []
    (new / "messages.json").write_text(json.dumps(messages, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (new / ".state").mkdir(exist_ok=True)
    meta = {**meta, "status": "idle", "finish_summary": None}
    (new / ".state" / "meta.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    copy = Agent(new)                               # writes the transcript with its hash and last good copy
    copy.log_to_stderr = False
    copy.start()
    copy.items = list(items)
    copy.save_transcript()
    copy.save_meta()
    title = src.get("title") or "Untitled"
    set_title(new, title if title.endswith("(branch)") else f"{title} (branch)")
    return new


def trash(d: Path) -> Path:
    """Take a session out of every list by moving it to trash/ under Freehand's home (as the web's delete does):
    not deleted, so a mistake can be undone by moving it back. Refused while a turn runs in it elsewhere."""
    import fcntl
    import shutil
    lock = d / ".state" / "session.lock"
    if lock.exists():
        with open(lock, "a+") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("the model is working in that session in another Freehand; stop it there "
                                   "first") from None
            fcntl.flock(f, fcntl.LOCK_UN)
    target = auth.home() / "trash" / d.name
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target = target.with_name(f"{d.name}-{int(time.time())}")
    shutil.move(str(d), str(target))
    return target


def set_title(d: Path, title: str) -> None:
    path = d / "session.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["title"] = title
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")


TITLE_PROMPT = ("You name conversations. Given the start of one, reply with a title for it and nothing else: at most "
                "six words, in the language the person writes in, without quotes, Markdown or a full stop. Do not "
                "call a tool.")


def auto_titles() -> bool:
    return load_settings().get("session_titles", "auto") != "off"


def auto_title(d: Path) -> str | None:
    """Name a session after its first exchange, with one small call to its own model, and keep the name. Nothing is
    done when the person named it already, or when the call fails: the first line of their message stays the name.
    The model of the session never sees this call, and its tokens are not in the session's cost."""
    import tempfile

    from freehand import export
    from freehand.runtime.agent import Agent
    if json.loads((d / "session.json").read_text(encoding="utf-8")).get("title"):
        return None
    entries = list(export.timeline(d))
    asked = next((e["text"] for e in entries if e["kind"] == "user" and not e.get("queued")), "").strip()
    said = next((e["text"] for e in entries if e["kind"] == "assistant"), "").strip()
    if not asked:
        return None
    cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="freehand-title-") as td:
        h = Path(td) / "title"
        h.mkdir()
        cfg.update({"workdir": td, "reasoning_effort": "low", "max_turns": 1, "status_line": False,
                    "progress_updates": False})
        (h / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        (h / "prompt.md").write_text(TITLE_PROMPT, encoding="utf-8")
        agent = Agent(h)
        agent.log_to_stderr = False
        try:
            agent.start()
            text = f"The person wrote:\n{asked[:2000]}" + (f"\n\nThe reply began:\n{said[:1000]}" if said else "")
            agent.items = [agent.provider.user([{"type": "input_text", "text": text}])]
            _, calls, reply = agent.provider.digest(agent.call_model(), False)
        except Exception:  # noqa: BLE001  -- a name is a nicety: any failure leaves the session as it was
            return None
    title = clean_title(reply)
    if not title or calls or json.loads((d / "session.json").read_text(encoding="utf-8")).get("title"):
        return None                                   # named by the person meanwhile: theirs stays
    set_title(d, title)
    return title


def clean_title(reply: str) -> str:
    line = next((x for x in (reply or "").strip().splitlines() if x.strip()), "")
    for _ in range(2):                                # **Title: "x"**: the wrapping, the label, the wrapping again
        line = line.strip().lstrip("#").strip().strip("*_`\"'“”‘’「」『』").strip()
        line = re.sub(r"^(title|标题)\s*[:：]\s*", "", line, flags=re.I)
    return line.rstrip(".。!！").strip()[:80]


def export_markdown(d: Path, max_output_lines: int = 60) -> str:
    """The whole session as Markdown, from its journal: every message, command, output, patch and context edit,
    including what the model later removed from its own context."""
    s = info(d)
    meta = s.get("meta") or {}
    cfg: dict[str, Any] = {}
    try:
        cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        pass
    out = [f"# {s.get('title') or d.name}", "",
           f"Freehand session `{d.name}` · {s.get('cwd')} · {cfg.get('provider', 'openai-responses')} "
           f"{cfg.get('model')} · started {s.get('created')}", ""]
    fence = "````"
    from freehand import export
    known = export._known_calls(d)
    try:
        lines = (d / "log" / "journal.jsonl").read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []
    for raw in lines:
        try:
            ev = json.loads(raw)
        except ValueError:
            continue
        kind = ev.get("kind")
        if kind == "user" and not ev.get("context_only"):
            text = export.user_text(str(ev.get("text", "")))
            out += ["## You" + (" (queued while the model worked)" if ev.get("queued") else ""), "", text, ""]
        elif kind == "user":
            out += ["## You (shared)", "", f"{fence}text", str(ev.get("text", "")), fence, ""]
        elif kind == "assistant" and ev.get("text"):
            out += ["## Model", "", str(ev["text"]), ""]
        elif kind == "tool_call":
            args = export._args(str(ev.get("args") or ""), known)
            if ev.get("tool") == "bash":
                out += [f"{fence}console", f"$ {args.get('command', '')}"]
            elif ev.get("tool") == "apply_patch":
                out += [f"{fence}diff", str(args.get("patch", "")).strip(), fence, ""]
            elif ev.get("tool") == "finish":
                out += [f"**Finished:** {args.get('summary', '')}", ""]
            else:
                out += [f"`{ev.get('tool')}` {json.dumps(args)}", ""]
        elif kind == "tool_result" and ev.get("tool") == "bash":
            text = ""
            try:
                text = Path(str(ev.get("output"))).read_text(encoding="utf-8", errors="replace").split("\n", 1)[-1]
            except (OSError, ValueError):
                pass
            body = text.rstrip("\n").splitlines()
            if len(body) > max_output_lines:
                body = body[: max_output_lines // 2] + [f"… {len(body) - max_output_lines} lines …"] + body[-max_output_lines // 2:]
            status = "killed (timeout)" if ev.get("killed") else f"exit {ev.get('exit_code')}"
            out += [*body, f"[{status}, {ev.get('duration_s')}s]", fence, ""]
        elif kind == "transcript_edit" and ev.get("viewed"):
            from freehand.ui import viewed_note
            out += [f"> ◉ The model viewed {viewed_note(ev['viewed'])}", ""]
        elif kind == "transcript_edit":
            who = "You edited" if ev.get("when") == "between turns" else "The model edited"
            from freehand.ui import edit_note
            note = edit_note({**ev, "before": ev.get("items_before"), "after": ev.get("items_after")})
            out += [f"> ↺ {who} the context: {note}", ""]
        elif kind == "interrupt":
            out += ["> ⏹ interrupted", ""]
    m = meta
    if m:
        cached = 100 * m.get("cached_tokens", 0) / m["input_tokens"] if m.get("input_tokens") else 0
        out += ["---", "", f"{m.get('model_calls', 0)} model calls · {m.get('tool_calls', 0)} tool calls · input "
                f"{m.get('input_tokens', 0):,} tokens ({cached:.0f}% cached) · output {m.get('output_tokens', 0):,} · "
                + (f"${m.get('cost_usd', 0):.2f} at API prices" if m.get("cost_known", True) else "cost unknown"), ""]
    return "\n".join(out)


def for_cwd(cwd: Path, interactive_only: bool = True) -> list[dict[str, Any]]:
    """Sessions started in *cwd* (the interactive ones, unless told otherwise), most recently used first."""
    root = sessions_dir()
    if not root.is_dir():
        return []
    found = [info(d) for d in root.iterdir() if d.is_dir()]
    return sorted((s for s in found if s.get("cwd") == str(cwd) and (s.get("turns") or s.get("has_messages"))
                   and (s.get("interactive") or not interactive_only)), key=lambda s: s["asked"], reverse=True)


# ---- context for the first message ------------------------------------------------------------------------------- #
# Git run by Freehand itself in a folder nobody has looked at yet: a repository's own .git/config can name a command
# (core.fsmonitor) that `git ls-files` or `git status` would run, so opening a folder would run code from it.
GIT = ("git", "-c", "core.fsmonitor=false")


def git_root(cwd: Path) -> Path | None:
    try:
        out = subprocess.run([*GIT, "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True, text=True,
                             timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return Path(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else None


def project_key(cwd: Path) -> str:
    """What a trust decision is recorded for: the repository a folder is in, or the folder itself."""
    return str(git_root(cwd.resolve()) or cwd.resolve())


def trust(cwd: Path) -> bool | None:
    """True or False once the person has said whether they trust this folder (`projects` in config.json), else None."""
    projects = load_settings().get("projects")
    level = projects.get(project_key(cwd)) if isinstance(projects, dict) else None
    # a value edited by hand into something else is asked about again, rather than stopping every session
    return {"trusted": True, "untrusted": False}.get(level) if isinstance(level, str) else None


def set_trust(cwd: Path, trusted: bool) -> None:
    with _settings_lock():
        data = read_settings()
        projects = dict(data["projects"]) if isinstance(data.get("projects"), dict) else {}
        projects[project_key(cwd)] = "trusted" if trusted else "untrusted"
        data["projects"] = projects
        write_settings(data)


def project_files(cwd: Path) -> list[Path]:
    """AGENTS.md (or CLAUDE.md) from the repository root down to cwd, outermost first."""
    cwd = cwd.resolve()
    root = git_root(cwd) or cwd
    dirs = [cwd] + [p for p in cwd.parents if root == p or root in p.parents]
    found = []
    for d in reversed(dirs):
        for name in PROJECT_FILES:
            if (d / name).is_file():
                found.append(d / name)
                break
    return found


def environment(cwd: Path) -> str:
    system = platform.system()
    os_name = f"macOS {platform.mac_ver()[0]}" if system == "Darwin" else f"{system} {platform.release()}"
    shell = Path(os.environ.get("SHELL") or "sh").name
    lines = [f"cwd: {cwd}", f"os: {os_name} ({platform.machine()})", f"shell: {shell} (commands run in bash -lc)",
             f"date: {time.strftime('%Y-%m-%d')}"]
    root = git_root(cwd)
    if root:
        lines.append(f"git repository: {root}")
    return "\n".join(lines)


def user_file() -> Path | None:
    """The person's own instructions for every session: AGENTS.md in $FREEHAND_HOME."""
    f = auth.home() / "AGENTS.md"
    return f if f.is_file() else None


def front_matter(text: str) -> dict[str, str]:
    """The `key: value` lines between the two `---` lines that open a SKILL.md; a value may be quoted, or run over
    indented lines after `>` or `|`. Nothing else of YAML is read: a skill needs its name and description only."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    out: dict[str, str] = {}
    key = None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if key and line[:1] in (" ", "\t"):
            out[key] = (out[key] + " " + line.strip()).strip()
            continue
        name, sep, value = line.partition(":")
        if not sep or not name.strip() or name.lstrip().startswith("#"):
            continue
        key, value = name.strip(), value.strip()
        out[key] = "" if value in (">", "|", ">-", "|-") else value.strip("\"'")
    return out


def skill_dirs(cwd: Path, project: bool = True) -> list[Path]:
    """Where skills are looked for: the person's own, then (in a folder they trust) the repository's and cwd's."""
    dirs = [auth.home() / "skills"]
    if project:
        cwd = cwd.resolve()
        for base in dict.fromkeys([git_root(cwd) or cwd, cwd]):
            dirs += [base / ".agents" / "skills", base / ".freehand" / "skills"]
    return dirs


def skills(cwd: Path, project: bool = True) -> list[dict[str, str]]:
    """Skills as the Agent Skills format has them: a directory with a SKILL.md that opens with a name and a
    description. One entry per name; a later directory (the project's) replaces an earlier one (the person's)."""
    found: dict[str, dict[str, str]] = {}
    for root in skill_dirs(cwd, project):
        for f in sorted(root.glob("*/SKILL.md")) if root.is_dir() else []:
            try:
                meta = front_matter(f.read_text(encoding="utf-8", errors="replace")[:8000])
            except OSError:
                continue
            name = meta.get("name") or f.parent.name
            found[name] = {"name": name, "description": " ".join((meta.get("description") or "").split())[:500],
                           "path": str(f)}
    return list(found.values())


def context_block(cwd: Path, max_chars: int = 40000, project: bool = True) -> str:
    """Environment and instructions, sent once at the start of a session as part of the first message: the person's
    own AGENTS.md, the project's, where the skills are, and which MCP servers there are. *project* is False in a
    folder the person does not trust, whose AGENTS.md and skills are then left out.
    Nothing is added for what is not there, so a session without these files starts as it always did."""
    parts = [f"<environment>\n{environment(cwd)}\n</environment>"]
    mine = user_file()
    for f, tag in ([(mine, "user_instructions")] if mine else []) + [
            (f, "project_instructions") for f in (project_files(cwd) if project else [])]:
        text = f.read_text(encoding="utf-8", errors="replace")
        if len(text) > max_chars:
            text = text[:max_chars] + f"\n…[truncated; full file: {f}]"
        parts.append(f'<{tag} path="{f}">\n{text.strip()}\n</{tag}>')
    listed = skills(cwd, project)
    if listed:
        rows = "\n".join(f"- {s['name']}: {s['description']} ({s['path']})" for s in listed)
        parts.append("<skills>\nInstructions the person keeps for particular kinds of task, one file each. Read a "
                     f"file when your task matches its description.\n{rows}\n</skills>")
    from freehand import mcp
    names = list(mcp.servers(load_settings()))
    if names:
        parts.append(mcp.note(names, own_command() + " mcp"))
    return "<context>\n" + "\n".join(parts) + "\n</context>\n\n"


def own_command() -> str:
    """How a command the model runs reaches this Freehand: `freehand` when that name on PATH is this installation,
    else this interpreter (a source checkout, or a PATH without the installation's directory)."""
    import shlex
    import shutil
    import sys
    found = shutil.which("freehand")
    if found and Path(found).resolve().parent == Path(sys.executable).parent:
        return "freehand"
    return f"{shlex.quote(sys.executable)} -m freehand"
