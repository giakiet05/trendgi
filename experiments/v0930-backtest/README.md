# Backtest v0.9.30: tên topic không trùng, mô tả khớp tên

> Tiêu chí viết và commit ngày 28/12/2026, trước khi chạy. Không đổi luật, tham số hay tiêu chí sau khi thấy số.

## Chạy gì

| | |
|---|---|
| Chuỗi | `v0930-prod`, chỉ bộ prod |
| Mốc | 08/12 05:00 tới 14/12 23:00 UTC, cách 6 giờ, 28 run |
| Code | `2200cdea` |
| Model | Jev 1.16 chấm, DeepSeek V4.1 Flash viết, mức suy luận `none`, qua Sandbase |
| Song song | 24 lời gọi |
| So với | `v0929-prod`, cùng mốc và cùng data |

Tham số đặt riêng cho chuỗi giống `v0929-prod`: `review.pair_min_similarity` = 0,70, `review.recheck_runs` = 1, `matching.regroup_leftovers` = `on`. Hai tham số mới để mặc định: `review.merge_same_names` = `on`, `review.name_min_probability` = 0,70.

## Đạt khi

| Số đo | `v0929-prod` | Đạt khi |
|---|---:|---|
| Hai topic còn sống trùng nguyên tên, ở cuối mỗi run | Có | 0 ở mọi run |
| Topic trùng phải chờ run sau mới gộp | 11 | Tối đa 3 |
| Topic còn sống có mô tả hẹp hơn tên, đọc tay | 3/78 | Tối đa 1 |
| Sự kiện có đúng một topic ở cuối chuỗi | 72/89 | Từ 70/89 |
| Sự kiện bị chia nhiều topic | 2 | Tối đa 2 |
| Cặp cấm bị gộp | 8 | Tối đa 10 |
| Trend lẫn chuyện, đọc chặt | 8 | Tối đa 9 |

"Chờ run sau mới gộp" đếm số lần gộp cặp của `REVIEW_TOPICS`. Bốn dòng cuối để chắc không làm hỏng thứ đang tốt.

## Lời gọi hỏng

Run nào có lời gọi LLM hỏng hẳn sau 8 lần thử lại thì dừng chuỗi, xem nguyên nhân và chạy lại run đó. Chỉ chạy lại vì lỗi kỹ thuật.

Đáp án và cách chấm: [benchmark-prod-v1](../ground-truth/sets/benchmark-prod-v1/REPORT.md).
