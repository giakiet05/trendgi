# ADR-0040: Seed Facebook là Group công khai

> Status: Accepted<br>
> Date: 2026-12-02<br>
> Mở rộng: [ADR-0028](0028-facebook-signed-in-session-and-images.md) (seed Page, session đăng nhập), [ADR-0025](0025-facebook-logged-out-scraper.md)<br>
> Liên quan: v0.9.0-plan.md (local reference: `docs/plans/v0.9.0-plan.md`) mục 3.3, v0.8.0-plan.md (local reference: `docs/plans/v0.8.0-plan.md`) mục 3.13

## Bối cảnh

- Seed Facebook chỉ là Page. Bài trong Group chỉ lọt vào qua tìm kiếm keyword (parser đã ghi trường `group`).
- Thảo luận thật và sự kiện thường nổ trong Group trước Page. Cào thẳng Group giúp Facebook bớt phụ thuộc keyword.
- Group có bài của cá nhân, nên phải giữ luật tối thiểu hoá dữ liệu như bài keyword: không lưu tên người đăng.

## Quyết định

1. **Group là một seed Facebook, cùng bảng seed với Page.** Khoá seed là `groups/<ID số hoặc vanity>`, tức đường dẫn của URL Group. Không thêm trường `kind` hay `channel_config`: tiền tố `groups/` đủ phân biệt, và không phải đổi contract, schema hay lịch chạy.
   - Server, `scraper_shared` và CLI cùng nhận `^(?:[a-z0-9.]{2,100}|groups/[a-z0-9._-]{2,100})$` sau khi bỏ `@` và chuyển chữ thường.
   - Dashboard nhận cả link dán nguyên (`https://www.facebook.com/groups/<id>/posts/...`) rồi chuẩn hoá về `groups/<id>`. Danh sách seed ghi rõ Page hay Group.
2. **Thu như Page:** mở `https://www.facebook.com/groups/<id>/?sorting_setting=CHRONOLOGICAL` (mới nhất trước), đọc bài trong SSR, rồi cuộn và đọc response GraphQL có tên chứa `GroupsCometFeed`. Giới hạn số bài, nhịp chờ, budget và các điểm dừng (login wall, throttle, checkpoint) dùng chung với Page.
3. **Dữ liệu cá nhân:** bài từ seed Group có `surface: group_feed`, `discovery` vẫn là `TARGET_ACCOUNT` / `SEED`. Người đăng là cá nhân thì chỉ giữ pseudonym có salt. Page đăng vào Group (có `delegate_page`) thì giữ tên như mọi bài của Page.
4. **Chỉ Group công khai.** Group kín không hiện bài nên fail target với `NO_POSTS_OBSERVED`. Scraper không bao giờ xin vào Group.

## Hệ quả

- Thử ngày 02/12/2026 trên Group công khai `1179298712550391`, chưa đăng nhập: 7 bài trong khoảng 10 giờ gần nhất, đúng thứ tự mới nhất trước, rồi dừng ở login wall. Khi có session thì cuộn được tới `FACEBOOK_SEED_LIMIT`; phần này chưa thử vì session local đã hết hạn.
- Cuộn feed Group bằng acc clone có thể dễ bị checkpoint hơn Page (ADR-0028). Bắt đầu với 5–10 Group lớn, liên quan tới trend; theo dõi lỗi `AUTH_REQUIRED` và `FACEBOOK_THROTTLED` của từng lượt.
- Bài trong Group có nhiều nội dung tái đăng và câu view. Phải theo dõi tỷ lệ junk và tỷ lệ outlier của bài `group_feed` sau vài lượt chạy theo lịch.
- Tên GraphQL `GroupsCometFeed…` là quan sát thực tế, Facebook có thể đổi. Khi đó số response bắt được (`response_count` trong log `page_collection_stopped`) về 0 và chỉ còn bài trong SSR.
