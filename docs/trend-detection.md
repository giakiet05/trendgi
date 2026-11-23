# Tìm trend (v0.3)

> Viết ngày 19/11/2026, cập nhật 21/11/2026 theo backtest bản code cuối. Quyết định: [ADR-0016](adr/0016-seasonal-z-score-trend-detection.md). Kế hoạch: [v0.3.0-plan.md](v0.3.0-plan.md) mục 3.0 và 3.5.
> Code: [`processing/detection.py`](../apps/processor/src/trend_processor/processing/detection.py), gọi từ step `EVALUATE_TRENDS`. Backtest: [`detection_backtest.py`](../apps/processor/src/trend_processor/detection_backtest.py), số liệu ở [experiments/trend-detection](../experiments/trend-detection/README.md).

Tài liệu này chỉ nói về **tìm trend**: tại thời điểm T, một topic có đang được chú ý bất thường không. Việc theo dõi một trend qua các giai đoạn (`RISING`, `PEAKED`, `FALLING`, `ENDED`) là **quản lý trend**, để bản sau.

## 1. Ý tưởng bằng lời

Câu hỏi không phải "topic này có nhiều bài không" mà là **"giờ này mọi hôm topic này có bao nhiêu bài, và hôm nay có vượt xa mức đó không?"**

- So với **cùng khung giờ của các ngày trước**, không so với vài giờ trước: buổi sáng lúc nào cũng nhiều bài hơn ban đêm, so với ban đêm thì topic nào cũng "tăng".
- Mức "vượt xa" tự cân theo kích cỡ topic: topic lớn vốn dao động nhiều nên phải tăng nhiều mới tính là bất thường; topic nhỏ tăng ít đã đáng chú ý.

## 2. Các bước

Pipeline chạy mỗi 6 giờ (00h, 06h, 12h, 18h giờ VN). Mỗi lần, với mỗi topic:

1. **Đếm:** `n` = số bài của topic trong 6 giờ vừa qua; `n₁, n₂, n₃` = số bài trong cùng khung 6 giờ đó của 1, 2, 3 ngày trước.
2. **Mức thường (`E`):** trung vị của ba con số trên. Trung vị để một ngày nổi bất thường (ví dụ hôm qua topic đã nóng) không kéo mức thường lên.
   - Chế độ `share` (đang dùng): lấy **tỉ lệ** topic trên tổng bài cào được ở mỗi khung, lấy trung vị tỉ lệ, rồi nhân với tổng bài cào được hiện tại. Khi lượng cào tăng hoặc giảm chung (cào bù, scraper ngừng), mức thường đổi theo, không bị hiểu nhầm là trend.
3. **Độ bất ngờ (`z`):** `z = (n − E) / √(E + 1)`.
   - Số bài đăng độc lập dao động tự nhiên cỡ căn bậc hai của trung bình (phân phối Poisson), nên chia cho `√E` cho biết `n` lệch khỏi mức thường bao nhiêu lần "dao động bình thường".
   - `+1` để không chia cho 0 khi topic mới có `E = 0`.
4. **Các cổng:** phải qua hết mới xét `z`.

   | Cổng | Điều kiện | Không qua |
   |---|---|---|
   | Lịch sử | Cả 3 khung ngày trước đều có ít nhất `50` bài đăng toàn hệ thống theo `published_at` (`min_baseline_total`) | `UNKNOWN` (`BASELINE_UNOBSERVED` nếu 0 bài, `BASELINE_THIN` nếu `< 50`) |
   | Số bài | `n ≥ 10` | `FALSE` |
   | Số kênh | ≥ 3 kênh khác nhau trong khung hiện tại | `FALSE` (hoặc `UNKNOWN` nếu thiếu tác giả) |
   | Không bị gắn cờ | LLM không gắn cờ topic (`analysis.flagged`): chấm lẫn lộn (incoherent), hoặc scope là rác `NOISE` (thêm 21/11 với tên `COMMERCIAL`/`CHITCHAT`, gộp thành `NOISE` ở prompt v5) | `FALSE` (`FLAGGED_INCOHERENT`) |
   | Scope (v0.4) | Topic LLM gắn `GENERAL` (chủ đề lúc nào cũng có) chỉ bị chặn khi `general_scope = block`. Topic chưa được phân tích (scope `null`) luôn qua | `FALSE` (`GENERAL_SCOPE`) |

5. **Quyết định:** `TRUE` khi qua hết cổng và `z ≥ 6`. Chỉ `TRUE` mới mở một trend mới.
   - Topic `GENERAL` với `general_scope = raise` phải vượt `max(z_threshold, general_z_threshold)`. Vượt ngưỡng thường mà chưa vượt ngưỡng `GENERAL` thì `FALSE` (`BELOW_GENERAL_THRESHOLD`). Với `allow`, topic `GENERAL` được xét như mọi topic khác (hành vi v0.3).
   - Với topic mới (`E ≈ 0`) thì `z ≈ n`, nên cổng `n ≥ 10` đã đủ vượt `z ≥ 6`: cụm mới nào có từ 10 bài và 3 kênh trong 6 giờ là mở trend. Ngưỡng `z` chủ yếu lọc các topic đã có mức thường.
6. **Xếp hạng & hiển thị (không dùng `TrendScore`):** Bỏ hẳn thang điểm nhân tạo `0–100` ở v0.3; danh sách và trang chi tiết dùng trực tiếp 3 chỉ số thật: **độ bất ngờ (`z`)** (cũng là khóa xếp hạng), **số bài so với mức thường (`n` vs `E`)**, và **độ lan tỏa (`channels`, số nền tảng)**.

## 3. Ví dụ

| Topic, khung 06h–12h | Đêm trước | Hôm nay `n` | Cùng khung 3 ngày trước | `E` | `z` | Kết quả |
|---|---|---|---|---|---|---|
| Giá vàng hôm nay | 10 | 40 | 38, 42, 41 | 41 | −0,2 | Không trend (cách cũ thì sáng nào cũng mở trend) |
| Chung kết Olympia | 15 | 120 | 8, 10, 12 | 10 | 33 | Trend |
| Topic mới toanh | 0 | 12 | 0, 0, 0 | 0 | 12 | Trend |

(Ví dụ dùng chế độ `count` cho dễ đọc.)

## 4. Kết quả backtest

**Dữ liệu:** bộ 66k cào ngày 03–04/11. Chạy lại pipeline (gom cụm, khớp topic) tại 57 thời điểm cách nhau 6 giờ, 21/10 → 04/11, mỗi lần chỉ thấy bài đăng trước thời điểm đó.

**Thước đo:** 6 sự kiện có thật với thời điểm bắt đầu, và 4 chủ đề đối chứng không được báo trend (biểu tình Pháp, vàng, chứng khoán, crypto); xem [events.json](../experiments/trend-detection/events.json).

- **Recall:** sự kiện được phát hiện trong khoảng 24 giờ trước tới 48 giờ sau lúc bắt đầu.
- **Độ trễ:** từ lúc bắt đầu tới lần phát hiện đầu tiên (âm là phát hiện sớm).
- **Báo nhầm:** số lần mở trend cho topic không khớp sự kiện nào, cộng số lần mở trend cho chủ đề đối chứng, chia cho số ngày. Topic không khớp sự kiện nào có thể là tin thật nhưng không có trong danh sách (bóng đá, ngoại giao, chiến sự), nên con số này là **cận trên**.

Số liệu lấy từ lần chạy lại ngày 21/11 trên bản code cuối (cổng lịch sử theo `published_at`, đã bỏ `TrendScore`), xem [REPORT.md](../experiments/trend-detection/reports/detect-series-v3-final/REPORT.md). Kết quả trùng với lần chạy 19/11.

**Kiểm chứng:** chọn tham số trên nửa đầu (21–28/10, 4 sự kiện), áp nguyên lên nửa sau (28/10–04/11, Halloween và Olympia):

| Nửa sau | Recall | Độ trễ trung vị | Báo nhầm/ngày |
|---|---|---|---|
| v0.2 | 1,0 | −21 giờ | 10,9 |
| BERTrend | 1,0 | −3 giờ | 10,9 |
| **Mới** | **1,0** | **3 giờ** | **1,3** |

(Bản 19/11 của tài liệu này ghi nhầm nửa sau là 6 giờ / 1,1; đó là số của `min_items = 20`.)

**Cả chuỗi, từng sự kiện** (giờ so với lúc bắt đầu):

| Sự kiện | v0.2 | BERTrend | Mới |
|---|---|---|---|
| Luật hiến mô, tạng | +18 | +30 | +18 |
| iPhone Duo | +24 | +24 | +42 |
| BIGBANG | −24 | −24 | −12 |
| California Fitness | trượt | trượt | trượt |
| Halloween | −24 | 0 | +6 |
| Olympia | −18 | −6 | 0 |
| **Báo nhầm/ngày** | **8,0** | **7,9** | **0,86** |

Cách cũ và BERTrend "phát hiện sớm" phần lớn vì chúng báo trend liên tục: với khoảng 8 lần báo mỗi ngày, gần như topic nào cũng sớm muộn được báo. Cách mới chậm hơn vài giờ ở vài sự kiện nhưng mỗi lần báo đáng tin hơn khoảng 10 lần.

**Các so sánh khác:**

- **`share` tốt hơn `count`** ở mọi ngưỡng: báo nhầm giảm khoảng một nửa đến hai phần ba. Điều này xác nhận lệch do cào một lần là có thật.
- **Cửa sổ 24 giờ hoặc kết hợp 6 + 24 giờ** không bắt thêm sự kiện nào mà báo nhầm nhiều hơn (z = 6: 1,9 và 2,1/ngày so với 0,86). Giữ cửa sổ 6 giờ; tham số `windows_hours` để sẵn nếu sau này có trend "nóng dần" mà 6 giờ bỏ lọt.
- **Ngưỡng z:** với chế độ `share`, cửa sổ 6 giờ, z = 3 / 4 / 5 / 6 / 8 cho báo nhầm 4,2 / 2,6 / 1,5 / 0,86 / 0,43 mỗi ngày, recall giữ 0,83. Chọn 6 thay vì 8 để không khớp quá sát bộ dữ liệu có toàn sự kiện bùng mạnh.
- **Số kênh** (2 hay 3) không đổi kết quả.
- **Số bài tối thiểu:** `min_items = 20` giảm báo nhầm (nửa đầu 0,43 → 0,14; cả chuỗi 0,86 → 0,64; z = 8 thêm vào thì 0,36), recall giữ nguyên, nhưng nửa sau trễ hơn 3 giờ. Giữ `10` cho tới khi đo lại trên dữ liệu cào liên tục, vì một bộ dữ liệu toàn sự kiện bùng mạnh dễ làm ngưỡng cao trông tốt hơn thật.
- **Cổng scope rác** (`COMMERCIAL`/`CHITCHAT`, thêm 21/11) chưa được đo riêng trong backtest này.

## 5. Giới hạn

- **California Fitness bị trượt ở mọi bộ phát hiện** vì sự kiện quá nhỏ (8–17 bài mỗi 6 giờ): chỉ thành cụm riêng từ 27/10, ngoài khoảng 48 giờ. Đây là giới hạn của gom cụm (`min_cluster_size=150`), không phải của phần tìm trend.
- **Khởi động lạnh theo độ đầy `published_at`:** cần tối thiểu `min_baseline_total = 50` bài đăng toàn hệ thống trong mỗi khung cùng giờ của 3 ngày trước; nếu cào lùi lần đầu kéo đủ bài của 3 ngày trước thì có thể phát hiện ngay ở Ngày 1, còn nếu thật sự chưa có đủ dữ liệu bài đăng thì trả về `UNKNOWN`.
- **Không có nhịp tuần:** cuối tuần khác ngày thường; cần vài tuần dữ liệu mới làm được.
- **Một lần cào:** tham số mới chỉ hiệu chỉnh trên bộ 66k. Phải đo lại khi có dữ liệu cào liên tục (đợt 0 trong plan).
- **Chưa có tín hiệu tương tác** (view, like tăng nhanh): cần cào lại cùng một bài nhiều lần.
- **Sau khi mở trend, lifecycle v0.2 giữ nguyên**, kể cả lỗi trend bị `ENDED` ban đêm (phía vòng đời của A1).
