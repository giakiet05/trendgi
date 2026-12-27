# Lời gọi riêng để chọn bài viết tiêu biểu (27/12/2026)

**Kết luận: dùng được, còn hụt nhẹ một tiêu chí.** DeepSeek V4.1 Flash xem 10 bài đầu bảng của mỗi nền tảng rồi chọn tối đa 3 bài. Ở lần chấm cuối (148 bài) không thấy bài lạc đề, không nền tảng nào bị bỏ trống sai, nhưng 5,4% bài chỉ nhắc lại tin của bài khác cùng nền tảng, trên mức 5%. Bản chọn một bài mỗi nền tảng (lần 2) đạt đủ tiêu chí.

## Vì sao cần

Trước đây lời gọi viết nội dung chọn luôn bài tiêu biểu. 163/179 topic của bản xem thử bị lặp nền tảng dù còn nền tảng khác. Lấy thẳng bài nhiều tương tác nhất cũng không được, vì bài đó hay nói chuyện khác.

## Cách thử

- Dữ liệu: bản xem thử (kết quả backtest prod v0.9.24), topic có nội dung và từ 3 nền tảng trở lên.
- Ứng viên xếp theo số tương tác, báo chí không có số này nên xếp theo ngày đăng.
- Mỗi topic một lời gọi, Claude đọc tay từng bài được chọn và từng nền tảng bị bỏ trống.
- Lần 1: 12 topic, seed 42. Lần 2: 12 topic khác, seed 43, chưa đọc trong lúc sửa lời dặn.
- Tiêu chí ghi trong [plan v0.9.25](../../docs/v0.9.25-plan.md) trước khi chạy.

## Chọn một bài mỗi nền tảng (lần 1 và 2)

| Tiêu chí | Đạt khi | Lần 1 | Lần 2 |
|---|---|---|---|
| Lặp nền tảng hoặc sai nền tảng | 0 | 0 | 0 |
| Bài lệch chuyện | ≤ 5% | 0/36 | 2/50 (4%) |
| Bỏ trống dù có bài đúng trong ứng viên | ≤ 5% | khoảng 8/58 (14%) | 1/59 (1,7%) |

Sửa giữa hai lần:

- Bài về bất kỳ phần nào của câu chuyện đều tính, kể cả kết quả và phản ứng.
- 10 bài mỗi nền tảng thay vì 5. Ở topic Traphaco, 81/98 bài TikTok đúng chuyện nhưng cả 5 bài đầu đều nói chuyện khác.
- Mỗi bài cắt còn 200 ký tự thay vì 300, nên token chỉ tăng từ khoảng 2.900 lên 3.600 mỗi lời gọi.

Hai bài lệch đều thuộc topic NVIDIA giảm lương CEO: một bài về gói thưởng nhân viên, một bài về cổ phiếu giảm. Chỗ bỏ trống sai là báo chí ở topic Kim Jong-un thăm Trung Quốc.

## Chọn tối đa 3 bài mỗi nền tảng (lần 3 và 4)

Kiệt đổi sang tối đa 3 bài vì LLM đằng nào cũng đọc từng đó bài. Mỗi lần 12 topic chưa đọc (seed 44, 45), thêm tiêu chí về bài trùng tin.

| Tiêu chí | Đạt khi | Lần 3 | Lần 4 |
|---|---|---|---|
| Quá 3 bài hoặc sai nền tảng | 0 | 0 | 0 |
| Bài lạc đề | ≤ 5% | 2–4/120 (tối đa 3,3%) | 0/148 |
| Bỏ trống dù có bài đúng trong ứng viên | ≤ 5% | 0/59 | 0/60 |
| Chỉ nhắc lại tin của bài khác cùng nền tảng | ≤ 5% | khoảng 10/120 (8%) | khoảng 8/148 (5,4%) |

Giữa hai lần chỉ sửa một chỗ: dặn LLM so bài thứ hai và thứ ba với các bài đã lấy trước khi chọn.

Lần 4 có một tiêu đề sai số liệu: bài Facebook ghi Bitcoin thủng 51.000 USD, tiêu đề LLM đặt lại ghi 42.000 USD, là số của bài kế bên. Tiêu đề này chỉ hiện với bài không có tiêu đề gốc.

## Có cần đọc 10 bài không

Ở lần chạy bù một bài mỗi nền tảng (87 topic, 374 bài được chọn), 60 bài (16%) nằm từ hạng 6 trở xuống. Chỉ đọc 5 bài thì mất các bài này. Chưa thử 5 bài với lời dặn mới.

## Chạy bù

87 topic của bản xem thử, không lời gọi nào lỗi, 369.000 token vào và 41.000 token ra. Trong 46 topic đang công khai: 34 topic đủ 5 nền tảng, 9 topic có 4, 3 topic có 3; mỗi topic từ 7 đến 15 bài.

## Giới hạn

- Mỗi lần chỉ 12 topic, Claude đọc một mình, một lượt chạy. Thế nào là "trùng tin" có phần cảm tính, nên 5,4% là số gần đúng.
- Số bài đúng chuyện trong Traphaco đếm bằng từ khóa, không đọc hết.
- Nền tảng mà cả 10 bài đầu đều lạc đề thì vẫn trống, dù bài đúng có thể nằm sâu hơn.

## Chạy lại

`run_picks.py 1|2|3|4|fill <out.json>` trong image processor, cần `PROCESSOR_MONGODB_URI`, `PROCESSOR_MONGODB_DATABASE` và cấu hình LLM. `fill` ghi vào database đang trỏ tới, nên chỉ chạy trên bản sao. File kết quả chứa nguyên văn bài đăng nên không commit.
