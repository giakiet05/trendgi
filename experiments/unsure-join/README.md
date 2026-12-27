# Đáp án lưng chừng ở lời gọi 1: dùng số bài chung thay vì tạo topic mới

Viết ngày 27/12/2026, **trước khi chấm**. Lý do thử: báo cáo `experiments/topic-questions` cho thấy đổi Gemma sang Jev làm mất khoảng 16% số lần nối cụm đúng, nhiều nhất ở chuyện hiến tạng của bộ 66k. Ở đó Jev chắc cụm chỉ nói một chuyện, nhưng chỉ cho 33% tới 68% là cùng topic cũ.

## Luật thử

Luật đang chạy: dưới 70% "cùng chuyện" thì coi như chuyện khác, cụm một chuyện thành topic mới.

Luật thử chỉ đổi đúng một trường hợp. Cụm được nối vào topic cũ khi có cả ba:

1. Jev chắc từ 70% cụm nói một chuyện.
2. Không topic nào được 70% "cùng chuyện", và topic chung nhiều bài nhất được **trên 30% và dưới 70%**, tức là không chắc theo cả hai chiều. 30% là phần còn lại của ngưỡng 70% đang có, không phải số mới.
3. Topic đó khớp luật số bài chung đang có sẵn (`overlap_match`, từ 70% số bài của cụm và 25% số bài của topic), là luật pipeline đã dùng khi LLM lỗi hoặc tắt.

Không thêm tham số, không đổi prompt, không gọi thêm LLM.

## Cách chấm

Dùng lại câu trả lời đã lưu của Jev và nhãn của `experiments/topic-questions` (659 cụm đã nối và 38 cụm từng thành topic mới). 0 đồng.

## Tiêu chí, đạt khi có cả bốn

1. Data prod: lấy lại ít nhất một phần ba số lần nối đúng mà Jev làm mất.
2. Bộ 66k: lấy lại ít nhất một nửa số run bị mất, cộng trên mọi chuyện.
3. Số cụm nối sai tăng tối đa 2, cộng cả hai bộ.
4. Không nối nhầm cụm nào trong 38 cụm từng thành topic mới vào topic có nhãn khác chuyện.

Không đạt thì giữ nguyên luật đang chạy, không thử biến thể khác.

## Giới hạn biết trước

- Luật được nghĩ ra sau khi đã thấy đáp án của Jev trên chính hai bộ này, nên kết quả đẹp chưa chứng minh gì cho data mới.
- Chấm từng run riêng, không mô phỏng ảnh hưởng dây chuyền sang run sau.
