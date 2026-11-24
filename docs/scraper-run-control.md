# Điều khiển run scraper

Ngày cập nhật: 2026-11-10. Áp dụng cho Threads, TikTok, YouTube và News.

## Hành vi

Pause giữ execution, buffer, dedup và browser/context trong RAM. Run pause vẫn chiếm lượt của source; nguồn khác hoạt động độc lập. Resume tiếp tục cùng execution, kể cả source đã disable. Chỉ cho resume khi đã `PAUSED`.

Collector kiểm tra lệnh trước operation/item tiếp theo. Operation hoặc enrichment đang chạy hoàn tất hoặc kết thúc theo timeout hiện có. Threads hoàn tất carousel của item đang xử lý trước khi nhận lệnh. News cấp feed theo nhóm không vượt worker count, publish ngay từng feed hoàn tất; chỉ xác nhận pause khi mọi request và publication trong nhóm đã hoàn tất. Cancel không publish lại feed đã được xác nhận. Browser vẫn có thể chạy tác vụ nền của website trong khi collector pause.

Thời gian đã xác nhận `PAUSED` được trừ khỏi ngân sách run/target, kể cả deadline đang giữ trong batch. Thời gian chờ pause và I/O vẫn tính. Không có giới hạn pause tự động; session có thể hết hạn và gây lỗi khi resume.

Cancel ngừng lấy item mới, giữ item đã hoàn chỉnh và flush buffer trước khi xác nhận `CANCELLED`. Kafka đã nhận data thì không thu hồi. Flush thất bại tạo `FAILED` với lỗi publish và counters đã acknowledgment. Cancel không tạo quan sát health `DOWN`; target chưa chạy không được coi là lỗi nguồn. Run cancel không resume.

Shutdown đánh thức run đang pause để hủy và cleanup. Backend restart khôi phục việc giao lệnh từ MongoDB. Scraper restart mất stack trong RAM; backend ghi `UNKNOWN/POLL_UNAVAILABLE` nếu poll biến mất, không tự tạo run thay thế. Persistent browser TikTok không bị đóng toàn bộ bởi cancel một run.

## Trạng thái và contract

Luồng chính:

```text
RUNNING -> PAUSE_REQUESTED -> PAUSED -> RESUME_REQUESTED -> RUNNING
QUEUED / RUNNING / PAUSE_REQUESTED / PAUSED / RESUME_REQUESTED
    -> CANCEL_REQUESTED -> CANCELLED
```

Các trạng thái chưa kết thúc đều giữ khóa source và được tracker theo dõi. Kết quả hoàn tất thực tế thắng lệnh đến muộn. `COMPLETED`, `FAILED`, `CANCELLED`, `UNKNOWN` không nhận ý định mới; retry chính xác một lệnh đã nhận vẫn trả snapshot hiện tại.

Public API gồm `POST /api/v1/admin/scrapers/runs/{run_id}/pause`, `/resume`, `/cancel`. Body đóng:

```json
{"expected_control_revision": 0}
```

Response `202` dùng success envelope và run snapshot; đây là xác nhận nhận yêu cầu, chưa đảm bảo execution đã dừng. Body thiếu/null/âm hoặc field không hợp lệ trả `422`; UUID không hợp lệ trả `400`; run không tồn tại trả `404`; revision/state xung đột trả `409 SCRAPER_CONTROL_CONFLICT`.

Run trả thêm `control_revision`, `control_action`, `control_requested_at`, `acknowledged_control_revision`. Backend lưu ý định bằng CAS trước khi gửi. Retry action với expected revision cũ ngay trước chính action đó là idempotent; sau một action khác thì conflict. Cancel có thể thay pause/resume đang chờ. Disable source chỉ chặn run mới.

Private API là `PUT /internal/polls/{poll_id}/control`, body đóng gồm `action` (`pause`, `resume`, `cancel`) và `control_revision` nguyên dương. Revision mới có thể bỏ qua lệnh cũ chưa giao; cùng revision/action là replay; revision cũ hoặc action không hợp lệ trả `409 CONTROL_CONFLICT`. Poll không tồn tại trả `404 POLL_NOT_FOUND`.

Snapshot thêm `snapshot_revision` và `control_revision`. Revision snapshot tăng khi đổi trạng thái hoặc counters; backend bỏ snapshot cũ và giữ trạng thái chờ nếu ý định mới hơn snapshot. Acknowledgment revision xác nhận scraper đã nhận lệnh; trạng thái `PAUSED`/`CANCELLED` mới xác nhận hiệu lực. Cancellation snapshot có thể không có `result`/health; counters đã publish nằm trong `progress`.

## Cài đặt và migration

Shared control dùng `Condition` và context của execution; `PollManager` bind control trên thread chạy service. TikTok sao chép context sang thread sở hữu Playwright. API chỉ gửi tín hiệu, không thao tác browser hoặc ép dừng thread. CLI độc lập không bind control nên giữ hành vi cũ. Không thêm dependency hoặc đổi raw event schema.

Trước khi nâng cấp stack:

1. Chờ không còn run hoạt động ở cả bốn source; ngừng backend nhận run mới. Không restart scraper đang pause nếu còn muốn resume.
2. Build image mới bằng Docker. Chạy bootstrap một lần với `MIGRATE_RUN_CONTROL_INDEX=1` trong maintenance window, dùng cấu hình MongoDB hiện có. Ví dụ với Compose đã được cấp environment của deployment:

   ```bash
   docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml run --rm -e MIGRATE_RUN_CONTROL_INDEX=1 server-bootstrap
   ```

3. Migration kiểm tra không có run hoạt động, thay riêng index `uq_active_run_source` để bao gồm mọi trạng thái chưa kết thúc; không sửa/xóa lịch sử run. Chỉ chạy khi backend writes đã dừng vì kiểm tra và thay index không phải một transaction. Bootstrap bình thường từ chối định nghĩa index cũ thay vì tự thay âm thầm.
4. Khởi động các image scraper, backend và dashboard mới cùng phiên bản, sau khi migration thành công:

   ```bash
   docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml up -d --build threads-scraper tiktok-scraper youtube-scraper news-scraper server dashboard
   ```

   Dùng cùng environment files/cấu hình Compose của deployment hiện có. Bản ghi cũ mặc định các revision mới bằng `0`. Không chạy lẫn backend cũ với trạng thái mới.

Đã deploy ngày 2026-11-09 theo yêu cầu trực tiếp của Kiệt: migration index hoàn tất khi không có run hoạt động và backend đã ngừng nhận lệnh; web/backend cùng Threads, YouTube, News đã cập nhật và healthy. Lịch sử 23 run được giữ. Image TikTok đã build nhưng service chưa khởi động theo lựa chọn giữ job `thesis-transcript-tiktok-headless-20261109` chạy tiếp trên cùng browser profile. Job đó không bị can thiệp. Tag rollback của image cũ: `before-run-control-20261109`.

## Kiểm chứng

Bộ test bao gồm điều khiển giữa target trên bốn nguồn, deadline/buffer qua pause, worker News đang thực hiện request, queued cancellation, shutdown khi pause, revision/replay, mất kết nối và backend restart, snapshot đảo thứ tự, completion/cancel race, CAS/index MongoDB và browser confirmation. Kafka test riêng dùng broker cô lập và consumer đọc lại item đã flush.

Bằng chứng và giới hạn của lượt kiểm chứng nằm trong README server/dashboard; log được lưu dưới `/tmp/thesis-control-verification/`. Test HTTP/browser dùng doubles, không crawl nguồn thật. Các test archival S3 độc lập cần endpoint riêng và được skip trong suite control nếu không được cấu hình.


Kết quả Docker ngày 2026-11-09: 94 test shared (92 pass, 2 test S3 archival skip), 69 test Threads, 121 test TikTok, 56 test YouTube và 24 test News pass. Deadline pause của Threads/TikTok được kiểm tra bổ sung bằng test riêng sau khi tách khỏi shared suite; YouTube đã nằm trong lượt suite đầy đủ. Kafka control integration nằm trong shared suite và xác nhận hai item đã flush qua consumer. Backend pass 114 test chính và 316 subtest với race detector/MongoDB test cô lập; dashboard pass 67 unit/component test và 16 Chromium case, cùng typecheck/lint/build.
