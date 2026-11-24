# Việc tồn đọng của stage Processing

> Ghi ngày 13/11/2026, sau khi chạy preprocessing v2 và gom cụm một lần tại T = 05/11/2026 (cửa sổ 7 ngày, `min_cluster_size=200`, `min_samples=5`, ra 28 topic). Cập nhật 15/11/2026: mục 2 đã làm; mục 1 có bộ nhãn LLM (chưa có nhãn người duyệt); mục 3 đang làm theo [ADR-0013](adr/0013-processing-steps-by-checkpoint.md).

## Bối cảnh

Các cụm gọi là "rác" chưa chắc là lỗi gom cụm. Về mặt thuật toán, chúng là những nhóm bài giống nhau thật (shop hoa tươi, tán gẫu đời thường, caption chỉ có hashtag kênh). Chúng chỉ là những cụm mình không mong muốn cho bài toán phát hiện sự kiện. Vì vậy, đánh giá phải tách hai câu hỏi:

1. Thuật toán có gom đúng những bài cùng chủ đề hay không.
2. Dữ liệu đầu vào có chứa những bài không thuộc phạm vi phân tích hay không.

Hiện mọi nhận xét chất lượng chỉ dựa trên regex keyword tự đặt cho 8 chủ đề mục tiêu ([seed-channel-candidates.md](seed-channel-candidates.md) mục 7) và đọc lướt bài đại diện. Đây là proxy, không phải số liệu đo được.

Số liệu tham chiếu của lần chạy v2:

- Cụm shop hoa tươi có 312 bài.
- Cụm tán gẫu/giải trí chung có 1.953 bài.
- 8 chủ đề mục tiêu đều có cụm riêng.
- Bài lạc query đo bằng so khớp chữ trên v1: 2.363 bài.

## 1. Bộ nhãn tay để đánh giá

Mục tiêu là có số liệu cho luận văn, và so được v1 với v2 hoặc các bộ tham số một cách công bằng.

- **Lấy mẫu:** 300–500 document trong cửa sổ đánh giá.
  - Phân tầng theo nguồn (TikTok, YouTube, Threads, News) và theo scope (`seed` / `expanded`).
  - Lấy thêm một phần từ outlier để đo recall.
  - Seed cố định, lưu manifest gồm ID document, version preprocessing và thời điểm T.
- **Nhãn:**
  - Một trong 8 chủ đề mục tiêu, hoặc "chủ đề khác có nghĩa" (tin tức, thể thao…), hoặc "ngoài phạm vi" (quảng cáo, tán gẫu, bài lạc query).
  - Nếu tách được thì ghi thêm lý do ngoài phạm vi.
- **Chỉ số:**
  - Precision và recall theo chủ đề: cụm khớp nhất của mỗi chủ đề chứa bao nhiêu bài đúng, và bắt được bao nhiêu bài của chủ đề đó.
  - Tỉ lệ bài ngoài phạm vi lọt vào cụm.
  - Tỉ lệ bài có nghĩa bị đẩy ra outlier.
  - ARI/NMI trên phần mẫu có nhãn.
- **Dùng để:**
  - So v1 với v2.
  - Hiệu chỉnh `min_cluster_size` và `min_samples`.
  - Kiểm chứng bộ lọc relevance (mục 2) và bước LLM (mục 3).
- **Ghi chú:**
  - Nhãn phải gắn trên raw observation, không phụ thuộc kết quả gom cụm, để không thiên vị.
  - Giữ bộ nhãn cố định qua các lần so sánh.

## 2. Lọc bài lạc query theo độ liên quan ngữ nghĩa

> **Đã làm** (`b743c42`, 14/11/2026). Ngưỡng `PROCESSING_QUERY_RELEVANCE_MIN=0.21` (cosine sau khi căn giữa), chạy thật ở run deploy `01a1d95c` (T = 05/11): 1.803 document bị lọc, tỉ lệ rác lọt vào cụm giảm từ 0,779 xuống 0,335. Số liệu và cách chọn ngưỡng ở [experiments/ground-truth/README.md](../experiments/ground-truth/README.md). Hiện bộ lọc nằm trong `DISCOVER_TOPICS`; theo [ADR-0013](adr/0013-processing-steps-by-checkpoint.md) nó sẽ thành step riêng `FILTER_OFF_QUERY`. Phần dưới là thiết kế ban đầu, giữ lại để tham khảo.

Keyword search của các nền tảng, nhất là Threads, trả về cả những bài chỉ khớp một phần từ. Ví dụ:

- "bigbang hà nội" ra 302 bài shop "hoa tuoi ha noi".
- "california fitness đóng cửa" ra bài "quán đóng cửa lúc 22h".

So khớp chữ không đủ:
- Báo nhầm bài viết "BTC" khi query là "giá bitcoin".
- Để lọt bài shop vì khớp cụm "ha noi".

Hướng làm:

- **Áp cho ai:** chỉ bài có `discovery.scope = expanded` và có `query`. Bài từ kênh seed không áp.
- **Cách lọc:**
  - Embed từng query bằng cùng encoder e5 (khoảng 34 query), cache theo identity của encoder.
  - Tính cosine giữa bài và query đã tìm ra nó. Một bài có thể có nhiều query, khi đó lấy giá trị lớn nhất.
  - Dưới ngưỡng thì không đưa vào gom cụm.
- **Vị trí:** thuộc Processing (trước DISCOVER_TOPICS), vì cần embedding. Document vẫn được lưu, chỉ ghi lý do bị loại và đếm vào counter của step.
- **Ngưỡng:** là tham số snapshot theo run (ví dụ `PROCESSING_QUERY_RELEVANCE_MIN`). Hiệu chỉnh bằng cách xuất mẫu ở vài ngưỡng để duyệt tay, sau đó đo trên bộ nhãn ở mục 1.

## 3. LLM chấm độ nhất quán của cụm

Một số cụm không lọc được bằng rule: cụm tán gẫu chung, hoặc cụm nhiều shop khác nhau cùng bán một mặt hàng.

- **Đầu vào:** gửi keyword, bài đại diện và mẫu ngẫu nhiên đã lưu ở `topics.sample_document_ids`. Không gửi riêng bài gần centroid, vì những bài đó luôn trông nhất quán.
- **Đầu ra:**
  - `coherence_score`, `is_coherent`, lý do.
  - Nhãn phạm vi: sự kiện, chủ đề chung, thương mại, tán gẫu.
- **Cách dùng kết quả:** cụm không nhất quán hoặc ngoài phạm vi chỉ bị gắn cờ và loại khỏi xếp hạng trend, không xóa. Field `topics.quality` đã chừa sẵn.
- **Tái lập:** model và prompt lưu theo version, temperature 0.
- **Kiểm chứng:** gắn nhãn tay khoảng 50–100 cụm, dùng chung quy trình với mục 1.

## 4. Nạp transcript YouTube/TikTok vào dataset

Code processor đã hỗ trợ transcript: `selection.py` chọn observation có transcript `SUCCESS` (mượn từ observation cũ nếu bản mới nhất không có), và `compose.py` ghép theo thứ tự title, text, transcript, tags. Nhưng dữ liệu chưa có: kiểm tra ngày 13/11/2026 cho thấy `content_items` và `item_observations` trong `trend_dataset` có 0 bản ghi mang `content.transcript`. `item_documents` chỉ có part `title` và `text`. Nghĩa là lần chạy v2 hoàn toàn không dùng transcript.

Transcript thật đã có trong output backfill (`experiments/transcripts/output/`), mỗi nguồn nằm ở một file riêng:

| | YouTube | TikTok |
|---|---|---|
| File | `dataset-with-transcripts-youtube-restart-20261108T1203/raw-posts.jsonl` | `dataset-with-transcripts-tiktok-headless-20261109/raw-posts.jsonl` |
| Số video | 7.470 | 8.991 |
| `SUCCESS` | 6.489 (86,9%): 6.369 tự sinh, 120 làm tay | 5.711 (63,5%) |
| `NO_TRACKS_OBSERVED` | 567 | 2.847 |
| `LANGUAGE_UNAVAILABLE` | 448 | 332 |
| `FAILED` | 32 | 119 |
| Chưa chạy | 0 | 699 |
| Độ dài transcript (p10 / trung vị / p90, ký tự) | 671 / 4.135 / 34.481 | 218 / 1.263 / 3.244 |

Lấy mẫu ngẫu nhiên thấy nội dung là lời nói tiếng Việt thật, khớp tiêu đề. Đoạn mở đầu lặp nhiều nhất là lời chào cố định của kênh, quảng cáo, clip giá vàng hằng ngày, tức lặp tự nhiên chứ không phải lỗi.

Việc cần làm:

- **Chạy nốt TikTok:** lần backfill headless dừng ở trạng thái `PARTIAL` vì circuit breaker mở (`CIRCUIT_OPEN_UNEXPECTED_ORIGIN`), còn 699 video chưa chạy. Resume lần chạy đó trước khi merge.
- **Merge hai file:** hai file đều chứa đủ 66.817 dòng nhưng mỗi file chỉ có transcript của một nguồn. Cần ghép thành một bộ: lấy `content.transcript` của YouTube từ file YouTube, của TikTok từ file TikTok, các field còn lại giữ nguyên bản gốc.
- **Nạp lại vào `trend_dataset`:** import lại observation từ bộ đã merge, sau đó chạy lại BUILD_DOCUMENTS với version preprocessing mới. Kiểm tra counter `transcript_borrowed` và số document có part `transcript`.
- **Làm sạch transcript tự sinh:**
  - Bỏ tag chú thích âm thanh như `[âm nhạc]` và `>>`.
  - Phụ đề tự sinh của livestream có thể là lời bài hát nghe sai (ví dụ `DdeGAPIxS2Y` ra chuỗi lời tiếng Anh vô nghĩa). Cần cân nhắc giới hạn độ dài transcript (p90 của YouTube là khoảng 34k ký tự, vượt xa giới hạn token của encoder) hoặc chỉ lấy đoạn đầu.
- **Đo lại:** so cụm có và không có transcript trên bộ nhãn ở mục 1, nhất là với TikTok, nơi caption thường chỉ có hashtag.

## 5. Giảm thời gian gom cụm khi cửa sổ lớn (chưa làm)

> Ghi ngày 24/11/2026 sau series `bt-66k-v06`. **Chưa làm:** Kiệt chưa thấy lý do đủ mạnh để làm (24/11). Mở lại khi CLUSTER trở thành nút thắt thật trên homeserver.

**Số liệu:**
- Cửa sổ gom cụm 7 ngày (`cluster_window_hours=168`) nên số bài mỗi run tăng theo mật độ đăng bài: 3.195 bài (T = 20/10) lên 17.723 bài (T = 02/11), và khoảng 22.000 ở các run cuối.
- CLUSTER (UMAP + HDBSCAN) tăng từ khoảng 40 giây lên 94 giây.
- Trên homeserver mỗi 6 giờ chỉ có một run INGEST, nên 1–2 phút là chấp nhận được; chỉ backtest nhiều run liên tiếp mới thấy chậm.
- Phần tốn thời gian hơn là gọi LLM lần lượt; việc đó đã đưa vào [v0.7.0-plan.md](v0.7.0-plan.md) (gọi song song, kết quả không đổi).

**Các cách đã cân nhắc** (đều **làm đổi kết quả gom cụm**, nên phải thử trong lab và đo lại số liệu luận văn trước khi dùng):

| Cách | Làm gì | Được | Mất |
| --- | --- | --- | --- |
| Thu hẹp cửa sổ | `cluster_window_hours` 168 → ví dụ 72 | Ít bài hơn nhiều mỗi run | Topic chỉ "nhớ" 3 ngày; sự kiện kéo dài (BIGBANG) dễ bị tách hơn |
| Fit UMAP trên mẫu | Fit trên khoảng 5.000 bài ngẫu nhiên, `transform` các bài còn lại | UMAP nhanh hơn rõ khi cửa sổ lớn | Cụm hơi khác so với fit trên toàn bộ |
| Giảm tham số UMAP | Ít `umap_neighbors` hoặc ít vòng lặp hơn | Nhanh hơn một chút | Cấu trúc cụm thay đổi |
| Giới hạn số bài mỗi run | Lấy mẫu khi cửa sổ quá đông | Thời gian chạy ổn định | Mất bài; sự kiện nhỏ có thể không đủ thành cụm |

**Muốn làm thì cần:** đo trên lab (`trend-processor lab run` với `CachingReducer`) các chỉ số đã dùng ở v0.4 (recall sự kiện mẫu, báo nhầm mỗi ngày, số sự kiện bị tách), so với cấu hình hiện tại, và chỉ đổi khi số liệu không xấu đi.

## Thứ tự đề xuất

Nên làm bộ nhãn (mục 1) trước, để mục 2 và mục 3 có thước đo khi hiệu chỉnh. Bộ lọc relevance (mục 2) đánh vào nguồn rác lớn nhất còn lại. Bước LLM (mục 3) xử lý phần còn sót và làm cùng đợt LLM phân tích cụm. Nạp transcript (mục 4) làm thay đổi analysis text của mọi document video, nên làm trước khi hiệu chỉnh ngưỡng ở mục 2. Nếu làm sau thì phải hiệu chỉnh lại.
