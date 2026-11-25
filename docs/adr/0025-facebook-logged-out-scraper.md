# ADR-0025: Cào Facebook khi chưa đăng nhập, keyword qua DuckDuckGo

> Status: Accepted<br>
> Date: 2026-11-26<br>
> Liên quan: [docs/facebook-feasibility.md](../facebook-feasibility.md), [ADR-0023](0023-tiktok-automated-captcha-handling.md), [apps/scraper/facebook/README.md](../../apps/scraper/facebook/README.md)

## Bối cảnh

Kiệt muốn thêm Facebook làm nguồn thứ năm để dữ liệu dồi dào hơn, với hai chế độ seed và keyword như các scraper khác. Đề cương đã nộp chỉ chốt 3 nguồn, nên Facebook (giống Threads) là phần mở rộng phải ghi trong báo cáo.

Thí nghiệm ngày 25/11 cho thấy:

- Page công khai vẫn mở được khi chưa đăng nhập. Mỗi lượt xem được khoảng 8–11 bài mới nhất, sau đó login wall chặn cứng. Không gặp captcha.
- Tìm kiếm của Facebook trả 404 với `/search/posts`. `/watch/search` bị throttle theo IP sau 2–4 truy vấn, thời gian chặn tăng dần (khoảng 10 phút, rồi hơn 40 phút).
- DuckDuckGo `site:facebook.com <keyword>` có bộ lọc ngày trả về permalink mới, kể cả bài trong Group công khai. Các permalink này mở được khi chưa đăng nhập.

## Các phương án

- **A. Patchright + Chrome, không đăng nhập:** seed đọc timeline Page; keyword tìm permalink qua DuckDuckGo rồi mở từng permalink. Không tốn tiền, không có credential.
- **B. API chính thức:** Graph API (Page Public Content Access) hoặc Meta Content Library. Hợp lệ nhưng phải qua xét duyệt (App Review hoặc ICPSR), không kịp mốc 01/2027 và không hợp với kiến trúc streaming.
- **C. Provider trả phí** (Apify, Bright Data…): tốn tiền, khó giải thích trong khóa luận, chất lượng không đảm bảo (kinh nghiệm Euler Stream).
- **D. Đăng nhập bằng tài khoản phụ:** vi phạm ToS trực tiếp, phải giữ credential, tài khoản dễ bị checkpoint. Loại.

## Quyết định

Chọn **A**:

1. **Không bao giờ đăng nhập.** Gặp redirect login hoặc checkpoint thì dừng poll (`AUTH_REQUIRED`). Căn cứ pháp lý mạnh nhất cho cách này là phán quyết Meta v. Bright Data (2024): ToS chỉ ràng buộc người đang đăng nhập.
2. **Một profile Chrome bền theo service** (Patchright, `channel=chrome`, cửa sổ thật trên Xvfb), để Facebook thấy một khách quay lại thay vì khách mới mỗi lượt.
3. **Keyword đi qua DuckDuckGo HTML** (`df=d` mặc định), không dùng tìm kiếm của Facebook. Bỏ reel.
4. **Circuit breaker:** trang throttle của Facebook, HTTP 429, và challenge hoặc HTTP 202/403/429 của DuckDuckGo đều dừng poll, không retry.
5. **Tối thiểu hóa dữ liệu cá nhân:** tác giả là người dùng (không có `delegate_page`) chỉ giữ pseudonym hash có salt, không lưu tên. Page giữ tên và ID.

## Hệ quả

- Mỗi Page chỉ được khoảng 6–11 bài mỗi lượt. Muốn nhiều dữ liệu hơn thì thêm Page (ưu tiên Page nội dung gốc hơn Page báo, vì Page báo trùng RSS) và poll dày hơn.
- Keyword phụ thuộc chỉ mục và giới hạn của DuckDuckGo (nguồn chỉ mục là Bing, nên có độ trễ index). Tự động truy vấn trang kết quả cũng trái ToS của DuckDuckGo. Đây là rủi ro có chủ đích, cần ghi trong báo cáo cùng rủi ro ToS của Meta.
- Parser phụ thuộc cấu trúc nội bộ (`Story`, `comet_sections`, tên query GraphQL). Facebook đổi là gãy, nên test dùng fixture thật đã ẩn danh để phát hiện sớm.
- Processor đọc thêm topic `raw-facebook` theo mặc định. Topic phải tồn tại trên Kafka trước khi deploy bản có Facebook, nếu không bước SEAL_INPUT sẽ báo topic unavailable.
- Chưa có số liệu chạy liên tục nhiều giờ (soak). Cần đo trước khi coi là ổn định trên homeserver.
