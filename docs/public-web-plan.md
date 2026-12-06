# Kế hoạch site public "Trend Gì"

> Ngày: 06/12/2026 · Quyết định kiến trúc: [ADR-0046](adr/0046-public-site-trendgi-and-trend-publication.md) · Mockup: [canvas](https://claude.ai/artifact/YRSeBsvEGKNjpDyg8fHyvx)

## Mục tiêu

Có một site public read-only tại `trendgi.io.vn` để có người dùng thật và traffic từ search. Admin quản lý được chủ đề nào xuất hiện trên site. Chưa làm kiếm tiền, tài khoản người dùng hay bản tin email.

## Kết quả goal 06/12

Phase 1–4 xong trên nhánh `feat/public-web` (commit local, chưa push). Khác với kế hoạch ban đầu:

- `packages/ui` chỉ gồm token màu và palette nguồn; component React ở lại dashboard vì site public không dùng React, nên không cài `@astrojs/react`.
- Thêm `GET /api/v1/admin/publication/topics/:id` cho panel trên trang chi tiết topic.
- Test của `apps/web` dùng `node --test` có sẵn thay cho vitest và Playwright (chưa được duyệt). Kiểm thử giao diện làm bằng tay trên trình duyệt, chạy với server thật và dữ liệu minh họa.
- Mã lĩnh vực (`NEWS`, `DRAMA`, `ECONOMY`, `TECH`, `ENTERTAINMENT`, `SPORTS`, `LIFESTYLE`) là tạm thời; mục 3.13 chốt mã chính thức thì sửa `apps/web/src/lib/text.ts` và `publication.DomainDrama` theo.
- Service `web` nằm trong `deploy/compose.dev.yaml` với profile `web`, chưa có trong `compose.yaml` production.
- Sau khi xem bằng dữ liệu backtest `bt-66k-v09-prompt-v7-v5`, Kiệt chốt: **site chỉ hiện topic đã thành trend**. Trang chủ chỉ có topic có trend đang mở, lưu trữ chứa trend đã kết thúc, topic chưa từng là trend không có trang. Bỏ luôn `min_items`.

## Phạm vi goal hiện tại (Kiệt chốt 06/12, Option A)

- **Làm:** phase 1–4 bên dưới.
- **Không đụng pipeline:** processor, scraper, Kafka, prompt giữ nguyên.
- **Phần chờ mục khác:** tab "Tăng bất thường" (3.12), chip và trang lĩnh vực cùng luật Drama (3.13), dòng `development` (3.17) được code sẵn nhưng ẩn hoặc để trống cho tới khi các mục đó có dữ liệu.
- **Git:** nhánh `feat/public-web` tách từ `dev`, commit local một dòng theo từng phase. Không push, không PR, không merge.
- **Test:** chỉ chạy local trong Docker compose. Không đụng homeserver, không deploy. Phase 5 để Kiệt làm sau.
- **Dependency đã duyệt:** `astro`, `@astrojs/node`, `@astrojs/react`. Package nào khác phải hỏi trước.

## Tổng quan

| Phase | Nội dung | Phụ thuộc | Ước lượng |
|---|---|---|---|
| 1 | `packages/ui` dùng chung | | 1–1,5 ngày |
| 2 | Server: publication và API public | | 2 ngày |
| 3 | Admin: trang Public site | 2 | 1,5 ngày |
| 4 | `apps/web` bằng Astro | 1, 2 | 3 ngày |
| 5 | Deploy và đăng ký search engine | 4, Kiệt mua domain | 0,5 ngày, cộng thời gian chờ index (ngoài goal) |
| Sau | 3.12 "Tăng bất thường", 3.13 lĩnh vực trong processor | 3.17 merge | Goal riêng |

## Phase 1: `packages/ui`

Mục đích: dashboard và web dùng chung một bộ nhận diện, chỉnh ở một chỗ.

1. Tạo `packages/ui` (TypeScript, không build step riêng; hai app import source qua workspace).
2. Chuyển sang `packages/ui`:
   - `tokens.css`: các biến `:root` và `[data-theme=dark]`, cùng style cơ bản của font.
   - Component nền: `Badge`, `Panel`, `Button`, `SourceDot`, `palette` nguồn, `TimelineChart` và `SourceChart`.
3. `apps/dashboard` import lại từ `packages/ui`. Không đổi class name hay giá trị CSS nào.
4. **Kiểm chứng:**
   - Chụp screenshot bằng Playwright các trang Overview, Trends, Trend detail, Topics ở cả theme sáng và tối, trước và sau khi tách. Hai bộ ảnh phải giống nhau từng pixel.
   - Toàn bộ test hiện có pass: `vitest`, `tsc --noEmit`, `eslint`.

**Done:** admin không đổi giao diện, `packages/ui` có test cho `Badge` và `palette`.

## Phase 2: Server, publication và API public

Code nằm trong package mới `apps/server/internal/publication`, đăng ký route trong `internal/app/app.go`.

### Model và lưu trữ

- Thêm field `publication` vào document `topics`, chỉ server ghi:

  ```
  publication: { mode: AUTO|APPROVED|HIDDEN, pinned: bool, hidden_reason: string|null, by: string, at: time }
  ```

  Topic chưa có field này được coi là `AUTO`.
- Thêm document config `public_site`: `high_risk` (`QUEUE`), `archive_enabled` (true), `channel_name_min_followers` (mặc định 100000).
- Index cần thêm, sau khi kiểm tra index sẵn có: `{"publication.mode": 1}`, và index phục vụ đọc `topic_observations` mới nhất theo topic.

### Luật hiển thị và xếp hạng

- Hàm thuần `Visible(topic, openTrend, rules) Placement`, trả về `RANKED`, `ARCHIVE_ONLY`, `PENDING` hoặc `HIDDEN`. Luật cụ thể ở mục 7 của ADR-0046.
- Hàm thuần `RankHot(current, previous []Observation) []Rank`: xếp theo `items`, tính biến động hạng so với lần đánh giá trước. Topic mới vào bảng thì ghi "mới" thay vì mũi tên.
- Định nghĩa interface `RankingSource` để sau này mục 3.12 cắm metric "Tăng bất thường" vào mà không sửa handler.
- Tên hiển thị là tên topic hiệu lực (`name_override` trước, rồi tới tên do LLM đặt). Story lấy từ phân tích trend mới nhất của topic; topic chưa từng có trend thì lấy `summary` của topic.

### Endpoint admin

Nằm dưới `/api/v1/admin/publication`, có auth và quyền như analytics.

| Method | Path | Việc |
|---|---|---|
| GET | `/topics?view=pending\|live\|hidden` | Danh sách topic kèm placement, lý do và trend đang mở |
| POST | `/topics/:id/approve` | `mode = APPROVED` |
| POST | `/topics/:id/hide` | `mode = HIDDEN`, body bắt buộc có `reason` |
| POST | `/topics/:id/restore` | `mode = AUTO` |
| POST | `/topics/:id/pin`, `/unpin` | Ghim hoặc bỏ ghim (tối đa 3 topic ghim) |
| GET, PUT | `/rules` | Đọc và sửa config `public_site` |
| GET | `/summary` | Các con số cho stat tile và badge trên sidebar |

Mọi thao tác ghi đều ghi `manual_actions`.

### Endpoint public

Nằm dưới `/api/public/v1`. Không có auth, chỉ có GET, cache 60 giây trong bộ nhớ.

| Path | Trả về |
|---|---|
| `/rankings/hot?source=&domain=` | BXH "Hot nhất": hạng, biến động hạng, topic đã ghim đứng trước |
| `/rankings/rising` | 404 cho tới khi mục 3.12 có metric |
| `/topics/:shortId` | Chi tiết topic: story, timeline wave, chuỗi volume, nguồn, sắc thái chủ đạo, bài tiêu biểu, topic liên quan |
| `/archive?month=YYYY-MM&page=` | Topic từng có trend, có phân trang |
| `/days/:date` | Topic có hoạt động trong một ngày |
| `/sitemap` | Danh sách `shortId`, slug, `updated_at` |
| `/stats/today` | Số bài theo nguồn trong ngày |

DTO nằm trong `publication/dto.go` và chỉ chứa các field trong allowlist của ADR-0046. Không bao giờ trả `author.external_id` hay `username`.

### Test

- Table-driven cho `Visible`: đủ mọi tổ hợp mode, NOISE, `topic.hidden`, absorbed, risk của trend đang mở, Drama, có hoặc không có trend đang mở.
- Table-driven cho `RankHot`: hòa số bài, topic mới vào bảng, topic rơi khỏi bảng, chỉ có một lần đánh giá.
- Test handler cho từng endpoint, gồm cả các ca lỗi: 404, `reason` rỗng, ghim quá 3 topic.
- **Test chống lộ dữ liệu:** serialize DTO public của một topic có đủ risk, guidance, author, transcript, rồi assert không có key nào ngoài allowlist.
- **Test tích hợp với Mongo:** ghi `publication`, mô phỏng processor `$set` các field của topic, kiểm tra `publication` vẫn còn.

## Phase 3: Admin, trang Public site

Theo mockup `AdminPublic`.

1. Route `/admin/public` và mục **Public site** trong sidebar thuộc nhóm Analysis, có badge đếm số topic chờ duyệt.
2. Trang gồm 4 stat tile và 4 tab:
   - **Pending review**, **Live**, **Hidden**: mỗi tab là một bảng topic, bên cạnh có panel xem trước.
   - **Rules**: form sửa config.
3. Hide mở modal bắt nhập lý do, dùng lại `ReasonModal` có sẵn.
4. Trang chi tiết topic trong admin có thêm panel "Public site": hiện placement hiện tại và các nút thao tác.
5. Thêm chuỗi i18n tiếng Việt cho các label mới.
6. **Test:** vitest cho trang (render từng tab, gọi action, mở modal), cập nhật test sidebar cho mục mới.

## Phase 4: `apps/web`

Theo mockup `Main`, `TrendDetail`, `HomeMobile` và `TrendMobile`.

### Trang

| Route | Nội dung |
|---|---|
| `/` | Tab "Hot nhất" (tab "Tăng bất thường" ẩn cho tới 3.12), bộ lọc nền tảng qua query string, thống kê theo nền tảng |
| `/chu-de/<slug>-<shortId>` | Trang chủ đề. Slug sai thì 301 về URL đúng |
| `/luu-tru` | Archive theo tháng, có phân trang |
| `/linh-vuc/<slug>` | Topic theo lĩnh vực. Code sẵn, chỉ bật khi 3.13 có dữ liệu |
| `/ngay/<dd-mm-yyyy>` | Topic trong một ngày |
| `/gioi-thieu`, `/phuong-phap`, `/quyen-rieng-tu` | Trang tĩnh. Không nhắc tới Socitrend hay đồ án |
| `/sitemap.xml`, `/robots.txt` | Sinh động từ `/api/public/v1/sitemap` |

### SEO

- Mỗi trang có `<title>` riêng theo dạng `<tên chủ đề> - Trend Gì`, có `meta description` lấy từ `development` hoặc `summary`, có canonical, có Open Graph và Twitter card.
- JSON-LD loại `Article` cho trang chủ đề, loại `BreadcrumbList` cho breadcrumb.
- Ảnh OG giai đoạn đầu dùng ảnh mặc định. Ảnh sinh riêng cho từng chủ đề để sau.
- IndexNow để sau, làm cùng phase 5, vì cần domain thật.

### Kỹ thuật

- Astro SSR với adapter Node. Chart và nút chia sẻ dùng React island, chart lấy từ `packages/ui`.
- Gọi API qua biến môi trường `PUBLIC_API_URL`, trỏ tới mạng nội bộ Docker.
- Gửi `Cache-Control: public, s-maxage=300, stale-while-revalidate=600`.
- Giao diện sáng/tối theo `prefers-color-scheme`, có nút đổi theme. Ở mobile phải bấm được, vùng chạm tối thiểu 44px.
- Logging có cấu trúc bằng logger tích hợp sẵn của Node hoặc Astro. Thêm Pino thì phải hỏi trước, vì Pino chưa có trong danh sách dependency đã duyệt.
- Dockerfile multi-stage, image chạy Node LTS. Thêm service `web` vào compose local.

### Test

- vitest: tạo và parse slug, map DTO sang props, sinh sitemap.
- Playwright smoke: trang chủ, trang chủ đề, redirect khi slug sai, 404, viewport mobile.

## Phase 5: Deploy và search engine (ngoài goal)

1. Thêm service `web` vào `deploy/compose.yaml`. Chỉ `web` được Coolify gắn domain `trendgi.io.vn`.
2. Đặt Cloudflare trước `web`: proxy, HTTPS, cache theo header.
3. **Phần Kiệt làm tay** (đã giải thích ở chat ngày 05/12):
   - Google Search Console: xác minh domain bằng bản ghi DNS TXT, nộp sitemap, request indexing trang chủ. Mục đích là báo cho Google biết site tồn tại và theo dõi tình trạng index.
   - Bing Webmaster Tools: import từ Search Console. Bing còn cung cấp kết quả cho DuckDuckGo, Yahoo và ChatGPT search.
   - Cốc Cốc webmaster.
4. Kiểm tra sau deploy: `site:trendgi.io.vn` trên Google, Lighthouse (SEO ≥ 95, Performance ≥ 85 trên mobile), Rich Results Test cho JSON-LD.

## Ngoài phạm vi (làm sau)

- Tự đăng digest "Trend hôm nay" lên Threads, Facebook, TikTok.
- Bản tin email hoặc Telegram. Form trong mockup chỉ để giữ chỗ.
- Tài khoản người dùng, alert theo keyword, gói trả phí.
- Thống kê lượt xem từng chủ đề (cân nhắc Plausible hoặc Umami tự host).

## Câu hỏi còn mở

1. Ngưỡng `channel_name_min_followers`: 100k có hợp lý cho mọi nền tảng không, hay nên đặt ngưỡng riêng cho TikTok, YouTube, Facebook?
2. `entities` chưa phân loại người với tổ chức. Tạm thời chỉ hiện entity có trong tên topic hoặc `key_events`. Cách sạch hơn là thêm `entity_type` vào prompt trend, làm cùng 3.13.
