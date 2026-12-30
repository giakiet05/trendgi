# 3. Facebook

> **Scraper Facebook đọc Page và Group công khai mà không đăng nhập, đổi lại mỗi lần chỉ thấy vài bài mới nhất.**

**Tóm tắt.** Scraper mở Page bằng Chrome như một khách vãng lai, cuộn tới khi Facebook đòi đăng nhập, rồi đọc dữ liệu bài mà trang đã tải. Không có tài khoản nên không có gì để khóa.

## 1. Input, output

| | |
|---|---|
| **Input** | Page, Group công khai, từ khóa |
| **Output** | Bài kèm thích, bình luận, chia sẻ. Video có thêm lượt xem |
| **Ghi vào** | `raw-facebook` |
| **LLM** | Không |

JSON mẫu của một bài Facebook thật nằm ở [phần 2](02-run.md#json-mẫu).

## 2. Ví dụ thật

344 lần mở Page và Group trên máy local, chiều 26/12 tới sáng 27/12/2026. Mỗi lần gửi đi bao nhiêu bài:

| Số bài | Số lần |
|---:|---:|
| 9 | 181 |
| 6 | 81 |
| 1 | 24 |
| Số khác | 58 |

Hai mức 6 và 9 chiếm ba phần tư: Facebook tải bài theo từng nhóm ba, rồi hiện tường đăng nhập.

Một bài của Báo Dân trí, đăng 23:00 ngày 26/12, được thấy bốn lần:

| Giờ | Thích |
|---|---:|
| 23:03 | 7 |
| 02:12 | 64 |
| 05:18 | 74 |
| 09:25 | 163 |

## 3. Cách chạy

![Facebook](images/03-facebook.png)

- **Ô 2.** Dùng Chrome thật có giao diện, chạy trên màn hình ảo.
- **Ô 3.** Facebook không cho khách tìm kiếm, nên đi vòng qua DuckDuckGo để lấy link rồi mở từng bài.
- **Ô 5.** Đọc JSON mà trang tải về, không đọc chữ trên giao diện. Giao diện đổi màu, đổi chỗ thì vẫn chạy.
- **Ô 6.** Gặp tường đăng nhập là **kết thúc bình thường**, không phải lỗi.
- **Ô 7.** Một Page bị từ chối thì chỉ Page đó lỗi. 3 lần liền bị đẩy sang trang đăng nhập, hoặc 2 lần liền không tải được trang, mới coi là bị chặn.

**Mở lại bài đang lên.** Bài trôi khỏi 9 bài đầu thì số thích đứng yên. Scraper chọn bài 24 tới 48 giờ tuổi, có từ 20 tương tác, đang tăng nhanh nhất, rồi mở thẳng link để cập nhật. Không áp dụng cho video, vì trang video thiếu số chia sẻ.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh ở đâu |
|---|---|---|
| 60%, từ 2 tới 48 giờ | Quay lại sau 60% thời gian các bài đang thấy bị thay hết | Trang scraper |
| 2 tới 5 giây | Nghỉ giữa hai Page | Trang scraper |
| 8 tới 15 giây | Nghỉ quanh từ khóa | Biến môi trường |
| 45 tới 90 giây | Nghỉ dài sau mỗi 20 mục | Biến môi trường |
| 5 bài, 50 bài | Mở lại tối đa mỗi lượt, mỗi ngày | Biến môi trường |
| 15 phút | Nguồn nghỉ khi bị chặn | Trang scraper |

## 5. Vì sao làm vậy

- **Đã thử đăng nhập và bỏ.** Đăng nhập thấy nhiều bài hơn, nhưng ngày 25/12/2026 tài khoản bị đòi quay video khuôn mặt, cả nguồn dừng gần 15 tiếng.
- **Không đăng nhập vẫn đủ số liệu.** 516 trên 517 bài có đủ thích, bình luận, chia sẻ ([báo cáo](../../../experiments/facebook-logged-out/REPORT.md)).
- **Nhịp theo số bài nhìn thấy** kéo tỷ lệ bài bị sót từ 42% xuống 23% trong mô phỏng, khi còn trần 600 mục mỗi ngày.

## 6. Giới hạn

- **Vẫn sót bài.** Page đăng dồn nhiều bài trong vài giờ thì bài cũ trôi mất trước lần cào sau. Mô phỏng ước khoảng 23%.
- **Từ khóa ra rất ít.** Trong 100 mục đo ngày 26/12, 12 trên 20 từ khóa không có bài nào.
- **Chưa biết ngưỡng an toàn.** Đo được 209 mục mỗi giờ không bị chặn, nhưng chỉ trong nửa giờ. Trần 600 mục mỗi ngày đã bỏ từ v0.9.27, và mức cao hơn 600 chưa có số đo dài ngày.
- **Không phân biệt được** Page cần đăng nhập với Page không tồn tại. Facebook trả về cùng một trang.

## 7. Hội đồng có thể hỏi

**Sót 23% thì trend có sai không?** Pipeline tính trend trên năm nguồn, và chuyện lớn thì nhiều Page cùng đăng. Sót vài bài của một Page ít làm mất một chuyện lớn. Nhưng chưa có phép đo riêng cho việc này.

**Sao không dùng API của Facebook?** API chỉ cho đọc Page của mình, hoặc phải qua xét duyệt mới đọc được Page công khai của người khác.

**Người dùng đăng trong Group có bị lưu tên không?** Không lưu tên, chỉ lưu mã băm. Page thì giữ tên. Mã băm là che tên, chưa phải ẩn danh hoàn toàn: người có nội dung bài và đường link vẫn lần ra được.

## Code

- [collector.py](../../../apps/scraper/facebook/src/facebook_scraper/collector.py): cuộn và đọc bài
- [search.py](../../../apps/scraper/facebook/src/facebook_scraper/search.py): tìm qua DuckDuckGo
- [refresh.py](../../../apps/scraper/facebook/src/facebook_scraper/refresh.py): mở lại bài đang lên
- [service.py](../../../apps/scraper/facebook/src/facebook_scraper/service.py): thứ tự, nhận biết bị chặn
- Quyết định gốc: [ADR-0025](../../adr/0025-facebook-logged-out-scraper.md), [ADR-0040](../../adr/0040-facebook-public-group-seeds.md)

---

**Tiếp theo:** [4. Threads](04-threads.md)
