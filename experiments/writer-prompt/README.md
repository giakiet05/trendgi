# Thử sửa prompt viết topic

Bước 4 của [plan v0.9.24](../../docs/v0.9.24-plan.md), mục "Sửa prompt viết". Tiêu chí dưới đây được commit **trước** khi xem nội dung topic và trước khi gọi model, không đổi sau khi thấy kết quả.

**Câu hỏi:** thêm hai ý vào prompt viết lần đầu có làm `subject` bớt sai và tên bớt hẹp không, mà không làm tên quá rộng?

1. `subject` chỉ ghi tên, không kèm chức vụ, danh hiệu hay địa chỉ hành chính, trừ khi thiếu thì không biết là ai.
2. `name` và `matter` đặt theo cả chuyện, không theo diễn biến mới nhất.

Prompt mới nằm ở [prompt.py](prompt.py): ba lần thay chuỗi trên prompt đang chạy, không đổi gì khác. Không sửa file nào trong `apps/`.

## Data

20 topic của chuỗi backtest `overhaul3-prod`:

- **10 topic đã dùng** trong [decision-models](../decision-models/REPORT.md), chọn lại bằng đúng luật cũ. Chỉ để tham khảo, vì hai ý sửa được nghĩ ra sau khi đọc chúng.
- **10 topic chưa xem**, dùng để kết luận. Luật bốc: lấy các topic chưa bị gỡ, trừ 10 topic trên, xếp theo SHA-256 của `writer-prompt:<topic id>`, lấy từ đầu; bỏ qua topic có tên trùng với topic đã lấy.

**Input là lần viết đầu thật.** Dựng lại từ run topic ra đời: bài đại diện, bài mới, bài ngẫu nhiên (tổng 18) và bình luận, không có diễn biến đã ghi. Script tính lại khóa cache của pipeline từ input này và dừng nếu lab không có câu trả lời đã lưu với đúng khóa đó, nên input giống từng byte với cái Gemma từng nhận.

## Gọi model

- `deepseek/deepseek-v4.1-flash:free` trên Sandbase, `reasoning_effort: none`, JSON theo schema, không gửi temperature (giống pipeline). Script từ chối mọi model không có đuôi `:free`.
- Mỗi topic, mỗi prompt viết **hai lượt**. **Lượt 1 dùng để kết luận.** Lượt 2 chỉ để xem kết quả dao động bao nhiêu khi gọi lại y hệt.
- Tối đa 2 luồng, mỗi câu gọi lại tối đa 6 lần khi gặp lỗi máy chủ. Câu trả lời JSON hỏng thì giữ nguyên và tính là hỏng, không hỏi lại.

## Cách chấm

Mỗi topic có bốn bản viết (cũ/mới, lượt 1/2) được trộn thứ tự và đặt tên A–D. Người chấm (Claude) đọc 18 bài nguồn rồi chấm cả bốn, ghi vào `grades.json` và commit trước khi mở bảng ánh xạ. Mỗi bản có các cột:

- **`subject_wrong`**: `subject` có chi tiết trái với bài nguồn, hoặc không có trong bài và không phải tên đầy đủ hiển nhiên của đúng đối tượng đó.
- **`matter_wrong`**: như trên, cho `matter`.
- **`subject_extra`**: `subject` có chức vụ, danh hiệu hay địa chỉ hành chính mà bỏ đi vẫn biết là ai.
- **`missed`**: số thứ tự các bài đúng chuyện nằm ngoài phạm vi của `name`. Bài đúng chuyện là bài nói về cùng sự việc, vụ, sản phẩm, chương trình hay giải đấu mà phần lớn 18 bài nói tới.
- **`one_step`**: `name` chỉ là một bước, một kết quả hay một mốc của chuyện lớn hơn mà chính các bài nguồn có nhắc, nên bước kế tiếp của cùng chuyện sẽ không khớp tên.
- **`broad`**: `name` không cho biết là sự việc nào, nên một sự việc khác của cùng đối tượng trong cùng tháng cũng khớp.
- **`matter_one_step`**: như `one_step`, cho `matter`.

**Tên hẹp** = `one_step`, hoặc `missed` từ 3 bài trở lên. `matter` hẹp được báo riêng, không tính vào điều kiện đạt.

## Đạt khi

Trên 10 topic chưa xem, lượt 1:

1. Prompt mới không có `subject` nào sai.
2. Số tên hẹp của prompt mới tối đa bằng một nửa của prompt cũ.

**Không đủ để kết luận** ý 2 nếu prompt cũ chỉ có từ 2 tên hẹp trở xuống: khi đó giảm một nửa chỉ là đổi một topic.

Nếu prompt mới có nhiều tên quá rộng hơn prompt cũ từ 2 trở lên thì không đề nghị đưa vào nguyên như vậy, dù hai ý trên đạt.

## Chạy lại

File `set.json`, thư mục `answers/` và phiếu chấm có nguyên văn bài cào nên nằm ngoài repo (`$WORK`).

```bash
docker exec -i overhaul-processor-1 python - < export_set.py > "$WORK/set.json"
```

```bash
SANDBASE_API_KEY=... python3 run_writer.py "$WORK/set.json" "$WORK/answers"
```

```bash
python3 score.py sheet "$WORK/set.json" "$WORK/answers" "$WORK/sheets"
```

```bash
python3 score.py report "$WORK/set.json" "$WORK/answers" results
```

```bash
python3 test_writer_prompt.py
```
