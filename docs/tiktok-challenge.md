# Phương án xử lý thanh trượt xác minh TikTok

## 1. Trạng thái và mục đích

Đây là phương án dự kiến cho bộ cào TikTok, chưa được triển khai trên homeserver và chưa chốt thiết kế module. Mục tiêu là cho phép bộ cào tiếp tục hoạt động sau khi TikTok yêu cầu người dùng xác minh bằng thanh trượt, đồng thời cô lập thời gian chờ khỏi các nguồn dữ liệu khác.

Thử nghiệm trên laptop cho thấy cả profile chưa đăng nhập và profile đã đăng nhập đều có thể gặp thanh trượt. Sau một lần xác minh thủ công, profile được giữ lại và các lượt search kế tiếp có thể chạy mà không cần thao tác tay. Chưa biết bao lâu hoặc sau bao nhiêu lượt cào TikTok sẽ yêu cầu xác minh lại. Đăng nhập chưa được chứng minh là làm giảm tần suất này.

## 2. Luồng xử lý dự kiến

1. Bộ cào chạy trong một trình duyệt có giao diện và profile riêng được giữ qua các lần chạy.
2. Khi phát hiện thanh trượt, bộ cào dừng riêng lượt thu thập TikTok, giữ nguyên phiên trình duyệt và ghi trạng thái `challenge`. Không coi đây là kết quả tìm kiếm có 0 bài.
3. Hệ thống gửi một thông báo Telegram cho người vận hành, kèm đường dẫn đến màn hình của đúng phiên trình duyệt đang chờ. Chỉ gửi một thông báo cho một lần chặn để tránh spam.
4. Người vận hành mở màn hình từ laptop, kéo thanh trượt trên chính trình duyệt của bộ cào.
5. Bộ cào kiểm tra trang kết quả đã tải lại rồi tiếp tục công việc còn dở. Nếu xác minh không thành công hoặc hết thời gian chờ, TikTok giữ trạng thái cần can thiệp; các bộ cào nguồn khác vẫn chạy.

Thông báo Telegram không chứa mật khẩu, cookie, token phiên hoặc ảnh chụp có thông tin nhạy cảm. Bot token và thông tin đích nhận là cấu hình bí mật, không ghi vào mã nguồn hay tài liệu.

## 3. Khi chuyển lên homeserver

Homeserver không cần màn hình vật lý. Phương án ưu tiên là chạy trình duyệt Playwright có giao diện trên màn hình ảo Xvfb, rồi cho người vận hành truy cập màn hình đó qua noVNC từ laptop. Trình duyệt và profile tiếp tục nằm trên homeserver; laptop chỉ là thiết bị điều khiển. Playwright có hướng dẫn chạy trình duyệt có giao diện với Xvfb và xem màn hình qua noVNC.

Chỉ cho phép truy cập màn hình từ xa qua mạng riêng hoặc kết nối được xác thực, chẳng hạn Tailscale. Không mở cổng noVNC trực tiếp ra Internet vì phiên có thể đang đăng nhập TikTok. Tránh chạy đồng thời nhiều tiến trình với cùng profile.

Phương án đặt trình duyệt trên laptop đơn giản hơn ở giai đoạn thử nghiệm, nhưng phụ thuộc laptop luôn bật và có kết nối. Vì vậy, nó không phù hợp bằng khi homeserver là nơi chạy bộ cào lâu dài.

## 4. Điều cần kiểm chứng trước khi triển khai

- Thanh trượt có thao tác được qua màn hình từ xa của homeserver hay không.
- Tần suất xuất hiện lại theo thời gian, số lượt search và số lần cuộn trên môi trường homeserver. Cần ghi thời điểm chạy, kết quả, số URL và trạng thái `challenge` để đo.
- Bộ cào có nhận biết được xác minh thành công, tiếp tục đúng công việc và không gửi trùng thông báo hay không.
- Phiên trình duyệt và profile có phục hồi đúng sau khi tiến trình hoặc homeserver khởi động lại hay không.
- Giới hạn thời gian chờ và cách báo lại khi người vận hành chưa thể xử lý.

Phương án này cho phép vận hành với can thiệp thủ công khi cần; nó chưa chứng minh TikTok có thể được cào hoàn toàn tự động hoặc ổn định lâu dài.

## 5. Tài liệu tham khảo

- [Playwright: chạy trình duyệt có giao diện trên Linux với Xvfb](https://playwright.dev/docs/ci#running-headed).
- [Playwright: truy cập trình duyệt container qua noVNC](https://playwright.dev/docs/docker#connecting-using-novnc-and-github-codespaces).
- [Telegram Bot API: gửi thông báo bằng `sendMessage`](https://core.telegram.org/bots/api#sendmessage).
- [Tailscale: truy cập dịch vụ qua mạng riêng](https://tailscale.com/kb/1354/share).
