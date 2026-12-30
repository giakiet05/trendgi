# Chương 6. KẾT QUẢ THỰC NGHIỆM

## 6.1. Đánh giá phương pháp xử lý dữ liệu

### 6.1.1. Thiết lập thực nghiệm

Để đánh giá khách quan toàn bộ pipeline xử lý dữ liệu, khóa luận tiến hành chuỗi thực nghiệm đối chứng trên tập dữ liệu thực tế tiếng Việt gồm khoảng **66.000 bài viết** thu thập từ mạng xã hội và báo chí điện tử trong giai đoạn từ ngày 20/10 đến ngày 04/11/2026. Dữ liệu được đánh giá theo chuỗi backtest cô lập gồm **59 chu kỳ liên tiếp** cách nhau 6 giờ (cửa sổ trượt 168 giờ, áp dụng chung bộ tiền xử lý và embedding từ mô hình intfloat/multilingual-e5-large-instruct).

Song song đó, khóa luận xây dựng tập nhãn kiểm chuẩn (*ground truth*) gồm **14 sự kiện đa quy mô**, trải dài từ các sự kiện nhỏ quy mô vài chục đến vài trăm bài (như *ECCO giải thể nhà máy*, *Tai nạn Learjet 60*, *Chuyến thăm Quốc hội Lào*) đến các chủ đề lớn hàng nghìn bài (như *Đề xuất trẻ em hiến tạng*, *Chung kết Đường lên đỉnh Olympia*, *Lễ hội Halloween*, *Giá vàng*). Mỗi cấu hình được đo bằng năm nhóm chỉ số chính:

- **Tỷ lệ kỳ vọng phát hiện (*Expectations Met*):** Phần trăm các tiêu chí kiểm chuẩn đạt được trên tổng 55 kỳ vọng định nghĩa cho 14 sự kiện (gồm khả năng tách cụm đúng, mở đúng xu hướng, không vỡ mảnh, không gộp nhầm).
- **Chỉ số ARI (*Adjusted Rand Index*) và NMI (*Normalized Mutual Information*):** Đo mức độ trùng khớp cấu trúc gom cụm so với nhãn chuẩn trên hơn 205.500 cặp bài viết đánh giá.
- **Độ thuần khiết cụm (*Purity*) và độ phủ (*Coverage*):** Phản ánh mức độ sạch của cụm chủ đề (ít lẫn bài ngoài sự kiện) cùng tỷ lệ thu hồi đủ bài viết thuộc sự kiện.
- **Độ ổn định vòng đời:** Số lần chuyển trạng thái trung bình mỗi ngày, số đợt tăng giả (*false rises*), số lần kết thúc sớm giả (*false ended*) cùng số sự kiện bị tách làm nhiều xu hướng riêng.
- **Chất lượng phân tích LLM:** Độ tập trung nội dung (*Focus*), độ bám bằng chứng (*Faithfulness*), tỷ lệ không lạc đề (*No off-topic*) chấm trên tập bằng chứng thực tế.

### 6.1.2. So sánh Valley Carve với UMAP + HDBSCAN

Trước khi đề xuất Valley Carve, kết quả đo chỉ số k-NN purity trên tập 14 sự kiện cho thấy bản thân embedding 1024 chiều vẫn tách tốt các sự kiện nhỏ (0,833–0,984), nhưng khi nén xuống 5 chiều bằng UMAP thì k-NN purity của sự kiện nhỏ suy giảm mạnh 10%–27% (ví dụ sự kiện *ECCO* giảm từ 0,915 xuống 0,645, *Chuyến thăm Quốc hội Lào* giảm từ 0,962 xuống 0,730). Hệ quả là đường cơ sở UMAP + HDBSCAN bỏ sót hầu hết các sự kiện quy mô nhỏ khi tồn tại song song với chủ đề lớn.

Bảng 6.1 tổng hợp kết quả đối chứng trực tiếp trên cùng chuỗi 59 chu kỳ (cùng bật phân tích LLM đầy đủ) giữa đường cơ sở **UMAP + HDBSCAN** với phương pháp **Valley Carve**, đồng thời trực quan hóa sự cải thiện tại Hình 6.1.

**Bảng 6.1:** Kết quả đối chứng giữa UMAP + HDBSCAN với Valley Carve trên chuỗi 59 chu kỳ.

| Chỉ số đánh giá | UMAP + HDBSCAN | Valley Carve | Chênh lệch |
| :--- | :---: | :---: | :---: |
| Tỷ lệ kỳ vọng đạt (*Expectations Met*) | 69,09% (38/55) | **78,18% (43/55)** | **+9,09%** |
| Adjusted Rand Index (ARI) | 0,8659 | **0,8857** | **+0,0198** |
| Normalized Mutual Information (NMI) | 0,8409 | **0,8587** | **+0,0178** |
| Độ thuần khiết cụm tiêu biểu (*Hiến tạng*) | 72,52% | **94,90%** | **+22,38%** |
| Số xu hướng mở trên toàn chuỗi | 12 | 19 | +7 |

![Biểu đồ so sánh hiệu quả gom cụm giữa UMAP + HDBSCAN và Valley Carve](../diagrams/fig6_1_valley_carve_vs_hdbscan.png)

**Hình 6.1:** Biểu đồ so sánh hiệu quả gom cụm giữa UMAP + HDBSCAN và Valley Carve.

Các kết quả định tính trên từng sự kiện khẳng định hiệu quả của thiết kế gom cụm hai tầng:

- **Tách chính xác sự kiện quy mô nhỏ:** Các sự kiện trước đây bị UMAP + HDBSCAN nuốt vào cụm nền đều mở thành xu hướng độc lập với độ sạch cao, điển hình như *"ECCO Việt Nam giải thể nhà máy Bàu Bàng"* (purity = 0,711, coverage = 0,861, không vỡ mảnh fragments = 1) hay *"Tai nạn Learjet 60 ở Florida khiến 9 người chết"* (coverage = 0,960).
- **Tăng mạnh độ sạch cho chủ đề lớn:** Chủ đề *Đề xuất trẻ em hiến tạng* giữ nguyên cấu trúc liền mạch (fragments = 1, coverage = 0,938) nhưng tăng vọt độ thuần khiết từ 72,52% lên 94,90% nhờ bước gộp cụm trùng lặp cùng ngưỡng kiểm định thung lũng Conductance.
- **Không phát sinh xu hướng nhiễu rác:** Trong số 19 xu hướng mở bởi Valley Carve, 6 xu hướng nằm ngoài danh sách 14 nhãn theo dõi trước; qua rà soát thủ công toàn bộ 6 xu hướng này đều tương ứng với các sự kiện có thật diễn ra trong giai đoạn thu thập (0 cụm nhiễu rác).

### 6.1.3. Thực nghiệm gom cụm phân tán trên Spark

Để kiểm chứng khả năng mở rộng ngang của Valley Carve, hệ thống được chạy đối chứng trên cụm **Apache Spark 4.2.0** đa máy thật (gồm Spark Master / Driver cùng các Spark Worker kết nối qua LAN trực tiếp và Tailscale, cấu hình 2 nhân CPU, 1.536 MB RAM mỗi executor) so với phiên bản chạy cục bộ (NumPy/SciPy/Numba) trên các tập dữ liệu 2.000, 8.000 và 16.000 bài viết 1024 chiều. Bảng 6.2 tổng hợp kết quả đo đạc trước và sau khi áp dụng tối ưu đọc khối trực tiếp từ MongoDB.

**Bảng 6.2:** Kết quả benchmark gom cụm Valley Carve trên Apache Spark so với chạy cục bộ.

| Cấu hình thử nghiệm | Số bài | Khớp cục bộ (ARI / NMI) | Pha đồ thị (graph_s) | Tổng Spark | Tổng cục bộ |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Spark 3 máy (đợt 1, parallelize qua WAN) | 2.000 | 1,0000 / 1,0000 | 47,87s | 124,89s | 24,04s |
| Spark 3 máy (đợt 1, parallelize qua WAN) | 8.000 | 1,0000 / 1,0000 | 300,24s | 359,80s | 5,83s |
| Spark 3 máy (đợt 1, parallelize qua WAN) | 16.000 | 1,0000 / 1,0000 | 619,60s | 708,34s | 13,13s |
| **Spark 2 máy LAN (đợt 2, đọc khối trực tiếp)** | **16.000** | **1,0000 / 1,0000** (96/96 cụm) | **205,88s** | **400,77s** | **23,63s** |

![Biểu đồ so sánh thời gian gom cụm Valley Carve trên Apache Spark và cục bộ tại mốc 16.000 bài](../diagrams/fig6_2_spark_benchmark.png)

**Hình 6.2:** Biểu đồ so sánh thời gian gom cụm Valley Carve trên Apache Spark và cục bộ tại mốc 16.000 bài.

Ba nhận định kỹ thuật rút ra từ thực nghiệm phân tán:

1. **Độ tương đương tuyệt đối:** Trên toàn bộ các mốc thử nghiệm, kết quả gom cụm phân tán trên cụm Spark đạt ARI = 1,0000, NMI = 1,0000, khớp trọn 96/96 cụm thật so với bản chạy cục bộ, chứng minh việc phân tán không làm sai lệch chất lượng phân nhóm.
2. **Hiệu quả rõ rệt của tối ưu phân hoạch theo dải mã bài viết:** Việc thay `sc.parallelize` (gây phình kích thước task lên 4.144 KiB) bằng cơ chế Executor tự đọc khối theo dải mã bài viết (< 10 KiB mỗi task) kết hợp mạng LAN trực tiếp đã giảm thời gian dựng đồ thị SNN đi **3,0 lần** (619,60s xuống 205,88s), trong khi bước thu thập đồ thị cạnh thưa CSR về Driver chỉ tốn 1,20–2,54 giây.
3. **Đánh giá trung thực giới hạn hiệu năng:** Ở quy mô 16.000 bài (ma trận embedding chỉ khoảng 65 MB, nằm gọn trong RAM một máy), bản cục bộ dùng BLAS mất 23,63 giây — nhanh hơn đáng kể so với PySpark RDD (400,77 giây) do chi phí tuần tự hóa giữa JVM với Python và shuffle qua mạng. Vì vậy, hệ thống giữ chế độ gom cụm mặc định là tự động (auto) để xử lý cục bộ nhanh ở tải vừa, chỉ chuyển sang Spark khi khối lượng dữ liệu vượt giới hạn RAM một máy.

### 6.1.4. Đánh giá vòng đời xu hướng

Cơ chế Finite State Machine quản lý vòng đời xu hướng đa sóng được đánh giá trên chuỗi 57 chu kỳ (từ ngày 21/10 đến 04/11), tách đôi thành nửa đầu hiệu chỉnh tham số và nửa sau kiểm thử độc lập, so sánh trực tiếp giữa cơ chế vòng đời cũ (chưa có làm mượt, chưa theo dõi tỷ trọng 24 giờ đa sóng) với cơ chế mới trình bày ở Chương 4. Bảng 6.3 báo cáo kết quả định lượng.

**Bảng 6.3:** So sánh độ ổn định vòng đời xu hướng giữa cơ chế cũ với cơ chế mới trên 57 chu kỳ.

| Tập đánh giá | Cơ chế | Sóng phát hiện | Đợt tăng giả | Đổi trạng thái / ngày | Kết thúc sớm giả | Sự kiện bị tách |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| Toàn chuỗi (57 chu kỳ) | Cơ chế cũ | 7/8 | 19 | 3,1 | 2 | 3 |
| Toàn chuỗi (57 chu kỳ) | **Cơ chế mới** | **7/8** | **5** | **1,2** | **1** | **1** |
| Nửa sau (tập kiểm thử) | Cơ chế cũ | 4/4 | 7 | 3,2 | 2 | 2 |
| Nửa sau (tập kiểm thử) | **Cơ chế mới** | **4/4** | **2** | **1,2** | **0** | **0** |

![Biểu đồ so sánh mức độ dao động và sai sót vòng đời xu hướng](../diagrams/fig6_3_lifecycle_comparison.png)

**Hình 6.3:** Biểu đồ so sánh mức độ dao động và sai sót vòng đời xu hướng giữa cơ chế cũ với cơ chế mới.

Kết quả cho thấy cơ chế vòng đời mới giữ nguyên tỷ lệ phát hiện đúng sóng sự kiện (4/4 trên tập kiểm thử), đồng thời giảm mạnh hiện tượng dao động trạng thái (từ 3,2 xuống 1,2 lần/ngày), giảm 71% số đợt tăng giả (7 xuống 2), triệt tiêu hoàn toàn lỗi kết thúc sớm giả và lỗi tách sự kiện (0 so với 2). Khi triển khai trực tuyến trên môi trường vận hành thật, hệ thống tiếp tục bổ sung các lớp bảo vệ làm mượt EMA (0,6), giữ trạng thái tối thiểu (12 giờ / 24 giờ), nghỉ sóng (24 giờ) cùng cổng mềm đa nền tảng giúp các đợt xu hướng đa sóng (như sự kiện *MV SUPERCAR* tại Hình 5.9) chuyển trạng thái mượt mà theo đúng diễn biến thực tế.

### 6.1.5. Đánh giá phân tích bằng LLM

Để kiểm chứng chất lượng tóm tắt và phân loại có cấu trúc của LLM, hệ thống tiến hành đánh giá theo bộ tiêu chí chuẩn trên 13 cặp xu hướng đối chứng từ chuỗi thực nghiệm Valley Carve bằng cách tách bản tóm tắt của LLM thành các câu nhận định độc lập để đối chiếu với bài viết gốc (88 nhận định ở phiên bản prompt cũ và 85 nhận định ở phiên bản prompt mới):

- **Độ tập trung nội dung (*Focus*):** Đạt 99,0% (87/88 nhận định đúng trọng tâm) ở phiên bản cũ và tăng lên **100,0% (85/85)** ở phiên bản mới.
- **Độ bám bằng chứng (*Faithfulness*):** Đạt 87,2% (77/88) ở phiên bản cũ và 86,5% (74/85) ở phiên bản mới (tính cả các nhận định trung lập chưa đủ thông tin kiểm chứng là 90,6%), cho thấy nội dung tóm tắt bám sát các bài viết dẫn chứng, hạn chế tình trạng suy diễn ngoài dữ liệu.
- **Tỷ lệ không lạc đề (*No off-topic*):** Tăng từ 12/13 lên **13/13 (100%)**, khẳng định chiến lược chọn mẫu gần tâm cụm kết hợp kiểm tra mạch chuyện bằng OpenAI Decisions API giúp bản tóm tắt duy trì đúng ngữ cảnh sự kiện.

---

## 6.2. Đánh giá hệ thống phần mềm

### 6.2.1. Kiểm thử tự động

Toàn bộ bộ kiểm thử tự động của hệ thống được thực thi bên trong môi trường Docker cô lập (sử dụng MongoDB, Redis và Kafka dựng tạm riêng biệt, không tác động dữ liệu vận hành thật) kết hợp kiểm tra tĩnh mã nguồn (*lint / typecheck*) và kiểm thử chấp nhận đầu cuối trên trình duyệt Chromium. Bảng 6.4 tổng hợp kết quả kiểm thử trên toàn bộ các phân hệ.

**Bảng 6.4:** Tổng hợp kết quả kiểm thử tự động trong Docker trên toàn hệ thống.

| Phân hệ kiểm thử | Phạm vi kiểm tra | Kết quả |
| :--- | :--- | :--- |
| API Server (Go) | Unit test, race detector, integration với MongoDB & Redis | **809/809 đạt** (0 lỗi, `go vet` & GolangCI đạt) |
| Processor (Unit test) | Tiền xử lý, Valley Carve, Spark parity, khớp chủ đề, vòng đời | **490/490 đạt** (Ruff đạt) |
| Processor (Integration) | Chạy thực tế trên Kafka & MongoDB cô lập (nạp, chống trùng, pipeline) | **38/38 đạt** (hoàn tất trong 131,5 giây) |
| Scraper TikTok | Kiểm thử trích xuất dữ liệu, điều khiển lệnh, xử lý lỗi | **198/198 đạt** (Ruff đạt) |
| Website quản trị (admin-web) | Kiểm thử giao diện & luồng dữ liệu trên 47 file test | **320/320 đạt** (TypeScript, ESLint & build đạt) |
| Website người dùng (user-web) | Kiểm thử giao diện xếp hạng phân tầng & trang chi tiết SSR | **14/14 đạt** (production build đạt) |
| Kiểm thử đầu cuối (Chromium E2E) | Phân trang danh sách, tải chi tiết lười, đồng bộ DTO & namespace | **3/3 đạt** |

### 6.2.2. Hiệu năng vận hành

Hiệu năng thực thi và mức tiêu thụ tài nguyên của hệ thống được kiểm chứng trên hai khía cạnh: tải xử lý đỉnh của tầng Processor và khả năng vận hành liên tục trên môi trường triển khai thật (trendgi.io.vn):

- **Tốc độ xử lý và bộ nhớ tại cửa sổ đỉnh:** Trên container giới hạn 4 nhân CPU và 3 GB RAM, bước gom cụm Valley Carve trên cửa sổ lớn nhất gồm **19.904 bài viết** hoàn tất trong **28,12 giây** với mức tiêu thụ RAM đỉnh **826 MB RSS** (phiên bản tinh chỉnh bước gộp cụm trùng lặp tiếp tục rút gọn xuống còn **16,60 giây** và **668,57 MiB RSS**). Chi phí token LLM cho toàn bộ chuỗi 59 chu kỳ ở mức hợp lý nhờ cơ chế cache kết quả LLM theo nội dung bài viết mẫu (3,01 triệu token đầu vào cho `ANALYZE_TOPICS` và 0,28 triệu token cho `ANALYZE_TRENDS`).
- **Kiểm chứng vận hành trực tuyến và phục hồi sự cố:** Trên môi trường triển khai thực tế (ghi nhận ở Hình 5.1 đến Hình 5.9), hệ thống duy trì ổn định cả 5 nguồn thu thập với hơn 72.000 bài viết thuộc 86 chủ đề hoạt động và 19 xu hướng công khai trên trendgi.io.vn; bộ nhớ đệm Redis Cache-Aside phục vụ tức thời các truy vấn đọc và tự động chuyển sang MongoDB khi kiểm tra ngắt cache. Ngoài ra, quy trình sao lưu nén MongoDB kèm xác thực mã SHA-256 đã được diễn tập thành công trước mỗi đợt phát hành, đảm bảo tính toàn vẹn dữ liệu khi cần khôi phục.
