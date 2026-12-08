# So sánh `valley_carve` vs UMAP + HDBSCAN & Giải thích chi tiết

> Historical research/design note, preserved during the 2026-12-08 documentation consolidation. Its dated observations and proposals are not current runtime defaults. Use the [documentation index](../../README.md) for implementation guides.

> Tài liệu tổng hợp để đọc hiểu cơ chế gom cụm mới (`clustering_method = "valley_carve"`) và đối chiếu trực tiếp với baseline đề cương (`UMAP 5D + HDBSCAN`).
> Tham chiếu kỹ thuật: [ADR-0042](../adr/0042-two-scale-density-valley-graph-clustering.md), [graph_clustering.py](../../apps/processor/src/trend_processor/processing/graph_clustering.py), [story_fragments.py](../../apps/processor/src/trend_processor/processing/story_fragments.py), [REPORT.md](../../experiments/lab/reports/topic-trend-research/REPORT.md).

---

## 1. Trực giác nhanh: Tại sao HDBSCAN bị kẹt và `valley_carve` giải quyết thế nào?

Trong dữ liệu mạng xã hội tiếng Việt (cửa sổ 7 ngày, ~16k–20k bài), hai loại chủ đề cùng tồn tại với kích thước lệch nhau gần **100 lần**:
- **Chủ đề lớn đa góc nhìn:** ví dụ `BIGBANG` (~3.800 bài), `Olympia`, `Hiến tạng`.
- **Sự kiện nhỏ nhưng bùng nhanh:** ví dụ `ECCO giải thể nhà máy` (~44 bài trong 1 ngày), `Tai nạn Learjet`.

**Điểm nghẽn của UMAP 5D + HDBSCAN:**
1. **UMAP 5D làm nhòe sự kiện nhỏ:** Khi ép từ 1024 chiều xuống 5 chiều, các bài của sự kiện nhỏ bị kéo dính vào các chủ đề rộng cùng lĩnh vực (đo chẩn đoán bằng `diagnose_data.py` cho thấy k-NN purity của `ecco` tụt từ `0,915` ở 1024-D xuống còn `0,645` ở UMAP 5D; `laos_na_visit` tụt `0,962 → 0,730`).
2. **Một ngưỡng `min_cluster_size` duy nhất không làm được 2 việc ngược nhau:**
   - Để `min_cluster_size = 100`: giữ cụm to đẹp nhưng chắc chắn nuốt `ECCO` (44 bài) vào cụm thùng chứa *"lương thưởng Tết / lao động"*.
   - Hạ `min_cluster_size = 50` hoặc bật burst pass: tách được `ECCO` nhưng xé vụn cụm lớn và tăng dương tính giả.

**Cách tiếp cận của `valley_carve` (gom cụm đồ thị 2 thang đo):**
- **Không giảm chiều bằng UMAP**, làm việc trực tiếp trên vector 1024-D + từ vựng TF-IDF.
- **Tầng 1 (Macro):** dùng Louvain để khóa các cụm lớn thành nguyên khối (chấp nhận tạm thời sự kiện nhỏ vẫn nằm trong cụm thùng chứa).
- **Tầng 2 (Carving):** chui vào *từng cụm lớn*, dùng CPM để tìm lõi sự kiện nhỏ, và **chỉ cho phép đẽo ra ngoài nếu có "thung lũng mật độ" thật sự** (ít cạnh nối ra phần còn lại, khác tâm ngữ nghĩa, khác từ vựng). Cụm lớn đồng nhất như `BIGBANG` không có thung lũng nên không bao giờ bị xé.

---

## 2. Chi tiết 5 bước hoạt động của `valley_carve`

### Bước 1: Chuẩn bị đặc trưng lai (`build_run_features`)
- **Embedding 1024-D (window-centered):** lấy vector 1024-D chuẩn hóa L2 → **trừ đi vector trung bình của toàn cửa sổ** (loại bỏ thành phần nền chung của tiếng Việt/mạng xã hội) → chuẩn hóa L2 lại.
- **TF-IDF thưa (`keyword_tokens`):** tính `sublinear_tf=True` (`min_df=3`, `max_df=0.35`, tối đa 30.000 từ) để giữ độ sắc nét của tên riêng (`ECCO`, `Learjet`, `Binance`).

### Bước 2: Dựng đồ thị lai top-$k$ SNN theo block (`build_hybrid_knn_graph`)
- Duyệt từng block `512` bài (giới hạn RAM đỉnh, không tạo ma trận $n \times n$ đặc), tính độ tương đồng lai:
  $$S_{uv} = 0.65 \cdot \cos_{\text{emb}}(u, v) + 0.35 \cdot \cos_{\text{tfidf}}(u, v)$$
- Giữ top `k = 20` hàng xóm có $S_{uv} \ge 0.35$, đối xứng hóa đồ thị.
- Nhân trọng số **Shared Nearest Neighbors (SNN)**:
  $$w_{\text{SNN}}(u, v) = \bar{S}_{uv} \cdot \frac{|N_k(u) \cap N_k(v)|}{k}$$
  - *Trực giác:* 2 bài cùng sự kiện nhỏ chia sẻ rất nhiều hàng xóm chung → cạnh giữ nguyên. Cạnh "cầu nối yếu" nối từ sự kiện nhỏ sang cụm thùng chứa loãng có rất ít hàng xóm chung → trọng số bị ép gần về 0.

### Bước 3: Tầng 1 — Gom cụm Macro (`louvain_communities` + `conductance_agglomerative_merge`)
- Chạy **Louvain** ở độ phân giải thấp (`coarse_res = 0.8`), loại cộng đồng `< 18` bài.
- Gộp các cụm anh em bị tách nhầm bằng thuật toán gộp phân cấp tính lại tâm chính xác (`cond >= 0.01`, `emb >= 0.82`, `lex >= 0.48`).
- **Kết quả:** các topic lớn (`BIGBANG`, `Olympia`, `Hiến tạng`) gom gọn thành 1 khối duy nhất (`fragments = 1`).

### Bước 4: Tầng 2 — Đẽo sự kiện nhỏ qua "Thung lũng mật độ" (`valley_carve_cluster`)
Với mỗi cụm macro $C$ có `|C| >= 36` bài:
1. Chạy **Constant Potts Model (CPM)** (`sub_gamma_cpm = 0.02`, không bị *resolution limit* như Louvain) bên trong đồ thị con của riêng $C$, giữ vi cụm `>= 8` bài, rồi gộp các vi cụm cùng câu chuyện (`cond >= 0.10`, `emb >= 0.62`, `lex >= 0.22`).
2. Xét từng cụm con ứng viên $S \subset C$ so với phần dư $R = C \setminus S$. Cụm $S$ chỉ được đẽo ra thành topic riêng nếu vượt qua **đủ 5 cổng**:
   - **Kích thước:** `|S| >= 18`, chiếm `<= 80%` của $C$, và phần dư `|R| >= 18`.
   - **Độ chặt nội bộ (cohesion):** trung bình cosine các bài trong $S$ tới tâm của $S$ đạt `>= 0.81`.
   - **Thung lũng biên (conductance):** $\phi(S, R) = \frac{\text{cut}(S, R)}{\text{vol}(S)} \le 0.070$ (tối đa 7% tổng trọng số cạnh của $S$ nối ra phần còn lại $R$).
   - **Khác biệt ngữ nghĩa:** cosine giữa tâm $S$ và tâm $R$ `<= 0.88`.
   - **Khác biệt từ vựng:** cosine TF-IDF giữa $S$ và $R$ `<= 0.48`.
3. **Cổng lọc "súp nhiễu" (cohesion gate):**
   - Cụm không bị đẽo: nếu `>= 75` bài cần cohesion `>= 0.58`; nếu `18–74` bài cần `>= 0.81`.
   - Phần dư $R$ sau khi bị đẽo: nếu `>= 60` bài cần cohesion `>= 0.45`; nếu `18–59` bài cần `>= 0.81`.
   - Cụm nào không qua cổng bị gán về **outlier (`-1`)**.

### Bước 5: Khử mảnh lặp & Trích từ khóa (`story_fragments` + c-TF-IDF)
- **`merge_repeated_story_fragments`:** nếu một cụm vệ tinh có $\ge 50\%$ bài là bản copy-paste dư thừa và tâm đủ gần cụm neo lớn hơn (`emb >= 0.79`, `lex >= 0.25`) thì gộp về cụm neo (xử lý dứt điểm lỗi vỡ mảnh vì tin copy như `organ_donation`: `4 → 1`).
- **Mô tả cụm:** trích top từ khóa bằng **c-TF-IDF**, chọn bài đại diện (`representative`) và bài mẫu (`sample`) đưa sang `MATCH_TOPICS` (kèm SmartMatch guards).

---

## 3. Bảng so sánh trực diện: UMAP 5D + HDBSCAN vs `valley_carve`

Số liệu đối chứng trên cùng bộ dữ liệu 66k bài (59 runs, full LLM):

| Tiêu chí | UMAP 5D + HDBSCAN (Baseline) | `valley_carve` (Mặc định mới) |
|---|---|---|
| **Không gian đặc trưng** | Embedding 1024-D ép xuống **UMAP 5D** (rớt k-NN purity sự kiện nhỏ 10–27%) | Giữ nguyên **1024-D window-centered** + **TF-IDF thưa** |
| **Cơ chế gom cụm** | 1 thang đo mật độ (`min_cluster_size=100`) | **2 thang đo trên đồ thị SNN:** Louvain macro + CPM & conductance carving |
| **Cụm lớn vs Sự kiện nhỏ** | Đánh đổi cứng: giữ cụm lớn thì nuốt cụm nhỏ; hạ ngưỡng thì vỡ cụm lớn & tăng FP | Giữ cụm lớn nguyên khối (`fragments=1`) đồng thời tách sạch sự kiện nhỏ ($\ge 18$ bài) |
| **Độ ổn định qua nhiều run** | UMAP ngẫu nhiên + HDBSCAN nhạy mật độ → cụm nhỏ chập chờn (Learjet rớt outlier) | Đồ thị top-$k$ tất định 100%; ổn định cả 3/3 seed (Learjet `0` outlier, `0` orphan run) |
| **% kỳ vọng đạt (66k, full LLM)** | `69,09%` | **`78,18%`** (**+9,09 điểm %**) |
| **ARI** | `0,866` | **`0,8857`** |
| **Nhãn nhỏ/vừa đạt độ thuần** | `0/7` (`ECCO` bị nuốt vào cụm lao động) | **`6/7`** (`ECCO` mở đúng `03/11 05:00Z`, purity `0,711`) |
| **Dương tính giả (FP)** | `1/12` | **`0/19`** |
| **Tốc độ & RAM (~20k bài)** | ~94 giây | **~17–28 giây**, `~670–830 MB` RSS |
| **Khả năng phân tán lên Spark** | Khó (thuật toán toàn cục 1 máy, phải đi đường vòng sample / micro-cluster) | Tự nhiên (TF-IDF, block top-$k$ SNN, và CPM carving song song từng cụm macro) |

### Trade-off khách quan của hai phương pháp
- **Ưu điểm của UMAP + HDBSCAN:** ít siêu tham số (`min_cluster_size`, `min_samples`), là thuật toán đơn chuẩn hóa có sẵn thư viện, hỗ trợ `approximate_predict` gán bài mới nhanh.
- **Hạn chế cần lưu ý của `valley_carve`:** có nhiều ngưỡng cổng hơn (`ValleyCarveConfig` ~15 tham số) nên cần kiểm tra lại độ nhạy nếu đổi encoder/miền dữ liệu; bước dựng đồ thị exact top-$k$ có độ phức tạp thời gian $O(n^2)$ nên khi quy mô lên hàng trăm nghìn bài cần chuyển sang bản phân tán trên Spark hoặc ANN (xem `v0.9.0-plan.md` mục 3.6.6).

---

## 4. Các bài báo nền tảng (để đọc hiểu & trích dẫn luận văn)

`valley_carve` không phát minh thuật toán toán học mới từ đầu, mà là pipeline lai 2 thang đo kết hợp các phương pháp kinh điển sau:

1. **Shared Nearest Neighbor (SNN):** Ertöz, Steinbach & Kumar (2003), *"Finding Clusters of Different Sizes, Shapes, and Densities in Noisy, High Dimensional Data"*, SIAM SDM 2003 — https://doi.org/10.1137/1.9781611972733.5
2. **Thuật toán Louvain (Modularity):** Blondel, Guillaume, Lambiotte & Lefebvre (2008), *"Fast unfolding of communities in large networks"*, J. Stat. Mech. 2008 — https://arxiv.org/abs/0803.0476
3. **Resolution Limit của Modularity (lý do Louvain thuần nuốt sự kiện nhỏ):** Fortunato & Barthélemy (2007), *"Resolution limit in community detection"*, PNAS 2007 — https://arxiv.org/abs/physics/0607100
4. **Constant Potts Model (CPM — không bị giới hạn độ phân giải):** Traag, Van Dooren & Nesterov (2011), *"Narrow scope for resolution-limit-free community detection"*, Phys. Rev. E 2011 — https://arxiv.org/abs/1104.3083
5. **Conductance trong phát hiện cộng đồng đồ thị:** Leskovec, Lang & Mahoney (2010), *"Empirical Comparison of Algorithms for Network Community Detection"*, WWW 2010 — https://arxiv.org/abs/1004.3539
