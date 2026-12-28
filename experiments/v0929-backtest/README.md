# Backtest v0.9.29: một sự kiện, một topic

> Tiêu chí viết và commit ngày 28/12/2026, trước khi chạy. Không đổi luật, tham số hay tiêu chí sau khi thấy số.

## Chạy gì

| | |
|---|---|
| Chuỗi | `v0929-prod`, chỉ bộ prod. Bộ 66k để sau, khi báo cáo cần số |
| Mốc | 08/12 05:00 tới 14/12 23:00 UTC, cách 6 giờ, 28 run |
| Code | `74c13201` |
| Model | Jev 1.16 chấm, DeepSeek V4.1 Flash viết, mức suy luận `none`, qua Sandbase |
| Song song | 24 lời gọi. Đo trước khi chạy: 24 nhanh hơn 50 và 100 |
| So với | `v0924-prod`, cùng mốc và cùng data |

Tham số đặt riêng cho chuỗi:

- `review.pair_min_similarity` = 0,70. Cấu hình đang lưu ở máy này còn 0,85 của bản cũ.
- `review.recheck_runs` = 1 và `matching.regroup_leftovers` = `on`, giống `v0924-prod`.

## Đạt khi

| Số đo | `v0924-prod` | Đạt khi |
|---|---:|---|
| Sự kiện có đúng một topic ở cuối chuỗi | 65/89 | Từ 69/89 |
| Sự kiện bị chia nhiều topic | 8 | Tối đa 4 |
| Cặp cấm bị gộp | 12 | Tối đa 12 |
| Topic sinh ra rồi bị gộp | 81/179 | Giảm ít nhất một nửa |
| Trend lẫn chuyện, đọc tay | 8, đọc chặt là 9 | Tối đa 9 |

Báo kèm, không tính đạt hay không: tỷ lệ sự kiện nên mở trend đã mở, trend trùng, số mảng mỗi topic, tỷ lệ bài ngoài mảng, số token, tiền.

## Lời gọi hỏng

Run nào có lời gọi LLM hỏng hẳn sau 8 lần thử lại thì dừng chuỗi, xem nguyên nhân và chạy lại run đó. Chỉ chạy lại vì lỗi kỹ thuật.

Đáp án và cách chấm: [benchmark-prod-v1](../ground-truth/sets/benchmark-prod-v1/REPORT.md).
