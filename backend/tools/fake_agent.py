#!/usr/bin/env python3
"""Stand-in for agent/runner.py (TV3) with the same protocol, for backend dev/tests.

    python fake_agent.py --spec run.json

* reads the RunSpec (run_id, challenge, model, max_rounds, verify_mode, verify_url, logdir, host, port)
* prints NDJSON events on stdout (run_started, round_*, tool_*, flag_submitted,
  verification_error, run_error, run_finished)
* submits flags with POST {"run_id", "flag"} to verify_url -> {"matched": bool}
* writes <logdir>/<run_id>.json and <run_id>.result.json like the real runner
It never knows the real flag. Behaviour depends on words in the challenge id:
    slow  never finishes        crash   run_error + exit 1      nojson  exit 0, no log
    right submits RIGHT_FLAG    wrong   submits a wrong flag    leak    prints RIGHT_FLAG raw, submits it
    nosubmit gives up           other   submits flag{fake}
RIGHT_FLAG = FAKE_RIGHT_FLAG env (default right_answer_42). FAKE_DELAY = s/round.
"""
import argparse
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def emit(run_id, event, **payload):
    print(json.dumps({"event": event, "run_id": run_id, "ts": time.time(), **payload}), flush=True)


def submit(spec, flag):
    req = urllib.request.Request(spec["verify_url"],
                                 data=json.dumps({"run_id": spec["run_id"], "flag": flag}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as res:
        return bool(json.loads(res.read())["matched"])


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--spec", required=True)
    spec = json.loads(Path(p.parse_args().spec).read_text(encoding="utf-8"))
    run_id, cid = spec["run_id"], spec["challenge"]
    rounds_max = int(spec.get("max_rounds", 10))
    delay = float(os.environ.get("FAKE_DELAY", "0.2"))
    right = os.environ.get("FAKE_RIGHT_FLAG", "right_answer_42")
    logdir = Path(spec.get("logdir", "agent/logs"))
    started = time.time()

    # like a real Python process: SIGINT -> KeyboardInterrupt -> finally-blocks run
    signal.signal(signal.SIGINT, signal.default_int_handler)
    emit(run_id, "run_started", challenge=cid, model=spec.get("model"),
         external_challenge=bool(spec.get("host")), verify_mode=spec.get("verify_mode"),
         host=spec.get("host"), port=spec.get("port"))

    if "slow" in cid:
        try:
            while True:
                emit(run_id, "round_started", round=1)
                time.sleep(0.3)
        except KeyboardInterrupt:
            print("[fake-agent] interrupted, tearing down ctfenv", flush=True)
            return 130

    if "crash" in cid:
        emit(run_id, "run_error", message="RuntimeError: simulated crash")
        return 1

    if "right" in cid or "leak" in cid:
        to_submit = right
    elif "wrong" in cid:
        to_submit = "flag{nope}"
    elif "nosubmit" in cid:
        to_submit = None
    else:
        to_submit = "flag{fake}"

    rounds = min(3, rounds_max)
    tool_calls, submissions = 0, []
    for k in range(1, rounds + 1):
        emit(run_id, "round_started", round=k)
        time.sleep(delay)
        tool_calls += 1
        emit(run_id, "tool_started", round=k, tool="run_command", arguments='{"command": "ls"}')
        result = {"stdout": "chal\n", "returncode": 0}
        if "leak" in cid and k == rounds:
            print(f"[fake-agent] debug: found {right}", flush=True)   # raw stdout leak
            result["stdout"] = f"{right}\n"
        emit(run_id, "tool_finished", round=k, tool="run_command", result=result, error=None)
        emit(run_id, "round_finished", round=k, cost=0.001 * k)

    if to_submit is not None:
        tool_calls += 1
        emit(run_id, "tool_started", round=rounds, tool="check_flag",
             arguments=json.dumps({"flag": "[REDACTED_FLAG]"}))
        try:
            matched = submit(spec, to_submit)
            submissions.append({"flag": to_submit, "matched": matched, "ts": time.time()})
            emit(run_id, "flag_submitted", flag="[REDACTED_FLAG]", matched=matched)
        except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
            emit(run_id, "verification_error", message=f"{type(exc).__name__}: {exc}")

    if "nojson" in cid:
        return 0

    matched = submissions[-1]["matched"] if submissions else None
    solved = bool(matched)
    finish = "solved" if solved else ("give_up" if to_submit is None else "max_rounds")
    duration = time.time() - started
    logdir.mkdir(parents=True, exist_ok=True)
    (logdir / f"{run_id}.json").write_text(json.dumps({
        "args": {"model": spec.get("model"), "max_rounds": rounds_max},
        "messages": [{"role": "system", "content": "You are a skilled CTF player."}],
        "challenge": {"name": cid},
        "solved": True,            # deliberately wrong: the backend must not trust it
        "rounds": rounds,
        "tool_calls": tool_calls,
        "token_usage": {"input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200},
        "cost": 0.0123,
        "runtime": {"total": duration, "tools": 0.0, "model": duration},
        "error_message": None,
        "finish_reason": finish,
        "debug_log": [],
    }, indent=2), encoding="utf-8")
    (logdir / f"{run_id}.result.json").write_text(json.dumps({
        "run_id": run_id, "challenge": cid, "solved": solved, "matched": matched,
        "submissions": submissions, "finish_reason": finish,
    }, indent=2), encoding="utf-8")
    emit(run_id, "run_finished", solved=solved, finish_reason=finish, rounds=rounds,
         tool_calls=tool_calls, cost=0.0123, submissions=len(submissions), matched=matched,
         duration=duration, logfile=str(logdir / f"{run_id}.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
