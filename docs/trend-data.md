# Data đầu vào để phân tích trend

> Đối chiếu cấu trúc public docs ngày 08/12/2026: đây là bài giải thích raw event, không phải bản schema đầy đủ. Validator và catalog hiện hành nằm trong [packages/contracts](../packages/contracts/src/trend_contracts). Năm source gồm `threads`, `tiktok`, `youtube`, `news`, `facebook`; xem [nguồn thu thập](sources.md) và [quy tắc lưu/xử lý](trend-processing.md).

> Cập nhật theo contract và validator trong code ngày 2026-11-07. Định nghĩa gốc: [`RawPostEvent`](../packages/contracts/src/trend_contracts/contracts.py); kiểm tra trước khi publish và khi Processor nhận: [`validate_raw_post`](../packages/contracts/src/trend_contracts/validation.py).

## 1. Mục đích

- Xác định data có thể thu thập từ Threads, TikTok, YouTube và nguồn tin RSS.
- Mỗi scraper map data nguồn về cùng một định dạng event trước khi gửi vào Kafka; processor nhận định dạng chung để xử lý.
- Bảo toàn sự khác nhau giữa các loại tương tác của từng nền tảng.
- Cung cấp data cần thiết để xây dựng và kiểm chứng công thức tính điểm trend.

## 2. So sánh data giữa các nguồn

| Nhóm data | TikTok | YouTube | Threads | Tin tức RSS |
| --- | --- | --- | --- | --- |
| Định danh nội dung | Mã video | Mã video | Mã bài viết | Mã bài báo |
| Loại nội dung | Video | Video | Bài thường, bài trích dẫn, bài đăng lại | Bài báo |
| Tiêu đề | Không có | Có | Không có | Có |
| Nội dung chữ gốc | Chú thích video | Mô tả video | Nội dung bài viết | Tóm tắt bài báo |
| Phụ đề video | Thu phụ đề tiếng Việt có sẵn nếu truy cập được | Thu phụ đề tiếng Việt có sẵn nếu truy cập được | Chưa áp dụng | Không áp dụng |
| Thẻ nội dung | Hashtag | Thẻ video | Có thể tách từ nội dung | Thường không có |
| Địa chỉ công khai | Có | Có | Có | Có |
| Thời gian đăng | Có | Có | Có | Có từ RSS |
| Tác giả hoặc nguồn phát hành | Tên tài khoản | Tên và mã kênh | Tên tài khoản | Tòa soạn |
| Số người theo dõi | Có trong nguồn cào hiện tại | Chưa thu thập | Chưa thu thập | Không áp dụng |
| Trạng thái xác minh | Có trong nguồn cào hiện tại | Chưa thu thập | Chưa thu thập | Không áp dụng |
| Lượt xem | Có | Có | Phụ thuộc quyền và loại bài | Không có |
| Lượt thích | Có | Có | Có thể thu thập | Không có |
| Bình luận hoặc trả lời | Có | Có | Có thể thu thập | Không có |
| Chia sẻ | Có | Không được YouTube Data API cung cấp | Phụ thuộc quyền truy cập chỉ số | Không có |
| Đăng lại | Không tách riêng | Không có | Có | Không có |
| Trích dẫn | Không có | Không có | Có | Không có |
| Lưu nội dung | Có | Không có | Không có | Không có |
| Thời lượng | Có khi nguồn cung cấp | Có khi nguồn cung cấp | Không áp dụng | Không áp dụng |
| Danh mục | Chưa có | Có | Chưa có | Có |
| Ảnh thu thập | Cover video | Thumbnail video | Ảnh đính kèm theo thứ tự quan sát | Chưa thu thập trong lượt nâng cấp này |

## 3. Các nhóm data chuẩn hóa

Tên trường lồng nhau được viết bằng dấu chấm, ví dụ `metrics.views`. Giá trị chưa quan sát hoặc chưa xác minh được giữ `null`; chỉ dùng `0` hoặc `false` khi đã quan sát đúng giá trị đó. Mảng rỗng và field tùy chọn tuân theo quy tắc riêng bên dưới. Các thời điểm dùng UTC.

| field | datatype | description | note |
| --- | --- | --- | --- |
| `schema_version` | integer | Phiên bản format event. | Raw hiện phát v2; validator vẫn đọc v1. Source health giữ v1. |
| `event_id` | string | ID của event thu thập. | Gửi lại cùng event thì giữ nguyên ID; lần cào mới tạo ID mới. |
| `source` | string | Nền tảng cung cấp item. | `threads`, `tiktok`, `youtube`, `news`. |
| `external_id` | string | ID của item trên nền tảng. | Cùng `source` xác định một item; thiếu ID ổn định thì chưa đưa vào tập item chuẩn hóa. |
| `content_type` | string | Loại nội dung. | `video`, `post`, `quote`, `repost`, `article`. |
| `url` | string | Địa chỉ công khai của item. | |
| `published_at` | datetime UTC | Thời điểm đăng. | Không thay bằng `collected_at` khi thiếu. |
| `collected_at` | datetime UTC | Thời điểm hệ thống thu thập. | |
| `content` | object | Nội dung của item. | |
| `content.title` | string | Tiêu đề gốc. | Không tự tạo tiêu đề giả. |
| `content.text` | string | Caption, description, nội dung bài hoặc tóm tắt RSS gốc. | Không ghép transcript/OCR vào đây; chưa phải text đã preprocess hoặc text đưa vào embedding. |
| `content.tags` | string[] | Hashtag hoặc thẻ nội dung. | |
| `content.language` | string | Ngôn ngữ nội dung. | |
| `content.thumbnail_url` | string | Địa chỉ ảnh đại diện. | |
| `content.duration_seconds` | integer | Thời lượng video, tính bằng giây. | |
| `content.media` | object[] hoặc null | Các tham chiếu ảnh và kết quả lưu trữ. | `null` khi chưa quan sát; `[]` khi xác nhận không có ảnh. |
| `content.media_completeness` | string | Mức đầy đủ của ảnh quan sát. | `COMPLETE`, `PARTIAL`, `UNKNOWN`; độc lập với tải ảnh thành công hay thất bại. |
| `content.transcript` | object, tùy chọn | Kết quả thu phụ đề có sẵn của video TikTok/YouTube. | Field có thể vắng; nếu có phải là object đầy đủ, không dùng `null`. |
| `content.transcript.status` | string | Kết quả của phần thu phụ đề trong lần quan sát. | `SUCCESS`, `NO_TRACKS_OBSERVED`, `LANGUAGE_UNAVAILABLE`, `FAILED`, `SKIPPED`. |
| `content.transcript.language` | string hoặc null | Mã ngôn ngữ của track đã chọn. | Giữ mã quan sát như `vi`, `vie-VN`; không suy ra ngôn ngữ từ khóa tìm kiếm. |
| `content.transcript.is_generated` | boolean hoặc null | Phụ đề tự động hay thủ công khi nhận diện được. | `true`: tự động; `false`: thủ công; `null`: chưa xác định. |
| `content.transcript.provenance` | string hoặc null | Đường lấy metadata của track đã chọn. | Hiện dùng `tiktok_web_subtitle_infos` hoặc `youtube_player_<client>_caption_tracks` (mặc định client `android`); không lưu URL track có chữ ký. |
| `content.transcript.observed_at` | datetime UTC | Thời điểm bắt đầu quan sát phần transcript. | Độc lập với thời gian đăng và thời gian quan sát metrics. |
| `content.transcript.text` | string hoặc null | Text gộp từ phụ đề đã parse. | Chỉ có khi `SUCCESS`; bỏ text cue trùng liên tiếp khi gộp, không cắt ngắn âm thầm. |
| `content.transcript.error_code` | string hoặc null | Mã lỗi hoặc lý do không thực hiện. | Bắt buộc khác rỗng với `FAILED`/`SKIPPED`; các trạng thái khác giữ `null`. |
| `author` | object | Tác giả hoặc nguồn phát hành. | |
| `author.external_id` | string | ID tài khoản, kênh hoặc nguồn phát hành. | Chỉ đếm channel độc lập khi định danh đủ tin cậy. |
| `author.username` | string | Tên tài khoản trên nền tảng. | |
| `author.display_name` | string | Tên hiển thị. | Không dùng riêng tên hiển thị để xác định channel độc lập. |
| `author.followers` | integer | Số người theo dõi tại thời điểm quan sát. | |
| `author.verified` | boolean | Trạng thái xác minh. | |
| `metrics` | object hoặc null | Một snapshot chỉ số tương tác. | `null` khi không có chỉ số quan sát được; nếu có object thì ít nhất một counter phải khác `null`. Quan sát lại không tạo item mới. |
| `metrics.observed_at` | datetime UTC | Thời điểm quan sát chỉ số. | |
| `metrics.method` | string | Phương thức lấy chỉ số. | `official_api`, `public_web`, `authenticated_web`. |
| `metrics.views` | integer | Lượt xem hoặc lượt phát. | |
| `metrics.likes` | integer | Lượt thích. | |
| `metrics.comments` | integer | Lượt bình luận hoặc trả lời. | |
| `metrics.shares` | integer | Lượt chia sẻ. | |
| `metrics.reposts` | integer | Lượt đăng lại. | |
| `metrics.quotes` | integer | Lượt trích dẫn. | |
| `metrics.saves` | integer | Lượt lưu. | |
| `discovery` | object | Đường phát hiện item. | Một item có thể có nhiều đường phát hiện nhưng chỉ được đếm một lần. |
| `discovery.method` | string | Cách tìm thấy item. | `target_account`, `keyword_search`, `hashtag_search`, `rss`, `public_profile_web`, `authenticated_profile_web`. |
| `discovery.scope` | string | Phạm vi tìm kiếm. | `seed`, `expanded`; không dùng để kết luận tác giả thuộc seed hay ngoài seed. |
| `discovery.target` | string | Tài khoản, kênh hoặc RSS mục tiêu. | |
| `discovery.query` | string | Từ khóa hoặc hashtag dẫn tới item. | |
| `source_specific` | object | Data riêng của nền tảng, chưa có trường chung tương ứng. | Processor không phụ thuộc vào đây cho xử lý chung. |

Kết quả trùng hệt trong cùng một lượt tìm kiếm không tạo thêm đường phát hiện hoặc bằng chứng mới. Việc một item xuất hiện ở nhiều truy vấn cũng không chứng minh topic lan rộng qua nhiều channel; phải đối chiếu định danh tác giả với danh sách seed của lần đánh giá.

Các trường `source`, `content_type`, `metrics.method`, `discovery.method` và `discovery.scope` chỉ nhận các giá trị đã liệt kê trong bảng. `metrics.method` mô tả nhóm phương thức chung; tên API hoặc kỹ thuật thu thập cụ thể được giữ trong `source_specific`. `target_account` dùng chung cho tài khoản Threads, kênh YouTube và nhà sáng tạo TikTok để tránh tạo nhiều giá trị có cùng ý nghĩa. `public_profile_web` và `authenticated_profile_web` phân biệt đường phát hiện item; `public_web` và `authenticated_web` phân biệt môi trường quan sát chỉ số.

## 4. Định dạng data chung

Threads, TikTok, YouTube và RSS dùng cùng một cấu trúc event ngay tại scraper. Mỗi scraper phát event của mình vào Kafka topic riêng (`raw-threads`, `raw-tiktok`, `raw-youtube`, `raw-news`); tách topic không làm thay đổi format. Scraper chịu trách nhiệm map trường nguồn sang trường chung, giữ `null` khi không quan sát được giá trị và ghi phương thức thu thập. Các chỉ số có ý nghĩa khác nhau vẫn nằm ở trường riêng, không cộng gộp tại đây. Processor dùng các trường chung để loại trùng, ghép lịch sử quan sát, xử lý nội dung và phân tích trend; `source_specific` chỉ giữ data riêng cần truy vết.

Topic riêng giúp quản lý việc thu thập và xử lý từng nguồn; khả năng chịu tải Kafka vẫn cần được đo và cấu hình theo số partition, broker và tốc độ consumer.

Raw v2 bổ sung hai trường media bắt buộc; event v1 cũ không có các trường này vẫn hợp lệ theo schema cũ. Mỗi tham chiếu ảnh có `role` (`thumbnail` hoặc `attachment`), `position` từ 0 trong từng role, `original_url`, `status`, `storage` và `error_code`. Cặp role/position không trùng trong cùng item. `thumbnail_url` vẫn giữ URL gốc để tương thích.

`NOT_REQUESTED` có `storage=null`, `error_code=null` khi chưa bật lưu ảnh. `STORED` có `error_code=null` và `storage` chứa `bucket`, `object_key`, `sha256`, `mime_type`, `size_bytes`, `stored_at`. `FAILED` giữ URL gốc, `storage=null` và mã lỗi khác rỗng. `object_key` dựa trên SHA-256 của bytes; nhiều item có thể cùng tham chiếu một object. Không đưa bytes, hostname storage nội bộ hoặc URL ký của object storage vào Kafka; URL ảnh gốc vẫn nằm trong `original_url`. Ảnh lỗi vẫn giữ item; mức đầy đủ `PARTIAL`/`UNKNOWN` không được tự đổi thành `COMPLETE` chỉ vì đã tải hết URL nhìn thấy. Chi tiết: [ADR-0009](adr/0009-s3-image-archive.md).

### 4.1. Thay đổi sau khi thêm transcript

Phiên bản vẫn là `schema_version=2`. Đây là phần bổ sung tùy chọn `content.transcript`, không đổi tên hoặc xóa trường cũ. Các producer/consumer dùng contract mới vẫn đọc được event v1 và v2 cũ không có transcript. Consumer dùng validator cũ kiểm tra object đóng phải được cập nhật trước khi đọc event có field mới; không mặc định mọi consumer cũ đều chấp nhận mở rộng này.

Khi đọc item, phân biệt ba phần nội dung:

- `content.text`: phần chữ gốc của bài/video.
- `content.transcript.text`: phụ đề có sẵn, gộp thành text trong lượt cào.
- `content.media`: tham chiếu thumbnail/ảnh bài đăng đã quan sát và kết quả lưu ở MinIO/S3.

Transcript là text trong Kafka, không phải file trên MinIO. Ảnh là object trên MinIO/S3, Kafka chỉ giữ tham chiếu. Chưa có field OCR trong raw contract; OCR vẫn đang ở experiment. Scraper không tải audio/video, không chạy nhận dạng giọng nói hoặc dịch tự động. Processor sẽ quyết định cách kết hợp các phần nội dung sau này.

| `status` | Ý nghĩa | `text` | `error_code` |
| --- | --- | --- | --- |
| `SUCCESS` | Đã tải và parse được phụ đề của track đã chọn. | Text khác rỗng. | `null` |
| `NO_TRACKS_OBSERVED` | Metadata quan sát được không lộ track phụ đề. Không chứng minh video không có phụ đề. | `null` | `null` |
| `LANGUAGE_UNAVAILABLE` | Có track quan sát được nhưng không khớp ngôn ngữ cấu hình, mặc định tiếng Việt. | `null` | `null` |
| `FAILED` | Đã thử nhưng lỗi truy cập, timeout, parse hoặc vượt giới hạn. | `null` | Ví dụ `TIMEOUT`, `CHALLENGE`, `EMPTY_SUBTITLES`, `EVENT_TOO_LARGE`. |
| `SKIPPED` | Không thực hiện do tắt chức năng, lặp item, hết budget hoặc ngừng phần thu phụ đề. | `null` | Ví dụ `DISABLED`, `DUPLICATE_OBSERVATION`, `BUDGET_EXHAUSTED`, `CIRCUIT_OPEN_CHALLENGE`. |

Nếu track đã được chọn rồi mới lỗi tải/parse, `language`, `is_generated` và `provenance` có thể vẫn được giữ; chưa chọn được thì giữ `null`. `is_generated=null` không được hiểu là phụ đề thủ công.

Event mới không lưu `segments` hay timing từng đoạn phụ đề để tránh lặp nội dung và tốn dung lượng. Parser chỉ giữ các đoạn tạm trong bộ nhớ để đọc định dạng và bỏ text trùng liên tiếp, sau đó phát text gộp. Validator vẫn đọc được field `segments` trong các event thử nghiệm cũ; không sửa hoặc xóa data Kafka đã có. Phiên bản raw vẫn là v2.

Lỗi transcript không làm mất item gốc. Health `HEALTHY` của lượt cào không bảo đảm mọi item có transcript; phải đọc trạng thái từng item. Dataset cũ không tự được bổ sung: field vắng nghĩa là event chưa ghi kết quả transcript, không được tự đổi thành `NO_TRACKS_OBSERVED`.

### 4.2. Ví dụ event hiện tại

Ví dụ minh họa cấu trúc, không phải số liệu đo thực tế: video YouTube có ảnh đã lưu và transcript thành công. `content.text` giữ description gốc; transcript nằm riêng.

```json
{
  "schema_version": 2,
  "event_id": "01900000-0000-7000-8000-000000000001",
  "source": "youtube",
  "external_id": "abcdefghijk",
  "content_type": "video",
  "url": "https://www.youtube.com/watch?v=abcdefghijk",
  "published_at": "2026-11-07T02:00:00Z",
  "collected_at": "2026-11-07T03:00:00Z",
  "content": {
    "title": "Giá vàng biến động mạnh",
    "text": "Mô tả video về diễn biến thị trường vàng.",
    "tags": ["giá vàng"],
    "language": "vi",
    "thumbnail_url": "https://example.com/thumbnail.jpg",
    "duration_seconds": 4,
    "media": [{
      "role": "thumbnail",
      "position": 0,
      "original_url": "https://example.com/thumbnail.jpg",
      "status": "STORED",
      "storage": {
        "bucket": "thesis-media",
        "object_key": "images/sha256/0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        "mime_type": "image/jpeg",
        "size_bytes": 234567,
        "stored_at": "2026-11-07T03:00:02Z"
      },
      "error_code": null
    }],
    "media_completeness": "COMPLETE",
    "transcript": {
      "status": "SUCCESS",
      "language": "vi",
      "is_generated": true,
      "provenance": "youtube_player_android_caption_tracks",
      "observed_at": "2026-11-07T03:00:01Z",
      "text": "Giá vàng hôm nay giảm mạnh.\nNgười mua cần theo dõi diễn biến thị trường.",
      "error_code": null
    }
  },
  "author": {
    "external_id": "UC0000000000000000000000",
    "username": null,
    "display_name": "Kênh minh họa",
    "followers": null,
    "verified": null
  },
  "metrics": {
    "observed_at": "2026-11-07T03:00:00Z",
    "method": "official_api",
    "views": 150000,
    "likes": 12000,
    "comments": 800,
    "shares": null,
    "reposts": null,
    "quotes": null,
    "saves": null
  },
  "discovery": {
    "method": "target_account",
    "scope": "seed",
    "target": "UC0000000000000000000000",
    "query": null
  },
  "source_specific": {
    "youtube": {"api": "youtube_data_api_v3", "live_broadcast_content": "none"}
  }
}
```

Ví dụ JSON trên biểu diễn một event thu thập với một snapshot `metrics` và một đường `discovery`; nó không phải toàn bộ lịch sử của item. Khi gửi lại chính event này, giữ nguyên `event_id` để nhận ra bản gửi trùng; lần cào mới tạo `event_id` mới. Những lần quan sát và đường phát hiện khác của cùng `(source, external_id)` phải được giữ riêng, không thay thế các lần trước.

Nếu phần lấy phụ đề bị timeout, item vẫn được publish; chỉ thay object `content.transcript` bằng kết quả như sau:

```json
{
  "status": "FAILED",
  "language": null,
  "is_generated": null,
  "provenance": null,
  "observed_at": "2026-11-07T03:00:01Z",
  "text": null,
  "error_code": "TIMEOUT"
}
```

Khung event giống nhau giữa bốn nguồn; các giá trị khác theo dữ liệu nguồn. TikTok giữ caption ở `content.text`, thường `content.title=null`, `is_generated` của transcript hiện giữ `null`; Threads dùng text bài và ảnh đính kèm; News dùng title/tóm tắt RSS với `metrics=null`. Threads/News hiện không phát field transcript. Dữ liệu cũ không có field này vẫn được đọc theo contract hiện tại.

## 5. Quy tắc ánh xạ chỉ số

| Trường chung | TikTok | YouTube | Threads | Tin tức RSS |
| --- | --- | --- | --- | --- |
| `views` | `playCount` | `viewCount` | `views` nếu được phép truy cập | `null` |
| `likes` | `diggCount` | `likeCount` | `likes` | `null` |
| `comments` | `commentCount` | `commentCount` | `replies` | `null` |
| `shares` | `shareCount` | `null` | `shares` nếu được phép truy cập | `null` |
| `reposts` | `null` | `null` | `reposts` | `null` |
| `quotes` | `null` | `null` | `quotes` | `null` |
| `saves` | `collectCount` | `null` | `null` | `null` |

## 6. Quy tắc xử lý data thiếu

- Mọi trường đã định nghĩa nhưng chưa quan sát hoặc chưa xác minh được giá trị phải giữ `null` ở data thô. Không tự điền default value cho thời gian, số đếm, trạng thái, nội dung hoặc định danh.
- `0` chỉ dùng khi nguồn thực sự cung cấp giá trị bằng không; `false` chỉ dùng khi trạng thái được xác nhận là sai. Mảng nguồn chưa quan sát giữ `null`, mảng xác nhận rỗng dùng `[]`.
- Field `content.transcript` có thể vắng trên event cũ hoặc nguồn chưa triển khai. Không tự thêm kết quả rỗng giả; nếu đã có object thì tuân theo bảng trạng thái ở mục 4.1.
- Với post card Threads đã parse đầy đủ, control `Reply` có mặt nhưng ô counter trống được xác nhận là `metrics.comments = 0`; thiếu control, card không đầy đủ hoặc parser lỗi thì giữ `null`.
- Nếu biết nguyên nhân thiếu data, ghi nhận riêng nguyên nhân như nguồn không cung cấp, không có quyền, lần cào lỗi hoặc trường không áp dụng; giá trị của trường vẫn là `null`.
- Không chuyển chỉ số không tồn tại của News hoặc YouTube thành `0`.
- Không gộp `shares`, `reposts`, `quotes` và `saves` ngay tại tầng thu thập.
- Không tự tạo thời gian đăng, chỉ số tương tác hoặc thông tin tác giả khi nguồn không cung cấp.
- Bản ghi thiếu `published_at` có thể được giữ để kiểm tra, nhưng không được dùng để tính bài mới, độ mới hoặc tốc độ tăng theo cửa sổ cho đến khi thời gian được xác minh. `collected_at` là thời điểm cào thực tế, không thay thế `published_at`.
- Nếu thiếu định danh channel đáng tin cậy, không đưa item vào phép đếm channel độc lập; nếu thiếu data cần thiết cho TrendScore, giữ điểm là `null` thay vì tính như thể giá trị thiếu bằng không.
- Preprocessing có thể làm sạch và tạo data suy ra riêng, nhưng phải giữ giá trị thô và trạng thái thiếu ban đầu để còn truy vết; không ghi đè `null` bằng giá trị suy đoán.

## 7. Snapshot chỉ số

- Không ghi đè và làm mất lịch sử chỉ số khi thu thập lại cùng một nội dung.
- Mỗi snapshot phải chứa `observed_at`, phương thức thu thập và các giá trị quan sát tại thời điểm đó.
- Hai lần quan sát có cùng chỉ số vẫn là hai mốc thời gian có ích để xác định mức tăng quan sát được bằng không; kết quả lặp của chính một lượt cào hoặc lần gửi lại không tạo snapshot thứ hai.
- Khi cào lại mà không quan sát được chỉ số, không tạo snapshot giả với các giá trị bằng không.
- Chuỗi snapshot của cùng item được dùng để tính tốc độ tăng và gia tốc của lượt xem, tương tác. Độ lan rộng qua channel được tính từ các item liên quan theo từng cửa sổ, không suy ra từ metric của một item.
- Việc phát hiện trend không được chỉ dựa vào tổng chỉ số tại một thời điểm.

Ví dụ:

```text
10:00 - 10.000 lượt xem, 500 lượt thích
10:30 - 18.000 lượt xem, 900 lượt thích
11:00 - 35.000 lượt xem, 1.700 lượt thích
```

## 8. Giới hạn diễn giải

- Threads có thể trả data khác nhau tùy quyền của ứng dụng, trạng thái xét duyệt và loại tài khoản.
- Chỉ số lấy từ giao diện công khai phải ghi rõ phương thức thu thập và không mặc định có độ tin cậy bằng API chính thức.
- Data từ News RSS phản ánh số lượng bài báo và số nguồn đề cập, không phản ánh trực tiếp lượt đọc hoặc tương tác của độc giả.
- Data chỉ đại diện cho tập tài khoản, kênh và nguồn tin mà hệ thống theo dõi.

## 9. Cách sử dụng một item đã chuẩn hóa

- Item là một nội dung duy nhất, được nhận diện bằng `source` và `external_id`; kết quả tìm kiếm lặp lại không tạo item mới.
- Cào lại item cũ không làm tăng số post mới. Nếu nội dung hoặc chỉ số thay đổi, giữ cùng định danh item và ghi nhận lần quan sát mới thay vì bỏ qua thay đổi hoặc ghi đè mất lịch sử.
- Ưu tiên quan sát lại item thuộc topic đang theo dõi trong giới hạn quota; không cần chủ động cào lại mọi item cũ. Khi tình cờ gặp lại item, tận dụng data mới nếu thực sự quan sát được.
- `published_at` dùng để xếp bài mới vào cửa sổ thời gian, kể cả khi bài được thu thập muộn.
- `collected_at` dùng để đo độ trễ và nhận biết hệ thống có bỏ lỡ một khoảng thu thập hay không.
- Các snapshot `metrics` của cùng item được lưu theo `observed_at`; lần đầu quan sát chưa cho biết tốc độ tăng tương tác của item.
- `author.external_id` hoặc định danh nguồn phát hành ổn định dùng để đếm số tài khoản, kênh hay tòa soạn độc lập; không dùng số item thay cho số nguồn.
- `author.followers` chỉ hỗ trợ phân tầng quy mô tài khoản khi thực sự có data; không suy ra tài khoản nhỏ từ việc không có số người theo dõi.
- `discovery.scope` phân biệt cách item được tìm thấy; channel thuộc seed hay ngoài seed được xác định từ định danh channel và danh sách seed dùng cho lần đánh giá. Một post của channel seed xuất hiện trong kết quả search vẫn là post của channel seed.
- Mã topic hoặc trend được gán sau bước so khớp ngữ nghĩa và theo dõi qua các batch; không phải thuộc tính do scraper tự xác định.
