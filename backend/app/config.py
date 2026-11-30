"""Runtime settings, read from environment variables.

Defaults run out of the box: the bundled fake agent, the team's public pilot
manifest, and no Docker (RUNTIME_MODE=none). See backend/README.md to switch
to the real NYU agent and Docker challenges.
"""
from __future__ import annotations

import logging
import os
import shlex
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent

log = logging.getLogger("config")


@dataclass(frozen=True)
class Settings:
    # --- agent process ---
    agent_dir: Path
    agent_python: str
    agent_script: str
    agent_config_dir: Path
    default_config: str
    agent_version: str
    # --- dataset ---
    manifest_path: Path                 # public manifest (dataset_evaluation catalog)
    dataset_json: Path | None           # PRIVATE NYU index, e.g. .../development_dataset.json
    # --- challenge runtime ---
    runtime_mode: str                   # "none" (agent/nobody manages Docker) | "compose"
    docker_cmd: tuple[str, ...]
    compose_override: Path
    compose_timeout_s: int
    # --- storage ---
    data_dir: Path
    log_dir: Path
    db_path: Path
    # --- limits / web ---
    max_concurrent: int = 1
    run_timeout_s: int = 3600
    cors_origins: tuple[str, ...] = field(
        default=("http://localhost:5173", "http://127.0.0.1:5173"))

    def __post_init__(self) -> None:
        if self.runtime_mode not in ("none", "compose"):
            raise ValueError("RUNTIME_MODE must be 'none' or 'compose'")

    def effective(self) -> "Settings":
        """Every pilot publishes 127.0.0.1:8000, so compose runs must be sequential."""
        if self.runtime_mode == "compose" and self.max_concurrent > 1:
            log.warning("RUNTIME_MODE=compose: challenges share port 8000, forcing MAX_CONCURRENT=1")
            return replace(self, max_concurrent=1)
        return self

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ.get
        agent_dir = Path(env("AGENT_DIR", str(BACKEND_DIR / "tools"))).resolve()
        config_dir = Path(env("AGENT_CONFIG_DIR", "configs"))
        if not config_dir.is_absolute():
            config_dir = agent_dir / config_dir
        data_dir = Path(env("DATA_DIR", str(BACKEND_DIR / "data"))).resolve()
        dataset_json = env("NYU_DATASET_JSON")
        origins = env("CORS_ORIGINS")
        return cls(
            agent_dir=agent_dir,
            agent_python=env("AGENT_PYTHON", sys.executable),
            agent_script=env("AGENT_SCRIPT", "fake_agent.py"),
            agent_config_dir=config_dir.resolve(),
            default_config=env("DEFAULT_CONFIG", "base_config.yaml"),
            agent_version=env("AGENT_VERSION", "fake-agent"),
            manifest_path=Path(env("MANIFEST_PATH", str(
                REPO_ROOT / "dataset" / "manifests" / "nyu-ctf-bench-v20250206-pilots.public.json"))).resolve(),
            dataset_json=Path(dataset_json).resolve() if dataset_json else None,
            runtime_mode=env("RUNTIME_MODE", "none"),
            docker_cmd=tuple(shlex.split(env("DOCKER_CMD", "docker"))),
            compose_override=Path(env("COMPOSE_OVERRIDE", str(
                REPO_ROOT / "docker" / "ctf" / "localhost-only.override.yml"))).resolve(),
            compose_timeout_s=int(env("COMPOSE_TIMEOUT_S", "300")),
            data_dir=data_dir,
            log_dir=Path(env("LOG_DIR", str(data_dir / "logs"))).resolve(),
            db_path=Path(env("DB_PATH", str(data_dir / "app.db"))).resolve(),
            max_concurrent=max(1, int(env("MAX_CONCURRENT", "1"))),
            run_timeout_s=int(env("RUN_TIMEOUT_S", "3600")),
            cors_origins=(tuple(o.strip() for o in origins.split(",") if o.strip())
                          if origins else ("http://localhost:5173", "http://127.0.0.1:5173")),
        )
