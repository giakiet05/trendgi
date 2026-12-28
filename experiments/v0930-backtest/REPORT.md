# Kết quả backtest v0.9.30

> Tiêu chí ở [README.md](README.md), commit `b2500510` trước khi chạy. Không đổi luật, tham số hay tiêu chí sau khi thấy số.

**Đạt sáu trên bảy tiêu chí.** Ba lỗi mà bản này nhắm tới đều hết: tên trùng, gộp trễ, mô tả hẹp hơn tên. Tiêu chí trượt là cặp cấm bị gộp: 11 cặp, mức cho phép là 10.

## Bảy tiêu chí

| Số đo | v0.9.29 | v0.9.30 | Đạt khi | Kết luận |
|---|---:|---:|---|---|
| Hai topic còn sống trùng nguyên tên, ở cuối mỗi run | Có | 0 | 0 ở mọi run | Đạt |
| Topic trùng phải chờ run sau mới gộp | 11 | 0 | Tối đa 3 | Đạt |
| Topic còn sống có mô tả hẹp hơn tên, đọc tay | 3/78 | 0/74 | Tối đa 1 | Đạt |
| Sự kiện có đúng một topic ở cuối chuỗi | 72/89 | 70/89 | Từ 70/89 | Đạt, vừa chạm mức |
| Sự kiện bị chia nhiều topic | 2 | 1 | Tối đa 2 | Đạt |
| Cặp cấm bị gộp | 8 | 11 | Tối đa 10 | **Không đạt** |
| Trend lẫn chuyện, đọc chặt | 8 | 8 | Tối đa 9 | Đạt |

## Ba cặp cấm tăng thêm

Tám cặp cũ vẫn còn đủ. Ba cặp mới:

| Cặp | Topic chứa cả hai |
|---|---|
| Đại hội Thể thao và Pickleball VTV Cup | Đại hội Thể thao toàn quốc lần thứ X năm 2026 |
| El Nino và không khí lạnh | Đợt không khí lạnh tràn về miền Bắc tháng 12/2026 |
| El Nino và nắng nóng | Đợt không khí lạnh tràn về miền Bắc tháng 12/2026 |

- **Bước gộp tên không trực tiếp gây ra.** Kiểm phân công cuối chuỗi: không bài nào của các sự kiện này được chuyển đi bởi bước gộp tên, tất cả vào topic từ bước xét cụm. Hai topic chứa chúng cũng không bị sửa mô tả bởi bước mới.
- **El Nino** ở chuỗi trước có topic riêng, lần này không có. 10 trong 37 bài của nó nằm ở topic không khí lạnh, nên một chuyện mất topic sinh ra hai cặp.
- **Pickleball** bị tính vì cách chấm xét mọi run. Tới cuối chuỗi, cả 229 bài đều nằm ở topic pickleball. Chuỗi trước cũng lẫn hai chuyện này, thấy khi đọc trend, nhưng không bị tính thành cặp cấm.
- **Chưa loại trừ được ảnh hưởng gián tiếp.** Danh sách topic và mô tả ở hai chuỗi khác nhau, nên câu hỏi gửi LLM ở các run sau cũng khác. Mỗi bản chỉ chạy một chuỗi, nên chưa biết ba cặp này là dao động hay do bản mới.

## Bước mới đã làm gì

- Gộp 10 topic trùng tên ngay trong run chúng sinh ra: Đại hội Thể thao (4), FIFA U.17 World Cup (2), Xin Chào Thứ 7, JBL Fest, Triển lãm Quốc phòng, và chuyến dự G20 của Việt Nam vào topic G20. Đọc cả 10, không lần nào sai.
- LLM trả lời "khác nhau" cho 14 cặp tên khác, đọc lại đều đúng.
- Mở rộng mô tả 2 topic: Xin Chào Thứ 7 và Ngoại hạng Anh 2026/27.
- Ngoại hạng Anh từ hai topic cùng tên còn một.

## Số báo kèm

| | v0.9.29 | v0.9.30 |
|---|---:|---:|
| Topic từng tạo cho các sự kiện trong đáp án | 87 | 73 |
| Topic thừa lúc cuối chuỗi | 2 | 1 |
| Trend mở ra | 47 | 49 |
| Trend trùng | 0 | 0 |
| Sự kiện nên mở trend đã mở | 36/37 | 37/37 |
| Sự kiện bị nuốt vào topic khác | 5 | 8 |
| Sự kiện không có topic | 10 | 10 |
| Sự kiện chia mảng đúng đáp án | 45/50 | 44/49 |

- **Một chuyện lớn mất topic:** đàm phán Nga - Ukraine, 193 bài. Chuỗi trước topic này có 801 bài. Chưa tìm nguyên nhân.
- **Mợ Ngố Khen Ngon** mất topic riêng, 79 trong 82 bài nằm ở 2 Ngày 1 Đêm.
- **Kỹ thuật:** đủ 28 run, không run nào lỗi, không lời gọi LLM nào hỏng.
- **Thời gian:** mỗi run 1,6 tới 4,3 phút.
- **Tiền:** khoảng 2,3 USD, quy từ token đã lưu theo giá trong file billing. Thấp hơn lần trước một phần có thể vì dùng lại câu trả lời đã lưu.

## Đọc trend

Năm trend lẫn: Đại hội Thể thao, cứu người trước mũi tàu, căng thẳng Hormuz, Jensen Huang điều trần, và lần mở thứ hai của nổ gas. Ba trend sát mức: Hiệp định Thương mại đối ứng (mở hai lần) và KOSMIK.

Hai trend G20 lần trước bị xếp sát mức vì mô tả topic không nhắc chuyến thăm của Việt Nam. Lần này mô tả có ghi nên xếp là đúng. Nếu giữ cách xếp cũ thì đọc chặt là 10 và tiêu chí này trượt.

## Giới hạn

- Bộ này đã được xem khi tìm lỗi và chọn luật, nên chưa chứng minh chạy tốt trên data mới.
- Chỉ chạy bộ prod, 28 run trong 7 ngày, một chuỗi cho mỗi bản.
- Một người đọc trend và mô tả, là trợ lý LLM, và biết đây là chuỗi mới.

## File

- [results/v0930-prod-reading.json](results/v0930-prod-reading.json): kết luận từng trend, chỉ có ID bài.
- [v0930-prod.json](../ground-truth/sets/benchmark-prod-v1/reports/v0930-prod.json): điểm chi tiết từng sự kiện.
