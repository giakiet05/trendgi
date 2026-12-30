# Chương 5. XÂY DỰNG HỆ THỐNG

## 5.1. Tổ chức dự án

Toàn bộ mã nguồn hệ thống được tổ chức theo mô hình **Monorepo** nhằm thống nhất phiên bản giữa các service, tái sử dụng chung cấu trúc dữ liệu, đồng thời đơn giản hóa quy trình kiểm thử tự động trong Docker. Bảng 5.1 tóm tắt vai trò của các thư mục chính trong kho mã nguồn.

**Bảng 5.1:** Cấu trúc thư mục chính của dự án.

| Thư mục | Công nghệ | Trách nhiệm chính |
| :--- | :--- | :--- |
| `apps/server` | Go, Gin | Tầng điều phối API Server theo kiến trúc Modular Monolith, xác thực OIDC, Redis cache, SSE, sao lưu. |
| `apps/processor` | Python, FastAPI, PySpark | Worker thực thi pipeline xử lý batch 12 bước, Valley Carve, Apache Spark, Finite State Machine, LLM. |
| `apps/scraper` | Python, FastAPI, Playwright | Gói dùng chung `scraper-shared` cùng 5 service scraper độc lập cho Threads, TikTok, YouTube, Facebook, báo chí điện tử. |
| `apps/admin-web` | React, TypeScript, Vite | Website quản trị phục vụ cấu hình nguồn, điều phối pipeline, đọc log thời gian thực, kiểm duyệt xuất bản. |
| `apps/user-web` | Astro SSR, TypeScript | Website người dùng (trendgi.io.vn) hiển thị bảng xếp hạng xu hướng phân tầng, tóm tắt diễn biến, biểu đồ vòng đời. |
| `packages/contracts` | Python, JSON Schema | Định nghĩa dùng chung cấu hình profile embedding cùng định dạng message trao đổi qua Kafka. |
| `packages/modal-apps` | Python, Modal | Hai ứng dụng GPU không máy chủ (*serverless*) phục vụ tạo embedding và OCR hai tầng tiếng Việt. |
| `deploy` | Docker Compose, Shell | Các file cấu hình triển khai `compose.yaml`, `compose.spark.yaml`, `compose.spark-worker.yaml`, kịch bản kiểm tra vận hành. |

Hệ thống được đóng gói hoàn toàn bằng **Docker Compose** để đảm bảo tính nhất quán giữa máy phát triển, môi trường kiểm thử tự động với máy chủ triển khai thực tế:

- **File triển khai chuẩn (`deploy/compose.yaml`):** Khởi chạy toàn bộ stack gồm API Server, 5 service scraper, Processor, Backup Worker, website quản trị, website người dùng cùng hạ tầng dữ liệu (Apache Kafka chế độ KRaft, MongoDB, Redis, MinIO / S3).
- **File mở rộng cụm phân tán (`compose.spark.yaml`, `compose.spark-worker.yaml`):** Cho phép bổ sung Spark Master cùng nhiều Spark Worker trên các máy vật lý khác nhau qua mạng nội bộ hoặc Tailscale mà không thay đổi mã nguồn pipeline.
- **Quản lý cấu hình an toàn:** Toàn bộ API key (OpenAI, Modal, OIDC, rclone) nạp hoàn toàn từ biến môi trường (`.env`), không lưu cứng trong mã nguồn hay ảnh Docker. Bảng 5.2 liệt kê các thành phần môi trường chính đang vận hành.

**Bảng 5.2:** Môi trường và công cụ triển khai chính của hệ thống.

| Thành phần | Phiên bản / Cấu hình chính | Ghi chú triển khai |
| :--- | :--- | :--- |
| Ngôn ngữ API Server và Processor | Go (API Server), Python 3.14 (Scraper, Processor) | Đóng gói ảnh Docker riêng biệt cho từng service |
| Giao diện Web | Node.js LTS, React 19, Vite, Astro SSR | Tách hai container độc lập `admin-web`, `user-web` |
| Hạ tầng dữ liệu | Kafka (KRaft), MongoDB, Redis, MinIO / S3 | Chạy chung mạng nội bộ Docker, không mở cổng DB ra ngoài |
| Xử lý phân tán | Apache Spark 4.2.0 (PySpark Standalone) | Hỗ trợ chạy cụm nhiều máy khi bật `PROCESSOR_CLUSTERING_ENGINE=spark` |
| Hạ tầng AI ngoài | Modal GPU (L4 / A10 / T4), OpenAI API | Modal tự tắt khi rảnh (*scale-to-zero*) sau 120 giây |

---

## 5.2. Hiện thực các thành phần cốt lõi

### 5.2.1. Tầng thu thập dữ liệu

Tầng thu thập (`apps/scraper`) được chia làm hai phần rõ ràng: gói thư viện dùng chung **`scraper-shared`** và **5 service độc lập** tương ứng với 5 nguồn dữ liệu.

Gói `scraper-shared` đảm nhiệm toàn bộ hạ tầng dùng chung gồm máy chủ FastAPI nhận lệnh thu thập, chống gửi trùng theo khóa duy nhất, cơ chế tạm dừng, tiếp tục hoặc hủy tiến trình an toàn theo số phiên bản điều khiển, xuất message vào topic Kafka theo từng nguồn, phát trạng thái hoạt động và tải ảnh đính kèm lên MinIO / S3. Nhờ gom phần khung vào thư viện chung, mỗi nguồn chỉ cần hiện thực riêng phần adapter thu thập đặc thù như tóm tắt tại Bảng 5.3.

**Bảng 5.3:** Đặc thù hiện thực adapter cho 5 nguồn dữ liệu.

| Service scraper | Kỹ thuật thu thập chính | Phạm vi dữ liệu thu thập |
| :--- | :--- | :--- |
| `threads` | HTTP client kết hợp Playwright | Bài đăng công khai từ seed channel, tìm kiếm từ khóa, hình ảnh, bình luận. |
| `tiktok` | Playwright tự động hóa trình duyệt | Video công khai theo kênh hoặc từ khóa, mô tả, chỉ số tương tác, phụ đề (transcript). |
| `youtube` | HTTP client / API công khai | Video từ kênh theo dõi hoặc truy vấn tìm kiếm, tiêu đề, mô tả, lượt xem, bình luận. |
| `facebook` | Playwright trình duyệt không đầu | Bài viết công khai từ các trang cộng đồng, tin tức cấu hình sẵn, hình ảnh đính kèm. |
| `news` | Trình phân tích RSS kết hợp bóc tách HTML | Tin bài từ danh sách nguồn RSS báo chí điện tử Việt Nam (không dùng truy vấn từ khóa). |

### 5.2.2. Tầng xử lý dữ liệu

Tầng xử lý (`apps/processor`) hiện thực toàn bộ pipeline 12 bước đã thiết kế ở Chương 4 dưới dạng một worker FastAPI nhận lệnh chạy từng bước. Mã nguồn tách rõ 4 phân hệ: `worker` (nhận lệnh, báo cáo tiến độ, quản lý hủy tác vụ), `preprocessing` (đọc Kafka theo khoảng offset cố định, kiểm tra định dạng, gọi OCR, chuẩn hóa văn bản tiếng Việt), `processing` (tạo embedding, gom cụm cục bộ và phân tán trên Spark, khớp chủ đề, phát hiện đột biến và quản lý vòng đời), `analysis` (tích hợp OpenAI Decisions API và Responses API).

Ba điểm nhấn kỹ thuật trong quá trình hiện thực gồm:

- **Tách riêng dịch vụ GPU không máy chủ trên Modal (`packages/modal-apps`):** Do máy chủ triển khai không gắn GPU rời, hai tác vụ nặng nhất là tạo embedding (intfloat/multilingual-e5-large-instruct kèm instruction prompt tiếng Việt) và OCR hai tầng (PaddleOCR trên CPU kết hợp VietOCR trên GPU) được đóng gói lên nền tảng Modal. Mỗi container tự động chọn GPU khả dụng (L4, A10, T4), lưu sẵn trọng số trên bộ nhớ đệm của Modal và tự tắt sau 120 giây không có yêu cầu nhằm tối ưu chi phí vận hành.
- **Chế độ gom cụm linh hoạt cục bộ / Apache Spark:** Ở chế độ mặc định (tự động hoặc cục bộ), Valley Carve tận dụng phép nhân ma trận khối của NumPy/SciPy cùng hàm tăng tốc Numba JIT cho bước dựng đồ thị SNN, Louvain (Modularity) và Louvain (CPM), xử lý gần 20.000 bài viết trong dưới 30 giây trên một container 4 CPU. Khi chuyển sang chế độ Spark, phân hệ gom cụm chia nhỏ danh sách dải mã bài viết (tác vụ dưới 10 KiB) để các Executor tự đọc song song từ MongoDB, dựng đồ thị SNN và chẻ cụm Louvain (CPM) song song, sau đó hợp nhất tại Driver cho kết quả khớp tuyệt đối với bản cục bộ.
- **Tối ưu gọi OpenAI API:** Lớp `analysis` hỗ trợ chạy đồng thời nhiều yêu cầu, dùng Decisions API cho các tác vụ phân loại cần xác suất (độ gắn kết cụm, phạm vi, lĩnh vực, kiểm tra lệch chủ đề), dùng Responses API với *Structured Outputs* JSON cho phần sinh tiêu đề, tóm tắt, cảm xúc, mức rủi ro, đồng thời lưu cache kết quả LLM theo nội dung bài viết mẫu để tránh gọi lặp lại khi cụm chủ đề chưa đổi đáng kể.

### 5.2.3. Tầng điều phối (API Server)

Tầng điều phối (`apps/server`) được hiện thực bằng ngôn ngữ Go cùng framework Gin theo kiến trúc **Modular Monolith**, tách độc lập các gói nghiệp vụ thu thập, điều phối pipeline, phân tích, xuất bản, xác thực, sự kiện SSE, bộ nhớ đệm và sao lưu. Các cơ chế đảm bảo độ tin cậy vận hành gồm:

- **Điều phối pipeline theo checkpoint:** API Server quản lý trạng thái chu kỳ trong MongoDB kèm chỉ mục duy nhất từng phần (*partial unique index*) để đảm bảo tại một thời điểm chỉ có tối đa một chu kỳ chạy. Trước khi gửi bước mới sang Processor, API Server ghi nhận lượt thử rồi theo dõi định kỳ và cập nhật tiến độ xuống MongoDB.
- **Bảo mật, phân quyền và nhất quán ghi:** Middleware xác thực áp đặt tập trung tại API Server, hỗ trợ đăng nhập OIDC bằng cookie phiên (kèm kiểm tra nguồn gốc *Origin* với mọi thao tác ghi để chống CSRF) cùng xác thực Bearer token cho tác vụ tự động. Mọi thao tác cập nhật cấu hình hoặc điều khiển lượt chạy đều kiểm tra phiên bản sửa đổi để chặn ghi đè đồng thời.
- **Tăng tốc truy vấn và cập nhật thời gian thực:** Hệ thống triển khai mẫu Redis Cache-Aside cho các truy vấn đọc danh sách xu hướng, chủ đề và cấu hình xuất bản; chủ động xóa cache khi có thao tác ghi hoặc kết thúc pipeline, tự động chuyển sang đọc trực tiếp MongoDB nếu Redis tạm gián đoạn. Song song đó, kênh SSE đẩy thông báo thay đổi trạng thái theo thời gian thực tới website quản trị.
- **Sao lưu và khôi phục dữ liệu:** Quy trình sao lưu kết hợp `mongodump` xuất nén dữ liệu, tính mã kiểm tra SHA-256, đồng bộ bản sao lưu cùng file media từ MinIO lên Google Drive qua `rclone`. Thao tác khôi phục yêu cầu xác nhận tường minh và tự động từ chối nếu đang có chu kỳ pipeline hoạt động.

---

## 5.3. Giao diện ứng dụng

### 5.3.1. Giao diện quản trị

Website quản trị (`apps/admin-web`) được xây dựng bằng React, TypeScript cùng Vite, giao tiếp với API Server qua nhóm `/api/v1/admin/*` và duy trì kết nối SSE để tự làm mới số liệu, trạng thái chạy, nhật ký mà không cần tải lại trang. Thanh điều hướng bên trái tổ chức gọn thành bốn phân khu: **Analysis**, **Collection**, **Processing** và **System** (cài đặt, phân quyền, sao lưu và thông báo).

Hình 5.1 minh họa màn hình **Thống kê tổng quan (Insights)** trên môi trường vận hành thực tế, hiển thị số chủ đề đang hoạt động (86), tổng bài viết thuộc chủ đề (72.081), số đợt xu hướng (52), xu hướng đang tăng (3), danh sách chủ đề lớn nhất, phân bố bài viết theo đủ 5 nguồn (Threads, TikTok, YouTube, News, Facebook) cùng biểu đồ bài viết mỗi ngày.

![Giao diện thống kê tổng quan trên website quản trị](../screenshots/fig5_1_admin_overview.png)

**Hình 5.1:** Giao diện thống kê tổng quan trên website quản trị.

Hình 5.2 thể hiện màn hình **Chi tiết xu hướng** (ví dụ sự kiện *"MV SUPERCAR của Sơn Tùng M-TP"*), hiển thị trạng thái vòng đời (Rising), lĩnh vực (Entertainment), chỉ số sóng (Wave 2), đoạn tóm tắt diễn biến mới nhất do LLM tổng hợp cùng dòng thời gian các mốc chuyển trạng thái (Rising, Stable, Falling) giúp quản trị viên rà soát toàn bộ mạch sự kiện trước khi kiểm duyệt.

![Giao diện chi tiết xu hướng và dòng thời gian diễn biến trên website quản trị](../screenshots/fig5_2_admin_trend_detail.png)

**Hình 5.2:** Giao diện chi tiết xu hướng và dòng thời gian diễn biến trên website quản trị.

Hình 5.3 trình bày màn hình **Quản lý bộ cào dữ liệu (Scrapers)** cho cả 5 nguồn độc lập, hiển thị trạng thái kết nối từng service (Online), phiên bản cấu hình (rev), trạng thái lượt chạy gần nhất, số lượng bài viết xác nhận, số mục tiêu thành công/thất bại cùng lịch chạy kế tiếp.

![Giao diện quản lý bộ cào dữ liệu 5 nguồn trên website quản trị](../screenshots/fig5_3_admin_scrapers.png)

**Hình 5.3:** Giao diện quản lý bộ cào dữ liệu 5 nguồn trên website quản trị.

Hình 5.4 minh họa màn hình **Chi tiết lượt chạy pipeline**, trực quan hóa toàn bộ 12 bước xử lý theo checkpoint chia thành ba hàng (4 bước *Preprocessing*, 4 bước *Documents -> clusters*, 4 bước *Topics & trends*) kèm thời gian chạy từng bước cùng bộ đếm đầu ra (7.576 bản ghi Kafka đã chốt, 47.122 bài đã gom cụm thành 68 cụm, 4 xu hướng mới được tạo).

![Giao diện chi tiết lượt chạy pipeline 12 bước trên website quản trị](../screenshots/fig5_4_admin_pipeline_run.png)

**Hình 5.4:** Giao diện chi tiết lượt chạy pipeline 12 bước trên website quản trị.

Hình 5.5 thể hiện màn hình **Quản lý trang công khai (Public site)**, phân nhóm rõ các xu hướng *Pending review*, *Live on site* (19), *Hidden by admin* và *In public archive* (34), kèm khung xem trước trực tiếp (*Preview on the public site*) cho xu hướng hạng #1 *"MV SUPERCAR của Sơn Tùng M-TP"* để quản trị viên duyệt hoặc ẩn kịp thời.

![Giao diện quản lý trang công khai và kiểm duyệt xuất bản](../screenshots/fig5_5_admin_publication.png)

**Hình 5.5:** Giao diện quản lý trang công khai và kiểm duyệt xuất bản.

Hình 5.6 minh họa màn hình **Cấu hình thuật toán xử lý**, cho phép quản trị viên chuyển đổi linh hoạt giữa hai phương pháp gom cụm (Valley Carve hoặc HDBSCAN), điều chỉnh kích thước cửa sổ thời gian (168 giờ), seed cùng các tham số hai tầng của Valley Carve mà không cần sửa mã nguồn.

![Giao diện cấu hình tham số thuật toán gom cụm trên website quản trị](../screenshots/fig5_6_admin_config.png)

**Hình 5.6:** Giao diện cấu hình tham số thuật toán gom cụm trên website quản trị.

### 5.3.2. Giao diện người dùng

Website người dùng (`apps/user-web`, triển khai tại tên miền trendgi.io.vn) được xây dựng bằng Astro theo cơ chế kết xuất phía máy chủ (SSR) nhằm rút ngắn thời gian tải trang đầu tiên và tối ưu SEO. Website chỉ đọc dữ liệu đã kiểm duyệt qua API công khai `/api/public/v1/*`, hoàn toàn tách biệt với dữ liệu vận hành nội bộ.

Hình 5.7 trình bày **Trang chủ website người dùng**, gồm thanh lọc nhanh theo lĩnh vực (*Thời sự*, *Drama*, *Kinh tế – Tài chính*, *Công nghệ*, *Giải trí*, *Thể thao*, *Đời sống – Sức khỏe*), bốn thẻ chỉ số tổng quan trong ngày cùng **Bảng xếp hạng xu hướng** áp dụng cơ chế xếp hạng phân tầng minh bạch theo trạng thái vòng đời (*Đang lên*, *Ổn định*, *Hạ nhiệt*), độ phủ đa nền tảng (5/5), lượng bài viết 24 giờ cùng tổng tương tác.

![Trang chủ website người dùng trendgi.io.vn hiển thị bảng xếp hạng xu hướng](../screenshots/fig5_7_user_home.png)

**Hình 5.7:** Trang chủ website người dùng trendgi.io.vn hiển thị bảng xếp hạng xu hướng.

Khi độc giả chọn một mục trong bảng xếp hạng, Hình 5.8 hiển thị **Trang chi tiết xu hướng** (ví dụ *"MV SUPERCAR của Sơn Tùng M-TP"*), cung cấp thứ hạng (#1), số sóng (Đợt 2), độ phủ nền tảng (5/5), tổng bài viết (873), lượt tương tác (1,1 triệu), phân bố sắc thái cảm xúc, mức độ rủi ro, phần tóm tắt *"Chuyện gì đang xảy ra?"* cùng các điểm diễn biến chính.

![Trang chi tiết xu hướng trên website người dùng](../screenshots/fig5_8_user_trend_detail.png)

**Hình 5.8:** Trang chi tiết xu hướng trên website người dùng.

Phía dưới trang chi tiết, Hình 5.9 trình bày **Khối gợi ý truyền thông** cùng **Biểu đồ vòng đời xu hướng**, trực quan hóa tỷ trọng bài viết 24 giờ so với mức nền (1,88%) qua từng giai đoạn *Mới nổi*, *Đang lên*, *Ổn định*, *Hạ nhiệt* theo trục thời gian, giúp độc giả và nhân sự truyền thông theo dõi trọn vẹn diễn biến đa sóng của sự kiện.

![Khối gợi ý truyền thông và biểu đồ vòng đời xu hướng trên website người dùng](../screenshots/fig5_9_user_trend_chart.png)

**Hình 5.9:** Khối gợi ý truyền thông và biểu đồ vòng đời xu hướng trên website người dùng.
