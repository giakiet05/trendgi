# ADR-0027: Trend giữ câu chuyện lúc mở, topic được phép trôi

> Status: Accepted (phần 1), Proposed (phần 2)<br>
> Date: 2026-11-26<br>
> Liên quan: [ADR-0024](0024-topic-split-join-lifecycle-general-hysteresis.md) (vòng đời, `SCOPE_GENERAL`), [ADR-0026](0026-topic-merge-guard.md) (merge guard), [v0.7.0-plan.md](../v0.7.0-plan.md) mục 3.11

## Bối cảnh

Trend gắn vào một topic, mà topic thì trôi theo cửa sổ 7 ngày. Có ba kiểu thay đổi:

1. Thay bài nhưng vẫn cùng câu chuyện (BIGBANG: concert, rồi vé, rồi dư âm). Đây là điều mong muốn.
2. Bị gộp với topic khác. Đây là lỗi, merge guard đã xử lý (ADR-0026).
3. Topic thùng chứa có một sự kiện nổi lên bên trong (ECCO, Quán Nhà Haha). Topic không sai, nhưng trend gắn vào nó thì sai.

Trước ADR này, trend không có danh tính riêng:

- `trends.title` chép tên topic ở mọi run (`EVALUATE_TRENDS`).
- `ANALYZE_TRENDS` đặt tên mới mỗi khi thành viên topic đổi quá 30%.

Ở `bt-66k-v07r5`, trend ECCO mở với tên "Báo cáo lương, thưởng Tết và việc làm tại ECCO", về sau thành "Chính sách tiền lương và quyền lợi lao động thu hút chú ý". Trên dashboard, người đọc không còn biết trend đó vốn nói về chuyện gì.

## Các phương án

- **A. Khoá cứng topic của trend** (lab sticky, mục 3.9). Hỏng theo cả hai chiều: sự kiện mới bị nuốt, hoặc topic vỡ vụn. Không làm.
- **B. Version tổng quát cho topic và trend.** Không thay được luật quyết định. Lịch sử thì đã có sẵn trong `topic_assignments`, `topic_analyses`, `topic_observations`, `trend_observations`. Không làm.
- **C. Trend giữ câu chuyện lúc mở, topic vẫn trôi (chọn).** Tên và summary của lần phân tích đầu tiên trở thành danh tính cố định. Các lần phân tích sau chỉ viết diễn biến của câu chuyện đó, và nói thẳng khi bài không còn thuộc câu chuyện.

## Quyết định

### Phần 1: danh tính trend (đã làm)

- **`trends.identity` = `{title, summary, run_id, locked_at}`.** Ghi một lần, ở lần phân tích `OK` đầu tiên có title (`locked_identity` trong `steps/analyze_trends.py`). Lần bị từ chối hoặc chưa đầy đủ thì không khoá, để lần sau đặt tên. Lúc khoá, `trends.title` được ghi bằng tên này.
- **`EVALUATE_TRENDS` chỉ đặt `title` lúc tạo trend** (bằng tên topic, chuyển vào `$setOnInsert`), không chép lại ở mỗi run.
- **Prompt `trend-analysis-v3`:** evidence có thêm dòng "Locked trend story" kèm summary lúc khoá. Instructions yêu cầu giữ nguyên title, viết summary và key events theo diễn biến từ lúc mở, và nói rõ nếu bài không còn thuộc câu chuyện.
  - Code vẫn ép `analysis.title` bằng tên đã khoá. Tên model viết ra được giữ ở lịch sử (`model_title`).
  - Run đã khoá danh tính thì không gửi câu chuyện khoá cho chính nó. Nhờ vậy chạy lại run đó gửi đúng evidence cũ và trúng cache LLM.
  - Đổi prompt version làm mọi trend đang mở được phân tích lại một lần (cache miss) sau khi deploy.
- **Collection `trend_analyses`:** mỗi lần phân tích trend là một record (`{trend_id}:{run_id}`), gồm title, summary, key events, risk, sentiment, `model_title`, `identity_locked_run_id` và lý do phân tích. Chạy lại cùng run thì thay record, không thêm. Reset analytics của server xoá collection này theo run, giống `topic_analyses`.
- Thành viên lúc mở không cần lưu riêng: đọc từ `topic_assignments` của `created_by_run_id`.

### Phần 2: đóng trend khi câu chuyện rời topic (chưa làm)

- Lý do đóng mới: `TOPIC_DRIFTED`, dựa trên hai tín hiệu:
  - Phần thành viên hiện tại của topic còn thuộc câu chuyện lúc mở.
  - Topic quay về GENERAL; nếu ngay trước lúc mở topic đã là GENERAL thì đóng ngay, không chờ k = 2.
- Ngưỡng chốt bằng lab trên trend đã lưu: ECCO và Quán Nhà Haha phải đóng; BIGBANG, Halloween, Olympia, iPhone Duo phải sống nguyên.
- Phải đo trên kết quả MATCH tái lập được, nên chờ Kiệt chốt luật chủ của bài (`id` hay `recent`, xem [report owner](../../experiments/trend-detection/reports/match-v07-owner/REPORT.md)).

## Hệ quả

- Tên trend trên dashboard (`title_override`, rồi `analysis.title`, rồi tên topic, rồi `title`) không đổi theo topic nữa. Người dùng vẫn sửa tên được bằng `title_override`.
- Trend mở trước khi deploy chưa có `identity`, nên lần phân tích kế tiếp sẽ khoá bằng tên mới nhất chứ không phải tên lúc mở. Trend cũ không được dựng lại.
- Tốn thêm một lượt LLM cho mỗi trend đang mở sau khi deploy (prompt đổi). Sau đó cache hoạt động như cũ.
- Summary về sau mô tả diễn biến của câu chuyện cố định. Khi topic đã trôi sang chuyện khác, summary nói ra điều đó, và đây là tín hiệu đầu vào cho phần 2.
