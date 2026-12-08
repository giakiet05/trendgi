# ADR-0033: Hạn dùng của keyword proposal và scraper keyword

> Status: Accepted<br>
> Date: 2026-11-30<br>
> Liên quan: [ADR-0014](0014-keyword-proposals-from-topics.md) (proposal từ topic, server là bên duy nhất đổi trạng thái), [ADR-0024](0024-topic-split-join-lifecycle-general-hysteresis.md) (vòng đời topic), v0.8.0-plan.md (local reference: `docs/plans/v0.8.0-plan.md`) mục 3.6, 3.9, Q5, Q12

## Bối cảnh

- Proposal `PENDING` không có hạn. Không ai duyệt thì nó nằm đó mãi, dù sự kiện đã qua.
- `ScraperKeyword` chỉ có `created_at`/`updated_at`. Keyword sinh từ topic của tuần trước vẫn được cào mỗi lượt, tốn quota và thời gian của lượt cào.
- Theo ADR-0014, processor chỉ thêm proposal `PENDING`, còn server là bên duy nhất đổi trạng thái proposal và keyword.
- Trạng thái topic (ACTIVE, DORMANT sau 24 giờ, ARCHIVED sau thêm 7 ngày) đã có từ v0.7, nhưng chỉ để hiển thị. Trend mở trên topic ARCHIVED không bị đóng theo luật nào.

## Quyết định

1. **Một chính sách duy nhất, sửa được trên dashboard.**
   - Collection `keyword_policy`, một document `_id: "current"`.
   - Đọc và ghi bằng `GET/PUT /api/v1/admin/keyword-proposals/policy`. PUT là thao tác ghi nên chỉ admin làm được, và dùng compare-and-set trên `revision`.
   - Lần đọc đầu tiên tự tạo document với giá trị mặc định (Q5, Q12):

     | Trường | Mặc định |
     | --- | --- |
     | `proposal_ttl_hours` | 24 |
     | `expire_proposals_when_topic_inactive` | true |
     | `keyword_ttl_days` | 7 |
     | `keyword_after_topic_inactive_hours` | 24 |
     | `keyword_max_empty_crawls` | 4 |
     | `action` | `DISABLE` |
     | `delete_after_days` | 7 |
     | `max_keywords_per_topic` | 3 |
     | `max_topic_keywords` | 30 |
     | `sweep_enabled` | true |

2. **Vòng quét chạy trong server**, 15 phút một lần (`proposal.Module.Run`), không đổi gì khi `sweep_enabled` tắt.
3. **Proposal `PENDING` chuyển sang `EXPIRED`** (trạng thái cuối, không bao giờ thành keyword), kèm `expired_reason`:
   - `TTL`: quá `proposal_ttl_hours`.
   - `TOPIC_INACTIVE`: topic không còn ACTIVE, tức `last_seen_at` cũ hơn 24 giờ, cùng ngưỡng với `processing/topic_status.py`. Chỉ xét topic live (`namespace: null`).
   - `SUPERSEDED`: topic có proposal mới hơn từ một lần phân tích lại (`created_by_run_id` khác, `created_at` mới hơn).
   - Đổi trạng thái dùng cùng compare-and-set với duyệt tay. Nếu admin duyệt trước thì vòng quét bỏ qua.
4. **Keyword**, chọn luật nào tới trước:
   - `expires_at` (tuỳ chọn, cả keyword USER) đã qua thì dừng với lý do `TTL`.
   - Keyword TOPIC:
     - quá `keyword_ttl_days` tính từ lần bật gần nhất (`activated_at`, không có thì `created_at`) thì `TTL`;
     - topic đã rời ACTIVE thêm `keyword_after_topic_inactive_hours`, tức `last_seen_at + 24h + N giờ`, thì `TOPIC_INACTIVE`;
     - `empty_crawls` đạt `keyword_max_empty_crawls` thì `EMPTY_CRAWLS`.
   - Keyword USER không có `expires_at` thì không bao giờ hết hạn.
5. **Đếm lượt cào rỗng.**
   - Với mỗi `scraper_runs` `COMPLETED` của source đó có query của keyword trong `input.targets`, kết thúc sau lần đánh giá trước (`evaluated_until`) và **trước khi processing run live mới nhất bắt đầu** (bài cần được gán topic trước khi xét):
     - đếm bài có `discovery.query` bằng query, `collected_at` trong khoảng chạy của lượt cào, đang thuộc topic của keyword (`content_items.topic_membership.topic_id`);
     - có ít nhất 1 bài thì `empty_crawls = 0`, cập nhật `last_hit_at`, cộng vào `items_into_topic`; không có thì `empty_crawls + 1`.
   - Processor thêm index `keyword_crawls` (`source`, `discovery.query`, `collected_at`) trên `item_observations` cho truy vấn này.
   - `collected_at` được lưu dạng chuỗi ISO, nên truy vấn so khớp cả chuỗi lẫn ngày.
6. **Hành động** (`action`, áp cho mọi luật của keyword):
   - `NOTIFY`: chỉ ghi `flagged_reason`, keyword vẫn được cào.
   - `DISABLE`: `is_active = false`, ghi `disabled_at`, `disabled_reason`, giữ bản ghi.
   - `DELETE`: như `DISABLE`, rồi xoá sau `delete_after_days`. Keyword do admin tắt (`MANUAL`) không bao giờ bị xoá tự động.
   - Mặc định là `DISABLE`, vì observation giữ `discovery.query`, nên xoá keyword là mất dấu nguồn gốc bài và mất dữ liệu hiệu quả keyword mà việc duyệt bằng LLM (mục 3.7) cần.
7. **Bật lại:** admin bật keyword thì `activated_at = now`, xoá `disabled_*`, `flagged_reason`, `empty_crawls`, và TTL tính lại từ đầu. Admin tắt keyword thì ghi `disabled_reason = MANUAL`.
8. **Vòng đời topic lan sang trend:** trong EVALUATE_TRENDS, trend còn mở mà topic đã ARCHIVED tại thời điểm đánh giá thì đóng với lý do `TOPIC_ARCHIVED`, kèm counter `trends_ended_topic_archived`. Đây là lưới an toàn: thường tín hiệu hoạt động đã đóng trend trước đó.
9. `max_keywords_per_topic` và `max_topic_keywords` nằm trong cùng chính sách, áp dụng lúc duyệt (mục 3.7, ADR-0034).

## Hệ quả

- App chạy theo lịch không còn tích keyword cũ. Số keyword đang chạy bị chặn bởi TTL và các trần.
- Proposal `EXPIRED` vẫn giữ index unique theo query, nên query đó không bao giờ được đề xuất lại. Muốn cào lại thì admin thêm keyword USER.
- Vòng quét chỉ đọc `topics`, `pipeline_runs`, `scraper_runs`, `item_observations`, `content_items`, và chỉ ghi `keyword_proposals`, `scraper_keywords`. Processor không ghi trạng thái, đúng ADR-0014.
- Luật lượt cào rỗng cần lịch chạy thật (scraper và processing) mới có dữ liệu. Trên stack local không bật lịch thì chỉ các luật TTL và topic không còn ACTIVE có tác dụng.

## Bổ sung v0.9 (02/12/2026 — mục 3.13)

- **TTL tính theo giờ & mặc định 24h:** `keyword_ttl_days` đổi sang `keyword_ttl_hours` (mặc định `24`), đọc migrate tự động từ `keyword_ttl_days * 24` nếu tài liệu cũ chưa có trường mới. Bổ sung `user_keyword_default_ttl_hours` (tuỳ chọn, rỗng = không hạn) cho USER keyword.
- **Vòng đời Archive → Restore → Delete sau N ngày:**
  - `action` gom về `ARCHIVE` (mặc định; tài liệu cũ `DISABLE`/`DELETE` tự quy đổi sang `ARCHIVE`) và `NOTIFY`.
  - Keyword hết TTL/topic ngủ/cào trống/bị thay thế (hoặc admin chủ động Archive) được gắn `archived_at`, ẩn vào tab **Archive** trên giao diện Scrapers, có nút **Restore** (`POST /scrapers/:source/keywords/:id/restore`, reset `activated_at` và cấp lại default TTL nếu USER keyword đã quá hạn), và tự xoá sau `keyword_archive_retention_days` (mặc định `7`, `0` = không tự xoá). Keyword tắt tay (`MANUAL`) vẫn ở danh sách chính và không bị tự xoá.
  - Proposal hết hạn (`EXPIRED`) ẩn vào tab **Archive** trên trang Proposals, có nút **Restore** (`POST /keyword-proposals/:id/restore`, đưa về `PENDING` và reset TTL từ `restored_at`), và tự xoá sau `proposal_archive_retention_days` (mặc định `7`, `0` = không tự xoá). Proposal `REJECTED` và `APPROVED` không bao giờ bị tự xoá.
- **Gia hạn theo tín hiệu tự nhiên:** Processor chỉ đề xuất lại query của keyword đã hết hạn/archived trên run live khi topic còn ít nhất `renewal_min_natural_items` (mặc định `3`) bài có `discovery.scope == "seed"`; duyệt lại proposal sẽ tự bật lại (`reactivated = true`) bản ghi keyword cũ thay vì giữ nguyên trạng thái tắt.
