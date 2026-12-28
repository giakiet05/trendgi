# 11. Viết nội dung topic (`ANALYZE_TOPICS`)

**Tóm tắt.** Biến một nhóm bài thành thứ người đọc hiểu được: tên, tóm tắt, dòng thời gian, bài tiêu biểu, gợi ý hành động. Danh tính và tên chỉ viết **một lần rồi khóa**, phần còn lại được cập nhật khi bài thay đổi nhiều.

## 1. Vào và ra

| | |
|---|---|
| **Nhận** | Topic đã qua [bước 9](09-match-topics.md) và [bước 10](10-review-topics.md) |
| **Trả** | Nội dung hiển thị trên trang web, và từ khóa đề xuất cho scraper |
| **Ghi vào** | `topics`, `topic_analyses` (lịch sử), `keyword_proposals` |
| **LLM** | 4 lời gọi mỗi lần viết. Topic mới thêm 1 lời gọi soát |

## 2. Ví dụ thật

Topic U-17 World Cup ở run 06:00 ngày 15/12/2026:

| Phần | Nội dung | Thay đổi |
|---|---|---|
| Tên | FIFA U-17 World Cup 2026 | Khóa |
| Lĩnh vực | Thể thao | Khóa |
| Tóm tắt | U17 Ý vô địch FIFA U17 World Cup 2026 tại Qatar sau khi đánh bại U17 Tây Ban Nha 3-1 ở chung kết tối 13/12… | Viết lại |
| Diễn biến | 10/12: U17 Ý đánh bại U17 Pháp 3-0 ở bán kết | Chỉ nối thêm |
| Diễn biến | 13/12: U17 Ý thắng U17 Tây Ban Nha 3-1 trong trận chung kết | Chỉ nối thêm |
| Từ khóa | u17 ý vô địch world cup | Viết lại |

Cả run đó viết 16 topic, 38 topic dùng lại bản cũ.

## 3. Cách chạy

![Viết nội dung topic](images/11-analyze-topics.png)

- **Ô 2.** "Đổi nhiều" là số bài chung với lần viết trước dưới 70% tổng số bài của hai lần gộp lại. Đổi model hay prompt cũng viết lại.
- **Ô 3A và 3B.** Khuôn trả lời của lần cập nhật không có ô tên và danh tính, nên LLM không sửa được dù muốn.
- **Ô 3, đọc bài nào.** 3 bài gần tâm và tối đa 15 bài **chưa từng đọc**. Bài đã đọc chỉ dùng cho tóm tắt, để không kể lại chuyện cũ.
- **Ô 5.** Code đưa 10 bài nhiều tương tác nhất của mỗi nền tảng, LLM bỏ bài lạc đề và bài trùng nội dung.

**Danh tính gốc** gồm đối tượng ("FIFA U-17 World Cup 2026") và một câu mô tả sự việc. Bước 9 và 10 luôn so với danh tính này, nên topic không trôi dần sang chuyện khác.

Prompt đặt danh tính theo luật và 17 ví dụ:

- **Một sự kiện có tên chỉ có một topic.** Bài chỉ nói về một môn hay một trận thì topic vẫn là cả giải.
- **Không chứa giai đoạn,** như khai mạc, bán kết, bị khởi tố, vô địch.
- **Giữ năm hoặc mùa,** như "Giáng sinh 2026", để phân biệt với lần khác.
- **Không rộng hơn một chuyện.** Một người hay một công ty không phải là chuyện.

**Người dùng sửa diễn biến** thì bản sửa được lưu riêng. Mọi trang đều hiện bản đã sửa, và máy không ghi đè.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh được |
|---|---|---|
| 70% | Bài chung dưới mức này thì viết lại | Biến môi trường |
| 3 câu, khoảng 70 từ | Độ dài tóm tắt | Không, nằm trong prompt |
| 5 ý mỗi ngày | Tối đa cho dòng thời gian. Đủ rồi thì chỉ bước ngoặt mới vào được | Không |
| 2 lần | Số lần viết lại tối đa | Không |
| 3 bài mỗi nền tảng | Bài tiêu biểu | Không |

## 5. Vì sao làm vậy

- **Khóa tên và danh tính.** Để LLM viết lại mỗi lần thì tên đổi liên tục, và không còn mốc cố định để so.
- **Phải lọc diễn biến.** Trong backtest chưa có bước lọc, trận Tây Ban Nha thắng Argentina bị ghi hai lần cùng ngày bằng hai câu khác nhau. Có lọc thì còn nhiều nhất 1 ý lặp mỗi topic ([số đo](../../../experiments/event-filter/REPORT.md)).
- **Không lấy thẳng bài nhiều tương tác nhất.** Ở topic U-17, 3 bài YouTube đầu bảng đều nói về đội tuyển Việt Nam ([số đo](../../../experiments/representative-posts/REPORT.md)).
- **Tách lời gọi viết và lời gọi chấm.** Viết thì cần chữ, chấm thì cần xác suất. Mỗi loại dùng model riêng.

## 6. Giới hạn

- **Danh tính viết hẹp thì hẹp mãi.** Trong backtest cuối, danh tính của topic U-17 nhắc "giai đoạn loại trực tiếp", vì lúc topic ra đời giải đã tới tứ kết. Prompt mới giảm tên dính giai đoạn từ 31 xuống 2 trên 68 topic, nhưng chưa hết hẳn ([số đo](../../../experiments/topic-identity-prompt/REPORT.md)).
- **Prompt mới chỉ áp cho topic tạo từ v0.9.28.** Nó mới được thử riêng, chưa chạy lại backtest để xem bước nối và gộp đổi ra sao.
- **LLM có lúc chen câu tiếng Anh.** Từ v0.9.28, code cắt những câu đó. Lỗi viết khác thì người quản trị sửa hoặc xóa được.
- **Cảm xúc và rủi ro chưa đo độ chính xác,** nên web chỉ hiện nhãn và ghi rõ do AI đánh giá.
- Tắt LLM thì topic chỉ có tên tạm, lấy từ bài gần tâm cụm nhất.

## 7. Hội đồng có thể hỏi

**LLM bịa thì sao?** Prompt chỉ cho dùng thông tin trong bài, và mỗi topic có bài tiêu biểu dẫn về bài gốc để người đọc tự kiểm. Topic rủi ro cao có thể đặt chờ người duyệt trước khi hiện công khai.

**Cảm xúc tính thế nào?** LLM đọc bài và bình luận mẫu rồi chọn tích cực, trung lập hoặc tiêu cực cho cả topic. Đây không phải tỉ lệ phần trăm số bài.

**Từ khóa để làm gì?** Đưa lại cho scraper tìm thêm bài về đúng chuyện đó. Từ khóa phải được duyệt trước khi chạy.

## Code

- [analyze_topics.py](../../../apps/processor/src/trend_processor/steps/analyze_topics.py)
- [topic_writer.py](../../../apps/processor/src/trend_processor/processing/topic_writer.py): prompt viết
- [event_filter.py](../../../apps/processor/src/trend_processor/processing/event_filter.py): lọc diễn biến
- [post_picker.py](../../../apps/processor/src/trend_processor/processing/post_picker.py): chọn bài tiêu biểu
