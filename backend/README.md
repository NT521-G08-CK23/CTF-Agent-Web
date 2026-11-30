# Backend API & System Integration (Thành viên 2)

FastAPI + SQLite, xây trên module `dataset_evaluation` của nhánh `feature/evaluation`.
Luồng mỗi run:

```
POST /runs ─► catalog kiểm tra challenge_id ─► prepare (compose up, ctf-eval-<run_id>-…, bind 127.0.0.1)
          ─► chạy agent (subprocess) ─► stream stdout đã redact qua SSE
          ─► đọc JSON log ─► kiểm flag (verify_flag_exact, flag lấy riêng từ dataset private)
          ─► normalize_baseline_log ─► lưu EvaluationRecord ─► cleanup (compose down đúng project của run)
```

Trạng thái run: `queued → preparing → running → cleaning → finished | failed | cancelled`.

## Dùng lại gì của `dataset_evaluation`

| Module nhóm | Backend dùng ở |
|---|---|
| `ChallengeCatalog` | `GET /challenges`, kiểm tra `challenge_id` (ngoài catalog → 422 `challenge_not_found`) |
| `ChallengeRuntimeAdapter` + `ChallengeRuntime` | `app/runtime_docker.py` cài `ComposeRuntime` / `NoopRuntime` |
| `OwnedResourceRegistry` | đăng ký project `ctf-eval-<run_id>-<challenge>`, cleanup chỉ project đã đăng ký |
| `verify_flag_exact` | kiểm flag ứng viên lấy từ tool call `check_flag`/`submit_flag` trong log |
| `normalize_baseline_log` | bỏ qua `solved` của agent; `verified_success / verified_failure / unverified / error` |
| `aggregate_records`, `export_records_csv` | `GET /stats`, `GET /export/records.csv` |

Flag chỉ nằm trong biến cục bộ của runner: không vào DB, UI, SSE, CSV. Stdout và `/runs/{id}/log`
được redact (flag đúng của challenge, mẫu `flag{…}`, API key).

## Chạy thử (không cần Docker / API key)

Chạy **từ thư mục gốc repo** để import được `dataset_evaluation`:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements-dev.txt
pytest backend/tests -q                      # 21 test end-to-end (agent giả + docker giả)
mkdir -p .tmp && python -m unittest tests.test_dataset_evaluation   # 10 test của module evaluation
uvicorn backend.app.main:app --reload        # Swagger: http://localhost:8000/docs
```

Mặc định: agent giả `backend/tools/fake_agent.py`, catalog 3 pilot, `RUNTIME_MODE=none`, không có
dataset private → mọi run là `unverified`.

## Chạy thật (WSL2 + Docker, máy đã có dataset)

```bash
export AGENT_DIR=/path/to/llm_ctf_automation            # đã chạy ./setup_baseline.sh
export AGENT_PYTHON=/path/to/llm_ctf_automation/.venv/bin/python
export AGENT_SCRIPT=run_baseline.py
export AGENT_CONFIG_DIR=configs/baseline
export AGENT_VERSION=nyuctf-baseline-v20250206
export NYU_DATASET_JSON=/home/<user>/NYU_CTF_Bench/development_dataset.json   # PRIVATE
export RUNTIME_MODE=compose        # backend tự compose up/down (xem câu hỏi 1 bên dưới)
export RUN_TIMEOUT_S=3600
uvicorn backend.app.main:app
```

API key của LLM đặt trong môi trường tiến trình backend (agent kế thừa), không bao giờ gửi xuống frontend.
`RUNTIME_MODE=compose` tự ép `MAX_CONCURRENT=1` vì các pilot cùng publish `127.0.0.1:8000`.

## API

| Method | Đường dẫn | Mô tả |
|---|---|---|
| GET | `/health` | `runtime_mode`, có dataset private / kiểm flag được không |
| GET | `/dataset` | danh tính dataset (tag, commit, split) |
| GET | `/challenges` | metadata public: `id, name, category, description, agent_files` |
| GET | `/configs` | các file config chọn được |
| POST | `/runs` | `{challenge_id, config?, label?}` → 201, `attempt` tự tăng |
| GET | `/runs` | lọc `state`, `challenge_id`, `batch_id`; `limit`, `offset` → `{items,total}` |
| GET | `/runs/{id}` | run row, kèm `record` (EvaluationRecord) khi xong |
| GET | `/runs/{id}/stream` | **SSE**: event `log` (`{line}`), cuối cùng event `status` (run row) |
| GET | `/runs/{id}/log` | JSON log của agent đã redact – nguồn cho giao diện chatbot/replay |
| POST | `/runs/{id}/cancel` | hủy khi `queued / preparing / running` (vẫn cleanup container) |
| POST | `/batches` | `{challenge_ids[], repeats, config?, label?, note?}` → `attempt` = số vòng |
| GET | `/batches/{id}` | tiến độ batch |
| GET | `/stats` | `aggregate_records` (overall / by_challenge / by_category) + `pass_at_k` + `by_state` |
| GET | `/export/records.csv` | CSV đúng format `export_records_csv` của nhóm |

`success_rate` của nhóm tính trên run đã kiểm chứng; `pass_at_k` là tỷ lệ challenge có ≥1 lần
`verified_success` – cách paper tính "giải được nếu ít nhất 1 trong 5 lần".

### Cho frontend (TV1)

```js
const es = new EventSource(`${API}/runs/${id}/stream`);
es.addEventListener("log",    e => appendLine(JSON.parse(e.data).line));
es.addEventListener("status", e => { showResult(JSON.parse(e.data)); es.close(); });
```

CORS mở cho `http://localhost:5173` (Vite), đổi bằng `CORS_ORIGINS`. Schema DB (`app/db.py`) là đề xuất,
cần thống nhất với TV1.

## Cần xác minh với agent thật / hỏi nhóm trưởng

1. **Ai dựng container?** Nếu `run_baseline.py` tự start challenge qua `nyuctf`, dùng `RUNTIME_MODE=none`
   để tránh dựng hai lần (khi đó quy tắc `ctf-eval-<run_id>-` và override localhost không do backend kiểm soát).
2. `run_baseline.py` có nhận `-n / -i / -L` không; thư mục log thực tế.
3. Agent nộp flag bằng tool nào, tham số tên gì (backend đang tìm `check_flag` / `submit_flag` với key `flag`
   trong `messages` – `app/agentlog.py`).
4. Index dataset private: mỗi entry có `path` tương đối so với thư mục chứa file JSON, và trong đó có
   `challenge.json` (trường `flag`) và `docker-compose.yml` – `app/private_store.py`.
5. Override `localhost-only.override.yml` chỉ có tác dụng nếu service trong compose tên là `server`.
6. Log NYU ghi `runtime` là số giây; normalizer đọc `duration_seconds`, nên backend tự map (`agentlog.compat`).
7. Run không nộp flag nào hiện là `unverified` (bị loại khỏi mẫu số `success_rate`), trong khi paper tính là thất bại
   → cần nhóm thống nhất trước khi viết báo cáo.

Nếu backend bị kill đột ngột, lần khởi động sau đánh dấu run dang dở là `failed` và in lệnh
`docker compose -p <runtime_resource> down` để dọn container còn sót.
