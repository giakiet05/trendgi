# Theo dõi và kết thúc trend

> Thiết kế ngày 23/12/2026, bổ sung tới 27/12/2026. **Đang chạy trên `dev`.** Bước mới `UPDATE_TRENDS`, tách ra từ `EVALUATE_TRENDS`, chạy sau [mở trend](detect-trends.md).

**Tóm tắt.** Trend nguội xuống **dưới 20 bài trong 24 giờ ở 8 run liền** (2 ngày) thì kết thúc. Trend mới mở mang nhãn **mới nổi** trong 4 run đầu (1 ngày), sau đó là đang tăng hoặc đang giảm. Đang mất bài thì ghi đang giảm ngay, không đợi hết 4 run. Đường số bài thuộc về topic nên không đứt khi trend kết thúc.

## 1. Trước đại tu

![Vòng đời trend trước đại tu](images/trend-lifecycle-current.png)

## 2. Điểm nghẽn

- **Khó giải thích.** Trạng thái phụ thuộc trạng thái trước, đỉnh, đáy, số đợt và các khoảng chờ, với hơn 10 tham số.
- **Có trạng thái không còn cần.** "Đang theo dõi" để thử thách trend mới mở, nhưng luật mở mới đã đòi đủ 40 bài.
- **Phụ thuộc nhãn chủ đề chung** đã bỏ ở bước 10.

## 3. Hướng mới (đã chốt)

![Vòng đời trend mới](images/trend-lifecycle-proposed.png)

1. Xét trend đã mở từ trước run này. Đếm bài 24 giờ gần nhất và 24 giờ liền trước, theo **giờ đăng bài**, tính lùi từ mốc thời gian của run. Cao hơn đỉnh cũ thì ghi đỉnh mới, chỉ để hiển thị.
2. Người dùng ẩn topic, hoặc [bước review](review-topics.md) gỡ topic hay gộp nó vào topic khác, thì kết thúc trend.
3. Dưới 20 bài ở 8 run liền thì kết thúc. Lên lại từ 20 trong lúc đó thì đếm lại từ đầu, vẫn là trend cũ.
4. Dưới 20 bài mà không có nguồn nào sập thì là **đang giảm**. Ít bài tới mức đó thì tăng từ 0 lên 2 bài chỉ là nhiễu.
5. Trong 4 run đầu là **mới nổi**, trừ khi giảm từ 10% thì ghi **đang giảm**. Mới nổi là trend thật, đã qua đủ luật mở; nhãn chỉ nói là chưa đủ dữ liệu để bàn chiều hướng.
6. Từ run thứ 5: tăng từ 10% là **đang tăng**, giảm từ 10% là **đang giảm**, chênh ít hơn thì giữ nhãn cũ. Đang mới nổi mà chênh ít thì thành đang tăng.

Luật 4 và phần "trừ khi" của luật 5 thêm ngày 27/12/2026. Trước đó một trend đang mất bài vẫn mang nhãn mới nổi suốt ngày đầu.

Trend đã kết thúc không mở lại. Topic nóng lại thì mở trend mới; bùng lại khi chưa nguội thì vẫn là trend cũ.

### Biểu đồ

Vẽ theo topic, liên tục theo thời gian như biểu đồ chứng khoán. Mỗi trend là một đoạn được đánh dấu trên cùng đường đó, bên dưới liệt kê từng đợt. Từ v0.9.24 bài ngoài cụm không được đếm, nên đường có thể rơi về 0 ở run mà topic mất cụm ([chi tiết](topic-matching.md#bài-ngoài-mọi-cụm)).

### Bỏ gì

Đợt sóng, mở lại trend cũ, làm mượt, các khoảng chờ, trạng thái đang theo dõi và ổn định, máy tự loại trend, kết thúc vì thành chủ đề chung hoặc lạc chuyện.

### Khi nào trend đóng

Mỗi run cách nhau 6 giờ. Chỉ có một luật cho chuyện nguội: dưới 20 bài ở 8 run liền thì đóng, không có cơ chế chờ nào khác. Khi hai topic được gộp và cả hai đang có trend mở, trend mở muộn hơn cũng đóng. Vì đếm theo 24 giờ, một chuyện 60 bài mỗi ngày mà dừng hẳn mất khoảng 2,5 ngày mới đóng.

**Hiển thị.** Trend đã đóng mang trạng thái `ENDED` và người dùng vẫn xem được. Đóng chưa quá 3 ngày thì giao diện ghi "Vừa kết thúc", lâu hơn thì ghi "Đã kết thúc". Nhãn này tính từ ngày đóng khi hiển thị, không phải trạng thái lưu riêng.

### Khi nguồn cào bị sập

![Xử lý khi nguồn cào bị sập](images/source-outage-proposed.png)

Hệ thống chỉ thấy bài cào được, nên nguồn sập trông giống chuyện nguội. Hướng đã chốt: nhãn chỉ tính trên nguồn còn sống, chưa cho trend kết thúc, và biểu đồ đánh dấu khoảng thiếu dữ liệu. Sập quá 7 ngày thì tính như bình thường để trend không mở mãi.

Khi [mở trend](detect-trends.md), mỗi nguồn sập giảm ngưỡng 5 bài, thấp nhất còn 30. Mức 30% để nhận ra nguồn ít bài đang dùng nhưng chưa đo.

Bảng dưới đo với luật đóng ở 2 run, trước khi đổi thành 8 run.

| Sập 72 giờ, cách xử lý | Trend kết thúc oan | Nhãn sai |
|---|---:|---:|
| Không làm gì | 47,2% | 11% |
| Giữ nguyên mọi thứ | 0,1% | 43% |
| Ước lượng phần thiếu | 6,6% | 11% |
| **Đã chọn** | **0,1%** | **8%** |

Khi nguồn sống lại, scraper mạng xã hội tự đọc lùi tới lần cào thành công gần nhất, tối đa 7 ngày. Bài về trễ vẫn nằm đúng ngày vì đếm theo giờ đăng.

## 4. Vì sao 20 bài và 10%

Phát lại trên 12 sự kiện lớn của bộ 66k ([REPORT](../../experiments/hdbscan-fair-comparison/REPORT.md)), chỉ dùng bài có nhãn. Lý tưởng là 12 trend.

| Kết thúc khi dưới | 2 run liền | 4 run liền | 8 run liền |
|---:|---:|---:|---:|
| 10 bài | 12 | 12 | 12 |
| **20 bài** | 12 | 12 | **12** |
| 30 bài | 18 | 16 | 14 |
| 40 bài | 20 | 19 | 17 |

Chọn 8 run để không đóng vội. Ví dụ California Fitness xuống 12–19 bài khoảng 1,5 ngày rồi lên lại 36; với 8 run thì vẫn là một trend. Trong 14,5 ngày của bộ thử, không trend nào nguội đủ 2 ngày, nên **chưa thấy ca đóng nào** với luật này.

Mức 10 không cắt vụn nhưng giữ trend đã nguội lâu hơn. Với mức đổi nhãn 10%, nhãn đổi rồi quay lại ngay 3 lần trong 353 lượt; không có mức này thì 7 lần.

## 5. Phương án đã loại

| Phương án | Vì sao loại |
|---|---|
| Giữ nhãn "ổn định" | Đi ngang thì nhìn đường là thấy; thêm một nhãn mà không giúp quyết định gì |
| Bùng lại thì mở trend mới dù chưa nguội | Phải định nghĩa lại đợt sóng |
| Ngưỡng 30 bài | Vẫn có sự kiện bị cắt thành 3 trend dù đã chờ 8 run |
| Đóng ở 2 hoặc 4 run | Đóng quá vội, trend vừa nguội một chút đã mất |

## 6. Rủi ro

- **Nguồn sập:** khoảng 6% trend mở lâu hơn cần thiết khi sập 72 giờ. Sập lâu vẫn có thể mất một phần bài vì mỗi lượt cào có giới hạn. Chưa đo với Facebook, gom cụm và matching.
- **Chưa thử cùng gom cụm và matching thật.** Phép đo trên không có lỗi của hai bước đó.
- **20 là số tuyệt đối,** phải chỉnh cùng mức mở 40 nếu lượng thu thập đổi nhiều.

## 7. Ảnh hưởng tới phần khác

Server, thông báo, trang quản trị và trang public từng đọc các trạng thái cũ, nên đã sửa cùng lúc. Trend có từ trước đại tu được lưu trữ, chỉ để xem ([ADR-0056](../adr/0056-topic-centred-pipeline.md)).

## 8. Tiêu chí đặt ra trước khi code

> Giữ làm hồ sơ. Kết quả ở [goal-report.md](goal-report.md).

Phát lại chuỗi 66k cùng luồng mở trend. **Đạt khi** mỗi sự kiện lớn không bị cắt thành nhiều trend nếu chưa thật sự nguội.
