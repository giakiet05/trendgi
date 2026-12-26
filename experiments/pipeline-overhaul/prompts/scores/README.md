# Điểm từng cụm của các model

Số tổng hợp nằm ở [REPORT-goal-2.md](../REPORT-goal-2.md) và [REPORT-goal-3.md](../REPORT-goal-3.md). Ở đây là điểm thô để tính lại. Không có nguyên văn bài; phần đó chỉ có ở máy local, trong `../data/` (git bỏ qua).

| File | Nội dung |
|---|---|
| `cluster-judge-stored.jsonl` | Điểm lưu lúc chạy pipeline. Mã bắt đầu bằng `overhaul-a-openai` là `gpt-6-luna`; `overhaul-a2-qwen` và `overhaul-c-qwen` là Qwen3.6-35B |
| `gemma-kind-current.jsonl` | Gemma 4 31B, câu "một chuyện" bản cũ, 310 cụm của `overhaul-a-openai` |
| `gemma-kind-rewritten.jsonl` | Gemma, viết lại cả câu |
| `gemma-kind-holiday.jsonl` | Gemma, thêm đáp án dịp lễ, 216 cụm chấm kịp (`old` là bản cũ, `new` là bản viết lại, `occ` + `occasion` là bản dịp lễ) |
| `gemma-kind-named-occasion.jsonl` | Gemma, luật dịp có tên đang dùng (cộng `occ` với `occasion`) |
| `gemma-kind-kane.jsonl` | Gemma trên 26 cụm bóng đá của topic Harry Kane |
| `gemma-topic-matter.jsonl`, `gemma-topic-pair.jsonl` | Hai câu hỏi của bước review |
| `gemma-kind-sample-size.jsonl` | Cùng câu hỏi, đọc 30, 20 và 15 bài |
| `gemma-first-check.jsonl` | Soát topic ngay ở run đầu, 30, 20 và 15 bài |

Bản cũ được chấm kèm topic có sẵn, các bản khác thì không, nên đừng so thẳng 53/62 với các bản sau; xem đính chính trong báo cáo.
