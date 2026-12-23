# ADR-0036: Burst pass và lựa chọn giảm chiều (thử nghiệm, mặc định tắt)

> Status: Accepted (thử nghiệm, mặc định giữ hành vi cũ), sửa bởi [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-12-01<br>
> Liên quan: [ADR-0024](0024-topic-split-join-lifecycle-general-hysteresis.md) (split-join khi MATCH), [ADR-0035](0035-content-parts-and-compose-recipes.md), v0.8.0-plan.md (local reference: `docs/plans/v0.8.0-plan.md`) mục 3.3, 3.4, V8, báo cáo [v08-content](../../experiments/lab/reports/v08-content/REPORT.md)

## Bối cảnh

- `min_cluster_size` 100 trên cửa sổ 7 ngày làm sự kiện nhỏ bùng nhanh như ecco (khoảng 40 bài trong một ngày) không có topic riêng.
- UMAP 5 chiều lấy theo mặc định BERTopic, chưa từng được so với số chiều khác hay PCA.
- Plan 3.3/3.4 yêu cầu đo trước, quyết sau, theo luật X = 5 điểm, Y = 2 dương tính giả.

## Quyết định

1. **Tham số `reduction`** (`umap` mặc định, `pca`, `none`) và `umap_components` chọn được trong config processing và lab. Mặc định giữ UMAP 5.
2. **Burst pass** trong hook `merge` của `processing/clustering.py`, bật bằng `burst_mode = on`:
   - Gom outlier cùng document của `burst_window_hours` (48) gần nhất, chạy HDBSCAN lần hai với `min_cluster_size = clamp(burst_alpha × số document trong cửa sổ, 15, 40)`.
   - Giữ cụm khi ít nhất 70% bài nằm trong cửa sổ và thoả một trong hai:
     - nằm chủ yếu trong một cụm chính mà dưới một nửa bài của cụm đó thuộc cửa sổ (đợt bùng nổ mới trong topic dài hơi);
     - rải trên outlier và nhiều cụm, với centred cosine tới mọi cụm chính dưới `topic_join_min_cos`.
   - Cụm giữ lại lấy các outlier của nó, và chỉ lấy thành viên của cụm chính khi cụm chính còn đủ `min_cluster_size`.
3. **Mặc định tắt** (`PROCESSING_BURST_MODE=off`), vì lab (báo cáo v08-content) không đạt luật:
   - không biến thể nào làm ecco hay binance đạt kỳ vọng;
   - % kỳ vọng đạt giảm từ 76,19 xuống 73,81.
4. **V8:** giữ `container_rule = latest`. Phát lại trên `bt-66k-v07r8` cho thấy `confident` cho kết quả giống hệt.

## Hệ quả

- Không đổi hành vi production. Các tham số mới có trong config để thử tiếp mà không cần code.
- **Đã biết vì sao burst pass chưa có tác dụng:** cụm tách ra bị MATCH (split-join, `topic_join_min_overlap` 0,5) nhập trở lại topic cha theo bài chung. Muốn có topic riêng cho đợt bùng nổ thì cụm burst phải được miễn luật nhập lại, hoặc phải tạo topic con ở tầng topic. Việc này để v0.9.
- PCA 50 không dùng được với HDBSCAN ở cấu hình này (ARI 0,03). UMAP 10/20 tăng nhẹ % kỳ vọng nhưng giảm ARI và độ thuần các nhãn nhỏ, nên không đổi.
