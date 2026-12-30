# 3. Đọc chữ trong ảnh (`EXTRACT_OCR`)

> **Bước 3 đọc chữ trong ảnh để bổ sung vào văn bản của bài, hiện đang tắt.**

**Tóm tắt.** Đọc chữ trong ảnh của bài để ghép vào văn bản. **Đang tắt**, run đi thẳng qua bước này.

![Đọc chữ trong ảnh](images/03-extract-ocr.png)

**Input**, cùng khoảng bản ghi đã chốt ở [bước 1](01-seal-input.md):

```json
{
  "offsets": [
    { "topic": "raw-tiktok", "partition": 0, "start_offset": 44169, "end_offset": 45796 },
    { "topic": "raw-youtube", "partition": 0, "start_offset": 63836, "end_offset": 65298 }
  ]
}
```

**Output** khi đang tắt, run thật trên prod 11:00 ngày 15/12/2026:

```json
{ "items_selected": 0, "images_read": 0, "images_cached": 0 }
```

**Vì sao tắt:**

- **Lợi ích nhỏ.** Bỏ OCR thì điểm phát hiện trend giảm từ 76,19% xuống 73,81%, đo trên 14 nhãn với thuật toán gom cụm trước đây ([số đo](../../../experiments/lab/reports/v08-content/REPORT.md)).
- **Tốn thêm** công tải ảnh, chỗ lưu và GPU.
- **Đề cương không yêu cầu.**

**Đổi lại:** bài chỉ có chữ trong ảnh, gần như không có caption, sẽ bị loại ở bước 4 vì quá ngắn.

**Muốn bật lại:** cho scraper tải ảnh trước, rồi đặt `OCR_PROVIDER`.

**Hội đồng có thể hỏi: ảnh và video chứa nhiều thông tin, sao bỏ qua?** Hệ thống vẫn có tiêu đề, caption và hashtag, đủ để nhận ra một chuyện. Phần ảnh đã làm và đo, lợi ích chưa đáng chi phí.

## Code

- [extract_ocr.py](../../../apps/processor/src/trend_processor/steps/extract_ocr.py)

---

**Tiếp theo:** [Bước 4. Làm sạch và ghép văn bản](04-build-documents.md)
