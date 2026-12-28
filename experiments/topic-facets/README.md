# Thử chia mảng nội dung trong topic lớn

Đợt 1b của v0.9.29. Viết ngày 28/12/2026, **trước khi gọi LLM**.

**Câu hỏi:** với một topic lớn, LLM có chia được thành vài mảng dễ hiểu, đặt tên không dính giai đoạn, và xếp đúng bài vào mảng không?

## Cách làm

1. DeepSeek V4.1 Flash (bản free) đọc 80 bài lấy ngẫu nhiên, đề xuất tối đa 8 mảng, hoặc không có mảng nào.
2. Jev 1.16 xếp từng bài, 20 bài một lượt: vào một mảng, "Khác" (đúng topic nhưng không thuộc mảng nào), hoặc "Lạc đề" (không nói về topic).
3. "Khác" trên 20% thì hỏi thêm mảng một lần, rồi xếp lại riêng nhóm "Khác". Mảng cũ giữ nguyên.

## Data

| Vai trò | Topic | Nguồn |
|---|---|---|
| Chỉnh câu chữ | Giáng sinh 2026 (gồm cả Ẩm thực Giáng sinh), 1.405 bài | Prod |
| Chỉnh câu chữ | Ngoại hạng Anh 2026/27, 318 bài | Prod |
| Chấm, chạy một lần | Đại hội Thể thao toàn quốc 2026, tối đa 1.500 bài | Backtest `v0924-prod` |
| Đối chứng, chạy một lần | Vài topic chỉ có một chuyện, từ 400 bài | Backtest `v0924-prod` |

## Đạt khi

1. Đọc tay 100 bài: từ 85 bài đúng mảng. Người chấm ghi nhãn trước, rồi mới xem câu trả lời của Jev. 40 bài Giáng sinh, 20 bài Ngoại hạng Anh, 40 bài Đại hội Thể thao.
2. "Khác" cộng "Lạc đề" tối đa 20% ở mỗi topic.
3. Không tên mảng nào dính giai đoạn, kết quả hay lời nhận định.

**Báo kèm, không có ngưỡng:** topic một chuyện có bị chia bừa không, tên mảng có đổi giữa ba lượt đề xuất không, số token mỗi bài.

## Giới hạn biết trước

Người chấm là Claude, cũng là người viết prompt. Hai trên ba topic được dùng để chỉnh câu chữ, chỉ Đại hội Thể thao là chưa xem trước.

## Lượt chấm lại (viết trước khi chạy)

Lượt đầu chưa đạt: 83/100 bài khớp nhãn đầu tiên của người chấm. Đại hội Thể thao cũng không còn kín, vì prompt đã sửa sau khi xem nó. Nên khóa lại prompt và chấm trên topic chưa ai xem.

- **Topic:** 26 topic còn lại từ 200 bài trong `v0924-prod`, trừ hai topic Giáng sinh. Mỗi topic lấy tối đa 400 bài.
- **Cách chọn mảng:** đề xuất ba lượt. Phải quá nửa số lượt nói đây là sự kiện. Code chọn danh sách có ít tên lỗi nhất (`pick.py`).
- **Chấm:** 100 bài lấy ngẫu nhiên từ các topic có mảng, chia đều. Ghi nhãn trước khi xem câu trả lời.
- **Đạt khi:** từ 85 bài khớp **nhãn đầu tiên**. "Khác" tối đa 20% số bài đúng chủ đề ở mỗi topic. Không tên mảng nào dính giai đoạn. Số bài khớp nhãn phụ chỉ báo kèm.
- **Báo kèm:** topic một chuyện nào bị chia nhầm, và tỷ lệ "Lạc đề". Lạc đề là lỗi gom cụm, không phải lỗi chia mảng.
- Chạy một lần, không sửa prompt sau đó.
