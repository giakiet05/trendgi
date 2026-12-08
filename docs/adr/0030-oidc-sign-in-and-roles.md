# ADR-0030: Đăng nhập OIDC, hai vai trò và trang trend công khai

> Status: Accepted<br>
> Date: 2026-11-27<br>
> Liên quan: v0.8.0-plan.md (local reference: `docs/plans/v0.8.0-plan.md`) mục 3.15 (Q9, Q10), [ADR-0022](0022-dashboard-updates-over-sse.md) (SSE)

## Bối cảnh

- Trước v0.8 server không có xác thực: ai mở được URL là điều khiển được scraper, chạy pipeline, sửa config, duyệt keyword. Dashboard đang chạy trên domain công khai qua Coolify.
- BRD có người chỉ cần xem (marketer, analyst) và người vận hành. Hội đồng cần xem demo trend mà không phải đăng nhập.
- `trend-processor backtest` gọi API admin của server, nên cần một cách xác thực cho client không phải người.

## Các phương án

- **A. Cổng ở reverse proxy (basic auth, oauth2-proxy).** Không sửa code nhưng không có vai trò, server không biết ai thao tác, không mở công khai được một phần.
- **B. Tự làm email + mật khẩu.** Không phụ thuộc bên ngoài nhưng phải tự lo băm mật khẩu, chống dò, quên mật khẩu.
- **C. OIDC, Google mặc định, phân quyền trong server (chọn).** Không lưu mật khẩu; chống dò và xác thực hai lớp là việc của provider; viết theo chuẩn OIDC nên đổi được sang Keycloak/Authentik.

## Quyết định

- **Đăng nhập:** authorization code + PKCE + nonce qua `golang.org/x/oauth2` và `github.com/coreos/go-oidc/v3`. Discovery chạy lúc đăng nhập đầu tiên, nên server vẫn khởi động khi provider tạm không tới được. Chỉ nhận email provider đã xác minh.
- **Session:** cookie `trend_session` `HttpOnly`, `SameSite=Lax`, `Secure` khi `AUTH_PUBLIC_URL` là https. MongoDB `auth_sessions` chỉ lưu SHA-256 của cookie, có TTL. Dùng cookie vì `EventSource` không gửi header tuỳ ý. Mỗi lần đăng nhập dùng một `auth_login_states` một lần, hết hạn sau 10 phút.
- **Danh sách email:** `auth_users` (email, role), sửa trong tab System → Access. `AUTH_BOOTSTRAP_ADMIN_EMAIL` luôn là ADMIN và không sửa được trên UI, để không bao giờ bị khoá ngoài. Vai trò đọc lại ở mỗi request, nên đổi vai trò có hiệu lực ngay; xoá email thì xoá luôn session.
- **Quyền** (middleware trên `/api/v1/admin`):

  | Ai | Được gọi |
  | --- | --- |
  | Khách | `GET` `/overview`, `/analytics/snapshot`, `/analytics/topics/...`, `/system/info` |
  | `VIEWER` | Mọi `GET`, kể cả SSE `/events` |
  | `ADMIN` | Mọi method; tab Access (`/system/access`) chỉ ADMIN, kể cả đọc |

- **CSRF:** request ghi dữ liệu bằng cookie phải có `Origin` (hoặc `Referer`) khớp `AUTH_PUBLIC_URL`; thiếu cả hai thì từ chối.
- **Client không phải người:** `Authorization: Bearer $SERVER_SERVICE_TOKEN` (≥ 32 ký tự, so sánh thời gian hằng) là ADMIN; `trend-processor backtest` gửi header này.
- **Nhật ký:** mỗi request ghi dữ liệu được ghi log `admin action` kèm email, method, path, status.
- **Stack local:** `AUTH_MODE=off` chỉ hợp lệ khi `APP_MODE=dev`; mọi request là admin dev. `compose.dev.yaml` mặc định off.
- **Dashboard:** `/api/v1/auth/me` quyết định mục sidebar hiện ra; trang không đủ quyền hiện lời nhắc đăng nhập thay vì nội dung; SSE chỉ mở khi đã đăng nhập; trang `/login` giải thích lý do bị từ chối. Server mới là nơi chặn, dashboard chỉ ẩn.

## Hệ quả

- Deploy phải có `AUTH_OIDC_CLIENT_ID`, `AUTH_OIDC_CLIENT_SECRET`, `AUTH_PUBLIC_URL`, `AUTH_BOOTSTRAP_ADMIN_EMAIL` trước khi release, nếu không server và bootstrap từ chối khởi động (mặc định an toàn).
- Phải tạo OAuth client trên Google Cloud Console một lần, redirect URI `AUTH_PUBLIC_URL/api/v1/auth/callback`.
- Khách xem trang trend không có cập nhật trực tiếp qua SSE; các nút điều khiển vẫn hiện cho VIEWER nhưng server trả 403 kèm lý do.
- Test e2e chạy trên bản deploy (`apps/dashboard/e2e/deployed.spec.ts`) chỉ còn xem được trang công khai nếu không đăng nhập.
