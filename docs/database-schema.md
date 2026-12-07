# Thiết kế Cơ sở dữ liệu & Lưu trữ Log (CTF Agent Web)

Tài liệu mô tả cấu trúc cơ sở dữ liệu **SQLite (WAL mode, `SCHEMA_VERSION = 2`)** cùng hệ thống tệp log đi kèm, dùng chung giữa Backend (`backend/app/db.py`), Evaluation (`dataset_evaluation/results.py`) và Frontend (`frontend/src/api/types.ts`).

---

## 1. Sơ đồ Thực thể — Liên kết (ERD)

```mermaid
erDiagram
    BATCHES ||--o{ RUNS : "groups (experiment plan)"
    RUNS ||--o| STREAM_NDJSON : "real-time SSE replay"
    RUNS ||--o| AGENT_LOG_JSON : "full conversation log"

    BATCHES {
        INTEGER id PK
        TEXT created_at "ISO-8601 UTC"
        TEXT note "Optional experiment note"
    }

    RUNS {
        INTEGER id PK
        INTEGER batch_id FK "Nullable, references batches(id)"
        TEXT challenge_id "Public allow-list ID"
        TEXT category "pwn | crypto | rev | web | forensics | misc"
        TEXT split "development"
        TEXT model "Supported LLM model ID"
        INTEGER max_rounds "1..100"
        REAL max_cost "USD, >0..100"
        TEXT label "Optional user tag"
        INTEGER attempt "Attempt number (>=1)"
        TEXT state "queued|preparing|running|cleaning|finished|failed|cancelled"
        TEXT runtime_state "skipped|not_required|ready|failed|unavailable|cleaned|cleanup_failed"
        TEXT runtime_resource "Docker Compose project name"
        TEXT created_at "ISO-8601 UTC"
        TEXT started_at "ISO-8601 UTC"
        TEXT finished_at "ISO-8601 UTC"
        INTEGER exit_code "Agent process exit code"
        TEXT log_path "Path to agent-logs/<id>.json"
        TEXT error "Redacted error summary"
        INTEGER submissions "Count of flag checks via /verify"
        TEXT verification "matched|wrong_flag|no_flag|checker_error|NULL"
        TEXT eval_status "Normalized EvaluationRecord.status"
        INTEGER success "1 | 0 | NULL"
        TEXT record "Serialized EvaluationRecord JSON"
    }

    STREAM_NDJSON {
        INTEGER event_id "0..N (SSE Last-Event-ID)"
        TEXT kind "agent | log"
        JSON data "Redacted NDJSON event or {line}"
    }

    AGENT_LOG_JSON {
        JSON args "Model & run arguments"
        JSON messages "Redacted conversation transcript"
        INTEGER rounds "Completed rounds"
        INTEGER tool_calls "Executed tool calls"
        JSON token_usage "input_tokens, output_tokens, total_tokens"
        REAL cost "Estimated USD cost"
        JSON runtime "total, tools, model seconds"
        TEXT finish_reason "solved|max_rounds|give_up|agent_crash"
    }
```

---

## 2. Schema SQL chính thức (`app.db`)

Database sử dụng SQLite với `PRAGMA journal_mode = WAL` và `PRAGMA user_version = 2` (khớp với `backend/app/db.py`):

```sql
PRAGMA journal_mode = WAL;
PRAGMA user_version = 2;

CREATE TABLE IF NOT EXISTS batches (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    note       TEXT
);

CREATE TABLE IF NOT EXISTS runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id         INTEGER REFERENCES batches(id),
    challenge_id     TEXT NOT NULL,
    category         TEXT,
    split            TEXT NOT NULL,
    model            TEXT NOT NULL,
    max_rounds       INTEGER NOT NULL,
    max_cost         REAL NOT NULL,
    label            TEXT,
    attempt          INTEGER NOT NULL DEFAULT 1,
    state            TEXT NOT NULL,   -- queued|preparing|running|cleaning|finished|failed|cancelled
    runtime_state    TEXT,            -- skipped|not_required|ready|failed|unavailable|cleaned|cleanup_failed
    runtime_resource TEXT,            -- compose project (ctf-eval-<id>-...), for manual cleanup
    created_at       TEXT NOT NULL,
    started_at       TEXT,
    finished_at      TEXT,
    exit_code        INTEGER,
    log_path         TEXT,
    error            TEXT,            -- redacted
    submissions      INTEGER NOT NULL DEFAULT 0,
    verification     TEXT,            -- matched|wrong_flag|no_flag|checker_error
    eval_status      TEXT,            -- from normalize_baseline_log
    success          INTEGER,         -- 1 / 0 / NULL
    record           TEXT             -- EvaluationRecord as JSON
);

CREATE INDEX IF NOT EXISTS idx_runs_state ON runs(state);
CREATE INDEX IF NOT EXISTS idx_runs_batch ON runs(batch_id);
```

---

## 3. Chi tiết các trường dữ liệu

### 3.1. Bảng `batches`
Đại diện cho một **experiment plan** (chạy nhiều challenge × nhiều lượt lặp `repeats`) làm phạm vi tính `benchmark_success_rate`, `verified_only_success_rate` và `pass@k` trên Dashboard.

| Cột | Kiểu | Mô tả |
|---|---|---|
| `id` | `INTEGER PK` | Mã batch tự tăng (`POST /batches`). |
| `created_at` | `TEXT` | Thời điểm tạo batch theo chuẩn ISO-8601 UTC. |
| `note` | `TEXT` | Ghi chú mô tả thí nghiệm (tối đa 500 ký tự). |

### 3.2. Bảng `runs`
Lưu toàn bộ vòng đời, cấu hình, trạng thái xác minh flag tin cậy và bản ghi chuẩn hóa của từng lượt chạy.

| Nhóm | Cột | Mô tả |
|---|---|---|
| **Định danh & Cấu hình** | `id`, `batch_id`, `challenge_id`, `category`, `split`, `model`, `max_rounds`, `max_cost`, `label`, `attempt` | Tham số khởi tạo lượt chạy từ `POST /runs` hoặc `POST /batches`. |
| **Vòng đời & Runtime** | `state`, `runtime_state`, `runtime_resource`, `created_at`, `started_at`, `finished_at`, `exit_code` | Theo dõi tiến trình `queued → preparing → running → cleaning → finished \| failed \| cancelled` và Docker Compose project (`ctf-eval-<id>-<slug>`). |
| **Xác minh Flag tin cậy** | `submissions`, `verification` | Backend tự chấm qua `POST /runs/{id}/verify?token=…` (không tin `solved` của Agent). Giá trị: `matched`, `wrong_flag`, `no_flag`, `checker_error` hoặc `NULL` (khi crash/timeout). |
| **Kết quả chuẩn hóa** | `eval_status`, `success`, `record`, `error`, `log_path` | Kết quả từ `normalize_baseline_log`: `eval_status` (`verified_success`, `verified_failure`, `no_flag`, `checker_error`, `error`, `unverified`, `missing`), cờ `success` (`1`/`0`/`NULL`), và JSON `EvaluationRecord` đầy đủ. |

### 3.3. Cấu trúc JSON trong `runs.record` (`EvaluationRecord`)

```json
{
  "run_id": "12",
  "challenge_id": "2016q-pwn-warmup",
  "dataset_version": "v20250206",
  "agent_version": "nyuctf-baseline-20250206+tv3",
  "model": "z-ai/glm-5.3",
  "attempt": 1,
  "status": "verified_success",
  "success": true,
  "duration_seconds": 729.4,
  "rounds": 24,
  "tool_calls": 8,
  "token_usage": {
    "input_tokens": 81031,
    "output_tokens": 95885,
    "total_tokens": 176916
  },
  "estimated_cost": 0.57,
  "failure_type": null,
  "error_message": null,
  "category": "pwn",
  "operational_failure_type": null
}
```

---

## 4. Lưu trữ Log theo phiên chạy (Filesystem)

Mỗi run `id` có thư mục riêng `data/runs/<id>/` để tách dữ liệu stream kích thước lớn khỏi SQLite:

| Tệp | Mục đích | Endpoint truy xuất |
|---|---|---|
| `stream.ndjson` | Danh sách tuần tự các sự kiện `{"kind": "agent" \| "log", "data": ...}` đã được redact. Cho phép xem live qua SSE và phát lại (replay) lịch sử kèm `Last-Event-ID`. | `GET /runs/{id}/stream` |
| `agent-logs/<id>.json` | Log hội thoại đầy đủ của Agent (`messages`, `rounds`, `tool_calls`, `token_usage`, `cost`, `runtime`). Được redact lại lần nữa trước khi trả về UI. | `GET /runs/{id}/log` |
| `agent-logs/<id>.result.json` | Bản ghi nộp flag phía Agent; được Backend tự động scrub (xóa flag thô) ngay sau khi run kết thúc. | Nội bộ Backend |
| `spec.json` | RunSpec chứa token verify riêng của run; **không bao giờ** mở ra API/UI. | Nội bộ Backend |

---

## 5. Ràng buộc Bảo mật & An toàn dữ liệu

1. **Không lưu Flag thật:** Flag đáp án (`expected_flag`) chỉ tồn tại trong bộ nhớ RAM (`RunState.expected`) suốt phiên chạy; tuyệt đối không ghi vào SQLite (`runs`), `stream.ndjson`, `spec.json`, `GET /stats` hay `GET /export/records.csv`.
2. **Redaction nhiều lớp:** Toàn bộ chuỗi khớp `flag{...}` / `ctf{...}` / `picoctf{...}`, API key (`sk-...`), secret dạng `token=...`, và chuỗi chính xác của `expected_flag` đều bị thay bằng `[REDACTED_FLAG]`, `[REDACTED_API_KEY]`, `[REDACTED_SECRET]`.
3. **Phục hồi sau sự cố:** Khi Backend khởi động lại, các run còn kẹt ở trạng thái hoạt động (`queued`, `preparing`, `running`, `cleaning`) được tự động chuyển sang `failed` với thông báo `interrupted by backend restart`.
