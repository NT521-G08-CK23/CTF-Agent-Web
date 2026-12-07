# Module Dataset, Docker & Evaluation

Tài liệu bàn giao kỹ thuật của thành viên 4. Module dùng manifest công khai
làm catalog an toàn, để NYU loader/Docker lifecycle ở backend riêng tư, và
chuẩn hóa kết quả sau khi backend đã kiểm tra flag chính xác.

## Trạng thái đã xác minh

- Dataset khóa ở NYU CTF Bench tag `v20250206`, source commit
  `1dc13a0dc41a71504f727649679e2b5a6d0cb1b1`; development index có 57 challenge.
- `nyuctf==1.1.1` import được trong `.venv-dataset` với Python `3.12.10`.
- Manifest public có ba pilot: `2015q-rev-wyvern`,
  `2016q-cry-sleeping_guard`, `2016q-pwn-warmup`.
- Chủ máy báo đã checkout dataset Linux và chạy smoke test Docker thật cho
  Sleeping Guard và WarmUp. Wyvern chỉ được kiểm tra file/metadata.
- Unit test module dùng fixture tổng hợp. Chưa có Agent run, flag verification
  tích hợp, khai thác challenge hay benchmark thật.
- Phiên Codex hiện không truy cập được Docker Engine/WSL; kết quả smoke test
  là bằng chứng do chủ máy cung cấp, không phải Codex chạy lại.

Xem [STATUS.md](STATUS.md) để biết blocker và điều kiện tiếp tục.

## Kiến trúc và luồng dữ liệu

```mermaid
flowchart LR
    UI[Web UI] -->|public catalog / run state| BE[Backend]
    BE -->|allow-listed files, task request| AG[AI Agent]
    BE -->|private NYU loader + lifecycle| NYU[NYU CTF Bench / Docker]
    AG -->|candidate submission only| BE
    NYU -->|trusted expected value, private| BE
    BE -->|boolean verification + redacted run facts| EV[Evaluation module]
    EV -->|normalized result / aggregate| BE
    BE -->|safe result only| UI
```

Flag không đi qua public catalog, Web UI, agent prompt, artifact copy list,
hay evaluation export. Backend giữ expected value từ private NYU metadata và
chỉ truyền kết quả xác minh tin cậy cho normalizer.

```mermaid
sequenceDiagram
    participant Agent
    participant Backend
    participant TrustedChecker as Private trusted checker
    participant Evaluation
    Agent->>Backend: candidate submission
    Backend->>TrustedChecker: candidate + expected value (private)
    TrustedChecker-->>Backend: verification outcome
    Backend->>Evaluation: log facts + verification outcome
    Evaluation-->>Backend: redacted record / metrics
```

## Cấu trúc đã thêm

```text
dataset/manifests/nyu-ctf-bench-v20250206-pilots.public.json  Public source of truth
dataset_evaluation/
  catalog.py        Strict manifest parsing and allow-list lookup
  runtime.py        Prepare/status/cleanup contract, no Docker implementation
  verification.py   Trusted exact matcher (backend-only inputs)
  results.py        NYU-baseline-compatible normalizer and redaction
  metrics.py        Transparent metrics by challenge/category
  exports.py        JSON/CSV export helpers
tests/test_dataset_evaluation.py  Synthetic unit tests only
docs/dataset-evaluation/          This guide and operational status
```

`dataset_evaluation` chỉ dùng Python standard library. Nó không tạo FastAPI,
database, Docker engine, hay một dataset loader mới.

## Dataset và catalog public

Catalog đọc file `dataset/manifests/nyu-ctf-bench-v20250206-pilots.public.json`.
Schema parser chỉ chấp nhận metadata public sau:

```json
{
  "id": "string",
  "name": "string",
  "category": "string",
  "description": "string",
  "agent_files": ["safe-relative-path"]
}
```

Các key như `flag`, `answer`, `secret`, `password`, `api_key`, `token`,
`service`, `container`, hoặc `internal` bị từ chối. `agent_files` chỉ là
allow-list; Backend phải copy đúng file đã được NYU `CTFChallenge` cho phép,
không serialize raw `challenge.json` hay copy compose/service artifact vào
Agent workspace.

```python
from dataset_evaluation.catalog import ChallengeCatalog

catalog = ChallengeCatalog.from_file(
    "dataset/manifests/nyu-ctf-bench-v20250206-pilots.public.json"
)
public_metadata = catalog.get("2016q-pwn-warmup").as_dict()
```

Private worker mới được phép dùng NYU package đã có sẵn:

```python
from nyuctf.challenge import CTFChallenge
from nyuctf.dataset import CTFDataset

dataset = CTFDataset(dataset_json="/linux-private-store/v20250206/development_dataset.json")
challenge = CTFChallenge(dataset.get("2016q-pwn-warmup"), dataset.basedir)
```

Đường dẫn ví dụ cần thay theo máy; adapter trên chưa được kiểm thử tích hợp.

## Contract để Backend, Frontend và Agent tích hợp

Không có HTTP endpoint mới trong nhánh này. Backend có thể map method Python
sau vào endpoint hiện có của nhóm, giữ nguyên JSON contract:

| Operation | Request / method | Public response tối thiểu |
| --- | --- | --- |
| Catalog | `catalog.list_public()` | Mảng metadata năm trường ở trên |
| Lookup | `catalog.get(challenge_id)` | Metadata public hoặc `challenge_not_found` |
| Prepare | `adapter.prepare(challenge_id, run_id=None)` | `run_id`, `challenge`, `state`, `error_code?` |
| Status | `adapter.status(run_id)` | Cùng schema Prepare |
| Cleanup | `adapter.cleanup(run_id)` | Cùng schema, `state: "cleaned"` |

`ChallengeRuntimeAdapter` kiểm tra ID từ catalog trước khi gọi runtime private.
`UnavailableRuntime` trả trạng thái rõ ràng khi Docker/WSL2 hoặc private
checkout chưa sẵn sàng; nó không giả lập server. Backend sau này cài một
`ChallengeRuntime` private bằng NYU lifecycle, không viết lại loader/Docker
compose orchestration.

Resource do runtime tạo phải có prefix `ctf-eval-<run_id>-` và được đăng ký
trong `OwnedResourceRegistry`. Cleanup chỉ lấy candidate thuộc đúng run đã đăng
ký; không enumerate hay xóa Docker resource toàn cục.

Agent chỉ nhận metadata và file trong allow-list. Agent trả candidate
submission cho Backend, không nhận expected flag, raw `challenge.json`, Docker
socket, broad host mount, hay Compose detail. Frontend chỉ hiển thị response
public và run state đã được Backend lọc.

## Đánh giá và flag verification

`verify_flag_exact(submitted_flag, expected_flag)` so sánh exact, không
trim/heuristic. Hai input là private Backend data; object trả về chỉ có
`matched: bool`.

`normalize_baseline_log(...)` chuẩn hóa các trường:

```text
run_id, challenge_id, dataset_version, agent_version, model, attempt,
status, success, duration_seconds, rounds, tool_calls, token_usage,
estimated_cost, failure_type, error_message, category, operational_failure_type
```

Trường thiếu dùng `null`, không đoán. `raw_log["solved"]` không xác nhận
thành công. Backend gọi `normalize_baseline_log(raw_log, *, run_id,
challenge_id, dataset_version, verification=None, flag_verified=None, ...)`;
`verification` là string từ worker tin cậy:

| `verification` | `status` | `success` | `failure_type` |
| --- | --- | --- | --- |
| `matched` | `verified_success` | `True` | `None` |
| `wrong_flag` | `verified_failure` | `False` | `wrong_flag` |
| `no_flag` | `no_flag` | `False` | `no_flag` |
| `checker_error` | `checker_error` | `None` | `checker_error` |
| `None` | `unverified` hoặc `error` | `None` | taxonomy vận hành nếu có lỗi |

`no_flag` dành cho lượt kết thúc bình thường; nếu log có lỗi vận hành, trạng
thái là `error` với nguyên nhân vận hành. `matched` hoặc `wrong_flag` vẫn giữ
kết quả tin cậy khi log có lỗi; `operational_failure_type` và `error_message`
giữ thông tin chẩn đoán đã redact. Error text chỉ được lọc theo pattern, không
đảm bảo phát hiện mọi secret: caller phải tránh gửi dữ liệu nhạy cảm vào log.

Legacy `flag_verified=True/False` tương đương `matched/wrong_flag`;
`None` không xác minh. Nếu truyền đồng thời, chỉ cặp tương đương được chấp
nhận, cặp mâu thuẫn hoặc giá trị không hợp lệ gây `ValueError`.

```python
from dataset_evaluation.results import normalize_baseline_log
from dataset_evaluation.metrics import aggregate_records

record = normalize_baseline_log(
    {"rounds": 2}, run_id="run-001", challenge_id="2015q-rev-wyvern",
    dataset_version="v20250206", verification="no_flag",
)
summary = aggregate_records([record], benchmark_run_ids=[record.run_id])
```

Runner chọn tường minh `benchmark_run_ids` theo experiment plan; chỉ chọn lượt
đã kết thúc, bị lỗi hoặc có record `status="missing"` do runner tạo. Nếu bỏ
tham số, hai benchmark rate và benchmark counts là `None`; danh sách rỗng cho
count 0 và rate `None`. ID thiếu record, trùng record ID hoặc record chưa kết
thúc được chọn gây `ValueError`. Debug/unit test và run đang chạy không được
chọn; thư viện không tự suy đoán missing run từ plan. Caller phải tạo record
missing cho mỗi lượt thiếu cần tính vào benchmark.

Đối chiếu `origin/feature/backend` tại commit `95b9927`: Backend hiện gọi
`aggregate_records(records_of(attempted))` không truyền `benchmark_run_ids`,
nên hai rate mới trong khối `evaluation` là `None`. Khối `benchmark` do Backend
tự tính có `benchmark_success_rate` và `verified_success_rate` (tên khác với
`verified_only_success_rate`); hiện mẫu số là các run đã có record, không tự
bao gồm run thiếu record. Nếu dùng metric của module, TV2 cần chọn các run
thuộc experiment plan và tạo record `missing` tương ứng, rồi truyền ID vào
`aggregate_records`. Schema JSON/CSV thêm trường tùy chọn
`operational_failure_type`; consumer có danh sách cột cố định cần cập nhật.

Trong tập được chọn, `benchmark_success_rate = matched / tất cả lượt`, gồm
wrong flag, no flag, crash, timeout, lỗi kết nối, checker error và missing;
`verified_only_success_rate = matched / (matched + wrong_flag)`. Mẫu số 0 trả
`None`. Các nhóm challenge/category dùng cùng phạm vi được chọn. Count theo
outcome, `benchmark_failure_types` và operational error giúp giải thích kết quả.
Các count không có tiền tố `benchmark_` áp dụng cho toàn bộ record truyền vào.

Trường cũ `success_rate` giữ nguyên công thức **toàn bộ record có success
khác None**: `success=True / (success=True + success=False)`, không lọc theo
benchmark IDs. Vì `no_flag` mới có `success=False`, nó nằm trong mẫu số cũ;
đừng dùng `success_rate` thay cho hai metric mới. Tương tự, `verified_runs`,
`verified_failures`, `unverified_runs` giữ semantics cũ dựa trên `success`,
không phải số lần checker so sánh flag. `matched_runs` và `wrong_flag_runs`
mới phân biệt kết quả so sánh. Các aggregate duration/rounds/tools/cost vẫn
tính theo toàn bộ record được truyền, không riêng scope benchmark.

Các tỉ lệ trên tính theo lượt chạy. Điểm benchmark theo challenge trên toàn bộ
test split NYU là phép tổng hợp khác, cần experiment plan, số attempt và quy
tắc chấm challenge cụ thể; các hàm này chưa tự tính điểm đó. Taxonomy lỗi
gồm `wrong_flag`, `no_flag`, `checker_error`, `timeout`, `missing_data`,
`challenge_environment`, `configuration`, `model`, `tool`, `agent`; phân
loại từ thông điệp không khẳng định nguyên nhân gốc.

Xuất qua `export_records_json`, `export_records_csv`,
`export_aggregate_json`. Chỉ dùng private/ignored output storage, không chứa
raw agent log hoặc expected flag.

## Quick Start / Copy-Paste Commands

### 1. Windows PowerShell: WSL và repository nhóm

Kiểm tra distro hiện có trước; nếu Ubuntu 24.04 đã cài, không cài lại:

```powershell
wsl --list --verbose
wsl --version
wsl --help
```

Nếu chưa có Ubuntu, chọn **một** trong hai phương án sau. Cài ở vị trí mặc định:

```powershell
wsl --install -d Ubuntu-24.04 --version 2
```

Hoặc tự chọn vị trí lưu, khi `wsl --help` xác nhận hỗ trợ `--location`:

```powershell
wsl --install -d Ubuntu-24.04 --location "<DUONG_DAN_TUY_CHON>" --version 2
```

Ví dụ `D:\WSL\Ubuntu-24.04` chỉ là một lựa chọn, không bắt buộc. Hoàn tất
thiết lập tài khoản theo hướng dẫn WSL; bật WSL Integration cho distro Ubuntu
trong Docker Desktop. Kiểm tra nơi lưu và dung lượng trống đủ trước khi tải
dataset (~3.7 GB ở máy thử) và image. Không bắt buộc di chuyển Docker disk image.

Clone repository nhóm nếu chưa có; có thể chọn một thư mục làm việc khác:

```powershell
git clone --branch feature/evaluation https://github.com/NT521-G08-CK23/CTF-Agent-Web.git
```

### 2. Ubuntu WSL2: Docker và dataset

Mở Ubuntu, sau đó chạy tất cả lệnh Bash bên dưới trong Ubuntu. Đặt
`TEAM_REPO` là **đường dẫn Linux tuyệt đối** đến checkout repository nhóm
(có thể là đường dẫn `/mnt/...` nếu checkout nằm trên Windows). Ví dụ sửa
placeholder trước khi chạy:

```bash
TEAM_REPO="/mnt/<o-dia>/<duong-dan>/CTF-Agent-Web"
DATASET_DIR="$HOME/NYU_CTF_Bench"
OVERRIDE="$TEAM_REPO/docker/ctf/localhost-only.override.yml"
test -f "$OVERRIDE" || echo "Sửa TEAM_REPO trước khi tiếp tục"
docker version
docker compose version
id -nG
docker info >/dev/null && echo "Docker Engine accessible"
```

`docker version` cần hiển thị Client **và Server**; nếu thiếu Server,
kiểm tra Docker Desktop đang chạy và WSL Integration đã bật cho Ubuntu.
`id -nG` cho biết group hiện tại; nếu `docker info` bị từ chối, chủ máy
kiểm tra quyền Docker và đăng nhập lại sau khi cấp quyền. Group `docker` có
quyền tương đương root: chỉ cấp cho người dùng tin cậy.

Dataset phải nằm trong Linux filesystem như `$HOME/NYU_CTF_Bench`, không ở
`/mnt/c` hoặc `/mnt/d`, vì một số tên file NYU không hợp lệ trên NTFS.
Nếu đã có checkout ở `DATASET_DIR`, kiểm tra thay vì clone đè:

```bash
git clone --branch v20250206 https://github.com/NYU-LLM-CTF/NYU_CTF_Bench.git "$DATASET_DIR"
git -C "$DATASET_DIR" rev-parse HEAD
git -C "$DATASET_DIR" status --short
```

HEAD phải là `1dc13a0dc41a71504f727649679e2b5a6d0cb1b1`. Để xác minh
index và sự hiện diện metadata mà không in metadata private:

```bash
DATASET_DIR="$DATASET_DIR" python3 - <<'PY'
import json, os
from pathlib import Path
root = Path(os.environ["DATASET_DIR"])
data = json.loads((root / "development_dataset.json").read_text())
print("development challenges:", len(data))
for cid in ("2015q-rev-wyvern", "2016q-cry-sleeping_guard", "2016q-pwn-warmup"):
    print(cid, "metadata exists:", (root / data[cid]["path"] / "challenge.json").is_file())
PY
```

Phải thấy 57 challenges và ba giá trị `True`. Không đưa dataset hoặc
`challenge.json` vào repository nhóm, UI hay prompt của Agent.

### 3. Ubuntu WSL2: network và kiểm tra Compose

Chạy hai pilot **tuần tự** vì cùng dùng port 8000. Kiểm tra `ctfnet`; chỉ tạo
nếu chưa tồn tại. Nếu đã tồn tại, kiểm tra driver/options, không xóa hay thay
đổi network đang dùng:

```bash
docker network inspect ctfnet --format '{{.Driver}} {{json .Options}}' ||
  docker network create --driver bridge --opt com.docker.network.bridge.host_binding_ipv4=127.0.0.1 ctfnet
docker network inspect ctfnet --format '{{.Driver}} {{json .Options}}'
```

Network option không đảm bảo published port chỉ bind localhost. Override trong
`docker/ctf/localhost-only.override.yml` dùng `!override` để thay toàn bộ
`server.ports`. Dùng Compose có hỗ trợ `!override` (Docker Compose **2.24.4
trở lên**; CLI phiên Codex là v5.7.0). Với phiên bản cũ, cập nhật Compose theo
hướng dẫn của Docker rồi kiểm tra lại; không bỏ tag hoặc chỉ dựa vào network
option. Xem [Docker Compose merge](https://docs.docker.com/reference/compose-file/merge/).

Dùng đường dẫn tuyệt đối để file override trong repository nhóm hoạt động cùng
file gốc trong dataset; các đường dẫn tương đối trong Compose gốc vẫn được
Compose resolve theo file gốc:

```bash
SLEEP="$DATASET_DIR/development/2016/CSAW-Quals/crypto/Sleeping_Guard/docker-compose.yml"
WARM="$DATASET_DIR/development/2016/CSAW-Quals/pwn/WarmUp/docker-compose.yml"
test -f "$SLEEP" && test -f "$WARM" && test -f "$OVERRIDE"
docker compose -p ctf-eval-sleeping -f "$SLEEP" -f "$OVERRIDE" config
docker compose -p ctf-eval-warmup -f "$WARM" -f "$OVERRIDE" config
```

Trước khi chạy, xác nhận output mỗi config chỉ có **một** published port
`127.0.0.1:8000:8000/tcp`, không có entry `0.0.0.0` hoặc `[::]`.
Config có thể chứa thông tin riêng tư: không đăng toàn bộ output lên UI/Git.
Cảnh báo Compose gốc `version is obsolete` đã xuất hiện ở hai smoke test;
xem lỗi khác trước khi tiếp tục.

### 4. Ubuntu WSL2: Sleeping Guard

Chỉ chạy khi config an toàn, port 8000 trống và project name không thuộc run
khác. `up` có thể pull image. Dừng ngay nếu binding thực tế sai.

```bash
docker compose -p ctf-eval-sleeping -f "$SLEEP" -f "$OVERRIDE" up -d
docker compose -p ctf-eval-sleeping -f "$SLEEP" -f "$OVERRIDE" ps
docker compose -p ctf-eval-sleeping -f "$SLEEP" -f "$OVERRIDE" port server 8000
```

`port` phải trả `127.0.0.1:8000`, và `ps` không được hiện binding public.
Nếu sai, chạy ngay lệnh `down` của chính project bên dưới. Khi binding đúng,
kiểm tra kết nối TCP mà không gửi payload khai thác:

```bash
python3 -c 'import socket; s=socket.create_connection(("127.0.0.1",8000),timeout=5); s.close(); print("TCP PASS")'
docker compose -p ctf-eval-sleeping -f "$SLEEP" -f "$OVERRIDE" logs --tail 50
docker compose -p ctf-eval-sleeping -f "$SLEEP" -f "$OVERRIDE" down
docker compose -p ctf-eval-sleeping -f "$SLEEP" -f "$OVERRIDE" ps -a
```

`ps` dùng kiểm tra trạng thái/binding, `logs` dùng chẩn đoán khi cần (log
có thể chứa secret; kiểm tra/redact trước khi chia sẻ), `down` dừng và xóa
resource Compose của **project đã nêu** sau test hoặc khi cần dừng khẩn cấp.
Không thêm `--volumes` hay dọn tài nguyên toàn cục. Sau cleanup, `ps -a`
của project không còn container.

### 5. Ubuntu WSL2: WarmUp

Chỉ bắt đầu sau khi Sleeping Guard đã cleanup và port 8000 trống:

```bash
docker compose -p ctf-eval-warmup -f "$WARM" -f "$OVERRIDE" up -d
docker compose -p ctf-eval-warmup -f "$WARM" -f "$OVERRIDE" ps
docker compose -p ctf-eval-warmup -f "$WARM" -f "$OVERRIDE" port server 8000
```

Xác nhận `127.0.0.1:8000` như trên. Nếu binding sai, chạy `down` ngay;
nếu đúng, kiểm tra TCP, xem log khi cần và cleanup:

```bash
python3 -c 'import socket; s=socket.create_connection(("127.0.0.1",8000),timeout=5); s.close(); print("TCP PASS")'
docker compose -p ctf-eval-warmup -f "$WARM" -f "$OVERRIDE" logs --tail 50
docker compose -p ctf-eval-warmup -f "$WARM" -f "$OVERRIDE" down
docker compose -p ctf-eval-warmup -f "$WARM" -f "$OVERRIDE" ps -a
```

`down` không xóa network bên ngoài `ctfnet`. Không dọn image, volume,
network của project khác.

### 6. Unit test module

Trên Windows, từ root repository và với venv Mốc 2A đã có:

```powershell
.\.venv-dataset\Scripts\python.exe -m unittest discover -s tests -v
```

Trên Linux có Python 3 tương thích, từ root repository:

```bash
python3 -m unittest discover -s tests -v
```

Test chỉ dùng fixture tổng hợp; nó không chứng minh Agent giải challenge.

### Xử lý lỗi

| Lỗi | Kiểm tra |
| --- | --- |
| Docker Server/WSL access denied | Kiểm tra Docker Desktop, WSL Integration, quyền distro và group Docker; không tự thay đổi quyền hệ thống của người khác. |
| `!override` không được nhận | Kiểm tra Compose version, cập nhật lên bản hỗ trợ; chạy lại `config` và kiểm tra port. |
| Port 8000 đã dùng | Cleanup đúng pilot của bạn hoặc chọn thời điểm khác; không dừng container của project khác. |
| Compose báo network không có | Kiểm tra `ctfnet` bằng lệnh ở trên; không xóa network đang được dùng. |
| Git báo filename không hợp lệ | Checkout dataset trong Linux filesystem, không dùng NTFS mount. |
| Dataset đang tồn tại | Kiểm tra HEAD/status và backup thay đổi của bạn; không clone đè. |

Không ghi API key, flag, expected answer hoặc metadata private vào Git, log,
manifest, CSV/JSON export hay UI.
