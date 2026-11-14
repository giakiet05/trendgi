# Thiết kế sơ bộ module Processor

> Cập nhật: 12/11/2026. Trạng thái: ghi nhận các quyết định đã thống nhất và các đề xuất còn mở; chưa phải đặc tả triển khai hoàn chỉnh.

## 1. Mục tiêu và phạm vi đã chốt

Module Processor gồm hai stage: Preprocessing và Processing. Stage Processing (EMBED_DOCUMENTS → DISCOVER_TOPICS → EVALUATE_TRENDS) dùng BERTopic với encoder e5 trên Modal và tự quản lý Topic/Trend theo `trend.md`, không dùng thư viện BERTrend ([ADR-0012](adr/0012-processing-bertopic-without-bertrend.md)); chi tiết ở mục Processing bên dưới.

Backend quản lý pipeline: tạo run, điều phối từng step và quyết định retry hoặc cancellation. Processor thực thi step và trực tiếp đọc/ghi data, không truyền toàn bộ dataset qua Backend để lưu trữ. Processor không tự quyết định chuyển sang step tiếp theo của pipeline.

Sử dụng PySpark để hỗ trợ xử lý phân tán và chứng minh bằng thực nghiệm trong khóa luận. Hướng triển khai cần hỗ trợ chạy local trên một máy và cluster nhiều máy; topology và cách cấp tài nguyên chưa chốt. Không mặc định Spark nhanh hơn Python đơn luồng ở mọi kích thước data.

Tại một thời điểm chỉ một run được thực thi trong toàn module, bao gồm ingest và reprocess. Chính sách xếp hàng hoặc từ chối run mới sẽ được thiết kế sau.

## 2. Hành vi Preprocessing đã thống nhất

### Input và ranh giới batch

- Hỗ trợ ingest event mới từ Kafka và chạy lại data đã lưu trong DB.
- Với Kafka, chốt end offset của từng partition ở đầu run. Event đến sau mốc đó dành cho run kế tiếp. Cách xác định start offset, lưu manifest và tiến checkpoint cần chốt chi tiết.
- Giữ raw và provenance để truy vết; kết quả preprocessing có phiên bản để chạy lại và đối chiếu.

### Xử lý nội dung

- Validate contract, loại event replay, làm sạch text an toàn và lưu item/observation.
- Tạo text phân tích từ title, caption/text, transcript và tags. Quy tắc ghép và loại phần nội dung trùng sẽ được chốt riêng.
- Không ghi đè nội dung raw bằng text dẫn xuất.
- Bản đầu chưa tích hợp OCR hoặc LLM; chưa tự loại quảng cáo, bài ngắn hoặc nội dung ngoài chủ đề.
- Không loại item chỉ vì metrics thấp hoặc chưa quan sát được metrics.

### Lưu trữ và eligibility

- Item cũ nhưng hợp lệ vẫn được lưu; eligibility tham gia phân tích được đánh giá riêng theo mốc đánh giá của run. Ngưỡng tuổi chưa chốt.
- Item hợp lệ nhưng thiếu text vẫn giữ item, observation và media; đánh dấu chưa đủ text để phân tích, cho phép bổ sung nội dung về sau.
- Event sai contract không được lưu; chỉ ghi số đếm theo lý do và log kèm tọa độ Kafka. Chi tiết tại mục 3.
- Reprocess tạo phiên bản kết quả mới, giữ raw/observation và kết quả cũ. Cách chọn phiên bản cho Processing cần thiết kế tiếp.

## 3. Quyết định đã chốt ngày 11/11/2026

### Vai trò của Kafka và MongoDB

Kafka là bộ đệm tạm giữ data vừa cào trong thời hạn retention của topic (hiện cấu hình 30 ngày tại `deploy/docker-compose.yml`) để chờ vào pipeline. MongoDB là nguồn dữ liệu lâu dài: chứa data hợp lệ với giá trị gốc được giữ nguyên cùng các kết quả xử lý, phục vụ tính toán vòng đời trend. Reprocess đọc từ MongoDB và không phụ thuộc thời hạn lưu của Kafka.

### Các step Preprocessing

| Step | Thực thi | Input | Output lưu bền vững |
| --- | --- | --- | --- |
| `SEAL_INPUT` | Không cần Spark | End offset hiện tại của từng partition, hoặc tiêu chí chọn data từ DB khi reprocess | `offsets[]` hoặc tiêu chí chọn trong `processing_runs`; không đổi sau khi đã seal |
| `INGEST` | Spark đọc Kafka dạng batch theo đúng khoảng offset đã seal | `RawPostEvent` | `item_observations`, `content_items`, số đếm của run |
| `BUILD_DOCUMENTS` | Spark gọi thư viện làm sạch viết bằng Python thuần | Observation của các item trong phạm vi run | `item_documents` |

Run ingest chỉ build document cho các item có observation mới trong batch; build lại toàn bộ một cửa sổ thời gian thuộc về reprocess. Đổi quy tắc làm sạch chỉ cần chạy lại `BUILD_DOCUMENTS` từ MongoDB.

Offset được quản lý trong `processing_runs`: run ingest kế tiếp bắt đầu từ `last_offset + 1` của run ingest thành công trước đó, không dùng cơ chế commit offset của consumer group. Spark ghi MongoDB bằng pymongo trong `foreachPartition` với bulk upsert có khóa idempotency; chỉ chuyển sang MongoDB Spark Connector khi benchmark cho thấy khâu ghi bị nghẽn.

### Data sinh ra từ một RawPostEvent

`RawPostEvent` không bị sửa, xóa hoặc cập nhật field nào. Preprocessing chỉ sinh data mới bên cạnh để giữ khả năng truy vết.

| Collection | Số bản | Khóa duy nhất | Nội dung |
| --- | --- | --- | --- |
| `item_observations` | Một bản cho mỗi event | `_id` bằng `event_id` | Toàn bộ field của `RawPostEvent`, thêm `content_item_id`, `kafka.topic`, `kafka.partition`, `kafka.offset`, `ingest_run_id`, `stored_at`. Bất biến sau khi ghi. |
| `content_items` | Một bản cho mỗi item | `(source, external_id)` | `content_type`, `canonical_url`, `published_at`, `author_external_id`, `first_seen_at`, `last_seen_at`, `observation_count`, `latest_observation_id`, `topic_membership` do Processing ghi. Không chép title, text hoặc metrics. |
| `item_documents` | Một bản cho mỗi item và phiên bản làm sạch | `(content_item_id, preprocessing_version)` | Text đã làm sạch và ghép để đem đi embedding. |

Event phát lại có cùng `event_id` không tạo bản mới. Metrics, tác giả và đường phát hiện chỉ nằm ở `item_observations`; chuỗi observation của cùng item dùng để tính tốc độ tăng và đếm nguồn độc lập.

`item_documents` là điểm bàn giao giữa Preprocessing và Processing, đồng thời cho phép truy vết chính xác text nào đã được đem đi embedding và so sánh kết quả giữa các phiên bản quy tắc làm sạch. Các field:

| Field | Kiểu | Ý nghĩa |
| --- | --- | --- |
| `_id` | string | UUIDv5 tất định từ `content_item_id` và `preprocessing_version`. |
| `content_item_id` | string | Item mà document thuộc về. |
| `preprocessing_version` | string | Phiên bản quy tắc làm sạch. |
| `observation_id` | string | `event_id` của observation chính dùng làm input. |
| `source` | string | Chép từ item để lọc nhanh. |
| `published_at` | date hoặc null | Chép từ item để lọc theo cửa sổ thời gian. |
| `collected_at` | date | Thời điểm cào của observation chính. |
| `analysis_text` | string | Text đã làm sạch và ghép. |
| `text_parts` | array | Các phần đã ghép (`title`, `text`, `transcript`, `tags`) và observation nguồn của từng phần. |
| `char_length` | int | Độ dài `analysis_text`. |
| `channel` | string hoặc null | `source:author` của observation chính (Threads dùng username). |
| `flags.empty_text` | bool | Không có text dùng được; vẫn lưu nhưng không đem đi embedding. |
| `flags.short_text` | bool | Bài ngắn (dưới 24 ký tự); từ v0.2 không vào Processing. |
| `flags.bot_author` | bool | Tác giả là bot đã biết (v2: `threads:meta.ai`); không vào Processing. |
| `flags.reply` | bool | Bài Threads trả lời tài khoản khác (mở đầu bằng dòng `@handle`); không vào Processing. |
| `flags.low_content` | bool | Sau khi bỏ hashtag boilerplate, mention và URL còn dưới 6 từ; không vào Processing. |
| `removed_hashtags` | array | Hashtag boilerplate đã bỏ khỏi `analysis_text` (raw giữ nguyên). |
| `built_by_run_id` | string | Run đã build document. |
| `built_at` | date | Thời điểm build. |

Embedding vector và kết quả gán topic không thuộc `item_documents`; chúng thuộc stage Processing.

### Dọn rác (preprocessing v2, 13/11/2026)

Dữ liệu cào theo kênh và theo keyword chứa nhiều bài không mang chủ đề. Rác không bị xóa: document vẫn được lưu, chỉ gắn flag và bị Processing bỏ qua; raw observation không đổi. Quy tắc nằm trong `preprocessing/cleaning.py` và là một phần của `PREPROCESSING_VERSION`.

- Bỏ khỏi `analysis_text` hashtag câu view chung (`#xuhuong`, `#fyp`, `#tiktoknews`…) và hashtag "chữ ký" của kênh: hashtag có trong ít nhất 50% item của một kênh có từ 5 item trở lên (ví dụ `#theanh28`, `#mznews`). Chữ ký được tính trên toàn bộ item đã lưu của kênh ở BUILD_DOCUMENTS. Bỏ dòng `/` đứng riêng (dấu ngăn thẻ Threads). Dòng nhãn chủ đề đầu bài Threads do tác giả gắn nên được giữ.
- Gắn flag `bot_author`, `reply`, `low_content` như bảng trên. Hashtag nội dung còn lại được tính là từ, nên bài chỉ có `#halloween #buivien` vẫn được giữ.
- Kết quả trên bộ 66k: 727 bài bot, 2.356 reply, 1.527 bài ít nội dung; 12.076 bài được bỏ hashtag; 260 kênh có chữ ký.
- Chưa xử lý bài lạc query của keyword search (ví dụ shop "hoa tuoi ha noi" trả về cho "bigbang hà nội"); việc này cần so độ liên quan theo nghĩa nên thuộc Processing, làm sau.

### Event không hợp lệ

Chỉ event sai contract bị loại, ví dụ JSON hỏng, thiếu field bắt buộc hoặc sai kiểu. Nội dung event bị loại không được lưu vào MongoDB. Run ghi số đếm theo mã lý do vào `processing_runs` và ghi log mức WARN kèm topic, partition, offset để tra lại event gốc trong thời hạn lưu của Kafka. Scraper đã validate trước khi publish nên trường hợp này chủ yếu phản ánh lỗi hoặc lệch phiên bản contract.

Bài thiếu text, bài ngắn, bài cũ hoặc có metrics thấp vẫn là event hợp lệ: được lưu đầy đủ và chỉ gắn cờ trong `item_documents`.

### Quy tắc chọn dữ liệu

- `content_items.published_at` lấy giá trị khác `null` đầu tiên quan sát được và không bị thay đổi sau đó. Nếu observation sau báo giá trị khác, run ghi warning; giá trị của từng lần quan sát vẫn nằm trong `item_observations`.
- Document dùng observation mới nhất theo `collected_at`; nếu trùng thời điểm thì chọn offset lớn hơn trong cùng partition.
- Nếu transcript của observation mới nhất vắng hoặc có trạng thái khác `SUCCESS`, document mượn transcript `SUCCESS` gần nhất từ observation cũ hơn của cùng item và ghi nguồn trong `text_parts`. Quy tắc này không áp dụng cho title và text: nội dung rỗng ở observation mới nhất là kết quả quan sát thật, không được thay bằng bản cũ.

### Hiện trạng triển khai ngày 11/11/2026

Preprocessing đã được triển khai tại `apps/processor`; cách chạy và kiểm thử nằm trong README của module. Các chi tiết được quyết định trong lúc triển khai:

- `content_items._id` là UUIDv5 tất định từ `(source, external_id)`, `item_documents._id` là UUIDv5 tất định từ `(content_item_id, preprocessing_version)`. Nhờ đó replay và retry không cần tra cứu ID và không tạo bản trùng.
- Offset lưu dạng nửa mở `[start_offset, end_offset)`, khớp ngữ nghĩa watermark của Kafka. Run ingest mới chỉ nối tiếp từ run ingest có trạng thái `COMPLETED`: Backend lấy offset đã seal của run đó gửi kèm job SEAL_INPUT. Run thất bại không làm tiến offset nên range của nó được đọc lại an toàn ở run sau.
- Danh sách item cần build ở run ingest được suy ra từ tọa độ Kafka đã lưu trong `item_observations`, nên không phụ thuộc trạng thái trong RAM giữa các step.
- `content_items` được tính lại từ toàn bộ observation của item sau mỗi lần ingest, nên chạy lại không làm sai `observation_count`.
- Mã lý do loại event: `EMPTY_VALUE`, `INVALID_ENCODING`, `INVALID_JSON`, `INVALID_CONTRACT`, `TOPIC_SOURCE_MISMATCH`.
- Thứ tự ghép text hiện là title, text, transcript, tags; reprocess chọn item theo khoảng `last_seen_at` và danh sách nguồn tùy chọn.
- `validate_raw_post` được chuyển sang `packages/contracts` để scraper và Processor dùng chung một validator; `scraper_shared.validation` chỉ còn re-export.

### Điều phối pipeline (12/11/2026, [ADR-0011](adr/0011-backend-orchestrated-pipeline.md))

Đảo quyết định trước đó (Processor tạo run): **Backend sở hữu và điều phối pipeline, Processor là worker chạy từng step**, cùng cơ chế với scraper.

- Backend lưu `pipeline_runs`, mỗi run gồm stage Preprocessing (SEAL_INPUT → INGEST → BUILD_DOCUMENTS, hoặc SEAL_INPUT → BUILD_DOCUMENTS khi reprocess) và stage Processing (EMBED_DOCUMENTS → DISCOVER_TOPICS → EVALUATE_TRENDS khi Backend bật `PROCESSING_ENABLED`; tắt thì stage rỗng, hiển thị "Not configured"). Kind EVALUATE chỉ seal thời điểm T rồi chạy Processing. Chỉ một run chưa kết thúc tại một thời điểm.
- Mỗi lần chạy một step là một job: Backend ghi `job_id` và input vào MongoDB rồi gửi `POST /internal/jobs`; tracker đọc `GET /internal/jobs/{id}` và giao step kế khi step trước `COMPLETED`.
- Pause có hiệu lực ở ranh giới step; resume giao step kế. Cancel dừng job đang chạy qua Spark job group và kết thúc run. Retry (run `FAILED` hoặc `UNKNOWN`) tạo attempt mới cho đúng step lỗi với input đã seal. Run `CANCELLED` là trạng thái cuối.
- Worker restart làm mất job trong RAM, Backend ghi `UNKNOWN / JOB_LOST`; worker không phản hồi quá thời hạn thì `UNKNOWN / WORKER_UNAVAILABLE`.
- Không dùng consumer group của Kafka: offset được lưu theo từng run trong `pipeline_runs`, nên retry đọc lại đúng khoảng đã seal và truy vết được run nào đã đọc khoảng nào. Đổi lại Kafka UI không hiển thị lag; dashboard tự tính backlog (event đang chờ và event đã hết hạn trước khi kịp ingest) từ watermark của Kafka so với offset kết thúc của run INGEST hoàn tất gần nhất.
- Processor không còn ghi `processing_runs` và không còn CLI `ingest`, `reprocess`, `retry`; collection `processing_runs` cũ không được migrate.
- Dashboard có tab Pipeline dạng CI: chạy ingest, reprocess theo khoảng thời gian, pause, resume, cancel, retry, xem attempt và counter từng step, duyệt document và truy vết về observation gốc.
- Tập data dạng JSONL chạy được theo hai đường cùng quy tắc: `preprocess-jsonl` chạy Python đơn luồng, ghi kết quả ra file và đóng vai trò mốc so sánh khi benchmark; `replay-jsonl` đẩy từng dòng nguyên vẹn vào Kafka cách ly rồi chạy `ingest` thật trên Spark. Replay chỉ được phép trên stack cách ly `docker-compose.dataset.yml`. Ngày 11/11/2026, hai đường cho ra 65.985 document giống hệt nhau trên bộ ground truth 66.817 event.

## 4. Kiến trúc

```text
Backend — quản lý pipeline
    │ private HTTP, truyền ID và tham chiếu
    ▼
Processor control API
    │
    ▼
Execution service ──► Spark job thực thi step
    │                         │
    ▼                         ▼
Execution metadata     Kafka / MongoDB / artifact storage
```

Các trách nhiệm dự kiến tách trong code:

- HTTP adapter nhận lệnh và trả trạng thái; không thực thi thuật toán dài trong request.
- Execution service quản lý nhận attempt, idempotency và vòng đời thực thi.
- Spark job biến đổi data và ghi output.
- Storage adapters triển khai truy cập hạ tầng.
- Composition root cấu hình và lắp ráp dependencies.

Đã triển khai: Backend (`internal/pipeline`) giữ vai trò điều phối; Processor chạy một container worker với private API `/internal/jobs` (submit, đọc trạng thái, cancel), một luồng thực thi và Spark session dùng chung giữa các job, tự tắt khi rảnh. Cây thư mục và contract chi tiết nằm trong README của processor và server.

### Nguyên tắc retry

- Gửi lại request chưa rõ kết quả giữ nguyên attempt ID, không tạo execution mới.
- Retry step đã thất bại tạo attempt mới; có thể tiếp tục từ checkpoint hợp lệ nếu step hỗ trợ.
- Chỉ công nhận step thành công sau khi output và metadata cần thiết đã lưu bền vững.
- Thao tác ghi phải chịu được replay. Spark task retry không thay thế idempotency ở DB hoặc quản lý attempt.
- Mất liên lạc chưa đủ để kết luận execution đã chết; chưa tự khởi chạy execution thay thế chỉ dựa vào HTTP timeout.
- State machine, quyền ghi field, retry policy, checkpoint và cơ chế ngăn execution cũ công bố output vẫn cần chốt.

## 5. Các quyết định còn mở trước khi triển khai

1. Topology Spark, tài nguyên, network/storage dùng chung và cách submit/theo dõi job.
2. Checkpoint bên trong step dài, giới hạn số lần retry và lịch chạy tự động.
3. Đánh giá thứ tự ghép text và tiêu chí reprocess hiện tại bằng thực nghiệm.
4. Retention của MongoDB và xử lý `source-health`.
5. ~~Cách Processing chọn phiên bản `item_documents` để đọc.~~ Đã chốt: Processing đọc `PREPROCESSING_VERSION` hiện hành của worker.

Đã chốt tại mục 3: danh sách step và output, nơi quản lý offset, dedup observation, versioning document, xử lý event không hợp lệ và quy tắc chọn observation.

## 6. Kế hoạch kiểm chứng dự kiến

Toàn bộ kiểm thử và thực nghiệm chạy trong Docker:

- Unit test validate, dedup, làm sạch và ghép text.
- Integration test Kafka → Preprocessing → DB, gồm replay và record lỗi.
- Kiểm tra request trùng, restart, lỗi giữa chừng và reprocess theo phiên bản.
- Đối chiếu tính đúng của output giữa Spark local và cluster.
- Benchmark cùng dataset và quy tắc xử lý, đo thời gian tổng, throughput và tài nguyên. Phân biệt thí nghiệm cùng tổng tài nguyên với thí nghiệm tăng tài nguyên.
- Dùng ít nhất hai máy thực khi chứng minh triển khai phân tán; nhiều container trên cùng máy chỉ kiểm chứng cấu hình nhiều worker.

Các kiểm chứng trên chưa được thực hiện cho module Processor.

## 7. Tài liệu liên quan

- [Kiến trúc hệ thống](03-architecture.md).
- [Thiết kế database](05-database.md).
- [Chính sách lưu item từ Kafka](kafka-db.md).
- [Quy tắc xử lý data cho trend](trend-processing.md).
- [Preprocessing thử nghiệm](preprocessing.md), chưa phải implementation của service.
- [Experiment BERTrend](../experiments/bertrend/README.md): không tích hợp thư viện; chỉ tái hiện nhãn noise/weak/strong làm baseline đánh giá (ADR-0012).

Tài liệu này ghi nhận cuộc thảo luận hiện tại, không thay thế toàn bộ contract database hoặc kiến trúc đã có. Các điểm khác biệt phải được đối chiếu và đồng bộ trước khi triển khai; chưa coi các ngưỡng thử nghiệm hay đề xuất ở đây là mặc định đã duyệt.

## Processing (từ 12/11/2026)

Thời điểm đánh giá T được seal ở SEAL_INPUT: lúc seal với INGEST/REPROCESS, hoặc giá trị chọn khi tạo run EVALUATE. Tham số `PROCESSING_*` được Backend snapshot vào run. Mọi step đọc document của `PREPROCESSING_VERSION`, không mang flag loại trừ (`empty_text`, `bot_author`, `reply`, `low_content`), có `published_at` trong `[T − cluster_window, T]`. Vector embedding lưu kèm hash của text; document được build lại với text khác sẽ được embed lại thay vì dùng vector cũ.

| Step | Việc làm | Ghi |
| --- | --- | --- |
| EMBED_DOCUMENTS | Embed document chưa có vector của encoder hiện tại; gửi Modal theo chunk, ghi ngay từng chunk | `document_embeddings` (`_id = doc:identity_key`) |
| DISCOVER_TOPICS | BERTopic (UMAP, HDBSCAN, c-TF-IDF) trên vector có sẵn; khớp cụm với topic cũ cùng không gian embedding, đã thấy trong `max_item_age`, theo cosine một-một | `topics`, `topic_assignments` (theo run), `content_items.topic_membership` |
| EVALUATE_TRENDS | Đếm theo cửa sổ `trend_window`, tính baseline, channel, B/V/D/S và TrendScore; đánh giá topic; tạo hoặc cập nhật trend; archive trend đã kết thúc quá `max_item_age` | `topic_observations`, `trends`, `trend_observations` |

Quy tắc chính:
- ID của observation và của topic/trend mới là UUIDv5 theo run, nên retry ghi đè đúng bản của mình.
- Trạng thái "trước run" được đọc qua `*_before` (`centroid_before`, `status_before`, `inactive_streak_before`).
- Cửa sổ bắt đầu trước `coverage_start` được coi là chưa quan sát (null).
- `coverage_start` mặc định là `collected_at` nhỏ nhất. Khi backtest bộ crawl một lần thì đặt `PROCESSING_COVERAGE_START`.
- Nhãn BERTrend-style chỉ lưu ở `topic_observations.evaluation.bertrend` để so sánh.
- Backend chỉ đọc các collection này, qua `GET /api/v1/analytics/snapshot`.
