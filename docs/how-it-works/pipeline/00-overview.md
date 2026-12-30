# Tổng quan pipeline

> **Pipeline biến các bài cào được thành danh sách những chuyện đang được bàn tán (topic) và những chuyện đang nóng (trend), 6 giờ một lần.**

**Tóm tắt.** Cứ 6 giờ, pipeline lấy bài mới, nhìn lại toàn bộ bài trong 7 ngày, tìm xem mọi người đang nói những chuyện gì, và chuyện nào đang nóng.

![Tổng quan](images/00-overview.png)

## Ba khái niệm phải phân biệt

| | Là gì | Sống bao lâu |
|---|---|---|
| **Cụm** | Nhóm bài gần nghĩa nhau | Một run. Run sau gom lại từ đầu |
| **Topic** | Một chuyện cụ thể, có danh tính cố định | Nhiều run |
| **Trend** | Khoảng thời gian một topic đang nóng | Từ lúc nóng tới lúc nguội. Một topic có thể có nhiều trend |

## Một run thật, từ đầu tới cuối

Run 06:00 ngày 15/12/2026 trong backtest v0.9.24:

| Bước | Còn lại |
|---|---|
| Bài đăng trong 7 ngày | 53.204 bài |
| Sau khi loại bài lạc từ khóa | 52.777 bài |
| Gom cụm lần 1 | 123 cụm |
| Thêm từ gom cụm lần 2 | 54 cụm đáng hỏi |
| Cụm được LLM nhận là một chuyện | 58 cụm, 14.265 bài |
| Trend đang mở sau run | 29 trend, và 4 trend vừa kết thúc |

Ở backtest v0.9.30, mỗi run mất từ 1,6 tới 4,3 phút. Thời gian đó **chưa tính** đọc Kafka, làm sạch và làm vector, vì vector đã có sẵn.

## Từng bước

| # | Bước | Làm gì | LLM |
|---|---|---|---|
| 1 | [`SEAL_INPUT`](01-seal-input.md) | Chốt đọc bài nào, "bây giờ" là lúc nào | |
| 2 | [`STORE_OBSERVATIONS`](02-store-observations.md) | Lưu bài từ Kafka, bỏ bài quá cũ | |
| 3 | [`EXTRACT_OCR`](03-extract-ocr.md) | Đọc chữ trong ảnh, đang tắt | |
| 4 | [`BUILD_DOCUMENTS`](04-build-documents.md) | Làm sạch và ghép văn bản | |
| 5 | [`SELECT_DOCUMENTS`](05-select-documents.md) | Chọn bài trong 7 ngày | |
| 6 | [`EMBED_DOCUMENTS`](06-embed-documents.md) | Đổi bài thành vector | |
| 7 | [`FILTER_OFF_QUERY`](07-filter-off-query.md) | Loại bài lạc từ khóa | |
| 8 | [`CLUSTER_DOCUMENTS`](08-cluster-documents.md) | Gom bài gần nghĩa thành cụm | |
| 9 | [`MATCH_TOPICS`](09-match-topics.md) | Cụm này là topic cũ, topic mới, hay nên bỏ. Gom lại bài sót một lần | Có |
| 10 | [`REVIEW_TOPICS`](10-review-topics.md) | Gỡ topic sai, gộp topic trùng | Có |
| 11 | [`ANALYZE_TOPICS`](11-analyze-topics.md) | Viết nội dung cho người đọc, gộp topic trùng tên, chia mảng cho sự kiện lớn | Có |
| 12 | [`DETECT_TRENDS`](12-detect-trends.md) | Mở trend cho topic đang nóng | |
| 13 | [`UPDATE_TRENDS`](13-update-trends.md) | Gắn nhãn và kết thúc trend | |

Đọc thêm: [xếp hạng](14-ranking.md), [khi có lỗi](15-failures.md), [các lời gọi LLM](llm-calls.md), [dữ liệu lưu ở đâu](data-model.md).

## Bảy con số cần nhớ

| Số | Là gì |
|---|---|
| **7 ngày** | Cửa sổ phân tích |
| **100 bài** | Cụm nhỏ nhất ở lần gom chính |
| **30 bài** | LLM đọc khi chấm một cụm hoặc soát một topic |
| **0,70** | LLM phải chắc từ mức này mới tính là "có" |
| **40 bài, 10 kênh, 3 nguồn** | Mở trend, đếm trong 24 giờ |
| **Dưới 20 bài, 8 run liền** | Đóng trend |
| **Hơn một nửa, dưới một phần ba** | Topic đạt, topic bị gỡ |

## Ý tưởng chính

- **Code tìm, LLM xét, code quyết.** Code gom hàng chục nghìn bài. LLM chỉ đọc vài chục bài mẫu để hiểu nội dung. Ngưỡng và hành động nằm trong code.
- **Một sự kiện lớn là một topic.** Trận đấu thuộc về mùa giải, môn thi thuộc về đại hội. Bên trong, topic được chia thành mảng.
- **Danh tính topic không đổi sang chuyện khác.** Tên khóa từ đầu, mô tả chỉ được mở cho rộng bằng tên.
- **Tắt LLM vẫn chạy được,** chỉ là kết quả lẫn hơn và không có nội dung viết.

---

**Tiếp theo:** [Bước 1. Chốt đầu vào](01-seal-input.md)
