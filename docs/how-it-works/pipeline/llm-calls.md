# Các lời gọi LLM

> **Trang này liệt kê mọi chỗ pipeline gọi LLM: hỏi gì, dùng model nào và vì sao.**

**Tóm tắt.** Pipeline có 15 loại lời gọi, chia hai kiểu. **Decisions API** nhận câu hỏi có sẵn lựa chọn và trả xác suất, dùng để chấm. **Responses API** viết ra JSON theo khuôn, dùng để viết.

| Kiểu | Model đang dùng | Vì sao tách |
|---|---|---|
| Decisions | Jev 1.16 | Cần xác suất để đặt ngưỡng. Không viết chữ nên không bịa được |
| Responses | DeepSeek V4.1 Flash | Cần viết tiếng Việt |

## Danh sách

| # | Hỏi gì | Kiểu | Đọc gì | Khi nào |
|---|---|---|---|---|
| 1 | Cụm này cùng chuyện với topic nào? Có phải một chuyện? Có phải quảng cáo? | Decisions | 30 bài, 3 topic cũ | [Bước 9](09-match-topics.md), mỗi cụm |
| 2 | Từng bài có đúng chuyện gốc của topic không? | Decisions | Danh tính, 30 bài | [Bước 10](10-review-topics.md), mỗi topic |
| 3 | Hai topic này là một, cái nào nằm trong cái nào, hay khác chuyện? | Decisions | Danh tính và 10 bài mỗi bên | Bước 10, mỗi cặp nghi trùng |
| 4 | Viết danh tính, tên, lĩnh vực và nội dung | Responses | Tối đa 18 bài, 30 bình luận | [Bước 11](11-analyze-topics.md), topic mới |
| 5 | Cập nhật nội dung | Responses | 3 bài gần tâm, 15 bài chưa đọc | Bước 11, khi bài đổi nhiều |
| 6 | Diễn biến này đã kể chưa? Có phải nhận định? Có thiếu việc lớn? | Decisions | Diễn biến cũ, mới và tóm tắt | Sau lời gọi 4 hoặc 5 |
| 7 | Chọn bài tiêu biểu | Responses | 10 bài mỗi nền tảng | Sau khi viết xong |
| 8 | Duyệt từ khóa? Cảm xúc? Rủi ro? | Decisions | 18 bài và tóm tắt | Gần cuối bước 11 |
| 9 | Mô tả có rộng bằng tên không? | Decisions | Tên và danh tính | [Topic vừa đặt tên](11-analyze-topics.md#mô-tả-phải-bao-hết-tên), hoặc vừa nhận gộp |
| 10 | Viết lại mô tả cho rộng bằng tên | Responses | Tên, danh tính và vài bài | Khi lời gọi 9 nói là hẹp |
| 11 | Những tên nào kể cùng một chuyện? | Responses | Chỉ danh sách tên | [Run có topic mới](11-analyze-topics.md#gộp-topic-trùng-tên) |
| 12 | Hai topic có tên giống nhau này có là một? | Decisions | Tên, danh tính và 10 bài mỗi bên | Mỗi cặp lời gọi 11 tìm ra |
| 13 | Đây là sự kiện lớn hay một sự việc? Gồm những mảng nào? | Responses | 80 bài, hỏi 3 lượt | [Topic từ 200 bài](11-analyze-topics.md#mảng-nội-dung) chưa có mảng |
| 14 | Bài này thuộc mảng nào? | Decisions | 20 bài mỗi lời gọi | Bài mới của topic có mảng |
| 15 | Tóm tắt từng mảng | Responses | 5 bài mới nhất và 5 bài nhiều tương tác | Mảng có từ 10 bài mới |

Các lời gọi viết đang chạy ở mức suy luận `none` để tiết kiệm. Mức này chỉnh được trên trang cấu hình.

Prompt kèm đầu vào, đầu ra mẫu của lời gọi 1 tới 8: [llm-calls.md của pipeline-overhaul-1](../../pipeline-overhaul-1/llm-calls.md). Số thứ tự ở file đó khác bảng này. Prompt của lời gọi 9 tới 15 nằm ở [topic_names.py](../../../apps/processor/src/trend_processor/processing/topic_names.py) và [topic_facets.py](../../../apps/processor/src/trend_processor/processing/topic_facets.py).

## Ví dụ một câu trả lời

Lời gọi 1 cho cụm U-17 World Cup ở run 06:00 ngày 15/12/2026:

| Câu hỏi | Xác suất | Ngưỡng | Kết luận |
|---|---:|---:|---|
| Cùng chuyện với topic "FIFA U-17 World Cup 2026"? | 0,96 | 0,70 | Có, nối vào |
| Là một chuyện hoặc dịp có tên? | 0,99 | 0,70 | Có |
| Là quảng cáo? | 0,00 | 0,70 | Không |

## Tốn bao nhiêu

28 run trên dữ liệu prod, tức 7 ngày:

| Bản | Chi phí | Ghi chú |
|---|---:|---|
| v0.9.29 | khoảng 4,3 USD | [Số đo](../../../experiments/v0929-backtest/REPORT.md) |
| v0.9.30 | khoảng 2,3 USD | Có thể thấp hơn vì dùng lại câu trả lời đã lưu ([số đo](../../../experiments/v0930-backtest/REPORT.md)) |

## Hội đồng có thể hỏi

**Bài đăng chứa câu lệnh đánh lừa LLM thì sao?** Prompt viết ghi rõ nội dung bài chỉ là dữ liệu, không làm theo yêu cầu trong bài. Lời gọi chấm chỉ trả xác suất nên khó bị lợi dụng. Rủi ro không bằng 0.

**Xác suất LLM trả về có tin được không?** Nhóm dùng nó để so với ngưỡng, không coi là xác suất đúng thật sự. Ngưỡng được kiểm trên bộ mẫu có nhãn, nhãn do AI gán và chưa có người duyệt lại.

**Phụ thuộc dịch vụ ngoài có rủi ro không?** Có. Đổi model bằng cấu hình được, và tắt LLM thì pipeline vẫn chạy.

---

**Hết phần pipeline.** Về lại [Tổng quan pipeline](00-overview.md)
