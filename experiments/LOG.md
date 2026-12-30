# Nhật ký thí nghiệm

Mỗi dòng là một thí nghiệm đã chấm bằng bộ nhãn trend `trend-labels-20261127` (14 nhãn).

## Đọc bảng

- **Report JSON** chứa đủ để làm bằng chứng mà không cần DB:
  - số đo từng nhãn và từng run;
  - `parameters.first`: toàn bộ tham số processing của run đầu;
  - `parameters.changed`: các tham số đổi giữa các run. Với lab chỉ có `seed`. Có key khác nghĩa là series bị trộn config;
  - `parameter_overrides` của series.
- **Hai loại thí nghiệm:**
  - **Lab:** một cửa sổ 7 ngày đánh giá lúc 04/11/2026 05:00 UTC, 3 seed (42, 43, 44), không gọi LLM. Không đo được phát hiện trend, nên % kỳ vọng tính trên 42 tiêu chí.
  - **Series:** 59 run, mỗi 6 giờ, từ 20/10/2026 17:00 đến 04/11/2026 05:00 UTC, đầy đủ phát hiện trend, 55 tiêu chí.
- **Cột "Khác mốc"** chỉ ghi tham số khác mốc:
  - mốc của lab là `v08-content-v3`;
  - mốc của series là `bt-66k-v07r8`.
- **Luật chọn** (plan v0.8 3.3): tăng ít nhất 5 điểm % kỳ vọng đạt, không nhãn nào tụt, dương tính giả không tăng.

## Thêm một dòng

1. Chấm:
   - series: `experiments/lab/lab.sh trends --series <tên>`;
   - lab: `lab.sh run` tự chấm.
2. Commit report JSON.
3. Thêm dòng vào bảng, lấy số từ report: `expectations_met`, `partition.ari`, `false_positives.count`.

## Series 66k

| Ngày | Series | Khác mốc | % kỳ vọng đạt | Nhãn đạt đủ | ARI | Dương tính giả | Ghi chú | Report |
|---|---|---|---|---|---|---|---|---|
| 26/11/2026 | `bt-66k-v07r8` | mốc: join overlap 0,5, join cos 0,4, guard 30/0,3, GENERAL×2 | 63,64 | 4/14 | 0,7547 | 0/12 | Mốc v0.7 | [json](ground-truth/sets/trend-labels-20261127/reports/bt-66k-v07r8.json), [báo cáo](trend-detection/reports/backtest-v07r8/REPORT.md) |
| 01/12/2026 | `bt-66k-v08-base` | code v0.8; config local lệch: guard 0, join overlap 0, join cos 0,5, GENERAL×1 | 63,64 | 4/14 | 0,5996 | 1/13 | ARI thấp do config lệch, không do code | [json](ground-truth/sets/trend-labels-20261127/reports/bt-66k-v08-base.json) |
| 01/12/2026 | `bt-66k-v08-base2` | code v0.8; override về đúng tham số v07r8 | 63,64 | 4/14 | 0,7547 | 0/12 | Trùng v07r8 mọi số đo: code v0.8 không đổi kết quả | [json](ground-truth/sets/trend-labels-20261127/reports/bt-66k-v08-base2.json) |
| 01/12/2026 | `bt-66k-v08-notx-r2` | như base2, recipe `v3-notx` (bỏ transcript) | 63,64 | 4/14 | **0,8324** | 4/14 | ARI +0,078 nhưng 4 trend ngoài bộ nhãn; luật từ chối. Tốn 2,6M input token LLM | [json](ground-truth/sets/trend-labels-20261127/reports/bt-66k-v08-notx-r2.json) |
| 01/12/2026 | `bt-66k-v08-episode` | như base2; TrendScore theo cả đợt, bằng chứng trend lấy từ bài của đợt | **69,09** | 6/14 | **0,8659** | 1/12 | Cụm khác base2 vì REPROCESS đổi text v3 của 103 bài (xem dưới); đây là mốc `v3` mới. Tốn 2,61M input token LLM | [json](ground-truth/sets/trend-labels-20261127/reports/bt-66k-v08-episode.json) |
| 03/12/2026 | `bt-66k-v09-valley-carve` | như episode; `clustering_method=valley_carve`, `min_topic_share=0,25`, `join_cos=0,55`, `join_lex_cos=0,30`, `drop_remnant=15` (ADR-0042) | **78,18** | 6/14 | **0,8690** | 6/22 | **Vượt mốc +9,09 điểm %** (39,6 phút); ECCO `0,861/0,711/1` mở đúng `03/11 05:00Z` (*"ECCO Việt Nam giải thể nhà máy Bàu Bàng"*); cả 6 "FP" đều là sự kiện thật ngoài bộ 14 nhãn (Learjet 60, Harry Kane QBV, Trúc Nhân, HIEUTHUHAI, vụ cây xăng, chip VGC v1.0). Tốn 3,01M + 0,28M input token LLM | [json](ground-truth/sets/trend-labels-20261127/reports/bt-66k-v09-valley-carve.json), [báo cáo](lab/reports/topic-trend-research/REPORT.md) |

- Ba series đầu không tốn token LLM, vì mọi lượt phân tích đều trúng `llm_analysis_cache`.
- `bt-66k-v08-notx-r2` tốn 2,60M input và 0,31M output token (563 lượt phân tích topic, 52 lượt phân tích trend). Đổi recipe làm thành viên topic thay đổi, nên bằng chứng gửi LLM khác và cache trượt.
- **REPROCESS làm lệch mốc.** Lần REPROCESS trước `bt-66k-v08-notx-r2` (để điền `parts`) cũng làm text `v3` của 103 bài khác trước. `bt-66k-v08-base2` dùng lại cả 21.145 vector, còn `bt-66k-v08-episode` phải tạo 103 vector mới ở 35 run. UMAP nhạy với vài điểm, nên cụm khác hẳn (run cuối 47 cụm so với 43) và cache phân tích topic trượt.
  - Vì vậy `bt-66k-v08-notx-r2` phải so với `bt-66k-v08-episode` (cùng dữ liệu sau REPROCESS), không với base2: `v3` đạt 69,09% / ARI 0,866, `v3-notx` đạt 63,64% / ARI 0,832. **Bỏ transcript tệ hơn**, càng củng cố quyết định giữ `v3`.
  - TrendScore và bằng chứng không ảnh hưởng gom cụm hay phát hiện, nên mức tăng 63,64 → 69,09% là do dữ liệu, không do thay đổi của series này.
- `bt-66k-v08-episode` kiểm thay đổi của PR TrendScore theo đợt:
  - Tên trend cụ thể hơn: "Bắt Lữ Văn Toàn, truy tìm phạm nhân cuối cùng ở Khánh Hòa", "Đoàn Lê Anh Đức vô địch Olympia 2026".
  - Trend Learjet giữ điểm 82 dù cửa sổ cuối không còn bài; chỉ mở 1 trend Learjet.
  - Trend mở ngay đầu dữ liệu (iPhone Duo, 22/10) không có điểm vì trước đợt chưa có cửa sổ nào để làm mức nền.
  - Phát lại cách chọn bằng chứng mới trên run mở trend ECCO của notx-r2 (không gọi LLM): số bài nhắc ECCO trong 10 bài bằng chứng tăng từ 1 lên 5.
- `bt-66k-v08-notx` (lần chạy đầu) không có trong bảng: document local chưa có `parts`, nên 59 run chọn 0 bài mà vẫn báo COMPLETED. Lỗi này đã sửa thành lỗi `DOCUMENTS_MISSING_PARTS` (PR #113).

## Lab v0.8 (nội dung embed, giảm chiều, burst pass)

Chi tiết và kết luận: [lab/reports/v08-content/REPORT.md](lab/reports/v08-content/REPORT.md).

| Ngày | Thí nghiệm | Khác mốc | % kỳ vọng đạt | Nhãn đạt đủ | ARI | NMI | Report |
|---|---|---|---|---|---|---|---|
| 30/11/2026 | `v08-content-v3` | mốc: recipe `v3`, UMAP 5, guard 30, join 0,5/0,4 | 76,19 | 4/14 | 0,8604 | 0,8693 | [json](lab/runs/v08-content-v3/trend-report.json) |
| 30/11/2026 | `v08-content-v3-notx` | bỏ transcript | 78,57 | 6/14 | 0,8960 | 0,8802 | [json](lab/runs/v08-content-v3-notx/trend-report.json) |
| 30/11/2026 | `v08-content-v3-noocr` | bỏ OCR | 73,81 | 4/14 | 0,8687 | 0,8595 | [json](lab/runs/v08-content-v3-noocr/trend-report.json) |
| 30/11/2026 | `v08-content-title-text` | chỉ title, text, tags | 76,19 | 4/14 | 0,8835 | 0,8774 | [json](lab/runs/v08-content-title-text/trend-report.json) |
| 30/11/2026 | `v08-content-title` | chỉ title | 61,90 | 3/14 | 0,7285 | 0,8168 | [json](lab/runs/v08-content-title/trend-report.json) |
| 30/11/2026 | `v08-content-v3-gated-p90` | cổng cosine τ 0,926 cho transcript/OCR | 76,19 | 6/14 | 0,8667 | 0,8609 | [json](lab/runs/v08-content-v3-gated-p90/trend-report.json) |
| 30/11/2026 | `v08-content-v3-gated-p95` | cổng cosine τ 0,947 | 76,19 | 4/14 | 0,8620 | 0,8627 | [json](lab/runs/v08-content-v3-gated-p95/trend-report.json) |
| 30/11/2026 | `v08-dim-umap10` | UMAP 10 chiều | 78,57 | 5/14 | 0,8481 | 0,8660 | [json](lab/runs/v08-dim-umap10/trend-report.json) |
| 30/11/2026 | `v08-dim-umap20` | UMAP 20 chiều | 78,57 | 5/14 | 0,8424 | 0,8679 | [json](lab/runs/v08-dim-umap20/trend-report.json) |
| 30/11/2026 | `v08-dim-umap50` | UMAP 50 chiều | 76,19 | 4/14 | 0,8423 | 0,8628 | [json](lab/runs/v08-dim-umap50/trend-report.json) |
| 30/11/2026 | `v08-dim-pca50` | PCA 50 chiều | 52,38 | 0/14 | 0,0311 | 0,2800 | [json](lab/runs/v08-dim-pca50/trend-report.json) |
| 30/11/2026 | `v08-dim-none` | không giảm chiều (HDBSCAN trên 1024 chiều) | 0 | 0/14 | – | – | Khoảng 1 giờ cho 3 seed, không ra cụm; report không có run |
| 01/12/2026 | `v08-burst-a005` | burst bật, α 0,005 | 73,81 | 3/14 | 0,8585 | 0,8679 | [json](lab/runs/v08-burst-a005/trend-report.json) |
| 01/12/2026 | `v08-burst-a01` | burst bật, α 0,01 | 73,81 | 3/14 | 0,8526 | 0,8698 | [json](lab/runs/v08-burst-a01/trend-report.json) |
| 01/12/2026 | `v08-burst-a02` | burst bật, α 0,02 | 73,81 | 3/14 | 0,8526 | 0,8698 | [json](lab/runs/v08-burst-a02/trend-report.json) |
| 01/12/2026 | `v08-burst2-a01` | burst bật (luật tách khỏi cụm cha), α 0,01 | 73,81 | 3/14 | 0,8525 | 0,8695 | [json](lab/runs/v08-burst2-a01/trend-report.json) |

## Gom cụm hai tầng (plan v0.9 3.6.4)

Chi tiết và kết luận: [lab/reports/two-stage-clustering/REPORT.md](lab/reports/two-stage-clustering/REPORT.md). Trung bình 3 seed trên run cuối của `bt-66k-v08-episode`; không có NMI, có ARI so với gom cụm đầy đủ cùng seed. Kết luận: không biến thể nào đạt luật. `k3000-day-posts` ngang `full` trong nhiễu seed; hai tầng chỉ có lợi từ khoảng 150k bài mỗi cửa sổ (`full` OOM ở 300k, hai tầng chạy tới 500k). Tạm gác ngày 02/12/2026, không đưa vào pipeline.

| Ngày | Thí nghiệm | Khác mốc | % kỳ vọng đạt | Nhãn đạt đủ | ARI | ARI vs full | Nhãn tụt | Report |
|---|---|---|---|---|---|---|---|---|
| 02/12/2026 | `full` | mốc: gom cụm đầy đủ, config `bt-66k-v08-episode` | 76,19 | 4/14 | 0,8757 | 1,000 | – | [json](two-stage-clustering/results/quality.json) |
| 02/12/2026 | `sample30` | fit trên mẫu 30% (3.6.3) | 70,64 | 5/14 | 0,8482 | 0,501 | california_fitness | [json](two-stage-clustering/results/quality.json) |
| 02/12/2026 | `k3000-day-posts` | hai tầng, k 3000, partition ngày, trọng số posts | 74,60 | 5/14 | 0,8400 | 0,462 | halloween | [json](two-stage-clustering/results/quality.json) |
| 02/12/2026 | `k10000-day-posts` | hai tầng, k 10000, partition ngày, posts | 72,22 | 4,33/14 | 0,8024 | 0,457 | olympia | [json](two-stage-clustering/results/quality.json) |
| 02/12/2026 | `k10000-random-posts` | hai tầng, k 10000, partition ngẫu nhiên, posts | 73,81 | 3,67/14 | 0,8016 | 0,484 | california_fitness, olympia | [json](two-stage-clustering/results/quality.json) |
| 02/12/2026 | `k1000-day-posts` | hai tầng, k 1000, partition ngày, posts | 66,67 | 3,67/14 | 0,5933 | 0,363 | 3 nhãn | [json](two-stage-clustering/results/quality.json) |
| 02/12/2026 | `k3000-day-repeat` | hai tầng, k 3000, partition ngày, lặp centroid | 42,06 | 0/14 | 0,1719 | 0,046 | 4 nhãn | [json](two-stage-clustering/results/quality.json) |

## Gom cụm theo ngày (UMAP + HDBSCAN từng ngày, nối cụm qua ngày)

Chi tiết và kết luận: [lab/reports/daily-hdbscan/REPORT.md](lab/reports/daily-hdbscan/REPORT.md). Trung bình 3 seed trên cùng cửa sổ với lab hai tầng (run cuối của `bt-66k-v08-episode`); nối cụm bằng cosine đã center. Kết luận: ECCO và Learjet vẫn không có cụm riêng (độ thuần lên khoảng 0,44 / 0,37 so với 0,14 / 0,03 của `full`). `d30-cc0.85-asg` đạt luật, thêm `us_midterms` và `france_unrest` đạt đủ ở 3/3 seed. Chi phí đo trên dữ liệu thật 19.276 và 33.652 bài (series chỉ có vector cho 33.652 bài, không đủ 66k): tầng A chậm hơn `full` 1,5–1,8 lần, ít RAM hơn khoảng 260 MB; nối bằng cosine khoảng 2 s. Tạm gác ngày 02/12/2026, không đưa vào pipeline.

| Ngày | Thí nghiệm | Khác mốc | % kỳ vọng đạt | Nhãn đạt đủ | ARI | ARI vs full | Nhãn tụt | Report |
|---|---|---|---|---|---|---|---|---|
| 02/12/2026 | `full` | mốc: gom cụm đầy đủ, config `bt-66k-v08-episode` | 76,19 | 4/14 | 0,8757 | 1,000 | – | [json](daily-hdbscan/results/quality.json) |
| 02/12/2026 | `d30-cc0.85-asg` | theo ngày mcs 30, nối cosine center ≥ 0,85, gán outlier ≥ 0,55 | 76,98 | 6/14 | 0,8517 | 0,508 | – | [json](daily-hdbscan/results/quality.json) |
| 02/12/2026 | `d15-cc0.85-asg` | theo ngày mcs 15, nối ≥ 0,85, gán outlier | 76,19 | 6,33/14 | 0,8703 | 0,523 | – | [json](daily-hdbscan/results/quality.json) |
| 02/12/2026 | `d30-cc0.9-asg` | theo ngày mcs 30, nối ≥ 0,9, gán outlier | 72,22 | 6/14 | 0,8408 | 0,508 | – | [json](daily-hdbscan/results/quality.json) |
| 02/12/2026 | `d30-hdb-asg` | theo ngày mcs 30, HDBSCAN trên centroid, gán outlier | 72,22 | 5/14 | 0,8794 | 0,518 | – | [json](daily-hdbscan/results/quality.json) |
| 02/12/2026 | `d15-hdb-asg` | theo ngày mcs 15, HDBSCAN trên centroid | 73,81 | 5,33/14 | 0,8331 | 0,513 | halloween, olympia | [json](daily-hdbscan/results/quality.json) |
| 02/12/2026 | `d50-cc0.85-asg` | theo ngày mcs 50, nối ≥ 0,85 | 65,87 | 4,67/14 | 0,7943 | 0,473 | california_fitness | [json](daily-hdbscan/results/quality.json) |

## Tỷ lệ tuân thủ lược đồ JSON (plan v0.9 P2)

Script và cách đọc: [structured-output/README.md](structured-output/README.md). Không chấm bằng bộ nhãn; đếm mọi lời gọi LLM thật tới API (bỏ cache hit) theo lịch sử `topic_analyses`/`trend_analyses`. Kết luận: 0 REFUSED, 0 INCOMPLETE ở mọi lời gọi, model `gpt-6-luna`, prompt `topic-analysis-v5`, `trend-analysis-v3`. Chấm keyword chưa có lời gọi nào để đếm.

| Ngày | Tập | Lời gọi | Gọi API | OK | REFUSED | INCOMPLETE | Tỷ lệ OK | Report |
|---|---|---|---|---|---|---|---|---|
| 02/12/2026 | local, mọi series | ANALYZE_TOPICS Responses / Decisions coherence / scope | 4.888 mỗi loại | 4.888 | 0 | 0 | 100% | [json](structured-output/results/local.json) |
| 02/12/2026 | local, mọi series | ANALYZE_TRENDS Responses / Decisions sentiment / risk | 151 mỗi loại | 151 | 0 | 0 | 100% | [json](structured-output/results/local.json) |
| 02/12/2026 | local, `bt-66k-v08-episode` | ANALYZE_TOPICS / ANALYZE_TRENDS | 557 / 50 | 557 / 50 | 0 | 0 | 100% | [json](structured-output/results/local.json) |
| 02/12/2026 | homeserver live (v0.8.1, 41 run) | ANALYZE_TOPICS | 96 | 96 | 0 | 0 | 100% | [json](structured-output/results/homeserver.json) |

## Merge guard theo trend (plan v0.9 3.5)

Replay MATCH_TOPICS ở mức từng bài trên cụm đã lưu của `bt-66k-v08-notx-r2`, không gọi LLM; baseline replay khớp 99,21% assignment đã lưu. Trend mở lấy từ series gốc nên không đo phát hiện trend và dương tính giả. Chi tiết ở [topic-rematch](topic-rematch/README.md).

| Ngày | Cấu hình | Lượt trend mồ côi / 122 | % kỳ vọng đạt (42) | ARI | Ghi chú | Report |
|---|---|---|---|---|---|---|
| 02/12/2026 | baseline (guard 30 bài / 0,3) | 10 | 71,43% | 0,8339 | | [json](topic-rematch/results/bt-66k-v08-notx-r2.json) |
| 02/12/2026 | A: `topic_guard_min_share` 0,2 | 10 | 71,43% | 0,8357 | không cứu trend nào | [json](topic-rematch/results/bt-66k-v08-notx-r2.json) |
| 02/12/2026 | C: `topic_guard_trend_min_items` 10 | 2 | 71,43% | 0,8359 | `a2` purity −0,05, `laos` coverage −0,04, không tiêu chí nào trượt | [json](topic-rematch/results/bt-66k-v08-notx-r2.json) |
| 02/12/2026 | C: `topic_guard_trend_min_items` 20 | 6 | 71,43% | 0,8357 | | [json](topic-rematch/results/bt-66k-v08-notx-r2.json) |

## Chất lượng analysis (plan v0.9 3.4)

Script, cách đọc và chi tiết: [analysis-judge/README.md](analysis-judge/README.md). Check tất định theo reference card của 14 trend (card còn là nháp chờ Kiệt duyệt), chưa có điểm judge.

| Ngày | Tập | Prompt | Output | Title có thực thể chính | Đủ thực thể | Title 8–20 âm tiết | Report |
|---|---|---|---|---|---|---|---|
| 02/12/2026 | analysis đã lưu của 3 series v0.8 | `topic-analysis-v5` | 261 topic (35 có card) | 35/35 | 33/35 | 228/261 | [json](analysis-judge/results/checks-stored-topic-v5-trend-v3.json) |
| 02/12/2026 | analysis đã lưu của 3 series v0.8 | `trend-analysis-v3` | 38 trend (33 có card) | 29/33 | 26/33 | 33/38 | [json](analysis-judge/results/checks-stored-topic-v5-trend-v3.json) |
| 02/12/2026 | replay trên dump 3 series (bên A) | `topic-analysis-v6` | 86 topic (35 có card) | 35/35 | 33/35 | 70/86 | [json](analysis-judge/results/checks-replay-topic-v6-trend-v4.json) |
| 02/12/2026 | replay trên dump 3 series (bên A), chế độ đặt tên | `trend-analysis-v4` | 38 trend (33 có card) | 29/33 | 22/33 | 37/38 | [json](analysis-judge/results/checks-replay-topic-v6-trend-v4.json) |

| 02/12/2026 | replay trên dump 3 series (bên B, âm tính) | `topic-analysis-v7` | 86 topic (35 có card) | 34/35 | 33/35 | 81/86 | [json](analysis-judge/results/checks-replay-topic-v7-trend-v5.json) |
| 02/12/2026 | replay trên dump 3 series (bên B, âm tính), chế độ đặt tên | `trend-analysis-v5` | 38 trend (33 có card) | 22/33 | 19/33 | 38/38 | [json](analysis-judge/results/checks-replay-topic-v7-trend-v5.json) |

Hàng đã lưu và hàng replay khác evidence, không so trực tiếp. Topic chỉ chấm theo card khi nhãn đa số trùng nhãn tracked (xem README).

## Sự kiện nhỏ bị gộp: ca ECCO (plan v0.9 3.4, 3.5)

Chi tiết và kết luận: [lab/reports/ecco-small-events/REPORT.md](lab/reports/ecco-small-events/REPORT.md). Chuỗi lab 9 run (02/11 05:00 → 04/11 05:00 UTC), seed 42, base `01a21817` + recipe `v3`, không phát hiện trend (42 tiêu chí). Kết luận: burst pass làm tệ hơn; `min_cluster_size` 50 cho ECCO cụm riêng mà giữ trend lớn. Chuỗi đầy đủ 3 seed (bảng dưới): mcs 50 không qua luật chọn.

| Ngày | Thí nghiệm | Khác mốc | % kỳ vọng đạt | Nhãn đạt đủ | ARI | ECCO purity | Report |
|---|---|---|---|---|---|---|---|
| 02/12/2026 | `ecco-base` | mốc: mcs 100, burst tắt | 69,05 | 4/14 | 0,860 | 0,10 | [json](lab/runs/ecco-base/trend-report.json) |
| 02/12/2026 | `ecco-burst48` | burst, cửa sổ 48h, α 0,005 | 57,14 | 2/14 | 0,719 | 0,06 | [json](lab/runs/ecco-burst48/trend-report.json) |
| 02/12/2026 | `ecco-burst24` | burst, cửa sổ 24h, α 0,005 | 61,90 | 2/14 | 0,649 | 0,50 | [json](lab/runs/ecco-burst24/trend-report.json) |
| 02/12/2026 | `ecco-mcs50` | mcs 50 | 73,81 | 5/14 | 0,858 | 0,42 | [json](lab/runs/ecco-mcs50/trend-report.json) |
| 02/12/2026 | `ecco-mcs30` | mcs 30 | 71,43 | 4/14 | 0,773 | 0,44 | [json](lab/runs/ecco-mcs30/trend-report.json) |

Chuỗi đầy đủ (59 run, 20/10 17:00 → 04/11 05:00 UTC), 3 seed, có phát hiện trend không LLM (55 tiêu chí). Trung bình 3 seed; dương tính giả là tổng mỗi seed.

| Ngày | Thí nghiệm | Khác mốc | % kỳ vọng đạt | ARI | Dương tính giả | ECCO purity | Report |
|---|---|---|---|---|---|---|---|
| 02/12/2026 | `mcs100-s42/43/44` | mốc | 66,66 | 0,61–0,71 | 10 / 11 / 10 | 0,02–0,03 | [s42](lab/runs/mcs100-s42/trend-report-detect.json) |
| 02/12/2026 | `mcs75-s42/43/44` | mcs 75 | 64,85 | 0,59–0,72 | 12 / 16 / 12 | 0,02–0,10 | [s42](lab/runs/mcs75-s42/trend-report-detect.json) |
| 02/12/2026 | `mcs60-s42/43/44` | mcs 60 | 62,43 | 0,65–0,71 | 14 / 15 / 17 | 0,37–0,43 | [s42](lab/runs/mcs60-s42/trend-report-detect.json) |
| 02/12/2026 | `mcs50-s42/43/44` | mcs 50 | 69,09 | 0,61–0,69 | 19 / 20 / 17 | 0,37–0,43 | [s42](lab/runs/mcs50-s42/trend-report-detect.json) |

Không cấu hình nào qua luật X = 5, Y = 2. mcs 50 tách ECCO và Quán Nhà Haha ổn định qua 3 seed nhưng dương tính giả tăng và ECCO không được phát hiện sớm hơn.

Khối lượng phẳng (bài nền chặn 900/ngày, giữ mọi bài trend; lab đã khôi phục), cùng chuỗi đầy đủ, 3 seed:

| Ngày | Thí nghiệm | Khác mốc | % kỳ vọng đạt | ARI | Dương tính giả | ECCO purity | Report |
|---|---|---|---|---|---|---|---|
| 02/12/2026 | `flat-mcs100-s42/43/44` | khối lượng phẳng, mcs 100 | 70,91 | 0,67–0,75 | 3 / 5 / 3 | 0,02–0,12 | [s42](lab/runs/flat-mcs100-s42/trend-report-detect.json) |
| 02/12/2026 | `flat-mcs50-s42/43/44` | khối lượng phẳng, mcs 50 | 74,55 | 0,63–0,70 | 7 / 6 / 5 | 0,03 | [s42](lab/runs/flat-mcs50-s42/trend-report-detect.json) |

Ở mcs 50 khối lượng phẳng, HDBSCAN tách ECCO (cụm 33/64, 39/71) nhưng MATCH nhập lại topic cũ. Chi tiết ở mục 6 của báo cáo.

Chạy lại MATCH trên cụm `flat-mcs50` (42 tiêu chí, không phát hiện; [json](lab/runs/rematch-flat-mcs50.json)): đã lưu 79,36%, như deploy 77,78%, join 0,9 80,16%, cos 0,6 80,16%, không nhập 80,95%. Bỏ nhập cho ECCO topic riêng mỗi run nhưng cụm ECCO nối tiếp ID của topic lao động (20/173 bài chung), BIGBANG vỡ, ARI giảm khoảng 0,15. Chi tiết ở mục 7 của báo cáo.

Luật nối hai chiều (cụm phải giữ ít nhất τ phần topic cũ mới được nối tiếp; [json](lab/runs/rematch-two-sided-flat-mcs50.json)), `flat-mcs50`, 42 tiêu chí: τ 0 (deploy) 77,78%, τ 0,2 77,78%, τ 0,3 75,40%, τ 0,5 69,84%. ECCO không còn cướp ID topic lao động nhưng đổi ID mỗi run rồi bị nhập lại; BIGBANG coverage tụt xuống 0,09–0,27. Dừng theo luật ngắt mạch (2 hướng MATCH không đạt). Chi tiết ở mục 8.

## Gom cụm đa tỷ lệ: Two-Scale Density-Valley Graph Clustering + SmartMatch

Chi tiết, phân tích âm tính (Waves 1–4) và kế hoạch tích hợp ADR-0042: [lab/reports/topic-trend-research/REPORT.md](lab/reports/topic-trend-research/REPORT.md), mục tiêu nghiệm thu: [GOAL.md](lab/reports/topic-trend-research/GOAL.md). Chạy offline trong Docker `thesis-processor:v09-groups` (không gọi LLM, không cài package mới, khớp 100% báo cáo Mongo ở cả `flat-mcs100` và `flat-mcs50`). Trung bình 3 seed (`42 / 43 / 44`), đủ 59 run (`20/10 17:00 → 04/11 05:00 UTC`), 55 tiêu chí.

Kết luận: **`VC-coh58-hardT25` đạt 10/10 tiêu chí lab của `GOAL.md`** (vượt mốc stretch `≥ 82%`). Bỏ UMAP 5D chuyển sang đồ thị lai chính xác **1024-D Window-Centered Cosine + Sparse TF-IDF (`keyword_tokens`) SNN**, kết hợp **Two-Scale Density-Valley Carving** (Louvain thô `0,8` bảo vệ 7 nhãn lớn `frag=1` + CPM cục bộ `0,02` chỉ đục sự kiện con qua thung lũng conductance `≤ 0,070`, cohesion `≥ 0,81`) và 2 điều chỉnh `MATCH_TOPICS` (`min_topic_share=0,25`, lexical split-join `0,55/0,30`). Không đổi schema DB/Dashboard. Trên container giới hạn `--cpus=4 --memory=3g`, cửa sổ lớn nhất `19.904` bài chạy cold-start **`28,12s`**, RAM đỉnh **`826 MB` RSS** (`960 MB` cgroup peak). Chờ Kiệt duyệt tích hợp + chạy 1 series xác nhận cuối có LLM (~2,7–3,0M input token).

| Ngày | Thí nghiệm | Khác mốc | % kỳ vọng đạt | Nhãn đạt đủ | ARI | Dương tính giả | 7 nhãn nhỏ purity | ECCO purity | Lượt LLM (59 run) | Report |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| 03/12/2026 | `flat-mcs100` | mốc phẳng (UMAP + HDBSCAN 100) | 70,91 | 3,67/14 | 0,7055 | 3,67 `[3,5,3]` | 0,3/7 | 0,073 | 472,3 | [json](lab/reports/topic-trend-research/results/flat_exact_3seeds.json) |
| 03/12/2026 | `flat-mcs50` | phẳng, mcs 50 | 74,55 | 4,33/14 | 0,6721 | 6,00 `[7,6,5]` | 0,7/7 | 0,030 | 722,7 | [json](lab/reports/topic-trend-research/results/flat_exact_3seeds.json) |
| 03/12/2026 | `ABL-coarse-only-stdM` | bỏ UMAP, Louvain thô lai, bỏ Carving & SmartMatch | 75,76 | 6,00/14 | 0,8742 | 6,67 `[5,8,7]` | 1,7/7 | 0,187 | 513,0 | [json](lab/reports/topic-trend-research/results/flat_exact_3seeds.json) |
| 03/12/2026 | `ABL-vc-stdM` | + Density-Valley Carving (`coh 0,58`), giữ `MATCH` cũ | 82,42 | 6,67/14 | 0,8674 | 2,67 `[2,3,3]` | 5,0/7 | 0,876 | 503,0 | [json](lab/reports/topic-trend-research/results/flat_exact_3seeds.json) |
| 03/12/2026 | `ABL-emb-only` | đủ Carving + SmartMatch, bỏ TF-IDF (`w_lex=0`) | 83,03 | 7,33/14 | 0,8596 | 4,33 `[4,4,5]` | 4,3/7 | 0,817 | 534,0 | [json](lab/reports/topic-trend-research/results/flat_exact_3seeds.json) |
| 03/12/2026 | **`VC-coh58-hardT25`** | **Hybrid SNN + Valley Carving + SmartMatch (chính xác toàn ma trận)** | **84,24** | **7,33/14** | **0,8670** | **2,67 `[2,3,3]`** | **6,0/7** | **0,876** | **546,3** (`1,16×`) | [json](lab/reports/topic-trend-research/results/flat_exact_3seeds.json), [báo cáo](lab/reports/topic-trend-research/REPORT.md) |
| 03/12/2026 | `full-VC-coh58-hardT25` | tập 34k đầy đủ không giảm mẫu (Learjet 1 trend / 3/3 seed, 0 orphan) | **78,18** | **6,00/14** | **0,8694** | 20,00 `[18,23,19]` | 3,7/7 | 0,652 | 750,0 (`-16%` vs mcs50) | [json](lab/reports/topic-trend-research/results/full_corpus_3seeds.json), [bench](lab/reports/topic-trend-research/results/homeserver_benchmark.json) |

## Ngưỡng kích thước topic của valley_carve (plan v0.9.7 3.7)

Replay offline đường production ADR-0048 (đồ thị cache → carve → gộp fragment → `min_topic_size`) với simulator SmartMatch/trend cố định, không LLM. Trung bình 3 seed, 59 run.

| Ngày | Bộ | min_topic_size | % kỳ vọng | Nhãn đạt đủ | ARI | Trend | Dương tính giả | Cụm/run | Ghi chú | Report |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| 06/12/2026 | flat | 18 (mặc định) | 84,24 | 7,33 | 0,8782 | 17,0 | 2,67 | 30,9 | khớp subtrend-dedup | [báo cáo](lab/reports/min-topic-size/REPORT.md) |
| 06/12/2026 | flat | 30 | 82,43 | 6,33 | 0,8710 | 17,0 | 2,67 | 27,5 | laos_na_visit hụt coverage | [json](lab/reports/min-topic-size/results.json) |
| 06/12/2026 | flat | 40 | 80,61 | 6,00 | 0,8631 | 16,0 | 2,67 | 24,1 | mất trend riêng ECCO (3/3 seed) | [json](lab/reports/min-topic-size/results.json) |
| 06/12/2026 | flat | 50 | 75,15 | 6,00 | 0,8580 | 15,7 | 2,33 | 22,2 | ECCO coverage 0,95 → 0,05 | [json](lab/reports/min-topic-size/results.json) |
| 06/12/2026 | full | 18 (mặc định) | 78,18 | 6,00 | 0,8837 | 37,0 | 20,0 | 38,6 | | [json](lab/reports/min-topic-size/results.json) |
| 06/12/2026 | full | 30 | 77,58 | 6,00 | 0,8784 | 36,3 | 19,3 | 33,0 | ECCO mở trễ 6 giờ | [json](lab/reports/min-topic-size/results.json) |
| 06/12/2026 | full | 40 | 75,76 | 6,00 | 0,8698 | 33,0 | 16,0 | 28,7 | Binance trễ 6 giờ, Olympia trễ ~7 ngày | [json](lab/reports/min-topic-size/results.json) |
| 06/12/2026 | full | 50 | 72,73 | 6,00 | 0,8658 | 31,0 | 15,0 | 26,1 | mất Halloween (3/3 seed) | [json](lab/reports/min-topic-size/results.json) |

## Danh tính topic khi tách cụm và topic trùng (plan v0.9.1 3.7)

Replay matcher từng run trên lịch sử đã lưu, không LLM. Không chạy lại series, nên không có % kỳ vọng hay ARI mới. Cột "Đổi" đếm số cụm mà quyết định match bị đổi.

| Ngày | Thí nghiệm | Bộ | Đổi | Chạm nhãn | Ghi chú | Report |
|---|---|---|---|---|---|---|
| 05/12/2026 | anchor, chênh lệch tối thiểu 1 | v7-v5 | 19/2.233 | Shark Bình (sai) | nhiễu do sample ngẫu nhiên; bỏ | [báo cáo](topic-identity-anchors/REPORT.md) |
| 05/12/2026 | **anchor ≥ 2× và hơn ≥ 3** | prod 13 run / v7-v5 / valley-carve | **2/356 · 2/2.233 · 2/2.296** | không | prod: Thân Nhơn giữ `c0f6ee9f`, đúng ca lỗi | [báo cáo](topic-identity-anchors/REPORT.md) |
| 05/12/2026 | **absorbed share ≥ 0,5 + cos ≥ 0,93** | prod / v7-v5 | **16 lượt (9 topic) · 38 lượt (18 topic)** | n/a | có Shark Thủy, Quán Nhà Haha; chỉ xét share thì 58/182 lượt, ẩn nhầm sự kiện nhỏ | [báo cáo](topic-identity-anchors/REPORT.md) |

## Đặt tên trend theo topic (plan v0.9.1 3.17)

Đổi tên 145 topic và 19 trend của `bt-66k-v09-prompt-v7-v5` bằng prompt mới, chỉ đọc Mongo. Không chấm bằng bộ nhãn; cột "Vi phạm" là tỷ lệ tên sai quy tắc máy kiểm được (`naming_rules`).

| Ngày | Thí nghiệm | Bộ | Vi phạm v7 → mới | Token | Ghi chú | Report |
|---|---|---|---|---|---|---|
| 05/12/2026 | `topic-analysis-v8` (quy tắc + few-shot), `trend-analysis-v7` (`development` thay `title`) | v7-v5, 145 topic / 19 trend | **66% → 12%** (EVENT 36% → 13%, GENERAL 89% → 11%) | 457K in / 75K out | tên topic chạy theo diễn biến mới nhất (iPhone Duo, Binance); chọn A: trend khóa tên lúc đặt (`name_locked_run_id`) | [báo cáo](naming-style/REPORT.md) |

## Trần tỷ lệ nguồn ở SELECT_DOCUMENTS (ADR-0045)

Lab replay 50 run của `bt-66k-v09-prompt-v7-v5` (mốc `sc-base`), không LLM, 42 tiêu chí. Bộ 66k có news 44%, prod 59%. Quyết định: bật trần 50% trên prod để cân bằng nguồn, chấp nhận điểm thấp hơn trên bộ nhãn lệch news.

| Ngày | Thí nghiệm | Khác mốc | % kỳ vọng đạt | Nhãn đạt đủ | ARI | Ghi chú | Report |
|---|---|---|---|---|---|---|---|
| 05/12/2026 | `sc-base` / `sc-base-s43` | không trần, seed 42 / 43 | 83,33 / 83,33 | 9/14 / 9/14 | 0,8929 / 0,8920 | biên nhiễu ±2 tiêu chí (`us_midterms`, `binance_hack`) | [báo cáo](source-share-cap/REPORT.md) |
| 05/12/2026 | `sc-cap35` / `sc-cap35-s43` | `source_max_share=0.35` | 78,57 / 76,19 | 8/14 / 9/14 | 0,8883 / 0,8811 | cắt 64k bài news+threads; `laos_na_visit` 0/3 cả 2 seed; điểm giảm vì bộ nhãn lệch news | [báo cáo](source-share-cap/REPORT.md) |
| 05/12/2026 | `sc-cap45b` | `source_max_share=0.45` | 88,10 | 9/14 | 0,8924 | chỉ cắt 643 bài ở 3/50 run; +4,8 điểm là nhiễu `us_midterms` | [báo cáo](source-share-cap/REPORT.md) |

## Scraper TikTok: CAPTCHA solver (05/12/2026)

| Ngày | Thí nghiệm | Kết quả | Report |
|---|---|---|---|
| 05/12 | Solver `local` không chạy với rotate v2 từ 04/12: layout render 3.9-5.8 s, code cũ chỉ dò một lần (~1.5 s). Sửa: settle 10 s, tìm cả iframe, đo layout đã định vị, diagnostic DOM | 3 probe homeserver (profile prod, chờ tay = 0): 3/3 challenge tự giải, 11/11 target, 78 item; local 3/3 target. Unit 188/188 | [tiktok-captcha-settle](tiktok-captcha-settle/REPORT.md) |

## Scraper News: chỉ gửi bài mới (26/12/2026)

| Ngày | Thí nghiệm | Kết quả | Report |
|---|---|---|---|
| 26/12 | Nhớ bài đã gửi theo dấu vân tay tiêu đề và nội dung | Phát lại 32 lượt thật: 105.191 xuống 5.961 bài (bớt 94,3%). Chạy thật 10 báo: 3.295, rồi 8, rồi 5 bài | [news-send-new-only](news-send-new-only/REPORT.md) |

## Hàng đợi cào: ngân sách YouTube và nhịp theo bài mới (plan v0.9.23 2.2)

| Ngày | Thay đổi | Kết quả | Report |
|---|---|---|---|
| 26/12/2026 | Từ khóa nghỉ riêng khi bị 429, tối đa 90 lượt tìm YouTube/ngày, kênh im lặng 2–3 ngày/lần, rải hẹn sau lượt chạy tay | Mô phỏng 7 ngày trên bài thật: lượt cào kênh −12 đến −28%, giữ 100% bài kênh; YouTube 47 lượt tìm/ngày thay vì chạm trần 100, bài từ khóa 95,1% → 97,8%. Chưa chạy thật | [queue-budget](queue-budget/REPORT.md) |
| 26/12/2026 | Facebook không đăng nhập: nhịp theo số bài nhìn thấy (2–48 giờ), tối đa 600 lượt/ngày | Mô phỏng 7 ngày, chung làn với Threads: bài sót 42,4% → 23,2%, lượt/ngày 430 → 541, Threads không đổi. Chưa chạy thật | [queue-budget mục 4](queue-budget/REPORT.md) |
| 26/12/2026 | TikTok: tìm nguyên nhân captcha dày, thêm biến chỉnh lô, thời gian gom và quãng nghỉ ở server | Captcha theo đồng hồ: 0/1.148 mục bị hỏi trong 10 phút sau lần trước, 93/100 mục khi đã quá. Lô dưới 15 mục 18,7 captcha/100 mục, chạy một mạch 2,1. Kênh hỏng không còn làm cả lô nghỉ 5–10 phút. Chạy thật nghỉ 10 giây: không đạt, captcha/100 mục 6,9 xuống 5,2 nhưng 429 từ 3 lên 6 và mục/giờ 79 xuống 65. Scraper giữ bài khi gặp 429 cộng nghỉ 20 giây: đạt, mục/giờ 79 lên 135, captcha/100 mục 6,9 xuống 4,7 (170 mục). Khoảng tự chỉnh của server thu còn 20–30 giây | [tiktok-fewer-challenges](tiktok-fewer-challenges/REPORT.md) |

## Lab 3.15: Seed-only so với Full và giả lập TTL keyword (plan v0.9 3.15)

Chi tiết và phân tích đầy đủ: [seed-vs-keyword/REPORT.md](seed-vs-keyword/REPORT.md), script: [seed-vs-keyword/run_lab.py](seed-vs-keyword/run_lab.py). Chạy offline read-only trên 59 cửa sổ của `bt-66k-v09-valley-carve` (`30.970` bài qua lọc: `19.332` seed + `11.638` chỉ từ keyword, 35 query), dùng đúng thuật toán mặc định v0.9 (`valley_carve` + `merge_repeated_story_fragments` + SmartMatch, seed 42), không gọi LLM (42 tiêu chí gom cụm trên 14 nhãn).

Kết luận: dữ liệu keyword giúp tăng mạnh chất lượng gom cụm và độ giàu topic (`69,05% → 88,10%`, ARI `0,6181 → 0,9492`, kể cả trên riêng tập bài seed giao nhau `69,05% → 76,19%`), nhưng chạy vô hạn (`full`) làm xói mòn **33,5%** lượt cụm tự nhiên (`23,0%` bị nuốt/pha loãng ≥2×, `10,5%` tan thành outlier) và tạo **20,3%** cụm thuần keyword (`≥80%` kw) mà không tăng thêm điểm % kỳ vọng nào so với `ttl_7d` (`88,10%`), thậm chí làm vỡ `binance_hack` (`3/3 → 2/3`) và giảm purity `ecco` (`0,80 → 0,71`). Kết quả củng cố trực tiếp thiết kế **3.13**: TTL mặc định `24h` (giữ `86,0%` cụm tự nhiên) kết hợp gia hạn hằng ngày qua cổng **`renewal_min_natural_items = 3`** (giữ `86%–100%` run đang sống của 12/14 nhãn trong khi chặn topic thuần keyword).

| Ngày | Kịch bản | Bài giữ lại (% kw) | % kỳ vọng (All) | ARI (All) | % kỳ vọng (Seed) | ARI (Seed) | Cụm tự nhiên giữ nguyên | Bị nuốt / Tan | Cụm ≥80% kw | Độ giàu TB 14 nhãn | Report |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 03/12/2026 | `seed_only` | 19.332 (0,0%) | 69,05 | 0,6181 | 69,05 | 0,6181 | 100,0% | 0,0% / 0,0% | 0,0% | 133,4 | [json](seed-vs-keyword/results.json) |
| 03/12/2026 | `ttl_24h` | 20.829 (7,2%) | 76,19 | 0,6641 | 73,81 | 0,6522 | **86,0%** | 5,5% / 8,6% | 6,7% | 133,0 | [json](seed-vs-keyword/results.json) |
| 03/12/2026 | `ttl_72h` | 21.914 (11,8%) | 80,95 | 0,8241 | 73,81 | 0,6688 | 80,0% | 11,0% / 9,0% | 8,5% | 166,2 | [json](seed-vs-keyword/results.json) |
| 03/12/2026 | `ttl_7d` | 25.506 (24,2%) | **88,10** | 0,9434 | **76,19** | 0,7304 | 72,5% | 19,1% / 8,5% | 16,4% | 256,5 | [json](seed-vs-keyword/results.json) |
| 03/12/2026 | `full` | 30.970 (37,6%) | 88,10 | **0,9492** | 76,19 | **0,7437** | 66,6% | 23,0% / 10,5% | 20,3% | 322,8 | [json](seed-vs-keyword/results.json), [báo cáo](seed-vs-keyword/REPORT.md) |

## Phân loại lĩnh vực topic (plan v0.9.1 3.13)

| Ngày | Thí nghiệm | Bộ | Kết quả | Token | Report |
|---|---|---|---|---|---|
| 06/12/2026 | Câu hỏi `domain` trong Decisions `topic-analysis-v9` (8 nhãn, 4 quy tắc) so với nhãn tay gán mù | 141 topic EVENT/GENERAL của v7-v5 | accuracy **91,5%** (không giao thoa 97,9%, giao thoa 78,3%); confidence ≥ 0,8 đúng 104/105; lỗi chủ yếu ECONOMY↔NEWS ở chính sách | 353k input | [báo cáo](topic-domain/REPORT.md) |
| 06/12/2026 | Backtest `bt-3d-v091-domain-sharecap-naming` (13 run, image `local-topic-domain-b8021ec`) để xem lĩnh vực, tên #165 và trần #164 trên dashboard | 3 ngày 01–04/11 | 111 topic, 13 trend; lĩnh vực đủ cho 105/105 topic không NOISE; 8/105 tên vi phạm quy tắc; trần 50% không cắt (news 42,8%) | 1,56M input | [báo cáo](topic-domain/REPORT.md#backtest-xem-trên-dashboard) |
| 06/12/2026 | Backtest `bt-3d-v091-namelock-events` (13 run, image `local-story-events-f798067`): khóa tên topic khi mở trend và `new_events` có ngày (`trend-analysis-v8`, plan 3.18) | 3 ngày 01–04/11 | tên trend = tên topic **13/13** (trước 11/13); 13 lần khóa; 1–7 sự kiện mỗi trend, không thấy câu lặp | khoảng 135k input | [báo cáo](story-events/REPORT.md) |

## Pipeline lấy topic làm trung tâm (24/12/2026)

Chấm bằng `benchmark-66k-v2`. Chi tiết: [REPORT.md](pipeline-overhaul/REPORT.md).

| Chuỗi | Run | LLM | Kỳ vọng đạt | Trend sai | ARI | Kết luận |
|---|---:|---|---:|---:|---:|---|
| `overhaul-b-nollm` | 59 | tắt | 47/71 | 49/84 | 0,649 | Không có LLM thì không loại được chủ đề thường trực |
| `overhaul-c-qwen` | 59 | Qwen | 43/66 | 0/10 | 0,478 | Không đạt mục tiêu 75,4%; Qwen loại nhầm nhiều chuyện thật |
| `overhaul-a-openai` | 8 | `gpt-6-luna` | 46/68 | 0/9 | 0,648 | Hơn Qwen trên cùng 8 run |
| `overhaul-a2-qwen` | 8 | Qwen | 39/65 | 0/6 | 0,496 | Để so với A |
| `overhaul-e-prod` | 10/28 | `gpt-6-luna` | – | – | – | Dữ liệu prod, đọc tay: 26 trend đều thật, 4 bản trùng |
| **`overhaul2-c-gemma`** | 59 | Gemma 4 31B | **53/70** | 3/15 | **0,813** | Đạt mục tiêu; 11/12 sự kiện lớn, sót Halloween. Đổi cả model lẫn luật (`REVIEW_TOPICS`). [Kết quả](../docs/pipeline-overhaul-1/goal-2-report.md) |
| **`overhaul2-d-occasion`** | 55/59 | Gemma 4 31B | 52/69 | 0/14 | 0,859 | Thêm luật "dịp có tên", giữ luật. Halloween 6/6; cùng 54 run thì chuỗi cũ 50/68. Dừng sớm vì chạm trần tiền. Binance bị gỡ và tạo lại 3 lần, Harry Kane lẫn tin bóng đá mở trend. [Kết quả](../docs/pipeline-overhaul-1/goal-2-report.md#bổ-sung-luật-dịp-có-tên) |
| **`overhaul3-gemma`** | 59 | Gemma 4 31B | **55/70** | 2/13 | 0,849 | Soát mọi topic mỗi run, đạt mới mở trend, nhớ topic đã gỡ 7 ngày. 11/12 sự kiện lớn, một trend Binance, sót trốn trại A2. [Kết quả](../docs/pipeline-overhaul-1/goal-3-report.md) |
| **`overhaul3-regroup`** | 59 | Gemma 4 31B | **57/70** | 2/15 | 0,864 | Như trên, bật gom lại phần bị bỏ. Thêm ECCO giải thể và rơi máy bay Florida, bốn trend mở sớm hơn, vẫn sót trốn trại A2. [Kết quả](../docs/pipeline-overhaul-1/goal-3-report.md#bật-gom-lại-phần-bị-bỏ) |

**Gom lại phần bị bỏ** (25/12/2026): gom thêm một lần bài lẻ và cụm bị bỏ, cụm từ 40 bài. Ổn định 59/59 run; Gemma nhận 18/155 cụm nóng, thêm 12 chuyện thật ở 4 run data prod. Đã bật mặc định sau chuỗi `overhaul3-regroup`. [Báo cáo](pipeline-overhaul/REPORT-leftovers.md)

**Chạy một lần trên data prod** (25/12/2026, `overhaul3-prod`, 28 run): 45 trend trong gần 7 ngày; đọc tay thấy 34 đúng một chuyện, 11 bị lẫn lúc đông nhất, chủ yếu bóng đá và chiến sự. Không sửa gì theo kết quả. [Báo cáo](pipeline-overhaul/REPORT-prod.md)

**Thử prompt ngày 24/12** ([báo cáo](pipeline-overhaul/prompts/REPORT-goal-2.md)): câu "một chuyện" hiện tại nhận 0/6 cụm Halloween khi chưa có topic; thêm đáp án "có tên, có hạn, tuần thường không có" nhận 8/8, nhận nhầm 15/248 (mốc 12). Chưa đưa vào mã.

## Qwen tự host thay gpt-6-luna cho benchmark (23/12/2026)

`Qwen3.6-35B-A3B-FP8` trên một A100 80 GB, 58 cụm nhãn nháp: đúng loại cụm 48/48 (luna 47/48), cụm được giữ nhận đúng topic 11/11 (luna 11/11), nối nhầm 1/27 (luna 2/30), trùng câu trả lời 91,6%. Bật máy 351 giây, chấm 58 cụm mất 84 giây. **Dùng được cho benchmark**, prod vẫn OpenAI. Chi tiết: [REPORT](self-hosted-llm/REPORT.md).

## So lại HDBSCAN và Valley Carve với cùng đặc trưng, cùng matcher (22/12/2026)

Corpus `flat`, 59 run, 3 seed, không LLM. Chi tiết: [REPORT](hdbscan-fair-comparison/REPORT.md).

Bổ sung 23/12/2026, giới hạn 35% mỗi nguồn trên HDBSCAN (`full`, 2 cửa sổ, 2 seed): khi báo chiếm 60%, bỏ giới hạn không làm mất cụm mạng xã hội (34 so với 36 cụm), sự kiện gom sạch 19 so với 16. Xem REPORT.

Điều kiện nguồn khi mở trend (23/12/2026, `full`, 84 cụm nóng, 12 sự kiện lớn): 3 bài mạng xã hội mở 83 cụm; 2 nguồn, mỗi nguồn 5 bài mở 69 cụm, 11/12 sự kiện mở đúng lúc cũ, 1 sự kiện trễ 30 giờ; **chốt 3 nguồn có bài**: 83 cụm, 10/12 đúng lúc, 2 sự kiện trễ 12 và 24 giờ.

Bước 7 `FILTER_OFF_QUERY` (23/12/2026, 13 run, ngưỡng 0,21): loại 2.865/14.320 bài bị xét; 81% là noise, 16% thuộc sự kiện. Loại 44% noise, mất 5,4% bài sự kiện.

| Ngày | Cấu hình | % kỳ vọng đạt | ARI | Dương tính giả | Kết luận |
|---|---|---:|---:|---:|---|
| 22/12/2026 | HDBSCAN mcs 100, embedding trừ tâm (thô: 65,45%) so với Valley Carve ngưỡng 100 | 72,12 so với 69,09 | 0,785 so với 0,819 | 3,33 so với 2,00 | Ngang nhau ở cỡ cụm 100; chênh lệch cũ chủ yếu do đặc trưng |
| 23/12/2026 | Như trên, corpus `full` | 67,88 so với 68,48 | 0,780 so với 0,834 | 15,33 so với 10,33 | Ngang tổng tiêu chí, HDBSCAN báo sai nhiều hơn; chốt HDBSCAN trừ tâm vì đơn giản |
| 23/12/2026 | HDBSCAN trừ tâm + TF-IDF so với chỉ trừ tâm, `full` | 68,48 so với 67,88 | 0,888 so với 0,780 | 14,33 so với 15,33 | Nhóm lớn chỉ thêm 0,3/27 tiêu chí (`flat` 0,7), không đạt luật ≥ 2; không thêm TF-IDF |

Đếm bài 24 giờ của cụm HDBSCAN trừ tâm mcs 100 (23/12/2026, seed 42, chưa lọc LLM): ngưỡng 40 bài giữ 51% cụm (`flat`) và 61% (`full`), đủ 12/12 sự kiện lớn; ngưỡng 60 giữ 28% và 40%, còn 10/12; ngưỡng 100 còn 5/12.

Mức kết thúc trend (23/12/2026, 12 sự kiện lớn, mở ở 40 bài/24 giờ, chỉ dùng nhãn): dưới 20 bài ở 2 run liền cho 12 trend, không sự kiện nào bị cắt; dưới 30 bài cho 18 trend, 5 sự kiện bị cắt.

Gắn bài lẻ vào topic đã biết (23/12/2026, bài mới 24 giờ, topic từ 7 ngày trước, giả sử không còn cụm): ngưỡng cosine 0,70 và hơn topic đứng nhì 0,05 tìm lại 67–68% bài, gắn sai 3,1% (`flat`) và 8,3% (`full`). Chưa thử qua chuỗi run.

Một nguồn cào sập 72 giờ (23/12/2026, mô phỏng, 12 sự kiện lớn): không xử lý thì 47,2% trend kết thúc oan; đếm nguồn còn sống và chưa cho kết thúc thì còn 0,1%, nhãn sai 8%.

Ngưỡng mở khi một nguồn mất 24 giờ (23/12/2026): giữ 40 bài còn mở được 72% sự kiện nóng, hạ xuống 35 là 79%, xuống 30 là 83% nhưng mở thêm 16–20% cụm chưa đủ nóng.

## Nhận ra cụm cùng một chuyện (22/12/2026)

3 run prod, chỉ đọc, không LLM. Chi tiết: [REPORT](topic-same-story-pairs/REPORT.md).

| Ngày | Phép đo | Cặp cùng chuyện | Cặp khác chuyện cao nhất | Kết luận |
|---|---|---:|---:|---|
| 22/12/2026 | Cosine centroid trừ tâm | 0,84–0,85 | 0,91 | Không quyết định được cùng chuyện; chỉ dùng chọn ứng viên |

## Topic ổn định giữa các run (22/12/2026)

6 run prod liền nhau: bài có topic ở cả hai run giữ đúng topic 89,6–93,5%; 6% lượt topic lớn mất hơn nửa số bài trong một run. Xem [REPORT](topic-run-stability/REPORT.md).

## Chọn model chấm trên Sandbase (26/12/2026)

- [decision-models](decision-models/REPORT.md): 60 cụm có nhãn. Jev 1.16 sai 3/57 cụm ở câu "một chuyện", Gemini Decision 2 sai 8 và từ chối 3 cụm, Gemma cũ sai 4. Chọn Jev; DeepSeek V4.1 Flash viết 10/10 JSON hợp lệ.

## Thử offline cho v0.9.24 (27/12/2026)

Chấm lại trên hai chuỗi đã lưu `overhaul3-prod` và `overhaul3-regroup`, tiêu chí commit trước khi chạy.

- [loose-posts](loose-posts/REPORT.md): bỏ hẳn bài lẻ. Mô phỏng bộ 66k 57 xuống 56 trên 70, ARI 0,864 xuống 0,833. Đã code.
- [writer-prompt](writer-prompt/REPORT.md): prompt viết mới không đạt, giữ prompt cũ.
- [topic-identity-prompt](topic-identity-prompt/REPORT.md): prompt danh tính có luật cụ thể và 17 ví dụ, đạt trên nửa giữ kín: tên dính giai đoạn 31 xuống 2 trên 68 topic. Đưa vào pipeline ở v0.9.28.
- [topic-questions](topic-questions/REPORT.md): soát từng bài một đạt; gói so cặp nguyên gói không đạt vì gộp nhầm một cặp. Chỉ code phần soát từng bài và luật so cặp.
- [topic-questions, câu nối topic](topic-questions/MATCH-QUESTION.md): câu mới cho Jev, chấm một lần trên nửa số chuyện để dành. Nối đúng ở prod 43 lên 53 trên 62, nối sai 8 xuống 6. Đạt, đã code.
- [seed-variance](seed-variance/REPORT.md): 17 run, 10 seed, không LLM. Đổi seed thì 89,7% cụm có topic ở prod và 95,1% ở bộ 66k vẫn còn. 6 cụm dính: 4 do UMAP, 2 do vector gần nhau sẵn. Bỏ bài lẻ thêm khoảng 14 cụm mỗi run ở lần gom hai của prod.
- [unsure-join](unsure-join/REPORT.md): dùng số bài chung khi Jev lưng chừng, không đạt, không code.
- [v0924-backtest](v0924-backtest/REPORT.md): backtest cuối của v0.9.24, prod 28 run và 66k 59 run, Jev + DeepSeek. Trend lẫn prod 12 xuống 8 (đọc chặt là 9, mức cho phép 8), topic thừa 10 xuống 4–5, 66k 55/71 và 12/12 sự kiện lớn. Lỗi mới: 14 trend trùng ở prod, 7 ở 66k, đều tự gộp sau đó; đã sửa sau backtest, không chạy lại.

## Một sự kiện lớn, một topic (28/12/2026)

- [one-event-one-topic](one-event-one-topic/REPORT.md): câu chữ mới cho đặt tên, nối cụm và so cặp, đạt cả ba tiêu chí. Tên lỗi 2/68 (nửa dev 6/75), gộp nhầm 0/117, hai giải bóng đá không bị gộp. Lỗi mới: LLM thỉnh thoảng ghi sai năm, cần code chặn.
- [topic-facets](topic-facets/REPORT.md): chia mảng nội dung trong topic lớn. Chưa đạt mốc 85: khớp nhãn đầu 83/100 và 79/100, nhưng chỉ 3/100 bài sai hẳn ở lượt topic chưa xem. 17/17 topic một chuyện không bị chia. Lộ ra topic cỡ vừa có 31% tới 61% bài lạc đề.
- [benchmark-prod-v1](ground-truth/sets/benchmark-prod-v1/REPORT.md): đáp án mức sự kiện cho bộ prod (89 sự kiện) và bản 66k v3, Kiệt đã duyệt. Chấm lại: đúng một topic 55/89 ở `overhaul3-prod`, 65/89 ở `v0924-prod`; 66k v3 là 56/71 ở `v0924-66k`. Không đo được bỏ sót thật.
- [writer-reasoning](writer-reasoning/REPORT.md): so DeepSeek không suy luận, `low`, `medium`. Tóm tắt mảng sai 4, 2, 3 trên 114 bản, không đáng bật. Tên topic mới có vấn đề 3, 1, 0 trên 24, có dấu hiệu nên bật `low` nhưng mẫu nhỏ. Chưa đổi code.
- [one-event-matching](one-event-matching/REPORT.md): nối cụm với khóa mềm và tên đã gộp, đạt cả hai tiêu chí: 64/80 cụm trùng về đúng topic (vừa chạm mốc), nối nhầm 1/70. Số cụm lại đẻ topic trùng giảm từ 22 xuống 2 nhờ khóa mềm; dòng "Also covers" chưa thấy tác dụng. Prompt tóm tắt mảng chưa đạt: sai 3/27 sau một lần sửa, mốc 5%.
- [v0929-backtest](v0929-backtest/REPORT.md): backtest prod 28 run của v0.9.29, đạt cả năm tiêu chí. Đúng một topic 65/89 lên 72/89, sự kiện bị chia 8 xuống 2, cặp cấm bị gộp 12 xuống 8, topic tạo rồi gộp 81/179 xuống 11/89, trend lẫn 8 xuống 5 (đọc chặt là 8). Còn gộp nhầm tám cặp chuyện gần nhau. Chưa chạy bộ 66k.
- [v0930-backtest](v0930-backtest/REPORT.md): backtest prod 28 run của v0.9.30, đạt sáu trên bảy tiêu chí. Hết topic trùng tên, không còn topic nào phải chờ run sau mới gộp, mô tả hẹp hơn tên 3 xuống 0. Trượt: cặp cấm bị gộp 8 lên 11, mức tối đa 10; không cặp mới nào do bước gộp tên trực tiếp. Đúng một topic 72/89 xuống 70/89, vừa chạm mức. Chưa chạy bộ 66k.
- [topic-name-check](topic-name-check/REPORT.md): thử ngoài pipeline cho v0.9.30, LLM đọc hết tên topic để tìm topic trùng. `v0929-prod` bắt 12/12, không gộp nhầm. `v0924-prod` với tên kiểu cũ: tìm ra 83/90, gộp được 74/90. Mô tả hẹp hơn tên bắt đủ 3. Mô tả rộng bằng tên chỉ nâng ca Manchester United từ 0% lên 47%, chưa đủ để tự nối.

## Xếp hạng trend có tính tương tác (27/12/2026)

[trend-ranking](trend-ranking/REPORT.md): độ mới 50%, tương tác 25%, độ phủ 25%, tính lại trên 56 run đã lưu, không LLM. **Không đạt:** bỏ một bài nhiều tương tác nhất thì 46/700 và 43/729 lượt đổi quá 2 hạng (bảng cũ 1 và 5). Danh sách trend không đổi, trend trên báo không bị dồn xuống. **Công thức thứ hai, đang dùng:** bài 24 giờ 50%, tương tác 25%, tổng bài 25%: 3/700 và 2/729 lượt đổi quá 2 hạng, đổi trọng số giữ khoảng 9/10 top 10; trúng topic nhiều bài của ngày sau 6,8 và 5,9/10, kém hơn chỉ dùng bài 24 giờ (7,2 và 6,7).

## Prompt viết topic-writer-v4 (27/12/2026)

[writer-v4](writer-v4/REPORT.md): chỉ đọc bài chưa đọc, tối đa 5 diễn biến mỗi ngày, đúng 5 đề xuất, thêm lý do rủi ro; viết lại 10 topic, 58 lần gọi DeepSeek V4.1 Flash. **Chưa đạt:** ngày nhiều nhất từ 28 xuống 5 mục và không bài nào đọc lại, nhưng 8,4% mục chỉ là nhận định (ngưỡng 5%), 4/10 topic còn lặp ý, sót 1 việc lớn. Viết lại topic bị sót 10 lượt thì không lượt nào sót nữa.

## Lọc diễn biến lặp và nhận định (27/12/2026)

[event-filter](event-filter/REPORT.md): Jev 1.16 chấm từng diễn biến mới trước khi lưu, 83 lần gọi, phát lại các lần viết đã lưu. **Đạt** ở cả bộ viết câu hỏi và 8 topic chưa từng dùng: nhận định 3,1% và 1,1%, nhiều nhất 1 mục lặp mỗi topic, không mất việc nào. Nhãn do AI gán.

## Nhận ra bài thiếu ý chính (27/12/2026)

[missing-main-event](missing-main-event/REPORT.md): Jev 1.16 so tóm tắt với các diễn biến, bắt 10/11 bài thiếu việc lớn, báo nhầm 0/58; các bài thiếu đều thuộc một topic. Đã đưa vào pipeline kèm viết lại tối đa 2 lần. Chạy thật 58 lần viết: đạt 6/7 tiêu chí, phải viết lại 3 lần, còn sót 1 việc lớn mà viết lại không cứu được.

## Chọn bài viết tiêu biểu (27/12/2026)

[representative-posts](representative-posts/REPORT.md): lời gọi riêng chọn mỗi nền tảng một bài trong 10 bài đầu bảng, DeepSeek V4.1 Flash. Lần 1 (5 bài, lời dặn chặt) không đạt vì bỏ trống sai 14% nền tảng. Lần 2 trên 12 topic khác **đạt**: không lặp nền tảng, 2/50 bài lệch chuyện, 1/59 nền tảng bỏ trống sai. Sau đó đổi thành tối đa 3 bài mỗi nền tảng (lần 3 và 4, topic mới): lần 4 không thấy bài lạc đề, nhưng 5,4% bài nhắc lại tin của bài cùng nền tảng, **hụt nhẹ** mức 5%.

## LLM nhận ra cùng một chuyện (22/12/2026)

26 cụm prod, nhãn nháp: Decisions API nhận ra 14/15 cặp cùng chuyện, nhận nhầm 4/50; lỗi tập trung ở cụm rộng có một chuyện nổi bật. Với 30 bài ngẫu nhiên và luật loại cụm: 15/15, nhầm 1/50 (luật nghĩ ra sau khi xem dữ liệu). Kiểm trên 32 cụm mới: 12/14, nhầm 2/64; loại cụm đúng 24/29. Hỏi từng bài rồi đếm, trên cả 58 cụm: cụm một chuyện 11/11, nhầm 0/114, một chuyện hay không 46/48. Chỉ dùng code: một chuyện hay không 34–35/48 (bằng luôn trả lời "không"); nối topic cũ bằng bài chung 26/29, nhầm 8/114. Câu hỏi quảng cáo riêng trong cùng lời gọi: loại 15/15 cụm quảng cáo, giữ 6/8 cụm đối chứng ở ngưỡng 0,5 và 13/13 cụm một chuyện cũ, thêm 5% token. Tách thành hai lời gọi: không tốt hơn (loại cụm 46/48 so với 47/48, câu cùng chuyện giống hệt), tốn thêm 66% token. Trùng từ 70% bài vẫn khác chuyện: 5/114 cặp. Xem [REPORT](topic-matching-llm/REPORT.md).

## Scraper Threads: thời gian mỗi mục (26/12/2026)

- 26/12: 84% thời gian là bảng tin For You chạy sau mỗi lô, nhưng nó cho 89% số bài và mỗi lượt chỉ lặp khoảng 10%, nên giãn nhịp là mất bài. Chờ theo thẻ bài và dừng sớm khi hết bài: chạy thật 9 lô, cùng kênh và từ khóa nhanh hơn 38% (95%: 31–44%), chưa thấy mất bài hay số tương tác. Bảng tin không nhanh hơn, nên cả Threads chỉ bớt khoảng 7%. [threads-crawl-time/REPORT.md](threads-crawl-time/REPORT.md)

## Facebook không đăng nhập (26/12/2026)

100 mục chạy thật với bản cũ: 516/517 bài đủ thích, bình luận, chia sẻ, nhưng mất 9,3% số bài do lỗi đọc response. Đã sửa: 10 kênh từng bị mất bài đọc được 78 bài thay vì 57. Thêm bước mở lại tối đa 50 bài đang tăng nhanh mỗi 24 giờ; mô phỏng cho tương tác ghi được tăng từ 44% lên 68%. Chưa chạy 24 giờ: [facebook-logged-out](facebook-logged-out/REPORT.md).

## Pipeline bớt đọc Mongo (29/12/2026)

- [channel-hashtag-limit](channel-hashtag-limit/REPORT.md): **đạt**. Tìm hashtag thừa trên 500 bài gần nhất của kênh, mỗi bài một bản ghi: đọc ít đi 91%, 0,32% văn bản khác. Code thật: 7 giây thay vì 41 tới 120 giây, RAM 80 MB thay vì 1,6 GB.
- [news-history-cleanup](news-history-cleanup/REPORT.md): **đạt trên bản sao, chưa chạy trên prod**. Xóa 343.145 bản ghi News lặp, 65.678 bài dựng lại giống hệt.

## RAM của các bước nặng trong processor (30/12/2026)

- [processor-memory](processor-memory/REPORT.md): gom cụm 40.000 bài từ 1.549 xuống 1.256 MB, lọc bài lạc đề từ 1.328 xuống 386 MB, kết quả giống hệt. Ở 95.000 bài bản mới lên 2.031 MB. Chưa đo mức 150.000 bài.

## Thí nghiệm trước v0.8

Các báo cáo dưới đây dùng bộ nhãn topic cũ hoặc chấm theo cách khác. Tham số chỉ được ghi bằng chữ trong từng báo cáo, report JSON không có `parameters`.

- [trend-detection/reports/backtest-v07r8](trend-detection/reports/backtest-v07r8/REPORT.md)
- [trend-detection/reports/match-v07-guard](trend-detection/reports/match-v07-guard/REPORT.md), [match-v07-owner](trend-detection/reports/match-v07-owner/REPORT.md), [match-v07-owner-join](trend-detection/reports/match-v07-owner-join/REPORT.md), [match-v07-sticky](trend-detection/reports/match-v07-sticky/REPORT.md)
- [trend-detection/reports/drift-v07](trend-detection/reports/drift-v07/REPORT.md)
- [trend-detection/reports/detect-series-v3-final](trend-detection/reports/detect-series-v3-final/REPORT.md), [detect-series-v4-matching](trend-detection/reports/detect-series-v4-matching/REPORT.md), [detect-series-v4-scope](trend-detection/reports/detect-series-v4-scope/REPORT.md)
- [trend-detection/reports/lifecycle-v4-baseline](trend-detection/reports/lifecycle-v4-baseline/REPORT.md), [lifecycle-v4-v2](trend-detection/reports/lifecycle-v4-v2/REPORT.md)

## Bộ đo bổ sung cho Chương 6 trên bộ prod (v0.9.32, 29/12/2026)

| Ngày | Hạng mục | Phạm vi | Kết quả chính | Report |
|---|---|---|---|---|
| 29/12/2026 | Hiệu năng và chịu tải | Bộ prod `v0930-prod` (28 run), ingest Kafka cô lập (1k–10k bài), load test Go API Server (10–100 kết nối) | **Đạt 3/3 tiêu chí.** Ingest Kafka → Spark → Mongo đạt **1.645 bài/giây** (lô 10k); 1 chu kỳ pipeline trung bình 2,6 phút (chạy lạnh cụm ~3,3 phút, RAM đỉnh 2.040 MiB); Go API đạt 4.649–7.912 RPS, p95 < 58 ms, 0% lỗi trên 365.754 request | [v0932-performance/REPORT.md](v0932-performance/REPORT.md) |
| 29/12/2026 | Gom cụm nội tại (DBCV, Silhouette) | 28 cửa sổ `v0930-prod` (35,5k–52,8k bài), HDBSCAN trừ tâm `mcs=100`, `min_samples=5` | **Tốt và dương ổn định trên 28/28 cửa sổ.** DBCV **0,314 ± 0,032**; Silhouette UMAP 5D **0,622 ± 0,025**; Silhouette embedding 1024D **0,156 ± 0,013**. Kiểm chứng chạy lạnh và cỡ mẫu 10k khớp kết quả | [v0932-clustering-metrics/REPORT.md](v0932-clustering-metrics/REPORT.md) |
| 29/12/2026 | Chất lượng LLM (Jev 1.16 + DeepSeek V4.1 Flash) | Tỷ lệ JSON toàn chuỗi `v0930-prod` (28 run) + đọc mẫu 20 chủ đề (81 nhận định, 360 bài gốc) | **JSON đạt 99,7%–100%** (DeepSeek 317/318 API = 99,69%, 1 incomplete ở run 10; facets và Jev 100%). Đọc mẫu (người đọc là LLM): không lạc đề **20/20**, Focus **79/81 (97,5%)**, bám bài trực tiếp **67/81 (82,7%)**, kế thừa run trước 11/81, lỗi 3/81 (1 sai dữ kiện, 2 lỗi format/lặp ở nhóm không mở trend) | [v0932-llm-quality/REPORT.md](v0932-llm-quality/REPORT.md) |
| 29/12/2026 | Kiểm thử tự động trong Docker | Toàn hệ thống `v0.9.32` (`origin/dev` `e45b974e`), 100% trong Docker | **Đạt 100% (0 lỗi).** Server Go 484 hàm (1.022 subtest), Processor 339 unit + 81 integration, 6 Scrapers 746 đạt (4 skipped), Admin Web 335, User Web 22 + Astro build. Tổng **2.007 đạt** | [v0932-automated-tests/REPORT.md](v0932-automated-tests/REPORT.md) |
