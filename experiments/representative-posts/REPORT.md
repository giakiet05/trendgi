# Lời gọi riêng để chọn bài viết tiêu biểu (27/12/2026)

**Kết luận: đạt ở lần 2.** Cho DeepSeek V4.1 Flash xem 10 bài đầu bảng của mỗi nền tảng rồi chọn mỗi nền tảng một bài: không lặp nền tảng, 2/50 bài bị lệch chuyện, 1/59 nền tảng bị bỏ trống dù có bài đúng. Lần 1 (5 bài mỗi nền tảng, lời dặn chặt hơn) không đạt.

## Vì sao cần

Trước đây lời gọi viết nội dung chọn luôn bài tiêu biểu. 163/179 topic của bản xem thử bị lặp nền tảng dù còn nền tảng khác. Lấy thẳng bài nhiều tương tác nhất cũng không được, vì bài đó hay nói chuyện khác.

## Cách thử

- Dữ liệu: bản xem thử (kết quả backtest prod v0.9.24), topic có nội dung và từ 3 nền tảng trở lên.
- Ứng viên xếp theo số tương tác, báo chí không có số này nên xếp theo ngày đăng.
- Mỗi topic một lời gọi, Claude đọc tay từng bài được chọn và từng nền tảng bị bỏ trống.
- Lần 1: 12 topic, seed 42. Lần 2: 12 topic khác, seed 43, chưa đọc trong lúc sửa lời dặn.
- Tiêu chí ghi trong [plan v0.9.25](../../docs/v0.9.25-plan.md) trước khi chạy.

## Kết quả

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

## Chạy bù

87 topic của bản xem thử, không lời gọi nào lỗi, 350.000 token vào và 18.000 token ra. Trong 46 topic đang công khai: 36 topic đủ 5 nền tảng, 9 topic có 4, 1 topic có 3.

## Giới hạn

- Mỗi lần chỉ 12 topic, một người đọc, một lượt chạy. 4% nằm sát mức 5%.
- Số bài đúng chuyện trong Traphaco đếm bằng từ khóa, không đọc hết.
- Nền tảng mà cả 10 bài đầu đều lạc đề thì vẫn trống, dù bài đúng có thể nằm sâu hơn.

## Chạy lại

`run_picks.py trial|check|fill <out.json>` trong image processor, cần `PROCESSOR_MONGODB_URI`, `PROCESSOR_MONGODB_DATABASE` và cấu hình LLM. `fill` ghi vào database đang trỏ tới, nên chỉ chạy trên bản sao. File kết quả chứa nguyên văn bài đăng nên không commit.
