# RSS trong hệ thống thu thập tin tức

## 1. Khái niệm

RSS là một tài liệu XML do website xuất bản để chương trình có thể đọc danh sách nội dung mới. Thay vì phân tích giao diện trang chủ, hệ thống tải một RSS feed và đọc các bài trong phần `channel`.

Ví dụ rút gọn:

```xml
<rss version="2.0">
  <channel>
    <title>Tuổi Trẻ - Thế giới</title>
    <link>https://tuoitre.vn/the-gioi.htm</link>

    <item>
      <title>Tiêu đề bài báo</title>
      <link>https://tuoitre.vn/bai-viet-123.htm</link>
      <description>Tóm tắt nội dung bài báo</description>
      <pubDate>Sun, 18 Oct 2026 10:30:00 +0700</pubDate>
      <guid>article-123</guid>
    </item>
  </channel>
</rss>
```

- `channel` biểu diễn một nguồn hoặc chuyên mục.
- `item` biểu diễn một bài báo.
- `title` là tiêu đề bài.
- `link` là địa chỉ bài báo.
- `description` thường chứa mô tả, tóm tắt hoặc HTML có ảnh.
- `pubDate` là thời gian đăng do feed công bố.
- `guid` là định danh bài nếu nguồn cung cấp.
- `enclosure` có thể chứa ảnh, âm thanh hoặc video.

Một báo có thể cung cấp nhiều feed như trang chủ, thế giới, kinh doanh hoặc công nghệ. Mỗi feed chỉ đại diện cho phạm vi nội dung mà địa chỉ đó công bố.

## 2. Cách RSS hoạt động

RSS hoạt động theo cơ chế hệ thống chủ động đọc định kỳ:

```text
Website xuất bản bài
        ↓
Website cập nhật RSS feed
        ↓
Scraper tải feed
        ↓
Đọc và chuẩn hóa các item
        ↓
Đối chiếu với item đã biết
        ↓
Chỉ ghi nhận bài mới và đường phát hiện mới
```

Ví dụ:

```text
10:00 → feed có A, B, C
10:05 → feed có D, A, B, C
10:10 → feed có E, D, A, B
```

`D` và `E` là bài mới. Việc `C` không còn trong feed chưa chứng minh bài đã bị xóa; nguồn có thể chỉ giữ một số item gần nhất.

## 3. Khoảng thời gian bài viết trong feed

RSS không quy định feed phải chứa bài của hôm nay, 24 giờ gần nhất hoặc một khoảng thời gian cố định. Nguồn phát hành tự quyết định:

- số item tối đa trong feed;
- phạm vi trang chủ hoặc chuyên mục;
- bài nào được đưa vào feed;
- thời điểm loại item cũ;
- có cập nhật lại item sau khi sửa bài hay không.

Do đó, khoảng thời gian thực tế phụ thuộc đồng thời vào số item nguồn giữ lại và tốc độ đăng bài. Feed trang chủ có nhiều bài mới có thể chỉ bao phủ vài giờ, trong khi feed chuyên mục ít bài có thể bao phủ nhiều ngày.

RSS là cửa sổ trượt, không phải kho lưu trữ lịch sử. Nếu hệ thống ngừng thu thập đủ lâu, bài đã rời feed có thể bị bỏ lỡ. Muốn có lịch sử liên tục, scraper phải đọc định kỳ và tự lưu item đã thấy.

Snapshot quan sát ngày 19/10/2026:

| Feed | Số item | Khoảng thời gian thể hiện trong feed |
| --- | ---: | --- |
| VnExpress - Tin mới nhất | 53 | Khoảng 10:00–14:03 ngày 18/10/2026, theo `pubDate` có múi giờ |
| Tuổi Trẻ - Trang chủ | 50 | Khoảng 20:08 ngày 18/10 đến 08:09 ngày 19/10/2026, nhưng `pubDate` không ghi múi giờ |
| Tuổi Trẻ - Thế giới | 50 | Khoảng 15:46 ngày 17/10 đến 08:16 ngày 19/10/2026, nhưng `pubDate` không ghi múi giờ |
| Thanh Niên - Trang chủ | 60 | Khoảng 06:24–10:11 ngày 19/10/2026, theo `pubDate` có múi giờ |

Các con số trên chỉ là một lần quan sát, không phải cam kết cố định của các báo. Đáng chú ý, feed VnExpress tại thời điểm kiểm tra vẫn chứa dữ liệu ngày 18/10; hệ thống không được giả định feed luôn cập nhật đến thời điểm hiện tại.

## 4. Tần suất cập nhật

RSS không quy định một số lần cập nhật cố định trong ngày. Feed có thể được cập nhật mỗi khi báo đăng bài, theo batch, hoặc chậm hơn trang web. Số lần thay đổi trong ngày phụ thuộc hoạt động xuất bản của từng báo.

RSS 2.0 có một số metadata hỗ trợ client:

- `ttl`: số phút feed có thể được cache trước khi đọc lại;
- `lastBuildDate`: thời điểm nội dung feed được dựng lần cuối;
- `pubDate`: thời điểm phát hành của channel hoặc từng item;
- `skipHours` và `skipDays`: gợi ý những khoảng thời gian client không cần đọc.

Các trường này đều có thể thiếu. `ttl=15` nghĩa là client có thể cache feed 15 phút trước khi tải lại; nó không có nghĩa feed chắc chắn thay đổi sau mỗi 15 phút hoặc được cập nhật đúng 96 lần mỗi ngày.

Snapshot metadata ngày 19/10/2026:

| Feed | `ttl` | `lastBuildDate` |
| --- | ---: | --- |
| VnExpress - Tin mới nhất | `null` | `null` |
| Tuổi Trẻ - Trang chủ | 50 phút | `Mon, 19 Oct 2026 08:14:05 GMT+7` |
| Tuổi Trẻ - Thế giới | 50 phút | `Mon, 19 Oct 2026 09:30:03 GMT+7` |
| Thanh Niên - Trang chủ | 15 phút | `2026-10-19 10:13:49` |

Scraper phải tách ba khái niệm:

- lịch polling là thời điểm hệ thống chủ động tải feed;
- thời điểm feed thay đổi là do báo quyết định;
- `published_at` là thời điểm bài được đăng.

Poll nhiều lần không làm một bài trở thành nhiều item. Khi nguồn không khai báo `ttl`, tần suất polling cần được cấu hình và đo thực tế. Có thể dùng `ETag`, `If-None-Match`, `Last-Modified` và `If-Modified-Since` nếu server hỗ trợ để tránh tải lại feed không đổi.

## 5. RSS và cào trang HTML

| RSS | Trang HTML |
| --- | --- |
| Dành cho chương trình đọc | Dành cho người đọc |
| Cấu trúc tương đối ổn định | Cấu trúc phụ thuộc giao diện |
| Một request có nhiều bài | Thường phải mở nhiều trang |
| Thường có metadata và tóm tắt | Có thể chứa toàn văn và metadata chi tiết hơn |
| Ít bị ảnh hưởng khi giao diện đổi | Parser dễ hỏng khi giao diện đổi |

RSS nên được dùng để phát hiện bài mới. Chỉ mở trang bài khi cần bổ sung toàn văn, thời gian chính xác, tác giả hoặc ảnh mà feed không cung cấp đầy đủ.

## 6. Data RSS cung cấp cho phân tích trend

RSS phù hợp để thu thập:

- bài mới và thời điểm đăng;
- tiêu đề, tóm tắt và địa chỉ bài;
- tòa soạn phát hành;
- chuyên mục hoặc tag nếu feed cung cấp;
- số tòa soạn độc lập cùng đề cập một topic.

Ví dụ trong một cửa sổ quan sát:

```text
VnExpress → 2 bài liên quan
Tuổi Trẻ   → 1 bài liên quan
Thanh Niên → 3 bài liên quan
```

Sau khi loại trùng, hệ thống có `n_t = 6` bài mới và `a_t = 3` nguồn độc lập. Đây là data phục vụ đo quy mô bài viết và độ lan rộng.

RSS thường không cung cấp lượt xem, lượt thích, lượt chia sẻ hoặc bình luận. Vì vậy event RSS dùng `metrics = null`; không tạo chỉ số bằng `0`.

## 7. Loại trùng và nhiều đường phát hiện

Một bài có thể xuất hiện trong cả feed trang chủ và feed chuyên mục:

```text
home.rss      → bài A
the-gioi.rss  → bài A
```

Sau chuẩn hóa, bài A vẫn là một item nhưng có thể có nhiều đường phát hiện. Việc chống trùng ưu tiên `guid` đủ tin cậy hoặc URL bài đã chuẩn hóa, không dựa riêng vào tiêu đề.

## 8. Khác biệt giữa các nguồn

RSS chuẩn hóa khung XML nhưng nhiều field là tùy chọn. Nguồn có thể:

- thiếu `guid`;
- thiếu múi giờ trong `pubDate`;
- đặt ảnh trong `enclosure`, `media:content` hoặc HTML của `description`;
- đặt tác giả trong `author` hoặc `dc:creator`;
- trả nội dung dưới dạng text, HTML hoặc CDATA;
- sử dụng Atom thay cho RSS;
- chỉ giữ một số lượng bài gần nhất.

Vì vậy hệ thống nên dùng một parser chung, cấu hình cho từng feed và adapter nhỏ khi nguồn có khác biệt thật sự. Mỗi nguồn mới phải được chạy mẫu và kiểm tra định danh, thời gian, nội dung, ảnh và tác giả trước khi đưa vào lịch thu thập chính thức.

## 9. Nguồn tham khảo

- RSS 2.0 Specification: https://www.rssboard.org/rss-specification
- VnExpress RSS: https://vnexpress.net/rss
- Tuổi Trẻ RSS: https://tuoitre.vn/rss.htm
- Thanh Niên RSS: https://thanhnien.vn/rss.html
- HTTP conditional requests: https://www.rfc-editor.org/rfc/rfc9110.html
