# Thử nối cụm với khóa mềm và tên đã gộp

Đợt 3 của v0.9.29. Viết ngày 28/12/2026, **trước khi gọi LLM**.

**Câu hỏi:** với đúng code của đợt 2, cụm của một sự kiện đã có topic có về topic đó không, mà không nuốt chuyện mới?

## Thử cái gì

Prompt, câu hỏi và luật quyết định lấy thẳng từ source (`cluster_judge.py`, `matching.py`), không chép lại. Ba thứ khác với lần đo ở đợt 1:

- Topic mang tên của bên rộng hơn sau khi gộp.
- Topic có thêm dòng "Also covers" với tên các topic đã gộp vào nó.
- Khóa mềm: từ 50% số bài và xác suất từ 0,4.

## Data

Backtest `v0924-prod`, tên topic viết lại bằng `topic-writer-v7`, cùng các cụm của lần thử merge-memory và đợt 1.

| Nhóm | Số cụm | Dùng để |
|---|---:|---|
| Từng đẻ ra topic trùng | 80 | Chấm |
| Từng sinh topic đứng riêng tới cuối chuỗi | 70 | Chấm |
| Từng nối đúng | 80 | Canh, không có ngưỡng |
| Từng bị loại vì không phải một chuyện | 80 | Canh, không có ngưỡng |
| Khóa mềm nối vào topic mà nhãn cũ ghi là sai hoặc chưa rõ, chuỗi `overhaul3-*` | 8 | Chạy lại, gồm ba ca từng nối sai (Vũ Linh 1, Quán Nhà Haha 2). Dùng tên cũ của topic |

## Đạt khi

1. Từ **64/80** cụm trùng về đúng topic. Đúng là topic mà backtest đã gộp nó vào.
2. Nối nhầm tối đa **3/70** cụm chuyện mới. Cụm nào được nối thì đọc tên và bài mẫu, chấm theo 10 luật: cùng sự kiện hoặc là một phần của sự kiện thì không tính là nhầm.

## Giới hạn biết trước

- Ghép câu trả lời đã lưu của đợt 1 với khóa mềm thì ra đúng 64/80, nên tiêu chí 1 không còn là phép thử kín. Phần chưa biết là tên bên rộng và dòng "Also covers" làm số này lên hay xuống.
- Chấm từng cụm rời, không phát lại dây chuyền qua nhiều run. Các lần gộp thêm do luật gộp mới cũng không được mô phỏng.
- Người chấm là Claude, cũng là người viết prompt và luật.

## Phần hai: prompt tóm tắt mảng

Viết ngày 28/12/2026, sau khi có kết quả nối cụm và **trước khi gọi LLM cho phần này**.

Đợt 1b mới thử chia mảng và xếp bài. Prompt `facet-writer-v1` chưa từng chạy với LLM thật.

- **Data:** 12 topic đã chia mảng ở đợt 1b. Lấy mọi mảng từ 10 bài. Bài đưa vào chọn đúng như code: 5 bài mới nhất và 5 bài nhiều tương tác nhất trong ngày cuối.
- **Cách chấm:** đọc từng tóm tắt cạnh đúng các bài mà LLM đã đọc.

Đạt khi:

1. Tối đa **5%** tóm tắt có chi tiết không nằm trong bài, hoặc sai với bài.
2. Từ **85%** tóm tắt nói được một chuyện cụ thể, không phải câu chung chung.
3. Không mảng nào bị bỏ sót, không tóm tắt nào nhắc tới bài đăng hay mạng xã hội.

Bài bị xếp nhầm mảng là lỗi của bước xếp, đã đo ở đợt 1b. Tóm tắt viết theo bài nhầm đó thì ghi riêng.

### Lần hai, prompt `facet-writer-v2`

Viết trước khi gọi LLM lần hai. Lần đầu không đạt: 6/43 tóm tắt có chi tiết sai người hoặc không có trong bài, 1 tóm tắt nhắc tới việc được chia sẻ. Nguyên nhân: model nhồi vài chuyện vào một câu, và bài đưa vào không có ngày.

- **Sửa:** mỗi tóm tắt chỉ kể một chuyện, mỗi bài có ngày đăng. Tiêu chí giữ nguyên.
- **Chấm trên bài chưa đọc:** cùng 10 topic nhưng cắt tại ngày 08/12, nên bài đưa vào khác lần đầu. Chạy lại cả ngày cuối để so, nhưng không lấy làm kết luận.
