# Từ bài viết thô đến trend: đi qua pipeline bằng ví dụ thật

> **Đã cũ (v0.1).** Pipeline v0.2 đã tách step khác (ADR-0013), có thêm LLM, OCR và document v3. Đọc [pipeline-v0.2.md](pipeline-v0.2.md) trước; file này giữ lại vì các ví dụ số liệu của v0.1.

> Viết ngày 13/11/2026 cho `preprocessing_version = v2` và các tham số trong `apps/server/.env.example`. Mọi con số trong file đều lấy từ DB `trend_dataset` (stack dataset, 66.817 observation). Phần nào là mô phỏng thì có ghi rõ.
>
> Tài liệu gốc: [trend.md](trend.md) (định nghĩa), [processor-structure.md](processor-structure.md) (cấu trúc code). File này chỉ giải thích lại cho dễ hiểu, không thay thế hai file đó.

---

## 0. Bức tranh tổng trong 30 giây

```text
 Scraper ──Kafka──▶ INGEST ──▶ BUILD_DOCUMENTS ──▶ EMBED_DOCUMENTS ──▶ DISCOVER_TOPICS ──▶ EVALUATE_TRENDS
 (cào bài)          (lưu thô)   (làm sạch chữ,       (chữ → vector)       (gom vector thành    (đếm hoạt động theo
                                 gắn cờ rác)                                topic)               6 giờ, quyết định
                                                                                                trend và vòng đời)
 └──────────── PREPROCESSING ─────────────┘   └──────────────────── PROCESSING ─────────────────────────────┘
```

Câu chuyện ngắn gọn:

1. Bài viết thô được **làm sạch** thành một đoạn chữ dùng để phân tích, gọi là *document*.
2. Mỗi document được đổi thành một **vector**: một dãy 1.024 con số thể hiện "nghĩa" của bài.
3. Các vector nằm gần nhau được **gom thành cụm**. Mỗi cụm là một **topic**, ví dụ "Olympia".
4. Với từng topic, hệ thống **đếm số bài trong mỗi khung 6 giờ** và so với trước đó. Nếu topic đang **lan ra nhiều kênh** và **tăng vọt**, nó trở thành **trend**.
5. Mỗi lần chạy sau, trend được cập nhật trạng thái: đang lên (RISING), đỉnh (PEAKED), đang xuống (FALLING), kết thúc (ENDED).

Mọi bước đều xoay quanh một mốc thời gian gọi là **T (thời điểm đánh giá)**. Câu hỏi mà mỗi lần chạy trả lời là: *"Tại thời điểm T, chủ đề nào đang nổi?"*

### Từ điển nhanh

| Từ | Nghĩa | Ví dụ |
|---|---|---|
| **observation** | Một lần scraper nhìn thấy một bài. Cùng một bài có thể bị cào nhiều lần | Bài TikTok X cào lúc 9h và lúc 15h là 2 observation |
| **item** | Một bài duy nhất (gộp các observation của cùng bài) | Bài TikTok X |
| **document** | Bản chữ đã làm sạch của item, dùng để phân tích | `"Sau 26 năm, Thái Dương là người đầu tiên…"` |
| **channel** | Tài khoản đăng bài, dạng `nguồn:tác_giả` | `tiktok:7408584810060891154` |
| **seed channel** | Kênh mình chủ động theo dõi (danh sách seed). Các kênh còn lại đến từ keyword search (`expanded`) | `mznews`, `theanh28` |
| **T** | Thời điểm đánh giá | `2026-11-01 06:00 UTC` |
| **window (cửa sổ)** | Một khoảng 6 giờ tính lùi từ T | Window 0 = `(00:00, 06:00]` khi T = 06:00 |
| **topic** | Một cụm bài cùng chủ đề, có ID ổn định qua các lần chạy | "olympia, lên đỉnh, đường lên" |
| **trend** | Một *đợt nổi* của một topic. Một topic có thể có nhiều đợt nổi | Olympia nổi ngày 31/10, tắt, rồi nổi lại ngày 01/11 |

---

## 1. Đầu vào: observation và item

Scraper đẩy mỗi bài nó thấy vào Kafka. Bước INGEST lưu nguyên văn vào `item_observations` và **không bao giờ sửa hay xóa** dữ liệu này. Các bài trùng nhau (cùng nguồn, cùng ID bài) được gom thành một item trong `content_items`.

Ví dụ thật: bài TikTok của kênh "Ấn Tượng VTV", tìm thấy qua query `olympia năm thứ 26` (scope `expanded`):

```text
text: "Sau 26 năm, Thái Dương là người đầu tiên mang cầu truyền hình Chung kết Đường lên
       đỉnh Olympia năm thứ 26 về với Phú Thọ vào đúng ngày Giỗ tổ Hùng Vương!
       #AntuongVTV #Tiktokdieuky #GiotoHungVuong #DuonglendinhOlympia"
tags: ["antuongvtv", "tiktokdieuky", "giotohungvuong", "duonglendinholympia"]
```

---

## 2. BUILD_DOCUMENTS: làm sạch chữ và gắn cờ rác

Code: `preprocessing/selection.py`, `compose.py`, `cleaning.py`.

Mỗi item được dựng thành **một document** cho mỗi phiên bản preprocessing. Phiên bản hiện tại là `v2`, lưu trong `item_documents`.

### 2.1 Ghép chữ

Document lấy chữ từ observation **mới nhất** của item, ghép theo thứ tự:

```text
title  →  text  →  transcript (phụ đề video, nếu có)  →  tags còn thiếu (dạng #tag)
```

- Phần nào trùng hệt phần trước thì chỉ giữ một lần.
- Tag nào đã có trong chữ dưới dạng `#tag` thì không thêm lại.
- Nếu lần cào mới nhất bị lỗi phụ đề, phụ đề được **mượn** từ lần cào cũ hơn đã lấy được. Lý do: lần sau bị timeout không có nghĩa là video đã mất phụ đề.

### 2.2 Xóa chữ rác (chữ thôi, không xóa bài)

| Luật | Vì sao | Ví dụ |
|---|---|---|
| Xóa **hashtag chung** của nền tảng (`#fyp`, `#xuhuong`, `#viral`, `#tiktok`, `#capcut`, `#shorts`…) | Không nói gì về chủ đề, lại làm mọi bài TikTok trông giống nhau | `#fyp` bị xóa |
| Xóa **hashtag chữ ký của kênh**: hashtag xuất hiện trong ≥ 50% số bài của kênh (với kênh có ≥ 5 bài) | Kênh nào cũng tự gắn tên mình vào mọi bài, khiến embedding gom theo *kênh* thay vì theo *chủ đề* | `#antuongvtv`, `#tiktokdieuky` của Ấn Tượng VTV |
| Xóa dòng chỉ có `/` | Đó là ký tự phân cách của thẻ Threads | |

Ví dụ thật, bài Ấn Tượng VTV ở trên sau khi làm sạch:

```text
"Sau 26 năm, Thái Dương là người đầu tiên mang cầu truyền hình Chung kết Đường lên đỉnh Olympia
 năm thứ 26 về với Phú Thọ vào đúng ngày Giỗ tổ Hùng Vương! #GiotoHungVuong"
removed_hashtags: ["antuongvtv", "tiktokdieuky", "duonglendinholympia"]
```

> Để ý: `#duonglendinholympia` cũng bị xóa. Kênh này đăng về Olympia quá nhiều nên hashtag đó bị coi là "chữ ký kênh". Bài vẫn đúng chủ đề vì phần chữ còn nguyên chữ "Olympia". Đây là tác dụng phụ đã biết của luật này.

### 2.3 Gắn cờ: bài vẫn lưu, chỉ không đưa vào phân tích

| Cờ | Điều kiện | Ví dụ thật |
|---|---|---|
| `empty_text` | Không còn chữ nào | Video không caption, không phụ đề |
| `bot_author` | Tác giả là bot đã biết (`threads:meta.ai`) | Câu trả lời của Meta AI trên Threads |
| `reply` | Bài Threads mở đầu bằng `@handle` trên một dòng riêng, tức là bài trả lời người khác | `"@al.dima.n\nSi aici, baieti…"` (tiếng Rumani, lạc vào query "bigbang hà nội") |
| `low_content` | Ít hơn 6 "từ có nghĩa". Hashtag có tính; mention, URL và số thì không | `"crypto future trading #crypto #bitcoin"` chỉ có 5 từ |
| `short_text` | Dưới 24 ký tự. Từ v0.2 cũng bị loại khỏi Processing (17 bài ngắn trong bộ nhãn, không bài nào có chủ đề) | |

Kết quả trên toàn bộ 65.985 document v2:

- 727 bài bot, 2.356 bài reply, 1.527 bài ít chữ bị loại khỏi phân tích.
- 12.076 bài bị xóa ít nhất một hashtag rác.
- 260 kênh có hashtag chữ ký.

> **Vì sao gắn cờ mà không xóa?** Dữ liệu thô là bằng chứng của luận văn. Đổi luật thì chỉ cần build lại document với version mới, không phải cào lại.

---

## 3. Chọn document đủ điều kiện tại T

Code: `storage/processing.py::eligible_documents`.

Ba bước Processing đều làm việc với cùng một tập document. Một document được chọn nếu thỏa cả 3 điều kiện:

1. Thuộc phiên bản preprocessing hiện tại (`v2`).
2. Không có cờ loại nào (`empty_text`, `bot_author`, `reply`, `low_content`, và từ v0.2 cả `short_text`).
3. `published_at` nằm trong **7 ngày trước T**: `T − 168h ≤ published_at ≤ T` (`PROCESSING_CLUSTER_WINDOW`).

Ví dụ thật: với T = `2026-11-05 00:00`, có **20.214 document** đủ điều kiện, tức các bài đăng từ 29/10 đến 05/11.

> Bài cũ hơn 7 ngày vẫn còn trong DB, chỉ là lần chạy này không xét đến. Cách tính theo `published_at` (giờ đăng), không theo giờ cào.

---

## 4. EMBED_DOCUMENTS: biến chữ thành vector

Code: `steps/embed_documents.py`, `processing/embedding.py`.

### Vector là gì?

Encoder `intfloat/multilingual-e5-large-instruct` đọc một đoạn chữ và trả về **1.024 con số**. Hai bài cùng nói về một chuyện sẽ có hai vector **gần nhau**, dù dùng chữ khác nhau. Ví dụ:

```text
"Thái Dương vô địch Olympia năm thứ 26"         ┐
"Chung kết Đường lên đỉnh Olympia ở Phú Thọ"    ┘ cosine ≈ cao (gần nhau)

"Giá vàng SJC hôm nay tăng mạnh"                  cosine ≈ thấp với hai câu trên
```

"Gần" được đo bằng **cosine**: 1 là cùng hướng (cùng nghĩa), càng nhỏ càng khác nghĩa.

Mỗi đoạn chữ được gắn thêm câu hướng dẫn trước khi encode:
`Instruct: Identify the main topic or event of the given Vietnamese text\nQuery: …`.
Câu này bảo model tập trung vào *sự kiện* thay vì văn phong.

### Chạy ở đâu, lưu ở đâu

- Model chạy trên GPU của **Modal** (dịch vụ cloud). Trên CPU laptop, 66 nghìn bài mất khoảng 15 tiếng.
- Vector được **cache** trong `document_embeddings`, khóa là `document_id` cộng với *identity* của encoder (model, revision, prompt, max length).
  - Lần chạy sau chỉ embed **bài mới**.
  - Nếu chữ của document thay đổi (ví dụ build lại với v3), `text_sha256` không còn khớp nên bài đó được embed lại.
  - Đổi model hay prompt thì identity đổi, nên vector cũ không bao giờ bị trộn với vector mới.
- Hiện có 53.836 vector trong cache.

> **Vì sao tách EMBED ra khỏi BERTopic?** BERTopic tự embed được, nhưng như vậy mỗi lần chạy phải embed lại cả 20 nghìn bài. Tách ra thì embed một lần, cache lại và dùng lại mãi.

---

## 5. DISCOVER_TOPICS: gom cụm thành topic

Code: `processing/clustering.py`, `steps/discover_topics.py`.

### 5.0 Lọc theo query trước khi gom cụm (từ v0.2)

Code: `processing/relevance.py`. Bật khi `PROCESSING_QUERY_RELEVANCE_MIN` có giá trị.

Tìm kiếm từ khóa trên Threads và TikTok trả về nhiều bài chỉ chứa chữ của query: shop quảng cáo, tán gẫu, tin không liên quan. Trên bộ nhãn tay (`experiments/ground-truth`), 33% bài từ tìm kiếm từ khóa không nói về chủ đề của query, và 75% bài rác vẫn lọt vào một cụm.

Cách lọc:

1. Chỉ xét bài **chỉ** đến từ tìm kiếm từ khóa. Bài mà kênh seed cũng đăng thì luôn giữ.
2. EMBED_DOCUMENTS embed luôn các query (cùng model, cùng prompt với document) và lưu vào `query_embeddings`.
3. Trừ vector trung bình của mọi document đủ điều kiện ở cả hai phía, rồi tính cosine giữa bài và query đã tìm ra nó (lấy query tốt nhất nếu có nhiều). Cosine thô của e5 dồn trong khoảng 0,87–0,98 nên gần như không phân biệt được; trừ trung bình thì giãn ra.
4. Bài có điểm dưới ngưỡng không vào gom cụm. Bài vẫn lưu, `topic_membership` ghi `excluded_reason: off_query`, step đếm `documents_off_query`.

Tại T = 05/11 với ngưỡng 0,21 (run `01a1d95c`): lọc 1.803 trong 7.730 bài chỉ đến từ tìm kiếm từ khóa; rác lọt vào cụm giảm từ 0,78 xuống 0,34, macro F1 trên bộ nhãn từ 0,80 lên 0,83. Ngưỡng được chọn trên chính bộ nhãn nên con số là lạc quan; chi tiết ở `experiments/ground-truth/README.md`.

Lọc bớt rác làm vài chủ đề nhỏ (California Fitness, biểu tình ở Pháp) không còn đủ 200 bài, nên `MIN_CLUSTER_SIZE` hạ xuống 150 cùng lúc.

Đầu vào là 20.214 vector. BERTopic chạy 3 bước nhỏ:

### 5.1 UMAP: nén 1.024 chiều xuống 5 chiều

Gom cụm trực tiếp trong 1.024 chiều rất khó vì ở số chiều cao, khoảng cách giữa mọi điểm gần như bằng nhau. UMAP sắp xếp lại các điểm trong không gian 5 chiều, **giữ nguyên ai là hàng xóm của ai** (`umap_neighbors = 10`). Kết quả có `seed = 42` nên chạy lại vẫn ra y hệt.

### 5.2 HDBSCAN: tìm những vùng dày đặc

Hình dung 20 nghìn chấm trên bản đồ. HDBSCAN tìm những vùng chấm **dày đặc** và coi mỗi vùng là một cụm. Chấm nằm lẻ loi thì là **outlier** (nhãn `-1`), không thuộc topic nào.

| Tham số | Giá trị | Nghĩa dễ hiểu |
|---|---|---|
| `min_cluster_size` | 200 | Một cụm phải có **ít nhất 200 bài**. Nhỏ hơn thì không đáng gọi là chủ đề lớn (với dữ liệu này) |
| `min_samples` | 5 | Mức "khó tính" khi xác định vùng dày. Nhỏ thì dễ nhận cụm, lớn thì nhiều bài bị đẩy ra outlier. Với 30, có lần nó gộp nhầm 3.666 bài thành một cụm khổng lồ, nên chốt 5 |

Kết quả thật ở T = 05/11: **28 cụm**, 16.964 bài có cụm, **3.250 outlier (16%)**.

### 5.3 c-TF-IDF: đặt keyword cho cụm

Với mỗi cụm, BERTopic tìm những từ (1–2 chữ) **xuất hiện nhiều trong cụm này nhưng ít ở cụm khác**. Ba từ đầu tiên ghép lại làm **tên topic**.

Một phần kết quả thật:

| Kích thước | Tên topic (3 keyword đầu) | Nguồn chính | Nhận xét |
|---|---|---|---|
| 1.953 | có, mình, không | tiktok 774, threads 608, news 532 | Cụm "tán gẫu" chung, không mong muốn |
| 1.347 | hiến, tạng, hiến tạng | threads 940 | Chủ đề mục tiêu |
| 1.132 | olympia, lên đỉnh, đường lên | threads 454, tiktok 313 | Chủ đề mục tiêu |
| 1.131 | bigbang, concert, nhạc | threads 530 | Chủ đề mục tiêu |
| 791 | halloween, phố, bùi | youtube 315, tiktok 305 | Chủ đề mục tiêu |
| 763 | vàng, giá vàng, giá | tiktok 352 | Chủ đề mục tiêu |
| 549 | khoán, chứng khoán, chứng | | Chủ đề mục tiêu |
| 501 | iphone, duo, iphone duo | | Chủ đề mục tiêu |
| 347 | bitcoin, binance, crypto | | Chủ đề mục tiêu |
| 342 | biểu tình, pháp, tình | | Chủ đề mục tiêu |
| 312 | hoa, hoa tuoi, tuoi ha | threads 311 | Shop hoa tươi, lọt vào từ query "bigbang hà nội" |
| 217 | california, fitness, yoga | | Chủ đề mục tiêu |

Ngoài ra, mỗi topic còn lưu:

- **centroid**: vector trung bình của cụm, đại diện cho "vị trí" của topic.
- **3 bài đại diện**: 3 bài gần centroid nhất.
- **10 bài mẫu ngẫu nhiên**: để sau này LLM chấm xem cụm có thật sự nhất quán không. Bài gần centroid thì lúc nào cũng trông "đúng".

### 5.4 Giữ ID topic ổn định qua các lần chạy (matching)

Code: `processing/matching.py`.

Mỗi lần chạy **gom cụm lại từ đầu** trên cửa sổ 7 ngày mới, nên cụm "Olympia" hôm nay là một cụm mới tinh. Để biết nó vẫn là topic "Olympia" hôm qua, hệ thống so sánh centroid:

1. Lấy các topic cũ (cùng encoder, còn hoạt động trong 30 ngày qua).
2. Tính cosine giữa centroid của từng cụm mới và từng topic cũ.
3. Ghép theo cặp giống nhau nhất trước. Một cụm chỉ ghép với một topic, và ngược lại. Cặp phải đạt **cosine ≥ 0,75** (`topic_match_threshold`).
4. Cụm ghép được thì **giữ ID cũ** và cập nhật centroid mới. Cụm không ghép được thì **tạo topic mới**. ID mới được sinh xác định từ `(run_id, nhãn cụm)`, nên chạy lại cùng run vẫn ra cùng ID.

Ví dụ:

```text
Topic cũ:  [Olympia]  [Giá vàng]  [Hiến tạng]
Cụm mới:   A           B           C            D

cos(A, Olympia) = 0.93  → A giữ ID Olympia
cos(B, Giá vàng) = 0.88 → B giữ ID Giá vàng
cos(C, Hiến tạng) = 0.71 → dưới 0.75, nên C là topic MỚI
D không giống ai        → topic MỚI
Hiến tạng cũ không có cụm nào ghép → lần này nó không có bài
```

Kết quả ghi vào:

- `topics`: thông tin topic.
- `topic_assignments`: bài nào thuộc topic nào trong run này.
- `content_items.topic_membership`: topic mới nhất của từng bài.

---

## 6. EVALUATE_TRENDS: đếm, chấm điểm, quyết định

Code: `processing/signals.py`, `processing/lifecycle.py`, `steps/evaluate_trends.py`.

Đây là phần mày hỏi nhiều nhất. Phần này **không dùng vector nữa**: chỉ đếm các bài đã được gán topic theo **giờ đăng**.

### 6.1 Chia thời gian thành các cửa sổ 6 giờ

Ví dụ với T = `01/11 06:00`:

```text
      window 12  …  window 2        window 1         window 0
 ─────┤─────────┤…┤──────────────┤──────────────┤──────────────┤
                    18:00 31/10   00:00 01/11    06:00 01/11 = T
                                 └─ "6h trước" ─┘└─ "hiện tại" ─┘
 └────────── 12 cửa sổ trước = "nền" (baseline, 72 giờ) ─────┘
```

- **window 0** = `(T − 6h, T]`: hiện tại.
- **window 1**: 6 giờ trước đó.
- **windows 1–12**: dùng để tính **mức nền** (bình thường topic này có bao nhiêu bài mỗi 6 giờ).

Nếu một cửa sổ bắt đầu **trước lúc hệ thống bắt đầu thu thập** (`coverage_start`), số bài của nó là **"không biết"** (null), **không phải 0**. Đây là nguyên tắc quan trọng: thiếu dữ liệu thì không được coi là "không có ai đăng".

### 6.2 Các con số được đếm (signals)

| Ký hiệu | Field | Nghĩa |
|---|---|---|
| `n_t` | `items` | Số bài của topic trong window 0 |
| `n_(t-1)` | `previous_items` | Số bài trong window 1 |
| `b_t` | `baseline` | Trung bình số bài của windows 1–12 |
| `a_t` | `channels` | Số **kênh khác nhau** đăng bài trong window 0 |
| `o_t` | `outside_channels` | Trong `a_t`, có bao nhiêu kênh **không phải seed** |
| | `direction` | Hướng so với 6 giờ trước: INCREASING / STABLE / FALLING / UNKNOWN |

**Cách tính `direction`:** lấy `r = (n_t + 1) / (n_(t-1) + 1)`. Số +1 để tránh chia cho 0.

- `r ≥ 1,5` → **INCREASING**
- `r ≤ 1/1,5 ≈ 0,67` → **FALLING**
- Ở giữa → **STABLE**
- Cả hai bằng 0 → **FALLING** (không ai nói gì thì phải cho phép trend kết thúc)
- Window 1 "không biết" → **UNKNOWN**

Ví dụ: `n_t = 22`, `n_(t-1) = 1` → `r = 23/2 = 11,5` → INCREASING. `n_t = 21`, `n_(t-1) = 22` → `r ≈ 0,96` → STABLE.

### 6.3 TrendScore (0–100): chỉ để xếp hạng

Score gồm 3 thành phần, mỗi cái nằm trong khoảng 0–1:

```text
quy mô   s = min(1, n_t / 10)                                 # dưới 10 bài thì bị giảm điểm theo tỉ lệ

Burst    B = s × clip( ln((n_t+1)/(b_t+1)) / 2 )              # vượt mức nền bao nhiêu?
Velocity V = s × clip( ln((n_t+1)/(n_(t-1)+1)) / 2 )          # tăng so với 6 giờ trước bao nhiêu?
Spread   S = D × (0,5 + 0,5 × o_t / a_t)                      # lan rộng ra bao nhiêu kênh, có ra ngoài seed không?
             D = 1 − Σ (tỉ lệ bài của từng kênh)²             # 10 bài/1 kênh → D = 0; 10 bài/10 kênh → D = 0,9

TrendScore = 100 × (0,4·B + 0,3·V + 0,3·S)
```

- `clip(x)` = ép x về khoảng 0–1. `ln` chỉ lấy phần dương: giảm thì tính 0, không âm.
- Chia cho 2 (`k_b`, `k_v`) nghĩa là tăng **e² ≈ 7,4 lần** thì đạt điểm tối đa.

**Ví dụ tính tay 1: Olympia lúc T = 01/11 06:00** (đêm chung kết, số thật):

```text
n_t = 359, n_(t-1) = 11, b_t = 12,1, a_t = 272 kênh, o_t = 259 kênh ngoài seed
s = min(1, 359/10) = 1
B = ln(360 / 13,1) / 2 = 3,31 / 2 = 1,65 → clip → 1,00
V = ln(360 / 12)   / 2 = 3,40 / 2 = 1,70 → clip → 1,00
S = D × (0,5 + 0,5 × 259/272) ≈ 0,994 × 0,976 = 0,97
Score = 100 × (0,4×1 + 0,3×1 + 0,3×0,97) = 99,1
```

Bùng nổ đúng nghĩa: vượt nền gấp 27 lần, tăng gấp 30 lần so với 6 giờ trước, 272 kênh cùng nói.

**Ví dụ tính tay 2: Olympia lúc T = 02/11 06:00**:

```text
n_t = 71, n_(t-1) = 13, b_t = 68,6, a_t = 50, o_t = 41
B = ln(72 / 69,6) / 2 = 0,034 / 2 = 0,02   ← gần như KHÔNG vượt nền (nền đã cao từ hôm qua)
V = ln(72 / 14)   / 2 = 1,64 / 2 = 0,82    ← nhưng tăng mạnh so với đêm qua
S = 0,88
Score = 100 × (0,4×0,02 + 0,3×0,82 + 0,3×0,88) = 51,8
```

Score có thể là **null**, kèm lý do:

- `BASELINE_UNAVAILABLE`: một trong 12 cửa sổ nền nằm trước `coverage_start`.
- `PREVIOUS_WINDOW_UNAVAILABLE`: window 1 "không biết".
- `SCORE_PARAMETERS_UNSET`: chưa cấu hình tham số score.

> **Quan trọng:** score **không quyết định** trạng thái trend. Trạng thái do các điều kiện ở mục 6.4 và 6.5 quyết định. Score chỉ dùng để sắp xếp trên dashboard: trend nào nóng hơn thì lên trước.

### 6.4 Bước 1: đánh giá topic (topic status)

Mỗi topic, mỗi lần chạy, được kiểm tra 6 điều kiện. Mỗi điều kiện có **3 giá trị**: TRUE / FALSE / UNKNOWN.

| Điều kiện | TRUE khi | UNKNOWN khi |
|---|---|---|
| `enough_data` | `n_t + n_(t-1) ≥ 10` | window 1 "không biết" |
| `relevant_posts_found` | `n_t > 0` | |
| `outside_seed_interest` | có ít nhất 1 kênh ngoài seed (`o_t > 0`) | có bài nhưng không rõ tác giả |
| `independent_spread` | `a_t ≥ 3` kênh | cộng thêm số bài không rõ kênh thì mới đủ 3 |
| `activity_increasing` | direction = INCREASING | direction = UNKNOWN |
| `activity_falling` | direction = FALLING | direction = UNKNOWN |

Sau đó xét theo thứ tự:

```text
enough_data ≠ TRUE                                   → INSUFFICIENT_DATA  (chưa đủ dữ liệu để nói gì)
một trong 3 điều kiện relevant / outside / spread:
     UNKNOWN                                         → INSUFFICIENT_DATA
     FALSE                                           → LOW_POTENTIAL      (có bài nhưng không lan)
3 lần liên tiếp (lần này + 2 lần trước) đều STABLE   → STABLE_TOPIC       (chủ đề thường trực, ví dụ giá vàng ngày nào cũng có)
còn lại                                              → POTENTIAL_TOPIC    (đang lan ra ngoài seed, đủ nhiều kênh)
```

Kết quả được lưu vào `topic_observations`: một dòng cho mỗi topic, mỗi lần chạy.

### 6.5 Bước 2: vòng đời trend (lifecycle)

**Trend chỉ được sinh ra khi topic đạt `POTENTIAL_TOPIC` và chưa có trend nào đang mở.** Nó bắt đầu ở trạng thái `CANDIDATE` và được xét tiếp ngay trong cùng lần chạy.

```mermaid
stateDiagram-v2
    [*] --> CANDIDATE: topic = POTENTIAL_TOPIC
    CANDIDATE --> RISING: activity_increasing
    CANDIDATE --> DISMISSED: không tăng và independent_spread = FALSE
    CANDIDATE --> CANDIDATE: chưa đủ dữ liệu / vẫn đang lan
    RISING --> RISING: vẫn tăng
    RISING --> PEAKED: hết tăng, chưa giảm
    RISING --> FALLING: giảm
    PEAKED --> RISING: tăng lại
    PEAKED --> PEAKED: vẫn cao
    PEAKED --> FALLING: giảm
    FALLING --> RISING: tăng lại
    FALLING --> FALLING: giảm, chưa đủ lâu
    FALLING --> ENDED: giảm/không có bài ≥ 2 lần liên tiếp
    ENDED --> ARCHIVED: sau 30 ngày
    DISMISSED --> ARCHIVED: sau 30 ngày
```

Phiên bản chữ:

| Đang ở | Nếu | Thì sang | Lý do ghi lại |
|---|---|---|---|
| *(chưa có)* | topic = POTENTIAL_TOPIC | CANDIDATE | `TREND_CREATED` |
| CANDIDATE | chưa đủ dữ liệu hoặc direction UNKNOWN | CANDIDATE | `WAITING_FOR_DATA` |
| CANDIDATE | đang tăng | **RISING** | `TREND_DETECTED` |
| CANDIDATE | không tăng, và ít hơn 3 kênh | DISMISSED | `NOT_SPREADING` |
| CANDIDATE | không tăng, nhưng vẫn lan | CANDIDATE | `STILL_SPREADING` |
| RISING | giảm | FALLING | `ACTIVITY_FALLING` |
| RISING | tăng | RISING | `ACTIVITY_INCREASING` |
| RISING | đứng (STABLE) | PEAKED | `GROWTH_STALLED` |
| PEAKED | tăng / giảm / đứng | RISING / FALLING / PEAKED | |
| FALLING | tăng | RISING | |
| FALLING | đã giảm hoặc trống **≥ 2 lần liên tiếp** | **ENDED** | `INACTIVE_LONG_ENOUGH` |
| bất kỳ đang mở | direction UNKNOWN | giữ nguyên | `WAITING_FOR_DATA` |

Thêm ba quy tắc:

- **"Inactive streak"** đếm số lần chạy liên tiếp mà topic giảm hoặc không có bài. Chỉ cần một lần không giảm là streak về 0.
- Sau khi trend **ENDED**, nếu topic nổi lại thì **tạo trend mới** (một *đợt nổi* mới), kèm lý do `REVIVED`. Trend cũ giữ nguyên làm lịch sử.
- Trend đã ENDED hoặc DISMISSED quá 30 ngày (`max_item_age`) thì chuyển sang **ARCHIVED**.

Kết quả lưu vào `trends` (trạng thái hiện tại của mỗi đợt nổi) và `trend_observations` (lịch sử từng lần chạy, kèm score và lý do).

### 6.6 Baseline BERTrend (chỉ để so sánh)

Mỗi `topic_observation` có thêm field `evaluation.bertrend`. Đây là cách phân loại `noise / weak / strong` kiểu thư viện BERTrend: độ phổ biến cộng dồn có suy giảm theo thời gian, so với percentile 10 và 75 của mọi topic. Field này **không ảnh hưởng** đến trạng thái. Nó chỉ dùng trong luận văn để so sánh "cách của mình" với "cách của BERTrend".

---

## 7. Ví dụ trọn vẹn: vòng đời của Olympia, hiến tạng và hoa tươi

> **Đây là mô phỏng.** DB hiện chỉ có **một** lần chạy EVALUATE (T = 05/11). Để thấy vòng đời, tao lấy thành viên của 3 topic từ lần chạy đó, rồi chạy lại đúng code `compute_signals`, `evaluate_topic` và `next_trend_status` tại các T từ 31/10 đến 04/11, cách nhau 6 giờ. Khác với thực tế ở một điểm: thực tế mỗi T sẽ gom cụm lại, ở đây thì giữ nguyên cụm. Script mô phỏng là script tạm, chỉ đọc DB, không commit.
>
> Giờ trong bảng là **UTC** (giờ Việt Nam = UTC + 7).

Số bài theo ngày đăng, để có hình dung trước:

```text
Olympia:    29/10: 27 · 30/10: 48 · 31/10: 70 · 01/11: 705 · 02/11: 175 · 03/11: 102 · 04/11: 5
Hiến tạng:  29/10: 123 · 30/10: 130 · 31/10: 138 · 01/11: 245 · 02/11: 516 · 03/11: 191 · 04/11: 4
Hoa tươi:   31/10: 5 · 01/11: 92 · 02/11: 102 · 03/11: 111 · 04/11: 1
```

### 7.1 Olympia

| T (UTC) | n_t | n_(t-1) | nền b_t | kênh / ngoài seed | hướng | Score | Topic | Trend | Giải thích |
|---|---|---|---|---|---|---|---|---|---|
| 31/10 00h | 1 | 16 | 6,2 | 1 / 1 | FALLING | 0 | LOW_POTENTIAL | – | Chỉ 1 kênh → không lan |
| 31/10 06h | 22 | 1 | 6,2 | 20 / 16 | INCREASING | 78,5 | POTENTIAL | **RISING** | Sinh trend, tăng ngay nên lên RISING trong cùng lần chạy |
| 31/10 12h | 21 | 22 | 8,1 | 19 / 15 | STABLE | 43,0 | POTENTIAL | PEAKED | Hết tăng |
| 31/10 18h | 16 | 21 | 9,8 | 14 / 12 | STABLE | 34,7 | POTENTIAL | PEAKED | |
| 01/11 00h | 11 | 16 | 11,2 | 11 / 7 | STABLE | 22,3 | STABLE_TOPIC | PEAKED | 3 lần STABLE liên tiếp |
| **01/11 06h** | **359** | 11 | 12,1 | 272 / 259 | INCREASING | **99,1** | POTENTIAL | **RISING** | Chung kết (7h–13h giờ VN) |
| 01/11 12h | 229 | 359 | 41,6 | 178 / 156 | FALLING | 61,6 | POTENTIAL | FALLING | Giảm (streak 1) |
| 01/11 18h | 105 | 228 | 59,2 | 93 / 88 | FALLING | 40,1 | POTENTIAL | **ENDED** | Giảm 2 lần liên tiếp |
| 02/11 00h | 15 | 105 | 67,5 | 14 / 12 | FALLING | 25,8 | POTENTIAL | CANDIDATE | Trend **mới** (đợt 2) |
| 02/11 06h | 71 | 13 | 68,6 | 50 / 41 | INCREASING | 51,8 | POTENTIAL | RISING | Sáng hôm sau bàn tán lại |
| 02/11 12h | 65 | 71 | 72,9 | 56 / 48 | STABLE | 27,3 | POTENTIAL | PEAKED | |
| 02/11 18h | 34 | 64 | 77,2 | 30 / 23 | FALLING | 25,5 | POTENTIAL | FALLING | |
| 03/11 00h | 6 | 34 | 78,8 | 5 / 3 | FALLING | 18,7 | POTENTIAL | ENDED | |
| 03/11 06h | 38 | 6 | 79,2 | 29 / 25 | INCREASING | 52,3 | POTENTIAL | RISING | Đợt 3 |
| … | | | | | | | | | |
| 04/11 18h | 0 | 1 | 33,3 | 0 / 0 | FALLING | 0 | INSUFFICIENT_DATA | ENDED | Hết bàn tán |

Đọc bảng này như sau:

- Dòng 01/11 06h là cú bùng nổ thật: score 99,1, 272 kênh.
- Trend đầu tiên đã **sinh ra từ 31/10**, trước chung kết, vì có 20 kênh bàn tán (dự đoán, hóng).
- Sau đỉnh, trend tắt rồi bật lại **mỗi ngày một lần**. Xem mục 9.

### 7.2 Hiến tạng: một sự kiện kéo dài nhiều ngày

| T (UTC) | n_t | n_(t-1) | b_t | kênh / ngoài seed | hướng | Score | Trend |
|---|---|---|---|---|---|---|---|
| 31/10 00h | 8 | 57 | 20,4 | 5 / 5 | FALLING | 20,6 | CANDIDATE (`STILL_SPREADING`) |
| 31/10 06h | 32 | 8 | 21,1 | 26 / 22 | INCREASING | 54,0 | RISING |
| 31/10 12h | 67 | 32 | 23,8 | 50 / 46 | INCREASING | 58,5 | RISING |
| 31/10 18h | 30 | 67 | 29,3 | 30 / 29 | FALLING | 29,0 | FALLING |
| 01/11 00h | 9 | 30 | 31,8 | 9 / 9 | FALLING | 26,7 | ENDED |
| 01/11 06h | 50 | 9 | 32,6 | 46 / 46 | INCREASING | 62,1 | RISING (đợt 2) |
| 01/11 18h | 107 | 50 | 34,5 | 85 / 81 | INCREASING | 62,3 | RISING |
| **02/11 06h** | **204** | 38 | 42,8 | 144 / 128 | INCREASING | **83,8** | RISING |
| 02/11 12h | 178 | 204 | 57,2 | 141 / 126 | STABLE | 50,6 | PEAKED |
| 02/11 18h | 117 | 178 | 69,2 | 94 / 87 | FALLING | 38,9 | FALLING |
| 03/11 00h | 17 | 117 | 74,2 | 15 / 13 | FALLING | 26,0 | ENDED |

Ở đây thấy rõ **Burst** và **Velocity** khác nhau thế nào:

- Lúc 02/11 06h, B = 0,77: 204 bài so với mức nền 42,8, tức vượt nền thật.
- Lúc 03/11 12h (không có trong bảng), n_t = 75 nhưng nền đã lên 76,3 nên B = 0. Topic vẫn "đang được bàn", nhưng **không còn bất thường** so với 3 ngày qua.

### 7.3 Hoa tươi: rác cũng thành trend

| T (UTC) | n_t | kênh / ngoài seed | Score | Trend |
|---|---|---|---|---|
| 01/11 00h | 0 | 0 / 0 | 0 | – (`INSUFFICIENT_DATA`) |
| **01/11 06h** | 30 | 26 / 26 | **98,7** | **RISING** |
| 02/11 06h | 55 | 44 / 44 | 95,4 | RISING |
| 03/11 06h | 40 | 33 / 33 | 75,9 | RISING |
| 04/11 00h | 0 | 0 / 0 | 0 | ENDED |

Cụm 312 bài shop hoa tươi Hà Nội trên Threads đạt **score 98,7**, cao ngang chung kết Olympia. Theo đúng định nghĩa, cụm này "đáp ứng" mọi điều kiện: 26 kênh khác nhau, đều ngoài seed, tăng từ 0 lên 30. Thuật toán không sai. Vấn đề là **đầu vào** chứa bài không thuộc phạm vi. Xem [scraper-backlog.md](scraper-backlog.md) mục 1 và [processing-backlog.md](processing-backlog.md) mục 2–3.

---

## 8. Vì sao DB hiện có 0 trend?

Lần chạy thật duy nhất có T = `05/11 00:00`. Nhưng:

- Scraper chỉ cào từ `03/11 13:21` đến `04/11 13:01` (UTC).
- Bài đăng ngày 04/11 rất ít: Olympia 5 bài, hiến tạng 4 bài.

Nên tại T = 05/11 00:00, window 0 `(04/11 18h, 05/11 00h]` và window 1 gần như **trống với mọi topic**. Cả 28 topic đều có `n_t + n_(t-1) < 10`, tức `enough_data = FALSE` → `INSUFFICIENT_DATA` → không sinh trend nào.

Ví dụ thật, `topic_observation` của hoa tươi tại T = 05/11:

```json
"items": 0, "previous_items": 0, "baseline": 17.83,
"window_counts": [0, 0, 0, 1, 0, 22, 49, 40, 0, 22, 25, 55, 0],
"status": "INSUFFICIENT_DATA", "reasons": ["ENOUGH_DATA_FALSE"],
"evaluation": {"bertrend": {"popularity": 279.5, "signal": "weak"}}
```

`window_counts` đọc từ trái sang phải là window 0, 1, 2, …: hoạt động có ở 12–72 giờ trước, còn hiện tại thì trống. Đây **không phải bug**. Nó đúng với câu hỏi "tại 05/11 00:00, có gì đang nổi?": không có gì cả, vì dữ liệu đã dừng từ trước đó.

Muốn thấy trend trên DB thật thì phải chạy **chuỗi T tăng dần** (backtest), ví dụ từ 31/10 đến 04/11 mỗi 6 giờ. DB đang có run T = 05/11 nên phải xóa kết quả Processing trước. Backend chặn T đi lùi (`PIPELINE_EVALUATION_OUT_OF_ORDER`).

---

## 9. Điểm yếu mà các ví dụ trên phơi ra

Những điểm này **chưa sửa**, là việc sau v0.1:

1. **Nhịp ngày đêm làm trend tắt/bật liên tục.** Olympia bị ENDED 3 lần trong 4 ngày, dù vẫn còn 105 bài lúc bị ENDED (01/11 18h). Nguyên nhân: cửa sổ 6 giờ, và chỉ cần giảm 2 lần liên tiếp là ENDED. Đêm Việt Nam (khoảng 17h–23h UTC) ai cũng đi ngủ, nên lần nào cũng "giảm". Hướng sửa: so với **cùng khung giờ hôm trước**, tăng `falling_windows_to_end`, hoặc chỉ ENDED khi `n_t` thấp hơn mức nền. Cần hiệu chỉnh bằng backtest.
2. **Rác thành trend** (hoa tươi, score 98,7). Lifecycle không phân biệt được "sự kiện" với "nhiều shop cùng đăng". Cần lọc relevance hoặc LLM chấm cụm (processing-backlog mục 2, 3).
3. **`outside_seed_interest` gần như luôn TRUE.** Keyword search cào rất nhiều kênh ngoài seed, nên điều kiện này hầu như không lọc được gì. Ví dụ Olympia: 259/272 kênh ngoài seed.
4. **Trend có thể sinh ra trước sự kiện.** Olympia 31/10 đã RISING. Về mặt định nghĩa thì đúng (đang được bàn tán), nhưng cần ghi rõ trong luận văn.
5. **Hashtag chữ ký có thể là hashtag chủ đề** (`#duonglendinholympia` ở mục 2.2). Hiện vô hại vì chữ vẫn còn, nhưng cần lưu ý khi đánh giá.

---

## 10. Bảng tra cứu nhanh

### Tham số (Backend env `PROCESSING_*`, được chụp lại theo từng run)

| Tham số | Giá trị | Dùng ở |
|---|---|---|
| `MAX_ITEM_AGE` | 720h (30 ngày) | Topic cũ còn được ghép; trend đóng → ARCHIVED |
| `CLUSTER_WINDOW` | 168h (7 ngày) | Bài nào được gom cụm |
| `TREND_WINDOW` | 6h | Độ dài một cửa sổ đếm |
| `BASELINE_WINDOWS` | 12 | Nền = 12 cửa sổ = 72 giờ |
| `COVERAGE_START` | (trống = observation sớm nhất) | Trước mốc này là "không biết" |
| `MIN_CLUSTER_SIZE` / `MIN_SAMPLES` | 150 / 5 (200 trước khi có lọc theo query) | HDBSCAN |
| `UMAP_NEIGHBORS` / `UMAP_COMPONENTS` / `SEED` | 10 / 5 / 42 | UMAP |
| `TOPIC_MATCH_THRESHOLD` | 0,75 | Ghép topic qua các run |
| `QUERY_RELEVANCE_MIN` | 0,21 (trống = tắt) | Bài chỉ đến từ tìm kiếm từ khóa mà cosine đã trừ trung bình với query dưới ngưỡng thì không gom cụm (mục 5.0) |
| `SCORE_N_STAR` | 10 | Dưới 10 bài thì score bị giảm theo tỉ lệ |
| `SCORE_K_B` / `SCORE_K_V` | 2 / 2 | Tăng e² ≈ 7,4 lần thì B/V đạt tối đa |
| `SCORE_RHO` | 0,5 | Trọng số kênh ngoài seed trong Spread |
| `SCORE_W_B` / `W_V` / `W_S` | 0,4 / 0,3 / 0,3 | Trọng số của score |
| `MIN_ITEMS_ENOUGH_DATA` | 10 | `n_t + n_(t-1) ≥ 10` |
| `MIN_CHANNELS_SPREAD` | 3 | Ít nhất 3 kênh |
| `CHANGE_RATIO` | 1,5 | Ngưỡng INCREASING / FALLING |
| `STABLE_OBSERVATIONS` | 3 | 3 lần STABLE → STABLE_TOPIC |
| `FALLING_WINDOWS_TO_END` | 2 | Giảm 2 lần → ENDED |

### Dữ liệu nằm ở đâu

| Collection | Ai ghi | Chứa gì |
|---|---|---|
| `item_observations` | INGEST | Bài thô, không bao giờ sửa |
| `content_items` | INGEST, DISCOVER | Một dòng mỗi bài; `topic_membership` mới nhất |
| `item_documents` | BUILD_DOCUMENTS | Chữ đã làm sạch, cờ rác, hashtag đã xóa (theo version) |
| `document_embeddings` | EMBED | Vector 1.024 chiều, khóa theo document + encoder + hash chữ |
| `query_embeddings` | EMBED (khi bật lọc theo query) | Vector của từng query tìm kiếm, khóa theo hash query + encoder |
| `topics` | DISCOVER | Tên, keyword, centroid, bài đại diện, bài mẫu |
| `topic_assignments` | DISCOVER | Bài nào thuộc topic nào trong run nào |
| `topic_observations` | EVALUATE | Mỗi topic mỗi run: số đếm, điều kiện, topic status, baseline BERTrend |
| `trends` | EVALUATE | Mỗi đợt nổi: trạng thái hiện tại, score, bài bằng chứng |
| `trend_observations` | EVALUATE | Lịch sử trạng thái và score của từng trend qua các run |

### Chạy lại có an toàn không?

Có. Mọi ID đều sinh xác định từ `run_id`, và mỗi step đọc trạng thái **trước** run đó (`status_before`, `centroid_before`). Vì vậy retry một run cho ra đúng kết quả cũ: không nhân đôi topic, không nhảy trạng thái hai lần.
