# ADR-0037: Topic là đối tượng trung tâm, vòng đời lan từ topic

> Status: Accepted, sửa bởi [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-12-01<br>
> Liên quan: [ADR-0024](0024-topic-split-join-lifecycle-general-hysteresis.md) (vòng đời topic ACTIVE/DORMANT/ARCHIVED), [ADR-0027](0027-trend-identity.md) (danh tính trend, `TOPIC_DRIFTED`), [ADR-0033](0033-keyword-and-proposal-expiry.md) (hạn dùng keyword và proposal), v0.8.0-plan.md (local reference: `docs/plans/v0.8.0-plan.md`) mục 3.9, Q1, Q13

## Bối cảnh

- Hệ thống có bốn loại đối tượng có vòng đời: item (bài), topic (cụm qua nhiều run), trend (giai đoạn bùng nổ), keyword/proposal (từ khoá cào). Trước v0.8 mỗi loại sống riêng:
  - trend kết thúc theo tín hiệu hoạt động hoặc scope;
  - trạng thái topic chỉ để hiển thị;
  - keyword không bao giờ hết hạn.
- Kiệt (27/11) hỏi đâu là đối tượng trung tâm, và vòng đời các loại nối với nhau thế nào. Q13 chốt topic là trung tâm.

## Quyết định

1. **Topic là đối tượng trung tâm.**
   - **Item** là bằng chứng thô. Vòng đời của nó là vòng đời lưu trữ (backup, ADR-0031), không phải vòng đời ngữ nghĩa.
   - **Topic** giữ danh tính chủ đề qua các run: item gắn vào topic (`topic_assignments`, `content_items.topic_membership`), keyword sinh từ topic (`origin.topic_id`), trend là một giai đoạn của topic (`trends.topic_id`).
   - **Trend** là giai đoạn topic đang nổi. Người dùng nhìn nó nhiều nhất, nhưng nó không phải thực thể gốc. Trend đã kết thúc không mở lại; topic nổi lên lần nữa thì mở trend mới trên cùng topic.
2. **Vòng đời lan từ topic** (cài ở ADR-0033 và EVALUATE_TRENDS):

   | Topic chuyển sang | Hệ quả |
   | --- | --- |
   | DORMANT (không được nối 24 giờ) | Proposal `PENDING` của topic hết hạn (`TOPIC_INACTIVE`) |
   | Rời ACTIVE thêm `keyword_after_topic_inactive_hours` | Keyword của topic dừng (`TOPIC_INACTIVE`) theo hành động của chính sách |
   | ARCHIVED (thêm 7 ngày) | Trend còn mở đóng với `TOPIC_ARCHIVED` (lưới an toàn; tín hiệu hoạt động thường đã đóng trước) |
   | Topic phân tích lại (members đổi) | Proposal cũ của topic hết hạn `SUPERSEDED`; duyệt keyword mới quá trần thì keyword cũ nhất `REPLACED` (ADR-0034) |

   Trạng thái được tính từ `topics.last_seen_at` với cùng ngưỡng `processing/topic_status.py`, nên server (vòng quét keyword) và processor (EVALUATE_TRENDS) đánh giá giống nhau mà không cần lưu thời điểm chuyển trạng thái.
3. **Không chặn hồi sinh topic DORMANT** (Q1):
   - MATCH chỉ nối cụm có ít nhất 20% bài trùng với thành viên lần cuối của topic, và mỗi run chỉ gom bài trong cửa sổ 7 ngày. Topic ARCHIVED (hơn 8 ngày không được nối) có mọi thành viên lần cuối đã ra khỏi cửa sổ, nên không thể hồi sinh.
   - Topic DORMANT hồi sinh được, và đó là có chủ ý: sự kiện nhiều sóng giữ một danh tính (hiến mô tạng có các sóng 21/10, 28/10, 02/11). Chặn thì sự kiện bị xé thành nhiều topic.
   - Trôi nghĩa sau khoảng nghỉ đã có `TOPIC_DRIFTED` (trend) và merge guard (topic) xử lý.
   - Phải xem lại nếu cửa sổ gom cụm kéo dài quá 8 ngày.

## Hệ quả

- Mọi việc dọn dẹp (proposal, keyword, trend mở) đều suy ra từ một tín hiệu, là lần cuối topic được nối. Không cần job riêng cho từng loại.
- Dashboard đếm và lọc theo trạng thái topic (Overview, Insights, Topics). Keyword hiện lý do dừng, proposal hiện lý do hết hạn.
- Item không bị xoá theo vòng đời topic. Dữ liệu lịch sử giữ nguyên cho backtest và chấm điểm (v0.9 mục 3.1).
