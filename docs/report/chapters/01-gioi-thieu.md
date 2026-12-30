# Chương 1. GIỚI THIỆU ĐỀ TÀI

## 1.1. Lý do chọn đề tài

Tại Việt Nam, với hơn 76,2 triệu người dùng mạng xã hội (chiếm gần 75% dân số) [1], các nền tảng trực tuyến như Facebook, TikTok, YouTube, Threads và hệ thống báo chí điện tử đã trở thành kênh tiếp nhận và trao đổi thông tin chủ đạo. Nhiều sự kiện xã hội, trào lưu giải trí hay luồng dư luận có thể bùng phát chỉ trong vài giờ, tác động trực tiếp đến nhận thức cộng đồng, hoạt động truyền thông của doanh nghiệp và công tác quản trị rủi ro thương hiệu.

Tuy nhiên, việc theo dõi và tổng hợp diễn biến dư luận trên không gian mạng Việt Nam hiện vẫn gặp ba trở ngại rõ rệt:

1. **Thông tin phân mảnh và quá tải:** Cùng một sự kiện thường xuất hiện đồng thời trên nhiều nền tảng với định dạng khác nhau (bài viết ngắn, bình luận, video ngắn, bài báo điện tử). Việc theo dõi thủ công tốn nhiều thời gian và dễ bỏ sót các diễn biến mới phát sinh ở những kênh nhỏ hơn.
2. **Hạn chế của cách lọc theo từ khóa và văn bản mạng tiếng Việt:** Tìm kiếm theo danh sách từ khóa cố định chỉ phù hợp khi người dùng đã biết trước sự kiện cần theo dõi, khó phát hiện các chủ đề bất ngờ. Bên cạnh đó, văn bản mạng xã hội tiếng Việt thường ngắn, nhiều từ lóng, viết tắt, trộn lẫn tiếng Anh và chứa lượng lớn nội dung nhiễu, khiến các phương pháp thống kê từ khóa truyền thống dễ cho kết quả sai lệch.
3. **Rào cản tiếp cận của các nền tảng thương mại và thách thức kỹ thuật:** Các dịch vụ lắng nghe xã hội (Social Listening) chuyên nghiệp trên thị trường có chi phí bản quyền cao và vận hành đóng, khó tiếp cận với nhóm nghiên cứu, doanh nghiệp vừa và nhỏ hoặc đơn vị cần tự chủ dữ liệu. Về mặt kỹ thuật, dữ liệu mạng xã hội luôn tồn tại song song các chủ đề lớn kéo dài hàng nghìn bài viết bên cạnh các sự kiện mới bùng phát chỉ vài chục bài; đồng thời, một cụm bài viết đông chưa chắc đã là một xu hướng nếu đó chỉ là chủ đề được bàn luận đều đặn hằng ngày.

Xuất phát từ các nhu cầu thực tiễn và khoảng trống kỹ thuật trên, đề tài **"Xây dựng hệ thống phát hiện và phân tích xu hướng trực tuyến từ dữ liệu mạng xã hội tiếng Việt sử dụng thuật toán gom cụm và mô hình ngôn ngữ lớn"** được thực hiện nhằm xây dựng một hệ thống tự triển khai (self-hosted) có khả năng thu thập dữ liệu đa nguồn, phát hiện xu hướng dựa trên ngữ nghĩa và theo dõi vòng đời sự kiện theo thời gian.

---

## 1.2. Mục tiêu đề tài

Khóa luận hướng đến bốn mục tiêu cụ thể:

- **Xây dựng pipeline thu thập và tiền xử lý dữ liệu đa nguồn:** Thu thập tự động dữ liệu văn bản tiếng Việt công khai từ nhiều nền tảng trực tuyến tiêu biểu (Threads, TikTok, YouTube, Facebook công khai và báo chí điện tử RSS) theo danh sách nguồn mục tiêu có thể cấu hình linh hoạt; chuẩn hóa dữ liệu và lọc nhiễu theo chu kỳ có thể lặp lại kết quả.
- **Phát hiện chủ đề đa tỷ lệ và theo dõi vòng đời xu hướng:** Tự động gom nhóm các bài viết theo ngữ nghĩa mà không cần khai báo trước từ khóa hay số lượng cụm; giải quyết bài toán tách sự kiện quy mô nhỏ mà không làm vỡ các chủ đề lớn; liên kết chủ đề qua các chu kỳ, phát hiện đột biến theo khung giờ và quản lý trạng thái vòng đời xu hướng.
- **Phân tích nội dung bằng mô hình ngôn ngữ lớn (LLM):** Ứng dụng LLM ở cấp độ cụm trên các bài viết đại diện (hỗ trợ cấu hình linh hoạt nhà cung cấp LLM) để phân loại phạm vi sự kiện, tóm tắt diễn biến, phân tích sắc thái cảm xúc, đánh giá mức độ rủi ro và gợi ý hướng xử lý theo cấu trúc JSON cố định.
- **Hoàn thiện hệ thống phần mềm và kiểm chứng thực nghiệm:** Thiết kế và triển khai tầng điều phối xử lý, cơ sở dữ liệu, hai ứng dụng web tách biệt (website quản trị và website người dùng trendgi.io.vn), đồng thời thực nghiệm đối chứng thuật toán và kiểm thử toàn bộ hệ thống trên dữ liệu thực tế tiếng Việt.

---

## 1.3. Đối tượng và phạm vi nghiên cứu

- **Đối tượng nghiên cứu:** Các bài viết, tiêu đề, mô tả, bình luận và metadata công khai tiếng Việt trên năm nguồn trực tuyến (Threads, TikTok, YouTube, Facebook công khai và báo chí điện tử); cùng các kỹ thuật biểu diễn ngữ nghĩa văn bản (embedding), gom cụm chủ đề, phát hiện đột biến chuỗi thời gian và phân tích có cấu trúc bằng LLM.
- **Phạm vi nội dung và giới hạn:** Đề tài tập trung phát hiện và theo dõi xu hướng trên dữ liệu văn bản công khai thông qua danh sách nguồn mục tiêu cấu hình trước; không thu thập dữ liệu từ hội nhóm kín, tài khoản riêng tư hay dữ liệu cá nhân nhạy cảm. Hình ảnh và phụ đề video chỉ được khai thác bổ trợ (OCR, transcript) để làm giàu văn bản. Hệ thống vận hành theo mô hình xử lý batch theo chu kỳ nhằm tối ưu chi phí và đảm bảo khả năng lặp lại kết quả; các đánh giá định lượng trên tập dữ liệu ~66.000 bài là đánh giá trên tập dữ liệu lịch sử đã thu thập sẵn (backtest), không đại diện cho cam kết độ trễ thời gian thực tuyệt đối.
- **Phạm vi kỹ thuật:** Hệ thống gồm các thành phần độc lập có thể tự triển khai trên máy chủ riêng, bao gồm tầng thu thập dữ liệu đa nguồn, tầng xử lý và phân tích dữ liệu, tầng điều phối xử lý cùng hai giao diện web tách biệt cho quản trị viên và người dùng cuối.

---

## 1.4. Các nghiên cứu và sản phẩm liên quan

### 1.4.1. Các nghiên cứu học thuật liên quan

- **Topic Detection and Tracking (TDT) [2]:** Là chương trình nghiên cứu đặt nền móng cho bài toán phát hiện và theo dõi chủ đề từ luồng tin tức trực tuyến. Các phương pháp giai đoạn đầu chủ yếu dựa trên thống kê tần suất từ vựng theo thời gian (như TF-IDF cải tiến hoặc *Bursty Keyword Detection*). Tuy có tốc độ nhanh, nhóm phương pháp này hoạt động ở mức bề mặt từ ngữ, dễ bị nhiễu trước từ đồng nghĩa hoặc từ lóng, và phần lớn chỉ thử nghiệm trên báo chí hoặc một nền tảng đơn lẻ như Twitter.
- **LDA, K-Means và DBSCAN:** **Latent Dirichlet Allocation (LDA)** [3] được ứng dụng rộng rãi để mô hình hóa chủ đề ẩn, nhưng do dựa trên mô hình túi từ (bag-of-words) và yêu cầu định trước số chủ đề $K$, chất lượng suy giảm mạnh trên văn bản ngắn của mạng xã hội tiếng Việt. Các thuật toán gom cụm dựa trên embedding như K-Means hay DBSCAN cải thiện khả năng hiểu ngữ nghĩa, song K-Means vẫn cần biết trước số cụm $K$, còn DBSCAN khó thích ứng khi mật độ giữa các chủ đề chênh lệch lớn.
- **BERTopic [4] và BERTrend [5]:** BERTopic trở thành khung mô hình hóa chủ đề phổ biến nhờ thiết kế mô-đun kết hợp embedding ngữ nghĩa, giảm chiều UMAP, gom cụm mật độ phân cấp HDBSCAN (không cần định trước số cụm) và trích từ khóa bằng c-TF-IDF. Mở rộng từ hướng này, BERTrend theo dõi tín hiệu chủ đề qua các lát cắt thời gian để phân loại chủ đề yếu, chủ đề mạnh và nhiễu. Tuy nhiên, trên dữ liệu mạng xã hội tiếng Việt có độ chênh lệch kích thước cụm lên đến gần 100 lần (chủ đề lớn vài nghìn bài tồn tại song song sự kiện mới vài chục bài), việc ép chiều bằng UMAP làm suy giảm độ phân tách của sự kiện nhỏ, còn một ngưỡng kích thước cụm tối thiểu duy nhất của HDBSCAN buộc phải đánh đổi giữa việc bỏ sót sự kiện nhỏ và làm vỡ cụm lớn.

### 1.4.2. Các sản phẩm hiện có trên thị trường

Trên thực tế, các công cụ theo dõi xu hướng hiện nay chia thành hai nhóm chính:

- **Công cụ thống kê theo nền tảng đơn lẻ** (như *Google Trends*, *TikTok Creative Center*): Cung cấp số liệu tìm kiếm hoặc trào lưu nội bộ của riêng nền tảng đó với độ trễ thấp và dễ sử dụng. Tuy nhiên, các công cụ này hoạt động độc lập, không liên kết ngữ nghĩa cùng một sự kiện giữa nhiều nền tảng và thiếu phần tóm tắt diễn biến hay đánh giá rủi ro theo ngữ cảnh tiếng Việt.
- **Nền tảng lắng nghe xã hội thương mại** (như *YouNet SocialTrend*, *Buzzmetrics*, *Kompa*, *Reputa* tại Việt Nam hoặc *Brandwatch*, *Meltwater* ở quốc tế): Cung cấp khả năng thu thập đa nền tảng và báo cáo chuyên sâu cho doanh nghiệp lớn. Nhược điểm là chi phí bản quyền cao, vận hành theo mô hình dịch vụ đóng (hộp đen thuật toán), không hỗ trợ tự triển khai và khó tùy biến nhà cung cấp LLM theo nhu cầu.

Bảng 1.1 tổng hợp so sánh các nhóm giải pháp hiện có với hệ thống đề xuất trong khóa luận.

**Bảng 1.1:** So sánh các nền tảng hiện có với hệ thống đề xuất.

| Tiêu chí so sánh | Google Trends / TikTok Creative Center | YouNet SocialTrend / Kompa / Buzzmetrics | Hệ thống đề xuất |
| :--- | :--- | :--- | :--- |
| **Liên kết đa nền tảng** | Không (độc lập từng nền tảng) | Có | Có (5 nguồn: mạng xã hội và báo chí) |
| **Phát hiện không cần từ khóa trước** | Giới hạn theo xu hướng nội bộ | Chủ yếu dựa trên bộ từ khóa/dự án cấu hình | Có (gom cụm ngữ nghĩa kết hợp từ vựng) |
| **Theo dõi vòng đời xu hướng** | Biểu đồ lượng tìm kiếm cơ bản | Có (báo cáo phân tích theo chiến dịch) | Có (phát hiện đột biến và vòng đời đa sóng) |
| **Tóm tắt và đánh giá bằng LLM** | Không | Giới hạn hoặc theo gói dịch vụ đóng | Có (cấu trúc JSON, cấu hình nhà cung cấp linh hoạt) |
| **Tự triển khai và mã nguồn mở** | Không | Không (SaaS thương mại, chi phí cao) | Có (đóng gói Docker, minh bạch thuật toán) |

### 1.4.3. Điểm mới của đề tài

Từ khoảng trống của các nghiên cứu và sản phẩm trên, khóa luận đóng góp ba điểm chính:

1. **Cải tiến phương pháp gom cụm đa tỷ lệ cho dữ liệu tiếng Việt:** Từ thực nghiệm chẩn đoán hạn chế của đường cơ sở UMAP + HDBSCAN, đề tài đề xuất áp dụng **phương pháp gom cụm đồ thị thung lũng mật độ hai tầng (*Two-Scale Density-Valley Graph Clustering*, gọi tắt là Valley Carve)** kết hợp các thuật toán đồ thị kinh điển, giữ nguyên không gian embedding 1024 chiều cùng đặc trưng TF-IDF, đồng thời hỗ trợ mở rộng phân tán trên Apache Spark mà vẫn giữ lớp trích từ khóa c-TF-IDF của BERTopic.
2. **Tách bạch chủ đề với xu hướng và theo dõi vòng đời ổn định:** Phân biệt rõ cụm chủ đề ngữ nghĩa với xu hướng thực thụ thông qua thống kê Z-score theo khung giờ dựa trên phân phối Poisson, cổng mềm đa nền tảng và Finite State Machine theo dõi vòng đời 24 giờ có cơ chế làm mượt, chống đếm sóng ảo.
3. **Hệ thống tự triển khai khép kín, tách biệt quản trị và công khai:** Xây dựng hoàn chỉnh từ tầng thu thập đa nguồn, pipeline xử lý theo checkpoint có thể lặp lại kết quả, tầng phân tích LLM cấu hình linh hoạt, đến website quản trị và website người dùng sử dụng cơ chế xếp hạng phân tầng dễ giải thích.

---

## 1.5. Phương pháp thực hiện

Để đạt được các mục tiêu đề ra, khóa luận triển khai song song ba phương pháp:

- **Phương pháp nghiên cứu lý thuyết:** Khảo sát tài liệu khoa học về mô hình hóa chủ đề (TDT, LDA, BERTopic, BERTrend), gom cụm mật độ (HDBSCAN) và phát hiện cộng đồng trên đồ thị (SNN, Louvain, CPM, Conductance), phát hiện bất thường chuỗi thời gian và kỹ thuật sinh đầu ra có cấu trúc với LLM.
- **Phương pháp kỹ thuật phần mềm:** Áp dụng quy trình phân tích yêu cầu, mô hình hóa Use Case, thiết kế kiến trúc gồm nhiều service độc lập, thiết kế cơ sở dữ liệu MongoDB và giao diện API; triển khai mã nguồn theo kiến trúc monorepo và đóng gói toàn bộ bằng Docker để đảm bảo nhất quán môi trường.
- **Phương pháp thực nghiệm và kiểm thử:** Thu thập dữ liệu mạng xã hội và báo chí tiếng Việt thực tế, xây dựng tập nhãn kiểm chuẩn cho các sự kiện đa tỷ lệ để đánh giá định lượng chất lượng gom cụm, độ ổn định vòng đời xu hướng và chất lượng phân tích của LLM; đồng thời thực hiện kiểm thử tự động trong Docker và đo đạc hiệu năng xử lý của hệ thống.

---

## 1.6. Bố cục khóa luận

Ngoài phần Mở đầu và Tài liệu tham khảo, nội dung khóa luận được tổ chức thành 7 chương:

- **Chương 1. Giới thiệu đề tài:** Trình bày lý do chọn đề tài, mục tiêu, đối tượng, phạm vi nghiên cứu, khảo sát các nghiên cứu và sản phẩm liên quan cùng phương pháp thực hiện.
- **Chương 2. Cơ sở lý thuyết:** Trình bày kiến thức nền tảng về bài toán phát hiện xu hướng, biểu diễn văn bản, gom cụm mật độ và đồ thị, phát hiện bất thường chuỗi thời gian, LLM và các công nghệ xây dựng hệ thống.
- **Chương 3. Phân tích thiết kế hệ thống:** Đặc tả yêu cầu chức năng, phi chức năng và quy tắc nghiệp vụ; mô hình hóa Use Case, kiến trúc tổng thể, thiết kế cơ sở dữ liệu và giao diện API.
- **Chương 4. Phương pháp phát hiện và theo dõi vòng đời xu hướng:** Trình bày chi tiết pipeline xử lý batch theo checkpoint, tiền xử lý và chọn lọc bài viết, phương pháp gom cụm đồ thị hai tầng Valley Carve cùng mở rộng trên Spark, khớp chủ đề liên chu kỳ, phát hiện đột biến, Finite State Machine quản lý vòng đời và phân tích bằng LLM.
- **Chương 5. Xây dựng hệ thống:** Trình bày cấu trúc dự án, môi trường triển khai, quá trình hiện thực các thành phần chính và kết quả giao diện của website quản trị cùng website người dùng (trendgi.io.vn).
- **Chương 6. Kết quả thực nghiệm:** Báo cáo tập dữ liệu thực nghiệm, kết quả đối chứng Valley Carve với UMAP + HDBSCAN, thử nghiệm gom cụm phân tán trên Spark, đánh giá vòng đời xu hướng, chất lượng phân tích LLM cùng kết quả kiểm thử và hiệu năng hệ thống.
- **Chương 7. Tổng kết:** Tóm lược các kết quả đạt được so với mục tiêu ban đầu, đánh giá ưu điểm, hạn chế của hệ thống và đề xuất hướng phát triển trong tương lai.
