# Feature Specification: Hệ Thống Phát Hiện & Phân Tích Xu Hướng Mạng Xã Hội Tiếng Việt

**Feature Directory**: `specs/001-social-trend-detection`  
**Created**: 2026-09-24  
**Status**: In Review  
**Standards**: SDLC Requirement Analysis (Spec-Kit Compliant)

---

## 1. Tổng quan & Mục tiêu Nghiệp vụ (Business Overview & Scope)

### 1.1. Bối cảnh & Mục tiêu
Xây dựng một hệ thống mã nguồn mở, tự triển khai (Self-Hosted, BYOK) phục vụ tự động phát hiện, theo dõi vòng đời và phân tích chuyên sâu các xu hướng trực tuyến đa nền tảng (TikTok, YouTube, Báo chí điện tử, Threads) từ nội dung văn bản tiếng Việt.
Hệ thống loại bỏ hoàn toàn cơ chế phụ thuộc vào từ khóa nhập trước (keyword-agnostic), tự động gom cụm dựa trên mật độ ngữ nghĩa (HDBSCAN), đánh giá độ bùng nổ theo chuỗi thời gian (Velocity, Recency, Log-Engagement, Source Diversity) và trích xuất dữ liệu hành động cấu trúc JSON thông qua mô hình ngôn ngữ lớn (LLM).

### 1.2. Đối tượng Người dùng (Personas)
1. **Chuyên viên Truyền thông & Marketing (Marketer / Brand Manager)**: Cần phát hiện sớm các trào lưu mới nổi (Emerging Trends) trong 1–2 giờ đầu để đón đầu chiến dịch hoặc xử lý khủng hoảng truyền thông (Risk Alert).
2. **Nhà nghiên cứu Xã hội học / Phân tích Dữ liệu (Researcher / Analyst)**: Cần theo dõi đường cong phát triển của dư luận xã hội qua nhiều ngày, phân bố nguồn tin và sắc thái cảm xúc cộng đồng.
3. **Lập trình viên / Đơn vị triển khai (Self-Hosted Community / Dev)**: Cần một hệ thống linh hoạt, chi phí bản quyền 0 đồng, dễ dàng mang API key cá nhân (BYOK) vào sử dụng mà không lo rò rỉ dữ liệu.

---

## 2. User Stories & Tiêu chí Nghiệm thu (User Scenarios & Acceptance Criteria)

### User Story 1 - Khám phá Xu hướng Thịnh hành Đa nền tảng (Priority: P1 - MVP Core)
Là một chuyên viên truyền thông, tôi muốn xem bảng xếp hạng các xu hướng đang diễn ra trên mạng xã hội Việt Nam được cập nhật tự động gần thời gian thực, để nắm bắt ngay các chủ đề đang bùng nổ mà không cần phải tự lướt từng mạng xã hội.

- **Why this priority**: Đây là giá trị cốt lõi của toàn bộ hệ thống. Nếu không phát hiện và xếp hạng được trend, các tính năng khác trở nên vô nghĩa.
- **Independent Test**: Hệ thống nạp luồng bài viết từ 3 nguồn (YouTube, TikTok, News) qua Kafka, PySpark gom thành các cụm, xếp hạng và hiển thị trên Dashboard.
- **Acceptance Scenarios**:
  1. **Given** dữ liệu từ các nguồn được nạp vào Kafka trong chu kỳ 30 phút, **When** AI Pipeline kích hoạt xử lý, **Then** hệ thống phải gom được các cụm bài viết có cùng chủ đề và sinh ra Trend Score cho từng cụm.
  2. **Given** các cụm xu hướng đã được tính điểm, **When** người dùng mở màn hình Dashboard Tổng quan, **Then** hệ thống hiển thị danh sách Top Xu hướng xếp theo Trend Score giảm dần kèm phân bố nguồn (YouTube, TikTok, News).

---

### User Story 2 - Phát hiện Sớm Xu hướng Mới Nổi (Priority: P1)
Là một Marketer, tôi muốn hệ thống phân biệt được đâu là "Xu hướng mới nổi (Emerging)" với các "Chủ đề nền lâu năm (Evergreen)", để tôi nắm bắt được trend ngay từ giai đoạn đầu (chớm nở).

- **Why this priority**: Tạo sự khác biệt vượt trội so với các công cụ chỉ đếm số lượng bài viết tĩnh.
- **Independent Test**: Giả lập 1 chủ đề nền 500 bài cũ và 1 sự kiện mới 30 bài xuất hiện trong 30 phút qua; hệ thống phải xếp sự kiện mới vào trạng thái `Emerging` với điểm Velocity cao.
- **Acceptance Scenarios**:
  1. **Given** một chủ đề vừa tăng vọt bài viết trong 30 phút qua, **When** hệ thống tính toán Trend Score, **Then** chỉ số $Velocity$ phải đạt mức cao ($> 0.8$) và gắn nhãn trạng thái vòng đời là `Emerging`.
  2. **Given** một chủ đề có nhiều bài nhưng tốc độ đăng bài mới đã dừng lại, **When** hệ thống tính điểm, **Then** chỉ số $Recency$ và $Velocity$ suy giảm mạnh, nhãn trạng thái chuyển sang `Peaked` hoặc `Decaying`.

---

### User Story 3 - Phân tích Chuyên sâu Cấp Cụm bằng LLM (Priority: P2)
Là một người quản trị thương hiệu, tôi muốn đọc tóm tắt diễn biến, sắc thái cảm xúc (Tích cực / Tiêu cực / Trung tính), mức độ rủi ro và gợi ý kịch bản hành động cho từng xu hướng, để tôi ra quyết định nhanh chóng mà không cần đọc hàng trăm bài viết lẻ.

- **Why this priority**: Cung cấp góc nhìn thông minh và giá trị gia tăng cao, tối ưu chi phí token bằng cách phân tích ở cấp cụm (Cluster-level).
- **Independent Test**: Gửi 5 bài viết đại diện của một cụm bão lũ cho LLM; LLM trả về đúng JSON Schema gồm 7 trường: topic, summary, keywords, sentiment, content_type, risk_level, recommendation.
- **Acceptance Scenarios**:
  1. **Given** cụm xu hướng được phát hiện, **When** module LLM xử lý các bài viết đại diện, **Then** kết quả trả về phải tuân thủ nghiêm ngặt 100% JSON schema định sẵn.
  2. **Given** kết quả phân tích JSON hợp lệ, **When** người dùng bấm vào xem Chi tiết Xu hướng, **Then** giao diện hiển thị trực quan bản tóm tắt, biểu đồ cảm xúc, cảnh báo rủi ro (Màu sắc: Xanh/Vàng/Đỏ) và khuyến nghị hành động.

---

### User Story 4 - Theo dõi Vòng đời & Khử trùng lặp qua các Chu kỳ (Priority: P2)
Là một nhà phân tích, tôi muốn một sự kiện kéo dài qua nhiều ngày (như đợt bão lũ, kỳ thi tốt nghiệp) được gộp chung vào một xu hướng duy nhất và theo dõi sự biến chuyển qua thời gian, chứ không bị phân mảnh thành nhiều trend rời rạc ở mỗi mốc 30 phút.

- **Why this priority**: Đảm bảo tính nhất quán dữ liệu lịch sử và cho phép vẽ biểu đồ vòng đời xu hướng.
- **Independent Test**: Chạy 2 batch liên tiếp chứa các bài viết cùng sự kiện; hệ thống phải gộp batch 2 vào bản ghi trend của batch 1 và cập nhật lại thống kê thay vì tạo bản ghi mới.
- **Acceptance Scenarios**:
  1. **Given** một trend $T_{new}$ ở chu kỳ hiện tại có độ tương đồng tổng hợp $Sim(T_{new}, T_{old}) \ge \theta$ (mặc định $0.75$) với một trend đã có trong CSDL, **When** giải thuật Deduplication chạy, **Then** hệ thống phải merge dữ liệu vào $T_{old}$ và cập nhật `updated_at`.
  2. **Given** trend $T_{new}$ không khớp với bất kỳ trend cũ nào, **When** giải thuật chạy, **Then** hệ thống tạo mới một bản ghi trend trong MongoDB.

---

## 3. Yêu cầu Chức năng (Functional Requirements - FR)

### 3.1. Phân hệ Thu thập Dữ liệu (Ingestion - Golang)
- **FR-ING-001**: Hệ thống PHẢI thu thập dữ liệu mục tiêu tự động từ 3 nền tảng chính: YouTube (Data API v3 / Most Popular & Targeted Channels), TikTok (Apify Trending & Channels), Báo điện tử (RSS Feeds).
- **FR-ING-002**: Hệ thống PHẢI thu thập độc lập giữa các worker; lỗi dừng hoặc rate limit của một nguồn KHÔNG ĐƯỢC làm gián đoạn các nguồn khác (Fault Isolation).
- **FR-ING-003**: Hệ thống PHẢI đóng gói dữ liệu thu thập về định dạng chuẩn hóa `RawIngestionItem` và đẩy vào đúng Kafka topic tương ứng (`raw-youtube`, `raw-tiktok`, `raw-news`, `raw-threads`).
- **FR-ING-004**: Tầng thu thập PHẢI quản lý rate limit, retry với exponential backoff và hỗ trợ xoay vòng proxy nếu cần.

### 3.2. Phân hệ Xử lý & Trí tuệ Nhân tạo (Processing & AI Pipeline - Python)
- **FR-PRC-001**: Hệ thống PHẢI đọc dữ liệu thô định kỳ từ Kafka theo chu kỳ (mặc định 15–30 phút/batch) bằng PySpark.
- **FR-PRC-002**: Hệ thống PHẢI thực hiện tiền xử lý văn bản tiếng Việt: loại bỏ HTML tag, URL, số điện thoại spam, chuẩn hóa teencode và lọc bỏ bài viết rác hoặc dưới ngưỡng tương tác tối thiểu.
- **FR-PRC-003**: Hệ thống PHẢI trích xuất vector đặc trưng ngữ nghĩa bằng mô hình tiếng Việt chuyên biệt (`Vietnamese-SBERT` hoặc `BKAI PhoBERT`).
- **FR-PRC-004**: Hệ thống PHẢI thực hiện gom cụm bằng giải thuật HDBSCAN mà KHÔNG CẦN khai báo trước số cụm $k$, tự động loại bỏ các điểm dữ liệu nhiễu (nhãn `-1`).
- **FR-PRC-005**: Hệ thống PHẢI tính toán điểm xếp hạng $TrendScore$ đa tiêu chí kết hợp: $Velocity$ (tốc độ gia tăng), $Recency$ (hàm suy giảm thời gian $e^{-\lambda \Delta t}$), $Engagement$ (tương tác có trọng số log) và $Diversity$ (độ phủ chéo nguồn).
- **FR-PRC-006**: Hệ thống PHẢI thực hiện khử trùng lặp qua các batch (Cross-batch Deduplication) kết hợp giữa Cosine Similarity vector, độ trùng lặp từ khóa Jaccard và khoảng cách thời gian.
- **FR-PRC-007**: Hệ thống PHẢI tích hợp mô hình ngôn ngữ lớn (LLM) ở cấp độ cụm (gửi top 3–5 bài viết tiêu biểu) để trích xuất 7 trường thông tin cấu trúc JSON chuẩn: `topic`, `summary`, `keywords`, `sentiment`, `content_type`, `risk_level`, `recommendation`.

### 3.3. Phân hệ Dịch vụ Backend (API Service - Golang)
- **FR-API-001**: Hệ thống PHẢI cung cấp RESTful API hiệu năng cao truy vấn danh sách xu hướng có hỗ trợ phân trang, sắp xếp theo Trend Score, số lượng bài, hoặc thời gian cập nhật.
- **FR-API-002**: Hệ thống PHẢI cung cấp các bộ lọc: lọc theo nền tảng nguồn, theo sắc thái cảm xúc (`positive`, `neutral`, `negative`), theo mức độ rủi ro (`low`, `medium`, `high`) và theo trạng thái vòng đời (`emerging`, `spiking`, `peaked`, `decaying`).
- **FR-API-003**: Hệ thống PHẢI cung cấp API xem chi tiết một xu hướng bao gồm: dữ liệu tóm tắt từ LLM, biểu đồ phân bố nguồn, lịch sử biến động điểm theo chu kỳ và danh sách bài viết tiêu biểu đính kèm.

### 3.4. Phân hệ Giao diện Người dùng (Web Dashboard - Next.js & TypeScript)
- **FR-UI-001**: Giao diện PHẢI có màn hình Tổng quan (Overview) hiển thị bảng xếp hạng xu hướng dạng thẻ/bảng kèm badge trạng thái (`Emerging`, `Spiking`...).
- **FR-UI-002**: Giao diện PHẢI hiển thị biểu đồ phân bố nguồn (Pie/Bar chart) và biểu đồ phân bố cảm xúc người dùng trực quan.
- **FR-UI-003**: Giao diện PHẢI có thanh tìm kiếm và bộ lọc đa điều kiện đáp ứng tức thì (Filter sidebar).
- **FR-UI-004**: Giao diện PHẢI có màn hình Chi tiết xu hướng trực quan hóa tóm tắt diễn biến, từ khóa liên quan (tag cloud/chips), mức cảnh báo rủi ro thương hiệu và các khuyến nghị hành động.

---

## 4. Yêu cầu Phi chức năng (Non-Functional Requirements - NFR)

- **NFR-PERF-001 (Độ trễ API)**: 95% các yêu cầu truy vấn danh sách xu hướng từ Go API Backend phải phản hồi trong thời gian $< 100\text{ms}$.
- **NFR-PERF-002 (Thời gian xử lý Batch)**: Toàn bộ pipeline PySpark + Embedding + HDBSCAN + Scoring cho một batch $1.000 - 3.000$ bài viết phải hoàn tất trong vòng $< 60\text{ giây}$ trên môi trường tiêu chuẩn.
- **NFR-REL-001 (Cách ly lỗi & Bền bỉ)**: Sự cố lỗi ở bất kỳ scraper nào hoặc lỗi timeout của LLM API không được làm sập pipeline hoặc gây mất mát dữ liệu trên Kafka/MongoDB.
- **NFR-COST-001 (Chi phí & BYOK)**: Hệ thống chạy hoàn toàn trên hạ tầng mã nguồn mở nội bộ (Docker); hỗ trợ người dùng tự đưa khóa API LLM cá nhân (BYOK: OpenAI, Gemini, Groq, hoặc Ollama local) mà không phát sinh chi phí nền tảng.
- **NFR-OBS-001 (Khả năng quan sát)**: Toàn bộ các dịch vụ phải triển khai Structured Logging (JSON/Console chuẩn) kèm ngữ cảnh cụ thể (Context, Request ID, Batch ID, Error trace).

---

## 5. Hợp đồng Dữ liệu Cốt lõi (Core Data Contracts)

### 5.1. Kafka Raw Message Schema (`raw-*` topics)
```json
{
  "id": "yt_video_12345",
  "source": "youtube",
  "external_id": "dQw4w9WgXcQ",
  "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
  "author": "VTV24",
  "title": "Bão số 4 đổ bộ miền Trung gây ngập nặng",
  "content": "Toàn cảnh mưa lũ và công tác ứng cứu tại các tỉnh miền Trung...",
  "tags": ["bão số 4", "thời sự", "vtv24"],
  "metrics": {
    "views": 450000,
    "likes": 23000,
    "comments": 4200,
    "shares": 1500
  },
  "published_at": "2026-09-24T04:15:00Z",
  "ingested_at": "2026-09-24T04:30:00Z"
}
```

### 5.2. LLM Structured Output Schema
```json
{
  "topic": "Bão số 4 gây ngập lụt diện rộng tại miền Trung",
  "summary": "Bão số 4 đổ bộ rạng sáng nay kèm mưa lớn gây ngập úng nghiêm trọng nhiều tuyến phố và khu dân cư, lực lượng chức năng đang khẩn trương hỗ trợ di dời người dân.",
  "keywords": ["bão số 4", "ngập lụt miền Trung", "cứu hộ", "mưa lớn"],
  "sentiment": "negative",
  "content_type": "breaking_news",
  "risk_level": "high",
  "recommendation": "Các doanh nghiệp vận tải và du lịch cần chủ động điều chỉnh lịch trình; người dân theo dõi sát thông báo chính thức từ chính quyền địa phương."
}
```

---

## 6. Rủi ro Kỹ thuật & Phương án Xử lý (Risks & Mitigations)

| Rủi ro | Mức độ | Phương án xử lý |
| :--- | :---: | :--- |
| **Bị rate limit / chặn IP khi cào TikTok/YouTube** | Cao | Dùng API chính thức (`YouTube Data API v3` qua endpoint `videos().list`), RSS chuẩn cho báo chí, và dùng Apify/Proxy xoay vòng cho TikTok. |
| **LLM trả lời sai định dạng JSON** | Trung bình | Sử dụng Pydantic / JsonSchema Enforced Output (`response_format={"type": "json_object"}`), kết hợp cơ chế Retry tối đa 2 lần kèm Fallback parser. |
| **Cụm bị phân mảnh hoặc gộp sai chủ đề** | Trung bình | Tinh chỉnh tham số `min_cluster_size` và `min_samples` của HDBSCAN; kết hợp ngưỡng phạt khoảng cách Cosine khi gán điểm nhiễu. |
| **Trùng lặp trend giữa các chu kỳ** | Trung bình | Áp dụng thuật toán Cross-Batch Deduplication tính điểm tương đồng đa thành phần ($S_{emb}, S_{key}, S_{time}, S_{source}$) trước khi quyết định tạo trend mới. |
