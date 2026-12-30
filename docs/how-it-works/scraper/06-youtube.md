# 6. YouTube

> **Scraper YouTube dùng API chính thức, nên việc khó không phải là bị chặn mà là chia 100 lượt tìm kiếm mỗi ngày cho đúng chỗ.**

**Tóm tắt.** Không có trình duyệt. Đọc video mới của kênh thì gần như thoải mái, còn tìm theo từ khóa thì Google chỉ cho 100 lượt mỗi ngày. Hàng đợi đếm lượt và chọn từ khóa nào đáng tìm trước.

## 1. Input, output

| | |
|---|---|
| **Input** | Kênh, từ khóa |
| **Output** | Video kèm lượt xem, thích, bình luận |
| **Ghi vào** | `raw-youtube` |
| **LLM** | Không |

JSON mẫu của một video YouTube thật nằm ở [bước 2 của pipeline](../pipeline/02-store-observations.md#json-mẫu).

## 2. Ví dụ thật

Video "Mới cháy lớn ở TP.HCM" của Tiền Phong TV, đăng 18:28 ngày 26/12/2026:

| Lần cào | Lượt xem | Thích |
|---|---:|---:|
| 26/12, 18:45 | 2.052 | 114 |
| 27/12, 01:01 | 86.866 | 446 |
| 27/12, 07:17 | 101.754 | 489 |

Ba lần cách nhau khoảng 6 giờ, đúng nhịp của kênh đăng dày.

## 3. Cách chạy

![YouTube](images/06-youtube.png)

- **Ô 2.** Mỗi kênh có sẵn một danh sách phát chứa mọi video đã đăng, mới nhất trước. Đọc danh sách này rẻ hơn tìm kiếm rất nhiều.
- **Ô 3.** Dừng ở 90 để chừa một khoảng dưới hạn mức 100. Lượt chạy tay được đếm nhưng không bị chặn.
- **Ô 4.** Mỗi từ khóa đúng một trang, không thử lại khi bị từ chối. Vì vậy một từ khóa đúng bằng một lượt, đếm không sai.
- **Ô 5.** Danh sách chỉ có mã video, nên phải hỏi thêm chi tiết. Hỏi 50 video một lần cho đỡ lượt.

**Bao lâu tìm lại một từ khóa.** Chọn khoảng cách thưa nhất mà dự kiến không quá 15 video mới:

| Từ khóa ra (minh họa) | Tìm lại sau |
|---|---|
| 4 video mỗi ngày | 3 ngày |
| 7 video mỗi ngày | 2 ngày |
| 12 video mỗi ngày | 1 ngày |
| 25 video mỗi ngày | 12 giờ |
| 50 video mỗi ngày | 6 giờ |

Từ khóa mới hoặc đang nóng thì chậm nhất là 1 ngày. **Nóng** nghĩa là mới bật chưa tới 3 ngày, hoặc vừa mang được bài vào topic của nó trong 2 ngày qua.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh ở đâu |
|---|---|---|
| 100 lượt | Hạn mức tìm kiếm mỗi ngày | Google đặt |
| 90 lượt | Trần của hàng đợi | Trang scraper |
| 15 video | Dự kiến mỗi lần tìm | Trang scraper |
| 50 video | Một trang kết quả | Google đặt |
| 4 kênh | Cào cùng lúc | Biến môi trường |

Ngày hạn mức bắt đầu lúc nửa đêm giờ Los Angeles, tức 15:00 giờ Việt Nam vào mùa đông.

## 5. Vì sao làm vậy

Mô phỏng 7 ngày với 56 từ khóa ([báo cáo](../../../experiments/queue-budget/REPORT.md)):

| | Trước | Sau |
|---|---:|---:|
| Lượt tìm, ngày nhiều nhất | 100, chạm trần | 57 |
| Bị từ chối mỗi ngày | 23,9 lần | 0 |
| Bài từ khóa thu được | 95,1% | 97,8% |

- **Tìm ít hơn mà được nhiều bài hơn,** vì không phí lượt cho từ khóa ít bài.
- **Hết lượt tìm thì kênh vẫn chạy.** Trước đây hết lượt làm cả nguồn phải nghỉ.
- **Không xoay nhiều khóa API** để có thêm lượt. Chính sách YouTube cấm.

## 6. Giới hạn

- **Nhiều từ khóa hơn thì hụt.** Mô phỏng với 168 từ khóa chỉ thu được 81,1% số bài.
- **Mức 15 được chọn trên chính dữ liệu mô phỏng,** nên 97,8% là con số lạc quan.
- **Máy khác dùng chung khóa** thì server này không đếm được lượt của máy đó.
- **Chỉ đọc tiêu đề và mô tả.** Mô tả hay chứa quảng cáo và link, [bước 4 của pipeline](../pipeline/04-build-documents.md) phải làm sạch.

## 7. Hội đồng có thể hỏi

**Sao không xin thêm hạn mức?** Được, Google có đơn xin tăng. Ở số từ khóa hiện tại thì 90 lượt là đủ.

## Code

- [collector.py](../../../apps/scraper/youtube/src/youtube_scraper/collector.py): đọc kênh, tìm từ khóa
- [api_client.py](../../../apps/scraper/youtube/src/youtube_scraper/api_client.py): gọi API, đổi lỗi thành mã
- [queue_policy.go](../../../apps/server/internal/scraper/service/queue_policy.go): ngân sách tìm kiếm

---

**Tiếp theo:** [7. Báo](07-news.md)
