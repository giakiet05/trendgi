# ADR-0019: Vòng đời trend theo tỷ lệ 24 giờ, giữ một trend qua nhiều sóng

> Status: Superseded by [ADR-0056](0056-topic-centred-pipeline.md)<br>
> Date: 2026-11-23<br>
> Sửa đổi: phần chuyển trạng thái của trend đã mở (`next_trend_status`, v0.2). Phần mở trend của ADR-0016 giữ nguyên.<br>
> Liên quan: v0.4.0-plan.md (local reference: `docs/plans/v0.4.0-plan.md`) đợt 1–2 và mục 3.5, [ADR-0016](0016-seasonal-z-score-trend-detection.md), [ADR-0018](0018-topic-matching-by-shared-items.md), [report đợt 1](../../experiments/trend-detection/reports/lifecycle-v4-baseline/REPORT.md), [report đợt 2](../../experiments/trend-detection/reports/lifecycle-v4-v2/REPORT.md)

## Bối cảnh

Từ v0.3, trend được mở khi bước tìm trend báo `decision = TRUE` (ADR-0016). Sau khi mở, trend vẫn chuyển trạng thái theo luật của v0.2:

- So số bài của 6 giờ hiện tại với 6 giờ trước.
- Đủ 2 cửa sổ giảm liên tiếp thì `ENDED`.

Đợt 1 đánh mốc sóng cho 6 sự kiện chuẩn rồi đo trên series 57 run. Kết quả:

- **Trạng thái chạy theo nhịp ngày đêm.** Cửa sổ 06h ban đêm luôn thấp, nên gần như ngày nào trend cũng đi `RISING → PEAKED → FALLING → RISING`. Trung bình 3,1 lần đổi trạng thái mỗi ngày, 27 lần "lên" cho 8 sóng thật.
- **Một đêm vắng là kết thúc.** Có 2 lần `ENDED` sai: hiến tạng ngày 29/10, và Olympia ngay đêm sau chung kết.
- **Sóng sau thành trend mới.** Sự kiện nóng lại thì sinh trend mới, nên 3 sự kiện bị tách. Hiến tạng có 3 sóng nhưng hiện thành 2 trend rời.
- **Trend có thể kẹt `CANDIDATE` mãi.** Một trend BIGBANG kẹt 40 run.

## Các phương án

- **A. Số bài 6 giờ so với mức nền đóng băng theo khung giờ** (phương án plan chọn ban đầu, Q5):
  - Mức nền theo khung giờ triệt tiêu nhịp ngày đêm.
  - Nhưng topic mới thường có mức nền gần 0, nên tỷ số với cửa sổ ít bài nhảy loạn. Phải thêm sàn tối thiểu.
- **A'. Tỷ lệ 24 giờ trượt so với tỷ lệ trước khi mở trend (chọn):**
  - Cửa sổ 24 giờ không chịu nhịp ngày đêm.
  - Dùng tỷ lệ trên tổng bài thu được thì triệt tiêu được việc lượng crawl tăng dần.
  - Cùng hệ quy chiếu với mốc sóng đã duyệt ở đợt 1.
- **B. Làm mượt EWMA rồi tìm đỉnh:** thêm tham số làm mượt, khó giải thích vì sao đổi trạng thái.
- **C. Changepoint hoặc HMM:** bộ 66k quá ít để fit, khó debug.

## Quyết định

Chọn **A'**, chạy theo `lifecycle.mode = "v2"`:

- **Tín hiệu:** `share_24h` = số bài của topic / tổng bài thu được, cả hai tính trong `(T−24h, T]`.
- **Mức trước trend:** lúc mở trend, lưu `pre_trend_share` (tỷ lệ của 3 ngày trước 24 giờ đó) rồi giữ cố định.
- **Chuyển trạng thái:**
  - `CANDIDATE → RISING` khi tỷ lệ tăng. Nếu sau `candidate_max_hours` (24) vẫn chưa tăng thì `DISMISSED`.
  - `RISING → PEAKED` khi tỷ lệ không lập đỉnh mới.
  - `→ FALLING` khi tỷ lệ ≤ `dip_ratio` (0,67) × đỉnh.
  - `FALLING → ENDED` khi tỷ lệ < max(`end_factor` (2) × `pre_trend_share`, `end_peak_fraction` (0,15) × đỉnh).
    - Vế thứ hai cần cho topic mới có `pre_trend_share ≈ 0`; thiếu nó thì trend không bao giờ kết thúc.
- **Sóng:**
  - Trend đang `FALLING`, hoặc đã `ENDED` chưa quá `revive_days` (7, Q4), được tính là nóng lại khi tỷ lệ ≥ `rise_ratio` (1,5) × mức thấp nhất kể từ đỉnh. Riêng trend đã `ENDED` cũng nóng lại khi bước tìm trend mở lại topic.
  - Khi nóng lại, trend quay về `RISING` với lý do `REVIVED` và `wave` tăng thêm 1. Lịch sử từng sóng lưu trong `waves`.
  - Bộ trạng thái giữ nguyên 7 giá trị. Không thêm trạng thái `REVIVED`.
- **Tương thích ngược:**
  - Snapshot run không có `mode` vẫn chạy v1, nên retry run cũ cho đúng kết quả cũ.
  - Trend v1 đang mở khi chuyển sang v2 được khởi tạo `pre_trend_share` tính từ `created_at` của nó. Không cần migration.
- **Retry an toàn:** trend lưu `lifecycle_before`, giống `status_before`.
- **Lab:**
  - Trend lưu `namespace`, nên series lab không đọc trend của series khác. Production dùng `None`.
  - `lab lifecycle --replay` phát lại lifecycle v2 trong bộ nhớ, khoảng 1 phút.
- **Ngưỡng:** chọn trên nửa đầu series (21–28/10), báo số trên nửa sau. Ở nửa đầu, các ngưỡng mặc định thuộc nhóm tốt nhất, nên giữ nguyên.
- **Server:** cấu hình qua `PROCESSING_LIFECYCLE_MODE` và các biến ngưỡng. Deploy dùng `v2`.

## Hệ quả

- Kết quả trên nửa sau series (phần không dùng để chọn ngưỡng):

  | Chỉ số | v1 | v2 |
  | --- | ---: | ---: |
  | Đổi trạng thái mỗi ngày | 3,2 | 1,2 |
  | Lên thừa so với số sóng | 7 | 2 |
  | `ENDED` sai | 2 | 0 |
  | Sự kiện bị tách | 2 | 0 |

- Trên cả series: hiến tạng là 1 trend có 3 sóng, Olympia hết `ENDED` giả, báo kết thúc trễ (trung vị) giảm từ 30h xuống 12h.
- **Báo đỉnh trễ hơn, khoảng 15–18h,** vì tỷ lệ 24 giờ là tín hiệu trễ pha. Đây là cái giá của một trạng thái không đổi theo giờ trong ngày.
- **Lỗi còn lại:** iPhone kết thúc sớm vào 25/10. Lý do là topic chỉ giữ một phần bài về iPhone, nên tỷ lệ của topic tụt nhanh hơn tỷ lệ bài khớp sự kiện.
- **Đánh giá có phần tự tin quá mức:** luật trạng thái và luật đánh mốc dùng chung ý tưởng. Đã giảm bớt bằng cách chỉ chọn ngưỡng trên nửa đầu, nhưng sự trùng khớp vẫn có một phần do thiết kế. Report ghi rõ điều này.
- **`z` bị chính trend kéo lên (B2):** không còn ảnh hưởng tới trạng thái của trend đang mở, vì v2 không dùng `z` sau khi mở. `z` chỉ còn ảnh hưởng việc mở trend mới sau 7 ngày.
- **Dashboard:** hiện số sóng ("Sóng N") và danh sách sóng. Bộ trạng thái và bộ lọc không đổi.
