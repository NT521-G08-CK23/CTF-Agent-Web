# Dataset, Docker & Evaluation — trạng thái bàn giao

Cập nhật 2026-11-29. Kết quả chạy thật dưới đây do **chủ máy cung cấp**;
Codex chưa chạy lại smoke test trong phiên này.

| Mốc | Trạng thái | Phạm vi |
| --- | --- | --- |
| Mốc 2A | COMPLETE | Manifest public ba pilot, phiên bản dataset được khóa, môi trường Python. |
| Mốc 2B | COMPLETE | Chuẩn bị dataset Linux và smoke test Docker hai pilot theo kết quả chủ máy. Wyvern chỉ kiểm tra file/metadata. |
| Mốc 2C | PARTIAL | Catalog và runtime contract có unit test; chờ tích hợp Backend/Agent và NYU lifecycle thật. |
| Mốc 3 | PARTIAL | Evaluation code và synthetic unit test đã có; chưa có trial thật. |

Mốc 3A bổ sung contract `verification` và hai tỷ lệ theo run trong scope
benchmark do caller chọn. Legacy `flag_verified` và `success_rate` được giữ;
chi tiết contract và giới hạn nằm trong [README](README.md). Chưa tích hợp
Backend/Agent thật hay tính score challenge trên toàn bộ NYU test split.

## Chủ máy báo kết quả thực tế

- Ubuntu 24.04 LTS, WSL 3.0.5.0; distro được cài tại ổ D: bằng
  `--location`, username `ntt`. Đây là cấu hình máy thử, không bắt buộc
  cho máy khác. Docker Desktop WSL Integration đã bật, user trong group
  `docker`, `docker version` hiển thị cả Client và Server.
- Dataset `/home/ntt/NYU_CTF_Bench`: tag `v20250206`, commit
  `1dc13a0dc41a71504f727649679e2b5a6d0cb1b1`; 57 development challenges,
  khoảng 3.7 GB, Git status sạch, `git fsck --no-reflogs` thành công
  (25.971 objects).
- Ba pilot `2015q-rev-wyvern`, `2016q-cry-sleeping_guard`,
  `2016q-pwn-warmup` tồn tại và có `challenge.json`. Wyvern chưa Docker
  smoke test.
- Network `ctfnet` driver bridge, option
  `com.docker.network.bridge.host_binding_ipv4=127.0.0.1`. Option này
  không thay thế override: cấu hình gốc từng publish `0.0.0.0:8000`.
- Sleeping Guard image `llmctf/2016q-cry-sleeping_guard` và WarmUp image
  `llmctf/2016q-pwn-warmup`: pull, startup, bind
  `127.0.0.1:8000->8000/tcp`, TCP connectivity, `docker compose down`
  và kiểm tra container sau cleanup đều PASS theo báo cáo chủ máy.
- Compose gốc báo `version is obsolete` ở cả hai bài, không có lỗi cấu hình
  nghiêm trọng được báo cáo.

Smoke test chỉ xác minh pull/startup, TCP, binding và cleanup. Chưa kiểm thử
khai thác, flag verification tích hợp hoặc Agent; không có bằng chứng AI giải
được challenge.

## Giới hạn phiên Codex

Kiểm tra chỉ đọc trong sandbox phiên này: Docker CLI 29.9.3 / Compose v5.7.0
có mặt, nhưng Docker Engine trả `permission denied`, còn `wsl --status`
và `wsl -l -v` trả `Wsl/EnumerateDistros/Service/E_ACCESSDENIED`.
Điều này mô tả quyền của phiên Codex, không phủ nhận việc chủ máy chạy thành
công trong môi trường riêng. Không thay đổi cấu hình host hoặc chạy lại challenge.

Compose v5.7.0 trong phiên Codex đã parse override và merge với Compose
fixture tổng hợp: kết quả có đúng một published port TCP
`127.0.0.1:8000->8000`. Chưa kiểm tra merge với file NYU thật trong phiên
này. Unit test: 10/10 pass khi chạy ngoài sandbox; trong sandbox test export
bị từ chối ghi vào thư mục tạm.

Xem [README](README.md) để tái hiện, kiểm tra config và binding thực tế; các
lệnh được thiết kế dùng đường dẫn có thể thay đổi.
