# Tổng hợp kết quả thực nghiệm TrendGi (v0.9.30 – v0.9.32)

**Hệ thống đã có đủ toàn bộ số liệu thực nghiệm cần thiết để viết Chương 6 báo cáo khóa luận và bảo vệ.** Bộ dữ liệu kết quả chính là bộ dữ liệu vận hành thật **prod** (`benchmark-prod-v1`, chuỗi `v0930-prod`, 28 chu kỳ từ 08/12 đến 14/12/2026, quy mô 36.155 đến 53.204 bài viết mỗi chu kỳ từ cả 5 nguồn: Facebook, Threads, TikTok, YouTube và báo điện tử).

Tài liệu này gom toàn bộ số liệu chính vào một chỗ và dẫn link về từng báo cáo thí nghiệm chi tiết trong `experiments/`.

---

## 1. Chất lượng phát hiện chủ đề và xu hướng (Bộ prod — `v0930-prod`)

**Đạt 6 trên 7 tiêu chí kiểm chuẩn.** Bản `v0.9.30` giải quyết dứt điểm cả 3 lỗi lớn nhắm tới (trùng tên chủ đề, gộp trễ sang chu kỳ sau và mô tả hẹp hơn tên), không sinh xu hướng trùng và giữ tỷ lệ nhận diện sự kiện ổn định. Tiêu chí duy nhất trượt là số cặp sự kiện cấm bị gộp (11 so với mức cho phép 10). Từ `v0.9.30` lên `v0.9.32` không thay đổi thuật toán gom cụm, ghép chủ đề hay luật mở xu hướng, nên không cần backtest lại.

| Chỉ số đánh giá | v0.9.29 | v0.9.30 | Mức đạt | Kết luận |
|---|---:|---:|---|---|
| Chủ đề đang hoạt động trùng nguyên tên ở cuối mỗi chu kỳ | Có | **0** | 0 ở mọi chu kỳ | Đạt |
| Chủ đề trùng phải chờ chu kỳ sau mới gộp | 11 | **0** | Tối đa 3 | Đạt |
| Chủ đề có mô tả hẹp hơn tên (đọc tay) | 3/78 | **0/74** | Tối đa 1 | Đạt |
| Sự kiện có đúng một chủ đề ở cuối chuỗi | 72/89 | **70/89** | Từ 70/89 | Đạt |
| Sự kiện bị chia làm nhiều chủ đề | 2 | **1** | Tối đa 2 | Đạt |
| Cặp sự kiện cấm bị gộp chung | 8 | **11** | Tối đa 10 | **Chưa đạt** |
| Xu hướng lẫn chuyện (đọc chặt) | 8 | **8** | Tối đa 9 | Đạt |

**Các chỉ số bổ trợ của `v0930-prod`:**
- Tổng số xu hướng mở trong 7 ngày: **49** (0 xu hướng trùng).
- Sự kiện thuộc danh sách nên mở xu hướng đã mở: **37/37**.
- Đọc xu hướng thực tế: 5 xu hướng bị lẫn rõ, 3 xu hướng sát mức (tổng 8 khi đọc chặt).
- Độ ổn định kỹ thuật: đủ 28/28 chu kỳ thành công, không chu kỳ nào lỗi.

Chi tiết: [experiments/v0930-backtest/REPORT.md](../../experiments/v0930-backtest/REPORT.md).

---

## 2. Chất lượng gom cụm

### 2.1. Chỉ số nội tại trên bộ prod (DBCV và Silhouette)

**Dương và ổn định trên cả 28/28 cửa sổ của bộ prod.** Cấu hình hiện hành: embedding `multilingual-e5-large-instruct` (1024 chiều) trừ tâm cửa sổ, giảm chiều UMAP 5 chiều (`n_neighbors=10`, `min_dist=0.0`, `metric=cosine`), gom cụm HDBSCAN (`min_cluster_size=100`, `min_samples=5`, `cluster_selection_method=eom`).

| Chỉ số (28 cửa sổ `v0930-prod`) | Trung bình | Độ lệch chuẩn | Trung vị | Min – Max |
|---|---:|---:|---:|---|
| Số bài đưa vào gom cụm | 46.653 | 5.399 | 48.217 | 35.495 – 52.777 |
| Số cụm phát hiện | 113,5 | 9,0 | 113,5 | 98 – 132 |
| Tỷ lệ bài nhiễu (outlier) | 21,1% | 2,3% | 20,9% | 16,7% – 25,2% |
| **DBCV** (không gian UMAP 5D, giữ outlier) | **0,314** | 0,032 | 0,319 | 0,235 – 0,379 |
| **Silhouette (UMAP 5D, Euclidean)** | **0,622** | 0,025 | 0,627 | 0,566 – 0,669 |
| **Silhouette (Embedding 1024D, Cosine)** | **0,156** | 0,013 | 0,160 | 0,127 – 0,185 |

Kiểm chứng chạy lạnh trên 3 cửa sổ đại diện (nhỏ nhất 35,5k, trung vị 48,7k, đỉnh 52,8k bài) cho thấy Silhouette gần như không đổi khi tăng cỡ mẫu từ 5.000 lên 10.000 điểm (lệch tối đa `0,007`), còn DBCV giữ dương rõ rệt (`0,222–0,336`).

Chi tiết: [experiments/v0932-clustering-metrics/REPORT.md](../../experiments/v0932-clustering-metrics/REPORT.md).

### 2.2. Chọn đặc trưng gom cụm và chỉ số ARI (Giai đoạn thiết kế)

Để chọn phương án biểu diễn đặc trưng cho HDBSCAN (`min_cluster_size=100`, `min_samples=5`), hệ thống đối chứng 3 biến thể trên tập thử nghiệm thiết kế (trung bình 3 seed, corpus `full`, nhãn do LLM gán):

| Biến thể HDBSCAN (`mcs=100`, `min_samples=5`) | % tiêu chí đạt | ARI | Báo sai (TB/seed) | Nhận xét chọn lựa |
|---|---:|---:|---:|---|
| Embedding thô (không trừ tâm) | 67,88% | 0,663 | 16,00 | Bị lệch hướng chung của cửa sổ |
| **Embedding trừ tâm cửa sổ (đang dùng)** | **67,88%** | **0,780** | 15,33 | **Chọn:** tăng mạnh ARI (+0,117) mà không thêm độ phức tạp |
| Trừ tâm + TF-IDF (hybrid) | 68,48% | 0,888 | 14,33 | Nhóm sự kiện lớn chỉ tăng +0,3/27 tiêu chí, không đáng thêm TF-IDF |

Chi tiết: [experiments/hdbscan-fair-comparison/REPORT.md](../../experiments/hdbscan-fair-comparison/REPORT.md).

---

## 3. Chất lượng phân tích LLM (Jev 1.16 và DeepSeek V4.1 Flash)

**Tỷ lệ tuân thủ lược đồ JSON đạt 99,69% đến 100%. Độ bám bài đạt tốt trên nhóm mở xu hướng (0% sai sự thật), nhưng còn 3 lỗi ở nhóm chủ đề nhỏ không mở xu hướng khi tắt suy luận.**

### 3.1. Tỷ lệ tuân thủ lược đồ JSON (28 run `v0930-prod`)

| Model và vai trò | Bước / Lời gọi | Tổng lượt (cả cache) | Gọi API thật | Đạt (OK) | Từ chối / Lỗi | Thiếu (Incomplete) | Tỷ lệ đạt |
|---|---|---:|---:|---:|---:|---:|---:|
| **DeepSeek V4.1 Flash** (viết JSON) | `ANALYZE_TOPICS` | 512 | 318 | 511 (317 API) | 0 | 1 (Run 10) | **99,69% API** (99,80% tổng) |
| **DeepSeek V4.1 Flash** (viết JSON) | Chia & tóm tắt khía cạnh | 775 | – | 775 | 0 | 0 | **100,0%** |
| **Jev 1.16** (chấm quyết định) | `MATCH_TOPICS` | > 5.100 cụm | – | Toàn bộ | 0 | 0 | **100,0%** |
| **Jev 1.16** (chấm quyết định) | `REVIEW_TOPICS` | 1.195 | – | 1.195 | 0 | 0 | **100,0%** |
| **Jev 1.16** (chấm quyết định) | `ANALYZE_TOPICS` | 1.914 | – | 1.914 | 0 | 0 | **100,0%** |

### 3.2. Độ bám bài của bản tóm tắt (Mẫu 20 chủ đề, 81 nhận định, 360 bài gốc)

Đọc mẫu phân tầng (`seed=42`, gồm 12 chủ đề mở xu hướng và 8 chủ đề không mở xu hướng). **Người đọc mẫu là trợ lý LLM đối chiếu trực tiếp với 18 bài viết nguồn của mỗi chủ đề, không gọi API ngoài.**

| Chỉ số | Toàn mẫu (20 chủ đề, 81 nhận định) | Nhóm mở trend (12 chủ đề, 48 nhận định) | Nhóm không mở trend (8 chủ đề, 33 nhận định) |
|---|---:|---:|---:|
| Không lạc đề (No off-topic) | **20/20 (100,0%)** | 12/12 (100,0%) | 8/8 (100,0%) |
| Độ tập trung (Focus) | **79/81 (97,5%)** | 48/48 (100,0%) | 31/33 (93,9%) |
| Bám bài trực tiếp (`SUPPORTED`) | **67/81 (82,7%)** | 40/48 (83,3%) | 27/33 (81,8%) |
| Kế thừa từ chu kỳ trước (ngoài 18 bài cuối) | 11/81 (13,6%) | 8/48 (16,7%) | 3/33 (9,1%) |
| Sai sự thật hoặc lỗi sinh văn bản | **3/81 (3,7%)** | **0/48 (0,0%)** | 3/33 (9,1%) |

Ba lỗi ghi nhận đều rơi vào nhóm chủ đề nhỏ không mở xu hướng: 1 ca nhầm số công nhân trên công trường thành số người theo dõi tiến độ (*Sân vận động VinFast – Trống Đồng*), 1 ca lọt câu tự nhắc định dạng prompt (*JBL Fest 2026*) và 1 ca lặp nội dung kèm cắt cụt câu cuối (*2 Ngày 1 Đêm Mùa 5*) khi bật chế độ tiết kiệm `reasoning_effort=none`.

Chi tiết: [experiments/v0932-llm-quality/REPORT.md](../../experiments/v0932-llm-quality/REPORT.md).

---

## 4. Hiệu năng và khả năng chịu tải

**Đạt cả 3 tiêu chí về tốc độ nạp, thời gian chu kỳ và chịu tải API.**

### 4.1. Thông lượng nạp và tiền xử lý từ Kafka (Docker cô lập)

| Cỡ lô (bài) | Ghi vào Kafka | `STORE_OBSERVATIONS` | `BUILD_DOCUMENTS` | Tổng ingest | Thông lượng ingest |
|---:|---:|---:|---:|---:|---:|
| 1.000 (cold Spark) | 0,025s | 11,257s (88,8 bài/s) | 2,523s (396,3 bài/s) | 13,836s | 72,3 bài/s |
| 5.000 (warm Spark) | 1,050s | 4,803s (1.041 bài/s) | 3,035s (1.647 bài/s) | 7,966s | **627,7 bài/s** |
| **10.000 (warm Spark)** | 0,737s | **2,748s (3.639 bài/s)** | **3,273s (3.055 bài/s)** | **6,079s** | **1.645,0 bài/s** |

### 4.2. Thời gian chu kỳ Pipeline và Độ trễ đầu-cuối (Bộ prod, 36k–53k bài/run)

- **Thời gian trung bình 1 chu kỳ (28 run `v0930-prod`, có cache cụm):** **157,9 giây (2,63 phút)**, trung vị 154,0 giây, p95 226,0 giây, tối đa 258,0 giây (thông lượng hiệu dụng **309,7 bài/giây**). Hai bước chiếm nhiều thời gian nhất là gọi LLM ở `MATCH_TOPICS` (63,7s) và `ANALYZE_TOPICS` (47,8s).
- **Bước gom cụm chạy lạnh (không cache):** mất **41,1 giây** cho cửa sổ 48.674 bài và 52.777 bài (UMAP ~37s, HDBSCAN ~1,1s), RAM đỉnh **2.040 MiB RSS**. Tổng 1 chu kỳ chạy lạnh cụm ước tính khoảng **3,3 phút** (tối đa < 5 phút, chiếm dưới 1,5% chu kỳ lịch 6 giờ).
- **Độ trễ đầu-cuối (Kafka → Hiển thị kết quả):**
  - **Độ trễ xử lý thực tế (khi chu kỳ chạy ngay):** khoảng **3,5 đến 5 phút** (6–8s ingest + ~3,3–5 phút pipeline, cộng thêm thời gian embed bài mới qua API ngoài).
  - **Độ trễ chờ lịch chu kỳ:** từ 0 đến tối đa **6 giờ** (trung bình 3 giờ) theo thiết kế vi lô 6 giờ/lần.

### 4.3. Khả năng chịu tải API Server (Go + Redis Cache-Aside)

Thử tải 10 giây mỗi mức trên container `overhaul-server-1` (tổng 365.754 request, **0% lỗi**):

| Endpoint | 10 kết nối (RPS / p95) | 50 kết nối (RPS / p95) | 100 kết nối (RPS / p95) | Tỷ lệ lỗi |
|---|---|---|---|---:|
| `GET /api/public/v1/rankings/hot` | 7.534 / 3,13 ms | 7.912 / 19,04 ms | **5.982 / 48,27 ms** | **0,0%** |
| `GET /api/public/v1/stats/today` | 5.043 / 4,72 ms | 5.412 / 27,36 ms | **4.649 / 57,13 ms** | **0,0%** |

Chi tiết: [experiments/v0932-performance/REPORT.md](../../experiments/v0932-performance/REPORT.md).

---

## 5. Kiểm thử tự động toàn hệ thống (`v0.9.32`, trong Docker)

**Đạt 100% (0 lỗi) trên tất cả các phân hệ.** Toàn bộ thực thi trong Docker cô lập trên mã nguồn `v0.9.32` (`origin/dev` `e45b974e`):

| Phân hệ | Kết quả đạt | Ghi chú |
|---|---:|---|
| API Server (Go 1.27.4) | **484/484 hàm** (1.022 subtest) | 37 package, `-race`, MongoDB 7 cô lập, `go vet` đạt |
| Processor (Unit test) | **339/339** | 71,5s |
| Processor (Integration) | **81/81** | Kafka 3.8 + MongoDB 7 cô lập |
| Scrapers (6 module: shared, news, youtube, threads, facebook, tiktok) | **746/746** (4 skipped) | Shared 137, News 61, YouTube 80, Threads 105, Facebook 122, TikTok 241 |
| Website quản trị (`admin-web`) | **335/335** | 48 file test, `tsc` và ESLint đạt |
| Website người dùng (`user-web`) | **22/22** | 7 suite, Astro SSR build thành công |
| **Tổng cộng** | **2.007 đạt** (2.545 gồm Go subtest) | 4 skipped có điều kiện, **0 lỗi** |

Chi tiết: [experiments/v0932-automated-tests/REPORT.md](../../experiments/v0932-automated-tests/REPORT.md).

---

## 6. Giới hạn cần nêu thẳng trong báo cáo

1. **Nguồn đáp án bộ prod (`benchmark-prod-v1`):** Danh sách 89 sự kiện do trợ lý LLM tổng hợp từ kết quả hai chuỗi chạy cũ và tác giả duyệt lại. Bộ này đo được chủ đề trùng, chủ đề lẫn và gộp nhầm, nhưng **không đo được số sự kiện bị hệ thống bỏ sót hoàn toàn**.
2. **Tỷ lệ mở xu hướng 37/37 không phải thành tích tuyệt đối:** Danh sách 37 sự kiện nên mở xu hướng được rút từ các sự kiện mà cả hai chuỗi cũ từng mở, nên chỉ phản ánh việc bản mới không làm mất những xu hướng đã biết.
3. **Nguy cơ khớp quá mức (overfit) trên bộ dữ liệu kiểm thử:** Các luật ghép chủ đề và mở xu hướng được tinh chỉnh dựa trên phân tích lỗi của chính tập dữ liệu 7 ngày này, chưa kiểm chứng trên một tập dữ liệu mới hoàn toàn độc lập.
4. **Không tính ARI trên bộ prod:** Đáp án bộ prod không gán nhãn từng bài độc lập nên không tính ARI để tránh thiên lệch tự quy chiếu. Số ARI `0,780` chỉ dùng ở phần thiết kế chọn đặc trưng gom cụm (lấy từ tập thử nghiệm cũ có nhãn do LLM gán).
5. **Độ đúng phân loại cảm xúc (Sentiment accuracy) chưa đo:** Đề cương có đề cập chỉ số này nhưng cần gán nhãn cảm xúc độc lập cho tập bài viết; hệ thống giữ quyết định không gán nhãn thêm nên ghi nhận đây là giới hạn chưa đo.
6. **Người đọc đánh giá độ bám bài và xu hướng lẫn:** Cả việc đọc 49 xu hướng của `v0930-prod` lẫn đọc 20 mẫu bám bài tóm tắt đều do trợ lý LLM thực hiện, chưa có người đánh giá độc lập bên thứ ba.
7. **Hiệu năng đo trên local và chưa benchmark Spark đa máy:** Thời gian `EMBED_DOCUMENTS` trong `v0930-prod` chủ yếu đọc lại vector sẵn có (chưa cộng độ trễ gọi API embedding cho bài mới phát sinh); benchmark phân tán Spark nhiều node tạm chưa thực hiện trong đợt đo này.
