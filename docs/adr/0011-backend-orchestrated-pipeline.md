# ADR-0011: Backend điều phối pipeline, Processor là worker chạy từng step

> Status: Accepted<br>
> Date: 2026-11-12<br>
> Liên quan: [ADR-0007](0007-python-scraper-runtime-and-private-poll-control.md) (cơ chế poll private của scraper), [processor-structure.md](../processor-structure.md)

## Bối cảnh

Bản đầu của Processor tự tạo và tự ghi `processing_runs`, chạy qua CLI và tự giữ khóa một run. Dashboard chỉ xem được, không chạy hay điều khiển được. Kiệt muốn Processor giao tiếp với Backend giống scraper: Backend quản lý toàn bộ, Processor chỉ thực thi. Pipeline được hiển thị như CI pipeline (stage Preprocessing và Processing), với pause, resume, cancel và retry.

## Các phương án

- Processor tự tạo run, Backend chỉ gửi lệnh và đọc trạng thái: giữ nguyên code Processor, nhưng hai phía cùng hiểu vòng đời run và Backend không quyết định được thứ tự step.
- Backend sở hữu run, Processor chạy từng job (một attempt của một step): Backend là nơi duy nhất ghi trạng thái run, giống scraper; Processor không còn giữ lịch sử run.

## Quyết định

Chọn Backend sở hữu run. Quyết định này thay thế ghi chú trước đó trong `processor-structure.md` ("Processor tạo run").

> In the context of a CI-style pipeline that must be paused, cancelled and retried from the dashboard, facing two writers of run state, we decided for Backend-owned pipeline runs with a stateless step worker, to keep one source of truth and reuse the scraper control pattern, accepting a private job API and a Backend tracker loop, because run control belongs where scheduling and the UI already live.

- Backend lưu `pipeline_runs` (định nghĩa stage/step theo kind, attempt, offset đã seal, control revision). Partial unique index trên field hằng `lock` chỉ cho một run chưa kết thúc.
- Tracker của Backend giao từng job qua `POST /internal/jobs` (idempotent theo `job_id`), đọc `GET /internal/jobs/{id}` và hủy qua `PUT /internal/jobs/{id}/control`. `job_id` và input được ghi vào MongoDB trước khi gửi.
- Processor chạy một job mỗi lúc, giữ job trong RAM, trả snapshot có `snapshot_revision`. Mọi input (offset trước đó, offset đã seal, khoảng reprocess) do Backend gửi kèm.
- Pause có hiệu lực ở ranh giới step; cancel dừng giữa step bằng Spark job group. Retry tạo attempt mới cho step lỗi với đúng input đã seal. Run `CANCELLED` là trạng thái cuối.
- Bỏ CLI `ingest`, `reprocess`, `retry` của Processor; giữ `preprocess-jsonl` và `replay-jsonl` vì không tạo run.
- Không migrate `processing_runs` cũ (chỉ là run thử nghiệm); code ngừng dùng collection này.

## Hệ quả

- Worker restart làm mất job trong RAM; Backend thấy `404` và ghi `UNKNOWN / JOB_LOST`, người dùng retry. An toàn vì mọi thao tác ghi của step đều idempotent (ID tất định, khoảng offset đã seal).
- Worker không phản hồi quá `SCRAPER_UNAVAILABLE_TIMEOUT` thì attempt thành `UNKNOWN / WORKER_UNAVAILABLE`.
- Thêm step cho stage Processing chỉ cần mở rộng định nghĩa ở Backend và thêm handler ở worker; UI tự hiển thị.
- Backend chỉ đọc các collection dữ liệu do Processor ghi (`item_observations`, `content_items`, `item_documents`).

## Xác minh

Ngày 12/11/2026, chạy trong Docker trên bộ 66.817 event ground truth: pause sau SEAL_INPUT không giao step mới; resume rồi cancel giữa INGEST cho run `CANCELLED`; kill worker giữa INGEST cho `UNKNOWN / JOB_LOST`, retry hoàn tất với 65.985 document giống hệt kết quả `preprocess-jsonl`. Unit và integration test của worker, Backend và dashboard đều pass.
