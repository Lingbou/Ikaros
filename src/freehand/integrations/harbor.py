"""Harbor adapter: the whole Freehand runtime runs inside the task container.

    harbor run -p tasks/<task> -a freehand.integrations.harbor:FreehandAgent -m gpt-6-astra \
        --ak reasoning_effort=high --ak api_base=http://<proxy>/v1

api_base includes the API version (".../v1"); a tagged proxy path keeps its tag, e.g. http://<host>:<port>/t/<job>/v1.
The host side only uploads the session dir (src/, prompt.md, config.json, task.md), starts src/run.sh in the container,
polls .state/meta.json for Harbor's token/cost fields, and downloads the session dir into the trial's agent dir afterwards.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shlex
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

try:
    from harbor.agents.base import BaseAgent
    from harbor.environments.base import BaseEnvironment
    from harbor.models.agent.context import AgentContext
except ImportError as exc:      # not a dependency of freehand-ai: only benchmark runs need it, and it needs Python 3.12
    raise ImportError("the Harbor adapter needs the harbor package, which Freehand does not install: "
                      "`pip install harbor` (Python 3.12 or later) in the environment that runs `harbor run`") from exc

import freehand

log = logging.getLogger("freehand.harbor")
PKG = Path(__file__).resolve().parents[1]
RUNTIME = PKG / "runtime"
PROMPT = PKG / "prompt.md"
ENV_NOTE = "<environment>\ncwd: /app (the task's container; you are {user})\n</environment>\n\n"


def _coerce(raw: str, like: Any) -> Any:
    bool_words = ("1", "0", "true", "false", "yes", "no", "on", "off")
    if isinstance(like, bool) or (like == "auto" and raw.lower() in bool_words):
        return raw.lower() in ("1", "true", "yes", "on")
    if like is None or isinstance(like, (int, float)):
        try:
            return int(raw) if "." not in raw else float(raw)
        except ValueError:
            return None if raw.lower() in ("null", "none") else raw
    if isinstance(like, (dict, list)):          # e.g. --ak 'pricing_per_token={"input": 5e-6, ...}'
        return raw if isinstance(raw, (dict, list)) else json.loads(raw)
    return raw


class FreehandAgent(BaseAgent):
    SUPPORTS_ATIF = False

    def __init__(self, logs_dir: Path, model_name: str | None = None, logger: logging.Logger | None = None,
                 mcp_servers=None, skills_dir: str | None = None, *args, extra_env=None, load_trajectory=None,
                 environment_logs_dir=None, **kwargs) -> None:
        super().__init__(logs_dir, model_name, logger, mcp_servers, skills_dir, *args, extra_env=extra_env,
                         load_trajectory=load_trajectory, environment_logs_dir=environment_logs_dir)
        self.overrides: dict[str, Any] = dict(kwargs)
        self.root = str(self.overrides.pop("session_root", "/freehand"))
        self._user = "root"
        self._context: AgentContext | None = None
        self._t0 = 0.0

    @staticmethod
    def name() -> str:
        return "freehand"

    def version(self) -> str | None:
        return freehand.__version__

    # ------------------------------------------------------------------ #
    def _config(self) -> dict[str, Any]:
        import importlib.util
        spec = importlib.util.spec_from_file_location("freehand_runtime_defaults", RUNTIME / "agent.py")
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(mod)
        cfg = json.loads(json.dumps(mod.DEFAULT_CONFIG))
        # Benchmark runs keep a fixed transport: one JSON response, no prompt_cache_key, and the key from the
        # environment (or none behind a proxy).
        cfg.update(stream=False, prompt_cache_key=False, auth="api_key")
        # ...and flat prices, so the cost in the model's status line matches the benchmark records.
        cfg.update(pricing_per_token={"input": 1e-5, "cached_input": 1e-6, "output": 5e-5})
        if self.model_name:
            cfg["model"] = self.model_name.split("/", 1)[-1]
        for key, raw in self.overrides.items():
            if key in cfg and key != "_doc":
                cfg[key] = _coerce(raw if isinstance(raw, (dict, list)) else str(raw), cfg[key])
            else:
                self.logger.warning("freehand: ignoring unknown agent kwarg %s", key)
        return cfg

    # The in-container harness is pure stdlib, so an image without python3 only needs the distro package: the harness
    # bootstraps its own runtime, never the task's.
    _PY_BOOTSTRAP = (
        "command -v python3 >/dev/null 2>&1 || { "
        "if command -v apt-get >/dev/null 2>&1; then export DEBIAN_FRONTEND=noninteractive; "
        "apt-get update -qq && apt-get install -y -qq --no-install-recommends python3; "
        "elif command -v apk >/dev/null 2>&1; then apk add --no-cache python3; "
        "elif command -v microdnf >/dev/null 2>&1; then microdnf install -y python3; "
        "elif command -v dnf >/dev/null 2>&1; then dnf install -y python3; "
        "elif command -v yum >/dev/null 2>&1; then yum install -y python3; "
        "elif command -v zypper >/dev/null 2>&1; then zypper -n install python3; "
        "fi; }"
    )

    # The agent user is whatever the task image declares (USER in its Dockerfile); it is not always root,
    # and a non-root user cannot create a directory at / . Probe candidates and keep the first writable one.
    _ROOT_CANDIDATES = ("$HOME/.freehand/session", "/tmp/.freehand/session", "/var/tmp/.freehand/session")

    async def _pick_root(self, environment: BaseEnvironment) -> None:
        cands = [self.root, *(c for c in self._ROOT_CANDIDATES if c != self.root)]
        probe = "; ".join(
            f'r="{c}"; mkdir -p "$r/src" "$r/log" "$r/.state" 2>/dev/null && '
            'touch "$r/.state/.w" 2>/dev/null && { rm -f "$r/.state/.w"; echo "$r"; exit 0; }'
            for c in cands
        )
        r = await environment.exec(f"sh -c {shlex.quote(probe)}")
        picked = (r.stdout or "").strip().splitlines()[-1].strip() if (r.stdout or "").strip() else ""
        if not picked:
            raise RuntimeError("freehand setup failed: no writable harness root among "
                               f"{cands} (agent user {self._user or '?'}): {(r.stderr or '')[-400:]}")
        if picked != self.root:
            log.info("freehand: %s is not writable for this image's agent user, using %s instead", self.root, picked)
        self.root = picked

    async def setup(self, environment: BaseEnvironment) -> None:
        u = await environment.exec("id -un 2>/dev/null || id -u")
        self._user = (u.stdout or "").strip() or "an unknown user"
        await self._pick_root(environment)
        q = shlex.quote(self.root)
        r = await environment.exec(f"mkdir -p {q}/src {q}/log {q}/.state && python3 --version")
        if r.return_code != 0:
            log.info("freehand: no python3 in the image, installing it with the distro package manager")
            b = await environment.exec(self._PY_BOOTSTRAP)
            r = await environment.exec("python3 --version")
            if r.return_code != 0:
                raise RuntimeError("freehand setup failed (python3 missing and could not be installed): "
                                   f"{(b.stdout or '')[-800:]} {(b.stderr or '')[-800:]}")
            log.info("freehand: installed %s (bootstrap exit %s)", (r.stdout or "").strip(), b.return_code)
        log.info("freehand %s: container %s", freehand.__version__, (r.stdout or "").strip())

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        self._context = context
        self._t0 = time.time()
        cfg = self._config()
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / "config.json").write_text(json.dumps(cfg, indent=1) + "\n", encoding="utf-8")
            (tmp / "task.md").write_text(ENV_NOTE.format(user=self._user) + instruction.strip() + "\n", encoding="utf-8")
            # `docker cp` keeps the host mode; a 0600 tempfile would be unreadable for a non-root agent user.
            for f in ("config.json", "task.md"):
                (tmp / f).chmod(0o644)
            # Harbor uploads with `docker cp`, which preserves the host uid/gid and mode. When the task image
            # runs the agent as a non-root user (USER in its Dockerfile) those files are unreadable and
            # unwritable for it. Stage the upload and copy it into place as the agent user so it can read
            # the harness and write its transcript, state and logs.
            # Sibling of the harness root: `docker cp` creates it root-owned, so a non-root agent user
            # cannot delete it afterwards and it must not sit inside the tree we download later.
            stage = f"{self.root}.stage"
            await environment.exec(f"rm -rf {shlex.quote(stage)} && mkdir -p {shlex.quote(stage)}")
            # Copy the harness into the tempdir first: that drops __pycache__ and gives every uploaded file a
            # predictable mode, instead of inheriting whatever the checkout's umask left behind.
            src = tmp / "harness"
            shutil.copytree(RUNTIME, src, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            src.chmod(0o755)  # copytree preserves a checkout's private root mode; non-root task users must read it.
            shutil.copy2(PROMPT, tmp / "prompt.md")
            for f in src.rglob("*"):
                f.chmod(0o755 if (f.is_dir() or f.suffix == ".sh" or f.name == "agent.py") else 0o644)
            (tmp / "prompt.md").chmod(0o644)
            await environment.upload_dir(src, f"{stage}/src")
            await environment.upload_file(tmp / "prompt.md", f"{stage}/prompt.md")
            await environment.upload_file(tmp / "config.json", f"{stage}/config.json")
            await environment.upload_file(tmp / "task.md", f"{stage}/task.md")
        q = shlex.quote(self.root)
        st = shlex.quote(f"{self.root}.stage")
        install = (
            f"set -ex; cd {q}; mkdir -p src log .state; "
            f"cp -r {st}/src/. src/; cp {st}/prompt.md {st}/config.json {st}/task.md .; "
            f"rm -rf {st} 2>/dev/null || true; "
            "rm -rf src/__pycache__; chmod +x src/run.sh src/agent.py; chmod -R u+rwX ."
        )
        r = await environment.exec(f"sh -c {shlex.quote(install)} 2>&1")
        if r.return_code != 0:
            raise RuntimeError(f"freehand: could not install the harness into {self.root} "
                               f"(agent user {self._user}, exit {r.return_code}): "
                               f"{((r.stdout or '') + (r.stderr or ''))[-900:]}")
        log.info("freehand: model=%s effort=%s api=%s", cfg["model"], cfg["reasoning_effort"], cfg["api_base"])

        poller = asyncio.create_task(self._poll_meta(environment))
        try:
            r = await environment.exec(f"bash {self.root}/src/run.sh", cwd=self.root, env={"FREEHAND_SESSION": self.root})
            log.info("freehand: run.sh exited %s", r.return_code)
        finally:
            poller.cancel()
            try:
                await poller
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            try:
                await self._refresh(environment)
                await environment.download_dir(self.root, self.logs_dir / "harness")
            except Exception:  # noqa: BLE001
                log.warning("freehand: could not download the harness dir", exc_info=True)

    # ------------------------------------------------------------------ #
    async def _poll_meta(self, environment: BaseEnvironment) -> None:
        while True:
            await asyncio.sleep(60)
            try:
                await self._refresh(environment)
            except Exception:  # noqa: BLE001
                log.debug("freehand: meta poll failed", exc_info=True)

    async def _refresh(self, environment: BaseEnvironment) -> None:
        r = await environment.exec(f"cat {self.root}/.state/meta.json 2>/dev/null")
        if r.return_code != 0 or not (r.stdout or "").strip():
            return
        meta = json.loads(r.stdout)
        ctx = self._context
        if ctx is None:
            return
        ctx.n_input_tokens = int(meta.get("input_tokens") or 0)
        ctx.n_cache_tokens = int(meta.get("cached_tokens") or 0)
        ctx.n_output_tokens = int(meta.get("output_tokens") or 0)
        ctx.cost_usd = float(meta.get("cost_usd") or 0.0)
        ctx.metadata = {"harness": "freehand", "version": freehand.__version__, **{k: v for k, v in meta.items() if k not in ("t0",)},
                        "run_elapsed_s": round(time.time() - self._t0, 1), "logs": str(self.logs_dir / "harness")}
