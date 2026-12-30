# 11. Viết nội dung topic (`ANALYZE_TOPICS`)

> **Bước 11 viết tên, tóm tắt, dòng thời gian và gợi ý cho topic, để người đọc hiểu chuyện gì đang xảy ra mà không phải đọc từng bài.**

**Tóm tắt.** Biến một nhóm bài thành thứ người đọc hiểu được: tên, tóm tắt, dòng thời gian, bài tiêu biểu, gợi ý hành động. Tên chỉ đặt **một lần rồi khóa**, phần còn lại được cập nhật khi bài thay đổi nhiều. Cuối bước, topic trùng tên được gộp và sự kiện lớn được chia mảng.

## 1. Input, output

| | |
|---|---|
| **Input** | Topic đã qua [bước 9](09-match-topics.md) và [bước 10](10-review-topics.md) |
| **Output** | Nội dung hiển thị trên trang web, và từ khóa đề xuất cho scraper |
| **Ghi vào** | `topics`, `topic_analyses` (lịch sử), `topic_checks`, `topic_assignments` (bài thuộc mảng nào), `keyword_proposals` |
| **LLM** | Ít nhất 4 lời gọi mỗi lần viết. Topic mới, topic trùng tên và mảng có thêm lời gọi riêng |

### JSON mẫu

**Input**, topic đã có danh tính và các bài chọn cho LLM đọc:

```json
{
  "topic_id": "7b19fc0f…",
  "name": "FIFA U-17 World Cup 2026",
  "member_count": 345,
  "reason": "members changed",
  "posts": ["3 bài gần tâm", "tối đa 15 bài chưa từng đọc"]
}
```

**Output 1**, nội dung ghi vào `topics` và `topic_analyses`, đã lược bớt:

```json
{
  "topic_id": "7b19fc0f…",
  "summary": "U17 Ý vô địch FIFA U17 World Cup 2026 tại Qatar sau khi đánh bại U17 Tây Ban Nha 3-1 ở chung kết tối 13/12…",
  "new_events": [
    { "date": "2026-12-13", "text": "U17 Senegal thắng U17 Pháp 1-0 ở trận tranh hạng ba, bàn thắng ở phút 50.", "major": true }
  ],
  "search_queries": ["u17 ý vô địch world cup", "chung kết u17 ý tây ban nha", "senegal hạng ba u17"],
  "entities": ["U17 Ý", "U17 Tây Ban Nha", "U17 Senegal"],
  "selected_posts": [
    { "document_id": "1b485d05…", "source": "youtube", "display_title": "U17 Ý lần đầu vô địch World Cup sau khi hạ Tây Ban Nha 3-1" }
  ],
  "marketing": {
    "stance": "RIDE",
    "actions": ["Đăng bài tổng kết ngắn nhắc Italia lần đầu vô địch và Senegal hạng ba, kèm hình ảnh trận chung kết tại Qatar."]
  },
  "social_management": {
    "stance": "WATCH",
    "actions": ["Kiểm chứng thông tin về đề xuất luật đặc biệt của HLV Ranieri trước khi chia sẻ lại."]
  },
  "sentiment": "POSITIVE",
  "risk": "LOW"
}
```

**Output 2**, một từ khóa đề xuất trong `keyword_proposals`:

```json
{ "topic_id": "7b19fc0f…", "query": "u17 ý vô địch world cup", "status": "PENDING" }
```

**Output 3**, một mảng nội dung, nằm trong `topics.facets`. Mẫu từ topic "Triển lãm Quốc phòng quốc tế Việt Nam 2026", backtest v0.9.30:

```json
{
  "name": "Trình diễn và duyệt đội",
  "summary": "19 UAV Viettel mang cờ Tổ quốc bay trình diễn trên bầu trời Gia Lâm tại Triển lãm Quốc phòng quốc tế Việt Nam 2026.",
  "size": 376,
  "share": 0.1351,
  "new_24h": 5
}
```

## 2. Ví dụ thật

Topic U-17 World Cup ở run 06:00 ngày 15/12/2026, trong backtest v0.9.24:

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
- **Ô 3B.** Khuôn trả lời của lần cập nhật không có ô tên và danh tính, nên LLM không sửa được dù muốn.
- **Ô 3, đọc bài nào.** 3 bài gần tâm và tối đa 15 bài **chưa từng đọc**. Bài đã đọc chỉ dùng cho tóm tắt, để không kể lại chuyện cũ.
- **Ô 5.** Xem [mô tả phải bao hết tên](#mô-tả-phải-bao-hết-tên).
- **Ô 6.** Code đưa 10 bài nhiều tương tác nhất của mỗi nền tảng, LLM bỏ bài lạc đề và bài trùng nội dung.

### Danh tính gốc

Gồm đối tượng ("FIFA U-17 World Cup 2026") và một câu mô tả sự việc. Bước 9 và 10 so bài với hai thứ này, **không so với tên**, nên topic không trôi dần sang chuyện khác.

Prompt đặt danh tính theo luật và khoảng 20 ví dụ:

- **Một sự kiện có tên chỉ có một topic.** Bài chỉ nói về một môn hay một trận thì topic vẫn là cả giải.
- **Không chứa giai đoạn,** như khai mạc, bán kết, bị khởi tố, vô địch.
- **Giữ năm hoặc mùa,** như "Giáng sinh 2026", để phân biệt với lần khác.
- **Không rộng hơn một chuyện.** Một người hay một công ty không phải là chuyện.

### Mô tả phải bao hết tên

Tên là "Ngoại hạng Anh 2026/27" mà mô tả chỉ nói trận Man City gặp Chelsea, thì cụm về Manchester United không khớp và đẻ ra topic trùng. Vì vậy ngay khi đặt tên:

1. LLM chấm: mô tả có rộng bằng tên không?
2. Hẹp hơn thì LLM viết lại riêng phần mô tả. **Tên không đổi.**

Mô tả chỉ được viết lại ở hai lúc: khi topic vừa được đặt tên, và khi topic vừa nhận topic khác gộp vào.

### Gộp topic trùng tên

![Gộp topic trùng tên](images/11-same-names.png)

- **Ô 1 chỉ đọc tên,** nên một lời gọi so được cả danh sách. Nó cố tìm rộng, ô 3 mới quyết.
- **Ô 2.** Trùng nguyên tên thì gộp luôn. Có ca trùng nguyên tên mà LLM vẫn nói là khác, vì bị mô tả cũ quá hẹp đánh lừa.
- **Topic người dùng đã sửa tay** thì không gộp, chỉ ghi lại là nghi trùng.
- **Ba topic trùng nhau** thì gộp thẳng cả ba vào một, không gộp nối đuôi.

Ví dụ thật trong backtest v0.9.30: chuyến dự G20 của Việt Nam được gộp vào topic Hội nghị G20 ngay trong run nó sinh ra.

### Mảng nội dung

Topic lớn như Ngoại hạng Anh được chia thành mảng: Manchester United, Arsenal, Chelsea, Manchester City, các đội khác. Người đọc nhờ đó thấy được chuyện nào đang nóng bên trong.

![Chia mảng nội dung](images/11-facets.png)

- **Mảng không phải topic con.** Nó không có trend riêng, không xếp hạng, không ảnh hưởng tới nối hay gộp.
- **Ô 3.** Một vụ án hay một chuyến thăm là một chuyện, chia ra chỉ thêm rối.
- **Ô 4.** Bài đã xếp thì giữ nguyên, chỉ xếp bài mới.
- **Ô 7.** Mọi con số do code đếm. LLM chỉ đặt tên, xếp bài và viết tóm tắt.
- **Tên mảng khóa sau lần đặt đầu.** Mỗi lần hỏi LLM chia một kiểu, không khóa thì mảng đổi liên tục.

### Người dùng sửa diễn biến

Bản sửa được lưu riêng. Mọi trang đều hiện bản đã sửa, và máy không ghi đè.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh được |
|---|---|---|
| 70% | Bài chung dưới mức này thì viết lại | Biến môi trường |
| 3 câu, khoảng 70 từ | Độ dài tóm tắt | Không, nằm trong prompt |
| 5 ý mỗi ngày | Tối đa cho dòng thời gian. Đủ rồi thì chỉ bước ngoặt mới vào được | Không |
| 2 lần | Số lần viết lại tối đa | Không |
| 3 bài mỗi nền tảng | Bài tiêu biểu | Không |
| 0,70 | Mức chắc để gộp hai topic vì trùng tên | Có |
| 200 bài | Topic từ mức này mới được chia mảng | Có |
| 8 mảng, 20% | Số mảng tối đa, và mức "Khác" tối đa trước khi hỏi thêm mảng | Có |
| 10 bài | Mảng từ mức này mới có tóm tắt và hiện cho người đọc | Có |

## 5. Vì sao làm vậy

- **Khóa tên.** Để LLM viết lại mỗi lần thì tên đổi liên tục, và không còn mốc cố định để so.
- **Gộp trùng tên ngay trong run.** Chờ `REVIEW_TOPICS` ở run sau thì người đọc thấy hai topic cùng tên suốt 6 giờ. Backtest v0.9.30 gộp 10 topic theo cách này, đọc lại không lần nào sai, và cuối mỗi run không còn hai topic trùng tên ([số đo](../../../experiments/v0930-backtest/REPORT.md)).
- **Kiểm mô tả.** Sau khi thêm bước này, topic có mô tả hẹp hơn tên giảm từ 3 trên 78 còn 0 trên 74.
- **Phải lọc diễn biến.** Trong backtest chưa có bước lọc, trận Tây Ban Nha thắng Argentina bị ghi hai lần cùng ngày bằng hai câu khác nhau. Có lọc thì còn nhiều nhất 1 ý lặp mỗi topic ([số đo](../../../experiments/event-filter/REPORT.md)).
- **Không lấy thẳng bài nhiều tương tác nhất.** Ở topic U-17, 3 bài YouTube đầu bảng đều nói về đội tuyển Việt Nam ([số đo](../../../experiments/representative-posts/REPORT.md)).
- **Tách lời gọi viết và lời gọi chấm.** Viết thì cần chữ, chấm thì cần xác suất. Mỗi loại dùng model riêng.

## 6. Giới hạn

- **Tên đặt sai thì sai mãi,** tới khi người quản trị sửa. Bản thử cuối còn 2 tên lỗi trên 68 topic ([số đo](../../../experiments/one-event-one-topic/REPORT.md)). Topic có từ trước giữ tên cũ.
- **Gộp theo tên chỉ bắt được tên gợi ra nhau.** "Lời thề non sông" và "Kỷ niệm 80 năm Ngày Toàn quốc kháng chiến" thì không.
- **Xếp bài vào mảng chưa đạt mốc đặt ra.** Khớp nhãn chính của người chấm 83 và 79 trên 100 bài ở hai lượt, mốc là 85. Phần lệch chủ yếu là bài hợp cả hai mảng ([số đo](../../../experiments/topic-facets/REPORT.md)).
- **LLM có lúc chen câu tiếng Anh.** Từ v0.9.28, code cắt những câu đó. Lỗi viết khác thì người quản trị sửa hoặc xóa được.
- **Cảm xúc và rủi ro chưa đo độ chính xác,** nên web chỉ hiện nhãn và ghi rõ do AI đánh giá.
- Tắt LLM thì topic chỉ có tên tạm, lấy từ bài gần tâm cụm nhất.

## 7. Hội đồng có thể hỏi

**LLM bịa thì sao?** Prompt chỉ cho dùng thông tin trong bài, và mỗi topic có bài tiêu biểu dẫn về bài gốc để người đọc tự kiểm. Topic rủi ro cao có thể đặt chờ người duyệt trước khi hiện công khai.

**Tên khóa mà mô tả lại sửa được, có mâu thuẫn không?** Không. Tên là lời hứa với người đọc nên không đổi. Mô tả là thứ máy dùng để nhận bài, chỉ được nới cho rộng bằng tên, không được đổi sang chuyện khác.

**Cảm xúc tính thế nào?** LLM đọc bài và bình luận mẫu rồi chọn tích cực, trung lập hoặc tiêu cực cho cả topic. Đây không phải tỉ lệ phần trăm số bài.

**Từ khóa để làm gì?** Đưa lại cho scraper tìm thêm bài về đúng chuyện đó. Từ khóa phải được duyệt trước khi chạy, theo một trong hai cách:

- **Người quản trị duyệt** trên admin web.
- **Máy tự duyệt** sau mỗi run hoàn tất, nếu bật. Chỉ nhận từ khóa được LLM đồng ý và chấm từ 80 điểm (mặc định), điểm cao duyệt trước.

Mặc định, mỗi topic có tối đa 3 từ khóa đang chạy, cả hệ thống tối đa 30, mỗi từ khóa sống 24 giờ. Chạm trần 30 thì máy ngừng duyệt tới khi có chỗ trống. Các mức này chỉnh được trên trang đề xuất từ khóa.

## Code

- [analyze_topics.py](../../../apps/processor/src/trend_processor/steps/analyze_topics.py)
- [topic_writer.py](../../../apps/processor/src/trend_processor/processing/topic_writer.py): prompt viết
- [name_check.py](../../../apps/processor/src/trend_processor/steps/name_check.py): kiểm mô tả, gộp topic trùng tên
- [facets.py](../../../apps/processor/src/trend_processor/steps/facets.py): chia mảng nội dung
- [event_filter.py](../../../apps/processor/src/trend_processor/processing/event_filter.py): lọc diễn biến
- [auto_approve.go](../../../apps/server/internal/proposal/service/auto_approve.go): tự duyệt từ khóa
- [post_picker.py](../../../apps/processor/src/trend_processor/processing/post_picker.py): chọn bài tiêu biểu

---

**Tiếp theo:** [Bước 12. Mở trend](12-detect-trends.md)
