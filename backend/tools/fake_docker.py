#!/usr/bin/env python3
"""Stand-in for the docker CLI in tests: records argv, never touches Docker.

FAKE_DOCKER_LOG  file to append one JSON line per call
FAKE_DOCKER_FAIL "up" or "down" makes that compose command fail
"""
import json
import os
import sys

args = sys.argv[1:]
log_path = os.environ.get("FAKE_DOCKER_LOG")
if log_path:
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"argv": args, "cwd": os.getcwd()}) + "\n")
fail = os.environ.get("FAKE_DOCKER_FAIL")
if fail and fail in args:
    print(f"simulated failure of compose {fail}", file=sys.stderr)
    sys.exit(1)
