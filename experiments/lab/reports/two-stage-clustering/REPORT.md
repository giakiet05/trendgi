# Gom cụm hai tầng: KMeans micro-cluster + UMAP/HDBSCAN trên centroid (plan v0.9 3.6.4)

Ngày 01–02/12/2026. Chỉ là thí nghiệm: không đổi code pipeline, không ADR, không gọi LLM, không đổi config Mongo.

## Cách chạy

Code ở `experiments/two-stage-clustering/`; số liệu ở `results/quality.json` và `results/cost.json` trong cùng thư mục.

- **Cửa sổ:** run cuối của `bt-66k-v08-episode` (`01a23045`, đánh giá 04/11/2026 05:00 UTC), gồm 19.276 document được giữ.
  - `export_window.py` xuất embedding và metadata từ Mongo ra `data/window/` (gitignore).
  - Chạy lại gom cụm đầy đủ với seed 42 cho ARI 1,0 so với nhãn đã lưu, nên mốc đúng là pipeline.
- **Các nhánh:** mỗi bước chạy trong image processor qua `run.sh` (`docker run`, giới hạn RAM và CPU, đọc đỉnh RAM từ cgroup).
  - `full`: `reduce` + `cluster` của processor (UMAP 5 chiều, HDBSCAN min_cluster_size 100, min_samples 5), không burst.
  - `sample30`: fit trên mẫu 30% phân tầng theo nguồn và ngày, rồi `transform` + `approximate_predict` (mốc 3.6.3).
  - **Hai tầng:**
    - Tầng 1 (`stage1_spark.py`): Spark MLlib KMeans chạy local, chia k theo tỷ lệ cỡ partition. Partition `day` là theo ngày UTC; `random` là ngẫu nhiên, cùng số partition.
    - Tầng 2 (`cluster_cli.py stage2`): UMAP + HDBSCAN trên centroid, map nhãn về document. Micro-cluster nhiễu thành outlier.
  - **Trọng số tầng 2:**
    - `repeat`: lặp mỗi centroid theo cỡ, dùng nguyên tham số pipeline, lấy nhãn đa số mỗi khối.
    - `posts`: mỗi centroid một điểm, `min_cluster_size` = round(100 / cỡ trung bình), sau đó bỏ cụm dưới 100 bài.
  - Biến thể: k ∈ {1000, 3000, 10000} × partition {day, random} × trọng số {posts, repeat}, seed 42/43/44 (`quality.sh`).
- **Chấm** (`evaluate.py`): mỗi seed chấm như một series một run bằng `trend_scoring.score_series` với bộ nhãn `trend-labels-20261127`, rồi lấy trung bình.
  - Không phát hiện trend nên % kỳ vọng đạt tính trên 42 tiêu chí (gom về, độ thuần, số mảnh × 14 nhãn), như lab v0.8.
  - ARI so với `full` cùng seed tính trên toàn cửa sổ, outlier tính là một nhãn.
- **Luật chọn** (plan 3.6.4):
  - giảm không quá 5 điểm;
  - không nhãn nào tụt. Một nhãn tụt khi nó đạt đủ dưới `full` ở đa số seed nhưng ở nhánh mới thì đạt ở ít seed hơn;
  - RAM đỉnh tầng 2 gần như phẳng theo n.
- **Chi phí** (`cost.sh 3000 day`): n = 19.276 / 66k / 150k / 300k / 500k / 1M.
  - Phần trên 19.276 là bản sao có nhiễu của cửa sổ, chỉ dùng đo chi phí.
  - Chạy 4 core như homeserver, giới hạn 3 GB cho `full` và tầng 2, 4 GB cho tầng 1 (driver 2 GB).
  - Mỗi nhánh dừng tăng n sau lần lỗi đầu tiên.

## Kết quả chất lượng

Trung bình 3 seed. "Đổi" là số điểm so với `full`.

| Nhánh | % đạt | Đổi | Nhãn đạt đủ | ARI vs full | ARI nhãn | Nhãn tụt |
|---|---|---|---|---|---|---|
| **full (mốc)** | 76,19 | – | 4,00 | 1,000 | 0,876 | – |
| sample30 | 70,64 | −5,55 | 5,00 | 0,501 | 0,848 | california_fitness |
| k1000-day-posts | 66,67 | −9,52 | 3,67 | 0,363 | 0,593 | organ_donation, california_fitness, olympia |
| k1000-random-posts | 66,67 | −9,52 | 3,67 | 0,356 | 0,515 | organ_donation, halloween, olympia |
| **k3000-day-posts** | **74,60** | **−1,59** | **5,00** | 0,462 | 0,840 | halloween |
| k3000-random-posts | 66,67 | −9,52 | 3,33 | 0,408 | 0,737 | california_fitness, halloween, olympia |
| k10000-day-posts | 72,22 | −3,97 | 4,33 | 0,457 | 0,802 | olympia |
| k10000-random-posts | 73,81 | −2,38 | 3,67 | 0,484 | 0,802 | california_fitness, olympia |
| k1000-day-repeat | 49,20 | −26,99 | 0,00 | 0,031 | 0,125 | 4 nhãn |
| k1000-random-repeat | 35,71 | −40,48 | 0,00 | 0,088 | 0,203 | 4 nhãn |
| k3000-day-repeat | 42,06 | −34,13 | 0,00 | 0,046 | 0,172 | 4 nhãn |
| k3000-random-repeat | 44,44 | −31,75 | 0,00 | 0,029 | 0,060 | 4 nhãn |
| k10000-day-repeat | 48,41 | −27,78 | 1,00 | 0,068 | 0,105 | 4 nhãn |
| k10000-random-repeat | 44,45 | −31,74 | 1,00 | 0,067 | 0,093 | 4 nhãn |

- **Nhiễu giữa các seed của `full`:** ARI so với nhãn đã lưu là 1,0 / 0,57 / 0,59. ARI vs full khoảng 0,4–0,5 của các nhánh `posts` vì vậy phần lớn là nhiễu seed của UMAP, không riêng do hai tầng.
- **`repeat` hỏng:** UMAP nhận rất nhiều điểm trùng hệt nhau, đồ thị kNN suy biến. Có seed gộp 12.742 bài vào một cụm, có seed để 40% thành outlier.
- **Partition theo ngày tốt hơn ngẫu nhiên** ở k 1000 và 3000; ở k 10000 hai cách gần bằng nhau.
- **k3000-day-posts** gần mốc nhất (−1,6 điểm, 5 nhãn đạt đủ so với 4). Nhưng `halloween` mất ở seed 42: bị tách mảnh, độ gom về chỉ 0,43. Theo luật, đó là nhãn tụt.

### ECCO và Learjet

Không nhánh nào, kể cả `full`, cho ECCO hay Learjet một cụm riêng (gom về ≥ 0,5 và độ thuần ≥ 0,5).

| Nhánh | ECCO: gom về / độ thuần / cỡ cụm (3 seed) | Learjet: gom về / độ thuần / cỡ cụm |
|---|---|---|
| full | 1,00 / 0,08–0,14 / 266–453 | 0,93 / 0,03–0,14 / 189–815 |
| k3000-day-posts | 0,76–0,89 / 0,19–0,24 / 142–153 | 0,93, 0,93, 0,03 / ≤ 0,17 / 159–234 |
| sample30 | 0,87–0,95 / 0,19–0,24 / 150–174 | 0,03, 0,03, 0,93 / ≤ 0,24 / 113–145 |

- ECCO luôn nằm trong cụm "lương thưởng Tết / lao động". Hai tầng thu nhỏ cụm này (khoảng 150 thay vì 266–453 bài) nên độ thuần tăng từ khoảng 0,1 lên khoảng 0,2, nhưng vẫn xa 0,5.
- Learjet (29 bài nhắc tên) bị gộp với tin tai nạn hoặc hàng không khác. Ở vài seed nó còn bị rải ra (gom về 0,03).
- Độ thuần của Learjet là cận dưới: tính trên mọi bài trong cụm, không chỉ bài có nhãn.

## Kết quả chi tiết về chi phí

k 3000, partition theo ngày, 4 core. Thời gian là thời gian bước, chưa tính khởi động container. Exit 137 là bị kill vì vượt giới hạn RAM.

| Nhánh | n | Thời gian (s) | RAM đỉnh (MB) | Giới hạn |
|---|---:|---:|---:|---|
| full | 19.276 | 58 | 1.207 | 3 GB |
| full | 66.000 | 156 | 1.648 | 3 GB |
| full | 150.000 | 22.600 | 2.897 | 3 GB |
| full | 300.000 | OOM (137) | 3.072 | 3 GB |
| tầng 1 | 19.276 | 183 | 2.923 | 4 GB |
| tầng 1 | 66.000 | 453 | 3.204 | 4 GB |
| tầng 1 | 150.000 | 858 | 3.361 | 4 GB |
| tầng 1 | 300.000 | 1.623 | 3.445 | 4 GB |
| tầng 1 | 500.000 | 2.726 | 3.406 | 4 GB |
| tầng 1 | 1.000.000 | lỗi sau 3.244 s | 4.096 | 4 GB |
| tầng 2 posts | 19.276 | 35 | 456 | 3 GB |
| tầng 2 posts | 66.000 | 44 | 475 | 3 GB |
| tầng 2 posts | 150.000 | 35 | 486 | 3 GB |
| tầng 2 posts | 300.000 | 34 | 460 | 3 GB |
| tầng 2 posts | 500.000 | 33 | 451 | 3 GB |
| tầng 2 repeat | 19.276 | 67 | 1.200 | 3 GB |
| tầng 2 repeat | 66.000 | 165 | 1.663 | 3 GB |
| tầng 2 repeat | 150.000 | OOM (137) | 3.072 | 3 GB |

- **`full`** chạm trần 3 GB ở 150k. UMAP mất 6,3 giờ ở mức này (HDBSCAN chỉ 10 s), nhiều khả năng vì thiếu RAM sát trần. Ở 300k thì bị kill.
- **Tầng 2 `posts`** phẳng: khoảng 450–490 MB và khoảng 35 s ở mọi n, vì nó chỉ thấy 3.000 centroid. Đạt điều kiện RAM của luật.
- **Tầng 2 `repeat`** tăng như `full` và bị kill ở 150k, vì nó lặp lại đủ n điểm.
- **Tầng 1** là phần đắt.
  - Thời gian tăng gần tuyến tính (khoảng 5,4 ms mỗi bài). RAM khoảng 3,2–3,4 GB đến 500k, chủ yếu là heap JVM.
  - Ở 1M, sau 54 phút tầng 1 chạm trần 4 GB và SparkContext bị tắt.
  - Ở n nhỏ nó chậm hơn `full` 3 lần. Spark local không có BLAS native (dùng F2J) và có chi phí khởi tạo Spark.

## Kết luận

1. **Không đạt luật 3.6.4.** Không biến thể nào vừa giảm ≤ 5 điểm vừa không có nhãn tụt.
   - Gần nhất là `k3000-day-posts`: −1,6 điểm, nhưng `halloween` mất ở 1/3 seed.
   - `k10000-random-posts` giảm −2,4 điểm, nhưng tụt 2 nhãn.
2. **Trọng số `repeat` bị loại hẳn.** Nó vừa hỏng chất lượng (−27 đến −40 điểm), vừa không phẳng RAM. Nếu làm tiếp thì chỉ đi theo `posts`.
3. **Tầng 2 `posts` giải quyết đúng chỗ phình RAM** (UMAP/HDBSCAN phẳng theo n). Nhưng nút thắt chuyển sang tầng 1.
   - Trên một máy 4 core, Spark KMeans chậm hơn và tốn RAM hơn `full` ở n hiện tại, và không qua được 1M với 4 GB.
   - Lợi ích chỉ thật khi tầng 1 chạy phân tán hoặc tăng dần (mini-batch, cập nhật theo ngày).
4. **ECCO và Learjet không được cứu.** Hai tầng làm cụm chứa ECCO nhỏ và thuần hơn một chút, nhưng không tách được cụm riêng.
5. **`sample30` (3.6.3)** cũng giảm −5,6 điểm và tụt `california_fitness` trên cửa sổ này. Vẫn là hướng đơn giản hơn để mở rộng theo plan; thí nghiệm này không thay thế 3.6.3.

## Giới hạn

- Khung lab chỉ có 42 tiêu chí, không so được với số series (69,09%). Không đo được dương tính giả hay báo nhầm mỗi ngày vì không phát hiện trend (không LLM).
- Nhiễu seed của UMAP lớn (ARI giữa seed của `full` là 0,57–0,59). Với 3 seed, chênh lệch dưới khoảng 3 điểm khó phân biệt với nhiễu. Một nhãn mất ở 1/3 seed cũng có thể là nhiễu.
- Trọng số `posts` là xấp xỉ: HDBSCAN trên centroid không biết cỡ micro-cluster, chỉ lọc cụm theo tổng số bài sau đó.
- Dữ liệu 300k–1M là bản sao có nhiễu: cấu trúc cụm giống hệt cửa sổ thật, nên chỉ đo chi phí. Một máy, không BLAS native. Chỉ đo chi phí với k 3000, partition theo ngày.

## Đọc lại kết quả và quyết định (02/12/2026)

**Chất lượng: ngang `full`, không chứng minh được tốt hơn hay tệ hơn.** So `k3000-day-posts` với `full`:

| | `full` | `k3000-day-posts` | Hướng |
|---|---|---|---|
| % kỳ vọng đạt | 76,19 | 74,60 | tệ hơn 1,6 điểm |
| Nhãn đạt đủ (trung bình 3 seed) | 4,0 | 5,0 | tốt hơn |
| Độ thuần cụm chứa ECCO | khoảng 0,1 | khoảng 0,2 | tốt hơn, vẫn chưa thành cụm riêng |
| Nhãn tụt | – | `halloween` ở 1/3 seed | tệ hơn |

Chính `full` đổi seed đã có ARI 0,57–0,59 giữa các seed, nên chênh 1,6 điểm với 3 seed nằm trong nhiễu. Biến thể này trượt luật chỉ vì một nhãn mất ở một seed. Các biến thể còn lại (k 1000, partition ngẫu nhiên ở k 1000/3000, `repeat`) tệ rõ.

**Spark chỉ có lợi ở n lớn.** Thời gian cả bước, k 3000, partition theo ngày, 4 core:

| n | `full` | Hai tầng (tầng 1 + tầng 2 `posts`) |
|---:|---|---|
| 66.000 | 156 s | khoảng 500 s, chậm hơn |
| 150.000 | khoảng 6,3 giờ, sát trần 3 GB | khoảng 15 phút |
| 300.000 | OOM | khoảng 28 phút |
| 500.000 | không chạy (dừng sau OOM ở 300k) | khoảng 46 phút |

- Dưới khoảng 100k bài mỗi cửa sổ, Spark trên một máy chỉ thêm chi phí.
- Từ khoảng 150k, gom cụm toàn cục không chạy nổi trên một máy 4 core, 3 GB. Hai tầng vẫn chạy tới 500k. Tải hiện tại khoảng 20k bài mỗi cửa sổ, còn xa điểm vỡ khoảng 7 lần.
- Phần từ 150k trở lên là dữ liệu nhân bản, chỉ đo chi phí, không đo chất lượng.

**Quyết định: tạm gác, không đưa vào pipeline.** Ở quy mô hiện tại hai tầng chậm hơn mà không tốt hơn, nên chưa đáng implement. Mở lại khi số bài mỗi cửa sổ tiến gần khoảng 100k (ví dụ sau khi thêm Group Facebook), hoặc khi có Spark nhiều worker thật.

**Nếu mở lại**, làm theo thứ tự:
1. Chạy lại `k3000-day-posts` và `full` với khoảng 10 seed để biết chênh 1,6 điểm và việc mất `halloween` là thật hay nhiễu. Không gọi LLM, chỉ tốn vài giờ máy.
2. Thử tầng 1 tăng dần theo ngày hoặc mini-batch, thay cho KMeans toàn cửa sổ.

**Điều dùng được ngay:**
- Điểm vỡ của `full` (150k–300k bài với 3 GB) làm số đo chịu tải cho P1 và 3.6.5.
- Nhiễu seed của UMAP (ARI 0,57–0,59) là bằng chứng cho 3.6.1 (độ ổn định cụm).
- Câu cho luận văn: ở quy mô hiện tại không cần Spark cho gom cụm. Từ khoảng 150k bài mỗi cửa sổ, gom cụm toàn cục không chạy nổi trên một máy, còn gom cụm hai tầng với tầng 1 trên Spark chạy được tới 500k mà chất lượng trên cửa sổ thật không giảm có ý nghĩa.
