# ADR-0039: Decisions API chấm, Responses API chỉ viết chữ

> Status: Accepted, sửa bởi [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-12-02<br>
> Sửa: [ADR-0013](0013-processing-steps-by-checkpoint.md) (mục `ANALYZE_TOPICS`, vai trò hai API), [ADR-0034](0034-llm-assisted-keyword-review.md) (Quyết định 2, cách chấm keyword)<br>
> Liên quan: [ADR-0027](0027-trend-identity.md) (câu chuyện khoá của trend), v0.9.0-plan.md (local reference: `docs/plans/v0.9.0-plan.md`) mục 3.10, 3.4, 3.5

## Bối cảnh

- ADR-0013 chia việc: Decisions trả lời câu hỏi lựa chọn kèm xác suất, Responses viết tên và tóm tắt. Nhưng 3 chỗ vẫn để Responses tự phán:
  - **Chấm keyword (ADR-0034):** cả `decision`, `score` 0–100 và 4 cờ đều do Responses viết ra. Điểm tự khai không phải xác suất, nên không đặt được ngưỡng tin cậy cho `AUTO` sau này.
  - **Topic:** prompt Responses tự quyết "không chung chủ đề thì để trống `key_points`, `search_queries`". Câu này trùng câu `coherence` của Decisions và có thể mâu thuẫn với nó.
  - **Trend:** prompt Responses tự phán evidence có còn bám câu chuyện đã khoá không, nhưng chỉ ghi bằng chữ trong `summary`, máy không đọc được.
- Plan v0.9 mục 3.4 cần tách lỗi: phán đoán sai là của Decisions, viết sai là của prompt. Responses vừa viết vừa phán thì không tách được.

## Quyết định

**Nguyên tắc:** câu hỏi có đáp án cố định (duyệt hay không, đạt tiêu chí hay không, còn đúng câu chuyện hay không) đi qua Decisions để có xác suất từng đáp án. Responses chỉ sinh chữ (tên, tóm tắt, danh sách, lý do). Ngày 02/12/2026 hệ thống chỉ có 3 chỗ gọi LLM, đều ở processor; sau ADR này cả 3 theo nguyên tắc trên.

1. **Chấm keyword, `keyword-review-v2`:**
   - Decisions, một lời gọi, 5 câu hỏi: `decision` (APPROVE/REJECT), `specific`, `novel`, `searchable`, `safe` (YES/NO). Đầu vào giữ nguyên như v1 (`render_review_input`).
   - `review.score` = round(P(APPROVE) × 100). Lưu thêm `approve_probability`, `flag_probabilities` (P(YES) từng cờ), `judgement_status`.
   - Sau đó Responses (schema `KeywordReason`) chỉ viết `reason`. Đầu vào là văn bản như trên, nối thêm dòng "Kết luận đã chấm: …; không đạt: …", để lý do giải thích đúng kết luận của Decisions chứ không tự kết luận lại.
   - `decision` bị từ chối thì không gọi Responses, không lưu review (đếm vào `keyword_reviews_failed` như cũ). Cờ bị từ chối thì bỏ khỏi `flags`, nên dashboard không hiện nó là "không đạt".
   - Lý do bị từ chối hoặc cắt cụt thì vẫn lưu kết luận, `reason` để trống, ghi `reason_status` và `incomplete_reason`. Cache chỉ lưu khi cả kết luận và lý do đều đủ.
   - Server và dashboard không đổi: vẫn đọc `decision`, `score`, `reason`, `flags`.
2. **Topic, `topic-analysis-v6`:** bỏ khỏi prompt Responses câu tự phán coherence. Code dựa vào Decisions: topic `flagged` (P(INCOHERENT) ≥ ngưỡng, hoặc scope `NOISE`) lưu `key_points` và `search_queries` rỗng. Áp ở `analysis_document`, nên cả câu trả lời lấy từ cache cũng theo luật này.
3. **Trend, `trend-analysis-v4`:** thêm câu hỏi Decisions `on_story` (ON_STORY / DRIFTED / ABSORBED). Chỉ hỏi khi trend đã có câu chuyện khoá (ADR-0027). Lưu `analysis.on_story`, `on_story_probabilities` và `judgement_status.on_story`. Prompt Responses bỏ câu "nói rõ trong summary", chỉ viết về diễn biến của câu chuyện.
4. **Lịch sử phân tích** (`topic_analyses`, `trend_analyses`) lưu `judgement_status` và `incomplete_reason` (cùng ngày, plan P2), trend lưu thêm `on_story`, để đếm tỷ lệ tuân thủ lược đồ theo từng câu hỏi.

## Hệ quả

- **Tích cực:**
  - Điểm keyword là xác suất, đo được đường cong theo ngưỡng P(APPROVE) bằng `experiments/keyword-review/evaluate.py` khi có khoảng 30 quyết định của người. Đó là điều kiện để bàn `AUTO`.
  - Không còn hai phán đoán coherence có thể mâu thuẫn trên cùng một topic. Khi chấm prompt (3.4), lỗi phán đoán và lỗi viết nằm ở hai lời gọi riêng.
  - `on_story` cho máy đọc được trend nào lệch hoặc bị nuốt, làm nền cho `absorbed_into` (3.5) và việc tinh chỉnh title đã khoá.
- **Tiêu cực:**
  - Chấm keyword từ 1 lên 2 lời gọi, cả hai đều gửi đủ đầu vào. Chạy thử 02/12 trên 3 proposal local với `gpt-6-luna`: khoảng 5.200–6.100 input và 70–80 output token mỗi proposal, so với khoảng 2.300 input và 200 output của v1 (ADR-0034). Input gần gấp đôi, output giảm.
  - Lý do có thể lệch nhẹ với cờ: trong lần chạy thử, một lý do viết "cụ thể nhưng không liên quan" trong khi cờ `specific` là NO (P(YES) = 0,05). Kết luận và điểm vẫn đến từ Decisions; lý do chỉ để người đọc.
  - Đổi prompt version topic và trend làm cache miss. Một series 66k chạy lại tốn khoảng 2,6M input token, phải báo giá và chờ duyệt trước khi chạy. Plan 3.4 sẽ đổi prompt lần nữa (v7/v5); bản v6/v4 này là mốc so sánh của 3.4.
  - Dashboard chưa hiện `on_story`. Cờ trên giao diện làm cùng `absorbed_into` ở plan 3.5.
