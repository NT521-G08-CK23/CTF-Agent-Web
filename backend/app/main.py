"""FastAPI app: REST API + SSE log stream for the NYU CTF agent web UI.

Run from the repository root (so `dataset_evaluation` is importable):
    uvicorn backend.app.main:app --reload --port 8100
"""
from __future__ import annotations

import asyncio
import json
import logging
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse

from dataset_evaluation.catalog import ChallengeCatalog, ChallengeNotFoundError
from dataset_evaluation.exports import export_records_csv

from .agentlog import load_json
from .config import Settings
from .db import Database
from .private_store import PrivateChallengeStore
from .redact import redact_obj
from .runner import RunManager, VerifyError
from .runtime_docker import ComposeRuntime, NoopRuntime
from .schemas import BatchCreate, RunCreate, RunOptions, VerifyRequest
from .stats import compute_stats, export_records

HEARTBEAT_S = 15
log = logging.getLogger("backend")


def sse(event: str, data, event_id: int | None = None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = (settings or Settings.from_env()).effective()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        db = Database(settings.db_path)
        db.init()
        for run in db.fail_interrupted():
            if run.get("runtime_resource"):
                log.warning("run %s was interrupted; clean its containers with: "
                            "docker compose -p %s down", run["id"], run["runtime_resource"])
        catalog = ChallengeCatalog.from_file(settings.manifest_path)
        store = PrivateChallengeStore(settings.dataset_json)
        runtime = (ComposeRuntime(store, settings.docker_cmd, settings.compose_override,
                                  settings.compose_timeout_s)
                   if settings.runtime_mode == "compose" else NoopRuntime())
        app.state.db = db
        app.state.catalog = catalog
        app.state.store = store
        app.state.manager = RunManager(settings, db, catalog, runtime, store)
        yield
        await app.state.manager.shutdown()

    app = FastAPI(title="CTF-Agent-Web backend", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins),
                       allow_methods=["*"], allow_headers=["*"])

    # ---- helpers ----------------------------------------------------------
    def resolve_options(body: RunOptions) -> dict:
        model = body.model or settings.default_model
        if model not in settings.models:
            raise HTTPException(422, {"error_code": "unsupported_model", "models": list(settings.models)})
        return {"model": model,
                "max_rounds": body.max_rounds or settings.default_max_rounds,
                "max_cost": body.max_cost or settings.default_max_cost,
                "label": body.label}

    def lookup(request: Request, challenge_id: str):
        try:
            return request.app.state.catalog.get(challenge_id)
        except ChallengeNotFoundError:
            raise HTTPException(422, {"error_code": "challenge_not_found",
                                      "challenge_id": challenge_id}) from None

    def get_run_or_404(request: Request, run_id: int) -> dict:
        run = request.app.state.db.get_run(run_id)
        if run is None:
            raise HTTPException(404, f"run {run_id} not found")
        return run

    # ---- meta -------------------------------------------------------------
    @app.get("/health")
    async def health(request: Request):
        return {"status": "ok", "runtime_mode": settings.runtime_mode,
                "private_dataset": request.app.state.store.available,
                "flag_verification": request.app.state.store.available}

    @app.get("/dataset")
    async def dataset(request: Request):
        return request.app.state.catalog.identity.as_dict()

    @app.get("/challenges")
    async def list_challenges(request: Request):
        """Public metadata only (team catalog): id, name, category, description, agent_files."""
        return request.app.state.catalog.list_public()

    @app.get("/models")
    async def list_models():
        return {"default": settings.default_model, "models": list(settings.models),
                "default_max_rounds": settings.default_max_rounds,
                "default_max_cost": settings.default_max_cost}

    # ---- runs -------------------------------------------------------------
    @app.post("/runs", status_code=201)
    async def create_run(body: RunCreate, request: Request):
        opts = resolve_options(body)
        challenge = lookup(request, body.challenge_id)
        db = request.app.state.db
        run = db.create_run(
            challenge_id=challenge.id, category=challenge.category,
            split=request.app.state.catalog.identity.split, **opts,
            attempt=db.next_attempt(challenge.id, opts["model"], opts["label"]))
        request.app.state.manager.submit(run["id"])
        return run

    @app.get("/runs")
    async def list_runs(request: Request, state: str | None = None,
                        challenge_id: str | None = None, batch_id: int | None = None,
                        limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
        items, total = request.app.state.db.list_runs(
            state=state, challenge_id=challenge_id, batch_id=batch_id, limit=limit, offset=offset)
        return {"items": items, "total": total}

    @app.get("/runs/{run_id}")
    async def get_run(run_id: int, request: Request):
        return get_run_or_404(request, run_id)

    @app.get("/runs/{run_id}/flag")
    async def get_run_flag(run_id: int, request: Request):
        """Return the matched flag only after backend verification succeeded."""
        run = get_run_or_404(request, run_id)
        if run.get("verification") != "matched":
            raise HTTPException(404, "flag unavailable for unmatched run")
        flag = request.app.state.store.expected_flag(run["challenge_id"])
        if not flag:
            raise HTTPException(404, "flag unavailable")
        return {"flag": flag}

    @app.post("/runs/{run_id}/cancel")
    async def cancel_run(run_id: int, request: Request):
        run = get_run_or_404(request, run_id)
        if run["state"] not in ("queued", "preparing", "running"):
            raise HTTPException(409, f"run is already {run['state']}")
        if not await request.app.state.manager.cancel(run_id):
            raise HTTPException(409, "run is not active in this process")
        return request.app.state.db.get_run(run_id)

    @app.post("/runs/{run_id}/verify")
    async def verify_flag(run_id: int, body: VerifyRequest, request: Request, token: str = ""):
        """Called by the agent's check_flag tool (verify_mode=remote), not by the UI.
        Needs the per-run token embedded in the RunSpec's verify_url."""
        if body.run_id is not None and body.run_id != str(run_id):
            raise HTTPException(400, {"error_code": "run_id_mismatch"})
        try:
            matched = request.app.state.manager.verify(run_id, token, body.flag)
        except VerifyError as exc:
            raise HTTPException(exc.status, {"error_code": exc.code}) from None
        return {"matched": matched}

    @app.get("/runs/{run_id}/log")
    async def get_run_log(run_id: int, request: Request):
        """Agent conversation for the chat-style replay, REDACTED (flags, keys)."""
        run = get_run_or_404(request, run_id)
        raw = load_json(Path(run["log_path"])) if run["log_path"] else None
        if raw is None:
            raise HTTPException(404, "no JSON log for this run (yet)")
        expected = request.app.state.store.expected_flag(run["challenge_id"])
        return JSONResponse(redact_obj(raw, (expected,) if expected else ()))

    @app.get("/runs/{run_id}/stream")
    async def stream_run(run_id: int, request: Request):
        """SSE, all payloads redacted:
          event `agent`  one agent NDJSON event (run_started, round_started, tool_started,
                         tool_finished, flag_submitted, verification_error, run_error, run_finished)
          event `log`    {"line": ...} backend notes and non-JSON agent output
          event `status` final run row, then the stream ends
        Honors Last-Event-ID so a reconnecting EventSource gets no duplicates."""
        get_run_or_404(request, run_id)
        db, manager = request.app.state.db, request.app.state.manager
        last = request.headers.get("last-event-id", "")
        start = int(last) + 1 if last.isdigit() else 0

        async def events():
            idx = start
            state = manager.states.get(run_id)
            if state is None:
                for i, entry in enumerate(manager.read_stream(run_id)):
                    if i >= idx:
                        yield sse(entry["kind"], entry["data"], i)
            else:
                while True:
                    ping = False
                    async with state.cond:
                        if idx >= len(state.entries) and not state.done:
                            try:
                                await asyncio.wait_for(state.cond.wait(), timeout=HEARTBEAT_S)
                            except asyncio.TimeoutError:
                                ping = True
                        chunk = state.entries[idx:]
                        done = state.done
                    for entry in chunk:
                        yield sse(entry["kind"], entry["data"], idx)
                        idx += 1
                    if ping and not chunk:
                        yield ": ping\n\n"
                    if done and idx >= len(state.entries):
                        break
            yield sse("status", db.get_run(run_id))

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ---- batches ----------------------------------------------------------
    @app.post("/batches", status_code=201)
    async def create_batch(body: BatchCreate, request: Request):
        """repeats x challenges, queued round by round; attempt = round number."""
        opts = resolve_options(body)
        challenges = [lookup(request, cid) for cid in body.challenge_ids]
        db, manager = request.app.state.db, request.app.state.manager
        split = request.app.state.catalog.identity.split
        batch_id = db.create_batch(body.note)
        run_ids = []
        for attempt in range(1, body.repeats + 1):
            for ch in challenges:
                run = db.create_run(challenge_id=ch.id, category=ch.category, split=split,
                                    **opts, attempt=attempt, batch_id=batch_id)
                run_ids.append(run["id"])
        for run_id in run_ids:
            manager.submit(run_id)
        return {"id": batch_id, "run_ids": run_ids}

    @app.get("/batches/{batch_id}")
    async def get_batch(batch_id: int, request: Request):
        db = request.app.state.db
        batch = db.get_batch(batch_id)
        if batch is None:
            raise HTTPException(404, f"batch {batch_id} not found")
        runs = db.all_runs(batch_id)
        by_state: dict[str, int] = {}
        for r in runs:
            by_state[r["state"]] = by_state.get(r["state"], 0) + 1
        return {**batch, "by_state": by_state,
                "runs": [{k: r[k] for k in ("id", "challenge_id", "attempt", "state", "verification")}
                         for r in runs]}

    # ---- dashboard & exports ---------------------------------------------
    @app.get("/stats")
    async def stats(request: Request, batch_id: int | None = None):
        """Team aggregate_records. With batch_id the batch is the benchmark scope
        (benchmark_success_rate, verified_only_success_rate, pass@k); without it
        those are None (ad-hoc runs are not a benchmark)."""
        return compute_stats(request.app.state.db.all_runs(batch_id), batch_id=batch_id,
                             dataset_version=request.app.state.catalog.identity.source_tag,
                             agent_version=settings.agent_version)

    @app.get("/export/records.csv")
    async def export_csv(request: Request, batch_id: int | None = None):
        """CSV in the team's EvaluationRecord format (dataset_evaluation.exports);
        with batch_id, runs without a result are exported as status=missing."""
        records = export_records(request.app.state.db.all_runs(batch_id), batch_id=batch_id,
                                 dataset_version=request.app.state.catalog.identity.source_tag,
                                 agent_version=settings.agent_version)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "records.csv"
            export_records_csv(path, records)
            content = path.read_text(encoding="utf-8")
        return Response(content, media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="records.csv"'})

    return app


app = create_app()
