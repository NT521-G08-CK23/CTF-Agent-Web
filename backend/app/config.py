"""Runtime settings, read from environment variables.

Defaults run out of the box: the bundled fake agent (same RunSpec / NDJSON /
verify protocol as agent/runner.py), the team's public pilot manifest, and no
Docker (RUNTIME_MODE=none). See backend/README.md for the real agent.
"""
from __future__ import annotations

import ast
import logging
import os
import shlex
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import urlsplit

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent

log = logging.getLogger("config")

# Not 8000: many CSAW challenges (pwn-warmup, crypto-sleeping_guard, ...) publish
# 127.0.0.1:8000 on the host, which would collide with uvicorn's default port.
DEFAULT_BACKEND_PORT = 8100

FALLBACK_MODELS = ("z-ai/glm-5.3", "z-ai/glm-5.3-flash-thirdparty", "deepseek/deepseek-v4.1-flash")


def agent_supported_models(runner: Path = REPO_ROOT / "agent" / "runner.py") -> tuple[str, ...]:
    """Read SUPPORTED_MODELS from agent/runner.py without importing it (it needs the
    NYU baseline), so the backend never offers a model the agent would reject."""
    try:
        tree = ast.parse(runner.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return FALLBACK_MODELS
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "SUPPORTED_MODELS" for t in node.targets):
            try:
                value = ast.literal_eval(node.value)
            except ValueError:
                break
            models = tuple(m for m in value if isinstance(m, str))
            if models:
                return models
    return FALLBACK_MODELS


@dataclass(frozen=True)
class Settings:
    # --- agent process:  <agent_python> <agent_args...> --spec <file> ---
    agent_dir: Path                     # cwd of the agent process (repo root for agent.runner)
    agent_python: str
    agent_args: tuple[str, ...]         # e.g. ("-m", "agent.runner") or ("backend/tools/fake_agent.py",)
    agent_version: str
    models: tuple[str, ...]
    default_model: str
    default_max_rounds: int
    default_max_cost: float
    backend_url: str                    # how the agent process reaches this backend (verify endpoint)
    max_submissions: int                # flag submissions accepted per run
    # --- dataset ---
    manifest_path: Path
    dataset_json: Path | None           # PRIVATE NYU index, e.g. .../development_dataset.json
    # --- challenge runtime ---
    runtime_mode: str                   # "none" | "compose"
    docker_cmd: tuple[str, ...]
    compose_override: Path
    compose_timeout_s: int
    # --- storage ---
    data_dir: Path
    db_path: Path
    # --- limits / web ---
    max_concurrent: int = 1
    run_timeout_s: int = 3600
    cors_origins: tuple[str, ...] = field(
        default=("http://localhost:5173", "http://127.0.0.1:5173"))

    def __post_init__(self) -> None:
        if self.runtime_mode not in ("none", "compose"):
            raise ValueError("RUNTIME_MODE must be 'none' or 'compose'")
        if self.default_model not in self.models:
            raise ValueError("DEFAULT_MODEL must be one of AGENT_MODELS")

    def effective(self) -> "Settings":
        """Challenges publish fixed ports and the agent uses one ctfenv setup: run sequentially."""
        if self.runtime_mode == "compose" and urlsplit(self.backend_url).port == 8000:
            log.warning("BACKEND_URL uses port 8000, which CSAW challenges publish on the host: "
                        "compose up will fail. Run uvicorn on %s and set BACKEND_URL to match.",
                        DEFAULT_BACKEND_PORT)
        if self.runtime_mode == "compose" and self.max_concurrent > 1:
            log.warning("RUNTIME_MODE=compose: forcing MAX_CONCURRENT=1")
            return replace(self, max_concurrent=1)
        return self

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ.get
        data_dir = Path(env("DATA_DIR", str(BACKEND_DIR / "data"))).resolve()
        dataset_json = env("NYU_DATASET_JSON")
        origins = env("CORS_ORIGINS")
        override = env("AGENT_MODELS")
        models = (tuple(m.strip() for m in override.split(",") if m.strip())
                  if override else agent_supported_models())
        return cls(
            agent_dir=Path(env("AGENT_DIR", str(REPO_ROOT))).resolve(),
            agent_python=env("AGENT_PYTHON", sys.executable),
            agent_args=tuple(shlex.split(env("AGENT_ARGS", "backend/tools/fake_agent.py"))),
            agent_version=env("AGENT_VERSION", "fake-agent"),
            models=models,
            default_model=env("DEFAULT_MODEL", models[0]),
            default_max_rounds=int(env("DEFAULT_MAX_ROUNDS", "10")),
            default_max_cost=float(env("DEFAULT_MAX_COST", "10.0")),
            backend_url=env("BACKEND_URL", f"http://127.0.0.1:{DEFAULT_BACKEND_PORT}").rstrip("/"),
            max_submissions=int(env("MAX_SUBMISSIONS", "50")),
            manifest_path=Path(env("MANIFEST_PATH", str(
                REPO_ROOT / "dataset" / "manifests" / "nyu-ctf-bench-v20250206-pilots.public.json"))).resolve(),
            dataset_json=Path(dataset_json).resolve() if dataset_json else None,
            runtime_mode=env("RUNTIME_MODE", "none"),
            docker_cmd=tuple(shlex.split(env("DOCKER_CMD", "docker"))),
            compose_override=Path(env("COMPOSE_OVERRIDE", str(
                REPO_ROOT / "docker" / "ctf" / "localhost-only.override.yml"))).resolve(),
            compose_timeout_s=int(env("COMPOSE_TIMEOUT_S", "300")),
            data_dir=data_dir,
            db_path=Path(env("DB_PATH", str(data_dir / "app.db"))).resolve(),
            max_concurrent=max(1, int(env("MAX_CONCURRENT", "1"))),
            run_timeout_s=int(env("RUN_TIMEOUT_S", "3600")),
            cors_origins=(tuple(o.strip() for o in origins.split(",") if o.strip())
                          if origins else ("http://localhost:5173", "http://127.0.0.1:5173")),
        )
