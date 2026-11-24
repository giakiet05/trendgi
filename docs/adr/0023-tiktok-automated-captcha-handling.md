# ADR-0023: Cho phép bộ cào TikTok tự xử lý CAPTCHA

> Status: Accepted<br>
> Date: 2026-11-24<br>
> Thay thế một phần: [ADR-0017](0017-tiktok-remote-captcha-viewer.md) (bỏ nguyên tắc "scraper không tương tác với thanh trượt"; viewer noVNC vẫn giữ)<br>
> Liên quan: [docs/tiktok-automation-signals.md](../tiktok-automation-signals.md), [apps/scraper/tiktok/README.md](../../apps/scraper/tiktok/README.md)

## Bối cảnh

ADR-0017 cho phép xác minh CAPTCHA từ xa qua noVNC, nhưng giữ nguyên tắc mọi lần xác minh đều do người làm. `docs/tiktok-automation-signals.md` cũng ghi "không tự động giải CAPTCHA, không random fingerprint". Thực tế vận hành cho thấy TikTok hỏi thanh trượt thường xuyên, nên lượt cào theo lịch 6 giờ phụ thuộc vào việc người vận hành có mở viewer kịp hay không. Mục tiêu của hệ thống là pipeline tự động, nên nguyên tắc này đang chặn mục tiêu chính.

Review mã nguồn cho thấy trình duyệt của bộ cào để lộ nhiều dấu hiệu automation, đây là nguyên nhân khả dĩ khiến thanh trượt xuất hiện dày:

- Chromium đi kèm Playwright, khởi chạy với `--enable-automation`, nên `navigator.webdriver = true`. Ngoài ra lệnh CDP `Runtime.enable` có thể bị script của trang phát hiện, và Client Hints không có brand Google Chrome.
- Locale `vi-VN` nhưng không đặt time zone, nên trang thấy múi giờ UTC của container.
- Viewport mô phỏng cố định 1280x900 không khớp với kích thước cửa sổ thật.

## Các phương án

- **A. Giữ nguyên, chỉ xác minh thủ công (ADR-0017):** an toàn về điều khoản dịch vụ, nhưng không tự động được.
- **B. Giảm dấu hiệu automation:** dùng Patchright (bản Playwright đã vá các tín hiệu trên), Google Chrome thật và time zone khớp locale. Làm giảm tần suất thanh trượt nhưng không loại bỏ hẳn.
- **C. Bot tự giải CAPTCHA:** gọi dịch vụ giải CAPTCHA chuyên cho TikTok, hỗ trợ cả dạng puzzle, rotate/whirl và 3D, rồi kéo hoặc xoay theo kết quả trả về. Tự viết bộ giải bằng OpenCV chỉ xử lý được dạng puzzle và tốn công bảo trì, nên không chọn.
- **D. Bỏ trình duyệt, dùng API:** Research API của TikTok không mở cho nghiên cứu viên ở Việt Nam. Scraping API trả phí thì làm nguồn dữ liệu khó giải thích trong khóa luận.

## Quyết định

Kết hợp **B + C**, với xác minh thủ công (A) là đường dự phòng cuối:

1. **Lớp 1 (đã triển khai, mặc định):** `TIKTOK_BROWSER_ENGINE=patchright`, `TIKTOK_BROWSER_CHANNEL=chrome`, `TIKTOK_TIMEZONE_ID=Asia/Ho_Chi_Minh`. Với Patchright, bộ cào dùng cửa sổ thật thay cho viewport mô phỏng, và bật WebGL phần mềm. Probe với profile mới cho thấy engine cũ gặp thanh trượt 4/4 lần, Patchright 0/4 lần, nên Patchright được chọn làm mặc định. `playwright` vẫn dùng được qua biến môi trường.
2. **Lớp 2 (đã triển khai, mặc định `local`):** `TIKTOK_CAPTCHA_SOLVER=local` giải rotate ngay trong trình duyệt. Thuật toán so dải màu ở mép đĩa trong với mép lỗ vòng ngoài trên canvas, không cần key, ảnh không rời máy. Rotate v2 xoay hai lớp ngược chiều nhau, nên bộ giải kéo vòng kín đến khi góc tương đối (đọc từ CSS transform) đạt đáp án. Ngày 25/11, Euler Stream trả 7°/0°/0° cho rotate v2 trong khi đáp án đúng là 101°/236°/154°; solver `local` được TikTok chấp nhận và một poll thật chạy hết mà không cần người. Provider trả phí vẫn chọn được với `TIKTOK_CAPTCHA_SOLVER=eulerstream|sadcaptcha` cùng `TIKTOK_CAPTCHA_API_KEY`; puzzle và shapes hiện chỉ giải được qua provider. Module `captcha.py` nhận diện dạng challenge (rotate, puzzle, 3D shapes; layout v1 và v2), đọc ảnh ngay trong trang, gọi API của provider đã chọn, rồi kéo hoặc click theo quỹ đạo có giảm tốc, rung nhẹ và vượt quá rồi chỉnh lại. Mỗi provider có giao thức riêng: SadCaptcha nhận JSON ảnh base64 và key trong query string; Euler Stream (`/tiktok/captchas/*`) nhận ảnh multipart và key trong header `x-api-key`. `TIKTOK_CAPTCHA_API_URL` chỉ đổi host, để trống thì dùng mặc định của provider. Client viết bằng thư viện chuẩn. Không dùng package `tiktok-captcha-solver`, vì nó kéo theo selenium, undetected-chromedriver, nodriver và pytest làm dependency runtime, và không ghi license. API key là secret, không xuất hiện trong log hay `repr` của settings. Provider trả lỗi 4xx (sai key, hết quota) thì dừng ngay, không thử lại. Puzzle v2 giả định miếng ghép chạy 1:1 theo thanh kéo và dừng khi `translateX` của miếng ghép đạt đích.
3. **Lớp 3:** nếu bộ giải thất bại hoặc tắt, giữ cơ chế chờ người xác minh qua noVNC như ADR-0017.

Bỏ nguyên tắc "không tương tác với thanh trượt" và "không random fingerprint" trong ADR-0017 và `docs/tiktok-automation-signals.md`. Các giới hạn còn giữ: không xoay proxy hàng loạt, không retry dồn dập, dừng target khi gặp HTTP 403/429.

## Hệ quả

- Lượt cào TikTok có thể chạy không cần người trực, đúng mục tiêu tự động của pipeline.
- Rủi ro vi phạm điều khoản dịch vụ của TikTok tăng lên. Đây là lựa chọn có chủ đích của đề tài và cần ghi rõ trong báo cáo khóa luận.
- Image TikTok lớn hơn vì có thêm Google Chrome stable. Patchright tắt Console API của trang, nên không dùng được log console của trang khi debug.
- Nếu dùng bộ giải trả phí: có chi phí theo số lần giải, và ảnh CAPTCHA được gửi cho bên thứ ba.
- Cần đo tỉ lệ `CHALLENGE_REQUIRED` trên số target cho từng cấu hình để quyết định mặc định và có cần lớp 2 hay không.
