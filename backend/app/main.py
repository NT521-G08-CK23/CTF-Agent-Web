"""FastAPI app: REST API + SSE log stream for the NYU CTF agent web UI.

Run from the repository root (so `dataset_evaluation` is importable):
    uvicorn backend.app.main:app --reload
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

from .agentlog import load_log
from .config import Settings
from .db import Database
from .private_store import PrivateChallengeStore
from .redact import redact_obj
from .runner import RunManager
from .runtime_docker import ComposeRuntime, NoopRuntime
from .schemas import BatchCreate, RunCreate
from .stats import compute_stats, records_of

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
        settings.log_dir.mkdir(parents=True, exist_ok=True)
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
    def resolve_config(name: str | None) -> str:
        name = name or settings.default_config
        cfg_dir = settings.agent_config_dir.resolve()
        path = (cfg_dir / name).resolve()
        if path.parent != cfg_dir or not path.is_file():
            raise HTTPException(400, f"unknown config '{name}' (see GET /configs)")
        return name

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

    @app.get("/configs")
    async def list_configs():
        d = settings.agent_config_dir
        names = sorted(p.name for p in d.iterdir() if p.suffix in (".yaml", ".yml")) if d.is_dir() else []
        return {"default": settings.default_config, "configs": names}

    # ---- runs -------------------------------------------------------------
    @app.post("/runs", status_code=201)
    async def create_run(body: RunCreate, request: Request):
        config = resolve_config(body.config)
        challenge = lookup(request, body.challenge_id)
        db = request.app.state.db
        run = db.create_run(
            challenge_id=challenge.id, category=challenge.category,
            split=request.app.state.catalog.identity.split, config=config, label=body.label,
            attempt=db.next_attempt(challenge.id, config, body.label))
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

    @app.post("/runs/{run_id}/cancel")
    async def cancel_run(run_id: int, request: Request):
        run = get_run_or_404(request, run_id)
        if run["state"] not in ("queued", "preparing", "running"):
            raise HTTPException(409, f"run is already {run['state']}")
        if not await request.app.state.manager.cancel(run_id):
            raise HTTPException(409, "run is not active in this process")
        return request.app.state.db.get_run(run_id)

    @app.get("/runs/{run_id}/log")
    async def get_run_log(run_id: int, request: Request):
        """Agent conversation for the chat-style replay, REDACTED (flags, keys)."""
        run = get_run_or_404(request, run_id)
        raw = load_log(Path(run["log_path"])) if run["log_path"] else None
        if raw is None:
            raise HTTPException(404, "no JSON log for this run (yet)")
        expected = request.app.state.store.expected_flag(run["challenge_id"])
        return JSONResponse(redact_obj(raw, (expected,) if expected else ()))

    @app.get("/runs/{run_id}/stream")
    async def stream_run(run_id: int, request: Request):
        """SSE: `log` events ({line}, redacted), then one `status` event (run row).
        Honors Last-Event-ID so a reconnecting EventSource gets no duplicates."""
        get_run_or_404(request, run_id)
        db, manager = request.app.state.db, request.app.state.manager
        last = request.headers.get("last-event-id", "")
        start = int(last) + 1 if last.isdigit() else 0

        async def events():
            idx = start
            state = manager.states.get(run_id)
            if state is None:
                for i, line in enumerate(manager.read_stdout(run_id)):
                    if i >= idx:
                        yield sse("log", {"line": line}, i)
            else:
                while True:
                    ping = False
                    async with state.cond:
                        if idx >= len(state.lines) and not state.done:
                            try:
                                await asyncio.wait_for(state.cond.wait(), timeout=HEARTBEAT_S)
                            except asyncio.TimeoutError:
                                ping = True
                        chunk = state.lines[idx:]
                        done = state.done
                    for line in chunk:
                        yield sse("log", {"line": line}, idx)
                        idx += 1
                    if ping and not chunk:
                        yield ": ping\n\n"
                    if done and idx >= len(state.lines):
                        break
            yield sse("status", db.get_run(run_id))

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ---- batches ----------------------------------------------------------
    @app.post("/batches", status_code=201)
    async def create_batch(body: BatchCreate, request: Request):
        """repeats x challenges, queued round by round; attempt = round number."""
        config = resolve_config(body.config)
        challenges = [lookup(request, cid) for cid in body.challenge_ids]
        db, manager = request.app.state.db, request.app.state.manager
        split = request.app.state.catalog.identity.split
        batch_id = db.create_batch(body.note)
        run_ids = []
        for attempt in range(1, body.repeats + 1):
            for ch in challenges:
                run = db.create_run(challenge_id=ch.id, category=ch.category, split=split,
                                    config=config, label=body.label, attempt=attempt,
                                    batch_id=batch_id)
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
                "runs": [{k: r[k] for k in ("id", "challenge_id", "attempt", "state", "eval_status")}
                         for r in runs]}

    # ---- dashboard & exports ---------------------------------------------
    @app.get("/stats")
    async def stats(request: Request, batch_id: int | None = None):
        return compute_stats(request.app.state.db.all_runs(batch_id))

    @app.get("/export/records.csv")
    async def export_csv(request: Request, batch_id: int | None = None):
        """CSV in the team's EvaluationRecord format (dataset_evaluation.exports)."""
        records = records_of(request.app.state.db.all_runs(batch_id))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "records.csv"
            export_records_csv(path, records)
            content = path.read_text(encoding="utf-8")
        return Response(content, media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="records.csv"'})

    return app


app = create_app()
