# Kết quả backtest v0.9.29

> Tiêu chí ở [README.md](README.md), commit `9ba1721d` trước khi chạy. Không đổi luật, tham số hay tiêu chí sau khi thấy số.

**Tốt: cả năm tiêu chí đều đạt.** Lỗi chính là một sự kiện đẻ ra nhiều topic đã giảm rõ. Đổi lại vẫn còn gộp nhầm vài chuyện gần nhau, và vài chuyện vừa và nhỏ không có topic.

## Năm tiêu chí

| Số đo | v0.9.24 | v0.9.29 | Đạt khi | Kết luận |
|---|---:|---:|---|---|
| Sự kiện có đúng một topic ở cuối chuỗi | 65/89 | 72/89 | Từ 69/89 | Đạt |
| Sự kiện bị chia nhiều topic | 8 | 2 | Tối đa 4 | Đạt |
| Cặp cấm bị gộp | 12 | 8 | Tối đa 12 | Đạt |
| Topic sinh ra rồi bị gộp | 81/179 | 11/89 | Giảm ít nhất một nửa | Đạt |
| Trend lẫn chuyện, đọc tay | 8, đọc chặt là 9 | 5, đọc chặt là 8 | Tối đa 9 | Đạt |

## Số báo kèm

| | v0.9.24 | v0.9.29 |
|---|---:|---:|
| Topic từng tạo cho các sự kiện trong đáp án | 175 | 87 |
| Topic thừa lúc cuối chuỗi | 12 | 2 |
| Trend mở ra | 64 | 47 |
| Trend trùng | 18 | 0 |
| Sự kiện nên mở trend đã mở | 37/37 | 36/37, thiếu KOSMIK |
| Sự kiện bị nuốt vào topic khác | 7 | 5 |
| Sự kiện không có topic | 9 | 10 |
| Sự kiện chia mảng đúng đáp án | không có mảng | 45/50 |

- **Đại hội Thể thao và Giáng sinh** mỗi dịp còn đúng một topic lúc cuối chuỗi. Lần trước là 32 và 26 topic được tạo ra.
- **Kỹ thuật:** đủ 28 run, không run nào lỗi, không lời gọi nào phải thử lại. Có 6 lượt viết topic mà LLM trả lời không dùng được, run sau viết lại.
- **Thời gian:** phần lớn run mất 1,8 tới 2,8 phút, run đầu 4,6 phút.
- **Tiền:** khoảng 4,3 USD, quy từ token đã lưu theo giá trong file billing. Credit tặng của Sandbase bị tính giá gốc.

## Những gì còn sai

1. **Còn gộp nhầm chuyện gần nhau.** Tám topic, mỗi topic dính một cặp cấm: nổ gas TP.HCM với nổ gas Hà Nội, sân Trống Đồng với Trump Tower, nợ thuế với mạo danh lập doanh nghiệp, 2 Ngày 1 Đêm với Mợ Ngố, Xóm Nhỏ với Dịu Dàng Màu Nắng, hai vụ cứu người trước mũi tàu, hai vụ án mạng, không khí lạnh với nắng nóng. Không cặp nào do bước gộp topic. Hai chuyện thường đã nằm chung một cụm HDBSCAN, rồi LLM vẫn nhận cả cụm vào topic.
2. **Năm trend lẫn lúc đông bài nhất:** cứu người trước mũi tàu, Đại hội Thể thao (lẫn pickleball VTV Cup), Jensen Huang điều trần, căng thẳng Hormuz, và lần mở thứ hai của trend nổ gas.
3. **Hai topic cùng tên "Ngoại hạng Anh 2026/27".** Ở run cuối, bước nối topic có so cụm Manchester United với topic đã có, nhưng LLM chỉ cho 10% là cùng chuyện, vì mô tả của topic đó chỉ nói về trận Man City gặp Chelsea. Cụm thành topic mới, sau đó LLM viết lại đặt đúng tên cũ. Bước gộp chạy trước bước đặt tên nên không chặn được trong cùng run, và chưa có luật nào cấm trùng tên.
4. **Fed họp lãi suất và chuyến thăm của Chủ tịch Quốc hội bị chia mảng** dù đáp án coi là chuyện đơn.
5. **Bốn sự kiện lần trước có topic, lần này không:** Concert Anh Trai Vượt Ngàn Chông Gai 2026, V Concert 2026, Phim Trạm Cứu Hộ Trái Tim, Xin Chào Thứ 7. Đều dưới 100 bài.

## Giới hạn

- **Chưa chứng minh chạy tốt trên data mới.** Bộ này đã được xem khi tìm lỗi và chọn luật. Bằng chứng trên data mới là các run đầu sau release.
- Chỉ chạy bộ prod. Bộ 66k chưa chạy với bản này, nên điểm 66k trong báo cáo vẫn là của v0.9.24.
- Chỉ 28 run trong 7 ngày, gộp nhầm tích dần qua thời gian dài chưa thấy được.
- Một người đọc trend, là trợ lý LLM, và biết đây là chuỗi mới. Chênh một hai trend không nói lên gì.
- Đáp án chỉ gồm chuyện các chuỗi cũ từng thấy, cộng hai chuyện tìm thêm.

## File

- [results/v0929-prod-reading.json](results/v0929-prod-reading.json): kết luận từng trend, chỉ có ID bài.
- [v0929-prod.json](../ground-truth/sets/benchmark-prod-v1/reports/v0929-prod.json): điểm chi tiết từng sự kiện.
