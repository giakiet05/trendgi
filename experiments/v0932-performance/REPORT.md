# Kết quả đo hiệu năng và khả năng chịu tải hệ thống TrendGi (v0.9.32)

**Đạt toàn bộ 3 tiêu chí hiệu năng và chịu tải.** Nạp và tiền xử lý từ Kafka qua Spark vào MongoDB đạt **1.645 bài/giây** ở lô 10.000 bài; toàn bộ một chu kỳ pipeline trên bộ prod (36k–53k bài) hoàn tất trung bình **2,6 phút** (chạy lạnh không cache khoảng **3,3 phút**, RAM đỉnh **2,04 GiB**); API Server chịu tải 100 kết nối đồng thời với **0% lỗi** và độ trễ p95 dưới **58 ms**.

## 1. Thông lượng nạp và tiền xử lý từ Kafka (`SEAL_INPUT` → `STORE_OBSERVATIONS` → `BUILD_DOCUMENTS`)

Đo trực tiếp trên cụm Kafka và MongoDB cô lập trong Docker (`processor-integration-test`, Spark local mode, không ảnh hưởng dữ liệu thật) với các bản ghi bài viết tiếng Việt theo đúng contract v2 của scraper.

| Cỡ lô (bài) | Ghi vào Kafka | `STORE_OBSERVATIONS` (Kafka → Mongo) | `BUILD_DOCUMENTS` (tiền xử lý) | Tổng thời gian ingest | Thông lượng ingest | Ghi chú |
|---:|---:|---:|---:|---:|---:|---|
| 1.000 | 0,025s (39.507 bài/s) | 11,257s (88,8 bài/s) | 2,523s (396,3 bài/s) | 13,836s | 72,3 bài/s | Gồm ~9s khởi động JVM Spark lần đầu |
| 5.000 | 1,050s (4.764 bài/s) | 4,803s (1.041,0 bài/s) | 3,035s (1.647,4 bài/s) | 7,966s | **627,7 bài/s** | Spark đã warm |
| **10.000** | 0,737s (13.575 bài/s) | **2,748s (3.638,7 bài/s)** | **3,273s (3.055,4 bài/s)** | **6,079s** | **1.645,0 bài/s** | Spark đã warm, 100% lưu sạch |

## 2. Thời gian từng bước và thông lượng toàn Pipeline trên bộ prod (`v0930-prod`, 28 run)

Thống kê từ 28 run liên tiếp trên bộ prod (08/12 đến 14/12/2026, trung bình 47.244 bài/run, thấp nhất 36.155, đỉnh 53.204 bài), kết hợp phép đo chạy lạnh `CLUSTER_DOCUMENTS` không dùng cache từ [v0932-clustering-metrics/REPORT.md](../v0932-clustering-metrics/REPORT.md).

| Bước pipeline | Trung bình | Trung vị | p95 | Thấp nhất | Cao nhất | Ghi chú |
|---|---:|---:|---:|---:|---:|---|
| `SELECT_DOCUMENTS` | 3,31s | 2,81s | 6,64s | 1,34s | 9,43s | Lọc ~47k bài từ cửa sổ 7 ngày |
| `EMBED_DOCUMENTS` | 5,32s | 4,47s | 14,34s | 1,76s | 17,81s | Dùng lại vector đã tạo trong bộ prod |
| `FILTER_OFF_QUERY` | 11,32s | 10,90s | 15,73s | 3,79s | 16,78s | Cổng lọc bài lệch từ khóa |
| `CLUSTER_DOCUMENTS` (có cache) | 3,54s | 3,07s | 5,30s | 2,02s | 12,06s | Trúng `cluster_cache` trong backtest |
| `CLUSTER_DOCUMENTS` (**chạy lạnh**, 48,7k–52,8k bài) | **41,07s** | 41,07s | – | 41,07s | 79,15s* | UMAP ~37s, HDBSCAN ~1,1s, RAM đỉnh **2.040 MiB** (*79,15s gồm JIT lần đầu) |
| `MATCH_TOPICS` | 63,73s | 63,42s | 85,10s | 33,20s | 124,94s | Gọi Jev 1.16 + bước gom lại phần bị bỏ |
| `REVIEW_TOPICS` | 8,07s | 8,19s | 14,37s | 0,02s | 21,59s | Soát chủ đề và cặp trùng |
| `ANALYZE_TOPICS` | 47,84s | 46,06s | 78,85s | 24,46s | 153,83s | Gọi DeepSeek V4.1 Flash viết tóm tắt + facets |
| `DETECT_TRENDS` | 4,26s | 3,45s | 9,95s | 1,27s | 15,31s | Luật mở xu hướng |
| `UPDATE_TRENDS` | 0,47s | 0,39s | 0,95s | 0,25s | 1,84s | Cập nhật vòng đời xu hướng |
| **Tổng 1 run (backtest có cache cụm)** | **157,91s (2,63 phút)** | **153,98s** | **225,98s** | 93,99s | 257,98s | Thông lượng hiệu dụng **309,7 bài/giây** (205,5–414,3) |
| **Tổng 1 run (ước tính chạy lạnh cụm)** | **~195s (~3,3 phút)** | ~192s | ~264s | – | ~296s (< 5 phút) | Chiếm < 1,5% chu kỳ lịch 6 giờ (21.600s) |

- **Điểm nghẽn chính của pipeline:** Hai bước gọi LLM (`MATCH_TOPICS` chiếm ~40% và `ANALYZE_TOPICS` chiếm ~30% thời gian run) và bước giảm chiều `UMAP` (~37s khi chạy lạnh). HDBSCAN bản thân chỉ tốn ~1,0–1,1 giây cho 52.777 bài.
- **Tài nguyên bộ nhớ:** Cửa sổ đỉnh 52.777 bài (1024 chiều float32) đạt mức đỉnh **2.040 MiB RSS** (~2,0 GB), nằm gọn trong giới hạn RAM một node.

## 3. Độ trễ đầu-cuối (End-to-End Latency: Kafka → Hiển thị kết quả)

Do TrendGi vận hành theo mô hình **vi lô theo lịch (scheduled micro-batch)** mỗi 6 giờ (neo 05:00 giờ Việt Nam), độ trễ từ lúc một bài viết đi vào Kafka đến khi xuất hiện trên giao diện gồm hai phần tách bạch:

1. **Độ trễ xử lý thực tế (khi run bắt đầu ngay):**
   - Nạp & tiền xử lý (lô 5.000–10.000 bài mới trong 6 giờ): **6–8 giây**.
   - Xử lý gom cụm, ghép chủ đề, phân tích LLM và cập nhật xu hướng (chạy lạnh cụm): **~3,3 phút** (tối đa ~5 phút ở cửa sổ đỉnh 53k bài, chưa tính thời gian tạo embedding qua API ngoài cho phần bài mới).
   - Tổng độ trễ xử lý: **khoảng 3,5–5 phút** (cộng thêm thời gian embed bài mới tùy lưu lượng).
2. **Độ trễ chờ lịch chu kỳ (scheduling latency):**
   - Bài viết mới cào vào Kafka phải chờ tới mốc chạy gần nhất (từ 0 đến tối đa **6 giờ**, trung bình **3 giờ**). Đây là đánh đổi thiết kế có chủ đích để gom đủ mật độ bài viết và tiết kiệm chi phí LLM.

## 4. Khả năng chịu tải API Server (Go + Redis Cache-Aside)

Đo trực tiếp trên container `overhaul-server-1` (Go HTTP server kết nối Redis `overhaul-cache-1` và MongoDB `trend_overhaul`), bắn tải liên tục 10 giây ở từng mức đồng thời (10, 50, 100 kết nối song song):

| Endpoint | Kết nối đồng thời | Tổng request | Tỷ lệ lỗi | Thông lượng (RPS) | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `GET /api/public/v1/rankings/hot` | 10 | 75.359 | 0,0% | **7.534** | 1,06 | 3,13 | 4,58 | 10,73 |
| `GET /api/public/v1/rankings/hot` | 50 | 79.183 | 0,0% | **7.912** | 4,02 | 19,04 | 29,77 | 74,35 |
| `GET /api/public/v1/rankings/hot` | 100 | 60.001 | 0,0% | **5.982** | 10,26 | 48,27 | 74,02 | 165,15 |
| `GET /api/public/v1/stats/today` | 10 | 50.442 | 0,0% | **5.043** | 1,59 | 4,72 | 6,84 | 16,88 |
| `GET /api/public/v1/stats/today` | 50 | 54.188 | 0,0% | **5.412** | 6,01 | 27,36 | 42,20 | 95,28 |
| `GET /api/public/v1/stats/today` | 100 | 46.581 | 0,0% | **4.649** | 14,50 | 57,13 | 84,63 | 176,74 |

- Tổng cộng **365.754 request** trong 60 giây thử tải, **0 lỗi (0,00%)**. Ở tải 100 kết nối đồng thời, độ trễ p95 đạt `48,3 ms` (`/rankings/hot`) và `57,1 ms` (`/stats/today`), tốt hơn nhiều so với mục tiêu `< 500 ms`.

## Giới hạn

- Phép đo được thực hiện trên máy local (Docker), chưa đo phân tán Spark nhiều node (vì giai đoạn hiện tại tạm bỏ qua benchmark Spark đa máy).
- Thời gian `EMBED_DOCUMENTS` trong `v0930-prod` chủ yếu là đọc lại vector đã tạo sẵn (0 bài embed mới); trên vận hành thực tế, bước này sẽ cộng thêm thời gian gọi dịch vụ embedding ngoài cho lượng bài mới phát sinh trong 6 giờ.

## File kết quả

- [results/kafka_ingest_benchmark.json](results/kafka_ingest_benchmark.json): kết quả benchmark ingest 1k / 5k / 10k bài.
- [results/v0930_prod_pipeline_timing.json](results/v0930_prod_pipeline_timing.json): thời gian từng bước trên 28 run `v0930-prod`.
- [results/api_load_test.json](results/api_load_test.json): kết quả chịu tải API Server ở 10 / 50 / 100 kết nối.
- [bench_kafka_ingest.py](bench_kafka_ingest.py): script benchmark ingest cô lập.
