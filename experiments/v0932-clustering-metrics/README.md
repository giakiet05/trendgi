# Đo chất lượng gom cụm nội tại (DBCV và Silhouette) trên bộ prod

## Mục tiêu

Đo hai chỉ số chất lượng gom cụm không cần nhãn mà đề cương đã hứa (**DBCV** và **Silhouette**) cho cấu hình gom cụm hiện hành của TrendGi `v0.9.30`–`v0.9.32` (embedding `multilingual-e5-large-instruct` 1024 chiều trừ tâm cửa sổ, UMAP 5 chiều `n_neighbors=10`, `min_dist=0.0`, `metric=cosine`, `seed=42`, HDBSCAN `min_cluster_size=100`, `min_samples=5`, `cluster_selection_method=eom`) trên toàn bộ 28 cửa sổ của bộ prod (`v0930-prod`, từ 08/12 đến 14/12/2026).

## Chỉ số và cách tính

Sử dụng đúng hàm `cluster_validity` trong `apps/processor/src/trend_processor/processing/clustering.py`:

1. **DBCV (`dbcv_milli / 1000`):** Tính bằng `hdbscan.validity.validity_index` trên không gian UMAP 5 chiều (nơi HDBSCAN thực thi), giữ nguyên điểm nhiễu (`label = -1`) trong mẫu để phản ánh trung thực tác động của tỷ lệ outlier theo Moulavi et al. (2014).
2. **Silhouette trên không gian giảm chiều (`silhouette_reduced_milli / 1000`):** Euclidean silhouette trên không gian UMAP 5 chiều, tính trên các bài đã được gom cụm (`label >= 0`).
3. **Silhouette trên không gian embedding gốc (`silhouette_milli / 1000`):** Cosine silhouette trên embedding gốc 1024 chiều đã chuẩn hóa L2, tính trên các bài đã được gom cụm (`label >= 0`). Chỉ số này độc lập với cấu hình UMAP.

## Tiêu chí kiểm chứng

- Trích xuất đủ 28/28 cửa sổ của chuỗi `v0930-prod` từ MongoDB local (`trend_overhaul`), báo cáo trung bình, độ lệch chuẩn, trung vị, min, max cùng số bài, số cụm và tỷ lệ outlier.
- Chạy lại độc lập (cold-start, không dùng cache) trên 3 cửa sổ đại diện (nhỏ nhất, trung vị, lớn nhất) với hai cỡ mẫu `max_points=5000` (mặc định pipeline) và `max_points=10000` để kiểm chứng:
  - Kết quả khớp với số đã lưu trong `pipeline_runs`.
  - Độ lệch giữa cỡ mẫu `5000` và `10000` nhỏ (sai khác trung bình `< 0,02`), chứng tỏ mẫu 5.000 điểm đủ ổn định.
  - Không thay đổi dữ liệu MongoDB, không gọi LLM.
