# Đánh giá chất lượng phân tích LLM trên bộ prod (Jev 1.16 và DeepSeek V4.1 Flash)

## Mục tiêu

Đo hai nhóm chỉ số chất lượng LLM cho kiến trúc pipeline hiện hành (`v0.9.30`–`v0.9.32`, gồm `typesafe/jev-1.16` chấm quyết định qua Decisions API và `deepseek/deepseek-v4.1-flash` viết phân tích JSON có cấu trúc qua Responses/OpenAI-compatible API) trên chuỗi `v0930-prod` (28 run, 08/12–14/12/2026):

1. **Tỷ lệ tuân thủ lược đồ JSON (Structured Output Parsing Rate):**
   - Đếm toàn bộ lời gọi LLM đã lưu trong `pipeline_runs`, `topic_analyses` và `topic_checks` của chuỗi `v0930-prod` (không gọi lại API).
   - Tách rõ lời gọi tới API thật (`input_tokens > 0` hoặc đếm trừ cache) và tổng lượt tính cả cache hit.
   - Ghi nhận đầy đủ số lượt đạt (`OK`), bị từ chối (`REFUSED`), bị cắt/thiếu (`INCOMPLETE`), hoặc lỗi (`FAILED`) theo từng bước và từng loại model.
   - Tiêu chí đạt: tỷ lệ hợp lệ ≥ 99% ở cả hai nhóm model (chấm và viết).

2. **Độ bám bài của bản tóm tắt (Faithfulness & Focus):**
   - Chọn mẫu ngẫu nhiên có phân tầng với `seed=42` gồm **20 chủ đề** từ kết quả cuối chuỗi `v0930-prod` (12 chủ đề có mở trend và 8 chủ đề không mở trend; chỉ lấy các chủ đề có bản phân tích tạo bởi `deepseek/deepseek-v4.1-flash`).
   - Với mỗi chủ đề, trích bản phân tích (`name`, `summary`, `development`, `new_events`) cùng các bài viết gốc trong `read_document_ids` / `selected_posts` mà LLM đã đọc.
   - Tách phần `summary` và `development` thành từng câu nhận định độc lập (atomic claims) và đối chiếu trực tiếp với văn bản bài viết gốc:
     - **Focus (Độ tập trung):** tỷ lệ nhận định nói đúng sự kiện chính của chủ đề.
     - **Faithfulness (Độ bám bằng chứng):** tỷ lệ nhận định được bài viết gốc xác nhận trực tiếp (`SUPPORTED`), tách rõ với nhận định không có trong bài mẫu (`UNSUPPORTED`) hoặc mâu thuẫn (`CONTRADICTED`).
     - **No off-topic (Không lạc đề):** tỷ lệ chủ đề mà tên và tóm tắt phản ánh đúng mạch chuyện chính của tập bài viết.
   - **Ghi nhận trung thực về người đánh giá:** Việc đọc mẫu và chấm nhận định được thực hiện bởi trợ lý LLM (không gọi API ngoài, không có người gán nhãn độc lập bên thứ ba).
   - **Giới hạn độ đúng cảm xúc (Sentiment accuracy):** Đề cương có đề cập chỉ số này nhưng cần bộ nhãn cảm xúc chuẩn mới; theo quyết định chốt ngày 29/12/2026 không gán nhãn thêm, chỉ số này được ghi nhận vào phần giới hạn là chưa đo.
