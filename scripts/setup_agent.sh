#!/usr/bin/env bash
# Setup Agent Service (chạy 1 lần trong WSL, cần docker sẵn sàng).
set -euo pipefail
cd "$(dirname "$0")/.."

# 1. Baseline agent pin theo bản paper (tag 20250206)
if [ ! -d agent/baseline ]; then
  git clone --depth 1 --branch 20250206 https://github.com/NYU-LLM-CTF/nyuctf_agents.git agent/baseline
fi

# 2. Python deps
pip install -r agent/requirements.txt

# 3. Build image player (ctfenv) + docker network (ctfnet) — script của baseline
cd agent/baseline && ./setup.sh
