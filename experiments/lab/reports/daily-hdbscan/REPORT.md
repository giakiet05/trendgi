# Gom cụm theo ngày: UMAP + HDBSCAN từng ngày rồi nối cụm qua các ngày

Ngày 02/12/2026. Chỉ là thí nghiệm: không đổi code pipeline, không ADR, không gọi LLM, không chạy backtest series, không đổi config Mongo.

## Giả thuyết

Pipeline gom cả cửa sổ 7 ngày một lần (UMAP 5 chiều, HDBSCAN min_cluster_size 100). Một sự kiện bùng trong một ngày (ECCO, Learjet) bị pha vào cụm lớn của chủ đề gần nó trải suốt 7 ngày. Lab hai tầng ([REPORT](../two-stage-clustering/REPORT.md)) không cứu được hai ca này. Lần này thử gom từng ngày (một đợt bùng một ngày sẽ đặc so với các bài cùng ngày), sau đó nối các cụm ngày thành topic của cửa sổ.

## Cách chạy

Code ở `experiments/daily-hdbscan/`; số liệu ở `results/quality.json` và `results/cost.json` trong cùng thư mục.

- **Cửa sổ:** giống lab hai tầng: run cuối của `bt-66k-v08-episode` (`01a23045`, đánh giá 04/11/2026 05:00 UTC), gồm 19.276 document. Embedding đã export được dùng lại. Mốc `full-s42/43/44` được chép từ lab hai tầng, nên ARI và luật so cùng một mốc.
- **Tầng A** (`daily.stage_a`): mỗi ngày UTC chạy riêng `reduce` + `cluster` của processor. Tham số UMAP giữ như pipeline; HDBSCAN dùng min_cluster_size 15 / 30 / 50 và min_samples 5. Ngày có ít bài hơn ngưỡng của processor thì để toàn bộ là outlier (không ngày nào của cửa sổ này rơi vào trường hợp đó; ngày 04/11 chỉ có 342 bài).
- **Tầng B** (`daily.link_*`): nối các cụm ngày bằng centroid trong không gian embedding gốc.
  - `cc0.85` / `cc0.9`: thành phần liên thông của đồ thị nối hai cụm ngày khi cosine giữa centroid ≥ ngưỡng (single linkage).
  - `hdb`: UMAP + HDBSCAN trên centroid, trọng số theo số bài như `posts` của lab hai tầng: min_cluster_size = round(100 / cỡ trung bình cụm ngày), tối thiểu 2.
- **Cosine đã center.** Encoder này cho cosine thô quanh 0,95 ngay cả giữa hai bài không liên quan (trung vị giữa các cặp centroid ngày là 0,947). Với cosine thô, ngưỡng 0,85, 0,9, thậm chí 0,95 nối cả 208 cụm ngày thành 1 topic; ở 0,98 vẫn còn một thành phần 166 cụm. Vì vậy `cc` và bước gán outlier dùng vector đã trừ trung bình cửa sổ rồi chuẩn hoá lại, giống cách processor tính query relevance. Trên thang này ngưỡng 0,85 / 0,9 cho 64 / 87 topic (m30, seed 42), cùng cỡ với 43 cụm của `full`. `hdb` vẫn đưa centroid thô vào UMAP, như pipeline đưa vector thô.
- **Topic nhỏ:** không bỏ topic nào vì cỡ. Mỗi cụm ngày đã có ít nhất min_cluster_size của ngày. Bỏ topic dưới 100 bài như pipeline sẽ xoá đúng những đợt bùng một ngày đang cần thử. Với `hdb`, cụm ngày bị HDBSCAN tầng B coi là nhiễu vẫn giữ thành một topic riêng.
- **Outlier của tầng A:**
  - `out`: giữ nguyên là outlier;
  - `asg`: gán vào topic gần nhất khi cosine đã center với centroid topic ≥ 0,55. Ngưỡng 0,55 xấp xỉ phân vị 25 của cosine giữa một bài trong cụm và centroid cụm ngày của nó (m30, seed 42); nó được chốt trước khi chấm điểm.
- **Seed** 42 / 43 / 44: seed dùng cho cả UMAP từng ngày và UMAP tầng B.
- **Chấm:** dùng nguyên `evaluate.py` của lab hai tầng với bộ nhãn `trend-labels-20261127`.
  - % kỳ vọng đạt tính trên 42 tiêu chí.
  - Có ARI so với `full` cùng seed, và ECCO / Learjet có cụm riêng hay không (gom về ≥ 0,5 và độ thuần ≥ 0,5).
  - Luật: giảm không quá 5 điểm và không nhãn nào tụt.
- **Chi phí** (`cost.sh`): mỗi bước một container, 4 core, giới hạn 3 GB; RAM đỉnh đọc từ cgroup. Chỉ dùng dữ liệu thật.

## Kết quả chất lượng

Trung bình 3 seed. "Đổi" là số điểm so với `full`. Bảng đầy đủ cả 18 biến thể nằm trong `results/quality.json`.

| Nhánh | % đạt | Đổi | Nhãn đạt đủ | ARI vs full | ARI nhãn | Số topic | Nhãn tụt |
|---|---|---|---|---|---|---|---|
| **full (mốc)** | 76,19 | – | 4,00 | 1,000 | 0,876 | 39–43 | – |
| d15-cc0.85-asg | 76,19 | 0,00 | 6,33 | 0,523 | 0,870 | 112–120 | – |
| d15-cc0.85-out | 76,19 | 0,00 | 6,33 | 0,473 | 0,844 | 112–120 | – |
| d15-cc0.9-asg | 73,81 | −2,38 | 7,00 | 0,512 | 0,824 | 158–166 | – |
| d15-hdb-asg | 73,81 | −2,38 | 5,33 | 0,513 | 0,833 | 68–78 | halloween, olympia |
| **d30-cc0.85-asg** | **76,98** | **+0,79** | **6,00** | 0,508 | 0,852 | 64–69 | – |
| d30-cc0.85-out | 76,19 | 0,00 | 6,00 | 0,472 | 0,831 | 64–69 | – |
| d30-cc0.9-asg | 72,22 | −3,97 | 6,00 | 0,508 | 0,841 | 87–90 | – |
| d30-hdb-asg | 72,22 | −3,97 | 5,00 | 0,518 | 0,879 | 38–45 | – |
| d50-cc0.85-asg | 65,87 | −10,32 | 4,67 | 0,473 | 0,794 | 43–44 | california_fitness |
| d50-hdb-asg | 65,88 | −10,31 | 3,00 | 0,463 | 0,832 | 21–27 | california_fitness |

- **Đạt luật:** mọi biến thể m15 / m30 dùng `cc` (8 biến thể), cộng `d30-hdb`. Mọi biến thể m50 đều trượt.
- **Lợi ích thật nằm ở số nhãn đạt đủ:** 6–7 so với 4 của `full`. `us_midterms` và `france_unrest` đạt đủ ở 3/3 seed (dưới `full`: 0/3), và không mất nhãn nào `full` đang đạt. Hai nhãn này là chủ đề nhiều ngày, ít bài mỗi ngày; ở `full` chúng bị nhập vào cụm lớn hơn.
- **% đạt** của các biến thể tốt nằm trong khoảng ±1 điểm quanh `full`, tức là trong nhiễu seed (chênh dưới khoảng 3 điểm thì coi là nhiễu).
- **ARI vs full** khoảng 0,46–0,52, ngang mức nhiễu seed của `full` (0,57–0,59) và của lab hai tầng. Phân hoạch khác `full` nhưng không tệ hơn trên nhãn (ARI nhãn 0,83–0,87 so với 0,876).
- **m50 hỏng** vì `california_fitness` mỗi ngày dưới 50 bài nên không thành cụm ngày nào; độ phủ của nó rơi về 0 ở cả 3 seed.
- **`hdb`** cho ít topic nhất nhưng thua `cc` cả về % đạt lẫn ECCO (xem bên dưới). Nó còn kéo theo `halloween` và `olympia` tụt ở m15.
- **Gán outlier (`asg`)** gán khoảng 960–1.330 bài, giảm tỉ lệ outlier từ 8–10% xuống 2–4%. Điểm không đổi hoặc tăng nhẹ (+0,8 ở d30-cc0.85), ARI vs full tăng khoảng 0,04.
- **Topic nhiều ngày:** với `cc0.85`, 31–47 topic gồm cụm của hơn một ngày; phần còn lại là topic một ngày. Cỡ topic: d30-cc0.85 từ 35 đến khoảng 1.530 bài, trung vị khoảng 100–130.

### ECCO và Learjet: giả thuyết chính

**Không biến thể nào cho ECCO hay Learjet một cụm riêng** (0/3 seed ở cả 18 biến thể). Tuy vậy, độ thuần tăng gấp 3–10 lần so với `full`.

| Nhánh | ECCO: gom về / độ thuần / cỡ cụm (3 seed) | Learjet: gom về / độ thuần / cỡ cụm |
|---|---|---|
| full | 1,00 / 0,08–0,14 / 266–453 | 0,93 / 0,03–0,14 / 189–815 |
| d15-cc0.85-out | 0,62–0,68 / 0,42–0,44 / 55–60 | 0,97 / 0,37 / 75 |
| d30-cc0.85-out | 0,84–0,86 / 0,32–0,44 / 76–101 | 0,97 / 0,37 / 75 |
| d30-cc0.85-asg | 0,84–0,97 / 0,29–0,45 / 78–110 | 0,97 / 0,33–0,34 / 83–84 |
| d15-hdb-out | 0,95–0,97 / 0,20–0,28 / 127–179 | 0,55–0,97 / 0,24–0,37 / 43–116 |
| d30-hdb-asg | 0,84–0,89 / 0,06–0,28 / 113–593 | 0,97 / 0,07–0,08 / 361–385 |
| d50-cc0.85-out | 0,84–0,86 / 0,32–0,44 / 76–101 | 0,03–0,55 / ≤ 0,19 / 64–121 |

- **ECCO** (37 bài có nhãn chắc chắn; 32 bài ngày 03/11).
  - Ở `full`, cụm chứa ECCO trải 8 ngày, 266 bài, trong đó 225 bài là nhiễu (tin lương thưởng / lao động).
  - Với `cc`, cụm đó chỉ còn lát ngày 03/11 (55–76 bài). Lát này không bị nối sang ngày khác, nên phần pha loãng qua các ngày biến mất.
  - Phần còn lại là pha loãng trong cùng ngày: ở d15-cc0.85, cụm (seed 42) gồm 23 bài ECCO chắc chắn, 3 bài ECCO chưa chắc và 28 bài nhãn nhiễu cùng ngày. Độ thuần vì vậy dừng ở khoảng 0,42–0,45.
  - Cụm ngày nhỏ hơn (m15) thuần hơn nhưng tách ECCO thành 2–3 mảnh, nên gom về chỉ còn 0,62.
- **Learjet** (29 bài nhắc tên).
  - Với `cc` ở m15 / m30, 28/29 bài nằm trong một cụm 75 bài ở mọi seed (`full`: cụm 189–815 bài).
  - Độ thuần 0,37 là cận dưới: nó chỉ đếm bài có chữ "learjet". Các bài cùng vụ tai nạn mà không nhắc tên máy bay bị tính là bài lạc.
  - m50 làm Learjet rã ra (gom về 0,03): đợt bùng không đủ 50 bài trong một ngày.
- **`hdb` không giúp ECCO:** UMAP tầng B kéo cụm ngày của ECCO về chung topic lương thưởng nhiều ngày (cỡ cụm tăng lên tới khoảng 600 bài).

## Chi phí (dữ liệu thật)

Seed 42, 4 core, giới hạn 3 GB. "Bước" là thời gian trong script, "Container" tính cả khởi động.

| Dữ liệu | Bước | Bước (s) | Container (s) | RAM đỉnh (MB) |
|---|---|---:|---:|---:|
| 19.276 | full | 86 | 89 | 1.195 |
| 19.276 | tầng A m15 | 153 | 155 | 938 |
| 19.276 | tầng A m30 | 153 | 155 | 932 |
| 19.276 | tầng A m50 | 184 | 187 | 934 |
| 19.276 | tầng B `cc0.85` / `cc0.9` (gồm gán outlier) | 1,1–1,5 | 2–3 | 422–438 |
| 19.276 | tầng B `hdb` | 28–32 | 30–34 | 777–845 |
| 66k | tất cả | chưa đo | | |

- **Ở 19k, tầng A chậm hơn `full` khoảng 1,8 lần nhưng ít RAM hơn khoảng 260 MB.**
  - Nó chạy 8 lần UMAP nối tiếp, một lần cho mỗi ngày.
  - Ngày đầu tốn 36 s cho 1.184 bài, chủ yếu là JIT của numba và pynndescent; ngày đông nhất (4.321 bài) tốn khoảng 46 s.
  - RAM đỉnh do ngày lớn nhất quyết định, không phải cả cửa sổ.
- **Tầng B `cc` gần như miễn phí** (khoảng 1 s). `hdb` tốn khoảng 30 s, chủ yếu là khởi động UMAP.
- **66k thật: chưa đo.** Cần export mọi document được giữ của `bt-66k-v08-episode` từ Mongo (`export_corpus.py`, chỉ đọc), nhưng lệnh này bị chặn trong session vì nó đọc file `.env` của deploy để lấy URI. Khi có `data/corpus`, chạy `./cost.sh corpus` để điền dòng này.
- **Cách RAM tăng theo n:** RAM của tầng A tăng theo cỡ ngày lớn nhất, không theo cả cửa sổ. Thời gian tăng gần tuyến tính theo số ngày. Đây là lập luận, chưa phải số đo ở 66k.

## Kết luận

1. **Giả thuyết chính không đạt:** gom theo ngày không cho ECCO hay Learjet cụm riêng theo ngưỡng 0,5 / 0,5. Nó làm cụm chứa hai ca này nhỏ đi 3–10 lần và thuần hơn (ECCO khoảng 0,44, Learjet ≥ 0,37), nhưng chưa qua ngưỡng. Phần chặn lại là pha loãng trong cùng ngày, do bài cùng chủ đề rộng (lương thưởng, tai nạn hàng không) đăng cùng ngày.
2. **Về chất lượng chung, gom theo ngày với `cc0.85` đạt luật và ít nhất ngang `full`.** `d30-cc0.85-asg` được 76,98% (+0,8 điểm, trong nhiễu) và 6 nhãn đạt đủ so với 4: thêm `us_midterms` và `france_unrest` ở cả 3 seed, không nhãn nào tụt. Đây là lần đầu một nhánh thay thế cho thêm nhãn đạt đủ một cách ổn định qua seed.
3. **Cấu hình nên giữ nếu đi tiếp:** daily min_cluster_size 30, nối bằng thành phần liên thông ở cosine đã center 0,85, gán outlier ở 0,55. Không dùng m50 (mất nhãn nhỏ), không dùng `hdb` (gom lại ECCO vào chủ đề rộng, tụt nhãn ở m15).
4. **Đánh đổi:** số topic tăng (64–69 so với 39–43), nhiều topic chỉ một ngày. Với detect trend và LLM đặt tên, điều này nghĩa là nhiều cụm hơn phải xử lý mỗi run; tác động lên chi phí LLM và dương tính giả chưa đo.

## Giới hạn

- Khung lab 42 tiêu chí, không phát hiện trend, không LLM. Chưa đo dương tính giả, báo nhầm mỗi ngày, hay việc khớp topic qua các run (chuỗi run của series).
- Ba seed, một cửa sổ. Chênh dưới khoảng 3 điểm là nhiễu. Hai nhãn được thêm đạt ở 3/3 seed nên ít khả năng là nhiễu, nhưng mới thấy trên một cửa sổ.
- Cosine đã center là thay đổi so với brief (brief ghi ngưỡng 0,85 / 0,9 trên cosine thô, mà với encoder này thì cosine thô gộp mọi thứ). Ngưỡng gán 0,55 chọn từ một seed và một m.
- Single linkage có thể nối chuỗi: topic lớn nhất của d30-cc0.85 khoảng 1.500 bài, ngang cụm lớn nhất của `full`, nên chưa thấy nối chuỗi quá đà. Ngưỡng 0,9 tránh được điều này nhưng làm vỡ topic nhiều ngày (−4 điểm).
- Ngày tính theo UTC; một đợt bùng vắt qua nửa đêm UTC (07:00 giờ Việt Nam) bị chia đôi giữa hai cụm ngày và chỉ còn nhờ tầng B nối lại.
- Chi phí 66k chưa đo (xem trên).
