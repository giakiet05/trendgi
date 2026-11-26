# ADR-0028: Cào Facebook bằng tài khoản đã đăng nhập, lấy cả ảnh

> Status: Accepted<br>
> Date: 2026-11-26<br>
> Sửa một phần: [ADR-0025](0025-facebook-logged-out-scraper.md) (bỏ nguyên tắc "không bao giờ đăng nhập"; chế độ không đăng nhập vẫn giữ làm mặc định)<br>
> Liên quan: [docs/facebook-feasibility.md](../facebook-feasibility.md), [apps/scraper/facebook/README.md](../../apps/scraper/facebook/README.md)

## Bối cảnh

Khi chưa đăng nhập, mỗi Page chỉ cho xem 6–9 bài mới nhất rồi login wall chặn cứng. Tìm kiếm của Facebook bị 404 hoặc throttle, nên keyword phải đi qua DuckDuckGo. Soak đêm 25–26/11 cho thấy mỗi giờ chỉ có 1–9 bài mới.

Ngày 26/11 Kiệt chốt: dùng acc clone đăng nhập để vượt login wall, và lấy cả ảnh để OCR và archive chạy như TikTok và Threads.

## Quyết định

1. **Thêm chế độ `FACEBOOK_AUTH_MODE=session`.** Mặc định vẫn là `logged_out`.
   - Người vận hành chạy lệnh `--login` một lần: Chrome của scraper mở trên đúng profile bền, người vận hành tự gõ tài khoản và xử lý checkpoint.
   - Scraper không đọc, log hay lưu mật khẩu. Cookie nằm trong volume profile như mọi profile Chrome.
2. **Nhận biết session bằng cookie `c_user`.**
   - Đầu mỗi poll: thiếu cookie thì dừng poll với `AUTH_REQUIRED` (`SESSION_MISSING`), health DOWN.
   - Trong lúc cào: gặp form đăng nhập, login wall, checkpoint hoặc mất cookie thì dừng poll với `SESSION_EXPIRED`.
   - Không bao giờ tự đăng nhập lại, không quay về chế độ không đăng nhập trong cùng poll.
3. **Khi đã đăng nhập:**
   - Page: cuộn tới `FACEBOOK_SEED_LIMIT`. Bấm Escape sau khi tải trang để bỏ lớp phủ tối mà Facebook mở lên trên feed; lớp phủ này làm feed ngừng tải.
   - Keyword: dùng tìm kiếm bài viết của Facebook (`SearchCometResultsPaginatedResultsQuery`). Giao diện mới không còn công tắc "Bài viết mới nhất", nên kết quả xếp theo độ liên quan; bài cũ hơn `FACEBOOK_MAX_AGE_HOURS` bị bỏ. Ở chế độ `auto`, nếu Facebook không trả bài nào thì quay về DuckDuckGo.
4. **Ảnh:**
   - Ảnh đơn và album thành media `attachment`, lấy bản lớn nhất (`viewer_image`).
   - Thumbnail video (`preferred_thumbnail`) và ảnh preview link (`large_share_image`) thành media `thumbnail`.
   - Bài chỉ có chữ thì `media=[]`, COMPLETE. Album khai báo nhiều ảnh hơn số ảnh được render thì PARTIAL.
   - Bỏ phần tắt cứng `download_images` của PR #55. Archive và OCR dùng chung pipeline media.
5. **Thiết kế cho nhiều tài khoản về sau:** mỗi tài khoản là một profile, tức một `FACEBOOK_SESSION_DIR`/volume và một instance scraper. Hiện tại chỉ một tài khoản.

## Rủi ro

- **ToS:** cào khi đã đăng nhập vi phạm trực tiếp điều khoản của Meta, và tạo tài khoản clone cũng trái điều khoản. Căn cứ Bright Data của ADR-0025 không còn áp dụng cho chế độ này. Đây là lựa chọn có chủ đích của đề tài, phải ghi trong báo cáo.
- **Checkpoint và khóa tài khoản:** nhịp cào phải chậm (delay giữa target 10–25 giây, cuộn 2–4 giây). Acc bị checkpoint thì poll dừng ở trạng thái DOWN cho tới khi người vận hành đăng nhập lại.
- **Phụ thuộc tài khoản:** mất acc là mất nguồn cho tới khi có acc khác. Chế độ không đăng nhập vẫn là đường dự phòng qua `FACEBOOK_AUTH_MODE=logged_out`.
- **Dữ liệu cá nhân:** đã đăng nhập thì thấy nhiều bài của cá nhân và Group hơn. Tác giả cá nhân vẫn chỉ lưu pseudonym. Payload có ID của acc clone (`viewer_actor`) nhưng scraper không ghi ID này vào event. Fixture test đã thay ID, tên và URL ảnh bằng giá trị giả.
- **Cấu trúc nội bộ:** phần đã đăng nhập dùng renderer khác (`adaptive_ufi_action_renderers`) và query tìm kiếm khác. Fixture thật đã ẩn danh nằm trong test để phát hiện khi Facebook đổi.
