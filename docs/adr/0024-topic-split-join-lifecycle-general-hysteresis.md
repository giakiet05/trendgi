# ADR-0024: Nhập cụm tách đôi vào topic, vòng đời topic và độ trễ khi đóng trend GENERAL

> Status: Superseded by [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-11-25<br>
> Sửa đổi: [ADR-0018](0018-topic-matching-by-shared-items.md) (ghép một-một), luật đóng trend `SCOPE_GENERAL` (v0.7 đợt 0, T3)<br>
> Liên quan: v0.7.0-plan.md (local reference: `docs/plans/v0.7.0-plan.md`) đợt 2 và đợt 3, [lab đợt 2](../../experiments/trend-detection/reports/match-v07-round2-guards), [kiểm lại đợt 3](../../experiments/trend-detection/reports/match-v07-round3-check), [số backtest](../../experiments/trend-detection/reports/backtest-v07r3)

## Bối cảnh

Backtest 66k (`bt-66k-v07r0`, 59 run 6 giờ) sinh 115 topic trong 15 ngày, 41 topic chỉ sống 1 run. BIGBANG vỡ thành 20 topic. Nguyên nhân chính nằm ở cách ghép một-một của ADR-0018: khi một topic tách thành hai cụm, cụm giữ nhiều bài cũ hơn giữ ID, cụm còn lại thành topic mới dù phần lớn bài của nó từng thuộc topic cũ. Topic không bao giờ được dọn: topic không còn cụm nào nối vào vẫn hiện trong danh sách.

Đợt 1 còn cho thấy scope do LLM gán dao động qua lại (28 lần EVENT → GENERAL, 28 lần ngược lại). Luật cũ đóng trend ngay ở lần đầu thấy GENERAL, nên một lần dao động là đủ đóng một trend thật.

## Các phương án

**Nhập cụm tách đôi**, đo bằng `lab rematch` ở đợt 2:

- **A. Nhập khi overlap ≥ 0,5 và cosine (đã trừ vector trung bình) với cụm giữ ID ≥ 0,5 (chọn).** 115 → 76 topic, 41 → 16 topic sống 1 run, BIGBANG 5 topic. Độ thuần, số trend và độ trễ của mọi sự kiện mẫu không đổi.
- **B. Nhập chỉ theo overlap 0,5.** Giảm topic tương tự nhưng nhận cả nửa tách ra mang nội dung khác (test `test_join_cos_needs_a_sibling_that_looks_alike`).
- **C. Nhập nhưng không cộng bài của cụm nhập vào topic.** 62 topic nhưng không cải thiện độ liên tục (16 lần đổi topic chính).
- **D. SUPERSEDED (topic thua khi hai topic dồn vào một cụm thì nghỉ hẳn)** và **mỏ neo ý nghĩa**: đo ở đợt 2, không cải thiện gì đáng kể; dao động scope phần lớn do LLM chứ không do vector trôi. Không làm.

**Đóng trend khi topic thành GENERAL:**

- **A. Đóng khi k lần phân tích gần nhất liên tiếp đều ra GENERAL (chọn, k = 2 trên backtest).** Rẻ, đọc thẳng từ `topic_analyses`, dễ giải thích.
- **B. Đóng khi chênh xác suất GENERAL − EVENT trên ngưỡng.** Phụ thuộc xác suất LLM tự báo, kém ổn định hơn số lần lặp.

## Quyết định

- **Nhập cụm tách đôi trong `MATCH_TOPICS`** (`processing/matching.py`, `join_split_clusters`):
  - Sau khi ghép một-một, một cụm chưa ghép được nhập vào topic mà cụm khác đã giữ, nếu `overlap ≥ topic_join_min_overlap` và cosine với cụm giữ ID ≥ `topic_join_min_cos`.
  - Vector được trừ **trung bình tâm cụm của chính run đó** (pipeline không biết trước cả series như lab).
  - Topic ghi một lần từ mọi cụm nhập: cộng size và sources, nối mẫu bài, centroid là trung bình có trọng số theo size; lưu `joined_clusters`. Run sau ghép topic bằng bài của mọi cụm đã nhập.
  - Tham số snapshot: `topic_join_min_overlap` (mặc định **0 = tắt**) và `topic_join_min_cos` (mặc định 0,5). Env `PROCESSING_TOPIC_JOIN_MIN_OVERLAP`, `PROCESSING_TOPIC_JOIN_MIN_COS`. Snapshot cũ không có field thì hành vi như cũ.
  - `lab rematch` gọi chung hàm này, nên lab và pipeline không lệch logic.
- **Vòng đời topic** (`processing/topic_status.py`):
  - **ACTIVE** nếu được nối trong 24 giờ gần nhất, **DORMANT** dưới 24 giờ + 7 ngày, **ARCHIVED** lâu hơn. DORMANT tự về ACTIVE khi được nối lại.
  - MATCH ghi `lifecycle_status` mỗi run cho topic có `last_seen_at ≤ T` trong namespace của run, nên chạy lại một T cũ không ghi đè topic về sau.
  - Chỉ là trạng thái hiển thị: MATCH, detection và phân tích không đọc nó. Không xoá cứng (nguyên tắc v0.4).
  - Ngưỡng là hằng số, không phải tham số snapshot: trạng thái suy ra được từ `last_seen_at`, đổi ngưỡng không đổi kết quả detection.
  - Dashboard: trang Topics có bộ lọc Activity, mặc định chỉ hiện Active; trang chi tiết có badge Dormant/Archived và ngày thấy lần cuối.
- **Độ trễ khi đóng trend GENERAL:**
  - Tham số `detection.general_end_analyses` (mặc định **1 = hành vi cũ**, env `PROCESSING_DETECTION_GENERAL_END_ANALYSES`).
  - Trend chỉ đóng `SCOPE_GENERAL` khi `k` lần phân tích gần nhất (`evaluated_at ≤ T`) liên tiếp đều ra GENERAL. Người gán GENERAL thì đóng ngay.
  - Counter `trends_kept_scope_general` đếm số lần thấy GENERAL mà chưa đóng.

## Hệ quả

Backtest `bt-66k-v07r3` (join 0,5 / cos 0,5 / k = 2) so với `bt-66k-v07r0`, cùng 59 run:

| Chỉ số | v07r0 | v07r3 |
| --- | --- | --- |
| Topic | 115 | **70** (−39%) |
| Topic sống 1 run | 41 | **9** |
| Lần nhập cụm tách đôi | 0 | 78 |
| BIGBANG: topic / topic chính / trend | 20 / 5 / 3 | **5 / 3 / 3** |
| Trend | 12 | 12 |
| Độ trễ trend đầu của 6 sự kiện mẫu | giữ nguyên | giữ nguyên |
| Trend đóng vì `SCOPE_GENERAL` | 2 | 1 |
| Lần thấy GENERAL nhưng giữ trend | 0 | 4 |
| Lượt `ANALYZE_TOPICS` | 690 | 622 |
| Thời gian run (trung vị) | 94 s | 78 s |
| Trạng thái topic cuối series | | 46 ACTIVE, 11 DORMANT, 13 ARCHIVED |

- Số topic thấp hơn ước lượng lab (76, hoặc 79 khi trừ trung bình theo run) vì trong backtest topic nhập thật sự cộng bài của cụm nhập, nên run sau ghép tốt hơn bản phát lại. Mọi sự kiện mẫu giữ nguyên số trend và độ trễ.
- Hai trend `SCOPE_GENERAL` của v07r0:
  - "anh trai, phim, chông gai" đóng sau 2 lần GENERAL liên tiếp, muộn hơn 18 giờ so với v07r0.
  - "lao động, lào, chủ tịch" (topic trôi nghĩa ở đợt 1) vẫn RISING ở cuối series: v07r0 đóng nó ở đúng run cuối, v07r3 mới thấy GENERAL một lần. Độ trễ đổi được dao động lấy độ chậm đúng một lần phân tích.
- Ít topic hơn nên ít lượt LLM hơn và run nhanh hơn ~17%.
- **Rủi ro:** nhập sai hai câu chuyện khác nhau vào một topic. Cosine 0,5 chặn trường hợp rõ ràng; BIGBANG vẫn 3 topic chính vì concert, vé và Taeyang không đủ giống nhau. Chỉ đo trên một series 15 ngày.
- Deploy **bật** cả hai (`deploy/compose.yaml`: join 0,5, cos 0,5, k = 2; Kiệt chốt 25/11). Mặc định trong code vẫn là tắt, nên snapshot run cũ chạy lại cho kết quả cũ. Env chỉ seed config store lần đầu: server đã có config (homeserver) phải đổi ba giá trị này trên dashboard, áp dụng từ run kế tiếp.
