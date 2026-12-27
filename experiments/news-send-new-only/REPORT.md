# News chỉ gửi bài mới hoặc bài đã sửa (26/12/2026)

Plan v0.9.23 mục 2.3. Code: `apps/scraper/news/src/news_scraper/ledger.py`, `service.py`.

**Kết quả: đạt.** Lượt sau chỉ gửi bài mới hoặc bài đã sửa. Phát lại 32 lượt thật thì số bài gửi giảm từ 105.191 xuống 5.961 (bớt 94,3%); bỏ lượt đầu ra thì từ 101.848 xuống 2.618 (bớt 97,4%).

## Cách làm

Scraper giữ một file JSON ghi dấu vân tay của tiêu đề và nội dung từng bài, khóa là `external_id` (URL chuẩn của bài). Bài có dấu vân tay trùng thì bỏ qua. Bài chỉ được ghi sau khi Kafka xác nhận cả feed. Bài cũ hơn cửa sổ tuổi bị xóa khỏi file. File mất hoặc hỏng thì ghi log rồi gửi lại cả cửa sổ một lần.

Không dùng lại `TargetLedger` của Facebook: nó nhớ lần cào cuối của từng kênh, không nhớ từng bài.

## Đo 1: phát lại dữ liệu thật

Đọc `raw-news` trên Kafka local (chỉ đọc, từ 25/12 03:39 đến 26/12 01:00 UTC), cho chạy qua đúng `ArticleLedger`, mỗi lượt mở lại file như container vừa khởi động lại. Số từng lượt ở [replay.csv](replay.csv), script là [replay_ledger.py](replay_ledger.py).

| | Đã gửi | Sẽ gửi | Bài mới | Bài sửa |
|---|---:|---:|---:|---:|
| Lượt đầu | 3.343 | 3.343 | 3.343 | 0 |
| 31 lượt sau | 101.848 | 2.618 | 2.556 | 62 |
| Tổng | 105.191 | 5.961 | 5.899 | 62 |

- Mỗi lượt sau gửi 23 đến 159 bài, trung bình 84.
- Không bài nào bị xóa khỏi sổ rồi gửi lại. Sổ lớn nhất 4.747 bài, 842 KB. Dữ liệu mới dài 21 giờ, chưa đủ 48 giờ để thấy sổ ngừng tăng; phần xóa bài cũ có unit test.
- Nhãn (tags) đổi 4.284 lần dù tiêu đề và nội dung giữ nguyên, vì feed nào xong trước thì nhãn lấy theo feed đó. Vì vậy nhãn không tính là sửa bài.

## Đo 2: chạy thật trong container tạm

Kafka riêng trên mạng Docker riêng, 10 báo, cửa sổ 48 giờ, mỗi lượt một container mới dùng chung volume. Đã xóa hết sau khi đo.

| Lượt | Giờ UTC | Gửi | Bỏ qua | Chi tiết | Trạng thái |
|---|---|---:|---:|---|---|
| 1 | 01:21 | 3.295 | 0 | sổ trống | DEGRADED |
| 2 | 01:23 | 8 | 3.287 | 7 mới, 1 sửa | DEGRADED |
| 3 (bỏ VOV) | 01:25 | 5 | 3.291 | 4 mới, 1 sửa | HEALTHY |

- Đọc lại Kafka tạm: không bài nào bị gửi lại khi chưa đổi.
- DEGRADED ở lượt 1 và 2 do feed duy nhất của VOV trong `seeds.json` trả lỗi HTTP, không liên quan tới sổ.
- Ở lượt 2 và 3, "bài sửa" là cùng một bài Tuổi Trẻ: báo trả luân phiên hai bản khác nhau một dấu phẩy. Bài kiểu này được gửi lại mỗi lần bản đổi. Trong đo 1 chỉ 1 trên 5.899 bài quay về bản cũ, nên không xử lý riêng.

## Phía sau có cần bài lặp không

Không bước nào cần bài lặp để chạy đúng. Đọc code, chưa chạy pipeline thật với dữ liệu đã bớt lặp.

| Chỗ | Ảnh hưởng |
|---|---|
| Processor lưu bài (`STORE_OBSERVATIONS`, `BUILD_DOCUMENTS`) | Lấy bản mới nhất của từng bài. News không có lượt tương tác nên bản lặp không thêm gì. |
| Chọn bài để gom cụm | Theo `published_at`, không theo lần thấy cuối. Không đổi. |
| `last_seen_at` của bài | Dừng ở lần gửi cuối. REPROCESS chọn theo khoảng `last_seen_at` sẽ thấy bài News ở lúc mới gửi, không còn ở mọi lượt sau đó. |
| Sức khỏe nguồn | Tính theo feed đọc được, lượt gửi 0 bài vẫn HEALTHY. |
| Bản tin tổng kết (`notify/format.go`) | Ghi `[WARN]` khi một nguồn gửi 0 bài trong 24 giờ. Giờ cảnh báo này đúng nghĩa hơn. |
| Số bài trên Overview và trang lượt chạy | News tụt mạnh vì trước đây đếm cả bài lặp. Tuần đầu, mức so với 24 giờ trước sẽ âm lớn. |
| Số bài hôm nay trên web công khai | News tụt: trước đây bài cũ được cào lại hôm nay vẫn tính là hôm nay. |
| Kafka hết hạn (14 ngày) hoặc bị xóa | Trước đây lượt sau tự gửi bù. Giờ phải xóa file sổ rồi khởi động lại container. |

## Quyền ghi `/app/tmp`

- `deploy/compose.yaml` không cần sửa: volume `news-tmp` đã có sẵn. Image cũ không tạo `/app/tmp` nên volume thuộc root và scraper không ghi được. Dockerfile đã sửa; volume cũ còn trống được Docker tự chuyển quyền khi gắn vào image mới (đã thử).
- Stack local gắn thẳng thư mục `apps/scraper/news/tmp`, đang thuộc root. Cần tạo lại thư mục này bằng user thường trước khi deploy, nếu không sổ mất sau mỗi lần khởi động lại (trong lúc chạy vẫn nhớ).
- Chưa kiểm tra quyền ghi của volume trên K3s prod.

## Test

Trong Docker: News 62 test đạt (61 test unit, 1 test Kafka chạy riêng với broker tạm), shared 140 test đạt, 3 bỏ qua.
