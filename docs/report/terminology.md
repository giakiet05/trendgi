# Quy Ước Thuật Ngữ và Ngôn Ngữ Báo Cáo KLTN

Tài liệu này chốt danh sách thuật ngữ tiếng Anh **giữ nguyên không dịch** và các cụm từ **cấm dịch cứng** để thống nhất văn phong xuyên suốt 7 chương khóa luận, tránh lỗi dịch máy ("mùi AI").

---

## 1. Lưu ý từ Phụ lục 2 (Quy định hình thức UIT)

Đối chiếu trực tiếp từ [phuluc2_hinhthuctrinhbay.docx](phuluc2_hinhthuctrinhbay.docx):
1. Phụ lục 2 **không cấm giữ nguyên thuật ngữ tiếng Anh chuyên ngành CNTT** trong bài viết tiếng Việt.
2. **Danh mục từ viết tắt:** Xếp theo thứ tự bảng chữ cái (A–Z). **Không viết tắt** những cụm từ dài hoặc cụm từ ít xuất hiện trong khóa luận.
3. **Lần xuất hiện đầu tiên của từ viết tắt:** Giải thích rõ một lần (ví dụ: *mô hình ngôn ngữ lớn (LLM)*), từ lần sau dùng thẳng từ viết tắt (`LLM`), không lặp lại cụm dài.
4. **Tài liệu tham khảo:** Theo chuẩn IEEE, **tách riêng mục tiếng Việt và tiếng Anh**, xếp theo thứ tự alphabet tên tác giả.
5. **Kỷ luật hành văn:** Hạn chế lặp từ *"và"* liên tiếp (đặc biệt trong tiêu đề, ô bảng biểu) và hạn chế mở ngoặc đơn `(...)` rườm rà.

---

## 2. Danh sách thuật ngữ tiếng Anh GIỮ NGUYÊN (không dịch cứng)

### Nhóm A — Hệ thống và Kỹ thuật phần mềm
| Thuật ngữ giữ nguyên | Cách dùng trong báo cáo |
| :--- | :--- |
| `pipeline` / `batch pipeline` | Dùng thẳng thay cho *"đường ống"* |
| `checkpoint` | Dùng thẳng (có thể chú thích 1 lần là *điểm kiểm soát*) |
| `metadata` | Dùng thẳng thay cho *"siêu dữ liệu"* |
| `scraper` | Dùng thẳng hoặc *bộ thu thập (scraper)* |
| `worker` | Dùng thẳng cho tiến trình nền xử lý tác vụ |
| `backend` / `frontend` | Dùng khi nói về kiến trúc (Chương 2, 3, 5); tránh nhét lạc quẻ vào mục tiêu chung |
| `dashboard` | Dùng thẳng hoặc *trang quản trị (dashboard)* |
| `API` / `RESTful API` | Dùng thẳng |
| `cache` / `Cache-Aside` | Dùng thẳng hoặc *bộ nhớ đệm (cache)* |
| `message queue` | Dùng thẳng thay cho *"hàng đợi thông điệp"* |
| `offset` | Dùng thẳng khi nói về vị trí đọc thông điệp Kafka |
| `schema` | Dùng thẳng thay cho *"lược đồ"* khi nói về JSON/MongoDB |
| `collection` / `document` / `index` | Dùng thẳng khi mô tả MongoDB |
| `monorepo` | Dùng thẳng khi mô tả cấu trúc mã nguồn |
| `Docker` / `container` | Dùng thẳng |
| `SSE` / `OIDC` / `SSR` | Giải thích 1 lần đầu, sau dùng viết tắt |
| `backtest` | Dùng thẳng kèm giải thích *"đánh giá trên tập dữ liệu lịch sử"* |
| `benchmark` | Dùng thẳng khi nói về đo đạc hiệu năng/đối chứng |
| `backup` / `restore` | Dùng kèm *sao lưu (backup)*, *khôi phục (restore)* |
| `self-hosted` | Dùng *tự triển khai (self-hosted)* thay cho *"tự lưu trữ"* |

### Nhóm B — Xử lý dữ liệu, NLP và Gom cụm
| Thuật ngữ giữ nguyên | Cách dùng trong báo cáo |
| :--- | :--- |
| `embedding` | Dùng thẳng `embedding` (không viết lặp `vector embedding`, `vector Text Embedding` hay `vector nhúng`; chỉ dùng `vector` khi nói về phép toán đại số như *trừ vector trung bình*) |
| `vector` / `cosine similarity` | Dùng thẳng |
| `TF-IDF` / `c-TF-IDF` | Dùng thẳng |
| `UMAP` / `HDBSCAN` | Dùng thẳng |
| `BERTopic` / `BERTrend` / `LDA` / `TDT` | Dùng thẳng |
| `Valley Carve` | **Phương pháp** gom cụm đồ thị thung lũng mật độ hai tầng (*Two-Scale Density-Valley Graph Clustering*, gọi tắt là Valley Carve); **không** gọi là *"thuật toán mới"* và **không** viết dạng tên biến `valley_carve` |
| `SNN` *(Shared Nearest Neighbors)* | Giải thích 1 lần đầu (*hàng xóm chung*), sau dùng `SNN` |
| `Louvain (Modularity)` / `Louvain (CPM)` | Chuẩn hóa gọi Tầng 1 là `Louvain (Modularity)` và Tầng 2 là `Louvain (CPM)` (cùng khung Louvain, đổi hàm mục tiêu Modularity sang CPM) |
| `CPM` *(Constant Potts Model)* | Hàm mục tiêu ở Tầng 2; giải thích 1 lần đầu, khi nhắc bước thực thi dùng `Louvain (CPM)` |
| `Conductance` / `Cohesion` | Giải thích trực giác lần đầu, sau dùng thẳng hoặc kèm nghĩa ngắn |
| `Resolution Limit` | Dùng *giới hạn độ phân giải (Resolution Limit)* |
| `outlier` | Dùng thẳng hoặc *điểm nhiễu (outlier)* |
| `baseline` | Dùng thẳng hoặc *phương pháp nền (baseline)* |
| `seed` / `seed channel` | Dùng *nguồn hạt giống (seed)* hoặc `seed` (cho tham số ngẫu nhiên) |
| `OCR` / `transcript` | Dùng thẳng |
| `stopword` / `token` | Dùng thẳng |
| `window-centering` | Giải thích 1 lần (*trừ vector trung bình theo cửa sổ*), sau dùng thẳng |

### Nhóm C — Phát hiện xu hướng, Vòng đời và LLM
| Thuật ngữ giữ nguyên | Cách dùng trong báo cáo |
| :--- | :--- |
| `Topic` / `Trend` | Dùng *chủ đề (Topic)* và *xu hướng (Trend)* khi phân biệt khái niệm |
| `Z-score` | Dùng *Z-score theo khung giờ (dựa trên phân phối Poisson)*; không viết thành tên riêng thuật toán kiểu `Poisson Seasonal Z-Score` |
| `Sustained Event` | Dùng *cổng sự kiện kéo dài (Sustained Event)* |
| `EMA` | Giải thích 1 lần (*trung bình trượt hàm mũ*), sau dùng `EMA` |
| `hysteresis` | Giải thích 1 lần (*xác nhận qua nhiều chu kỳ liên tiếp*), sau dùng `hysteresis` |
| `CANDIDATE`, `RISING`, `STABLE`, `FALLING`, `ENDED`, `DISMISSED`, `ARCHIVED` | Giữ nguyên 7 tên trạng thái của hệ thống |
| `LLM` | Giới thiệu 1 lần *mô hình ngôn ngữ lớn (LLM)*, sau dùng `LLM` |
| `prompt` / `Structured Outputs` / `JSON` | Dùng thẳng |
| `faithfulness` | Dùng *độ bám bằng chứng (faithfulness)* |
| `story drift` | Dùng *lệch chủ đề (story drift)* thay cho *"trôi câu chuyện"* |
| `ARI` / `NMI` | Giải thích 1 lần đầu, sau dùng viết tắt |

---

## 3. Danh sách CẤM DỊCH CỨNG và Từ ngữ cần tránh

| Tránh viết ("mùi AI" / dịch cứng) | Đổi sang cách viết tự nhiên |
| :--- | :--- |
| *đường ống* | **`pipeline`** |
| *siêu dữ liệu* | **`metadata`** |
| *hàng đợi thông điệp* | **`message queue`** |
| *tự lưu trữ* / *đa dịch vụ tự lưu trữ* | **tự triển khai (`self-hosted`)** / **hệ thống gồm nhiều dịch vụ độc lập, có thể tự triển khai** |
| *mang tính hồi cứu* | **đánh giá trên tập dữ liệu lịch sử đã thu thập sẵn (`backtest`)** |
| *dữ liệu phái sinh* | **dữ liệu sau xử lý** / **tài liệu đã chuẩn hóa** |
| *quan sát thô bất biến* | **dữ liệu thu thập thô (được giữ nguyên, không ghi đè)** |
| *trôi câu chuyện* | **lệch chủ đề (`story drift`)** |
| *hồi sinh sóng mới* | **bùng phát trở lại thành sóng mới** |
| *độ trễ xác nhận* | **cơ chế xác nhận qua nhiều chu kỳ (`hysteresis`)** |
| *trọn vẹn*, *hoàn hảo*, *vượt bậc*, *đột phá* | **bỏ**, dùng ngôn ngữ khách quan, gắn với số liệu thực tế |
| *valley_carve* (dạng tên biến snake_case) | **Valley Carve** *(tên đầy đủ: gom cụm đồ thị thung lũng mật độ hai tầng)* |
| Lặp lại *"mô hình ngôn ngữ lớn"* nhiều lần | Dùng **`LLM`** sau lần giới thiệu đầu tiên |
| *tác nhân* (trong mục Use Case) | **`actor`** |
| *giao diện quản trị*, *cổng thông tin công khai*, *dashboard quản trị*, *public website* | **`website quản trị`**, **`website người dùng`** *(riêng mục 5.3 dùng `Giao diện quản trị` và `Giao diện người dùng`)* |
| *Go Backend*, *Python Processor* | **`API Server`**, **`Processor`** *(không gắn tên ngôn ngữ trước tên dịch vụ; dùng `API Server` thay cho `Backend` để phân biệt với toàn bộ tầng backend)* |
| *báo chí RSS* | **báo chí điện tử** (hoặc **báo chí điện tử qua nguồn tin RSS**) |
| *dịch vụ* (cho service phần mềm nội bộ) | **`service`** *(chỉ giữ "Dịch vụ AI ngoài" khi chỉ nhà cung cấp bên thứ ba)* |
| *trình điều hợp* | **`adapter`** |
| *thông điệp* | **`message`** |
| *hợp đồng dữ liệu* | **định dạng dữ liệu** / **schema dữ liệu** |
| *điều khiển hợp tác* | **điều khiển tiến trình an toàn** |
| *lưu trữ đa phương tiện tách rời* | **lưu trữ ảnh tách biệt khỏi Kafka** |
| *máy trạng thái* | **`Finite State Machine`** |
| *phân cụm* | **`gom cụm`** *(dùng thống nhất duy nhất một từ trên toàn bài)* |
| *theo mùa vụ* | **theo khung giờ trong ngày** |
| *xử lý lô* | **`xử lý batch`** |
| *tài liệu* (cho bài đăng/document trong pipeline) | **`bài viết`** / **`bài viết đã làm sạch`** *(chỉ giữ "tài liệu" cho "tài liệu tham khảo", "tài liệu khoa học", "CSDL hướng tài liệu")* |
| *vector embedding* / *vector Text Embedding* / *vector nhúng* | **`embedding`** *(tránh lặp nghĩa và viết hoa không cần thiết)* |
| *điểm phần trăm*, *10 đến 27*, *20 đến 60* | **`%`**, **`10%–27%`**, **`20–60`** *(viết gọn bằng số và ký hiệu)* |
| *câu lệnh định hướng*, *chốt biên*, *phả hệ*, *phép tích Đề-các* | **`instruction prompt`**, **cố định phạm vi đầu vào**, **lịch sử tách/gộp**, **ghép cặp giữa các khối** |
| Rải nhiều tên biến, tên trường, tên file code trong văn xuôi | **Chỉ giữ ở bảng đặc tả CSDL/API (Chương 3) và cấu trúc dự án (Chương 5)**; trong văn xuôi diễn đạt bằng ý nghĩa nghiệp vụ |
