# Số bài mẫu và lần soát đầu tiên

24/12/2026, Gemma 4 31B trên Modal. Kế hoạch: [goal-3.md](../../../docs/pipeline-overhaul-1/goal-3.md). Nhãn là nhãn nháp.

## 1. Cho LLM đọc ít bài hơn có được không?

310 cụm của `overhaul-a-openai`, câu "một chuyện hay dịp có tên", ngưỡng 0,70. Bài mẫu bốc cố định theo ID, nên 15 bài là tập con của 20, và 20 là tập con của 30.

**Mốc đặt trước:** số cụm chuyện thật nhận đúng không thua bản 30 quá 1, và nhận nhầm không tăng.

| Số bài | Chuyện thật nhận đúng | Nhận nhầm | Token mỗi cụm |
|---:|---:|---:|---:|
| **30** | **58/58** | 17/223 | 4.756 |
| 20 | 53/58 | 19/223 | 3.296 |
| 15 | 53/58 | 17/223 | 2.577 |

**Kết luận: giữ 30.** Cả 5 cụm hụt đều là biểu tình ở Pháp, một chuyện có nhiều góc kể. Đọc ít bài thì LLM coi nó là nhiều chuyện.

- Bảng chỉ tính 281 cụm có đủ cả ba mức. 29 cụm còn lại bị lỗi kết nối ở mức 30. Chúng có 4 cụm chuyện thật; dù mức 30 trượt cả 4 thì nó vẫn hơn 2 cụm, nên không hỏi bù.
- Lần chạy đầu bị cắt ở 15 phút và mất hết kết quả, vì script chỉ ghi file lúc xong. Đã sửa để ghi từng câu.

## 2. Soát topic ngay ở run tạo ra nó thì sao?

Hỏi câu soát cho 18 topic của `overhaul2-d-occasion` ở run đầu tiên; riêng Binance và Kane theo thêm tối đa 5 run. Kết quả với 30 bài:

| Topic | Run đầu |
|---|---|
| **Harry Kane** | **Dưới một phần ba, chắc 1,00**: bị gỡ ngay, không kịp mở trend |
| Binance, ba lần tạo đầu | Theo dõi: chưa được mở trend |
| Binance, từ tối 02/11 | Đạt: cụm đã sạch lên, nên được mở trend |
| BIGBANG, bạo loạn Pháp, hiến tạng, California Fitness, Halloween, Phó Đức Nam, Liên Quân | Đạt ngay |
| iPhone Duo, Olympia, Quán Nhà Haha, bầu cử Mỹ, Anh Trai Vượt Ngàn Chông Gai | Theo dõi: chuyện thật nhưng run đầu còn lẫn, trend sẽ mở trễ hơn |

Dòng cuối là cái giá của luật "đạt mới mở trend". Trễ bao lâu thì xem ở [chuỗi 59 run](../../../docs/pipeline-overhaul-1/goal-3-report.md).

## File

| File | Nội dung |
|---|---|
| `sample_size.py`, `scores/gemma-kind-sample-size.jsonl` | Phần 1, mỗi dòng một câu hỏi |
| `first_check.py`, `scores/gemma-first-check.jsonl` | Phần 2, mỗi dòng một topic, một run, một mức bài |
