# Đặc tả Yêu cầu Phần mềm (Software Requirements Specification - SRS)

## Hệ Thống Phát Hiện và Phân Tích Xu Hướng Mạng Xã Hội Tiếng Việt

**Phiên bản**: 1.0  
**Ngày ban hành**: 29/09/2026  
**Sinh viên thực hiện**: Quách Gia Kiệt – MSSV: 23520819  
**Cán bộ hướng dẫn**: TS. Đỗ Trọng Hợp  
**Đơn vị**: Khoa Công nghệ Phần mềm, Trường Đại học Công nghệ Thông tin, ĐHQG-HCM  
**Tiêu chuẩn áp dụng**: ISO/IEC/IEEE 29148:2018 kết hợp CMMI-DEV v2.0 (Requirements Development)

---

## Bảng theo dõi lịch sử tài liệu (Revision History)

| Phiên bản | Ngày | Người thực hiện | Tóm tắt nội dung thay đổi | Trạng thái |
| :---: | :---: | :---: | :--- | :---: |
| **1.0** | 29/09/2026 | Quách Gia Kiệt | Khởi tạo tài liệu đặc tả SRS chuẩn ISO/IEC/IEEE 29148 từ tài liệu nghiệp vụ BRD-KLTN-001 | Đã duyệt |

---

## Mục lục
* [1. Giới thiệu (Introduction)](#1-giới-thiệu-introduction)
    * [1.1 Mục đích tài liệu (Document Purpose)](#11-mục-đích-tài-liệu-document-purpose)
    * [1.2 Phạm vi sản phẩm (Product Scope)](#12-phạm-vi-sản-phẩm-product-scope)
    * [1.3 Định nghĩa và thuật ngữ viết tắt (Definitions and Acronyms)](#13-định-nghĩa-và-thuật-ngữ-viết-tắt-definitions-and-acronyms)
    * [1.4 Tài liệu tham chiếu (References)](#14-tài-liệu-tham-chiếu-references)
    * [1.5 Quy ước tài liệu (Document Conventions)](#15-quy-ước-tài-liệu-document-conventions)
* [2. Mô tả tổng quan sản phẩm (Product Overview)](#2-mô-tả-tổng-quan-sản-phẩm-product-overview)
    * [2.1 Bối cảnh và góc nhìn sản phẩm (Product Perspective)](#21-bối-cảnh-và-góc-nhìn-sản-phẩm-product-perspective)
    * [2.2 Nhóm chức năng chính (Product Functions)](#22-nhóm-chức-năng-chính-product-functions)
    * [2.3 Ràng buộc sản phẩm (Product Constraints)](#23-ràng-buộc-sản-phẩm-product-constraints)
    * [2.4 Đặc điểm đối tượng người dùng (User Characteristics)](#24-đặc-điểm-đối-tượng-người-dùng-user-characteristics)
    * [2.5 Giả định và phụ thuộc (Assumptions and Dependencies)](#25-giả-định-và-phụ-thuộc-assumptions-and-dependencies)
    * [2.6 Phân bổ phạm vi triển khai (Apportioning of Requirements)](#26-phân-bổ-phạm-vi-triển-khai-apportioning-of-requirements)
* [3. Yêu cầu chi tiết hệ thống (System Requirements)](#3-yêu-cầu-chi-tiết-hệ-thống-system-requirements)
    * [3.1 Yêu cầu giao diện bên ngoài (External Interfaces)](#31-yêu-cầu-giao-diện-bên-ngoài-external-interfaces)
    * [3.2 Yêu cầu chức năng chi tiết (Functional Requirements)](#32-yêu-cầu-chức-năng-chi-tiết-functional-requirements)
    * [3.3 Chất lượng dịch vụ và phi chức năng (Quality of Service - QoS)](#33-chất-lượng-dịch-vụ-và-phi-chức-năng-quality-of-service---qos)
    * [3.4 Tuân thủ chính sách và pháp lý (Compliance)](#34-tuân-thủ-chính-sách-và-pháp-lý-compliance)
    * [3.5 Ràng buộc thiết kế và hiện thực (Design and Implementation Constraints)](#35-ràng-buộc-thiết-kế-và-hiện-thực-design-and-implementation-constraints)
    * [3.6 Yêu cầu chuyên biệt trí tuệ nhân tạo (AI/ML Requirements)](#36-yêu-cầu-chuyên-biệt-trí-tuệ-nhân-tạo-aiml-requirements)
* [4. Thẩm định và kiểm chứng (Verification)](#4-thẩm-định-và-kiểm-chứng-verification)
    * [4.1 Phương pháp kiểm chứng (Verification Methods)](#41-phương-pháp-kiểm-chứng-verification-methods)
    * [4.2 Môi trường kiểm chứng (Verification Environment)](#42-môi-trường-kiểm-chứng-verification-environment)
    * [4.3 Ma trận truy xuất hai chiều (Bidirectional Traceability Matrix)](#43-ma-trận-truy-xuất-hai-chiều-bidirectional-traceability-matrix)
* [5. Phụ lục kỹ thuật (Appendixes)](#5-phụ-lục-kỹ-thuật-appendixes)

---

## 1. Giới thiệu (Introduction)

### 1.1 Mục đích tài liệu (Document Purpose)
Tài liệu Đặc tả Yêu cầu Phần mềm (SRS) này xác lập các yêu cầu chức năng, yêu cầu phi chức năng, giao diện kỹ thuật và cơ chế thẩm định cho dự án: **Hệ thống phát hiện và phân tích xu hướng trực tuyến từ dữ liệu mạng xã hội tiếng Việt sử dụng thuật toán gom cụm và mô hình ngôn ngữ lớn**.  
Tài liệu đóng vai trò là bản hợp đồng kỹ thuật chuẩn mực giữa yêu cầu nghiệp vụ (tại `docs/BRD.md`) và đội ngũ phát triển, kiểm thử, vận hành và Hội đồng đánh giá Khóa luận tốt nghiệp tại Trường Đại học Công nghệ Thông tin, ĐHQG-HCM.

### 1.2 Phạm vi sản phẩm (Product Scope)
Hệ thống là một giải pháp mã nguồn mở, cho phép tự triển khai nội bộ (Self-Hosted) với cơ chế tự chủ khóa dịch vụ trí tuệ nhân tạo (BYOK). Sản phẩm bao gồm 4 khối thành phần chính:
1. **Khối thu nạp dữ liệu**: Thu thập tự động dữ liệu công khai từ YouTube, TikTok, Báo chí điện tử (RSS) và Threads.
2. **Khối xử lý phân tán & Trí tuệ nhân tạo**: Làm sạch văn bản tiếng Việt, nhúng vector ngữ nghĩa, gom cụm mật độ tự thích ứng, xếp hạng xu hướng, phân tích tóm tắt/cảm xúc/rủi ro qua LLM và khử trùng lặp qua các chu kỳ thời gian.
3. **Khối dịch vụ Backend API**: Cung cấp các giao diện lập trình ứng dụng RESTful hiệu năng cao phục vụ truy vấn dữ liệu xu hướng.
4. **Khối giao diện người dùng Web Dashboard**: Trực quan hóa bảng xếp hạng xu hướng, phân bố đa nguồn, diễn biến lịch sử và bản phân tích chuyên sâu.

### 1.3 Định nghĩa và thuật ngữ viết tắt (Definitions and Acronyms)
* **TDT (Topic Detection and Tracking)**: Bài toán phát hiện và theo dõi chủ đề/sự kiện từ các luồng thông tin văn bản.
* **HDBSCAN (Hierarchical Density-Based Spatial Clustering of Applications with Noise)**: Thuật toán gom cụm mật độ phân cấp tự động nhận diện cụm và cô lập dữ liệu nhiễu.
* **LLM (Large Language Model)**: Mô hình ngôn ngữ lớn được sử dụng để hiểu ngữ cảnh, tóm tắt và trích xuất cấu trúc thông tin.
* **BYOK (Bring Your Own Key)**: Cơ chế kiến trúc cho phép người dùng tự đưa khóa API dịch vụ cá nhân vào cấu hình vận hành mà không qua máy chủ trung gian của bên thứ ba.
* **Dense Vector / Sentence Embedding**: Biểu diễn văn bản dưới dạng vector số thực đậm đặc đa chiều nắm bắt ngữ nghĩa thay vì đếm từ khóa mặt chữ.
* **Sliding Window / Micro-batch**: Kỹ thuật phân đoạn dữ liệu luồng thành các mẻ xử lý theo cửa sổ thời gian trượt (ví dụ: chu kỳ 15–30 phút/mẻ).
* **Cross-batch Deduplication**: Giải thuật so sánh và hợp nhất các cụm xu hướng xuất hiện qua nhiều mẻ tính toán liên tiếp nhằm bảo toàn vòng đời sự kiện.

### 1.4 Tài liệu tham chiếu (References)
1. `docs/BRD.md`: Tài liệu Yêu cầu Nghiệp vụ (BRD-KLTN-001, v1.1).
2. ISO/IEC/IEEE 29148:2018: *Systems and software engineering — Life cycle processes — Requirements engineering*.
3. Nguyen et al. (EMNLP 2023): *ViSoBERT: A Pre-Trained Language Model for Vietnamese Social Media Text Processing*.
4. Campello et al. (PAKDD 2013): *Density-Based Clustering Based on Hierarchical Density Estimates*.
5. Grootendorst, M. (2022): *BERTopic: Neural topic modeling with a class-based TF-IDF procedure*.
6. Wan et al. (Microsoft Research, ACL 2024): *TnT-LLM: Text Mining at Scale with Large Language Models*.

### 1.5 Quy ước tài liệu (Document Conventions)
* Các yêu cầu chức năng được định danh bằng tiền tố **`FR-`** (Functional Requirement).
* Các yêu cầu chất lượng dịch vụ và phi chức năng được định danh bằng tiền tố **`NFR-`** (Non-Functional Requirement).
* Các yêu cầu chuyên biệt cho mô hình trí tuệ nhân tạo được định danh bằng tiền tố **`AIML-`**.
* Mức độ ưu tiên được phân loại theo thang chuẩn:
  * **P1 (Bắt buộc / High)**: Năng lực cốt lõi bắt buộc phải hoàn thành cho phạm vi nghiệm thu khóa luận.
  * **P2 (Quan trọng / Medium)**: Năng lực gia tăng giá trị phân tích, tối ưu trải nghiệm.

---

## 2. Mô tả tổng quan sản phẩm (Product Overview)

### 2.1 Bối cảnh và góc nhìn sản phẩm (Product Perspective)
Hệ thống là một giải pháp độc lập vận hành theo mô hình xử lý dữ liệu luồng kết hợp xử lý mẻ (Batch-Streaming Hybrid). Hệ thống không can thiệp vào các nền tảng mạng xã hội mà chỉ đóng vai trò là nút tiêu thụ dữ liệu công khai (Data Consumer) thông qua API hoặc luồng nạp mở, lưu trữ đệm qua hàng đợi thông điệp phân tán và chuyển giao dữ liệu đã phân tích vào cơ sở dữ liệu tài liệu để người dùng khai thác qua giao diện web.

```
[Nguồn MXH: YouTube, TikTok, RSS]
             │
             ▼ (Thu thập định kỳ)
   [Khối Thu nạp Dữ liệu]
             │
             ▼ (Bắn thông điệp chuẩn hóa)
   [Hàng đợi Thông điệp Phân tán]
             │
             ▼ (Đọc theo Micro-batch)
   [Khối Xử lý & Trí tuệ Nhân tạo] ──► [Mô hình Ngôn ngữ Lớn]
             │
             ▼ (Lưu trữ cấu trúc xu hướng)
   [Cơ sở Dữ liệu Tài liệu]
             │
             ▼ (Truy vấn RESTful)
   [Dịch vụ Backend API]
             │
             ▼ (Hiển thị)
   [Giao diện Web Dashboard]
```

### 2.2 Nhóm chức năng chính (Product Functions)
1. **Thu thập dữ liệu đa nguồn**: Tự động lấy bài viết, mô tả video, bình luận và số liệu tương tác từ các kênh/trang mục tiêu.
2. **Tiền xử lý và làm sạch văn bản**: Chuẩn hóa tiếng Việt, xử lý teencode, loại bỏ URL/spam và trích xuất vector ngữ nghĩa.
3. **Phân cụm tự thích ứng**: Gom các bài viết có cùng nội dung thành các cụm xu hướng và loại bỏ dữ liệu nhiễu/rác.
4. **Xếp hạng xu hướng đa tiêu chí**: Tính điểm xu hướng dựa trên tốc độ gia tăng, độ tươi mới, tương tác và độ phủ nguồn.
5. **Trích xuất tri thức cấp cụm qua AI**: Tóm tắt sự kiện, phân loại cảm xúc đa chiều và đánh giá mức độ rủi ro truyền thông.
6. **Khử trùng lặp và theo dõi vòng đời**: Hợp nhất các bài viết cùng sự kiện giữa các chu kỳ để duy trì dòng thời gian của xu hướng.
7. **Truy vấn và trực quan hóa**: Cung cấp bảng xếp hạng, bộ lọc điều kiện và trang thông tin chi tiết từng xu hướng.

### 2.3 Ràng buộc sản phẩm (Product Constraints)
* **Ràng buộc công nghệ**: Kiến trúc phân tán đóng gói trọn vẹn trong môi trường container hóa (Docker Compose), hoạt động ổn định trên hệ điều hành Linux.
* **Ràng buộc chi phí**: 0 đồng chi phí bản quyền phần mềm; tận dụng các thư viện mã nguồn mở và định mức miễn phí của các nhà cung cấp dịch vụ AI.
* **Ràng buộc bảo mật**: Không hardcode thông tin bí mật (Zero-secrets policy); nạp cấu hình qua biến môi trường.

### 2.4 Đặc điểm đối tượng người dùng (User Characteristics)
1. **Marketer**: Cần nắm bắt nhanh các trào lưu mới nổi và nguy cơ khủng hoảng truyền thông trong vòng 1–2 giờ; yêu cầu giao diện trực quan, bảng xếp hạng dễ hiểu và tóm tắt ngắn gọn.
2. **Social Analyst**: Cần dữ liệu chuyên sâu để nghiên cứu sự biến chuyển của dư luận xã hội; yêu cầu biểu đồ phân bố nguồn tin, đường cong phát triển của xu hướng và dữ liệu cảm xúc chi tiết.
3. **System Dev / Operator**: Chịu trách nhiệm cài đặt và giám sát hệ thống; có kiến thức về dòng lệnh Linux, Docker và quản lý khóa dịch vụ AI cá nhân.

### 2.5 Giả định và phụ thuộc (Assumptions and Dependencies)
* Các nguồn tin tức mục tiêu (báo điện tử, kênh nội dung công khai) duy trì việc cập nhật bài viết liên tục.
* Người dùng tự cung cấp ít nhất một khóa API dịch vụ AI hợp lệ (hoặc triển khai mô hình nơ-ron cục bộ trên máy chủ).
* Hạ tầng máy chủ đáp ứng cấu hình tối thiểu: 4 vCPU, 16GB RAM để vận hành đồng thời cụm dịch vụ và mô hình nhúng câu.

### 2.6 Phân bổ phạm vi triển khai (Apportioning of Requirements)
* **Giai đoạn 1 (Phạm vi nghiệm thu Khóa luận)**: Hiện thực hóa trọn vẹn 8 yêu cầu chức năng cốt lõi (`FR-01` đến `FR-08`) trên tập dữ liệu tiếng Việt từ 4 nguồn (YouTube, TikTok, Báo chí, Threads).
* **Giai đoạn 2 (Định hướng phát triển sau khóa luận)**: Tích hợp thêm các kênh mạng xã hội khác và bổ sung cơ chế cảnh báo qua webhook tự động.

---

## 3. Yêu cầu chi tiết hệ thống (System Requirements)

### 3.1 Yêu cầu giao diện bên ngoài (External Interfaces)

#### 3.1.1 Giao diện người dùng (User Interfaces)
* **Giao diện Bảng tổng quan xu hướng (Overview Dashboard)**:
  * Khu vực thanh số liệu tổng hợp: Tổng số bài viết thu thập trong ngày, số xu hướng đang hoạt động, phân bố bài viết theo nguồn.
  * Bảng xếp hạng xu hướng: Hiển thị danh sách xu hướng sắp xếp theo điểm số ($TrendScore$) giảm dần; mỗi dòng hiển thị thứ hạng, tiêu đề chuẩn hóa do AI tạo, huy hiệu trạng thái vòng đời (`Emerging`, `Spiking`, `Peaked`, `Decaying`), thanh đo mức độ rủi ro (Xanh/Vàng/Đỏ) và biểu tượng các nguồn tin đóng góp.
  * Thanh công cụ lọc dữ liệu: Hỗ trợ lọc theo trạng thái vòng đời, theo nguồn tin, theo mức độ rủi ro và tìm kiếm theo từ khóa.
* **Giao diện Chi tiết xu hướng (Trend Detail View)**:
  * Hộp thông tin cốt lõi: Tiêu đề xu hướng, thẻ từ khóa liên quan, thời điểm phát hiện đầu tiên, thời điểm cập nhật gần nhất.
  * Hộp phân tích chuyên sâu từ AI: Bản tóm tắt diễn biến sự kiện (3 gạch đầu dòng), phân loại cảm xúc (Tích cực, Tiêu cực, Trung tính kèm tỷ lệ phần trăm), phân loại tính chất nội dung và khuyến nghị hành động.
  * Biểu đồ trực quan hóa: Biểu đồ đường thể hiện lịch sử biến động điểm theo các mốc thời gian; biểu đồ tròn thể hiện phân bố nguồn tin đóng góp.
  * Danh sách bài viết bằng chứng: Hiển thị các bài viết tiêu biểu cấu thành nên xu hướng kèm liên kết gốc, tác giả và số liệu tương tác.

#### 3.1.2 Giao diện phần mềm (Software Interfaces)
* **Giao diện Hàng đợi Dữ liệu thô (Message Queue Contract)**:
  * Khối thu nạp đẩy dữ liệu bài viết vào các topic tương ứng (`raw-youtube`, `raw-tiktok`, `raw-news`, `raw-threads`) theo định dạng JSON chuẩn hóa:
    ```json
    {
      "id": "chuỗi định danh duy nhất",
      "source": "youtube | tiktok | news | threads",
      "external_id": "mã định danh từ nền tảng gốc",
      "url": "đường dẫn bài viết",
      "author": "tên tác giả hoặc kênh đăng tải",
      "title": "tiêu đề bài viết hoặc video",
      "content": "nội dung mô tả hoặc toàn văn bài báo",
      "tags": ["danh sách thẻ hashtag"],
      "metrics": {
        "views": 0,
        "likes": 0,
        "comments": 0,
        "shares": 0
      },
      "published_at": "YYYY-MM-DDTHH:mm:ssZ",
      "ingested_at": "YYYY-MM-DDTHH:mm:ssZ"
    }
    ```
* **Giao diện Cơ sở Dữ liệu Xu hướng (Database Document Contract)**:
  * Khối xử lý AI xuất kết quả phân cụm và phân tích vào bộ sưu tập `trends` trong MongoDB với đầy đủ thông tin xu hướng, điểm số, danh sách bài viết đại diện và lịch sử điểm số.
* **Giao diện Dịch vụ Trí tuệ Nhân tạo (LLM Service Interface)**:
  * Giao tiếp qua giao thức HTTPS RESTful tới nhà cung cấp mô hình ngôn ngữ lớn, sử dụng cơ chế phản hồi có cấu trúc JSON (Structured Outputs).

#### 3.1.3 Giao diện truyền thông (Communications Interfaces)
* Mọi giao tiếp giữa Giao diện người dùng và Dịch vụ Backend sử dụng giao thức HTTP/1.1 hoặc HTTP/2 qua cổng tiêu chuẩn, trao đổi dữ liệu hoàn toàn bằng định dạng JSON UTF-8.
* Chuẩn định dạng thời gian thống nhất trên toàn hệ thống là ISO-8601 UTC (`YYYY-MM-DDTHH:mm:ssZ`).

---

### 3.2 Yêu cầu chức năng chi tiết (Functional Requirements)

#### FR-01: Thu nạp dữ liệu đa nguồn công khai (Multi-Source Ingestion)
* **Mức độ ưu tiên**: P1 (Bắt buộc)
* **Mô tả**: Hệ thống tự động thu thập bài viết, video và tin tức định kỳ từ các kênh mục tiêu công khai trên YouTube, TikTok, Báo điện tử (RSS) và Threads.
* **Đầu vào (Input)**: Danh sách kênh/nguồn theo dõi được cấu hình trước; chu kỳ thu thập (mặc định 15–30 phút/lần).
* **Quy trình xử lý (Processing)**:
  1. Kích hoạt các luồng thu thập độc lập cho từng nền tảng.
  2. Trích xuất metadata bài viết (tiêu đề, nội dung, tương tác, thời gian đăng tải).
  3. Đóng gói dữ liệu theo đúng cấu trúc thông điệp chuẩn hóa.
  4. Đẩy thông điệp vào đúng hàng đợi dữ liệu tương ứng.
* **Đầu ra (Output)**: Bản tin JSON được ghi thành công vào hàng đợi thông điệp; ghi nhận log số lượng bài viết đã nạp.
* **Tiêu chí nghiệm thu (Acceptance Criteria)**:
  1. Dữ liệu từ tối thiểu 3 nguồn (YouTube, TikTok, Báo chí) được thu nạp thành công với tỷ lệ lỗi mạng được tự động thử lại (retry) tối đa 3 lần.
  2. Sự cố nghẽn mạng hoặc dừng hoạt động ở một nguồn không gây ảnh hưởng đến tiến trình thu nạp của các nguồn còn lại.

#### FR-02: Tiền xử lý & Chuẩn hóa văn bản tiếng Việt
* **Mức độ ưu tiên**: P1 (Bắt buộc)
* **Mô tả**: Làm sạch nội dung văn bản tiếng Việt từ dữ liệu thô, loại bỏ tạp âm và chuyển đổi thành biểu diễn vector ngữ nghĩa.
* **Đầu vào (Input)**: Luồng dữ liệu bài viết thô lấy từ hàng đợi thông điệp theo từng mẻ thời gian.
* **Quy trình xử lý (Processing)**:
  1. Loại bỏ mã HTML, URL, ký tự đặc biệt vô nghĩa, số điện thoại rác.
  2. Chuẩn hóa teencode, từ viết tắt và tiếng lóng phổ biến trên mạng xã hội tiếng Việt.
  3. Loại bỏ các bài viết rác có độ dài dưới 10 ký tự hoặc không có nội dung chữ nghĩa.
  4. Đưa văn bản đã làm sạch qua mô hình nhúng câu tiếng Việt (`ViSoBERT`) để sinh vector đặc trưng 768 chiều.
* **Đầu ra (Output)**: Tập dữ liệu bài viết đã làm sạch kèm trường vector đặc trưng ngữ nghĩa sẵn sàng cho phân cụm.
* **Tiêu chí nghiệm thu (Acceptance Criteria)**:
  1. 100% bài viết chứa mã HTML hoặc URL rác được làm sạch mà không làm mất nội dung văn bản chính.
  2. Mỗi bài viết hợp lệ đều được gán một vector số học đậm đặc với độ dài chuẩn xác 768 chiều.

#### FR-03: Tự động phân cụm ngữ nghĩa không giám sát
* **Mức độ ưu tiên**: P1 (Bắt buộc)
* **Mô tả**: Tự động nhóm các bài viết thảo luận về cùng một chủ đề sự kiện dựa trên mật độ vector ngữ nghĩa mà không cần khai báo trước số lượng nhóm.
* **Đầu vào (Input)**: Tập hợp các vector ngữ nghĩa của mẻ dữ liệu hiện tại.
* **Quy trình xử lý (Processing)**:
  1. Áp dụng kỹ thuật giảm số chiều không gian vector để tối ưu khoảng cách lân cận.
  2. Chạy giải thuật gom cụm mật độ tự thích ứng (`HDBSCAN`) với tham số cấu hình kích thước cụm tối thiểu ($N_{\min} \ge 3$).
  3. Tự động nhận diện và gán nhãn `-1` cho các điểm dữ liệu nhiễu (bài viết đơn lẻ, không đủ mật độ để tạo thành xu hướng).
  4. Nhóm các bài viết có cùng nhãn cụm $(\ge 0)$ thành các cụm xu hướng ứng viên.
* **Đầu ra (Output)**: Danh sách các cụm bài viết liên quan; danh sách bài viết nhiễu được tách riêng.
* **Tiêu chí nghiệm thu (Acceptance Criteria)**:
  1. Hệ thống tự động chia cụm thành công mà không yêu cầu người dùng nhập tham số số cụm $k$.
  2. Các bài viết tin rác, quảng cáo đơn lẻ bị loại bỏ hoàn toàn khỏi danh sách xu hướng ứng viên với nhãn `-1`.

#### FR-04: Xếp hạng xu hướng đa tiêu chí (Trend Scoring)
* **Mức độ ưu tiên**: P1 (Bắt buộc)
* **Mô tả**: Định lượng mức độ bùng nổ của từng cụm xu hướng dựa trên công thức toán học đa chiều để sắp xếp thứ hạng.
* **Đầu vào (Input)**: Cụm bài viết gồm số lượng bài, thời điểm phát hành, các chỉ số tương tác và danh sách các nguồn đóng góp.
* **Quy trình xử lý (Processing)**:
  1. Tính toán chỉ số gia tốc tăng trưởng ($Velocity$): Tỷ lệ bài viết phát sinh mới trong khung giờ gần nhất so với chu kỳ trước.
  2. Tính toán chỉ số tươi mới ($Recency$): Hàm suy giảm thời gian dạng số mũ $e^{-\lambda \Delta t}$ dựa trên khoảng cách từ thời điểm đăng bài mới nhất đến hiện tại.
  3. Tính toán chỉ số tương tác tích lũy ($Engagement$): Tổng tương tác (xem, thích, bình luận, chia sẻ) có áp dụng trọng số logarit nhằm giảm thiểu thiên lệch do các bài viết đột biến tương tác.
  4. Tính toán chỉ số đa dạng nguồn ($Diversity$): Đo lường độ phủ của xu hướng trên nhiều nền tảng khác nhau (TikTok, YouTube, Báo chí).
  5. Tính tổng hợp điểm số $TrendScore$ và gán 1 trong 4 nhãn trạng thái vòng đời (`Emerging`, `Spiking`, `Peaked`, `Decaying`).
* **Đầu ra (Output)**: Điểm số $TrendScore$ chuẩn hóa và nhãn trạng thái vòng đời của từng xu hướng.
* **Tiêu chí nghiệm thu (Acceptance Criteria)**:
  1. Các xu hướng có tốc độ đăng bài mới tăng vọt trong 1 giờ qua phải đạt điểm $Velocity$ cao và được gắn nhãn `Emerging`.
  2. Xu hướng có bài viết xuất hiện đồng thời trên cả 3 nền tảng phải có điểm $Diversity$ cao hơn xu hướng chỉ xuất hiện trên 1 nền tảng đơn lẻ.

#### FR-05: Trích xuất tri thức cấp cụm qua AI (Cluster-level AI Enrichment)
* **Mức độ ưu tiên**: P1 (Bắt buộc)
* **Mô tả**: Tự động sinh tiêu đề, tóm tắt sự kiện, phân loại cảm xúc và đánh giá mức độ rủi ro cho từng cụm xu hướng thông qua mô hình ngôn ngữ lớn.
* **Đầu vào (Input)**: Danh sách 3–5 bài viết tiêu biểu nhất đại diện cho cụm (bài viết có lượng tương tác cao nhất hoặc nằm gần tâm cụm nhất).
* **Quy trình xử lý (Processing)**:
  1. Định dạng dữ liệu đầu vào thành prompt ngữ cảnh kèm hướng dẫn nghiêm ngặt về cấu trúc dữ liệu mong muốn.
  2. Gọi mô hình ngôn ngữ lớn qua cơ chế ép kiểu dữ liệu có cấu trúc (Structured Outputs).
  3. Trích xuất đủ 7 trường thông tin: tiêu đề chuẩn hóa (`topic`), tóm tắt diễn biến (`summary`), danh sách từ khóa chính (`keywords`), sắc thái cảm xúc (`sentiment`), loại nội dung (`content_type`), mức độ rủi ro (`risk_level`), và khuyến nghị hành động (`recommendation`).
  4. Xác thực dữ liệu đầu ra qua bộ kiểm tra schema; nếu sai cấu trúc tự động thử lại tối đa 2 lần.
* **Đầu ra (Output)**: Bản ghi JSON chứa toàn bộ tri thức phân tích chuyên sâu của xu hướng.
* **Tiêu chí nghiệm thu (Acceptance Criteria)**:
  1. 100% kết quả trả về từ mô hình ngôn ngữ lớn tuân thủ đúng định dạng JSON đã định nghĩa, không bị lỗi cú pháp làm sập pipeline.
  2. Tiêu đề xu hướng phải là câu văn tiếng Việt chuẩn mực, tóm tắt đúng bản chất sự kiện mà không bị ảo giác bịa đặt thông tin.

#### FR-06: Khử trùng lặp & Quản lý vòng đời xu hướng
* **Mức độ ưu tiên**: P1 (Bắt buộc)
* **Mô tả**: Nhận diện và hợp nhất các cụm bài viết thuộc cùng một sự kiện diễn ra qua nhiều chu kỳ tính toán, ngăn chặn hiện tượng phân mảnh một sự kiện thành nhiều xu hướng trùng lặp.
* **Đầu vào (Input)**: Cụm xu hướng mới ở mẻ hiện tại và danh sách các xu hướng đang hoạt động trong vòng 48 giờ trước đó từ cơ sở dữ liệu.
* **Quy trình xử lý (Processing)**:
  1. Tính toán độ tương đồng cosine giữa vector tâm cụm mới và vector tâm của các cụm cũ.
  2. Tính toán độ trùng lặp từ khóa chính (Jaccard Similarity).
  3. Kết hợp hệ số suy giảm khoảng cách thời gian để tạo độ tương đồng tổng hợp $S_{composite}$.
  4. Nếu $S_{composite} \ge 0.75$: Thực hiện gộp các bài viết mới vào bản ghi xu hướng cũ, cập nhật lại số liệu tương tác tích lũy, tính lại điểm xu hướng và cập nhật mốc thời gian gần nhất.
  5. Nếu $S_{composite} < 0.75$: Khởi tạo bản ghi xu hướng mới hoàn toàn.
* **Đầu ra (Output)**: Bản ghi xu hướng được cập nhật liên tục hoặc bản ghi xu hướng mới được tạo lập.
* **Tiêu chí nghiệm thu (Acceptance Criteria)**:
  1. Một sự việc kéo dài qua nhiều mẻ thu thập liên tiếp không bị sinh ra các bản ghi xu hướng trùng lặp rời rạc.
  2. Lịch sử biến động điểm theo từng chu kỳ được ghi nhận đầy đủ để phục vụ vẽ biểu đồ diễn biến.

#### FR-07: Truy vấn & Lọc danh sách xu hướng
* **Mức độ ưu tiên**: P1 (Bắt buộc)
* **Mô tả**: Cung cấp giao diện và dịch vụ API cho phép người dùng xem bảng xếp hạng xu hướng và lọc theo các tiêu chí chuyên biệt.
* **Đầu vào (Input)**: Tham số truy vấn: số trang (`page`), kích thước trang (`limit`), sắp xếp (`sort_by`), bộ lọc nguồn (`source`), bộ lọc cảm xúc (`sentiment`), bộ lọc rủi ro (`risk_level`), bộ lọc trạng thái (`lifecycle`), và từ khóa tìm kiếm (`keyword`).
* **Quy trình xử lý (Processing)**:
  1. Xác thực tham số đầu vào của yêu cầu.
  2. Truy vấn cơ sở dữ liệu dựa trên các chỉ mục (indexes) tối ưu.
  3. Đóng gói kết quả kèm siêu dữ liệu phân trang (tổng số bản ghi, tổng số trang).
* **Đầu ra (Output)**: Danh sách xu hướng thỏa mãn điều kiện lọc và sắp xếp.
* **Tiêu chí nghiệm thu (Acceptance Criteria)**:
  1. Hệ thống phản hồi danh sách xu hướng trong thời gian $< 100\text{ms}$ đối với các truy vấn có bộ lọc thông thường.
  2. Người dùng thao tác lọc theo bất kỳ tiêu chí nào (ví dụ: chỉ xem xu hướng `Emerging` hoặc có rủi ro `High`) đều nhận kết quả chính xác tức thì.

#### FR-08: Hiển thị chi tiết xu hướng & Lịch sử biến động
* **Mức độ ưu tiên**: P1 (Bắt buộc)
* **Mô tả**: Hiển thị hồ sơ toàn diện của một xu hướng cụ thể bao gồm bản tóm tắt phân tích từ AI, biểu đồ biến động điểm số theo thời gian và danh sách bài viết bằng chứng.
* **Đầu vào (Input)**: Mã định danh của xu hướng (`trend_id`).
* **Quy trình xử lý (Processing)**:
  1. Tải bản ghi chi tiết xu hướng từ cơ sở dữ liệu.
  2. Tải danh sách bài viết tiêu biểu đính kèm thuộc cụm xu hướng.
  3. Trực quan hóa bản tóm tắt, biểu đồ cảm xúc, cảnh báo mức độ rủi ro và biểu đồ đường thể hiện lịch sử điểm số.
* **Đầu ra (Output)**: Trang giao diện chi tiết xu hướng hoàn chỉnh và trực quan.
* **Tiêu chí nghiệm thu (Acceptance Criteria)**:
  1. Hiển thị đầy đủ thông tin phân tích chất lượng cao của AI và cho phép người dùng bấm vào đường dẫn để kiểm chứng bài viết gốc trên nền tảng mạng xã hội.

---

### 3.3 Chất lượng dịch vụ và phi chức năng (Quality of Service - QoS)

#### 3.3.1 Hiệu năng và Độ trễ (Performance)
* **NFR-PERF-01 (Độ trễ API)**: 95% các yêu cầu truy vấn danh sách hoặc chi tiết xu hướng từ Backend API phải có thời gian phản hồi dưới $100\text{ms}$.
* **NFR-PERF-02 (Thời gian xử lý mẻ)**: Toàn bộ chu trình xử lý mẻ của phân hệ AI (từ làm sạch, nhúng vector, gom cụm, tính điểm đến gọi LLM cho các cụm) cho một mẻ từ $1.000 - 3.000$ bài viết phải hoàn tất trong vòng dưới $60\text{ giây}$ trên môi trường thử nghiệm tiêu chuẩn.
* **NFR-PERF-03 (Tối ưu tài nguyên)**: Khối thu nạp dữ liệu bằng Golang phải tối ưu tài nguyên bộ nhớ, chiếm dụng không quá $30\text{MB}$ RAM cho mỗi tiến trình cào.

#### 3.3.2 Bảo mật và Quyền riêng tư (Security)
* **NFR-SEC-01 (Cơ chế BYOK an toàn)**: Khóa API dịch vụ trí tuệ nhân tạo của người dùng chỉ được lưu trữ trong biến môi trường hoặc bộ nhớ cấu hình nội bộ máy chủ, tuyệt đối không gửi về bất kỳ máy chủ bên thứ ba nào.
* **NFR-SEC-02 (Chính sách không hardcode bí mật - Zero-secrets)**: Mã nguồn không chứa bất kỳ khóa API, mật khẩu cơ sở dữ liệu hay token xác thực nào. Toàn bộ thông tin nhạy cảm phải được nạp thông qua tệp môi trường `.env`.

#### 3.3.3 Độ tin cậy và Tính sẵn sàng (Reliability & Availability)
* **NFR-REL-01 (Cách ly lỗi - Fault Isolation)**: Sự cố gián đoạn kết nối, thay đổi cấu trúc trang web hoặc bị chặn IP ở một crawler đơn lẻ (ví dụ: bot TikTok bị giới hạn tần suất) không được làm dừng các crawler khác và không được làm gián đoạn luồng xử lý AI.
* **NFR-REL-02 (Bộ đệm dữ liệu bền bỉ)**: Hàng đợi thông điệp Kafka phải lưu trữ dữ liệu an toàn trên đĩa cứng; khi phân hệ AI gặp sự cố dừng hoặc khởi động lại, dữ liệu thô chưa xử lý vẫn được bảo toàn nguyên vẹn để tiếp tục tiêu thụ sau khi dịch vụ phục hồi.

#### 3.3.4 Khả năng quan sát (Observability)
* **NFR-OBS-01 (Ghi log có cấu trúc)**: 100% các thành phần dịch vụ trong hệ thống phải áp dụng ghi log có cấu trúc (Structured Logging định dạng JSON) với đầy đủ ngữ cảnh: thời gian (Timestamp), mức độ log (INFO, WARN, ERROR), mã mẻ xử lý (Batch ID), và dấu vết lỗi (Error Stack Trace). Tuyệt đối cấm in log chuỗi vô nghĩa hoặc chèn biểu tượng cảm xúc vào chuỗi log.

---

### 3.4 Tuân thủ chính sách và pháp lý (Compliance)
* **COMP-01 (Chỉ thu thập nguồn mở công khai)**: Hệ thống chỉ được phép thu thập nội dung từ các tài khoản, kênh, trang thông tin và bài báo công khai. Tuyệt đối nghiêm cấm việc thu thập dữ liệu từ các nhóm kín, tin nhắn riêng tư hoặc phá vỡ cơ chế xác thực bảo vệ thông tin cá nhân.
* **COMP-02 (Tuân thủ bản quyền nội dung số)**: Hệ thống không sao chép nguyên văn toàn bộ tác phẩm để phát hành lại mà chỉ trích xuất tiêu đề, đoạn mô tả ngắn và chỉ số thống kê phục vụ mục đích nghiên cứu học thuật và trích dẫn liên kết nguồn gốc.

---

### 3.5 Ràng buộc thiết kế và hiện thực (Design and Implementation Constraints)
* **CON-01 (Đóng gói Docker)**: Toàn bộ hệ thống phải khởi chạy đồng bộ được thông qua Docker Compose mà không đòi hỏi người dùng phải cài đặt thủ công các môi trường runtime phức tạp trên máy host.
* **CON-02 (Kiến trúc Polyglot Monorepo)**: Mã nguồn được quản lý tập trung trong một kho lưu trữ duy nhất nhưng phân tách rõ ràng trách nhiệm công nghệ: Golang cho khối thu nạp dữ liệu và Backend API; Python cho khối xử lý phân tán và AI; TypeScript/React cho khối giao diện người dùng.

---

### 3.6 Yêu cầu chuyên biệt trí tuệ nhân tạo (AI/ML Requirements)

#### 3.6.1 Đặc tả mô hình (Model Specifications)
* **Mô hình nhúng ngữ nghĩa (Sentence Embedding)**: Sử dụng mô hình `ViSoBERT` (hoặc biến thể bi-encoder tiếng Việt tương đương) được huấn luyện chuyên biệt trên văn bản mạng xã hội tiếng Việt để chuyển đổi câu thành vector 768 chiều.
* **Thuật toán gom cụm mật độ (Density Clustering)**: Sử dụng giải thuật `HDBSCAN` kết hợp giảm chiều `UMAP`. Cấu hình tham số tối thiểu: `min_cluster_size = 3`, `min_samples = 2` để đảm bảo nhận diện nhạy các xu hướng mới bắt đầu hình thành.
* **Mô hình ngôn ngữ lớn (LLM)**: Hỗ trợ linh hoạt các mô hình ngôn ngữ lớn hàng đầu có hỗ trợ tiếng Việt tốt (Google Gemini 1.5/2.0 Flash, OpenAI GPT-4o-mini, hoặc mô hình cục bộ Llama 3) qua giao thức chuẩn hóa.

#### 3.6.2 Quản lý dữ liệu và Tiền xử lý (Data Management)
* **Xử lý đặc thù mạng xã hội tiếng Việt**: Tích hợp từ điển chuẩn hóa teencode tiếng Việt để ánh xạ các từ viết tắt phổ biến (ví dụ: *k*, *ko* $\rightarrow$ *không*; *dc*, *đc* $\rightarrow$ *được*; *j* $\rightarrow$ *gì*) về dạng chuẩn trước khi tạo vector ngữ nghĩa nhằm tránh phân tán mật độ vector.

#### 3.6.3 Kiểm soát an toàn và Chống ảo giác (Guardrails & Hallucination Mitigation)
* **Ràng buộc cấu trúc nghiêm ngặt (Strict Schema Enforcement)**: Yêu cầu LLM trả lời thông qua cơ chế JSON Mode với Schema định sẵn:
  ```json
  {
    "topic": "chuỗi tiêu đề ngắn gọn dưới 15 từ",
    "summary": "chuỗi tóm tắt diễn biến cốt lõi dưới 60 từ",
    "keywords": ["từ khóa 1", "từ khóa 2", "từ khóa 3"],
    "sentiment": "positive | negative | neutral",
    "content_type": "breaking_news | entertainment | social_debate | lifestyle | technology",
    "risk_level": "low | medium | high",
    "recommendation": "khuyến nghị hành động ngắn gọn"
  }
  ```
* **Chống ảo giác (Grounding on Cluster Data)**: Prompt gửi vào LLM chỉ chứa nội dung thực tế của các bài viết đại diện trong cụm, kèm chỉ thị nghiêm cấm việc suy diễn thêm các sự kiện ngoài đời thực không có trong dữ liệu được cung cấp.

#### 3.6.4 Vòng đời mô hình và Suy giảm thời gian (Lifecycle & Drift)
* Bổ sung hàm suy giảm theo thời gian (Temporal Decay) vào trọng số vector và điểm xu hướng để các chủ đề cũ tự động giảm nhiệt theo quy luật thoái trào tự nhiên, nhường vị trí hàng đầu cho các xu hướng mới nổi.

---

## 4. Thẩm định và kiểm chứng (Verification)

### 4.1 Phương pháp kiểm chứng (Verification Methods)
Mỗi yêu cầu trong tài liệu này được kiểm chứng thông qua 1 trong 4 phương pháp chuẩn CMMI:
* **T (Test - Kiểm thử)**: Thực thi kiểm thử tự động (Unit Test, Integration Test) với dữ liệu đầu vào và kiểm tra tính chính xác của đầu ra thông qua mã nguồn.
* **D (Demonstration - Thực chứng)**: Thao tác thực tế trên giao diện người dùng Web Dashboard và quan sát hành vi của hệ thống.
* **I (Inspection - Thanh tra)**: Rà soát trực tiếp mã nguồn, cấu hình Docker hoặc tài liệu thiết kế.
* **A (Analysis - Phân tích)**: Sử dụng các công cụ đo lường thống kê (như tính toán ma trận tương quan, đo độ trễ API, đo mức độ chiếm dụng bộ nhớ RAM).

### 4.2 Môi trường kiểm chứng (Verification Environment)
* Máy chủ thử nghiệm vận hành hệ điều hành Linux (EndeavourOS hoặc Ubuntu Server).
* Cụm container Docker chạy các dịch vụ: Kafka, Zookeeper/KRaft, MongoDB, Go Backend API, Python Processor, Web Dashboard.
* Bộ dữ liệu thử nghiệm thực tế thu thập tối thiểu $3.000 - 5.000$ bài viết tiếng Việt từ YouTube, TikTok và Báo chí.

### 4.3 Ma trận truy xuất hai chiều (Bidirectional Traceability Matrix)

Bảng ánh xạ đảm bảo 100% mục tiêu nghiệp vụ trong `docs/BRD.md` được hiện thực hóa bởi các yêu cầu kỹ thuật trong `docs/SRS.md` và có phương pháp kiểm chứng tương ứng:

| Mục tiêu nghiệp vụ (BO) | Yêu cầu nghiệp vụ (BR) | Kịch bản người dùng (US) | Yêu cầu chức năng (FR) | Yêu cầu phi chức năng (NFR) | Phương pháp kiểm chứng |
| :--- | :--- | :--- | :--- | :--- | :---: |
| **BO-01** (Tự chủ chi phí) | **BR-06** (Tự triển khai/BYOK) | Toàn bộ kịch bản | **FR-01**, **FR-05** | **NFR-SEC-01**, **CON-01** | **I, D** |
| **BO-02** (Phát hiện sớm) | **BR-01** (Đa nguồn)<br>**BR-02** (Không keyword)<br>**BR-03** (Tốc độ gia tăng) | **US-01** (Đa nền tảng)<br>**US-02** (Mới nổi) | **FR-01** (Đa nguồn)<br>**FR-02** (Làm sạch)<br>**FR-03** (Gom cụm)<br>**FR-04** (TrendScore) | **NFR-PERF-02**, **AIML-01**, **AIML-02** | **T, A** |
| **BO-03** (Tốc độ ra quyết định) | **BR-04** (Trích xuất tri thức) | **US-03** (Tóm tắt & Rủi ro) | **FR-05** (LLM Enrichment)<br>**FR-08** (Chi tiết xu hướng) | **AIML-03** (Guardrails), **NFR-PERF-01** | **T, D** |
| **BO-04** (Bảo toàn lịch sử) | **BR-05** (Khử trùng lặp chu kỳ) | **US-04** (Dòng thời gian) | **FR-06** (Deduplication)<br>**FR-07** (Truy vấn & Lọc) | **AIML-04** (Decay), **NFR-REL-02** | **T, D** |

---

## 5. Phụ lục kỹ thuật (Appendixes)

### 5.1 Công thức toán học tính điểm xu hướng ($TrendScore$)
Điểm số xu hướng được tính toán tại mỗi chu kỳ xử lý theo công thức:
$$TrendScore = \alpha \cdot \text{Velocity} + \beta \cdot \text{Recency} + \gamma \cdot \ln(1 + \text{Engagement}) + \delta \cdot \text{Diversity}$$

Trong đó:
* $\text{Velocity} = \frac{N_{current} - N_{previous}}{\max(1, N_{previous})}$: Gia tốc tăng trưởng bài viết.
* $\text{Recency} = e^{-\lambda \cdot \Delta t}$: Hàm suy giảm số mũ theo thời gian trôi qua $\Delta t$ kể từ bài viết mới nhất.
* $\text{Engagement} = w_v \cdot \text{Views} + w_l \cdot \text{Likes} + w_c \cdot \text{Comments} + w_s \cdot \text{Shares}$: Trọng số tương tác tích lũy.
* $\text{Diversity} = 1 - \sum_{i} p_i^2$: Chỉ số đa dạng nguồn tin (Simpson's Diversity Index), trong đó $p_i$ là tỷ lệ bài viết thuộc nguồn thứ $i$.
* $\alpha, \beta, \gamma, \delta$: Các hệ số trọng số cấu hình hệ thống (mặc định $\alpha=0.35, \beta=0.25, \gamma=0.25, \delta=0.15$).

### 5.2 Công thức độ tương đồng hợp nhất xu hướng ($S_{composite}$)
Độ tương đồng phục vụ thuật toán khử trùng lặp qua các chu kỳ được tính theo công thức:
$$S_{composite} = w_{emb} \cdot \cos(\vec{V}_{new}, \vec{V}_{old}) + w_{key} \cdot \text{Jaccard}(K_{new}, K_{old}) + w_{time} \cdot e^{-\mu \cdot \Delta T}$$

Trong đó:
* $\cos(\vec{V}_{new}, \vec{V}_{old})$: Độ tương đồng cosine giữa hai vector tâm cụm.
* $\text{Jaccard}(K_{new}, K_{old}) = \frac{|K_{new} \cap K_{old}|}{|K_{new} \cup K_{old}|}$: Độ trùng lặp tập từ khóa trích xuất.
* $e^{-\mu \cdot \Delta T}$: Hệ số phạt suy giảm theo khoảng cách thời gian giữa hai cụm $\Delta T$.
* Nếu $S_{composite} \ge 0.75$, hệ thống hợp nhất cụm mới vào cụm cũ.
