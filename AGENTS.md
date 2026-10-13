# **AGENTS.md - Bộ Quy Chuẩn Vận Hành & Phát Triển Dự Án KLTN**

> **Dự án**: Xây dựng hệ thống phát hiện và phân tích xu hướng trực tuyến từ dữ liệu mạng xã hội tiếng Việt sử dụng thuật toán gom cụm và mô hình ngôn ngữ lớn  
> **Sinh viên thực hiện**: Quách Gia Kiệt – MSSV: 23520819 (Khoa Công nghệ Phần mềm, Trường ĐH Công nghệ Thông tin, ĐHQG-HCM)  
> **Cán bộ hướng dẫn**: TS. Đỗ Trọng Hợp  
> **Thời gian thực hiện**: 21/09/2026 – 17/01/2027  

---

## **1. Quy định viết tài liệu & Đề cương (Documentation & Writing Discipline)**

### **1.1. Kỷ luật ngôn ngữ & Hạn chế spam tiếng Anh trong ngoặc**
- **Văn phong học thuật tiếng Việt chuẩn mực**: Toàn bộ tài liệu báo cáo, đề cương chi tiết và tài liệu thuyết minh phải sử dụng tiếng Việt gãy gọn, học thuật, diễn đạt tự nhiên và liền mạch.
- **Tuyệt đối cấm spam tiếng Anh trong ngoặc `(...)`**:
  - Không chèn cụm dịch tiếng Anh ngay sau thuật ngữ tiếng Việt đã rõ nghĩa (ví dụ: cấm viết *thu thập dữ liệu mục tiêu (Targeted Data Ingestion)*, *mã nguồn mở tự triển khai (Open-Source, Self-Hosted Framework)*, *mô hình nhúng câu (Sentence Embedding)*...).
  - **Ngoại lệ cho phép**: Chỉ giữ lại các từ viết tắt chuẩn quốc tế phổ biến trong ngành khi xuất hiện lần đầu (ví dụ: *TDT, LLM, RSS, API, JSON, BYOK*) hoặc tên riêng của công nghệ, framework, thuật toán và nền tảng (ví dụ: *Facebook, TikTok, YouTube, Apache Kafka, PySpark, HDBSCAN, K-Means, DBSCAN, MongoDB, Google Trends*).
- **Dùng từ chuẩn xác, không phóng đại**: Dùng thuật ngữ *hệ thống* hoặc *khung hệ thống*, tuyệt đối không lạm dụng từ *hệ sinh thái* cho phạm vi đề tài tốt nghiệp.

### **1.2. Kỷ luật định dạng & In đậm tối giản (Minimal Bolding)**
- **In đậm có phân cấp chặt chẽ**:
  - Chỉ in đậm duy nhất:
    1. Tiêu đề mục chính dạng số: **`1. Tổng quan đề tài:`**, **`2. Mục tiêu của đề tài:`**, **`3. Phương pháp thực hiện:`**, **`4. Các nội dung chính và giới hạn của đề tài:`**, **`5. Kế hoạch thực hiện:`**.
    2. Tiêu đề mục con dạng chữ: **`a) Bối cảnh thực tế:`**, **`b) Các đề tài và nghiên cứu khoa học liên quan:`**, **`c) Các sản phẩm và giải pháp hiện có trên thị trường:`**, **`d) Thực trạng, hạn chế và lý do thực hiện đề tài:`**.
- **Cấm in đậm tràn lan trong thân bài**: Tuyệt đối không bôi đậm các cụm từ, câu văn hoặc đầu mục danh sách bên trong đoạn văn (như *Về nguồn dữ liệu:*, *Phân hệ thu thập:*, các số thứ tự con...).
- **Cấm văn phong "Key: Value" gượng ép trong văn bản**: Không trình bày đoạn văn theo kiểu liệt kê nhãn cứng nhắc (*1. Tên tiêu đề: Nội dung giải thích...*). Các luận điểm phải được viết thành các đoạn văn hoàn chỉnh, có tính kết nối lập luận logic.

### **1.3. Bảo toàn mẫu biểu & Kỷ luật tương tác Google Docs / Word**
- **Bảo toàn 100% cấu trúc Template của trường (UIT)**:
  - Mọi tài liệu mẫu đều có cấu trúc bảng biểu phân cấp: Bảng Header Quốc hiệu / Trường (1x2), Hộp nội dung đề tài (7x1), Bảng Kế hoạch thực hiện 16 tuần (6x4 lồng bên trong) và Bảng chữ ký xác nhận (1x2).
  - **Quy tắc tương tác Google Docs API**: Cấm tuyệt đối lệnh xóa trắng toàn trang (`deleteContentRange` từ đầu đến cuối) vì sẽ làm mất sạch đối tượng bảng (`Table structuralElements`). Mọi thao tác cập nhật phải thực hiện theo phương pháp **sửa phẫu thuật chính xác (Surgical Cell Update)** vào đúng vị trí ô cần chỉnh sửa.
- **Tiêu chuẩn file Word (.docx)**: Phải căn chỉnh lề chuẩn (trái 3cm, trên/dưới/phải 2cm), font chữ Times New Roman 13pt, khoảng cách dòng 1.2, viền bảng và đệm ô (cell margins) thanh lịch, chuyên nghiệp.

### **1.4. Tư duy định vị đề tài & Đánh giá công nghệ**
- **Định vị sản phẩm trọn vẹn (No Self-Nerfing)**: Đề tài được viết dưới tư cách là một hệ thống kỹ thuật hoàn chỉnh được thiết kế và xây dựng từ đầu cho Khóa luận tốt nghiệp, không mô tả như một bản nâng cấp chắp vá. Bài báo khoa học quốc tế (ISCI 2026) đóng vai trò là minh chứng bảo chứng chất lượng nghiên cứu tại buổi bảo vệ.
- **Đánh giá khách quan các giải pháp thương mại**: Tôn trọng các nền tảng Social Listening lớn trên thị trường (YouNet SocialTrend, Buzzmetrics, Kompa, Reputa) là các giải pháp doanh nghiệp toàn diện; chỉ ra điểm khác biệt cốt lõi của đề tài là xây dựng khung kiến trúc **mã nguồn mở, tự triển khai (Self-Hosted), tự chủ API key (BYOK)** giúp người dùng cá nhân, viện nghiên cứu và doanh nghiệp vừa và nhỏ làm chủ hoàn toàn pipeline dữ liệu mà không chịu chi phí bản quyền đóng kín.
- **Chiến lược thu thập dữ liệu mục tiêu thực tế (Targeted Ingestion)**: Không đặt kỳ vọng viễn vông vào việc cào toàn bộ Internet gây loãng dữ liệu; tập trung vào các tài khoản Threads, nhà sáng tạo TikTok, kênh YouTube và nguồn tin RSS công khai có độ sôi động cao để tạo mật độ ngữ nghĩa đậm đặc cho thuật toán gom cụm HDBSCAN.

### **1.5. Cơ chế đồng bộ hóa 3 kênh tài liệu**
Mọi thay đổi về nội dung đề tài phải được đồng bộ chính xác và tức thì trên 3 kênh:
1. **Google Doc trực tuyến** (Kênh trao đổi chính với GVHD).
2. **File Word `.docx`** trong thư mục `docs/` (Kênh nộp bản in chính thức theo chuẩn UIT).
3. **File Markdown `.md`** trong thư mục `docs/` (Kênh lưu trữ mã nguồn tài liệu của dự án).

---

## **2. Quy chuẩn Kiến trúc kỹ thuật & Tech Stack (Architecture & Tech Stack Standards)**

### **2.1. Mô hình kiến trúc Polyglot Monorepo**
- Cấu trúc thư mục dự án quản lý tập trung theo mô hình **Monorepo đa dịch vụ**, phân tách ranh giới rõ ràng giữa các tầng trách nhiệm:
  - `apps/scraper/`: Chứa bốn Go module và container độc lập (`threads/`, `tiktok/`, `youtube/`, `news/`) để thu thập dữ liệu mục tiêu.
  - `apps/processor/`: Chứa pipeline tính toán phân tán PySpark, gom cụm HDBSCAN và mô-đun LLM.
  - `apps/server/`: Dịch vụ RESTful API phục vụ truy vấn dữ liệu từ MongoDB và điều khiển pipeline qua kênh nội bộ.
  - `apps/dashboard/`: Giao diện React và Vite trực quan hóa xu hướng.
  - `packages/`: Chứa các schema / contract dữ liệu hoặc thư viện dùng chung (nếu có).
  - `deploy/`: Cấu hình Docker Compose triển khai hạ tầng phụ trợ (Kafka, MongoDB, Spark).

### **2.2. Phân định công nghệ (Go vs. Python vs. TypeScript)**
- **Golang (Go)**:
  - Sử dụng cho toàn bộ **Tầng thu thập dữ liệu (Ingestion Workers)** và **Backend API Service**.
  - Tận dụng Goroutines xử lý I/O mạng song song, hướng tới mức chiếm dụng RAM dưới 30 MB mỗi worker theo SRS, khởi động nhanh, định kiểu tường minh và quản lý rate limit/proxy tin cậy.
- **Python**:
  - Sử dụng độc quyền cho **Tầng xử lý phân tán & Trí tuệ nhân tạo (AI Pipeline)**.
  - Khai thác trọn vẹn hệ sinh thái PySpark (làm sạch dữ liệu lớn), PyTorch / SentenceTransformers (Text Embedding tiếng Việt), HDBSCAN (gom cụm mật độ tự thích ứng) và LLM Client (trích xuất cấu trúc JSON).
- **TypeScript & React / Vite**:
  - Sử dụng cho **Web Dashboard**, hiển thị biểu đồ phân bố nguồn, bảng xếp hạng xu hướng và chi tiết phân tích.

### **2.3. Cơ chế ngắt mạch và cô lập lỗi bằng Apache Kafka**
- Apache Kafka đóng vai trò là **xương sống trao đổi thông điệp bất đồng bộ (Message Broker)**:
  - Mọi worker thu thập đẩy dữ liệu thô vào các topic riêng biệt (`raw-threads`, `raw-tiktok`, `raw-youtube`, `raw-news`).
  - Kết quả kiểm tra sức khỏe có quan sát thực tế được gửi qua topic nội bộ `source-health`; Processor là thành phần duy nhất ghi các quan sát này vào `system_metrics`.
  - Sự cố lỗi hoặc gián đoạn ở bất kỳ worker nào (ví dụ Threads bị rate limit hoặc đổi cấu trúc HTML) bị cô lập, không làm dừng các worker còn lại hoặc pipeline Spark/AI.
  - Dữ liệu thô được lưu trữ an toàn trên Kafka để PySpark tiêu thụ theo chu kỳ định kỳ (15–30 phút/batch).
