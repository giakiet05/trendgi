# ADR-0022: Dashboard nhận thay đổi qua Server-Sent Events, bỏ polling

> Status: Accepted<br>
> Date: 2026-11-24<br>
> Liên quan: v0.6.0-plan.md (local reference: `docs/plans/v0.6.0-plan.md`) đợt 2, mục S1–S4, quyết định 24/11 S1 và Q5

## Bối cảnh

- **Dashboard polling ở nhiều chỗ với nhịp khác nhau:**
  - Trang run processing và run scraper: 2 giây.
  - Log của step: 2,5 giây.
  - Ô scraper, Overview, danh sách run, `pipeline/summary`: 10 giây.
  - Snapshot analytics: 60 giây.
  - Readiness: 10 giây.
- **Hệ quả:**
  - Trang scraper và Overview trông như phải refresh mới cập nhật, vì nhịp hỏi lại là 10 giây.
  - Request lặp lại kể cả khi không có gì thay đổi.
  - Mỗi chỗ phải tự chọn nhịp "nhanh khi đang chạy, chậm khi rảnh".
- **Kiệt chốt (24/11):** polling là nợ kỹ thuật, mọi chỗ dashboard polling đổi sang SSE.
- **Giới hạn đã biết:** server vẫn tự hỏi processor và scraper 2 giây một lần trong vòng reconcile. Q5 chốt chưa động tới phần này. Vì vậy SSE không làm dữ liệu nhanh hơn, chỉ bỏ được request lặp lại giữa dashboard và server.

## Quyết định

1. **Một luồng SSE `GET /api/v1/admin/events`** cho mọi dashboard.
   - Server gửi `retry: 3000`, sự kiện `ready`, rồi từng sự kiện dạng `data: <json>`.
   - Mỗi 15 giây gửi một dòng comment (`: ping`), để nginx và Cloudflare Tunnel không cắt kết nối đang im.
2. **Sự kiện chỉ báo "có thay đổi", không mang dữ liệu.**
   - Ví dụ: `{"type":"pipeline.run","id":"…","status":"RUNNING"}`, `{"type":"scraper.run","id":"…","source":"news"}`, `{"type":"run.log","id":"…","source":"pipeline"}`.
   - Dashboard nhận sự kiện thì invalidate đúng query của react-query, rồi đọc lại qua REST.
   - REST vẫn là nguồn dữ liệu duy nhất, nên không có hai bản dữ liệu có thể lệch nhau. Cache, phân trang và quyền truy cập giữ nguyên.
3. **Hub pub/sub chạy trong process** (package `internal/events`). Server chỉ có một instance, nên không cần broker.
   - Mỗi client có một hàng đợi 64 sự kiện, và việc phát sự kiện không bao giờ chặn chỗ gọi.
   - Hàng đợi đầy thì client đó nhận một sự kiện `resync` và tải lại mọi thứ đang hiển thị.
4. **Phát sự kiện tại chỗ ghi dữ liệu, bằng decorator bọc repository.**
   - Bọc các repository run pipeline, run scraper, backtest series, cấu hình scraper và log scraper: lưu thành công thì phát sự kiện.
   - Lịch ingest, cấu hình processing và reset analytics phát từ service.
   - Code nghiệp vụ không phải sửa.
5. **Log pipeline cần một vòng theo dõi.** Processor ghi log thẳng vào Mongo (ADR-0021), nên server không tự biết có dòng mới. Cách làm:
   - Mỗi 2 giây, với mỗi run đang chạy, server đọc `_id` của dòng log mới nhất (dùng index `run_order`). Thấy đổi thì phát `run.log`.
   - Không có run nào chạy thì vòng này không truy vấn gì.
   - Log scraper thì server tự kéo về, nên phát sự kiện ngay lúc ghi.
6. **Dashboard không còn polling dự phòng.**
   - `EventSource` tự nối lại khi mất kết nối. Mỗi lần nối lại, dashboard tải lại một lần các query đang mở, để không sót thay đổi xảy ra trong lúc mất kết nối.
   - Topbar hiện trạng thái luồng sự kiện: Live, Connecting, Reconnecting, Offline.
7. **Đi kèm:**
   - Đồng hồ thời gian chạy tự tăng mỗi giây ở trình duyệt.
   - Step CLUSTER báo tiến độ theo từng giai đoạn.
   - `pipeline/summary` cache phép gom tài liệu 30 giây, hoặc tính lại sớm hơn khi run mới nhất đổi.
   - nginx của dashboard có location riêng cho endpoint SSE: `proxy_buffering off`, `gzip off`, `proxy_read_timeout 1h`.

## Các phương án đã cân nhắc

- **Polling có luật (nhanh khi đang có run, chậm khi rảnh):** ít việc hơn và trễ tương đương, vì server vẫn reconcile 2 giây. Không chọn vì Kiệt coi polling là nợ kỹ thuật, và vẫn còn request lặp lại.
- **SSE đẩy nguyên dữ liệu:** bớt một lượt gọi REST. Không chọn vì dữ liệu trong sự kiện có thể lệch với REST, và phải làm lại cache cùng phân trang ở phía client.
- **WebSocket:** hai chiều nhưng dashboard không cần gửi gì lên. Phải tự xử lý nối lại và heartbeat, và qua Cloudflare Tunnel phức tạp hơn SSE.
- **Change stream của Mongo cho log:** cần replica set, mà Mongo local và trên homeserver đều là một node. Không chọn.

## Hệ quả

- Lúc không có gì chạy, dashboard không gửi request lặp lại nào, chỉ giữ một kết nối kèm heartbeat. Mở thêm tab không sinh thêm request lặp.
- Khi đang có run, số liệu đổi theo nhịp reconcile của server, khoảng 2 giây.
- Thêm một kết nối mở lâu đi qua nginx, Coolify và Cloudflare Tunnel. Nếu một proxy ở giữa buffer luồng này thì dashboard sẽ không còn tự cập nhật. Chấm "Live" ở topbar giúp thấy ngay chuyện này.
- Nếu sau này chạy nhiều instance server, hub trong process không đủ. Khi đó cần một broker (ví dụ Redis pub/sub) hoặc sticky session.
