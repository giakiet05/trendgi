# ADR-0026: Merge guard: trả bài về topic cũ khi HDBSCAN gộp hai topic vào một cụm

> Status: Superseded by [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-11-25<br>
> Sửa đổi: [ADR-0018](0018-topic-matching-by-shared-items.md) (ghép một-một), bổ sung [ADR-0024](0024-topic-split-join-lifecycle-general-hysteresis.md) (join là chiều ngược lại)<br>
> Liên quan: v0.7.0-plan.md (local reference: `docs/plans/v0.7.0-plan.md`) mục 3.9, [ca ECCO/Lào](../investigations/2026-11-25-ecco-laos-trend.md), [lab sticky và guard](../../experiments/trend-detection/reports/match-v07-sticky), [so backtest](../../experiments/trend-detection/reports/match-v07-guard)

## Bối cảnh

Mỗi run gom cụm lại toàn bộ cửa sổ 7 ngày, nên bài cũ có thể rơi vào cụm khác so với run trước. ADR-0024 đã xử lý chiều **một topic tách thành nhiều cụm** (join). Chiều ngược lại, **một cụm chứa phần lớn bài của hai topic đang sống**, chưa được xử lý: ghép một-một trao cả cụm cho topic có nhiều bài chung hơn, topic kia không còn cụm nào để nối.

Ca gốc ở run cuối của `bt-66k-v07r3`: cụm 487 bài gồm 257 bài của topic lao động (ECCO) và 178 bài của topic "Chủ tịch Quốc hội Lào thăm Việt Nam".

- Topic Lào chết im lặng, trend của nó bị bỏ lơ.
- Topic lao động đổi nghĩa thành "lao động và Việt–Lào", `share_24h` tăng giả vì đếm cả bài Lào, nên trend ECCO giữ RISING sai.

Đo trên `bt-66k-v07r3`: 69 cụm trong 59 run chứa ≥ 20 bài và ≥ 20% cụm của từ hai topic run trước trở lên, tức gộp topic là chuyện thường chứ không phải ca hiếm.

## Các phương án

Đo bằng `lab rematch` trên cụm đã lưu của `bt-66k-v07r3` (không LLM), xem [report lab](../../experiments/trend-detection/reports/match-v07-sticky):

- **A. Giữ nguyên (deploy hiện tại).** 70 topic, 14 topic được phát hiện. Không xử lý được ca gộp.
- **B. Giữ cố định thành viên thô (sticky):** bài đã vào topic thì không bao giờ đổi, bài mới theo đa số của cụm.
  - Ngưỡng 0,2–0,3: bộ topic đóng băng theo run đầu (15 topic). Sự kiện mới bị nuốt vào topic chung chung: độ thuần BIGBANG 0,908 → 0,558, Olympia 0,66 → 0,2, số topic được phát hiện 14 → 5.
  - Ngưỡng 0,5: 601 topic, vì bài mới của chủ đề cũ không đủ đa số nên mỗi run lại sinh topic mới.
  - Hỏng cả hai chiều. Không làm.
- **C. Chỉ gom cụm bài mới, ghép theo tên topic (cách của repo legacy).** Mất ngữ cảnh 7 ngày nên cụm nhỏ và vụn. Không đo, vì pipeline v0.4 bỏ cách này có lý do.
- **D. Merge guard (chọn).** Giữ nguyên matcher. Riêng cụm nào chứa ≥ n bài và ≥ s phần cụm của từ hai topic trở lên thì bài cũ về lại topic cũ, chỉ bài còn lại theo topic mà matcher chọn. Lab: 30 bài / 0,3 can thiệp 35 cụm, ra 69 topic. Mọi chỉ số sự kiện và phát hiện giống hệt A, ca ECCO/Lào được tách.

## Quyết định

- **Merge guard trong `MATCH_TOPICS`** (`processing/matching.py`, `guard_merged_clusters`; nối vào step ở `steps/match_topics.py`, `guard_run`):
  - Chạy sau ghép một-một và join, chỉ ở chế độ `shared_items`.
  - Mỗi bài thuộc về **chủ gần nhất**: topic mới nhất từng chứa nó (xếp theo run lưu thành viên, run ID là UUIDv7). Topic thấy lần cuối từ lâu vẫn còn liệt kê bài cũ đã sang topic khác; nếu tính cả những bài đó, topic cũ sẽ giành được cụm và sống lại.
  - Cụm là gộp khi ≥ 2 topic mỗi topic làm chủ ≥ `topic_guard_min_items` bài và ≥ `topic_guard_min_share` phần cụm. Bài của các topic đó về lại chủ; bài khác (bài mới, outlier cũ, bài của topic nhỏ) theo topic được chọn.
  - Topic được giữ lại nhờ guard cập nhật `last_run_id`, `last_seen_at`, `previous_run_id`.
  - Mọi topic có bài trong cụm bị guard can thiệp (cả topic được chọn lẫn topic được giữ lại) được tính lại từ thành viên cuối cùng của nó: size, sources, bài mẫu, **keyword, tên và centroid** (`guard_descriptions`).
    - Keyword: c-TF-IDF trên mọi bài của run, giống bước CLUSTER (`group_keywords`). Cụm thường và outlier giữ nhóm riêng, cụm bị guard chia theo topic, nên trọng số so được với keyword của các cụm khác.
    - Centroid: trung bình embedding của thành viên cuối cùng trong run.
    - Lý do: bản đầu chỉ tính lại size và bài mẫu, nên ở `bt-66k-v07r5` topic lao động có 0 bài Lào mà vẫn mang keyword "lào, quốc hội lào" (lấy từ cả cụm gộp), và centroid trộn hai chủ đề làm lệch phép join của run sau.
    - Chỉ đọc text và embedding khi run có cụm bị guard, nên run không gộp không tốn thêm.
  - Counter `clusters_guarded`, `topics_kept_by_guard`.
  - Tham số snapshot: `topic_guard_min_items` (mặc định **0 = tắt**) và `topic_guard_min_share` (mặc định 0,3). Env `PROCESSING_TOPIC_GUARD_MIN_ITEMS`, `PROCESSING_TOPIC_GUARD_MIN_SHARE`; form Configuration có hai field "Merge guard posts" và "Merge guard share". Snapshot cũ không có field thì hành vi như cũ.
  - `lab rematch --guards` gọi chung `guard_merged_clusters`, nên lab và pipeline không lệch logic.
- **Ghép cũng dùng chủ gần nhất (Kiệt chốt 26/11, [lab owner](../../experiments/trend-detection/reports/match-v07-owner/REPORT.md), [lab owner + join](../../experiments/trend-detection/reports/match-v07-owner-join/REPORT.md)):** `match_run` truyền cùng `recency` cho `match_by_shared_items`.
  - Trước đó, bài nằm trong thành viên lần cuối của nhiều topic được tính cho topic có ID nhỏ nhất. ID sinh từ run ID, nên cùng bộ cụm cho 70, 76 hoặc 80 topic tuỳ series.
  - Với chủ gần nhất, ba series 66k cho kết quả giống hệt nhau.
  - Kèm theo, `PROCESSING_TOPIC_JOIN_MIN_COS` hạ từ 0,5 xuống 0,4 để bù số topic tăng. Phát lại `bt-66k-v07r6` với guard 30/0,3: 80 topic (so với 74 của luật `id` + cos 0,5); topic bị nuốt 43 (52); đổi topic chính 13 (15); drift share 0,107 (0,118); phát hiện giữ nguyên.
- **Đo gộp trong lab:** `lab rematch` ghi `merges.csv` và các cột `merge_clusters`, `swallowed_topics` (topic bị mất quá nửa số bài nó mang vào cụm gộp) cho mọi cấu hình. `--stored` đo chính assignment của một series backtest, không phát lại.

## Hệ quả

Backtest `bt-66k-v07r5` và `bt-66k-v07r6` (v07r3 + guard 30 / 0,3, có LLM), chi tiết ở [report](../../experiments/trend-detection/reports/match-v07-guard/REPORT.md). Cụm của mọi series giống hệt nhau, nhưng ID topic khác làm đổi cách phá hoà khi ghép, nên mỗi series so với bản phát lại không guard dùng cùng ID của nó:

| Chỉ số | v07r5 không guard | v07r5 guard | v07r6 không guard | v07r6 guard |
| --- | --- | --- | --- | --- |
| Topic | 80 | 79 | 76 | 74 |
| Topic bị nuốt trong cụm gộp | 72 | **49** | 74 | **52** |
| Đổi topic chính của sự kiện mẫu | 15 | **10** | 17 | **15** |
| Cụm bị guard can thiệp | | 40 | | 54 |

- Độ thuần, số trend và độ trễ phát hiện của 6 sự kiện mẫu giữ nguyên khi bật guard trong cùng series.
- Ca ECCO/Lào: topic lao động còn 309 bài, không còn bài Lào; topic Lào sống với 178 bài, scope EVENT. Ở v07r5 topic lao động vẫn mang keyword "lào, quốc hội lào" vì keyword lấy từ cả cụm; v07r6 (tính lại keyword từ thành viên) cho "lao động, lương, nội vụ, người lao động, việc làm".
- Guard **không** xử lý trend sống trên topic GENERAL (trend ECCO vẫn PEAKED trên một topic quay về GENERAL, tên LLM viết lại không còn chữ ECCO). Đó là phạm vi của danh tính trend, plan v0.7 mục 3.11.
- Bản guard đầu tiên (`bt-66k-v07r4`) đếm bài theo mọi lần xuất hiện cũ của topic nên làm sống lại topic chết (94 lần can thiệp). Đã sửa thành chủ gần nhất trước khi đo v07r5.
- **Chi phí:** tính lại keyword cần text của cả run; nếu tách từ tại chỗ, MATCH_TOPICS tăng từ 0,9 lên 10,2 phút mỗi series (v07r6). Token tách sẵn ở BUILD_DOCUMENTS (plan mục 3.12) bỏ phần này.
- **Hạn chế:** bài mới trong cụm gộp vẫn đi theo topic được chọn, vì MATCH không có vector từng bài. Khi HDBSCAN gộp hai topic nhiều run liền, guard tách lại ở mỗi run, nên số cụm gộp đếm được tăng (64 → 80, 67 → 95).
- **Rủi ro:** hai topic thật sự là một câu chuyện mà HDBSCAN gộp đúng sẽ bị giữ tách. Ngưỡng 30 bài / 0,3 chỉ chặn cụm mà mỗi topic chiếm phần lớn; join của ADR-0024 không đổi. Chỉ đo trên một series 15 ngày.
- Mặc định trong code là tắt, nên snapshot run cũ chạy lại cho kết quả cũ. `deploy/compose.yaml` bật 30 / 0,3. Env chỉ seed config store lần đầu: server đã có config (homeserver) phải đổi `topic_guard_min_items` thành 30 trên dashboard, áp dụng từ run kế tiếp.
