# Quy tắc xử lý data cho phát hiện trend

## 1. Mục đích

Tài liệu này ghi nhận các quyết định tạm thời về vòng đời data sau khi scraper gửi event vào Kafka, gồm:

- retention của Kafka;
- ngưỡng tuổi của item dựa trên `published_at`;
- loại trùng trong và giữa các batch;
- cách giữ observation và metrics snapshot của cùng item;
- phạm vi xây dựng đặc trưng cho phát hiện trend.

Các quy tắc dưới đây phục vụ bài toán phát hiện trend trực tuyến trong thời gian ngắn. Công thức TrendScore và giá trị cuối cùng của các tham số tiếp tục được đánh giá riêng sau khi có thêm data thực tế.

## 2. Kafka và vòng đời raw event

Spark đọc một message không làm message đó bị xóa khỏi Kafka. Consumer offset và Spark checkpoint chỉ ghi nhận vị trí đã xử lý để tiếp tục đọc hoặc phục hồi sau lỗi.

Kafka tự dọn data theo cấu hình retention của topic:

- `cleanup.policy=delete` xóa các log segment cũ khi đạt giới hạn thời gian hoặc dung lượng;
- `cleanup.policy=compact` giữ giá trị mới nhất theo message key và có thể loại các giá trị cũ của cùng key;
- consumer đã đọc hay chưa không phải điều kiện trực tiếp để xóa message.

Các topic raw như `raw-news`, `raw-youtube`, `raw-tiktok` và `raw-threads` nên dùng `cleanup.policy=delete`. Không dùng compaction làm cơ chế lưu raw data vì cùng item có thể có nhiều observation và metrics snapshot cần được giữ riêng.

Kafka là bộ đệm có khả năng replay trong một khoảng thời gian, không phải kho lưu trữ vĩnh viễn. Retention của Kafka cần đủ dài để phục hồi sau downtime và chạy lại batch lỗi. Giá trị cụ thể phải dựa trên dung lượng, tốc độ ingest và khoảng phục hồi mong muốn; nó không mặc định bằng ngưỡng tuổi item dùng cho trend.

```text
Scraper
   ↓
Kafka raw-* ── retention và replay
   ↓
Spark Processor
   ↓
Kho item, observation, metrics, Topic và Trend
```

## 3. Ba loại thời gian

| Field | Vai trò |
| --- | --- |
| `published_at` | Thời điểm item được đăng; dùng để xếp item vào cửa sổ trend và kiểm tra tuổi item. |
| `metrics.observed_at` | Thời điểm quan sát metrics; dùng để tính biến động metrics của cùng item. |
| `collected_at` | Thời điểm scraper thu được event; dùng để audit độ trễ và coverage. |

Không dùng `collected_at` thay cho `published_at`. Một bài năm 2019 được cào vào năm 2026 vẫn là bài năm 2019, không phải bài mới của cửa sổ năm 2026.

## 4. Ngưỡng tuổi item

### 4.1. Quyết định tạm thời

Hệ thống cần một ngưỡng `max_item_age` để ngăn item quá cũ đi vào pipeline phát hiện trend hiện tại.

Giá trị thử nghiệm ban đầu:

```text
max_item_age = 30 ngày
```

Giá trị này phải được cấu hình và hiệu chỉnh bằng data; không hardcode rải rác trong processor.

Tại thời điểm đánh giá `T`:

```text
published_at < T - max_item_age
→ item quá cũ
→ không đưa vào active trend processing
```

`active trend processing` gồm:

- tạo embedding mới cho item;
- đưa item vào HDBSCAN hoặc bước khớp Topic;
- tăng số bài mới trong cửa sổ;
- tăng số channel độc lập;
- dùng item để kéo dài lifecycle của trend hiện tại.

Item quá cũ vẫn có thể được giữ ở raw data hoặc lưu metadata tối thiểu để audit. Việc lưu record và việc cho record tham gia phát hiện trend là hai quyết định khác nhau.

Triển khai (12/11/2026):
- Ngưỡng được áp dụng ở bước chọn input của stage Processing, không cắt ở Preprocessing.
- Mỗi run, Backend snapshot `PROCESSING_MAX_ITEM_AGE` và `PROCESSING_CLUSTER_WINDOW`, với `cluster_window ≤ max_item_age`. Chỉ document có `T − cluster_window ≤ published_at ≤ T` mới được embedding và gom cụm.
- Topic không được thấy lại trong `max_item_age` sẽ không còn được khớp.
- Trend `ENDED`/`DISMISSED` quá `max_item_age` chuyển sang `ARCHIVED`.
- Xem [ADR-0012](adr/0012-processing-bertopic-without-bertrend.md).

### 4.2. Lý do chọn threshold

Trend trực tuyến thường cần thể hiện hoạt động đáng kể trong khoảng gần hiện tại. Nếu một topic bắt đầu tăng nhẹ từ vài tháng trước nhưng hiện vẫn đang tăng mạnh, cửa sổ gần hiện tại vẫn phải thể hiện được:

- số bài mới tăng;
- số channel mới tăng;
- tốc độ xuất bản tăng;
- sự lan rộng sang các nguồn khác.

Không cần xử lý toàn bộ lịch sử từ khi tín hiệu đầu tiên xuất hiện để kết luận trạng thái hiện tại. Threshold giúp:

- giới hạn data phải embedding và gom cụm;
- giới hạn state dedup của Spark;
- tránh bài rất cũ làm một trend tiếp tục vô hạn;
- giảm độ phức tạp của baseline và lịch sử quan sát;
- giữ phạm vi đề tài tập trung vào trend trực tuyến ngắn hạn.

### 4.3. Giới hạn được chấp nhận

Threshold có thể bỏ lỡ:

- chủ đề tăng rất chậm trong nhiều tháng;
- xu hướng theo mùa;
- nội dung cũ bất ngờ nổi lại nhưng chưa tạo thêm hoạt động mới từ các channel khác.

Đây là giới hạn phạm vi nghiên cứu, không phải lỗi data. Nếu cần nghiên cứu xu hướng dài hạn, hệ thống phải có pipeline và baseline khác.

### 4.4. Cold start và baseline

Khoảng lịch sử dùng để tính baseline phải nằm trong data còn đủ điều kiện so sánh. Không lấy việc thiếu lịch sử trước `max_item_age` làm mức hoạt động bằng không.

Khi hệ thống mới chạy và chưa có đủ cửa sổ lịch sử:

```text
baseline chưa đủ
→ TrendScore hoặc condition phụ thuộc baseline là null/UNKNOWN
→ tiếp tục quan sát
```

Không backfill lịch sử vô hạn chỉ để tránh trạng thái cold start.

## 5. Threshold nghiệp vụ và Spark watermark

Hai khái niệm này liên quan nhưng không đồng nhất:

| Khái niệm | Vai trò |
| --- | --- |
| `max_item_age` | Quy tắc nghiệp vụ xác định item còn phù hợp với active trend processing hay không. |
| `allowed_lateness` hoặc watermark | Quy tắc stream xác định hệ thống chờ event đến trễ bao lâu và khi nào được dọn state cũ. |

Không có watermark, streaming dedup có thể phải giữ state của mọi ID từng quan sát. Có watermark, Spark có thể loại state cũ sau giới hạn đến trễ đã cấu hình.

State phục vụ active dedup chỉ cần bao phủ tối thiểu:

```text
max_item_age + allowed_lateness + safety margin
```

Các giá trị `allowed_lateness` và `safety margin` chưa được chốt; cần đo độ trễ thực tế của từng nguồn.

## 6. Loại trùng theo nhiều lớp

### 6.1. Trong scraper

Scraper chịu trách nhiệm:

- chuẩn hóa `external_id`;
- loại event trùng rõ ràng trong cùng response hoặc batch;
- gộp một item xuất hiện trong nhiều feed hoặc nhiều kết quả của cùng lần cào;
- giữ metadata của discovery được chọn, theo chính sách từng nguồn;
- gửi record theo format chung vào Kafka topic của nguồn.

Với RSS, cùng canonical URL xuất hiện ở feed trang chủ và feed chuyên mục vẫn chỉ publish một lần trong run. Scraper flush ngay từng feed hoàn tất, giữ discovery đầu tiên trong `source_specific.rss.feed_urls` và `source_specific.rss.observations`; không gom thêm metadata từ feed tới sau. Run tiếp theo vẫn có thể tạo observation mới cho cùng bài.

Scraper không giữ toàn bộ lịch sử item của hệ thống trong RAM và không query database cho từng item để làm dedup lâu dài.

### 6.2. Trong processor

Processor là nơi chịu trách nhiệm loại trùng xuyên batch và hợp nhất lịch sử.

| Loại định danh | Vai trò |
| --- | --- |
| `event_id` | Phát hiện cùng event bị gửi lại hoặc xử lý lại. |
| `(source, external_id)` | Phát hiện cùng item xuất hiện ở nhiều lần cào. |
| `metrics.observed_at` cùng phương thức quan sát | Phân biệt các metrics snapshot của cùng item. |

Khi lần cào A và B cách nhau ba ngày cùng gặp một item, processor không tìm lại event A trong Kafka. Processor tra state hoặc unique index theo `(source, external_id)`:

```text
Không tìm thấy item
→ tạo item mới
→ item có thể tăng số bài mới nếu đủ điều kiện thời gian

Đã có item
→ không tạo item mới
→ không tăng số bài mới lần nữa
→ hợp nhất observation và metrics snapshot mới
```

Tra cứu bằng hash table, state store hoặc database index không so sánh item mới với từng item cũ. Với một batch `N` event, dedup bằng hash thường gần `O(N)` thay vì so sánh từng cặp `O(N²)`.

Kafka message key nên được xây dựng từ `(source, external_id)` để các event của cùng item có thể đi vào cùng partition. Kho item cần unique index tương ứng và processor nên dùng bulk upsert theo batch.

### 6.3. Loại trùng item và observation

Cùng item không có nghĩa mọi event sau đều vô ích.

```text
Cùng event_id
→ replay của cùng event
→ bỏ bản trùng

Cùng (source, external_id), không có observation mới
→ không tạo item mới
→ không tăng n_t

Cùng (source, external_id), có metrics.observed_at mới
→ giữ metrics snapshot
→ vẫn chỉ có một item
```

Hai snapshot có cùng metrics nhưng thời gian quan sát khác nhau vẫn có thể có ích vì chứng minh mức tăng quan sát được bằng không. Không giữ snapshot thứ hai nếu nó chỉ là bản gửi lại của cùng `event_id`.

## 7. RSS và social platform

### 7.1. RSS

RSS thường trả lại nhiều bài giống nhau ở mỗi lần polling:

```text
10:00 → A, B, C
10:05 → D, A, B, C
10:10 → E, D, A, B
```

Cách giảm lặp:

- dùng `ETag` và `If-None-Match` nếu nguồn hỗ trợ;
- dùng `Last-Modified` và `If-Modified-Since` nếu nguồn hỗ trợ;
- giữ cache có giới hạn của các ID gần nhất theo feed;
- tiếp tục dùng processor làm lớp dedup có thẩm quyền.

RSS không có metrics nên việc gặp lại cùng bài thường không tạo thêm evidence trend. Có thể cập nhật `last_seen_at` hoặc coverage, nhưng không cần lưu một observation giống hệt sau mỗi lần polling.

### 7.2. YouTube, TikTok và Threads

Một item được cào lại có thể cung cấp metrics snapshot mới:

```text
Ngày 1: video X có 10.000 views
Ngày 4: video X có 500.000 views
```

Kết quả đúng:

```text
Số item = 1
Số metrics snapshot = 2
View delta = 490.000
```

Item không tăng số bài mới lần thứ hai, nhưng metrics snapshot mới có thể trở thành evidence về mức tăng tương tác khi công thức và điều kiện tương ứng được kiểm chứng.

## 8. Item cũ và tín hiệu revival

Một item có `published_at` cũ hơn `max_item_age` không được tính là bài mới, dù metrics của nó vừa tăng.

Quy tắc tạm thời:

- item cũ không tăng `n_t`;
- metrics snapshot mới của item cũ chỉ được giữ làm evidence khi item thuộc một Topic hoặc Trend đang được chủ động theo dõi;
- riêng metrics của một item cũ không đủ kéo dài trend vô hạn;
- nhiều bài mới hoặc nhiều channel mới cùng đề cập lại nội dung cũ có thể tạo tín hiệu revival;
- nếu trend cũ đã `ENDED`, một đợt hoạt động mới đủ điều kiện tạo một `Trend` mới liên kết với cùng `Topic`.

```text
Item cũ tăng metrics
        │
        ├── Có bài mới và nhiều channel mới
        │   → có thể hình thành đợt trend mới
        │
        └── Không có hoạt động mới khác
            → chỉ là engagement evidence
```

Quy tắc này tránh hai cực đoan: bỏ hoàn toàn tín hiệu tăng của item cũ và để một item cũ làm trend tồn tại mãi.

## 9. Item giống nhau về nội dung nhưng khác ID

Loại trùng định danh khác với phát hiện nội dung giống nhau:

| Trường hợp | Xử lý |
| --- | --- |
| Cùng `event_id` | Bỏ event replay. |
| Cùng `(source, external_id)` | Gộp về một item. |
| ID khác nhưng nội dung gần giống | Giữ item và xử lý ở preprocessing. |

Hai báo đăng cùng một thông cáo vẫn là hai item từ hai channel. Không xóa một bài chỉ vì tiêu đề hoặc embedding gần giống. Preprocessing có thể đánh dấu nội dung sao chép, đăng lại hoặc cùng sự kiện để bước đánh giá trend xem xét mức độc lập của nguồn.

Channel có định danh khác chưa tự chứng minh hoạt động độc lập. Mức lan rộng phải xét thêm bản đăng lại, nội dung sao chép và mức tập trung nguồn.

## 10. Xây dựng đặc trưng

Pipeline hiện tại không thực hiện feature engineering theo quy trình supervised learning gồm gán nhãn, chọn feature, train classifier và dự đoán trend.

Tuy nhiên, hệ thống vẫn cần xây dựng tín hiệu và đặc trưng tổng hợp theo thời gian. Có hai nhóm riêng:

| Nhóm | Mục đích | Ví dụ |
| --- | --- | --- |
| Đặc trưng ngữ nghĩa | Xác định các item cùng nói về nội dung nào. | Embedding tiêu đề và nội dung, độ tương đồng, cluster membership. |
| Đặc trưng hoạt động | Xác định Topic có đang phát triển thành trend hay không. | Số bài mới, tốc độ xuất bản, số channel độc lập, channel ngoài seed, metrics delta và coverage. |

Không trộn trực tiếp metrics, tuổi item hoặc channel count vào text embedding để gom Topic khi chưa có lý do thực nghiệm. Ranh giới xử lý:

```text
Text embedding
→ gom và theo dõi Topic

Topic + các cửa sổ thời gian
→ tạo tín hiệu hoạt động

Tín hiệu hoạt động
→ đánh giá trend và quản lý lifecycle
```

Nếu sau này xây mô hình supervised để phân loại trend, các tín hiệu tổng hợp này có thể trở thành feature đầu vào. Khi đó cần data gán nhãn, time-based split, kiểm tra leakage và đánh giá đóng góp từng feature.

## 11. Luồng xử lý tạm thời

```text
Scraper
├── Chuẩn hóa ID
├── Loại trùng trong lần cào
└── Gửi event và snapshot vào Kafka

Kafka raw-*
├── Giữ data theo retention
├── Spark đọc bằng offset/checkpoint
└── Không xóa message ngay sau khi đọc

Spark Processor
├── Validate schema
├── Loại event replay theo event_id
├── Kiểm tra published_at và max_item_age
├── Loại item quá cũ khỏi active processing
├── Upsert item theo (source, external_id)
├── Giữ observation hoặc metrics snapshot mới
├── Tạo embedding và gom Topic
└── Tổng hợp tín hiệu theo cửa sổ

Trend analysis
├── Đếm item mới theo published_at
├── Đánh giá metrics mới theo observed_at
├── Đếm channel độc lập
├── Đánh giá coverage
└── Quản lý từng đợt Trend
```

## 12. Các tham số cần kiểm chứng

| Tham số | Trạng thái |
| --- | --- |
| `max_item_age = 30 ngày` | Giá trị thử nghiệm ban đầu, chưa được hiệu chỉnh. |
| Kafka retention | Chưa chốt; phải dựa trên dung lượng và yêu cầu replay. |
| `allowed_lateness` | Chưa chốt; cần đo độ trễ của nguồn. |
| Watermark của Spark | Chưa chốt; phải phù hợp với `allowed_lateness`. |
| Khoảng baseline | Chưa chốt; phải nằm trong lịch sử có thể so sánh. |
| Thời gian tiếp tục theo dõi metrics của item | Chưa chốt; phải gắn với trạng thái Topic hoặc Trend. |

Không biến tham số chưa chốt thành giá trị mặc định ngầm trong code. Khi thiếu lịch sử hoặc coverage, kết quả phụ thuộc vào data đó phải là `null` hoặc `UNKNOWN`, không phải `0`.

## 13. Tài liệu liên quan

- Format record chung: `trend-data.md`.
- Giải thích record RSS thực tế: `news-record.md`.
- Topic, Trend, lifecycle và TrendScore tạm thời: `trend.md`.
- Apache Kafka topic configuration: https://kafka.apache.org/40/generated/topic_config.html
- Apache Spark Structured Streaming: https://spark.apache.org/docs/3.5.8/structured-streaming-programming-guide.html
