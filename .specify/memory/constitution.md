# Vietnamese Social Trend Detection & Analysis (KLTN) Constitution

<!--
  PROJECT CONSTITUTION: BỘ QUY TẮC PHÁT TRIỂN & QUẢN TRỊ KỸ THUẬT DỰ ÁN
  Dự án: Xây dựng hệ thống phát hiện và phân tích xu hướng trực tuyến từ dữ liệu mạng xã hội tiếng Việt
  Đơn vị: Trường Đại học Công nghệ Thông tin - ĐHQG-HCM (UIT)
-->

## Core Principles (Các Nguyên Tắc Bất Biến)

### I. Target-Source Driven & Keyword-Agnostic (Thu Thập Hướng Nguồn, Cấm Áp Đặt Từ Khóa)
- **Quy tắc cốt lõi**: Hệ thống được xây dựng để phát hiện các xu hướng mới nổi một cách hoàn toàn tự động và không giám sát (Unsupervised Trend Detection). Tuyệt đối cấm bắt người dùng phải nhập từ khóa hoặc hardcode danh sách từ khóa tìm kiếm để cào dữ liệu.
- **Ràng buộc kỹ thuật**: 
  - Tầng thu thập chỉ được phép lấy dữ liệu theo **Nguồn mục tiêu uy tín** (Top Kênh tin tức lớn, RSS báo chí chính thống) và **Bảng xếp hạng thịnh hành tự nhiên** của nền tảng (YouTube Most Popular Charts qua `videos().list`, TikTok Trending Feeds/Hashtags).
  - Khử nhiễu văn bản bằng tầng tiền xử lý PySpark và thuật toán mật độ HDBSCAN (tự động gán nhãn `-1` cho bài viết rác), không dùng bộ lọc từ khóa chủ quan.

### II. Polyglot Decoupling & Fault Isolation (Phân Định Công Nghệ & Cô Lập Lỗi Qua Kafka)
- **Quy tắc cốt lõi**: Mỗi ngôn ngữ trong kiến trúc Polyglot Monorepo chỉ giải quyết đúng bài toán thế mạnh:
  - **Golang**: Độc quyền cho Tầng Thu thập (`apps/ingestion`) và Tầng Phục vụ API (`apps/server`) nhằm tận dụng Goroutines tối ưu I/O mạng song song và giữ độ trễ truy vấn API $< 100\text{ms}$.
  - **Python**: Độc quyền cho Tầng Xử lý Dữ liệu lớn & Trí tuệ Nhân tạo (`apps/processor`: PySpark, SentenceTransformers, HDBSCAN, LLM).
  - **TypeScript / React**: Độc quyền cho Tầng Giao diện Web (`apps/dashboard`: Next.js).
- **Ràng buộc kỹ thuật**: 
  - Apache Kafka là xương sống trao đổi dữ liệu duy nhất giữa Ingestion và Processor.
  - Mỗi scraper hoạt động độc lập và đẩy vào topic Kafka riêng (`raw-youtube`, `raw-tiktok`, `raw-news`, `raw-threads`). Sự cố lỗi mạng, đổi giao diện HTML, hoặc bị rate-limit ở một scraper KHÔNG ĐƯỢC PHÉP gây gián đoạn các scraper khác hoặc làm nghẽn AI Pipeline.

### III. Mathematical Rigor in Trend Scoring (Chuẩn Mực Toán Học Trong Chấm Điểm Xu Hướng)
- **Quy tắc cốt lõi**: Mọi nhận định về một cụm có phải là "Trend" hay không, và đang ở giai đoạn nào của vòng đời (`Emerging`, `Spiking`, `Peaked`, `Decaying`), phải dựa trên các hàm toán học tường minh, tuyệt đối không dùng logic IF-ELSE cảm tính hoặc chỉ đếm số lượng bài viết thô ($N$).
- **Ràng buộc kỹ thuật**:
  - **Động lượng & Vận tốc gia tăng**: Sử dụng đạo hàm sai phân rời rạc ($Velocity = \frac{\Delta N}{\Delta t}$) để phát hiện sớm các xu hướng chớm nở trong chu kỳ 15–30 phút.
  - **Độ tươi & Phân rã thời gian**: Sử dụng hàm suy giảm số mũ ($Recency = e^{-\lambda \Delta t}$) để giảm dần điểm của các tin tức cũ.
  - **Tương tác có trọng số log**: Áp dụng hàm $\log(1 + x)$ cho views, likes, comments, shares nhằm triệt tiêu hiệu ứng thiên vị video triệu view của idol và ưu tiên tương tác sâu (Share > Comment > Like).
  - **Độ lan tỏa đa nguồn**: Đánh giá chỉ số phân tán $Diversity$ dựa trên số lượng nền tảng đồng thời thảo luận về sự kiện.
  - **Khử trùng lặp chu kỳ**: Áp dụng giải thuật Cross-batch Deduplication kết hợp Cosine Similarity vector ngữ nghĩa, Jaccard từ khóa và khoảng cách thời gian để theo dõi vòng đời xu hướng.

### IV. Cluster-Level LLM Analysis & Strict JSON Schema (Phân Tích Cấp Cụm, Ép Kiểu Cấu Trúc)
- **Quy tắc cốt lõi**: Mô hình ngôn ngữ lớn (LLM) chỉ được áp dụng ở **cấp độ cụm (Cluster-level)** bằng cách gửi 3–5 bài viết đại diện có tương tác cao nhất của cụm, tuyệt đối không gọi LLM cho từng bài viết đơn lẻ nhằm tối ưu chi phí token và thời gian phản hồi.
- **Ràng buộc kỹ thuật**:
  - Đầu ra của LLM bắt buộc phải tuân thủ nghiêm ngặt 100% JSON Schema gồm 7 trường chuẩn: `topic`, `summary`, `keywords`, `sentiment`, `content_type`, `risk_level`, `recommendation`.
  - Phải có cơ chế kiểm tra tính hợp lệ dữ liệu (Pydantic / Structured Output) và cơ chế tự động thử lại (retry tối đa 2 lần) kèm fallback khi LLM trả về lỗi.

### V. Test Discipline & Docker-First Runtime (Kỷ Luật Kiểm Thử & Môi Trường Docker)
- **Quy tắc cốt lõi**: Tính đúng đắn của logic kỹ thuật phải được bảo chứng bằng tự động hóa kiểm thử, không dựa vào kiểm tra thủ công bằng mắt.
- **Ràng buộc kỹ thuật**:
  - Mọi hàm xử lý logic (tiền xử lý văn bản tiếng Việt, tính toán Trend Score, giải thuật Deduplication, RESTful handlers) bắt buộc phải có Unit Test đi kèm.
  - Toàn bộ hạ tầng phụ trợ (Kafka KRaft, MongoDB 7.0, Spark) và quy trình chạy tích hợp toàn trình phải được cấu hình và vận hành chuẩn hóa thông qua Docker Compose tại thư mục `deploy/`.

### VI. Zero-Secrets & Self-Hosted Sovereignty (Bảo Mật Tuyệt Đối & Tự Chủ Dữ Liệu)
- **Quy tắc cốt lõi**: Mã nguồn phải được thiết kế theo tư duy mã nguồn mở, bảo mật tuyệt đối và tự chủ hạ tầng.
- **Ràng buộc kỹ thuật**:
  - Tuyệt đối không commit file chứa secret (`.env`, private keys, API tokens) vào kho lưu trữ Git. Mọi cấu hình phải thông qua `.env.example` và biến môi trường.
  - Hệ thống vận hành hoàn toàn theo mô hình Self-Hosted, hỗ trợ cơ chế BYOK (Bring Your Own Key) cho phép người dùng tự cấu hình khóa API LLM cá nhân mà không phát sinh chi phí bản quyền nền tảng.

---

## Technical Standards & Data Contracts (Tiêu Chuẩn Kỹ Thuật & Hợp Đồng Dữ Liệu)

### 1. Quy chuẩn Mã Nguồn (Code Quality)
- **100% English Codebase**: Tên biến, hàm, class, interface, comments, git commit messages (Conventional Commits 1 dòng) và nội dung logs hệ thống đều phải viết bằng tiếng Anh chuẩn.
- **Cấm Emoji trong Code & Logs**: Tuyệt đối không chèn emoji vào mã nguồn, log text hoặc commit message.
- **Structured Logging First**: Sử dụng thư viện log có cấu trúc (Zap/Zerolog cho Go, Structlog/Logging cho Python) với đầy đủ thông tin ngữ cảnh (`timestamp`, `level`, `batch_id`, `source`, `error`). Cấm print chuỗi vô nghĩa.

### 2. Cấu trúc Hợp đồng Dữ liệu (Data Contracts)
- **Kafka Raw Item Schema**: Mọi worker Ingestion phải chuẩn hóa dữ liệu đẩy vào Kafka topic theo schema:
  `{ id, source, external_id, url, author, title, content, tags, metrics: {views, likes, comments, shares}, published_at, ingested_at }`
- **LLM Structured Output Schema**: Mọi phản hồi từ LLM phải validate đúng 7 trường:
  `{ topic, summary, keywords, sentiment, content_type, risk_level, recommendation }`

---

## Development Workflow & Quality Gates (Quy Trình Phát Triển SDLC)

Hệ thống tuân thủ nghiêm ngặt quy trình phát triển 5 bước:
1. **Phân tích yêu cầu (Specification)**: Xác định rõ User Stories, Acceptance Criteria và ranh giới phân hệ lưu tại `specs/`.
2. **Thiết kế kiến trúc (Architecture & Plan)**: Thống nhất mô hình dữ liệu, sơ đồ kết nối và tài liệu hóa các quyết định bước ngoặt qua ADR (`docs/adr/`).
3. **Phân rã tác vụ (Task Breakdown)**: Chia nhỏ thành các task kỹ thuật cụ thể có thứ tự phụ thuộc.
4. **Triển khai & Tự động chạy Test (Implementation & Test Execution)**: Lập trình logic kèm Unit Test tương ứng; AI Agent tự chạy test trong terminal và sửa đến khi pass 100%.
5. **Nghiệm thu & Xác thực (Verification & Demo)**: Đo đạc chỉ số kỹ thuật (Latency, Throughput, DBCV, Silhouette, JSON parsing rate) đối sánh với mục tiêu Đề cương KLTN.

---

## Governance (Hiến Pháp & Quản Trị Dự Án)

- Hiến pháp này có giá trị hiệu lực cao nhất đối với toàn bộ quá trình thiết kế, lập trình và thẩm định mã nguồn trong repository.
- Bất kỳ đề xuất thay đổi lớn nào về kiến trúc, loại bỏ nguyên tắc hoặc thay đổi Data Contract cốt lõi đều bắt buộc phải được thảo luận, thống nhất và lập tài liệu ADR tương ứng.
- **Phiên bản Hiến pháp**: Tuân thủ chuẩn Semantic Versioning:
  - `MAJOR`: Thay đổi nguyên tắc cốt lõi, xóa bỏ hoặc đảo ngược ràng buộc kiến trúc.
  - `MINOR`: Bổ sung nguyên tắc mới hoặc hoàn thiện chi tiết kỹ thuật/data contracts.
  - `PATCH`: Sửa lỗi diễn đạt, làm rõ câu chữ mà không thay đổi bản chất quy tắc.

---

**Version**: 1.0.0 | **Ratified**: 2026-09-24 | **Last Amended**: 2026-09-24  
**Author**: Quách Gia Kiệt (23520819) – CBHD: TS. Đỗ Trọng Hợp (UIT)
