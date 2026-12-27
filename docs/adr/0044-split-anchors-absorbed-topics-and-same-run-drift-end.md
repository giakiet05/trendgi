# ADR-0044: Anchor khi tách cụm, topic bị hấp thụ và kết thúc trend drift trong cùng run

> Status: Superseded by [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-12-05<br>
> Sửa: [ADR-0042](0042-two-scale-density-valley-graph-clustering.md) (thứ tự ghép của SmartMatch), [ADR-0043](0043-tiered-topic-trend-naming-and-on-story-lifecycle.md) (thời điểm kết thúc `STORY_DRIFTED`)<br>
> Liên quan: plan v0.9.1 mục 2.1, 3.7, 3.9; [báo cáo replay](../../experiments/topic-identity-anchors/REPORT.md)

## Bối cảnh

Production ngày 04/12/2026 (run `01a23fda`) có ba lỗi nối tiếp nhau:

1. **Topic bị cướp danh tính.** Topic `c0f6ee9f` (101 bài) được đặt tên theo câu chuyện Thân Nhơn nhưng chứa lẫn bài Sơn La. Khi tách, cụm Sơn La giữ 45 bài cũ, cụm Thân Nhơn giữ 40. `match_by_shared_items` xếp theo số bài chung nên Sơn La nhận ID cũ. Cả 3 representative của topic cũ đều nằm ở cụm Thân Nhơn.
2. **Trend hiển thị nội dung của sự kiện khác.** Trend `697ccf96` giữ tiêu đề Thân Nhơn (ADR-0043 đóng băng tiêu đề khi drift), nhưng `trends.analysis` bị ghi đè bằng summary, entities và guidance của Sơn La. `EVALUATE_TRENDS` chạy trước `ANALYZE_TRENDS`, nên kết quả `DRIFTED` (P = 1,0) phải chờ run sau mới đóng trend. Trong lúc đó câu chuyện Thân Nhơn mở trend thứ hai trên topic mới.
3. **Topic trùng đang hiển thị.** Topic cũ không được nối tiếp nhưng bài đã dồn sang một topic giống nó vẫn hiện ACTIVE thêm 24 giờ: Shark Thủy 167 → 467, Quán Nhà Haha 26 → 103.

## Quyết định

1. **Anchor khi tách mơ hồ (MATCH_TOPICS).** Anchor của một topic là representative + sample của các cụm nó nhận ở lần xuất hiện gần nhất, đọc từ `run_clusters` của run đó để retry cho cùng kết quả. Xét các cụm đủ điều kiện ghép một-một với topic, kể cả `min_topic_share`. Một cụm có số bài chung ≥ 50% cụm dẫn đầu và giữ số anchor ≥ 2 lần cụm dẫn đầu, đồng thời hơn ít nhất 3 anchor, được xếp lên trước cụm dẫn đầu. Các trường hợp khác giữ thứ tự theo số bài chung.
2. **Topic bị hấp thụ (chỉ đổi trạng thái hiển thị).** Sau khi ghi assignment, một candidate không được run viết lại sẽ bị đánh dấu khi thoả cả hai điều kiện: ≥ 50% bài cuối của nó nằm trong một topic của run, và cosine giữa hai centroid (đã trừ mean của run) ≥ 0,93. Topic bị đánh dấu nhận `lifecycle_status = DORMANT` và `absorbed_into = {topic_id, run_id, share, evaluated_at}`. Topic vẫn là candidate của matching. Phương án SUPERSEDED (loại khỏi matching) đã bị bỏ ở v0.7 vòng 2 vì làm phân mảnh các run sau. Khi một cụm nối tiếp lại topic, `absorbed_into` bị xoá và topic về ACTIVE.
3. **Nội dung trend khi drift (ANALYZE_TRENDS).** Khi `on_story` là `DRIFTED` hoặc `ABSORBED`, `trends.analysis` lấy verdict, xác suất và `analyzed_run_id` mới, nhưng giữ nội dung hiển thị gần nhất còn đúng câu chuyện: title, summary, sự kiện, entities, khuyến nghị, guidance, sentiment, risk. `content_run_id` ghi run tạo ra nội dung đó. Output lệch của model nằm ở `off_story_content`, bản đầy đủ vẫn lưu trong `trend_analyses`.
4. **Kết thúc drift trong cùng run.** Cuối `ANALYZE_TRENDS`, trend đang mở có phân tích của run này bị off-story sẽ chuyển sang `ENDED` theo đúng luật của ADR-0043: P(off-story) ≥ 0,85, hoặc 2 lần off-story liên tiếp tính cả lần này. Trend nhận `ended_by.reason = STORY_DRIFTED`, observation của run đổi sang `ENDED` kèm reason. Bước này đọc trạng thái đã lưu nên retry an toàn, và không đụng trend người dùng đã dismiss. Luật cũ ở `EVALUATE_TRENDS` của run sau vẫn giữ để làm lưới an toàn.

## Hệ quả

- Replay trên 13 run prod: chỉ đổi đúng ca Thân Nhơn/Sơn La. Trên hai series 66k: mỗi series đổi 2 quyết định match, không chạm sự kiện có nhãn. Luật hấp thụ đánh dấu 9 topic prod (có Shark Thủy, Quán Nhà Haha) và bỏ qua các sự kiện nhỏ bị cụm khác chủ đề nuốt.
- Backtest mới chạy với matcher này có thể lệch nhẹ so với các series cũ ở các topic tách mơ hồ.
- Chưa xử lý: trùng trong cùng một run giữa hai topic mới (cần join/guard và policy 3.8), và dedup bằng LLM (3.10).
