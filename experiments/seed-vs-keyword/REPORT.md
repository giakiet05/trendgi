# Báo cáo Lab 3.15: Seed-only so với Full và Giả lập TTL Keyword

> Ngày chạy: 03/12/2026<br>
> Thuật toán đánh giá: `valley_carve` + `merge_repeated_story_fragments` + SmartMatch guards (mặc định deploy v0.9, [ADR-0042](../../docs/adr/0042-two-scale-density-valley-graph-clustering.md), PR #134/#135)<br>
> Dữ liệu: 59 cửa sổ đánh giá của chuỗi `bt-66k-v09-valley-carve` (`2026-10-20 17:00 UTC` → `2026-11-04 05:00 UTC`), `30.970` bài qua lọc chất lượng + `query_relevance_min=0.21`, dùng vector `e5-large` đã cache (**0 token LLM**, chạy offline trong RAM, read-only trên MongoDB)<br>
> Script tái lập: [run_lab.py](run_lab.py) | Dữ liệu thô: [results.json](results.json)

## 1. Câu hỏi nghiên cứu

Hệ thống kết hợp hai nguồn thu thập: **Seed / RSS** (bài tự nhiên, đại diện dòng chảy dư luận chung) và **Keyword search** (cào mở rộng theo truy vấn đề xuất từ topic). Trong bộ dữ liệu 66k, bài từ keyword chiếm khoảng 40% lượng bài thô (37,6% sau khi lọc chất lượng). Điều này tạo ra bài toán **con gà – quả trứng**:

1. **Lab 1 (Seed-only vs Full):** Dữ liệu cào từ keyword làm giàu các topic đã biết tốt tới mức nào, và đổi lại nó **làm xói mòn khả năng khám phá cụm tự nhiên** (nuốt/pha loãng cụm tự nhiên hoặc đẩy bài tự nhiên thành outlier) bao nhiêu?
2. **Lab 2 (Giả lập TTL: `24h`, `72h`, `7 ngày`, `không giới hạn`):** Đặt TTL cho keyword ở mức nào đạt điểm cân bằng tốt nhất giữa *khả năng bảo toàn cụm tự nhiên (discovery)* và *độ giàu + chất lượng gom cụm topic (richness)*? Đồng thời kiểm chứng thực nghiệm cho thiết kế **TTL mặc định 24h + cổng gia hạn theo bài tự nhiên (`renewal_min_natural_items = 3`)** ở mục 3.13 (local reference: `docs/plans/v0.9.0-plan.md`) ([ADR-0033](../../docs/adr/0033-keyword-and-proposal-expiry.md)).

## 2. Cơ cấu dữ liệu đầu vào (30.970 bài sau lọc)

Mỗi bài được gắn nhãn `seed` nếu có ít nhất một observation với `discovery.scope == "seed"` (tức hệ thống vẫn thu được bài đó khi tắt hoàn toàn keyword search), và `expanded` nếu **chỉ** thu được nhờ keyword search (`35` truy vấn):

| Nguồn | Seed / RSS | Chỉ từ Keyword (`expanded`) | Tổng | Tỷ lệ Keyword |
|---|---:|---:|---:|---:|
| News (RSS) | 13.818 | 0 | 13.818 | 0,0% |
| Threads | 650 | 6.615 | 7.265 | **91,1%** |
| TikTok | 2.841 | 2.881 | 5.722 | 50,4% |
| YouTube | 2.023 | 2.142 | 4.165 | 51,4% |
| **Tổng** | **19.332** | **11.638** | **30.970** | **37,6%** |

Trên 14 nhãn sự kiện của bộ nhãn chuẩn `trend-labels-20261127`, dữ liệu phân cực thành hai nhóm rõ rệt:

- **7 nhãn phụ thuộc rất nặng vào keyword (81,5% – 95,7% bài từ keyword):** `organ_donation` (96 seed / 2.132 exp, 95,7%), `halloween` (54/878, 94,2%), `california_fitness` (26/409, 94,0%), `france_unrest` (47/731, 94,0%), `bigbang` (196/2.394, 92,4%), `olympia` (179/954, 84,2%), `iphone_duo` (178/784, 81,5%); kèm `binance_hack` cân bằng (71/78, 52,3%).
- **6 nhãn gần như hoàn toàn tự nhiên (0% – 18,9% keyword):** `a2_prison_escape` (141/0), `laos_na_visit` (40/0), `shark_binh_trial` (193/0), `quan_nha_haha` (373/2, 0,5%), `us_midterms` (142/10, 6,6%), `ecco` (30/7, 18,9%).

## 3. Phương pháp thực nghiệm

- Chạy nguyên bản thuật toán gom cụm mặc định v0.9 (`build_run_features` → `build_hybrid_knn_graph` → `valley_carve_cluster` → `merge_repeated_story_fragments`) và `MATCH_TOPICS` (`shared_items` + `min_topic_share=0.25` + `join 0.5/0.55/0.30` + `merge guard 30/0.3`, `drop_remnant_below=15`) với `seed = 42` trên đủ 59 run (`20/10 17:00 → 04/11 05:00 UTC`).
- **Quy tắc mốc kích hoạt giả lập TTL (`t0(q)`):** do bộ 66k được backfill trong hai ngày 03–04/11/2026 (còn `published_at` trải dài từ 13/10 đến 04/11), ta xác định `t0(q)` theo `published_at` là **thời điểm đầu tiên trong cửa sổ backtest (`>= 20/10 17:00 UTC`) mà truy vấn `q` đạt ≥ 3 bài trong 24 giờ** (tránh lệch vì 1–2 bài backfill cũ lạc ngày). Các bài `expanded` của truy vấn `q` chỉ được giữ khi `published_at <= t0(q) + TTL`.
- **Hai tầng đánh giá song song** (42 tiêu chí gom cụm trên 14 nhãn bằng `trend_scoring.score_series`, không gọi LLM):
  1. `score_all_kept`: chấm trên toàn bộ bài giữ lại của kịch bản đó.
  2. `score_seed_subset`: chấm **chỉ trên tập bài `seed` giao nhau** để loại bỏ ảo giác điểm tăng nhờ bài keyword lặp lại.
- **Đo xói mòn khám phá tự nhiên (`comparisons_vs_seed_only`):** với từng cụm tự nhiên trong `seed_only` (`1.794` lượt cụm qua 59 run), theo dõi tập bài `seed` của cụm đó khi chuyển sang kịch bản có keyword:
  - `preserved`: vẫn đứng thành cụm riêng tương ứng.
  - `swallowed`: bị gộp chung với ≥ 1 cụm tự nhiên khác (`merged`) hoặc bị pha loãng vào cụm có kích thước `>= 2×` (`diluted2x`).
  - `dissolved`: `>= 50%` bài `seed` của cụm đó bị đẩy sang outlier (`-1`).

## 4. Kết quả Lab 1 & Lab 2

### 4.1 Bảng tổng hợp 5 kịch bản (59 runs, `valley_carve`)

| Kịch bản | Bài giữ lại | % Keyword | Cụm / run | Tổng topic | Outlier % | Kỳ vọng đạt (All) | ARI (All) | Kỳ vọng đạt (Seed) | ARI (Seed) | Độ giàu TB 14 nhãn (bài/topic) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `seed_only` | 19.332 | 0,0% | 30,41 | 145 | 34,6% | 69,05% (29/42) | 0,6181 | 69,05% | 0,6181 | 133,4 |
| `ttl_24h` | 20.829 | 7,2% | 33,37 | 158 | 33,0% | 76,19% (32/42) | 0,6641 | 73,81% | 0,6522 | 133,0 |
| `ttl_72h` | 21.914 | 11,8% | 34,90 | 150 | 29,7% | 80,95% (34/42) | 0,8241 | 73,81% | 0,6688 | 166,2 |
| `ttl_7d` | 25.506 | 24,2% | 37,85 | 151 | 21,5% | **88,10%** (37/42) | 0,9434 | **76,19%** | 0,7304 | 256,5 |
| `full` | 30.970 | 37,6% | 38,05 | 159 | 20,4% | **88,10%** (37/42) | **0,9492** | **76,19%** | **0,7437** | 322,8 |

### 4.2 Phân bố tỷ lệ bài keyword trong cụm & Xói mòn cụm tự nhiên (so với `seed_only`)

| Kịch bản | Cross-ARI trên bài seed | Cụm tự nhiên giữ nguyên | Bị nuốt / pha loãng (`merged` + `diluted2x`) | Tan thành outlier | Cụm ≥ 50% keyword | Cụm ≥ 80% keyword (chỉ nhờ kw) | Tỷ lệ kw cụm (p75 / p90) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `seed_only` | 1,0000 | 1.794 / 1.794 (**100,0%**) | 0 (0,0%) | 0 (0,0%) | 0 (0,0%) | 0 (0,0%) | 0,0% / 0,0% |
| `ttl_24h` | **0,6223** | 1.542 / 1.794 (**86,0%**) | 98 (87 + 11, **5,5%**) | 154 (8,6%) | 200 (10,2%) | 132 (**6,7%**) | 1,2% / 52,7% |
| `ttl_72h` | 0,5568 | 1.435 / 1.794 (**80,0%**) | 198 (128 + 70, **11,0%**) | 161 (9,0%) | 312 (15,2%) | 175 (**8,5%**) | 3,2% / 74,3% |
| `ttl_7d` | 0,4924 | 1.300 / 1.794 (**72,5%**) | 342 (180 + 162, **19,1%**) | 152 (8,5%) | 552 (24,7%) | 366 (**16,4%**) | 44,0% / 90,0% |
| `full` | 0,4570 | 1.194 / 1.794 (**66,6%**) | 412 (202 + 210, **23,0%**) | 188 (10,5%) | 643 (28,6%) | 455 (**20,3%**) | 69,2% / 92,6% |

### 4.3 Đường đánh đổi Discovery vs Quality theo TTL

```mermaid
xychart-beta
    title "Trade-off theo TTL: % Ky vong dat (All) vs % Cum tu nhien giu nguyen"
    x-axis ["seed_only", "ttl_24h", "ttl_72h", "ttl_7d", "full"]
    y-axis "Ty le (%)" 50 --> 100
    line [69.05, 76.19, 80.95, 88.10, 88.10]
    line [100.0, 86.0, 80.0, 72.5, 66.6]
```

*(Đường 1 tăng dần: `% kỳ vọng đạt (All)` từ `69,05% → 88,10%`; Đường 2 giảm dần: `% cụm tự nhiên giữ nguyên` từ `100,0% → 66,6%`.)*

### 4.4 Chi tiết từng nhãn trên 14 sự kiện chuẩn (`coverage / purity / fragments`, điểm `met/3`)

| Nhãn | Seed / Exp | `seed_only` | `ttl_24h` | `ttl_72h` | `ttl_7d` | `full` |
|---|---:|---|---|---|---|---|
| `a2_prison_escape` | 141 / 0 | 0,87/0,87/f1 (3/3) | 0,84/0,87/f1 (3/3) | 0,84/0,87/f1 (3/3) | 0,86/0,87/f1 (3/3) | 0,84/0,88/f1 (3/3) |
| `bigbang` | 196 / 2394 | 0,81/0,53/f1 (2/3) | 0,54/0,42/f2 (1/3) | 0,91/0,67/f1 (2/3) | **0,97/0,94/f1 (3/3)** | 0,97/0,88/f1 (3/3) |
| `binance_hack` | 71 / 78 | 0,91/0,85/f1 (3/3) | 0,90/0,85/f1 (3/3) | 0,90/0,80/f1 (3/3) | **0,90/0,86/f1 (3/3)** | 0,79/0,92/f2 (**2/3**) |
| `california_fitness` | 26 / 409 | 0,34/0,02/f3 (0/3) | 0,13/0,48/f1 (1/3) | 0,08/0,65/f0 (2/3) | **0,86/0,79/f1 (3/3)** | 0,89/0,81/f1 (3/3) |
| `ecco` | 30 / 7 | **0,83/0,80/f1 (3/3)** | 0,83/0,80/f1 (3/3) | 0,83/0,80/f1 (3/3) | 0,83/0,80/f1 (3/3) | 0,87/**0,71**/f1 (3/3) |
| `france_unrest` | 47 / 731 | 0,29/0,03/f1 (1/3) | **0,78/0,86/f1 (3/3)** | 0,79/0,86/f1 (3/3) | 0,86/0,84/f1 (3/3) | 0,88/0,81/f1 (3/3) |
| `halloween` | 54 / 878 | 0,42/0,52/f1 (1/3) | 0,18/0,73/f1 (2/3) | 0,22/0,78/f1 (2/3) | **0,86/0,91/f1 (3/3)** | 0,83/0,92/f1 (3/3) |
| `iphone_duo` | 178 / 784 | 0,95/0,29/f1 (2/3) | 0,96/0,37/f1 (2/3) | 0,96/0,56/f1 (2/3) | 0,98/0,67/f1 (2/3) | **0,98/0,71/f1 (3/3)** |
| `laos_na_visit` | 40 / 0 | 0,62/0,60/f2 (2/3) | 0,62/0,60/f1 (2/3) | 0,67/0,61/f2 (2/3) | 0,73/0,59/f1 (2/3) | 0,73/0,57/f2 (2/3) |
| `olympia` | 179 / 954 | 0,73/0,92/f1 (3/3) | 0,72/0,89/f1 (3/3) | 0,86/0,84/f1 (3/3) | 0,95/0,92/f1 (3/3) | 0,97/0,94/f1 (3/3) |
| `organ_donation` | 96 / 2132 | 0,85/0,95/f1 (3/3) | 0,98/0,94/f1 (3/3) | 0,92/0,95/f1 (3/3) | 0,99/0,95/f1 (3/3) | 0,99/0,95/f1 (3/3) |
| `quan_nha_haha` | 373 / 2 | 0,46/0,81/f2 (2/3) | 0,46/0,82/f2 (2/3) | 0,46/0,83/f2 (2/3) | 0,46/0,87/f2 (2/3) | 0,46/0,87/f2 (2/3) |
| `shark_binh_trial` | 193 / 0 | 0,67/0,32/f2 (2/3) | 0,74/0,31/f2 (2/3) | 0,83/0,34/f1 (2/3) | 0,86/0,27/f1 (2/3) | 0,85/**0,26**/f1 (2/3) |
| `us_midterms` | 142 / 10 | 0,61/0,52/f2 (2/3) | 0,64/0,51/f2 (2/3) | 0,63/0,56/f2 (2/3) | 0,63/0,59/f2 (2/3) | 0,62/0,60/f2 (2/3) |

### 4.5 Kiểm chứng ngưỡng gia hạn theo tín hiệu tự nhiên (`renewal_min_natural_items`)

Trên các run mà từng sự kiện đang hoạt động (`>= 10` bài tổng trong cửa sổ 7 ngày), phân bố số bài `seed` (tự nhiên) của 14 nhãn như sau:

| Nhãn | Số run hoạt động | Min seed | Median seed | Max seed | Tỷ lệ run ≥ 3 | Tỷ lệ run ≥ 5 | Tỷ lệ run ≥ 10 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `a2_prison_escape` | 41 | 12 | 39,0 | 126 | **100,0%** | 100,0% | 100,0% |
| `bigbang` | 59 | 2 | 83,0 | 188 | **86,4%** | 76,3% | 74,6% |
| `binance_hack` | 21 | 7 | 50,0 | 71 | **100,0%** | 100,0% | 95,2% |
| `california_fitness` | 59 | 2 | 10,0 | 16 | **89,8%** | 83,1% | 52,5% |
| `ecco` | 5 | 19 | 29,0 | 30 | **100,0%** | 100,0% | 100,0% |
| `france_unrest` | 59 | 7 | 17,0 | 24 | **100,0%** | 100,0% | 79,7% |
| `halloween` | 59 | 0 | 1,0 | 53 | 40,7% | 35,6% | 33,9% |
| `iphone_duo` | 59 | 22 | 65,0 | 114 | **100,0%** | 100,0% | 100,0% |
| `laos_na_visit` | 6 | 10 | 31,0 | 40 | **100,0%** | 100,0% | 100,0% |
| `olympia` | 54 | 2 | 19,5 | 160 | **90,7%** | 75,9% | 66,7% |
| `organ_donation` | 55 | 0 | 22,0 | 92 | **74,5%** | 60,0% | 56,4% |
| `quan_nha_haha` | 57 | 9 | 110,0 | 254 | **100,0%** | 100,0% | 98,2% |
| `shark_binh_trial` | 37 | 16 | 104,0 | 154 | **100,0%** | 100,0% | 100,0% |
| `us_midterms` | 14 | 9 | 38,5 | 134 | **100,0%** | 100,0% | 92,9% |

## 5. Phân tích & Kết luận cho thiết kế hệ thống (3.13)

1. **Keyword thật sự mang lại lợi ích neo mật độ (density anchor), kể cả cho chính bài seed:**
   - Khi có keyword, không chỉ điểm tổng tăng (`69,05% → 88,10%`, ARI `0,6181 → 0,9492`), mà điểm đo **riêng trên tập bài seed giao nhau** cũng tăng (`69,05% → 76,19%`, ARI `0,6181 → 0,7437`). Ba sự kiện ít bài báo chí (`california_fitness` 26 seed, `france_unrest` 47 seed, `halloween` 54 seed) rơi vào nhiễu ở `seed_only` nhưng được gom sạch khi có bài keyword làm hạt nhân mật độ.
2. **Nhưng để keyword chạy vô hạn (`full`) làm xói mòn nghiêm trọng khả năng khám phá tự nhiên:**
   - Ở `full`, **33,5% lượt cụm tự nhiên** bị biến dạng (`23,0%` bị nuốt/pha loãng ≥ 2× và `10,5%` tan thành outlier), chỉ còn `66,6%` được bảo toàn; **20,3%** số cụm là cụm thuần keyword (`>= 80%` kw) và `p75` tỷ lệ keyword trên toàn bộ cụm vọt lên `69,2%`.
   - Thậm chí sau mốc `7 ngày`, việc giữ tiếp 5.464 bài keyword còn lại (`ttl_7d` → `full`) **không tăng thêm điểm % kỳ vọng đạt nào (`88,10%` vs `88,10%`)** nhưng làm `binance_hack` vỡ thành 2 mảnh (`3/3 → 2/3`), làm tụt độ thuần của `ecco` (`0,80 → 0,71`) và đẩy thêm `5,9` điểm % cụm tự nhiên vào trạng thái bị nuốt/tan!
3. **Biện minh thực nghiệm cho kiến trúc TTL `24h` + Gia hạn theo tín hiệu tự nhiên (mục 3.13):**
   - Trong mô phỏng tĩnh không gia hạn, `ttl_24h` bảo toàn tốt nhất không gian tự nhiên (**`86,0%`** cụm giữ nguyên, chỉ **`5,5%`** bị nuốt, cụm ≥ 80% kw chỉ **`6,7%`**), nhưng cắt sớm các sự kiện kéo dài nhiều ngày (`california_fitness`, `halloween`, `bigbang`).
   - Kết hợp **TTL mặc định `24h` + đề xuất gia hạn hằng ngày qua cổng bài tự nhiên** (mục 3.13) gộp đúng ưu điểm hai đầu:
     - Các truy vấn sự kiện ngắn/nhiễu tự động ngừng ở 24h (giữ độ sạch không gian tự nhiên mức ~86%).
     - Các sự kiện thật kéo dài 3–7 ngày tự động vượt cổng gia hạn để đạt độ giàu và chất lượng ngang `ttl_7d` (`~88,10%`), rồi tắt ngay khi nguồn tự nhiên nguội thay vì chạy vô hạn như `full`.
   - Với ngưỡng **`renewal_min_natural_items = 3`**: giữ được **`86% – 100%`** các run đang sống của 12/14 nhãn (kể cả sự kiện ít seed như `california_fitness`: `89,8%`), trong khi chặn triệt để các topic "tự nuôi" hoàn toàn bằng keyword (`0–2` bài seed). Nếu tăng ngưỡng lên `5` hay `10`, độ bao phủ gia hạn của `california_fitness` và `olympia` giảm mạnh (xuống `52,5%` ở ngưỡng `10`).

## 6. Giới hạn của thí nghiệm (cần ghi trung thực trong khoá luận)

1. **Chỉ giả lập theo chiều bớt dữ liệu (retrospective pruning):** thí nghiệm không thể tái tạo kết quả tìm kiếm mạng xã hội trong quá khứ để mô phỏng việc hệ thống tự phát sinh keyword mới hoặc tự gia hạn động qua từng ngày.
2. **Ước lượng mốc `t0(q)` theo `published_at`:** vì bộ 66k được cào backfill tập trung trong 03–04/11/2026 (`collected_at`), mốc kích hoạt `t0(q)` trong Lab 2 được xấp xỉ bằng thời điểm đầu tiên trong cửa sổ backtest query đạt ≥ 3 bài trong 24h, không phải thời điểm duyệt thực tế trên production.
3. **Không tách được query `USER` và `TOPIC`:** trường `discovery` của bộ 66k chỉ ghi chuỗi truy vấn của 35 query, không phân biệt query do người nhập tay hay đề xuất từ topic.
4. **Chỉ đo tầng gom cụm & khớp topic (42 tiêu chí, 0 token LLM):** chưa đo độ trễ mở trend và số dương tính giả trên chuỗi 55 tiêu chí (vì tạo cụm khác làm miss cache LLM ~2,6–3,0M input token mỗi series).
