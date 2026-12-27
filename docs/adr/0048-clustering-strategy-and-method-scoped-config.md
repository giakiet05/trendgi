# ADR-0048: Strategy cho thuật toán clustering và config theo thuật toán

> Status: Superseded by [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-12-06<br>
> Liên quan: [ADR-0042](0042-two-scale-density-valley-graph-clustering.md) (valley_carve), [ADR-0036](0036-burst-pass-and-dimension-reduction-options.md) (burst pass), plan v0.9.7 (local reference: `docs/plans/v0.9.7-plan.md`)

## Bối cảnh

Từ ADR-0042, processor có hai thuật toán clustering: `hdbscan` (UMAP + HDBSCAN + burst pass) và `valley_carve` (đồ thị SNN lai + carve theo thung lũng mật độ). Ngày 06/12/2026 có ba vấn đề:

1. **Tham số viết cứng.** `ValleyCarveConfig` có 28 tham số, `merge_repeated_story_fragments` có thêm 3 ngưỡng. `cluster_documents()` luôn gọi `ValleyCarveConfig()` mặc định. Không chỉnh được qua compose hay dashboard, và `run.parameters` không ghi lại, nên backtest cũ không tái lập được nếu sau này đổi mặc định.
2. **Nhánh `if` rải rác.** `clustering_method` được kiểm ở ba chỗ (`too_few_documents`, `cluster_documents`, `cluster_map_admin`). Thêm thuật toán thứ ba (ví dụ đường chạy phân tán ở v0.9.1 3.6) phải sửa cả ba.
3. **Form hiển thị sai nghĩa.** Compose đặt `PROCESSING_MIN_CLUSTER_SIZE=100` và form hiện field này, nhưng nó chỉ có tác dụng với HDBSCAN. Ngưỡng thật của valley_carve là `min_sub_size=18`, nên topic mười mấy bài vẫn xuất hiện trong khi người xem tưởng ngưỡng là 100.

## Quyết định

1. **Strategy + registry** (`processing/clustering_strategies.py`). `ClusteringStrategy` (Protocol) có `name`, `min_documents(params)`, `partition(...)` và `replay_stages(...)`. Có hai implementation, `HdbscanStrategy` và `ValleyCarveStrategy`. `CLUSTERING_STRATEGIES` ánh xạ tên sang strategy, `strategy_for(params)` báo lỗi rõ khi tên không có trong registry. Strategy chỉ trả nhãn (`Partition`: nhãn, không gian dùng để chấm DBCV, stages). Phần mô tả cụm (c-TF-IDF, mẫu) và `cluster_validity` vẫn dùng chung trong `cluster_documents()`, nên output của step CLUSTER_DOCUMENTS và dữ liệu lưu Mongo không đổi.
2. **Tham số theo thuật toán dạng `<method>.<key>`.** Thêm sub-model `ValleyCarveParameters` vào `ProcessingParameters.valley_carve` theo mẫu `detection`/`lifecycle`: đủ 28 tham số của `ValleyCarveConfig`, 3 ngưỡng gộp fragment (`fragment_*`) và `min_topic_size`. Mặc định bằng giá trị đang chạy, nên run cũ không có block này vẫn cho kết quả như cũ. Server seed từ `PROCESSING_VALLEY_CARVE_<KEY>` trong `x-processing-environment` của `deploy/compose.yaml`; thiếu biến thì dùng mặc định. Config cũ trong Mongo chưa có block thì nhận block từ env (`withEnvironment`, giống `source_max_share` ở ADR-0045). Khoảng hợp lệ chỉ khai báo một lần trong `model.ValleyCarveFields`, dùng chung cho validate env lẫn PUT config.
3. **`visible_when` trong mô tả field.** `ConfigField` có thêm `visible_when` (ví dụ `{"clustering_method": "valley_carve"}`) và `subgroup`. Field chỉ dùng cho HDBSCAN (`min_cluster_size`, `min_samples`, `umap_*`, `reduction`, `burst_*`) gắn với `hdbscan`; field valley_carve gắn với `valley_carve`; field dùng chung không gắn. Dashboard ẩn hoặc hiện field theo giá trị đang có trên form, kể cả khi chưa lưu. Field đang ẩn vẫn giữ giá trị đã lưu và PUT vẫn nhận nó, nên chuyển qua lại giữa hai thuật toán không mất cấu hình. Config cũ không có `clustering_method` hiện là `hdbscan` (mặc định của worker).
4. **`valley_carve.min_topic_size`.** Sau khi carve và gộp fragment, cụm có ít document hơn ngưỡng này thành outlier. `ValleyCarveStrategy.min_documents()` trả về `max(min_topic_size, 2)`. Mặc định là 18, bằng `min_sub_size`, nên không đổi kết quả. Tham số này không dùng chung với `min_cluster_size` của HDBSCAN, vì ở HDBSCAN tham số đó còn ảnh hưởng cách ước lượng mật độ chứ không chỉ là cổng lọc.

## Phương án bị loại

- **Chỉ đưa vài tham số ra env** (ví dụ `min_sub_size`, `k`). Phần còn lại vẫn viết cứng, và `run.parameters` vẫn không đủ để tái lập backtest.
- **Đổi tên key HDBSCAN sang `hdbscan.*`** cho đối xứng. Cách này phá config đã lưu, override của backtest series và các run cũ đang đọc key phẳng. Để sau nếu có thuật toán thứ ba cần tách hẳn.
- **Dùng lại `min_cluster_size` làm ngưỡng cho valley_carve.** Một key mang hai nghĩa tùy thuật toán, và giá trị 100 hiện tại sẽ đột ngột có hiệu lực, bỏ nhiều topic mà chưa đo.
- **Strategy tự gọi `describe` và `cluster_validity`.** Mỗi thuật toán sẽ phải lặp lại phần mô tả và chấm điểm. Giữ chúng dùng chung thì thuật toán mới chỉ cần sinh nhãn.

## Hệ quả

- Test tương đương: với tham số mặc định, `ValleyCarveStrategy` cho nhãn giống hệt đường cũ (`ValleyCarveConfig()` + `merge_repeated_story_fragments` mặc định) trên hai fixture của `test_graph_clustering`. HDBSCAN qua strategy cho nhãn giống `reduce → cluster → merge → describe` (cả UMAP lẫn PCA). Thứ tự phase báo cáo giữ nguyên.
- Mọi run mới ghi đủ 32 tham số valley_carve trong `run.parameters`, kể cả khi đang chạy HDBSCAN. Dashboard hiển thị thay đổi của field đang ẩn trong lịch sử như bình thường.
- Thêm thuật toán mới cần ba thứ: một strategy đăng ký vào registry, một sub-model tham số và các `ConfigField` gắn `visible_when`. Không phải sửa `cluster_documents`, `too_few_documents` hay `cluster_map_admin`.
- Người dùng có thể chỉnh tham số nội bộ của valley_carve và làm hỏng cách tách cụm. Khoảng validate được đặt chặt, các nhóm ít dùng (Đồ thị, TF-IDF, Gộp fragment) thu gọn mặc định, và lịch sử config cho phép quay lại.
- Prod dùng `min_topic_size=100` (Kiệt chốt ngày 06/12/2026, seed qua `PROCESSING_VALLEY_CARVE_MIN_TOPIC_SIZE`). Replay trên bộ 66k ([báo cáo](../../experiments/lab/reports/min-topic-size/REPORT.md)) chỉ đo tới 50: ngưỡng 30 gần như không mất gì, ngưỡng 50 mất 5,5–9,1 điểm % kỳ vọng và trend riêng của ECCO. Ngưỡng 100 được chọn vì phân bố live khác bộ 66k, chấp nhận mất cụm nhỏ.
