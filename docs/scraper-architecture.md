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

## TikTok: pacing và phục hồi search bất thường

Keyword mặc định dùng Top qua `/search`, chỉ ghép item từ response `/api/search/general/full/` với link `/video/` hợp lệ trên trang; bỏ card tài khoản và ảnh. Event ghi `search_top_web` và `search_general_full_api`, không gắn nhãn Video cho data Top. Env `TIKTOK_KEYWORD_SEARCH_SURFACE=video` giữ lựa chọn tab Video để kiểm tra riêng; không âm thầm đổi surface khi lỗi. Quyết định dựa trên quan sát cùng browser, cùng keyword: Top có kết quả trong khi Video báo rỗng; chưa kết luận nguyên nhân là rate limit toàn phiên.

TikTok cấu hình policy mới qua env, không thêm API hay trường dashboard. Giữ một target hoạt động tại một thời điểm; nghỉ giữa target 30–60 giây hoặc lâu hơn nếu command yêu cầu, chờ request item đang chạy trước khi scroll. Sau 5 target hoặc 15 phút tại ranh giới target, nghỉ 180–300 giây rồi thay tab scraper sở hữu trong cùng context. Module `browsing.py` cho phép ghé Home/Khám phá và scroll ngẫu nhiên trong tối đa 45 giây; không gắn collector, không publish data đề xuất và không tương tác like/follow/comment. Đây là policy thử nghiệm, không bảo đảm tránh CAPTCHA hay giới hạn truy cập.

Màn hình “Không tìm thấy kết quả dành cho…” phải khớp keyword, hiển thị ổn định qua hai lần kiểm tra cách nhau 1 giây và không có video/link hợp lệ mới được ghi `EMPTY_RESULTS_OBSERVED`; discovery dừng scroll sớm. Thông báo này không chứng minh thiếu video hoặc HTTP 429. Caption, text ẩn và nút Đăng nhập ở sidebar không phải tín hiệu tương đương. CAPTCHA, tường đăng nhập và HTTP 403/429 giữ nhánh xử lý riêng.

Ba target liên tiếp rỗng/chưa quan sát được kết quả kích hoạt nghỉ 300–600 giây, thay tab và retry các target nghi vấn theo thứ tự, mỗi target tối đa một lần. Nếu retry đầu vẫn thất bại hoặc chuỗi lỗi tái diễn, poll `FAILED` với `SEARCH_RESULTS_UNVERIFIED` và vẫn giữ data/counters. HTTP 429 dùng chung một đợt phục hồi tối đa, tôn trọng `Retry-After`; 403/đăng nhập không tự retry. CAPTCHA luôn chờ người xử lý; sau khi giải, nghỉ 60–120 giây theo policy rồi kiểm tra lại.

Mỗi poll lưu báo cáo nhỏ tại `/app/tmp/<poll_id>/target-outcomes.jsonl` phân biệt target hoàn tất, rỗng chưa xác minh, partial, lỗi và chưa chạy, kèm lịch sử tối đa hai lần thử. Đây là bằng chứng để chọn phần cào lại, chưa phải tự động resume sau restart. Log chỉ thêm HTTP/application status dạng số và số lượng response/item, không chứa request URL đầy đủ, cookie hoặc raw payload. Cấu hình chi tiết và cách tắt từng thành phần nằm trong README TikTok và `.env.example`.

## Image archival and streamed publication

Shared ownership remains in `apps/scraper/shared/src/scraper_shared`: `media.py` downloads bounded public raster images, `storage.py` implements an injected S3 adapter, and `batches.py` deduplicates and publishes at most 50 items at a time. Source collectors retain parsing and browser interactions. Four image workers per scraper never share Playwright objects. Threads tries to complete observed carousels in a separate detail tab; partial/unknown coverage remains explicit.

Raw v2 adds `content.media` and `media_completeness`; v1 remains readable. References contain role/order, original URL, archival state, and confirmed bucket/key/hash/MIME/size/time. `NOT_REQUESTED` describes URL-only operation with archival disabled; `STORED` and `FAILED` describe attempted archival. News has unknown/uncollected media. Hash keys reuse immutable bytes; no image bytes enter Kafka or MongoDB. No OCR is executed.

Social collectors emit during page discovery/hydration and flush before the full poll ends. The service retains poll-local item IDs and optional diagnostic records, not all raw content during normal API execution. Progress reports cumulative Kafka acknowledgments and media counters without premature terminal health. Missing images preserve the item and degrade health; a later Kafka failure preserves acknowledged lower bounds. Retry of failed images after a terminal run is not implemented. Source-health remains a final poll outcome.

Local deployment uses a private S3 bucket on MinIO built from pinned upstream source, with the separate `minio_data` volume. `media_data` retains the previous SeaweedFS archive for rollback and must not be mounted into MinIO. Scrapers use the ignored `deploy/.media.env` with mode 0600 (AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_DEFAULT_REGION). Console credentials are separate in ignored `deploy/.minio.env`; the initializer provisions the scraper's S3 user and bucket. Do not print credentials or overwrite existing ones. `MEDIA_ARCHIVE_ENABLED=true` enables the adapter; the default outside Compose is URL-only. Limits: MEDIA_WORKERS=4, MEDIA_MAX_BYTES=20971520, MEDIA_TIMEOUT_SECONDS=120, at most 3 attempts for transient failures, clipped by target/run deadlines. No automatic object expiration or deletion.

S3 is available locally at `http://localhost:9000`; Console is at `http://localhost:9001`. The generated local login note is `deploy/.minio-console-access.txt` (ignored, mode 0600). Browse bucket `thesis-media`, prefix `images/sha256/`. Start storage using `docker compose -f deploy/docker-compose.yml --profile scrapers up -d --build media-storage media-storage-init`. Never use `down -v` during migration. The local backend decision is [ADR-0010](adr/0010-minio-local-image-storage.md).

AWS uses the same Boto3 adapter: leave MEDIA_S3_ENDPOINT unset when running directly, or explicitly empty (`MEDIA_S3_ENDPOINT=`) in this Compose file to override its local default. Choose MEDIA_S3_BUCKET/REGION and MEDIA_S3_ADDRESSING_STYLE=auto, and use the default SDK credential chain/IAM role instead of local credentials. Local MinIO uses path-style. Stored metadata never embeds an internal endpoint or presigned URL. Moving existing images requires object copy and bucket-reference updates when the bucket name changes.

Initial verification on 2026-11-03 in Docker: 238 Python tests passed across shared/Threads/TikTok/YouTube/News, plus 2 isolated S3/Kafka integration tests; 107 Go tests and 308 subtests passed with race detection and vet; 57 dashboard tests, typecheck, and lint passed. Browser verification confirmed legacy runs show unavailable image counters. Subsequent permitted live checks archived 16 Threads images, 3 TikTok covers after manual CAPTCHA, and 3 YouTube thumbnails, with Kafka references and S3 byte/hash checks. Threads samples included low-resolution images and old posts; full-dataset suitability still needs review. No OCR was executed.

MinIO migration on the same date copied and verified all 27 existing objects across the main and integration buckets, preserving bucket/key, content type, custom metadata, bytes, and SHA-256. All 27 were rechecked after container recreation. All 45 shared tests passed against MinIO, including the 2 isolated Kafka/S3 integration tests for conditional reuse, denied anonymous access, and image round-trip. Console login returned 204 and authenticated bucket listing returned 200; the browser login page loaded. One new live YouTube item published successfully with a stored 97,652-byte thumbnail and HEALTHY outcome. Runtime revisions, overrides, and schedules remained unchanged.
