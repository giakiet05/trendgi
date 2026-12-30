# Đánh giá hiệu năng và khả năng chịu tải hệ thống TrendGi (v0.9.32)

## Mục tiêu

Đo đầy đủ các chỉ số hiệu năng mà đề cương đã hứa trên môi trường local (Docker):

1. **Thông lượng và thời gian từng bước của Pipeline xử lý trên bộ prod (`v0930-prod`, 28 run, 35k–53k bài/run):**
   - Thời gian trung bình, trung vị, min, max của từng bước (`SELECT_DOCUMENTS`, `EMBED_DOCUMENTS`, `FILTER_OFF_QUERY`, `CLUSTER_DOCUMENTS`, `MATCH_TOPICS`, `REVIEW_TOPICS`, `ANALYZE_TOPICS`, `DETECT_TRENDS`, `UPDATE_TRENDS`).
   - Kết hợp phép đo chạy lạnh `CLUSTER_DOCUMENTS` (không dùng `cluster_cache`) và mức tiêu thụ RAM đỉnh (RSS) trên cửa sổ 35,5k, 48,7k và 52,8k bài.
2. **Thông lượng nạp dữ liệu và độ trễ đầu-cuối (Kafka → MongoDB → Kết quả):**
   - Chạy thử nghiệm cô lập trên Kafka và MongoDB test container (`processor-integration-test-*`, không tác động dữ liệu thật): bắn các lô **1.000**, **5.000** và **10.000** bản ghi bài viết tiếng Việt vào Kafka, chạy trực tiếp các hàm xử lý `STORE_OBSERVATIONS` và `BUILD_DOCUMENTS` của processor để đo tốc độ (bài/giây) và thời gian xử lý.
   - Tổng hợp thành độ trễ đầu-cuối (từ lúc bài vào Kafka tới khi hiện xu hướng trên web), tách rõ phần độ trễ xử lý thực tế (khi chạy ngay) và độ trễ chờ lịch chu kỳ 6 giờ trên vận hành thực tế.
3. **Khả năng chịu tải API Server (Go + Redis Cache-Aside + MongoDB):**
   - Bắn tải đồng thời (10, 50, 100 kết nối đồng thời, mỗi mức 10 giây) vào các endpoint đọc chính của API Server trong Docker để đo RPS, độ trễ p50 / p95 / p99 và tỷ lệ lỗi.

## Tiêu chí đạt

- Thời gian 1 chu kỳ pipeline trên cửa sổ đỉnh ~53k bài < 10 phút (dư địa lớn so với chu kỳ lịch 6 giờ), không lỗi run nào.
- Tốc độ nạp & tiền xử lý (`STORE_OBSERVATIONS` + `BUILD_DOCUMENTS`) đạt ≥ 200 bài/giây.
- API Server chịu tải đồng thời 100 kết nối với tỷ lệ lỗi 0% và p95 < 500 ms.
