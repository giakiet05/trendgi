# ADR-0032: Kết nối Google Drive cho archiver ngay trên dashboard

> Status: Accepted<br>
> Date: 2026-11-29<br>
> Liên quan: [ADR-0031](0031-archive-backup-to-google-drive.md) (archiver, rclone), [ADR-0030](0030-oidc-sign-in-and-roles.md) (OIDC, vai trò), [backup-runbook.md](../backup-runbook.md)

> **Cập nhật 30/11/2026: đổi tên thành Backup and restore.** Không archive data cũ (xem v0.9.0-plan.md (local reference: `docs/plans/v0.9.0-plan.md`) mục 3.1), nên mọi tên trong ADR này đổi theo: service `archiver` thành `backup` (image `thesis-backup`, `cmd/backup`, package `internal/backupworker`), module server `internal/archive` thành `internal/backup`, `internal/archivewire` thành `internal/backupwire`, route `/api/v1/admin/archive` thành `/api/v1/admin/backup` (redirect URI Drive cũng đổi), collection `archive_settings`/`archive_runs` thành `backup_settings`/`backup_runs`, biến `ARCHIVER_*` thành `BACKUP_*`, volume `archiver-rclone`/`archiver-work` thành `backup-rclone`/`backup-work`, run log kind `ARCHIVE` thành `BACKUP`, mã lỗi `ARCHIVER_*`/`ARCHIVE_RUN_*` thành `BACKUP_*`/`BACKUP_RUN_*`, sự kiện SSE `archive.*` thành `backup.*`, thư mục Drive mặc định `socitrend-archive` thành `socitrend-backup`. Nội dung bên dưới giữ nguyên như lúc quyết định; tên hiện hành xem [backup-runbook.md](../backup-runbook.md).

## Bối cảnh

- ADR-0031 cấp quyền Drive bằng `rclone config` chạy tay trong container archiver, kèm `rclone authorize` trên một máy có trình duyệt. Người self-host phải cài rclone trên laptop và gõ lệnh.
- Dashboard không cho biết archiver đã nối Drive chưa, bằng tài khoản nào, Drive còn bao nhiêu chỗ.
- OAuth client có sẵn của rclone chỉ cho redirect về `localhost`, nên không thể bọc wizard đó vào một nút bấm. Muốn kết nối trên web thì server phải tự chạy luồng OAuth với client của mình.

## Quyết định

1. **Luồng OAuth chạy trong server, chỉ admin.**
   - `POST /api/v1/admin/archive/drive/connect` (admin, vì là POST) tạo `state` và PKCE verifier, trả về URL trang đồng ý của Google. Dashboard chuyển trình duyệt sang URL đó.
   - Scope: `https://www.googleapis.com/auth/drive.file`, `openid`, `email`. `access_type=offline`, `prompt=consent` để luôn nhận refresh token.
   - Google trả về `GET /api/v1/admin/archive/drive/callback`. Route nằm dưới `/admin` nên cần đăng nhập; handler còn kiểm người gọi trùng email với admin đã bấm Connect (lưu trong state). State sống 10 phút, dùng một lần, giữ trong bộ nhớ server (một instance; server khởi động lại thì người dùng bấm lại).
   - Server đổi code lấy token, kiểm `id_token` bằng go-oidc (đã có trong `go.mod` từ ADR-0030) để lấy email, rồi gửi token sang archiver. **Server không ghi token vào MongoDB hay log.**
2. **Token chỉ nằm trong `rclone.conf` của archiver.**
   - Archiver nhận `PUT /internal/drive` (mạng backend), từ chối khi đang có job chạy (rclone tự ghi lại file khi làm mới token).
   - Archiver tự ghi section của remote (tên lấy từ phần trước `:` của `ARCHIVER_REMOTE`, mặc định `gdrive`) vào `rclone.conf`: `type = drive`, `client_id`, `client_secret`, `scope = drive.file`, `token`. Ghi file tạm 0600 rồi rename; các section khác giữ nguyên. Không chạy `rclone config create` vì token sẽ lộ trong tham số tiến trình.
   - Email, thời điểm và người kết nối ghi vào `drive-account.json` cạnh `rclone.conf` (không chứa secret).
   - MongoDB không bao giờ chứa token, nên bản backup trên Drive cũng không chứa token.
3. **Ngắt kết nối:** `DELETE /api/v1/admin/archive/drive` → archiver thu hồi refresh token ở `https://oauth2.googleapis.com/revoke` (lỗi thì chỉ log), xoá section và `drive-account.json`.
4. **Trạng thái:** `GET /api/v1/admin/archive/drive` (viewer) → archiver trả `kind` (`drive`, `local`, `other`), `configured`, email (nếu kết nối từ dashboard; kết nối bằng wizard thì không biết email), thời điểm kết nối, thư mục archive, dung lượng Drive từ `rclone about --json`, và mã lỗi khi `about` thất bại (`TOKEN_INVALID` khi gặp `invalid_grant`, `REMOTE_UNREACHABLE` cho lỗi khác). Remote không phải Drive (thư mục local, S3) thì nút Connect bị ẩn.
5. **OAuth client:** `ARCHIVER_DRIVE_CLIENT_ID` và `ARCHIVER_DRIVE_CLIENT_SECRET`, mặc định lấy `AUTH_OIDC_CLIENT_ID` và `AUTH_OIDC_CLIENT_SECRET` (cùng client Google của đăng nhập). Redirect URI `AUTH_PUBLIC_URL` + `/api/v1/admin/archive/drive/callback` phải được thêm vào client. Thiếu client hoặc `AUTH_PUBLIC_URL` thì nút Connect bị ẩn và dashboard chỉ cách làm bằng wizard.

## Các phương án đã cân nhắc

- **Dán token** (dashboard hướng dẫn chạy `rclone authorize`, người dùng dán kết quả): ít code nhưng vẫn phải cài rclone trên laptop.
- **Lưu token trong MongoDB:** server tự quản lý được, nhưng token sẽ nằm trong mọi bản backup gửi lên Drive và trong mọi bản dump. Loại.
- **Server ghi thẳng `rclone.conf`:** server phải mount volume của archiver. Loại; giữ ranh giới API riêng như ADR-0031.

## Hệ quả

- Self-host không cần cài rclone hay chạy lệnh: tạo OAuth client (hoặc dùng client đăng nhập), thêm redirect URI, bấm Connect.
- `drive.file` không phải scope nhạy cảm nên không cần Google duyệt app, nhưng client phải ở trạng thái *In production*; để *Testing* thì refresh token hết hạn sau 7 ngày.
- Wizard `rclone config` vẫn dùng được và vẫn là đường dự phòng (runbook).
- **`drive.file` gắn với từng OAuth client.** Archiver chỉ thấy file do chính client của nó tạo. Đổi client (ví dụ từ client có sẵn của rclone khi chạy wizard sang client của dashboard, hoặc đổi `ARCHIVER_DRIVE_CLIENT_ID`) thì các backup cũ vẫn nằm trên Drive nhưng archiver không thấy nữa: danh sách backup trống, lượt backup sau tạo thư mục mới trùng tên. Đã gặp khi test local ngày 29/11. Vì vậy mỗi server chỉ dùng một client từ đầu, và client đó là client của dashboard.
- Client secret đi từ server sang archiver qua mạng backend và nằm trong `rclone.conf`, như mọi cấu hình rclone dùng client riêng.
