# Kiến trúc scraper và điều khiển từ Go backend

> Trạng thái: Thiết kế đã thống nhất để triển khai; chưa phải mô tả hệ thống đang chạy.
> Phạm vi: Bốn scraper, Go backend, Kafka và dashboard. Thiết kế chi tiết của Processor nằm ngoài tài liệu này.

## 1. Ranh giới và cấu trúc

- Có bốn Python scraper độc lập: Threads, TikTok, YouTube và News. Mỗi scraper được build thành một image, chạy trong một container và có vòng đời restart riêng.
- `apps/scraper/shared/` là Python package được cài vào từng image, không phải service riêng. Nó chứa contract event chung, Kafka publisher và quy ước logging. Không đưa browser, parser hoặc logic thu thập riêng của nguồn vào `shared`.
- Mỗi module dùng Python `src` layout, ví dụ `apps/scraper/news/src/news_scraper/`. Các file trong package ban đầu được giữ phẳng; chỉ tách thư mục khi logic thực tế lớn lên.
- Scraper tạo trực tiếp event theo contract chung từ dữ liệu nguồn. Chưa cần model nội bộ và `mapper.py` riêng chỉ để chuyển thêm một lần.
- Threads production thu thập bằng browser session đã đăng nhập. Threads API trong experiment chỉ còn là bằng chứng thử nghiệm, không phải đường thu thập của production scraper.
- Experiment được giữ riêng tại `apps/experiments/` để tham chiếu và kiểm chứng parser.

## 2. Ai giữ lịch và ai thực hiện crawl?

Go backend là đầu mối điều phối. Dashboard gửi cấu hình và thao tác quản lý đến backend; backend lưu lịch từng nguồn trong MongoDB, xác định nguồn đến hạn và gửi lệnh chạy. Scraper không tự tính lần chạy tiếp theo và không đọc MongoDB trực tiếp.

Mỗi scraper mở một private HTTP API nhỏ trên Docker network. `internal` trong đường dẫn có nghĩa endpoint dành cho backend, không phải public API cho dashboard. Backend gọi trực tiếp bốn scraper; không có gateway trung gian khác.

| Tương tác | Cơ chế | Ý nghĩa |
| --- | --- | --- |
| Backend ra lệnh crawl | `POST /internal/polls` qua private REST | Scraper xác nhận nhận lệnh bằng `202 Accepted` và `poll_id`; lượt crawl tiếp tục chạy sau response. |
| Backend theo dõi lượt crawl | `GET /internal/polls/{poll_id}` qua private REST | Backend chỉ hỏi khi poll còn hoạt động, dự kiến mỗi 2–5 giây. |
| Backend kiểm tra scraper | `GET /healthz`, `GET /readyz` | Process còn sống; hoặc đã sẵn sàng nhận lệnh. Hai trạng thái này không thay cho kết quả crawl. |
| Backend cập nhật dashboard | REST snapshot và SSE | Dashboard nhận trạng thái gần realtime từ một Go backend duy nhất. |

Poll status trả về trạng thái như `QUEUED`, `RUNNING`, `COMPLETED`, `FAILED`; có thể kèm tiến độ theo target, số item đã gửi và lỗi tóm tắt. `202` chỉ xác nhận đã nhận lệnh, không chứng minh crawl thành công. Chưa cần SSE hay WebSocket giữa backend và scraper. Nếu sau này cần stream tiến độ chi tiết tức thì, có thể bổ sung SSE mà không đổi đường dữ liệu Kafka.

## 3. Cấu hình địa chỉ scraper

Backend cần một địa chỉ private cho mỗi nguồn. Bốn giá trị được cấu hình theo deployment, rồi đưa vào một map `source → base URL` trong backend. Một HTTP client implementation dùng chung contract để gọi cả bốn service.

```dotenv
THREADS_SCRAPER_URL=http://threads-scraper:8000
TIKTOK_SCRAPER_URL=http://tiktok-scraper:8000
YOUTUBE_SCRAPER_URL=http://youtube-scraper:8000
NEWS_SCRAPER_URL=http://news-scraper:8000
```

Các tên host trên là tên service dự kiến trong private Docker network, chưa phải cấu hình Compose đã triển khai. Địa chỉ service là cấu hình tĩnh của backend; lịch chạy, nguồn mục tiêu và giới hạn thu thập là cấu hình nghiệp vụ do backend quản lý. Secret và browser session không được đóng vào image hay đưa vào public API.

## 4. Luồng data và trạng thái

```text
Dashboard ──REST cấu hình/quản lý──> Go backend
Dashboard <──SSE trạng thái───────── Go backend
Go backend ──private REST command/status──> Threads | TikTok | YouTube | News
Mỗi scraper ──Kafka native protocol──> raw-{source}
Mỗi scraper ──Kafka native protocol──> source-health
```

Mỗi scraper thu thập, parse và tạo event theo contract trong [trend-data.md](trend-data.md), sau đó publish bằng Kafka client trong `scraper_shared`. Bốn raw topic là `raw-threads`, `raw-tiktok`, `raw-youtube`, `raw-news`. Scraped items không đi qua private REST API hoặc Go backend.

`source-health` là topic chung để ghi kết quả kỹ thuật của một lượt crawl, kể cả lượt không có item hoặc thất bại. Nó dùng cho lịch sử quan sát nguồn, không dùng để stream tiến độ đang chạy. Backend theo dõi tiến độ đang chạy bằng poll status REST. Không suy ra nguồn khỏe chỉ vì có post, và không suy ra nguồn lỗi chỉ vì một lượt crawl rỗng.

Dashboard chung hiển thị lịch, trạng thái scraper, tiến độ poll, số item, lỗi tóm tắt và kết quả trend. Giai đoạn này không hiển thị từng dòng log scraper. Scraper ghi structured log ra stdout/stderr với `source` và `poll_id`; xem log bằng Docker, hoặc qua Loki/Grafana nếu sau này triển khai hệ thống log tập trung.

## 5. Điểm cần chốt trước khi code command API

- Quy định chính xác request/response và xác thực private REST giữa backend và scraper.
- Quy định backend lưu command ID/poll ID, timeout và cách đối chiếu khi scraper chết sau `202`. Queue chỉ ở RAM không bảo đảm lệnh đã nhận sẽ được thực thi sau restart.
- Quy định retry cùng command ID và chống chạy trùng, kể cả khi kết quả publish Kafka đã thành công nhưng phản hồi trạng thái bị mất.
- Quy định các trường tiến độ tối thiểu, thời gian lưu poll status và hành vi khi backend hỏi một poll ID không còn trong bộ nhớ scraper.
- Đồng bộ quyết định Python scraper và backend-owned scheduling với [SAD](03-architecture.md), [API contract](04-api.md), [database design](05-database.md), ADR và implementation plan trước khi triển khai production.
