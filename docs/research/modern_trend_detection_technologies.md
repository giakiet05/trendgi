# Tổng quan công nghệ phát hiện xu hướng và phân tích mạng xã hội hiện đại (2024–2026)

> Historical research/design note, preserved during the 2026-12-08 documentation consolidation. Its dated observations and proposals are not current runtime defaults. Use the [documentation index](../../README.md) for implementation guides.

## 1. Đánh giá sự thoái trào của các kỹ thuật truyền thống

### 1.1. Các kỹ thuật không còn phù hợp làm lõi xử lý (Obsolete Core)
* **TF-IDF & N-gram truyền thống**: Chỉ so khớp mặt chữ (Lexical Matching), hoàn toàn không hiểu ngữ cảnh, từ đồng nghĩa hoặc câu nói ẩn dụ. Dữ liệu mạng xã hội nhiều teencode, viết tắt, cấu trúc phi chuẩn khiến các kỹ thuật này sinh ra ma trận thưa (Sparse Matrix) với độ nhiễu cực cao.
* **Naive Bayes & Từ điển cảm xúc tĩnh (Polarity Dictionary)**:
  * Naive Bayes giả định các từ độc lập với nhau, dẫn đến phán đoán sai lệch nghiêm trọng khi gặp câu phủ định, câu điều kiện hoặc châm biếm ("Quán phục vụ nhanh ghê, chờ có 2 tiếng").
  * Từ điển tĩnh không thể bắt kịp tốc độ sinh từ lóng (slang/teencode) trên không gian mạng.

### 1.2. Vị trí tồn tại hiện nay của các kỹ thuật cũ
Các kỹ thuật này không biến mất hoàn toàn mà dịch chuyển xuống làm tầng phụ trợ tối ưu hiệu năng:
* **BM25 (Bản mở rộng của TF-IDF)**: Vẫn là thuật toán tìm kiếm từ khóa mặc định trong Elasticsearch và OpenSearch, thường kết hợp với Vector Search trong mô hình tìm kiếm lai (Hybrid Search).
* **c-TF-IDF (Class-based TF-IDF)**: Được dùng trong framework BERTopic để trích xuất các từ khóa đặc trưng đại diện cho từng cụm sau khi đã gom cụm xong.
* **N-gram**: Làm nền tảng cho các thuật toán tách từ (Byte-Pair Encoding, WordPiece) trong quá trình tiền xử lý của các mô hình ngôn ngữ lớn (LLM).

---

## 2. Bốn tầng công nghệ chuẩn mực hiện nay (State-of-the-Art Architecture)

### Tầng 1: Biểu diễn ngữ nghĩa bằng Vector đậm đặc (Dense Sentence Embedding)
* **Bản chất**: Sử dụng mô hình Transformer tiền huấn luyện để nén toàn bộ câu văn thành một vector số thực đậm đặc (thường là 768 hoặc 1024 chiều), bảo toàn toàn bộ ngữ nghĩa và quan hệ ngữ cảnh.
* **Mô hình phổ biến**:
  * Đa ngôn ngữ: `bge-m3`, `paraphrase-multilingual-mpnet-base-v2`, `text-embedding-3-small`.
  * Tiếng Việt: `Vietnamese-bi-encoder`, `phobert-base-v2`, `vi-mdeberta`.
* **Ưu điểm**: Hai bài viết diễn đạt hoàn toàn khác nhau về từ vựng nhưng cùng một bản chất sự việc vẫn nằm sát nhau trong không gian vector.

### Tầng 2: Giảm chiều & Gom cụm mật độ tự thích ứng (Dimensionality Reduction & Density Clustering)
* **Giảm chiều (UMAP - Uniform Manifold Approximation and Projection)**:
  * Hạ không gian từ 768 chiều xuống còn khoảng 5–10 chiều.
  * Giữ nguyên cấu trúc hình học lân cận giữa các văn bản, đồng thời giúp thuật toán gom cụm phía sau chạy nhanh hơn và tránh hiện tượng bùng nổ chiều dữ liệu (Curse of Dimensionality).
* **Gom cụm mật độ (HDBSCAN - Hierarchical Density-Based Spatial Clustering of Applications with Noise)**:
  * Tự động phát hiện số lượng cụm dựa trên mật độ dữ liệu thực tế (không cần truyền tham số K cố định như K-Means).
  * Tự động nhận diện và gán nhãn `-1` cho các bài viết đơn lẻ, tin rác (Noise Filtering), không ép các bài viết rác vào bất kỳ xu hướng nào.
* **BERTopic Framework**: Bộ công cụ đóng gói hoàn chỉnh pipeline gồm: *Embedding -> UMAP -> HDBSCAN -> c-TF-IDF*.

### Tầng 3: Tóm tắt, Phân tích cảm xúc & Đánh giá rủi ro (LLM Reasoning Layer)
* **Bản chất**: Thay vì dùng các mô hình phân loại nhị phân cũ, cụm bài viết được đưa vào mô hình ngôn ngữ lớn thông qua cơ chế Structured Outputs (JSON Schema cố định).
* **Mô hình phổ biến**: Claude 3.5 Sonnet, GPT-4o-mini, Gemini 1.5/2.0 Flash, Llama 3.3, Qwen 2.5.
* **Trách nhiệm của LLM trong pipeline**:
  1. **Đặt tên chủ đề (Topic Labeling)**: Tạo tiêu đề xu hướng ngắn gọn, trực diện, có tính báo chí.
  2. **Tóm tắt sự kiện (Summarization)**: Rút trích 2–3 luận điểm cốt lõi của xu hướng.
  3. **Phân tích cảm xúc đa chiều (Fine-grained Sentiment)**: Nhận diện sắc thái tinh tế (Ủng hộ, Bất bình, Châm biếm, Hoang mang).
  4. **Đánh giá mức độ rủi ro (Risk Scoring)**: Đo lường tác động tiêu cực tiềm ẩn đối với xã hội hoặc thương hiệu.

### Tầng 4: Hạ tầng luồng & Tính toán phân tán (Streaming & Big Data Infrastructure)
* **Apache Kafka**: Xương sống hàng đợi phân tán (Message Queue), đệm dữ liệu cào từ đa nguồn (Facebook, TikTok, YouTube, Báo chí), cô lập sự cố của từng crawler độc lập.
* **PySpark / Apache Flink**: Đọc dữ liệu theo micro-batch (15–30 phút) từ Kafka, phân tán làm sạch, tính toán chỉ số tương tác và chuẩn bị dữ liệu cho tầng AI.
* **Database Layer**:
  * Document Store (MongoDB): Lưu trữ cấu trúc xu hướng, metadata bài viết phục vụ truy vấn linh hoạt.
  * Vector Store (Qdrant, Milvus, Chroma - tùy chọn): Lưu trữ embedding phục vụ so sánh độ tương đồng và khử trùng lặp xu hướng (Trend Deduplication) giữa các chu kỳ.

---

## 3. Phân tích chuyên sâu về BERTopic & Mối quan hệ với HDBSCAN

### 3.1. Bản chất kỹ thuật & Sự khác biệt tầng thứ
* **HDBSCAN là thuật toán gom cụm thuần túy (Clustering Algorithm)**:
  * Đầu vào: Vector số học trong không gian nhiều chiều.
  * Đầu ra: Định danh cụm số nguyên (`0, 1, 2...`) hoặc `-1` (nhiễu/rác).
  * Đặc điểm: Thuần túy tính toán khoảng cách hình học, không hiểu ngôn ngữ và không có khả năng đặt tên chủ đề.
* **BERTopic là khung quy trình mô hình hóa chủ đề hoàn chỉnh (Topic Modeling Framework)**:
  * Không phải là một thuật toán đơn lẻ cạnh tranh ngang hàng với HDBSCAN.
  * **HDBSCAN chính là thuật toán gom cụm mặc định chạy bên trong lõi của BERTopic**.
  * Quy trình 5 bước module hóa của BERTopic:
    1. *Embedding*: Chuyển văn bản thành vector (Sentence-Transformers).
    2. *Dimensionality Reduction*: Giảm chiều vector bằng UMAP.
    3. *Clustering*: Gom cụm mật độ bằng **HDBSCAN**.
    4. *Tokenization*: Gom văn bản trong cụm và băm từ (CountVectorizer).
    5. *Topic Representation*: Rút trích từ khóa đặc trưng bằng c-TF-IDF (hoặc tích hợp LLM).

### 3.2. Sự phát triển từ 2022 đến nay (2024–2026)
* **LLM-Only Clustering (như TnT-LLM của Microsoft 2024)**: Đẩy trực tiếp văn bản vào context của LLM để tự phân nhóm. Cách tiếp cận này rất chậm, tiêu tốn chi phí token lớn, không khả thi cho luồng dữ liệu mạng xã hội lớn và liên tục.
* **Kiến trúc module lai (Modular Hybrid Architecture)**: Sự kết hợp giữa *HDBSCAN (toán học gom cụm tốc độ cao)* và *LLM (hiểu sâu và suy luận ngữ nghĩa)* được công nhận là giải pháp cân bằng tối ưu giữa hiệu năng, chi phí và độ chính xác.
* **Cải tiến dòng thời gian (Time-Aware Embeddings & Decay)**: Bổ sung trọng số thời gian phát hành bài viết và tốc độ tăng trưởng tương tác vào vector để ưu tiên phát hiện xu hướng mới nổi.

---

## 4. Chiến lược ứng dụng cho Khóa luận tốt nghiệp

### 4.1. Sự tương thích với Đề cương chi tiết
* Đề cương KLTN ghi nhận sử dụng thuật toán **HDBSCAN**. Việc ứng dụng nguyên lý kiến trúc của BERTopic hoặc sử dụng chính HDBSCAN hoàn toàn đồng nhất về mặt học thuật và kỹ thuật 100%.
* Luận điểm bảo vệ: Sử dụng HDBSCAN làm lõi gom cụm không giám sát dựa trên mật độ vector ngữ nghĩa, sau đó kết hợp mô hình ngôn ngữ lớn để vượt qua giới hạn từ khóa rời rạc của c-TF-IDF truyền thống.

### 4.2. Khuyến nghị thực thi kỹ thuật (PoC vs. Production Pipeline)
* **Giai đoạn thử nghiệm nhanh (Proof of Concept - PoC)**:
  * Sử dụng thư viện `bertopic` dựng sẵn trên tập dữ liệu mẫu (offline notebook) để nhanh chóng đánh giá chất lượng phân cụm và trực quan hóa sơ đồ chủ đề báo cáo tiến độ.
* **Giai đoạn triển khai hệ thống phân tán thực tế (Production Pipeline)**:
  * **Không nên nhúng nguyên khối thư viện `bertopic`** vào pipeline Spark/Backend vì tính đóng gói nguyên khối (monolithic package), khó mở rộng phân tán trên cụm PySpark và dễ gây quá tải bộ nhớ RAM/GPU.
  * **Nên bóc tách thành các module độc lập**:
    $$\text{PySpark Preprocessing} \rightarrow \text{Sentence Transformers} \rightarrow \text{HDBSCAN} \rightarrow \text{LLM Reasoning (JSON Output)}$$
  * Thay thế hoàn toàn bước rút từ khóa c-TF-IDF bằng LLM để nhận trực tiếp tiêu đề bài báo chuẩn hóa, bản tóm tắt sự kiện, nhãn cảm xúc và điểm rủi ro.
