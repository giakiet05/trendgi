# Bật suy luận cho phần viết

Câu hỏi: DeepSeek V4.1 Flash viết đúng hơn khi suy luận ở mức `low` hoặc `medium` so với `none` không, và tốn thêm bao nhiêu?

Tiêu chí viết ngày 28/12/2026, trước khi chạy. Ba mức đọc đúng cùng một input, cùng prompt đang dùng. Chỉ khác `reasoning_effort` và trần token ra (12.000 thay vì 4.000, để suy luận không làm cụt câu trả lời).

## Tóm tắt mảng: 114 mảng của 10 topic, 39 lời gọi mỗi mức

Mỗi mảng hiện ba bản theo thứ tự trộn, không ghi mức suy luận, cạnh bài gốc.

1. Bản có chi tiết sai, hoặc không có trong bài gốc. Đây là số quyết định.
2. Bản không nói một chuyện cụ thể, hoặc có nhắc tới bài đăng.
3. Lời gọi hỏng hoặc thiếu mảng.

**Chọn bật** khi mức đó giảm ít nhất một nửa số bản sai so với `none`, giảm ít nhất 5 bản, và hai mục còn lại không tệ hơn quá 2 bản. Chọn `low`, trừ khi `medium` ít hơn `low` ít nhất 3 bản sai.

## Tên và tóm tắt topic mới: 24 topic

Mẫu nhỏ, chỉ để phát hiện nếu bật suy luận làm tên tệ đi. Đếm tên phạm luật 8 (dính giai đoạn, kết quả, nhận định) và chi tiết sai trong tóm tắt. Nếu mức định bật tệ hơn `none` từ 2 topic trở lên thì chưa bật.

## Chi phí

Token vào, token ra, token suy luận, thời gian mỗi lời gọi.
