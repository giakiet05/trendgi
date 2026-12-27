# Jev 1.16 và Gemini Decision 2 chấm cụm; DeepSeek V4.1 Flash viết topic

Ngày chạy: 26/12/2026, trên Sandbase. Tiêu chí viết và commit trước khi gọi model (`5209524`), xem [README](README.md). Số đầy đủ: [results/report.json](results/report.json).

**Kết luận: chọn Jev 1.16 để chấm.** Gemini bị loại theo luật 1, và còn từ chối cả cụm khi có bài chạm bộ lọc nội dung. DeepSeek viết được, nhưng tên topic dài hơn và có một lỗi sự thật.

## Phần chấm

60 cụm có nhãn. Gemini không trả lời 3 cụm, nên bảng này tính trên 57 cụm chung.

| | Jev 1.16 | Gemini Decision 2 | Gemma 4 31B (đáp án cũ) |
|---|---:|---:|---:|
| M1. Đúng/sai từng bài, độ chính xác cân bằng (1.710 bài) | 94,8% | 95,4% | không đo |
| M2. "Một chuyện không?", số cụm sai trên 57 | **3** | 8 | 4 |
| M3. "Cùng topic cũ không?", số cặp sai trên 157 | 4 | 5 | 4 |
| Cụm không trả lời, trên 60 | **0** | 3 | 0 |
| Token vào, cả hai lời gọi | 413.480 | 386.114 | |
| Tiền theo giá niêm yết | **0,017 USD** | 0,039 USD | |
| Thời gian trung vị một lần gọi | 0,73 giây | 0,53 giây | |

**Áp luật đã viết trước:**

1. Gemini sai M2 nhiều hơn Gemma 4 cụm, đúng bằng ngưỡng loại.
2. Nếu bỏ qua luật 1 thì hai model chỉ chênh 0,6 điểm ở M1, dưới mức 3 điểm.
3. Khi đó chọn model rẻ hơn, vẫn là Jev.

**Gemini từ chối cả cụm.** 3 cụm về đề xuất cho trẻ em hiến tạng luôn trả HTTP 400, kể cả khi gọi lại. Hỏi từng bài thì chỉ 1–2 bài trong 30 bài gây lỗi; bỏ các bài đó ra thì chạy được. Đây có vẻ là bộ lọc nội dung của Google, dù thông báo lỗi không nói rõ. Tiêu chí viết trước không lường tới việc này nên nó không được tính vào luật chọn, nhưng dùng thật thì mất hẳn một chuyện lớn.

**Kiểu lời gọi 5 mới dùng được.** Tỷ lệ bài đúng chuyện mà Jev đếm ra lệch trung bình 3 điểm phần trăm so với nhãn. Điểm yếu: trong 6 topic đáng lẽ bị "theo dõi", Jev cho đạt 3 (Gemini cho đạt 1). Jev thiên về nhận nhầm bài lạc: 45 lần, so với 29 lần bỏ sót.

## Phần viết

DeepSeek V4.1 Flash bản miễn phí, `reasoning_effort: none`, 10 topic, nguyên prompt đang chạy.

- **JSON:** 10/10 hợp lệ, đạt tiêu chí. Không tốn token suy nghĩ, khoảng 1.600 token ra mỗi topic.
- **Tóm tắt:** nhiều chi tiết cụ thể hơn bản Gemma; các con số được kiểm (8,11%, 66.000 biên chế, 17 cơ sở, 12/12 phiếu) đều có trong bài nguồn.
- **Lỗi sự thật:** gọi cố nghệ sĩ Vũ Linh là "nghệ sĩ nhân dân" trong khi mọi bài nguồn ghi "Nghệ sĩ Ưu tú". Lỗi này nằm ở `subject`, trường bị khóa vĩnh viễn.
- **Tên topic:** dài và hẹp hơn, ví dụ "Fed tăng lãi suất lần thứ hai trong năm 2026" so với "Fed họp quyết định lãi suất tháng 12/2026". Tên và `matter` hẹp dễ sinh topic trùng.
- **Độ ổn định:** 42–64 giây mỗi topic; hai lần gặp lỗi máy chủ (503, 524), gọi lại thì được. Bản trả tiền chưa đo.

## Giới hạn

- 57 cụm chỉ thuộc 11 chuyện, lặp qua 8 run. 5 trong 8 cụm Gemini sai là cùng một topic iPhone Duo, nên khoảng cách ở M2 không chắc như con số.
- Nhãn do LLM và luật từ khóa gán, có thể sai ở bài mơ hồ.
- Đáp án Gemma lấy từ lần chạy cũ, mỗi câu một request; prompt và bài giống hệt.
- Input viết của DeepSeek có sẵn các diễn biến mà pipeline đã ghi từ những run trước. Lần viết đầu thật không có phần này, nên phần tóm tắt có thể trông tốt hơn thực tế.
- Chưa đo lời gọi 4 (cảm xúc, từ khóa) và 6 (so cặp).
- Chưa có cụm nào của data prod vì không có nhãn.

## Ước tính cho một đợt 28 run

Theo số token đo được: lời gọi 1 khoảng 4.140 cụm, lời gọi 5 khoảng 1.270 topic. Jev khoảng 0,9 USD, Gemini khoảng 1,8 USD, chưa gồm phần viết.
