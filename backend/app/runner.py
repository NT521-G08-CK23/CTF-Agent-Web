"""Run lifecycle: prepare challenge -> run agent -> verify flag -> cleanup.

  queued -> preparing -> running -> cleaning -> finished | failed | cancelled

* preparing  ChallengeRuntimeAdapter.prepare (team contract); compose up in compose mode
* running    agent subprocess; stdout lines (redacted) pushed to SSE subscribers
* cleaning   adapter.cleanup; compose down of this run's own project only
* finished   agent exit 0 and a readable JSON log -> EvaluationRecord stored
* failed     runtime error, non-zero exit, timeout, missing log, internal error
* cancelled  by the user or backend shutdown (no EvaluationRecord)

The expected flag is read privately, kept in a local variable, used only for
verify_flag_exact and redaction, and never stored or sent anywhere.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shlex
import signal
from dataclasses import dataclass, field
from pathlib import Path

from dataset_evaluation.catalog import ChallengeCatalog
from dataset_evaluation.results import normalize_baseline_log
from dataset_evaluation.runtime import ChallengeRuntimeAdapter
from dataset_evaluation.verification import verify_flag_exact

from .agentlog import compat, find_log, flag_candidates, load_log
from .config import Settings
from .db import Database, utcnow
from .private_store import PrivateChallengeStore
from .redact import redact
from .runtime_docker import READY_STATES

log = logging.getLogger("runner")

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
KEEP_STATE_SECONDS = 30
TERMINATE_GRACE_S = 10


@dataclass
class RunState:
    lines: list[str] = field(default_factory=list)
    cond: asyncio.Condition = field(default_factory=asyncio.Condition)
    done: bool = False
    cancel_requested: bool = False
    proc: asyncio.subprocess.Process | None = None


class RunManager:
    def __init__(self, settings: Settings, db: Database, catalog: ChallengeCatalog,
                 runtime, store: PrivateChallengeStore):
        self.s = settings
        self.db = db
        self.catalog = catalog
        self.runtime = runtime
        self.adapter = ChallengeRuntimeAdapter(catalog, runtime)
        self.store = store
        self.states: dict[int, RunState] = {}
        self._sem = asyncio.Semaphore(settings.max_concurrent)
        self._tasks: set[asyncio.Task] = set()

    # ---- public API -------------------------------------------------------
    def submit(self, run_id: int) -> None:
        state = RunState()
        self.states[run_id] = state
        task = asyncio.create_task(self._execute(run_id, state))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def cancel(self, run_id: int) -> bool:
        state = self.states.get(run_id)
        if state is None or state.done:
            return False
        state.cancel_requested = True
        run = self.db.get_run(run_id)
        if run and run["state"] == "queued":
            self.db.update_run(run_id, state="cancelled", finished_at=utcnow())
        elif state.proc is not None:
            await self._terminate(state.proc)
        return True   # a run in "preparing" stops right after prepare returns

    async def shutdown(self) -> None:
        for state in list(self.states.values()):
            state.cancel_requested = True
            if state.proc is not None and state.proc.returncode is None:
                await self._terminate(state.proc)
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    def read_stdout(self, run_id: int) -> list[str]:
        path = self._stdout_path(run_id)
        if not path.exists():
            return []
        return path.read_text(encoding="utf-8", errors="replace").splitlines()

    # ---- internals --------------------------------------------------------
    def _stdout_path(self, run_id: int) -> Path:
        return self.s.data_dir / "runs" / str(run_id) / "stdout.log"

    def _build_cmd(self, run: dict) -> list[str]:
        # argv list, never a shell string
        return [
            self.s.agent_python, self.s.agent_script,
            "-c", str(self.s.agent_config_dir / run["config"]),
            "--split", run["split"],
            "--challenge", run["challenge_id"],
            "-n", f"run{run['id']}",
            "-i", "0",
            "-L", str(self.s.log_dir),
        ]

    async def _execute(self, run_id: int, state: RunState) -> None:
        try:
            async with self._sem:
                if state.cancel_requested:
                    self.db.update_run(run_id, state="cancelled", finished_at=utcnow())
                    return
                await self._run(run_id, state)
        except Exception as exc:
            log.exception("run %s crashed inside the backend", run_id)
            self.db.update_run(run_id, state="failed", finished_at=utcnow(),
                               error=redact(f"internal error: {exc}"))
        finally:
            state.done = True
            async with state.cond:
                state.cond.notify_all()
            asyncio.get_running_loop().call_later(KEEP_STATE_SECONDS,
                                                  self.states.pop, run_id, None)

    async def _run(self, run_id: int, state: RunState) -> None:
        run = self.db.get_run(run_id)
        assert run is not None
        rid = str(run_id)
        challenge_id = run["challenge_id"]
        expected = self.store.expected_flag(challenge_id)   # PRIVATE, local only
        secrets = (expected,) if expected else ()

        stdout_path = self._stdout_path(run_id)
        stdout_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(stdout_path, "w", encoding="utf-8")
        prepared = False
        final: dict = {}
        try:
            # 1. prepare the challenge environment
            self.db.update_run(run_id, state="preparing", started_at=utcnow())
            prep = await asyncio.to_thread(self.adapter.prepare, challenge_id, rid)
            prepared = True
            self.db.update_run(run_id, runtime_state=prep.state,
                               runtime_resource=self.runtime.resource_of(rid))
            await self._emit(state, f"[backend] challenge runtime: {prep.state}", fh, secrets)
            if prep.state not in READY_STATES:
                detail = self.runtime.last_error(rid) or ""
                final = {"state": "failed",
                         "error": redact(f"runtime {prep.error_code or prep.state}: {detail}".strip(), secrets)}
                return
            if state.cancel_requested:
                final = {"state": "cancelled"}
                return

            # 2. run the agent
            self.db.update_run(run_id, state="running")
            final = await self._run_agent(run, state, fh, secrets, expected)
        finally:
            # 3. always clean up what prepare created, then publish the final state
            if prepared:
                self.db.update_run(run_id, state="cleaning")
                try:
                    cleaned = await asyncio.to_thread(self.adapter.cleanup, rid)
                    final["runtime_state"] = cleaned.state
                    if cleaned.state != "cleaned":
                        await self._emit(state, f"[backend] cleanup problem: {cleaned.error_code}", fh, secrets)
                except Exception as exc:   # never lose the run result because of cleanup
                    log.exception("cleanup of run %s failed", run_id)
                    final["runtime_state"] = "cleanup_failed"
                    final.setdefault("error", redact(f"cleanup error: {exc}", secrets))
            fh.close()
            final.setdefault("state", "failed")
            final["finished_at"] = utcnow()
            self.db.update_run(run_id, **final)

    async def _run_agent(self, run: dict, state: RunState, fh, secrets, expected) -> dict:
        run_id = run["id"]
        cmd = self._build_cmd(run)
        await self._emit(state, f"[backend] $ {shlex.join(cmd)}", fh, secrets)
        env = {**os.environ, "PYTHONUNBUFFERED": "1"}
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, cwd=str(self.s.agent_dir), env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                limit=1 << 20, start_new_session=(os.name == "posix"))
        except OSError as exc:
            await self._emit(state, f"[backend] cannot start agent: {exc}", fh, secrets)
            return {"state": "failed", "error": redact(f"cannot start agent: {exc}", secrets)}
        state.proc = proc
        if state.cancel_requested:
            await self._terminate(proc)

        timed_out = False
        try:
            await asyncio.wait_for(self._pump(proc, state, fh, secrets), timeout=self.s.run_timeout_s)
        except asyncio.TimeoutError:
            timed_out = True
            await self._emit(state, f"[backend] timeout after {self.s.run_timeout_s}s, stopping agent", fh, secrets)
            await self._terminate(proc)
        await proc.wait()
        rc = proc.returncode
        if state.cancel_requested:
            await self._emit(state, "[backend] run cancelled", fh, secrets)
            return {"state": "cancelled", "exit_code": rc}

        log_path = find_log(self.s.log_dir, f"run{run_id}")
        raw = load_log(log_path) if log_path else None
        # `error` is phrased for the team's keyword classifier (classify_failure);
        # `shown` adds the stdout tail for humans and is what the UI displays.
        error = shown = None
        if timed_out:
            error = f"timeout after {self.s.run_timeout_s}s"
        elif rc != 0:
            error = f"agent process exited with code {rc}"
            shown = error + "\n" + "\n".join(state.lines[-5:])
        elif log_path is None:
            error = "agent log not found under LOG_DIR"
        elif raw is None:
            error = "agent log unreadable (invalid JSON)"

        # trusted flag check: only the backend knows `expected`
        flag_verified = None
        if error is None and raw is not None and expected:
            candidates = flag_candidates(raw)
            if candidates:
                flag_verified = any(verify_flag_exact(c, expected).matched for c in candidates)

        facts = compat(raw or {})
        if error is not None:
            facts["error"] = redact(error, secrets)
        record = normalize_baseline_log(
            facts, run_id=str(run_id), challenge_id=run["challenge_id"],
            dataset_version=self.catalog.identity.source_tag,
            agent_version=self.s.agent_version, attempt=run["attempt"],
            category=run["category"], flag_verified=flag_verified,
        ).as_dict()
        return {
            "state": "failed" if error else "finished",
            "exit_code": rc,
            "log_path": str(log_path) if log_path else None,
            "error": redact(shown, secrets) if shown else facts.get("error"),
            "eval_status": record["status"],
            "success": None if record["success"] is None else int(record["success"]),
            "record": record,
        }

    async def _pump(self, proc, state: RunState, fh, secrets) -> None:
        assert proc.stdout is not None
        while True:
            try:
                raw = await proc.stdout.readline()
            except ValueError:
                await self._emit(state, "[backend] output line too long, dropped", fh, secrets)
                continue
            if not raw:
                return
            text = ANSI_RE.sub("", raw.decode("utf-8", errors="replace").rstrip("\r\n"))
            await self._emit(state, text, fh, secrets)

    async def _emit(self, state: RunState, line: str, fh, secrets=()) -> None:
        line = redact(line, secrets)
        fh.write(line + "\n")
        fh.flush()
        async with state.cond:
            state.lines.append(line)
            state.cond.notify_all()

    async def _terminate(self, proc) -> None:
        if proc.returncode is not None:
            return
        self._signal(proc, force=False)
        try:
            await asyncio.wait_for(proc.wait(), timeout=TERMINATE_GRACE_S)
        except asyncio.TimeoutError:
            self._signal(proc, force=True)
            await proc.wait()

    @staticmethod
    def _signal(proc, *, force: bool) -> None:
        try:
            if os.name == "posix":
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL if force else signal.SIGTERM)
            else:
                proc.kill() if force else proc.terminate()
        except ProcessLookupError:
            pass
