# Kết quả đo chất lượng gom cụm nội tại (DBCV và Silhouette) trên bộ prod

**Đạt mức tốt trên không gian giảm chiều và dương ổn định trên cả 28/28 cửa sổ của bộ prod.** Cụm HDBSCAN trừ tâm (`min_cluster_size=100`, `min_samples=5`) đạt trung bình DBCV `0,314`, Silhouette không gian UMAP 5 chiều `0,622`, và Silhouette cosine trên embedding gốc 1024 chiều `0,156`.

## Tổng hợp trên 28 cửa sổ `v0930-prod`

Dữ liệu trích từ 28 run liên tiếp của chuỗi `v0930-prod` (08/12 đến 14/12/2026, cửa sổ trượt 7 ngày, không gọi LLM). Mỗi run tính bằng hàm `cluster_validity` của processor trên mẫu cố định `5.000` điểm (`seed=42`).

| Chỉ số | Trung bình | Độ lệch chuẩn | Trung vị | Thấp nhất | Cao nhất |
|---|---:|---:|---:|---:|---:|
| Số bài gom cụm mỗi cửa sổ | 46.653 | 5.399 | 48.217 | 35.495 | 52.777 |
| Số cụm tạo ra | 113,5 | 9,0 | 113,5 | 98 | 132 |
| Tỷ lệ bài nhiễu (outlier) | 21,1% | 2,3% | 20,9% | 16,7% | 25,2% |
| **DBCV** (UMAP 5D, giữ outlier) | **0,314** | 0,032 | 0,319 | 0,235 | 0,379 |
| **Silhouette (UMAP 5D, Euclidean)** | **0,622** | 0,025 | 0,627 | 0,566 | 0,669 |
| **Silhouette (Embedding 1024D, Cosine)** | **0,156** | 0,013 | 0,160 | 0,127 | 0,185 |

## Giải thích nhanh các con số

- **DBCV = 0,314 (0,235 đến 0,379):** Chỉ số nằm trong đoạn `[-1, 1]`, giá trị dương trên cả 28/28 cửa sổ cho thấy các cụm mật độ được tách rõ khỏi vùng thưa, ngay cả khi giữ nguyên khoảng 21% bài nhiễu trong mẫu tính theo đúng định nghĩa của Moulavi et al. (2014).
- **Silhouette UMAP 5D = 0,622 (0,566 đến 0,669):** Ở mức cao, cho thấy trong không gian 5 chiều nơi HDBSCAN phân hoạch, các cụm có độ gom chặt và khoảng cách giữa cụm rõ ràng.
- **Silhouette Embedding 1024D = 0,156 (0,127 đến 0,185):** Luôn dương và ổn định qua mọi cửa sổ. Trên không gian 1024 chiều của văn bản đa nguồn (báo chí, Facebook, Threads, TikTok, YouTube), khoảng cách cosine vốn co cụm gần nhau (hiệu ứng chiều cao), nên Silhouette dương ổn định ~0,16 là hợp lý; chỉ số này độc lập với cấu hình UMAP.

## Kiểm chứng chạy lạnh và độ nhạy cỡ mẫu (5.000 so với 10.000 điểm)

Chạy lại độc lập bước gom cụm (không dùng `cluster_cache`) trên 3 cửa sổ đại diện trong container `overhaul-processor-1`:

| Cửa sổ | Số bài | Đã lưu (5k) DBCV / Sil-5D / Sil-1024D | Chạy lại (5k) DBCV / Sil-5D / Sil-1024D | Chạy lại (10k) DBCV / Sil-5D / Sil-1024D | Thời gian chạy lạnh | RAM đỉnh (RSS) |
|---|---:|---|---|---|---:|---:|
| Run 1 (nhỏ nhất) | 35.495 | 0,379 / 0,668 / 0,185 | 0,379 / 0,668 / 0,185 | 0,336 / 0,661 / 0,184 | 79,1s (gồm JIT lần đầu) | 1.714 MiB |
| Run 15 (trung vị) | 48.674 | 0,279 / 0,600 / 0,158 | 0,299 / 0,590 / 0,166 | 0,222 / 0,590 / 0,166 | 41,1s | 1.938 MiB |
| Run 28 (đỉnh) | 52.777 | 0,259 / 0,614 / 0,161 | 0,259 / 0,614 / 0,161 | 0,255 / 0,621 / 0,167 | 41,1s | 2.040 MiB |

- Run 1 và Run 28 khớp tuyệt đối với số đã lưu trong `pipeline_runs`. Run 15 lệch nhẹ số outlier (12.273 so với 11.458) do thứ tự nạp bản ghi embedding không đồng nhất với lần chạy gốc, nhưng vẫn cho cùng số cụm (118) và Silhouette gần như không đổi.
- Khi tăng cỡ mẫu từ `5.000` lên `10.000` điểm, cả hai chỉ số Silhouette gần như không đổi (lệch tối đa `0,007`). DBCV giảm nhẹ khi tăng cỡ mẫu (trung bình `-0,041`) nhưng vẫn giữ dương rõ rệt (`0,222–0,336`) trên cả ba cửa sổ.

## Giới hạn

- Không tính ARI trên bộ prod vì bộ prod không gán nhãn từng bài; số ARI `0,780` cho HDBSCAN trừ tâm (`mcs=100`, `min_samples=5`) được lấy riêng ở phần thiết kế/chọn thuật toán từ [hdbscan-fair-comparison/REPORT.md](../hdbscan-fair-comparison/REPORT.md) (bộ 66k, nhãn do LLM gán).
- Cả DBCV và Silhouette đều là chỉ số nội tại (không phản ánh việc cụm có phải một sự kiện đáng mở trend hay không); chất lượng sự kiện được đánh giá riêng tại [v0930-backtest/REPORT.md](../v0930-backtest/REPORT.md).

## File kết quả

- [results/v0930_prod_28runs.json](results/v0930_prod_28runs.json): số đo đủ 28 run của `v0930-prod`.
- [results/cold_start_3windows.json](results/cold_start_3windows.json): số đo kiểm chứng chạy lạnh và cỡ mẫu 5k/10k trên 3 cửa sổ.
- [verify_cold_start.py](verify_cold_start.py): script chạy kiểm chứng.
