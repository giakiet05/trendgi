# Sự kiện nhỏ bị gộp vào topic lớn: ca ECCO (plan v0.9 3.4, 3.5)

Ngày 02/12/2026. Chỉ đo, không đổi code pipeline, không đổi config Mongo, không gọi LLM. Lab chạy trên `lab-mongo` (database `lab`); các series pipeline chỉ được đọc.

## Câu hỏi

1. Bài ECCO nằm trong khoảng thời gian nào, và mỗi run backtest có bài ECCO thì `min_cluster_size` là bao nhiêu, ECCO rơi vào cụm nào?
2. Có thời điểm nào ECCO thành một cụm riêng không?
3. Burst pass (ADR-0036, "min cluster size động") có tách được ECCO không, vì sao chưa?
4. Hạ `min_cluster_size` có giữ được trend lớn mà không mất sự kiện nhỏ không?
5. Backtest (dữ liệu đóng băng) có tạo ra vấn đề mà chạy live sẽ không gặp không?

## 1. Bài ECCO theo thời gian

Bộ nhãn `trend-labels-20261127` có 44 bài `ecco` (40 bài chắc chắn, 4 bài `unsure`): 17 news, 15 threads, 11 tiktok, 1 youtube.

- **Ngày đăng (giờ VN):** 02/11 19h–22h có 4 bài; 03/11 từ 07h tới 22h có 39 bài, dày nhất 09h–11h; 04/11 09h có 1 bài.
- **Ngày thu thập (`collected_at`):** mọi bài được cào từ 03/11 21h VN tới 04/11 19h VN.

## 2. ECCO trong các series pipeline

Script: [scripts/ecco_runs.py](scripts/ecco_runs.py), đọc Mongo deploy local. "Cụm" là nhãn HDBSCAN trong `run_documents` (trước MATCH), "topic" là sau MATCH. Mọi run đều có `min_cluster_size = 100`, `burst_mode = off`, khoảng 16–19k document.

`bt-66k-v08-episode`:

| Run (UTC) | Bài ECCO có mặt | Bài ECCO / cỡ cụm | Topic |
|---|---|---|---|
| 02/11 17:00 | 4 | 4 outlier | – |
| 03/11 05:00 | 20 | 19/242 | "Lao động ECCO và kế hoạch lương thưởng Tết 2027" |
| 03/11 11:00 | 33 | 7/226, 26 outlier | như trên |
| 03/11 17:00 | 39 | 39/266 | như trên |
| 03/11 23:00 | 39 | 9/206, 30 outlier | như trên |
| 04/11 05:00 | 40 | 40/266 | như trên |

`bt-66k-v08-notx-r2` và `bt-66k-v08-base2` tương tự. Cụm chứa ECCO có 174–309 bài; tỷ lệ ECCO cao nhất là 39/224 (17%).

Chấm theo bộ nhãn ([reports](../../../ground-truth/sets/trend-labels-20261127/reports/)):

| Series | Coverage | Purity | Số mảnh | Phát hiện |
|---|---|---|---|---|
| `bt-66k-v07r8` | 0,95 | 0,039 | 1 | mở 03/11 11:00 |
| `bt-66k-v08-base` | 0,95 | 0,038 | 1 | mở 03/11 11:00 |
| `bt-66k-v08-base2` | 0,95 | 0,039 | 1 | mở 03/11 11:00 |
| `bt-66k-v08-notx-r2` | 0,94 | 0,137 | 1 | mở 03/11 05:00 |
| `bt-66k-v08-episode` | 0,64 | 0,090 | 1 | không mở |

**Kết luận:** chưa run nào ECCO có cụm riêng. Bài ECCO không bị xé lẻ mà bị trộn ngay ở HDBSCAN, trước MATCH. Nguyên nhân cấu trúc: tối đa 40 bài, nhỏ hơn `min_cluster_size = 100`.

**Lỗi trong bảng kỳ vọng:** `expectations.json` đặt onset `ecco` là 2026-11-01T17:00Z (02/11 00:00 VN), trước bài ECCO đầu tiên (02/11 12:44Z) gần 20 giờ. Vì vậy kỳ vọng "trễ ≤ 12 giờ" không thể đạt, và độ trễ 36–42 giờ trong report là tính từ mốc sai. Tính từ bài đầu tiên, pipeline mở trend ECCO sau khoảng 16–22 giờ. Chưa sửa file kỳ vọng (chờ Kiệt duyệt).

## 3. Burst pass

### Cơ chế (`burst_pass` trong `processing/clustering.py`)

1. **Tập bài:** mọi outlier, cộng mọi bài trong `burst_window_hours` gần nhất (kể cả bài đang nằm trong cụm lớn).
2. **HDBSCAN lần hai** với `min_cluster_size = clamp(burst_alpha × số bài trong cửa sổ, 15, 40)`.
3. **Giữ cụm burst** khi ít nhất 70% bài nằm trong cửa sổ, và một trong hai:
   - phần lớn bài thuộc một cụm cha mà dưới 50% bài của cụm cha nằm trong cửa sổ (`BURST_PARENT_RECENT_SHARE`);
   - bài rải trên outlier và nhiều cụm, tâm cụm không giống cụm chính nào (cosine dưới `topic_join_min_cos`).
4. **Tách:** lấy bài khỏi cụm cha chỉ khi cụm cha còn đủ `min_cluster_size`.

### Vì sao lab v0.8 (`v08-burst*`) không tách được ECCO

Đọc lại 3 seed của `v08-content-v3`, `v08-burst-a01`, `v08-burst2-a01` ở mốc 04/11 05:00 bằng [scripts/ecco_lab.py](scripts/ecco_lab.py):
- cụm chứa ECCO ở bản có burst giữ nguyên như baseline (40/344, 40/482, 40/305);
- nên chỗ chặn **không phải MATCH** như ADR-0036 ghi, mà là ngay ở burst pass.

[scripts/ecco_parent.py](scripts/ecco_parent.py) cho thấy lý do: cụm cha có 55–59% bài nằm trong 48 giờ gần nhất (mùa thưởng Tết), vượt `BURST_PARENT_RECENT_SHARE = 0,5`, nên cụm ECCO bị loại ở bước 3. Ngoài ra ngưỡng burst bị kẹp ở trần 40 (7.765 bài trong 48 giờ × 0,01), đúng bằng số bài ECCO. Trong cửa sổ 24 giờ, cụm cha chỉ có 27–31% bài mới, nên qua được luật.

### Ví dụ một lần gom cụm (run 03/11 17:00, lab, cửa sổ 24 giờ)

| | Không burst (`ecco-base`) | Có burst (`ecco-burst24`) |
|---|---|---|
| Cụm chứa ECCO | 39/349 (11%) | 28/46 (61%) + 7/28 + 4/215 |
| Số cụm của run | 41 | 86 |

Cũng 4 bước đó áp lên mọi topic lớn có đợt bài mới dày trong 24 giờ (hiến tạng, Olympia, biểu tình Pháp), nên chúng cũng bị rút ra thành cụm burst. Burst pass không phân biệt được sự kiện mới với diễn biến mới của câu chuyện cũ.

## 4. Lab chuỗi ngắn: burst pass và `min_cluster_size`

### Cách chạy

[scripts/run_ecco_lab.sh](scripts/run_ecco_lab.sh). `lab run`:
- base run `01a21817` (04/11 05:00 của `bt-66k-v07r8`), cộng `compose_recipe = v3` như lab v0.8;
- chuỗi 9 run, mỗi 6 giờ, từ 02/11 05:00 tới 04/11 05:00 UTC, seed 42;
- namespace riêng mỗi chuỗi, nên MATCH nối topic qua các run.

Chấm bằng `evaluate_trends.py` trên cả chuỗi (42 tiêu chí, không có phát hiện).

| Chuỗi | Khác mốc |
|---|---|
| `ecco-base` | mốc: `min_cluster_size` 100, burst tắt |
| `ecco-burst48` | burst bật, cửa sổ 48 giờ, α 0,005 |
| `ecco-burst24` | burst bật, cửa sổ 24 giờ, α 0,005 |
| `ecco-mcs50` | `min_cluster_size` 50 |
| `ecco-mcs30` | `min_cluster_size` 30 |

### Kết quả tổng

| Chuỗi | % kỳ vọng đạt | Nhãn đạt đủ | ARI | Cụm mỗi run | ECCO coverage / purity / mảnh | Report |
|---|---|---|---|---|---|---|
| `ecco-base` | 69,05 | 4 | 0,860 | 34–51 | 0,70 / 0,10 / 2 | [json](../../runs/ecco-base/trend-report.json) |
| `ecco-burst48` | 57,14 | 2 | 0,719 | 61–78 | 0,66 / 0,06 / 2 | [json](../../runs/ecco-burst48/trend-report.json) |
| `ecco-burst24` | 61,90 | 2 | 0,649 | 77–101 | 0,53 / 0,50 / 3 | [json](../../runs/ecco-burst24/trend-report.json) |
| **`ecco-mcs50`** | **73,81** | **5** | **0,858** | 69–95 | 0,67 / 0,42 / 2 | [json](../../runs/ecco-mcs50/trend-report.json) |
| `ecco-mcs30` | 71,43 | 4 | 0,773 | 130–156 | 0,78 / 0,44 / 2 | [json](../../runs/ecco-mcs30/trend-report.json) |

### ECCO theo từng run (bài ECCO / cỡ cụm)

| Run (UTC) | base (100) | mcs 50 | mcs 30 | burst 24h | burst 48h |
|---|---|---|---|---|---|
| 03/11 05:00 | 20 outlier | 19 outlier | 19/33 | 20 outlier | 20 outlier |
| 03/11 11:00 | 26/3018 | 26/67 | 26/67 | 26/49 | 26/51 |
| 03/11 17:00 | 39/349 | 32/59 | 32/59 | 28/46 | 39/349 |
| 03/11 23:00 | 39/366 | 32/70 | 32/70 | 28/55 | 39/366 |
| 04/11 05:00 | 40/344 | 33/85 | 33/85 | 17/39 + 20/257 | 40/344 |

Ở mọi cấu hình, topic sau MATCH có cùng cỡ với cụm, tức MATCH không nhập cụm ECCO ngược lại topic cha.

### Từng nhãn (coverage / purity / số mảnh)

| Nhãn | base | burst48 | burst24 | mcs50 | mcs30 |
|---|---|---|---|---|---|
| organ_donation | 0,90 / 0,90 / 1 | 0,60 / 0,89 / 2 | 0,68 / 0,90 / 2 | 0,88 / 0,89 / 1 | 0,88 / 0,90 / 1 |
| iphone_duo | 0,95 / 0,63 / 1 | 0,66 / 0,64 / 2 | 0,78 / 0,63 / 2 | 0,95 / 0,63 / 1 | 0,95 / 0,63 / 1 |
| bigbang | 0,81 / 0,34 / 1 | 0,67 / 0,40 / 1 | 0,74 / 0,36 / 1 | 0,74 / 0,79 / 1 | 0,67 / 0,82 / 1 |
| california_fitness | 0,67 / 0,76 / 2 | 0,45 / 0,68 / 2 | 0,46 / 0,83 / 2 | 0,69 / 0,83 / 2 | 0,65 / 0,83 / 2 |
| halloween | 0,95 / 0,87 / 1 | 0,95 / 0,86 / 1 | 0,87 / 0,88 / 1 | 0,94 / 0,87 / 1 | 0,61 / 0,91 / 1 |
| olympia | 0,97 / 0,92 / 1 | 0,97 / 0,92 / 1 | 0,56 / 0,93 / 2 | 0,97 / 0,92 / 1 | 0,95 / 0,92 / 1 |
| a2_prison_escape | 0,59 / 0,54 / 2 | 0,66 / 0,56 / 2 | 0,63 / 0,58 / 2 | 0,92 / 0,78 / 1 | 0,93 / 0,56 / 1 |
| us_midterms | 0,65 / 0,66 / 2 | 0,65 / 0,66 / 2 | 0,72 / 0,73 / 2 | 0,84 / 0,60 / 1 | 0,81 / 0,61 / 1 |
| laos_na_visit | 0,86 / 0,09 / 1 | 0,83 / 0,21 / 1 | 0,61 / 0,40 / 2 | 0,99 / 0,13 / 1 | 0,98 / 0,17 / 1 |
| shark_binh_trial | 0,91 / 0,17 / 1 | 0,74 / 0,23 / 2 | 0,82 / 0,21 / 1 | 0,82 / 0,32 / 1 | 0,56 / 0,92 / 2 |
| quan_nha_haha | 0,43 / 0,06 / 2 | 0,33 / 0,07 / 3 | 0,39 / 0,06 / 2 | 0,46 / 0,61 / 2 | 0,45 / 0,69 / 2 |
| ecco | 0,70 / 0,10 / 2 | 0,66 / 0,06 / 2 | 0,53 / 0,50 / 3 | 0,67 / 0,42 / 2 | 0,78 / 0,44 / 2 |
| binance_hack | 0,92 / 0,41 / 1 | 0,66 / 0,43 / 2 | 0,80 / 0,44 / 2 | 0,77 / 0,75 / 2 | 0,64 / 0,79 / 2 |
| france_unrest | 0,93 / 0,67 / 1 | 0,60 / 0,66 / 2 | 0,78 / 0,67 / 2 | 0,93 / 0,68 / 1 | 0,93 / 0,68 / 1 |

### Thử bước phát hiện (chuỗi ngắn `ecco-mcs50`)

`processor lab evaluate` (EVALUATE_TRENDS, không LLM) rồi chấm có phát hiện: [trend-report-detect.json](../../runs/ecco-mcs50/trend-report-detect.json). 26 trend, 18 dương tính giả. ECCO mở lúc 03/11 11:00, giống series pipeline. Không có analysis nên các gate coherence/scope mặc định cho qua, dương tính giả cao hơn thật. Lần này chỉ dùng để kiểm đường chạy.

## Kết luận

- **Burst pass ở dạng hiện tại làm hệ thống tệ hơn:**
  - % kỳ vọng tụt 69 → 57–62, ARI 0,86 → 0,65–0,72, số cụm tăng gấp đôi;
  - các trend lớn (hiến tạng, Olympia, biểu tình Pháp, binance) vỡ 2 mảnh;
  - cái lợi duy nhất là cụm ECCO thuần nhất ở cửa sổ 24 giờ.
  - Giữ `burst_mode = off`.
- **`min_cluster_size` 50 tốt nhất trong chuỗi ngắn:**
  - ECCO có cụm riêng chiếm đa số (39–54%) từ 03/11 11:00;
  - trend lớn giữ nguyên hoặc tốt hơn: BIGBANG, Quán Nhà Haha, A2, binance, us_midterms có purity hoặc coverage tăng rõ;
  - điểm tổng 69 → 74.
  - Cái giá: số cụm mỗi run khoảng gấp đôi.
- **`min_cluster_size` 30:** tách ECCO sớm hơn một run nhưng số cụm gấp 3, ARI tụt, halloween coverage còn 0,61.

## Giới hạn

- Chỉ 1 seed (42). Lab trước đây cho thấy chênh lệch giữa các seed lớn.
- Chỉ 9 run (02–04/11). Chưa phủ cả cửa sổ 20/10–04/11.
- Chưa đo phát hiện trend có ý nghĩa (chưa có analysis, gate cho qua).
- Lab baseline (`v07r8` + recipe v3) hơi khác series `v08-episode`; các cấu hình cùng nền nên so với nhau được.
- Một con số cố định (50) chỉ đúng ở khối lượng backtest (khoảng 16–19k bài mỗi cửa sổ). Live có khối lượng khác, nên khi đưa vào pipeline nên viết dạng `clamp(α × N, sàn, trần)` với α ≈ 50/19.000.

## Backtest so với live

- Backtest chọn bài theo `published_at`, bất kể lúc cào. Live chỉ có bài đã cào.
  - Với ECCO, backtest thấy bài sớm hơn live: ở run 03/11 05:00 và 11:00 bài ECCO đã có mặt, trong khi phải tới 03/11 14:00Z mới được cào.
  - Tức là backtest lạc quan hơn live về độ sớm, không bi quan hơn.
- Ngưỡng 100 là tuyệt đối, nên dữ liệu chảy liên tục cũng không cứu được 44 bài.
- Khác biệt có thể có lợi cho live: vòng keyword. Topic sinh search query, scraper cào thêm, nên live có thể có nhiều bài ECCO hơn corpus đóng băng.
- **Chưa kiểm chứng:** chạy backtest với điều kiện `collected_at ≤ T` (cần sửa SELECT), và đo mật độ bài mỗi cửa sổ trên homeserver (cần Kiệt cho phép).

## 5. Chuỗi đầy đủ: `min_cluster_size` 100 / 75 / 60 / 50 × 3 seed (02/12)

### Cách chạy

[scripts/run_mcs_full.sh](scripts/run_mcs_full.sh). Mỗi chuỗi:
- 59 run, mỗi 6 giờ, từ 20/10 17:00 tới 04/11 05:00 UTC; base `01a21817` + recipe `v3`; namespace riêng;
- `processor lab evaluate` (EVALUATE_TRENDS, **không gọi LLM**);
- chấm bằng `evaluate_trends.py` có phát hiện (55 tiêu chí).

Chạy song song theo seed: 3 tiến trình, mỗi tiến trình chạy mcs 100 → 75 → 60 → 50. Mất khoảng 65 phút cho 12 chuỗi.

Không có analysis nên các gate coherence/scope mặc định cho qua. Dương tính giả vì vậy cao hơn pipeline thật, nhưng cả 4 cấu hình chịu cùng điều kiện.

### Kết quả tổng

| Cấu hình | % kỳ vọng đạt (s42 / s43 / s44) | Trung bình | Nhãn đạt đủ | ARI | Dương tính giả | Cụm mỗi run (20 run cuối) |
|---|---|---|---|---|---|---|
| mcs 100 | 67,27 / 65,45 / 67,27 | 66,66 | 4 / 4 / 4 | 0,70 / 0,61 / 0,71 | 10 / 11 / 10 | 34–36 |
| mcs 75 | 61,82 / 69,09 / 63,64 | 64,85 | 4 / 4 / 4 | 0,72 / 0,69 / 0,59 | 12 / 16 / 12 | 46–47 |
| mcs 60 | 60,00 / 63,64 / 63,64 | 62,43 | 4 / 4 / 3 | 0,65 / 0,69 / 0,71 | 14 / 15 / 17 | 55–57 |
| **mcs 50** | 70,91 / 70,91 / 65,45 | **69,09** | 4 / 4 / 4 | 0,69 / 0,68 / 0,61 | **19 / 20 / 17** | 65–68 |

Theo luật X = 5 điểm, Y = 2 dương tính giả, **không cấu hình nào đạt**:
- mcs 50 chỉ hơn mốc 2,4 điểm;
- dương tính giả tăng 7–9 (trend mở trên nhiều cụm nhỏ hơn).

Quan hệ không đơn điệu: 75 và 60 còn thua mốc.

### ECCO theo từng run (bài ECCO / cỡ cụm)

| Run (UTC) | mcs 100, s42 | mcs 50, s42 | mcs 50, s43 | mcs 50, s44 |
|---|---|---|---|---|
| 03/11 05:00 | 20 outlier | 19 outlier | 20/105 | 20/129 |
| 03/11 11:00 | 26/3018 | 26/67 | 26/97 | 26/95 |
| 03/11 17:00 | 39/349 | 32/59 | 37/74 | 32/71 |
| 03/11 23:00 | 39/366 | 32/70 | 37/64 | 32/70 |
| 04/11 05:00 | 40/344 | 33/85 | 38/77 | 33/84 |

- Ở mcs 50, cả 3 seed đều cho ECCO cụm riêng từ 03/11 11:00 (27–39% bài ECCO), và ECCO chiếm khoảng một nửa từ 03/11 17:00 (43–58%).
- ECCO purity cả chuỗi: mcs 100 là 0,02–0,03; mcs 60 là 0,37–0,43; mcs 50 là 0,37–0,43.

**Phát hiện ECCO không sớm hơn:**
- trend mở lúc 03/11 05:00 hoặc 11:00 ở mọi cấu hình có phát hiện;
- lúc mở, ECCO mới chiếm 15–37% topic (mcs 50: 63–127 bài có nhãn).

Tính từ bài ECCO đầu tiên (02/11 12:44Z), mở trend sau khoảng 16–22 giờ. Báo cáo ghi trễ 36–42 giờ vì onset trong kỳ vọng đặt sai.

### Từng nhãn (coverage / purity / số mảnh, s42 · s43 · s44)

| Nhãn | mcs 100 | mcs 50 |
|---|---|---|
| organ_donation | 0,93/0,90/1 · 0,92/0,90/1 · 0,93/0,71/1 | 0,92/0,89/1 · 0,92/0,90/1 · 0,92/0,90/1 |
| bigbang | 0,65/0,77/1 · 0,48/0,77/3 · 0,68/0,67/1 | 0,60/0,91/1 · 0,58/0,89/2 · 0,43/0,86/2 |
| olympia | 0,93/0,86/1 · 0,92/0,87/1 · 0,80/0,91/2 | 0,96/0,78/1 · 0,95/0,72/1 · 0,97/0,73/1 |
| halloween | 0,89/0,85/1 (cả 3 seed) | 0,93/0,85/1 (cả 3 seed) |
| quan_nha_haha | 0,22/0,32/2 · 0,20/0,25/3 · 0,37/0,26/2 | **0,42/0,96/2 · 0,42/0,93/2 · 0,43/0,95/2** |
| a2_prison_escape | 0,57/0,07/2 · 0,48/0,06/2 · 0,50/0,06/2 | 0,37/0,79/3 · 0,67/0,11/2 · 0,48/0,48/3 |
| ecco | 0,70/0,03/2 · 0,95/0,02/1 · 0,81/0,03/1 | 0,67/0,42/2 · 0,76/0,43/2 · 0,67/0,37/2 |
| iphone_duo, shark_binh_trial, binance_hack, france_unrest, california_fitness | gần như không đổi | gần như không đổi |

Số đầy đủ của từng chuỗi nằm trong `experiments/lab/runs/mcs*-s*/trend-report-detect.json`.

## Kết luận sau chuỗi đầy đủ

- **mcs 50 làm đúng việc tách sự kiện nhỏ, ổn định qua 3 seed:**
  - ECCO có cụm riêng;
  - Quán Nhà Haha từ purity 0,3 lên 0,95;
  - trend lớn giữ: hiến tạng, Olympia, Halloween, biểu tình Pháp vẫn 1 mảnh.
- **Nhưng mcs 50 không qua luật chọn:**
  - +2,4 điểm, dưới ngưỡng 5;
  - dương tính giả +7–9;
  - số cụm khoảng gấp đôi, nên số topic phải phân tích và tiền LLM cũng tăng.
- **mcs 50 không làm ECCO được phát hiện sớm hơn.** Lúc trend mở (03/11 05:00–11:00), cụm vẫn lẫn nhiều bài khác. Muốn có cụm ECCO ngay ở 03/11 05:00 thì phải xuống khoảng 30 (chuỗi ngắn), mà mức đó làm vỡ topic lớn.
- **Khác biệt giữa chuỗi ngắn và chuỗi đầy đủ:** chuỗi ngắn (9 run, 1 seed) cho mcs 50 hơn mốc 4,8 điểm; chuỗi đầy đủ 3 seed chỉ còn 2,4. Kết luận theo 1 seed trên chuỗi ngắn bị lạc quan.

## Khối lượng backtest tăng dần, khác live

| Ngày (VN) | 13–18/10 | 22/10 | 26/10 | 30/10 | 01/11 | 03/11 |
|---|---|---|---|---|---|---|
| Bài/ngày | 420–540 | 1.311 | 1.659 | 2.587 | 3.723 | 5.690 |

| Run (UTC) | 20/10 17:00 | 26/10 17:00 | 01/11 17:00 | 03/11 17:00 |
|---|---|---|---|---|
| Bài đem gom cụm | 3.004 | 7.147 | 13.847 | 19.900 |

- Khối lượng tăng khoảng 12 lần trong 3 tuần. Đây là dấu vết của cách thu corpus (cào dồn khoảng 03–04/11, bài cũ lấy được ít), không phải mạng xã hội ồn hơn.
- Live chạy theo lịch nên số bài mỗi ngày gần như đều (Kiệt nhận định, chưa đo trên homeserver).
- Hệ quả:
  - cùng `min_cluster_size` mà nghĩa khác hẳn giữa đầu series (topic cần 3% cửa sổ) và cuối series (0,5%);
  - ECCO nổ đúng lúc cửa sổ đông nhất.
- **Kiểm chứng đề xuất:** biến thể backtest khối lượng phẳng. Lấy mẫu con ngày đông xuống mức cố định (ví dụ 1.500 bài/ngày), giữ mọi bài có nhãn trend, rồi chạy lại các cấu hình.

## 6. Backtest khối lượng phẳng (giống live), 02/12

### Cách làm

[scripts/flat_volume.py](scripts/flat_volume.py). Chỉ đụng database `lab`, đã khôi phục sau khi chạy (9.461 bài trả về giá trị cờ cũ):
- giữ mọi bài có nhãn trend;
- mỗi ngày (giờ VN) chặn bài nền ở 900 bài bằng mẫu băm tất định;
- bài bị bỏ được đánh `flags.bot_author = true`, cờ mà SELECT đã loại sẵn.

Ngày có sự kiện vẫn đông hơn (nền đều, sự kiện cộng thêm). Lần thử đầu chặn **tổng** ở 1.500 bài/ngày nhưng bị bỏ, vì ngày 01/11 có 1.439 bài trend nên nền chỉ còn khoảng 60 bài, méo so với live.

| Ngày (VN) | 13–21/10 | 22–27/10 | 28–31/10 | 01/11 | 02/11 | 03/11 |
|---|---|---|---|---|---|---|
| Trước (bài hợp lệ) | 352–671 | 1.106–1.467 | 1.747–2.546 | 3.398 | 4.462 | 5.297 |
| Sau | không đổi | 1.106–1.443 | 1.384–1.642 | 2.381 | 2.064 | 1.784 |

Số bài đem gom cụm mỗi run: khoảng 7.500 (27/10), 9.700 (31/10), 11.200–11.400 (03/11). Chuỗi gốc cùng mốc khoảng 20.000.

Chạy `NAME_PREFIX=flat- scripts/run_mcs_full.sh <seed> 100 50` với 3 seed song song; cấu hình chuỗi giống mục 5.

### Kết quả

| Cấu hình | % kỳ vọng đạt (s42 / s43 / s44) | Trung bình | Nhãn đạt đủ | ARI | Dương tính giả | Cụm mỗi run | ECCO purity |
|---|---|---|---|---|---|---|---|
| Gốc, mcs 100 | 67,27 / 65,45 / 67,27 | 66,66 | 4 / 4 / 4 | 0,61–0,71 | 10 / 11 / 10 | 34–36 | 0,02–0,03 |
| Gốc, mcs 50 | 70,91 / 70,91 / 65,45 | 69,09 | 4 / 4 / 4 | 0,61–0,69 | 19 / 20 / 17 | 65–68 | 0,37–0,43 |
| **Phẳng, mcs 100** | 70,91 / 70,91 / 70,91 | **70,91** | 4 / 3 / 4 | 0,67–0,75 | **3 / 5 / 3** | 26 | 0,02–0,12 |
| **Phẳng, mcs 50** | 76,36 / 74,55 / 72,73 | **74,55** | 5 / 5 / 3 | 0,63–0,70 | 7 / 6 / 5 | 44–47 | 0,03 |

- **Khối lượng tăng dần tự nó làm hệ thống trông tệ hơn.** Cùng mcs 100: phẳng hơn gốc 4,3 điểm, dương tính giả giảm từ 10–11 xuống 3–5. Một phần kết quả xấu của series 66k là do cách thu corpus, không phải do thuật toán.
- **Ở khối lượng phẳng, mcs 50 hơn mcs 100 là +3,6 điểm, dương tính giả +2–3.** Gần đạt luật X = 5, Y = 2 nhưng chưa đạt.
  - Tốt lên: BIGBANG purity 0,70–0,75 → 0,75–0,86, đạt đủ ở 2 seed; laos 0,01–0,08 → 0,32; organ_donation, halloween ổn định.
  - Tụt: Olympia purity 0,90 → 0,69–0,81; us_midterms purity 0,08 ở cả 3 seed.

### ECCO ở khối lượng phẳng: gom cụm tách được, MATCH nhập lại

| Run (UTC) | Phẳng mcs 100: cụm / topic | Phẳng mcs 50: cụm / topic |
|---|---|---|
| 03/11 05:00 | 20/173 / 20/173 | 20/173 / 20/173 |
| 03/11 11:00 | 33/144 / 33/144 | **33/64** / 33/114 |
| 03/11 17:00 | 39/211 / 39/211 | **39/71** / 39/138 |
| 03/11 23:00 | 39/168 / 39/168 | 39/101 / 39/168 |
| 04/11 05:00 | 40/151 / 40/151 | 40/151 / 40/151 |

(seed 42)

- Ở mcs 50, HDBSCAN cho ECCO cụm riêng lúc 03/11 11:00 và 17:00, ECCO chiếm 52–55%. Bước MATCH (split-join, ADR-0024) nhập cụm này vào topic "lao động" đã có từ 03/11 05:00, nên topic phình lên 114 rồi 138 bài. Đây là cơ chế ADR-0036 đã ghi cho burst pass, nay thấy trực tiếp ở gom cụm chính.
- Ở chuỗi gốc, cụm ECCO có 59–85 bài là nhờ bài nền lao động chen vào. Bỏ bớt nền thì cụm thuần hơn nhưng nhỏ hơn, và MATCH nối nó vào topic cũ theo bài chung.

## Kết luận sau backtest khối lượng phẳng

1. Nút thắt của ECCO có **hai tầng**:
   - `min_cluster_size` quá lớn so với 44 bài (gom cụm);
   - MATCH nhập cụm sự kiện vừa tách vào topic thùng chứa có từ run trước (nối topic).

   Sửa một tầng chưa đủ.
2. mcs co giãn theo n vẫn hợp lý: ở khối lượng phẳng n khoảng 11k, công thức α ≈ 0,0026 cho khoảng 29–30. Nhưng phải đi kèm luật MATCH cho cụm sự kiện (miễn split-join, hoặc tạo topic con), nếu không cụm vừa tách sẽ bị nhập lại.
3. Đánh giá tham số nên dùng backtest khối lượng phẳng làm mốc chính. Series gốc có khối lượng tăng 12 lần nên phóng đại dương tính giả và số cụm.

## 7. Chạy lại MATCH với luật nhập khác (02/12)

### Cách làm

[scripts/rematch_flat.py](scripts/rematch_flat.py): chạy lại riêng bước MATCH trên cụm đã lưu của `flat-mcs50-s42/43/44`. Cụm giữ nguyên, chỉ đổi luật nối topic. Dùng đúng matcher của pipeline (`sticky.guarded_replay`: bài chung, nhập nhiều-một, merge guard 30 bài / 30%), chỉ đọc. Chấm 14 nhãn như lab (42 tiêu chí, **không** phát hiện trend), nên % ở đây không so được với 55 tiêu chí của mục 5–6. Kết quả: [rematch-flat-mcs50.json](../../runs/rematch-flat-mcs50.json).

| Luật | % kỳ vọng đạt (42 tiêu chí; s42 / s43 / s44) | Trung bình | ARI | Topic mỗi run | ECCO lúc 03/11 11:00 → 17:00 → 04/11 05:00 (s42) |
|---|---|---|---|---|---|
| Đã lưu (pipeline) | 80,95 / 80,95 / 76,19 | 79,36 | 0,63–0,70 | 32–36 | 33/114 → 39/138 → 40/151 |
| Chạy lại, như deploy (join 0,5, cos 0,4) | 78,57 / 78,57 / 76,19 | 77,78 | 0,58–0,68 | 34–37 | 33/114 → 39/138 → 40/151 |
| join 0,7 | 73,81 / 76,19 / 83,33 | 77,78 | 0,54–0,58 | 38–41 | 33/114 → 39/71 → 40/104 |
| join 0,9 | 76,19 / 78,57 / 85,71 | 80,16 | 0,52–0,56 | 43–46 | 33/64 → 39/71 → 40/104 |
| join 0,5, cos 0,6 | 80,95 / 78,57 / 80,95 | 80,16 | 0,58–0,66 | 40–43 | 33/64 → 39/71 → 40/104 |
| Không nhập (một-một) | 78,57 / 78,57 / 85,71 | 80,95 | 0,51–0,53 | 46–49 | 33/64 → 39/71 → 40/104 |

- Nới hoặc bỏ luật nhập thì **mỗi run** có topic ECCO riêng (33/64, 39/71). Nhưng ECCO purity gộp cả chuỗi vẫn chỉ 0,02–0,10.
- **Giá phải trả:**
  - bỏ nhập làm BIGBANG vỡ (coverage 0,48–0,64 → 0,10–0,25);
  - ARI giảm khoảng 0,15;
  - số topic tăng khoảng 40%.
- **Được:** us_midterms purity 0,08 → 0,73, binance 0,22 → 0,69–0,77.

### Vì sao topic ECCO riêng mà purity vẫn thấp: cụm ECCO "cướp" ID của topic lao động

[scripts/ecco_ids.py](scripts/ecco_ids.py), seed 42, luật một-một:

| Run (UTC) | Topic chứa ECCO | Bài ECCO / cỡ topic | 153 bài lao động của topic lúc 05:00 giờ ở đâu |
|---|---|---|---|
| 03/11 05:00 | `67826e2a` | 20/173 | `67826e2a`: 153 |
| 03/11 11:00 | `67826e2a` | 33/64 | outlier 76, topic mới `0c7cb5c6` 44 |
| 03/11 17:00 | `67826e2a` | 39/71 | outlier 80, `0c7cb5c6` 40 |
| 03/11 23:00 | `67826e2a` | 39/101 | `67826e2a` 54, `0c7cb5c6` 41 |
| 04/11 05:00 | `67826e2a` | 40/104 | `67826e2a` 52, `0c7cb5c6` 38 |

- Lúc 05:00, 20 bài ECCO nằm trong topic lao động `67826e2a` (173 bài).
- Lúc 11:00, cụm ECCO mới (64 bài) có 20 bài chung với topic đó (31% của cụm, vượt `min_overlap` 0,2), nên MATCH cho cụm ECCO **nối tiếp ID** `67826e2a`. Phần lao động còn lại thành topic mới `0c7cb5c6` hoặc outlier.
- Hệ quả:
  - topic ECCO mang lịch sử, tên và baseline của topic lao động;
  - topic lao động thật lại bị coi là topic mới;
  - tới 23:00 hai bên trộn lại.

Luật nhập (join) không chạm tới chuyện này; nó nằm ở luật nối một-một. Luật nối hiện tại chỉ xét tỷ lệ bài chung **theo cụm mới** (20/64), không xét **theo topic cũ** (20/173 = 12%).

## Kết luận sau mục 7

- Đổi luật nhập (join) không đủ. Bỏ hẳn nhập thì ECCO có topic riêng mỗi run, nhưng topic đó cướp ID của topic thùng chứa, và trend lớn (BIGBANG) vỡ.
- Hướng cần thử: **luật nối hai chiều.** Cụm chỉ nối tiếp một topic khi chứa đủ phần lớn của topic đó (ví dụ 12% là không đủ). Nếu không, cụm sự kiện thành topic mới, còn ID cũ để lại cho phần lớn bài của topic cũ.
- Việc này phải sửa matcher (code lab rematch, sau đó MATCH_TOPICS), nên chờ Kiệt duyệt.

## 8. Luật nối hai chiều (02/12)

### Cách làm

- [scripts/two_sided.py](scripts/two_sided.py): matcher của pipeline, thêm một điều kiện. Cặp (cụm, topic) chỉ được nối tiếp khi bài chung chiếm ít nhất τ phần **topic cũ**, ngoài điều kiện cũ là ít nhất 20% phần **cụm mới**.
- Luật nhập nhiều-một và merge guard giữ như deploy (join 0,5, cos 0,4, guard 30 bài / 30%). τ = 0 đúng là deploy.
- [scripts/test_two_sided.py](scripts/test_two_sided.py): 3 test, pass trong image processor, tái hiện đúng ca ECCO (20/173 = 12% topic thì thành topic mới khi τ = 0,3).
- [scripts/rematch_two_sided.py](scripts/rematch_two_sided.py): chạy lại MATCH trên cụm đã lưu của `flat-mcs50` và `flat-mcs100`, 3 seed, chỉ đọc. Chấm 42 tiêu chí như mục 7.
- Kết quả: [flat-mcs50](../../runs/rematch-two-sided-flat-mcs50.json), [flat-mcs100](../../runs/rematch-two-sided-flat-mcs100.json).

### Kết quả `flat-mcs50`

| τ | % kỳ vọng đạt (s42 / s43 / s44) | Trung bình | ARI | Topic mỗi run | ECCO purity / mảnh | BIGBANG coverage |
|---|---|---|---|---|---|---|
| 0 (deploy) | 78,57 / 78,57 / 76,19 | 77,78 | 0,58–0,68 | 34–37 | 0,02–0,03 / 1 | 0,29–0,59 |
| 0,1 | 78,57 / 78,57 / 73,81 | 76,98 | 0,57–0,68 | 34–37 | 0,02–0,03 / 1 | như deploy |
| 0,2 | 78,57 / 78,57 / 76,19 | 77,78 | 0,55–0,62 | 35–41 | 0,02–0,03 / 1 | |
| 0,3 | 71,43 / 78,57 / 76,19 | 75,40 | 0,52–0,54 | 36–42 | 0,02–0,03 / 1–3 | 0,14–0,27 |
| 0,5 | 66,67 / 64,29 / 78,57 | 69,84 | 0,49–0,52 | 44–49 | 0,03–0,37 / 2–4 | 0,09–0,18 |

Ở `flat-mcs100` cụm ECCO chưa tách ở tầng gom cụm, nên τ không đổi gì cho ECCO (purity 0,04–0,09). % trung bình 75,40 → 74,60 → 67,46 khi τ tăng.

### ID topic chứa ECCO theo run (`flat-mcs50`, seed 42)

| Run (UTC) | Deploy | τ = 0,3 | τ = 0,5 |
|---|---|---|---|
| 03/11 05:00 | `11c08b35` 20/173 | `63723408` 20/173 | `0e044cf3` 20/173 |
| 03/11 11:00 | `11c08b35` 33/114 | **`c53db624` 33/64** | `c53db624` 33/64 |
| 03/11 17:00 | `11c08b35` 39/138 | **`dcde16da` 39/71** | `dcde16da` 39/71 |
| 03/11 23:00 | `11c08b35` 39/168 | `63723408` 39/131 | `0b5c30e4` 39/101 |
| 04/11 05:00 | `11c08b35` 40/151 | `63723408` 40/104 | `0b5c30e4` 40/104 |

- Với τ = 0,3, cụm ECCO không còn cướp ID của topic lao động lúc 11:00. Nhưng nó **đổi ID mỗi run** (`c53db624` → `dcde16da`), rồi lúc 23:00 bị nhập lại topic lao động `63723408`.
- Lý do gốc nằm ở chính cụm: ở mcs 50, cụm ECCO chứa thêm 30–60 bài lao động, và tỷ lệ đó đổi theo từng run (64 → 71 → 101 bài). Nối theo bài chung không giữ được danh tính ổn định cho một cụm mà thành phần thay đổi nhiều như vậy.
- Cái giá: τ càng cao thì topic lớn càng mất liên tục. BIGBANG coverage tụt từ 0,29–0,59 xuống 0,09–0,27, vì mỗi run cụm BIGBANG chỉ giữ một phần nhỏ của topic khổng lồ hôm trước.

## Kết luận sau mục 8

- **Đã thử hai hướng ở tầng MATCH, cả hai không đạt** (theo luật ngắt mạch 2 lần, dừng ở đây):
  1. nới hoặc bỏ luật nhập (mục 7);
  2. luật nối hai chiều (mục 8).
- **Chưa hướng nào cho ECCO một topic riêng ổn định qua các run**, và hướng nào cũng làm vỡ topic lớn (BIGBANG). Vấn đề không nằm ở một ngưỡng mà ở cách hệ thống định danh topic: một tầng topic, nối theo bài chung. Tầng đó phải phục vụ cùng lúc chủ đề dài hơi (BIGBANG 3.800 bài) và sự kiện 40 bài.
- **Hướng cần bàn lại với Kiệt** (chưa làm):
  - **Hai tầng topic:** topic cha giữ như hiện tại; sự kiện con có ID riêng, chỉ nối với sự kiện con, phát hiện trend trên sự kiện con;
  - **hoặc** chấp nhận trend mở trên topic cha, và dồn công vào evidence và đặt tên theo đợt bùng (đã có `episode_evidence`).
