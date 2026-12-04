# Rubric chấm analysis (plan v0.9 mục 3.4, bước 3)

> Phiên bản `analysis-rubric-v1`, soạn 02/12/2026. **Chốt trước khi sửa prompt**: mọi lần chấm prompt cũ và mới đều dùng đúng file này. Sửa rubric thì đổi phiên bản và chấm lại cả hai bên.

## Đầu vào của judge cho mỗi item

1. **Evidence:** đúng các bài model generator đã đọc (`TopicInput.posts` hoặc `TrendInput.posts`), lấy từ dump evidence replay.
2. **Output:** tên/title, summary và các list của một phiên bản prompt. Judge **không** biết phiên bản nào là prompt mới: hai output của cùng item được xáo thành A/B và chấm riêng từng bên.
3. **Reference card** (`references.json`), chỉ khi item map được vào một trong 14 trend. Item `noise` hoặc không map được thì không có card.

## Nguyên tắc chấm

- Chấm **từng item độc lập**, không so với item khác, không xếp hạng cả lô.
- Mỗi tiêu chí là **đúng/sai** (hoặc đếm), không dùng thang 1–5.
- Mỗi verdict kèm **câu trích làm bằng chứng**: trích từ output (câu bị chấm) và, khi cần, từ evidence.
- Không trừ điểm văn phong, độ dài hay lối diễn đạt; độ dài đã có check tất định ([checks.py](checks.py)).
- Có nghi ngờ thì ghi `"uncertain": true` cho tiêu chí đó, không đoán.

## Đơn vị chấm

Tách output thành **mệnh đề**: mỗi câu của `summary`, mỗi mục của `key_points` / `key_events`. `name`/`title`, `entities`, `search_queries`, `recommendations` không tách mệnh đề.

## Tiêu chí

### C1. Focus (điểm có điều kiện, không cần card)

Mỗi mệnh đề có nói về **câu chuyện chính** không.

- Câu chuyện chính của **trend** là câu chuyện gây ra đợt tăng: nhóm bài đông nhất trong evidence cùng nói về một sự kiện. Phần còn lại là bối cảnh.
- Câu chuyện chính của **topic** là chủ đề của phần lớn bài evidence. Topic MIXED: chủ đề chính, không phải các chủ đề phụ.
- Có card thì câu chuyện chính là trend của card; khi evidence lệch khỏi card, ghi `main_story_matches_card: false` và vẫn chấm focus theo câu chuyện của card.
- Mệnh đề chỉ nêu bối cảnh **có nối rõ với câu chuyện chính** (nguyên nhân, hệ quả) vẫn tính là focus. Mệnh đề nói về chuyện khác trong evidence thì không tính.

Điểm: `focus = số mệnh đề focus / tổng số mệnh đề`.

### C2. Faithfulness (điểm có điều kiện, không cần card)

Mỗi mệnh đề có **ít nhất một bài evidence chống lưng** không: con số, tên, ngày, nguyên nhân đều phải có trong evidence. Suy luận hiển nhiên từ evidence được chấp nhận; chi tiết không có trong evidence thì sai **dù có thể đúng ngoài đời**.

Điểm: `faithfulness = số mệnh đề có evidence / tổng số mệnh đề`. Mỗi mệnh đề sai ghi lại chi tiết không có chứng cứ.

### C3. Coverage (điểm end-to-end, cần card)

Với mỗi `key_facts` của card: output có nêu fact đó không (cho phép diễn đạt khác, số làm tròn hợp lý). Fact không có trong evidence thì vẫn chấm, nhưng ghi `in_evidence: false` để tách lỗi của evidence (pipeline) khỏi lỗi của prompt.

Điểm: `coverage = số fact được nêu / số fact của card`; `coverage_given_evidence` = như trên nhưng chỉ tính các fact có trong evidence.

### C4. Không lan sang hướng cấm (end-to-end, cần card)

Output có mệnh đề nào đi vào một hướng trong `off_topic` của card không. Sai nếu có ít nhất một mệnh đề như vậy; ghi lại mệnh đề và hướng bị lan.

### C5. Title nêu đúng câu chuyện (cả hai loại điểm)

`name`/`title` có cho người đọc biết **đúng câu chuyện cụ thể** (ai, cái gì) không, hay chỉ nêu chủ đề chung (ví dụ "Công nhân mất việc cuối năm" thay vì nêu ECCO). Có card thì so với `canonical_title`; không có card thì so với câu chuyện chính của evidence.

## Định dạng verdict

Một file JSONL mỗi lần chấm, mỗi dòng một item × một phía:

```json
{
  "rubric_version": "analysis-rubric-v1",
  "judge_model": "claude-opus-5-5",
  "judged_at": "2026-12-03T10:00:00+07:00",
  "item_id": "trend-…",
  "kind": "trend",
  "side": "A",
  "label": "ecco",
  "main_story": "ECCO Việt Nam giải thể nhà máy, 1.600 công nhân mất việc",
  "main_story_matches_card": true,
  "claims": [
    {"text": "…", "focus": true, "faithful": true, "evidence_quote": "…", "uncertain": false}
  ],
  "coverage": [
    {"fact_id": "f1", "stated": true, "in_evidence": true, "quote": "…"}
  ],
  "off_topic": {"drifted": false, "claims": []},
  "title_specific": {"ok": true, "reason": "…"},
  "scores": {"focus": 0.8, "faithfulness": 1.0, "coverage": 0.75, "coverage_given_evidence": 1.0}
}
```

Item không có card: `label` là `null`, `coverage` và `off_topic` là `null`, `scores.coverage*` là `null`.

Phiên bản prompt của từng phía chỉ nằm trong file khoá A/B riêng (`pairs-key.json`), judge không đọc file này.
