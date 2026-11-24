# ADR-0017: Xác minh CAPTCHA TikTok từ xa qua màn hình ảo và noVNC

> Status: Accepted, partly superseded by [ADR-0023](0023-tiktok-automated-captcha-handling.md) (the scraper may now solve CAPTCHA itself; this viewer stays as the fallback)<br>
> Date: 2026-11-22<br>
> Liên quan: [ADR-0015](0015-ci-shared-template.md) (deploy lên Coolify), [apps/scraper/tiktok/README.md](../../apps/scraper/tiktok/README.md)

## Bối cảnh

TikTok scraper dùng Chromium (Playwright) với profile lưu lâu dài. Khi chạy, TikTok liên tục yêu cầu kéo thanh trượt xác minh. Scraper không giải CAPTCHA: nó chờ người làm (`TIKTOK_CHALLENGE_WAIT_SECONDS`, giới hạn bởi deadline của từng target), hết giờ thì fail lượt cào với `CHALLENGE_REQUIRED` và giữ trang mở để xử lý sau.

Ở máy local, người vận hành thấy cửa sổ Chromium nhờ `docker-compose.tiktok-ui.yml` gắn X11 của desktop. Trên homeserver (Coolify) không có màn hình: Chromium chạy headless, nên mọi CAPTCHA đều làm lượt cào fail. Mang profile đã xác minh từ laptop lên server không giải quyết được, vì TikTok vẫn hỏi lại thường xuyên.

## Các phương án

- **A. Copy profile đã xác minh từ laptop lên server:** nhanh nhưng chỉ dùng được đến lần hỏi tiếp theo; thực tế TikTok hỏi liên tục.
- **B. SSH X11 forwarding khi cần:** không cần cài thêm, nhưng phải dừng service, SSH vào và chạy lệnh setup mỗi lần; không xử lý được CAPTCHA xuất hiện giữa lượt cào.
- **C. Màn hình ảo + noVNC trong container scraper (chọn):** Chromium luôn chạy có cửa sổ trên Xvfb; noVNC cho xem và thao tác cửa sổ đó từ trình duyệt, ngay trong lúc cào.
- **D. Sidecar noVNC riêng (image bên thứ ba), chia sẻ X socket:** tách được trách nhiệm, nhưng các image noVNC dựng sẵn phần lớn không còn được bảo trì và phải chia sẻ socket giữa container.

## Quyết định

Chọn **C**.

- Image TikTok cài thêm các gói Debian `xvfb`, `x11vnc`, `novnc`, `python3-websockify` (khoảng 50MB trên image khoảng 2GB). Không thêm image bên thứ ba; Trivy trong CI quét luôn các gói này.
- `apps/scraper/tiktok/docker/entrypoint.sh`: khi `TIKTOK_REMOTE_DISPLAY=true` thì chạy Xvfb, x11vnc (chỉ nghe localhost, mật khẩu `TIKTOK_VNC_PASSWORD` qua file tự xoá, không lộ trong danh sách process), websockify phục vụ noVNC ở cổng 6080, rồi mới chạy API. Một tiến trình chết thì container thoát để restart policy dựng lại. Khi tắt, container chạy y như trước.
- `deploy/compose.yaml` bật chế độ này cho bản deploy, `TIKTOK_HEADLESS=false`, chờ xác minh tối đa 600 giây (vẫn bị giới hạn bởi deadline target). `compose.dev.yaml` tắt nó ở local.
- Viewer được publish qua Coolify ở một domain riêng, đặt sau Cloudflare Access. Xác thực VNC chỉ dùng 8 ký tự đầu của mật khẩu, nên lớp bảo vệ chính là Access; mật khẩu VNC là lớp thứ hai.
- Chưa có thông báo khi CAPTCHA xuất hiện. Người vận hành tự mở viewer; trang CAPTCHA được giữ mở nên xử lý muộn vẫn cứu được lượt sau. Cảnh báo trên dashboard hoặc đẩy thông báo sẽ quyết định sau khi có số liệu tần suất CAPTCHA.

## Hệ quả

- Xử lý được CAPTCHA trên server từ laptop hoặc điện thoại, không phải dừng service.
- Việc xác minh vẫn hoàn toàn do người làm; scraper không tương tác với thanh trượt.
- Chromium chạy có cửa sổ tốn RAM tương đương headless; thêm 3 tiến trình nhỏ (Xvfb, x11vnc, websockify).
- Thêm một endpoint công khai cần bảo vệ bằng Cloudflare Access.
- Threads chưa áp dụng; nếu Threads cũng hay gặp checkpoint thì dùng lại cùng entrypoint.
