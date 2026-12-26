# ADR-0018: Khớp topic qua các run bằng bài chung

> Status: Superseded by [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-11-23<br>
> Sửa đổi: cách khớp của step `MATCH_TOPICS` (trước đây là cosine tâm cụm, chuyển thể từ BERTrend)<br>
> Liên quan: v0.4.0-plan.md (local reference: `docs/plans/v0.4.0-plan.md`) đợt 0b và mục 3.10, [ADR-0016](0016-seasonal-z-score-trend-detection.md), [report](../../experiments/trend-detection/reports/detect-series-v4-matching/REPORT.md)

## Bối cảnh

Mỗi run gom cụm lại từ đầu bài trong cửa sổ 7 ngày. `MATCH_TOPICS` nối cụm mới vào topic cũ để topic có ID lâu dài: phát hiện trend (ADR-0016) và vòng đời trend đều dựa trên topic ID.

Cách cũ ghép tham lam một-một theo cosine giữa tâm cụm mới và tâm topic cũ, ngưỡng 0,75. Đo ở đợt 0 cho thấy tâm cụm của mọi topic chụm về một hướng: topic không liên quan nào cũng giống nhau 0,91–0,96. Ngưỡng vì vậy không lọc được gì:

- Topic mới chỉ được tạo khi một run có nhiều cụm hơn số topic ứng viên.
- Cụm nhận ID nào phụ thuộc vào chênh lệch rất nhỏ giữa các topic na ná nhau.
- Một cụm có nội dung khác hẳn vẫn lấy được ID của topic cũ. Trên backtest, việc này xảy ra 57 lần.

Hai run liền nhau dùng chung phần lớn bài: 83–98% số bài đã xếp vào topic ở run sau cũng đã xếp vào topic ở run trước.

## Các phương án

- **A. Khớp theo bài chung (chọn):**
  - Một cụm tiếp nối topic có nhiều bài của nó nhất, xét ở lần xuất hiện gần nhất của topic.
  - So ID bài (`content_item_id`) chính xác, không dùng vector.
- **B. Cosine sau khi trừ vector trung bình:** khử độ chụm của không gian embedding, nhưng vẫn phải chọn ngưỡng trên một không gian khó giải thích. Chỉ làm nếu A không đạt; A đã đạt nên không làm.
- **C. Giữ cosine, tăng ngưỡng:** không có ngưỡng nào tách được, vì topic liên quan và topic không liên quan nằm chung một dải 0,9–1,0.
- **D. Gộp topic sau khi khớp:** chữa hậu quả chứ không chữa nguyên nhân. Để ở v0.5 (Q15).

## Quyết định

Chọn **A**:

- **Cách tính:** `shared(C, T)` = số bài của cụm C từng là thành viên của topic T ở lần xuất hiện gần nhất của T. `overlap = shared / |C|`.
- **Cách ghép:**
  - Bỏ cặp nào có `overlap < topic_match_min_overlap`. Giá trị chọn là **0,2**.
  - Ghép tham lam một-một theo `shared` giảm dần. Khi một topic tách đôi, phần giữ nhiều bài cũ nhất giữ ID.
  - Cụm không ghép được thành topic mới.
- **Lấy bài của topic cũ:** đọc từ `topic_assignments` của run gần nhất mà topic xuất hiện.
  - Topic lưu thêm `previous_run_id` (giống `centroid_before`), để retry một run thấy topic đúng như trước run đó.
- **Tham số snapshot theo run:**
  - `topic_match_mode` (`centroid` | `shared_items`) và `topic_match_min_overlap`. Server cấu hình qua `PROCESSING_TOPIC_MATCH_MODE` và `PROCESSING_TOPIC_MATCH_MIN_OVERLAP`. Deploy dùng `shared_items` và 0,2.
  - Snapshot không có các field này vẫn khớp bằng centroid, nên retry run cũ cho đúng kết quả cũ.
- **Ứng viên:** chỉ lấy topic tạo không muộn hơn T. Topic còn có `namespace`: series lab chỉ khớp với topic của chính nó, production dùng `namespace = None`.

## Hệ quả

- Backtest 57 run:
  - Detection không đổi: recall 0,833, 0,21 báo nhầm/ngày với cổng `block`.
  - Cặp nối sai giảm từ 57 xuống 0.
  - Số lần topic chính của sự kiện đổi ID giảm từ 26 xuống 18.
- Sinh nhiều topic hơn (69 so với 26 trên backtest), vì nội dung mới không còn bị ép vào ID cũ. `ANALYZE_TOPICS` phải phân tích nhiều topic hơn, khoảng 2,3 lần số token. Cần theo dõi trên dữ liệu live.
- Topic vắng lâu hơn cửa sổ gom cụm 7 ngày thì không còn bài chung, quay lại sẽ là topic mới. Điều này khớp với quy tắc sóng 7 ngày của lifecycle (Q4).
- Một sự kiện có hai câu chuyện con (BIGBANG: concert và vé) vẫn có thể nằm ở hai topic. Gộp topic (v0.5) hoặc lifecycle phải xử lý.
- Phát hiện kèm theo: các series lab trước đây khớp với topic do thí nghiệm khác tạo ở thời điểm sau (rò tương lai). Sau khi chặn, số detection của v0.3 và đợt 0 vẫn giữ nguyên, chỉ số liền mạch của đợt 0 phải đo lại.
- Thử cách khớp mới không cần chạy lại pipeline: `lab rematch` phát lại riêng `MATCH_TOPICS` trên các cụm đã lưu, khoảng 1 phút cho 57 run.
