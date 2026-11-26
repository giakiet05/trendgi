# Khảo sát khả thi: thu thập dữ liệu Facebook

> Ngày: 2026-11-25. Trạng thái: nghiên cứu, chưa quyết định. Không có mã production nào được thêm vào repo.
> Liên quan: [ADR-0023](adr/0023-tiktok-automated-captcha-handling.md) (nằm trên nhánh `worktree-tiktok-captcha-research`), [tiktok-automation-signals.md](tiktok-automation-signals.md), [threads-api-notes.md](threads-api-notes.md).

## 1. Phạm vi so với đề cương

Đề cương đã nộp (`De_cuong_chi_tiet_KLTN_QuachGiaKiet.docx`) chốt 3 nguồn: TikTok, YouTube, báo điện tử (RSS). Facebook giống Threads: đây là **mở rộng phạm vi**, phải ghi vào mục "điều chỉnh so với đề cương" trong báo cáo. Nếu làm thì Facebook là phần thêm, không thay cho một nguồn đã có.

## 2. Câu hỏi

Có thể cào Facebook tự động, không cần người trực, theo cách đã làm với TikTok (Patchright + Google Chrome, pacing có jitter, đọc JSON từ response) mà **không đăng nhập** không? Nếu được thì lấy được những gì, và giới hạn nằm ở đâu?

## 3. Thí nghiệm (probe khi chưa đăng nhập)

**Thiết lập.** Đây là script dùng một lần, đặt ở scratchpad, không nằm trong repo. Script chạy trong image có sẵn `thesis-tiktok-scraper:patchright` (Patchright 1.64.4, Google Chrome stable, Xvfb, có giao diện), dùng profile mới, `vi-VN`, `Asia/Ho_Chi_Minh`, IP nhà. Giữa hai target chờ ngẫu nhiên 8–14 giây, mỗi lần cuộn 900–1.500 px. Tổng cộng 2 lượt, khoảng 13 lần điều hướng. Không đăng nhập, không gõ vào ô nào. Thao tác duy nhất là bấm nút đóng (X) của modal.

**Target.** Các Page báo: `congdongvnexpress`, `baotuoitre`, `thanhnien`, `vtv24news`/`vtv24`. Ngoài ra thử trang tìm kiếm bài viết, tab Reels, `m.facebook.com`, `mbasic.facebook.com`, và một vài permalink bài viết/reel lấy từ Page.

### Kết quả

| Bề mặt | Kết quả khi chưa đăng nhập |
|---|---|
| Page công khai (VnExpress, Tuổi Trẻ, Thanh Niên) | HTTP 200. Tải được tên Page, số người theo dõi, phần giới thiệu và **khoảng 3 bài đầu**. Ngay khi tải xong, modal đăng nhập "Xem thêm từ …" hiện lên, **có nút X**. |
| Sau khi đóng modal rồi cuộn | Lấy thêm được 2–3 trang `ProfileCometTimelineFeedRefetchQuery` (GraphQL, mỗi trang 150–420 KB, khoảng 3–4 bài). Tổng cộng **VnExpress 8 bài, Thanh Niên 11 bài**. Đến lần cuộn thứ 3, modal thứ hai "Xem thêm trên Facebook" hiện lên, **không có nút đóng**, kèm banner dưới đáy. Từ đó feed không tải thêm, cuộn thêm 9 lần vẫn không có request GraphQL mới. |
| Nội dung trong response GraphQL | Có đủ các trường cần cho `RawPostEvent`: `message`, `creation_time`, `reaction_count`, `comment_count`, `share_count`, cùng `page_info.end_cursor`/`has_next_page`. Có thể áp lại đúng mô hình response-driven collector của TikTok. |
| Permalink bài viết (`/posts/pfbid…`) | HTTP 200, hiện đầy đủ nội dung bài và thời gian đăng. |
| Permalink reel (`/reel/<id>`) | HTTP 200, hiện caption và tên Page. |
| Tab Reels của Page (`/vtv24news/reels`) | Lỗi "Bạn hiện không xem được nội dung này". Slug này sai (Page VTV24 thật không phải `vtv24news`, còn `vtv24` lại là tài khoản cá nhân của người khác), nên **chưa kết luận được** về tab Reels. |
| Tìm kiếm (`/search/posts?q=…`) | **HTTP 404, trang trống.** Chưa đăng nhập thì không tìm theo keyword được. |
| `m.facebook.com` | Redirect về `www.facebook.com/...?_rdr`, kết quả giống desktop. |
| HTTP thuần (urllib, không trình duyệt) tới www/m/mbasic | **HTTP 400** cho cả ba. Không cào được nếu không có trình duyệt thật. `mbasic` không còn là đường tắt. |
| Captcha / checkpoint / 429 | **Không xuất hiện** trong 13 lần điều hướng. Cookie chỉ có `datr`, `sb`, `wd`. |

Ảnh chụp và `results.json` nằm ở scratchpad của phiên (`.../scratchpad/fbprobe/out*`). Thư mục này tạm thời và có thể bị xóa.

### Diễn giải

- Rào cản chính của Facebook **không phải captcha mà là login wall theo số lượng**: mỗi lần vào một Page chỉ xem được khoảng 8–11 bài mới nhất. Captcha solver và các bài học về pacing của TikTok gần như không giúp được gì ở đây.
- Page báo lớn đăng khoảng 20–60 bài/ngày. Với chu kỳ poll 6 giờ, 8–11 bài chỉ phủ được vài giờ gần nhất. Nhịp poll phải dày hơn (khoảng 1–2 giờ một lần) mới không bị hụt.
- `/search/posts` không dùng được, nhưng `/watch/search` cho chế độ keyword ở mức video/reel (xem lượt 3–4).
- Page báo trên Facebook phần lớn chỉ đăng lại bài báo, mà bài báo thì nguồn RSS đã cào rồi. Giá trị riêng của Facebook (bình luận, bài của người dùng, Group, tìm kiếm) đều nằm sau login.
- Probe chỉ có 13 lần điều hướng từ một IP. Nó **chưa chứng minh** được hành vi khi chạy lặp lại nhiều giờ (rate limit theo IP, `datr` bị đánh dấu, login wall xuất hiện sớm hơn).

### Lượt 3–4: chế độ keyword khi chưa đăng nhập

Keyword thử: `giá vàng`, `iPhone Duo`, hashtag `#giavang`, `#xuhuong`.

| Đường vào | Kết quả |
|---|---|
| `/search/top?q=`, `/search/posts?q=` | HTTP 404. |
| `/search/videos?q=` | `ERR_CONNECTION_REFUSED` (1 lần, chưa chạy lại). |
| **`/watch/search/?q=`** (tìm video/reel) | **HTTP 200.** Dữ liệu SSR có sẵn `creation_time`, `publish_time`, `message`, `video_view_count`, `reaction_count`. Sau khi đóng modal, cuộn tải thêm 1 trang `SearchCometResultsPaginatedResultsQuery`, rồi modal không đóng được chặn lại. Tổng cộng: `giá vàng` 21 video, `iPhone Duo` 7 video. **Kết quả xếp theo độ liên quan, nhiều video cũ vài tháng.** UI có bộ lọc "Ngày đăng" nhưng chưa thử. |
| `/hashtag/<tag>` | HTTP 200 nhưng chỉ có 1–3 bài SSR. Query phân trang `SearchCometInterestsDeepDivePostsListQuery` trả về response rỗng (114 byte) dù có cuộn. |
| Tìm qua search engine (`site:facebook.com <keyword>`) | DuckDuckGo HTML: 3 permalink bài viết, cả 3 đều mở được khi chưa đăng nhập, có đủ nội dung và thời gian đăng. Google (lọc 24 giờ): có kết quả từ Facebook, không gặp captcha ở lượt này, nhưng link bị bọc redirect nên probe chưa trích được. Bing: không có kết quả Facebook. |

Diễn giải: chế độ keyword **làm được nhưng mỏng**. Mỗi keyword lấy được khoảng 7–21 video/reel qua `watch/search`, xếp theo độ liên quan chứ không theo thời gian. Bài viết dạng chữ chỉ tìm được gián tiếp qua search engine (vài link mỗi truy vấn). Bot gửi truy vấn tự động tới Google cũng vi phạm ToS của Google và dễ gặp captcha khi chạy lặp lại.

### Lượt 5–6: bộ lọc "Ngày đăng" và throttle của tìm kiếm

- Khi chưa đăng nhập, thanh bên của `watch/search` có hai bộ lọc: **"Sắp xếp theo"** (lựa chọn: "Mức độ phù hợp" mặc định, **"Mới đây nhất"**) và **"Ngày đăng"**. Giao diện cho phép mở dropdown khi chưa đăng nhập.
- **Chưa áp dụng được bộ lọc nào**, vì tìm kiếm bị throttle trước. Trong khoảng 1 giờ, cùng một IP (mỗi lượt một profile mới):
  - Lượt 3–4: 4 truy vấn `watch/search` (2 lượt cách nhau vài phút) đều chạy.
  - Lượt 5: truy vấn tiếp theo trả "Trang này hiện không hiển thị" (HTTP 200, trang lỗi).
  - Lượt 6, sau 10 phút nghỉ: Page VnExpress và 2 truy vấn `watch/search` chạy lại bình thường.
  - Lượt 5 chạy lại ngay sau đó: 1 truy vấn mở được và hiện dropdown sắp xếp. Lần chạy kế tiếp chỉ vài phút sau thì lại gặp trang lỗi.
- Diễn giải: tìm kiếm khi chưa đăng nhập có **ngân sách rất thấp theo IP, cỡ 2–4 truy vấn trong vài phút**, sau đó bị chặn tạm khoảng 10 phút. Page (seed) không bị ảnh hưởng ở cùng thời điểm. Profile mới không giúp, nên giới hạn gắn với IP chứ không gắn với cookie. Collector phải coi trang "không hiển thị" là tín hiệu throttle để mở circuit breaker, và giãn các truy vấn keyword ra nhiều phút.
- Lượt 7: sau **hơn 40 phút** không gửi truy vấn nào, đúng 1 truy vấn `watch/search` vẫn bị chặn ngay lần tải đầu (`SearchCometResultsInitialResultsQuery` trả HTTP 200 nhưng trang báo "không hiển thị"). Như vậy thời gian chặn **kéo dài dần**: lần đầu khoảng 10 phút, lần sau đã quá 40 phút. Probe dừng ở đây, không thử tiếp.
- Hệ quả cho chế độ keyword: thời gian chặn kéo dài dần nên con số dưới đây chỉ là trần lạc quan, chưa chắc giữ được khi chạy theo lịch. Với khoảng 1 truy vấn mỗi 5 phút, một poll 10 keyword mất gần 1 giờ, mỗi keyword được 7–21 video. Vẫn chạy được theo lịch nhưng chậm. Việc bộ lọc "Mới đây nhất" có lấy được video mới hay không vẫn **chưa kiểm chứng**.

### Lượt 8: keyword qua search engine, rồi mở permalink

Ý tưởng: không gọi tìm kiếm của Facebook (đang bị throttle). Dùng search engine `site:facebook.com <keyword>` kèm bộ lọc thời gian để tìm permalink, rồi mở từng permalink khi chưa đăng nhập. Tách việc *tìm* ra khỏi Facebook.

Probe: 2 keyword (`giá vàng`, `iPhone Duo`) × 6 engine, mỗi truy vấn cách nhau 6–10 giây, IP nhà (đúng IP đang bị Facebook chặn tìm kiếm), profile mới.

| Engine | Kết quả |
|---|---|
| **DuckDuckGo HTML** (`html.duckduckgo.com`, `df=d` = 24 giờ) | 200. Lần lượt 8 và 5 permalink. |
| **DuckDuckGo Lite** (`df=w` = 1 tuần) | 200. Lần lượt 2 và 8 permalink. |
| Google (`tbs=qdr:d`) | Bị chặn ngay: redirect `/sorry/` (captcha), rồi HTTP 429. |
| Brave Search web | 200, có link Facebook nhưng toàn trang Page/profile, không có permalink bài. |
| Startpage | 200, không có link Facebook. |
| Mojeek | 403. |

- Tổng cộng **23 permalink khác nhau**, gồm bài của Page, **bài trong Group công khai** (`/groups/<id>/permalink/<id>`), bài và video của profile cá nhân, và reel/video. Đây là loại nội dung chế độ seed không lấy được.
- Đã mở 6 permalink khi chưa đăng nhập: **cả 6 đều HTTP 200, có nội dung, có `creation_time`** trong HTML, không bị login wall chặn nội dung chính. Kể cả bài trong Group công khai cũng mở được.
- **Độ mới tốt**: 6 bài được mở đều đăng trong khoảng 17 giờ trước lúc probe (24/11 20:34 → 25/11 13:14).
- Sau đó Page VnExpress vẫn tải bình thường. **Permalink và Page không bị ảnh hưởng** bởi throttle của `watch/search`, nên throttle chỉ áp cho tính năng tìm kiếm của Facebook.
- **Nhiễu**: một số kết quả lạc đề (`vàng` trong game, rao bán PC trong group chợ) hoặc ngoài Việt Nam (tiếng Thái, CNET). Processor đã có bước lọc ngôn ngữ và gom cụm nên chịu được, nhưng cần lọc ngôn ngữ ngay ở scraper để đỡ tải.
- Chưa đo: giới hạn của DuckDuckGo khi chạy theo lịch (DDG có trang "anomaly" và HTTP 202 khi nghi bot), số trang kết quả có thể lấy (DDG HTML có nút trang sau), và độ phủ. Chỉ mục của DDG phần lớn lấy từ Bing, nên bài mới chỉ xuất hiện sau khi Bing đã index.

### Các đường keyword chính thức (tra cứu, chưa thử)

- **Meta Content Library API**: có tìm theo keyword (`q`, hỗ trợ `&`, `|`, `-`) trên bài công khai của Page, Group, profile, event. Đây là đúng thứ cần, nhưng phải được duyệt qua ICPSR, phải thuộc tổ chức học thuật đủ điều kiện, và dữ liệu nằm trong môi trường của Meta. Không kịp cho mốc 01/2027.
- **Google Custom Search JSON API**: đã đóng với khách hàng mới từ 01/2026 và ngừng hẳn từ 01/01/2027. Loại.
- **Brave Search API**: API trả phí theo request (có credit miễn phí hằng tháng, nguồn công bố không thống nhất). Hợp lệ hơn việc cào trang kết quả, nhưng lượt 8 cho thấy chỉ mục Brave có ít permalink Facebook, nên chưa chắc đáng tiền.

## 4. Điều khoản và pháp lý

- **Automated Data Collection Terms** của Meta cấm thu thập tự động nếu không có văn bản cho phép trước. API là đường hợp lệ duy nhất.
- **Meta v. Bright Data** (N.D. Cal., 01/2024): tòa nhận định ToS của Facebook/Instagram chỉ ràng buộc người dùng **đang đăng nhập**. Cào dữ liệu công khai khi chưa đăng nhập thì không vi phạm hợp đồng. Meta sau đó rút đơn. Đây là phán quyết cấp quận ở Mỹ, không ràng buộc nơi khác, nhưng là căn cứ mạnh nhất cho hướng không đăng nhập.
- **Cào khi đã đăng nhập** (cookie hoặc tài khoản phụ) là vi phạm ToS trực tiếp, tài khoản dễ bị checkpoint hoặc khóa, và phải xử lý credential. Đề tài loại hẳn hướng này.
- **Việt Nam:** Luật Bảo vệ dữ liệu cá nhân 91/2025/QH15 và Nghị định 356/2025 có hiệu lực từ 01/01/2026. Page báo là tổ chức nên rủi ro thấp. Keyword qua search engine trả về cả bài trong Group công khai và bài của profile cá nhân. Đó là xử lý dữ liệu cá nhân, cần tối thiểu hóa dữ liệu (không lưu tên/ID người bình luận). Chưa kiểm chứng điều khoản miễn trừ cho mục đích nghiên cứu.

## 5. Các phương án

### A. Scraper Patchright khi chưa đăng nhập, chỉ seed Page (response-driven)

Seed (ổn định): mở từng Page, đóng modal đầu, lấy bài từ `ProfileCometTimelineFeedRefetchQuery`, dừng khi gặp modal không đóng được. Keyword: tìm permalink qua DuckDuckGo HTML/Lite (`site:facebook.com <keyword>`, lọc 24 giờ hoặc 1 tuần), rồi mở từng permalink khi chưa đăng nhập để lấy nội dung và `creation_time` (lượt 8). `watch/search` của Facebook chỉ là nguồn phụ, best-effort, vì bị throttle theo IP với thời gian chặn kéo dài dần. Tái dùng engine, pacing và circuit breaker của TikTok, cùng `apps/scraper/shared` để publish sang Kafka (`raw-facebook`).

- Ưu: tự động hoàn toàn, không tài khoản, không credential, không tốn tiền. Rủi ro pháp lý thấp nhất trong các cách cào (có Bright Data làm căn cứ). Kiến trúc giống TikTok, thuận cho phần báo cáo.
- Nhược: khoảng 10 bài mỗi Page mỗi lượt. Keyword phụ thuộc chỉ mục và giới hạn của DuckDuckGo, đồng thời vi phạm ToS của DDG (trang kết quả không dành cho bot). Không có bình luận. Nội dung trùng lặp nhiều với RSS. Phụ thuộc tên query GraphQL nội bộ, Facebook đổi là gãy. Vẫn trái Automated Data Collection Terms ở mức nguyên tắc.
- Công sức ước tính: khoảng 2–3 ngày (engine có sẵn; việc chính là mapper GraphQL, phát hiện login wall và test).

### B. API chính thức (Graph API PPCA / Meta Content Library)

- Graph API **Page Public Content Access** cần App Review với use case được Meta chấp nhận. Meta duyệt rất chặt, và sinh viên làm khóa luận gần như chắc chắn bị từ chối.
- **Meta Content Library** miễn phí cho nhà nghiên cứu thuộc tổ chức học thuật đủ điều kiện, xét duyệt qua ICPSR. Cần trường hoặc giảng viên hướng dẫn đứng tên. Thời gian duyệt thường tính bằng tuần đến tháng. Dữ liệu chỉ dùng trong môi trường của Meta, khó đưa vào pipeline Kafka near-real-time.
- Ưu: hợp lệ hoàn toàn, có thể có cả bình luận. Nhược: không kịp tiến độ (báo cáo cuối kỳ 01/2027) và không hợp với kiến trúc streaming.

### C. Provider bên thứ ba (Apify, Bright Data, …)

- Ưu: nhanh, không phải bảo trì, chịu được quy mô lớn.
- Nhược: tốn tiền theo lượng dữ liệu. Nhiều actor "không cần login" thực chất bị cùng giới hạn khoảng 10 bài, hoặc đòi cookie. Nguồn dữ liệu khó giải thích trong khóa luận (lý do đã bỏ Apify cho TikTok). Kinh nghiệm Euler Stream cho thấy chất lượng provider không đảm bảo.

### (Loại) Cào khi đã đăng nhập bằng tài khoản phụ

Vi phạm ToS trực tiếp, phải xử lý credential, tài khoản dễ bị checkpoint. Không đề xuất.

## 6. Khuyến nghị

Đánh giá ban đầu (lượt 1–2) là chưa nên làm, vì chỉ lấy được bài của Page báo, vốn trùng nhiều với RSS. Ngày 25/11 Kiệt quyết định vẫn làm Facebook để làm dồi dào nguồn dữ liệu, với cơ chế seed + keyword như các scraper khác. Sau lượt 8, hướng đề xuất là **phương án A**:

- **Seed:** danh sách Page, ưu tiên Page nội dung gốc (tin cộng đồng, giải trí, KOL) hơn Page báo. Đọc `ProfileCometTimelineFeedRefetchQuery`, khoảng 10 bài mỗi Page mỗi lượt.
- **Keyword:** DuckDuckGo `site:facebook.com <keyword>` để tìm permalink, rồi mở permalink để lấy bài. Có cả bài trong Group công khai và bài của profile cá nhân. Không dùng `watch/search` làm đường chính.
- **Circuit breaker:** trang "không hiển thị" hoặc login wall ở nội dung chính từ Facebook, và trang anomaly hoặc HTTP 202/403/429 từ DDG, đều dừng target đó và không retry dồn dập.
- **Tối thiểu hóa dữ liệu cá nhân:** với bài của profile cá nhân hoặc trong Group, không lưu tên hay ID người đăng ở dạng rõ.

Trước khi viết module, cần một **soak probe** (chạy lặp lại khoảng 24 giờ theo lịch thật) để đo giới hạn của DDG và Facebook permalink khi chạy liên tục. Khi chốt sẽ lập ADR-0025, ghi rõ: phạm vi chưa đăng nhập, căn cứ vụ Bright Data, nguồn keyword qua search engine, và đây là phần mở rộng so với đề cương.
