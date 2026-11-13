# Từ lệnh "cào" đến message trong Kafka: đi qua scraper bằng ví dụ thật

> Viết ngày 13/11/2026, dựa trên code hiện tại ở `apps/scraper/` và `apps/server/internal/scraper/`. Số liệu thật lấy từ bộ dữ liệu `trend_dataset` (66.817 observation, cào từ 03/11 13:21 đến 04/11 13:01 UTC).
>
> Tài liệu gốc chi tiết hơn: [scraper-architecture.md](scraper-architecture.md), [scraper-data-flow.md](scraper-data-flow.md), [scraper-run-control.md](scraper-run-control.md), README của từng scraper. Phần tiếp theo của pipeline: [pipeline-walkthrough.md](pipeline-walkthrough.md).

---

## 0. Bức tranh tổng trong 30 giây

```text
Dashboard ──"Chạy TikTok"──▶ Backend (Go) ──POST /internal/polls──▶ tiktok-scraper (Python)
    ▲                           │  ▲                                     │
    │  GET mỗi 2 giây           │  │ GET /internal/polls/{id} mỗi 2 giây │ mở trang, cuộn, đọc dữ liệu
    └───────────────────────────┘  └─────────────────────────────────────┤
                                                                          ▼
                                                 Kafka: raw-tiktok (từng bài) + source-health (kết quả lượt cào)
                                                                          │
                                                                          ▼
                                                               Processor INGEST (đọc sau)
```

Có **4 scraper độc lập**: News, YouTube, Threads, TikTok. Mỗi scraper là một container riêng. Cả 4 có chung một khung xử lý, nhưng cách lấy dữ liệu thì rất khác nhau:

| Nguồn | Lấy bằng gì | Độ khó |
|---|---|---|
| **News** | Đọc RSS của báo (HTTP thường) | Dễ: báo *muốn* bị đọc |
| **YouTube** | YouTube Data API chính thức (có API key) | Trung bình: phải canh quota |
| **Threads** | Chromium thật, **đã đăng nhập**, đọc HTML của từng thẻ bài | Khó: phải giữ session, né checkpoint |
| **TikTok** | Chromium thật, **nghe lén response mạng** mà trang tự tải | Khó nhất: CAPTCHA, giới hạn search, cần giả nhịp người dùng |

Nguyên tắc xuyên suốt: **scraper chỉ thu thập.** Nó không lọc ngôn ngữ, không đoán chủ đề, không đếm trend. Những việc đó thuộc Processor. Scraper chỉ đảm bảo ba điều: cào đúng thứ được bảo, ghi rõ *cào bằng cách nào*, và báo thật khi cào không trọn vẹn.

### Từ điển nhanh

| Từ | Nghĩa | Ví dụ |
|---|---|---|
| **run / poll** | Một lượt cào của một nguồn. Backend gọi là *run*, scraper gọi là *poll*, nhưng là cùng một việc | "Run TikTok lúc 9h" |
| **target** | Một mục tiêu trong lượt cào: một **seed** hoặc một **keyword** | `@vtv24news`, `"giá vàng"` |
| **seed** | Kênh mình chủ động theo dõi. Scraper vào thẳng trang của kênh | Kênh YouTube VTV24, trang RSS của VnExpress |
| **keyword** | Từ khóa tìm kiếm. Scraper gõ vào ô search của nền tảng | `"bigbang hà nội"` |
| **scope** | Bài đến từ đâu: `seed` (từ kênh seed) hoặc `expanded` (từ search) | |
| **observation** | Một lần nhìn thấy một bài. Cùng bài cào 2 lần thì có 2 observation | |
| **source-health** | Kết quả kỹ thuật của một lượt cào: HEALTHY / DEGRADED / DOWN | |
| **deadline / budget** | Thời gian tối đa cho cả lượt cào và cho từng target | Poll 1 giờ, mỗi keyword 5 phút |

---

## 1. Ai ra lệnh cào?

Code: `apps/server/internal/scraper/service/run_service.go`.

### 1.1 Seed và keyword nằm ở Backend, không nằm ở scraper

Danh sách seed và keyword lưu trong MongoDB của Backend (`scraper_seed_channels`, `scraper_keywords`). Mày sửa chúng trên dashboard. Khi cần chạy độc lập, scraper vẫn có `seeds.json` và `keywords.json`, nhưng **chỉ CLI đọc hai file này**. Lúc chạy thật qua API, scraper không đọc file nào: nó nhận danh sách target đầy đủ trong từng lệnh.

> Mỗi keyword có field `origin`: `USER` (mày tự thêm) hoặc `TOPIC` (sinh ra từ một topic). `TOPIC` chuẩn bị sẵn cho vòng lặp sau này: phát hiện topic xong thì tự thêm keyword để cào sâu hơn. Hiện chưa có code nào tạo keyword `TOPIC`.

### 1.2 Một lượt cào bắt đầu thế nào

1. Mày bấm "Run" trên dashboard, chọn phạm vi: tất cả, chỉ seed, hoặc chỉ keyword. News chỉ có seed.
2. Backend **chụp lại** (freeze) danh sách target đang active cùng các tùy chọn (runtime overrides) vào bản ghi run. Sửa cấu hình sau lúc này không ảnh hưởng run đang chạy.
3. Backend gửi `POST /internal/polls` tới scraper của nguồn đó, kèm một `command_id` dạng UUIDv7:

   ```json
   {"command_id": "01900000-…", "targets": [
       {"kind": "SEED", "target_key": "vtv24news", "display_name": "VTV24"},
       {"kind": "KEYWORD", "query": "giá vàng"}],
    "options": {"seed_item_limit": 100}}
   ```

4. Scraper trả `202 Accepted` kèm `poll_id`. **202 chỉ có nghĩa là "đã nhận lệnh"**, chưa nói lên gì về kết quả cào.
5. Backend có một tracker, cứ **2 giây** hỏi `GET /internal/polls/{poll_id}` một lần để lấy tiến độ và lưu vào Mongo. Dashboard cũng hỏi Backend mỗi 2 giây. Không chỗ nào dùng SSE hay WebSocket.

**Chống gửi trùng lệnh:** gửi lại cùng `command_id` với cùng nội dung thì nhận lại poll cũ, không cào lần hai. Cùng `command_id` mà nội dung khác thì bị từ chối với lỗi `409 COMMAND_ID_REUSED`.

**Mỗi nguồn chạy tối đa một run cùng lúc** (có unique index trong Mongo). Ở phía scraper, hàng đợi chỉ cho 1 poll chạy và 1 poll chờ. Lệnh thứ ba bị trả lỗi "busy".

> **Lịch tự động chưa chạy thật.** Backend đã lưu cấu hình lịch (`Schedule`: mốc trong ngày và chu kỳ), nhưng chưa có scheduler tự kích hoạt run khi đến hạn. Hiện mọi run đều do người bấm.

### 1.3 Tạm dừng, chạy tiếp, hủy

Ba lệnh `pause`, `resume`, `cancel` đi từ dashboard qua Backend tới scraper. Scraper **không giết thread**. Nó kiểm tra lệnh ở các điểm an toàn: trước target tiếp theo, trước item tiếp theo, trước cú cuộn tiếp theo.

- **Pause:** giữ nguyên browser, phần dedup và buffer trong RAM. Thời gian đã pause **không bị trừ** vào ngân sách thời gian.
- **Cancel:** gửi nốt buffer lên Kafka rồi mới xác nhận `CANCELLED`. Bài đã vào Kafka thì không rút lại được.
- **Scraper bị restart giữa chừng:** mọi trạng thái trong RAM mất hết. Backend ghi run đó là `UNKNOWN/POLL_UNAVAILABLE`.

---

## 2. Khung chung của mọi scraper

Code: `apps/scraper/shared/src/scraper_shared/` (worker, batches, kafka, media, transcripts).

Một poll của bất kỳ nguồn nào đều chạy theo khung sau:

```text
mở công cụ (browser / HTTP client)
for từng target:
    nghỉ một khoảng ngẫu nhiên giữa các target
    cào target trong ngân sách thời gian của nó:
        lặp: lấy thêm bài → tạo event → (phụ đề) → dedup → bỏ vào buffer
             buffer đủ 50 bài → (tải ảnh) → gửi Kafka → chờ Kafka xác nhận
        dừng khi: đủ số bài | hết bài mới | hết giờ
    ghi kết quả target: hoàn tất / timeout / lỗi
gửi nốt buffer
tính health của cả lượt → gửi source-health
```

### 2.1 Ba tầng giới hạn thời gian (deadline)

| Tầng | Mặc định (Threads/TikTok/YouTube) | Hết giờ thì sao |
|---|---|---|
| Cả poll | 3.600 giây (1 giờ) | `POLL_TIMEOUT`: dừng mọi target còn lại |
| Mỗi seed | 180 giây | `TARGET_TIMEOUT`: **giữ** bài đã lấy, đánh dấu target lỗi, chuyển sang target tiếp |
| Mỗi keyword | 300 giây | như trên |
| Mỗi thao tác browser hoặc request | 30 giây | cũng bị cắt theo deadline còn lại của target |

Deadline tính bằng đồng hồ monotonic, nên chỉnh giờ hệ thống không làm sai. Mọi thao tác chờ (cuộn, đợi tải, nghỉ giữa target) đều bị cắt theo deadline nào đến sớm hơn.

### 2.2 Dedup trong một poll

Trong một poll, mỗi bài (`external_id`) chỉ gửi **một lần**, và giữ **đường phát hiện đầu tiên**. Ví dụ: bài A xuất hiện trong kênh seed trước, sau đó lại hiện trong search "bigbang". Bài A vào Kafka với `scope = seed`, không có thêm bản `expanded`. Seed được chạy trước keyword.

Hai poll **khác nhau** thì không dedup với nhau. Bài cào lại lần sau là một observation mới, và điều này có chủ đích: lần sau mang số view/like mới. Processor gộp các observation thành item. Trong bộ dữ liệu thật: 65.251 bài chỉ thấy 1 lần, 640 bài thấy 2 lần, 90 bài 3 lần, 4 bài 4 lần.

### 2.3 Gửi lên Kafka theo lô nhỏ

- Buffer tối đa **50 bài** thì flush. Các nguồn social cũng flush sau mỗi lượt quét trang, kể cả khi chưa đủ 50. Nhờ vậy cào lâu vẫn thấy dữ liệu chảy vào Kafka dần dần.
- **Mỗi bài là một message Kafka riêng**, không phải một message chứa mảng 50 bài.
  - Topic theo nguồn: `raw-news`, `raw-youtube`, `raw-threads`, `raw-tiktok`.
  - Key: `nguồn:external_id`, ví dụ `tiktok:7704135893359037716`.
- Producer bật `acks=all` và `enable.idempotence=true`: Kafka phải xác nhận ghi xong mới tính.
- Counter `items_published` **chỉ đếm bài Kafka đã xác nhận**, không đếm bài vừa parse.
- Nếu một lô gửi lỗi mà không chắc Kafka đã nhận hay chưa, scraper **không gửi lại**, để tránh trùng. Run kết thúc `FAILED/PUBLISH_FAILED`.

### 2.4 Ảnh và phụ đề (làm giàu dữ liệu, tùy chọn)

- **Ảnh** (`download_images`): thumbnail và ảnh đính kèm được tải về, lưu vào MinIO theo hash SHA-256 (`images/sha256/<hash>`). Ảnh trùng thì không lưu lại. Event chỉ chứa **tham chiếu** tới ảnh, không chứa bytes. Tải ảnh lỗi thì **vẫn giữ bài**, health chỉ bị hạ xuống DEGRADED.
- **Phụ đề** (TikTok, YouTube): chỉ lấy **phụ đề có sẵn** của video, tiếng Việt, ưu tiên phụ đề người làm thủ công hơn phụ đề tự động. Không tải video, không chạy nhận dạng giọng nói. Bị 403/429/CAPTCHA, hoặc lỗi 3 lần liên tiếp, thì ngừng lấy phụ đề cho đến hết poll, nhưng vẫn cào bài tiếp.

> Bộ dữ liệu 66k được cào ngày 03–04/11, **trước khi** tính năng phụ đề lên production (07/11). Vì vậy 0 observation trong bộ này có phụ đề.

### 2.5 Health cuối lượt

| Health | Khi nào |
|---|---|
| **HEALTHY** | Mọi target hoàn tất, không lỗi gì |
| **DEGRADED** | Có dữ liệu nhưng có target lỗi/timeout, hoặc ảnh tải hỏng |
| **DOWN** | Không target nào xong và không có bài nào |

Lưu ý: run `COMPLETED` **không đồng nghĩa** cào thành công. Một run có thể "hoàn tất" mà health là `DOWN`. Ngược lại, một lượt cào rỗng không có nghĩa là nguồn hỏng.

---

## 3. Từng nguồn cào thế nào

### 3.1 News: đọc RSS

Code: `apps/scraper/news/src/news_scraper/collector.py`.

Mỗi seed là **một tờ báo**, không phải một kênh.

1. **Tìm feed.** Nếu báo khai báo `rss_index_url` (trang liệt kê các feed, ví dụ `https://vnexpress.net/rss`), scraper tải trang đó và nhặt mọi link `.rss` cùng tên miền. Nếu báo khai báo sẵn `feed_urls` thì dùng luôn.
   - Ví dụ thật: **23 tờ báo → 667 feed** theo chuyên mục (`vnexpress.net/rss/phap-luat.rss`, `vtv.vn/rss/…`).
2. **Tải feed song song** theo từng đợt (wave), mỗi đợt tối đa `worker_count` feed. Feed nào xong thì **gửi Kafka ngay**, không chờ các feed khác.
3. **Dedup theo URL bài trong cả run.** Một bài nằm ở cả feed "Thời sự" lẫn "Pháp luật" chỉ gửi một lần, và giữ feed nào xong trước.
4. Bảo vệ: chỉ HTTPS; redirect sang tên miền lạ thì từ chối; giới hạn kích thước (trang index 3 MB, feed 2 MB).

News **không có keyword** (báo không có ô search để cào), **không có metric** (view/like) và **không có tác giả cá nhân**. `author.external_id` là tên miền của báo, `discovery.target` là URL của feed.

### 3.2 YouTube: API chính thức

Code: `apps/scraper/youtube/src/youtube_scraper/collector.py`, `api_client.py`.

Dùng YouTube Data API v3 qua `urllib` của thư viện chuẩn, không dùng SDK.

**Seed (kênh):**

```text
channels.list(id)            → lấy ID playlist "uploads" của kênh
playlistItems.list(uploads)  → danh sách video mới nhất, phân trang 50 cái/lần
videos.list(50 ID một lần)   → chi tiết: tiêu đề, mô tả, tag, thời lượng, view/like/comment
```

**Keyword:**

```text
search.list(q, type=video, order=date, regionCode=VN, relevanceLanguage=vi)
    → ID video mới nhất khớp từ khóa → videos.list như trên
```

Những điểm đáng biết:

- **`order=date`**: lấy video *mới nhất* khớp từ khóa, không phải video *liên quan nhất*. Vì vậy cuối danh sách có thể có video kém liên quan (xem [scraper-backlog.md](scraper-backlog.md)). `relevanceLanguage=vi` chỉ là gợi ý cho API, không đảm bảo kết quả toàn tiếng Việt.
- **Quota:** mỗi trang `search.list` tốn quota đắt hơn nhiều so với `videos.list`. Hết quota thì lỗi `QUOTA_EXCEEDED` và dừng các target còn lại, không xoay vòng key.
- Metric lấy từ `videos.list` (số liệu chính thức), không lấy từ snippet của search. Metric nào API không trả thì để `null`; metric đúng bằng 0 thì ghi `0`. Hai trường hợp không bao giờ bị lẫn.
- Cursor phân trang bị lặp lại thì dừng ngay, tránh lặp vô hạn.
- Chi tiết video được lấy (hydrate) theo từng trang, nên trang sau lỗi thì dữ liệu của các trang trước vẫn được giữ.

### 3.3 Threads: browser đã đăng nhập, đọc HTML

Code: `apps/scraper/threads/src/threads_scraper/{browser,collector,parser}.py`, `scripts/profile_cards.js`.

Threads không có API công khai dùng được, nên scraper **lái một Chromium thật** (Playwright) với một tài khoản đã đăng nhập.

**Đăng nhập** (`browser.py`):

1. Mở Chromium với profile lưu sẵn (`.session/`, giữ cookie qua các lần chạy).
2. Vào trang chủ, kiểm tra có link tới chính tài khoản mình không. Có thì session còn sống, chạy luôn.
3. Không có thì thử đăng nhập **một lần** bằng username/password lấy từ env.
   - Trước khi gõ username, trước khi gõ password và trước khi bấm nút, scraper đều kiểm tra trang **vẫn ở đúng** threads.com hoặc instagram.com qua HTTPS. Bị redirect đi chỗ khác thì dừng, để không gửi mật khẩu cho trang lạ.
4. Gặp trang `/challenge` hoặc `/checkpoint`, tức Meta đòi xác minh, thì dừng với lỗi `CHALLENGE_REQUIRED`. Scraper **không tự giải**, người phải vào xử lý.
5. Gặp HTTP 429 thì báo `RATE_LIMITED` và ngừng cả poll.

**Cào một target** (`collector.py::_collect_cards`):

```text
seed:    mở https://www.threads.com/@theanh28entertainment
keyword: mở https://www.threads.com/search?q=bigbang+hà+nội&filter=recent

lặp:
    chạy profile_cards.js trên mọi link "/post/" → danh sách thẻ bài
        (mỗi thẻ: link, chữ, giờ đăng, nút like/reply/repost kèm số, ảnh)
    với mỗi thẻ chưa thấy:
        nếu là carousel nhiều ảnh mà mới thấy một phần → mở tab phụ, bấm "Next" để lấy đủ ảnh
        dựng event (parser.py)
    flush lô lên Kafka
    nếu đủ số bài (seed 100, keyword 1000) → dừng: ITEM_LIMIT_REACHED
    nếu 20 lần quét liên tiếp không có bài mới → dừng: NO_NEW_POSTS_OBSERVED
    cuộn xuống cuối trang, đợi 1,5 giây
```

Chi tiết parse (`parser.py`):

- **ID bài** lấy từ URL `/@user/post/<shortcode>`. Với seed, link phải đúng tác giả của trang, để không nhầm bài người khác được trích dẫn bên trong.
- **Metric** đọc từ nhãn nút: `"1.2K likes"` → 1.200. Có hỗ trợ cả nhãn tiếng Việt ("thích", "trả lời").
- **Tác giả của bài search** lấy từ chính thẻ bài. Threads không cho `author.external_id`, chỉ có `username`. Processor vì thế dùng username làm khóa kênh cho Threads.
- **Giờ đăng** lấy từ thẻ `<time>` của bài. Không có thì để `null`, không tự bịa.

**Tab `recent` và giới hạn 1.000 bài** là nguồn rác lớn nhất của bộ dữ liệu. Tab `recent` trả bài *mới nhất có chứa một phần từ khóa*. Khi đã hết bài liên quan, Threads vẫn tiếp tục độn bài khớp lỏng lẻo, và scraper cứ cuộn cho đến khi đủ 1.000. Ví dụ thật: query "bigbang hà nội" trả về 302 bài của các shop "hoa tuoi ha noi". Chi tiết và đề xuất sửa ở [scraper-backlog.md](scraper-backlog.md) mục 1.

### 3.4 TikTok: browser, nghe lén response mạng

Code: `apps/scraper/tiktok/src/tiktok_scraper/{browser,discovery,collector,responses,browsing,pacing}.py`.

TikTok là nguồn khó nhất. Scraper có nhiều cơ chế nhất là do rút kinh nghiệm từ những lần bị chặn.

**(a) Một browser sống suốt vòng đời service.** Khác Threads (mỗi poll mở rồi đóng browser), TikTok mở **một** Chromium persistent ngay khi service khởi động và giữ nó cho mọi poll sau đó. Cookie, cache và lịch sử được giữ lại, nên trông giống một người dùng thật hơn. Profile bị khóa file để không process nào khác mở chung. Mọi thao tác Playwright chạy trên **một thread riêng** sở hữu browser.

**(b) Không mở từng video, mà nghe response.** Thử nghiệm cho thấy `page.goto()` thẳng tới trang chi tiết video **bị TikTok chặn**, trong khi người bấm tay vào thì được. Vì vậy scraper làm theo cách khác:

```text
1. Mở trang profile (https://www.tiktok.com/@vtv24news) hoặc trang search (/search?q=giá%20vàng).
2. Gắn bộ lắng nghe vào mọi response mạng của trang.
   Trang tự gọi API nội bộ để tải danh sách video:
       profile → /api/post/item_list/
       search  → /api/search/general/full/   (tab Top, mặc định)
   → bộ lắng nghe giữ lại JSON đầy đủ của từng video (caption, tag, metric, tác giả, giờ đăng).
3. Đồng thời đọc trên DOM các link /video/<id> đang hiển thị, theo thứ tự trên màn hình.
4. Chỉ nhận video có CẢ link trên DOM LẪN dữ liệu trong response, và ID khớp nhau.
   → Không tạo bài từ dữ liệu "lạc", và ghi được thứ hạng thật (result_rank).
5. Cuộn bằng con lăn chuột (rê chuột vào vùng kết quả, cuộn 700–1.400 px ngẫu nhiên), đợi ngẫu nhiên.
   Trang tải thêm → thêm response mới → lặp lại.
```

Dừng khi: đủ giới hạn bài, hoặc 200 lần cuộn, hoặc 6 lần cuộn liên tiếp không có link mới, hoặc hết giờ.

**(c) Giả nhịp người dùng (pacing).** Đây là chính sách thử nghiệm, không đảm bảo tránh được CAPTCHA:

| Cơ chế | Mặc định |
|---|---|
| Nghỉ giữa hai target | 30–60 giây ngẫu nhiên |
| Chờ sau mỗi lần cuộn | 3–6 giây |
| Sau 5 target **hoặc** 15 phút | nghỉ 180–300 giây, rồi **thay tab mới** trong cùng browser |
| Sau khi thay tab | "lướt dạo" trang Home/Khám phá tối đa 45 giây: 1–2 lần bấm, 1–3 lần cuộn. Không like, không follow, không cào gì |
| Sau khi người giải CAPTCHA | nghỉ 60–120 giây rồi kiểm tra lại |

**(d) Phân biệt "không có kết quả" với "bị chặn ngầm".** TikTok đôi khi hiện "Không tìm thấy kết quả" dù thực ra có video. Scraper chỉ ghi `EMPTY_RESULTS_OBSERVED` khi cả ba điều kiện cùng đúng: thông báo khớp đúng query, vẫn hiện sau lần kiểm tra lại cách 1 giây, và không có link video nào. Nếu **3 target liên tiếp** rỗng thì scraper:

1. Nghỉ 5–10 phút.
2. Thay tab mới.
3. Thử lại các target nghi vấn, mỗi target một lần.

Vẫn thất bại thì poll `FAILED` với lỗi `SEARCH_RESULTS_UNVERIFIED`, nhưng dữ liệu đã cào vẫn được giữ.

**(e) Các lỗi dừng hẳn, không tự thử lại:**

- CAPTCHA (`CHALLENGE_REQUIRED`): người phải giải trong cửa sổ Chromium. Ở chế độ có giao diện, scraper chờ tối đa 120 giây.
- HTTP 403 (`ACCESS_DENIED_HTTP_403`).
- Đòi đăng nhập (`AUTH_REQUIRED`).
- HTTP 429: tôn trọng header `Retry-After`, thử lại target **một lần**. Nếu thời gian chờ không vừa với deadline thì fail luôn.

Mỗi poll ghi thêm file `tmp/<poll_id>/target-outcomes.jsonl`, phân loại từng target: `COMPLETE`, `EMPTY_UNVERIFIED`, `PARTIAL`, `FAILED`, `NOT_ATTEMPTED`. File này dùng để biết target nào cần cào lại.

---

## 4. Một event thật trông thế nào

Bài TikTok tìm thấy qua query `giá vàng` (đã cắt bớt cho gọn):

```jsonc
{
  "schema_version": 2,
  "event_id": "01a1a47d-5bd2-…",            // UUIDv7, ID của lần quan sát này
  "source": "tiktok",
  "external_id": "7704135893359037716",     // ID bài trên TikTok → Kafka key "tiktok:7704…"
  "content_type": "video",
  "url": "https://www.tiktok.com/@tiemvang_kimthanhh/video/7704135893359037716",
  "published_at": "2026-11-04T02:22:07Z",   // giờ đăng (theo nền tảng)
  "collected_at": "2026-11-04T02:57:21Z",   // giờ cào: 35 phút sau khi đăng
  "content": {
    "title": null,
    "text": "📢 Cập Nhật Giá Vàng Nhẫn 9999 Ngày 04/11/2026 Tại Tiệm Vàng Kim Thành.H …",
    "tags": ["giavangkimthanhh", "giavanghomnay", "giavang", "vang610", "gold"],
    "language": "vi",                       // TikTok tự khai, scraper không tự đoán
    "duration_seconds": 39,
    "media": [{"role": "thumbnail", "status": "STORED",
               "storage": {"bucket": "thesis-media", "object_key": "images/sha256/ad29…",
                           "size_bytes": 541420}}],
    "media_completeness": "COMPLETE"
  },
  "author": {"external_id": "7497824371244041233", "username": "tiemvang_kimthanhh",
             "display_name": "Tiệm Vàng Kim Thành.H", "followers": 58900, "verified": false},
  "metrics": {"observed_at": "2026-11-04T02:57:21Z", "method": "public_web",
              "views": 802, "likes": 12, "comments": 3, "shares": 1, "saves": 1,
              "reposts": null, "quotes": null},  // null = nền tảng không có số này, khác 0
  "discovery": {"method": "keyword_search", "scope": "expanded", "target": null, "query": "giá vàng"},
  "source_specific": {"tiktok": {"discovery_surface": "search_video_web",
                                 "result_rank": 1,                   // đứng thứ 1 trong kết quả
                                 "item_surface": "search_item_full_api"}}
}
```

Ba nhóm field quan trọng nhất cho phân tích về sau:

- **`discovery`**: bài đến từ đâu. Đây là căn cứ để Processor tính "lan ra ngoài seed".
- **`published_at` và `collected_at`**: cho biết bài cũ hay mới, cào trễ bao lâu.
- **`metrics`**: chụp lại số liệu tại thời điểm cào. Cào lại lần sau thì có một bản chụp mới.

> TikTok đã ghi thứ hạng trong kết quả (`source_specific.tiktok.result_rank`). Threads và YouTube thì chưa. Mục 3 của [scraper-backlog.md](scraper-backlog.md) có thể đi theo hướng chuẩn hóa field này thành `discovery.rank` chung cho cả ba.

Trước khi gửi, mọi event đều qua validator của `packages/contracts`, dùng chung cho scraper và Processor. Event sai contract thì không bao giờ vào Kafka.

---

## 5. Bộ dữ liệu thật trông thế nào

Bộ `trend_dataset` có 66.817 observation, cào trong khoảng 24 giờ từ 03/11 13:21 đến 04/11 13:01 (UTC):

| Nguồn | Seed | Keyword (expanded) | Seed target |
|---|---|---|---|
| News | 28.003 | – | 23 báo, 667 feed |
| Threads | 2.704 | **18.866** | 28 tài khoản |
| TikTok | 4.809 | 4.899 | 48 kênh |
| YouTube | 4.926 | 2.610 | 50 kênh |

**35 keyword**, mỗi keyword chạy trên cả 3 nguồn social, xoay quanh 8 chủ đề mục tiêu. Các keyword lớn nhất:

- "bigbang việt nam" 1.373 bài.
- "california fitness đóng cửa" 1.311 bài.
- "biểu tình pháp" 1.290 bài.

Nhận xét:

- **Threads keyword chiếm 28% cả bộ dữ liệu.** Nguyên nhân là giới hạn 1.000 bài mỗi query cộng với tab `recent` độn bài. Đây cũng là nơi nhiều rác nhất.
- **News chiếm 42%** nhưng rất ít bài thuộc 8 chủ đề mục tiêu. Seed báo cào mọi chuyên mục, kể cả feed chuyên mục cũ như `vtv.vn/rss/hoat-dong-vtv/telefilm-2018.rss`.
- Seed của mọi nguồn **cào cả bài cũ**: profile cuộn ngược về các năm trước, vì không có giới hạn tuổi bài ([scraper-backlog.md](scraper-backlog.md) mục 2).

---

## 6. Điểm yếu đã biết

Những điểm này chưa sửa, là việc sau v0.1:

1. **Threads search độn bài lạc đề.** Cần dừng sớm khi hết bài liên quan (backlog mục 1).
2. **Không có giới hạn tuổi bài.** Bài 2010–2024 vẫn bị cào về (backlog mục 2).
3. **Chưa có lịch tự động.** Mọi run đều do người bấm. Đây là điều kiện để có dữ liệu liên tục, và liên tục là thứ cần để trend lifecycle có nghĩa.
4. **Trạng thái poll chỉ nằm trong RAM của scraper.** Scraper restart thì run thành `UNKNOWN`. Không có cơ chế tự cào tiếp từ chỗ dừng.
5. **TikTok và Threads cần người túc trực:** CAPTCHA và checkpoint đều phải xử lý tay. Pacing chỉ giảm khả năng bị chặn, không loại bỏ được.
6. **News không có metric và không có keyword**, nên chỉ đóng góp vào "độ phủ", không đóng góp vào tín hiệu tương tác.
7. **Threads build image đang lỗi `libatomic1`** (lỗi có từ trước), có thể chặn lần deploy tiếp theo.

---

## 7. Bảng tra cứu nhanh

### Giới hạn mặc định (env của từng scraper; Backend có thể ghi đè theo từng run)

| | Threads | TikTok | YouTube | News |
|---|---|---|---|---|
| Bài tối đa mỗi seed | 100 | 100 | 100 | không giới hạn mỗi feed (`NEWS_LIMIT_PER_FEED=0`) |
| Bài tối đa mỗi keyword | 1.000 | 1.000 | 1.000 | – |
| Thời gian mỗi seed / keyword | 180 / 300 giây | 180 / 300 giây | 180 / 300 giây | theo request timeout |
| Thời gian cả poll | 3.600 giây | 3.600 giây | 3.600 giây | |
| Dừng khi không có gì mới | 20 lần quét | 6 lần cuộn (tối đa 200 lần cuộn) | hết trang API | hết feed |
| Nghỉ giữa target | 4–6 giây | 30–60 giây (+ nghỉ dài sau mỗi 5 target) | 1 giây | – |
| Cách lấy | DOM của thẻ bài | Response API nội bộ + DOM | Data API v3 | RSS XML |
| Search | tab `recent` | tab Top | `order=date`, VN, vi | – |

### Lỗi hay gặp

| Mã | Nghĩa | Làm gì |
|---|---|---|
| `TARGET_TIMEOUT` | Một target hết giờ | Không cần làm gì: bài đã cào vẫn giữ, poll chạy tiếp target sau |
| `POLL_TIMEOUT` | Cả poll hết 1 giờ | Giảm số target hoặc tăng thời gian |
| `CHALLENGE_REQUIRED` | Nền tảng đòi xác minh hoặc CAPTCHA | Vào browser giải tay |
| `AUTH_REQUIRED` | Session hết hạn, đăng nhập lại cũng không được | Đăng nhập tay vào profile |
| `RATE_LIMITED` | HTTP 429 | Chờ, đừng chạy dồn dập |
| `QUOTA_EXCEEDED` | YouTube hết quota trong ngày | Chờ sang ngày mới |
| `EMPTY_RESULTS_OBSERVED` | TikTok báo không có kết quả (đã xác nhận 2 lần) | Có thể là thật, cũng có thể bị chặn ngầm |
| `SEARCH_RESULTS_UNVERIFIED` | Nhiều target TikTok rỗng liên tiếp, thử lại vẫn rỗng | Nghỉ lâu rồi chạy lại |
| `PUBLISH_FAILED` | Gửi Kafka lỗi | Kiểm tra Kafka. Phần đã được xác nhận vẫn còn |
| `COMMAND_ID_REUSED` | Gửi lại `command_id` cũ với nội dung khác | Lỗi phía người gọi |

### Đọc code ở đâu

| Muốn hiểu | File |
|---|---|
| Backend tạo run, freeze target, tracker 2 giây | `apps/server/internal/scraper/service/run_service.go` |
| Hàng đợi, idempotency, API chung | `apps/scraper/shared/src/scraper_shared/api/` |
| Buffer 50 bài, dedup trong poll, ảnh | `apps/scraper/shared/src/scraper_shared/batches.py`, `media.py` |
| Kafka producer (`acks=all`, idempotence) | `apps/scraper/shared/src/scraper_shared/kafka.py` |
| Contract event và validator | `packages/contracts/src/trend_contracts/` |
| News | `apps/scraper/news/src/news_scraper/collector.py` |
| YouTube | `apps/scraper/youtube/src/youtube_scraper/collector.py` |
| Threads | `apps/scraper/threads/src/threads_scraper/collector.py`, `browser.py`, `parser.py` |
| TikTok | `apps/scraper/tiktok/src/tiktok_scraper/discovery.py`, `collector.py`, `responses.py`, `pacing.py` |
