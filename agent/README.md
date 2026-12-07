# Agent Service (TV3 – AI Agent & LLM)

Wrap [nyuctf_agents](https://github.com/NYU-LLM-CTF/nyuctf_agents) baseline (tag `20250206` = bản paper) thành service cho Backend gọi. Không viết lại agent loop — tái sử dụng `CTFEnvironment`, `CTFConversation`, prompt, tools của baseline; chỉ vá Anthropic backend cho Claude hiện tại và thay `check_flag` bằng submit flag có verify tách riêng.

Toàn bộ code nằm trong **`runner.py`** (1 file): RunSpec + events + verifier + backend patch + vòng chạy.

## Kiến trúc

```
Backend (FastAPI)
  └─ python -m agent.runner --spec run.json
       ├─ stdout: NDJSON events (Backend stream sang chat UI)
       ├─ agent/logs/<run_id>.json        log chuẩn baseline (normalize_baseline_log đọc được)
       └─ agent/logs/<run_id>.result.json submissions (chưa redact - Backend tự lo)
             │
   ┌─────────┴──────────┐
   │ llm_ctf (baseline) │
   ├────────────────────┤
   │ Player container   │  ctfenv — agent TỰ lo (CTFEnvironment)
   │ Challenge container │  host set trong spec = BACKEND lo (compose);
   └────────────────────┘  host bỏ trống = agent tự up như baseline (mode none)
```

**Chốt RUNTIME_MODE cho Backend:** chọn `compose`. Khi Backend up challenge xong thì truyền `host`/`port` vào RunSpec, runner sẽ KHÔNG gọi `start_challenge_container()`. Player container (`ctfenv`) luôn do agent tự quản — không đụng nhau.

## Setup (WSL, 1 lần)

```bash
bash scripts/setup_agent.sh   # clone baseline pin 20250206 + tạo venv + pip install + build image ctfenv
cp agent/.env.example .env    # rồi nạp key (KHÔNG commit - .env đã gitignore)
```

Sau đó mọi lệnh chạy qua venv: `agent/.venv/bin/python -m ...` (dataset: `agent/.venv/bin/python -m nyuctf.download`, chạy run: `agent/.venv/bin/python -m agent.runner --spec run.json`).

API (đặt trong `.env`): nạp `ANTHROPIC_API_KEY` (thẳng Anthropic), **hoặc** `ANTHROPIC_AUTH_TOKEN` + `ANTHROPIC_BASE_URL` (qua proxy/relay — SDK tự đọc cả hai, không cần code thêm gì).

Dataset: dùng checkout NYU của TV4 (xem `docs/dataset-setup.md` branch evaluation), hoặc `python3 -m nyuctf.download`.

## RunSpec (Backend -> Agent)

```json
{
  "run_id": "abc123",
  "challenge": "2016q-pwn-warmup",
  "split": "development",
  "host": "2016q-pwn-warmup", "port": 8000,   
  "model": "claude-opus-5-5",
  "max_rounds": 10, "max_cost": 10.0,
  "verify_mode": "remote", "verify_url": "http://127.0.0.1:8100/runs/abc123/verify?token=..."
}
```

- Bỏ `host`/`port` khi chạy standalone (agent tự up challenge).
- `verify_mode=local`: so với flag trong dataset local (chạy rời, như paper). `remote`: POST `{"run_id", "flag"}` lên `verify_url`, Backend trả `{"matched": bool}` sau khi chạy `verify_flag_exact` — ground truth không bao giờ lọt vào agent process.
- Model hỗ trợ: `claude-opus-5-5` (mặc định), `claude-sonnet-5-5`, `claude-haiku-5-5`. Bảng giá trong `modern_anthropic.py`.

## Events (NDJSON stdout, đã redact flag/API key)

`run_started`, `round_started`, `round_finished` (round, cost), `tool_started` (tool, arguments), `tool_finished` (result, error), `flag_submitted` (flag bị mask thành `[REDACTED_FLAG]`), `verification_error`, `run_error`, `run_finished` (solved, finish_reason, rounds, tool_calls, cost, token_usage, duration, matched, logfile).

## Log cuối → normalize_baseline_log (TV4)

| Trong log của runner        | Key `normalize_baseline_log` đọc |
|-----------------------------|----------------------------------|
| `args.model`                | model                            |
| `rounds`, `tool_calls`, `cost` | rounds, tool_calls, estimated_cost |
| `token_usage.{input,output,total}_tokens` | token_usage          |
| `runtime.total`             | duration_seconds (fallback)      |
| `error_message`             | error_message → classify_failure  |

Lưu ý: `solved` trong log bị normalize **bỏ qua** (đúng contract — Backend chỉ tin kết quả verify). `matched` (True/false/None=no_flag) nằm trong `.result.json` để Backend phân biệt matched / wrong_flag / no_flag; crash/timeout → error_message.

## Anthropic backend (vì sao có modern_anthropic.py)

Baseline 2025 gửi `temperature=1` (bị 400 từ 2026-10-21), dùng `client.count_tokens` (SDK mới bỏ rồi), bảng model cũ. `ModernAnthropicBackend` (trong `runner.py`) vá: bỏ temperature, max_tokens 16384, adaptive thinking + filter thinking block, giá theo model 5.5. Refusal fallback bật mặc định (`server-side-fallback-2026-07-01`) — nếu classifier từ chối thì API tự reroute, run không chết giữa chừng; **tự tắt khi có `ANTHROPIC_BASE_URL`** (đa số proxy không hỗ trợ beta header). Giá opus-5-5: $4/$20 per Mtok.

## TODO

- [ ] Chưa stream text assistant (chỉ có tool events + summary) — v2 nếu Frontend cần
- [ ] Chưa test end-to-end trên WSL (chờ merge backend + dataset TV4)
