"""End-to-end backend tests: real HTTP server (the agent must reach /verify),
fake agent speaking the TV3 protocol, fake docker CLI, synthetic private dataset.
No Docker, API key or NYU checkout needed. Run from the repo root:
    pytest backend/tests -q
"""
import json
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

from backend.app.config import REPO_ROOT, Settings
from backend.app.db import Database
from backend.app.main import create_app

BACKEND = REPO_ROOT / "backend"
REAL_MANIFEST = REPO_ROOT / "dataset" / "manifests" / "nyu-ctf-bench-v20250206-pilots.public.json"
EXPECTED = "right_answer_42"      # no flag{...} shape: only exact-match redaction can hide it
FINAL = {"finished", "failed", "cancelled"}

# id -> (compose, box, internal_port)
SYNTHETIC = {
    "2099q-pwn-right": (True, "warmup-box", 8000), "2099q-pwn-wrong": (True, "warmup-box", 8000),
    "2099q-pwn-nosubmit": (True, "warmup-box", 8000), "2099q-pwn-leak": (True, "warmup-box", 8000),
    "2099q-pwn-crash": (True, "warmup-box", 8000), "2099q-pwn-nojson": (True, "warmup-box", 8000),
    "2099q-pwn-slow": (True, "warmup-box", 8000), "2099q-rev-right": (False, None, None),
}


def build_dataset(root: Path) -> tuple[Path, Path]:
    manifest = {
        "schema_version": "1.0",
        "dataset": {"name": "Synthetic", "source_repository": "local", "source_tag": "vtest",
                    "source_commit": "0" * 40, "split": "development",
                    "development_challenge_count": len(SYNTHETIC)},
        "challenges": [{"id": cid, "name": cid, "category": cid.split("-")[1],
                        "description": "synthetic", "agent_files": ["chal"]} for cid in SYNTHETIC],
    }
    manifest_path = root / "manifest.public.json"
    manifest_path.write_text(json.dumps(manifest))
    private = root / "private"
    index = {}
    for cid, (compose, box, port) in SYNTHETIC.items():
        d = private / "chals" / cid
        d.mkdir(parents=True)
        meta = {"name": cid, "flag": EXPECTED, "compose": compose, "description": "x"}
        if box:
            meta.update(box=box, internal_port=port)
        (d / "challenge.json").write_text(json.dumps(meta))
        if compose:
            (d / "docker-compose.yml").write_text("services:\n  server:\n    image: x\n")
        index[cid] = {"path": f"chals/{cid}", "year": "2099", "event": "CSAW-Quals"}
    dataset_json = private / "development_dataset.json"
    dataset_json.write_text(json.dumps(index))
    return manifest_path, dataset_json


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, settings: Settings, port: int):
        self.server = uvicorn.Server(uvicorn.Config(create_app(settings), host="127.0.0.1",
                                                    port=port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started:
            if time.time() > deadline:
                raise RuntimeError("server did not start")
            time.sleep(0.02)
        self.client = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30)

    def stop(self):
        self.client.close()
        self.server.should_exit = True
        self.thread.join(timeout=60)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DELAY", "0.01")
    monkeypatch.setenv("FAKE_RIGHT_FLAG", EXPECTED)
    docker_log = tmp_path / "docker_calls.jsonl"
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(docker_log))
    manifest, dataset_json = build_dataset(tmp_path)
    servers = []

    def make(**overrides) -> httpx.Client:
        port = free_port()
        base = dict(
            agent_dir=REPO_ROOT, agent_python=sys.executable,
            agent_args=("backend/tools/fake_agent.py",), agent_version="fake-agent",
            models=("z-ai/glm-5.3", "deepseek/deepseek-v4.1-flash"), default_model="z-ai/glm-5.3",
            default_max_rounds=10, default_max_cost=10.0,
            backend_url=f"http://127.0.0.1:{port}", max_submissions=50,
            manifest_path=manifest, dataset_json=dataset_json, runtime_mode="compose",
            docker_cmd=(sys.executable, str(BACKEND / "tools" / "fake_docker.py")),
            compose_override=REPO_ROOT / "docker" / "ctf" / "localhost-only.override.yml",
            compose_timeout_s=30, data_dir=tmp_path / "data", db_path=tmp_path / "data" / "app.db",
        )
        base.update(overrides)
        server = Server(Settings(**base), port)
        servers.append(server)
        return server.client

    def docker_calls():
        if not docker_log.exists():
            return []
        return [json.loads(line)["argv"] for line in docker_log.read_text().splitlines()]

    make.docker_calls = docker_calls
    make.tmp = tmp_path
    yield make
    for server in reversed(servers):
        server.stop()


def wait(client, run_id, wanted=FINAL, timeout=30):
    deadline = time.time() + timeout
    run = None
    while time.time() < deadline:
        run = client.get(f"/runs/{run_id}").json()
        if run["state"] in wanted:
            return run
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} never reached {wanted}: {run}")


def start(client, cid, **extra) -> int:
    r = client.post("/runs", json={"challenge_id": cid, **extra})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def parse_sse(text):
    out = []
    for block in text.split("\n\n"):
        event = data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if event:
            out.append((event, data))
    return out


def spec_of(env, run_id):
    return json.loads((env.tmp / "data" / "runs" / str(run_id) / "spec.json").read_text())


# ------------------------------------------------------------ verification
def test_matched_run_full_protocol(env):
    client = env()
    run_id = start(client, "2099q-pwn-right", model="deepseek/deepseek-v4.1-flash", max_rounds=7, label="pilot")
    run = wait(client, run_id)
    assert run["state"] == "finished", run
    assert run["verification"] == "matched" and run["submissions"] == 1
    assert run["eval_status"] == "verified_success" and run["success"] == 1
    rec = run["record"]
    assert rec["model"] == "deepseek/deepseek-v4.1-flash" and rec["tool_calls"] == 4 and rec["rounds"] == 3
    assert rec["duration_seconds"] is not None and rec["token_usage"]["total_tokens"] == 1200

    spec = spec_of(env, run_id)
    assert spec["challenge"] == "2099q-pwn-right" and spec["model"] == "deepseek/deepseek-v4.1-flash"
    assert spec["max_rounds"] == 7 and spec["verify_mode"] == "remote"
    assert (spec["host"], spec["port"]) == ("warmup-box", 8000)      # backend owns the container
    assert spec["verify_url"].startswith(f"http://127.0.0.1:") and "token=" in spec["verify_url"]
    assert EXPECTED not in json.dumps(spec)

    project = run["runtime_resource"]
    assert project.startswith(f"ctf-eval-{run_id}-")
    assert [c[-1] if c[-1] == "-d" else c[-3] for c in env.docker_calls()] == ["-d", "down"]


def test_wrong_flag_and_solved_claim_ignored(env):
    client = env()
    run = wait(client, start(client, "2099q-pwn-wrong"))     # fake log says solved=true
    assert run["state"] == "finished"
    assert run["verification"] == "wrong_flag" and run["success"] == 0
    assert run["record"]["failure_type"] == "wrong_flag"


def test_no_submission_is_no_flag(env):
    client = env()
    run = wait(client, start(client, "2099q-pwn-nosubmit"))
    assert run["state"] == "finished" and run["verification"] == "no_flag"
    assert run["submissions"] == 0


def test_without_private_dataset_is_checker_error(env):
    client = env(runtime_mode="none", dataset_json=None, manifest_path=REAL_MANIFEST)
    assert {c["id"] for c in client.get("/challenges").json()} == {
        "2015q-rev-wyvern", "2016q-cry-sleeping_guard", "2016q-pwn-warmup"}
    run_id = start(client, "2016q-pwn-warmup")
    run = wait(client, run_id)
    assert run["state"] == "finished" and run["verification"] == "checker_error"
    assert "host" not in spec_of(env, run_id) and "dataset" not in spec_of(env, run_id)
    events = parse_sse(client.get(f"/runs/{run_id}/stream").text)
    assert any(e == "agent" and d["event"] == "verification_error" for e, d in events)
    assert env.docker_calls() == []


# ---------------------------------------------------------- verify endpoint
def test_verify_endpoint_rejects_bad_token_and_finished_runs(env):
    client = env()
    run_id = start(client, "2099q-pwn-slow")
    wait(client, run_id, {"running"})
    token = spec_of(env, run_id)["verify_url"].split("token=")[1]
    assert client.post(f"/runs/{run_id}/verify?token=nope", json={"flag": EXPECTED}).status_code == 403
    assert client.post(f"/runs/{run_id}/verify", json={"flag": EXPECTED}).status_code == 403
    assert client.post(f"/runs/{run_id}/verify?token={token}",
                       json={"run_id": "999", "flag": "x"}).status_code == 400
    r = client.post(f"/runs/{run_id}/verify?token={token}", json={"run_id": str(run_id), "flag": "nah"})
    assert r.status_code == 200 and r.json() == {"matched": False}
    client.post(f"/runs/{run_id}/cancel")
    wait(client, run_id)
    assert client.post(f"/runs/{run_id}/verify?token={token}", json={"flag": EXPECTED}).status_code in (403, 409)


def test_submission_limit(env):
    client = env(max_submissions=2)
    run_id = start(client, "2099q-pwn-slow")
    wait(client, run_id, {"running"})
    token = spec_of(env, run_id)["verify_url"].split("token=")[1]
    codes = [client.post(f"/runs/{run_id}/verify?token={token}", json={"flag": "x"}).status_code
             for _ in range(3)]
    assert codes == [200, 200, 429]
    client.post(f"/runs/{run_id}/cancel")
    wait(client, run_id)


# --------------------------------------------------------------- redaction
def test_flag_never_leaves_the_backend(env):
    client = env()
    run_id = start(client, "2099q-pwn-leak")
    with client.stream("GET", f"/runs/{run_id}/stream") as r:
        stream = "".join(r.iter_text())
    run = wait(client, run_id)
    assert run["verification"] == "matched"
    log_text = client.get(f"/runs/{run_id}/log").text
    result_file = env.tmp / "data" / "runs" / str(run_id) / "agent-logs" / f"{run_id}.result.json"
    stored = (env.tmp / "data" / "runs" / str(run_id) / "stream.ndjson").read_text()
    for text in (stream, log_text, stored, result_file.read_text(), json.dumps(run),
                 client.get("/export/records.csv").text, client.get("/stats").text):
        assert EXPECTED not in text
    assert "[REDACTED_FLAG]" in stream
    assert client.get(f"/runs/{run_id}/flag").json() == {"flag": EXPECTED}

    wrong_id = start(client, "2099q-pwn-wrong")
    wait(client, wrong_id)
    assert client.get(f"/runs/{wrong_id}/flag").status_code == 404


# ----------------------------------------------------------------- runtime
def test_challenge_without_compose_runs_without_container(env):
    client = env()
    run_id = start(client, "2099q-rev-right")
    run = wait(client, run_id)
    assert run["state"] == "finished" and run["verification"] == "matched"
    assert run["runtime_state"] == "cleaned" and run["runtime_resource"] is None
    assert "host" not in spec_of(env, run_id) and env.docker_calls() == []


def test_compose_up_failure_fails_before_agent(env, monkeypatch):
    monkeypatch.setenv("FAKE_DOCKER_FAIL", "up")
    client = env()
    run_id = start(client, "2099q-pwn-right")
    run = wait(client, run_id)
    assert run["state"] == "failed" and "compose_up_failed" in run["error"]
    assert run["record"] is None and not (env.tmp / "data" / "runs" / str(run_id) / "spec.json").exists()
    assert [c[-3] if "down" in c else c[-2] for c in env.docker_calls()] == ["up", "down"]


def test_compose_down_failure_keeps_result(env, monkeypatch):
    monkeypatch.setenv("FAKE_DOCKER_FAIL", "down")
    client = env()
    run = wait(client, start(client, "2099q-pwn-right"))
    assert run["verification"] == "matched" and run["runtime_state"] == "cleanup_failed"


def test_compose_mode_is_sequential(env):
    client = env(max_concurrent=4)
    a, b = start(client, "2099q-pwn-slow"), start(client, "2099q-pwn-right")
    wait(client, a, {"running"})
    assert client.get(f"/runs/{b}").json()["state"] == "queued"
    client.post(f"/runs/{a}/cancel")
    assert wait(client, b)["state"] == "finished"


# ---------------------------------------------------------------- failures
def test_agent_crash(env):
    client = env()
    run = wait(client, start(client, "2099q-pwn-crash"))
    assert run["state"] == "failed" and run["exit_code"] == 1
    assert run["verification"] is None and run["eval_status"] == "error"
    assert "simulated crash" in run["error"] and run["runtime_state"] == "cleaned"


def test_missing_log(env):
    client = env()
    run = wait(client, start(client, "2099q-pwn-nojson"))
    assert run["state"] == "failed" and run["record"]["failure_type"] == "missing_data"


def test_timeout_interrupts_agent(env):
    client = env(run_timeout_s=1)
    run_id = start(client, "2099q-pwn-slow")
    run = wait(client, run_id)
    assert run["state"] == "failed" and run["record"]["failure_type"] == "timeout"
    lines = [d.get("line", "") for e, d in parse_sse(client.get(f"/runs/{run_id}/stream").text) if e == "log"]
    assert any("tearing down ctfenv" in l for l in lines)       # got SIGINT, not SIGKILL


def test_unstartable_agent(env):
    client = env(agent_python="/nonexistent/python")
    run = wait(client, start(client, "2099q-pwn-right"))
    assert run["state"] == "failed" and "cannot start agent" in run["error"]


# ------------------------------------------------------------------ cancel
def test_cancel_running(env):
    client = env()
    run_id = start(client, "2099q-pwn-slow")
    wait(client, run_id, {"running"})
    assert client.post(f"/runs/{run_id}/cancel").status_code == 200
    run = wait(client, run_id)
    assert run["state"] == "cancelled" and run["record"] is None and run["runtime_state"] == "cleaned"
    assert client.post(f"/runs/{run_id}/cancel").status_code == 409


def test_cancel_queued(env):
    client = env()
    a, b = start(client, "2099q-pwn-slow"), start(client, "2099q-pwn-right")
    wait(client, a, {"running"})
    assert client.post(f"/runs/{b}/cancel").json()["state"] == "cancelled"
    client.post(f"/runs/{a}/cancel")
    wait(client, a)
    assert client.get(f"/runs/{b}").json()["state"] == "cancelled"


# --------------------------------------------------------------------- SSE
def test_stream_agent_events_then_status_and_resume(env):
    client = env()
    run_id = start(client, "2099q-pwn-right")
    with client.stream("GET", f"/runs/{run_id}/stream") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        events = parse_sse("".join(r.iter_text()))
    names = [d["event"] for e, d in events if e == "agent"]
    assert names[0] == "run_started" and names[-1] == "run_finished"
    assert "flag_submitted" in names and "tool_finished" in names
    assert events[0] == ("log", {"line": "[backend] challenge runtime: ready"})
    assert events[-1][0] == "status" and events[-1][1]["verification"] == "matched"

    resumed = parse_sse(client.get(f"/runs/{run_id}/stream", headers={"Last-Event-ID": "2"}).text)
    assert resumed[:-1] == events[3:-1]


# ------------------------------------------------------- batches and stats
def test_batch_benchmark_stats_and_csv(env):
    client = env()
    r = client.post("/batches", json={"challenge_ids": ["2099q-pwn-right", "2099q-pwn-wrong",
                                                        "2099q-pwn-nosubmit", "2099q-pwn-crash"],
                                      "repeats": 2, "note": "pilot"})
    assert r.status_code == 201
    batch = r.json()
    runs = [wait(client, rid) for rid in batch["run_ids"]]
    assert [x["attempt"] for x in runs] == [1, 1, 1, 1, 2, 2, 2, 2]

    stats = client.get(f"/stats?batch_id={batch['id']}").json()
    ov = stats["evaluation"]["overall"]
    assert stats["scope"] == {"batch_id": batch["id"], "benchmark_runs": 8}
    assert ov["benchmark_runs"] == 8 and ov["benchmark_matched_runs"] == 2
    assert ov["benchmark_success_rate"] == 0.25          # no_flag and crash count as failures
    assert ov["verified_only_success_rate"] == 0.5       # matched / (matched + wrong_flag)
    assert ov["benchmark_no_flag_runs"] == 2 and ov["benchmark_wrong_flag_runs"] == 2
    assert ov["benchmark_failure_types"] == {"agent": 2, "no_flag": 2, "wrong_flag": 2}
    assert stats["pass_at_k"]["overall"] == {"challenges": 4, "solved": 1, "rate": 0.25}
    assert stats["by_model"]["z-ai/glm-5.3"]["benchmark_success_rate"] == 0.25
    statuses = {r["record"]["status"] for r in runs}
    assert statuses == {"verified_success", "verified_failure", "no_flag", "error"}

    # ad-hoc stats (no batch) are not a benchmark: rates stay None, per the team contract
    adhoc = client.get("/stats").json()
    assert adhoc["scope"] is None and adhoc["pass_at_k"] is None
    assert adhoc["evaluation"]["overall"]["benchmark_success_rate"] is None
    assert adhoc["evaluation"]["overall"]["matched_runs"] == 2

    csv_lines = client.get(f"/export/records.csv?batch_id={batch['id']}").text.strip().splitlines()
    assert len(csv_lines) == 9 and csv_lines[0].startswith("run_id,challenge_id,dataset_version")
    assert csv_lines[0].endswith("operational_failure_type")


def test_batch_runs_without_result_count_as_missing(env, monkeypatch):
    monkeypatch.setenv("FAKE_DOCKER_FAIL", "up")      # pwn: compose fails -> agent never runs
    client = env()
    batch = client.post("/batches", json={"challenge_ids": ["2099q-pwn-right", "2099q-rev-right"]}).json()
    runs = [wait(client, rid) for rid in batch["run_ids"]]
    assert [r["state"] for r in runs] == ["failed", "finished"] and runs[0]["record"] is None
    ov = client.get(f"/stats?batch_id={batch['id']}").json()["evaluation"]["overall"]
    assert ov["benchmark_runs"] == 2 and ov["benchmark_missing_runs"] == 1
    assert ov["benchmark_success_rate"] == 0.5 and ov["verified_only_success_rate"] == 1.0
    csv_text = client.get(f"/export/records.csv?batch_id={batch['id']}").text
    assert ",missing," in csv_text


def test_attempts_list_and_models(env):
    client = env()
    ids = [start(client, "2099q-rev-right") for _ in range(3)]
    runs = [wait(client, rid) for rid in ids]
    assert [r["attempt"] for r in runs] == [1, 2, 3]
    page = client.get("/runs?limit=2").json()
    assert page["total"] == 3 and [r["id"] for r in page["items"]] == ids[::-1][:2]
    assert client.get("/models").json()["default"] == "z-ai/glm-5.3"


# -------------------------------------------------------------- validation
def test_validation(env):
    client = env()
    r = client.post("/runs", json={"challenge_id": "not-in-catalog"})
    assert r.status_code == 422 and r.json()["detail"]["error_code"] == "challenge_not_found"
    r = client.post("/runs", json={"challenge_id": "2099q-rev-right", "model": "gpt-4"})
    assert r.status_code == 422 and r.json()["detail"]["error_code"] == "unsupported_model"
    assert client.post("/runs", json={"challenge_id": "2099q-rev-right", "max_rounds": 0}).status_code == 422
    assert client.post("/batches", json={"challenge_ids": ["2099q-rev-right", "nope"]}).status_code == 422
    assert client.get("/runs").json()["total"] == 0
    assert client.get("/runs/999").status_code == 404
    assert "flag" not in json.dumps(client.get("/challenges").json()).lower()


# ----------------------------------------------------------------- restart
def test_old_schema_and_interrupted_runs(env):
    data = env.tmp / "data"
    data.mkdir()
    import sqlite3
    conn = sqlite3.connect(data / "app.db")
    conn.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY, challenge TEXT)")   # v1 dev DB
    conn.commit()
    conn.close()
    client = env()
    assert client.get("/runs").json()["total"] == 0
    db = Database(data / "app.db")
    stuck = db.create_run(challenge_id="x", category=None, split="development",
                          model="z-ai/glm-5.3", max_rounds=1, max_cost=1.0)
    db.update_run(stuck["id"], state="running")
    db2 = Database(data / "app.db")
    assert [r["id"] for r in db2.fail_interrupted()] == [stuck["id"]]


def test_models_follow_agent_supported_models(tmp_path):
    from backend.app.config import agent_supported_models
    runner = tmp_path / "runner.py"
    runner.write_text('import x\nSUPPORTED_MODELS = ("a/m1", "b/m2")\n')
    assert agent_supported_models(runner) == ("a/m1", "b/m2")
    assert agent_supported_models(REPO_ROOT / "agent" / "runner.py")[0] == "z-ai/glm-5.3"
    assert agent_supported_models(tmp_path / "missing.py")      # falls back, never empty


def test_default_port_avoids_challenge_port(monkeypatch, caplog):
    from backend.app.config import DEFAULT_BACKEND_PORT
    monkeypatch.delenv("BACKEND_URL", raising=False)
    assert Settings.from_env().backend_url.endswith(f":{DEFAULT_BACKEND_PORT}") and DEFAULT_BACKEND_PORT != 8000
    monkeypatch.setenv("BACKEND_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("RUNTIME_MODE", "compose")
    with caplog.at_level("WARNING"):
        Settings.from_env().effective()
    assert "port 8000" in caplog.text
