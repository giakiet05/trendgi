| ĐẠI HỌC QUỐC GIA TP. HỒ CHÍ MINH<br>**TRƯỜNG ĐẠI HỌC**<br>**CÔNG NGHỆ THÔNG TIN**<br>_______________ | **CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM**<br>**Độc Lập - Tự Do - Hạnh Phúc**<br>_____________________ |
| :---: | :---: |

# ĐỀ CƯƠNG CHI TIẾT KHÓA LUẬN TỐT NGHIỆP

| Thông tin | Nội dung |
| :--- | :--- |
| **TÊN ĐỀ TÀI TIẾNG VIỆT** | **Xây dựng hệ thống phát hiện và phân tích xu hướng trực tuyến từ dữ liệu mạng xã hội tiếng Việt sử dụng thuật toán gom cụm và mô hình ngôn ngữ lớn** |
| **TÊN ĐỀ TÀI TIẾNG ANH** | **Developing an Online Trend Detection and Analysis System from Vietnamese Social Media Data Using Clustering Algorithms and Large Language Models** |
| **Cán bộ hướng dẫn** | TS. Đỗ Trọng Hợp – Khoa Công nghệ Phần mềm, Trường ĐH Công nghệ Thông tin, ĐHQG-HCM |
| **Thời gian thực hiện** | Từ ngày 21/09/2026 đến ngày 17/01/2027 |
| **Sinh viên thực hiện** | Quách Gia Kiệt – MSSV: 23520819 |

---

## NỘI DUNG ĐỀ TÀI

### 1. Tổng quan đề tài

**a) Bối cảnh thực tế:**
Tại Việt Nam, với hơn 76,2 triệu người dùng mạng xã hội (chiếm gần 75% dân số), các nền tảng trực tuyến như Facebook, TikTok, YouTube và các trang báo điện tử đã trở thành kênh thông tin và thảo luận chính yếu của người dân. Các sự kiện, trào lưu và luồng dư luận có thể bùng phát chỉ trong vài giờ, tác động trực tiếp và sâu rộng đến nhận thức cộng đồng, các chiến dịch truyền thông - tiếp thị của doanh nghiệp cũng như công tác quản trị rủi ro thương hiệu.

**b) Các đề tài và nghiên cứu khoa học liên quan:**
- Các nghiên cứu truyền thống về phát hiện và theo dõi chủ đề (TDT) chủ yếu dựa trên kỹ thuật phát hiện tần suất từ khóa đột biến theo thời gian (như TF-IDF cải tiến, Bursty Keyword Detection). Tuy nhiên, các phương pháp này phần lớn chỉ thử nghiệm trên một nền tảng đơn lẻ (chủ yếu là Twitter) và dựa vào tần suất xuất hiện bề mặt của từ ngữ hơn là hiểu bản chất ngữ nghĩa.
- Các mô hình học không giám sát kinh điển như Phân bổ Dirichlet tiềm ẩn (LDA) gặp nhiều hạn chế khi áp dụng trên mạng xã hội tiếng Việt do đặc thù văn bản ngắn, nhiều từ lóng, teencode, viết tắt và ngữ pháp phi chuẩn.
- Các nghiên cứu hiện đại sử dụng mô hình nhúng câu kết hợp thuật toán gom cụm (như K-Means, DBSCAN) đã cải thiện khả năng hiểu ngữ nghĩa. Tuy nhiên, K-Means bắt buộc phải biết trước số lượng cụm k (không khả thi với luồng dữ liệu mạng xã hội biến động liên tục), trong khi DBSCAN khó thích ứng với dữ liệu có mật độ phân bố không đồng đều giữa các chủ đề.

**c) Các sản phẩm và giải pháp hiện có trên thị trường:**
- Các công cụ của từng nền tảng (như Google Trends, TikTok Creative Center): Cung cấp số liệu thống kê tìm kiếm hoặc trào lưu nội bộ của riêng nền tảng đó với độ trễ thấp. Tuy nhiên, các công cụ này hoạt động độc lập, không thể liên kết ngữ nghĩa giữa các nền tảng khác nhau và thiếu các phân tích ngữ cảnh tiếng Việt chuyên sâu.
- Các nền tảng lắng nghe mạng xã hội thương mại (như YouNet SocialTrend, Buzzmetrics, Kompa, Reputa): Đây là các giải pháp Social Listening chuyên nghiệp, mạnh mẽ và toàn diện dành cho các tập đoàn, doanh nghiệp lớn. Tuy nhiên, các hệ thống này vận hành dưới dạng dịch vụ phần mềm đóng kín với chi phí bản quyền rất cao, cơ chế thuật toán và luồng xử lý là hộp đen, khó tiếp cận cho nghiên cứu học thuật, lập trình viên cá nhân hoặc các đơn vị có ngân sách hạn chế. Đồng thời, các giải pháp này chưa cung cấp cơ chế tự triển khai linh hoạt kết hợp tùy biến mô hình ngôn ngữ lớn (LLM) theo cơ chế tự quản lý khóa API (BYOK).

**d) Thực trạng, hạn chế và lý do thực hiện đề tài:**
Từ việc khảo sát các nghiên cứu khoa học và sản phẩm thực tế, đề tài nhận thấy những khoảng trống kỹ thuật và nhu cầu thực tiễn cần giải quyết:
1. Việc thu thập dữ liệu mạng xã hội không kiểm soát (cào toàn bộ Internet) là không khả thi về chi phí hạ tầng và khiến dữ liệu bị phân tán, loãng, khó hình thành các cụm ngữ nghĩa đủ dày. Do đó, cần xây dựng cơ chế thu thập dữ liệu mục tiêu có cấu hình linh hoạt từ các Fanpage, Kênh video và Trang báo điện tử uy tín, sôi động để tạo nguồn dữ liệu đầu vào đậm đặc, chất lượng cao cho thuật toán gom cụm.
2. Cần xây dựng một hệ thống xử lý dữ liệu (Apache Kafka, PySpark) kết hợp mô hình nhúng tiếng Việt và thuật toán gom cụm mật độ tự thích ứng (HDBSCAN) để tự động phát hiện các xu hướng mới nổi gần thời gian thực mà không cần khai báo trước từ khóa hay số lượng cụm, đồng thời tích hợp cơ chế khử trùng lặp để theo dõi vòng đời xu hướng qua nhiều chu kỳ.
3. Cần xây dựng giải pháp mã nguồn mở hoàn chỉnh, tự triển khai và hỗ trợ cơ chế tự quản lý khóa API cho mô hình ngôn ngữ lớn (BYOK). Bằng cách chỉ gửi đại diện các cụm xu hướng đã gom cho mô hình ngôn ngữ lớn thay vì từng bài viết đơn lẻ, hệ thống trích xuất được thông tin cấu trúc sâu (tóm tắt diễn biến, sắc thái cảm xúc, cảnh báo rủi ro, kịch bản hành động) với chi phí token tối ưu nhất.

Chính vì vậy, việc thực hiện đề tài “Xây dựng hệ thống phát hiện và phân tích xu hướng trực tuyến từ dữ liệu mạng xã hội tiếng Việt sử dụng thuật toán gom cụm và mô hình ngôn ngữ lớn” là hoàn toàn cấp thiết, có tính khoa học và giá trị ứng dụng thực tiễn cao.

---

### 2. Mục tiêu của đề tài

• Xây dựng hệ thống mã nguồn mở tự động thu thập dữ liệu văn bản tiếng Việt mục tiêu từ 4 nguồn trực tuyến: Facebook, TikTok, YouTube và Báo chí điện tử.
• Tự động phát hiện và xếp hạng các cụm xu hướng theo mật độ ngữ nghĩa gần thời gian thực mà không cần định trước từ khóa hay số lượng cụm.
• Theo dõi vòng đời và hợp nhất xu hướng qua nhiều chu kỳ thu thập dữ liệu bằng giải thuật khử trùng lặp đa tiêu chí.
• Phân tích đa chiều nội dung xu hướng bằng mô hình ngôn ngữ lớn ở cấp độ cụm: tự động tóm tắt diễn biến, phân loại cảm xúc, cảnh báo mức độ rủi ro và gợi ý kịch bản hành động.
• Xây dựng giao diện Web Dashboard trực quan phục vụ theo dõi xu hướng đa nền tảng và hỗ trợ người dùng ra quyết định.

Cải tiến so với thực trạng:
• Về nguồn dữ liệu: Tổng hợp và liên kết ngữ nghĩa đa nền tảng theo cơ chế thu thập mục tiêu linh hoạt, khắc phục tình trạng dữ liệu bị phân tán và rời rạc của các công cụ đơn lẻ.
• Về cơ chế phát hiện: Tự động nhận diện các xu hướng mới nổi dựa trên mật độ ngữ nghĩa thay vì phụ thuộc vào danh sách từ khóa cố định có sẵn hay phải gán trước số lượng cụm.
• Về tính ứng dụng và khả năng tiếp cận: Cung cấp giải pháp mã nguồn mở, tự triển khai với chi phí 0 đồng tiền bản quyền phần mềm, kết hợp mô hình ngôn ngữ lớn trích xuất thông tin hành động chuyên sâu thay vì chỉ dừng lại ở các số liệu thống kê tương tác thô.

---

### 3. Phương pháp thực hiện

Hệ thống được thiết kế theo kiến trúc phân tầng gồm 4 tầng chính:
- Tầng thu thập dữ liệu: Các worker thu thập dữ liệu mục tiêu từ 4 nguồn (Facebook, TikTok, YouTube, Báo chí điện tử) đẩy vào các topic trên Apache Kafka.
- Tầng xử lý dữ liệu: Apache Spark (PySpark) thực hiện đọc dữ liệu theo từng chu kỳ ngắn từ Kafka, chuẩn hóa schema, làm sạch văn bản tiếng Việt, lọc bài viết spam hoặc không đạt ngưỡng tương tác.
- Tầng phân tích và AI:
  - Chuyển đổi nội dung văn bản thành vector đặc trưng ngữ nghĩa thông qua mô hình nhúng câu tiếng Việt.
  - Gom cụm mật độ tự thích ứng bằng giải thuật HDBSCAN và loại bỏ điểm dữ liệu nhiễu.
  - Tính điểm xếp hạng xu hướng đa tiêu chí và khử trùng lặp qua các chu kỳ để theo dõi vòng đời xu hướng.
  - Trích xuất thông tin chuyên sâu cấp cụm bằng mô hình ngôn ngữ lớn (LLM) theo cấu trúc chuẩn hóa.
- Tầng lưu trữ và phục vụ ứng dụng: Lưu trữ dữ liệu xu hướng và siêu dữ liệu vào MongoDB, cung cấp RESTful API và giao diện Web Dashboard phục vụ người dùng cuối.

---

### 4. Các nội dung chính và giới hạn của đề tài

Các nội dung thực hiện chính:
• Thu thập dữ liệu đa nguồn:
  - Xây dựng module tự động cào bài viết và tương tác từ danh sách các Fanpage và Nhóm công khai trên Facebook.
  - Tích hợp YouTube Data API v3 để thu thập tiêu đề video, nội dung mô tả và bình luận thịnh hành.
  - Tích hợp dịch vụ Apify để thu thập thông tin video và hashtag phổ biến trên TikTok.
  - Khai thác luồng tin RSS kết hợp bóc tách nội dung bài viết từ các trang báo điện tử uy tín.
  - Cài đặt cơ chế điều tiết lưu lượng, quản lý proxy và đẩy toàn bộ dữ liệu thô vào các topic trên Apache Kafka.

• Tiền xử lý dữ liệu và lọc nhiễu:
  - Lập trình pipeline xử lý dữ liệu bằng Apache Spark (PySpark) để đọc dữ liệu định kỳ từ Kafka.
  - Chuẩn hóa dữ liệu từ các nền tảng khác nhau về một cấu trúc JSON đồng nhất.
  - Tiền xử lý văn bản tiếng Việt gồm tách từ, loại bỏ ký tự rác, chuẩn hóa teencode và loại bỏ các nội dung spam, quảng cáo hoặc bài viết dưới ngưỡng tương tác tối thiểu.

• Phân tích xu hướng và AI:
  - Chuyển đổi văn bản thành vector đặc trưng ngữ nghĩa bằng mô hình nhúng câu tiếng Việt.
  - Cài đặt giải thuật gom cụm mật độ tự thích ứng HDBSCAN để tự động nhóm các bài viết theo chủ đề thịnh hành và loại bỏ điểm dữ liệu nhiễu.
  - Xây dựng hàm chấm điểm xu hướng đa tiêu chí kết hợp giữa lượng tương tác, độ mới và độ phủ thông tin trên các nền tảng.
  - Hiện thực giải thuật khử trùng lặp nhằm liên kết và theo dõi vòng đời xu hướng qua nhiều chu kỳ xử lý liên tiếp.
  - Thiết kế Prompt chuyên sâu và tích hợp mô hình ngôn ngữ lớn (LLM) để phân tích cấp cụm, tự động tóm tắt diễn biến, phân loại cảm xúc, cảnh báo rủi ro truyền thông và gợi ý kịch bản phản hồi.

• Phát triển ứng dụng và giao diện:
  - Thiết kế cơ sở dữ liệu MongoDB lưu trữ chi tiết các cụm xu hướng, siêu dữ liệu bài viết và kết quả phân tích có cấu trúc.
  - Xây dựng hệ thống RESTful API phục vụ truy vấn, tìm kiếm và lọc dữ liệu xu hướng.
  - Phát triển giao diện Web Dashboard trực quan hiển thị biểu đồ phân bố nguồn, bảng xếp hạng xu hướng gần thời gian thực, bộ lọc thông minh và trang chi tiết xu hướng.

Giới hạn của đề tài:
• Về phạm vi dữ liệu: Đề tài chỉ thu thập và xử lý các nội dung văn bản tiếng Việt công khai trên 4 nền tảng (Facebook, TikTok, YouTube, Báo chí điện tử) thông qua danh sách các nguồn mục tiêu được cấu hình; không thu thập dữ liệu từ các hội nhóm kín hoặc tài khoản cá nhân riêng tư.
• Về cơ chế vận hành: Hệ thống vận hành theo mô hình xử lý theo chu kỳ (từ 15 đến 30 phút một lần), đảm bảo tính gần thời gian thực và tối ưu hóa chi phí tính toán của mô hình ngôn ngữ lớn.

Kịch bản Demo hệ thống:
• Màn hình tổng quan xu hướng: Hiển thị bảng xếp hạng các xu hướng thịnh hành cập nhật liên tục, kèm biểu đồ phân bố nguồn dữ liệu (Facebook / TikTok / YouTube / Báo chí) và tổng lượng tương tác.
• Màn hình lọc và tìm kiếm thông minh: Cho phép lọc xu hướng theo nền tảng, theo sắc thái cảm xúc (Tích cực / Tiêu cực / Trung tính) và theo mức độ rủi ro (An toàn / Cần lưu ý / Rủi ro cao).
• Màn hình chi tiết xu hướng: Hiển thị nội dung tóm tắt diễn biến do mô hình ngôn ngữ lớn sinh ra, bộ từ khóa liên quan, danh sách các bài viết gốc đính kèm và kịch bản gợi ý hành động cho truyền thông/marketing.

Phương pháp đánh giá hệ thống dự kiến:
• Kiểm thử chức năng phần mềm toàn trình: Đánh giá độ chính xác và tính toàn vẹn dữ liệu xuyên suốt từ các bot thu thập, đẩy qua Apache Kafka, xử lý trên PySpark, lưu vào MongoDB và hiển thị trực quan trên Web Dashboard.
• Đo đạc hiệu năng kỹ thuật hệ thống: Đo đạc thông lượng xử lý dữ liệu (số bài viết xử lý được trong một giây), độ trễ toàn trình của từng chu kỳ (tính từ khi dữ liệu vào Kafka đến khi hiển thị kết quả) và khả năng chịu tải của đường ống dữ liệu.
• Đánh giá định lượng thuật toán gom cụm: Sử dụng tập dữ liệu thực tế thu thập từ 4 nền tảng (khoảng 30.000 – 50.000 bài viết) để đo đạc chất lượng gom cụm thông qua các chỉ số chuẩn mực: độ đặc và độ phân tách mật độ (chỉ số DBCV, Silhouette Score) và độ chính xác phát hiện sự kiện so với tập dữ liệu gán nhãn mẫu (chỉ số ARI).
• Đánh giá chất lượng đầu ra của mô hình ngôn ngữ lớn: Đo đạc tỷ lệ phản hồi tuân thủ đúng lược đồ JSON cấu trúc (Structured Output Parsing Rate), độ chính xác phân loại sắc thái cảm xúc và tính liên quan của các kịch bản tóm tắt diễn biến xu hướng.

---

### 5. Kế hoạch thực hiện

| Thời gian | Nội dung công việc | Kết quả dự kiến | Người thực hiện |
| :--- | :--- | :--- | :---: |
| **Giai đoạn 1**<br>*(Tuần 1 - 4)*<br>21/09 – 18/10/2026 | - Khảo sát kiến trúc tổng thể hệ thống.<br>- Hoàn thiện các module thu thập dữ liệu mục tiêu: Facebook, YouTube API, TikTok (Apify), News RSS.<br>- Thiết lập Apache Kafka tiếp nhận dữ liệu.<br>- Vận hành thử nghiệm thu thập tập dữ liệu thô ban đầu từ 4 nền tảng. | - Bộ mã nguồn thu thập dữ liệu từ 4 nền tảng.<br>- Apache Kafka sẵn sàng nhận luồng dữ liệu thô.<br>- Tập dữ liệu mạng xã hội ban đầu (khoảng 30.000 – 50.000 bài viết) phục vụ kiểm thử. | Quách Gia Kiệt |
| **Giai đoạn 2**<br>*(Tuần 5 - 9)*<br>19/10 – 22/11/2026 | - Xây dựng pipeline Apache Spark (PySpark) tiền xử lý, chuẩn hóa và lọc nhiễu văn bản tiếng Việt.<br>- Tích hợp mô hình Text Embedding tiếng Việt.<br>- Cài đặt giải thuật gom cụm tự thích ứng HDBSCAN và hàm chấm điểm xu hướng đa tiêu chí.<br>- Xây dựng tập nhãn sự kiện mẫu và đo đạc các chỉ số đánh giá thuật toán gom cụm (DBCV, Silhouette, ARI). | - Pipeline PySpark xử lý dữ liệu hoàn chỉnh.<br>- Module gom cụm và xếp hạng xu hướng hoạt động ổn định.<br>- Bộ dữ liệu chuẩn hóa kèm kết quả thực nghiệm đo đạc chỉ số DBCV, Silhouette và ARI. | Quách Gia Kiệt |
| **Giai đoạn 3**<br>*(Tuần 10 - 13)*<br>23/11 – 20/12/2026 | - Hiện thực giải thuật khử trùng lặp và theo dõi vòng đời xu hướng qua các chu kỳ.<br>- Thiết kế Prompt và tích hợp mô hình ngôn ngữ lớn (LLM) phân tích chuyên sâu cấp cụm theo cấu trúc chuẩn hóa.<br>- Thiết kế cơ sở dữ liệu MongoDB và xây dựng RESTful API backend. | - Module khử trùng lặp và theo dõi xu hướng.<br>- Module LLM phân tích trích xuất dữ liệu chuẩn hóa.<br>- Hệ thống API backend và CSDL MongoDB. | Quách Gia Kiệt |
| **Giai đoạn 4**<br>*(Tuần 14 - 15)*<br>21/12/2026 – 03/01/2027 | - Phát triển giao diện Web Dashboard (Tổng quan, Bộ lọc thông minh, Chi tiết xu hướng).<br>- Tích hợp toàn trình và triển khai hệ thống vận hành trên dữ liệu thực tế liên tục.<br>- Tiến hành kiểm thử chức năng toàn trình và đo đạc hiệu năng kỹ thuật (thông lượng, độ trễ). | - Ứng dụng Web Dashboard hoàn chỉnh, trực quan.<br>- Báo cáo kiểm thử chức năng, đo đạc hiệu năng kỹ thuật và tỷ lệ trích xuất JSON của mô hình ngôn ngữ lớn. | Quách Gia Kiệt |
| **Giai đoạn 5**<br>*(Tuần 16 - 17)*<br>04/01 – 17/01/2027 | - Tổng hợp toàn bộ kết quả thực nghiệm và hoàn thiện cuốn báo cáo Khóa luận tốt nghiệp.<br>- Đóng gói sản phẩm, mã nguồn và tài liệu kỹ thuật.<br>- Chuẩn bị slide báo cáo, video và kịch bản demo bảo vệ trước Hội đồng. | - Cuốn báo cáo Khóa luận tốt nghiệp hoàn chỉnh.<br>- Slide thuyết trình và kịch bản demo sẵn sàng cho buổi bảo vệ. | Quách Gia Kiệt |

---

| Xác nhận của CBHD | TP. HCM, ngày 21 tháng 09 năm 2026<br>**Sinh viên thực hiện** |
| :---: | :---: |
| *(Ký tên và ghi rõ họ tên)*<br><br><br><br>**TS. Đỗ Trọng Hợp** | *(Ký tên và ghi rõ họ tên)*<br><br><br><br>**Quách Gia Kiệt** |
