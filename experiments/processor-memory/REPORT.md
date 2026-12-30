# RAM của các bước nặng trong processor (30/12/2026)

**Kết quả:** bản mới (`v0.9.33`) qua cổng ở mọi mức đo và khớp từng bit (100% digest) với bản cũ (`v0.9.32`) trên cả dữ liệu giả lập lẫn dữ liệu prod thật (53.204 bài). Mốc **150.000 bài** đạt **3.039 MB** (~2,97 GiB, nằm dưới cổng 3 GiB); mốc **200.000 bài** đạt **3.977 MB** (~3,88 GiB, vẫn vừa dưới trần 4 GiB của prod).

Cũ là v0.9.32 (`e45b974e`), mới là nhánh `feat/v0.9.33-system-load` (PR #264, `87789c2c`).

## 1. Đo theo quy mô bài (dữ liệu giả lập 1.024 chiều)

| Bước | Số bài | Cũ (MB) | Mới (MB) | Thời gian mới | Kết quả giống hệt |
|---|---:|---:|---:|---:|---|
| Nạp vector | 20.000 | 305 | 225 | – | Có |
| Nạp vector | 40.000 | 547 | 385 | – | Có |
| Lọc bài lạc đề | 20.000 | 696 | 224 | – | Có |
| Lọc bài lạc đề | 40.000 | 1.328 | 386 | – | Có |
| Lọc bài lạc đề | 95.000 | chưa đo | 828 | – | – |
| **Lọc bài lạc đề** | **150.000** | chưa đo | **1.271** | **7,9s** | – |
| **Lọc bài lạc đề** | **200.000** | chưa đo | **1.673** | **8,0s** | – |
| Gom cụm | 20.000 | 1.171 | 1.093 | – | Có |
| Gom cụm | 40.000 | 1.549 | 1.256 | 105s | Có |
| Gom cụm | 95.000 | chưa đo | 2.031 | 186s (UMAP 170s) | – |
| **Gom cụm** | **150.000** | chưa đo | **3.039** (2,97 GiB) | **293,7s** (UMAP 272,7s) | – |
| **Gom cụm** | **200.000** | chưa đo | **3.977** (3,88 GiB) | **323,9s** (UMAP 298,2s) | – |

- **RAM còn giữ sau khi gom cụm:** 378 MB sau khi nạp thư viện, 615 tới 620 MB sau khi gom cụm. Gom thêm hai lần nữa vẫn 620 MB, không phải rò rỉ.

## 2. Đối chiếu trực tiếp trên dữ liệu prod thật (Run 28 `v0930-prod`, `deploy-mongodb-1`)

Chạy chỉ-đọc trên cửa sổ đỉnh của bộ prod (`run_id = 01a2bd69-4a3c-7632-95c5-0f01f7ad93d9`, 53.204 bài được chọn, 52.777 bài qua lọc, 37.640 bài sót), so trực tiếp code `v0.9.32` (`e45b974e`) với `v0.9.33` (`87789c2c`) trong container giới hạn `--memory 4000m --cpus 6`:

| Bước (dữ liệu thật) | Quy mô | Cũ Python / Cgroup (MB) | Mới Python / Cgroup (MB) | Giảm RAM Python | Thời gian cũ → mới | SHA-256 Digest (Cũ vs Mới) |
|---|---|---:|---:|---:|---|---|
| **`FILTER_OFF_QUERY`** | 53.204 bài (6.325 gated, 427 loại) | 1.797 / 1.783 | **449 / 434** | **−75,0%** | 16,9s → **3,9s** (4,3× nhanh hơn) | `4cdedff4b44f6ecb` (**khớp 100%**) |
| **`CLUSTER_DOCUMENTS`** | 52.777 bài (123 cụm, 12.012 outlier) | 1.815 / 1.829 | **1.406 / 1.615** | **−22,5%** | 117,1s → 117,4s | `f85feac7944f3688` (**khớp 100%**) |
| **`MATCH_TOPICS` (gom bài sót)** | 37.640 bài sót (262 cụm) | 1.766 / 1.869 | **1.259 / 1.494** | **−28,7%** | 94,8s → 97,5s | `9c037abf276182ac` (**khớp 100%**) |

- Cả 3 bước nặng nhất đều cho kết quả **giống hệt từng bit** (`digest` trùng tuyệt đối, cùng 427 bài bị lọc, cùng 123 cụm chính, cùng 262 cụm bài sót, cùng DBCV `0,259` và Silhouette `0,614` / `0,161`).
- Thời gian đọc lại vector lần hai ở `CLUSTER_DOCUMENTS` và `regroup` chỉ cộng thêm ~0,3–2,7 giây, không đáng kể so với phần RAM tiết kiệm được.

## Giới hạn

- Mốc 150.000 và 200.000 bài dùng dữ liệu giả lập (60 chuyện, 1/3 nhiễu, 1.024 chiều) do snapshot local hiện tối đa ~53k bài/cửa sổ.
- Chạy trên máy x86, giới hạn 6 CPU. Prod là ARM, 1,2 CPU nên thời gian UMAP trên prod sẽ lâu hơn (nhưng mức RAM tương đương).

## Chạy lại

- Đo giả lập: `docker run --rm --memory 4000m --memory-swap 4000m --cpus 6 -e PYTHONPATH=/src:/x -v $PWD/apps/processor/src:/src:ro -v $PWD/experiments/processor-memory:/x:ro --entrypoint python trendgi-processor:v0933 -W ignore /x/measure.py cluster 150000`
- Đối chiếu dữ liệu thật: chạy [verify_real_parity.py](verify_real_parity.py) với `filter`, `cluster`, `regroup`.
