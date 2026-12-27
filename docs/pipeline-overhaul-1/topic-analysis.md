# Phân tích topic

> 23/12/2026. **Đã chốt** luồng mới, đã code trên nhánh `refactor/pipeline-overhaul-1` (24/12/2026). Bước trong pipeline: `ANALYZE_TOPICS`, nằm sau `MATCH_TOPICS` và trước [`DETECT_TRENDS`](detect-trends.md). Bước này nhận luôn phần nội dung của `ANALYZE_TRENDS`, bước đó bị bỏ.

**Tóm tắt.** Bước 9 đã lo việc "cụm này có đáng thành topic không", nên bước này chỉ còn viết nội dung. Topic mới được viết danh tính gốc, tên và lĩnh vực **một lần rồi khóa cứng**; về sau chỉ cập nhật nội dung. Mọi nội dung, kể cả diễn biến, cảm xúc và rủi ro, đều thuộc về topic; trend chỉ là số liệu tăng trưởng. Mỗi topic cần viết lại tốn 2 lời gọi LLM: một để viết, một để chấm.

## 1. Bước này làm gì

Biến một nhóm bài thành thứ người đọc hiểu được, và gợi ý từ khóa để lần thu thập sau tìm thêm bài.

## 2. Đang chạy thế nào

![Luồng phân tích topic hiện tại](images/topic-analysis-current.png)

- **Khi nào phân tích lại:** topic mới, có người yêu cầu, đổi model hoặc prompt, hoặc phần bài chung với lần phân tích gần nhất dưới 70% tổng số bài của hai lần gộp lại.
- **Đọc gì:** 3 bài gần tâm (được đọc lại, chỉ cho tóm tắt) và tối đa 15 bài **chưa từng đọc** (cho diễn biến): bài mới nhất mỗi nền tảng, rồi mẫu ngẫu nhiên trong bài đăng sau lần viết trước. Ít bài mới thì đọc ít. Lời gọi chấm vẫn đọc 18 bài như trước, kèm từ khóa và số bài theo nguồn, kênh, ngày.
- **Tên:** LLM có thể đổi tên ở mỗi lần phân tích, tới khi topic có trend thì khóa.
- Đầu vào giống hệt lần trước thì lấy kết quả từ bộ nhớ đệm.

## 3. Điểm nghẽn

- **Chấm nhãn quá muộn.** Nhãn sự kiện / chủ đề chung / nhiễu có sau khi matching đã xong, nên không ngăn được topic lẫn lộn.
- **Danh tính trôi theo bài mới.** Tên và tóm tắt bị viết lại theo cụm của run, không có gì cố định để so topic.
- **Tốn LLM cho topic sẽ bị bỏ.** Topic nhiễu vẫn được viết tên và tóm tắt.
- **Chấm từ khóa tốn 2 lời gọi mỗi từ khóa.** Lời gọi thứ hai chỉ viết lý do, không ai đọc.
- **Nội dung bị chia đôi.** Bước 12 viết lại tóm tắt và ý chính cho trend, tốn thêm 2 lời gọi. Topic và trend cùng kể một chuyện nhưng có thể nói khác nhau.

Bước 12 hiện tại:

![Luồng phân tích trend hiện tại](images/trend-analysis-current.png)

## 4. Hướng mới (đã chốt)

![Luồng phân tích topic mới](images/topic-analysis-proposed.png)

Prompt, đầu vào và đầu ra mẫu: [llm-calls.md](llm-calls.md), lời gọi 2, 3 và 4.

### Danh tính gốc

| Trường | Nội dung | Ví dụ |
|---|---|---|
| Đối tượng chính (`subject`) | Người, tổ chức, giải đấu, sản phẩm | FIFA U17 World Cup 2026 |
| Sự việc chính (`matter`) | Một câu trung tính, vẫn đúng khi có diễn biến mới | Giải bóng đá U17 thế giới năm 2026 tại Qatar, gồm các trận đấu, kết quả và danh hiệu |
| Bài neo | Vài bài tiêu biểu lúc topic ra đời, do code chọn | |

LLM viết hai trường đầu ở lần phân tích đầu tiên. Từ đó chỉ matching đọc, không bước nào ghi đè. Viết trung tính để tin đồn, xác nhận hay bác bỏ đều khớp cùng một topic.

### Cái gì cố định, cái gì cập nhật

| Cố định từ lần đầu | Cập nhật khi bài đổi nhiều |
|---|---|
| Danh tính gốc, tên, lĩnh vực | Tóm tắt, từ khóa tìm kiếm, nhân vật, bài tiêu biểu, gợi ý, cảm xúc, rủi ro |

Riêng **dòng thời gian diễn biến** chỉ nối thêm, không sửa cái đã ghi.

**Độ dài** (đổi ngày 24/12/2026, sau khi đọc trang public thấy dài và lặp):

| Phần | Luật |
|---|---|
| Tóm tắt | 3 câu, khoảng 70 từ, giữ con số quan trọng nhất. Không kể lại từng ngày |
| Ý chính | **Bỏ**, vì lặp lại tóm tắt và diễn biến |
| Diễn biến | Chỉ ghi việc đã xảy ra, không ghi nhận định chung. Tối đa 5 ý mỗi ngày, tính gộp mọi lần viết, chặn bằng code; đủ 5 thì chỉ bước ngoặt mới được thay ý phụ cũ nhất. Trước khi lưu, model chấm bỏ ý đã được ghi bằng câu khác và ý chỉ là nhận định (xác suất ≥ 0,70); lời gọi này lỗi thì giữ nguyên các ý. Cũng lời gọi này báo khi tóm tắt nói một việc lớn mà không ý nào ghi; bị báo, hoặc thiếu đủ 5 đề xuất, thì viết lại tối đa 2 lần rồi lấy bản ít lỗi nhất. Lần viết đầu phải có ít nhất một ý |

Khuôn đầu ra của lần cập nhật **không có** các trường cố định, nên LLM không sửa được chúng. Người dùng vẫn đổi tên và lĩnh vực bằng tay.

### Phần nhận từ bước 12

| Nội dung | Ai làm |
|---|---|
| Diễn biến chưa ghi, nhân vật, tiêu đề bài tiêu biểu | Lời gọi viết |
| Marketing nên tham gia không, quản lý dư luận cần can thiệp không, kèm lý do và đúng 5 hành động | Lời gọi viết, tự chọn luôn mức |
| Lý do rủi ro truyền thông, một câu | Lời gọi viết; mức rủi ro vẫn do lời gọi chấm |
| Cảm xúc chủ đạo, mức rủi ro | Lời gọi chấm, cùng lúc với từ khóa |
| Câu diễn biến mới nhất | Code lấy diễn biến có ngày gần nhất |

Topic chưa nóng vẫn có diễn biến. Topic có nhiều trend thì các trend dùng chung một dòng thời gian, lọc theo ngày.

**Phần trăm.** Mô hình trả xác suất cho cảm xúc và rủi ro. Đó là mức nghiêng về từng đáp án khi xét **cả topic**, không phải tỉ lệ bài, và chưa được đo độ chính xác. Vì vậy giao diện chỉ hiện nhãn, ví dụ "Chủ yếu tích cực", và ghi rõ do AI đánh giá.

### So với code hiện tại

| Bỏ | Giữ | Thêm hoặc đổi |
|---|---|---|
| Câu "các bài cùng chủ đề không?" | Bỏ qua topic người dùng đã ẩn | Danh tính gốc |
| Câu "sự kiện / chủ đề chung / nhiễu?" | Mức 70% để phân tích lại | Tách lời gọi viết lần đầu và cập nhật |
| Gắn cờ topic, xóa nội dung của topic bị cờ | Cách chọn 18 bài | Lĩnh vực chuyển vào lời gọi viết |
| Luật đặt tên cho chủ đề chung và nhiễu | Bộ nhớ đệm, lịch sử phân tích | Chấm từ khóa gộp: 1 lời gọi mỗi topic |
| Khóa tên khi có trend | Điểm và 4 tiêu chí của từ khóa | Lọc tiếng nước ngoài chuyển lên đầu bước 9 |
| Lời gọi viết lý do từ khóa | | |
| Tóm tắt và ý chính riêng của trend | Dòng thời gian chỉ nối thêm | Nội dung của bước 12 chuyển về topic |
| Khóa câu chuyện của trend, kiểm tra và đóng trend vì lạc chuyện | Luật public: rủi ro cao thì chờ duyệt | Cảm xúc, rủi ro chấm cùng từ khóa |
| Phần trăm cảm xúc, rủi ro, độ tin cậy của gợi ý trên giao diện | Tối đa 30 bình luận làm đầu vào | Mức gợi ý do lời gọi viết tự chọn |

### Khi tắt LLM

Topic dùng tên tạm là tiêu đề của bài gần tâm cụm nhất, không có nội dung nào khác. Bật lại thì topic được phân tích như lần đầu.

### Số lời gọi LLM

| | Hiện tại | Mới |
|---|---:|---:|
| Viết và chấm nội dung một topic có trend | 4 | 1 |
| Chấm 3 từ khóa của topic đó, bản mới kèm cảm xúc và rủi ro | 6 | 1 |
| **Tổng** | **10** | **2** |

Đổi lại, bước 9 tốn thêm 1 lời gọi cho mỗi cụm.

## 5. Phương án đã loại

| Phương án | Vì sao loại |
|---|---|
| Khóa tên khi có trend, như hiện tại | Phải giữ cơ chế khóa riêng, và tên không đi cùng danh tính |
| Giữ lời gọi Decisions riêng cho lĩnh vực | Tốn một lời gọi cho một câu hỏi. Quay lại nếu bản gộp chấm kém hơn |
| Gộp từ khóa của mọi topic vào một lời gọi | Bài mẫu của các topic lẫn vào nhau, dễ chấm nhầm |
| Dịch prompt chấm sang tiếng Việt | Chưa có số đo cho thấy tốt hơn |
| Giữ bước 12, chỉ viết cho topic đang có trend | Diễn biến thuộc về topic, nóng hay chưa cũng có |
| Lời gọi chấm riêng cho mức gợi ý | Tốn thêm một lời gọi chỉ để có con số độ tin cậy |
| Model cảm xúc riêng chấm từng bài | Thêm một model và một bước, chưa có bộ nhãn để đo. Cảm xúc không ảnh hưởng tới việc tìm topic hay mở trend |

## 6. Đánh đổi và rủi ro

- **Tên khóa sớm có thể hẹp,** ví dụ "Vé concert BIGBANG". Prompt đã dặn đặt tên bao quát, nhưng chưa thử.
- **Danh tính viết sai ở lần đầu thì sai mãi,** và kéo theo matching sai. Cần thử trên các ca khó trước khi code.
- **Mất xác suất của lĩnh vực.** Mốc hiện tại bằng Decisions là đúng 91,5% trên 141 topic ([REPORT](../../experiments/topic-domain/REPORT.md)).
- **Tóm tắt và diễn biến có thể chậm.** Có tình tiết lớn nhưng ít bài mới thì chưa đủ mức 70% để viết lại.
- **Lời gọi viết ôm nhiều việc,** chất lượng có thể giảm.
- **Viết đủ nội dung cho cả topic chưa nóng,** nên tốn thêm token đầu ra.

## 7. Ảnh hưởng tới phần khác

Nhiều nơi vẫn đọc nhãn sắp bỏ, nên phải sửa cùng lúc:

- **`EVALUATE_TRENDS` cũ:** chủ đề chung bị chặn mở trend hoặc làm trend kết thúc. Riêng luật mở trend cho sự kiện kéo dài **đòi nhãn phải là sự kiện**; bỏ nhãn mà không sửa thì luật này không bao giờ chạy.
- **`ANALYZE_TRENDS`:** bỏ khỏi danh sách bước ở processor, server và dashboard.
- **Server, trang quản trị và trang public:** đọc nội dung từ topic thay vì trend; bỏ các phần trăm đã nêu. Luật giữ bài rủi ro cao chờ duyệt cũng đọc rủi ro của topic.
- **Server và trang public:** lọc topic nhiễu, hiển thị phân loại, và đọc lý do duyệt từ khóa.

## 8. Chưa chốt

| Việc | Ghi chú |
|---|---|
| Topic đang có sẵn | Chưa có danh tính gốc. Nhiều topic là chủ đề chung hoặc đã lẫn, không nên viết danh tính cho chúng một cách tự động |
| Topic tạo lúc tắt LLM | Chưa được lọc chủ đề chung và quảng cáo. Khi bật lại cần lọc trước khi khóa danh tính |

## 9. Trước khi code

1. Thử prompt viết lần đầu trên các topic thật, gồm ca tin đồn Hậu Hoàng và ca BIGBANG: danh tính có trung tính không, tên có hẹp không.
2. So lĩnh vực của bản gộp với bộ 141 topic có nhãn.
3. So chấm từ khóa gộp với chấm từng từ khóa.
4. Đo lại lời gọi của bước 9 với danh tính gốc và bài neo.
5. So nội dung của lời gọi viết gộp với bản hiện tại trên cùng topic: có thiếu trường, sai diễn biến hay ghi trùng diễn biến cũ không.

**Đạt khi:**

- Danh tính của cùng một topic không đổi qua cả chuỗi run.
- Lĩnh vực đúng không thấp hơn 91,5%.
- Tắt LLM vẫn chạy hết pipeline.
