# Danh mục bài báo khoa học tham khảo chọn lọc cho đề tài KLTN

Tài liệu này tổng hợp 5 bài báo khoa học cốt lõi (giai đoạn 2013–2024), được chọn lọc bám sát kiến trúc kỹ thuật của đề tài: *Xây dựng hệ thống phát hiện và phân tích xu hướng trực tuyến từ dữ liệu mạng xã hội tiếng Việt sử dụng thuật toán gom cụm và mô hình ngôn ngữ lớn*.

---

## 1. ViSoBERT: Mô hình ngôn ngữ chuyên sâu cho mạng xã hội tiếng Việt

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

## 2. HDBSCAN: Bài báo nền tảng về thuật toán gom cụm mật độ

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

## 3. BERTopic: Kiến trúc gom cụm chủ đề hiện đại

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

## 4. TnT-LLM: Khung kết hợp thuật toán gom cụm và LLM quy mô lớn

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

## 5. Khảo sát hiện đại về phát hiện sự kiện từ luồng mạng xã hội

* **Tên bài báo**: Event Detection from Social Media Stream: Methods, Datasets and Opportunities
* **Tác giả**: H. Al-Smadi, et al.
* **Năm công bố**: 2023 (arXiv:2307.03126)
* **Liên kết**: [arXiv](https://arxiv.org/abs/2307.03126)
* **Đóng góp chuyên môn**:
  * Khảo sát toàn diện về các kỹ thuật phát hiện sự kiện thời gian thực từ dữ liệu dòng mạng xã hội trong giai đoạn 2020–2023.
  * Phân tích các thách thức cốt lõi: xử lý dữ liệu dòng (Streaming), độ trễ, lọc nhiễu, biến động khối lượng dữ liệu và các thang đo đánh giá độ chính xác (Evaluation Metrics).
* **Vị trí trích dẫn trong KLTN**:
  * *Chương 1 (Mở đầu & Bối cảnh đề tài)* & *Chương 2 (Nghiên cứu liên quan)*: Thay thế hoàn toàn các khảo sát cũ (như bài báo 2014), mang lại bức tranh nghiên cứu chuẩn mực, mới mẻ và có tính thời sự cao cho quyển báo cáo.
