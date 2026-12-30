# Chương 3. PHÂN TÍCH THIẾT KẾ HỆ THỐNG

## 3.1. Đặc tả yêu cầu

### 3.1.1. Yêu cầu chức năng

Bảng 3.1 tổng hợp 12 nhóm yêu cầu chức năng cốt lõi tương ứng với các phân hệ nghiệp vụ của hệ thống.

**Bảng 3.1:** Tổng hợp các yêu cầu chức năng của hệ thống.

| Mã | Nhóm chức năng | Mô tả yêu cầu |
| :--- | :--- | :--- |
| FR-01 | Quản lý nguồn thu thập | Cấu hình danh sách seed channel, từ khóa, lịch chạy cùng tham số vận hành riêng cho 5 nguồn: Threads, TikTok, YouTube, Facebook công khai, báo chí điện tử (qua nguồn tin RSS). |
| FR-02 | Thực thi thu thập dữ liệu | Kích hoạt thu thập theo lịch hoặc thủ công có chống gửi trùng; hỗ trợ tạm dừng, tiếp tục, hủy tiến trình; ghi nhận tình trạng hoạt động của từng nguồn. |
| FR-03 | Nạp và tiền xử lý dữ liệu | Nạp bản ghi thô từ Kafka theo biên offset cố định, kiểm tra định dạng dữ liệu, giữ nguyên bản ghi gốc; hỗ trợ OCR ảnh, chuẩn hóa văn bản tiếng Việt, gắn cờ nhiễu. |
| FR-04 | Embedding và gom cụm chủ đề | Tạo embedding (tái sử dụng khi văn bản chưa đổi), gom cụm chủ đề không cần định trước số cụm với hai chế độ HDBSCAN hoặc Valley Carve, trích từ khóa bằng c-TF-IDF. |
| FR-05 | Khớp chủ đề và vòng đời | Liên kết cụm chủ đề liên chu kỳ theo bài viết chung, phát hiện đột biến bằng Z-score theo khung giờ kết hợp cổng sự kiện kéo dài, cập nhật trạng thái vòng đời xu hướng đa sóng. |
| FR-06 | Phân tích nội dung bằng LLM | Chọn bài viết đại diện cùng bình luận tiêu biểu để LLM phân loại phạm vi, tóm tắt diễn biến, đánh giá cảm xúc, mức rủi ro theo JSON schema; kiểm tra hợp lệ trước khi lưu. |
| FR-07 | Điều phối pipeline và backtest | Điều phối từng bước xử lý theo checkpoint, hỗ trợ tạm dừng ở ranh giới bước, thử lại trên biên dữ liệu đã chốt; hỗ trợ chạy chuỗi backtest cô lập theo không gian tên (`namespace`). |
| FR-08 | Giám sát tiến trình và nhật ký | Theo dõi trạng thái chạy, bộ đếm từng bước xử lý, tình trạng sức khỏe từng nguồn và xem log thời gian thực qua SSE. |
| FR-09 | Kiểm duyệt và xuất bản | Cho phép quản trị viên sửa tiêu đề, khóa tên, bác bỏ xu hướng nhiễu, cấu hình điều kiện xuất bản hiển thị lên website người dùng. |
| FR-10 | Xác thực và phân quyền | Hỗ trợ đăng nhập OIDC qua phiên cookie hoặc Bearer token cho tác vụ tự động; phân quyền rõ giữa vai trò quản trị viên với người xem. |
| FR-11 | Sao lưu và khôi phục | Sao lưu nén MongoDB cùng file media có mã kiểm tra SHA-256 lên kho lưu trữ ngoài (Google Drive qua rclone); hỗ trợ khôi phục có xác nhận tường minh. |
| FR-12 | Tra cứu công khai | Cung cấp website người dùng trendgi.io.vn hiển thị danh sách xu hướng xếp hạng phân tầng, lọc theo nền tảng, trạng thái, xem trang chi tiết kèm bài viết gốc dẫn chứng. |

### 3.1.2. Yêu cầu phi chức năng

Bảng 3.2 trình bày 7 yêu cầu phi chức năng bảo đảm độ tin cậy và khả năng vận hành của hệ thống.

**Bảng 3.2:** Các yêu cầu phi chức năng của hệ thống.

| Mã | Tiêu chí | Yêu cầu cụ thể |
| :--- | :--- | :--- |
| NFR-01 | Cô lập lỗi theo nguồn | Sự cố chặn truy cập, quá tải hoặc mất kết nối ở một nguồn không làm gián đoạn quá trình thu thập ở các nguồn còn lại hay xóa dữ liệu đã lưu. |
| NFR-02 | Tính lặp lại, toàn vẹn | Chạy lại một chu kỳ trên cùng dải offset Kafka không sinh bản ghi trùng lặp; mọi thay đổi cấu hình kiểm soát xung đột bằng số phiên bản `revision`. |
| NFR-03 | Hiệu năng truy vấn | Các API danh sách hỗ trợ lọc, sắp xếp, phân trang trực tiếp tại MongoDB, kết hợp Redis cache để giảm độ trễ đọc và tự fallback khi cache gián đoạn. |
| NFR-04 | Khả năng mở rộng xử lý | Hỗ trợ chuyển đổi giữa chế độ gom cụm cục bộ với chế độ phân tán trên cụm Apache Spark mà vẫn giữ kết quả gom cụm nhất quán. |
| NFR-05 | Bảo mật, phân quyền | Tách biệt API quản trị với API công khai; kiểm tra nguồn gốc *Origin* với thao tác ghi theo phiên; toàn bộ API key nạp từ biến môi trường. |
| NFR-06 | Quan sát, truy vết lỗi | Mọi service xuất log có cấu trúc dạng JSON kèm mốc thời gian UTC, cấp độ log, mã lượt chạy để phục vụ chẩn đoán sự cố. |
| NFR-07 | Khả năng tự triển khai | Toàn bộ thành phần đóng gói bằng Docker Compose, dễ khởi chạy trên máy chủ riêng, hỗ trợ chạy bộ kiểm thử tự động trong container độc lập. |

### 3.1.3. Quy tắc nghiệp vụ

Hệ thống tuân thủ 5 quy tắc nghiệp vụ xuyên suốt từ tầng lưu trữ đến tầng hiển thị:

1. **Tách bạch chủ đề với xu hướng:** Một cụm bài viết sau bước gom cụm chỉ là *chủ đề (Topic)*. Chủ đề chỉ trở thành *xu hướng (Trend)* khi thỏa mãn bằng chứng tăng trưởng đột biến hoặc duy trì sự chú ý kéo dài, đủ độ phủ kênh độc lập.
2. **Phân biệt dữ liệu thiếu (`null`) với giá trị 0:** Các chỉ số tương tác hoặc thời điểm đăng bài không thu thập được phải lưu là `null` để thể hiện chưa quan sát được, không gán thành 0 hay thay bằng thời điểm thu thập dữ liệu.
3. **Bảo toàn dữ liệu thu thập thô:** Dữ liệu quan sát ban đầu từ các nền tảng được lưu độc lập, không bị ghi đè hay xóa bởi quy tắc lọc nhiễu, giới hạn độ tuổi bài viết hay thay đổi phiên bản tiền xử lý.
4. **Tách biệt gợi ý LLM với quyết định con người:** Kết quả phân loại, đặt tên, tóm tắt do LLM sinh ra luôn lưu kèm nguồn gốc (*provenance*). Khi quản trị viên chỉnh sửa tiêu đề, khóa tên hoặc bác bỏ xu hướng, quyết định thủ công được ưu tiên cao hơn gợi ý tự động.
5. **Xếp hạng phân tầng minh bạch trên website người dùng:** Thay vì dùng một điểm số tổng hợp cảm tính khó giải thích, website người dùng sắp xếp xu hướng theo ba tầng tiêu chí rõ ràng: trạng thái vòng đời (`RISING`, `STABLE` xếp trên `FALLING`, `CANDIDATE`, `ENDED`), độ phủ đa nền tảng ($\ge 2$ nền tảng xếp trên đơn nền tảng), cuối cùng là số lượng bài viết cùng tổng tương tác.

---

## 3.2. Mô hình hóa Use Case

### 3.2.1. Danh sách actor

Bảng 3.3 tóm tắt 4 actor chính của hệ thống.

**Bảng 3.3:** Danh sách actor của hệ thống.

| Actor | Loại | Vai trò chính |
| :--- | :--- | :--- |
| Độc giả (Public Reader) | Người dùng | Truy cập website người dùng trendgi.io.vn để xem danh sách xu hướng, lọc theo nền tảng, đọc tóm tắt diễn biến, xem bài viết dẫn chứng, gửi phản hồi. |
| Quản trị viên (Admin) | Người dùng | Đăng nhập website quản trị để cấu hình nguồn thu thập, tham số pipeline, chạy thủ công, theo dõi tiến trình, kiểm duyệt xuất bản, sao lưu dữ liệu. |
| Bộ lập lịch (Scheduler) | Hệ thống | Tự động kích hoạt các lượt thu thập dữ liệu theo từng nguồn, kích hoạt chu kỳ chạy pipeline xử lý theo lịch cấu hình sẵn. |
| Dịch vụ AI ngoài | Hệ thống ngoài | Cung cấp các API tạo embedding, trích xuất văn bản ảnh OCR, phân tích nội dung có cấu trúc bằng LLM. |

### 3.2.2. Sơ đồ Use Case

Hình 3.1 thể hiện sơ đồ Use Case tổng quát mô tả phạm vi tương tác của 4 actor với các nhóm chức năng chính trong hệ thống.

![Sơ đồ Use Case tổng quát của hệ thống](../diagrams/fig3_1_use_case.png)

**Hình 3.1:** Sơ đồ Use Case tổng quát của hệ thống.

Bảng 3.4 liệt kê danh sách 10 Use Case chính cùng mối liên hệ truy vết tới các nhóm yêu cầu chức năng ở Mục 3.1.1.

**Bảng 3.4:** Danh sách Use Case chính và ma trận truy vết yêu cầu chức năng.

| Mã UC | Tên Use Case | Actor chính | Yêu cầu liên quan |
| :--- | :--- | :--- | :--- |
| UC-01 | Thu thập dữ liệu đa nguồn | Bộ lập lịch, Quản trị viên | FR-02 |
| UC-02 | Thực thi pipeline xử lý và phát hiện xu hướng | Bộ lập lịch, Quản trị viên | FR-03, FR-04, FR-05, FR-07 |
| UC-03 | Phân tích chủ đề và xu hướng bằng LLM | Hệ thống, Dịch vụ AI ngoài | FR-06 |
| UC-04 | Tra cứu và lọc xu hướng công khai | Độc giả | FR-12 |
| UC-05 | Kiểm duyệt và cấu hình xuất bản | Quản trị viên | FR-09, FR-10 |
| UC-06 | Sao lưu và khôi phục dữ liệu | Quản trị viên | FR-10, FR-11 |
| UC-07 | Quản lý seed channel và từ khóa | Quản trị viên | FR-01, FR-10 |
| UC-08 | Cấu hình tham số và lịch chạy pipeline | Quản trị viên | FR-07, FR-10 |
| UC-09 | Theo dõi tiến trình và nhật ký | Quản trị viên | FR-08, FR-10 |
| UC-10 | Chạy backtest trên tập dữ liệu lịch sử | Quản trị viên | FR-04, FR-05, FR-07 |

### 3.2.3. Đặc tả Use Case chính

Phần này trình bày đặc tả chi tiết 9 Use Case trọng tâm đại diện cho các luồng nghiệp vụ chính của hệ thống từ Bảng 3.5 đến Bảng 3.13.

**Bảng 3.5:** Đặc tả Use Case UC-01 — Thu thập dữ liệu đa nguồn.

| Thuộc tính | Nội dung |
| :--- | :--- |
| **Mã, Tên UC** | UC-01: Thu thập dữ liệu đa nguồn |
| **Actor** | Bộ lập lịch, Quản trị viên |
| **Mô tả** | Kích hoạt tiến trình thu thập bài viết công khai từ một hoặc nhiều nguồn đã cấu hình rồi đưa dữ liệu thô vào hàng đợi xử lý. |
| **Tiền điều kiện** | Nguồn dữ liệu đã được bật cấu hình với danh sách seed channel hoặc từ khóa hợp lệ; không có lượt thu thập nào khác đang chạy trên cùng nguồn đó. |
| **Luồng sự kiện chính** | 1. Bộ lập lịch hoặc Quản trị viên gửi yêu cầu bắt đầu lượt thu thập cho một nguồn cụ thể.<br>2. Hệ thống kiểm tra hợp lệ, chống gửi trùng yêu cầu, ghi nhận lượt thu thập mới rồi điều phối bộ thu thập tương ứng thực thi.<br>3. Bộ thu thập lấy bài viết công khai kèm hình ảnh (nếu có), chuẩn hóa dữ liệu thô rồi đẩy vào hệ thống đệm dữ liệu.<br>4. Hệ thống liên tục cập nhật số lượng bài viết đã thu thập thành công.<br>5. Khi hoàn tất, hệ thống ghi nhận kết quả cùng trạng thái hoạt động mới nhất của nguồn. |
| **Luồng ngoại lệ** | - Nguồn bị chặn truy cập hoặc giới hạn tốc độ: hệ thống ghi nhận nguyên nhân lỗi, giữ nguyên các bài viết đã thu thập trước đó, đánh dấu nguồn ở trạng thái suy giảm hoặc ngừng hoạt động.<br>- Bộ thu thập bị gián đoạn đột ngột: hệ thống ghi nhận trạng thái không xác định thay vì báo thành công. |
| **Hậu điều kiện** | Dữ liệu thô hợp lệ sẵn sàng cho chu kỳ xử lý kế tiếp; lịch sử thu thập được lưu lại đầy đủ. |

**Bảng 3.6:** Đặc tả Use Case UC-02 — Thực thi pipeline xử lý và phát hiện xu hướng.

| Thuộc tính | Nội dung |
| :--- | :--- |
| **Mã, Tên UC** | UC-02: Thực thi pipeline xử lý và phát hiện xu hướng |
| **Actor** | Bộ lập lịch, Quản trị viên, Dịch vụ AI ngoài |
| **Mô tả** | Thực thi chu kỳ xử lý batch gồm hai giai đoạn Tiền xử lý và Phân tích để chuyển đổi dữ liệu thô thành danh sách chủ đề cùng xu hướng có vòng đời. |
| **Tiền điều kiện** | Không có chu kỳ xử lý nào khác đang chạy; bộ tham số thuật toán hiện hành hợp lệ. |
| **Luồng sự kiện chính** | 1. Bộ lập lịch hoặc Quản trị viên yêu cầu bắt đầu một chu kỳ xử lý mới.<br>2. Hệ thống tạo hồ sơ lượt chạy, cố định bản chụp tham số cấu hình cho toàn bộ chu kỳ.<br>3. Ở giai đoạn Tiền xử lý, hệ thống chốt phạm vi dữ liệu đầu vào, lưu bản ghi gốc, trích văn bản ảnh OCR nếu bật, chuẩn hóa văn bản tiếng Việt.<br>4. Ở giai đoạn Phân tích, hệ thống lọc bài viết hợp lệ, tính vector ngữ nghĩa, gom cụm chủ đề, liên kết chủ đề với chu kỳ trước, phát hiện đột biến, cập nhật trạng thái vòng đời xu hướng.<br>5. Khi hoàn tất, hệ thống làm mới dữ liệu hiển thị, thông báo kết quả tới website quản trị. |
| **Luồng ngoại lệ** | - Quản trị viên chọn Tạm dừng: hệ thống dừng ở ranh giới bước kế tiếp, cho phép tiếp tục phần còn lại sau đó.<br>- Một bước thất bại do lỗi mạng hoặc dịch vụ AI: hệ thống ghi nhận lỗi tại bước đó, cho phép thử lại trên cùng phạm vi dữ liệu đã chốt mà không làm trùng bản ghi. |
| **Hậu điều kiện** | Chủ đề, xu hướng cùng lịch sử diễn biến của chu kỳ mới được lưu bền vững. |

**Bảng 3.7:** Đặc tả Use Case UC-03 — Phân tích chủ đề và xu hướng bằng LLM.

| Thuộc tính | Nội dung |
| :--- | :--- |
| **Mã, Tên UC** | UC-03: Phân tích chủ đề và xu hướng bằng LLM |
| **Actor** | Hệ thống, Dịch vụ AI ngoài |
| **Mô tả** | Sử dụng LLM trên tập mẫu bài viết đại diện để phân loại phạm vi, đặt tên, tóm tắt diễn biến, đánh giá sắc thái cảm xúc, mức độ rủi ro. |
| **Tiền điều kiện** | Chế độ phân tích LLM được bật trong cấu hình; khóa truy cập dịch vụ AI ngoài hợp lệ. |
| **Luồng sự kiện chính** | 1. Hệ thống chọn lọc các bài viết đại diện tiêu biểu của cụm chủ đề kèm bình luận nổi bật đã ẩn danh.<br>2. Hệ thống kiểm tra kết quả phân tích đã lưu; nếu nội dung cụm chưa thay đổi đáng kể thì tái sử dụng kết quả cũ.<br>3. Với cụm mới hoặc có diễn biến mới, hệ thống gửi yêu cầu phân tích theo cấu trúc JSON cố định tới dịch vụ AI ngoài.<br>4. Hệ thống kiểm tra tính hợp lệ của dữ liệu trả về rồi lưu kết quả kèm thông tin nguồn gốc mô hình. |
| **Luồng ngoại lệ** | - Dịch vụ AI ngoài lỗi kết nối hoặc trả dữ liệu sai định dạng sau số lần thử lại giới hạn: hệ thống đánh dấu phân tích tạm chưa khả dụng, tiếp tục hoàn tất các bước còn lại của chu kỳ. |
| **Hậu điều kiện** | Chủ đề và xu hướng được bổ sung tiêu đề, tóm tắt, cảm xúc, mức rủi ro có thể kiểm chứng. |

**Bảng 3.8:** Đặc tả Use Case UC-04 — Tra cứu và lọc xu hướng công khai.

| Thuộc tính | Nội dung |
| :--- | :--- |
| **Mã, Tên UC** | UC-04: Tra cứu và lọc xu hướng công khai |
| **Actor** | Độc giả |
| **Mô tả** | Xem danh sách xu hướng đã xuất bản trên website người dùng trendgi.io.vn, lọc theo điều kiện, xem chi tiết diễn biến. |
| **Tiền điều kiện** | Website người dùng đang hoạt động; hệ thống đã có xu hướng đủ điều kiện xuất bản. |
| **Luồng sự kiện chính** | 1. Độc giả truy cập trang chủ hoặc trang danh mục trên website người dùng trendgi.io.vn.<br>2. Hệ thống truy xuất danh sách xu hướng đã xuất bản, sắp xếp theo cơ chế xếp hạng phân tầng.<br>3. Độc giả lọc danh sách theo nền tảng nguồn hoặc trạng thái vòng đời.<br>4. Độc giả chọn một xu hướng để xem trang chi tiết gồm tóm tắt diễn biến, phân bố đa nền tảng, các bài viết gốc dẫn chứng. |
| **Luồng ngoại lệ** | - Điều kiện lọc không hợp lệ: hệ thống thông báo lỗi rõ ràng, giữ nguyên trang hiện tại.<br>- Không có xu hướng phù hợp bộ lọc: hệ thống hiển thị trạng thái danh sách trống kèm gợi ý bỏ lọc. |
| **Hậu điều kiện** | Độc giả nắm bắt được thông tin xu hướng chính xác theo đúng dữ liệu đã kiểm duyệt xuất bản. |

**Bảng 3.9:** Đặc tả Use Case UC-05 — Kiểm duyệt và cấu hình xuất bản.

| Thuộc tính | Nội dung |
| :--- | :--- |
| **Mã, Tên UC** | UC-05: Kiểm duyệt và cấu hình xuất bản |
| **Actor** | Quản trị viên |
| **Mô tả** | Điều chỉnh tiêu đề, khóa tên, bác bỏ xu hướng nhiễu hoặc phê duyệt hiển thị trên website người dùng. |
| **Tiền điều kiện** | Quản trị viên đã đăng nhập vào website quản trị với quyền chỉnh sửa. |
| **Luồng sự kiện chính** | 1. Quản trị viên mở danh sách chủ đề hoặc xu hướng trên website quản trị.<br>2. Quản trị viên thực hiện sửa tiêu đề, khóa tên, đánh dấu bác bỏ hoặc bật/tắt trạng thái xuất bản công khai.<br>3. Hệ thống kiểm tra quyền truy cập, ghi nhận lịch sử thao tác kiểm duyệt, áp dụng thay đổi ngay lập tức.<br>4. Hệ thống cập nhật lại dữ liệu hiển thị trên cả website quản trị lẫn website người dùng. |
| **Luồng ngoại lệ** | - Phiên đăng nhập hết hạn hoặc tài khoản chỉ có quyền xem: hệ thống từ chối thao tác, yêu cầu đăng nhập lại.<br>- Có quản trị viên khác vừa chỉnh sửa cùng đối tượng: hệ thống cảnh báo xung đột phiên bản, yêu cầu tải lại dữ liệu mới nhất. |
| **Hậu điều kiện** | Quyết định kiểm duyệt có hiệu lực ngay, được ưu tiên bảo toàn qua các chu kỳ chạy LLM kế tiếp. |

**Bảng 3.10:** Đặc tả Use Case UC-06 — Sao lưu và khôi phục dữ liệu.

| Thuộc tính | Nội dung |
| :--- | :--- |
| **Mã, Tên UC** | UC-06: Sao lưu và khôi phục dữ liệu |
| **Actor** | Quản trị viên |
| **Mô tả** | Tạo bản sao lưu nén toàn bộ cơ sở dữ liệu cùng file media lên kho lưu trữ ngoài, hỗ trợ khôi phục dữ liệu khi xảy ra sự cố. |
| **Tiền điều kiện** | Service sao lưu đang hoạt động; kết nối tới kho lưu trữ ngoài đã được cấu hình hợp lệ. |
| **Luồng sự kiện chính** | 1. Quản trị viên cấu hình lịch sao lưu định kỳ hoặc kích hoạt sao lưu thủ công trên website quản trị.<br>2. Hệ thống thực hiện xuất nén cơ sở dữ liệu, tạo mã kiểm tra toàn vẹn, đồng bộ bản sao lưu cùng file media lên kho lưu trữ ngoài.<br>3. Khi cần khôi phục, Quản trị viên chọn một bản sao lưu cụ thể kèm xác nhận tường minh.<br>4. Hệ thống xác thực mã kiểm tra toàn vẹn của file nén rồi khôi phục dữ liệu vào môi trường đích. |
| **Luồng ngoại lệ** | - Hệ thống đang chạy một chu kỳ pipeline khi nhận lệnh khôi phục: hệ thống từ chối thao tác để tránh hỏng dữ liệu.<br>- Bản sao lưu không khớp mã kiểm tra toàn vẹn: hệ thống hủy khôi phục, ghi log cảnh báo. |
| **Hậu điều kiện** | Dữ liệu hệ thống được sao lưu an toàn hoặc khôi phục nguyên vẹn. |

**Bảng 3.11:** Đặc tả Use Case UC-07 — Quản lý seed channel và từ khóa.

| Thuộc tính | Nội dung |
| :--- | :--- |
| **Mã, Tên UC** | UC-07: Quản lý seed channel và từ khóa |
| **Actor** | Quản trị viên |
| **Mô tả** | Thêm, sửa, bật/tắt hoặc xóa danh sách seed channel, từ khóa, lịch chạy riêng cho từng nguồn dữ liệu. |
| **Tiền điều kiện** | Quản trị viên đã đăng nhập vào website quản trị với quyền chỉnh sửa. |
| **Luồng sự kiện chính** | 1. Quản trị viên mở màn hình cấu hình của một nguồn dữ liệu trên website quản trị.<br>2. Quản trị viên thêm mới hoặc chỉnh sửa seed channel, từ khóa, giới hạn tần suất, lịch thu thập.<br>3. Hệ thống kiểm tra tính hợp lệ của dữ liệu đầu vào, kiểm soát xung đột phiên bản rồi lưu cấu hình mới.<br>4. Hệ thống thông báo cập nhật thành công; các lượt thu thập tiếp theo tự động áp dụng cấu hình này. |
| **Luồng ngoại lệ** | - Định dạng đường dẫn kênh sai hoặc từ khóa bị trùng: hệ thống từ chối lưu, hiển thị chi tiết trường lỗi.<br>- Xung đột chỉnh sửa đồng thời: hệ thống cảnh báo phiên bản cũ, yêu cầu tải lại trước khi lưu. |
| **Hậu điều kiện** | Danh sách nguồn thu thập được cập nhật nhất quán cho các lượt chạy kế tiếp. |

**Bảng 3.12:** Đặc tả Use Case UC-09 — Theo dõi tiến trình và nhật ký.

| Thuộc tính | Nội dung |
| :--- | :--- |
| **Mã, Tên UC** | UC-09: Theo dõi tiến trình và nhật ký |
| **Actor** | Quản trị viên |
| **Mô tả** | Giám sát trạng thái các lượt thu thập, từng bước xử lý pipeline, tình trạng sức khỏe các nguồn và đọc log thời gian thực. |
| **Tiền điều kiện** | Quản trị viên đã đăng nhập vào website quản trị; hệ thống đã có ít nhất một lượt thu thập hoặc chu kỳ pipeline. |
| **Luồng sự kiện chính** | 1. Quản trị viên mở màn hình giám sát trên website quản trị.<br>2. Hệ thống hiển thị trạng thái tổng quan, tiến độ từng bước xử lý, tình trạng sức khỏe từng nguồn và tự động cập nhật theo thời gian thực.<br>3. Quản trị viên chọn một lượt chạy cụ thể để đọc nhật ký chi tiết, bộ đếm từng bước cùng thông tin lỗi nếu có. |
| **Luồng ngoại lệ** | - Kết nối cập nhật thời gian thực tạm gián đoạn: website quản trị tự động kết nối lại, đồng bộ trạng thái mới nhất. |
| **Hậu điều kiện** | Quản trị viên nắm bắt kịp thời tiến độ vận hành, nhanh chóng khoanh vùng nguyên nhân khi có sự cố. |

**Bảng 3.13:** Đặc tả Use Case UC-10 — Chạy backtest trên tập dữ liệu lịch sử.

| Thuộc tính | Nội dung |
| :--- | :--- |
| **Mã, Tên UC** | UC-10: Chạy backtest trên tập dữ liệu lịch sử |
| **Actor** | Quản trị viên |
| **Mô tả** | Mô phỏng lại nhiều chu kỳ đánh giá theo mốc thời gian quá khứ trên một bộ tham số thuật toán mới trong môi trường cô lập. |
| **Tiền điều kiện** | Dữ liệu văn bản lịch sử đã sẵn sàng; không có lượt chạy nào khác đang chiếm quyền thực thi. |
| **Luồng sự kiện chính** | 1. Quản trị viên cấu hình khoảng thời gian lịch sử, bước nhảy chu kỳ, bộ tham số thuật toán cần thử nghiệm cùng tên không gian cô lập.<br>2. Hệ thống tạo chuỗi backtest, lần lượt thực thi các chu kỳ đánh giá theo đúng thứ tự thời gian quá khứ.<br>3. Kết quả gom cụm, khớp chủ đề, vòng đời xu hướng được lưu tách biệt hoàn toàn khỏi dữ liệu vận hành thật.<br>4. Quản trị viên đối chiếu chất lượng giữa các chuỗi backtest để lựa chọn cấu hình tối ưu. |
| **Luồng ngoại lệ** | - Một chu kỳ trong chuỗi gặp lỗi hoặc bị tạm dừng: hệ thống giữ nguyên kết quả các chu kỳ trước đó, cho phép thử lại hoặc tiếp tục từ điểm dừng. |
| **Hậu điều kiện** | Kết quả thực nghiệm lịch sử được lưu cô lập, sẵn sàng phục vụ đánh giá định lượng mà không ảnh hưởng website người dùng. |

---

## 3.3. Kiến trúc hệ thống

### 3.3.1. Kiến trúc tổng thể

Hệ thống được thiết kế theo mô hình nhiều service độc lập phân tách rõ 3 tầng chức năng: **thu thập dữ liệu**, **xử lý phân tích** và **điều phối, phục vụ**. Hình 3.2 trình bày sơ đồ kiến trúc tổng thể ở mức C4 Container, thể hiện toàn bộ các thành phần triển khai độc lập cùng luồng dữ liệu giữa chúng.

![Sơ đồ kiến trúc tổng thể hệ thống mức C4 Container](../diagrams/fig3_2_c4_container.png)

**Hình 3.2:** Sơ đồ kiến trúc tổng thể hệ thống (mức C4 Container).

Kiến trúc tuân thủ 4 nguyên tắc phân định ranh giới chặt chẽ:
- **API Server làm chủ cấu hình và lịch chạy:** Chỉ API Server có quyền tạo bản ghi chạy, kiểm soát chỉ cho phép một lượt chạy tại cùng thời điểm, quản lý cấu hình phân tích cùng lịch trình.
- **Scraper không truy cập cơ sở dữ liệu:** 5 service thu thập tách riêng theo từng nguồn chỉ giao tiếp với nền tảng ngoài, lưu ảnh lên MinIO / S3, phát bản ghi thô vào Kafka, báo cáo trạng thái qua HTTP nội bộ.
- **Processor chạy từng bước độc lập:** Worker xử lý chỉ thực thi đúng một bước của một lượt thử (*attempt*) theo lệnh API Server rồi ghi kết quả ra MongoDB; Processor không tự lập lịch bước tiếp theo.
- **Tầng giao diện cách ly hoàn toàn hạ tầng dữ liệu:** Cả website quản trị lẫn website người dùng chỉ giao tiếp qua REST API và SSE của API Server, không kết nối trực tiếp tới MongoDB, Kafka hay các worker nội bộ.

Hình 3.3 minh họa trình tự tương tác giữa các thành phần khi API Server điều phối thực thi một chu kỳ pipeline từ lúc khởi tạo đến khi cập nhật dữ liệu mới lên giao diện.

![Sơ đồ tuần tự luồng điều phối thực thi một chu kỳ pipeline](../diagrams/fig3_3_pipeline_sequence.png)

**Hình 3.3:** Sơ đồ tuần tự luồng điều phối thực thi một chu kỳ pipeline.

### 3.3.2. Tầng thu thập dữ liệu

Tầng thu thập gồm 5 service scraper độc lập tương ứng 5 nguồn dữ liệu (`threads`, `tiktok`, `youtube`, `facebook`, `news`), dùng chung thư viện điều khiển nội bộ nhưng tách biệt hoàn toàn adapter đặc thù cho từng nền tảng:

- **Tách biệt topic theo nguồn trên Kafka:** Mỗi nguồn đẩy bản ghi thô vào topic riêng `raw-<source>` (thời gian lưu giữ mặc định 14 ngày trong cấu hình cục bộ). Trạng thái hoạt động của scraper được tách sang topic riêng `source-health` với các mức `HEALTHY`, `DEGRADED`, `DOWN` kèm thời điểm thành công gần nhất.
- **Điều khiển tiến trình và chống gửi trùng lệnh:** Lệnh chạy gửi từ API Server kèm `Idempotency-Key` chuẩn UUIDv7. Trong quá trình chạy, scraper hỗ trợ lệnh tạm dừng, tiếp tục hoặc hủy tiến trình an toàn thông qua số `control_revision` tăng dần.
- **Lưu trữ ảnh tách biệt khỏi Kafka:** Hình ảnh đính kèm bài viết được tải về lưu trên MinIO / S3, trong message Kafka chỉ truyền khóa tham chiếu nhằm tránh làm phình kích thước message.

### 3.3.3. API Server

API Server được tổ chức theo kiến trúc **Modular Monolith** gồm các module nghiệp vụ rõ ràng (scraper, pipeline, analytics, publication, proposal, auth, events, apicache, backup), giải quyết 4 bài toán vận hành cốt lõi:

- **Xác thực và phân quyền:** Hỗ trợ đăng nhập OIDC qua cookie phiên `trend_session` (kèm kiểm tra nguồn gốc *Origin* cho mọi thao tác ghi) cùng xác thực Bearer token cho tác vụ tự động. Phân quyền áp đặt tập trung tại middleware của API Server theo vai trò quản trị viên hoặc người xem.
- **Bộ nhớ đệm Redis Cache-Aside:** Tăng tốc các truy vấn đọc danh sách xu hướng, chủ đề, bài viết, cấu hình xuất bản. Mọi thao tác ghi hoặc hoàn tất pipeline đều chủ động xóa các khóa cache liên quan; khi Redis gặp sự cố, hệ thống tự động đọc từ MongoDB mà không trả lỗi cho người dùng.
- **Thông báo thời gian thực bằng SSE:** Cung cấp kênh `/api/v1/admin/events` phát thông báo thay đổi trạng thái chạy cùng luồng log mới nhất tới website quản trị để giao diện tự làm mới dữ liệu cần thiết.
- **Đảm bảo tính nhất quán ghi:** Các thao tác cập nhật cấu hình, điều khiển lượt chạy bắt buộc kèm `expected_revision` để tránh hai yêu cầu ghi đè lẫn nhau.

### 3.3.4. Website quản trị và website người dùng

Hệ thống tách hẳn hai ứng dụng web nhằm cô lập rủi ro bảo mật, tối ưu trải nghiệm cho từng nhóm người dùng:

- **Website quản trị (`admin-web`):** Xây dựng dạng ứng dụng trang đơn bằng React, TypeScript, Vite. Phục vụ toàn bộ nghiệp vụ vận hành gồm cấu hình nguồn, quản lý seed channel, theo dõi tiến trình pipeline, đọc log thời gian thực, kiểm duyệt xu hướng, quản trị sao lưu.
- **Website người dùng (`user-web` — trendgi.io.vn):** Xây dựng bằng Astro theo cơ chế kết xuất phía máy chủ (SSR) giúp tải trang nhanh, thân thiện với công cụ tìm kiếm. Website chỉ đọc dữ liệu qua `/api/public/v1` — tầng xuất bản lọc riêng các xu hướng đủ điều kiện hiển thị, không phơi bày dữ liệu nội bộ hay toàn bộ kho bài viết thô, đồng thời áp dụng cơ chế xếp hạng phân tầng minh bạch (trạng thái vòng đời -> độ phủ đa nền tảng -> lượng bài viết, tương tác).

---

## 3.4. Thiết kế cơ sở dữ liệu

### 3.4.1. Mô hình dữ liệu logic

MongoDB lưu trữ toàn bộ trạng thái điều phối, dữ liệu quan sát thô cùng kết quả phân tích. Hình 3.4 mô tả mối quan hệ logic giữa các thực thể dữ liệu cốt lõi trong hệ thống (các liên kết được quản lý ở tầng ứng dụng thông qua mã định danh tất định thay cho khóa ngoại cứng).

![Sơ đồ mô hình dữ liệu logic của hệ thống trong MongoDB](../diagrams/fig3_4_erd.png)

**Hình 3.4:** Sơ đồ mô hình dữ liệu logic của hệ thống trong MongoDB.

Quyền ghi dữ liệu được phân định rõ ràng:
- **API Server** sở hữu nhóm cấu hình scraper, lịch chạy, `pipeline_runs`, cấu hình xử lý, quyết định xuất bản, tài khoản xác thực, lịch sử sao lưu.
- **Processor** sở hữu dữ liệu quan sát thô (`content_items`, `item_observations`), bài viết đã làm sạch (`item_documents`), embedding, cụm theo lượt chạy (`run_clusters`), dữ liệu phân tích chủ đề và xu hướng (`topics`, `trends`, các bảng quan sát, phân tích).

### 3.4.2. Đặc tả cơ sở dữ liệu

Toàn bộ cơ sở dữ liệu MongoDB được gom thành 7 nhóm chức năng như trình bày tại Bảng 3.14.

**Bảng 3.14:** Phân nhóm các Collection trong MongoDB theo trách nhiệm.

| Nhóm chức năng | Các Collection tiêu biểu | Bên ghi chính |
| :--- | :--- | :--- |
| Điều khiển thu thập | `scraper_configs`, `scraper_seed_channels`, `scraper_keywords`, `scraper_runs` | API Server |
| Điều phối pipeline | `pipeline_runs`, `processing_config`, `pipeline_schedule`, `backtest_series` | API Server |
| Dữ liệu thu thập thô | `content_items`, `item_observations`, `item_comments`, `item_documents` | Processor |
| Làm giàu, vector | `media_ocr`, `document_embeddings`, `composed_texts`, `llm_analysis_cache` | Processor |
| Kết quả theo chu kỳ | `run_documents`, `run_clusters`, `topic_assignments` | Processor |
| Chủ đề, xu hướng | `topics`, `topic_observations`, `topic_analyses`, `trends`, `trend_observations`, `trend_analyses` | Processor (API Server ghi quyết định thủ công) |
| Vận hành, xác thực | `manual_actions`, `public_site_config`, `auth_users`, `auth_sessions`, `backup_runs`, `run_logs` | API Server |

Dưới đây là đặc tả cấu trúc trường cùng chỉ mục cho 6 Collection xương sống đại diện cho chuỗi dữ liệu từ bản ghi thô đến xu hướng hoàn chỉnh (Bảng 3.15 đến Bảng 3.20).

**Bảng 3.15:** Đặc tả Collection `content_items` (Thực thể bài viết gốc duy nhất).

| Tên trường | Kiểu dữ liệu | Ràng buộc / Index | Ý nghĩa |
| :--- | :--- | :--- | :--- |
| `_id` | String | Primary Key | Mã định danh tất định tạo từ cặp `(source, external_id)` |
| source | String | Unique compound | Tên nguồn dữ liệu (`threads`, `tiktok`, `youtube`, `facebook`, `news`) |
| `external_id` | String | Unique compound | Mã bài viết gốc trên nền tảng nguồn |
| `author_id` / `channel_id` | String | Index | Mã kênh hoặc tác giả đăng tải phục vụ tính độ phủ kênh độc lập |
| `published_at` | DateTime | Nullable, Index | Thời điểm đăng bài theo UTC (`null` nếu nguồn không cung cấp) |
| `latest_observation_at` | DateTime | Required | Thời điểm lần thu thập gần nhất của bài viết |
| metrics | Object | Nullable fields | Các chỉ số tương tác mới nhất quan sát được (lượt xem, thích, bình luận) |

**Bảng 3.16:** Đặc tả Collection `item_documents` (Bài viết đã làm sạch theo phiên bản).

| Tên trường | Kiểu dữ liệu | Ràng buộc / Index | Ý nghĩa |
| :--- | :--- | :--- | :--- |
| `_id` | String | Primary Key | Mã định danh theo `(content_item_id, preprocessing_version)` |
| `content_item_id` | String | Unique compound | Tham chiếu tới bản ghi trong `content_items` |
| `preprocessing_version` | String | Unique compound | Phiên bản bộ quy tắc tiền xử lý (ví dụ v3) |
| `text_parts` | Object | Required | Các thành phần văn bản tách biệt: tiêu đề, nội dung, OCR, transcript |
| `keyword_tokens` | Array\<String\> | Optional | Danh sách từ tiếng Việt đã tách từ, lọc stopword cho TF-IDF, c-TF-IDF |
| `is_junk` / `junk_reasons` | Bool / Array | Index | Cờ đánh dấu nội dung nhiễu, spam kèm lý do loại |
| `published_at` | DateTime | Index | Thời điểm đăng bài phục vụ truy vấn cửa sổ thời gian |

**Bảng 3.17:** Đặc tả Collection `pipeline_runs` (Hồ sơ điều phối chu kỳ xử lý).

| Tên trường | Kiểu dữ liệu | Ràng buộc / Index | Ý nghĩa |
| :--- | :--- | :--- | :--- |
| `_id` | String | Primary Key | Mã lượt chạy (UUIDv7) |
| kind | String | Required | Loại lượt chạy: `INGEST`, `REPROCESS`, hoặc `EVALUATE` |
| `status` | String | Partial Unique Index | Trạng thái chạy (`RUNNING`, `PAUSED`, `SUCCEEDED`, `FAILED`, `UNKNOWN`); chỉ mục duy nhất từng phần đảm bảo chỉ có 1 lượt chạy đồng thời |
| `namespace` | String | Index | Không gian tên tách biệt dữ liệu vận hành thật với các chuỗi backtest |
| `sealed_input` | Object | Immutable | Biên offset Kafka đã chốt, thời điểm đánh giá $T$ |
| `parameters_snapshot` | Object | Immutable | Bản chụp toàn bộ tham số thuật toán dùng cho lượt chạy |
| steps | Array\<Object\> | Required | Danh sách 12 bước xử lý kèm các attempts, bộ đếm, thông tin lỗi |

**Bảng 3.18:** Đặc tả Collection `topics` (Danh tính chủ đề ổn định liên chu kỳ).

| Tên trường | Kiểu dữ liệu | Ràng buộc / Index | Ý nghĩa |
| :--- | :--- | :--- | :--- |
| `_id` | String | Primary Key | Mã định danh chủ đề ổn định xuyên suốt các chu kỳ |
| `namespace` | String | Index | Không gian tên của chủ đề |
| `display_lifecycle` | String | Index | Trạng thái hiển thị chủ đề: `ACTIVE`, `DORMANT`, hoặc `ARCHIVED` |
| `title` / `locked_title` | String | Optional | Tên chủ đề do LLM đề xuất, tên khóa thủ công của quản trị viên |
| `domain` / `scope` | String | Index | Lĩnh vực nội dung, phân loại phạm vi (`EVENT`, `GENERAL`, `AD`, `CHATTER`) |
| keywords | Array\<String\> | Required | Top từ khóa đại diện trích bằng c-TF-IDF |
| `lineage` | Object | Optional | Lịch sử tách/gộp chủ đề từ các chu kỳ trước |
| `last_seen_at` | DateTime | Index | Thời điểm gần nhất chủ đề còn được khớp liên tục |

**Bảng 3.19:** Đặc tả Collection `trends` (Hồ sơ đợt xu hướng).

| Tên trường | Kiểu dữ liệu | Ràng buộc / Index | Ý nghĩa |
| :--- | :--- | :--- | :--- |
| `_id` | String | Primary Key | Mã định danh xu hướng |
| `topic_id` | String | Index | Tham chiếu tới chủ đề cha trong `topics` |
| `status` | String | Index | Trạng thái vòng đời: `CANDIDATE`, `RISING`, `STABLE`, `FALLING`, `ENDED`, `DISMISSED`, `ARCHIVED` |
| wave | Integer | Required | Chỉ số đợt sóng hiện tại của xu hướng (bắt đầu từ 1, tăng khi bùng phát lại) |
| `pre_trend_share` | Float | Required | Tỷ trọng bài viết nền trước khi mở xu hướng làm mốc đánh giá vòng đời |
| `peak_share` | Float | Required | Tỷ trọng 24 giờ cao nhất đạt được trong đợt sóng hiện tại |
| `current_analysis` | Object | Optional | Tóm tắt diễn biến, cảm xúc, mức rủi ro, gợi ý hành động mới nhất |
| publication | Object | Index | Trạng thái đủ điều kiện, quyết định xuất bản lên website người dùng |

**Bảng 3.20:** Đặc tả Collection `trend_observations` (Lịch sử diễn biến xu hướng theo từng chu kỳ).

| Tên trường | Kiểu dữ liệu | Ràng buộc / Index | Ý nghĩa |
| :--- | :--- | :--- | :--- |
| `_id` | String | Primary Key | Mã bản ghi quan sát theo `(trend_id, run_id)` |
| `trend_id` | String | Unique compound | Tham chiếu tới xu hướng trong `trends` |
| `run_id` | String | Unique compound | Tham chiếu tới lượt chạy trong `pipeline_runs` |
| `evaluated_at` | DateTime | Index | Thời điểm đánh giá $T$ của chu kỳ |
| `status` / wave | String / Int | Required | Trạng thái, số sóng ghi nhận tại thời điểm $T$ |
| `items_24h` / `share_24h` | Int / Float | Required | Số bài viết, tỷ trọng trong cửa sổ trượt 24 giờ (kèm giá trị mượt EMA) |
| `sources_breakdown` | Object | Required | Phân bố số bài viết, số kênh độc lập theo từng nền tảng |
| `reason_codes` | Array\<String\> | Required | Danh sách mã lý do giải thích quyết định chuyển hoặc giữ trạng thái |

---

## 3.5. Thiết kế API

Hệ thống phân tách giao diện lập trình ứng dụng thành 4 nhóm biên độc lập để kiểm soát rõ quyền truy cập cùng vòng đời thay đổi:

1. **Admin API (`/api/v1/admin/*`):** Phục vụ toàn bộ nghiệp vụ của website quản trị gồm điều khiển scraper, điều phối pipeline, truy vấn phân tích nội bộ, quản trị xuất bản, sao lưu, kênh SSE `/api/v1/admin/events`.
2. **Auth API (`/api/v1/auth/*`):** Xử lý luồng đăng nhập OIDC, callback, lấy thông tin người dùng hiện tại, đăng xuất.
3. **Public Publication API (`/api/public/v1/*`):** Phục vụ riêng cho website người dùng trendgi.io.vn, chỉ cho phép đọc các xu hướng đã xuất bản, thống kê tổng quan, sitemap, tiếp nhận phản hồi có giới hạn.
4. **Private Worker API (`/internal/*`):** Giao tiếp nội bộ giữa API Server với 5 scraper cùng Processor trong mạng container riêng, không công khai ra Internet.

**Quy ước chung của API:** Toàn bộ dữ liệu JSON sử dụng định dạng snake_case, mốc thời gian ISO 8601 UTC. Các endpoint nghiệp vụ trả về phong bì (*envelope*) thống nhất gồm success, data hoặc error (kèm code, message, details, `request_id`). Các lỗi phân loại rõ mã HTTP: 400/422 cho dữ liệu đầu vào không hợp lệ, 401/403 cho lỗi xác thực phân quyền, 409 cho xung đột `revision` hoặc trùng khóa `Idempotency-Key`, 503 khi service phụ thuộc tạm gián đoạn. Bảng 3.21 liệt kê các endpoint API chính của hệ thống.

**Bảng 3.21:** Danh sách các endpoint API chính của hệ thống.

| Nhóm API | Phương thức | Đường dẫn | Chức năng chính |
| :--- | :--- | :--- | :--- |
| Xác thực | `GET` | `/api/v1/auth/login` | Khởi tạo luồng đăng nhập OIDC |
| Xác thực | `GET` | `/api/v1/auth/callback` | Nhận phản hồi OIDC, cấp cookie phiên làm việc |
| Xác thực | `GET` | `/api/v1/auth/me` | Trả về thông tin tài khoản, vai trò hiện tại |
| Xác thực | `POST` | `/api/v1/auth/logout` | Hủy phiên đăng nhập hiện tại |
| Quản lý Scraper | `GET` | `/api/v1/admin/scrapers` | Lấy tổng quan cấu hình, trạng thái 5 nguồn thu thập |
| Quản lý Scraper | `GET`, `PUT` | `/api/v1/admin/scrapers/{source}/config` | Xem, cập nhật cấu hình bật/tắt, lịch chạy từng nguồn |
| Quản lý Scraper | `GET`, `POST` | `/api/v1/admin/scrapers/{source}/seed-channels` | Liệt kê, thêm mới seed channel |
| Quản lý Scraper | `GET`, `POST` | `/api/v1/admin/scrapers/{source}/keywords` | Liệt kê, thêm mới từ khóa theo dõi |
| Quản lý Scraper | `POST` | `/api/v1/admin/scrapers/{source}/runs` | Kích hoạt lượt thu thập thủ công kèm `Idempotency-Key` |
| Quản lý Scraper | `GET` | `/api/v1/admin/scrapers/runs/{run_id}` | Xem chi tiết tiến độ, số lượng bài xác nhận của lượt chạy |
| Quản lý Scraper | `POST` | `/api/v1/admin/scrapers/runs/{run_id}/{action}` | Điều khiển tạm dừng (pause), tiếp tục (resume), hủy (cancel) |
| Điều phối Pipeline | `GET`, `POST` | `/api/v1/admin/pipeline/runs` | Liệt kê, tạo mới chu kỳ `INGEST`, `REPROCESS`, `EVALUATE` |
| Điều phối Pipeline | `GET` | `/api/v1/admin/pipeline/runs/{run_id}` | Xem trạng thái 12 bước, lượt thử, bộ đếm, lỗi |
| Điều phối Pipeline | `POST` | `/api/v1/admin/pipeline/runs/{run_id}/{action}` | Tạm dừng, tiếp tục, hủy hoặc thử lại bước lỗi |
| Điều phối Pipeline | `GET`, `PUT` | `/api/v1/admin/pipeline/config` | Xem, cập nhật cấu hình thuật toán xử lý |
| Điều phối Pipeline | `GET`, `PUT` | `/api/v1/admin/pipeline/schedule` | Xem, cập nhật lịch chạy pipeline tự động |
| Điều phối Pipeline | `GET`, `POST` | `/api/v1/admin/pipeline/backtests` | Liệt kê, khởi tạo chuỗi backtest lịch sử theo `namespace` |
| Phân tích nội bộ | `GET` | `/api/v1/admin/analytics/topics` | Truy vấn danh sách chủ đề có lọc, sắp xếp, phân trang |
| Phân tích nội bộ | `GET` | `/api/v1/admin/analytics/trends` | Truy vấn danh sách xu hướng theo trạng thái vòng đời |
| Phân tích nội bộ | `PATCH` | `/api/v1/admin/analytics/topics/{id}` | Ghi nhận quyết định kiểm duyệt thủ công (khóa tên, bác bỏ) |
| Xuất bản công khai | `GET` | `/api/public/v1/trends` | Lấy danh sách xu hướng xếp hạng phân tầng cho website người dùng |
| Xuất bản công khai | `GET` | `/api/public/v1/topics/{id}` | Xem chi tiết diễn biến, dẫn chứng của một xu hướng |
| Xuất bản công khai | `GET` | `/api/public/v1/archive` | Tra cứu kho lưu trữ xu hướng theo ngày |
| Xuất bản công khai | `GET` | `/api/public/v1/stats` | Lấy số liệu thống kê tổng quan cho trang công khai |
| Vận hành, Sao lưu | `GET`, `POST` | `/api/v1/admin/backup/runs` | Xem lịch sử, kích hoạt tác vụ sao lưu dữ liệu |
| Vận hành, Sao lưu | `POST` | `/api/v1/admin/backup/restore` | Yêu cầu khôi phục dữ liệu từ bản sao lưu có xác nhận |
| Vận hành, Sao lưu | `GET` | `/api/v1/admin/events` | Kênh SSE đẩy thông báo trạng thái, log thời gian thực |
| Worker nội bộ | `POST` | `/internal/polls` | API Server gửi lệnh thu thập tới scraper |
| Worker nội bộ | `GET` | `/internal/polls/{poll_id}` | API Server truy vấn tiến độ, số lượng bài của scraper |
| Worker nội bộ | `POST` | `/internal/jobs` | API Server gửi lệnh thực thi một bước xử lý tới Processor |
| Worker nội bộ | `GET` | `/internal/jobs/{job_id}` | API Server truy vấn tiến độ, trạng thái bước xử lý |
| Worker nội bộ | `GET` | `/internal/watermarks` | Lấy biên offset thấp/cao hiện tại trên Kafka |
