# ADR-0012: Stage Processing dùng BERTopic với e5 trên Modal, không dùng thư viện BERTrend

> Status: Accepted, sửa bởi [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-11-12<br>
> Thay thế: [ADR-0003](0003-visobert-and-hdbscan-for-topic-clustering.md) (encoder ViSoBERT)<br>
> Liên quan: [ADR-0011](0011-backend-orchestrated-pipeline.md), [trend.md](../trend.md), [trend-processing.md](../trend-processing.md), [processor-structure.md](../03-architecture.md)

## Bối cảnh

Stage Processing phải biến `item_documents` thành `Topic`, `TopicObservation`, `Trend` và `TrendObservation` theo mô hình ở `trend.md`. Mô hình đó yêu cầu topic ID ổn định qua các lần chạy, điều kiện ba giá trị (TRUE/FALSE/UNKNOWN), lifecycle `CANDIDATE → RISING → PEAKED → FALLING → ENDED`, và TrendScore theo B/V/S. Có hai experiment trong repo để tham khảo:

- `experiments/bertopic`:
  - BERTopic (UMAP, HDBSCAN, c-TF-IDF) chạy được trên 65k document.
  - Encoder MiniLM chỉ đạt clustering 24.36 trên VN-MTEB. `multilingual-e5-large-instruct` đạt ARI 1.0 trên bộ demo có nhãn (MiniLM 0.81). Trên sample 2000, outlier giảm từ 17.5% xuống 5.5%.
  - ViSoBERT với mean pooling gộp gần hết document thành một cụm.
  - e5 encode 66k document trên CPU laptop mất khoảng 15 giờ, nên chạy trên GPU của Modal (`packages/modal-apps/embed.py`).
- `experiments/bertrend`:
  - Popularity chỉ là số document cộng dồn có decay, không dùng engagement.
  - `source` là domain URL, không phải channel độc lập.
  - Không có khái niệm episode hay lifecycle.
  - 2.288/2.766 slice theo ngày train lỗi vì quá ít data.
  - Join theo text làm đếm dư document; centroid không được cập nhật sau khi merge.
  - State là một file dill 156 MB.
  - Kéo theo Streamlit, openai, langchain; upstream đang vá mà chưa commit.

## Các phương án

- Dùng BERTrend làm thư viện: có sẵn cơ chế merge theo thời gian, nhưng mô hình trend khác `trend.md`, phụ thuộc nặng và khó bảo trì.
- Chỉ dùng BERTopic, tự viết lớp theo thời gian theo `trend.md`: phải tự viết phần khớp topic và lifecycle (khoảng vài trăm dòng), nhưng mỗi khái niệm đều khớp tài liệu.
- Fit BERTopic một lần rồi `transform` document mới: nhanh, nhưng phát hiện topic mới kém và phải version model.

## Quyết định

> In the context of near-real-time trend detection on Vietnamese multi-platform posts, facing a news-oriented BERTrend whose popularity and source semantics differ from docs/trend.md, we decided for BERTopic per evaluation window with our own topic matching and lifecycle, encoding with multilingual-e5-large-instruct on Modal, to keep every signal explainable by the thesis model, accepting more own code and a GPU dependency, because correctness of topic identity, channel counting and null-vs-zero handling matters more than reusing BERTrend's pipeline.

- **Pipeline** (Amended by [ADR-0013](0013-processing-steps-by-checkpoint.md): Processing nay gồm SELECT_DOCUMENTS → EMBED_DOCUMENTS → FILTER_OFF_QUERY → CLUSTER_DOCUMENTS → MATCH_TOPICS → ANALYZE_TOPICS → EVALUATE_TRENDS, step INGEST đổi tên thành STORE_OBSERVATIONS. các ý về run kind và T bên dưới vẫn giữ nguyên):
  - INGEST và REPROCESS chạy thêm stage Processing gồm EMBED_DOCUMENTS → DISCOVER_TOPICS → EVALUATE_TRENDS, với T là thời điểm seal.
  - Kind EVALUATE chỉ chạy Processing tại T do người dùng chọn, dùng để backtest.
  - Backend từ chối T nhỏ hơn T đã hoàn tất gần nhất, vì trạng thái trend phụ thuộc thứ tự thời gian.
- **Input:** document có `published_at` trong `[T − cluster_window, T]`. `cluster_window ≤ max_item_age`. Document cũ hơn vẫn được lưu nhưng không tham gia xử lý.
- **Embedding:**
  - Vector được cache trong `document_embeddings` theo identity: model, revision, prompt, max length.
  - Vector của hai identity khác nhau không bao giờ được trộn.
  - Provider là `modal` (mặc định) hoặc `local`.
- **Gom cụm:** BERTopic trên vector có sẵn. Bắt buộc `language="multilingual"`, nếu không c-TF-IDF sẽ bỏ dấu tiếng Việt khỏi keyword.
- **Khớp topic:** mượn ý tưởng của BERTrend là so cosine giữa centroid, nhưng khớp tham lam một-một, có ngưỡng, và cập nhật centroid sau mỗi lần khớp. ID của topic mới là UUIDv5 theo `(run, cluster)`, nên retry cho cùng kết quả.
- **Tín hiệu:**
  - Cửa sổ theo `published_at`.
  - Baseline chỉ tính trên các cửa sổ đã được thu thập (theo `coverage_start`); cửa sổ chưa thu thập là null, không phải 0.
  - Channel là `source:author` (Threads dùng username). Channel ngoài seed là channel không có observation nào thuộc `discovery.scope = seed`.
  - TrendScore đúng mục 12 của `trend.md`. Thiếu tham số thì score là null.
- **Baseline so sánh:** nhãn noise/weak/strong kiểu BERTrend được tính lại trên cùng số đếm, lưu ở `topic_observations.evaluation.bertrend`. Nhãn này chỉ dùng để đánh giá, không quyết định lifecycle.
- **Tham số:** đọc từ env của Backend (`PROCESSING_*`) và snapshot vào từng run. Không có default ngầm trong code.

## Hệ quả

- **Tích cực:**
  - Topic, trend và score giải thích được bằng `trend.md`.
  - Retry và chạy lại cùng T là idempotent.
  - Image worker không chứa torch: BERTopic chỉ import sentence-transformers khi cần, nên dependency này được loại bằng uv override.
  - Dashboard đọc dữ liệu thật qua `GET /api/v1/analytics/snapshot`.
- **Tiêu cực:**
  - Cần mạng và credential Modal. Lần đầu embed toàn bộ cửa sổ tốn GPU (ước tính dưới $1 cho 66k document).
  - UMAP và HDBSCAN chạy trên một máy (driver); Spark chỉ còn dùng ở Preprocessing.
  - Cụm tạp vẫn có thể thành trend cho đến khi có bước LLM chấm độ nhất quán (đợt sau): gửi kèm mẫu ngẫu nhiên đã lưu ở `topics.sample_document_ids`, cụm tạp chỉ bị gắn cờ.
  - Các ngưỡng (cửa sổ 6h, baseline 12 cửa sổ, `min_cluster_size`, trọng số score) là giá trị thử, phải hiệu chỉnh bằng backtest.
