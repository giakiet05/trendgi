# Thử xếp hạng trend có tính tương tác

> Cách đo dưới đây viết và commit **trước** khi tính ra bảng xếp hạng nào. Công thức và bốn tiêu chí lấy nguyên từ [plan](../../docs/pipeline-overhaul-1/trend-ranking.md), mục 4 và 6. Kết quả ở `REPORT.md`.

## Dữ liệu

Hai chuỗi trong Mongo lab `trend_overhaul`, lọc theo `run_ids` của `backtest_series`, **chỉ đọc**:

| Chuỗi | Run | Vì sao |
|---|---:|---|
| `v0924-prod` | 28 | Pipeline hiện tại |
| `overhaul3-prod` | 28 | Chuỗi plan ghi |

Cả hai đánh giá mỗi 6 giờ từ 08/12/2026 05:00 tới 14/12/2026 23:00 UTC, cùng một bộ bài.

- **Topic được xếp hạng ở một run:** topic có trend còn mở sau run đó. Không lọc Drama hay rủi ro cao như trang public, vì đó là việc duyệt tay.
- **Bảng cũ:** số bài 24 giờ, rồi tổng tương tác, rồi ID topic. Bảng cũ thật còn xét lần cuối có bài trước ID; ở đây bỏ vì số đó không lưu theo run.
- **Tương tác:** chỉ số đọc trước hoặc đúng mốc của run.

## Bốn tiêu chí, viết thành phép đếm

1. **Danh sách trend mở và đóng giống hệt.** Đạt khi cả ba đúng:
   - `trend_rules.py` và `update_trends.py` không đổi dòng nào;
   - chạy lại phần đếm của nhánh này trên bài đã lưu, số bài, số kênh và số bài theo nguồn trong 24 giờ khớp từng dòng `topic_observations` của cả 56 run;
   - integration test: cùng một bộ bài, có và không có số tương tác, ra cùng danh sách trend.
2. **Bỏ bài nhiều tương tác nhất của một topic thì topic đó không đổi quá 2 hạng.** Xét mọi topic được xếp hạng có ít nhất một bài 24 giờ đọc được tương tác, ở mọi run. Bỏ hẳn bài đó khỏi topic (số bài, kênh, nguồn, tương tác đều tính lại), giữ nguyên các topic khác, rồi xếp lại. Đạt khi **không trường hợp nào** đổi quá 2 hạng. Báo kèm số của bảng cũ dưới cùng phép thử.
3. **Trend chủ yếu trên báo không bị dồn xuống cuối chỉ vì thiếu tương tác.** Trend chủ yếu trên báo là trend có trên nửa số bài 24 giờ từ báo. Mốc so là bảng xếp bằng độ mới 2/3 và độ phủ 1/3 cho **mọi** topic, tức không ai có tương tác. Đạt khi cả hai đúng:
   - trung bình trên mọi lượt (topic, run), hạng mới không tụt quá 1 hạng so với mốc;
   - không lượt nào đang ở nửa trên của mốc mà rơi xuống một phần tư cuối của bảng mới.
4. **Đọc 10 hạng đầu thấy hợp lý hơn hoặc ngang bảng cũ.** Kiệt đọc. Run đưa ra đọc chọn sẵn: run **7, 14, 21, 28** của mỗi chuỗi.

Không đạt thì giữ cách xếp cũ và ghi lại kết quả. **Không chỉnh trọng số.**
