#!/usr/bin/env bash
# Setup Agent Service (chạy 1 lần trong WSL, cần docker sẵn sàng).
set -euo pipefail
cd "$(dirname "$0")/.."

# 1. Baseline agent pin theo bản paper (tag 20250206)
if [ ! -d agent/baseline ]; then
  git clone --depth 1 --branch 20250206 https://github.com/NYU-LLM-CTF/nyuctf_agents.git agent/baseline
fi
touch agent/baseline/keys.cfg   # baseline bắt buộc file này tồn tại (keys thật mình dùng .env)
# Vá pip mirror cho Dockerfile (mạng về PyPI mặc định quá chậm) — tự áp mỗi lần chạy
sed -i 's|RUN pip install -U pip$|RUN pip install -U pip -i https://pypi.tuna.tsinghua.edu.cn/simple|; s|RUN pip install pwntools gmpy2 angr chepy$|RUN pip install pwntools gmpy2 angr chepy -i https://pypi.tuna.tsinghua.edu.cn/simple|' agent/baseline/Dockerfile

# 2. Python deps trong venv (Ubuntu 24 chặn pip system-wide)
if [ ! -d agent/.venv ]; then
  python3 -m venv agent/.venv
fi
agent/.venv/bin/pip install -r agent/requirements.txt

# 3. Build image player (ctfenv) + docker network (ctfnet) + Ghidra — script của baseline
cd agent/baseline && ./setup.sh
