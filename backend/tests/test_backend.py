"""End-to-end backend tests with a fake agent and a fake docker CLI.

No Docker, no API key, no NYU checkout needed: a synthetic private dataset is
built in a temp folder. Run from the repo root:  pytest backend/tests
"""
import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config import REPO_ROOT, Settings
from backend.app.db import Database
from backend.app.main import create_app

BACKEND = REPO_ROOT / "backend"
REAL_MANIFEST = REPO_ROOT / "dataset" / "manifests" / "nyu-ctf-bench-v20250206-pilots.public.json"
EXPECTED = "flag{right}"
FINAL = {"finished", "failed", "cancelled"}

# id -> has docker-compose.yml
SYNTHETIC = {
    "2099q-pwn-right": True, "2099q-pwn-wrong": True, "2099q-pwn-nosubmit": True,
    "2099q-pwn-leak": True, "2099q-pwn-crash": True, "2099q-pwn-nojson": True,
    "2099q-pwn-slow": True, "2099q-rev-right": False,
}


def build_dataset(root: Path) -> tuple[Path, Path]:
    """Public manifest (team schema) + private NYU-like index with flags."""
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
    for cid, has_compose in SYNTHETIC.items():
        d = private / "chals" / cid
        d.mkdir(parents=True)
        (d / "challenge.json").write_text(json.dumps({"name": cid, "flag": EXPECTED}))
        if has_compose:
            (d / "docker-compose.yml").write_text("services:\n  server:\n    image: x\n")
        index[cid] = {"path": f"chals/{cid}"}
    dataset_json = private / "development_dataset.json"
    dataset_json.write_text(json.dumps(index))
    return manifest_path, dataset_json


def make_settings(tmp: Path, **overrides) -> Settings:
    manifest, dataset_json = build_dataset(tmp)
    base = dict(
        agent_dir=BACKEND / "tools", agent_python=sys.executable, agent_script="fake_agent.py",
        agent_config_dir=BACKEND / "tools" / "configs", default_config="base_config.yaml",
        agent_version="fake-agent", manifest_path=manifest, dataset_json=dataset_json,
        runtime_mode="compose",
        docker_cmd=(sys.executable, str(BACKEND / "tools" / "fake_docker.py")),
        compose_override=REPO_ROOT / "docker" / "ctf" / "localhost-only.override.yml",
        compose_timeout_s=30, data_dir=tmp / "data", log_dir=tmp / "data" / "logs",
        db_path=tmp / "data" / "app.db",
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DELAY", "0.01")
    docker_log = tmp_path / "docker_calls.jsonl"
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(docker_log))
    opened = []

    def make(**overrides) -> TestClient:
        cm = TestClient(create_app(make_settings(tmp_path, **overrides)))
        opened.append(cm)
        return cm.__enter__()

    def docker_calls():
        if not docker_log.exists():
            return []
        return [json.loads(line)["argv"] for line in docker_log.read_text().splitlines()]

    make.docker_calls = docker_calls
    yield make
    for cm in reversed(opened):
        cm.__exit__(None, None, None)


def wait(client, run_id, wanted=FINAL, timeout=20):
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


# ------------------------------------------------------- flag verification
def test_right_flag_is_verified_success_and_containers_cleaned(env):
    client = env()
    run_id = start(client, "2099q-pwn-right")
    run = wait(client, run_id)
    assert run["state"] == "finished", run
    assert run["eval_status"] == "verified_success" and run["success"] == 1
    rec = run["record"]
    assert rec["success"] is True and rec["dataset_version"] == "vtest"
    assert rec["category"] == "pwn" and rec["rounds"] == 3 and rec["duration_seconds"] is not None
    assert run["runtime_state"] == "cleaned"

    project = run["runtime_resource"]
    assert project.startswith(f"ctf-eval-{run_id}-")
    calls = env.docker_calls()
    assert [c[-2:] if c[-1] == "-d" else c[-2:] for c in calls] == [["up", "-d"], ["down", "--remove-orphans"]]
    for call in calls:
        assert call[:3] == ["compose", "-p", project]
        assert any(arg.endswith("localhost-only.override.yml") for arg in call)


def test_agent_solved_claim_is_not_trusted(env):
    client = env()
    run = wait(client, start(client, "2099q-pwn-wrong"))   # fake log says solved=true
    assert run["state"] == "finished"
    assert run["eval_status"] == "verified_failure" and run["success"] == 0
    assert run["record"]["failure_type"] == "wrong_flag"


def test_no_submission_stays_unverified(env):
    client = env()
    run = wait(client, start(client, "2099q-pwn-nosubmit"))
    assert run["eval_status"] == "unverified" and run["success"] is None


def test_without_private_dataset_everything_is_unverified(env):
    client = env(runtime_mode="none", dataset_json=None, manifest_path=REAL_MANIFEST)
    assert {c["id"] for c in client.get("/challenges").json()} == {
        "2015q-rev-wyvern", "2016q-cry-sleeping_guard", "2016q-pwn-warmup"}
    run = wait(client, start(client, "2016q-pwn-warmup"))
    assert run["state"] == "finished" and run["runtime_state"] == "cleaned"
    assert run["eval_status"] == "unverified"
    assert run["record"]["dataset_version"] == "v20250206"
    assert env.docker_calls() == []
    assert client.get("/health").json()["flag_verification"] is False


# -------------------------------------------------------------- redaction
def test_flag_never_leaves_the_backend(env):
    client = env()
    run_id = start(client, "2099q-pwn-leak")
    with client.stream("GET", f"/runs/{run_id}/stream") as r:
        stream = "".join(r.iter_text())
    run = wait(client, run_id)
    assert run["eval_status"] == "verified_success"
    log_text = client.get(f"/runs/{run_id}/log").text
    csv_text = client.get("/export/records.csv").text
    for text in (stream, log_text, csv_text, json.dumps(run), json.dumps(client.get("/stats").json())):
        assert EXPECTED not in text
    assert "[REDACTED_FLAG]" in stream and "[REDACTED_FLAG]" in log_text


# ----------------------------------------------------------------- runtime
def test_challenge_without_compose_needs_no_container(env):
    client = env()
    run = wait(client, start(client, "2099q-rev-right"))
    assert run["state"] == "finished" and run["eval_status"] == "verified_success"
    assert run["runtime_resource"] is None and env.docker_calls() == []


def test_compose_up_failure_fails_run_and_still_cleans(env, monkeypatch):
    monkeypatch.setenv("FAKE_DOCKER_FAIL", "up")
    client = env()
    run_id = start(client, "2099q-pwn-right")
    run = wait(client, run_id)
    assert run["state"] == "failed" and "compose_up_failed" in run["error"]
    assert run["record"] is None                     # agent never ran
    assert not any("fake-agent" in l for l in client.get(f"/runs/{run_id}/stream").text.splitlines())
    assert [c[-2] for c in env.docker_calls()] == ["up", "down"]


def test_compose_down_failure_is_reported_but_result_kept(env, monkeypatch):
    monkeypatch.setenv("FAKE_DOCKER_FAIL", "down")
    client = env()
    run = wait(client, start(client, "2099q-pwn-right"))
    assert run["state"] == "finished" and run["eval_status"] == "verified_success"
    assert run["runtime_state"] == "cleanup_failed"


def test_compose_mode_forces_sequential_runs(env):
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
    assert run["state"] == "failed" and run["exit_code"] == 2
    assert "exited with code 2" in run["error"] and "simulated crash" in run["error"]
    assert run["eval_status"] == "error" and run["record"]["failure_type"] == "agent"
    assert run["runtime_state"] == "cleaned"


def test_missing_log(env):
    client = env()
    run = wait(client, start(client, "2099q-pwn-nojson"))
    assert run["state"] == "failed" and run["record"]["failure_type"] == "missing_data"


def test_timeout(env):
    client = env(run_timeout_s=1)
    run = wait(client, start(client, "2099q-pwn-slow"))
    assert run["state"] == "failed" and run["record"]["failure_type"] == "timeout"
    assert run["runtime_state"] == "cleaned"


def test_unstartable_agent(env):
    client = env(agent_python="/nonexistent/python")
    run = wait(client, start(client, "2099q-pwn-right"))
    assert run["state"] == "failed" and "cannot start agent" in run["error"]


# ------------------------------------------------------------------ cancel
def test_cancel_running_cleans_up(env):
    client = env()
    run_id = start(client, "2099q-pwn-slow")
    wait(client, run_id, {"running"})
    assert client.post(f"/runs/{run_id}/cancel").status_code == 200
    run = wait(client, run_id)
    assert run["state"] == "cancelled" and run["record"] is None
    assert run["runtime_state"] == "cleaned" and [c[-2] for c in env.docker_calls()] == ["up", "down"]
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
def test_stream_lines_then_status_and_resume(env):
    client = env()
    run_id = start(client, "2099q-pwn-right")
    with client.stream("GET", f"/runs/{run_id}/stream") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        events = parse_sse("".join(r.iter_text()))
    lines = [d["line"] for e, d in events if e == "log"]
    assert lines[0] == "[backend] challenge runtime: ready"
    assert any("round 3/3" in l for l in lines)
    assert events[-1][0] == "status" and events[-1][1]["state"] == "finished"

    resumed = parse_sse(client.get(f"/runs/{run_id}/stream", headers={"Last-Event-ID": "2"}).text)
    assert [d["line"] for e, d in resumed if e == "log"] == lines[3:]


# ------------------------------------------------------ batches and stats
def test_batch_attempts_stats_and_csv(env):
    client = env()
    r = client.post("/batches", json={"challenge_ids": ["2099q-pwn-right", "2099q-pwn-wrong"],
                                      "repeats": 2, "note": "pilot"})
    assert r.status_code == 201
    batch = r.json()
    runs = [wait(client, rid) for rid in batch["run_ids"]]
    assert [r["attempt"] for r in runs] == [1, 1, 2, 2]

    info = client.get(f"/batches/{batch['id']}").json()
    assert info["by_state"] == {"finished": 4} and info["note"] == "pilot"

    stats = client.get(f"/stats?batch_id={batch['id']}").json()
    assert stats["overall"]["verified_runs"] == 4 and stats["overall"]["successful_runs"] == 2
    assert stats["overall"]["success_rate"] == 0.5
    assert stats["overall"]["failure_types"] == {"wrong_flag": 2}
    assert stats["pass_at_k"]["overall"] == {"challenges_verified": 2, "challenges_solved": 1, "rate": 0.5}
    assert stats["by_challenge"]["2099q-pwn-right"]["success_rate"] == 1.0

    csv_lines = client.get(f"/export/records.csv?batch_id={batch['id']}").text.strip().splitlines()
    assert len(csv_lines) == 5 and csv_lines[0].startswith("run_id,challenge_id,dataset_version")


def test_single_runs_count_attempts(env):
    client = env()
    first = wait(client, start(client, "2099q-rev-right"))
    second = wait(client, start(client, "2099q-rev-right"))
    assert (first["attempt"], second["attempt"]) == (1, 2)


def test_list_filters(env):
    client = env()
    ids = [start(client, "2099q-rev-right") for _ in range(3)]
    for rid in ids:
        wait(client, rid)
    page = client.get("/runs?limit=2").json()
    assert page["total"] == 3 and [r["id"] for r in page["items"]] == ids[::-1][:2]
    assert client.get("/runs?state=failed").json()["total"] == 0


# -------------------------------------------------------------- validation
def test_validation(env):
    client = env()
    r = client.post("/runs", json={"challenge_id": "not-in-catalog"})
    assert r.status_code == 422 and r.json()["detail"]["error_code"] == "challenge_not_found"
    assert client.post("/runs", json={"challenge_id": "2099q-rev-right", "config": "nope.yaml"}).status_code == 400
    assert client.post("/runs", json={"challenge_id": "2099q-rev-right",
                                      "config": "../fake_agent.py"}).status_code == 400
    assert client.post("/batches", json={"challenge_ids": ["2099q-rev-right", "nope"]}).status_code == 422
    assert client.get("/runs").json()["total"] == 0          # nothing half-created
    assert client.get("/runs/999").status_code == 404
    assert client.get("/dataset").json()["source_tag"] == "vtest"
    assert "flag" not in json.dumps(client.get("/challenges").json()).lower()


# ----------------------------------------------------------------- restart
def test_interrupted_runs_failed_on_startup(env, tmp_path):
    (tmp_path / "data").mkdir()
    db = Database(tmp_path / "data" / "app.db")
    db.init()
    stuck = db.create_run(challenge_id="x", category=None, split="development", config="c")
    db.update_run(stuck["id"], state="running", runtime_resource="ctf-eval-1-x")
    client = env()
    run = client.get(f"/runs/{stuck['id']}").json()
    assert run["state"] == "failed" and "restart" in run["error"]
