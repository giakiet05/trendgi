# Đại tu pipeline, lần 1

Bàn từng bước của pipeline trước khi code. Mỗi bước một file, đặt theo tên bước. Các [plan phát hành](../v0.9.21-plan.md) chỉ link tới đây.

Mỗi file trả lời: đang chạy thế nào, kẹt ở đâu, sửa theo hướng nào, còn gì chưa chắc. Quyết định cuối cùng nằm ở [ADR-0056](../adr/0056-topic-centred-pipeline.md); kết quả làm và đo ở [goal-report.md](goal-report.md).

Tiến độ từng bước: [checklist.md](checklist.md). Kế hoạch làm toàn bộ: [goal.md](goal.md). Đợt sửa thứ hai: [goal-2.md](goal-2.md), [kết quả](goal-2-report.md). Đợt sửa thứ ba: [goal-3.md](goal-3.md), [kết quả](goal-3-report.md).

Việc bổ sung, đã thử và không đạt: [xếp hạng trend có tính tương tác](trend-ranking.md).

**Muốn xem nhanh toàn bộ luật đang chạy: [rules.md](rules.md).**

Flowchart nằm trong `images/`. Sửa file `.dot` rồi chạy `dot -Tpng -Gdpi=100 <tên>.dot -o <tên>.png`.

Trong flowchart, mọi ô gọi LLM phải ghi rõ `DECISIONS API` (chấm, chọn) hay `RESPONSES API` (viết).

Prompt, đầu vào và đầu ra mẫu của các lời gọi LLM: [llm-calls.md](llm-calls.md).
