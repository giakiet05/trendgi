# Research references

Consolidated bibliography and reading notes. Paper summaries describe their cited publications, not proof that the current implementation reproduces their results. The original paper files are retained privately under `docs/report/`.

## Danh mục bài báo khoa học tham khảo chọn lọc cho đề tài KLTN

Tài liệu này tổng hợp 5 bài báo khoa học cốt lõi (giai đoạn 2013–2024), được chọn lọc bám sát kiến trúc kỹ thuật của đề tài: *Xây dựng hệ thống phát hiện và phân tích xu hướng trực tuyến từ dữ liệu mạng xã hội tiếng Việt sử dụng thuật toán gom cụm và mô hình ngôn ngữ lớn*.

---

### 1. ViSoBERT: Mô hình ngôn ngữ chuyên sâu cho mạng xã hội tiếng Việt

* **Tên bài báo**: ViSoBERT: A Pre-Trained Language Model for Vietnamese Social Media Text Processing
* **Tác giả**: Quoc-Nam Nguyen, Thang Kien-Bao Phan, Duc-Vu Nguyen, Kiet Van Nguyen
* **Đơn vị công tác**: Trường Đại học Công nghệ Thông tin, ĐHQG-HCM (UIT)
* **Hội nghị công bố**: EMNLP 2023 (The 2023 Conference on Empirical Methods in Natural Language Processing)
* **Liên kết**: [ACL Anthology](https://aclanthology.org/2023.emnlp-main.245/) | [HuggingFace](https://huggingface.co/uitnlp/visobert)
* **Đóng góp chuyên môn**:
  * Được tiền huấn luyện trên tập dữ liệu tiếng Việt quy mô lớn thu thập trực tiếp từ ba nền tảng mạng xã hội phổ biến: Facebook, YouTube và TikTok.
  * Xử lý vượt trội các đặc trưng ngôn ngữ phi chuẩn trên mạng xã hội: tiếng lóng (slang), teencode, từ viết tắt, từ ghép biểu cảm và cấu trúc câu ngắn.
* **Vị trí trích dẫn trong KLTN**:
  * *Chương 2 (Nghiên cứu liên quan)*: Dẫn chứng sự phát triển của các mô hình ngôn ngữ tiếng Việt chuyên biệt cho mạng xã hội.
  * *Chương 3 (Thiết kế hệ thống)*: Làm cơ sở lý thuyết thuyết phục cho việc lựa chọn mô hình nền tảng tạo vector nhúng ngữ nghĩa (Sentence Embedding) phục vụ gom cụm.

---

### 2. HDBSCAN: Bài báo nền tảng về thuật toán gom cụm mật độ

* **Tên bài báo**: Density-Based Clustering Based on Hierarchical Density Estimates
* **Tác giả**: Ricardo J. G. B. Campello, Davoud Moulavi, Jörg Sander
* **Hội nghị công bố**: PAKDD 2013 (Pacific-Asia Conference on Knowledge Discovery and Data Mining)
* **Bài báo mở rộng (Mã nguồn mở)**: McInnes, L., Healy, J., & Astels, S. (2017). *hdbscan: Hierarchical density based clustering*. Journal of Open Source Software (JOSS).
* **Liên kết**: [Springer Link](https://link.springer.com/chapter/10.1007/978-3-642-37456-2_14) | [JOSS](https://joss.theoj.org/papers/10.21105/joss.00205)
* **Đóng góp chuyên môn**:
  * Khắc phục nhược điểm chí mạng của thuật toán DBSCAN truyền thống: không cần phải chỉ định tham số khoảng cách $\epsilon$ cố định cho toàn bộ không gian dữ liệu.
  * Tự động biến đổi khoảng cách tương hỗ (Mutual Reachability Distance), xây dựng cây khung nhỏ nhất (Minimum Spanning Tree), chuyển đổi thành cây phân cấp và trích xuất các cụm có độ bền vững (stability) cao nhất.
  * Hỗ trợ nhận diện các điểm dữ liệu cô lập, không thuộc cụm nào và gán nhãn là nhiễu (`-1`).
* **Vị trí trích dẫn trong KLTN**:
  * *Chương 3 (Cơ sở lý thuyết & Thuật toán)*: Trích dẫn bắt buộc khi trình bày nguyên lý toán học và cơ chế vận hành của phân hệ gom cụm bài viết thành xu hướng.

---

### 3. BERTopic: Kiến trúc gom cụm chủ đề hiện đại

* **Tên bài báo**: BERTopic: Neural topic modeling with a class-based TF-IDF procedure
* **Tác giả**: Maarten Grootendorst
* **Năm công bố**: 2022 (arXiv:2203.05794)
* **Liên kết**: [arXiv](https://arxiv.org/abs/2203.05794) | [GitHub](https://github.com/MaartenGr/BERTopic)
* **Đóng góp chuyên môn**:
  * Định hình tiêu chuẩn hiện đại cho bài toán mô hình hóa chủ đề: kết hợp Transformer Embeddings + UMAP (giảm chiều giữ cấu trúc) + HDBSCAN (gom cụm mật độ tự thích ứng) + c-TF-IDF (trích xuất từ khóa).
  * Vượt qua hoàn toàn các hạn chế của mô hình chủ đề truyền thống (LDA) vốn chỉ dựa trên phân phối từ vựng đơn thuần.
* **Vị trí trích dẫn trong KLTN**:
  * *Chương 2 (Nghiên cứu liên quan)*: Dẫn chứng bước chuyển dịch từ mô hình chủ đề truyền thống sang mô hình nơ-ron trên không gian vector ngữ nghĩa.
  * *Chương 3 (Thiết kế hệ thống)*: Dùng làm kiến trúc tham chiếu để giải thích cách phân hệ AI kết hợp giữa giảm chiều vector và gom cụm HDBSCAN.

---

### 4. TnT-LLM: Khung kết hợp thuật toán gom cụm và LLM quy mô lớn

* **Tên bài báo**: TnT-LLM: Text Mining at Scale with Large Language Models
* **Tác giả**: Mengting Wan, Tara Safavi, Srijan Kumar, v.v. (Microsoft Research)
* **Hội nghị công bố**: ACL 2024 (Annual Meeting of the Association for Computational Linguistics)
* **Liên kết**: [arXiv](https://arxiv.org/abs/2403.12173) | [ACL Anthology](https://aclanthology.org/2024.acl-long.425/)
* **Đóng góp chuyên môn**:
  * Đặt ra bài toán thực tế: Sử dụng LLM độc lập để phân loại và gom cụm hàng loạt bài viết là quá đắt đỏ và có độ trễ lớn.
  * Đề xuất cơ chế hai pha tối ưu: Pha 1 sử dụng gom cụm chi phí thấp để tìm cây phân cấp chủ đề; Pha 2 mới sử dụng LLM để dán nhãn, tóm tắt và trích xuất cấu trúc ngữ nghĩa sâu.
* **Vị trí trích dẫn trong KLTN**:
  * *Chương 2 (Nghiên cứu liên quan)*: Dẫn chứng cho xu hướng kết hợp mới nhất (2024) giữa học máy truyền thống và LLM.
  * *Chương 3 (Thiết kế hệ thống)*: Làm luận cứ khoa học vững chắc bảo vệ quyết định kiến trúc: Dùng HDBSCAN làm bộ lọc cụm trước, sau đó mới dùng LLM phân tích sâu (tiết kiệm tài nguyên và đạt tốc độ gần thời gian thực).

---

### 5. Khảo sát hiện đại về phát hiện sự kiện từ luồng mạng xã hội

* **Tên bài báo**: Event Detection from Social Media Stream: Methods, Datasets and Opportunities
* **Tác giả**: H. Al-Smadi, et al.
* **Năm công bố**: 2023 (arXiv:2307.03126)
* **Liên kết**: [arXiv](https://arxiv.org/abs/2307.03126)
* **Đóng góp chuyên môn**:
  * Khảo sát toàn diện về các kỹ thuật phát hiện sự kiện thời gian thực từ dữ liệu dòng mạng xã hội trong giai đoạn 2020–2023.
  * Phân tích các thách thức cốt lõi: xử lý dữ liệu dòng (Streaming), độ trễ, lọc nhiễu, biến động khối lượng dữ liệu và các thang đo đánh giá độ chính xác (Evaluation Metrics).
* **Vị trí trích dẫn trong KLTN**:
  * *Chương 1 (Mở đầu & Bối cảnh đề tài)* & *Chương 2 (Nghiên cứu liên quan)*: Thay thế hoàn toàn các khảo sát cũ (như bài báo 2014), mang lại bức tranh nghiên cứu chuẩn mực, mới mẻ và có tính thời sự cao cho quyển báo cáo.


## Tóm tắt bài báo: A Study of Sentiment and Trend Analysis Techniques for Social Media Content

### Thông tin tổng quan
* **Tên bài báo**: A Study of Sentiment and Trend Analysis Techniques for Social Media Content
* **Tác giả**: Asad Mehmood, Abdul S. Palli, M.N.A. Khan
* **Đơn vị công tác**: Shaheed Zulfikar Ali Bhutto Institute of Science and Technology, Islamabad, Pakistan
* **Nguồn công bố**: International Journal of Modern Education and Computer Science (IJMECS), Vol. 6, No. 12, pp. 47-54, Tháng 12/2014
* **DOI**: 10.5815/ijmecs.2014.12.07
* **File gốc**: `docs/report/papers/IJMECS-V6-N12-7.pdf`

---

### 1. Tóm tắt nội dung cốt lõi

Bài báo là một nghiên cứu khảo sát tổng quan (Literature Survey) hệ thống hóa các kỹ thuật phát hiện xu hướng (Trend Detection) và phân tích cảm xúc (Sentiment Analysis) trên mạng xã hội trong giai đoạn 2010–2012.

#### 1.1. Mục tiêu và phạm vi khảo sát
* Khảo sát các kỹ thuật khai phá dữ liệu văn bản từ các nền tảng mạng xã hội: Twitter (chiếm đa số), Facebook, YouTube, Flickr và các trang blog.
* Phân loại các sự kiện trên mạng xã hội thành hai nhóm: sự kiện có kế hoạch (bầu cử, hòa nhạc, giải đấu thể thao) và sự kiện đột xuất (động đất, bão lũ, dịch bệnh, khủng hoảng truyền thông).
* Phân loại mức độ xu hướng thành các thang đo (thấp, trung bình, cao) và phân loại thái độ cảm xúc (tích cực, tiêu cực, trung tính).

#### 1.2. Các phương pháp kỹ thuật được khảo sát trong bài
* **Biểu diễn văn bản và trích xuất đặc trưng**:
  * TF-IDF (Term Frequency - Inverse Document Frequency): Đánh giá tầm quan trọng của từ khóa trong tập văn bản.
  * N-gram: Khai thác cụm từ liên tiếp để tìm đặc trưng nhị phân.
  * Tần suất từ khóa cố định (Fixed Keywords): Lọc bài viết dựa trên danh sách từ khóa chỉ định trước.
  * Phân tích từ loại: Sử dụng động từ làm hạt nhân biểu đạt cảm xúc và quan điểm.
* **Mô hình phân lớp và phát hiện sự kiện**:
  * Naive Bayes: Phân loại sắc thái cảm xúc của văn bản dựa trên xác suất có điều kiện.
  * ARX (Mô hình hồi quy tự tương quan ngoại sinh): Dự báo tỷ lệ lây lan dịch bệnh cúm qua tần suất thảo luận trên mạng xã hội.
  * Bộ lọc Kalman và bộ lọc hạt: Ước lượng vị trí không gian (tọa độ địa lý) xảy ra sự kiện động đất từ các bài đăng của người dùng.
* **Thuật toán gom cụm (Clustering)**:
  * Gom cụm luồng (Streaming Clustering): Gom cụm dữ liệu văn bản đến liên tục theo thời gian thực.
  * Gom cụm hai pha: Pha 1 gom cụm theo kinh độ và vĩ độ địa lý, pha 2 gom cụm theo đặc trưng từ khóa TF-IDF.
* **Phân tích cảm xúc (Sentiment Analysis)**:
  * Từ điển phân cực (Polarity Dictionary / WordNet): So khớp từ vựng với các tập từ tích cực hoặc tiêu cực được định nghĩa trước.
  * Đếm biểu tượng cảm xúc dạng ký tự (như `:)`, `:(`) để dán nhãn dữ liệu huấn luyện tự động.

#### 1.3. Các hạn chế được chỉ ra trong mục phản biện (Critical Analysis)
Nhóm tác giả 2014 đã nêu rõ các điểm yếu cố hữu của những giải pháp thời điểm đó:
1. **Phụ thuộc quá mức vào khớp từ khóa cứng**: Bỏ sót các bài đăng chứa từ viết tắt, từ lóng, teencode, lỗi chính tả hoặc khẩu hiệu thay thế.
2. **Thiếu khả năng nắm bắt ngữ nghĩa**: Các phương pháp túi từ và TF-IDF không hiểu ngữ cảnh thực tế, cấu trúc phủ định, câu châm biếm hay ngữ pháp phức tạp.
3. **Phạm vi dữ liệu hạn hẹp**: Hầu hết chỉ tập trung vào một nền tảng đơn lẻ (chủ yếu là Twitter với giới hạn 140 ký tự), chưa xử lý dữ liệu hỗn hợp đa nền tảng.
4. **Thiếu cơ chế khử trùng lặp xu hướng**: Chưa có giải pháp lọc trùng các xu hướng đã được phát hiện qua các chu kỳ thời gian liên tiếp.
5. **Rào cản đa ngôn ngữ**: Phần lớn công trình thời đó chỉ thử nghiệm trên tiếng Anh, thiếu khả năng thích ứng cho các ngôn ngữ khác.

---

### 2. Đánh giá giá trị đối với đề tài Khóa luận tốt nghiệp

#### 2.1. Điểm tuyệt đối không dùng (Kỹ thuật đã lỗi thời)
* Không áp dụng các mô hình TF-IDF, Naive Bayes hay từ điển tĩnh làm giải pháp cốt lõi cho bài toán phát hiện xu hướng năm 2026.
* Các giao diện lập trình được đề cập (như tìm kiếm bài đăng công khai của Facebook Graph API) đã bị nhà cung cấp đóng hoàn toàn.

#### 2.2. Điểm giá trị cao cần tận dụng (Giá trị học thuật và lập luận)
* **Đóng vai trò làm mốc lịch sử trong Chương 2 (Nghiên cứu liên quan)**:
  * Giúp bức tranh tổng quan nghiên cứu trong báo cáo có chiều sâu tiến hóa: *Thế hệ 1 (Từ khóa, từ điển và máy học truyền thống 2010–2014) -> Thế hệ 2 (Mô hình chủ đề LDA và nhúng từ Word2Vec 2015–2019) -> Thế hệ 3 (Nhúng câu Transformer, gom cụm mật độ HDBSCAN và LLM hiện nay)*.
* **Làm luận cứ chứng minh khoảng trống nghiên cứu (Research Gap)**:
  * Tất cả các nhược điểm bài báo năm 2014 chỉ ra chính là tiền đề lý thuyết vững chắc để chứng minh tính cần thiết của kiến trúc KLTN hiện tại:
    * Thay thế từ khóa cứng và TF-IDF bằng Sentence Embedding để gom cụm theo ngữ nghĩa thực thụ.
    * Mở rộng thu thập đa nguồn (Facebook, TikTok, YouTube, Báo chí) thay vì đơn nền tảng.
    * Xây dựng cơ chế khử trùng lặp xu hướng (Trend Deduplication) giữa các chu kỳ xử lý của PySpark.
    * Sử dụng mô hình ngôn ngữ lớn để hiểu sâu tiếng lóng tiếng Việt, ngữ cảnh phức tạp và tự động trích xuất rủi ro, khuyến nghị.

---

### 3. Gợi ý các nghiên cứu hiện đại tham khảo bổ sung (2022–2025)

1. **BERTopic: Neural topic modeling with a class-based TF-IDF procedure** (Maarten Grootendorst, 2022):
   * Nghiên cứu nền tảng kết hợp Transformer Embeddings + UMAP + HDBSCAN + c-TF-IDF, là cơ sở toán học sát nhất với phân hệ gom cụm của đề tài.
2. **TnT-LLM: Text Mining at Scale with Large Language Models** (Microsoft Research, ACL 2024):
   * Kiến trúc kết hợp hai pha: gom cụm tối ưu chi phí để tìm cụm chủ đề, sau đó dùng LLM gán nhãn, tóm tắt và phân tích chuyên sâu.
3. **LLM-enhanced Social Event Detection (LSED)** (2024–2025):
   * Tận dụng LLM để khử nhiễu, chuẩn hóa ngôn ngữ mạng xã hội trước khi nhúng vector và phát hiện sự kiện thời gian thực.
4. **A Survey on Social Event Detection: Methods, Datasets, and Challenges** (IEEE / ACM Transactions, 2021–2024):
   * Bài báo khảo sát toàn diện thời kỳ mới, tổng hợp từ mô hình đồ thị, học tự giám sát đến các kiến trúc Transformer trong phát hiện sự kiện mạng xã hội.
