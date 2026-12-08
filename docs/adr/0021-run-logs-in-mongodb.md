# ADR-0021: Lưu log run trong MongoDB `run_logs`

> Status: Accepted<br>
> Date: 2026-11-23<br>
> Liên quan: v0.5.0-plan.md (local reference: `docs/plans/v0.5.0-plan.md`) đợt 0, mục 3.5 và Q1–Q2

## Bối cảnh

- **Dashboard không cho biết vì sao một run lỗi.** Run scraper chỉ lưu trạng thái, vài con số tổng và một lỗi duy nhất. Run pipeline lưu trạng thái từng step và một dòng `message`. Muốn biết nguyên nhân thì phải SSH vào home server rồi đọc `docker logs` (L1, L2 của plan v0.5).
- **Worker chỉ log ra stdout.** Processor và scraper đều ghi log JSON ra stdout. Container bị tạo lại ở mỗi lần deploy, nên log cũ cũng mất theo.
- **Đã chốt lưu vào Mongo** (Q8 của v0.4, mục 3.5 của plan v0.5). Lý do: không thêm service mới trên máy 8GB RAM, và truy vấn theo `run_id` đơn giản.

## Quyết định

1. **Một collection `run_logs` cho cả hai loại run.**
   - Mỗi dòng gồm `run_id`, `kind` (`PIPELINE` hoặc `SCRAPER`), `step` và `attempt` (pipeline) hoặc `target` (scraper), `at`, `level`, `logger`, `message`, `fields` (các field `extra=`), `exception` (stack trace).
   - **Index `run_order` `(run_id, _id)`:** đọc theo thứ tự ghi. Cursor `after` là `_id` của dòng cuối đã nhận.
   - **TTL `ttl_at`:** xóa sau 14 ngày (Q1).
   - Index do bootstrap của server tạo. Processor cũng khai báo đúng hai index này, phòng khi nó khởi động trước.
2. **Handler dùng chung `trend_contracts.run_logs.RunLogHandler`** (chỉ dùng thư viện chuẩn).
   - Chỉ lấy dòng từ INFO trở lên.
   - Gom theo lô: 50 dòng, hoặc 2 giây kể từ lần ghi trước, và ghi nốt khi đóng.
   - **Giới hạn 5.000 dòng mỗi run (Q2):** vượt thì bỏ dòng INFO và đếm số dòng bị bỏ. WARNING/ERROR vẫn giữ, tối đa gấp đôi giới hạn. Khi đóng thì ghi một dòng báo số dòng đã bỏ.
   - **Ghi lỗi không làm hỏng run.** Sink lỗi thì handler đếm số dòng mất và báo một dòng ra stdout; log stdout vẫn đầy đủ như cũ.
3. **Processor ghi thẳng vào Mongo.**
   - `JobManager` gắn handler vào logger `trend_processor` trong suốt một job. Worker chỉ chạy một job mỗi lúc, nên mọi dòng trong lúc đó thuộc về job đó, kể cả dòng log từ thread khác.
   - Số dòng đã có của run được đọc lúc bắt đầu, để giới hạn tính theo cả run chứ không theo từng step.
4. **Scraper không ghi Mongo; server kéo log về.**
   - Mỗi poll giữ log trong bộ nhớ (`MemoryRunLogSink`, đánh số `seq`). Scraper mở `GET /internal/polls/{id}/logs?after=&limit=`.
   - Mỗi lần tracker của server đồng bộ một poll, nó kéo các dòng mới (tối đa 5 trang × 1.000 dòng mỗi lượt) và ghi vào `run_logs` với `kind = SCRAPER` và `run_id` của server.
   - Việc kéo chạy trước khi áp snapshot, nên lượt đồng bộ cuối của một poll đã xong vẫn lấy được các dòng cuối.
   - Kéo lỗi thì lượt sau thử lại, không đổi kết quả run.
5. **API đọc log:** `GET /api/v1/pipeline/runs/:run_id/logs` và `GET /api/v1/scrapers/runs/:run_id/logs`.
   - Tham số: `after`, `step`, `target`, `level` (mức tối thiểu), `limit` (1–1.000, mặc định 500).
   - Trả `{items, next}`. Đã đọc hết thì `next` giữ nguyên cursor, dashboard cứ gửi lại.

## Vì sao scraper không ghi thẳng Mongo

Plan ban đầu ghi "handler dùng chung ghi theo lô vào Mongo" cho cả scraper. Lúc làm thì thấy scraper chưa có kết nối Mongo nào. Chọn cách an toàn hơn:

- **Không thêm credential database vào 4 container scraper.** Các container này chạy trình duyệt mở nội dung web bên ngoài (TikTok, Threads), không nên giữ quyền ghi vào database chính.
- **Không thêm dependency.** Không cần thêm `pymongo` cho scraper, cũng không đổi biến môi trường trong compose.
- **Handler vẫn dùng chung**, chỉ khác sink: processor dùng `MongoRunLogSink`, scraper dùng `MemoryRunLogSink`.

**Đổi lại:**

- Scraper restart giữa poll thì mất các dòng server chưa kịp kéo. Tracker kéo theo chu kỳ poll (mặc định vài giây), nên chỉ mất đoạn cuối. Run đó vẫn hiện `UNKNOWN/POLL_UNAVAILABLE` như trước.
- Log scraper chậm hơn log processor một nhịp đồng bộ.

## Hệ quả

- Dashboard có dữ liệu để làm trang run kiểu CI ở đợt 1.
- Thêm một collection có TTL. 5.000 dòng × vài chục run mỗi ngày × 14 ngày vẫn nhỏ so với dữ liệu bài.
- Log DEBUG vẫn chỉ ở stdout.
- Log ở tầng Spark executor và Modal không về được, vì chạy ở process khác. Lỗi của chúng vẫn hiện qua dòng `job failed` kèm stack trace ở phía driver.
