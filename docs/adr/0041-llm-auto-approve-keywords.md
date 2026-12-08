# ADR-0041: Chế độ LLM tự duyệt keyword proposal theo nhịp batch

> Status: Accepted<br>
> Date: 2026-12-03<br>
> Mở rộng: [ADR-0034](0034-llm-assisted-keyword-review.md) (LLM chấm proposal), [ADR-0033](0033-keyword-and-proposal-expiry.md) (TTL và gia hạn theo tín hiệu tự nhiên)<br>
> Liên quan: [ADR-0038](0038-proposals-belong-to-live-data.md) (chỉ duyệt dữ liệu live), [ADR-0039](0039-decisions-judge-responses-write.md) (Decisions API chấm điểm), v0.9.0-plan.md (local reference: `docs/plans/v0.9.0-plan.md`) mục 3.14 & 3.16

## Bối cảnh

- Sau ADR-0034 và ADR-0039, bước `ANALYZE_TOPICS` đã chấm mỗi proposal live bằng Decisions API (`keyword-review-v2`: quyết định `APPROVE`/`REJECT`, điểm `0..100`, 4 cờ rubric và lý do tiếng Việt).
- Sau ADR-0033 (sửa ngày 02/12, mục 3.13), mọi `TOPIC` keyword có TTL cố định theo giờ (mặc định 24h), vòng đời Archive -> Restore -> tự xoá, và chỉ được đề xuất gia hạn lại khi topic còn đủ tín hiệu tự nhiên (`discovery.scope == "seed"`).
- Tuy nhiên, hệ thống vẫn đòi hỏi admin bấm duyệt tay từng proposal sau mỗi chu kỳ batch; nếu admin không mở dashboard trong ngày, keyword mới hoặc keyword cần gia hạn bị treo `PENDING` cho tới khi hết hạn.
- Ba phương án đã được cân nhắc:
  - **A (Hiện tại):** batch định kỳ, 100% người duyệt, keyword cào ở lượt sau.
  - **B:** LLM tự duyệt, kích cào ngay rồi gom cụm lại lần 2 trong cùng batch.
  - **C:** vòng lặp liên tục `propose -> duyệt -> cào -> gom cụm`.

## Quyết định

Giữ nguyên **nhịp batch định kỳ như A**, bổ sung tuỳ chọn **LLM tự duyệt (mặc định tắt)** ở tầng Server, không kích cào ngay và không tạo vòng lặp gom cụm trong cùng batch.

1. **Chính sách (`keyword_policy`)**:
   - `auto_approve` (bool, mặc định `false`): bật/tắt chế độ tự duyệt.
   - `auto_approve_min_score` (int `0..100`, mặc định `80`): ngưỡng điểm tối thiểu của Decisions review (`review.status == "OK"`, `review.decision == "APPROVE"`, `review.score >= auto_approve_min_score`). Proposal dưới ngưỡng giữ nguyên `PENDING` để người duyệt.
   - `auto_approve_sources` (`[]Source`, mặc định 4 nguồn hỗ trợ keyword: `threads`, `tiktok`, `youtube`, `facebook`): danh sách nguồn bật khi tự duyệt.
2. **Kích hoạt theo event batch**:
   - `proposal.Module` đăng ký nhận event `pipeline.run` (`status == "COMPLETED"`) từ `events.Hub`.
   - Khi run hoàn tất và `auto_approve == true`, Server kiểm tra 2 lớp rằng run và từng proposal đều là **live** (`namespace == nil`, bảo đảm ADR-0038 — proposal backtest không bao giờ bị tự duyệt).
   - Sắp xếp ứng viên đủ điều kiện theo `review.score` giảm dần (ưu tiên keyword mạnh nhất nếu chạm giới hạn hệ thống) và gọi lại đúng `Service.Approve` (tái sử dụng toàn bộ kiểm tra cap per-topic / system-wide và cơ chế `ensureKeyword` bật lại keyword cũ).
   - Ghi nhận `decided_by = "LLM"` (phân biệt với `"ADMIN"` khi người bấm duyệt) trên `keyword_proposals`.
   - Keyword mới/bật lại sẽ được cào ở lượt lịch kế tiếp của scraper, không gọi scraper ngay lập tức.
3. **Minh bạch và rào chắn an toàn**:
   - Mỗi lần batch có ít nhất 1 keyword được tự duyệt, Server gọi `notify.Service.NotifyAutoApprove` (mục 3.16) gửi **1 thông báo gộp duy nhất** (Email/Telegram) liệt kê từng keyword, điểm, TTL, nguồn, tên + link topic, lý do của LLM và số proposal còn `PENDING`.
   - Rào chắn chống vòng phản hồi dương: TTL 24h + điều kiện gia hạn theo bài tự nhiên (`renewal_min_natural_items`) + giới hạn số keyword (`max_keywords_per_topic`, `max_topic_keywords`).
4. **Dashboard**:
   - Trang `Keyword proposals -> Settings` cho phép bật/tắt `auto_approve`, chỉnh ngưỡng điểm và chọn danh sách nguồn mặc định.
   - Bảng `Proposals` gắn huy hiệu `Approved by LLM` bên cạnh trạng thái `APPROVED` cho các proposal có `decided_by == "LLM"`.

## Hệ quả

- **Tích cực:** Bỏ nút thắt người duyệt khi vận hành tự động 24/7, không làm lệch chi phí gom cụm (vẫn 1 lần/batch), không làm méo chỉ số trend như vòng lặp liên tục C, và vẫn giữ nguyên khả năng backtest độc lập.
- **Đánh đổi:** Keyword tự duyệt có độ trễ tối đa 1 chu kỳ lịch cào (chấp nhận được với bài toán theo dõi trend đa ngày) và phụ thuộc chất lượng calibration của ngưỡng `auto_approve_min_score` (cần tinh chỉnh lại sau khi có dữ liệu live theo mục 3.10).
- **Hoàn tác:** Tắt cờ `auto_approve` trong `Keyword proposals -> Settings` sẽ quay về luồng người duyệt 100% ngay lập tức mà không ảnh hưởng dữ liệu hay schema.
