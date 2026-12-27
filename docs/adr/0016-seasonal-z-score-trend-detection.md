# ADR-0016: Tìm trend bằng baseline theo khung giờ và z-score Poisson

> Status: Superseded by [ADR-0056](0056-topic-centred-pipeline.md)<br>
> Date: 2026-11-19 (cập nhật 2026-11-21 theo backtest bản code cuối)<br>
> Sửa đổi: [ADR-0013](0013-processing-steps-by-checkpoint.md) (phần quyết định của `EVALUATE_TRENDS`)<br>
> Liên quan: v0.3.0-plan.md (local reference: `docs/plans/v0.3.0-plan.md`) mục 3.0 và 3.5, [trend-detection.md](../trend.md), [experiments/trend-detection](../../experiments/trend-detection/README.md)

## Bối cảnh

v0.3 chia trend làm hai phần: **tìm trend** (tại T, topic có đang được chú ý bất thường không) và **quản lý trend** (lifecycle). v0.3 chỉ làm phần tìm.

Cách tìm của v0.2 mở trend khi topic thành `POTENTIAL_TOPIC`: đủ 10 bài trong 12 giờ, ít nhất 3 kênh, có kênh ngoài seed, rồi sang `RISING` khi 6 giờ hiện tại gấp 1,5 lần 6 giờ trước. Các vấn đề (A1–A9 trong plan):

- So với 6 giờ ngay trước, nên nhịp ngày đêm tự sinh "trend" mỗi sáng.
- TrendScore và baseline 3 ngày có tính nhưng không quyết định gì.
- Điều kiện "có kênh ngoài seed" gần như luôn đúng.
- Ngưỡng tuyệt đối không theo kích cỡ topic.
- Dữ liệu cào một lần (bộ 66k) thấy ngày gần đầy đủ hơn ngày cũ: số bài theo ngày đăng tăng từ 372 (15/10) lên 5.628 (03/11) ở mọi nguồn.

## Các phương án

- **A. Giữ cách v0.2, chỉnh ngưỡng:** không sửa được gốc của nhịp ngày đêm và lệch do cào; backtest cho 8 báo nhầm mỗi ngày.
- **B. BERTrend (weak/strong signal):** đã có sẵn làm baseline so sánh. Phân loại theo phân vị độ phổ biến của mọi topic, không so topic với chính nó; backtest cũng khoảng 8 báo nhầm mỗi ngày.
- **C. Baseline theo khung giờ + z-score Poisson (chọn):** so số bài 6 giờ gần nhất với cùng khung 6 giờ của 3 ngày trước (trung vị), tính `z = (n − E) / √(E + 1)`. Chế độ `share` lấy tỉ lệ topic trên tổng bài cào được rồi nhân với tổng hiện tại, để triệt tiêu thay đổi lượng cào.
- **D. Mô hình học máy (dự báo chuỗi thời gian, phát hiện điểm thay đổi):** cần nhiều tuần dữ liệu liên tục và nhãn, khó giải thích; chưa có dữ liệu cho việc này.

## Quyết định

Chọn **C**, trong module thuần `processing/detection.py`, gọi từ `EVALUATE_TRENDS`:

- Quyết định `TRUE` khi qua đủ cổng (đủ dữ liệu bài đăng ở 3 khung lịch sử theo `published_at` `≥ min_baseline_total`, ≥ `min_items` bài, ≥ `min_channels` kênh, không bị LLM gắn cờ) và `z ≥ z_threshold`. Cờ của LLM (`topics.analysis.flagged`) bật khi topic bị chấm lẫn lộn (incoherent) hoặc có scope rác `COMMERCIAL`/`CHITCHAT` (thêm 21/11). Thiếu hoặc quá thưa dữ liệu nền (`< min_baseline_total`) là `UNKNOWN`, không phải `FALSE`.
- Chỉ `decision = TRUE` mới mở trend mới (`next_trend_status(..., opens=...)`). Lifecycle từ `CANDIDATE` trở đi giữ nguyên code v0.2.
- **Bỏ hẳn `TrendScore` 0–100** (cập nhật 20/11): không dùng thang điểm nhân tạo vì không quyết định gì, dễ tạo điểm sàn ảo từ `spread` và bão hòa sớm. Xếp hạng và hiển thị trực tiếp bằng 3 chỉ số thật: độ bất ngờ `z`, số bài so với mức thường (`n` vs `E`), và số kênh/nền tảng.
- Bỏ điều kiện "có kênh ngoài seed"; "lan ra" do cổng số kênh và độ đa dạng kênh đảm nhận.
- Tham số (backtest 19/11 + chốt 20/11): `z_threshold=6`, `min_items=10`, `min_channels=3`, `baseline_days=3`, `min_baseline_total=50`, `baseline_mode=share`, cửa sổ 6 giờ. Cấu hình qua `PROCESSING_DETECTION_*`.
- Cửa sổ 24 giờ và kết hợp 6 + 24 giờ có sẵn (`windows_hours`) nhưng không bật: trên dữ liệu hiện có chúng không bắt thêm sự kiện mà báo nhầm nhiều hơn.

## Kết quả backtest

Chuỗi 57 lần chạy lại pipeline mỗi 6 giờ, 21/10 → 04/11, trên bộ 66k; 6 sự kiện chuẩn và 4 chủ đề đối chứng. Tham số chọn trên nửa đầu (21–28/10), kiểm tra trên nửa sau (28/10–04/11) không chỉnh lại. Số dưới đây lấy từ lần chạy lại ngày 21/11 trên bản code cuối ([REPORT.md](../../experiments/trend-detection/reports/detect-series-v3-final/REPORT.md)), trùng với lần chạy 19/11:

| Nửa sau | Recall | Độ trễ trung vị | Báo nhầm/ngày |
|---|---|---|---|
| v0.2 | 1,0 | −21 giờ | 10,9 |
| BERTrend | 1,0 | −3 giờ | 10,9 |
| C | 1,0 | 3 giờ | 1,3 |

Cả chuỗi: C có recall 0,83 (5/6), độ trễ trung vị 6 giờ, 0,86 báo nhầm/ngày; v0.2 và BERTrend cùng recall, khoảng 8 báo nhầm/ngày. Chi tiết trong [trend-detection.md](../trend.md).

## Hệ quả

- **Tốt:** báo nhầm giảm khoảng 10 lần mà không mất sự kiện; mỗi quyết định giải thích được bằng ba con số (số bài, mức thường, z); không phụ thuộc topic giữ ID qua các run để có baseline.
- **Phải chấp nhận:**
  - Khởi động lạnh: cần 3 ngày bài đăng (theo `published_at`, mỗi khung cùng giờ ≥ `min_baseline_total` bài toàn hệ thống). Cào lùi đủ 3 ngày thì phát hiện được ngay; thiếu dữ liệu hoặc có lỗ hổng cào thì topic là `UNKNOWN`.
  - Không có nhịp tuần (cuối tuần khác ngày thường).
  - Sự kiện quá nhỏ để thành cụm (`min_cluster_size=150`) không thể được phát hiện; California Fitness bị trượt vì lý do này, ở mọi bộ phát hiện.
  - Tham số mới chỉ hiệu chỉnh trên một lần cào; phải đo lại trên dữ liệu cào liên tục (đợt 0).
- **Cập nhật 23/11 (v0.4 đợt 0):** thêm cổng `scope` cho topic LLM gắn `GENERAL` (chủ đề thường trực), cấu hình bằng `general_scope` (`allow`/`block`/`raise`) và `general_z_threshold`. Chọn `block` cùng prompt phân loại `topic-analysis-v5` (gộp rác thành `NOISE`, thêm số kênh và số bài theo ngày vào bằng chứng). Trên cùng chuỗi backtest: recall và độ trễ không đổi, báo nhầm mỗi ngày từ 0,86 xuống 0,21. Đổi lại, cú sốc trên chủ đề thường trực (pattern T5, ví dụ VN-Index giảm sâu) không mở trend cho tới khi làm T4/T5 (`raise`). Chi tiết: [REPORT.md](../../experiments/trend-detection/reports/detect-series-v4-scope/REPORT.md).
- **Ngoài phạm vi:** lifecycle (phía vòng đời của A1, ENDED/REVIVED) và phân tích động lực trend (B1) để bản sau. Phân tích nội dung trend bằng LLM (B2, step `ANALYZE_TRENDS`) đã làm trong v0.3 nhưng không thuộc quyết định này.
