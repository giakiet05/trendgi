# Đại tu pipeline, lần 1

Bàn từng bước của pipeline trước khi code. Mỗi bước một file, đặt theo tên bước. Các [plan phát hành](../v0.9.21-plan.md) chỉ link tới đây.

Mỗi file trả lời: đang chạy thế nào, kẹt ở đâu, sửa theo hướng nào, còn gì chưa chắc. Quyết định ở đây chưa phải ADR; ADR viết khi đã chốt cả pipeline.

Tiến độ từng bước: [checklist.md](checklist.md). Kế hoạch làm toàn bộ: [goal.md](goal.md).

Flowchart nằm trong `images/`. Sửa file `.dot` rồi chạy `dot -Tpng -Gdpi=100 <tên>.dot -o <tên>.png`.

Trong flowchart, mọi ô gọi LLM phải ghi rõ `DECISIONS API` (chấm, chọn) hay `RESPONSES API` (viết).

Prompt, đầu vào và đầu ra mẫu của các lời gọi LLM: [llm-calls.md](llm-calls.md).
