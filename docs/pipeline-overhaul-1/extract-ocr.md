# Đọc chữ trong ảnh

> 23/12/2026. **Đã chốt: giữ nguyên code, để tắt.** Bước trong pipeline: `EXTRACT_OCR`, trước bước tạo văn bản.

**Tóm tắt.** Bước này đọc chữ trong ảnh của bài để ghép vào văn bản phân tích. Mặc định đang tắt nên run đi thẳng qua. Không sửa gì.

## 1. Đang chạy thế nào

![Luồng đọc chữ trong ảnh](images/extract-ocr-current.png)

Không gọi LLM. Mỗi ảnh chỉ đọc một lần, lần sau dùng lại kết quả.

## 2. Vì sao để tắt

- **Lợi ích nhỏ.** Bỏ OCR thì điểm phát hiện trend giảm từ 76,19% xuống 73,81%, đo trên 14 nhãn với thuật toán gom cụm cũ ([REPORT](../../experiments/lab/reports/v08-content/REPORT.md)).
- **Tốn thêm** công tải ảnh, chỗ lưu và GPU.
- **Đề cương không yêu cầu.**

**Đổi lại:** bài chỉ có chữ trong ảnh, gần như không có caption, sẽ bị loại vì quá ngắn.

## 3. Muốn bật lại

Scraper phải bật tải ảnh trước, rồi mới đặt `OCR_PROVIDER`. Ảnh chưa tải về kho thì bước này không có gì để đọc.
