# Phân tích topic

> Thiết kế ngày 23/12/2026, bổ sung tới 28/12/2026. **Đang chạy, bản v0.9.30.** Bước trong pipeline: `ANALYZE_TOPICS`, nằm sau [`REVIEW_TOPICS`](review-topics.md) và trước [`DETECT_TRENDS`](detect-trends.md). Bước này nhận luôn phần nội dung của `ANALYZE_TRENDS`, bước đó bị bỏ.

**Tóm tắt.** Bước 9 đã lo việc "cụm này có đáng thành topic không", nên bước này chỉ còn viết nội dung. Topic mới được đặt tên và lĩnh vực **một lần rồi khóa**; mô tả gốc chỉ được mở rộng cho bằng tên; về sau chỉ cập nhật nội dung. Mọi nội dung, kể cả diễn biến, cảm xúc và rủi ro, đều thuộc về topic; trend chỉ là số liệu tăng trưởng. Mỗi lần viết thường tốn 4 lời gọi LLM: viết, lọc diễn biến, chọn bài tiêu biểu, chấm cảm xúc và rủi ro. Topic mới thêm lời gọi soát, kiểm mô tả và so tên. Sự kiện lớn thêm lời gọi chia mảng.

## 1. Bước này làm gì

Biến một nhóm bài thành thứ người đọc hiểu được, và gợi ý từ khóa để lần thu thập sau tìm thêm bài.

## 2. Trước đại tu

![Luồng phân tích topic trước đại tu](images/topic-analysis-current.png)

- **Khi nào phân tích lại:** topic mới, có người yêu cầu, đổi model hoặc prompt, hoặc phần bài chung với lần phân tích gần nhất dưới 70% tổng số bài của hai lần gộp lại.
- **Đọc gì:** tối đa 18 bài gồm bài gần tâm, bài mới nhất và bài ngẫu nhiên, kèm từ khóa và số bài theo nguồn, kênh, ngày.
- **Tên:** LLM có thể đổi tên ở mỗi lần phân tích, tới khi topic có trend thì khóa.
- Đầu vào giống hệt lần trước thì lấy kết quả từ bộ nhớ đệm.

## 3. Điểm nghẽn

- **Chấm nhãn quá muộn.** Nhãn sự kiện / chủ đề chung / nhiễu có sau khi matching đã xong, nên không ngăn được topic lẫn lộn.
- **Danh tính trôi theo bài mới.** Tên và tóm tắt bị viết lại theo cụm của run, không có gì cố định để so topic.
- **Tốn LLM cho topic sẽ bị bỏ.** Topic nhiễu vẫn được viết tên và tóm tắt.
- **Chấm từ khóa tốn 2 lời gọi mỗi từ khóa.** Lời gọi thứ hai chỉ viết lý do, không ai đọc.
- **Nội dung bị chia đôi.** Bước 12 viết lại tóm tắt và ý chính cho trend, tốn thêm 2 lời gọi. Topic và trend cùng kể một chuyện nhưng có thể nói khác nhau.

Bước 12 trước đại tu:

![Luồng phân tích trend trước đại tu](images/trend-analysis-current.png)

## 4. Hướng mới (đã chốt)

![Luồng phân tích topic mới](images/topic-analysis-proposed.png)

Prompt, đầu vào và đầu ra mẫu: [llm-calls.md](llm-calls.md), lời gọi 2, 3, 4, 5, 7 và 8.

Ba phần thêm ngày 28/12/2026: [mô tả bao hết tên](#mô-tả-bao-hết-tên), [gộp topic trùng tên](#gộp-topic-trùng-tên), [mảng nội dung](#mảng-nội-dung).

Bốn phần thêm ngày 27/12/2026: [chỉ đọc bài chưa đọc](#đọc-bài-nào), [lọc diễn biến](#lọc-diễn-biến-và-viết-lại), [chọn bài tiêu biểu](#bài-tiêu-biểu), [người dùng sửa diễn biến](#người-dùng-sửa-diễn-biến).

### Danh tính gốc

| Trường | Nội dung | Ví dụ |
|---|---|---|
| Đối tượng chính (`subject`) | Người, tổ chức, giải đấu, sản phẩm | FIFA U17 World Cup 2026 |
| Sự việc chính (`matter`) | Một câu trung tính, vẫn đúng khi có diễn biến mới | Giải bóng đá U17 thế giới năm 2026 tại Qatar, gồm các trận đấu, kết quả và danh hiệu |
| Bài neo | Vài bài tiêu biểu lúc topic ra đời, do code chọn | |

LLM viết hai trường đầu ở lần phân tích đầu tiên. Từ đó `subject` không đổi, còn `matter` chỉ được [mở rộng cho bằng tên](#mô-tả-bao-hết-tên). Viết trung tính để tin đồn, xác nhận hay bác bỏ đều khớp cùng một topic.

### Mô tả bao hết tên

Thêm ở v0.9.30 ([ADR-0062](../adr/0062-merge-same-names-and-widen-matter.md)). Bước 9 và 10 so bài với `matter`, không so với tên. Ở backtest v0.9.29, topic "Ngoại hạng Anh 2026/27" có mô tả chỉ nói trận Man City gặp Chelsea, nên cụm Manchester United bị coi là chuyện khác và đẻ topic trùng tên.

1. **LLM chấm** mô tả có rộng bằng tên không. Từ 0,50 là đủ.
2. **Hẹp hơn thì LLM viết lại riêng `matter`.** Tên và đối tượng giữ nguyên. Mô tả mới nêu một năm chưa có trong tên hay danh tính cũ thì bỏ.
3. **Chấm lại một lần.** Vẫn hẹp thì giữ bản mới và ghi cảnh báo.

Chạy ở hai lúc: topic vừa được đặt tên, trước khi lưu; và topic vừa nhận topic khác vì trùng tên, khi đó so với tên của nó cộng các tên vừa gộp. Lời gọi lỗi thì giữ mô tả cũ.

### Gộp topic trùng tên

![Gộp topic trùng tên](../how-it-works/pipeline/images/11-same-names.png)

Thêm ở v0.9.30. Chạy khi run có topic mới, sau khi topic mới đã được [soát](review-topics.md#phần-a-gỡ-topic-sai).

- **So với ai:** topic có danh tính, chưa bị gỡ, có cụm trong 7 ngày và cùng mô hình embedding. Chỉ xét cặp có ít nhất một topic chưa từng được so tên.
- **Trùng nguyên tên** (bỏ qua hoa thường và khoảng trắng) thì gộp luôn, kể cả khi lời gọi tìm bị lỗi.
- **Tên gần giống** thì hỏi cùng bốn đáp án của [phần B](review-topics.md#phần-b-gộp-topic-trùng), chắc từ 0,70 mới gộp.
- **Nhiều topic trùng nhau** thì gộp thẳng vào một topic.
- **Có topic người dùng đã sửa tay** thì không gộp, ghi `HELD`.
- **Lời gọi lỗi** thì run sau so lại.

Mọi cặp đều ghi vào `topic_checks` với `kind = NAME`, khôi phục được như mọi lần gộp khác. Khôi phục thì mô tả cũng về bản trước.

### Mảng nội dung

![Chia mảng nội dung](../how-it-works/pipeline/images/11-facets.png)

Thêm ở v0.9.29 ([ADR-0061](../adr/0061-facets-inside-topics.md)). Chỉ dành cho sự kiện có tên từ 200 bài.

- **Mảng nằm trong topic,** không phải topic con: không có trend, không xếp hạng, không tham gia nối hay gộp.
- **Tên và mô tả mảng khóa** sau lần đặt đầu, không nêu giai đoạn. Chỉ thêm mảng, không sửa mảng cũ.
- **Mỗi bài xếp một lần.** Bài không hợp mảng nào vào "Khác", bài sai chuyện vào "Lạc đề". Hai nhóm này đếm riêng.
- **Mọi con số do code đếm.** Tỉ lệ tính trên bài đúng chủ đề, không tính bài lạc đề.
- **Topic không có mảng** được hỏi lại khi số bài gấp đôi.

Số đo xếp bài: khớp nhãn chính 83 và 79 trên 100 ở hai lượt, dưới mốc 85, Kiệt đã xem và cho qua ([REPORT](../../experiments/topic-facets/REPORT.md)).

### Cái gì cố định, cái gì cập nhật

| Cố định từ lần đầu | Cập nhật khi bài đổi nhiều |
|---|---|
| Đối tượng chính, tên, lĩnh vực. Mô tả gốc chỉ được mở rộng | Tóm tắt, từ khóa tìm kiếm, nhân vật, bài tiêu biểu, gợi ý, cảm xúc, rủi ro |

Riêng **dòng thời gian diễn biến**, pipeline chỉ nối thêm, không sửa câu đã ghi. Chỉ người dùng sửa được.

**Khi nào viết lại:** số bài chung với lần viết trước dưới 70% tổng số bài của hai lần gộp lại, có người yêu cầu, hoặc đổi model hay prompt.

**Độ dài** (đổi ngày 24/12/2026, sau khi đọc trang public thấy dài và lặp):

| Phần | Luật |
|---|---|
| Tóm tắt | 3 câu, khoảng 70 từ, giữ con số quan trọng nhất. Không kể lại từng ngày |
| Ý chính | **Bỏ**, vì lặp lại tóm tắt và diễn biến |
| Diễn biến | Chỉ ghi việc đã xảy ra, không ghi nhận định chung. Tối đa 5 ý mỗi ngày, tính gộp mọi lần viết |
| Gợi ý hành động | Đúng 5 hành động cho mỗi nhóm: marketing và quản lý dư luận |

Khuôn đầu ra của lần cập nhật **không có** các trường cố định, nên LLM không sửa được chúng. Người dùng vẫn đổi tên và lĩnh vực bằng tay.

### Đọc bài nào

| Lời gọi | Bài được đọc |
|---|---|
| Viết | 3 bài gần tâm và tối đa 15 bài **chưa từng đọc** |
| Chấm cảm xúc, rủi ro, từ khóa | Tối đa 18 bài: gần tâm, mới nhất, ngẫu nhiên |
| Chọn bài tiêu biểu | 10 bài nhiều tương tác nhất của mỗi nền tảng |

- **Bài chưa đọc** lấy bài mới nhất của mỗi nền tảng trước, rồi mẫu ngẫu nhiên, ưu tiên bài đăng sau lần viết trước. Ít bài mới thì đọc ít.
- **Bài gần tâm đã đọc** được đánh dấu `background`: chỉ dùng cho tóm tắt, không sinh diễn biến mới. Nhờ vậy việc cũ không bị kể lại.

### Lọc diễn biến và viết lại

![Lọc diễn biến và viết lại](images/event-check-proposed.png)

LLM viết hay ghi lại việc cũ bằng câu khác, ghi nhận định chung, hoặc quên việc lớn nhất. Vì vậy mỗi bản viết được chấm một lần trước khi lưu.

| Câu hỏi | Chắc từ 70% thì |
|---|---|
| Ý này đã được kể chưa? | Bỏ ý đó |
| Ý này chỉ là nhận định? | Bỏ ý đó |
| Tóm tắt có nói việc lớn mà chưa ý nào ghi? | Viết lại |

- **Còn viết lại khi** lần viết đầu không có diễn biến nào, một nhóm thiếu đủ 5 hành động, hoặc danh tính ghi năm không có trong bài nào.
- **Viết lại tối đa 2 lần,** rồi lấy bản ít lỗi nhất. Sai năm nặng nhất, rồi tới thiếu việc lớn, cuối cùng là thiếu hành động.
- **Đủ 5 ý trong ngày** thì chỉ bước ngoặt mới vào được, thay ý phụ cũ nhất. Luật này do code chặn. Cả dòng thời gian giữ tối đa 60 ý.
- **Lời gọi lọc lỗi** thì giữ nguyên các ý, không mất bài viết.

Số đo: lọc xong còn 1,1–4,3% ý là nhận định, nhiều nhất 1 ý lặp mỗi topic ([REPORT](../../experiments/event-filter/REPORT.md)). Cả chuỗi viết, lọc, viết lại đạt 6/7 tiêu chí; còn 1 việc lớn bị sót ([REPORT](../../experiments/missing-main-event/REPORT.md)). Nhãn do AI gán, chưa có người kiểm lại.

### Bài tiêu biểu

![Chọn bài tiêu biểu](images/representative-posts-proposed.png)

Trước đây lời gọi viết chọn luôn bài tiêu biểu, nên hay lặp nền tảng. Lấy thẳng bài nhiều tương tác nhất cũng không được, vì bài đó hay nói chuyện khác. Giờ chia việc:

1. **Code** xếp bài của từng nền tảng theo tương tác, lấy 10 bài đầu. Báo không có số tương tác nên xếp theo giờ đăng.
2. **LLM** chọn tối đa 3 bài mỗi nền tảng nói đúng chuyện và không kể trùng nhau, kèm tiêu đề hiển thị.
3. **Code** kiểm lại: đúng nền tảng, không quá 3 bài. Nền tảng có bài nhiều tương tác nhất đứng trước.

Lời gọi lỗi thì giữ các bài đã chọn lần trước.

Số đo lần cuối trên 148 bài: không bài nào lạc đề, không nền tảng nào bị bỏ trống sai. 5,4% bài chỉ nhắc lại tin của bài khác, hơi quá mức 5% đã đặt ([REPORT](../../experiments/representative-posts/REPORT.md)).

### Người dùng sửa diễn biến

Trên trang admin, người dùng sửa, xóa hoặc hoàn tác từng diễn biến ([ADR-0059](../adr/0059-timeline-edits-apart-from-runs.md)).

- **Lưu riêng** ở `topics.event_edits`, bản gốc trong `events` giữ nguyên. Nếu sửa thẳng vào `events` thì run đang chạy sẽ ghi đè mất.
- **Ai cũng đọc bản đã sửa:** trang admin, trang public và LLM viết bài.
- **Không cho chuyện sai quay lại:** bước lọc được xem cả bản gốc của ý đã sửa hoặc xóa, để bỏ ý mới nói lại chuyện đó. LLM viết bài thì không thấy ý đã xóa.
- **Ý đã sửa không bị đẩy ra** khi ngày đã đủ 5 ý. Ý đã xóa không chiếm chỗ.
- Topic có diễn biến sửa tay được coi là người dùng đã quyết định, nên máy không gỡ và không gộp nữa.

Tóm tắt viết trước khi sửa có thể vẫn nhắc chuyện sai, tới khi topic được viết lại.

### Phần nhận từ bước 12

| Nội dung | Ai làm |
|---|---|
| Diễn biến chưa ghi, nhân vật | Lời gọi viết |
| Marketing nên tham gia không, quản lý dư luận cần can thiệp không, kèm lý do và đúng 5 hành động | Lời gọi viết, tự chọn luôn mức |
| Lý do rủi ro truyền thông, một câu | Lời gọi viết; mức rủi ro vẫn do lời gọi chấm |
| Bài tiêu biểu và tiêu đề | Lời gọi chọn bài |
| Cảm xúc chủ đạo, mức rủi ro | Lời gọi chấm, cùng lúc với từ khóa |
| Câu diễn biến mới nhất | Code lấy diễn biến có ngày gần nhất |

Topic chưa nóng vẫn có diễn biến. Topic có nhiều trend thì các trend dùng chung một dòng thời gian, lọc theo ngày.

**Phần trăm.** Mô hình trả xác suất cho cảm xúc và rủi ro. Đó là mức nghiêng về từng đáp án khi xét **cả topic**, không phải tỉ lệ bài, và chưa được đo độ chính xác. Vì vậy giao diện chỉ hiện nhãn, ví dụ "Chủ yếu tích cực", và ghi rõ do AI đánh giá.

### So với code trước đại tu

| Bỏ | Giữ | Thêm hoặc đổi |
|---|---|---|
| Câu "các bài cùng chủ đề không?" | Bỏ qua topic người dùng đã ẩn | Danh tính gốc |
| Câu "sự kiện / chủ đề chung / nhiễu?" | Mức 70% để phân tích lại | Tách lời gọi viết lần đầu và cập nhật |
| Gắn cờ topic, xóa nội dung của topic bị cờ | Cách chọn 18 bài cho lời gọi chấm | Lĩnh vực chuyển vào lời gọi viết |
| Luật đặt tên cho chủ đề chung và nhiễu | Bộ nhớ đệm, lịch sử phân tích | Chấm từ khóa gộp: 1 lời gọi mỗi topic |
| Khóa tên khi có trend | Điểm và 4 tiêu chí của từ khóa | Lọc tiếng nước ngoài chuyển lên đầu bước 9 |
| Lời gọi viết lý do từ khóa | | Lọc diễn biến, chọn bài tiêu biểu |
| Tóm tắt và ý chính riêng của trend | Dòng thời gian chỉ nối thêm | Nội dung của bước 12 chuyển về topic |
| Khóa câu chuyện của trend, kiểm tra và đóng trend vì lạc chuyện | Luật public: rủi ro cao thì chờ duyệt | Cảm xúc, rủi ro chấm cùng từ khóa |
| Phần trăm cảm xúc, rủi ro, độ tin cậy của gợi ý trên giao diện | Tối đa 30 bình luận làm đầu vào | Mức gợi ý do lời gọi viết tự chọn |

### Khi tắt LLM

Topic dùng tên tạm là tiêu đề của bài gần tâm cụm nhất, không có nội dung nào khác. Bật lại thì topic được phân tích như lần đầu.

### Số lời gọi LLM

Tính cho một topic có trend và 3 từ khóa, mỗi lần viết:

| | Trước đại tu | Thiết kế 23/12 | Đang chạy |
|---|---:|---:|---:|
| Viết nội dung | 4 | 1 | 1 |
| Lọc diễn biến | 0 | 0 | 1 |
| Chọn bài tiêu biểu | 0 | 0 | 1 |
| Chấm từ khóa, cảm xúc, rủi ro | 6 | 1 | 1 |
| **Tổng** | **10** | **2** | **4** |

- Topic mới thêm 1 lời gọi [soát](review-topics.md#phần-a-gỡ-topic-sai) và 1 lời gọi kiểm mô tả; mô tả hẹp thì thêm 2.
- Run có topic mới thêm 1 lời gọi tìm tên trùng, và 1 lời gọi cho mỗi cặp nghi trùng.
- Topic chia mảng thêm 3 lời gọi đề xuất ở lần đầu, 1 lời gọi cho mỗi 20 bài mới, và 1 lời gọi tóm tắt.
- Mỗi lần viết lại vì lỗi thêm 2 lời gọi: viết và lọc.
- Bản viết không có diễn biến mới thì không gọi lọc.
- Topic không phải viết lại thì thường không tốn lời gọi nào ở bước này.
- Đổi lại, `MATCH_TOPICS` tốn thêm 1 lời gọi cho mỗi cụm.

## 5. Phương án đã loại

| Phương án | Vì sao loại |
|---|---|
| Khóa tên khi có trend, như trước đại tu | Phải giữ cơ chế khóa riêng, và tên không đi cùng danh tính |
| Giữ lời gọi Decisions riêng cho lĩnh vực | Tốn một lời gọi cho một câu hỏi. Quay lại nếu bản gộp chấm kém hơn |
| Gộp từ khóa của mọi topic vào một lời gọi | Bài mẫu của các topic lẫn vào nhau, dễ chấm nhầm |
| Dịch prompt chấm sang tiếng Việt | Chưa có số đo cho thấy tốt hơn |
| Giữ bước 12, chỉ viết cho topic đang có trend | Diễn biến thuộc về topic, nóng hay chưa cũng có |
| Lấy thẳng bài nhiều tương tác nhất làm bài tiêu biểu | Bài đó hay nói chuyện khác. Ở topic U-17 World Cup, 3 bài YouTube đầu bảng đều nói về đội tuyển Việt Nam |
| Lời gọi chấm riêng cho mức gợi ý | Tốn thêm một lời gọi chỉ để có con số độ tin cậy |
| Model cảm xúc riêng chấm từng bài | Thêm một model và một bước, chưa có bộ nhãn để đo. Cảm xúc không ảnh hưởng tới việc tìm topic hay mở trend |

## 6. Đánh đổi và rủi ro

- **Tên khóa sớm có thể hẹp,** ví dụ "Vé concert BIGBANG". Từ v0.9.28, prompt có luật cụ thể kèm ví dụ. Bản v0.9.29 còn 2 tên lỗi trên 68 topic ([REPORT](../../experiments/one-event-one-topic/REPORT.md)).
- **Tên đặt sai ở lần đầu thì sai mãi,** tới khi người dùng sửa. Mô tả hẹp hơn tên thì tự sửa được, còn mô tả sang chuyện khác thì chỉ có bước [soát topic](review-topics.md) gỡ cả topic.
- **Mất xác suất của lĩnh vực.** Mốc hiện tại bằng Decisions là đúng 91,5% trên 141 topic ([REPORT](../../experiments/topic-domain/REPORT.md)).
- **Tóm tắt và diễn biến có thể chậm.** Có tình tiết lớn nhưng ít bài mới thì chưa đủ mức 70% để viết lại.
- **Lời gọi viết ôm nhiều việc,** chất lượng có thể giảm. Chọn bài tiêu biểu đã tách ra vì lý do này.
- **Viết đủ nội dung cho cả topic chưa nóng,** nên tốn thêm token đầu ra.

## 7. Ảnh hưởng tới phần khác

Các chỗ đã phải sửa cùng lúc, vì từng đọc nhãn cũ:

- **`EVALUATE_TRENDS` cũ:** chủ đề chung bị chặn mở trend hoặc làm trend kết thúc. Riêng luật mở trend cho sự kiện kéo dài **đòi nhãn phải là sự kiện**. Hai bước mới không đọc nhãn này nữa.
- **`ANALYZE_TRENDS`:** bỏ khỏi danh sách bước ở processor, server và dashboard.
- **Server, trang quản trị và trang public:** đọc nội dung từ topic thay vì trend; bỏ các phần trăm đã nêu. Luật giữ bài rủi ro cao chờ duyệt cũng đọc rủi ro của topic.
- **Server và trang public:** lọc topic nhiễu, hiển thị phân loại, và đọc lý do duyệt từ khóa.

## 8. Hai việc từng để ngỏ

| Việc | Cách đã làm |
|---|---|
| Topic có từ trước đại tu | Lưu trữ chỉ để xem, không nối và không viết lại ([ADR-0056](../adr/0056-topic-centred-pipeline.md)) |
| Topic tạo lúc tắt LLM | Chưa được xác nhận là một chuyện nên không được viết danh tính. LLM bật lại và xác nhận cụm của nó thì mới viết |

## 9. Việc phải thử trước khi code

> Danh sách lúc thiết kế, giữ làm hồ sơ. Kết quả ở [llm-calls.md](llm-calls.md#kết-quả-thử) và [goal-report.md](goal-report.md).

1. Thử prompt viết lần đầu trên các topic thật, gồm ca tin đồn Hậu Hoàng và ca BIGBANG: danh tính có trung tính không, tên có hẹp không.
2. So lĩnh vực của bản gộp với bộ 141 topic có nhãn.
3. So chấm từ khóa gộp với chấm từng từ khóa.
4. Đo lại lời gọi của bước 9 với danh tính gốc và bài neo.
5. So nội dung của lời gọi viết gộp với bản hiện tại trên cùng topic: có thiếu trường, sai diễn biến hay ghi trùng diễn biến cũ không.

**Đạt khi:**

- Danh tính của cùng một topic không đổi qua cả chuỗi run.
- Lĩnh vực đúng không thấp hơn 91,5%.
- Tắt LLM vẫn chạy hết pipeline.
