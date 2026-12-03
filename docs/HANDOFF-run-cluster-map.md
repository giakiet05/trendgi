# Handoff: Built-in Cluster Map Visualization cho mỗi Processing Run (Option 2)

> Ngày tạo: 03/12/2026
> Trạng thái: **Sẵn sàng triển khai** (Kiệt đã chốt **Option 2** — tính năng tích hợp thật vào hệ thống, không phải bản vẽ minh họa tĩnh).
> Tham chiếu ngữ cảnh: [valley-carve-vs-hdbscan.md](valley-carve-vs-hdbscan.md), [valley-carve-visualizer.html](valley-carve-visualizer.html), [ADR-0042](adr/0042-two-scale-density-valley-graph-clustering.md).

---

## 1. Mục tiêu

Tích hợp **bản đồ cụm 2D tương tác** trực tiếp vào trang chi tiết mỗi lượt chạy processing (`Pipeline Run`) trên Dashboard, dùng **dữ liệu thật** của từng run:
- Cho phép quan sát phân bố bài viết & cụm của mỗi run mà không cần đoán mò.
- Với `clustering_method = "valley_carve"`, cho phép **gạt qua lại giữa Tầng 1 (Louvain Macro) và Tầng 2 (`valley_carve` Final)** để thấy trực tiếp sự kiện nhỏ nào (ví dụ `ECCO`, `Learjet`) vừa được đẽo ra khỏi cụm thùng chứa nào, cụm nào bị lọc về outlier (`-1`).
- Hoàn toàn **không ảnh hưởng** kết quả gom cụm, không tốn token LLM, nhẹ RAM/CPU trên homeserver (~1–3s CPU, ~150–250 KB MongoDB/run).

---

## 2. Thiết kế kiến trúc (3 tầng)

### Tầng 1: Python Processor (`apps/processor`)

1. **Xuất thêm nhãn Tầng 1 từ `valley_carve` (không đổi thuật toán):**
   - File: `apps/processor/src/trend_processor/processing/graph_clustering.py`
   - Thêm hàm hoặc tùy chọn (ví dụ `valley_carve_cluster_with_stages(...)` trả về `(final_labels, coarse_labels, carved_from_map)`) ghi nhận:
     - `coarse_labels`: nhãn sau Tầng 1 (Louvain + `conductance_agglomerative_merge`), trước bước CPM carving.
     - `carved_from_map`: ánh xạ `final_label -> coarse_label` cho các cụm được đẽo ra ở Tầng 2 (`carved = True`).
   - **Bắt buộc:** `final_labels` phải khớp 100% bit-for-bit với `valley_carve_cluster` hiện tại (giữ nguyên seed và thứ tự duyệt).

2. **Tạo module chiếu 2D & lấy mẫu phân tầng (`processing/cluster_map.py`):**
   - **Lấy mẫu phân tầng (`max_points = 2500`):**
     - Giữ **100% bài** của các cụm nhỏ (`size <= 80`) để sự kiện nhỏ như `ECCO` không bị mất mật độ trên hình.
     - Phần ngân sách điểm còn lại chia theo tỷ lệ cho các cụm lớn (`size > 80`) và outlier (`-1`), lấy mẫu cố định theo `seed` của run (tất định).
   - **Chiếu 2D chỉ để hiển thị (display-only):**
     - Mặc định dùng **PCA / TruncatedSVD 2D** (hoặc UMAP 2D nếu cấu hình cho phép; khuyến nghị mặc định **UMAP 2D trên tập mẫu ≤ 2.500 điểm** hoặc **PCA 2D** — đo thời gian trên 2.500 điểm trước: nếu UMAP 2D trên 2.500 điểm chỉ mất ~2–3s thì hình tách cụm đẹp hơn PCA rất nhiều; nếu chậm hoặc tốn RAM thì fallback PCA 2D `< 0.3s`).
     - Chuẩn hóa tọa độ `(x, y)` về khoảng `[-1.0, 1.0]`, làm tròn 4 chữ số thập phân để giảm kích thước JSON/BSON.
   - **Cấu trúc document lưu trong collection mới `run_cluster_maps`** (`_id = run_id`):
     ```json
     {
       "_id": "<run_id>",
       "run_id": "<run_id>",
       "clustering_method": "valley_carve",
       "projection": "umap_2d",
       "total_documents": 19904,
       "sampled_documents": 2500,
       "created_at": "2026-12-03T15:00:00Z",
       "clusters": [
         {
           "label": 2,
           "size": 44,
           "coarse_label": 1,
           "carved": true,
           "keywords": ["ecco", "bàu bàng", "giải thể"],
           "sources": {"facebook": 20, "tiktok": 14, "news": 10}
         }
       ],
       "points": [
         {
           "document_id": "...",
           "x": 0.6421,
           "y": -0.2184,
           "label": 2,
           "coarse_label": 1,
           "source": "facebook",
           "preview": "ECCO Việt Nam thông báo giải thể nhà máy..."
         }
       ]
     }
     ```
     *(Giữ `preview` tối đa ~100–120 ký tự để document chỉ khoảng ~150–250 KB/run).*

3. **Gắn vào bước `CLUSTER_DOCUMENTS`:**
   - File: `apps/processor/src/trend_processor/steps/cluster_documents.py` và `storage/processing.py`.
   - Sau khi `write_run_clusters(...)` xong, gọi `build_cluster_map(...)` và ghi vào `run_cluster_maps` (`write_run_cluster_map`).
   - **An toàn vận hành:** bọc trong `try/except` log `WARNING` kèm ngữ cảnh — nếu bước tạo map gặp lỗi bất ngờ, **không được làm fail bước `CLUSTER_DOCUMENTS`**.

4. **CLI backfill nhẹ cho các run cũ / backtest (0 token LLM):**
   - Thêm subcommand (ví dụ `backfill-cluster-map --run-id <id>` hoặc `--namespace <ns> --limit 5`) đọc `run_documents` + `embeddings` + `run_clusters` sẵn có để sinh `run_cluster_maps` cho các run backtest 66k hiện có phục vụ kiểm thử và demo ngay.

---

### Tầng 2: Go Server (`apps/server/internal/pipeline`)

1. **Endpoint mới (read-only):**
   - `GET /api/v1/admin/pipeline/runs/:run_id/cluster-map`
   - Đăng ký trong `apps/server/internal/pipeline/http/handler.go` (cùng nhóm `/runs/:run_id`).
   - Tuân thủ envelope `success/error` của `docs/04-api.md`.
   - Nếu run chưa có map (run cũ trước tính năng): trả `404` với mã lỗi `CLUSTER_MAP_NOT_FOUND`.
2. **Enrich thông tin Topic / Trend lúc đọc:**
   - Query nhẹ `topic_assignments` của `run_id` + tên từ `topics` (và `trends` nếu topic đang mở trend) để gắn thêm `topic_id`, `topic_name`, `trend_id`, `trend_state` vào từng phần tử trong mảng `clusters` trước khi trả JSON.
3. **Dọn dẹp trong DevTools:**
   - Thêm `"run_cluster_maps"` vào danh sách collection bị xóa theo `run_id` / namespace trong:
     - `apps/server/internal/pipeline/mongo/devtools.go`
     - `apps/server/internal/pipeline/model/devtools.go`

---

### Tầng 3: React Dashboard (`apps/dashboard`)

1. **Vị trí gắn UI:**
   - Trong trang chi tiết Processing Run (`apps/dashboard/src/features/pipeline/pages.tsx`), thêm panel hoặc tab **Cluster Map** khi bước `CLUSTER_DOCUMENTS` có trạng thái `COMPLETED`.
   - Nếu API trả `404 CLUSTER_MAP_NOT_FOUND`, hiện trạng thái trống gọn gàng (*"Chưa có bản đồ cụm cho lượt chạy này"*), không báo lỗi đỏ.
2. **Component `ClusterMapPanel.tsx` (HTML5 `<canvas>`, 0 thư viện ngoài):**
   - Tham khảo trực tiếp cách vẽ sạch & nhẹ từ [valley-carve-visualizer.html](valley-carve-visualizer.html).
   - Tính năng bắt buộc:
     - **Nút gạt chế độ:** `Tầng 1 (Louvain Macro)` ↔ `Tầng 2 (valley_carve Final)` (chỉ bật khi `clustering_method === "valley_carve"` và điểm có `coarse_label`).
     - **Bộ lọc nhanh:** bật/tắt `Outliers (-1)`, nút `Highlight carved` (làm nổi bật các cụm nhỏ được đẽo ở Tầng 2).
     - **Tương tác Canvas:** hover chấm → tooltip (tiêu đề rút gọn, nguồn, cụm/topic); click chấm hoặc chọn cụm từ danh sách → highlight toàn bộ cụm đó + hiện thẻ chi tiết bên cạnh (tên Topic, link mở Topic/Trend, top keywords, số bài, phân bố nguồn).
     - **Zoom / Pan cơ bản** (scroll để zoom, kéo để di chuyển, nút Reset view).
     - **Hỗ trợ Dark/Light theme** theo biến CSS hiện có của Dashboard và **i18n EN/VI** (`t(...)` đồng bộ với nhánh `feat/dashboard-i18n`).

---

## 3. Lưu ý Git & Quy tắc dự án

- **Git:** Trạng thái lúc bàn giao đang ở nhánh `feat/dashboard-i18n` (đã push lên origin). Agent tiếp nhận nên **kiểm tra `git status` và tách nhánh mới `feat/run-cluster-map`** từ `dev` (hoặc sau khi `feat/dashboard-i18n` đã merge vào `dev`).
- **Quy chuẩn code:** 100% tiếng Anh trong codebase (tên biến, hàm, comment, log, error); không emoji trong code/log; không tự ý cài thêm package mới nếu không cần (NumPy/scikit-learn/UMAP đã có sẵn trong processor, Canvas thuần trên dashboard).

---

## 4. Kế hoạch kiểm thử & Nghiệm thu (Definition of Done)

1. **Python (`pytest` trong `apps/processor`):**
   - Test `valley_carve_cluster_with_stages` trả `final_labels` trùng 100% với `valley_carve_cluster`.
   - Test stratified sampling: cụm nhỏ (`<= 80` bài) được giữ đủ 100%, tổng điểm `<= max_points`, hoạt động an toàn với 0 cụm / ít bài.
   - Test `build_cluster_map` trả tọa độ hữu hạn trong `[-1, 1]` và không làm fail `CLUSTER_DOCUMENTS` khi có lỗi giả lập.
2. **Go (`go test ./...` trong `apps/server`):**
   - Handler test cho `GET /api/v1/admin/pipeline/runs/:run_id/cluster-map`: trả `200` kèm `topic_id`/`topic_name`, trả `404 CLUSTER_MAP_NOT_FOUND` khi chưa có map.
   - Test `devtools` xóa sạch `run_cluster_maps` khi reset/xóa namespace.
3. **Dashboard (`npm test` trong `apps/dashboard`):**
   - Component test cho `ClusterMapPanel` (loading, 404 empty state, gạt Tầng 1 ↔ Tầng 2, click chọn cụm).
4. **Verify thực tế:**
   - Chạy backfill trên ít nhất 1 run của `bt-66k-v09-valley-carve-dedup` (ví dụ run `03/11 05:00Z` lúc `ECCO` mở trend) và xác nhận mở được trên Dashboard, gạt Tầng 1 ↔ Tầng 2 thấy `ECCO` tách khỏi cụm thùng chứa lao động.
