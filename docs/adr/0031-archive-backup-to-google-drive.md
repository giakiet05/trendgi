# ADR-0031: Archive kiêm backup MongoDB và ảnh lên Google Drive qua service archiver

> Status: Accepted<br>
> Date: 2026-11-28<br>
> Liên quan: v0.8.0-plan.md (local reference: `docs/plans/v0.8.0-plan.md`) mục 3.14, [ADR-0007](0007-python-scraper-runtime-and-private-poll-control.md) và [ADR-0011](0011-backend-orchestrated-pipeline.md) (server điều khiển worker qua API riêng), [ADR-0021](0021-run-logs-in-mongodb.md) (run logs), [ADR-0022](0022-dashboard-updates-over-sse.md) (SSE), [ADR-0030](0030-oidc-sign-in-and-roles.md) (vai trò)<br>
> Vận hành: [backup-runbook.md](../backup-runbook.md)

> **Cập nhật 30/11/2026: đổi tên thành Backup and restore.** Không archive data cũ (xem v0.9.0-plan.md (local reference: `docs/plans/v0.9.0-plan.md`) mục 3.1), nên mọi tên trong ADR này đổi theo: service `archiver` thành `backup` (image `thesis-backup`, `cmd/backup`, package `internal/backupworker`), module server `internal/archive` thành `internal/backup`, `internal/archivewire` thành `internal/backupwire`, route `/api/v1/admin/archive` thành `/api/v1/admin/backup` (redirect URI Drive cũng đổi), collection `archive_settings`/`archive_runs` thành `backup_settings`/`backup_runs`, biến `ARCHIVER_*` thành `BACKUP_*`, volume `archiver-rclone`/`archiver-work` thành `backup-rclone`/`backup-work`, run log kind `ARCHIVE` thành `BACKUP`, mã lỗi `ARCHIVER_*`/`ARCHIVE_RUN_*` thành `BACKUP_*`/`BACKUP_RUN_*`, sự kiện SSE `archive.*` thành `backup.*`, thư mục Drive mặc định `socitrend-archive` thành `socitrend-backup`. Nội dung bên dưới giữ nguyên như lúc quyết định; tên hiện hành xem [backup-runbook.md](../backup-runbook.md).

## Bối cảnh

- Trước v0.8 hệ thống không có bản sao nào ngoài homeserver: hỏng ổ là mất toàn bộ MongoDB (khoảng 9,4 triệu document, 27/11) và ảnh MinIO (khoảng 38k ảnh).
- MongoDB phình không giới hạn; ảnh cũng vậy. Kafka raw topic giữ vĩnh viễn (`retention.ms=-1`) dù mọi event đã nằm trong `item_observations`.
- Đây là lần đầu hệ thống phụ thuộc một kho bên ngoài. Kho khả dụng là Google Drive cá nhân của Kiệt.
- Kiệt chốt 27/11: archive kiêm backup, mọi thứ lên Drive phải lấy lại được, điều khiển từ dashboard, Kafka không archive.

## Các phương án

- **A. Gói JSONL/tar theo manifest tự viết (bản nháp cũ).** Linh hoạt cho vòng đời item theo tầng, nhưng phải tự viết cả xuất lẫn nhập, tự kiểm toàn vẹn; khôi phục phụ thuộc code của mình.
- **B. Công cụ chuẩn: `mongodump`/`mongorestore` và `rclone` (chọn).** Định dạng và cách khôi phục đã được kiểm chứng rộng rãi, khôi phục được cả bằng tay khi server hỏng; không thêm thư viện Go/Python.
- **C. Snapshot volume Docker.** Đơn giản nhưng phải dừng MongoDB để nhất quán, không khôi phục từng phần được, bản sao to.
- Về chỗ chạy: **cron trong container MongoDB** (không điều khiển được từ dashboard, không có lịch sử), **chạy trong server** (server phải chứa rclone và mongo tools, một bước dài chặn server), hay **service `archiver` riêng do server điều khiển (chọn)**, đúng mẫu đã dùng cho scraper và processor.

## Quyết định

- **Service `archiver`:** code Go trong module server (`apps/server/cmd/archiver`, `internal/archiver`), image riêng `thesis-archiver` (Alpine + `rclone` + `mongodb-tools`). API riêng: `POST /internal/jobs` (idempotent theo `command_id` = ID run của server, gửi lại cùng lệnh trả về job cũ, khác lệnh trả `COMMAND_CONFLICT`), `GET /internal/jobs/{id}`, `POST /internal/jobs/{id}/cancel`, `GET /internal/backups`. Mỗi lúc một job; huỷ dừng ở ranh giới giữa hai bước. Kiểu dữ liệu chung ở `internal/archivewire`.
- **Các bước:** `MEASURE` (kích thước từng collection qua `$collStats`, bucket và archive qua `rclone size`, lưu `storage_stats`), `BACKUP_MONGO` (`mongodump --gzip --archive`, upload, **tải lại bản trên Drive so SHA-256**, ghi file `.sha256`, xoá bản cũ theo 7 ngày + 4 tuần), `BACKUP_MEDIA` (`rclone copy` rồi `rclone check --one-way`), `CLEANUP_MEDIA` (chỉ khi bật; xoá ảnh cũ hơn `media_hot_days` mà Drive có cùng key và kích thước, trừ ảnh của bài làm bằng chứng cho trend chưa đóng ở mọi namespace), `RESTORE_MONGO` (`mongorestore` không `--drop`: chỉ chèn document thiếu theo `_id`, chạy lại an toàn; kiểm checksum trước), `RESTORE_MEDIA` (`rclone copy` ngược, lọc theo ngày lưu ảnh). `CLEANUP_MEDIA` tự bỏ qua khi bước trước trong run lỗi.
- **Bố cục trên Drive:** `<ARCHIVER_REMOTE>/mongo/<db>-<UTC>.archive.gz(.sha256)` và `<ARCHIVER_REMOTE>/media/<bucket>/<key giữ nguyên>`, nên tham chiếu bucket/key trong item vẫn đúng sau khi khôi phục.
- **Server (`internal/archive`):** cài đặt một document `archive_settings` (giờ chạy mỗi ngày 02:30, timezone, tạm dừng, 7/4 bản, `media_hot_days` 30, `cleanup_enabled` **mặc định tắt**, lịch **mặc định tạm dừng** đến khi cấu hình Drive xong); lịch sử `archive_runs` (index unique một run đang chạy, một run mỗi slot). Vòng lịch tạo run cho slot mới nhất, không chạy slot đã qua lúc đang tạm dừng. Vòng đối soát gửi job, chuyển huỷ, chép tiến độ; archiver khởi động lại thì job mất và run thành `ARCHIVER_LOST_JOB` (không tự chạy lại bước nào); archiver im lặng quá 10 phút thì `ARCHIVER_UNAVAILABLE`.
- **Route** dưới `/api/v1/admin/archive`: GET cho VIEWER, mọi thay đổi (chạy, huỷ, tạm dừng, cài đặt, khôi phục) cho ADMIN theo middleware của ADR-0030. Khôi phục đòi `confirm = "RESTORE"`; dashboard thêm một bước xem lại trước đó (xác nhận hai lần).
- **Log và cập nhật:** archiver ghi thẳng `run_logs` với `kind = ARCHIVE` (ADR-0021); server phát `archive.run`, `archive.settings` và `run.log` qua SSE (ADR-0022).
- **Xác thực Drive:** rclone dùng OAuth tài khoản của Kiệt, scope `drive.file` (chỉ thấy file rclone tạo). Service account bị loại vì không có dung lượng trên Drive cá nhân. Token nằm trong volume `archiver-rclone`, tạo một lần bằng `rclone config` (runbook).
- **Kafka:** không archive; raw topic giữ 14 ngày (`KAFKA_RAW_RETENTION_MS`, kafka-init local). Trước khi đổi đã đếm event bị loại lúc ingest: 0 trên stack local. Kafka trên homeserver đổi bằng tay theo runbook.
- **Diễn tập khôi phục:** `deploy/drill/restore-drill.sh` dựng stack cô lập (project `archive-drill`), backup qua API server, xoá document và ảnh, khôi phục, so số lượng. Bắt buộc chạy trước khi bật cleanup.

## Hệ quả

- Có bản sao ngoài máy hằng ngày, khôi phục được từ dashboard hoặc bằng tay với công cụ chuẩn. Diễn tập 27/11: dữ liệu giả khớp hoàn toàn; dump thật 939 MiB mất 2 phút, khôi phục 9.394.533 document vào MongoDB trống mất 5 phút 10 giây, mọi collection dữ liệu khớp.
- Mỗi bản Mongo là bản đầy đủ (không incremental): 11 bản khoảng 10 GiB trên Drive với dữ liệu hiện tại; tăng theo MongoDB. Lần backup ảnh đầu mất hàng giờ vì Drive giới hạn số file tạo mỗi giây; các lần sau chỉ chép ảnh mới.
- Bật cleanup thì Drive là bản duy nhất của ảnh cũ. Ảnh khôi phục mà vẫn cũ hơn cửa sổ nóng sẽ bị cleanup xoá lại ở lần sau nếu cleanup còn bật.
- Kiệt phải làm tay một lần: `rclone config` trong container archiver, rồi bật lịch trên dashboard; đổi retention Kafka trên homeserver.
- Token OAuth bị thu hồi hoặc hết hạn thì các run lỗi đến khi chạy lại `rclone config reconnect`.
- Vòng đời item theo tầng (archive Mongo rồi xoá local) để v0.8.2; khi làm sẽ dùng lại service này.
