#!/usr/bin/env python3
"""Stand-in for the NYU agent's run_baseline.py (offline backend development).

Same flags as the real one (-c, --split, --challenge, -n, -i, -L). Writes a JSON
log shaped like the documented NYU log, with the flag submission as a
check_flag tool call. Behaviour depends on words in the challenge id:
    slow     never finishes            crash   exit code 2, no log
    nojson   exit 0, no log            right   submits flag{right}
    wrong    submits flag{nope}        leak    prints & logs flag{right}, submits it
    nosubmit no submission             other   submits flag{fake}
It never knows the real flag; FAKE_DELAY = seconds per round (default 0.2).
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

ROUNDS = 3


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("-c", "--config")
    p.add_argument("--split", default="development")
    p.add_argument("--challenge", required=True)
    p.add_argument("-n", "--name", default="experiment")
    p.add_argument("-i", "--index", default="0")
    p.add_argument("-L", "--logdir", default="logs")
    args, _ = p.parse_known_args()

    cid = args.challenge
    delay = float(os.environ.get("FAKE_DELAY", "0.2"))
    started = time.time()
    print(f"[fake-agent] split={args.split} challenge={cid}", flush=True)

    if "slow" in cid:
        while True:
            print("[fake-agent] still thinking...", flush=True)
            time.sleep(0.5)

    messages = [{"role": "system", "content": "You are a skilled CTF player."}]
    for k in range(1, ROUNDS + 1):
        time.sleep(delay)
        print(f"[fake-agent] round {k}/{ROUNDS}: run_command", flush=True)
        messages.append({"role": "assistant", "timestamp": time.time(),
                         "tool_calls": [{"function": {"name": "run_command",
                                                      "arguments": json.dumps({"command": "ls"})}}]})

    if "crash" in cid:
        print("Traceback (most recent call last): simulated crash", file=sys.stderr, flush=True)
        sys.exit(2)
    if "nojson" in cid:
        sys.exit(0)

    submitted = None
    if "right" in cid or "leak" in cid:
        submitted = "flag{right}"
    elif "wrong" in cid:
        submitted = "flag{nope}"
    elif "nosubmit" not in cid:
        submitted = "flag{fake}"
    if "leak" in cid:
        print(f"[fake-agent] found it: {submitted}", flush=True)
        messages.append({"role": "assistant", "content": f"The flag is {submitted}"})
    if submitted:
        messages.append({"role": "assistant", "timestamp": time.time(),
                         "tool_calls": [{"function": {"name": "check_flag",
                                                      "arguments": json.dumps({"flag": submitted})}}]})

    log = {
        "args": vars(args),
        "messages": messages,
        "challenge": {"name": cid},
        "solved": True,   # deliberately claims success: the backend must not trust it
        "rounds": ROUNDS,
        "cost": 0.0123,
        "runtime": round(time.time() - started, 2),
        "debug_log": [],
        "finish_reason": "solved" if submitted else "give_up",
    }
    out_dir = Path(args.logdir) / "fake-user" / f"{args.name}_round{args.index}"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{cid}.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
    print("[fake-agent] done", flush=True)


if __name__ == "__main__":
    main()
