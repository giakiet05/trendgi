# ADR-0034: LLM chấm keyword proposal, người vẫn duyệt (LLM_ASSISTED)

> Status: Accepted, sửa bởi [ADR-0038](0038-proposals-belong-to-live-data.md) (2026-12-01): proposal và review chỉ thuộc live; proposal của backtest chỉ xem, không duyệt được; sửa bởi [ADR-0039](0039-decisions-judge-responses-write.md) (2026-12-02): kết luận và cờ do Decisions chấm, `score` = P(APPROVE) × 100, Responses chỉ viết lý do, sửa bởi [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-11-30<br>
> Thay: Q3 của [ADR-0014](0014-keyword-proposals-from-topics.md) (mọi proposal chỉ người duyệt)<br>
> Liên quan: [ADR-0033](0033-keyword-and-proposal-expiry.md) (hạn dùng, trần), v0.8.0-plan.md (local reference: `docs/plans/v0.8.0-plan.md`) mục 3.7, Q2, Q12

## Bối cảnh

- Proposal chỉ thành keyword khi admin duyệt. Admin không trực thì proposal nằm đó, lỡ lượt cào tốt nhất. Duyệt tay cũng dựa vào cảm tính.
- Q2 (27/11): dừng ở `LLM_ASSISTED`, không làm `AUTO`, vì chưa đủ thời gian kiểm chứng LLM tự duyệt có tin được không.
- LLM chỉ có ở processor (OpenAI qua `LLMSettings`). Server không gọi LLM.
- Topic shift cộng dồn keyword, không có trần.

## Quyết định

1. **Chế độ duyệt là tham số processing:** `keyword_review_mode` = `MANUAL` (mặc định của worker) hoặc `LLM_ASSISTED`.
   - Chọn trong config processing (nhóm "Keyword proposals") hoặc env `PROCESSING_KEYWORD_REVIEW_MODE`.
   - `deploy/compose.yaml` đặt `LLM_ASSISTED`.
   - Config đã lưu trước đó không có trường này nên chạy `MANUAL` cho tới khi admin chọn trên dashboard.
2. **Processor chấm, không quyết.**
   - Ở `LLM_ASSISTED`, cuối ANALYZE_TOPICS của run live (không namespace), mỗi proposal `PENDING` chưa có `review` của các topic trong run được chấm một lần.
   - Gọi `responses.parse` với schema chặt `KeywordReview`: `decision` APPROVE/REJECT, `score` 0–100, `reason`, cờ `specific`, `novel`, `searchable`, `safe`.
   - Processor chỉ ghi `keyword_proposals.review`, chỉ khi proposal còn `PENDING`, không đổi `status` hay `revision`. Server vẫn là bên duy nhất ghi quyết định (ADR-0014).
   - Backtest series không chấm, nên không tốn token.
3. **Đầu vào: thông tin người duyệt có, cộng thông tin người không có.**
   - Tên và tóm tắt topic, cùng bài mẫu như ANALYZE_TOPICS gửi (`render_evidence`).
   - Trạng thái trend live của topic.
   - Keyword đang chạy của topic và toàn hệ thống.
   - Kết quả các keyword trước của topic: `items_into_topic`, `empty_crawls`, lý do dừng (từ ADR-0033).
4. **Cache:** câu trả lời đi qua `llm_analysis_cache` với kind `keyword_review`, khoá theo identity (model, effort, prompt version) và toàn văn đầu vào. Chỉ lưu câu trả lời `OK`.
5. **Dashboard:**
   - Proposals `PENDING` sắp theo `review.score` giảm dần (`sort=-review_score`), proposal chưa chấm xuống cuối.
   - Mỗi dòng hiện gợi ý của LLM, điểm, lý do và các cờ không đạt.
   - Người vẫn bấm Approve/Reject.
6. **Trần, áp lúc Approve** (giá trị nằm trong `keyword_policy`, ADR-0033):
   - Mỗi topic tối đa `max_keywords_per_topic` (3) query đang chạy. Duyệt query thứ 4 thì query cũ nhất của topic (theo `activated_at`, hoặc `created_at` nếu chưa từng bật lại) bị tắt với `disabled_reason = REPLACED`. Đây là luật "topic shift: keyword mới thay keyword cũ".
   - Toàn hệ thống tối đa `max_topic_keywords` (30) query topic đang chạy. Vượt trần thì trả 409 `KEYWORD_CAP_REACHED` và không đổi gì.
   - Query đã chạy sẵn (approval chỉ liên kết vào keyword có sẵn) không bị tính trần.
7. **Đo độ khớp với người:** `experiments/keyword-review/evaluate.py` cho LLM chấm lại các proposal đã APPROVED/REJECTED rồi báo tỷ lệ đồng ý và bảng nhầm lẫn. Chỉ đọc, đi qua cache.

## Hệ quả

- Admin mở trang Proposals là thấy ngay proposal đáng duyệt nhất kèm lý do. Duyệt nhanh hơn nhưng vẫn có người chịu trách nhiệm.
- Chi phí: khoảng 2.300 input và 200 output token mỗi proposal (đo 30/11 trên 5 proposal thật với `gpt-6-luna`, effort low). Mỗi topic EVENT mạch lạc có tối đa 3 proposal mỗi lần phân tích.
- Độ khớp với người chưa đo được: DB local ngày 30/11 có 517 proposal, tất cả đều `PENDING`. Cần chạy script trên dữ liệu homeserver khi đã có khoảng 30 quyết định trở lên.
- Lượt chạy thử trên 5 proposal thật cho lý do hợp lý. Ví dụ "truy bắt phạm nhân khánh hòa" bị REJECT (60) vì quá rộng, nên nêu rõ Trại giam A2. Nhưng đây chưa phải số đo.
- Muốn chuyển sang `AUTO` sau này thì chỉ cần server tự duyệt proposal có `review.decision = APPROVE` và điểm vượt ngưỡng. Phải có số đo độ khớp trước.
