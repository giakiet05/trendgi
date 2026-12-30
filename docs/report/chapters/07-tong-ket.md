# Chương 7. TỔNG KẾT

## 7.1. Kết quả đạt được

Đối chiếu với bốn mục tiêu đề ra ở Chương 1, khóa luận đã hoàn thành đầy đủ các hạng mục nghiên cứu thuật toán, xây dựng hệ thống phần mềm và kiểm chứng thực nghiệm trên dữ liệu thực tế tiếng Việt:

1. **Xây dựng pipeline thu thập và tiền xử lý dữ liệu đa nguồn:** Hệ thống vận hành ổn định 5 nguồn thu thập công khai tiếng Việt (Threads, TikTok, YouTube, Facebook công khai và báo chí điện tử RSS) theo danh sách seed channel cấu hình linh hoạt. Toàn bộ dữ liệu được đưa qua Kafka KRaft, chuẩn hóa văn bản tiếng Việt, lọc nhiễu và chống trùng lặp trước khi lưu vào MongoDB, ghi nhận hơn 72.000 bài viết thực tế trên môi trường triển khai.
2. **Phát hiện chủ đề đa tỷ lệ và theo dõi vòng đời xu hướng:** Từ chẩn đoán hạn chế của đường cơ sở UMAP + HDBSCAN khi nén chiều làm giảm k-NN purity của sự kiện nhỏ 10%–27%, khóa luận áp dụng phương pháp gom cụm đồ thị thung lũng mật độ hai tầng (**Valley Carve**) giữ nguyên không gian embedding 1024 chiều kết hợp TF-IDF và trích từ khóa c-TF-IDF. Trên tập dữ liệu backtest khoảng 66.000 bài viết (59 chu kỳ, 14 sự kiện kiểm chuẩn), Valley Carve nâng tỷ lệ kỳ vọng phát hiện từ 69,09% lên 78,18%, tách tốt các sự kiện quy mô nhỏ mà không phát sinh cụm nhiễu rác; phiên bản mở rộng trên Apache Spark khớp tuyệt đối với bản cục bộ. Ở tầng theo dõi xu hướng, cơ chế Z-score theo khung giờ kết hợp Finite State Machine đa sóng giúp giảm mạnh dao động trạng thái (từ 3,2 xuống 1,2 lần/ngày), giảm 71% đợt tăng giả và triệt tiêu lỗi kết thúc sớm giả cùng lỗi tách sự kiện trên tập kiểm thử.
3. **Phân tích nội dung có cấu trúc bằng LLM:** Hệ thống triển khai lớp phân tích LLM ở cấp độ cụm theo định dạng JSON cố định (phạm vi sự kiện, tóm tắt diễn biến, cảm xúc, mức độ rủi ro và gợi ý hướng xử lý), hỗ trợ cấu hình linh hoạt nhà cung cấp LLM và tiết kiệm chi phí nhờ cơ chế cache kết quả LLM theo nội dung bài viết mẫu. Kết quả đánh giá đạt 100% độ tập trung nội dung (*Focus*), 100% không lạc đề và 86,5% độ bám bằng chứng (*Faithfulness*).
4. **Hoàn thiện hệ thống phần mềm tự triển khai và kiểm thử:** Toàn bộ các service độc lập (tầng thu thập, Processor, API Server bằng Go, MongoDB, Redis Cache-Aside, Kafka, MinIO) cùng hai ứng dụng web tách biệt — website quản trị và website người dùng (trendgi.io.vn) — đã được tổ chức theo cấu trúc monorepo và đóng gói Docker. Hệ thống vượt qua tổng cộng 1.872 bài kiểm thử tự động trong Docker, xử lý cửa sổ đỉnh gần 20.000 bài trong dưới 20 giây và có quy trình sao lưu nén xác thực SHA-256.

---

## 7.2. Ưu điểm và hạn chế

### Ưu điểm

- **Tự chủ hạ tầng và minh bạch thuật toán:** Hệ thống thiết kế theo hướng tự triển khai (self-hosted), đóng gói bằng Docker, tách bạch rõ dữ liệu thu thập thô với dữ liệu sau xử lý và không phụ thuộc vào các nền tảng lắng nghe xã hội thương mại đóng.
- **Xử lý hiệu quả dữ liệu đa tỷ lệ và tách bạch chủ đề với xu hướng:** Valley Carve giữ lại được các sự kiện mới quy mô nhỏ mà không làm vỡ các chủ đề lớn, trong khi cơ chế đột biến theo khung giờ cùng Finite State Machine đa sóng giúp tránh nhầm lẫn các chủ đề bàn luận đều đặn hằng ngày thành xu hướng.
- **Kiểm soát chi phí LLM và dễ kiểm chứng lại kết quả:** Việc chỉ gọi LLM ở cấp độ cụm trên các bài viết đại diện kết hợp cache kết quả LLM theo nội dung bài viết mẫu giữ chi phí token ở mức thấp; mô hình xử lý batch theo checkpoint cho phép tái lập thực nghiệm và rà soát sai sót theo từng bước.
- **Chất lượng kỹ thuật phần mềm ổn định:** Các phân hệ tách biệt trách nhiệm rõ ràng, có cơ chế cô lập lỗi theo từng nguồn thu thập, dự phòng tự động khi ngắt Redis cache và độ phủ kiểm thử tự động cao trên toàn hệ thống.

### Hạn chế

- **Phụ thuộc chính sách chống thu thập của nền tảng nguồn:** Các bộ thu thập sử dụng trình duyệt tự động (TikTok, Threads, Facebook) vẫn chịu ảnh hưởng khi nền tảng gốc thay đổi giao diện, giới hạn tần suất truy cập hoặc hết hạn phiên đăng nhập, đòi hỏi giám sát và cập nhật định kỳ.
- **Độ trễ đặc thù của mô hình xử lý batch:** Hệ thống chạy gom cụm và cập nhật xu hướng theo chu kỳ (mặc định 6 giờ) nhằm cân bằng chi phí tính toán và tính ổn định của dữ liệu, chưa đáp ứng nhu cầu cảnh báo tức thời ở mức vài phút đối với các tin nóng diễn biến cực nhanh.
- **Chi phí tuần tự hóa PySpark RDD ở quy mô tải vừa:** Ở quy mô 16.000 bài viết, bản phân tán dùng PySpark RDD vẫn chậm hơn đáng kể so với thực thi cục bộ bằng BLAS do chi phí tuần tự hóa giữa JVM với Python và shuffle dữ liệu qua mạng; cơ chế phân tán hiện mới phát huy giá trị khi dữ liệu vượt giới hạn RAM một máy chủ.
- **Phạm vi khai thác đa phương thức còn giới hạn:** Pipeline hiện dựa chủ yếu vào văn bản, tiêu đề, bình luận cùng phần trích xuất bổ trợ (OCR ảnh, phụ đề có sẵn), chưa phân tích trực tiếp nội dung hình ảnh động hoặc âm thanh đối với các video ngắn không có phụ đề rõ ràng.

---

## 7.3. Hướng phát triển

Từ các hạn chế thực tế trên, khóa luận đề xuất bốn hướng cải tiến trọng tâm cho các giai đoạn tiếp theo:

- **Nâng cao độ chính xác của pipeline xử lý:** Tiếp tục cải thiện chất lượng gom cụm, khớp chủ đề và phân tích LLM thông qua thử nghiệm các mô hình embedding tối ưu hơn cho tiếng Việt mạng xã hội, cải tiến bước chọn mẫu đại diện và bổ sung cơ chế kiểm tra chéo nhận định với bài viết gốc, đồng thời mở rộng tập nhãn kiểm chuẩn qua nhiều tháng để đánh giá độ bền thuật toán.
- **Rút ngắn độ trễ theo hướng bán thời gian thực:** Bổ sung cơ chế gán cụm tăng dần (*incremental assignment*) cho các bài viết mới thu thập giữa hai chu kỳ gom cụm đầy đủ, cho phép phát hiện sớm các đợt bùng phát tin nóng mà không phải chạy lại toàn bộ pipeline nặng.
- **Mở rộng phân tích đa phương thức:** Tích hợp mô hình nhận dạng giọng nói tự động (ASR) cho tiếng Việt và mô hình thị giác ngôn ngữ (Vision-Language Model) nhằm khai thác đầy đủ ngữ cảnh của video ngắn trên TikTok, YouTube Shorts và các hình ảnh lan truyền ít chữ.
- **Tối ưu thực thi phân tán với Apache Arrow:** Chuyển đổi các bước tính toán vector trên Apache Spark từ PySpark RDD sang PySpark DataFrame kết hợp Apache Arrow và Pandas UDF để giảm chi phí tuần tự hóa JVM–Python, đồng thời nghiên cứu phân tán toàn phần bước phân hoạch cộng đồng đồ thị cho tập dữ liệu hàng trăm nghìn đến hàng triệu bài viết.
