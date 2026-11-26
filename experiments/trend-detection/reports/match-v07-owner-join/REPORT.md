# Lab v0.7 3.11: luật chủ `recent` với join nới hơn

> 26/11/2026. Plan: [docs/v0.7.0-plan.md](../../../../docs/v0.7.0-plan.md) mục 3.11. Tiếp theo [match-v07-owner](../match-v07-owner/REPORT.md).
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

## Kết luận

1. **Cần hạ `join_cos`, không cần hạ `join`.** Cos 0,5 → 0,4 đưa `recent` từ 96 xuống 83 topic. Hạ thêm overlap join xuống 0,4 hay 0,3 chỉ bớt thêm 4 topic, nhưng drift share lên 0,14, tức có topic nối sang chuyện khác.
2. **`recent` + join 0,5 / cos 0,4 tốt hơn deploy hiện tại (`id` 0,5 / 0,5) ở mọi chỉ số chất lượng:**
   - Ít topic bị nuốt hơn (60 so với 74).
   - Topic chính của sự kiện ít đổi hơn (13 so với 17).
   - Drift ngang (0,096 so với 0,094).
   - Phát hiện giữ nguyên (14 / 6).
   - Đổi lại nhiều topic hơn (83 so với 76), và tái lập được.
3. Chưa đo tổ hợp `recent` + cos 0,4 + guard 30/0,3. Lab `--guards` hiện chạy guard trên join mặc định 0,5 / 0,5.

## Đề xuất

Nếu Kiệt chọn `recent`: đổi pipeline sang luật chủ `recent` (cả match lẫn guard), `join_cos` 0,4. Bổ sung lab cho guard dùng join tuỳ chọn để đo đúng tổ hợp sẽ deploy, rồi backtest v07r7 có LLM trước khi bật trên homeserver.
