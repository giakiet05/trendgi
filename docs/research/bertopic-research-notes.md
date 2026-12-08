# BERTopic: ghi chú Best Practices và Tips & Tricks

> Historical research/design note, preserved during the 2026-12-08 documentation consolidation. Its dated observations and proposals are not current runtime defaults. Use the [documentation index](../../README.md) for implementation guides.

Cập nhật: 03/11/2026.

## 1. Phạm vi và trạng thái

- Tổng hợp các điểm có thể áp dụng từ [Best Practices](https://maartengr.github.io/BERTopic/getting_started/best_practices/best_practices.html) và [Tips & Tricks](https://maartengr.github.io/BERTopic/getting_started/tips_and_tricks/tips_and_tricks.html).
- Đang tìm hiểu và thí nghiệm, chưa quyết định tích hợp BERTopic vào Processor.
- Hướng đã thống nhất khi thảo luận: LLM phân tích riêng sau khi nhận output BERTopic. Chưa triển khai bước này.
- Các tham số trong ví dụ của tác giả là điểm xuất phát; cần đánh giá trên data tiếng Việt của hệ thống.
- BERTopic hỗ trợ khám phá và biểu diễn topic. Việc xác nhận trend vẫn cần bằng chứng theo thời gian, nguồn độc lập và độ phủ thu thập theo [phương pháp hiện tại](../trend.md).

## 2. Tính sẵn và tái sử dụng embedding

- Tách bước tính embedding khỏi bước fit BERTopic để thử nhiều cấu hình UMAP/HDBSCAN mà không encode lại cùng data.
- Cache trọng số model chỉ tránh tải model lại; cache embedding mới tránh chạy model để tính lại vector của document.
- Notebook giữ embedding trong bộ nhớ khi kernel còn sống. Muốn dùng giữa các phiên thì lưu ra file.
- Khi truyền embedding có sẵn, vẫn cung cấp embedding model nếu các bước representation hoặc inference sau đó cần encode thêm.

Ví dụ với tập `docs` tiếng Anh của Quick Start:

```python
from bertopic import BERTopic
from sentence_transformers import SentenceTransformer

encoder = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
document_vectors = encoder.encode(docs, show_progress_bar=True)

topic_model = BERTopic(embedding_model=encoder, verbose=True)
topics, probs = topic_model.fit_transform(docs, embeddings=document_vectors)
```

Đề xuất cho cache thực nghiệm:

- Giữ danh sách item ID theo đúng thứ tự các hàng vector; `document_vectors[i]` phải tương ứng `docs[i]`.
- Ghi model/revision, cấu hình encode, cách tiền xử lý và dấu vết nội dung đầu vào.
- Tính lại khi đầu vào hoặc cấu hình tạo vector thay đổi; không tái sử dụng chỉ vì số document bằng nhau.
- Chọn embedding bằng chất lượng trên data thực tế; thứ hạng benchmark chung không tự chứng minh phù hợp với post tiếng Việt.

Nguồn: [Embeddings](https://maartengr.github.io/BERTopic/getting_started/embeddings/embeddings.html), [Best Practices: pre-calculate embeddings](https://maartengr.github.io/BERTopic/getting_started/best_practices/best_practices.html#pre-calculate-embeddings).

## 3. Data đầu vào và khả năng tái lập

### 3.1. Độ dài document

- Kiểm tra giới hạn token của embedding model. Document quá dài có thể bị cắt, làm mất thông tin ở phần sau.
- Có thể chia bài dài thành đoạn hoặc câu; cần thử mức chia phù hợp để tránh mất ngữ cảnh.
- Nếu một item tạo nhiều đoạn, giữ liên kết về item gốc. Không đếm các đoạn thành nhiều bài hoặc nhiều nguồn độc lập khi đánh giá trend.

### 3.2. Kiểm soát ngẫu nhiên

- Đặt `random_state` của UMAP để so sánh các cấu hình trong điều kiện kiểm soát.
- Giữ cố định data, thứ tự document, phiên bản thư viện và cấu hình khi so sánh.
- Ghi seed, model, phần cứng và cấu hình của từng lần chạy. Seed không bảo đảm kết quả giống nhau qua mọi môi trường và không chứng minh chất lượng cụm.
- UMAP phục vụ clustering thường giảm xuống nhiều hơn hai chiều; phép chiếu 2D để vẽ là bước quan sát riêng.

Nguồn: [Document length](https://maartengr.github.io/BERTopic/getting_started/tips_and_tricks/tips_and_tricks.html#document-length), [UMAP reproducibility](https://umap-learn.readthedocs.io/en/latest/reproducibility.html).

## 4. Điều chỉnh clustering và biểu diễn topic

### 4.1. Số lượng và kích thước cụm

- Ưu tiên thử tham số clustering để điều chỉnh độ chi tiết của topic.
- `min_cluster_size` của HDBSCAN ảnh hưởng việc hình thành cụm; `nr_topics` của BERTopic gộp topic sau khi tạo.
- Không sao chép `min_cluster_size=150` từ ví dụ abstract sang post tiếng Việt khi chưa đánh giá mật độ data và kích thước batch.
- Ghi số cụm, phân bố kích thước và tỷ lệ outlier; nhiều cụm hơn hoặc ít outlier hơn chưa mặc định tốt hơn.

Nguồn: [Parameter tuning](https://maartengr.github.io/BERTopic/getting_started/parameter%20tuning/parametertuning.html).

### 4.2. Stop words, vocabulary và keywords

- Giữ ngữ cảnh cho embedding; tránh xóa stop words hàng loạt trước khi encode.
- Lọc stop words bằng `CountVectorizer` ở bước tạo representation sau clustering.
- `stop_words="english"` chỉ phù hợp với ví dụ tiếng Anh. Tiếng Việt cần chọn tokenizer và danh sách từ phù hợp; tránh xóa tùy tiện từ phủ định hoặc từ quan trọng với tên sự kiện.
- Thử `ngram_range` để lấy cả từ đơn và cụm từ. Các n-gram của vectorizer không tự bảo đảm là một từ ghép tiếng Việt đã được phân đoạn đúng.
- Trong luồng mặc định, vectorizer fit trên document đã gộp theo topic. Vì vậy, `min_df=2` được xét trên các document gộp, không phải hai post gốc; cần kiểm tra nguy cơ bỏ từ chỉ đặc trưng cho một topic.
- Có thể cập nhật representation mà không chạy lại embedding và clustering:

```python
from sklearn.feature_extraction.text import CountVectorizer

keyword_vectorizer = CountVectorizer(stop_words="english")
topic_model.update_topics(docs, vectorizer_model=keyword_vectorizer)
```

- `ClassTfidfTransformer(reduce_frequent_words=True)` điều chỉnh trọng số để giảm tác động của từ quá phổ biến; không trực tiếp xóa từ theo danh sách.
- `KeyBERTInspired` là lựa chọn tùy thử để cải thiện keywords bằng thông tin ngữ nghĩa.
- MMR giúp giảm keywords gần trùng nghĩa. Tăng `diversity` ưu tiên đa dạng hơn, cần kiểm tra việc giữ đúng nội dung topic.
- Multi-aspect representation cho phép giữ nhiều cách mô tả cùng topic để đối chiếu. Đổi nhãn hoặc keywords không chứng minh clustering tốt hơn.

Nguồn: [Vectorizers](https://maartengr.github.io/BERTopic/getting_started/vectorizers/vectorizers.html), [c-TF-IDF](https://maartengr.github.io/BERTopic/getting_started/ctfidf/ctfidf.html), [Representation models](https://maartengr.github.io/BERTopic/getting_started/representation/representation.html).

### 4.3. Truy cập kết quả để kiểm tra

- `get_topic_info()`: ID, số document và mô tả topic.
- `get_topic(topic_id)`: keywords cùng trọng số; điểm c-TF-IDF không phải xác suất đúng của topic.
- `get_document_info(docs)` và `get_representative_docs(topic_id)`: kiểm tra nội dung thực tế của cụm, không chỉ nhìn tên.
- `topic_model.c_tf_idf_`: ma trận topic–term. Lấy vocabulary bằng `topic_model.vectorizer_model.get_feature_names_out()`; ví dụ `get_feature_names()` trên trang Tips & Tricks đã cũ.
- Giữ mapping giữa hàng ma trận và topic ID; không mặc định chỉ số hàng luôn bằng topic ID, đặc biệt khi có `-1`.

Nguồn: [BERTopic API](https://maartengr.github.io/BERTopic/api/bertopic.html), [CountVectorizer API](https://scikit-learn.org/stable/modules/generated/sklearn.feature_extraction.text.CountVectorizer.html).

## 5. Distribution, outlier và visualization

- `calculate_probabilities=True` có thể tăng thời gian và bộ nhớ; chỉ bật khi cần output này.
- Với HDBSCAN, membership score không phải xác suất topic là trend hoặc độ tin cậy đã được hiệu chuẩn cho nghiệp vụ.
- `approximate_distribution()` ước lượng mức liên quan của các phần văn bản với topic; đây là cơ chế khác với membership của HDBSCAN.
- Giữ `-1` trong baseline để đọc và phân loại nội dung bị bỏ lại.
- `reduce_outliers()` là bước gán lại sau clustering; không bảo đảm mọi lần gán đều đúng. Nếu áp dụng, lưu kết quả trước/sau và cập nhật representation tương ứng.
- Cần kiểm tra mapping nếu kết hợp gán lại outlier với các thao tác merge/reduce topic sau đó.
- Biểu đồ topic, hierarchy và document 2D hỗ trợ khám phá. Phép chiếu 2D mất thông tin; vẫn cần đọc document để đánh giá cụm.
- Có thể tính sẵn tọa độ 2D để vẽ nhiều lần; không dùng tọa độ vẽ thay cho embedding clustering nếu chưa đánh giá.
- WordCloud chỉ giúp trình bày keywords; không dùng hình đẹp làm thước đo chất lượng.

Nguồn: [Best Practices: distribution](https://maartengr.github.io/BERTopic/getting_started/best_practices/best_practices.html#topic-document-distribution), [Outlier reduction](https://maartengr.github.io/BERTopic/getting_started/outlier_reduction/outlier_reduction.html), [Visualization](https://maartengr.github.io/BERTopic/getting_started/visualization/visualization.html).

## 6. So khớp topic giữa các batch

- Có thể so cosine similarity giữa các `topic_embeddings_` của hai model nếu cùng embedding model và cấu hình tương thích.
- Nếu so bằng c-TF-IDF, cần vocabulary chung và kiểm tra cách tính trọng số để kết quả có ý nghĩa.
- Topic ID là định danh trong từng model; cùng ID ở hai batch không tự có nghĩa là cùng topic.
- Kết quả gần nhất chỉ là ứng viên khớp. Cần đánh giá ngưỡng chấp nhận, topic mới và trường hợp tách/gộp; không tự gán mọi topic vào kết quả `argmax`.
- Đây là hướng thử nghiệm cho theo dõi topic, chưa phải cơ chế đã chốt để duy trì danh tính topic của hệ thống.

Nguồn: [Finding similar topics between models](https://maartengr.github.io/BERTopic/getting_started/tips_and_tricks/tips_and_tricks.html#finding-similar-topics-between-models).

## 7. Lưu model và inference

- Phân biệt lưu model đã fit, lưu embedding và lưu output/bằng chứng thực nghiệm; chúng phục vụ các mục đích khác nhau.
- Dạng nhẹ `safetensors`/`pytorch` không giữ UMAP và HDBSCAN. Sau khi load, việc gán topic có thể dựa trên cosine similarity giữa embedding document và topic.
- Vì cơ chế inference thay đổi, không mặc định output giống model đầy đủ ban đầu.
- `save_embedding_model` trong ví dụ lưu tên/tham chiếu model, không đóng gói toàn bộ trọng số embedding.
- `pickle` có thể giữ pipeline đầy đủ nhưng nặng, phụ thuộc môi trường và chỉ nên load từ nguồn tin cậy.
- Ghi phiên bản Python, BERTopic và dependency khi lưu model.
- `.transform()` gán data mới vào topic có sẵn; không mặc định khám phá topic mới. Phần phát hiện topic mới qua batch cần nghiên cứu riêng.

Nguồn: [Serialization](https://maartengr.github.io/BERTopic/getting_started/serialization/serialization.html), [BERTopic API](https://maartengr.github.io/BERTopic/api/bertopic.html#transform).

## 8. Các hướng để sau khi có baseline

| Hướng | Khi đáng thử | Điểm cần kiểm tra |
| --- | --- | --- |
| PCA khởi tạo UMAP | Đo được UMAP là bước chậm | Rescale tọa độ khởi tạo, so thời gian và chất lượng cụm; không mặc định nhanh hơn trên mọi data |
| cuML UMAP/HDBSCAN | Batch lớn và có GPU phù hợp | Môi trường CUDA, RAM/VRAM, tính năng của phiên bản và kết quả so với CPU; embedding chạy GPU không tự làm clustering chạy GPU |
| Pipeline nhẹ với Model2Vec hoặc embedding khác | Tài nguyên hoặc kích thước môi trường là giới hạn | Chất lượng tiếng Việt và dependency thực sự cần; không cài `--no-deps` rồi mặc định mọi chức năng vẫn có |
| KeyBERT tạo vocabulary | Keywords hiện tại nhiều nhiễu | Thêm bước trích keywords từng document; vocabulary có thể bỏ sót từ quan trọng. Khác với dùng `KeyBERTInspired` sau clustering |
| Image embedding và caption representation | Nội dung hình ảnh chứa tín hiệu cần khai thác | Giữ đúng liên kết ảnh–caption; benchmark riêng, không mặc định giải quyết toàn bộ nội dung video |

Nguồn: [Tips & Tricks](https://maartengr.github.io/BERTopic/getting_started/tips_and_tricks/tips_and_tricks.html), [cuML API](https://docs.nvidia.com/cuml/latest/api/), [KeyBERT](https://maartengr.github.io/KeyBERT/), [Multimodal topic modeling](https://maartengr.github.io/BERTopic/getting_started/multimodal/multimodal.html).

## 9. Thứ tự thí nghiệm đề xuất

1. Chạy Quick Start để đọc được topic, keywords và document trong cụm; ghi cấu hình baseline.
2. Tính sẵn embedding, kiểm soát seed và giữ cố định data để so sánh các lần chạy.
3. Thử stop words, tokenizer và n-gram phù hợp; xem representation trước/sau trên cùng clustering.
4. Đổi từng cấu hình clustering, đo chất lượng cụm, tỷ lệ outlier, thời gian từng bước và bộ nhớ trên cùng phần cứng.
5. Lặp lại trên data tiếng Việt nhiều nguồn có đánh giá thủ công; không dùng riêng kết quả dataset tiếng Anh để quyết định tích hợp.
6. Thử so khớp topic giữa các cửa sổ, gồm topic mới, topic cũ quay lại và trường hợp tách/gộp.
7. Kiểm tra lưu/load và inference có giữ hành vi cần thiết; sau đó mới quyết định cách tích hợp và bổ sung phân tích LLM.

Các bước trên là đề xuất thực nghiệm, chưa phải kết quả benchmark hoặc kế hoạch triển khai đã được phê duyệt. Khi làm thực nghiệm, cần kiểm tra tài liệu theo phiên bản thư viện đang dùng.
