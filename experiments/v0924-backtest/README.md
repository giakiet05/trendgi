# Backtest cuối của v0.9.24

> Viết và commit **trước** khi chạy. Kết quả ở `REPORT.md`. Không đổi luật, tham số hay tiêu chí sau khi thấy số.

## Chạy gì

| | Data prod | Bộ 66k |
|---|---|---|
| Chuỗi mới | `v0924-prod` | `v0924-66k` |
| So với | `overhaul3-prod` | `overhaul3-regroup` |
| Mốc | 08/12 05:00 tới 14/12 23:00 UTC, 28 run | 20/10 17:00 tới 04/11 05:00 UTC, 59 run |

- Tham số giữ nguyên như hai chuỗi cũ, seed 42. Hai khóa bài lẻ không còn.
- Chấm bằng Jev 1.16, viết bằng DeepSeek V4.1 Flash. Hai chuỗi cũ dùng Gemma 4 31B cho cả hai việc, nên kết quả gồm cả đổi model lẫn đổi luật, không tách được.
- Mỗi bộ chạy một lần. Chỉ chạy lại run lỗi kỹ thuật (hết giờ, mất mạng, hết bộ nhớ), cùng tham số. Trước đó chạy thử hai run để bắt lỗi kỹ thuật, không đọc kết quả để chỉnh.

## Đạt khi nào

| # | Số đo | Mốc cũ | Đạt khi |
|---|---|---:|---|
| 1 | Trend lẫn chuyện, prod | 11 | Tối đa 8 |
| 2 | Topic thừa, prod | 10 | Tối đa 5 |
| 3 | Kỳ vọng đạt, 66k | 57/70 | Từ 52/70 |
| 4 | Sự kiện lớn có trend, 66k | 11/12 | Từ 10/12 |

Hai mức của bộ 66k là mốc cũ trừ mức dao động do seed: khoảng 5/70 cho cả chuỗi (quy đổi thô) và 1 sự kiện lớn, theo [báo cáo đo seed](../seed-variance/REPORT.md). Hụt thì ghi vào hạn chế, không chỉnh rồi chạy lại.

France unrest, Halloween, iPhone Duo và hiến tạng gom cụm ổn định ở mọi seed, nên chuyện nào trong bốn chuyện này rớt là dấu hiệu thật, dù tổng điểm vẫn đạt.

**Báo kèm, không có ngưỡng:** số trend sạch ở prod (mốc 34), chuyện sạch ở chuỗi cũ mà chuỗi mới không có trend, ARI và trend sai ở 66k, số topic của hai chuyện hiến tạng và Mr Pips, tiền LLM, thời gian mỗi run. Số trend sạch quan trọng: bớt trend lẫn bằng cách bớt mọi trend thì không phải là tốt hơn.

## Cách đếm

- **Trend lẫn:** giống [lần đọc trước](../pipeline-overhaul/REPORT-prod.md). Lấy run đông bài nhất trong 24 giờ kể từ lúc mở trend, bốc tối đa 14 bài bằng `random.Random(1)`, đọc phần đầu. Từ khoảng một nửa số bài trở lên nói chuyện khác thì là lẫn. [`read_trends.py`](read_trends.py) bốc bài; chạy trên chuỗi cũ nó ra đúng các bài đã đọc ở cả 46 trend.
- **Topic thừa:** trong các topic còn sống ở cuối chuỗi, topic kể cùng một chuyện với một topic ra đời trước. Đọc tên, `subject`, `matter` của mọi topic.
- **66k:** `experiments/ground-truth/evaluate_trends.py`, nhãn `benchmark-66k-v2`.

## Giới hạn biết trước

- Cả hai bộ data đều đã được xem khi tìm lỗi và chọn luật. Kết quả tốt ở đây **chưa chứng minh** chạy tốt trên data mới.
- Một người đọc, người đọc biết chuỗi nào mới.
- Mỗi bộ một lần chạy, nên chênh lệch nhỏ có thể do ngẫu nhiên.
