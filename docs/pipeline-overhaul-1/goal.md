# Goal: làm toàn bộ đại tu lần 1

> 23/12/2026. Kế hoạch cho một đêm chạy không người trông. Thiết kế từng bước nằm ở các file khác trong thư mục này; file này chỉ nói **làm gì, kiểm gì, đo gì, tốn bao nhiêu, dừng khi nào**. Khi hai bên lệch nhau thì file của từng bước đúng, trừ mục 2 dưới đây.

## 1. Phạm vi

**Làm:** processor, server, trang admin, trang public, lệnh chuyển dữ liệu, test, đo đạc, tài liệu.

**Không làm:** lên prod, đụng homeserver hay prod kể cả chỉ đọc, đo Spark nhiều máy, thêm nhánh Spark cho bước 6–8, sharding, báo cáo khóa luận, các mục kiến trúc chưa chốt (13–15, 17–26) ngoài phần bắt buộc phải sửa theo pipeline mới.

## 2. Quyết định dùng khi làm

Kiệt đã duyệt ngày 23/12/2026:

1. Topic và trend cũ chuyển sang lưu trữ, chỉ để xem. Hệ thống mới tạo topic lại từ đầu.
2. Cụm chứa hai chuyện lớn: bỏ cả cụm khi LLM bật, và đếm số lần gặp.
3. Topic tạo lúc tắt LLM: khi bật lại phải qua bộ lọc của bước 9 rồi mới khóa tên và danh tính.
4. Bỏ điểm trend, xếp hạng theo số bài trong 24 giờ. *(27/12/2026: đã thử thêm tương tác và độ phủ theo [trend-ranking.md](trend-ranking.md), không đạt, giữ nguyên quyết định này.)*
5. LLM là đường chạy chính. Đường tắt LLM vẫn phải chạy hết pipeline.
6. OpenAI tối đa **1 USD**. Modal tối đa **15 USD** cho cả goal.
7. Prod vẫn dùng OpenAI. LLM tự host trên Modal chỉ dùng cho lab, test, benchmark.

Mặc định cho phần chưa bàn, Kiệt xem lại vào buổi sáng:

| Phần | Mặc định |
|---|---|
| API | Giữ đường dẫn cũ. Trend trả `topic_id` kèm tên và tóm tắt đọc từ topic; bỏ `waves`, `z`, `score`, danh tính trend |
| Trang admin | Giữ bố cục. Nội dung, diễn biến, cảm xúc, rủi ro nằm ở trang topic. Biểu đồ vẽ số bài 24 giờ theo run, tô nền các đoạn có trend, đánh dấu lúc nguồn sập |
| Trang public | Giữ đường dẫn và giao diện, chỉ đổi nguồn dữ liệu |
| Cấu hình | Mọi ngưỡng ở mục 3.1 sửa được trên form; bỏ tham số của cơ chế cũ |
| Valley Carve | Xóa code, giữ phần Spark trừ tâm và tìm bài gần nhau. Lịch sử git còn bản cũ |

## 3. Làm gì

Làm theo thứ tự. Mỗi giai đoạn xong thì test xanh rồi commit local.

### 3.0. Chuẩn bị

- Nhánh `refactor/pipeline-overhaul-1` đã tạo từ `origin/dev`, ở worktree `.worktrees/pipeline-overhaul-1`. Tài liệu nằm ở PR giakiet05/trendgi#237. Không đụng thư mục đang làm việc của Kiệt.
- Phạm vi là **toàn hệ thống**: processor, server, trang admin, trang public, bản dịch, cấu hình, công cụ thí nghiệm và tài liệu. Cuối đợt, tìm lại toàn repo các tên đã bỏ (`trend_observations`, `trend_analyses`, `ANALYZE_TRENDS`, `waves`, tham số Valley Carve, giới hạn 35%); còn chỗ nào thì sửa hoặc ghi rõ vì sao giữ.
- Tạo database local riêng `trend_overhaul`, chép dữ liệu gốc, văn bản, vector và cấu hình sang. **Không ghi vào `trend_detection`.** Nơi đó giữ các chuỗi cũ làm mốc so sánh.
- Chạy toàn bộ test hiện có một lần để biết lỗi nào có từ trước.

### 3.1. Processor

| Bước | Việc chính |
|---|---|
| 1 | Ghi giờ cào thành công gần nhất của từng nguồn |
| 2 | Bỏ bài thiếu giờ đăng, quá 7 ngày, bot, trả lời; đếm riêng từng lý do |
| 3 | Không đổi, để tắt |
| 4 | Không lưu bài rác, bỏ tách từ, không ghi lại khi nội dung không đổi |
| 5 | Bỏ giới hạn 35% |
| 6 | Gửi 4 lượt GPU cùng lúc |
| 7 | Dùng chung hàm trừ tâm với bước 8; ngưỡng 0,21 |
| 8 | HDBSCAN trừ tâm: cụm từ 100 bài, `min_samples` 5, UMAP 10/5, seed 42 |
| 9 | Luồng v8: LLM bật thì ngưỡng 70%; LLM tắt thì 70% cụm và 25% topic; bài lẻ 0,70 và hơn topic nhì 0,05 |
| 10 | Viết lần đầu, cập nhật, chấm gộp; khóa tên, danh tính, lĩnh vực |
| 11 | `DETECT_TRENDS`: 40 bài, 10 kênh, 3 nguồn trong 24 giờ; LLM tắt thì thêm mức tăng 1,5 lần. `UPDATE_TRENDS`: tăng/giảm 10%, đóng khi dưới 20 bài ở 8 run liền, xử lý nguồn sập |
| 12 | Bỏ `ANALYZE_TRENDS` |

**LLM tự host, chỉ để thử:**

- App `packages/modal-apps/llm.py` chạy vLLM theo chuẩn OpenAI, bắt buộc có khóa truy cập, tối đa 1 máy, tự tắt sau 5 phút rảnh.
- Phần viết (Responses) đã có sẵn đường `openai_compat`. Phần chấm (Decisions) chưa có: thêm `openai_compat` cho phần này, cho model chọn một đáp án và tính xác suất từ logprobs.
- Tên model nằm trong khóa cache, để câu trả lời của hai model không lẫn nhau.

Database theo [database.md](database.md), gồm cả bốn luật bắt buộc ở mục 3 của file đó.

### 3.2. Server

| Phần | Phải đổi |
|---|---|
| `pipeline` | Danh sách bước mới; cấu hình và kiểm tra giá trị; số liệu từng bước (lý do bỏ bài, cụm bị loại, cụm nhiều chuyện, trend mở và đóng); bản đồ cụm; xóa dữ liệu thử; dọn chi tiết run thật sau 7 ngày, giữ run chạy thử và run ghim |
| `pipeline`: Backtest | Tạo, dừng, chạy tiếp chuỗi với cấu hình mới; chuỗi ghim đúng cấu hình lúc tạo, gồm cả bật hay tắt LLM và tên model |
| `analytics`: topic | Danh sách, chi tiết, xuất file: tên, danh tính, lĩnh vực, nội dung, cảm xúc, rủi ro, số liệu theo run, các trend của topic |
| `analytics`: trend | Đọc từ `trends` gọn và `topic_observations`; bỏ `waves`, `z`, `score`. Giữ bỏ qua, khôi phục, gắn nhãn. Bỏ đổi tên trend, phân tích lại trend và lịch sử phân tích trend, vì trend không còn nội dung riêng; các thao tác đó làm trên topic |
| `analytics`: tổng quan | `snapshot`, `insights` và cache Redis theo cấu trúc mới |
| `publication` | Xếp hạng nóng và đang tăng, trang chủ đề, lưu trữ, theo ngày, sitemap, xuất file, duyệt bài, đường dẫn cũ |
| `notify` | Tin nhắn trend mở, trend đóng, bản tin tổng hợp, theo số bài 24 giờ |
| `proposal` | Đề xuất từ khóa đọc topic mới; chuỗi Backtest không được đổi từ khóa thật |
| `scraper` | Tên topic hiện ở danh sách từ khóa; giờ cào thành công gần nhất của từng nguồn |
| `overview`, `backupworker` | Trang tổng quan; sao lưu và khôi phục đúng danh sách bảng mới |

Hợp đồng API (`04-api.md`, kiểu dữ liệu ở hai trang web) sửa cùng lúc với server.

### 3.3. Trang admin và trang public

Sửa theo mặc định ở mục 2. Không thiết kế lại giao diện, nhưng **mọi màn hình liên quan đều phải chạy đúng với dữ liệu mới**, không để ô trống hay số cũ.

| Trang admin | Phải đổi |
|---|---|
| Overview, Insights | Số topic, trend, cảm xúc, tương tác theo dữ liệu mới |
| Topics, chi tiết topic | Danh tính gốc, tên và lĩnh vực đã khóa, nội dung, diễn biến, cảm xúc, rủi ro; biểu đồ số bài 24 giờ có tô đoạn trend; danh sách trend của topic |
| Trends, chi tiết trend | Trạng thái mở, tăng, giảm, đóng; số bài, kênh, nguồn; lý do mở và đóng; dấu nguồn sập; dẫn về topic. Bỏ các đợt sóng, điểm và nút không còn dùng |
| Runs, chi tiết run | 11 bước mới, số liệu và lý do bỏ bài, bản đồ cụm, tham số của run |
| Processing config | Form đủ ngưỡng mới, có giải thích; bỏ tham số Valley Carve và giới hạn 35% |
| Backtests | Tạo, theo dõi, dừng, chạy tiếp; xem cấu hình của chuỗi; bấm vào để xem topic, trend, run của chuỗi đó |
| Items, Documents, Keyword proposals, Public site, Notifications, Dev tools, Backup | Kiểm từng trang, sửa chỗ đọc dữ liệu cũ |
| Ngôn ngữ, dữ liệu mẫu | Bản dịch Việt và Anh, dữ liệu mẫu, kiểu dữ liệu, test |

| Trang public | Phải đổi |
|---|---|
| Trang chủ, lĩnh vực, chủ đề, theo ngày, lưu trữ | Đọc dữ liệu mới; topic có nhiều trend hiện đủ các lần nóng |
| Phương pháp | Viết lại phần giải thích cách tìm trend theo luật mới |
| Xuất file, sitemap | Theo dữ liệu mới, giữ đường dẫn cũ |

**Backtest phải xem được trên trang admin:**

- Mọi chuỗi đo ở mục 5.2 tạo qua API Backtest của hệ thống, giống bấm trên trang admin. Không chạy bằng script riêng rồi chỉ để lại file kết quả.
- Tên chuỗi dễ nhận: `overhaul-a-openai`, `overhaul-a2-qwen`, `overhaul-b-nollm`, `overhaul-c-qwen`, `overhaul-d-qwen`, `overhaul-e-prod`.
- Chọn chuỗi ở ô nguồn dữ liệu thì xem được topic, trend, run, bản đồ cụm và biểu đồ của chuỗi đó, không lẫn dữ liệu thật.
- Stack local bật `BACKTEST_ENABLED` và trỏ vào `trend_overhaul`. Chuỗi được giữ lại sau khi goal xong. Các chuỗi cũ vẫn nằm ở `trend_detection`, theo cấu trúc cũ nên không mở bằng giao diện mới; báo cáo để bảng so sánh số liệu.

### 3.4. Chuyển dữ liệu

Một lệnh có chế độ chạy thử, chạy lại nhiều lần vẫn đúng: lưu trữ topic và trend cũ, đối chiếu tên người dùng đã sửa tay, tạo index, báo số dòng trước và sau. **Chỉ chạy trên `trend_overhaul`.**

### 3.5. Tài liệu

Cập nhật `00-pipeline.md`, `05-database.md`, trạng thái trong thư mục này. Viết **một ADR** cho cả đợt, ghi rõ các ADR bị thay.

## 4. Kiểm gì

| Loại | Phải có |
|---|---|
| Unit | Mọi luật ở mục 3.1, nhất là các giá trị sát ngưỡng: 39/40 bài, 9/10 kênh, 2/3 nguồn, 19/20 bài, 7/8 run |
| Tích hợp processor | 12 bước nối nhau trên Kafka và MongoDB thật; chạy lại từng bước ra đúng kết quả cũ; hủy giữa chừng; LLM bật (giả lập) và tắt |
| Ca thật | Hậu Hoàng không thành vụ đầu bếp; U17 không nhập vào bóng đá chung; topic nóng hai đợt ra hai trend; nguồn sập không đóng trend oan |
| Dữ liệu | Topic đang có trend thì run nào cũng có một dòng số liệu; dọn 7 ngày không đụng run chạy thử |
| Server | `go test ./...`, test tích hợp MongoDB, lint |
| Giao diện | typecheck, lint, unit cho mọi trang đã sửa; e2e trang topic, trend, cấu hình, run, **Backtest** (tạo chuỗi, chọn chuỗi, mở topic và trend của nó); build trang public |
| Toàn hệ thống | Dựng stack bằng Docker, chạy một run thật, mở **từng trang** admin và public, không có lỗi console hay API lỗi, chụp màn hình; mở chuỗi C trên trang admin và đối chiếu số topic, trend với database |

Test cũ chỉ được sửa hoặc xóa khi hành vi nó kiểm đã được chốt bỏ; ghi lại danh sách.

## 5. Đo gì

### 5.1. Prompt, làm trước khi chạy cả chuỗi

| Lời gọi | Bộ thử | Đạt khi |
|---|---|---|
| Bước 9: chấm cụm, chọn topic | 58 cụm và 29 cụm quảng cáo có nhãn nháp | Cùng chuyện nhận đúng ít nhất 10/11, nối nhầm không quá 3/114, "một chuyện" đúng ít nhất 46/48 |
| Bước 10: lĩnh vực | 141 topic có nhãn; bộ này chỉ có tên, tóm tắt và ý chính, không có bài gốc | Đúng ít nhất 91,5% |
| Bước 10: viết lần đầu | Các cụm một chuyện có bài gốc trong bộ 58 cụm, thêm cụm từ bộ 66k cho đủ 60 | `matter` trung tính ở ca Hậu Hoàng; tên không hẹp ở ca BIGBANG; đủ trường |
| Bước 10: cập nhật | Cùng 60 topic, thêm bài của run sau | Không thiếu trường, không lặp diễn biến cũ, không đổi tên |
| Bước 10: chấm gộp | Cùng 60 topic | Khớp ít nhất 90% với cách hỏi riêng |

**Model tự host (Kiệt chốt chỉ dùng một model):** `Qwen/Qwen3.6-35B-A3B-FP8` (37,5 GB) trên một A100 80 GB, tắt chế độ suy nghĩ, ghim revision. Không chạy vòng so chọn model. Chỉ chạy bộ thử prompt ở mục này một lượt trước chuỗi dài, để biết nó dùng được và lệch `gpt-6-luna` bao nhiêu. Ngưỡng 0,7 được đo trên `gpt-6-luna`, nên phải xem lại xác suất của model mới có cùng ý nghĩa không; nếu cần ngưỡng khác thì chỉ dùng cho model đó.

Sửa prompt tối đa 2 vòng cho mỗi lời gọi. Không đạt thì giữ bản tốt nhất, ghi rõ và đi tiếp. Nhãn của Kiệt chưa duyệt nên kết quả chỉ là tạm.

### 5.2. Cả chuỗi 59 run, bộ `benchmark-66k-v2`

| Lần chạy | Mục đích |
|---|---|
| A. 8 run cuối, `gpt-6-luna` | Bắt lỗi sớm; làm mốc cho model tự host |
| A2. Cùng 8 run, model tự host | So với A: số topic, topic nối khác nhau, tên, nội dung |
| B. 59 run, LLM tắt | Kiểm phần code |
| C. 59 run, model tự host | **Kết quả chính** |
| D. 59 run, model tự host, lần hai | Chỉ chạy khi C lộ lỗi code đã sửa **và** còn đủ tiền trong trần 15 USD |
| E. 28 run trên data prod, model tự host | Xem bản mới chạy với data gần đây, đủ 5 nguồn. Không có nhãn nên **không chấm điểm** |

- Kết quả C là của model tự host, **không được ghi là của `gpt-6-luna`**. A và A2 cho biết hai model lệch nhau cỡ nào.
- Model tự host không đạt mục 5.1 sau 2 vòng sửa prompt thì không chạy C bằng nó. Dùng phần OpenAI còn lại chạy một chuỗi ngắn, và báo rõ là chưa có kết quả đủ 59 run.

**Data prod cho chuỗi E đã có sẵn trên máy**, không cần đụng homeserver:

- Nằm ở database `trend_detection_prod` trong container `deploy-lab-mongo-1` (đang tắt; bật để đọc, xong tắt lại). Bản sao tới ngày 15/12/2026, 138.515 bài: báo 65.678, Facebook 24.387, TikTok 19.294, YouTube 18.124, Threads 11.032. Dữ liệu cào liên tục từ 04/12.
- Chuỗi chạy từ 08/12/2026 12:00 tới 15/12/2026 06:00 giờ Việt Nam, cách nhau 6 giờ. Bài từ 04/12 làm dữ liệu nền.
- Chỉ chép bài có `first_seen_at` từ 04/12 vào `trend_overhaul`: `content_items`, `item_observations`, `item_documents`, vector. **Không chép** phiên đăng nhập, cấu hình, thông báo, phản hồi, lưu lượng truy cập. Không ghi vào bản gốc.
- **Dùng lại vector có sẵn**, không tính lại: 92.879 trên 108.897 bài từ 04/12 đã có vector đúng model. Còn thiếu 16.018 bài, trong đó 2.351 bài dưới 24 ký tự sẽ bị bỏ ở bước 4; phần còn lại chỉ tính khi được chọn vào run. Trước khi chạy, so `text_sha256` để chắc bước 4 mới không làm đổi nội dung bài; nếu lệch hàng loạt thì dừng và tìm nguyên nhân, không tính lại tất cả.
- Chép sau khi các chuỗi 66k đã chấm xong, để số bài của bộ 66k không bị lẫn.
- Kiểm: số topic, trend theo ngày; nguồn nào góp vào trend; trend nào mở được nhờ Facebook; đọc tay 20 trend và 20 cụm bị loại, ghi rõ đúng, sai, không chắc. Kết quả này là nhận xét, không phải điểm số.
- Sắp hết tiền Modal thì bỏ chuỗi E trước, giữ chuỗi C.

Mốc so sánh đã có:

| Chỉ số | Valley Carve v0.9.14, LLM bật | HDBSCAN v0.9.14, LLM tắt | Mục tiêu của C |
|---|---:|---:|---:|
| Kỳ vọng đạt | 56/69 (81,2%) | 52/69 (75,4%) | Ít nhất 75,4%; mong đợi 81,2% |
| Trend báo sai | 3 | 11 | Không quá 5 |
| Vi phạm chủ đề phải tránh | 0 | 1 | 0 |
| ARI | 0,844 | 0,652 | Ít nhất 0,75 |
| Sự kiện lớn mở được trend | – | – | 12/12 |
| Topic đổi sang chuyện khác | – | – | 0 |

- Bộ chấm phải hiểu "một topic có nhiều trend". **Chấm lại hai mốc cũ bằng đúng bộ chấm mới**, không so số cũ với số mới khác cách tính.
- Luật mới bỏ bài trả lời và bot, nên chấm hai kiểu: trên toàn bộ nhãn, và trên các bài còn lại sau lọc.
- Không chỉnh ngưỡng đã chốt để đẹp số. Không đạt thì phân tích nguyên nhân và ghi đề xuất cho Kiệt.

### 5.3. Đo thêm

- Thời gian và RAM từng bước, so với v0.9.14.
- Bước 6 với 1, 2, 4 lượt cùng lúc trên 8.000 bài: thời gian, vector có giống nhau không.
- Bước 8 với 49.000 bài nhân bản: chỉ đo thời gian và RAM, không đo chất lượng.
- Mức 30% để nhận ra nguồn sập: báo nhầm và bỏ sót trên dữ liệu mô phỏng.
- Dung lượng database sau 59 run, so với cách cũ.
- Token thật của từng loại lời gọi.

## 6. Chi phí

### OpenAI: trần cứng 1 USD

Giá `gpt-6-luna` dùng để tính: 0,10 USD cho 1 triệu token vào, 0,50 USD cho 1 triệu token ra, từ các trang tổng hợp giá, **chưa đối chiếu trang chính thức**.

| Khoản | USD |
|---|---:|
| Một vòng thử prompt làm mốc: khoảng 1,5 triệu token vào, 0,15 triệu ra | 0,2 |
| Chuỗi A, 8 run | 0,2–0,35 |
| Dự phòng | 0,45–0,6 |

Cộng token sau mỗi đợt; tới 0,9 USD thì ngừng gọi OpenAI. Cả chuỗi 59 run cần khoảng 1,3–2,3 USD nên không chạy bằng OpenAI.

### Modal: trần 15 USD

`modal billing summary` ngày 23/12/2026: tháng 12 đã dùng 7,06 USD, được trừ hết vào credit. Gói Starter cho 30 USD mỗi tháng nên còn khoảng 23 USD. Prod dùng khoảng 0,2–0,3 USD mỗi ngày cho `trend-embed`, tới cuối tháng cần thêm khoảng 2 USD.

| Khoản | Cách tính | USD |
|---|---|---:|
| Dựng app, thử prompt | Khoảng 0,7–1 giờ GPU | 2–3 |
| Chuỗi A2 và C | Khoảng 2–2,5 giờ GPU | 6–7,5 |
| Đo bước 6 | Khoảng 24.000 bài | dưới 1 |
| Chuỗi E, data prod | Khoảng 0,7–1 giờ GPU | 2–3 |
| **Tổng** | | **khoảng 10–14,5**, nhưng dừng ở 13,5 |
| Chuỗi D | Khoảng 1,5–2 giờ GPU | 4–6, chỉ chạy nếu còn đủ tiền |

Giá A100 80 GB trên trang Modal: 0,000747 USD mỗi giây, khoảng 2,7 USD mỗi giờ; cộng CPU và RAM thành khoảng 3 USD. Số giờ là ước đoán vì chưa đo tốc độ model.

Cách giữ trần:

- Đọc `modal billing report --for today --resolution h --show-resources --json` trước và sau mỗi đợt, và khoảng 15 phút một lần khi chuỗi đang chạy.
- Số liệu của Modal có thể tới trễ, nên tự cộng thêm: số giây máy LLM đã bật nhân giá mỗi giây. Lấy số lớn hơn trong hai số.
- Trước mỗi đợt, nếu tiền đã dùng cộng dự kiến vượt 15 USD thì không chạy. Tới **13,5 USD** thì dừng app LLM.
- Tắt app LLM khi viết code. Không đụng `trend-embed` đã deploy.
- Hết tiền giữa chuỗi C thì báo kết quả tới run cuối cùng đã xong.

### Vì sao prod vẫn dùng OpenAI

Prod gọi LLM ít và rải rác. Một run khoảng 0,5 triệu token vào, tức cỡ 0,06 USD với `gpt-6-luna`, khoảng 7 USD mỗi tháng. Tự host phải bật GPU và nạp model 4 lần mỗi ngày; nếu mỗi lần 5–10 phút thì tốn khoảng 20–50 USD mỗi tháng, và thêm một thứ để hỏng.

## 7. Thời gian

Chuỗi cũ 59 run mất 37 phút khi tắt LLM và 46 phút khi bật. Các chuỗi ước tính khoảng 3–4 giờ máy chạy. Cộng dựng và chọn model tự host, viết code, build và test, dự kiến **6–10 giờ**; phần viết code và sửa lỗi là ước đoán.

Không kịp thì ưu tiên theo thứ tự: processor và test → server → trang admin (gồm Backtest) → thử prompt → chuỗi A, A2, B, C → trang public → chuỗi E → các phép đo thêm. Server và trang admin làm trước các chuỗi, vì chuỗi phải tạo và xem được trên đó. Phần nào chưa xong phải ghi rõ, không để code nửa chừng.

## 8. Luật an toàn

- Chỉ commit local trên nhánh mới. **Không push, không mở PR, không merge, không gắn tag.**
- Chỉ chạy trên máy local. Không đọc nội dung file `.env`; khóa API đi vào container qua `--env-file`.
- Không xóa database, volume, nhánh hay worktree có sẵn. Chỉ dừng container do goal tạo ra.
- Phân vùng `/home`, nơi chứa Docker (`~/docker-data`), còn 27 GB (23/12/2026). Phân vùng `/` còn 34 GB nhưng Docker không dùng tới. Dưới 10 GB thì ngừng build image và ghi lại; không tự dọn Docker.
- Không cài thư viện mới vào dự án; vLLM chỉ nằm trong image trên Modal. Thật sự cần thì bỏ qua phần đó và ghi lại.
- Một lỗi sửa 2 lần không được: quay về bản chạy tốt gần nhất, phân tích lại, đổi hướng một lần. Vẫn không được thì ghi lại và làm phần khác.
- Không sửa nhãn, bộ chấm hay ngưỡng để qua bài đo. Bộ chấm chỉ được sửa để hiểu cấu trúc trend mới, kèm test.
- Commit một dòng theo Conventional Commits, không ghi công AI.

## 9. Xong khi

Kiệt cần sáng hôm sau ngủ dậy là thấy **toàn bộ đã xong, kể cả test**. Vì vậy:

- Không dừng lại hỏi giữa chừng. Chỗ chưa chốt thì chọn cách đơn giản nhất hợp với thiết kế, ghi vào báo cáo.
- Chưa đạt đủ các mục dưới đây thì làm tiếp, không kết thúc sớm vì đã xong phần chính.
- Chạy song song những việc không phụ thuộc nhau, ví dụ viết trang admin trong lúc chuỗi đo đang chạy.
- Cuối cùng chạy lại **toàn bộ** test, lint và build của mọi app trên commit cuối, không dùng kết quả cũ.
- Việc bị chặn thật sự (hết trần tiền, luật an toàn, hỏng bên ngoài) thì ghi thẳng là chưa xong và vì sao.


1. Mọi mục ở phần 3 đã làm, hoặc ghi rõ vì sao chưa.
2. Toàn bộ test ở phần 4 xanh.
3. Chuỗi C chạy hết 59 run và có bảng so với hai mốc cũ, đạt hay không đều báo thật.
4. Processor, server, trang admin và trang public đều chạy với dữ liệu mới trên stack local; không còn chỗ nào đọc bảng hay trường đã bỏ.
5. Các chuỗi A, A2, B, C, E hiện trong trang Backtests và mở xem được topic, trend, run trên trang admin; có ảnh chụp.
6. Có báo cáo `docs/pipeline-overhaul-1/goal-report.md`: làm gì, kết quả đo, chi phí thật, chỗ lệch thiết kế, việc Kiệt cần quyết, và lệnh để tự chạy thử.
