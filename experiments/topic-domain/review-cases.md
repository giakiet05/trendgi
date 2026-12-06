# Ca giao thoa và ca sai cần Kiệt soát

> Sinh từ `labels.jsonl` (nhãn tay, gán mù trước khi chạy LLM) và `decisions.jsonl`. Cột "Cũng hợp" là lĩnh vực thứ hai tao thấy có lý.

| Topic | Scope | Nhãn tay | Cũng hợp | LLM | Tin cậy |
|---|---|---|---|---|---|
| Du thuyền Villa Vie Odyssey dừng hoạt động ở Campuchia | EVENT | ECONOMY | NEWS | LIFESTYLE **sai** | 0.65 |
| Cái chết của Jesus de Miguel sau va chạm trên sân | EVENT | SPORTS | NEWS | SPORTS | 0.77 |
| Các dự án đô thị, bất động sản và hạ tầng tại Việt Nam | GENERAL | ECONOMY | NEWS | ECONOMY | 0.87 |
| Tiêu dùng, bán lẻ và hoạt động thương mại cuối năm | GENERAL | ECONOMY | LIFESTYLE | ECONOMY | 0.43 |
| Liên Quân Mobile kỷ niệm 10 năm với LienQuan10Fest | EVENT | ENTERTAINMENT | TECH | ENTERTAINMENT | 0.97 |
| Bạn đọc Dân trí chung tay giúp người khó khăn | GENERAL | NEWS | LIFESTYLE | LIFESTYLE **sai** | 0.78 |
| Tin giải trí về phim mới và chuyện nghệ sĩ | GENERAL | ENTERTAINMENT | DRAMA | ENTERTAINMENT | 0.98 |
| Ứng dụng AI và chuyển đổi số trong kinh tế Việt Nam | GENERAL | TECH | ECONOMY | TECH | 0.99 |
| Nghi vấn tấn công mạng Binance và biến động thị trường tiền số | EVENT | ECONOMY | TECH | ECONOMY | 0.93 |
| Lịch cắt điện tại nhiều tỉnh, thành cuối tháng 10 | GENERAL | NEWS | LIFESTYLE | NEWS | 0.46 |
| Tử vi và vận may 12 con giáp cuối tháng 10 | GENERAL | LIFESTYLE | OTHER | LIFESTYLE | 0.49 |
| Động vật hoang dã và những câu chuyện về loài vật | GENERAL | NEWS | OTHER | NEWS | 0.59 |
| Chính sách khám sức khỏe, việc làm và bảo hiểm y tế | GENERAL | LIFESTYLE | NEWS | LIFESTYLE | 0.87 |
| Kết quả xổ số các miền và lịch quay hằng ngày | GENERAL | OTHER | LIFESTYLE | OTHER | 0.54 |
| Tin tức và câu chuyện showbiz trên kênh iHay TV | GENERAL | DRAMA | ENTERTAINMENT | ENTERTAINMENT **sai** | 0.68 |
| Tiến độ sân bay Long Thành và các dự án hàng không Việt Nam | GENERAL | NEWS | ECONOMY | NEWS | 0.69 |
| Elon Musk bàn sáp nhập Tesla và SpaceX | GENERAL | ECONOMY | TECH | TECH **sai** | 0.33 |
| Không khí Halloween tại phố Bùi Viện và Nguyễn Huệ | EVENT | LIFESTYLE | ENTERTAINMENT | LIFESTYLE | 0.79 |
| Ngô Bảo Ngọc rút khỏi Miss Grand International All Stars 2 | EVENT | DRAMA | ENTERTAINMENT | DRAMA | 0.46 |
| Bộ Nội vụ yêu cầu báo cáo lương, thưởng Tết 2027 | GENERAL | ECONOMY | NEWS | NEWS **sai** | 0.66 |
| Quán Nhà Haha khám phá ẩm thực và đời sống làng quê | EVENT | ENTERTAINMENT | LIFESTYLE | ENTERTAINMENT | 0.91 |
| Kylian Mbappé đối mặt làn sóng tẩy chay tại Trung Quốc | EVENT | DRAMA | SPORTS | DRAMA | 1.00 |
| Preparativi e celebrazioni di Halloween in Italia | EVENT | LIFESTYLE | ENTERTAINMENT | LIFESTYLE | 0.77 |
| An toàn thực phẩm và tiêu dùng bền vững | GENERAL | LIFESTYLE | NEWS | LIFESTYLE | 0.30 |
| Tin tức đời tư và hoạt động của nghệ sĩ giải trí | GENERAL | DRAMA | ENTERTAINMENT | DRAMA | 0.61 |
| Chương trình Sao Chọn khám phá ẩm thực các vùng miền | EVENT | ENTERTAINMENT | LIFESTYLE | ENTERTAINMENT | 0.54 |
| Vệt sáng sao băng trên bầu trời miền Bắc tối 1/11 | EVENT | NEWS | OTHER | NEWS | 0.87 |
| Thông báo tạm ngưng hoạt động của quán và cửa hàng | GENERAL | OTHER | — | LIFESTYLE **sai** | 0.84 |
| Patrick Stewart qua đời, khép lại sự nghiệp huyền thoại | EVENT | ENTERTAINMENT | DRAMA | ENTERTAINMENT | 0.62 |
| Nghi vấn thịt trâu Ấn Độ trong bếp bán trú Hoài Đức | EVENT | NEWS | LIFESTYLE | NEWS | 0.89 |
| Chung kết năm Đường lên đỉnh Olympia 2026 | EVENT | ENTERTAINMENT | NEWS | ENTERTAINMENT | 0.90 |
| Tấn công mạng vào hệ thống tủ lạnh siêu thị châu Âu | EVENT | TECH | NEWS | NEWS **sai** | 0.73 |
| Giá điện và bảo đảm cung ứng điện tại Việt Nam | GENERAL | ECONOMY | — | NEWS **sai** | 0.65 |
| Vụ bữa cơm 640.000 đồng tại quán Bà Chín ở Quảng Ngãi | GENERAL | NEWS | LIFESTYLE | NEWS | 0.85 |
| Các dự án giao thông và hạ tầng đô thị mới | GENERAL | NEWS | ECONOMY | NEWS | 0.79 |
| HLV Park Hang-seo bị xúc phạm tại Thai League 2 | EVENT | DRAMA | SPORTS | DRAMA | 0.43 |
| Dự báo mưa dông và không khí lạnh trên cả nước cuối tháng 10, đầu tháng 11 | GENERAL | NEWS | LIFESTYLE | NEWS | 0.91 |
| Bản tin thời sự HTV và các tin nổi bật | GENERAL | NEWS | OTHER | NEWS | 0.97 |
| Karl Bushby hoàn thành hành trình đi bộ vòng quanh thế giới | EVENT | NEWS | LIFESTYLE | LIFESTYLE **sai** | 0.69 |
| Thị trường xe mới và xu hướng điện hóa ô tô | GENERAL | ECONOMY | TECH | ECONOMY | 0.51 |
| Kinh tế nhà nước, tư nhân và vai trò đảng viên | GENERAL | ECONOMY | NEWS | ECONOMY | 0.97 |
| Mức hưởng và chi trả bảo hiểm y tế | GENERAL | LIFESTYLE | NEWS | LIFESTYLE | 0.86 |
| Liên Quân 10 Fest kỷ niệm 10 năm Liên Quân Mobile | EVENT | ENTERTAINMENT | TECH | ENTERTAINMENT | 0.73 |
| Chính sách thuế mới và nghĩa vụ nộp thuế năm 2026 | GENERAL | ECONOMY | NEWS | NEWS **sai** | 0.71 |
| Các dự án sân vận động lớn tại Việt Nam | GENERAL | SPORTS | NEWS | NEWS **sai** | 0.47 |
| Tin tức về động vật hoang dã và loài quý hiếm | GENERAL | NEWS | OTHER | NEWS | 0.63 |
| Sân bay Long Thành chuẩn bị khai thác thương mại từ 24/12 | GENERAL | NEWS | ECONOMY | LIFESTYLE **sai** | 0.27 |
| Cảnh báo phong tỏa tài khoản và siết giao dịch ngân hàng | GENERAL | ECONOMY | NEWS | ECONOMY | 1.00 |
