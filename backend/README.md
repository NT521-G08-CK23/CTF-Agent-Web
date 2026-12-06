# Backend API & System Integration (Thành viên 2)

FastAPI + SQLite, nối 3 phần của nhóm: `dataset_evaluation` (TV4, nhánh `feature/evaluation`),
Agent Service `agent/runner.py` (TV3, nhánh `feature/agent`) và Web UI (TV1).

```
POST /runs ─► catalog kiểm tra challenge_id, model
          ─► prepare: docker compose up (project ctf-eval-<run_id>-…, port bind 127.0.0.1)
          ─► ghi RunSpec ─► agent: <python> -m agent.runner --spec data/runs/<id>/spec.json
                │  stdout NDJSON ──► redact ──► SSE /runs/{id}/stream ──► chat UI
                │  check_flag ──► POST /runs/{id}/verify?token=… ──► verify_flag_exact ──► {"matched"}
          ─► đọc agent-logs/<id>.json ─► normalize_baseline_log ─► EvaluationRecord
          ─► cleanup: compose down đúng project của run
```

Trạng thái run: `queued → preparing → running → cleaning → finished | failed | cancelled`.

## Kết quả chấm (chốt của nhóm 05/12)

Backend tự quyết `verification` từ các lần nộp flag **chính nó đã chấm** (không tin `solved` hay
`matched` do tiến trình agent ghi):

| `verification` | Khi nào |
|---|---|
| `matched` | có lần nộp khớp flag đúng |
| `wrong_flag` | có nộp, không lần nào khớp |
| `no_flag` | agent chạy xong mà không nộp |
| `checker_error` | backend không chấm được (thiếu dataset private / không đọc được flag) |
| `null` + `error` | agent crash, timeout, lỗi kết nối |

`GET /stats` dùng `aggregate_records` của TV4 theo đúng hợp đồng trong `docs/dataset-evaluation/README.md`:

- **Một batch là một experiment plan.** `GET /stats?batch_id=N` chọn mọi run đã kết thúc của batch làm
  `benchmark_run_ids`. Run kết thúc mà không có kết quả (compose lỗi trước khi agent chạy, hoặc bị hủy)
  được tạo record `status="missing"`, nên vẫn tính là thất bại. Run đang `queued/running` không được chọn.
- `evaluation.overall.benchmark_success_rate` = matched / mọi lượt trong scope;
  `verified_only_success_rate` = matched / (matched + wrong_flag); kèm `benchmark_*_runs`,
  `benchmark_failure_types`, và cùng các số đó theo `by_challenge`, `by_category`.
- Thêm của backend: `by_model` (tóm tắt theo model) và `pass_at_k` (challenge có ≥1 lượt matched / số challenge).
- Không truyền `batch_id` (run lẻ, debug) thì không có scope: hai benchmark rate là `None`, như hợp đồng quy định.
- `GET /export/records.csv?batch_id=N` xuất cả record `missing`, có cột `operational_failure_type`.

**Chạy thí nghiệm:** tạo batch bằng `POST /batches`
(`{"challenge_ids": [...], "repeats": 5, "model": "...", "max_rounds": 50, "note": "..."}`), đợi xong,
rồi lấy `/stats?batch_id=` và `/export/records.csv?batch_id=` cho báo cáo.

## Bảo mật

- Flag đúng chỉ nằm trong bộ nhớ backend (`RunState`): không vào DB, RunSpec, SSE, log, CSV, stats.
- Mọi thứ gửi ra UI đều redact (mẫu `flag{…}`, API key **và** chuỗi flag đúng của challenge, kể cả flag
  không có dạng `flag{}`). File `.result.json` của agent (chứa flag thô) được redact ngay sau run.
- `/runs/{id}/verify` cần token ngẫu nhiên riêng từng run (nằm trong `verify_url` của RunSpec), chỉ nhận
  khi run đang chạy, tối đa `MAX_SUBMISSIONS` lần → không dùng được làm oracle dò flag.
- Hủy / timeout gửi **SIGINT** trước để `agent/runner.py` chạy `finally` dọn container `ctfenv`, sau 30 giây mới SIGKILL.

## Chạy thử (không cần Docker / API key)

Từ **thư mục gốc repo**, trong WSL:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements-dev.txt
pytest backend/tests -q                         # 24 test, agent giả nói đúng giao thức TV3
uvicorn backend.app.main:app --port 8100 --reload   # Swagger: http://localhost:8100/docs
```

Mặc định dùng `backend/tools/fake_agent.py` (đọc RunSpec, in NDJSON, POST verify, ghi log như agent thật),
`RUNTIME_MODE=none`, không có dataset private → run kết thúc với `checker_error`.

## Chạy với agent thật (WSL + Docker)

```bash
bash scripts/setup_agent.sh            # TV3: baseline + agent/.venv + image ctfenv + network ctfnet
cp .env.example .env                   # nạp key (ANTHROPIC_API_KEY, hoặc ANTHROPIC_AUTH_TOKEN + ANTHROPIC_BASE_URL của gateway); không commit

export AGENT_PYTHON=$PWD/agent/.venv/bin/python
export AGENT_ARGS="-m agent.runner"
export AGENT_VERSION=nyuctf-baseline-20250206+tv3
export NYU_DATASET_JSON=/đường/dẫn/NYU_CTF_Bench/development_dataset.json   # PRIVATE
export RUNTIME_MODE=compose
uvicorn backend.app.main:app --port 8100      # BACKEND_URL mặc định http://127.0.0.1:8100
```

**Cổng: dùng 8100, không dùng 8000.** Nhiều bài CSAW (`2016q-pwn-warmup`, `2016q-cry-sleeping_guard`…) publish
`127.0.0.1:8000` trên host qua override localhost, trùng cổng mặc định của uvicorn → `compose up` lỗi
"port is already allocated". Backend mặc định `BACKEND_URL=http://127.0.0.1:8100` và in cảnh báo nếu chạy
compose mode với port 8000.

`BACKEND_URL` phải là địa chỉ mà tiến trình agent (chạy trên host, không phải trong container) gọi tới được.
Đổi port uvicorn thì đổi `BACKEND_URL` theo. Không chạy uvicorn với `--host 0.0.0.0`.

## API

| Method | Đường dẫn | Mô tả |
|---|---|---|
| GET | `/health` | `runtime_mode`, có dataset private / chấm flag được không |
| GET | `/dataset` | danh tính dataset |
| GET | `/challenges` | metadata public: `id, name, category, description, agent_files` |
| GET | `/models` | model hỗ trợ (đọc tự động từ `SUPPORTED_MODELS` của `agent/runner.py`) + mặc định `max_rounds`, `max_cost` |
| POST | `/runs` | `{challenge_id, model?, max_rounds?, max_cost?, label?}` → 201 |
| GET | `/runs` | lọc `state`, `challenge_id`, `batch_id`; `limit`, `offset` → `{items,total}` |
| GET | `/runs/{id}` | run row: `verification`, `submissions`, `record` (EvaluationRecord) … |
| GET | `/runs/{id}/stream` | **SSE**: `agent` (event NDJSON của agent), `log` (`{line}`), cuối cùng `status` |
| GET | `/runs/{id}/log` | log JSON đầy đủ của agent đã redact (xem lại hội thoại) |
| POST | `/runs/{id}/cancel` | hủy khi `queued / preparing / running` |
| POST | `/runs/{id}/verify` | **chỉ agent gọi** (`?token=`), body `{run_id, flag}` → `{matched}` |
| POST | `/batches` | `{challenge_ids[], repeats, model?, max_rounds?, max_cost?, label?, note?}` |
| GET | `/batches/{id}` | tiến độ batch |
| GET | `/stats` | `aggregate_records` của TV4; `?batch_id=` để có 2 benchmark rate + pass@k |
| GET | `/export/records.csv` | CSV theo `export_records_csv` của TV4 (`?batch_id=` kèm record missing) |

### Cho frontend (TV1)

```js
const es = new EventSource(`${API}/runs/${id}/stream`);
es.addEventListener("agent", e => {           // run_started, round_started, tool_started,
  const ev = JSON.parse(e.data);              // tool_finished, flag_submitted, verification_error,
  renderChatBubble(ev);                       // run_error, run_finished  (schema: agent/README.md)
});
es.addEventListener("log",    e => appendSystemLine(JSON.parse(e.data).line));
es.addEventListener("status", e => { showResult(JSON.parse(e.data)); es.close(); });
```

API ở `http://localhost:8100`; CORS mở cho `http://localhost:5173` (Vite), đổi bằng `CORS_ORIGINS`. Schema DB (`app/db.py`) là đề xuất.
DB dev cũ (schema trước) được tự đổi tên thành `runs_old` khi khởi động.

## Còn cần kiểm chứng trên máy có Docker + dataset

1. Container challenge do backend `compose up` (project `-p ctf-eval-…`) có nhận alias `box` trên network
   `ctfnet` để `ctfenv` của agent kết nối tới không (compose của NYU khai báo network `ctfnet` external).
2. Override `localhost-only.override.yml` chỉ áp được khi service tên `server`.
3. Challenge `compose=true` nhưng thiếu `box`: backend truyền tên project làm `host` để agent không tự
   `compose up` lần nữa → nên để agent có cờ riêng kiểu `manage_challenge: false`.

Nếu backend bị kill đột ngột, lần khởi động sau đánh dấu run dang dở là `failed` và in lệnh
`docker compose -p <runtime_resource> down` để dọn container còn sót.
