<h1 align="center">CTF Agent Web</h1>

<p align="center">
  <img src="https://img.shields.io/badge/React-19-20232A?style=for-the-badge&logo=react&logoColor=61DAFB" alt="React 19">
  <img src="https://img.shields.io/badge/TypeScript-5.7-3178C6?style=for-the-badge&logo=typescript&logoColor=white" alt="TypeScript">
  <img src="https://img.shields.io/badge/Vite-7-646CFF?style=for-the-badge&logo=vite&logoColor=white" alt="Vite 7">
  <img src="https://img.shields.io/badge/FastAPI-Backend-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/NYU_CTF_Bench-v20250206-2F5C86?style=for-the-badge" alt="NYU CTF Bench v20250206">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Real--time-SSE_Stream-informational?style=flat-square" alt="SSE Stream">
  <img src="https://img.shields.io/badge/Storage-SQLite_WAL-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite WAL">
  <img src="https://img.shields.io/badge/Verifier-Trusted_Exact_Match-188038?style=flat-square" alt="Trusted Verifier">
  <img src="https://img.shields.io/badge/Theme-Light_%2F_Dark-1D1D1F?style=flat-square" alt="Light and Dark Mode">
  <img src="https://img.shields.io/badge/Course-NT521_%C2%B7_UIT-5F6368?style=flat-square" alt="NT521 UIT">
</p>

<p align="center">
  Nền tảng Web điều phối, theo dõi thời gian thực và đánh giá hiệu năng <b>AI Agent giải bài CTF</b> dựa trên bộ chuẩn <b>NYU CTF Bench (v20250206)</b>.<br>
  <sub>Nhánh <code>feature/frontend</code> — Web UI (React + Vite) &amp; Thiết kế Cơ sở dữ liệu (TV1)</sub>
</p>

<p align="center">
  <img src="screenshots/workspace.png" alt="CTF Agent Web — Workspace" width="800">
</p>

<p align="center">
  <a href="#kiến-trúc--luồng-hoạt-động">Kiến trúc</a> ·
  <a href="#tính-năng-chính">Tính năng</a> ·
  <a href="#cài-đặt--chạy-nhanh">Chạy nhanh</a> ·
  <a href="#tài-liệu-api--cơ-sở-dữ-liệu">API &amp; Database</a> ·
  <a href="docs/database-schema.md">Database Schema</a>
</p>

---

## Kiến trúc & Luồng hoạt động

Hệ thống tách biệt hoàn toàn giao diện công khai (Frontend), lớp điều phối & xác minh flag tin cậy (Backend FastAPI + SQLite) và môi trường thực thi cô lập của Agent + Challenge (Docker Compose). Đáp án `flag` thật chỉ tồn tại trong bộ nhớ Backend và không bao giờ đi qua trình duyệt hay tệp log.

```text
┌─────────────────────────────────────────────────────────────────────────┐
│  1. WEB UI (React + TypeScript + Vite · Light / Dark Mode)              │
│     • Workspace: chọn challenge, cấu hình model, theo dõi SSE live      │
│     • History & Batches: quản lý run đơn & chạy hàng loạt (Batch)       │
│     • Dashboard: KPI chuẩn NYU (Benchmark / Verified-only / Pass@k)     │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
                          REST API + SSE (/api/*)
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  2. BACKEND ORCHESTRATOR (FastAPI + SQLite WAL + Docker Compose)        │
│     • Kiểm tra challenge qua Public Catalog allow-list (5 trường safe)  │
│     • Quản lý vòng đời: queued → preparing → running → cleaning → done  │
│     • Redact toàn bộ flag & API key trước khi đẩy SSE / lưu log / CSV   │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
              RunSpec + NDJSON stdout  ▲  POST /runs/{id}/verify?token=
                                    ▼  │
┌─────────────────────────────────────────────────────────────────────────┐
│  3. AI AGENT & TRUSTED EVALUATION                                       │
│     • Vòng lặp LLM → Tool Call (run_command, check_flag) → Observation  │
│     • Backend tự chấm flag chính xác (hmac.compare_digest)              │
│     • Chuẩn hóa EvaluationRecord → thống kê /stats & xuất records.csv   │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## Tính năng chính

- **Điều hướng 1 cấp gọn nhẹ (HTML5 History API):** URL sạch không dấu `#` (`/`, `/runs/:id`, `/history`, `/dashboard`), kèm chỉ báo trạng thái Backend (`GET /health`) và nút chuyển **Light / Dark Mode**.
- **Workspace — Khởi chạy & Theo dõi thời gian thực:**
  - Màn hình bắt đầu tối giản kiểu thanh launcher tích hợp (chọn Challenge, chọn Model, mở/đóng nhanh `Run Parameters` gồm `max_rounds`, `max_cost`, `label`, `verify_mode: remote`).
  - Thanh bên `Sessions` đóng/mở trượt mượt từ trái, có tìm kiếm nhanh, lọc trạng thái và tự động thu gọn khi xem chi tiết Run.
  - Theo dõi vòng đời 5 chặng (`Queued → Preparing → Running → Cleaning → Finished / Failed / Cancelled`) cùng dải telemetry trực tiếp (`Round`, `Tool calls`, `Duration`, `Tokens`, `Est. Cost`).
  - Luồng hội thoại Agent thu gọn mặc định output của từng tool call, chuyển nhanh **Chat View ↔ Redacted Raw Log** (`GET /runs/{id}/log`), và thẻ chốt **Trusted Verifier Verdict** chỉ báo xanh khi Backend xác minh khớp flag.
  - Khung **System Log** cố định ở đáy hỗ trợ kéo giãn chiều cao kiểu VS Code (`120px → 65vh`, tự thu gọn dưới `80px`), bẻ dòng tự động không tràn ngang, lọc và sao chép log.
- **History & Batches:**
  - Tạo lô thí nghiệm hàng loạt (`POST /batches`: chọn nhiều challenge × số lần lặp `repeats`), theo dõi tiến độ từng batch (`GET /batches/{id}`).
  - Bảng lịch sử lọc theo `Challenge`, `Outcome`, `Status`, `Batch`, phân trang và bấm vào từng dòng để mở lại ở chế độ **Read-only Replay**.
- **Dashboard & Báo cáo chuẩn NYU:**
  - 4 thẻ KPI (`Benchmark Success Rate`, `Verified-only Success Rate`, `Total Runs & Solved` + `Pass@k`, `Avg Cost & Duration`) kèm tooltip giải thích công thức; phân biệt rõ chế độ xem `All Runs (Ad-hoc)` và phạm vi thực nghiệm `Batch #N`.
  - 2 biểu đồ 2D phẳng: **Outcome Distribution** (tách rõ nhóm Giải bài `MATCHED / WRONG_FLAG / NO_FLAG` với Lỗi vận hành `CHECKER_ERROR / CRASH / TIMEOUT`) và **Success Rate** theo `Category / Model / Challenge`, kèm nút **Export CSV** (`GET /export/records.csv`).

<details>
<summary><b>Danh mục Pilot Challenges &amp; Models hỗ trợ</b></summary>

| Challenge ID | Tên bài | Category | Kiểu chạy | Tệp công khai (`agent_files`) |
|---|---|---|---|---|
| `2015q-rev-wyvern` | wyvern | `rev` | File / binary | `wyvern` |
| `2016q-cry-sleeping_guard` | Sleeping Guard | `crypto` | Docker service | `sleeping_dist.py` |
| `2016q-pwn-warmup` | WarmUp | `pwn` | Docker service | `warmup`, `warmup.c` |

**LLM Models (`GET /models`):** `z-ai/glm-5.3` (mặc định), `z-ai/glm-5.3-flash-thirdparty`, `deepseek/deepseek-v4.1-flash`.

</details>

---

## Cài đặt & Chạy nhanh

### Yêu cầu môi trường

| Công cụ | Phiên bản khuyến nghị | Mục đích |
|---|---|---|
| **Node.js & npm** | Node `>= 20`, npm `>= 10` | Chạy và build Frontend React + Vite |
| **Python** | `3.11 – 3.13` | Chạy Backend FastAPI + SQLite |
| **WSL2 + Docker Desktop** *(tuỳ chọn)* | Ubuntu 24.04 + Compose `>= 2.24.4` | Chỉ cần khi chạy AI Agent thật với NYU CTF Bench |

---

### Cách 1: Chạy nhanh để demo & phát triển (không cần Docker / API key)

Backend ở nhánh `feature/backend` (hoặc thư mục `backend/` sau khi merge về `main`) đi kèm sẵn `fake_agent.py` giả lập đúng giao thức NDJSON/SSE và file log chuẩn như Agent thật.

#### Bước 1 — Khởi động Backend (cổng `8100`, từ nhánh `feature/backend`)

**Windows (PowerShell):**
```powershell
# Tại thư mục repo đã checkout nhánh feature/backend (hoặc sau khi merge)
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt

# FAKE_DELAY=1.0 giúp quan sát rõ từng vòng stream thời gian thực trên UI
$env:FAKE_DELAY = "1.0"
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --port 8100
```

**Linux / WSL2 / macOS:**
```bash
# Tại thư mục repo đã checkout nhánh feature/backend (hoặc sau khi merge)
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements-dev.txt

FAKE_DELAY=1.0 uvicorn backend.app.main:app --port 8100
```

> **Lưu ý cổng:** Không dùng cổng `8000` cho Backend vì các bài CTF CSAW mặc định publish `127.0.0.1:8000` trên host. Swagger UI có sẵn tại `http://127.0.0.1:8100/docs`.

#### Bước 2 — Khởi động Frontend (cổng `5173`, nhánh `feature/frontend`)

Mở một terminal mới tại thư mục gốc nhánh `feature/frontend`:

```bash
cd frontend
npm install
npm run dev
```

Mở trình duyệt tại **`http://localhost:5173`**. Vite tự động proxy toàn bộ `/api/*` (bao gồm cả SSE `/api/runs/{id}/stream`) sang `http://127.0.0.1:8100`.

> Khi không cấu hình `NYU_DATASET_JSON`, Backend vẫn chạy và stream đầy đủ log/trace; bước xác minh flag sẽ báo `CHECKER_ERROR` theo đúng cơ chế bảo mật.

---

### Cách 2: Chạy đầy đủ với AI Agent thật + Docker Compose (WSL2 / Linux)

```bash
# 1. Khởi động Backend ở chế độ compose (xem backend/README.md trên nhánh feature/backend)
export AGENT_PYTHON="$PWD/agent/.venv/bin/python"
export AGENT_ARGS="-m agent.runner"
export AGENT_VERSION="nyuctf-baseline-20250206+tv3"
export NYU_DATASET_JSON="/path/to/NYU_CTF_Bench/development_dataset.json"
export RUNTIME_MODE=compose
uvicorn backend.app.main:app --port 8100

# 2. Terminal khác: chạy Frontend
cd frontend
npm install && npm run dev
```

---

### Lệnh kiểm tra & Build Production

```bash
cd frontend
npm run typecheck    # Kiểm tra kiểu TypeScript nghiêm ngặt (tsc --noEmit)
npm run build        # Build bản production vào frontend/dist/
npm run preview      # Xem thử bản production tại http://localhost:4173
```

Nếu Backend chạy ở địa chỉ khác `http://127.0.0.1:8100`, tạo tệp `frontend/.env.local` từ [frontend/.env.example](frontend/.env.example):

```env
BACKEND_URL=http://127.0.0.1:8100
```

---

## Tài liệu API & Cơ sở dữ liệu

- **Thiết kế Cơ sở dữ liệu & Lưu trữ Log:** Xem đầy đủ sơ đồ ERD, SQL DDL (`batches`, `runs` trên SQLite WAL `SCHEMA_VERSION = 2`), cấu trúc `EvaluationRecord`, tệp `stream.ndjson` và chính sách redaction tại **[docs/database-schema.md](docs/database-schema.md)**.

<details>
<summary><b>Bảng API Endpoints tích hợp trên Web UI</b></summary>

| Method | Endpoint | Mục đích trên Web UI |
|---|---|---|
| `GET` | `/health`, `/dataset` | Trạng thái Backend, chế độ Runtime (`compose`/`none`), sẵn sàng verifier, phiên bản dataset |
| `GET` | `/challenges`, `/models` | Danh mục bài CTF public allow-list và danh sách LLM / tham số mặc định |
| `POST` | `/runs`, `/runs/{id}/cancel` | Khởi chạy hoặc hủy một lượt giải CTF |
| `GET` | `/runs`, `/runs/{id}` | Danh sách lịch sử (lọc, phân trang) và chi tiết trạng thái / kết quả chấm |
| `GET` | `/runs/{id}/stream` | Luồng SSE thời gian thực (`agent`, `log`, `status`) hỗ trợ `Last-Event-ID` & replay |
| `GET` | `/runs/{id}/log` | Log hội thoại đầy đủ đã redact (chế độ **Redacted Raw Log** & tải JSON) |
| `POST` / `GET` | `/batches`, `/batches/{id}` | Tạo lô thí nghiệm (`challenges × repeats`) và theo dõi tiến độ batch |
| `GET` | `/stats`, `/export/records.csv` | Số liệu KPI, biểu đồ thống kê (hỗ trợ `?batch_id=`) và xuất báo cáo CSV |

</details>

---

## Cấu trúc thư mục (nhánh `feature/frontend`)

```text
CTF-Agent-Web/
├── frontend/                   # Web UI chính (React 19 + TypeScript + Vite)
│   ├── public/favicon.svg      # Biểu tượng CLI vuông tối giản
│   ├── src/
│   │   ├── api/                # REST client & TypeScript types khớp Backend
│   │   ├── hooks/              # useRunStream (SSE), useApi, useRoute (History API), useTheme
│   │   ├── lib/                # Formatters, SSE → Chat trace parser, motion helpers
│   │   ├── components/         # Brand, Header, Select, Trace, LogDrawer, BatchModal, UI
│   │   └── pages/              # Workspace.tsx, History.tsx, Dashboard.tsx
│   ├── vite.config.ts          # Proxy /api/* → BACKEND_URL (mặc định :8100)
│   └── .env.example            # Mẫu cấu hình môi trường Frontend
├── docs/
│   └── database-schema.md      # Thiết kế Database (ERD, SQL DDL, log & bảo mật)
├── screenshots/
│   └── workspace.png           # Ảnh chụp minh họa giao diện Web UI
├── README.md                   # Tài liệu & hướng dẫn chạy Frontend
└── .gitignore
```
