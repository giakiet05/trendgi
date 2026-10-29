# Lưu item từ Kafka vào database

> Trạng thái: Đã thống nhất nguyên tắc; chính sách lọc, retention và schema vật lý sẽ bàn khi thiết kế Processor.

## Quyết định hiện tại

- Scraper phát `RawPostEvent` vào các Kafka topic `raw-threads`, `raw-tiktok`, `raw-youtube` và `raw-news`.
- Processor đọc event, kiểm tra contract và lọc chất lượng trước khi lưu item vào database. Mọi item vượt qua bước lọc đều được lưu, kể cả item chưa được gán Topic hoặc chọn làm evidence. Item không đạt điều kiện không được ghi vào các entity item chính.
- Database giữ các item đã qua lọc và những lần quan sát lại chúng để Processor so sánh giữa các batch, theo dõi metrics theo thời gian và xử lý lại khi cần. Kafka phục vụ truyền event và replay trong thời hạn retention; Processor không dựa vào việc đọc ngược offset cũ vô thời hạn.
- Kafka và database có retention riêng. Chấp nhận một giai đoạn dữ liệu cùng tồn tại ở cả hai nơi. Thời hạn cụ thể, cách xóa item và cách giữ evidence lâu hơn sẽ được quyết định khi thiết kế Processor.
- Trước khi commit Kafka offset, Processor phải hoàn tất các ghi dữ liệu cần thiết cho batch; khi đọc lại, `event_id` giúp tránh lưu trùng cùng một event. Cùng một `(source, external_id)` có thể có nhiều observation ở các lần cào khác nhau. Chi tiết xử lý lỗi và ranh giới giao dịch chưa được chốt.

## Ý nghĩa của bước lọc

Trong thảo luận này, `preprocess` chủ yếu là kiểm tra item có đủ điều kiện cho thuật toán: dữ liệu bắt buộc, nội dung có thể sử dụng, trùng lặp, quảng cáo và các quy tắc chất lượng sẽ được xác định sau. Nếu text còn HTML thì có thể loại markup; không tự ý chuyển chữ thường, xóa emoji, hashtag hoặc ghi đè text gốc của scraper. Nếu cần text đã làm sạch cho thuật toán, lưu hoặc tính nó như dữ liệu dẫn xuất.

Không loại item chỉ vì lượt xem thấp: bài mới đăng, bài từ channel nhỏ hoặc bài chưa có metrics vẫn có thể là tín hiệu sớm. Ngưỡng và quy tắc loại quảng cáo, thiếu dữ liệu hoặc ngoài phạm vi thời gian chưa được chốt.

## Mô hình logic liên quan

- `CONTENT_ITEM` là danh tính ổn định của item theo `(source, external_id)`.
- `ITEM_OBSERVATION` là một lần quan sát item, định danh bởi `event_id`; cần gắn thời điểm và tọa độ Kafka khi hoàn thiện schema.
- `METRIC_SNAPSHOT` là metrics ghi nhận trong lần quan sát; `null` nghĩa là chưa quan sát được, khác với số `0` đã quan sát.
- `DISCOVERY_OBSERVATION` ghi nhận item được tìm thấy qua seed, keyword hay đường khác trong lần quan sát đó.
- MVP không có entity `SOURCE_CHANNEL` riêng. `ITEM_OBSERVATION` giữ định danh và tên tác giả quan sát được để hiển thị và đếm các tác giả độc lập khi định danh đủ tin cậy. Nếu sau này cần hồ sơ hoặc metrics của channel, thiết kế này sẽ được xem lại.

Đây là các entity logic để thảo luận ERD. Việc tách collection hay nhúng object sẽ quyết định khi thiết kế schema vật lý cho database được chọn.
