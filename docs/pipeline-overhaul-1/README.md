# Đại tu pipeline, lần 1

So sánh cách cũ và cách mới của từng bước pipeline. Viết ngày 23/12/2026 để bàn trước khi code, cập nhật ngày 28/12/2026 theo code v0.9.30. Mỗi bước một file, đặt theo tên bước. Các [plan phát hành](../v0.9.21-plan.md) chỉ link tới đây.

Mỗi file trả lời: trước đại tu chạy thế nào, kẹt ở đâu, giờ chạy thế nào, còn gì chưa chắc. Mục và ảnh ghi "trước đại tu" (`-current`) là cách cũ, đã bỏ; ảnh `-proposed` là cách đang chạy. Riêng [EXTRACT_OCR](extract-ocr.md) và [FILTER_OFF_QUERY](filter-off-query.md) giữ nguyên nên chỉ có ảnh `-current`. Quyết định cuối cùng nằm ở [ADR-0056](../adr/0056-topic-centred-pipeline.md), phần thêm ở v0.9.29 và v0.9.30 nằm ở ADR [0060](../adr/0060-one-event-one-topic.md), [0061](../adr/0061-facets-inside-topics.md), [0062](../adr/0062-merge-same-names-and-widen-matter.md); kết quả làm và đo ở [goal-report.md](goal-report.md).

Tiến độ từng bước: [checklist.md](checklist.md). Kế hoạch làm toàn bộ: [goal.md](goal.md). Đợt sửa thứ hai: [goal-2.md](goal-2.md), [kết quả](goal-2-report.md). Đợt sửa thứ ba: [goal-3.md](goal-3.md), [kết quả](goal-3-report.md).

**Muốn xem nhanh toàn bộ luật đang chạy: [rules.md](rules.md).** Topic phải như thế nào: [topic-rules.md](topic-rules.md).

## Thêm sau thiết kế ban đầu

Thiết kế chốt ngày 23/12/2026. Những phần dưới đây thêm trong lúc làm và đo:

| Ngày | Thêm gì | Bước |
|---|---|---|
| 24/12 | [Bước soát topic](review-topics.md): gỡ topic sai, gộp topic trùng | `REVIEW_TOPICS` |
| 24/12 | [Soát mọi topic mỗi run](review-topics.md#phần-a-gỡ-topic-sai), đạt mới được mở trend | `REVIEW_TOPICS`, `DETECT_TRENDS` |
| 24/12 | [Dịp có tên](topic-matching.md#nhánh-a-bật-llm) như "Halloween 2026" cũng là topic | `MATCH_TOPICS` |
| 24/12 | Nhãn [mới nổi](update-trends.md#3-hướng-mới-đã-chốt) trong 4 run đầu | `UPDATE_TRENDS` |
| 25/12 | [Gom lại phần bị bỏ](topic-matching.md#gom-lại-phần-bị-bỏ) để cứu chuyện nhỏ | `MATCH_TOPICS` |
| 26/12 | [Hai model riêng](llm-calls.md): Jev để chấm, DeepSeek để viết | Mọi bước gọi LLM |
| 27/12 | [Bỏ gắn bài lẻ](topic-matching.md#bài-ngoài-mọi-cụm): chỉ đếm bài trong cụm | `MATCH_TOPICS` |
| 27/12 | [Topic mới giống topic cũ](detect-trends.md#4-hướng-mới-đã-chốt) thì đợi một run mới mở trend | `DETECT_TRENDS` |
| 27/12 | [Ghi đang giảm ngay](update-trends.md#3-hướng-mới-đã-chốt) khi trend mất bài hoặc dưới 20 bài | `UPDATE_TRENDS` |
| 27/12 | [Xếp hạng ba phần](detect-trends.md#9-xếp-hạng-trend), thay [cách thử đầu không đạt](trend-ranking.md) | Server |
| 27/12 | [Chỉ đọc bài chưa đọc](topic-analysis.md#đọc-bài-nào), tối đa 5 diễn biến mỗi ngày | `ANALYZE_TOPICS` |
| 27/12 | [Lọc diễn biến và viết lại](topic-analysis.md#lọc-diễn-biến-và-viết-lại) khi thiếu ý | `ANALYZE_TOPICS` |
| 27/12 | [Lời gọi riêng chọn bài tiêu biểu](topic-analysis.md#bài-tiêu-biểu) | `ANALYZE_TOPICS` |
| 27/12 | [Người dùng sửa, xóa diễn biến](topic-analysis.md#người-dùng-sửa-diễn-biến) | Server, `ANALYZE_TOPICS` |
| 27/12 | [Hàng đợi cào theo từng target](../adr/0057-per-target-crawl-queue.md) | Scraper, ngoài pipeline |
| 28/12, v0.9.29 | [Một sự kiện lớn, một topic](topic-rules.md): đặt tên theo cả sự kiện, là một phần thì gộp, giữ topic rộng hơn | `REVIEW_TOPICS`, `ANALYZE_TOPICS` |
| 28/12, v0.9.29 | [Khóa mềm và nhớ tên đã gộp](topic-matching.md#nhánh-a-bật-llm) | `MATCH_TOPICS` |
| 28/12, v0.9.29 | [Mảng nội dung](topic-analysis.md#mảng-nội-dung) trong topic lớn | `ANALYZE_TOPICS` |
| 28/12, v0.9.30 | [Gộp topic trùng tên](topic-analysis.md#gộp-topic-trùng-tên) ngay trong run | `ANALYZE_TOPICS` |
| 28/12, v0.9.30 | [Mô tả bao hết tên](topic-analysis.md#mô-tả-bao-hết-tên) | `ANALYZE_TOPICS` |

## Quy ước

Flowchart nằm trong `images/`. Sửa file `.dot` rồi chạy `dot -Tpng -Gdpi=100 <tên>.dot -o <tên>.png`.

Trong flowchart, mọi ô gọi LLM phải ghi rõ `DECISIONS API` (chấm, chọn) hay `RESPONSES API` (viết).

Prompt, đầu vào và đầu ra mẫu của các lời gọi LLM: [llm-calls.md](llm-calls.md).
