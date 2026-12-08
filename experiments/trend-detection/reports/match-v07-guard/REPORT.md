# Backtest merge guard (v0.7 T5): `bt-66k-v07r5`, `bt-66k-v07r6` so với `bt-66k-v07r3`

> 25–26/11/2026. Plan: docs/v0.7.0-plan.md (local reference: `docs/plans/v0.7.0-plan.md`) mục 3.9 và 3.11. ADR: [0026](../../../../docs/adr/0026-topic-merge-guard.md). Lab trước đó: [match-v07-sticky](../match-v07-sticky/REPORT.md).
> Mọi series: 59 run 6 giờ (20/10 17:00 → 04/11 05:00 UTC), join 0,5 / cos 0,5, `general_end_analyses = 2`, có LLM thật.
> - v07r3: không guard.
> - v07r5: guard 30 bài / 0,3; keyword và centroid của topic trong cụm bị guard vẫn lấy từ cả cụm (lỗi).
> - v07r6: như v07r5, nhưng keyword, tên và centroid được tính lại từ thành viên của từng topic (`guard_descriptions`).
>
> Lệnh đo: `experiments/lab/lab.sh rematch --name match-v07-guard/<series> --pipeline-series bt-66k-<series> --thresholds "" --min-overlaps 0.2 --join-overlaps 0.5 --join-cos 0.5 --guards 30:0.3 --stored`

## Đọc số thế nào

- Cụm HDBSCAN của mọi series giống hệt nhau (đã kiểm cả 59 run: cùng thành viên, cùng centroid).
- Nhưng ID topic sinh từ run ID, mà ghép tham lam phá hoà theo ID. Cùng bộ cụm, không guard, phát lại với ID của v07r3 ra 70 topic, của v07r5 ra 80, của v07r6 ra 76. **Chênh lệch giữa các series phần lớn là nhiễu phá hoà, không phải do guard.** Ví dụ BIGBANG có 4 topic ở v07r5 nhưng 7 ở v07r6, cả khi có lẫn không có guard.
- Vì vậy mỗi series so với **bản phát lại không guard dùng cùng ID của chính nó**.
- Cột `stored` của v07r5 và v07r6 khớp đúng từng con số với `guard:items=30,share=0.3` phát lại trong lab, nên lab và pipeline cùng một logic. Ở chế độ `shared_items`, MATCH không dùng centroid của topic, nên việc v07r6 tính lại centroid không đổi kết quả ghép.

## Topic

| Chỉ số | v07r5 không guard | **v07r5 guard** | v07r6 không guard | **v07r6 guard** |
|---|---|---|---|---|
| Topic | 80 | 79 | 76 | 74 |
| Topic sống 1 run | 15 | 15 | 14 | 12 |
| Cụm gộp ≥ 20 bài / 0,2 (`merge_clusters`) | 64 | 80 | 67 | 95 |
| **Topic bị nuốt** (`swallowed_topics`) | 72 | **49** (−32%) | 74 | **52** (−30%) |
| **Đổi topic chính của sự kiện mẫu** | 15 | **10** | 17 | **15** |
| Topic được phát hiện (không khớp sự kiện) | 14 (6) | 14 (7) | 14 (6) | 15 (7) |
| Cụm bị guard can thiệp | – | 40 | – | 54 |

- Số cụm gộp tăng khi có guard vì topic nhỏ không còn chết, nên lần sau HDBSCAN gộp lại thì vẫn đếm được.
- Sự kiện mẫu: độ thuần, số trend và độ trễ phát hiện giữ nguyên trong cùng series khi bật guard.

## Trend

| | v07r3 | v07r5 | v07r6 |
|---|---|---|---|
| Số trend | 12 | 12 | 13 |
| Trend ECCO: trạng thái cuối | RISING (share tăng giả vì bị gộp) | PEAKED | PEAKED |
| Trend ECCO: `title` (keyword topic) | "lao động, lào, chủ tịch" | **"lao động, lào, chủ tịch"** (lỗi keyword) | **"lao động, lương, nội vụ"** |
| Trend Lào | FALLING, topic chết im lặng | PEAKED, topic sống | PEAKED, topic sống |

- Trend ECCO vẫn sống trên một topic GENERAL (topic quay về GENERAL ở run cuối), và tên do LLM viết lại không còn chữ ECCO. Guard không xử lý chuyện này; đó là vấn đề trend ký sinh trên topic thùng chứa, mục 3.11 của plan.
- v07r6 có thêm một trend "Shark Bình và Mr Pips ra tòa" (DISMISSED). BIGBANG ra 4 trend thay vì 3. Một trend BIGBANG (mở 24/10 11:00) kết thúc với `title` "mz news, phim, anh trai": topic của nó trôi thành thùng chứa tin giải trí, đúng vấn đề của mục 3.11. Cả hai khác biệt đều đi theo nhiễu phá hoà ID, không theo guard.

## Ca ECCO/Lào ở run cuối (04/11 05:00)

| | v07r3 | v07r5 | v07r6 |
|---|---|---|---|
| Topic lao động: thành viên | 487 bài (178 bài Lào) | 309 bài, 0 bài Lào | 309 bài, 0 bài Lào |
| Topic lao động: keyword | lao động, lào, chủ tịch… | **lao động, lào, chủ tịch, quốc hội lào…** | **lao động, lương, nội vụ, người lao động, việc làm…** |
| Topic Lào | chết | 178 bài, EVENT | 178 bài, EVENT |

## Chi phí và thời gian

| | v07r3 | v07r5 | v07r6 |
|---|---|---|---|
| Lượt `ANALYZE_TOPICS` | 622 | 591 | 606 (24 trúng cache LLM) |
| Thời gian series | | 78 phút | 82 phút |
| MATCH_TOPICS | | 0,9 phút | **10,2 phút** |

MATCH chậm ở v07r6 vì phần tính lại keyword tách từ toàn bộ text của run mỗi khi có cụm bị guard. Mục 3.12 của plan (tách từ một lần ở BUILD_DOCUMENTS) sửa chỗ này.

## `bt-66k-v07r4` (bỏ)

Series này chạy bản guard đầu tiên của pipeline: nó đếm bài theo **mọi** lần xuất hiện cũ của topic, nên topic chết từ lâu vẫn giành được cụm và sống lại (94 lần can thiệp, 81 topic). Đã sửa thành "mỗi bài thuộc chủ gần nhất", lab và pipeline giờ gọi chung `guard_merged_clusters`. Số đo giữ trong `v07r4/` để tra lại.

## Kết luận

- Guard giải quyết vế **không gộp nhầm** ở cả hai series: số topic bị nuốt giảm 30–32%, ca ECCO/Lào được tách đúng về thành viên, và từ v07r6 đúng cả keyword.
- Vế **không tách nhầm** không xấu đi trong cùng series: sự kiện mẫu giữ nguyên, số đổi topic chính giảm.
- Không xử lý: trend sống trên topic GENERAL hoặc topic trôi nghĩa (ECCO, một trend BIGBANG). Phần này là mục 3.11 bước 2 và 3.
- Phát hiện phụ: kết quả MATCH nhạy với cách phá hoà theo ID topic (BIGBANG 4 hay 7 topic chỉ vì ID). Ghi vào plan để xử lý riêng.
- Đề xuất bật trong deploy với 30 bài / 0,3.
