"""Run lifecycle around the TV3 agent (agent/runner.py).

  queued -> preparing -> running -> cleaning -> finished | failed | cancelled

1. preparing  ChallengeRuntimeAdapter.prepare: compose up (compose mode)
2. running    write RunSpec -> spawn `<python> -m agent.runner --spec <file>`;
              stdout NDJSON events are redacted and pushed to SSE subscribers;
              the agent's check_flag tool POSTs each submission to
              /runs/{id}/verify?token=... and the backend answers matched or not
3. cleaning   adapter.cleanup: compose down of this run's own project only
4. finished   agent exit 0 and a readable log -> EvaluationRecord stored

verification (decided by the backend from the submissions IT verified):
  matched        a submission matched the expected flag
  wrong_flag     submissions were made, none matched
  no_flag        the agent finished without submitting
  checker_error  the backend could not check (no private dataset / no flag)
A crash, timeout or connection failure keeps verification=None and an error.

The expected flag stays in this process (RunState) and is never written to the
DB, the RunSpec, SSE, logs or exports.
"""
from __future__ import annotations

import asyncio
import hmac
import inspect
import json
import logging
import os
import re
import secrets as pysecrets
import shlex
import signal
from dataclasses import dataclass, field
from pathlib import Path

from dataset_evaluation.catalog import ChallengeCatalog
from dataset_evaluation.results import normalize_baseline_log
from dataset_evaluation.runtime import ChallengeRuntimeAdapter
from dataset_evaluation.verification import verify_flag_exact

from .agentlog import compat, json_safe, load_json, log_paths, parse_event, scrub_result_file
from .config import Settings
from .db import Database, utcnow
from .private_store import PrivateChallengeStore
from .redact import redact, redact_obj
from .runtime_docker import READY_STATES

log = logging.getLogger("runner")

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
KEEP_STATE_SECONDS = 30
INTERRUPT_GRACE_S = 30     # SIGINT lets agent/runner.py tear down its ctfenv container
_NORMALIZE_PARAMS = inspect.signature(normalize_baseline_log).parameters


class VerifyError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


@dataclass
class RunState:
    entries: list[dict] = field(default_factory=list)   # {"kind": "agent"|"log", "data": {...}}
    cond: asyncio.Condition = field(default_factory=asyncio.Condition)
    done: bool = False
    cancel_requested: bool = False
    proc: asyncio.subprocess.Process | None = None
    # verification (private)
    token: str = field(default_factory=lambda: pysecrets.token_urlsafe(24))
    expected: str | None = None
    accepting: bool = False
    submissions: int = 0
    matched: bool = False
    checker_error: bool = False

    @property
    def secrets(self) -> tuple[str, ...]:
        return (self.expected,) if self.expected else ()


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
        return True

    async def shutdown(self) -> None:
        for state in list(self.states.values()):
            state.cancel_requested = True
            if state.proc is not None and state.proc.returncode is None:
                await self._terminate(state.proc)
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    def verify(self, run_id: int, token: str, flag: str) -> bool:
        """Called by POST /runs/{id}/verify on behalf of the agent's check_flag tool."""
        state = self.states.get(run_id)
        if state is None or not hmac.compare_digest(token or "", state.token):
            raise VerifyError(403, "invalid_run_or_token")
        if not state.accepting:
            raise VerifyError(409, "run_not_running")
        if state.expected is None:
            state.checker_error = True
            raise VerifyError(503, "checker_unavailable")
        if state.submissions >= self.s.max_submissions:
            raise VerifyError(429, "too_many_submissions")
        state.submissions += 1
        matched = verify_flag_exact(flag, state.expected).matched
        state.matched = state.matched or matched
        return matched

    def read_stream(self, run_id: int) -> list[dict]:
        path = self._stream_path(run_id)
        if not path.exists():
            return []
        out = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    # ---- internals --------------------------------------------------------
    def _run_dir(self, run_id: int) -> Path:
        return self.s.data_dir / "runs" / str(run_id)

    def _stream_path(self, run_id: int) -> Path:
        return self._run_dir(run_id) / "stream.ndjson"

    def _spec(self, run: dict, state: RunState, host: str | None, port: int | None) -> dict:
        spec = {
            "run_id": str(run["id"]),
            "challenge": run["challenge_id"],
            "split": run["split"],
            "model": run["model"],
            "max_rounds": run["max_rounds"],
            "max_cost": run["max_cost"],
            "verify_mode": "remote",
            "verify_url": f"{self.s.backend_url}/runs/{run['id']}/verify?token={state.token}",
            "logdir": str(self._run_dir(run["id"]) / "agent-logs"),
        }
        if self.s.dataset_json:
            spec["dataset"] = str(self.s.dataset_json)
        if host:   # backend started the challenge: agent must NOT start it again
            spec["host"], spec["port"] = host, port
        return spec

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
                               error=redact(f"internal error: {exc!r}", state.secrets))
        finally:
            state.done = True
            state.accepting = False
            async with state.cond:
                state.cond.notify_all()
            asyncio.get_running_loop().call_later(KEEP_STATE_SECONDS,
                                                  self.states.pop, run_id, None)

    async def _run(self, run_id: int, state: RunState) -> None:
        run = self.db.get_run(run_id)
        assert run is not None
        rid = str(run_id)
        challenge_id = run["challenge_id"]
        state.expected = self.store.expected_flag(challenge_id)

        self._run_dir(run_id).mkdir(parents=True, exist_ok=True)
        fh = open(self._stream_path(run_id), "w", encoding="utf-8")
        prepared = False
        final: dict = {}
        try:
            # 1. challenge environment
            self.db.update_run(run_id, state="preparing", started_at=utcnow())
            prep = await asyncio.to_thread(self.adapter.prepare, challenge_id, rid)
            prepared = True
            self.db.update_run(run_id, runtime_state=prep.state,
                               runtime_resource=self.runtime.resource_of(rid))
            await self._log(state, fh, f"[backend] challenge runtime: {prep.state}")
            if prep.state not in READY_STATES:
                detail = self.runtime.last_error(rid) or ""
                final = {"state": "failed", "error": redact(
                    f"runtime {prep.error_code or prep.state}: {detail}".strip(), state.secrets)}
                return
            if state.cancel_requested:
                final = {"state": "cancelled"}
                return

            host = port = None
            if prep.state == "ready":   # we started it: tell the agent where it is
                host, port = self.store.server(challenge_id)
                host = host or self.runtime.resource_of(rid)

            # 2. agent
            self.db.update_run(run_id, state="running")
            final = await self._run_agent(run, state, fh, self._spec(run, state, host, port))
        finally:
            state.accepting = False
            if prepared:
                self.db.update_run(run_id, state="cleaning")
                try:
                    cleaned = await asyncio.to_thread(self.adapter.cleanup, rid)
                    final["runtime_state"] = cleaned.state
                    if cleaned.state != "cleaned":
                        await self._log(state, fh, f"[backend] cleanup problem: {cleaned.error_code}")
                except Exception as exc:
                    log.exception("cleanup of run %s failed", run_id)
                    final["runtime_state"] = "cleanup_failed"
                    final.setdefault("error", redact(f"cleanup error: {exc}", state.secrets))
            fh.close()
            final.setdefault("state", "failed")
            final["finished_at"] = utcnow()
            final["submissions"] = state.submissions
            self.db.update_run(run_id, **final)

    async def _run_agent(self, run: dict, state: RunState, fh, spec: dict) -> dict:
        run_id = run["id"]
        spec_path = self._run_dir(run_id) / "spec.json"     # holds the verify token: never served
        spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
        cmd = [self.s.agent_python, *self.s.agent_args, "--spec", str(spec_path)]
        await self._log(state, fh, f"[backend] $ {shlex.join(cmd)}")
        env = {**os.environ, "PYTHONUNBUFFERED": "1"}
        state.accepting = True
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, cwd=str(self.s.agent_dir), env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                limit=1 << 22, start_new_session=(os.name == "posix"))
        except OSError as exc:
            await self._log(state, fh, f"[backend] cannot start agent: {exc}")
            return {"state": "failed", "error": redact(f"cannot start agent: {exc}", state.secrets)}
        state.proc = proc
        if state.cancel_requested:
            await self._terminate(proc)

        # keep reading stdout after a timeout too, so the agent's teardown output is kept
        pump = asyncio.create_task(self._pump(proc, state, fh))
        done, _ = await asyncio.wait({pump}, timeout=self.s.run_timeout_s)
        timed_out = not done
        if timed_out:
            await self._log(state, fh, f"[backend] timeout after {self.s.run_timeout_s}s, stopping agent")
            await self._terminate(proc)
        await pump
        await proc.wait()
        state.accepting = False
        rc = proc.returncode
        if state.cancel_requested:
            await self._log(state, fh, "[backend] run cancelled")
            return {"state": "cancelled", "exit_code": rc}

        log_path, result_path = log_paths(Path(spec["logdir"]), spec["run_id"])
        raw = load_json(log_path)
        scrub_result_file(result_path, state.secrets)

        # `error` is phrased for the team's keyword classifier; `shown` adds context for humans
        error = shown = None
        if timed_out:
            error = f"timeout after {self.s.run_timeout_s}s"
        elif not log_path.exists():
            error = (f"agent process exited with code {rc}" if rc else "agent log not found")
            shown = error + "\n" + "\n".join(self._tail(state))
        elif raw is None:
            error = "agent log unreadable (invalid JSON)"
        elif rc != 0 or raw.get("error_message"):
            error = raw.get("error_message") or f"agent process exited with code {rc}"

        verification = self._verification(state, error)
        facts = compat(raw or {})
        if error is not None:
            facts["error"] = redact(error, state.secrets)
            facts.pop("error_message", None)
        record = self._normalize(facts, run, verification)
        return {
            "state": "failed" if error and verification != "matched" else "finished",
            "exit_code": rc,
            "log_path": str(log_path) if log_path.exists() else None,
            "error": redact(shown, state.secrets) if shown else facts.get("error"),
            "verification": verification,
            "eval_status": record["status"],
            "success": None if record["success"] is None else int(record["success"]),
            "record": record,
        }

    @staticmethod
    def _verification(state: RunState, error: str | None) -> str | None:
        if state.matched:
            return "matched"          # solved before anything went wrong still counts
        if error is not None:
            return None               # crash / timeout / connection failure
        if state.checker_error or state.expected is None:
            return "checker_error"
        return "wrong_flag" if state.submissions else "no_flag"

    def _normalize(self, facts: dict, run: dict, verification: str | None) -> dict:
        kwargs = dict(run_id=str(run["id"]), challenge_id=run["challenge_id"],
                      dataset_version=self.catalog.identity.source_tag,
                      agent_version=self.s.agent_version, attempt=run["attempt"],
                      category=run["category"])
        if "verification" in _NORMALIZE_PARAMS:          # team normalizer with 4-way verification
            kwargs["verification"] = verification
        else:                                            # current normalizer: flag_verified only
            kwargs["flag_verified"] = {"matched": True, "wrong_flag": False}.get(verification or "")
        facts.setdefault("model", run["model"])
        return normalize_baseline_log(facts, **kwargs).as_dict()

    def _tail(self, state: RunState, n: int = 5) -> list[str]:
        out = []
        for entry in state.entries[-n:]:
            data = entry["data"]
            out.append(data.get("line") or data.get("message") or data.get("event", ""))
        return out

    async def _pump(self, proc, state: RunState, fh) -> None:
        assert proc.stdout is not None
        while True:
            try:
                raw = await proc.stdout.readline()
            except ValueError:
                await self._log(state, fh, "[backend] output line too long, dropped")
                continue
            if not raw:
                return
            text = ANSI_RE.sub("", raw.decode("utf-8", errors="replace").rstrip("\r\n"))
            event = parse_event(text)
            if event is not None:
                await self._push(state, fh, "agent", json_safe(event))
            elif text.strip():
                await self._log(state, fh, text)

    async def _log(self, state: RunState, fh, line: str) -> None:
        await self._push(state, fh, "log", {"line": line})

    async def _push(self, state: RunState, fh, kind: str, data: dict) -> None:
        entry = {"kind": kind, "data": redact_obj(data, state.secrets)}
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        fh.flush()
        async with state.cond:
            state.entries.append(entry)
            state.cond.notify_all()

    async def _terminate(self, proc) -> None:
        """SIGINT first: agent/runner.py's finally-block tears down its ctfenv container."""
        if proc.returncode is not None:
            return
        self._signal(proc, signal.SIGINT if os.name == "posix" else None)
        try:
            await asyncio.wait_for(proc.wait(), timeout=INTERRUPT_GRACE_S)
        except asyncio.TimeoutError:
            self._signal(proc, signal.SIGKILL if os.name == "posix" else "kill")
            await proc.wait()

    @staticmethod
    def _signal(proc, sig) -> None:
        try:
            if os.name == "posix":
                os.killpg(os.getpgid(proc.pid), sig)
            elif sig == "kill":
                proc.kill()
            else:
                proc.terminate()
        except ProcessLookupError:
            pass
