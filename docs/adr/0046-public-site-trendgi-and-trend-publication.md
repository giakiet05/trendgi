# ADR-0046: Site public "Trend Gì" và quản lý xuất bản chủ đề

> Status: Accepted<br>
> Date: 2026-12-06<br>
> Liên quan: [ADR-0037](0037-topic-as-central-object.md) (topic là đối tượng trung tâm), [ADR-0043](0043-tiered-topic-trend-naming-and-on-story-lifecycle.md), v0.9.1-plan.md (local reference: `docs/plans/v0.9.1-plan.md`) mục 3.12–3.17, public-web-plan.md (local reference: `docs/plans/public-web-plan.md`), [mockup](https://claude.ai/artifact/YRSeBsvEGKNjpDyg8fHyvx)

## Bối cảnh

Toàn bộ giao diện hiện nằm dưới `/admin` trong dashboard React SPA có auth. Người ngoài không xem được, và search engine không index được: HTML ban đầu gần như rỗng, nội dung nằm sau đăng nhập. Mục tiêu mới (Kiệt chốt 05/12/2026) là **có người dùng thật và traffic từ search**. Kiếm tiền để sau.

Các ràng buộc:

- **Pháp lý:** site đăng lại nội dung bài viết sẽ bị coi là "trang thông tin điện tử tổng hợp" (NĐ 147/2024) và phải xin giấy phép. NĐ 13/2023 cấm public dữ liệu cá nhân. Site public vì vậy chỉ hiện số liệu tổng hợp, tóm tắt và link về bài gốc.
- **Định vị:** site trông như một sản phẩm bình thường. Không nhắc tới Socitrend hay đồ án ở bất kỳ đâu trên site public.
- **Khám phá kiểu SocialTrend (mục 3.12–3.16):** trang chủ có hai bảng xếp hạng ("Hot nhất" và "Tăng bất thường"), lọc theo lĩnh vực, hiện hạng và biến động hạng. Học cách khám phá, không chép giao diện hay taxonomy của họ.
- **Tên (mục 3.17):** trend dùng tên topic. Diễn biến nằm ở story (`summary`, `key_events`, `development`).
- **Giao diện:** giữ bộ nhận diện của admin (token màu, Be Vietnam Pro, badge, palette nguồn), chỉ đổi bố cục.

Ba hướng kỹ thuật đã cân nhắc:

- **A. Thêm route public vào SPA hiện tại.** Nhanh nhất, nhưng SPA gần như không SEO được, và code public lẫn với code admin.
- **B. App mới `apps/web` bằng Astro SSR + React islands.** HTML render sẵn, tái dùng được component React của dashboard, tách bạch với admin. Đổi lại phải thêm dependency và một container.
- **C. Go server render `html/template`.** Không thêm dependency nhưng mất khả năng dùng chung component và chart với admin, UI làm thủ công.

## Quyết định

Chọn **B**.

1. **Brand và domain.** Site public mang tên **Trend Gì**, chạy ở `trendgi.io.vn`. Socitrend chỉ là tên hệ thống nội bộ và tên trong khóa luận.
2. **`apps/web`**: Astro, chế độ SSR với adapter Node. Chart vẽ bằng SVG ngay trên server, nên không cần React island; script phía trình duyệt chỉ có nút đổi theme và nút sao chép link. Không có login. Mọi trang đều render HTML phía server.
3. **`packages/ui`**: tách token màu (gồm màu badge và màu nguồn) và palette nguồn ra khỏi `apps/dashboard`. Dashboard import lại từ đây; component React giữ trong dashboard vì site public không dùng React. **Giao diện admin không được đổi**, kiểm chứng bằng screenshot trước và sau khi tách.
4. **Đơn vị hiển thị là topic (chủ đề), không phải trend.**
   - Mỗi card và mỗi trang chi tiết là một topic.
   - Trend là trạng thái của topic ("Đang lên", "Đỉnh điểm", "Hạ nhiệt"), hiện bằng badge. Các đợt (wave) và các trend đã kết thúc hiện thành timeline bên trong trang chủ đề.
   - Lý do: bảng "Hot nhất" gồm cả topic chưa từng mở trend (mục 3.12); topic là đối tượng trung tâm (ADR-0037); tên trend chính là tên topic (mục 3.17); một chủ đề có một URL suốt đời, tốt cho SEO.
5. **API public trong Go server hiện có**, không dựng backend mới:
   - Package mới `internal/publication`, đăng ký nhóm route `/api/public/v1/*`. Không có auth, chỉ có GET.
   - Mọi response dùng **DTO allowlist riêng**, không tái dùng struct của analytics.
   - `apps/web` gọi API này qua mạng nội bộ Docker. Proxy chỉ mở `apps/web` ra internet.
   - Server cache response trong bộ nhớ khoảng 60 giây. Astro gửi `Cache-Control` để Cloudflare cache tiếp.
   - Site public không tự viết logic xếp hạng riêng. Nó đọc đúng metric mà admin dùng cho BXH của mục 3.12.
6. **Trạng thái xuất bản** lưu ở field `publication` trên document **`topics`**. Chỉ server được ghi field này, giống cách `hidden` và `category_override` đang làm:
   - `mode`: `AUTO` (mặc định), `APPROVED` hoặc `HIDDEN`; thêm cờ `pinned`, `hidden_reason`, `by`, `at`.
   - Mọi thao tác ghi vào `manual_actions` (subject `TOPIC`).
   - Luật cho `AUTO` lưu ở document config `public_site` trong Mongo, chỉnh qua admin: `high_risk` (`QUEUE` hoặc `HIDE`), `archive_enabled`, `channel_name_min_followers`.
   - Đã kiểm tra: processor cập nhật topic bằng `$set` từng field, không ghi đè nguyên document, nên `publication` không bị mất sau mỗi run.
7. **Luật hiển thị**, áp dụng ngay trong server. **Chỉ topic đã thành trend mới công khai** (Kiệt chốt 06/12): topic chưa từng có trend không bao giờ hiện, kể cả khi admin duyệt.
   - Không bao giờ hiện: topic `NOISE`, topic chưa phân tích, topic bị ẩn trong admin (`topic.hidden`), topic `HIDDEN`, topic đã bị absorb, topic chưa từng có trend dùng được.
   - Trend đã kết thúc (không còn trend đang mở): chỉ nằm trong lưu trữ (`archive_enabled`).
   - `APPROVED`: luôn hiện.
   - `AUTO` mà trend đang mở có `risk = HIGH`: vào hàng chờ duyệt (hoặc tự ẩn nếu `high_risk = HIDE`).
   - `AUTO` có lĩnh vực **Drama** (mục 3.13): luôn vào hàng chờ duyệt, bất kể risk, vì Drama gần như luôn gắn với người thật có tên.
   - `AUTO` còn lại có trend đang mở: lên BXH. Không còn ngưỡng số bài: trend là chủ đề vừa bùng lên so với chính nó nên thường còn nhỏ, ngưỡng sẽ loại đúng những gì người xem muốn thấy.
   - Trend `DISMISSED` hoặc gắn nhãn `FALSE_ALARM` không hiện thành badge hay wave trên site, nhưng không làm ẩn topic.
8. **Tên và nội dung không ghi đè.** Site hiện đúng tên topic mà admin đang thấy (`topic.name_override` nếu có, ngược lại là tên do LLM đặt) và story mới nhất. Admin chỉ có 3 việc: duyệt, ẩn, ghim. Chủ đề đọc thấy sai thì ẩn, không viết lại. Không thao tác nào của site public được sửa `topic.name`.
9. **Phạm vi dữ liệu public.**
   - **Cho xem (cập nhật 06/12/2026 theo yêu cầu của Kiệt):**
     - Định danh: tên, lĩnh vực, hạng và biến động hạng, trạng thái trend hiện tại, timeline các wave.
     - Story & hành động: `development`, `summary`, `key_events`, `entities` (loại bỏ tên người), `guidance` (Marketing & Quản trị xã hội: stance, độ tin cậy, rationale, actions), `recommendations`, `risk`.
     - Sắc thái: `sentiment_choice` và `sentiment_breakdown` (tỷ lệ Tích cực / Trung lập / Tiêu cực), ghi rõ là đánh giá tự động.
     - Số liệu & biểu đồ: `latest_score` (điểm TrendScore và phân rã `B, V, S, C, E` kèm trọng số), `engagement` (tổng tương tác/lượt xem tách theo nền tảng), `dynamics` (số kênh, bài đầu tiên, tỷ lệ ngoài seed, khung 6h — không lộ handle kênh nhỏ), `daily` theo nền tảng, chuỗi `z_series`, chuỗi `volume`.
     - tối đa 5 bài tiêu biểu, mỗi nền tảng một bài (tiêu đề, nguồn, tên kênh, ngày, link gốc) và bình luận nổi bật đã ẩn danh hoàn toàn người viết.
   - **Không cho xem:** email/ghi chú admin, trạng thái `publication`, `on_story`, mọi dữ liệu pipeline và cluster, nội dung thô bài viết (text, transcript, OCR, ảnh), danh tính người bình luận.
   - **Tên kênh trong bài tiêu biểu:** báo thì hiện tên báo. Kênh mạng xã hội cũng hiện tên (Kiệt chốt 27/12/2026, `channel_name_min_followers = 0`). Trước đó chỉ hiện khi có từ 100.000 người theo dõi, nên kênh YouTube và Facebook luôn bị ẩn vì không cào được số này. Đặt ngưỡng lớn hơn 0 trên admin web thì kênh nhỏ hơn hoặc không rõ số người theo dõi lại ghi "tài khoản công khai".
10. **Bảng xếp hạng.**
    - **"Hot nhất"** chỉ gồm topic có trend đang mở, xếp theo số bài ở lần đánh giá gần nhất (`topic_observations.items`). Biến động hạng so với lần đánh giá trước đó. Đây là khác biệt có chủ đích với mục 3.12 (BXH "Hot nhất" của admin gồm cả topic chưa thành trend).
    - **"Tăng bất thường"** dùng metric của mục 3.12. Chưa có 3.12 thì tab này ẩn.
    - Cửa sổ đo chính thức chốt ở mục 3.12. Site luôn ghi rõ "cập nhật lúc" và khoảng thời gian.
11. **URL ổn định cho SEO:**
    - `/chu-de/<slug>-<short-id>`: slug sinh từ tên topic, `short-id` lấy từ id topic. Server tìm theo `short-id`. Slug sai (ví dụ do topic đổi tên) thì trả 301 về URL đúng. Trang không bị xóa khi trend kết thúc.
    - `/linh-vuc/<slug>` cho từng lĩnh vực của mục 3.13.
    - `/ngay/<dd-mm-yyyy>`, `/luu-tru`, `/sitemap.xml`, `/robots.txt`.

## Hệ quả

- Admin có thêm trang **Public site** (các tab Pending review, Live, Hidden, Rules) và một panel xuất bản trên trang chi tiết topic.
- **Thêm dependency** (Kiệt duyệt 06/12): `astro` 7.4.13 và `@astrojs/node` 11.1.14 (phát hành 18/11/2026, `npm audit` sạch). `@astrojs/react` đã được duyệt nhưng không cần dùng. Đây là framework chính của `apps/web`, chọn vì SEO cần render phía server. Next.js cũng làm được nhưng nặng hơn nhiều so với nhu cầu. Thêm một container Node nhỏ (khoảng 100–150 MB RAM).
- **Không đụng pipeline:** processor, scraper và Kafka không đổi. Phần cần pipeline (metric "Tăng bất thường" ở 3.12, gán lĩnh vực ở 3.13) làm ở goal sau.
- **Phụ thuộc mục 3.13:** chưa có `topic.domain` thì site ẩn chip và trang lĩnh vực, và luật Drama chưa có hiệu lực.
- **Mục 3.17 đã vào `dev` (PR #165, 06/12):** trend phân tích bằng `trend-analysis-v7` có `development`; trend phân tích trước đó để trống dòng diễn biến.
- **Topic bị split hoặc absorb** sẽ đổi id hoặc biến mất. Topic bị absorb thì URL cũ trả 301 sang topic nhận. Trường hợp split chấp nhận tạo trang mới, chờ continuity của mục 3.7.
- **Rủi ro nội dung:** tóm tắt LLM có thể sai. Giảm rủi ro bằng hàng chờ cho HIGH risk và Drama, nút ẩn trong admin, và dòng ghi chú "tóm tắt tự động" trên site.
- Admin vẫn ở domain riêng (`admin.` hoặc domain hiện tại), có `noindex`. Site public không link sang admin.
