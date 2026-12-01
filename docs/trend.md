# Khái niệm và phương pháp xác định trend

## 1. Mục đích

- Thống nhất khái niệm trend trong toàn bộ hệ thống.
- Tập hợp công thức tính TrendScore.
- Ghi lại quy tắc phân loại và các trường hợp xử lý liên quan.

## 2. Định nghĩa trend

- Trend là một topic hoặc sự kiện đang nhận được mức độ quan tâm tăng rõ rệt trong một khoảng thời gian xác định.
- Nội dung liên quan phải được nhiều nguồn độc lập cùng đề cập.
- Topic phải được phân biệt với nội dung phổ biến thường xuyên, quảng cáo, thư rác và nhiễu.
- Một nhóm nội dung giống nhau về ngữ nghĩa mới chỉ là một topic, chưa mặc nhiên là trend.
- Một nội dung có lượng tương tác lớn hoặc do một tài khoản lớn đăng chưa đủ để tạo thành trend.
- Topic trở thành trend khi mức độ thảo luận tăng hoặc lan rộng qua các lần quan sát.
- Hệ thống chỉ sử dụng một khái niệm trend và một phương pháp tính TrendScore cho tất cả nền tảng.
- Data từ Threads, TikTok, YouTube và RSS phải được chuẩn hóa về cùng một mô hình trước khi tính điểm.
- Khác biệt giữa các nền tảng được xử lý trong bước thu thập và chuẩn hóa data.
- Kết quả chỉ phản ánh trend trong tập nguồn công khai mà hệ thống giám sát tại từng thời điểm.
- Kết quả không đại diện cho toàn bộ Internet hoặc toàn bộ người dùng của từng nền tảng.

## 3. Từ topic đến trend

- Gom cụm cho biết những nội dung nào đang nói về cùng một topic.
- Theo dõi cùng topic qua các cửa sổ thời gian cho biết mức quan tâm đang tăng, ổn định hay giảm.
- Một cụm lớn tại một thời điểm có thể là topic phổ biến thường xuyên hoặc là trend đã qua đỉnh.
- Một topic có thể được xác nhận ngay trong batch đầu nếu đã có đủ bài với thời gian đăng trải qua nhiều cửa sổ và phạm vi lấy mẫu đủ rộng.
- Nếu thiếu data về các cửa sổ trước, trạng thái ban đầu chỉ là đánh giá tạm thời; số tương tác tại một thời điểm không chứng minh được tốc độ tăng tương tác.
- Danh sách `SeedChannel` là điểm khởi đầu phát hiện topic. Kết quả chỉ từ danh sách này chưa chứng minh được topic lan rộng ra cộng đồng.

## 4. Object

| Object | Ý nghĩa |
| --- | --- |
| `SeedChannel` | Channel có sẵn trong danh sách ban đầu, được cào để khám phá topic. Có thể là kênh lớn hoặc nhỏ. |
| `DiscoveredChannel` | Channel đã đăng một post được tìm thấy khi search topic. Đây là thông tin suy ra từ kết quả search để đo số channel độc lập, không phải mục tiêu cào chính. |
| `Post` | Bài viết, video hoặc bài báo lấy từ `SeedChannel` hoặc kết quả search topic. |
| `Topic` | Nhóm `Post` cùng nói về một nội dung hoặc sự kiện. |
| `TopicObservation` | Kết quả quan sát và đánh giá một `Topic` tại một thời điểm. |
| `Trend` | Một đợt quan tâm gắn với một `Topic`, được theo dõi từ lúc còn là candidate đến khi được xác nhận hoặc loại bỏ. |
| `TrendObservation` | Kết quả quan sát trạng thái và TrendScore của một `Trend` tại một thời điểm. |

Quan hệ chính:

- `SeedChannel` cung cấp các `Post` dùng để khám phá topic ban đầu.
- Search topic trả về các `Post`; `DiscoveredChannel` được xác định từ channel đã đăng những post liên quan đó.
- Một `Post` thuộc một `Topic` sau khi được kiểm tra ngữ nghĩa.
- Một `Topic` có nhiều `TopicObservation` và có thể tạo ra không, một hoặc nhiều `Trend` theo thời gian.
- Một `Trend` chỉ thuộc một `Topic` và có nhiều `TrendObservation`.
- `Trend` đã kết thúc vẫn được lưu; khi cùng topic bùng lên thành một đợt mới, hệ thống tạo `Trend` mới.

## 5. Process

| Process | Kết quả |
| --- | --- |
| `Crawl Seed Channels` | Thu được các post ban đầu từ `SeedChannel`. |
| `Cluster Seed Posts` | Gom các post ban đầu theo độ tương đồng. |
| `Identify Topics` | Tạo các `Topic` từ kết quả gom cụm. |
| `Search Topic` | Dùng API search hoặc custom scraper mô phỏng thanh search để lấy trực tiếp các post liên quan đến topic. |
| `Match Search Result Posts to Topic` | Giữ các post search thực sự liên quan đến topic; post không khớp có thể tham gia lần gom cụm tiếp theo. |
| `Count Independent Channels` | Xác định và đếm các channel khác nhau đã đăng những post search liên quan. |
| `Evaluate Topic` | Tạo `TopicObservation` và đánh giá tiềm năng của topic. |
| `Create or Update Trend` | Tạo `Trend` ở trạng thái `CANDIDATE` hoặc cập nhật trend đã có. |
| `Track Trend` | Tạo các `TrendObservation` để theo dõi vòng đời trend. |
| `Archive Trend` | Ngừng theo dõi tích cực nhưng vẫn giữ toàn bộ lịch sử. |

## 6. Condition

Mỗi condition có thể nhận `TRUE`, `FALSE` hoặc `UNKNOWN`. `UNKNOWN` được dùng khi data thiếu hoặc coverage chưa đủ; không tự chuyển thành `FALSE`.

| Condition | Câu hỏi cần trả lời |
| --- | --- |
| `topic_found` | Lần cào `SeedChannel` có tìm được topic không? |
| `relevant_posts_found` | Lần search mở rộng có tìm được post thực sự liên quan không? |
| `enough_data` | Data hiện tại có đủ để đánh giá topic hoặc trend không? |
| `outside_seed_interest` | Có post liên quan do channel ngoài danh sách seed đăng không? |
| `independent_spread` | Có nhiều channel độc lập cùng quan tâm không? |
| `activity_increasing` | Mức quan tâm đến topic hoặc trend có đang tăng không? |
| `trend_exists` | Topic đã có một `Trend` đang được theo dõi chưa? |
| `activity_falling` | Mức quan tâm đến trend có đang giảm không? |
| `inactive_long_enough` | Trend đã giảm hoặc không có hoạt động mới đủ lâu để kết thúc chưa? |
| `revived` | Topic của một trend đã kết thúc có xuất hiện một đợt tăng mới không? |

- Kênh lớn quan tâm, kênh nhỏ quan tâm, số nền tảng và mức tương tác là evidence trong `TopicObservation` và `TrendObservation`.
- Quy mô kênh độc lập với việc kênh thuộc `SeedChannel` hay `DiscoveredChannel`.
- Không tìm thấy `DiscoveredChannel` chỉ là bằng chứng topic chưa lan rộng khi `enough_data = TRUE`.
- Threshold cụ thể của các condition chưa được chốt ở giai đoạn này.

## 7. Status

### 7.1. Kết quả đánh giá topic

| Status | Ý nghĩa |
| --- | --- |
| `INSUFFICIENT_DATA` | Chưa đủ data hoặc coverage để kết luận. |
| `LOW_POTENTIAL` | Topic có ít hoạt động, ít nguồn độc lập và chưa có dấu hiệu phát triển. |
| `STABLE_TOPIC` | Nhiều lần quan sát cho thấy mức quan tâm đến topic tương đối ổn định, chưa có bằng chứng đang tăng hoặc giảm rõ rệt. |
| `POTENTIAL_TOPIC` | Topic có tín hiệu tăng hoặc lan rộng, đủ để tạo hoặc tiếp tục một `Trend` ở trạng thái `CANDIDATE`. |

### 7.2. Vòng đời trend

| Status | Ý nghĩa |
| --- | --- |
| `CANDIDATE` | Trend đang được theo dõi nhưng chưa đủ bằng chứng xác nhận. |
| `RISING` | Trend đang tăng về hoạt động hoặc độ lan rộng. |
| `PEAKED` | Trend đang ở vùng hoạt động cao nhưng đà tăng đã chững lại. |
| `FALLING` | Hoạt động mới của trend đang giảm. |
| `ENDED` | Trend đã giảm đủ lâu và được xác định đã kết thúc. |
| `DISMISSED` | Candidate không phát triển thành trend và không còn được theo dõi tích cực. |
| `ARCHIVED` | Trend cũ không còn được theo dõi thường xuyên nhưng vẫn được lưu để tra cứu. |

- `NOT_TREND` không được dùng làm status chung vì không phân biệt được thiếu data, topic ít tiềm năng và topic phổ biến ổn định.
- Không gán `STABLE_TOPIC` chỉ từ kết quả của một lần search; status này cần nhiều `TopicObservation` theo thời gian.
- `LOW_POTENTIAL` chỉ là kết quả tại lần đánh giá hiện tại, không phải kết luận vĩnh viễn; topic có thể được đánh giá lại khi xuất hiện data mới.
- `TREND_DETECTED` là event xác nhận một candidate đã trở thành trend, không phải status được lưu lâu dài.
- Vòng đời thông thường là `CANDIDATE → RISING → PEAKED → FALLING → ENDED → ARCHIVED`.
- Candidate không được xác nhận đi theo nhánh `CANDIDATE → DISMISSED → ARCHIVED`.
- Một lần giảm không đủ để chuyển trend sang `ENDED`; cần xét nhiều time window và coverage.
- Một topic bùng lên sau khi trend cũ đã `ENDED` tạo một `Trend` mới liên kết với cùng `Topic`.

## 8. TopicObservation

Mỗi `TopicObservation` là output của một lần `Evaluate Topic`.

| Thành phần | Ý nghĩa |
| --- | --- |
| `topic` | Topic được quan sát. |
| `observed_at` | Thời điểm thực hiện observation. |
| `seed_interest` | Mức quan tâm từ `SeedChannel`. |
| `discovered_interest` | Mức quan tâm thể hiện qua các post search từ channel ngoài danh sách seed. |
| `large_channel_interest` | Mức quan tâm từ các kênh lớn nếu xác định được. |
| `small_channel_interest` | Mức quan tâm từ các kênh nhỏ nếu xác định được. |
| `independent_spread` | Mức lan rộng qua các channel độc lập. |
| `cross_platform_spread` | Mức lan rộng qua các nền tảng. |
| `activity_direction` | Hoạt động đang tăng, ổn định hay giảm. |
| `enough_data` | Data có đủ để kết luận hay không. |
| `status` | Một status đánh giá topic trong mục 7.1. |
| `reasons` | Các bằng chứng giải thích vì sao topic nhận status đó. |
| `trend` | Trend được tạo hoặc liên kết; để trống nếu topic chưa tạo trend. |

- `TopicObservation` là output của một lần đánh giá topic, không bị ghi đè ở lần đánh giá sau.
- `TopicObservation` lưu bằng chứng và kết quả phân loại; `TrendObservation` lưu diễn biến của trend sau khi trend đã được tạo.
- TrendScore thuộc `TrendObservation`, không thuộc `TopicObservation`.

## 9. Flowchart

Sơ đồ 1 mô tả quá trình từ cào `SeedChannel`, xác định `Topic` đến khi một candidate được xác nhận là trend (`RISING`) hoặc bị loại (`DISMISSED`). Các trạng thái sau khi xác nhận thuộc sơ đồ vòng đời riêng.

```mermaid
flowchart TD
    SEED[SeedChannel] --> CRAWL[Crawl Seed Channels]
    CRAWL --> POSTS[Post]
    POSTS --> CLUSTER[Cluster Seed Posts]
    CLUSTER --> IDENTIFY[Identify Topics]
    IDENTIFY --> TOPIC[Topic]
    TOPIC --> SEARCH[Search Topic]
    SEARCH --> SEARCH_POSTS[Post từ kết quả search]
    SEARCH_POSTS --> MATCH[Match Search Result Posts to Topic]
    MATCH --> COUNT[Count Independent Channels]
    COUNT --> EVALUATE[Evaluate Topic]
    EVALUATE --> OBS[TopicObservation]

    OBS --> ENOUGH{"Data đủ để đánh giá? (enough_data)"}
    ENOUGH -- "Không / UNKNOWN" --> INSUFFICIENT[INSUFFICIENT_DATA]
    INSUFFICIENT --> RETRY[Search lại ở lần sau]

    ENOUGH -- Có --> RELEVANT{"Có post liên quan? (relevant_posts_found)"}
    RELEVANT -- UNKNOWN --> INSUFFICIENT
    RELEVANT -- Không --> LOW[LOW_POTENTIAL]

    RELEVANT -- Có --> OUTSIDE{"Có DiscoveredChannel quan tâm? (outside_seed_interest)"}
    OUTSIDE -- UNKNOWN --> INSUFFICIENT
    OUTSIDE -- Không --> LOW

    OUTSIDE -- Có --> SPREAD{"Lan qua nhiều channel độc lập? (independent_spread)"}
    SPREAD -- UNKNOWN --> INSUFFICIENT
    SPREAD -- Không --> LOW
    SPREAD -- Có --> POTENTIAL[POTENTIAL_TOPIC]

    LOW --> STOP[Ngừng theo dõi tích cực]
    POTENTIAL --> CREATE[Create or Update Trend]
    CREATE --> CANDIDATE[CANDIDATE]
    CANDIDATE --> TRACK[Track Trend]
    TRACK --> TREND_OBS[TrendObservation]

    TREND_OBS --> TRACK_ENOUGH{"Lần theo dõi đủ data? (enough_data)"}
    TRACK_ENOUGH -- "Không / UNKNOWN" --> KEEP[Giữ CANDIDATE, chờ lần sau]
    KEEP --> TRACK

    TRACK_ENOUGH -- Có --> INCREASING{"Mức quan tâm đang tăng? (activity_increasing)"}
    INCREASING -- UNKNOWN --> KEEP
    INCREASING -- Có --> DETECTED[TREND_DETECTED event]
    DETECTED --> RISING[RISING - sang sơ đồ 2]

    INCREASING -- Không --> STILL_SPREADING{"Vẫn lan qua nhiều channel? (independent_spread)"}
    STILL_SPREADING -- "Có / UNKNOWN" --> KEEP
    STILL_SPREADING -- Không --> DISMISSED[DISMISSED]
```

- “Nhiều” phải được hiểu là nhiều post liên quan đến từ nhiều channel độc lập, không chỉ nhiều post từ một channel.
- `DiscoveredChannel` được suy ra từ channel đăng post search liên quan; flow không cào toàn bộ channel này thêm một lần nữa.
- `STABLE_TOPIC` không xuất hiện trong nhánh của một lần search vì cần nhiều `TopicObservation` theo thời gian mới kết luận được topic ổn định.
- `enough_data` sau `TrendObservation` chỉ kiểm tra lần theo dõi hiện tại có đủ tin cậy để đổi status hay không. Nếu không đủ, hệ thống giữ `CANDIDATE`; không coi data thiếu là tín hiệu giảm.
- Flowchart trên mô tả quá trình tìm topic và xác nhận trend lần đầu; lifecycle tiếp theo nằm ở sơ đồ riêng bên dưới.

### Vòng đời của trend đã xác nhận

Sơ đồ 2 bắt đầu từ `RISING`, là điểm kết thúc của sơ đồ 1, và mô tả các trạng thái của trend sau khi được xác nhận.

```mermaid
flowchart TD
    RISING[RISING]
    PEAKED[PEAKED]
    FALLING[FALLING]
    ENDED[ENDED]
    ARCHIVED[ARCHIVED]

    RISING -- "Đà tăng chững, hoạt động còn cao" --> PEAKED
    RISING -- "activity_falling = TRUE" --> FALLING

    PEAKED -- "activity_increasing = TRUE" --> RISING
    PEAKED -- "activity_falling = TRUE" --> FALLING

    FALLING -- "activity_increasing = TRUE" --> RISING
    FALLING -- "inactive_long_enough = TRUE" --> ENDED

    ENDED -- "Archive Trend" --> ARCHIVED
```

- Mỗi lần đánh giá cần có `TrendObservation`. Nếu data hoặc coverage chưa đủ, giữ status hiện tại và chờ lần quan sát sau.
- `RISING` có thể chuyển thẳng sang `FALLING`; không bắt buộc đi qua `PEAKED`.
- `STABLE_TOPIC` là kết quả đánh giá `Topic` qua nhiều lần quan sát, không thuộc lifecycle của `Trend`.
- Nếu cùng topic bùng lên sau `ENDED`, tạo một `Trend` mới để lưu riêng lịch sử của đợt mới.
- Điều kiện và threshold cụ thể cho mỗi lần chuyển status vẫn cần được kiểm chứng bằng data.

### Lifecycle v2 (từ v0.4, ADR-0019)

Sơ đồ trên là lifecycle v1. Nó so 6 giờ hiện tại với 6 giờ trước, nên trạng thái chạy theo nhịp ngày đêm. Từ v0.4, run có `lifecycle.mode = v2` dùng cách khác:

- **Tín hiệu:** `share_24h`, tức tỷ lệ bài của topic trên tổng bài thu được trong 24 giờ trước `T`. Lúc mở trend, hệ thống lưu `pre_trend_share`, là tỷ lệ của 3 ngày trước đó, rồi giữ cố định.
- **Chuyển trạng thái:**
  - `CANDIDATE → RISING` khi tỷ lệ tăng. Nếu sau 24 giờ vẫn chưa tăng thì `DISMISSED`.
  - `RISING → PEAKED` khi tỷ lệ không lập đỉnh mới.
  - `→ FALLING` khi tỷ lệ còn bằng hoặc dưới 0,67 lần đỉnh.
  - `FALLING → ENDED` khi tỷ lệ xuống dưới mức cao hơn trong hai mức: 2 lần `pre_trend_share`, hoặc 0,15 lần đỉnh.
- **Sóng:**
  - Một trend đang `FALLING`, hoặc đã `ENDED` chưa quá 7 ngày, được tính là nóng lại khi tỷ lệ đạt 1,5 lần mức thấp nhất kể từ đỉnh. Trend quay về `RISING` với lý do `REVIVED`, và `wave` tăng thêm 1.
  - Cùng một sự kiện nóng nhiều lần vẫn là một `Trend`, có lịch sử `waves`. Chỉ khi `ENDED` đã quá 7 ngày thì mới tạo `Trend` mới.
- Trạng thái vẫn là 7 giá trị ở bảng 7.2. Run cũ không có `mode` thì giữ lifecycle v1.

### Quyết định của người (từ v0.4)

Người dùng không xoá topic hay trend. Mỗi thao tác là một trạng thái được lưu, có lịch sử, hoàn tác được, và các run sau phải tôn trọng:

| Thao tác | Lưu ở | Run sau làm gì |
| --- | --- | --- |
| Ẩn topic | `topics.hidden` | Không mở trend. Trend đang mở chuyển `DISMISSED` với lý do `MANUAL_HIDDEN`. LLM không phân tích topic hay trend của nó nữa |
| Đổi category | `topics.category_override` | Noise xử lý như ẩn. Event hoặc General thay cho scope của LLM ở cổng `GENERAL` |
| Bác bỏ trend | `trends.dismissed_by = USER`, `topics.trend_blocked_until` | Run không bao giờ ghi đè trend đó. Topic không mở trend mới trong 7 ngày; muốn chặn vĩnh viễn thì ẩn topic |
| Xác nhận / báo nhầm | `trends.label` | Không đổi trạng thái. Chỉ là nhãn để tính precision |

Phần hiển thị đổi ngay khi bấm. Phần tác động lên pipeline có hiệu lực từ run kế tiếp.

## 10. Theo dõi một topic theo thời gian

- Mỗi topic có một ID ổn định, tên đại diện, tập nội dung liên quan và lịch sử quan sát.
- Mỗi cửa sổ lưu: khoảng thời gian, số bài mới, số tác giả hoặc tòa soạn độc lập mới, số nguồn nền tảng, tỷ lệ từ nguồn mục tiêu và từ tìm kiếm mở rộng, chỉ số tương tác quan sát được, độ phủ thu thập và điểm đánh giá.
- Dùng `published_at` để tính số bài mới theo cửa sổ; một bài thu thập muộn vẫn thuộc cửa sổ đăng thật của nó.
- Dùng chênh lệch giữa các snapshot của cùng item để tính tăng trưởng tương tác; tránh cộng lại tổng lượt thích hoặc lượt xem cũ ở mỗi batch.
- So với các cửa sổ trước và mức hoạt động thường thấy của topic tương tự để phân biệt bùng lên với topic luôn phổ biến.
- Theo dõi số nguồn độc lập, thay đổi phạm vi từ nguồn mục tiêu sang nguồn ngoài danh sách và mức tập trung vào một vài tài khoản.
- Tìm kiếm mở rộng cần lặp lại có kiểm soát theo thời gian. Một lần tìm kiếm chỉ cho biết độ phủ tại thời điểm đó.
- Không có kết quả ở kênh nhỏ chỉ là tín hiệu yếu nếu tìm kiếm thiếu quyền, thiếu quota hoặc nền tảng không trả đủ kết quả.

## 11. Các kịch bản diễn biến

| Quan sát | Cách hiểu tạm thời | Hành động |
| --- | --- | --- |
| Chủ yếu kênh lớn đăng, ít nguồn ngoài danh sách | Có thể là topic do nguồn mục tiêu dẫn dắt; độ lan rộng chưa rõ | Tiếp tục tìm mở rộng và theo dõi; hạn chế kết luận từ tổng lượt xem |
| Kênh lớn và nhiều kênh nhỏ độc lập cùng đăng gần nhau | Tín hiệu lan rộng mạnh; có thể xác nhận trend ngay trong batch đầu nếu thời gian đăng trải qua nhiều cửa sổ và coverage đủ | Kiểm tra `published_at`, loại trùng, nguồn độc lập và coverage trước khi xác nhận |
| Lúc đầu ít bài, các cửa sổ sau tăng nhanh về bài và nguồn độc lập | Topic mới nổi | Tăng tần suất quan sát trong giới hạn quota |
| Nhiều bài nhưng gần như chỉ từ một tài khoản hoặc các bản đăng lại | Độ tập trung nguồn cao; chưa chứng minh topic lan rộng qua các nguồn độc lập | Kiểm tra trùng lặp, tách bài gốc khỏi bản đăng lại và đánh giá mức chi phối của một tác giả |
| Nhiều bài đều đặn trong thời gian dài, không tăng so với nền | Topic thường xuyên phổ biến | Không kết luận là trend tăng chỉ vì cụm lớn |
| Số bài mới giảm sau giai đoạn tăng, tổng lượt xem cũ vẫn cao | Có dấu hiệu chững hoặc giảm; một cửa sổ chưa đủ phân biệt `PEAKED` với `FALLING` | Đối chiếu hoạt động mới qua nhiều cửa sổ có coverage đủ trước khi đổi status |
| Không có bài mới nhưng một video cũ tiếp tục tăng tương tác | Nội dung riêng lẻ còn được xem; mức thảo luận của topic chưa chắc tăng | Theo dõi riêng tăng trưởng item và tăng trưởng topic |
| Không tìm thấy bài mới do lỗi nguồn hoặc thiếu quyền | Chưa biết mức quan tâm thực tế | Ghi nhận thiếu quan sát; không tự hạ điểm như thể hoạt động bằng không |
| Topic từng giảm rồi xuất hiện làn sóng bài mới | Nếu trend đang `FALLING`, có thể tăng lại; nếu đã `ENDED`, có thể là đợt mới của cùng topic | Chuyển trend đang `FALLING` về `RISING`; nếu đã `ENDED`, tạo `Trend` mới cho cùng `Topic`; chỉ tạo `Topic` mới khi nội dung hoặc sự kiện đã khác |

## 12. Điểm số và vòng đời

- TrendScore cần phản ánh diễn biến theo thời gian, độ mới, mức tương tác có thể quan sát, số nguồn độc lập và độ lan rộng ra ngoài danh sách mục tiêu.
- Độ đa dạng nền tảng không thay thế được số tác giả độc lập trong từng nền tảng.
- So sánh tài khoản lớn với tài khoản nhỏ chỉ khi có data về quy mô tài khoản đáng tin cậy; luôn giữ riêng tín hiệu nguồn mục tiêu và nguồn ngoài danh sách.
- Không đặt trọng số, ngưỡng công nhận hay ngưỡng kết thúc trước khi có data mẫu và tiêu chí đánh giá.
- Phân biệt `Trend` ở trạng thái `CANDIDATE` với trend đã được xác nhận. Candidate vẫn có lịch sử và được đánh giá lại.
- Trend đã công nhận có thể chuyển qua các giai đoạn mới nổi, bùng lên, đạt đỉnh và suy giảm theo hoạt động mới.
- Điểm xuống thấp trong một cửa sổ chưa đủ để kết thúc trend; cần xét các cửa sổ liên tiếp và độ phủ thu thập để tránh trạng thái đổi qua lại do nhiễu.
- Khi kết thúc, chuyển trend sang trạng thái lưu trữ để còn tra cứu và đánh giá lại; không xóa data chỉ vì điểm giảm.

### 12.1. Công thức tạm thời

> Trạng thái: ứng viên thử nghiệm, chốt tạm ngày 18/10/2026. Công thức dưới đây là đề xuất của dự án, chưa được kiểm chứng bằng data thực tế. Sau khi có data, có thể thay đổi cả thành phần, cách ghép điểm, phép chuẩn hóa và trọng số. Không dùng công thức này làm căn cứ duy nhất để xác nhận trend hoặc chuyển status.

- TrendScore được lưu trong từng `TrendObservation` để thử nghiệm xếp hạng mức bùng lên, đà tăng và độ lan rộng tại thời điểm quan sát.
- Các tham số chưa có giá trị mặc định; cần thu data thăm dò, xác định tiêu chí đánh giá và so sánh với các phương pháp đối chứng trước khi chọn.
- ~~Engagement chưa đưa vào công thức vì khả năng quan sát khác nhau giữa các nguồn.~~ **Đổi ở v0.8 (mục 3.5, 01/12/2026):** thêm tương tác `E_t` và độ phủ nền tảng `C_t` (mục 12.5). Nguồn không báo tương tác (News) không bị phạt: thành phần không quan sát được rời khỏi tổng và trọng số được chuẩn hoá lại.
- Từ v0.8, mỗi `trend_observations` lưu `score`, `burst`, `velocity`, `spread`, `coverage`, `engagement`, và `trends.latest_score` giữ bản mới nhất; trang Trends sắp xếp mặc định theo điểm này, Insights có bảng xếp hạng trend đang mở.

### 12.2. Data và ký hiệu

| Ký hiệu | Ý nghĩa |
| --- | --- |
| `t` | Cửa sổ quan sát hiện tại; các cửa sổ đem so sánh phải có cùng độ dài và phạm vi thu thập có thể đối chiếu. |
| `n_t` | Số post mới liên quan trong cửa sổ `t`, đã loại trùng và xếp theo `published_at`. |
| `n_(t-1)` | Số post mới liên quan trong cửa sổ ngay trước. |
| `b_t` | Mức post mới thường thấy từ các cửa sổ lịch sử có thể so sánh; cách ước lượng và độ dài lịch sử chưa chốt. |
| `a_t` | Số channel độc lập được xác định từ các post liên quan trong cửa sổ `t`. |
| `n_(j, t)` | Số post của channel `j` trong cửa sổ `t`; tổng theo các channel bằng `n_t`. |
| `o_t` | Số channel trong `a_t` nằm ngoài danh sách seed dùng cho lần đánh giá. |
| `n_*` | Mốc quy mô post để giảm ảnh hưởng của mức tăng tính trên quá ít post; cần hiệu chỉnh bằng data. |
| `k_B, k_V` | Hệ số chuẩn hóa mức bùng lên và đà tăng; cần hiệu chỉnh bằng data. |
| `rho` | Mức giữ lại tín hiệu lan rộng khi chưa có channel ngoài seed, với `0 <= rho <= 1`. |

- `n_*, k_B, k_V > 0`; số đếm không âm và `0 <= o_t <= a_t`.
- `clip(x, 0, 1) = min(1, max(0, x))`; `ln` là logarit tự nhiên.
- Thiếu lịch sử để tính `b_t` không đồng nghĩa mức nền bằng 0.
- Channel khác định danh chưa tự chứng minh độc lập; cần xét bản đăng lại, nội dung sao chép và mức tập trung nguồn.

### 12.3. Các thành phần thử nghiệm

Hệ số quy mô:

$$
M_t=\min\left(1,\frac{n_t}{n_\ast}\right)
$$

- `M_t` làm giảm đóng góp của mức tăng khi số post hiện tại còn nhỏ.

Mức bùng lên so với nền:

$$
B_t=M_t\cdot\operatorname{clip}\left(
\frac{\max\left(0,\ln\frac{n_t+1}{b_t+1}\right)}{k_B},0,1
\right)
$$

- `B_t` tăng khi số post mới vượt mức nền; bằng 0 nếu không vượt mức nền.

Đà tăng so với cửa sổ trước:

$$
V_t=M_t\cdot\operatorname{clip}\left(
\frac{\max\left(0,\ln\frac{n_t+1}{n_{t-1}+1}\right)}{k_V},0,1
\right)
$$

- `V_t` chỉ đo tăng trưởng số post; phiên bản này chưa đo tăng trưởng số channel độc lập.
- Số cộng thêm 1 giúp tỷ lệ log xác định khi số đếm bằng 0; đây cũng là lựa chọn cần kiểm chứng.
- Phần âm bị đưa về 0, nên cần giữ biến động gốc để đánh giá `activity_falling`; không dùng riêng `V_t` để phân biệt ổn định với suy giảm.

Độ phân tán qua channel và lan rộng ngoài seed:

$$
D_t=1-\sum_{j=1}^{a_t}\left(\frac{n_{j,t}}{n_t}\right)^2
$$

$$
S_t=D_t\left[\rho+(1-\rho)\frac{o_t}{a_t}\right]
$$

- `D_t=0` khi tất cả post thuộc một channel; giá trị tăng khi đóng góp phân tán qua nhiều channel.
- `o_t/a_t` bổ sung tín hiệu lan ra ngoài seed. Cần lưu danh sách hoặc phiên bản seed dùng cho observation để giải thích điểm.
- Nếu xác nhận được `n_t=0` và `a_t=0` với coverage đủ, quy ước thử nghiệm `D_t=S_t=0` để tránh chia cho 0. Thiếu quan sát không áp dụng quy ước này.

### 12.4. Ghép điểm và giới hạn

$$
\operatorname{TrendScore}_t=100\left(w_BB_t+w_VV_t+w_SS_t\right)
$$

$$
w_B,w_V,w_S\geq0,\qquad w_B+w_V+w_S=1
$$

- `B_t, V_t, S_t` nằm trong khoảng 0–1; nhân 100 chỉ đổi sang thang 0–100, không biểu thị xác suất topic là trend.
- Khi chưa chọn tham số, chưa có mức nền đáng tin cậy hoặc coverage không cho phép so sánh, chưa tính điểm; ghi `null` cùng lý do, không thay bằng 0.
- Điểm được tính cho observation đủ data vẫn phải đi kèm status và evidence. Các condition về tăng trưởng, nguồn độc lập và vòng đời được đánh giá riêng.

Các hạn chế đã biết cần kiểm chứng:

- Topic ổn định vẫn có thể nhận điểm từ `S_t`, dù `B_t=V_t=0`.
- Một channel đăng nhiều có thể được điểm cao từ `B_t, V_t`, dù `S_t=0`; điểm không tự bảo đảm `independent_spread`.
- `B_t` và `V_t` có thể phản ánh trùng một phần tín hiệu tăng; cần thử bỏ từng thành phần để đo đóng góp riêng.
- `M_t` hiện chỉ tác động lên `B_t, V_t`; ảnh hưởng của ít post lên toàn bộ điểm chưa được kiểm chứng.
- `D_t` tiến gần 1 khi nhiều channel đóng góp đều, nên không phân biệt mạnh các quy mô channel lớn khác nhau.
- Thay đổi danh sách seed có thể đổi `S_t` ngay cả khi hoạt động thực tế không đổi.
- Tăng quota, mở rộng truy vấn hoặc cải thiện thu thập có thể làm số post quan sát tăng giả; cần đánh giá khả năng so sánh coverage giữa các cửa sổ.
- Độ dài cửa sổ, cách tính mức nền, các tham số và cách xử lý data thiếu chưa có cấu hình đã được kiểm chứng.

### 12.5. Độ phủ nền tảng và tương tác (v0.8)

$$
C_t=\frac{\left|\{\text{nguồn có post trong cửa sổ } t\}\right|}{\left|\{\text{nguồn có document trong run}\}\right|}
$$

$$
E_t=M_t\cdot\operatorname{clip}\left(\frac{1}{k_E}\cdot\frac{1}{|P_t|}\sum_{p\in P_t}\ln\left(1+\frac{x_p}{\tilde{x}_{s(p)}}\right),0,1\right)
$$

- `x_p` là tổng likes, comments, shares, reposts, quotes, saves của observation mới nhất có số liệu; `P_t` là các post trong cửa sổ `t` có số liệu; `\tilde{x}_s` là trung vị `x` của nguồn `s` trên mọi post được gom cụm trong run. Chuẩn hoá theo trung vị của từng nguồn để TikTok (nhiều tương tác) không lấn Threads.
- Nguồn không báo số liệu (News) không vào `P_t`. Khi `P_t` rỗng, `E_t` là `null`.

$$
\operatorname{TrendScore}_t=100\cdot\frac{w_BB_t+w_VV_t+w_SS_t+w_CC_t+w_EE_t}{w_B+w_V+w_S+w_C+w_E}
$$

- Thành phần `null` (thường là `E_t`) rời cả tử số lẫn mẫu số, nên topic chỉ có News vẫn được xếp hạng trên các thành phần còn lại.
- Trọng số deploy v0.8: `w_B=0,3`, `w_V=0,2`, `w_S=0,15`, `w_C=0,15`, `w_E=0,2`, `k_E=1` (tổng bằng 1). Thiếu `w_C`, `w_E`, `k_E` thì giữ công thức v0.2 ở mục 12.4.
- Chưa hiệu chỉnh bằng backtest; số chọn để mỗi nhóm tín hiệu (tăng trưởng, lan rộng, quan tâm) có trọng lượng gần bằng nhau.

### 12.6. Điểm theo cả đợt trend (01/12/2026)

- Điểm theo cửa sổ (12.4, 12.5) về 0 ngay khi một đêm vắng bài làm cửa sổ mới nhất rỗng, dù trend vừa rất lớn. Từ 01/12, điểm lưu trên trend và `TrendObservation` tính trên **cả đợt**: từ cửa sổ mở trend (`created_at − W`) đến T, gồm `K` cửa sổ.
- Gọi `N_ep` là số post của đợt, `\bar b` là trung bình `baseline_windows` cửa sổ ngay trước đợt, `n_pre` là cửa sổ ngay trước đợt, `n_peak` là cửa sổ đông nhất trong đợt:

$$
B=M\cdot\operatorname{clip}\left(\frac{1}{k_B}\max\left(0,\ln\frac{N_{ep}+1}{K\bar b+1}\right)\right),\quad
V=M\cdot\operatorname{clip}\left(\frac{1}{k_V}\max\left(0,\ln\frac{n_{peak}+1}{n_{pre}+1}\right)\right),\quad M=\min\left(1,\frac{N_{ep}}{n^*}\right)
$$

- `S`, `C`, `E` tính như 12.3 và 12.5 nhưng trên mọi post của đợt. Đợt một cửa sổ (trend vừa mở) cho đúng điểm theo cửa sổ.
- Đợt dài hơn cửa sổ gom cụm trừ phần mức nền bị cắt về các cửa sổ mới nhất (lý do `EPISODE_CLIPPED`).
- Topic không có post nào trong run (cụm không hình thành lại) giữ điểm cũ (lý do `SCORE_KEPT_NO_MEMBERS`). Trend đã đóng giữ điểm lúc đóng.
- Độ nóng hiện tại vẫn có ở trạng thái vòng đời, z của phát hiện và trường `window_score` (điểm theo cửa sổ) trong `TrendObservation`.

## 13. Các quyết định cần kiểm chứng bằng data

- Độ dài cửa sổ quan sát và khoảng lịch sử dùng làm mức nền.
- Mức độ bao phủ tối thiểu để đánh giá trend ngay ở batch đầu.
- Cách so khớp topic qua các batch, kể cả khi sự kiện diễn biến và từ khóa thay đổi.
- Công thức điểm, cách xử lý chỉ số thiếu và mức ảnh hưởng tối đa của một tác giả.
- Ngưỡng công nhận, thời gian xác nhận suy giảm và điều kiện kết thúc trend.
- Cách phân bổ quota giữa theo dõi topic đã biết và khám phá topic mới.

Các mục trên là thiết kế cần thử nghiệm. Công thức và ngưỡng hiện ghi trong `docs/02-srs.md` chưa được xác nhận từ data thực tế; không coi chúng là kết luận cuối cùng của tài liệu này.
