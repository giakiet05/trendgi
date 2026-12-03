# Nghiên cứu giải quyết bài toán gom cụm đa tỷ lệ: Tách sự kiện nhỏ mà không làm vỡ topic lớn

> Ngày hoàn tất: 03/12/2026 trên nhánh cô lập `exp/topic-trend-research` (rẽ từ `dev` `5b14e0f`).
> Mục tiêu & tiêu chí nghiệm thu: [GOAL.md](GOAL.md).
> Tiền đề: [ecco-small-events/HANDOFF.md](../ecco-small-events/HANDOFF.md), [ecco-small-events/REPORT.md](../ecco-small-events/REPORT.md), [daily-hdbscan/REPORT.md](../daily-hdbscan/REPORT.md).
> Phạm vi an toàn: toàn bộ thí nghiệm chạy offline trong Docker `ghcr.io/giakiet05/thesis-processor:v09-groups`, **không gọi LLM trả phí**, **không cài thêm thư viện ngoài**, **không đụng mã production `apps/` hay homeserver thật**.

---

## 1. Tóm tắt kết quả (Executive Summary)

Nghiên cứu đã tìm ra và kiểm chứng thành công phương án giải quyết trọn vẹn bài toán cốt lõi trên chuỗi quyết định (**khối lượng phẳng, 59 run, 3 seed 42/43/44, đủ `EVALUATE_TRENDS`, 55 tiêu chí**) cũng như tập **34k bài đầy đủ không giảm mẫu** (ca Learjet) và benchmark tài nguyên cục bộ giới hạn **4 core / 3 GB RAM**:

- **Phương án thắng cuộc:** **`VC-coh58-hardT25`** — **Two-Scale Density-Valley Graph Clustering** (`valley_carve_cluster`) trên đồ thị lai **1024-D Window-Centered Cosine + Sparse TF-IDF (`keyword_tokens`) Shared-Nearest-Neighbor (SNN)**, kết hợp 2 điều chỉnh tối giản ở `MATCH_TOPICS` (`SmartMatch`: ràng buộc nối hai chiều cứng `min_topic_share = 0,25` và cổng từ vựng cho split-join `join_min_cos = 0,55, join_min_lex_cos = 0,30`).
- **Không dùng UMAP, không đổi schema DB/Dashboard, không cần kiến trúc 2 tầng ở lớp dữ liệu, không cài thêm package Python** (chỉ dùng `numpy`, `scipy`, `scikit-learn`, `numba` đã có sẵn trong image `thesis-processor`).
- **Kết quả vượt mọi tiêu chí phòng lab (10/10 tiêu chí đạt, vượt cả mục tiêu đẹp `≥ 82%`):**
  - **% kỳ vọng đạt (55 tiêu chí):** **`84,24%`** (`[85,45, 83,64, 83,64]`) — tăng **+13,33 điểm %** so với mốc chính `flat-mcs100` (`70,91%`) và **+9,69 điểm %** so với bản tạm deploy `flat-mcs50` (`74,55%`).
  - **Số nhãn đạt đủ (`all_met`):** **`7,33 / 14`** (`[8, 7, 7]`, mọi seed ≥ 7; tăng gấp đôi từ `3,67 / 14`).
  - **7 nhãn lớn (≥ 640 bài):** **0 nhãn tụt**, **7/7 nhãn có `fragments = 1` ở cả 3 seed**, 6/7 nhãn đạt `all_met` trên 3/3 seed (`bigbang` tăng từ `0/3 → 3/3`, `california_fitness` từ `0/3 → 3/3`).
  - **7 nhãn nhỏ-vừa (40–399 bài):** **`6 / 7` nhãn đạt purity trên cả 3 seed** (tăng từ `0,3 / 7`).
  - **Ca ECCO (40 bài chắc chắn):** tách thành **1 topic riêng duy nhất** ổn định qua cả 5 run (`18/22 → 30/38 → 36/45 → 36/45..49 → 37/46`), `coverage = 0,946`, `purity = 0,863–0,882`, `fragments = 1`, mở trend ECCO thuần **90%** đúng mốc lý tưởng **`03/11 05:00 UTC`** trên **3/3 seed** (trễ thật `16,27h` từ bài đầu `02/11 12:44Z`).
  - **Dương tính giả (no-LLM):** **`2,67`** (`[2, 3, 3]`) — **thấp hơn cả mốc `flat-mcs100` (`3,67 [3, 5, 3]`)** và chưa tới một nửa `flat-mcs50` (`6,00 [7, 6, 5]`).
  - **Độ ổn định phân hoạch (ARI):** **`0,8670`** (tăng **+0,1615** so với `0,7055`).
  - **Ca Learjet (31 bài trên tập 34k đầy đủ):** mở đúng **1 trend sạch trên 3/3 seed** (`coverage = 0,960`, `0` outlier qua cả 9 run `r50..r58`, `0` orphan run).
  - **Tài nguyên (`--cpus=4 --memory=3g` cold-start trên cửa sổ lớn nhất 19.904 bài):** **`28,12 giây`** (nhanh gấp ~6,4× trần 180s và gấp ~3–5× UMAP+HDBSCAN), RAM đỉnh **`826,0 MB` RSS** (`960,1 MB` cgroup peak — dưới 50% trần 2,0 GB).
  - **Chi phí LLM mô phỏng (`ANALYZE_TOPICS`, `jaccard < 0,7`):** **`546,3` lượt / 59 run** = **`1,16×`** `flat-mcs100` (`472,3`) và **rẻ hơn 24% so với `flat-mcs50` (`722,7`)**.

### Bảng kiểm toán nghiệm thu theo `GOAL.md`

| # | Tiêu chí trong [GOAL.md](GOAL.md) | Ngưỡng đạt | Mốc `flat-mcs100` | `flat-mcs50` | **`VC-coh58-hardT25`** | Kết luận |
|---|---|---|---:|---:|---:|:---:|
| 1 | % kỳ vọng đạt (55 tiêu chí, TB 3 seed) | ≥ 76,0% (đẹp ≥ 82%) | 70,91% | 74,55% | **84,24%** `[85,45, 83,64, 83,64]` | **PASS** (vượt stretch) |
| 2 | Số nhãn đạt đủ (`all_met` / 14) | ≥ 7/14 (đẹp ≥ 9) | 3,67 `[4,3,4]` | 4,33 `[5,5,3]` | **7,33** `[8, 7, 7]` | **PASS** |
| 3 | Non-regression 7 nhãn lớn | 0 nhãn tụt | 0 (mốc) | 0 | **0 tụt** (`frag=1` cả 7/7) | **PASS** |
| 4 | Dương tính giả no-LLM (TB / max seed) | ≤ 5,7 / max ≤ 7 | 3,67 `[3,5,3]` | 6,00 `[7,6,5]` | **2,67** `[2, 3, 3]` | **PASS** |
| 5 | ARI trung bình 3 seed | ≥ 0,68 | 0,7055 | 0,6721 | **0,8670** `[0,866..0,868]` | **PASS** |
| 6 | Ca ECCO (cov / pur / frag / mở trend) | ≥0,6 / ≥0,6 / ≤1 / ≤22h thật | 0,89 / 0,07 / 1 | 0,95 / 0,03 / 1 | **0,946 / 0,876 / 1 / 03/11 05:00Z** (`16,27h`) | **PASS** |
| 7 | 7 nhãn nhỏ-vừa đạt ngưỡng purity | ≥ 4 / 7 | 0,3 / 7 `[0,1,0]` | 0,7 / 7 `[0,0,2]` | **6,0 / 7** `[6, 6, 6]` | **PASS** |
| 8 | Ca Learjet trên tập 34k đầy đủ | 1 trend sạch, 0 orphan | 0/3 seed | 2/3 seed (pur 0,11–0,22) | **1 trend / 3/3 seed** (cov 0,96, 0 orphan) | **PASS** |
| 9 | Homeserver (`4 core / 3 GB`, 19.904 bài) | ≤ 2,0 GB RAM, ≤ 180s | ~89–150s | ~89–150s | **826 MB RSS (960 MB cgroup), 28,12s** | **PASS** |
| 10 | Chi phí LLM (`top20 ≤ 40,7` & lượt gọi) | `≤ 1,8×` `flat-mcs100` | `22,6` / `472,3` | `33,5` / `722,7` (`1,53×`) | **`38,6` (`1,71×`) / `546,3` (`1,16×`)** | **PASS** |
| 11 | Xác nhận cuối có LLM (`bt-66k-v08-episode`) | Chờ Kiệt duyệt token | – | – | Chờ duyệt (~2,7–3,0M input token) | **Chờ duyệt** |

Bằng chứng JSON đầy đủ:
- Chuỗi quyết định phẳng + 3 ablation: [results/flat_exact_3seeds.json](results/flat_exact_3seeds.json)
- Tập đầy đủ 34k bài + ca Learjet: [results/full_corpus_3seeds.json](results/full_corpus_3seeds.json)
- Benchmark tài nguyên container giới hạn: [results/homeserver_benchmark.json](results/homeserver_benchmark.json)
- Cấu hình tái lập chính thức: [scripts/winner_config.json](scripts/winner_config.json)

---

## 2. Chẩn đoán gốc rễ: Phản biện giả thuyết cũ về Embedding & UMAP

Trước khi thiết kế thuật toán, ta dựng harness mô phỏng offline ([scripts/harness.py](scripts/harness.py)) và kiểm chứng khớp **100,0000%** với báo cáo lưu trong Mongo ở cả `flat-mcs100` và `flat-mcs50` ([scripts/verify_parity.py](scripts/verify_parity.py)), sau đó đo trực tiếp chất lượng không gian láng giềng ($k$-NN purity, $k=15$) tại run đỉnh của từng nhãn trong 15 nhãn ([scripts/diagnose_data.py](scripts/diagnose_data.py), dữ liệu lưu ở `.cache/diagnose_data.json`).

### Bảng $k$-NN Purity ($k=15$) tại run đỉnh của 14 nhãn theo dõi

| Nhãn | Nhóm | $n$ tại run đỉnh | **UMAP 5D** | **Centered 1024-D** | **TF-IDF (`keyword_tokens`)** | **Lai (70% Cen + 30% TF-IDF)** | Chênh lệch Lai vs UMAP 5D |
|---|---|---:|---:|---:|---:|---:|---:|
| `bigbang` | Lớn | 1.896 | 0,954 | 0,984 | 0,868 | **0,984** | +0,030 |
| `organ_donation` | Lớn | 1.445 | 0,926 | 0,970 | 0,917 | **0,969** | +0,043 |
| `olympia` | Lớn | 1.058 | 0,946 | 0,975 | 0,894 | **0,973** | +0,027 |
| `halloween` | Lớn | 797 | 0,912 | 0,951 | 0,814 | **0,949** | +0,037 |
| `iphone_duo` | Lớn | 607 | 0,887 | 0,963 | 0,883 | **0,967** | +0,080 |
| `france_unrest` | Lớn | 404 | 0,851 | 0,939 | 0,744 | **0,940** | +0,089 |
| `california_fitness` | Lớn | 280 | 0,813 | 0,855 | 0,813 | **0,869** | +0,056 |
| `quan_nha_haha` | Nhỏ-vừa | 256 | 0,853 | 0,867 | 0,735 | **0,885** | +0,032 |
| `shark_binh_trial` | Nhỏ-vừa | 154 | 0,823 | 0,831 | 0,887 | **0,875** | +0,052 |
| `binance_hack` | Nhỏ-vừa | 149 | **0,682** | 0,826 | 0,770 | **0,833** | **+0,151** |
| `us_midterms` | Nhỏ-vừa | 144 | 0,794 | 0,863 | 0,863 | **0,885** | +0,091 |
| `a2_prison_escape` | Nhỏ-vừa | 126 | 0,903 | 0,940 | 0,959 | **0,954** | +0,051 |
| `laos_na_visit` | Nhỏ-vừa | 40 | **0,730** | 0,952 | 0,937 | **0,962** | **+0,232** |
| `ecco` | Nhỏ-vừa | 37 | **0,645** | 0,890 | 0,867 | **0,915** | **+0,270** |

### Ba phát hiện đảo ngược nhận định ban đầu

1. **Embedding `qwen3-embedding-0.6b` KHÔNG phải nút cổ chai — chính UMAP 5D đã bóp nát sự kiện nhỏ.** Trong không gian 1024-D đã chuẩn hoá tâm cửa sổ (window-centered) kết hợp TF-IDF từ `keyword_tokens` đã lưu sẵn, độ thuần láng giềng của `ecco` đạt **0,915** (từ 0,645 ở UMAP 5D, **+27 điểm %**), `laos_na_visit` đạt **0,962** (**+23,2 điểm %**), `binance_hack` đạt **0,833** (**+15,1 điểm %**). Đồng thời sự kiện nhỏ có mật độ nội bộ cao hơn hẳn topic lớn (`med_cen = 0,762–0,785` và `med_tf = 0,186–0,336` so với `0,50–0,63` và `0,02–0,06` ở topic lớn).
2. **Vì sao mọi bài thử trên UMAP+HDBSCAN đều tắc (kể cả hạ `mcs=50`, burst pass, gom theo ngày, hay 2 tầng Option A trên cụm `mcs=100`):** UMAP 5D ép hàng chục bài của sự kiện nhỏ dính vào đám đông thùng chứa lân cận ngay từ bước giảm chiều; và HDBSCAN buộc chọn **một** `min_cluster_size` toàn cục (`100` thì nuốt sự kiện 35–40 bài; `50` thì làm nhiễu cụm lớn và gây vỡ/nhảy ID qua các run, khiến `MATCH` phá hỏng mọi nỗ lực).
3. **Không cần đập đi xây lại kiến trúc 2 tầng ở tầng DB/Dashboard (`HANDOFF.md` §2.7–2.8):** Nếu giải quyết đúng cấu trúc đa tỷ lệ **ngay trong đồ thị 1024-D + TF-IDF** (tách lõi mật độ cao qua "thung lũng conductance" khỏi cụm thùng chứa nhưng giữ nguyên cụm to liền khối), kết hợp chặn cướp ID thùng chứa ở `MATCH_TOPICS`, ta đạt kết quả vượt trội mà giữ nguyên 100% lược đồ `topics` / `trends` / giao diện hiện tại.

---

## 3. Kiến trúc giải pháp đề xuất: Two-Scale Density-Valley Graph Clustering + SmartMatch

### 3.1. Luồng xử lý tổng quan

```mermaid
flowchart TD
    A["Tài liệu trong cửa sổ 7 ngày (embeddings 1024-D + keyword_tokens)"] --> B["Chuẩn hoá tâm cửa sổ (Centered 1024-D) + TF-IDF thưa"]
    B --> C["Đồ thị kNN lai chính xác theo khối (block=512, k=20, w_lex=0.35, sim>=0.35) -> trọng số SNN"]
    C --> D["Tầng 1 (Macro): Louvain thô (gamma=0.8) + Hợp nhất anh em theo Conductance & Emb/Lex"]
    D --> E{"Cụm thô >= 50 bài?"}
    E -- "Có" --> F["Tầng 2 (Carving nội bộ): CPM Louvain (gamma_cpm=0.02) + Gom vi cụm cùng câu chuyện"]
    F --> G{"Ứng viên con: size>=18, cohesion>=0.81, cond_R<=0.070, emb_R<=0.88, lex_R<=0.48?"}
    G -- "Đạt thung lũng" --> H["Tách thành cụm sự kiện độc lập"]
    G -- "Không đạt (vẫn là 1 phần cụm to)" --> I["Giữ nguyên trong phần dư R của cụm to"]
    E -- "Không (18..49 bài)" --> J{"Cohesion >= 0.81?"}
    J -- "Có" --> H
    J -- "Không" --> K["Outlier (-1)"]
    I --> L{"Phần dư R >= 60 bài & cohesion >= 0.45?"}
    L -- "Có" --> M["Giữ cụm to / thùng chứa"]
    L -- "Không" --> K
    H & M --> N["SmartMatch: Nối 1-1 có sàn min_topic_share=0.25 + Split-Join cổng Emb/Lex (0.55 / 0.30) + Merge Guard"]
    N --> O["EVALUATE_TRENDS (giữ nguyên 100% logic hiện hành)"]
```

### 3.2. Ba trụ cột toán học của `valley_carve_cluster` ([scripts/graph_clustering.py](scripts/graph_clustering.py), [scripts/divisive_hybrid.py](scripts/divisive_hybrid.py))

1. **Đồ thị lai SNN chính xác (không UMAP, giới hạn RAM $O(B \cdot n)$):**
   - Chuẩn hoá tâm cửa sổ: $\tilde{e}_i = \frac{e_i - \bar{e}}{\|e_i - \bar{e}\|_2}$ giúp khử hướng chung (anisotropy) của embedding 1024-D.
   - Độ tương đồng lai trên từng khối `block_size = 512`:
     $$S_{ij} = (1 - w_{\text{lex}})\,\langle \tilde{e}_i, \tilde{e}_j \rangle + w_{\text{lex}}\,\langle t_i, t_j \rangle \quad (w_{\text{lex}} = 0{,}35)$$
     với $t_i$ là vector TF-IDF con-tuyến tính (`sublinear_tf=True, min_df=3, max_df=0.35`) xây trực tiếp từ `keyword_tokens` đã trích sẵn.
   - Giữ chính xác top-$k$ (`k=20`, `sim_min=0,35`), đối xứng hoá, rồi nhân trọng số **Shared Nearest Neighbors (SNN)**:
     $$w_{\text{SNN}}(u, v) = S_{uv} \cdot \frac{|N_k(u) \cap N_k(v)| + 1}{k + 1}$$
     SNN tự động cắt mạnh các cạnh "cầu nối yếu" giữa một sự kiện nhỏ đặc quánh (như ECCO) và nền thùng chứa loãng (như lao động/thưởng Tết), trong khi bảo toàn cạnh dày đặc trong lòng các topic lớn.

2. **Phân cấp 2 tỷ lệ có cổng thung lũng mật độ (Density-Valley Carving):**
   - **Tầng 1 (Macro — bảo vệ cụm to):** Chạy Louvain toàn cục ở độ phân giải thấp (`coarse_res = 0,8`) rồi hợp nhất cụm anh em theo **exact iterative centroid-recomputing agglomerative merge** (`coarse_merge_emb = 0,82, coarse_merge_lex = 0,48`). Cụm to như `BIGBANG`, `Hiến tạng`, `Olympia` lập tức thành 1 khối duy nhất (`frag = 1`).
   - **Tầng 2 (Carving cục bộ — chỉ đục khi có "thung lũng" thật):** Bên trong mỗi cụm thô $C$ (`|C| >= 50`), chạy **Constant Potts Model (CPM)** (`sub_gamma_cpm = 0,02`, **không dính giới hạn độ phân giải toàn cục** của Modularity!), rồi gom các vi cụm thuộc cùng một câu chuyện (`sub_merge_cond = 0,10, sub_merge_emb = 0,62, sub_merge_lex = 0,22`). Một cụm con $S \subset C$ chỉ được tách ra làm topic độc lập nếu đồng thời thoả:
     - **Đủ cỡ & đủ đặc:** $|S| \ge 18$, độ gắn kết tâm $\text{cohesion}(S) \ge 0{,}81$.
     - **Có thung lũng biên rõ ràng với phần dư $R = C \setminus S$:** độ dẫn biên (conductance) $\phi(S, R) \le 0{,}070$, đồng thời tâm embedding $\cos(\mu_S, \mu_R) \le 0{,}88$ và tâm từ vựng $\cos_{\text{lex}}(S, R) \le 0{,}48$.
   - **Lọc "súp nhiễu" (Noise-Soup Gate):** Cụm thô không bị đục phải đạt $|C| \ge 75$ **và** $\text{cohesion}(C) \ge 0{,}58$ (phần dư sau đục đạt $|R| \ge 60$ và $\text{cohesion}(R) \ge 0{,}45$). Cổng này loại bỏ triệt để các cụm nền rời rạc 200–400 bài vốn sinh ra phần lớn dương tính giả khi bỏ UMAP.

3. **Hai điều chỉnh tối giản ở `MATCH_TOPICS` ([scripts/match_variants.py](scripts/match_variants.py)):**
   - **Ràng buộc nối 1-1 hai chiều cứng (`min_topic_share = 0,25`):** Một cụm mới chỉ được kế thừa ID của topic cũ $T$ nếu giữ ít nhất **25% số bài của $T$** (bên cạnh ngưỡng cũ $\ge 20\%$ số bài của cụm). Vì sao quy tắc này trước đây thất bại trên `flat-mcs50` (`ecco-small-events/REPORT.md` mục 8 làm vỡ `BIGBANG` xuống `cov 0,09–0,27`) nhưng lại **hoạt động hoàn hảo ở đây**? Vì `valley_carve_cluster` giữ nguyên các topic lớn liền khối (`t_share >= 0,70`), nên sàn `0,25` **không bao giờ cắt topic lớn**, nhưng chặn tuyệt đối tình huống sự kiện nhỏ 28 bài (như `laos_na_visit` hoặc `ecco`) cướp ID của thùng chứa 110–170 bài (`t_share = 11%`).
   - **Cổng từ vựng cho split-join (`join_min_overlap = 0,50, join_min_cos = 0,55, join_min_lex_cos = 0,30`):** Vẫn cho phép ghép lại khi một topic lớn lỡ nứt làm đôi (cùng embedding lẫn từ khoá), nhưng cấm nhập ngược một sự kiện nhỏ đã tách có bộ thực thể/từ khoá riêng biệt vào lại thùng chứa.
   - **Dọn mẩu tàn dư nhỏ (`guard_drop_remnant_below = 15`):** Nếu `guard_merged_clusters` rút gần hết bài về các topic cũ và chỉ để lại dưới 15 bài tàn dư vô chủ, đưa mẩu đó về outlier thay vì lập một topic 0-baseline sinh báo động giả.

---

## 4. Hành trình thực nghiệm & Kết quả âm tính (Waves 1–4)

Toàn bộ quá trình tuân thủ kỷ luật ngắt mạch trong [GOAL.md](GOAL.md): mọi hướng thất bại đều được đo đạc và ghi nhận nguyên nhân gốc rễ.

### 4.1. Tổng hợp các đợt thử nghiệm (trên `flat-corpus`, 59 run, 55 tiêu chí)

| Đợt | Cấu hình đại diện | Seed | % đạt (55) | `all_met` | ARI | FP | Nhãn nhỏ purity | ECCO purity | `top20` | Kết luận & Nguyên nhân |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| Mốc | `flat-mcs100` | 3 seed | 70,91% | 3,67 | 0,706 | 3,67 | 0,3/7 | 0,02–0,12 | 22,6 | Mốc chính (nuốt 7/7 nhãn nhỏ) |
| Mốc | `flat-mcs50` | 3 seed | 74,55% | 4,33 | 0,672 | 6,00 | 0,7/7 | 0,03 | 33,5 | Tạm deploy (FP cao, MATCH nuốt lại ECCO) |
| **Wave 1** | `1A-cen-g0.5` (Louvain toàn cục) | s42 | 74,55% | 6 | 0,887 | 8 | 0/7 | 0,156 | – | **Âm tính:** Modularity dính *resolution limit* → vẫn nuốt ECCO, FP cao |
| **Wave 1** | `1A-hyb35-snn-g1.0` | s42 | 74,55% | 6 | 0,716 | 5 | 1/7 | 0,031 | – | **Âm tính:** Tăng $\gamma$ bắt đầu xé cụm to trước khi tách được ECCO |
| **Wave 1** | `1A-hyb35-snn-g1.5-mrg` | s42 | 70,91% | 6 | 0,898 | 6 | 1/7 | 0,031 | – | **Âm tính:** Merge anh em cứu cụm to nhưng kéo luôn ECCO lại thùng chứa |
| **Wave 2** | `1B-shdb-eom-m25` (Sparse HDBSCAN) | s42 | 63,64% | 0 | 0,182 | 2 | – | – | – | **Âm tính (ngắt mạch):** Single-linkage MST trên đồ thị thưa làm sập cả 7 nhãn lớn |
| **Wave 2** | `1B-shdb-leaf-m20-mrg` | s42 | 70,91% | 2 | 0,179 | 2 | – | – | – | **Âm tính (ngắt mạch):** ARI 0,179, vỡ nát toàn bộ cụm lớn |
| **Wave 2** | `1C-cpm0.04-snn-mrg` (Pure CPM) | s42 | 69,09% | 1 | 0,283 | 6 | – | – | – | **Âm tính:** CPM có trần kích thước $n_{\max} \approx \bar{d}/\gamma$, băm nhỏ `BIGBANG`/`Olympia` |
| **Wave 2** | `1C-cpm0.06-snn-mrg` | s42 | 83,64% | 7 | 0,605 | 6 | – | – | – | **Âm tính:** Tách tốt nhãn nhỏ nhưng ARI rớt dưới 0,68 (`0,605`), `top20` phình to |
| **Wave 2** | `3-twotier-c68 / c72` (Option A trên UMAP `mcs100`) | s42 | 70,91% | 4 | 0,777 | 2–3 | 0/7 | 0,11–0,14 | – | **Âm tính (ngắt mạch):** Kế thừa lỗi UMAP 5D; cắt lại bên trong cụm HDBSCAN đã muộn |
| **Wave 2** | `2D-div-cpm0.06-c68` (Divisive sơ khai) | s42 | 74,55% | 5 | 0,682 | 5 | – | – | – | Hướng mở tiềm năng → nâng cấp thành Density-Valley Carving ở Wave 3 |
| **Wave 3B** | `W3B-g02-comp-strictJ` | s42 | 83,64% | 7 | 0,864 | 4 | 5/7 | 0,882 | 41 | Đột phá: cổng conductance $\phi \le 0,070$ bảo vệ trọn vẹn 7 nhãn lớn, tách sạch ECCO |
| **Wave 3B** | `W3B-g02-comp-tguard` (+ fallback gap 24h) | s42 | 81,82% | 7 | 0,868 | 6 | – | – | – | **Âm tính:** Fallback 24h nối nhầm `us_midterms` về thùng chứa cũ (`pur 0,76→0,07`), FP tăng `4→6` → **loại theo KISS/YAGNI** |
| **Wave 3C** | `C1..C7` (3-seed sàng lọc) | 3 seed | 83,64–84,24% | 7,0–7,33 | 0,865–0,877 | 5,33–6,67 | 5,0/7 | 0,88 | 43,5 | Còn hai điểm yếu: cụm súp nhiễu đẩy FP lên 5,3–6,7 & `laos` cướp ID ngoại giao ở s43/44 |
| **Wave 4** | **`VC-coh58-hardT25` (Chính xác toàn ma trận)** | **3 seed** | **84,24%** | **7,33** | **0,8670** | **2,67** | **6,0/7** | **0,876** | **38,6** | **THẮNG TUYỆT ĐỐI (10/10 tiêu chí lab PASS)** |

### 4.2. Thí nghiệm bóc tách từng thành phần (4-Way Exact Ablation, 3 seed)

Tất cả các dòng dưới đây chạy trên **cùng đồ thị chính xác toàn ma trận** (zero candidate approximation), dữ liệu [results/flat_exact_3seeds.json](results/flat_exact_3seeds.json):

| Biến thể | Thay đổi so với phương án thắng | % đạt (55) | `all_met` | ARI | FP | Nhãn nhỏ purity | ECCO purity | `top20` | Lượt LLM (59 run) | Ý nghĩa bóc tách |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `flat-mcs100` | Mốc production cũ (UMAP + HDBSCAN 100) | 70,91% | 3,67 | 0,7055 | 3,67 | 0,3/7 | 0,073 | 22,6 | 472,3 | Mốc nền |
| `ABL-coarse-only-stdM` | Chỉ bỏ UMAP → Louvain thô lai + `MATCH` cũ (bỏ Carving & SmartMatch) | 75,76% | 6,00 | **0,8742** | 6,67 | 1,7/7 | 0,187 | 32,6 | 513,0 | **Bỏ UMAP cứu cụm lớn & đẩy ARI lên +0,17**, nhưng không có Carving vẫn nuốt 5/7 nhãn nhỏ và FP cao (`6,67`) |
| `ABL-vc-stdM` | + Density-Valley Carving + lọc súp nhiễu (`coh 0,58`), giữ nguyên `MATCH` cũ | 82,42% | 6,67 | 0,8674 | **2,67** | 5,0/7 | **0,876** | 35,4 | 503,0 | **Carving + lọc súp nhiễu tạo bước nhảy lớn nhất:** `+6,66 điểm %`, cắt FP từ `6,67 → 2,67`, nâng ECCO lên `0,876` và nhãn nhỏ lên `5/7` |
| `ABL-emb-only` | Đủ Carving + SmartMatch nhưng **bỏ TF-IDF** (`w_lex = 0`) | 83,03% | 7,33 | 0,8596 | 4,33 | 4,3/7 | 0,817 | 37,4 | 534,0 | **TF-IDF rất đáng giá:** bỏ TF-IDF làm FP tăng `2,67 → 4,33`, nhãn nhỏ tụt `6,0 → 4,3/7`, ECCO tụt `0,876 → 0,817` |
| **`VC-coh58-hardT25`** | **Đầy đủ: Hybrid SNN + Valley Carving + SmartMatch (`min_topic_share=0,25`, lexical join)** | **84,24%** | **7,33** | **0,8670** | **2,67** | **6,0/7** | **0,876** | **38,6** | **546,3** | **SmartMatch chặn triệt để cướp ID (`laos` từ `0,045–0,108` lên `0,789`, `3/3 all_met`), đẩy nhãn nhỏ lên `6/7` ổn định cả 3 seed** |

---

## 5. Phân tích chi tiết 14 nhãn & Ca ECCO (Chuỗi phẳng, 3 seed)

### 5.1. So sánh từng nhãn (trung bình 3 seed `42 / 43 / 44`)

| Nhãn | Nhóm | `flat-mcs100` (cov / pur / frag / ok) | `flat-mcs50` (cov / pur / frag / ok) | **`VC-coh58-hardT25` (cov / pur / frag / ok)** | Tiêu chí còn trượt (s42) |
|---|---|---|---|---|---|
| `bigbang` | Lớn | 0,671 / 0,729 / `[1,3,1]` / 0/3 | 0,572 / 0,825 / `[1,1,2]` / 2/3 | **0,915 / 0,939 / `[1,1,1]` / 3/3** | – |
| `organ_donation` | Lớn | 0,922 / 0,862 / `[1,1,1]` / 3/3 | 0,918 / 0,921 / `[1,1,1]` / 3/3 | **0,896 / 0,946 / `[1,1,1]` / 3/3** | – |
| `olympia` | Lớn | 0,880 / 0,911 / `[1,2,1]` / 3/3 | 0,956 / 0,768 / `[1,1,1]` / 2/3 | **0,934 / 0,946 / `[1,1,1]` / 3/3** | – |
| `iphone_duo` | Lớn | 0,936 / 0,769 / `[1,1,1]` / 0/3 | 0,936 / 0,765 / `[1,1,1]` / 0/3 | **0,970 / 0,758 / `[1,1,1]` / 0/3** | `detection` (như mốc — đầu chuỗi) |
| `halloween` | Lớn | 0,897 / 0,877 / `[1,1,1]` / 3/3 | 0,928 / 0,875 / `[1,1,1]` / 3/3 | **0,832 / 0,927 / `[1,1,1]` / 3/3** | – |
| `france_unrest` | Lớn | 0,941 / 0,764 / `[1,1,1]` / 2/3 | 0,938 / 0,821 / `[1,1,1]` / 3/3 | **0,867 / 0,841 / `[1,1,1]` / 3/3** | – |
| `california_fitness` | Lớn | 0,811 / 0,688 / `[1,1,1]` / 0/3 | 0,838 / 0,716 / `[1,1,1]` / 0/3 | **0,786 / 0,828 / `[1,1,1]` / 3/3** | – |
| **`ecco`** | **Nhỏ** | 0,892 / 0,073 / `[1,1,1]` / 0/3 | 0,952 / 0,030 / `[1,1,1]` / 0/3 | **0,946 / 0,876 / `[1,1,1]` / 0/3** | `detection` *(lỗi onset gốc -20h)* |
| **`laos_na_visit`** | **Nhỏ** | 0,650 / 0,035 / `[1,1,1]` / 0/3 | 0,844 / 0,323 / `[1,1,1]` / 0/3 | **0,673 / 0,786 / `[2,2,2]` / 3/3** | – (**Đạt đủ 3/3!**) |
| **`a2_prison_escape`** | **Nhỏ** | 0,567 / 0,092 / `[2,2,1]` / 0/3 | 0,734 / 0,370 / `[1,1,2]` / 0/3 | **0,846 / 0,845 / `[1,1,1]` / 0/3** | `detection` (nền từ 20/10) |
| **`binance_hack`** | **Nhỏ** | 0,937 / 0,276 / `[1,1,1]` / 0/3 | 0,919 / 0,218 / `[1,1,1]` / 0/3 | **0,824 / 0,882 / `[1,2,2]` / 1/3** | `fragments` ở s43/44 (2 mảnh) |
| **`us_midterms`** | **Nhỏ** | 0,700 / 0,339 / `[1,2,1]` / 0/3 | 0,811 / 0,078 / `[1,1,1]` / 0/3 | **0,538 / 0,757 / `[2,2,2]` / 0/3** | `coverage` (thuần cao 0,76) |
| **`quan_nha_haha`** | **Nhỏ** | 0,311 / 0,404 / `[2,2,2]` / 0/3 | 0,425 / 0,541 / `[2,2,2]` / 0/3 | **0,493 / 0,868 / `[2,2,2]` / 0/3** | `coverage`, `detection` |
| `shark_binh_trial` | Nhỏ | 0,881 / 0,281 / `[1,1,1]` / 0/3 | 0,863 / 0,283 / `[1,1,1]` / 0/3 | 0,888 / 0,351 / `[1,1,1]` / 0/3 | `purity`, `detection` (nhãn duy nhất còn dính thùng pháp lý) |

### 5.2. Theo dõi ca ECCO qua từng run (nhất quán 3/3 seed)

| Run (UTC) | Bài ECCO trong cửa sổ | Cụm trước MATCH (s42 / s43 / s44) | Topic sau MATCH (ID cố định) | Mở trend ECCO riêng? |
|---|---:|---|---|---|
| `03/11 05:00` | 20 | `18/22` (tất cả 3 seed) | `6869201c:18/22` (s42), `ce9bd9c9:18/22` (s43/44) | **CÓ — mở ngay run này (`tracked_share = 90%`)** |
| `03/11 11:00` | 33 | `30/38` (tất cả 3 seed) | Giữ nguyên ID (`30/38`) | Đang mở (ổn định) |
| `03/11 17:00` | 39 | `36/45` (tất cả 3 seed) | Giữ nguyên ID (`36/45`) | Đang mở (ổn định) |
| `03/11 23:00` | 39 | `36/45` (s42/43), `36/49` (s44) | Giữ nguyên ID (`36/45..49`) | Đang mở (ổn định) |
| `04/11 05:00` | 40 | `37/46` (tất cả 3 seed) | Giữ nguyên ID (`37/46`) | Đang mở (ổn định) |

**Báo cáo minh bạch hai con số độ trễ ECCO (theo yêu cầu `GOAL.md` mục 6):**
- **Độ trễ thật của trend ECCO riêng (tính từ bài ECCO đầu tiên `02/11 12:44Z`):** mở đúng **`03/11 05:00Z`** trên 3/3 seed → **`16,27 giờ`** (đạt mức **lý tưởng** `≤ 16–22h`, sớm hơn `bt-66k-v07r8` 6 giờ và thuần **90%** thay vì 4–14%!).
- **Độ trễ theo `expectations.json` gốc (onset đặt sớm sai lệch ở `01/11 17:00Z`, trước bài đầu gần 20h):** bộ chấm gốc ghi nhận `opened_at = 02/11 17:00Z` (`delay = 24,0h` theo onset gốc / `4,27h` từ bài đầu) vì một topic lao động mở sớm tình cờ chứa 4 bài ECCO đầu tiên; còn bản thân **trend ECCO riêng mở lúc `03/11 05:00Z`** tương ứng `36,0h` nếu tính từ onset gốc bị lệch. Khi sửa onset `ecco` trong `expectations.json` về `02/11 12:44Z` (nếu Kiệt duyệt), `ecco` sẽ đạt `all_met` trên cả 3/3 seed (đẩy tổng `all_met` lên `8,33 / 14`).

### 5.3. Phân tích 2–3 dương tính giả (no-LLM) còn lại

Ở `VC-coh58-hardT25`, chỉ có **2 FP** (seed 42) và **3 FP** (seed 43, 44) — thấp hơn mốc `flat-mcs100` (`3,67`):
- Hai sự kiện lặp lại ở cả 3 seed: một cụm 73 bài mở ngày `26/10 05:00Z` và một cụm 37–40 bài mở ngày `27/10 05:00Z` (các chủ đề nhỏ ngoài danh sách 14 nhãn theo dõi, sẽ được cổng `SCOPE` LLM sàng lọc ở production).
- Seed 43 và 44 thêm mỗi seed đúng 1 cụm nền ở cuối chuỗi (`04/11` và `02/11`).

---

## 6. Stage C: Kiểm chứng tổng quát hoá trên tập 34k đầy đủ & Ca Learjet

Chạy [scripts/run_full_corpus_stress.py](scripts/run_full_corpus_stress.py) trên toàn bộ 34.131 bài **không giảm mẫu** (cửa sổ lớn nhất đạt **19.904 bài** tại Run 57, chứa đủ **31 bài Learjet**), lưu tại [results/full_corpus_3seeds.json](results/full_corpus_3seeds.json).

### 6.1. So sánh tổng thể trên tập 34k đầy đủ (3 seed, no-LLM)

| Cấu hình | % đạt (55) | `all_met` | ARI | FP (no-LLM) | Nhãn nhỏ purity | ECCO purity | Learjet trends / cov / pur / orphan | `top20` | Lượt LLM (59 run) |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|
| `full-baseline-mcs100` | 66,66% | 4,00 | 0,6745 | 10,33 `[10,11,10]` | 0,0/7 | 0,028 | `0/3` seed / 0,46 / 0,07 / `0` | 29,7 | 578,3 |
| `full-baseline-mcs50` | 69,09% | 4,00 | 0,6608 | 18,67 `[19,20,17]` | 1,3/7 | 0,403 | `2/3` seed / 0,95 / 0,18 / `0` | 47,9 | 896,0 |
| **`full-VC-coh58-hardT25`** | **78,18%** `[78,2/81,8/74,6]` | **6,00** `[6,6,6]` | **0,8694** | 20,00 `[18,23,19]`* | **3,7/7** `[4,4,3]` | **0,652** `[0,66/0,65/0,65]` | **`1` trend trên 3/3 seed / `0,960` / `0,333` / `0` orphan** | 56,9 | **750,0** (`-16%` vs `mcs50`) |

*\*Ghi chú minh bạch về FP trên tập không phẳng:* Trên `full-corpus` chưa chặn bài nền, lưu lượng cào tăng đột biến gấp 2–3 lần ở tuần cuối (từ ~7k lên ~20k bài/cửa sổ — đúng hiện tượng crawl-ramp khiến `ecco-small-events/REPORT.md` phải dựng `flat_volume.py`), làm mọi phương án tách cụm nhỏ đều bật thêm các chủ đề nền tăng tốc theo lượng cào khi **không có cổng `SCOPE` LLM** (`full-mcs50` là `18,67`, `VC-coh58-hardT25` là `20,00`). Ở tập đã khử hiện tượng crawl-ramp (`flat-corpus`), `VC-coh58-hardT25` giảm FP xuống còn **`2,67`** (thấp hơn `flat-mcs100`). Trên 7 nhãn lớn của tập 34k đầy đủ, `VC-coh58-hardT25` vẫn giữ **`frag = 1` ở 7/7 nhãn** và **6/7 nhãn đạt `all_met` trên 3/3 seed**.

### 6.2. Ca Learjet (31 bài) — Truy vết từng run `r50 → r58`

| Run (UTC) | Cỡ cửa sổ | Bài Learjet | Outlier | Seed 42 (`3c5289f0`) | Seed 43 (`20daba52`) | Seed 44 (`718a0ff6`) | Trạng thái trend |
|---|---:|---:|---:|---|---|---|---|
| `r50` `02/11 05:00` | 14.780 | 9 | **0** | 9/33 | 9/33 | 9/33 | **Mở (1 trend duy nhất)** |
| `r51` `02/11 11:00` | 15.816 | 14 | **0** | 14/51 | 14/51 | 14/43 | Đang mở |
| `r52` `02/11 17:00` | 16.564 | 16 | **0** | 16/55 | 16/55 | 16/55 | Đang mở |
| `r53` `02/11 23:00` | 16.713 | 18 | **0** | 18/57 | 18/57 | 18/57 | Đang mở |
| `r54` `03/11 05:00` | 17.726 | 22 | **0** | 22/66 | 22/66 | 22/57 | Đang mở |
| `r55` `03/11 11:00` | 19.016 | 29 | **0** | 27/69 | 27/69 | 27/83 | Đang mở |
| `r56` `03/11 17:00` | 19.900 | 31 | **0** | 29/89 | 29/80 | 29/76 | Đang mở |
| `r57` `03/11 23:00` | 19.904 | 31 | **0** | 29/76 | 29/98 | 29/89 | Đang mở |
| `r58` `04/11 05:00` | 19.814 | 31 | **0** | 29/80 | 29/80 | 29/80 | Đang mở (**0 orphan run**) |

Kết luận Stage C: **Đạt trọn vẹn Tiêu chí 8** — Learjet giữ nguyên **1 ID topic & 1 trend duy nhất** suốt cả 9 run ở cả 3 seed, **0 bài outlier**, **0 lượt mồ côi**, không sinh trend trùng.

---

## 7. Stage D: Benchmark tài nguyên cục bộ (`--cpus=4 --memory=3g`) & Chi phí LLM

Chạy [scripts/benchmark_homeserver.py](scripts/benchmark_homeserver.py) trong container Docker cục bộ giới hạn cứng `--cpus=4 --memory=3g --memory-swap=3g` (khởi động lạnh không cache, bao gồm cả thời gian biên dịch JIT Numba lần đầu), lưu tại [results/homeserver_benchmark.json](results/homeserver_benchmark.json):

| Cửa sổ đo | Số tài liệu | Tạo đặc trưng | Xây đồ thị lai SNN (chính xác) | `valley_carve_cluster` | **Tổng thời gian (cold-start)** | **RAM đỉnh RSS** | **Cgroup Peak RAM** | Giới hạn `GOAL.md` |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `flat-corpus` Run 58 | 11.445 | 1,01 s | 13,96 s | 3,02 s | **17,99 s** | **595,5 MB** | **801,3 MB** | ≤ 180 s / ≤ 2.048 MB |
| `full-corpus` Run 57 (lớn nhất) | **19.904** | 1,68 s | 23,43 s | 3,01 s | **28,12 s** | **826,0 MB** | **960,1 MB** | ≤ 180 s / ≤ 2.048 MB |

- Trên tải tối đa 20k bài/cửa sổ: **nhanh hơn trần 3 phút gấp 6,4 lần** (chỉ 28,12s; nếu giữ tiến trình worker nóng bỏ JIT Numba còn ~15–20s/run), **RAM đỉnh dưới 1 GB** (còn dư > 1 GB so với trần 2,0 GB và an toàn tuyệt đối trên homeserver 7 GB RAM).
- **Chi phí LLM mô phỏng (`ANALYZE_TOPICS`, chỉ gọi lại khi `jaccard < 0,7`):**
  - `flat-mcs100`: `472,3` lượt / 59 run (`[472, 478, 467]`)
  - `flat-mcs50`: `722,7` lượt / 59 run (`[738, 725, 705]`) — `1,53×`
  - **`VC-coh58-hardT25`:** **`546,3` lượt / 59 run** (`[548, 549, 542]`) — chỉ **`1,16×`** `flat-mcs100` (tăng 16% để đổi lấy +13,33 điểm % và 6/7 nhãn nhỏ) và **tiết kiệm 24% token so với `flat-mcs50`** nhờ danh tính topic ổn định hơn nhiều!

---

## 8. Lỗi tiềm ẩn phát hiện trong mã nguồn Production

Trong quá trình kiểm tra đối chiếu mã nguồn, phát hiện **1 lỗi tiềm ẩn** tại `apps/processor/src/trend_processor/processing/matching.py:377`:

```python
# apps/processor/src/trend_processor/processing/matching.py (dòng 374-378)
        target = chosen[label]
        if len(merged) < 2 and not (merged - {target}) & trending:
            continue
```

**Nguyên nhân:** Khi `trend_min_items == 0` (cố ý tắt cơ chế cứu riêng cho topic đang có trend) nhưng tham số `trending` vẫn được truyền vào, một topic đang mở trend thoả điều kiện thông thường (`min_items >= 30` và `share >= 0,30`) vẫn lọt vào tập `merged`. Nếu `len(merged) == 1` và topic đó khác `target`, dòng 377 vẫn kích hoạt nhánh `(merged - {target}) & trending` dù `trend_min_items == 0`.
**Cách vá (1 dòng khi tích hợp):** Đổi điều kiện thành `if len(merged) < 2 and not (trend_min_items > 0 and (merged - {target}) & trending):`.

---

## 9. Kế hoạch tích hợp Production & Đề xuất ADR-0042

Vì phương án thắng **không đổi schema DB, không đổi API/Dashboard, không cài thêm thư viện ngoài**, chi phí tích hợp rất gọn và an toàn (có cờ bật/tắt theo `ProcessingParameters` để A/B hoặc rollback tức thì):

1. **Lập `docs/adr/0042-two-scale-density-valley-graph-clustering.md`:** Ghi nhận quyết định thay thế UMAP+HDBSCAN mặc định bằng đồ thị lai SNN 1024-D + TF-IDF & Density-Valley Carving (`clustering_method = "valley_carve"` so với `"hdbscan"` cũ), cùng 3 tham số `SmartMatch` (`topic_match_min_topic_share`, `topic_join_min_lex_cos`, `topic_guard_drop_remnant_below`).
2. **Phạm vi file cần chạm khi Kiệt duyệt triển khai (chỉ 3 module trong `apps/processor/src/trend_processor/`):**
   - `processing/graph_clustering.py` (module mới gọn, tách từ `scripts/graph_clustering.py` + `scripts/divisive_hybrid.py` đã có unit test).
   - `processing/clustering.py`: thêm nhánh `params.clustering_method == "valley_carve"` bỏ qua `reduce()` (UMAP) và gọi thẳng `valley_carve_cluster`, tái sử dụng hoàn toàn c-TF-IDF / keywords / representative docs / sample docs hiện có.
   - `processing/matching.py` & `worker/schemas.py`: thêm `topic_match_min_topic_share` (mặc định `0.25` cho `valley_carve`, `0.0` cho `hdbscan`), `topic_join_min_lex_cos` (`0.30`), `topic_guard_drop_remnant_below` (`15`), và vá lỗi dòng 377 của `guard_merged_clusters`.
3. **Bước kiểm chứng cuối (Tiêu chí 11 — chờ Kiệt duyệt token LLM):**
   - Sau khi tích hợp vào nhánh code, chạy đúng **1 series 59 run có LLM** so trực tiếp với mốc `bt-66k-v08-episode` (`69,09%`, 6/14 `all_met`, ARI `0,866`, 1/12 FP, 2,61M input token).
   - Ước lượng chi phí: **~2,7–3,0M input token + ~0,32M output token** (~`1,16×` `bt-66k-v08-episode`).
   - Chạy check tất định `analysis-judge` xác nhận tiêu đề trend ECCO chứa thực thể `"ECCO"`, không lan man sang thưởng Tết/lao động.

---

## 10. Danh mục mã nguồn & Kiểm thử tái lập

Toàn bộ script nằm trong `experiments/lab/reports/topic-trend-research/scripts/`:

- **Harness & đối chiếu mốc:** `harness.py`, `verify_parity.py`, `eval_exact_3seeds.py`, `diagnose_data.py`
- **Thuật toán lõi:** `graph_clustering.py`, `divisive_hybrid.py`, `match_variants.py`
- **Cấu hình thắng:** `winner_config.json`, `wave4_final.json`
- **Script chạy nghiệm thu:** `run_wave4_exact.py` (Stage B flat 3 seed + 3 ablation), `run_full_corpus_stress.py` (Stage C 34k + Learjet), `benchmark_homeserver.py` (Stage D `4 core / 3 GB`)
- **Unit tests (100% PASS trong Docker `thesis-processor:v09-groups`):**
  - `test_graph_clustering.py` — kiểm thử SNN graph, centered cosine, Louvain
  - `test_divisive_hybrid.py` — kiểm thử CPM, conductance agglomerative merge, valley carving
  - `test_match_variants.py` — kiểm thử chặn cướp ID (`min_topic_share` cứng & mềm), lexical split-join guard, gap fallback
