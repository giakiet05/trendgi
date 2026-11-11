# Giải thích một record tin tức RSS

## 1. Mục đích

Tài liệu này giải thích cách đọc một record tin tức RSS sau khi scraper ánh xạ dữ liệu nguồn sang format chung trong `trend-data.md`. Ví dụ sử dụng một bài của Tuổi Trẻ được phát hiện trong feed Thư giãn.

Record gồm hai nhóm data:

- data chuẩn hóa phục vụ loại trùng, gom cụm và phân tích trend;
- data nguồn phục vụ truy vết, kiểm tra và xử lý lại khi cần.

## 2. Feed, item và channel

Một feed là một tài liệu XML chứa danh sách bài thuộc một phạm vi do báo công bố, chẳng hạn trang chủ hoặc một chuyên mục. Mỗi bài trong feed là một `item`.

```text
Tuổi Trẻ
└── Feed Thư giãn: https://tuoitre.vn/thu-gian.rss
    ├── Item A
    ├── Item B
    └── Item “Xứ hoa thành 'xứ họa'”
```

Một bài có thể xuất hiện trong nhiều feed. Hệ thống vẫn xem đó là một item, đồng thời giữ lại tất cả feed đã phát hiện bài. Các feed của cùng một báo không phải các channel độc lập. Khi tính độ lan rộng, Tuổi Trẻ chỉ được tính là một channel qua `author.external_id = tuoitre.vn`.

## 3. Record ví dụ

```json
{
  "schema_version": 1,
  "event_id": "cba60c5e70f4475e80d0adc23da4e927",
  "source": "news",
  "external_id": "https://tuoitre.vn/xu-hoa-thanh-xu-hoa-20190815114940684.htm",
  "content_type": "article",
  "url": "https://tuoitre.vn/xu-hoa-thanh-xu-hoa-20190815114940684.htm",
  "published_at": "2019-08-24T12:50:08Z",
  "collected_at": "2026-10-19T06:39:08Z",
  "content": {
    "title": "Xứ hoa thành 'xứ họa'",
    "text": "TTO - Trận lũ vừa qua ở Đà Lạt - Lâm Đồng khiến dân chúng bàng hoàng, chưng hửng. Cao nguyên yên bình bỗng dưng tan hoang trong lũ dữ. Xứ hoa bỗng một ngày tai họa đổ xuống thành “xứ họa”.",
    "tags": null,
    "language": "vi",
    "thumbnail_url": "https://cdn2.tuoitre.vn/thumb_w/1200/2019/8/15/ava-da-lat-phu-quoc-mua-ngap-1565854203626909793198-crop-1565854220466273804844.jpg",
    "duration_seconds": null
  },
  "author": {
    "external_id": "tuoitre.vn",
    "username": null,
    "display_name": "Tuổi Trẻ",
    "followers": null,
    "verified": null
  },
  "metrics": null,
  "discovery": {
    "method": "rss",
    "scope": "seed",
    "target": "https://tuoitre.vn/thu-gian.rss",
    "query": null
  },
  "source_specific": {
    "rss": {
      "feed_urls": [
        "https://tuoitre.vn/thu-gian.rss"
      ],
      "observations": [
        {
          "feed_url": "https://tuoitre.vn/thu-gian.rss",
          "feed_title": "TUOI TRE ONLINE - Thư giãn - RSS Feed",
          "feed_language": "vi-vn",
          "title_raw": "Xứ hoa thành 'xứ họa'",
          "guid": null,
          "link_raw": "https://tuoitre.vn/xu-hoa-thanh-xu-hoa-20190815114940684.htm",
          "description_raw": "TTO - Trận lũ vừa qua ở Đà Lạt - Lâm Đồng khiến dân chúng bàng hoàng, chưng hửng. Cao nguyên yên bình bỗng dưng tan hoang trong lũ dữ. Xứ hoa bỗng một ngày tai họa đổ xuống thành “xứ họa”.",
          "pub_date_raw": "8/24/2019 7:50:08 PM",
          "byline": "Tuổi Trẻ Cười",
          "published_at_source": "rss_pub_date_with_source_timezone"
        }
      ]
    }
  }
}
```

Record cho biết Tuổi Trẻ đăng bài vào lúc 19:50:08 ngày 24/08/2019 theo giờ Việt Nam. Scraper phát hiện lại bài trong feed Thư giãn vào lúc 13:39:08 ngày 19/10/2026 theo giờ Việt Nam. Bài rất cũ vẫn có thể xuất hiện trong feed, vì vậy preprocessing phải lọc cửa sổ trend bằng `published_at`, không dùng thời điểm vừa cào được bài.

## 4. Định danh item và event

| Field | Giá trị ví dụ | Vai trò |
| --- | --- | --- |
| `schema_version` | `1` | Xác định phiên bản format để consumer xử lý tương thích. |
| `event_id` | `cba60...` | Định danh một event do scraper tạo. Lần cào mới tạo event mới. |
| `source` | `news` | Xác định nhóm nguồn và Kafka topic `raw-news`. |
| `external_id` | URL bài đã chuẩn hóa | Định danh item để loại trùng cùng với `source`. |
| `content_type` | `article` | Xác định loại nội dung. |
| `url` | URL bài đã chuẩn hóa | Địa chỉ công khai để mở hoặc thu thập bổ sung bài. |

`event_id` nhận diện một lần thu thập, còn `(source, external_id)` nhận diện item ngoài nền tảng. Cào lại cùng bài có thể tạo `event_id` mới nhưng vẫn giữ cùng `external_id`.

Với nguồn tin tức, URL bài đã chuẩn hóa được dùng làm `external_id` khi hợp lệ; RSS `guid` là phương án dự phòng. URL được bỏ query và fragment trước khi làm định danh. Quy tắc này dễ áp dụng thống nhất cho nhiều báo và đủ phù hợp với cửa sổ trend ngắn. Hạn chế là một báo đổi URL có thể làm cùng bài mang định danh mới; rủi ro này cần được đánh giá bằng data thực tế trước khi xây adapter tách ID riêng cho từng báo.

## 5. Thời gian

| Field | Vai trò |
| --- | --- |
| `published_at` | Thời điểm bài được đăng, dùng để xếp bài vào cửa sổ quan sát trend. |
| `collected_at` | Thời điểm scraper thu được record, dùng để audit độ trễ và coverage. |

Tuổi Trẻ cung cấp `pub_date_raw = 8/24/2019 7:50:08 PM` nhưng không ghi timezone. Do nguồn này đã được xác nhận dùng `Asia/Ho_Chi_Minh`, scraper chuyển đổi:

```text
24/08/2019 19:50:08 UTC+7
→ 24/08/2019 12:50:08 UTC
```

`published_at_source = rss_pub_date_with_source_timezone` ghi rõ phép chuyển đổi đã dùng timezone cấu hình của nguồn. Nếu timezone chưa được xác minh, `published_at` phải giữ `null`.

## 6. Nội dung

| Field | Vai trò |
| --- | --- |
| `content.title` | Tiêu đề đã giải mã HTML entity, dùng cho embedding và gom cụm. |
| `content.text` | Mô tả do RSS cung cấp, chưa mặc định là toàn văn bài báo. |
| `content.tags` | Chuyên mục hoặc tag nếu feed cung cấp. |
| `content.language` | Ngôn ngữ của nội dung hoặc feed. |
| `content.thumbnail_url` | Ảnh đại diện nếu quan sát được. |
| `content.duration_seconds` | Chỉ áp dụng cho video hoặc audio; bài báo để `null`. |

`content.title` và `content.text` là đầu vào chính cho bước làm sạch, embedding và gom các item cùng nội dung thành `Topic`.

## 7. Nguồn phát hành

| Field | Vai trò |
| --- | --- |
| `author.external_id` | Định danh channel hoặc nguồn phát hành; ví dụ `tuoitre.vn`. |
| `author.username` | Username nếu nền tảng có khái niệm này. |
| `author.display_name` | Tên hiển thị, không dùng riêng để xác định channel độc lập. |
| `author.followers` | Quy mô người theo dõi tại thời điểm quan sát nếu có. |
| `author.verified` | Trạng thái xác minh nếu có. |

Ở RSS, `author` biểu diễn tòa soạn để phục vụ đếm channel độc lập. Byline của bài được giữ trong `source_specific.rss.observations[].byline` vì cách các báo cung cấp tên tác giả chưa đồng nhất.

## 8. Metrics và đường phát hiện

RSS không cung cấp ổn định lượt xem, lượt thích, bình luận hoặc chia sẻ nên `metrics = null`. Không đổi thành các chỉ số bằng `0`, vì `0` có nghĩa nguồn đã trả về và giá trị thực sự bằng không.

| Field | Giá trị ví dụ | Vai trò |
| --- | --- | --- |
| `discovery.method` | `rss` | Phương thức tìm thấy item. |
| `discovery.scope` | `seed` | Item được tìm qua nguồn đã cấu hình chủ động. |
| `discovery.target` | Feed Thư giãn | Feed đang được đọc khi scraper phát hiện item. |
| `discovery.query` | `null` | Không có truy vấn từ khóa trong thu thập RSS. |

`discovery.target` mô tả đường phát hiện chính trong format chung. Scraper hiện publish theo từng feed hoàn tất và giữ discovery đầu tiên trong run; `source_specific.rss.feed_urls` không phải danh sách đầy đủ mọi feed chứa bài đó.

## 9. Data RSS phục vụ truy vết

`source_specific.rss` giữ data nguồn mà processor chung không phụ thuộc trực tiếp:

| Field | Vai trò |
| --- | --- |
| `feed_urls` | Các feed được ghi nhận trong event; scraper hiện giữ feed của discovery đầu tiên. |
| `observations[].feed_url` | Feed của lần xuất hiện cụ thể. |
| `observations[].feed_title` | Tên feed do báo công bố. |
| `observations[].feed_language` | Ngôn ngữ raw của feed. |
| `observations[].title_raw` | Tiêu đề trước khi chuẩn hóa. |
| `observations[].guid` | GUID do RSS cung cấp nếu có. |
| `observations[].link_raw` | Link trước khi chuẩn hóa. |
| `observations[].description_raw` | Mô tả trước khi làm sạch. |
| `observations[].pub_date_raw` | Thời gian do RSS công bố. |
| `observations[].byline` | Tác giả hoặc nhãn byline do feed cung cấp. |
| `observations[].published_at_source` | Cách xác định `published_at`. |

Schema vẫn cho phép `feed_urls` và `observations` có nhiều phần tử, như record từ experiment gom toàn bộ feed hoặc lịch sử trước đây. Từ 2026-11-10, scraper publish từng feed, dedup bằng canonical URL trong toàn run và không cập nhật event đã gửi khi gặp lại bài ở feed sau. Metadata vì vậy chỉ phản ánh discovery đầu tiên được xử lý, giúp truy vết payload đã publish mà không làm tăng số bài khi tính trend.

## 10. Các field tham gia phân tích trend

| Mục đích | Field sử dụng |
| --- | --- |
| Loại trùng item | `source`, `external_id` |
| Xếp bài vào cửa sổ | `published_at` |
| Gom cụm Topic | `content.title`, `content.text` |
| Đếm số bài mới `n_t` | Item duy nhất theo `(source, external_id)` trong cửa sổ `t` |
| Đếm channel độc lập `a_t` | `author.external_id` |
| Đếm bài của channel `n_(j,t)` | `author.external_id` của từng item trong cửa sổ |
| Xác định phạm vi phát hiện | `discovery.scope`, danh sách seed của observation |
| Audit coverage và độ trễ | `collected_at`, `discovery`, `source_specific` |

Record đơn lẻ chưa đủ kết luận một trend. Hệ thống phải gom record với các item khác theo ngữ nghĩa, tạo `Topic`, quan sát Topic qua các cửa sổ thời gian và tạo `TrendObservation` khi đã có candidate.
