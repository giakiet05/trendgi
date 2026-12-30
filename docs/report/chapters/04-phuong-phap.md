# Chương 4. PHƯƠNG PHÁP PHÁT HIỆN VÀ THEO DÕI VÒNG ĐỜI XU HƯỚNG

## 4.1. Pipeline xử lý theo Checkpoint

Toàn bộ luồng xử lý từ dữ liệu thu thập thô thành danh sách chủ đề và xu hướng được thiết kế dưới dạng một pipeline xử lý batch gồm **12 bước tuần tự**, chia làm hai giai đoạn độc lập: **Tiền xử lý (Preprocessing)** gồm 4 bước và **Xử lý (Processing)** gồm 8 bước. Hình 4.1 thể hiện trình tự thực thi cùng đầu ra cốt lõi của từng bước trong một chu kỳ.

![Sơ đồ pipeline xử lý 12 bước theo checkpoint](../diagrams/fig4_1_pipeline.png)

**Hình 4.1:** Sơ đồ pipeline xử lý 12 bước theo checkpoint.

Thiết kế pipeline tuân theo hai nguyên tắc chính nhằm bảo đảm tính lặp lại kết quả (*reproducibility*) cho cả vận hành thực tế lẫn đánh giá backtest trên dữ liệu lịch sử:

1. **Cố định phạm vi dữ liệu đầu vào (`SEAL_INPUT`):** Trước khi bắt đầu xử lý, hệ thống lưu lại khoảng offset Kafka cần đọc, mốc thời gian đánh giá $T$ cùng bản chụp cấu hình thuật toán hiện hành. Nhờ đó, nếu bước sau gặp lỗi mạng hoặc gián đoạn dịch vụ AI ngoài, hệ thống có thể chạy lại đúng bước lỗi trên cùng tập dữ liệu đã cố định mà không làm lệch kết quả hay sinh dữ liệu trùng lặp.
2. **Checkpoint theo từng bước:** API Server điều phối từng bước độc lập và lưu tiến độ xuống MongoDB. Thao tác tạm dừng có hiệu lực ở ranh giới giữa hai bước, cho phép can thiệp an toàn mà không làm hỏng dữ liệu trung gian. Khung 12 bước này được dùng chung cho chu kỳ vận hành định kỳ, chạy lại tiền xử lý khi đổi cấu hình, và chạy backtest cô lập tại các mốc thời gian lịch sử.

---

## 4.2. Tiền xử lý và chọn lọc bài viết

Dữ liệu thu thập từ 5 nguồn trực tuyến có sự chênh lệch lớn về cấu trúc, độ dài văn bản lẫn độ tin cậy thời gian đăng bài. Giai đoạn tiền xử lý và chọn lọc được thực hiện qua ba bước nhằm giảm nhiễu đầu vào mà không làm mất dữ liệu gốc:

- **Bảo toàn dữ liệu gốc (`STORE_OBSERVATIONS`):** Mỗi bài viết được định danh duy nhất theo nguồn và mã bài gốc. Việc thu thập lặp lại cùng một bài viết vào nhiều thời điểm khác nhau chỉ ghi bổ sung bản ghi cập nhật lượt tương tác, không tạo bản sao bài viết mới trong cửa sổ phân tích. Với nguồn không có chỉ số tương tác (như báo chí điện tử), hệ thống giữ giá trị rỗng thay vì gán bằng 0.
- **Trích xuất OCR hai tầng và chuẩn hóa văn bản (`EXTRACT_OCR`, `BUILD_DOCUMENTS`):** Hình ảnh đính kèm lưu trên MinIO / S3 thường chứa thông tin sự kiện quan trọng (ảnh chụp bài đăng, banner, meme). Do bộ nhận dạng mặc định của PaddleOCR dễ sai dấu thanh tiếng Việt trên phông chữ biến tấu, hệ thống tách thành quy trình **OCR hai tầng**: dùng PaddleOCR phát hiện vùng chữ, sau đó cắt xoay từng vùng ảnh đưa qua VietOCR để nhận dạng tiếng Việt có dấu, có cache theo mã file ảnh và phiên bản mô hình. Khi chuẩn hóa bài viết, hệ thống tách riêng tiêu đề, nội dung, chữ OCR và phụ đề video, sau đó tách từ tiếng Việt và lọc stopword để phục vụ tính TF-IDF và c-TF-IDF. Các bài quảng cáo, quá ngắn hoặc lặp mẫu bất thường được đánh dấu là bài rác thay vì xóa khỏi cơ sở dữ liệu.
- **Chọn lọc theo cửa sổ thời gian và chống lệch nguồn (`SELECT_DOCUMENTS`, `FILTER_OFF_QUERY`):** Hệ thống chọn các bài viết hợp lệ trong cửa sổ thời gian tính ngược từ mốc đánh giá $T$. Với các bài báo RSS bị sai múi giờ khiến thời gian đăng vượt quá thời điểm thu thập hơn 15 phút, hệ thống tự động điều chỉnh về thời điểm thu thập kèm cảnh báo để tránh sai lệch chuỗi thời gian. Ngoài ra, hệ thống hỗ trợ giới hạn tỷ lệ tối đa của một nguồn đơn lẻ trong cửa sổ phân tích, đồng thời loại bỏ các bài viết không liên quan đến truy vấn tìm kiếm ngay sau bước tạo embedding.

---

## 4.3. Phương pháp gom cụm đồ thị hai tầng

### 4.3.1. Hạn chế của UMAP và HDBSCAN

Trong giai đoạn đầu, pipeline sử dụng cách tiếp cận phổ biến của BERTopic là giảm chiều bằng UMAP từ 1024 chiều xuống 5 chiều, sau đó gom cụm bằng HDBSCAN. Tuy nhiên, trên dữ liệu mạng xã hội tiếng Việt thực tế có độ chênh lệch quy mô sự kiện gần 100 lần (chủ đề lớn vài nghìn bài viết tồn tại song song với sự kiện mới bùng phát chỉ 20–60 bài), cách tiếp cận này bộc lộ hai hạn chế rõ rệt:

1. **Suy giảm độ tách biệt cục bộ khi ép chiều bằng UMAP:** Kiểm tra chỉ số k-NN purity (tỷ lệ bài viết cùng sự kiện trong $k$ láng giềng gần nhất) trực tiếp trên không gian 1024 chiều cho thấy bản thân embedding vẫn tách tốt các sự kiện nhỏ. Tuy vậy, khi UMAP nén xuống 5 chiều, các sự kiện quy mô nhỏ bị kéo sát vào những cụm chủ đề lớn lân cận, làm giảm k-NN purity 10%–27%.
2. **Đánh đổi ngưỡng kích thước cụm của HDBSCAN:** HDBSCAN chỉ dùng một ngưỡng kích thước cụm tối thiểu duy nhất cho toàn bộ tập dữ liệu. Nếu đặt ngưỡng lớn (ví dụ 100), các sự kiện nhỏ mới nổi bị gộp vào cụm nền hoặc bị xếp thành outlier. Ngược lại, nếu hạ ngưỡng xuống thấp (ví dụ 50), các chủ đề lớn bị vỡ thành nhiều mảnh rời rạc, kéo theo tăng cảnh báo giả ở bước phát hiện xu hướng.

### 4.3.2. Quy trình gom cụm Valley Carve

Để khắc phục đồng thời hai nhược điểm trên thay vì bị ràng buộc bởi một ngưỡng kích thước cụm toàn cục duy nhất, khóa luận kết hợp các kỹ thuật biểu diễn văn bản và phát hiện cộng đồng trên đồ thị thành **phương pháp gom cụm đồ thị thung lũng mật độ hai tầng (Valley Carve)**. Thay vì ép chiều, phương pháp làm việc trực tiếp trên đồ thị láng giềng thưa trong không gian gốc 1024 chiều qua 6 bước như minh họa ở Hình 4.2.

![Sơ đồ quy trình 6 bước của phương pháp Valley Carve](../diagrams/fig4_2_valley_carve.png)

**Hình 4.2:** Sơ đồ quy trình 6 bước của phương pháp gom cụm đồ thị hai tầng Valley Carve.

Chi tiết từng bước thực thi gồm:

1. **Tạo embedding và đặc trưng từ vựng:** Ở bước `EMBED_DOCUMENTS`, hệ thống dùng mô hình **intfloat/multilingual-e5-large-instruct** (1024 chiều, tối đa 512 token) kèm instruction prompt để tạo embedding cho từng bài viết đã làm sạch, hướng mô hình tập trung vào chủ đề và sự kiện chính. Trên tập embedding của cửa sổ hiện tại, hệ thống trừ vector trung bình (window-centering) rồi chuẩn hóa L2 nhằm giảm hiện tượng các embedding bị dồn hướng (anisotropy), giúp tăng độ phân tách giữa các sự kiện. Song song đó, hệ thống tính ma trận TF-IDF thưa từ tập từ khóa tiếng Việt để giữ lại tín hiệu tên riêng, mã sản phẩm, địa danh và thuật ngữ mới.
2. **Xây dựng đồ thị láng giềng chung (SNN):** Để giới hạn tiêu thụ bộ nhớ khi số bài viết lên tới hàng chục nghìn bài, hệ thống tính tương đồng theo từng khối để tìm top-$k$ láng giềng gần nhất cho mỗi bài viết dựa trên tổ hợp cosine của embedding và cosine của TF-IDF, lọc bỏ các cặp có độ tương đồng thấp. Tiếp đó, hệ thống đối xứng hóa đồ thị láng giềng, nhân trọng số mỗi cạnh với tỷ lệ hàng xóm chung (SNN, như trình bày ở Mục 2.3.2) và loại bỏ các cạnh suy giảm về 0, giúp làm mỏng hoặc cắt bỏ các cầu nối nhiễu giữa những chủ đề khác nhau.
3. **Gom cụm tầng thô — Louvain (Modularity):** Thuật toán Louvain (Modularity) đa cấp được chạy trên toàn đồ thị SNN để phát hiện các cộng đồng chủ đề lớn. Tiếp đó, bước hợp nhất dựa trên độ dẫn (*conductance*) và độ tương đồng tâm cụm giúp các chủ đề lớn liền mạch, không bị phân mảnh.
4. **Đề xuất cụm con tầng tinh — Louvain (CPM):** Bên trong từng cộng đồng lớn thu được từ tầng thô, hệ thống cắt đồ thị con tương ứng và chạy Louvain (CPM) — dùng cùng khung Louvain nhưng thay hàm mục tiêu sang Constant Potts Model vốn không bị giới hạn độ phân giải như Modularity — nhằm dò tìm các lõi sự kiện quy mô nhỏ tiềm năng nằm ẩn trong cụm lớn.
5. **Kiểm định thung lũng mật độ (Conductance và Cohesion):** Không phải mọi cụm con do Louvain (CPM) đề xuất đều được tách ra. Một cụm con chỉ được duyệt tách (*carve*) khi thỏa mãn đồng thời ba nhóm điều kiện: đủ kích thước tối thiểu, nội cụm gắn kết chặt (*cohesion* cao), và tồn tại thung lũng mật độ rõ rệt so với phần còn lại của cụm cha (*conductance* thấp cùng độ tương đồng ngữ nghĩa và từ vựng liên cụm dưới ngưỡng). Cơ chế này giúp tách chính xác sự kiện nhỏ nằm cạnh chủ đề lớn mà vẫn giữ nguyên vẹn các chủ đề lớn đồng nhất.
6. **Gộp cụm trùng lặp, lọc nhiễu và trích từ khóa:** Sau bước chẻ cụm, hệ thống gộp các cụm nhỏ chứa đa số bài đăng lại hoặc sao chép nguyên văn về cụm chủ đề gốc lớn nhất để tránh một tin bài bị nhân bản tạo thành nhiều xu hướng ảo. Các cụm không đạt độ gắn kết tối thiểu bị loại thành outlier. Cuối cùng, hệ thống áp ngưỡng kích thước đầu ra (giữ ngưỡng thấp khi chạy thực nghiệm để bắt sự kiện nhỏ, có thể nâng cao khi vận hành thực tế mà không làm biến dạng cấu trúc các cụm lớn), rồi đưa tập nhãn cụm qua BERTopic ở chế độ thủ công để trích từ khóa đại diện bằng c-TF-IDF.

Bảng 4.1 tóm tắt bộ tham số mặc định cốt lõi của phương pháp Valley Carve đang áp dụng trong hệ thống.

**Bảng 4.1:** Các tham số cốt lõi của phương pháp gom cụm đồ thị hai tầng Valley Carve.

| Giai đoạn | Tham số chính | Giá trị mặc định | Vai trò kỹ thuật |
| :--- | :--- | :--- | :--- |
| Đồ thị lai | Trọng số embedding / TF-IDF | 0,65 / 0,35 | Kết hợp hiểu ngữ nghĩa câu với bám sát tên riêng, từ khóa sự kiện |
| Đồ thị SNN | k, ngưỡng lọc, kích thước khối | 20, 0,35, 512 | Tìm láng giềng chính xác theo khối, giới hạn bộ nhớ RAM |
| Tầng thô | Louvain (Modularity) resolution | 0,8 | Gom nhóm cộng đồng lớn liền mạch, tránh vỡ cụm lớn |
| Tầng tinh | Louvain (CPM) gamma, kích thước tối thiểu | 0,02, 18 | Phát hiện cụm sự kiện nhỏ không bị giới hạn độ phân giải |
| Cổng thung lũng | conductance, cohesion | <= 0,070, >= 0,81 | Chỉ chẻ cụm khi có ranh giới thung lũng rõ, nội cụm chặt chẽ |
| Cổng đầu ra | Kích thước cụm tối thiểu | 18 (vận hành: 100) | Lọc cụm dưới ngưỡng thành outlier ở bước cuối, không làm vỡ cụm lớn |

### 4.3.3. Gom cụm phân tán trên Apache Spark

Khi quy mô cửa sổ dữ liệu vượt quá giới hạn bộ nhớ của một máy đơn lẻ, bước tính ma trận tương đồng toàn cặp $O(N^2)$ và chẻ cụm tầng tinh trở thành điểm nghẽn chính. Hệ thống tích hợp chế độ gom cụm phân tán trên Apache Spark (chuyển đổi linh hoạt giữa chạy cục bộ, Spark hoặc tự động) theo kiến trúc phân chia vai trò giữa Spark Driver và Spark Executors như trình bày tại Hình 4.3.

![Luồng gom cụm Valley Carve phân tán trên Apache Spark](../diagrams/fig4_3_spark_distributed.png)

**Hình 4.3:** Luồng gom cụm Valley Carve phân tán trên Apache Spark.

Thiết kế phân tán giải quyết hai bài toán kỹ thuật chính:

- **Tránh gửi dữ liệu nặng kèm task (*task closure bloat*):** Nếu Driver đóng gói trực tiếp toàn bộ mảng embedding qua `sc.parallelize`, mỗi tác vụ khi tính tương đồng giữa các cặp khối sẽ phải truyền nhiều megabyte dữ liệu làm nghẽn mạng cụm. Thay vào đó, Driver chỉ chia danh sách dải mã bài viết (kích thước mỗi tác vụ dưới 10 KiB), còn từng Executor tự đọc song song khối đặc trưng tương ứng trực tiếp từ MongoDB để tính top-$k$ láng giềng và cạnh SNN.
- **Bảo toàn độ tương đương tuyệt đối với bản cục bộ:** Sau khi các Executor dựng xong đồ thị SNN thưa, Driver thu thập ma trận cạnh dạng CSR rất nhẹ để chạy Louvain (Modularity) tầng thô (tránh chi phí truyền mạng lớn của Louvain phân tán), sau đó phân phối ngược các cụm lớn sang các Executor để chạy song song bước chẻ cụm Louvain (CPM) cùng kiểm định Conductance (Parallel Carve). Nhờ giữ đúng thứ tự tất định của các phép toán cốt lõi, kết quả gom cụm trên cụm Spark khớp tuyệt đối (ARI = 1,0, NMI = 1,0) so với phiên bản chạy cục bộ.

---

## 4.4. Khớp chủ đề liên chu kỳ

Do mỗi chu kỳ pipeline chạy gom cụm độc lập trên cửa sổ trượt tại thời điểm $T$, các cụm tạo ra chỉ có mã định danh cục bộ trong chu kỳ đó. Bước `MATCH_TOPICS` liên kết cụm hiện tại với danh sách chủ đề đang có để duy trì danh tính xuyên suốt nhiều ngày mà không làm trộn lẫn hai sự kiện khác nhau.

Cơ chế khớp chủ đề dựa trên **tập bài viết dùng chung** kết hợp ba lớp bảo vệ:

1. **Khớp dựa trên tỷ lệ bài viết giao nhau hai chiều:** Giữa một cụm mới và một chủ đề cũ còn hoạt động, hệ thống tính đồng thời tỷ lệ phần giao trên cụm mới và tỷ lệ phần giao trên chủ đề cũ. Với Valley Carve, hệ thống áp ngưỡng giao tối thiểu 25% theo cả hai chiều để ngăn một sự kiện nhỏ mới được chẻ ra chiếm đoạt danh tính của một chủ đề lớn trước đó.
2. **Kiểm soát gộp mảnh tách bằng từ vựng:** Khi một chủ đề lớn tạm thời bị tách thành hai cụm ở một chu kỳ, hệ thống chỉ cho phép gộp lại nếu cả độ tương đồng ngữ nghĩa lẫn độ tương đồng từ khóa đại diện đều đạt ngưỡng. Quy tắc này giữ tính liên tục cho chủ đề lớn nhưng ngăn sự kiện nhỏ khác biệt bị hút ngược vào cụm nền.
3. **Lưu lịch sử tách/gộp và trạng thái chủ đề:** Các tình huống tách nhánh hoặc gộp chủ đề được ghi lại vào lịch sử (lineage) để phục vụ truy vết; các phần dư quá nhỏ (< 15 bài) sinh ra sau bước tách bảo vệ bị loại thành outlier. Dựa trên thời điểm gần nhất còn được khớp liên tục, mỗi chủ đề mang trạng thái hiển thị `ACTIVE`, `DORMANT` (tạm lắng) hoặc `ARCHIVED` (lưu trữ), hoàn toàn độc lập với trạng thái xu hướng.

---

## 4.5. Phát hiện đột biến và vòng đời xu hướng

### 4.5.1. Phát hiện đột biến bằng Z-score theo khung giờ

Một cụm chủ đề có số lượng bài viết lớn chưa chắc là xu hướng nếu đó chỉ là chủ đề thảo luận thường nhật. Bước `EVALUATE_TRENDS` tách biệt hoạt động bình thường với sự bùng phát bất thường bằng chỉ số **Z-score theo phân phối Poisson so với mức nền cùng khung giờ** (đã giới thiệu ở Mục 2.4).

Cụ thể, hệ thống so sánh số bài viết quan sát được $n$ trong cửa sổ hiện tại với giá trị kỳ vọng $E$ tính từ trung vị của **cùng khung giờ trong ngày** ở các ngày trước đó, nhằm loại bỏ biến động theo nhịp ngày – đêm. Để một chủ đề đủ điều kiện mở thành xu hướng mới, tín hiệu cần vượt qua tổ hợp các cổng kiểm định minh bạch:

- **Cổng đột biến hoặc cổng sự kiện kéo dài (*Sustained Event*):** Chủ đề cần đạt ngưỡng z-score vượt trội trên ít nhất một khung cửa sổ đánh giá. Trường hợp một sự kiện lớn đã bùng phát kéo dài nhiều ngày khiến mức nền kỳ vọng $E$ tăng cao theo, cổng *Sustained Event* vẫn cho phép ghi nhận xu hướng nếu sự kiện đã được LLM xác nhận là sự kiện thật (`EVENT`) kèm đủ lưu lượng bài viết và độ phủ kênh trong 24 giờ.
- **Cổng mềm đa nền tảng (*Soft Cross-Platform Gate*):** Thay vì chặn cứng mọi sự kiện chỉ xuất hiện trên một nền tảng (như tin nóng mới đăng trên báo chí hoặc một cộng đồng đặc thù), hệ thống kiểm tra số nền tảng tham gia cùng tỷ lệ bài viết từ nguồn lớn nhất. Nếu chỉ có 1 nguồn hoặc 1 nguồn chiếm từ 90% bài viết trở lên, hệ thống tự động nâng yêu cầu số kênh độc lập tối thiểu lên 6 và cộng thêm +2,0 vào ngưỡng z-score. Cách này hạn chế xu hướng ảo do một nền tảng spam tạo ra mà không bỏ sót tin nóng thật.
- **Lưu trữ bằng chứng và lý do quyết định:** Mọi lượt đánh giá đều trả về trạng thái `TRUE`, `FALSE` hoặc `UNKNOWN` (khi thiếu dữ liệu nền) kèm mã lý do cụ thể giúp kiểm chứng vì sao một chủ đề được mở hoặc bị từ chối.

### 4.5.2. Finite State Machine quản lý vòng đời xu hướng

Sau khi một xu hướng được mở, diễn biến của nó qua các chu kỳ đánh giá tiếp theo được theo dõi bằng một **Finite State Machine** gồm 7 trạng thái như thể hiện trong Hình 4.4 và Bảng 4.2.

![Sơ đồ Finite State Machine quản lý vòng đời xu hướng đa sóng](../diagrams/fig4_4_lifecycle_fsm.png)

**Hình 4.4:** Sơ đồ Finite State Machine quản lý vòng đời xu hướng đa sóng.

**Bảng 4.2:** Ý nghĩa 7 trạng thái trong Finite State Machine quản lý vòng đời xu hướng.

| Trạng thái | Ý nghĩa nghiệp vụ |
| :--- | :--- |
| `CANDIDATE` | Đợt xu hướng vừa được mở từ tín hiệu phát hiện, đang chờ xác nhận đà tăng. |
| `RISING` | Tỷ trọng thảo luận 24 giờ đang tăng trưởng mạnh hoặc vừa mở đợt sóng mới (wave + 1). |
| `STABLE` | Xu hướng duy trì mức độ quan tâm cao ổn định nhưng chưa lập đỉnh mới. |
| `FALLING` | Tỷ trọng thảo luận đã giảm sâu dưới ngưỡng hạ nhiệt so với đỉnh đợt sóng hiện tại. |
| `ENDED` | Đợt xu hướng đã kết thúc theo điều kiện suy giảm liên tiếp hoặc do lệch chủ đề (story drift). |
| `DISMISSED` | Ứng viên không đạt điều kiện xác nhận hoặc bị quản trị viên bác bỏ thủ công. |
| `ARCHIVED` | Xu hướng đã đóng và vượt quá thời hạn lưu trữ hoạt động, chuyển sang kho lịch sử. |

Khi vận hành trực tuyến nhiều chu kỳ mỗi ngày, việc chuyển trạng thái trực tiếp theo tỷ trọng thô dễ gây dao động liên tục giữa `RISING`, `STABLE`, `FALLING` hoặc đếm sóng ảo do nhịp đăng bài sáng – tối. Để vòng đời ổn định và dễ theo dõi, Finite State Machine tích hợp 4 cơ chế chống dao động:

1. **Làm mượt tỷ trọng bằng EMA:** Tỷ trọng bài viết 24 giờ được làm mượt qua trung bình trượt hàm mũ ($\alpha = 0,6$) trước khi so sánh với ngưỡng chuyển trạng thái.
2. **Thời gian giữ trạng thái tối thiểu (min dwell):** Xu hướng ở trạng thái `RISING` hoặc `STABLE` được giữ tối thiểu 12 giờ trước khi cho phép chuyển sang `FALLING`, giúp tránh hạ trạng thái quá sớm.
3. **Xác nhận kết thúc đa chu kỳ (hysteresis):** Trước khi đóng sang `ENDED`, xu hướng phải duy trì ở trạng thái `FALLING` tối thiểu 24 giờ đồng thời nằm dưới ngưỡng kết thúc trong 4 chu kỳ liên tiếp. Khi dữ liệu quan sát bị thiếu tạm thời do sự cố thu thập, hệ thống giữ nguyên trạng thái hiện tại thay vì tự ý kết thúc xu hướng.
4. **Kiểm soát bùng phát đa sóng (wave cooldown):** Một xu hướng đang ở trạng thái `STABLE`, `FALLING` hoặc mới `ENDED` có thể quay lại `RISING` với chỉ số sóng mới (wave + 1) nếu thảo luận bùng phát trở lại. Để tránh đếm sóng ảo, hệ thống yêu cầu phải qua thời gian nghỉ tối thiểu 24 giờ kể từ đỉnh trước và mức tăng trở lại đạt ít nhất 35% đỉnh cũ.

---

## 4.6. Phân tích xu hướng bằng LLM

Giai đoạn phân tích ngữ nghĩa bằng LLM được thực hiện ở hai bước `ANALYZE_TOPICS` (mức cụm chủ đề) và `ANALYZE_TRENDS` (mức đợt xu hướng). Thay vì đưa toàn bộ hàng nghìn bài viết vào prompt gây tốn chi phí và tràn ngữ cảnh, hệ thống áp dụng quy trình bốn bước có kiểm soát:

- **Chọn mẫu đại diện gần tâm cụm:** Processor chọn một tập con bài viết có độ tương đồng cao nhất với tâm cụm (ưu tiên đa dạng nguồn và thời điểm gần nhất), bổ sung một số bình luận tiêu biểu đã ẩn danh thông tin cá nhân để LLM nắm bắt phản ứng thực tế của cộng đồng.
- **Tách biệt hai loại API theo bản chất tác vụ:** Thay vì dồn toàn bộ yêu cầu vào một lệnh sinh văn bản duy nhất, hệ thống kết hợp hai cơ chế chuyên biệt:
  1. **Decisions API:** Dùng cho các tác vụ **phân loại cần điểm xác suất tin cậy**, gồm đánh giá độ gắn kết nội cụm (`COHERENT` / `INCOHERENT`), phân loại phạm vi, lĩnh vực, và kiểm tra xem bài viết mới có còn bám đúng sự kiện đang theo dõi hay đã lệch chủ đề (story drift). Cách này giúp ra quyết định định lượng rõ ràng, nhanh và tiết kiệm chi phí hơn so với sinh văn bản dài.
  2. **Responses API:** Dùng cho tác vụ **sinh nội dung phân tích có cấu trúc** (tiêu đề, tóm tắt diễn biến, sắc thái cảm xúc, mức độ rủi ro, gợi ý hướng xử lý) với ràng buộc *Structured Outputs* theo JSON schema cố định như mô tả tại Bảng 4.3. Mọi phản hồi đều được kiểm tra hợp lệ trước khi lưu; nếu dịch vụ AI lỗi kết nối hoặc trả sai định dạng sau số lần thử lại giới hạn, hệ thống ghi nhận trạng thái chưa khả dụng thay vì tự sinh nội dung giả hay làm gián đoạn chu kỳ pipeline.
- **Tối ưu chi phí bằng cache:** Trước khi gọi API ngoài, hệ thống kiểm tra bộ nhớ đệm theo hàm băm nội dung mẫu và chỉ phân tích lại khi tập bài viết trong cụm thay đổi đủ nhiều (độ tương đồng Jaccard giảm dưới ngưỡng cấu hình).
- **Ưu tiên quyết định thủ công:** Mọi kết quả do LLM sinh ra đều lưu kèm phiên bản mô hình và danh sách bài viết dẫn chứng. Khi quản trị viên khóa tên xu hướng hoặc chỉnh sửa phân loại trên website quản trị, quyết định thủ công luôn có độ ưu tiên cao hơn gợi ý từ LLM ở các chu kỳ tiếp theo.

**Bảng 4.3:** Cấu trúc các trường đầu ra chính của bước phân tích bằng LLM.

| Trường dữ liệu | Kiểu giá trị | Mục đích sử dụng trong hệ thống |
| :--- | :--- | :--- |
| `scope` | `EVENT` / `GENERAL` / `AD` / `CHATTER` | Lọc rác quảng cáo, thảo luận chung chung; làm đầu vào cho cổng phát hiện xu hướng. |
| `domain` | Nhãn lĩnh vực | Phân nhóm chủ đề (Xã hội, Công nghệ, Giải trí, Kinh tế, Thể thao...) phục vụ lọc trên giao diện. |
| `title` | Chuỗi ngắn gọn | Đề xuất tiêu đề dễ hiểu cho chủ đề và xu hướng (không ghi đè nếu quản trị viên đã khóa tên). |
| `summary` | Đoạn văn tóm tắt | Trình bày ngắn gọn diễn biến chính của sự kiện dựa trên các bài viết dẫn chứng. |
| `sentiment` | Phân bố cảm xúc | Phản ánh sắc thái dư luận (tích cực, trung lập, tiêu cực, trái chiều) từ bài viết và bình luận. |
| `risk_level` | Mức độ rủi ro | Cảnh báo sớm các sự kiện nhạy cảm, khủng hoảng truyền thông hoặc thông tin cần kiểm chứng. |
| `on_story` | `true` / `false` | Kiểm tra cụm bài viết mới có còn bám đúng sự kiện đang theo dõi hay đã lệch chủ đề (story drift). |
