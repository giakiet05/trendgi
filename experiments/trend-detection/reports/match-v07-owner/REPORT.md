# Lab v0.7 3.11: kết quả MATCH phụ thuộc ID topic, và luật chọn chủ của bài

> 26/11/2026. Plan: docs/v0.7.0-plan.md (local reference: `docs/plans/v0.7.0-plan.md`) mục 3.11.
> Lệnh: `experiments/lab/lab.sh rematch --name match-v07-owner/<series> --pipeline-series bt-66k-<series> --thresholds "" --min-overlaps 0.2 --join-overlaps 0.5 --join-cos 0.5 --guards 30:0.3 --owners id,recent,oldest`
> Phát lại MATCH trên cụm đã lưu của ba series 66k (59 run). Không gọi LLM, không ghi gì vào MongoDB.

## Câu hỏi

Cụm HDBSCAN của `bt-66k-v07r3`, `v07r5`, `v07r6` giống hệt nhau, chỉ khác ID topic (sinh từ run ID). Vậy mà phát lại cùng config cho 70, 80 hoặc 76 topic, và BIGBANG có 4 hoặc 7 topic. Lệch ở đâu?

## Gốc rễ

Không phải ở việc phá hoà giữa các cặp cụm–topic. Gốc nằm ở `shared_item_pairs`: một bài có thể nằm trong thành viên lần cuối của nhiều topic (topic chết lâu vẫn liệt kê bài đã sang topic khác), và code cũ gán bài cho **topic có ID nhỏ nhất theo thứ tự chữ cái** (`owner.setdefault` trên `sorted(topic_items)`). ID sinh ngẫu nhiên, nên bài đếm cho topic nào là ngẫu nhiên theo series.

## Ba luật chọn chủ

| Luật | Ý nghĩa |
|---|---|
| `id` | Topic có ID nhỏ nhất (pipeline hiện tại) |
| `recent` | Topic giữ bài gần đây nhất (như merge guard đã dùng từ v07r5) |
| `oldest` | Topic sinh ra sớm nhất |

## Kết quả

| Cấu hình | Luật | v07r3 | v07r5 | v07r6 |
|---|---|---|---|---|
| Join (không guard) | `id` | 70 topic, 9 sống 1 run | 80, 15 | 76, 14 |
| | `recent` | **96, 16** | **96, 16** | **96, 16** |
| | `oldest` | 83, 26 | 78, 21 | 82, 26 |
| Join + guard 30/0,3 (deploy) | `id` | 69, 10 | 79, 15 | 74, 12 |
| | `recent` | **89, 13** | **89, 13** | **89, 13** |
| | `oldest` | 79, 22 | 77, 23 | 76, 19 |

Chỉ số khác với guard (topic bị nuốt / đổi topic chính của sự kiện mẫu): `id` 50/9, 49/10, 52/15; `recent` 47/14 ở cả ba series. BIGBANG với `recent`: 7 topic ở cả ba series (với `id`: 4, 4, 7).

## Kết luận

1. **Chỉ `recent` hết phụ thuộc ID**: ba series cho kết quả giống hệt nhau. Trong một run mỗi bài chỉ thuộc một topic, nên hai topic có cùng lần thấy cuối không bao giờ chia nhau bài, không còn chỗ cho ID phá hoà.
2. `oldest` vẫn phụ thuộc ID: nhiều topic sinh cùng một run có cùng thời điểm tạo, lúc hoà lại xét ID.
3. **Cái giá của `recent`**: nhiều topic hơn (89 so với 69–79 khi có guard) và BIGBANG vỡ 7 topic. Bài cũ được tính cho topic mới nhất, nên topic sống lâu mất dần phần trùng với cụm của nó và bị thay bằng topic mới. Số topic thấp hơn của `id` một phần là may: ID nào nhỏ hơn thì topic đó giữ bài.
4. Số topic bị nuốt giảm nhẹ với `recent` (47 so với 49–52), phát hiện sự kiện giữ nguyên.

## Đề xuất

- Chưa đổi pipeline. Code mới chỉ thêm tuỳ chọn cho lab (`--owners`, `RematchSetting.owner`, `GuardSetting.owner`); `match_by_shared_items` và `shared_item_pairs` nhận `recency` tuỳ chọn, pipeline vẫn gọi không có nên hành vi không đổi.
- Nếu chọn `recent` cho tính tái lập (backtest so sánh được giữa các round), cần bù sự vỡ topic: ví dụ join nới hơn, hoặc đo lại join 0,4 / cos 0,4 với `recent`. Cần Kiệt chốt hướng trước khi làm bước 3 của 3.11 (ngưỡng đóng trend phải đo trên kết quả ổn định).
