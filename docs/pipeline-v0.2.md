# Pipeline v0.2: từ bài cào về đến topic và trend

> **Thuộc v0.2.0.** Viết ngày 16/11/2026, khớp code trên nhánh `feat/processing-steps`.
>
> File này thay [pipeline-walkthrough.md](pipeline-walkthrough.md) (viết cho v0.1, trước khi tách step) làm điểm bắt đầu khi muốn hiểu pipeline. Quyết định và lý do nằm ở [ADR-0011](adr/0011-backend-orchestrated-pipeline.md), [ADR-0013](adr/0013-processing-steps-by-checkpoint.md) và [ADR-0014](adr/0014-keyword-proposals-from-topics.md). Định nghĩa topic/trend và công thức điểm vẫn ở [trend.md](trend.md).
>
> Trạng thái ghi bên cạnh từng phần:
> - **[đang chạy]**: đã deploy, đang chạy trên `:3090`.
> - **[chưa deploy]**: code xong, test pass, nằm trên nhánh nhưng chưa lên `:3090`.
> - **[tắt]**: đã deploy hoặc sẵn sàng, nhưng cấu hình đang tắt.

---

## 1. Bức tranh trong 30 giây

```text
Scraper (TikTok, Threads, YouTube, News)
   │  mỗi lần cào trúng một bài = 1 event
   ▼
Kafka (raw-*)  ── lưu vĩnh viễn
   │
   ▼            ┌──────────────── PREPROCESSING: biến event thô thành văn bản sạch ─────────────────┐
SEAL_INPUT ──▶ STORE_OBSERVATIONS ──▶ EXTRACT_OCR ──▶ BUILD_DOCUMENTS
 chốt input     lưu event thô           đọc chữ         ghép + làm sạch text,
                + gom theo bài          trong ảnh       gắn cờ rác
                                        [tắt]
   │
   ▼            ┌────────────────────── PROCESSING: tìm topic và trend tại mốc thời gian T ─────────────────────────┐
SELECT_DOCUMENTS ─▶ EMBED_DOCUMENTS ─▶ FILTER_OFF_QUERY ─▶ CLUSTER_DOCUMENTS ─▶ MATCH_TOPICS ─▶ ANALYZE_TOPICS ─▶ EVALUATE_TRENDS
 chọn bài trong     biến text            bỏ bài lạc          gom cụm              cụm → topic     LLM đặt tên,       đếm, chấm điểm,
 7 ngày, bỏ rác     thành vector         query                (UMAP+HDBSCAN)       giữ ID cũ       chấm nhất quán     cập nhật trend
```

Hai chặng:
- **Preprocessing** làm việc theo **bài**: bài nào mới hoặc đổi thì xử lý bài đó.
- **Processing** làm việc theo **mốc thời gian T**: lấy mọi bài đăng trong 7 ngày trước T, gom cụm lại từ đầu, rồi khớp các cụm với topic cũ.

Backend (Go) điều phối: tạo run, gửi từng step cho processor (Python) chạy, theo dõi trạng thái, cho pause, cancel và retry. Mỗi step chạy xong mới tới step sau. Lỗi ở step nào thì retry đúng step đó, các step đã xong không chạy lại.

---

## 2. Ba loại run

| Loại run | Khi nào dùng | Các step |
|---|---|---|
| **INGEST** | Có dữ liệu mới trong Kafka | SEAL_INPUT → STORE_OBSERVATIONS → EXTRACT_OCR → BUILD_DOCUMENTS → 7 step Processing |
| **REPROCESS** | Đổi cách làm sạch text, cần dựng lại document từ dữ liệu đã lưu | SEAL_INPUT → EXTRACT_OCR → BUILD_DOCUMENTS → 7 step Processing |
| **EVALUATE** | Chỉ tính lại topic/trend tại một mốc T | SEAL_INPUT → 7 step Processing |

- T của INGEST và REPROCESS là lúc seal. T của EVALUATE do người tạo run chọn, và không được sớm hơn T của lần Processing gần nhất. Lý do: trạng thái trend phụ thuộc thứ tự thời gian, chạy lùi sẽ làm sai lịch sử.
- **[chưa deploy]** `EXTRACT_OCR` trong INGEST/REPROCESS. Backend đang chạy trên `:3090` chưa có step này.

---

## 3. Từng step, nói dễ hiểu

### Chặng PREPROCESSING

#### SEAL_INPUT: chốt đầu vào **[đang chạy]**
- Ghi lại chính xác run này xử lý cái gì: với INGEST là đoạn offset Kafka của từng partition (nối tiếp chỗ run trước dừng), với REPROCESS là khoảng thời gian và nguồn. Đồng thời chốt mốc T và chụp lại toàn bộ tham số `PROCESSING_*`.
- Nhờ vậy retry bao nhiêu lần cũng xử lý đúng một đầu vào.

#### STORE_OBSERVATIONS: lưu event thô **[đang chạy]**
- Trước đây step này tên `INGEST`. Đổi tên vì tên cũ trùng với tên loại run.
- Đọc đoạn Kafka đã chốt, kiểm tra từng event theo contract. Event hỏng bị bỏ và có đếm: rỗng, sai JSON, sai schema, sai topic.
- Mỗi event hợp lệ thành một **observation** (`item_observations`), giữ nguyên event gốc và **không bao giờ bị sửa**. Cùng một bài cào 2 lần thì có 2 observation.
- Sau đó tính lại `content_items`: mỗi bài một bản ghi, gồm nội dung mới nhất, ngày đăng, lần đầu và lần cuối thấy.
- Không lọc theo nội dung ở bước này. Bài rác vẫn được lưu, chỉ gắn cờ ở bước sau.

#### EXTRACT_OCR: đọc chữ trong ảnh **[tắt, chưa deploy]**
- Lấy ảnh đã lưu trong MinIO của từng bài (ảnh bìa TikTok, thumbnail YouTube, ảnh đính kèm Threads). Ảnh được đọc bằng key MinIO **chỉ đọc** `processor-ocr`.
- Gửi ảnh lên app `trend-ocr` trên Modal: Paddle tìm vùng có chữ, VietOCR đọc từng vùng trên GPU.
- Kết quả lưu theo hash của ảnh (`media_ocr`), nên mỗi ảnh chỉ đọc một lần dù nhiều bài dùng chung.
- `OCR_PROVIDER` đang để trống, nên step chỉ báo `OCR_NOT_CONFIGURED` rồi bỏ qua. Kho có khoảng 38k ảnh; bật lên là OCR hết số đó, nên đợi Kiệt quyết.

#### BUILD_DOCUMENTS: ghép và làm sạch text **[đang chạy]**
Ghép các phần của bài thành một đoạn **analysis text** để đem embed. Thứ tự: tiêu đề → nội dung → transcript → chữ trong ảnh → tags.

Làm sạch:
- Chuẩn hoá Unicode và khoảng trắng.
- Bỏ hashtag chung chung (`#fyp`, `#xuhuong`…) và hashtag chữ ký của kênh. Hashtag chữ ký là hashtag mà kênh đó gắn vào ít nhất một nửa số bài.
- Bỏ hashtag và phần trùng lặp.

Gắn **cờ rác** (bài vẫn được lưu, chỉ bị loại khi chọn input ở chặng Processing):

| Cờ | Nghĩa |
|---|---|
| `empty_text` | Không còn chữ nào |
| `short_text` | Dưới 24 ký tự |
| `low_content` | Dưới 6 từ có nghĩa (không tính link, @tên, số) |
| `reply` | Bài trả lời trên Threads |
| `bot_author` | Tài khoản bot (`meta.ai`) |

Document có **phiên bản** (`preprocessing_version`). Đổi luật làm sạch thì tạo version mới, bản cũ vẫn giữ để so sánh. Xem mục 5.

### Chặng PROCESSING (tại mốc T)

#### SELECT_DOCUMENTS: chọn bài tham gia **[đang chạy]**
Một bài được chọn khi thoả cả 3 điều kiện:
- document đúng version hiện hành;
- **không** dính cờ rác nào;
- đăng trong **7 ngày trước T** (`PROCESSING_CLUSTER_WINDOW=168h`).

Danh sách bài được chọn lưu theo run trong `run_documents`, nên mọi step sau và mọi lần retry đều thấy cùng một danh sách. Step cũng đếm số bài bị loại theo từng cờ để dashboard hiện. Đây là **lớp lọc thứ nhất**: lọc theo luật, làm trước khi embed.

#### EMBED_DOCUMENTS: biến text thành vector **[đang chạy]**
- Dùng model `intfloat/multilingual-e5-large-instruct` (đã pin revision) chạy GPU trên Modal (app `trend-embed`). Mỗi bài thành một vector 1024 chiều.
- Vector được **cache**: bài nào đã có vector cho đúng text đó thì không embed lại. Thường mỗi run chỉ phải embed bài mới.
- Cũng embed luôn các câu query keyword, ví dụ "bigbang hà nội", để step sau dùng.

#### FILTER_OFF_QUERY: bỏ bài lạc query **[đang chạy]**
- Chỉ xét bài lấy về từ **tìm kiếm theo keyword** (bài từ kênh seed thì luôn giữ).
- So độ giống giữa vector của bài và vector của câu query. Trước khi so, trừ đi vector trung bình, vì bài mạng xã hội tiếng Việt nào cũng giống nhau một phần.
- Dưới **0,21** (`PROCESSING_QUERY_RELEVANCE_MIN`) thì loại, ghi lý do `off_query`. Ví dụ: query "bigbang hà nội" kéo về hàng trăm bài shop hoa; các bài đó bị loại ở đây.
- Đây là **lớp lọc thứ hai**. Phải làm sau khi embed vì cần vector. Vector của bài bị loại vẫn còn trong cache, nên đổi ngưỡng thì không phải embed lại.

#### CLUSTER_DOCUMENTS: gom cụm **[đang chạy]**
Bốn bước nhỏ chạy liền nhau trong RAM:
1. `reduce`: UMAP giảm vector từ 1024 xuống 5 chiều.
2. `cluster`: HDBSCAN gom các bài gần nhau thành cụm. Cụm phải có ít nhất **100 bài** (`PROCESSING_MIN_CLUSTER_SIZE`, đổi từ 150 ngày 15/11). Bài không thuộc cụm nào là outlier.
3. `merge`: hiện **không làm gì**. Đo thấy không có chủ đề nào bị chẻ ra nhiều cụm nên không cần gộp (mục 7).
4. `describe`: dùng BERTopic tính **keyword** cho mỗi cụm (c-TF-IDF, có tách từ tiếng Việt bằng `underthesea` và bỏ stop words), chọn 3 bài đại diện và 10 bài mẫu ngẫu nhiên.

Kết quả là các **cụm của run này** (`run_clusters`). Cụm chưa phải topic.

#### MATCH_TOPICS: biến cụm thành topic **[đang chạy]**
- So mỗi cụm mới với các topic đã có, dựa trên độ giống của tâm cụm.
- Giống từ **0,75** trở lên thì cụm nối vào topic cũ, giữ nguyên ID; nếu không thì tạo topic mới. Mỗi topic cũ nhận tối đa một cụm.
- Ghi `topics`, `topic_assignments` (bài nào thuộc topic nào trong run này) và `content_items.topic_membership`.

#### ANALYZE_TOPICS: LLM đọc và đánh giá topic **[đang chạy]**
Gọi OpenAI `gpt-6-luna` hai lần cho mỗi topic:
- **Decisions API** chấm, có xác suất cho từng mức:
  - `coherence`: các bài có cùng nói một chuyện không (`COHERENT` / `MIXED` / `INCOHERENT`);
  - `scope`: loại chủ đề (`EVENT` / `GENERAL` / `COMMERCIAL` / `CHITCHAT`).
- **Responses API** viết **tên** và **tóm tắt** tiếng Việt.

Thêm vài quy tắc:
- Xác suất INCOHERENT từ **0,5** trở lên thì topic bị gắn cờ tạp. Dashboard vẫn hiện topic đó, kèm badge và bộ lọc để ẩn.
- Chỉ gọi LLM cho topic mới, hoặc topic mà tập bài đổi nhiều (Jaccard dưới 0,7). Topic còn lại dùng lại kết quả cũ. Khoảng 30 topic tốn cỡ 1 cent.
- **[chưa deploy]** Với topic `COHERENT`, không bị gắn cờ, `scope` là `EVENT`, LLM đề xuất 1–3 câu tìm kiếm. Các câu này vào `keyword_proposals` để admin duyệt (mục 6).

#### EVALUATE_TRENDS: tính trend **[đang chạy, giữ nguyên từ v0.1]**
- Với mỗi topic, đếm số bài theo **cửa sổ 6 giờ**, so với mức nền (trung bình 12 cửa sổ trước), đếm số kênh độc lập, kênh ngoài seed, số nền tảng, rồi ra **TrendScore**.
- Cập nhật vòng đời trend: CANDIDATE → RISING ↔ PEAKED ↔ FALLING → ENDED (hoặc DISMISSED).
- v0.2 không sửa phần này. Sửa phương pháp trend và phân tích trend để sang [v0.3](v0.3.0-plan.md).

---

## 4. Dữ liệu nằm ở đâu (MongoDB `trend_detection`)

| Collection | Chứa gì | Step ghi |
|---|---|---|
| `item_observations` | Event thô, mỗi lần cào một bản, không bao giờ sửa | STORE_OBSERVATIONS |
| `content_items` | Mỗi bài một bản: nội dung mới nhất, ngày đăng, topic hiện tại | STORE_OBSERVATIONS, FILTER_OFF_QUERY, MATCH_TOPICS |
| `media_ocr` | Chữ đọc được trong từng ảnh (theo hash ảnh) | EXTRACT_OCR |
| `item_documents` | Văn bản đã làm sạch, mỗi bài một bản cho mỗi version | BUILD_DOCUMENTS |
| `run_documents` | Bài được chọn trong một run, lý do bị loại, nhãn cụm | SELECT_DOCUMENTS, FILTER_OFF_QUERY, CLUSTER_DOCUMENTS |
| `document_embeddings`, `query_embeddings` | Vector của bài và của query (cache) | EMBED_DOCUMENTS |
| `run_clusters` | Cụm của một run: keyword, tâm cụm, bài đại diện | CLUSTER_DOCUMENTS |
| `topics` | Topic dài hạn, kèm `analysis` của LLM | MATCH_TOPICS, ANALYZE_TOPICS |
| `topic_assignments` | Bài nào thuộc topic nào trong từng run | MATCH_TOPICS |
| `keyword_proposals` | Câu tìm kiếm LLM đề xuất, chờ admin duyệt | ANALYZE_TOPICS **[chưa deploy]** |
| `topic_observations`, `trends`, `trend_observations` | Số liệu theo cửa sổ và vòng đời trend | EVALUATE_TRENDS |
| `pipeline_runs` | Run, step, attempt, tham số đã chụp | Backend |

---

## 5. Document v2 và v3

| | **v2** **[đang chạy trên `:3090`]** | **v3** **[bật trong code, chưa deploy]** |
|---|---|---|
| Độ dài | Không giới hạn; e5 tự cắt sau 512 token mà không báo | Ngân sách 1.450 ký tự, mỗi phần có trần riêng (tiêu đề 300, nội dung 1.000, transcript 600, OCR 400, tags 200), cắt ở ranh giới từ, có ghi phần nào bị cắt |
| Mô tả YouTube | Giữ nguyên | Bỏ dòng ngắn chỉ có link, số điện thoại, email, "đăng ký kênh", facebook/zalo/hotline |
| Transcript | Ghép nguyên văn | Bỏ `[âm nhạc]`, `>>`, câu lặp |
| Chữ trong ảnh (OCR) | Không có | Có, bỏ các mảnh rác dưới 3 chữ cái/số |

- Ngân sách 1.450 ký tự lấy từ phép đo tokenizer e5: trung bình 3,6 ký tự/token, nhóm 10% thấp nhất 2,9. Trước đây 20,7% bài YouTube bị vượt 512 token.
- Từ 16/11 code đã chuyển sang v3 (`PREPROCESSING_VERSION = "v3"`). Processing chỉ chọn document đúng version này, nên DB đang có document v2 cần một run REPROCESS trước khi EVALUATE thấy bài (mục 9).

---

## 6. Đề xuất keyword từ topic **[chưa deploy]**

1. `ANALYZE_TOPICS` sinh đề xuất cho topic tốt (COHERENT, không bị gắn cờ, là sự kiện), bỏ những câu đã có trong danh sách keyword.
2. Admin mở trang **Keyword proposals** trên dashboard, xem topic gốc, chọn nguồn (TikTok/Threads/YouTube) rồi **duyệt** hoặc **từ chối**.
3. Duyệt thì backend tạo keyword nguồn gốc `TOPIC`, gắn với topic đó; lần cào sau scraper sẽ tìm theo keyword này. Câu đã bị từ chối thì không đề xuất lại nữa.

Phải duyệt tay vì nếu tự động, một topic rác sẽ tự kéo thêm rác về ([ADR-0014](adr/0014-keyword-proposals-from-topics.md)).

---

## 7. Thử nghiệm: CLI lab và các con số

**CLI lab** là lệnh để thử nghiệm trên **bản sao DB** (Mongo `lab-mongo`, database `lab`), không bao giờ ghi vào `trend_detection`:

```bash
experiments/lab/lab.sh snapshot                       # copy dữ liệu từ DB thật sang lab
experiments/lab/lab.sh import-transcripts             # nạp transcript cào bù vào lab
experiments/lab/lab.sh build --base-run <id> --version v3   # dựng document version khác trong lab
experiments/lab/lab.sh ocr --base-run <id> --limit 20       # OCR vài bài trong lab
experiments/lab/lab.sh run --base-run <id> --name <tên> --version v3 --seeds 42,43,44,45,46 --set min_cluster_size=100
experiments/lab/lab.sh summary                        # bảng so sánh mọi thử nghiệm
```

Chấm bằng bộ 525 bài có nhãn (`experiments/ground-truth`, nhãn do LLM gán, chỉ để so tương đối) tại T = 05/11. Mỗi cấu hình chạy 5 seed, vì chỉ đổi seed thôi F1 đã dao động khoảng ±0,02.

| Thử nghiệm (5 seed) | Precision | Recall | F1 | Rác lọt vào cụm | ARI |
|---|---|---|---|---|---|
| v2, cấu hình cũ (`min_cluster_size` 150) | 0,805 | 0,899 | 0,832 ± 0,018 | 0,330 | 0,807 |
| v3 (cắt độ dài + bỏ dòng thừa YouTube) | 0,786 | 0,893 | 0,816 ± 0,017 | 0,381 | 0,810 |
| v3 + transcript | 0,782 | **0,916** | 0,818 ± 0,004 | 0,347 | **0,841** |
| v3 + transcript, `min_cluster_size` 100 | **0,804** | 0,912 | **0,841 ± 0,016** | **0,279** | 0,837 |

Đọc bảng:
- **Transcript giúp thật**: recall và ARI tăng gấp nhiều lần độ dao động giữa các seed.
- **`min_cluster_size` 100 giúp thật**: cụm bigbang tách được khỏi cụm tán gẫu thường xuyên hơn.
- v3 riêng phần làm sạch YouTube thì không đo được khác biệt.
- `min_samples`, HDBSCAN `leaf` và gộp cụm không giúp: `leaf` làm recall rơi xuống 0,62–0,78, còn gộp cụm thì không có chủ đề nào bị chẻ để mà gộp.
- Chi tiết đầy đủ: [experiments/ground-truth/README.md](../experiments/ground-truth/README.md).

---

## 8. Tham số đang dùng (`deploy/processing.env`)

| Tham số | Giá trị | Ý nghĩa |
|---|---|---|
| `PROCESSING_CLUSTER_WINDOW` | 168h | Gom cụm trên bài đăng trong 7 ngày trước T |
| `PROCESSING_MIN_CLUSTER_SIZE` | **100** | Cụm phải có ít nhất 100 bài (đổi từ 150 ngày 15/11) |
| `PROCESSING_MIN_SAMPLES` | 5 | Độ khắt khe của HDBSCAN (đo thấy gần như không ảnh hưởng) |
| `PROCESSING_UMAP_NEIGHBORS` / `_COMPONENTS` | 10 / 5 | Tham số UMAP |
| `PROCESSING_SEED` | 42 | Cố định để kết quả lặp lại được |
| `PROCESSING_QUERY_RELEVANCE_MIN` | 0,21 | Ngưỡng lọc bài lạc query |
| `PROCESSING_TOPIC_MATCH_THRESHOLD` | 0,75 | Ngưỡng nối cụm mới vào topic cũ |
| `PROCESSING_TREND_WINDOW` / `_BASELINE_WINDOWS` | 6h / 12 | Cửa sổ đếm trend và số cửa sổ làm mức nền |
| `EMBEDDING_*` | e5-large-instruct trên Modal | Model embed, đã pin revision |
| `LLM_MODEL` / `LLM_REASONING_EFFORT` | gpt-6-luna / low | Model LLM cho `ANALYZE_TOPICS` |
| `LLM_INCOHERENT_FLAG_MIN` | 0,3 | Ngưỡng gắn cờ tạp, hiệu chỉnh 16/11 bằng cụm trộn có kiểm soát ([llm-calibration](../experiments/llm-calibration/README.md)) |
| `OCR_PROVIDER` | (trống) | OCR đang tắt |

Tham số `PROCESSING_*` được chụp vào từng run lúc tạo. Đổi giá trị thì phải khởi động lại server, và chỉ run tạo sau đó mới dùng giá trị mới.

---

## 9. Cái gì đã deploy, cái gì chưa

**Đang chạy trên `:3090`** (deploy ngày 15/11/2026):
- Pipeline tách step mới (ADR-0013), đổi tên `INGEST` thành `STORE_OBSERVATIONS`.
- `ANALYZE_TOPICS`: 31 topic hiện có đã có tên và tóm tắt do LLM viết.
- `min_cluster_size` 100.

**Code xong trên nhánh `feat/processing-steps`, chưa deploy:**
- Step `EXTRACT_OCR` (OCR vẫn tắt) và app Modal `trend-ocr` (app đã deploy lên Modal).
- Document v3 (cắt độ dài, bỏ dòng thừa YouTube, làm sạch transcript, phần OCR).
- Dọn keyword (tách từ `underthesea`, stop words).
- Đề xuất keyword từ topic, kèm trang duyệt trên dashboard.
- CLI lab.

**Đưa document v3 + transcript lên `:3090`:**
1. ~~đổi `PREPROCESSING_VERSION` sang `v3`~~: xong 16/11;
2. nạp transcript cào bù vào `trend_detection`: lệnh `trend-processor import-transcripts` đã có (16/11, cách chạy trong `apps/processor/README.md`), chưa chạy;
3. chạy một run REPROCESS cửa sổ rộng để dựng lại document cho khoảng 66k bài (việc vận hành).

**Đã xong 16/11:** scheduler scraper và INGEST (đợt 0), bước 8 (giữ prompt v2, ngưỡng gắn cờ 0,3), duyệt 100 nhãn (đồng ý 100/100).

**Còn lại của v0.2:** merge vào `dev` và tag `v0.2.0`.
