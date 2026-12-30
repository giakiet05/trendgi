# Chương 2. CƠ SỞ LÝ THUYẾT

## 2.1. Bài toán phát hiện xu hướng

Trong khai phá dữ liệu văn bản trực tuyến, hai khái niệm **chủ đề (Topic)** và **xu hướng (Trend)** thường bị dùng lẫn lộn nhưng mang ý nghĩa khác nhau rõ rệt:

- **Chủ đề (Topic)** là một tập hợp các tài liệu hoặc bài viết cùng bàn luận về một sự kiện, thực thể hay lĩnh vực chung (ví dụ: bóng đá, giá vàng, thời tiết hoặc một sự kiện giải trí). Một chủ đề có thể tồn tại đều đặn qua nhiều tuần hoặc nhiều tháng mà không hề có biến động bất thường.
- **Xu hướng (Trend)** là một đợt gia tăng chú ý đột biến hoặc duy trì ở mức cao một cách bất thường đối với một chủ đề/sự kiện trong một khoảng thời gian cụ thể, đi kèm sự lan tỏa trên nhiều kênh thông tin độc lập. Một cụm bài viết có kích thước lớn hoặc một bài đăng đơn lẻ có lượt tương tác cao chưa đủ cơ sở để kết luận là xu hướng.

Khi áp dụng bài toán phát hiện xu hướng lên dữ liệu mạng xã hội và báo chí tiếng Việt, hệ thống phải xử lý đồng thời bốn đặc thù chính:

1. **Văn bản ngắn và phi chuẩn:** Bài đăng trên mạng xã hội thường ngắn, giàu từ lóng, viết tắt, trộn lẫn tiếng Anh và thiếu ngữ cảnh đầy đủ nếu tách rời khỏi hình ảnh hoặc bình luận.
2. **Độ chênh lệch quy mô lớn giữa các sự kiện:** Trong cùng một cửa sổ thời gian nhiều ngày, các chủ đề lớn (ví dụ sự kiện giải trí hoặc thể thao) có thể tích lũy hàng nghìn bài viết, trong khi các sự kiện nóng mới bùng phát chỉ có vài chục bài viết.
3. **Biến động theo khung giờ trong ngày:** Lượng bài đăng trên mạng xã hội Việt Nam tăng mạnh vào buổi trưa và buổi tối, giảm sâu vào ban đêm. Nếu không so sánh theo cùng khung giờ, hệ thống dễ nhận nhầm nhịp sinh hoạt hằng ngày thành đột biến xu hướng.
4. **Dữ liệu phân tán và không đồng nhất:** Các nền tảng khác nhau có cấu trúc trường dữ liệu, chỉ số tương tác và cơ chế cập nhật khác nhau; việc thiếu dữ liệu tương tác (như ở báo chí điện tử) cần được xử lý tách biệt với giá trị bằng 0.

---

## 2.2. Biểu diễn văn bản (Text Embedding)

Để máy tính đo được mức độ giống nhau về ý nghĩa giữa hai bài viết — ngay cả khi chúng dùng từ ngữ khác nhau (từ đồng nghĩa, từ lóng) — văn bản cần được ánh xạ sang không gian vector số nhiều chiều thông qua kỹ thuật **Text Embedding**.

Các mô hình embedding hiện đại dựa trên kiến trúc **Transformer** [6] (như họ mô hình đa ngôn ngữ **Multilingual E5** [14]) sử dụng cơ chế tự chú ý (*Self-Attention*) để mã hóa toàn bộ câu hoặc đoạn văn thành một vector đặc trưng có số chiều cố định $d$ (ví dụ $d = 1024$). Sau khi chuẩn hóa chuẩn L2 ($\|\mathbf{u}\|_2 = \|\mathbf{v}\|_2 = 1$), độ tương đồng ngữ nghĩa giữa hai văn bản được đo bằng **Cosine Similarity**:

$$\cos_{\text{emb}}(\mathbf{u}, \mathbf{v}) = \frac{\mathbf{u} \cdot \mathbf{v}}{\|\mathbf{u}\|_2 \, \|\mathbf{v}\|_2} = \mathbf{u} \cdot \mathbf{v}$$

Giá trị Cosine Similarity càng tiến gần về 1 cho thấy hai văn bản càng gần nhau về mặt ngữ nghĩa. Tuy nhiên, trong thực tế xử lý dữ liệu mạng xã hội, chỉ dùng embedding thuần túy gặp hai hạn chế:
- Các vector văn bản cùng ngôn ngữ thường bị lệch về một vùng hẹp trong không gian (*anisotropy*), khiến điểm cosine giữa hai bài viết không liên quan vẫn tương đối cao. Kỹ thuật **window-centering** (lấy từng vector trừ đi vector trung bình của toàn cửa sổ thời gian rồi chuẩn hóa L2 lại) giúp loại bỏ thành phần nền chung này và làm nổi bật sự khác biệt giữa các sự kiện.
- Mô hình embedding dễ kéo hai sự kiện khác nhau nhưng cùng lĩnh vực (ví dụ hai vụ việc lao động hoặc hai sự kiện giải trí khác nhau) lại gần nhau. Để bù đắp điểm yếu này, biểu diễn từ vựng thưa **TF-IDF** (*Term Frequency – Inverse Document Frequency*) được kết hợp song song:

$$\text{TF-IDF}(t, d) = \text{tf}(t, d) \times \log\left(\frac{N}{\text{df}(t)}\right)$$

Trong đó $\text{tf}(t, d)$ là tần suất từ $t$ trong tài liệu $d$, $N$ là tổng số tài liệu và $\text{df}(t)$ là số tài liệu có chứa từ $t$. Việc kết hợp Cosine Similarity của embedding với Cosine Similarity của TF-IDF giúp hệ thống vừa nắm bắt ngữ nghĩa linh hoạt vừa giữ sắc nét các thực thể, tên riêng đặc trưng của từng sự kiện.

---

## 2.3. Gom cụm mật độ và đồ thị

### 2.3.1. UMAP, HDBSCAN và c-TF-IDF

Khung mô hình hóa chủ đề **BERTopic** [4] tổ chức quy trình khám phá chủ đề theo dạng mô-đun gồm ba bước chính sau khi đã có embedding:

- **Giảm chiều phi tuyến với UMAP:** **UMAP** (*Uniform Manifold Approximation and Projection*) [7] xây dựng biểu diễn đồ thị láng giềng trong không gian chiều cao (ví dụ 1024 chiều) rồi chiếu xuống không gian chiều thấp (thường 5 chiều) nhằm bảo toàn cấu trúc cục bộ và giảm chi phí tính toán cho bước gom cụm mật độ phía sau. Hạn chế của UMAP là kết quả phụ thuộc vào giá trị khởi tạo ngẫu nhiên (seed) và việc nén mạnh số chiều có thể làm các nhóm sự kiện quy mô nhỏ bị kéo dính vào các chủ đề lớn lân cận.
- **Gom cụm mật độ phân cấp với HDBSCAN:** **HDBSCAN** (*Hierarchical Density-Based Spatial Clustering of Applications with Noise*) [8] mở rộng DBSCAN bằng cách xây dựng cây phân cấp các cụm theo nhiều mức mật độ khác nhau và chọn ra các cụm ổn định nhất. Ưu điểm lớn của HDBSCAN là không cần khai báo trước số lượng cụm $K$, phát hiện được cụm có hình dạng bất kỳ và tự động tách các điểm nhiễu thành outlier (nhãn -1). Tuy nhiên, việc áp dụng một ngưỡng kích thước cụm tối thiểu chung cho toàn tập dữ liệu khiến HDBSCAN khó đồng thời giữ nguyên các chủ đề lớn hàng nghìn bài và tách sạch các sự kiện nhỏ vài chục bài.
- **Trích xuất từ khóa đại diện với c-TF-IDF:** Sau khi có nhãn cụm, BERTopic gộp toàn bộ văn bản trong mỗi cụm thành một tài liệu đại diện duy nhất và tính trọng số từ vựng cấp cụm (*class-based TF-IDF*):

$$W_{t, c} = \text{tf}_{t, c} \times \log\left(1 + \frac{A}{\text{tf}_t}\right)$$

Trong đó $\text{tf}_{t, c}$ là tần suất từ $t$ trong cụm $c$, $\text{tf}_t$ là tần suất từ $t$ trên toàn tập và $A$ là số từ trung bình mỗi cụm. Nhờ thiết kế mô-đun của BERTopic, có thể thay thế hoàn toàn tầng giảm chiều và gom cụm (UMAP + HDBSCAN) bằng một phương pháp gom cụm khác mà vẫn giữ nguyên lớp c-TF-IDF để trích xuất từ khóa cho cụm.

### 2.3.2. Đồ thị SNN, Louvain và CPM

Thay vì nén vector xuống không gian chiều thấp, hướng tiếp cận dựa trên đồ thị làm việc trực tiếp trên đồ thị láng giềng $k$ gần nhất (*$k$-NN graph*) dựng trong không gian đặc trưng gốc. Bốn khái niệm đồ thị nền tảng được sử dụng trong khóa luận gồm:

- **Trọng số hàng xóm chung — SNN (*Shared Nearest Neighbors*) [9]:** Hai tài liệu thuộc cùng một sự kiện nhỏ thường chia sẻ rất nhiều láng giềng giống nhau, trong khi một cạnh "cầu nối yếu" nối từ sự kiện nhỏ sang cụm chủ đề rộng lại có rất ít láng giềng chung. Trọng số cạnh sau khi nhân hệ số SNN được tính như sau:

$$w_{\text{SNN}}(u, v) = \bar{S}_{uv} \cdot \frac{|N_k(u) \cap N_k(v)|}{k}$$

Trong đó $\bar{S}_{uv}$ là độ tương đồng đối xứng giữa hai tài liệu $u, v$ và $N_k(u)$ là tập $k$ láng giềng gần nhất của $u$. Cơ chế này tự động làm suy yếu các liên kết nhiễu giữa hai sự kiện khác nhau.

- **Thuật toán Louvain và giới hạn độ phân giải (*Resolution Limit*):** **Louvain** [10] là thuật toán phát hiện cộng đồng trên đồ thị có tốc độ cao, hoạt động bằng cách tối ưu hàm mục tiêu **Modularity** (đo chênh lệch giữa mật độ cạnh bên trong cộng đồng so với kỳ vọng ngẫu nhiên). Louvain gom rất tốt các chủ đề lớn thành khối thống nhất, nhưng tồn tại nhược điểm kinh điển gọi là **giới hạn độ phân giải (*Resolution Limit*)** [11]: khi quy mô đồ thị lớn, việc gộp hai cụm nhỏ có ít cạnh nối lại với nhau vẫn có thể làm tăng Modularity, khiến các sự kiện nhỏ bị nuốt vào cụm lớn.
- **Mô hình Constant Potts Model — CPM [12]:** Để khắc phục giới hạn độ phân giải của Modularity, CPM đánh giá chất lượng cộng đồng dựa trên mật độ tuyệt đối so với tham số độ phân giải $\gamma$ thay vì so với toàn đồ thị:

$$H_{\text{CPM}} = \sum_{c} \left( e_c - \gamma \binom{n_c}{2} \right)$$

Trong đó $e_c$ là tổng trọng số cạnh bên trong cộng đồng $c$ và $n_c$ là số nút của cộng đồng $c$. Vì hàm mục tiêu chỉ phụ thuộc vào từng cụm cục bộ, CPM không bị giới hạn độ phân giải và có thể tìm ra các cụm sự kiện nhỏ mật độ cao nằm bên trong một cụm lớn.

- **Độ dẫn ranh giới (*Conductance*) [13]:** Để quyết định một cụm con $S$ có thực sự tách biệt khỏi phần còn lại $R = C \setminus S$ của cụm lớn hay không, chỉ số **Conductance** đo tỷ lệ tổng trọng số cạnh cắt ra ngoài trên tổng bậc trọng số của $S$:

$$\phi(S, R) = \frac{\text{cut}(S, R)}{\text{vol}(S)}$$

Giá trị $\phi(S, R)$ càng nhỏ chứng tỏ nhóm bài viết $S$ liên kết rất chặt bên trong nhưng gần như tách biệt với bên ngoài — tạo thành một "thung lũng mật độ" rõ rệt giữa hai nhóm nội dung.

---

## 2.4. Phát hiện bất thường chuỗi thời gian

Trên mạng xã hội, lượng bài viết của một chủ đề biến động mạnh theo chu kỳ 24 giờ. Do đó, việc so sánh trực tiếp số bài của khung giờ hiện tại với khung giờ liền trước dễ tạo báo động giả vào buổi sáng (khi người dùng bắt đầu hoạt động trở lại) và bỏ sót đột biến vào ban đêm.

Để khắc phục điều này, lượng bài hiện tại $n$ được so sánh với mức nền kỳ vọng $E$ ước lượng từ **cùng khung giờ của các ngày trước đó** (lấy trung vị để tránh bị ảnh hưởng bởi các ngày có đột biến cũ). Do số lượng bài viết là biến đếm rời rạc (gần với phân phối Poisson có phương sai xấp xỉ kỳ vọng $E$), khóa luận đo mức độ bất thường bằng **Z-score theo phân phối Poisson** có làm mượt mẫu số:

$$z = \frac{n - E}{\sqrt{E + 1}}$$

Hằng số $+1$ dưới mẫu đóng vai trò làm mượt khi $E = 0$, tránh chia cho 0 và ngăn chặn việc một vài bài viết lẻ tẻ tạo ra giá trị $z$ quá lớn.

Bên cạnh bước phát hiện đột biến, để theo dõi trạng thái vòng đời xu hướng ổn định và tránh hiện tượng trạng thái nhảy qua lại liên tục (*flapping*) do nhiễu ngắn hạn, hai kỹ thuật xử lý tín hiệu đơn giản được áp dụng:
- **Trung bình trượt hàm mũ (EMA — *Exponential Moving Average*):** Làm mượt chuỗi tỷ trọng bài viết $s_t$ theo hệ số $\alpha \in (0, 1]$: $\tilde{s}_t = \alpha s_t + (1 - \alpha)\tilde{s}_{t-1}$.
- **Cơ chế xác nhận qua nhiều chu kỳ (*Hysteresis*):** Yêu cầu điều kiện chuyển trạng thái (như hạ nhiệt hoặc kết thúc) phải duy trì liên tiếp qua một số chu kỳ hoặc khoảng thời gian tối thiểu trước khi xác nhận chuyển trạng thái.

---

## 2.5. Mô hình ngôn ngữ lớn (LLM)

**Mô hình ngôn ngữ lớn (LLM)** là các mô hình học sâu dựa trên kiến trúc Transformer được huấn luyện trên lượng văn bản khổng lồ, có khả năng đọc hiểu ngữ cảnh, tổng hợp thông tin đa tài liệu và phân loại sắc thái cảm xúc hiệu quả trên tiếng Việt.

Trong một hệ thống xử lý dữ liệu tự động, việc ứng dụng LLM đòi hỏi giải quyết hai vấn đề thực tiễn:

1. **Đầu ra có cấu trúc (*Structured Outputs*):** Văn bản tự do do LLM sinh ra khó đưa trực tiếp vào cơ sở dữ liệu hoặc giao diện phân tích. Kỹ thuật *Structured Outputs* ràng buộc mô hình trả về dữ liệu đúng theo một **JSON Schema** định sẵn (gồm các trường như tiêu đề, tóm tắt, nhãn cảm xúc, mức độ rủi ro và lý do), giúp hệ thống kiểm tra tính hợp lệ tự động trước khi lưu trữ.
2. **Kiểm soát chi phí và hạn chế ảo giác (*Hallucination*):** Thay vì gửi từng bài viết riêng lẻ tới LLM, hệ thống chỉ gửi một tập nhỏ các bài viết đại diện và bình luận tiêu biểu của từng cụm. Đồng thời, kỹ thuật **neo bằng chứng (*grounding*)** yêu cầu mọi nhận định trong bản tóm tắt phải bám sát nội dung bài viết đầu vào, hạn chế mô hình suy diễn thông tin ngoài dữ liệu thực tế.

---

## 2.6. Công nghệ sử dụng

Hệ thống được xây dựng theo hướng tách biệt rõ tầng thu thập, tầng xử lý dữ liệu và tầng điều phối phục vụ. Bảng 2.1 tóm tắt các công nghệ chính và vai trò tương ứng trong toàn hệ thống.

### 2.6.1. Hạ tầng dữ liệu

- **Apache Kafka [15]:** Hệ thống message queue phân tán chạy chế độ KRaft không cần ZooKeeper, đóng vai trò bộ đệm giữa các scraper và tầng xử lý. Nhờ lưu trữ theo offset, tầng xử lý có thể đọc theo từng khoảng cố định và lặp lại quá trình nạp dữ liệu khi cần.
- **Apache Spark [16]:** Khung xử lý dữ liệu phân tán trong bộ nhớ với giao diện PySpark, được dùng để nạp và chuẩn hóa dữ liệu từ Kafka, đồng thời hỗ trợ mở rộng phân tán phương pháp gom cụm Valley Carve trên nhiều máy khi khối lượng dữ liệu tăng cao.
- **MongoDB [17]:** Cơ sở dữ liệu hướng tài liệu phù hợp với dữ liệu mạng xã hội có cấu trúc linh hoạt giữa các nền tảng, hỗ trợ lưu trữ lồng ghép metadata, lịch sử quan sát theo chu kỳ và đánh chỉ mục cho các truy vấn phân trang.
- **Redis [18]:** Bộ nhớ đệm trong RAM giúp tăng tốc các truy vấn đọc danh sách xu hướng và chủ đề lặp lại nhiều lần. Khi dữ liệu thay đổi sau mỗi chu kỳ xử lý, hệ thống chủ động xóa khóa cache liên quan; nếu Redis tạm ngắt, hệ thống tự động đọc trực tiếp từ MongoDB.
- **MinIO / S3:** Kho lưu trữ đối tượng dùng để lưu file ảnh và media tách biệt khỏi MongoDB, giữ cơ sở dữ liệu gọn nhẹ và phục vụ bước trích xuất văn bản ảnh (OCR).

### 2.6.2. Phát triển ứng dụng

- **Go:** Ngôn ngữ lập trình biên dịch có hiệu năng cao và hỗ trợ lập trình đồng thời gọn nhẹ, được dùng làm ngôn ngữ chính cho API Server điều phối lịch chạy, quản lý trạng thái pipeline, xác thực OIDC và đẩy thông báo thời gian thực qua SSE.
- **Gin:** Web framework hiệu năng cao của ngôn ngữ Go, dùng để định tuyến RESTful API, xử lý middleware phân quyền và phục vụ dữ liệu cho hai giao diện web.
- **Python:** Ngôn ngữ lập trình có hệ sinh thái thư viện khoa học dữ liệu và học máy phong phú như NumPy, SciPy, scikit-learn, Numba, BERTopic và PySpark, được dùng để xây dựng năm scraper độc lập cùng toàn bộ logic xử lý và phân tích dữ liệu.
- **FastAPI:** Web framework bất đồng bộ của ngôn ngữ Python, dùng để cung cấp các điểm cuối HTTP nội bộ cho phép worker xử lý dữ liệu và các scraper nhận lệnh điều phối cũng như báo cáo trạng thái.
- **TypeScript:** Ngôn ngữ mở rộng từ JavaScript hỗ trợ kiểm tra kiểu tĩnh, giúp giảm lỗi khi vận hành và đồng bộ cấu trúc dữ liệu giữa API với tầng giao diện.
- **React:** Thư viện xây dựng giao diện người dùng trên nền TypeScript kết hợp công cụ đóng gói Vite, được dùng để phát triển website quản trị phục vụ cấu hình nguồn thu thập, theo dõi log tiến trình và kiểm duyệt kết quả.
- **Astro:** Web framework hỗ trợ kết xuất phía máy chủ SSR, được dùng để xây dựng website người dùng trendgi.io.vn, tối ưu tốc độ tải trang và khả năng lập chỉ mục tìm kiếm SEO.
- **Docker và Docker Compose:** Nền tảng đóng gói từng thành phần cùng phụ thuộc môi trường vào container riêng biệt, đảm bảo đồng nhất giữa môi trường phát triển, kiểm thử tự động và triển khai thực tế.

**Bảng 2.1:** Tổng hợp các công nghệ chính sử dụng trong hệ thống.

| Thành phần | Công nghệ chính | Vai trò trong hệ thống |
| :--- | :--- | :--- |
| Thu thập dữ liệu | Python, Playwright, HTTP clients | Thu thập bài viết công khai từ 5 nguồn, đẩy bản ghi thô vào Kafka |
| Message Queue | Apache Kafka | Làm bộ đệm cho dữ liệu thô, tách độc lập khâu thu thập khỏi khâu xử lý |
| Xử lý dữ liệu | Python, FastAPI, Apache Spark, BERTopic | Thực thi pipeline tiền xử lý, gom cụm, phát hiện xu hướng, gọi LLM |
| Điều phối hệ thống | Go, Gin, SSE, OIDC | Cung cấp RESTful API, phân quyền, quản lý lịch chạy, theo dõi tiến trình |
| Cơ sở dữ liệu | MongoDB, Redis | Lưu trữ dữ liệu thô cùng kết quả phân tích; dùng Redis làm cache đọc |
| Lưu trữ media | MinIO / S3, rclone | Lưu file ảnh phục vụ OCR tách khỏi MongoDB; sao lưu dữ liệu định kỳ |
| Giao diện web | React, TypeScript, Astro | Xây dựng website quản trị cùng website người dùng trendgi.io.vn |
| Triển khai | Docker, Docker Compose | Đóng gói từng service thành container để kiểm thử, vận hành đồng nhất |
