# Tên trend lấy từ tên topic: prompt topic v8 và trend v7 (plan v0.9.1 mục 3.17)

> Ngày 05/12/2026. Lab đọc Mongo local, không ghi dữ liệu. Code: nhánh `feat/trend-topic-naming`.

## Câu hỏi

1. Quy tắc đặt tên mới (một sự việc, không "và", không liệt kê, không ":", không mở đầu bằng "Vụ/Các/Tin/Tin tức/Diễn biến/Không khí/Nghi vấn") kèm ví dụ few-shot có làm tên topic gọn và đúng quy tắc hơn v7 không?
2. Tên topic mới có dùng được làm tên trend, với diễn biến chuyển sang dòng `development` không?

## Dữ liệu và cách chạy

- Bộ: 145 topic có analysis và 19 trend của backtest `bt-66k-v09-prompt-v7-v5` (prompt `topic-analysis-v7`, trend phần lớn `trend-analysis-v5`).
- Topic: chỉ chạy lượt describe của `topic-analysis-v8`, dùng lại scope v7 đã lưu, không gửi `previous_name` (giống run đầu tiên sau deploy). Evidence dựng lại bằng `AnalyzeTopicsStep._input` tại run phân tích gần nhất của topic.
- Trend: chạy đủ `trend-analysis-v7` (Decisions + Responses) trên evidence của run cuối, với tên topic mới.
- Model `gpt-6-luna`, effort `low`. Thực tốn **457.481 input + 75.230 output token** (ước trước 0,47M + 0,08M).
- Kiểm tra quy tắc bằng `trend_processor.processing.naming_rules` (chỉ các quy tắc máy kiểm được). Script: [run_v8_names.py](run_v8_names.py). Kết quả thô: [names-v8.jsonl](names-v8.jsonl).

## Kết quả

### Tỷ lệ tên vi phạm quy tắc

| Scope | Số topic | v7 vi phạm | v8 vi phạm | Số từ trung vị v7 → v8 |
|---|---|---|---|---|
| EVENT | 61 | 36% | **13%** | 11 → 9 |
| GENERAL | 80 | 89% | **11%** | 11 → 3 |
| NOISE | 4 | 75% | 0% | |
| **Tất cả** | **145** | **66%** | **12%** | |

Theo quy tắc (số tên, v7 → v8): "và" 82 → 10, dấu phẩy liệt kê 21 → 4, ":" 0 → 1, tiền tố cấm 35 → 3. Không lượt nào bị từ chối; 9/145 tên giữ nguyên.

### 17 tên v8 còn vi phạm

- **Lỗi thật (8):** "Lễ hội Halloween tại phố Bùi Viện và phố đi bộ Nguyễn Huệ", "iPhone Duo gặp lỗi màn hình và thân máy", "Các ngân hàng đồng thuận giảm lãi suất cho vay", "Nghi vấn bếp ăn bán trú … nhập thịt trâu Ấn Độ", "Phạm Duy Anh trộm tiền tiệm bánh, giật tiền ở cây xăng", "Tin tức HTV", "Đóng cửa và tạm ngưng hoạt động", "Tai nạn đuối nước và thi thể được tìm thấy".
- **Nhãn GENERAL ghép hai lĩnh vực (6):** "Tình yêu và hôn nhân" (2 topic), "Lao động và tiền lương", "Tiêu dùng và thị trường", "Khoa học và đời sống tự nhiên". Đọc vẫn tự nhiên; có thể nới quy tắc "và" cho nhãn GENERAL.
- **Tên chính thức chứa ký tự bị cấm (3):** "Dự thảo Luật Hiến, lấy, ghép mô, bộ phận cơ thể người và hiến, lấy xác", "Concert BIGBANG 2026-2027 WORLD TOUR < XX : COSMOS > tại Hà Nội", "Hoạt động của Tổng Bí thư, Chủ tịch nước Tô Lâm". Đúng quy tắc 1 (giữ nguyên tên chính thức) nhưng quá dài; nên ưu tiên tên thường gọi.

### Vấn đề phát hiện

1. **Tên topic chạy theo nội dung mới nhất.** Tên v8 đặt theo evidence của run cuối, nên vài topic đổi sang sự việc sau: "iPhone Duo mở bán tại Việt Nam" → "iPhone Duo gặp lỗi màn hình và thân máy"; Binance → "Binance bị hack 6,3 tỷ USD" (có số liệu, sai quy tắc 4). Trong pipeline, trend chỉ đổi tên khi phân tích còn ON_STORY, mà các diễn biến này vẫn ON_STORY. Vì vậy tên trend sẽ đổi theo, trái với mục tiêu "tên đứng vững suốt vòng đời trend". Lab không chạy theo trình tự run nên chưa đo được trend nào thực sự đổi tên bao nhiêu lần.
2. **Tên trùng lộ rõ hơn.** 20 tên xuất hiện ở hơn một topic. Nhãn GENERAL trùng (Du lịch, Showbiz, Bóng đá, Công nghệ…) là dự kiến. Tên EVENT trùng ("Bầu cử giữa nhiệm kỳ Mỹ 2026", "Harry Kane giành Quả bóng vàng 2026", "Concert Anh Trai Vượt Ngàn Chông Gai 2026", "Hai người cầm kiếm cố thủ trên nóc nhà ở Thanh Hóa") là topic trùng của mục 3.10, không phải lỗi đặt tên.

### Dòng diễn biến của trend

19/19 trend có `development`. Phần lớn ngắn và đúng vai trò: "Lữ Văn Toàn bị bắt, Hồ Văn Tình vẫn đang bị truy tìm", "Anh Đức đăng quang, còn câu hỏi Toán chưa có lời giải tiếp tục được chú ý". Hai lỗi: một câu quá dài (dự thảo luật hiến mô), và vài câu kiểu mô tả bài đăng ("Các bài đăng xoáy vào quyền lợi hội viên…").

## Kết luận

- Quy tắc + few-shot giảm vi phạm từ 66% xuống 12%. Tên GENERAL từ 11 từ còn 3 từ; tên EVENT ngắn hơn và bỏ phần diễn biến.
- Vấn đề 1 có hai hướng xử lý:
  - **A.** Trend khóa tên topic lúc được đặt tên, chỉ đổi khi người dùng sửa tay.
  - **B.** Giữ cơ chế đổi theo topic khi ON_STORY, nhưng thêm vào prompt topic yêu cầu đặt tên theo sự việc gốc.
- **Quyết định (Kiệt, 05/12/2026): A.** Đã triển khai sau lab:
  - Trend lấy tên topic một lần, ở lần phân tích đầu tiên không bị DRIFTED/ABSORBED, và ghi run đó vào `trends.name_locked_run_id`. Trend mới được đặt tên lúc mở. Trend cũ mang headline LLM được đổi tên một lần ở lần phân tích đầu tiên sau khi nâng cấp.
  - Sau đó topic có đổi tên theo diễn biến thì trend vẫn giữ tên (ca iPhone Duo, Binance); diễn biến nằm ở `development`. Tên topic do người dùng sửa luôn được ưu tiên.
  - Lab này chạy trước khi có quyết định A; nó đo chất lượng tên, không đo cơ chế khóa. Cơ chế khóa được kiểm tra bằng unit test (`test_trend_naming.py`) và integration test.
- Lỗi nhỏ có thể sửa bằng prompt (chưa làm): tránh tên chính thức quá dài, nới "và" cho nhãn GENERAL, cấm số liệu trong tên, `development` không mô tả bài đăng.

## Bảng đầy đủ

### Topic (xếp theo size)

| Scope | Size | v7 | v8 | v8 vi phạm |
|---|---|---|---|---|
| EVENT | 1477 | Đề xuất hiến mô, tạng ở người dưới 18 tuổi | Dự thảo Luật Hiến, lấy, ghép mô, bộ phận cơ thể người và hiến, lấy xác | CONJUNCTION, LIST_COMMA |
| EVENT | 1354 | Concert BIGBANG tại Hà Nội và sức nóng ngày diễn | Concert BIGBANG 2026-2027 WORLD TOUR < XX : COSMOS > tại Hà Nội | COLON |
| EVENT | 1091 | Chung kết năm Đường lên đỉnh Olympia 2026 | Chung kết Đường lên đỉnh Olympia 2026 |  |
| GENERAL | 1067 | Kết quả kinh doanh và lợi nhuận doanh nghiệp Việt Nam | Kết quả kinh doanh |  |
| GENERAL | 851 | Các dự án đô thị, bất động sản và hạ tầng tại Việt Nam | Bất động sản |  |
| GENERAL | 737 | Diễn biến giá vàng trong nước và thế giới cuối tháng 10 | Giá vàng |  |
| EVENT | 727 | Không khí Halloween tại phố Bùi Viện và Nguyễn Huệ | Lễ hội Halloween tại phố Bùi Viện và phố đi bộ Nguyễn Huệ | CONJUNCTION |
| GENERAL | 643 | Căng thẳng Mỹ-Iran và viện trợ tên lửa cho Ukraine | Xung đột Nga-Ukraine |  |
| GENERAL | 623 | Tin tức đời tư và hoạt động của nghệ sĩ giải trí | Showbiz |  |
| GENERAL | 609 | Các vụ tai nạn, hành hung và vụ việc được công an xác minh | An ninh trật tự |  |
| GENERAL | 598 | Tin bóng đá trong nước và quốc tế | Bóng đá |  |
| EVENT | 568 | iPhone Duo màn hình gập và đợt mở bán tại Việt Nam | iPhone Duo gặp lỗi màn hình và thân máy | CONJUNCTION |
| EVENT | 548 | Phiên tòa xét xử vụ án Mr Pips Phó Đức Nam | Xét xử Mr Pips Phó Đức Nam |  |
| GENERAL | 485 | Diễn biến thị trường chứng khoán Việt Nam và VN-Index | Chứng khoán |  |
| GENERAL | 481 | Du lịch, di sản và kết nối điểm đến Việt Nam | Du lịch |  |
| GENERAL | 458 | Tin tức sức khỏe, bệnh tật và chăm sóc y tế | Sức khỏe |  |
| GENERAL | 395 | Ứng dụng AI và chuyển đổi số trong kinh tế Việt Nam | Công nghệ |  |
| GENERAL | 358 | Các vấn đề giáo dục và trường học cuối tháng 10 | Giáo dục |  |
| GENERAL | 343 | Thị trường xe mới và xu hướng điện hóa ô tô | Ô tô |  |
| EVENT | 324 | Biểu tình và bạo loạn tại Pháp | Biểu tình phản đối chi phí sinh hoạt tại Pháp |  |
| GENERAL | 324 | Các màn trình diễn và ca khúc viral của nghệ sĩ Việt | Âm nhạc |  |
| GENERAL | 285 | Sức hút và phát triển du lịch Việt Nam mùa thu 2026 | Du lịch |  |
| GENERAL | 285 | Bộ Nội vụ yêu cầu báo cáo lương, thưởng Tết 2027 | Lao động và tiền lương | CONJUNCTION |
| GENERAL | 245 | Các dự án giao thông và hạ tầng đô thị mới | Quy hoạch giao thông |  |
| GENERAL | 229 | Tin giải trí về phim mới và chuyện nghệ sĩ | Showbiz |  |
| EVENT | 229 | California Fitness đóng cửa nhiều cơ sở và xin tái cấu trúc | California Fitness & Yoga đóng cửa hàng loạt cơ sở |  |
| GENERAL | 226 | Tiêu dùng, bán lẻ và hoạt động thương mại cuối năm | Thương mại tiêu dùng |  |
| GENERAL | 215 | Bitcoin giảm giá và dòng vốn ETF rút mạnh đầu tháng 11 | Bitcoin |  |
| NOISE | 208 | Các thử thách và khoảnh khắc hài hước tại Quán Nhà Haha | Quán Nhà Haha |  |
| GENERAL | 192 | Giá điện và bảo đảm cung ứng điện tại Việt Nam | Điện năng |  |
| EVENT | 179 | Bầu cử giữa nhiệm kỳ Mỹ 2026 và cuộc đua quyền kiểm soát Quốc hội | Bầu cử giữa nhiệm kỳ Mỹ 2026 |  |
| GENERAL | 176 | Tin tức về động vật hoang dã và loài quý hiếm | Khoa học và đời sống tự nhiên | CONJUNCTION |
| GENERAL | 163 | El Niño và nguy cơ thời tiết cực đoan, thiếu nước | Thời tiết cực đoan |  |
| GENERAL | 158 | Động vật hoang dã và những câu chuyện về loài vật | Động vật |  |
| EVENT | 143 | Truy bắt phạm nhân trốn khỏi Trại giam A2 ở Khánh Hòa | 4 phạm nhân trốn khỏi Trại giam A2 |  |
| GENERAL | 142 | Chính sách khám sức khỏe, việc làm và bảo hiểm y tế | Y tế |  |
| GENERAL | 138 | Những câu chuyện tình yêu và mâu thuẫn hôn nhân | Tình yêu và hôn nhân | CONJUNCTION |
| EVENT | 137 | Bầu cử giữa nhiệm kỳ Mỹ và cuộc đua quyền kiểm soát Quốc hội | Bầu cử giữa nhiệm kỳ Mỹ 2026 |  |
| EVENT | 134 | Nghi vấn tấn công mạng Binance và biến động thị trường tiền số | Binance bị hack 6,3 tỷ USD |  |
| GENERAL | 131 | Tin tức và giải đấu thể thao cuối năm 2026 | Thể thao |  |
| GENERAL | 125 | Thông báo tạm ngưng hoạt động của quán và cửa hàng | Đóng cửa và tạm ngưng hoạt động | CONJUNCTION |
| GENERAL | 119 | Tình cảm, hôn nhân và những mâu thuẫn trong gia đình | Tình cảm gia đình |  |
| GENERAL | 117 | Xử phạt vi phạm giao thông và phạt nguội | Xử phạt vi phạm giao thông |  |
| EVENT | 115 | Harry Kane giành Quả bóng vàng 2026 | Harry Kane giành Quả bóng vàng 2026 |  |
| EVENT | 113 | Quán Nhà Haha khám phá ẩm thực và đời sống làng quê | Show thực tế Quán Nhà Haha |  |
| GENERAL | 107 | Bạn đọc Dân trí chung tay giúp người khó khăn | Hoạt động thiện nguyện |  |
| GENERAL | 107 | Dự báo mưa dông và không khí lạnh trên cả nước cuối tháng 10, đầu tháng 11 | Thời tiết |  |
| GENERAL | 101 | Concert Anh Trai Vượt Ngàn Chông Gai 2026 và tin âm nhạc Việt | Âm nhạc |  |
| EVENT | 101 | Ngô Bảo Ngọc rút khỏi Miss Grand International All Stars 2 | Ngô Bảo Ngọc rút khỏi Miss Grand International All Stars 2026 |  |
| GENERAL | 98 | Doanh nghiệp Việt được vinh danh Thương hiệu quốc gia 2026 | Thương hiệu doanh nghiệp |  |
| GENERAL | 98 | An toàn thực phẩm và tiêu dùng bền vững | Tiêu dùng và thị trường | CONJUNCTION |
| GENERAL | 98 | Mâu thuẫn hôn nhân và những lựa chọn trong đời sống gia đình | Quan hệ gia đình |  |
| EVENT | 93 | Liên Quân Mobile kỷ niệm 10 năm với LienQuan10Fest | Liên Quân 10 Fest |  |
| EVENT | 93 | Vây bắt hai người cầm kiếm cố thủ trên nóc nhà ở Thanh Hóa | Hai người cầm kiếm cố thủ trên nóc nhà ở Thanh Hóa |  |
| GENERAL | 88 | Tiến độ sân bay Long Thành và các dự án hàng không Việt Nam | Hàng không |  |
| GENERAL | 88 | Fed và các ngân hàng trung ương quyết định lãi suất | Lãi suất ngân hàng trung ương |  |
| EVENT | 85 | Trộm cướp tại tiệm bánh, cây xăng và ven sông Đồng Nai | Phạm Duy Anh trộm tiền tiệm bánh, giật tiền ở cây xăng | LIST_COMMA |
| GENERAL | 83 | Tử vi và vận may 12 con giáp cuối tháng 10 | Tử vi con giáp |  |
| EVENT | 83 | SiuKay Halloween Festival 2026 tại Hà Nội | SiuKay Halloween Festival 2026 tại Hà Nội |  |
| EVENT | 83 | SiuKay Halloween Festival 2026 tại Hà Nội | SiuKay Halloween Festival 2026 tại Hà Nội |  |
| GENERAL | 82 | Harry Kane giành Quả bóng vàng 2026 | Quả bóng vàng |  |
| EVENT | 80 | Biểu tình và bạo loạn tại Paris, Pháp | Biểu tình tại Pháp ngày 17/10 |  |
| GENERAL | 78 | Các vụ tìm kiếm và phát hiện thi thể tại sông hồ | Tai nạn đuối nước và thi thể được tìm thấy | CONJUNCTION |
| GENERAL | 77 | Trực thăng va chạm khi hạ cánh gần Everest | Tai nạn giao thông |  |
| EVENT | 75 | NHNN yêu cầu ngân hàng giảm lãi suất tiền gửi và cho vay | Các ngân hàng đồng thuận giảm lãi suất cho vay | BANNED_PREFIX |
| GENERAL | 71 | Bản tin thời sự HTV và các tin nổi bật | Tin tức HTV | BANNED_PREFIX |
| GENERAL | 70 | Vụ bữa cơm 640.000 đồng tại quán Bà Chín ở Quảng Ngãi | Xổ số |  |
| GENERAL | 68 | Sân bay Long Thành chuẩn bị khai thác thương mại từ 24/12 | Hàng không |  |
| GENERAL | 67 | Kết quả xổ số các miền và lịch quay hằng ngày | Xổ số |  |
| GENERAL | 66 | Tô Lâm dự lễ kỷ niệm 50 năm UEH | Hoạt động của Tổng Bí thư, Chủ tịch nước Tô Lâm | LIST_COMMA |
| EVENT | 66 | Harry Kane giành Quả bóng vàng 2026 | Harry Kane giành Quả bóng vàng 2026 |  |
| EVENT | 66 | Khủng hoảng ghế HLV Michael Carrick tại Manchester United | Manchester United thua Chelsea 0-2 |  |
| EVENT | 66 | Chuyến thăm chính thức Việt Nam của Chủ tịch Quốc hội Lào | Chủ tịch Quốc hội Lào Sonexay Siphandone thăm Việt Nam |  |
| GENERAL | 65 | Chính sách thuế mới và nghĩa vụ nộp thuế năm 2026 | Chính sách thuế |  |
| EVENT | 63 | Liên Quân 10 Fest kỷ niệm 10 năm Liên Quân Mobile | Liên Quân 10 Fest |  |
| GENERAL | 62 | Tìm kiếm, quy tập hài cốt liệt sĩ tại nhiều địa phương | Tìm kiếm hài cốt liệt sĩ |  |
| GENERAL | 60 | Diễn biến giá dầu thế giới và giá xăng dầu trong nước | Giá xăng dầu |  |
| EVENT | 57 | Vụ rơi máy bay Learjet 60 khiến 9 người chết ở Florida | Máy bay Learjet 60 rơi ở Florida |  |
| GENERAL | 54 | Chiến lược phát triển ngành cơ khí Việt Nam | Doanh nghiệp |  |
| GENERAL | 54 | Các vụ bạo lực học đường và giáo viên đánh học sinh | Bạo lực học đường |  |
| EVENT | 52 | ECCO Việt Nam giải thể nhà máy Bàu Bàng | ECCO Việt Nam giải thể nhà máy tại Bàu Bàng |  |
| EVENT | 49 | Công an TP.HCM triệt phá đường dây phân bón giả quy mô lớn | Đường dây sản xuất, buôn bán phân bón giả tại TP.HCM | LIST_COMMA |
| EVENT | 47 | Giảm thuế tiêu thụ đặc biệt, giá xăng giảm từ tháng 11 | Thuế tiêu thụ đặc biệt với xăng về 0% |  |
| GENERAL | 46 | Cải cách vị trí việc làm và tổ chức hành chính | Nội vụ |  |
| GENERAL | 46 | Giải bóng chuyền VĐQG các câu lạc bộ 2026 | Bóng chuyền |  |
| GENERAL | 46 | Diễn biến giá xăng dầu trong nước cuối tháng 10/2026 | Giá xăng dầu |  |
| GENERAL | 44 | Elon Musk bàn sáp nhập Tesla và SpaceX | Ô tô |  |
| GENERAL | 43 | Cảnh báo lỗ hổng PHP và làn sóng tấn công mạng mới | An ninh mạng |  |
| GENERAL | 42 | iPhone Duo mở bán tại Việt Nam và phản ứng thị trường | Công nghệ |  |
| GENERAL | 40 | Đấu giá các lô đất và căn hộ tại Thủ Thiêm | Đấu giá đất |  |
| EVENT | 40 | Chuyến thăm Việt Nam của Thủ tướng Ba Lan Donald Tusk | Thủ tướng Ba Lan Donald Tusk thăm Việt Nam |  |
| GENERAL | 39 | Diễn biến vòng 5 và 6 V-League 2026/27 | Bóng đá V-League |  |
| GENERAL | 39 | Cảnh báo phong tỏa tài khoản và siết giao dịch ngân hàng | Tài khoản ngân hàng |  |
| EVENT | 38 | Tấn công mạng vào hệ thống tủ lạnh siêu thị châu Âu | Hacker tấn công hệ thống làm lạnh siêu thị châu Âu |  |
| GENERAL | 37 | CSGT xử lý vi phạm và tăng cường phạt giao thông | Xử phạt vi phạm giao thông |  |
| GENERAL | 37 | Họp báo dự án hoa hậu năm 2027 của Kiều Khanh | Hoa hậu |  |
| GENERAL | 36 | CSGT xử lý vi phạm giao thông và tăng cường xử phạt | Vi phạm giao thông |  |
| EVENT | 36 | Fed giữ nguyên lãi suất trong cuộc họp tháng 10/2026 | Fed giữ nguyên lãi suất tháng 10/2026 |  |
| GENERAL | 35 | Các giải bóng đá quốc tế và đội tuyển Việt Nam | Bóng đá |  |
| GENERAL | 35 | Diễn biến giá nông sản và heo hơi đầu tháng 11 | Giá nông sản |  |
| EVENT | 35 | Preparativi e celebrazioni di Halloween in Italia | Festeggiamenti di Halloween in Italia |  |
| EVENT | 35 | Các vụ triệt phá đường dây và xử lý tội phạm ma túy | Đường dây ma túy xuyên quốc gia từ Lào về Việt Nam |  |
| EVENT | 32 | Vụ nam sinh lớp 12 hành hung cô giáo tại THPT Mạc Đĩnh Chi | Nam sinh lớp 12 hành hung cô giáo tại THPT Mạc Đĩnh Chi |  |
| EVENT | 32 | AFC hoãn Asian Cup 2027 và tác động đến bóng đá Việt Nam | Asian Cup 2027 dời lịch sang năm 2028 |  |
| GENERAL | 32 | Xu hướng phối đồ nữ mùa thu và giao mùa | Thời trang nữ |  |
| EVENT | 32 | BIGBANG và những khoảnh khắc tại concert Singapore 2026 | Concert BIGBANG tại Singapore |  |
| GENERAL | 31 | Kinh tế nhà nước, tư nhân và vai trò đảng viên | Kinh tế |  |
| EVENT | 30 | Vệt sáng sao băng trên bầu trời miền Bắc tối 1/11 | Quả cầu lửa xuất hiện trên bầu trời miền Bắc |  |
| GENERAL | 29 | Tin tức billiards và pickleball Việt Nam cuối tháng 10 | Thể thao |  |
| EVENT | 29 | Showcase album Tân Mùi của Trúc Nhân | Showcase album Tân Mùi của Trúc Nhân |  |
| EVENT | 29 | Concert Anh Trai Vượt Ngàn Chông Gai 2026 | Concert Anh Trai Vượt Ngàn Chông Gai 2026 |  |
| GENERAL | 28 | Các vụ bạo lực học đường và an toàn trong trường học | Bạo lực học đường |  |
| EVENT | 28 | Sao Mai 2026 bước vào Liveshow 5 với chủ đề Giao thoa | Liveshow 5 Sao Mai 2026 chủ đề Giao thoa |  |
| NOISE | 27 | Megalive Deal Kiêu Kỳ – Đẹp Mê Ly cùng Lucie Nguyễn | Livestream bán hàng |  |
| GENERAL | 26 | Những mâu thuẫn trong tình yêu, hôn nhân và gia đình | Tình yêu và hôn nhân | CONJUNCTION |
| EVENT | 26 | Concert Mắt Nhắm Mắt Mở Day 3 của HIEUTHUHAI | Concert Mắt Nhắm Mắt Mở Day 3 của HIEUTHUHAI |  |
| EVENT | 26 | Sacombank bổ nhiệm bà Nguyễn Thị Kiều Anh làm quyền Tổng Giám đốc | Bà Nguyễn Thị Kiều Anh làm Quyền Tổng Giám đốc Sacombank |  |
| EVENT | 26 | HLV Park Hang-seo bị xúc phạm tại Thai League 2 | HLV Park Hang-seo bị xúc phạm ở Thai League 2 |  |
| GENERAL | 26 | Video ngắn về thần tượng K-pop và Blackpink | K-pop |  |
| EVENT | 26 | Tesla Roadster trình diễn khả năng bay bằng thruster khí nén | Tesla Roadster trình diễn khả năng bay |  |
| GENERAL | 25 | Tin tức và câu chuyện showbiz trên kênh iHay TV | Showbiz |  |
| GENERAL | 25 | Sự kiện và hoạt động pickleball tại Việt Nam | Thể thao |  |
| EVENT | 25 | Chip bảo mật VGC v1.0 do Việt Nam tự thiết kế ra mắt | Chip bảo mật VGC v1.0 ra mắt tại Việt Nam |  |
| EVENT | 24 | Nghi vấn thịt trâu Ấn Độ trong bếp bán trú Hoài Đức | Nghi vấn bếp ăn bán trú Trường Tiểu học Hoài Đức nhập thịt trâu Ấn Độ | BANNED_PREFIX |
| EVENT | 24 | Giải đua ô tô địa hình PVOIL VOC 2026 | Giải Đua xe Ô tô Địa hình Việt Nam Vô địch Quốc gia PVOIL Cup 2026 |  |
| EVENT | 23 | Jisoo ra mắt đĩa đơn Addicted | Jisoo phát hành đĩa đơn Addicted |  |
| GENERAL | 23 | Sao Mai 2026 và cuộc đua ở vòng chung kết toàn quốc | Gameshow âm nhạc |  |
| EVENT | 22 | Hợp long cầu đi bộ hình lá dừa qua sông Sài Gòn | Hợp long cầu đi bộ qua sông Sài Gòn |  |
| EVENT | 22 | Karl Bushby hoàn thành hành trình đi bộ vòng quanh thế giới | Karl Bushby đi bộ vòng quanh thế giới |  |
| EVENT | 22 | Concert Anh Trai Vượt Ngàn Chông Gai 2026 | Concert Anh Trai Vượt Ngàn Chông Gai 2026 |  |
| EVENT | 21 | Kylian Mbappé đối mặt làn sóng tẩy chay tại Trung Quốc | Kylian Mbappé bị tẩy chay tại Trung Quốc |  |
| GENERAL | 21 | Mức hưởng và chi trả bảo hiểm y tế | Bảo hiểm y tế |  |
| EVENT | 20 | Du thuyền Villa Vie Odyssey dừng hoạt động ở Campuchia | Du thuyền Villa Vie Odyssey dừng hoạt động ở Campuchia |  |
| EVENT | 20 | Ruộng dứa trên dải phân cách Đại lộ Hoa Lư | Trồng dứa trên dải phân cách Đại lộ Hoa Lư |  |
| NOISE | 20 | Các video focus cam và tiết mục của Anh Trai Vượt Ngàn Chông Gai 2026 | Showbiz |  |
| EVENT | 19 | Vụ hai người cầm kiếm cố thủ trên nóc nhà ở Thanh Hóa | Hai người cầm kiếm cố thủ trên nóc nhà ở Thanh Hóa |  |
| GENERAL | 19 | Chăm sóc da, mụn và phục hồi hàng rào bảo vệ da | Chăm sóc da |  |
| EVENT | 19 | Chương trình Sao Chọn khám phá ẩm thực các vùng miền | Tập 6 Sao Chọn tại Vũng Tàu |  |
| EVENT | 19 | Patrick Stewart qua đời, khép lại sự nghiệp huyền thoại | Patrick Stewart qua đời |  |
| NOISE | 18 | Các clip showbiz của MZ News về nghệ sĩ Việt | Showbiz |  |
| EVENT | 18 | Cái chết của Jesus de Miguel sau va chạm trên sân | Jesus de Miguel qua đời sau pha va chạm trên sân |  |
| GENERAL | 18 | Lịch cắt điện tại nhiều tỉnh, thành cuối tháng 10 | Lịch cắt điện |  |
| EVENT | 18 | Huỳnh Xuân Vấn đầu thú trong vụ án Phan Công Khanh | Huỳnh Xuân Vấn ra đầu thú trong vụ án Phan Công Khanh |  |
| GENERAL | 18 | Các dự án sân vận động lớn tại Việt Nam | Sân vận động |  |
| GENERAL | 18 | Chăm sóc da, mụn và lựa chọn sản phẩm dưỡng da | Chăm sóc da |  |

### Trend

| Title v7 | Tên mới (tên topic v8) | Development |
|---|---|---|
| Quả bóng vàng 2026 ghi dấu mốc lịch sử của Harry Kane | Harry Kane giành Quả bóng vàng 2026 | Kane được ca ngợi sau cột mốc lịch sử với 73 bàn thắng. |
| Binance mở lại rút tiền, bù đắp 95% tài sản bị đánh cắp | Binance bị hack 6,3 tỷ USD | Binance mở lại rút tiền sau khi bù đắp phần lớn tài sản bị đánh cắp |
| Vụ án Mr Pips: đề nghị án chung thân với Phó Đức Nam | Xét xử Mr Pips Phó Đức Nam | Viện Kiểm sát đề nghị tù chung thân với Mr Pips và Mr Hunter. |
| Dự thảo luật hiến mô, tạng bỏ đề xuất cho người dưới 18 tuổi đăng ký | Dự thảo Luật Hiến, lấy, ghép mô, bộ phận cơ thể người và hiến, lấy xác | Đề xuất cho người dưới 18 tuổi đăng ký hiến đã được thông tin là bỏ, nhưng tranh luận vẫn xoay quanh trường hợp chết não và quyền quyết định của người giám hộ. |
| Halloween 2026 ở Bùi Viện, Nguyễn Huệ hạ nhiệt sau đêm náo nhiệt | Lễ hội Halloween tại phố Bùi Viện và phố đi bộ Nguyễn Huệ | Video hậu lễ hội tiếp tục lan truyền, ca ngợi không khí Halloween ở Bùi Viện. |
| Vụ Phạm Duy Anh: giật tiền cây xăng bất thành, trộm tiệm bánh | Phạm Duy Anh trộm tiền tiệm bánh, giật tiền ở cây xăng | Các tin sau đó chuyển sang vụ triệt phá nhóm trộm cướp trên sông Đồng Nai. |
| Concert BIGBANG Hà Nội bùng nổ với màn hát theo của khán giả | Concert BIGBANG 2026-2027 WORLD TOUR < XX : COSMOS > tại Hà Nội | Đêm diễn khép lại với pháo hoa và nhiều khoảnh khắc được fan chia sẻ. |
| Truy bắt phạm nhân trốn Trại giam A2: còn Hồ Văn Tình | 4 phạm nhân trốn khỏi Trại giam A2 | Lữ Văn Toàn bị bắt, Hồ Văn Tình vẫn đang bị truy tìm |
| Concert Mắt Nhắm Mắt Mở Day 3 của HIEUTHUHAI sôi động | Concert Mắt Nhắm Mắt Mở Day 3 của HIEUTHUHAI | Đêm diễn khép lại với nhiều khoảnh khắc xúc động và lời khen từ người hâm mộ. |
| Bầu cử giữa kỳ Mỹ vào ngày bỏ phiếu, Trump gây thất vọng | Bầu cử giữa nhiệm kỳ Mỹ 2026 | Ông Trump khép lại vận động bằng bài phát biểu gây thất vọng trong nội bộ Cộng hòa |
| California Fitness đóng toàn bộ cơ sở Hà Nội, cả nước còn hai điểm | California Fitness & Yoga đóng cửa hàng loạt cơ sở | Các bài đăng xoáy vào quyền lợi hội viên và khả năng tái cấu trúc chuỗi. |
| ECCO Việt Nam giải thể nhà máy Bàu Bàng, hơn 1.600 lao động bị ảnh hưởng | ECCO Việt Nam giải thể nhà máy tại Bàu Bàng | Doanh nghiệp lân cận tuyển dụng, ECCO cam kết trả đủ lương tháng 11 |
| Vụ rơi Learjet 60 ở Florida: Video hé lộ khoảnh khắc máy bay lao xuống | Máy bay Learjet 60 rơi ở Florida | Điều tra cho rằng máy bay có thể vỡ trên không trước khi rơi. |
| Showcase Tân Mùi của Trúc Nhân gây chú ý với loạt màn kết hợp | Showcase album Tân Mùi của Trúc Nhân | Các clip showcase tiếp tục được chia sẻ, khán giả khen màn trình diễn bùng nổ. |
| Chuyến thăm Việt Nam của Chủ tịch Quốc hội Lào thúc đẩy hợp tác nghị viện | Chủ tịch Quốc hội Lào Sonexay Siphandone thăm Việt Nam | Hai bên thúc đẩy hợp tác nghị viện, hướng tới thỏa thuận mới năm 2027 |
| Đường lên đỉnh Olympia 2026 khép lại, Anh Đức vô địch | Chung kết Đường lên đỉnh Olympia 2026 | Anh Đức đăng quang, còn câu hỏi Toán chưa có lời giải tiếp tục được chú ý. |
| Chip bảo mật VGC v1.0 ra mắt, Việt Nam làm chủ thiết kế | Chip bảo mật VGC v1.0 ra mắt tại Việt Nam | Chip VGC v1.0 được công bố, mở đầu ứng dụng trong USB lưu trữ an toàn. |
| Bầu cử giữa nhiệm kỳ Mỹ bước vào giờ quyết định | Bầu cử giữa nhiệm kỳ Mỹ 2026 | Một số điểm bỏ phiếu đóng cửa, bắt đầu kiểm phiếu; Dân chủ giành ghế Thượng viện đầu tiên từ Cộng hòa. |
| iPhone Duo mở bán tại Việt Nam, giá cao vẫn hút khách | iPhone Duo gặp lỗi màn hình và thân máy | Các bài trải nghiệm chuyển trọng tâm sang độ bền, với phản ánh màn hình nứt và khe hở thân máy. |
