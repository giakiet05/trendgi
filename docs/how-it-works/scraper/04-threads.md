# 4. Threads

> **Scraper Threads dùng một tài khoản đã đăng nhập để đọc kênh, từ khóa và bảng tin For You, trong đó bảng tin mang về phần lớn số bài.**

**Tóm tắt.** Threads là nguồn duy nhất phải đăng nhập để cào. Mỗi lô đọc các kênh và từ khóa được giao trước, rồi đọc bảng tin một lần.

## 1. Input, output

| | |
|---|---|
| **Input** | Kênh, từ khóa. Bảng tin thì scraper tự thêm |
| **Output** | Bài kèm thích, bình luận, đăng lại |
| **Ghi vào** | `raw-threads` |
| **LLM** | Không |

Bài từ bảng tin có `discovery.target` là `feed:for_you`, nên luôn biết bài nào tới từ đâu.

## 2. Ví dụ thật

12.055 bài trên máy local, chiều 26/12 tới sáng 27/12/2026:

| Tới từ | Số bài | Tỷ lệ |
|---|---:|---:|
| Bảng tin For You | 11.267 | 93% |
| Kênh | 539 | 4% |
| Từ khóa | 249 | 2% |

## 3. Cách chạy

![Threads](images/04-threads.png)

- **Ô 2.** Phiên hỏng thì tự đăng nhập lại một lần. Bị đòi xác minh thì dừng, chờ chủ tài khoản. Thử tiếp chỉ làm tài khoản dễ bị khóa.
- **Ô 3.** Đọc thẻ bài trên trang, không đọc JSON như Facebook và TikTok. Nên nguồn này dễ hỏng hơn khi Threads đổi giao diện.
- **Ô 5.** Nhận ra tiếng Việt bằng các chữ có dấu đặc trưng. Bài cũ trong bảng tin chỉ bị bỏ, không làm dừng, vì bảng tin không xếp theo thời gian.

**Khi nào dừng một từ khóa:** gặp 30 bài liền không chứa chữ nào của từ khóa. Kết quả tìm kiếm càng xuống càng lạc.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh ở đâu |
|---|---|---|
| 300 bài, 10 phút | Tối đa một lần đọc bảng tin | Biến môi trường |
| 48 giờ | Tuổi tối đa của bài bảng tin | Biến môi trường |
| 12 giây | Không ra bài mới thì bỏ kênh hoặc từ khóa đó | Biến môi trường |
| 30 giây | Như trên, cho bảng tin | Biến môi trường |
| 5 bài cũ liền nhau | Dừng kênh | Trong code |

## 5. Vì sao làm vậy

- **Bảng tin tốn thời gian nhưng đáng.** Nó chiếm 84% thời gian và mang về 89% số bài ([báo cáo](../../../experiments/threads-crawl-time/REPORT.md)).
- **Đọc bảng tin thưa hơn không lợi.** Giãn 30 phút thì chỉ còn 52% số bài. Mỗi lần mở là một bảng tin gần như mới.
- **Bảng tin tìm được chuyện chưa ai đoán trước.** Kênh và từ khóa chỉ tìm được thứ mình đã biết để tìm.

## 6. Giới hạn

- **Bảng tin là của một tài khoản.** Thuật toán Threads chọn bài theo tài khoản đó, nên 93% dữ liệu Threads mang thiên lệch này. Đây là điểm yếu lớn nhất của nguồn này.
- **Một tài khoản hỏng là mất cả nguồn.** Không có tài khoản dự phòng.
- **Thiếu số.** Không có lượt xem và chia sẻ. 29% số bài không hiện lượt thích.
- **Bài tiếng Việt viết không dấu** trong bảng tin bị bỏ.

## 7. Hội đồng có thể hỏi

**Trend từ Threads có phải chỉ là sở thích của thuật toán không?** Một phần. Vì vậy trend không dựa vào riêng Threads: muốn mở trend phải có bài từ ít nhất 3 nguồn và 10 kênh ([bước 12](../pipeline/12-detect-trends.md)).

**Sao đề cương không có Threads?** Đề cương chốt 3 nguồn. Threads được thêm sau. Bài ở đó chủ yếu là chữ, hợp với cách gom cụm theo nghĩa, và bảng tin đưa về bài mới ngoài danh sách kênh.

## Code

- [collector.py](../../../apps/scraper/threads/src/threads_scraper/collector.py): đọc kênh, từ khóa, bảng tin
- [browser.py](../../../apps/scraper/threads/src/threads_scraper/browser.py): phiên đăng nhập
- [service.py](../../../apps/scraper/threads/src/threads_scraper/service.py): thứ tự trong lô

---

**Tiếp theo:** [5. TikTok](05-tiktok.md)
