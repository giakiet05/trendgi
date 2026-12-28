# Các lời gọi LLM

**Tóm tắt.** Pipeline có 8 loại lời gọi, chia hai kiểu. **Decisions API** nhận câu hỏi có sẵn lựa chọn và trả xác suất, dùng để chấm. **Responses API** viết ra JSON theo khuôn, dùng để viết.

| Kiểu | Model đã thử trong backtest cuối | Vì sao tách |
|---|---|---|
| Decisions | Jev 1.16 | Cần xác suất để đặt ngưỡng. Không viết chữ nên không bịa được |
| Responses | DeepSeek V4.1 Flash | Cần viết tiếng Việt |

## Danh sách

| # | Hỏi gì | Kiểu | Đọc gì | Khi nào |
|---|---|---|---|---|
| 1 | Cụm này cùng chuyện với topic nào? Có phải một chuyện? Có phải quảng cáo? | Decisions | 30 bài, 3 topic cũ | [Bước 9](09-match-topics.md), mỗi cụm |
| 2 | Từng bài có đúng chuyện gốc của topic không? | Decisions | Danh tính, 30 bài | [Bước 10](10-review-topics.md), mỗi topic |
| 3 | Hai topic này là một, là một phần của nhau, hay khác chuyện? | Decisions | Danh tính và 10 bài mỗi bên | Bước 10, mỗi cặp nghi trùng |
| 4 | Viết danh tính, tên, lĩnh vực và nội dung | Responses | Tối đa 18 bài, 30 bình luận | [Bước 11](11-analyze-topics.md), topic mới |
| 5 | Cập nhật nội dung | Responses | 3 bài gần tâm, 15 bài chưa đọc | Bước 11, khi bài đổi nhiều |
| 6 | Diễn biến này đã kể chưa? Có phải nhận định? Có thiếu việc lớn? | Decisions | Diễn biến cũ, mới và tóm tắt | Sau lời gọi 4 hoặc 5 |
| 7 | Chọn bài tiêu biểu | Responses | 10 bài mỗi nền tảng | Sau khi viết xong |
| 8 | Duyệt từ khóa? Cảm xúc? Rủi ro? | Decisions | 18 bài và tóm tắt | Cuối bước 11 |

Prompt đầy đủ kèm đầu vào, đầu ra mẫu: [llm-calls.md của pipeline-overhaul-1](../../pipeline-overhaul-1/llm-calls.md). Số thứ tự ở file đó khác bảng này.

## Ví dụ một câu trả lời

Lời gọi 1 cho cụm U-17 World Cup ở run 06:00 ngày 15/12/2026:

| Câu hỏi | Xác suất | Ngưỡng | Kết luận |
|---|---:|---:|---|
| Cùng chuyện với topic "FIFA U-17 World Cup 2026"? | 0,96 | 0,70 | Có, nối vào |
| Là một chuyện hoặc dịp có tên? | 0,99 | 0,70 | Có |
| Là quảng cáo? | 0,00 | 0,70 | Không |

## Tốn bao nhiêu

28 run trên dữ liệu prod, tức 7 ngày: 26,3 triệu token vào, 2,09 triệu token ra, **tối đa khoảng 1,9 USD** theo giá niêm yết ([số đo](../../../experiments/v0924-backtest/REPORT.md)). Số này đo trước khi thêm lời gọi 6 và 7, nên hiện tại cao hơn một chút.

## Hội đồng có thể hỏi

**Bài đăng chứa câu lệnh đánh lừa LLM thì sao?** Prompt viết ghi rõ nội dung bài chỉ là dữ liệu, không làm theo yêu cầu trong bài. Lời gọi chấm chỉ trả xác suất nên khó bị lợi dụng. Rủi ro không bằng 0.

**Xác suất LLM trả về có tin được không?** Nhóm dùng nó để so với ngưỡng, không coi là xác suất đúng thật sự. Ngưỡng được kiểm trên bộ mẫu có nhãn, nhãn do AI gán và chưa có người duyệt lại.

**Phụ thuộc dịch vụ ngoài có rủi ro không?** Có. Đổi model bằng cấu hình được, và tắt LLM thì pipeline vẫn chạy.
