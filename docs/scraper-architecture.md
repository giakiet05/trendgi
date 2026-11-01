# Kiến trúc scraper và điều khiển từ Go backend

> Trạng thái: Cả bốn scraper đã triển khai và kiểm thử live. TikTok thu item từ response profile/search đã được trang công khai tải sẵn, không điều hướng trực tiếp tới từng video detail. All-seed poll gần nhất tạo 975 raw item; keyword poll `iPhone Duo` tạo 341 raw item và cả hai báo `HEALTHY`.
> Phạm vi: Bốn scraper, Go backend, Kafka và dashboard. Thiết kế chi tiết của Processor nằm ngoài tài liệu này.

Scraper chỉ thu thập, map/validate contract và dedup trong một poll. Nhận diện ngôn ngữ, lọc nội dung tiếng Việt và dedup xuyên lượt/nguồn thuộc Processor; số raw observation trong Kafka không đồng nghĩa số item tiếng Việt hợp lệ để phân tích.

## 1. Ranh giới và cấu trúc

- Có bốn Python scraper độc lập: Threads, TikTok, YouTube và News. Mỗi scraper được build thành một image, chạy trong một container và có vòng đời restart riêng.
- `apps/scraper/shared/` là Python package được cài vào từng image, không phải service riêng. Nó chứa runtime validation, Kafka publisher, logging và package `api/` dùng chung cho queue, idempotency, schema HTTP cùng routes. Contract event và tên topic nằm trong `packages/contracts/`. Không đưa browser, parser hoặc logic thu thập riêng của nguồn vào `shared`.
- Mỗi module dùng Python `src` layout, ví dụ `apps/scraper/news/src/news_scraper/`. Các file trong package ban đầu được giữ phẳng; chỉ tách thư mục khi logic thực tế lớn lên.
- Scraper tạo trực tiếp event theo contract chung từ dữ liệu nguồn. Chưa cần model nội bộ và `mapper.py` riêng chỉ để chuyển thêm một lần.
- Threads production thu thập bằng browser session đã đăng nhập. Threads API trong experiment chỉ còn là bằng chứng thử nghiệm, không phải đường thu thập của production scraper.
- Private API của bốn scraper nhận danh sách target đầy đủ từ backend trong từng command; không đọc seed/keyword files lúc startup. `targets` là mảng không rỗng gồm object `SEED` hoặc `KEYWORD`; News chỉ nhận `SEED`. `options` chỉ áp dụng cho lượt cào hiện tại; field bị bỏ qua dùng mặc định environment. CLI vẫn dùng `seeds.json`, `keywords.json` và `--keyword` để cào thử độc lập. Threads keyword search dùng tab Recent mặc định, giữ `discovery.query` và `scope=expanded`; scraper chưa tự phát hiện topic hoặc lọc ngôn ngữ. Cùng một poll dedup theo `external_id`, giữ đường discovery đầu tiên.
- Threads giữ tên file và package `api/` như News; bổ sung `browser.py`, `errors.py` và `scripts/profile_cards.js` để tách quản lý đăng nhập, mã lỗi an toàn và DOM extraction. Session lưu trong thư mục `.session/` đã ignore, mount vào `/app/session`; credentials chỉ được đọc từ process environment. Collector thử đăng nhập một lần nếu session không hợp lệ, dừng và trả mã `AUTH_REQUIRED`, `CHALLENGE_REQUIRED` hoặc `RATE_LIMITED` khi cần xử lý.
- TikTok giữ một Chromium persistent context trên dedicated thread trong toàn bộ vòng đời service, dùng DOM anchor để xác định identity/thứ tự và capture item từ `/api/post/item_list/` hoặc `/api/search/item/full/`. Seed và keyword là các poll độc lập nhưng dùng chung browser context; mỗi poll vẫn có deadline, health, dedup và Kafka publication riêng. Seed và keyword có trần độc lập lần lượt 100 và 1.000; không đạt trần không đồng nghĩa đã quan sát toàn bộ nền tảng.
- Experiment được giữ riêng tại `apps/experiments/` để tham chiếu và kiểm chứng parser.

## 2. Ai giữ lịch và ai thực hiện crawl?

Go backend là đầu mối điều phối. Dashboard gửi cấu hình và thao tác quản lý đến backend; backend lưu lịch từng nguồn trong MongoDB, xác định nguồn đến hạn và gửi lệnh chạy. Scraper không tự tính lần chạy tiếp theo và không đọc MongoDB trực tiếp.

Mỗi scraper mở một private HTTP API nhỏ trên Docker network. `internal` trong đường dẫn có nghĩa endpoint dành cho backend, không phải public API cho dashboard. Backend gọi trực tiếp bốn scraper; không có gateway trung gian khác.

| Tương tác | Cơ chế | Ý nghĩa |
| --- | --- | --- |
| Backend ra lệnh crawl | `POST /internal/polls` qua private REST | Scraper xác nhận nhận lệnh bằng `202 Accepted` và `poll_id`; lượt crawl tiếp tục chạy sau response. |
| Backend theo dõi lượt crawl | `GET /internal/polls/{poll_id}` qua private REST | Backend chỉ hỏi khi poll còn hoạt động, dự kiến mỗi 2–5 giây. |
| Backend kiểm tra scraper | `GET /healthz`, `GET /readyz` | Process còn sống; hoặc đã sẵn sàng nhận lệnh. Hai trạng thái này không thay cho kết quả crawl. |
| Backend đọc mặc định vận hành | `GET /internal/runtime-config` | Chỉ trả các thông số số học được phép từ settings lúc startup; không trả secret, không ghi MongoDB và không sửa snapshot của run đã nhận. |
| Backend cập nhật dashboard | REST snapshot và SSE | Dashboard nhận trạng thái gần realtime từ một Go backend duy nhất. |

Poll status trả về trạng thái như `QUEUED`, `RUNNING`, `COMPLETED`, `FAILED`; có thể kèm tiến độ theo target, số item đã gửi và lỗi tóm tắt. `202` chỉ xác nhận đã nhận lệnh, không chứng minh crawl thành công. Chưa cần SSE hay WebSocket giữa backend và scraper. Nếu sau này cần stream tiến độ chi tiết tức thì, có thể bổ sung SSE mà không đổi đường dữ liệu Kafka.

News scraper hiện dùng một background worker và hàng đợi có giới hạn. Package `api/` gồm `app.py` khởi tạo ứng dụng và dependency, `routes.py` khai báo endpoint, `schemas.py` định nghĩa request/response, và `worker.py` quản lý queue cùng poll state. Worker chuyển tác vụ blocking sang worker thread để HTTP event loop vẫn phản hồi được `/healthz`, `/readyz` và poll status trong lúc đang cào. Một `command_id` UUIDv7 được dùng lại với cùng payload sẽ trả poll hiện có; dùng lại với payload khác trả `409 COMMAND_ID_REUSED`.

Schema target và override nằm trong `scraper_shared/api/commands.py`. Worker xác nhận target theo từng nguồn và giữ lại options đã ghép với mặc định environment ngay khi nhận lệnh. Mỗi lượt cào dùng bản settings riêng; override không sửa process settings và không làm mất browser đang được TikTok giữ lại. API trả snapshot và counters, còn item chỉ đi qua Kafka.

Đã kiểm thử contract mới ngày 2026-11-01 bằng source overlay trong image runtime test sẵn có, không truy cập mạng ngoài: shared 16, Threads 63, TikTok 64, YouTube 41 và News 20 test đều pass. Mỗi suite được mount đúng seed fixture để kiểm tra cả CLI cũ. Các case mới kiểm tra startup không đọc target files, target chưa có trong local config, override/mặc định giữa hai poll, request timeout YouTube, browser TikTok được giữ lại và command replay. Đây là kiểm thử offline với collector/Kafka giả lập, không phải bằng chứng crawl live hoặc image production mới đã được triển khai.

## 3. Cấu hình địa chỉ scraper

Backend cần một địa chỉ private cho mỗi nguồn. Bốn giá trị được cấu hình theo deployment, rồi đưa vào một map `source → base URL` trong backend. Một HTTP client implementation dùng chung contract để gọi cả bốn service.

```dotenv
THREADS_SCRAPER_URL=http://threads-scraper:8000
TIKTOK_SCRAPER_URL=http://tiktok-scraper:8000
YOUTUBE_SCRAPER_URL=http://youtube-scraper:8000
NEWS_SCRAPER_URL=http://news-scraper:8000
```

Cả bốn scraper đã có service tương ứng trong Compose. Địa chỉ service là cấu hình tĩnh của backend; lịch chạy, nguồn mục tiêu và giới hạn thu thập là cấu hình nghiệp vụ do backend quản lý. Secret và browser session không được đóng vào image hay đưa vào public API.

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

## 5. Giới hạn hiện tại của command API

- Poll status và idempotency index chỉ giữ trong RAM, tối đa 100 poll gần đây. Scraper restart có thể làm mất status; backend nhận `404 POLL_NOT_FOUND` và phải đánh dấu command là gián đoạn hoặc không xác định.
- API hiện trả trạng thái thực thi và bộ đếm cuối cùng, chưa stream tiến độ chi tiết theo từng feed.
- Chưa có endpoint cancel, list poll, log hoặc schedule. Backend giữ lịch sử, lịch chạy và trạng thái dài hạn.
- Các endpoint `/internal/*` chỉ được đặt trong private Docker network; cơ chế xác thực service-to-service chưa được triển khai.
- Cả bốn scraper dùng chung HTTP contract. TikTok giữ profile lock suốt vòng đời service, chạy mọi Playwright operation trên một dedicated thread và báo `CHALLENGE_REQUIRED` khi cần người dùng xác minh. Challenge timeout không đóng browser; `readyz` không đảm bảo session không gặp CAPTCHA ở lượt cào tiếp theo.
