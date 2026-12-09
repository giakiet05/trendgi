# Lab v0.7 3.11: luật chủ `recent` với join nới hơn

> 26/11/2026. Plan: docs/v0.7.0-plan.md (local reference: `docs/plans/v0.7.0-plan.md`) mục 3.11. Tiếp theo [match-v07-owner](../match-v07-owner/REPORT.md).
> Lệnh: `experiments/lab/lab.sh rematch --name match-v07-owner-join/v07r6 --pipeline-series bt-66k-v07r6 --thresholds "" --min-overlaps 0.2 --join-overlaps 0.3,0.4,0.5 --join-cos 0.4,0.5 --guards 30:0.3 --owners id,recent`
> Phát lại MATCH trên cụm đã lưu của `bt-66k-v07r6` (59 run). Không gọi LLM, không ghi MongoDB. Với `recent`, ba series 66k cho kết quả giống hệt nhau (report trước), nên đo một series là đủ.

## Câu hỏi

Luật `recent` ra nhiều topic hơn luật `id` (96 so với 76 khi chỉ dùng join 0,5 / cos 0,5). Nới join có bù lại được không?

## Kết quả (join, không guard)

| Luật | join / cos | Topic | Sống 1 run | Bị nuốt | Đổi topic chính | Drift share | BIGBANG | Phát hiện / không ghép |
|---|---|---|---|---|---|---|---|---|
| `id` | 0,5 / 0,5 (deploy) | 76 | 14 | 74 | 17 | 0,094 | 7 | 14 / 6 |
| `id` | 0,5 / 0,4 | 69 | 13 | 65 | 9 | 0,128 | 5 | 14 / 7 |
| `recent` | 0,5 / 0,5 | 96 | 16 | 67 | 15 | 0,103 | 7 | 14 / 6 |
| `recent` | **0,5 / 0,4** | **83** | 12 | **60** | **13** | **0,096** | 6 | 14 / 6 |
| `recent` | 0,4 / 0,4 | 79 | 12 | 60 | 9 | 0,140 | 5 | 14 / 6 |
| `recent` | 0,3 / 0,4 | 79 | 12 | 59 | 9 | 0,140 | 5 | 14 / 6 |
| `recent` | 0,4 / 0,5 | 94 | 16 | 67 | 12 | 0,105 | 6 | 14 / 6 |

Cột:
- **Bị nuốt:** topic sống bị cụm gộp lấy mất.
- **Đổi topic chính:** số lần topic chính của sự kiện mẫu đổi.
- **Drift share:** phần topic trôi xa vector lúc ra đời.

Guard 30/0,3 trên join 0,5 / 0,5: `id` 74 topic, `recent` 89 (BIGBANG 7 ở cả hai).

## Kết quả với guard 30/0,3 (tổ hợp sẽ deploy)

> Lệnh: `... --name match-v07-owner-join/v07r6-guard --join-overlaps none --join-cos none --guards 30:0.3,30:0.3:0.5:0.4,30:0.3:0.4:0.4 --owners id,recent`. `--guards` nhận thêm dạng `items:share:join:join_cos`.

| Luật | join / cos | Topic | Sống 1 run | Bị nuốt | Đổi topic chính | Drift share | BIGBANG | Phát hiện / không ghép |
|---|---|---|---|---|---|---|---|---|
| `id` | 0,5 / 0,5 (**deploy**) | 74 | 12 | 52 | 15 | 0,118 | 7 | 15 / 7 |
| `id` | 0,5 / 0,4 | 64 | 8 | 44 | 8 | 0,130 | 4 | 15 / 8 |
| `id` | 0,4 / 0,4 | 60 | 8 | 44 | 8 | 0,136 | 2 | 14 / 8 |
| `recent` | 0,5 / 0,5 | 89 | 13 | 47 | 14 | 0,083 | 7 | 15 / 7 |
| `recent` | **0,5 / 0,4** | **80** | 10 | **43** | **13** | **0,107** | 6 | 15 / 7 |
| `recent` | 0,4 / 0,4 | 76 | 10 | 43 | 9 | 0,130 | 5 | 15 / 7 |

## Kết luận

1. **Cần hạ `join_cos`, không cần hạ `join`.** Cos 0,5 → 0,4 đưa `recent` từ 96 xuống 83 topic (không guard), từ 89 xuống 80 (có guard). Hạ thêm overlap join xuống 0,4 chỉ bớt thêm 4 topic, nhưng drift share tăng (0,107 → 0,13), tức có topic nối sang chuyện khác.
2. **`recent` + guard + join 0,5 / cos 0,4 so với deploy hiện tại (`id` + guard + 0,5 / 0,5):**
   - Tái lập được, đây là lý do chính để đổi.
   - Ít topic bị nuốt hơn (43 so với 52), topic chính của sự kiện ít đổi hơn (13 so với 15), drift thấp hơn (0,107 so với 0,118), ít topic sống một run hơn (10 so với 12).
   - Phát hiện giữ nguyên (15 / 7); BIGBANG 6 topic so với 7.
   - Đổi lại có thêm 6 topic (80 so với 74).
3. Với `id`, hạ cos cũng bớt topic, nhưng kết quả vẫn phụ thuộc ID sinh ngẫu nhiên, nên không so được giữa các series.

## Đề xuất

Nếu Kiệt chọn `recent`: đổi pipeline sang luật chủ `recent` (cả match lẫn guard) với `join_cos` 0,4, rồi backtest v07r7 có LLM (gồm cả ADR-0027 phần 1) trước khi bật trên homeserver. Sau đó làm bước 3 của 3.11 trên v07r7.
