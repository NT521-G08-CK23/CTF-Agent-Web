"""Backend implementations of dataset_evaluation.runtime.ChallengeRuntime.

NoopRuntime     RUNTIME_MODE=none: the backend starts no container (dev with the
                fake agent, or if the NYU agent turns out to start containers itself).
ComposeRuntime  RUNTIME_MODE=compose: `docker compose up/down` per run with
                * project name  ctf-eval-<run_id>-<challenge>  (registered in
                  OwnedResourceRegistry, the team's ownership rule)
                * the team's localhost-only override (port bound to 127.0.0.1)
                Cleanup only touches projects registered for that run.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from dataset_evaluation.catalog import PublicChallenge
from dataset_evaluation.runtime import OwnedResourceRegistry, RuntimeResult

from .private_store import PrivateChallengeStore
from .redact import redact

READY_STATES = {"ready", "not_required", "skipped"}


class NoopRuntime:
    def __init__(self) -> None:
        self._runs: dict[str, RuntimeResult] = {}

    def prepare(self, challenge: PublicChallenge, run_id: str) -> RuntimeResult:
        self._runs[run_id] = RuntimeResult(run_id, challenge, "skipped")
        return self._runs[run_id]

    def status(self, run_id: str) -> RuntimeResult:
        return self._runs[run_id]

    def cleanup(self, run_id: str) -> RuntimeResult:
        previous = self._runs.pop(run_id)
        return RuntimeResult(run_id, previous.challenge, "cleaned")

    def resource_of(self, run_id: str) -> str | None:
        return None

    def last_error(self, run_id: str) -> str | None:
        return None


class ComposeRuntime:
    def __init__(self, store: PrivateChallengeStore, docker_cmd: tuple[str, ...],
                 override: Path, timeout_s: int):
        self.store = store
        self.docker_cmd = list(docker_cmd)
        self.override = override
        self.timeout_s = timeout_s
        self.registry = OwnedResourceRegistry()
        self._runs: dict[str, RuntimeResult] = {}
        self._compose: dict[str, tuple[Path, str]] = {}   # run_id -> (compose file, project)
        self._errors: dict[str, str] = {}

    # ---- ChallengeRuntime contract ----------------------------------------
    def prepare(self, challenge: PublicChallenge, run_id: str) -> RuntimeResult:
        if not self.store.available:
            return self._set(run_id, challenge, "unavailable", "dataset_not_configured")
        if self.store.challenge_dir(challenge.id) is None:
            return self._set(run_id, challenge, "unavailable", "challenge_not_in_private_dataset")
        compose = self.store.compose_file(challenge.id)
        if compose is None:   # e.g. rev challenges: files only, no server
            return self._set(run_id, challenge, "not_required")
        project = self._project_name(run_id, challenge.id)
        self.registry.register(run_id, project)
        self._compose[run_id] = (compose, project)
        ok, output = self._run(compose, project, ["up", "-d"])
        if not ok:
            self._errors[run_id] = output
            return self._set(run_id, challenge, "failed", "compose_up_failed")
        return self._set(run_id, challenge, "ready")

    def status(self, run_id: str) -> RuntimeResult:
        return self._runs[run_id]

    def cleanup(self, run_id: str) -> RuntimeResult:
        previous = self._runs[run_id]
        state, error_code = "cleaned", None
        for resource in self.registry.cleanup_candidates(run_id):
            compose, _ = self._compose[run_id]
            ok, output = self._run(compose, resource.resource_id, ["down", "--volumes", "--remove-orphans"])
            if not ok:
                state, error_code = "cleanup_failed", "compose_down_failed"
                self._errors[run_id] = output
        if state == "cleaned":
            self.registry.mark_cleaned(run_id)
            self._compose.pop(run_id, None)
        return self._set(run_id, previous.challenge, state, error_code)

    # ---- extras used by the runner -----------------------------------------
    def resource_of(self, run_id: str) -> str | None:
        entry = self._compose.get(run_id)
        return entry[1] if entry else None

    def last_error(self, run_id: str) -> str | None:
        return self._errors.get(run_id)

    # ---- helpers ---------------------------------------------------------
    def _set(self, run_id, challenge, state, error_code=None) -> RuntimeResult:
        self._runs[run_id] = RuntimeResult(run_id, challenge, state, error_code)
        return self._runs[run_id]

    @staticmethod
    def _project_name(run_id: str, challenge_id: str) -> str:
        slug = re.sub(r"[^a-z0-9_-]+", "-", challenge_id.lower()).strip("-")[:40] or "chal"
        return f"ctf-eval-{run_id}-{slug}"

    def _run(self, compose: Path, project: str, args: list[str]) -> tuple[bool, str]:
        cmd = [*self.docker_cmd, "compose", "-p", project, "-f", str(compose)]
        if self.override.is_file():
            cmd += ["-f", str(self.override)]
        cmd += args
        try:
            proc = subprocess.run(cmd, cwd=str(compose.parent), capture_output=True,
                                  text=True, timeout=self.timeout_s)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, redact(str(exc))[-1000:]
        output = (proc.stdout or "") + (proc.stderr or "")
        return proc.returncode == 0, redact(output)[-1000:]
