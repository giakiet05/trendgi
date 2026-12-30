# Tổng quan scraper

> **Scraper lấy bài công khai từ 5 nguồn, đưa về cùng một khuôn dữ liệu rồi thả vào Kafka cho pipeline đọc.**

**Tóm tắt.** Server (Go) quyết định cào cái gì, lúc nào. Năm scraper (Python) chỉ làm theo lệnh: mở nguồn, đọc bài, gửi vào Kafka. Scraper không biết topic hay trend là gì.

![Tổng quan](images/00-overview.png)

## Ba khái niệm phải phân biệt

| | Là gì | Ví dụ |
|---|---|---|
| **Kênh** (seed) | Một nơi đăng bài, do admin chọn sẵn | Page VTV Giải trí |
| **Từ khóa** | Một câu để tìm trên nguồn, do admin thêm hoặc LLM đề xuất | `giá vàng` |
| **Mục** (target) | Gọi chung một kênh hoặc một từ khóa trong danh sách phải cào | |

**Lô** là tối đa 25 mục giao cho scraper cùng lúc. **Lượt cào** (run) là một lần scraper chạy, thường là một lô.

## Năm nguồn khác nhau ra sao

| Nguồn | Lấy bằng cách nào | Đăng nhập | Từ khóa | Khó nhất ở đâu |
|---|---|---|---|---|
| [Facebook](03-facebook.md) | Trình duyệt | Không | Qua DuckDuckGo | Mỗi lần chỉ thấy khoảng 6 tới 9 bài |
| [Threads](04-threads.md) | Trình duyệt | Có | Có | Phụ thuộc một tài khoản |
| [TikTok](05-tiktok.md) | Trình duyệt | Không | Có | Captcha |
| [YouTube](06-youtube.md) | API chính thức | Khóa API | Có | 100 lượt tìm mỗi ngày |
| [Báo](07-news.md) | RSS | Không | Không | Không có số tương tác |

## Số tương tác lấy được

Đếm trên bài thật trong Kafka của máy local, từ chiều 26/12 tới sáng 27/12/2026. Ô là phần trăm bài có số đó.

| Nguồn | Số bài đếm | Xem | Thích | Bình luận | Chia sẻ |
|---|---:|---:|---:|---:|---:|
| Facebook | 1.836 | 22% | 100% | 100% | 100% |
| Threads | 12.055 | 0% | 71% | 90% | 0% |
| TikTok | 5.204 | 100% | 100% | 100% | 100% |
| YouTube | 10.829 | 100% | 97% | 98% | 0% |
| Báo | 1.369 | 0% | 0% | 0% | 0% |

- Threads còn có số đăng lại, ở 41% số bài.
- Nguồn không cho số nào thì ghi `null`, nghĩa là không biết. Không ghi 0.
- Đừng so số bài giữa các nguồn trong bảng này, vì khoảng đếm của mỗi nguồn dài ngắn khác nhau.

## Từng phần

| # | Phần | Nói về |
|---|---|---|
| 1 | [Hàng đợi](01-queue.md) | Cào cái gì trước, bao lâu quay lại |
| 2 | [Một lượt cào](02-run.md) | Từ lúc server giao việc tới lúc bài vào Kafka |
| 3 | [Facebook](03-facebook.md) | Không đăng nhập |
| 4 | [Threads](04-threads.md) | Kênh, từ khóa và bảng tin |
| 5 | [TikTok](05-tiktok.md) | Đọc JSON của trang, giải captcha |
| 6 | [YouTube](06-youtube.md) | API và hạn mức tìm kiếm |
| 7 | [Báo](07-news.md) | RSS, chỉ gửi bài mới |
| 8 | [Từ khóa](08-keywords.md) | Từ khóa sinh ra, sống và chết thế nào |
| 9 | [Khi có lỗi](09-failures.md) | Hỏng gì thì sao |

## Bảy con số cần nhớ

| Số | Là gì |
|---|---|
| **25 mục** | Một lô |
| **7 ngày** | Kênh không lấy bài cũ hơn, bằng cửa sổ của pipeline |
| **6 giờ tới 3 ngày** | Khoảng cách giữa hai lần cào một kênh. Facebook từ 2 giờ |
| **6 giờ** | Khoảng cách giữa hai lần tìm một từ khóa, trừ YouTube |
| **90 lượt** | Trần tìm kiếm YouTube mỗi ngày |
| **15 phút** | Lâu nhất phải chờ sau một lỗi thông thường |
| **24 giờ** | Tuổi thọ của từ khóa do LLM đề xuất |

## Ý tưởng chính

- **Server nghĩ, scraper làm.** Luật cào nằm một chỗ. Đổi luật không phải sửa năm scraper.
- **Kênh đăng nhiều thì cào dày, kênh im thì cào thưa.** Số lần mở trang có hạn, nên dồn cho chỗ có bài mới.
- **Mỗi nguồn hỏng riêng.** Facebook bị chặn thì TikTok vẫn chạy.
- **Cào lại bài cũ là cố ý.** Mỗi lần thấy lại là một lần cập nhật lượt thích, bình luận.

## Hội đồng có thể hỏi

**Cào như vậy có được phép không?** Phải trả lời thẳng, mỗi nguồn một khác:

- **YouTube** dùng API chính thức, trong hạn mức được cấp.
- **Báo** dùng RSS, là kênh tòa soạn mở ra cho máy đọc.
- **Facebook, Threads, TikTok** thì không có giấy phép. Điều khoản của Meta và TikTok không cho thu thập tự động khi chưa được đồng ý. Đề tài chỉ lấy bài công khai, cho mục đích học tập. Muốn chạy thương mại thì phải xin API nghiên cứu hoặc mua dữ liệu.

**Sao không dùng API chính thức hết?** Đề tài cần đọc bài công khai của kênh bất kỳ và tìm theo từ khóa. Trong bốn mạng xã hội này, chỉ YouTube cho làm cả hai mà không phải qua xét duyệt riêng.

**Dữ liệu có đại diện cho người Việt không?** Không. Nó đại diện cho các kênh đã chọn, cộng với từ khóa và bảng tin của một tài khoản Threads. Trend tìm được là trend **trong tập nguồn này**.

**Có thu dữ liệu cá nhân không?** Có một phần. Facebook lưu tên của Page, còn người dùng thường thì chỉ lưu mã băm. Threads và TikTok lưu tên tài khoản công khai của người đăng.

---

**Tiếp theo:** [1. Hàng đợi](01-queue.md)
