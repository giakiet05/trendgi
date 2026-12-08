# Giao việc: gán nhãn trend cho toàn bộ corpus 66k

> Soạn ngày 27/11/2026 cho agent thực hiện gán nhãn. Bối cảnh: docs/v0.8.0-plan.md (local reference: `docs/plans/v0.8.0-plan.md`) mục 3.16 (E4).
> Người duyệt: Kiệt. Bộ nhãn trong file này **đã chốt**, không thêm hay bớt nhãn khi chưa hỏi Kiệt.

## 1. Mục đích

Bộ nhãn dùng để đo hệ thống gom cụm và phát hiện trend tốt tới đâu, theo **mức đạt kỳ vọng** chứ không chấm đúng/sai tuyệt đối. Với mỗi trend, ta muốn biết:

- Bài của trend có được gom về **một** topic không (gom về, số mảnh).
- Topic đó có lẫn bài khác không (độ thuần).
- Hệ thống có mở trend không, và mở trễ bao lâu.

Bộ nhãn này thay bộ cũ `sets/topic-labels-20261105` (525 bài, 8 nhãn, các nhãn `finance`/`other_meaningful`/`out_of_scope`). Bộ cũ giữ nguyên, không sửa.

Nhãn phải được gán **độc lập với output của hệ thống**: không đọc `topics`, `trends`, `run_clusters`, `topic_assignments` để quyết định nhãn. Nếu làm vậy, hệ thống sót ca nào thì bộ nhãn cũng sót ca đó.

## 2. Bộ nhãn: 14 trend và `noise`

Mỗi bài nhận **đúng một** nhãn.

| Nhãn | Nội dung | Mốc thời gian (giờ VN, đếm từ dữ liệu) | Dạng |
| --- | --- | --- | --- |
| `organ_donation` | Dự thảo luật cho người dưới 18 tuổi hiến mô, tạng; tranh cãi, lấy ý kiến trẻ em | Khởi phát 21/10 18:00; sóng phụ 28/10 và 02/11 | Nhiều sóng |
| `iphone_duo` | iPhone Duo (máy gập): ra mắt, mở hộp, đánh giá, giá bán, tranh cãi màn hình gập, độ bền | Khởi phát 21/10 18:00, đỉnh 23/10 | Nổ rồi giảm |
| `bigbang` | BIGBANG và tour 2026 (XX: COSMOS), nhất là hai đêm ở Mỹ Đình, Hà Nội: săn vé, phe vé, pass vé, đêm diễn, cảm xúc fan, ký ức thanh xuân | Leo từ 23/10, khởi phát 24/10 12:00, đỉnh 25/10 | Leo rồi nổ |
| `california_fitness` | California Fitness & Yoga đóng cửa hàng loạt cơ sở; quyền lợi hội viên, nhân viên, chuyện mở lại | Từ 24/10, cao nguyên 20–47 bài/ngày tới khoảng 03/11 | Trend dài hạn, tăng chậm |
| `halloween` | Halloween **tại Việt Nam**: phố Bùi Viện, Nguyễn Huệ, hoá trang, sự kiện | Âm ỉ từ 20/10, nổ 30/10 18:00, đỉnh 31/10 | Theo mùa |
| `olympia` | Đường lên đỉnh Olympia 2026: chung kết, thí sinh, Đoàn Lê Anh Đức vô địch, tranh luận sau chung kết | Bàn tán 30–31/10, nổ 01/11 06:00 | Nổ |
| `a2_prison_escape` | Phạm nhân trốn Trại giam A2 (Khánh Hoà) và cuộc truy bắt, kể cả vụ cố thủ cầm kiếm liên quan | Từ 29/10, đỉnh 03/11 | Nhiều sóng |
| `us_midterms` | Bầu cử giữa nhiệm kỳ Mỹ 2026: cuộc đua Quốc hội, dự báo, bỏ phiếu | Quanh 03/11 | Leo tới ngày bầu |
| `laos_na_visit` | Chủ tịch Quốc hội Lào thăm chính thức Việt Nam | Đọc từ dữ liệu | Nổ ngắn |
| `shark_binh_trial` | Phiên toà xét xử Shark Bình và Mr Pips | Từ 26/10, đỉnh 30/10 và 04/11 | Nhiều sóng |
| `quan_nha_haha` | Chương trình thực tế "Quán Nhà Haha" | Rải từ 20/10, tăng dần, các đỉnh 30/10, 01/11, 03/11 | Tăng dần |
| `ecco` | ECCO Việt Nam giải thể/ngừng hoạt động; người lao động, việc làm, lương thưởng **của ECCO** | 02–04/11, 33/40 bài trong ngày 03/11 | Nổ nhỏ, rất ngắn |
| `binance_hack` | Vụ Binance bị hack (khoảng 6,3 tỷ USD) và Bitcoin lao dốc **do vụ hack** | Nền 1–3 bài/ngày, vọt lên 65 bài ngày 30/10, giữ khoảng 30/ngày tới 02/11 | Nổ |
| `france_unrest` | Biểu tình, đình công, bạo loạn ở Pháp, kể cả bài nói chung về làn sóng ở châu Âu | Đã nổ trước khi dữ liệu bắt đầu (107 bài ngày 18/10), giảm dần, nảy lại 27/10 và 01/11 | Đang diễn ra |
| `noise` | Mọi bài còn lại | | |

### Luật cho ca biên

1. **Chủ đề chính quyết định nhãn.** Bài nhắc lướt qua một trend nhưng nói chủ yếu chuyện khác thì là chuyện khác.
2. **Bài bán hàng hay quảng cáo nói về chủ đề của trend vẫn thuộc trend đó.** Ví dụ bài pass vé BIGBANG là `bigbang`, vì phe vé là một phần của sự kiện. Quảng cáo không dính trend nào thì là `noise`.
3. **Ý kiến cá nhân về một trend thuộc trend đó.** Ví dụ fan kể cảm xúc sau đêm diễn BIGBANG là `bigbang`.
4. **Ngôn ngữ không quan trọng.** Bài tiếng Anh hay tiếng Hàn về BIGBANG vẫn là `bigbang`.
5. **Caption mỏng:** gán theo hashtag nếu hashtag xác định được chủ đề, ví dụ `#bigbang` `#mydinh`. Không xác định được thì `noise`.
6. **Cùng chủ đề nhưng không phải sự kiện đó thì là `noise`:**
   - Halloween ở nước ngoài, hoặc quảng cáo đồ Halloween chung chung → `noise`. Halloween ở Việt Nam → `halloween`.
   - Lương thưởng Tết nói chung → `noise`. Lương thưởng ở ECCO → `ecco`.
   - Giá Bitcoin hay crypto nói chung, không nhắc vụ hack Binance → `noise`.
   - Hội viên phòng gym nói chung → `noise`. Có nhắc California Fitness đóng cửa → `california_fitness`.
   - Concert khác (Anh Trai Vượt Ngàn Chông Gai, Mắt Nhắm Mắt Mở…) → `noise`.
   - Bầu cử ở nước khác, hoặc chính trị Mỹ không liên quan cuộc bầu cử giữa kỳ → `noise`.
   - Vụ án khác ngoài Shark Bình/Mr Pips → `noise`.
7. **Bài nói về hai trend:** chọn trend được nói nhiều hơn.
8. **Không quyết được:** gán nhãn khả dĩ nhất và đặt `unsure: true`. Bài `unsure` bị loại khỏi metric, nên đừng lạm dụng.
9. **Bài nằm ngoài mốc thời gian vẫn gán bình thường.** Ví dụ một bài ngày 10/11 nói về phiên toà Shark Bình vẫn là `shark_binh_trial`. Mốc thời gian chỉ để tham khảo, không phải điều kiện.

## 3. Dữ liệu

### Nằm ở đâu

- MongoDB **local** của stack deploy, container `deploy-mongodb-1`, database `trend_detection`. Đây không phải homeserver; không đụng MongoDB homeserver.
- Kết nối cần user/mật khẩu root của container. **Không đọc file `.env`** và **không in mật khẩu ra**. Lấy qua biến môi trường bên trong container:

  ```bash
  docker exec deploy-mongodb-1 sh -c 'mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin trend_detection --eval "db.item_documents.countDocuments({preprocessing_version: \"v3\"})"'
  ```

  Nếu viết script Python, nhờ Kiệt cung cấp URI qua biến môi trường (ví dụ `GT_MONGODB_URI`), đừng hardcode.
- **Chỉ đọc.** Không ghi, không xoá, không tạo index trên database này.

### Tập cần gán

- **Mọi document trong `item_documents` có `preprocessing_version = "v3"`.** Ngày 27/11 có **68.028** document, mỗi `content_item_id` đúng một document.
- Gán cả bài bị cờ loại (`flags.empty_text`, `bot_author`, `reply`, `low_content`). Scorer coi chúng là không được gom cụm; nếu một bài bị loại thật ra thuộc trend thì recall phải bị trừ.
- Vùng quan trọng nhất là các bài có `published_at` từ **13/10/2026 17:00 UTC** đến **04/11/2026 05:00 UTC** (36.824 bài), tức cửa sổ 7 ngày trước run đầu cộng với khoảng chạy của backtest `bt-66k-v07r8`. Nếu phải chia đợt thì làm vùng này trước.
- Theo nguồn (toàn tập v3): news 29.416, threads 21.540, tiktok 9.492, youtube 7.473, facebook 107.

### Trường cần cho LLM

| Lấy gì | Ở đâu |
| --- | --- |
| `content_item_id`, `source`, `channel`, `published_at` | `item_documents` |
| Text đã ghép v3 (title, text, transcript, tags; đã cắt tổng 1.450 ký tự) | `item_documents.analysis_text` |
| Title, text gốc | `item_observations.content.title`, `content.text`; observation lấy theo `item_documents.text_parts[].observation_id`, nếu thiếu thì `content_items.latest_observation_id` |
| Transcript gốc | `item_observations.content.transcript.text`, chỉ khi `content.transcript.status == "SUCCESS"` |
| Tags | `item_observations.content.tags` |

- Đưa cho LLM: nguồn, kênh, **ngày đăng**, title, text gốc (cắt khoảng 2.000 ký tự đầu), transcript (khoảng 1.500 ký tự đầu), tags. Ngày đăng quan trọng để phân biệt sự kiện.
- Bỏ qua OCR (`media_ocr` chỉ có 8 bản ghi).
- File text xuất ra (`texts.jsonl`) **không commit**; `.gitignore` của thư mục đã chặn `sets/*/texts.jsonl` và `sets/*/review.csv`.

## 4. Cách gán

1. **Xuất dữ liệu** ra `sets/trend-labels-20261127/texts.jsonl`, mỗi dòng một bài với các trường ở mục 3.
2. **Lọc thô bằng regex** để có danh sách "nghi thuộc trend" phục vụ kiểm tra chéo (bước 5). Không dùng regex thay cho LLM; regex chỉ để đối chiếu. Gợi ý:

   | Nhãn | Regex (không phân biệt hoa thường) |
   | --- | --- |
   | `organ_donation` | `hiến (mô\|tạng)\|hiến mô, tạng\|ghép tạng` |
   | `iphone_duo` | `iphone duo` |
   | `bigbang` | `big ?bang\|g-?dragon\|taeyang\|daesung` |
   | `california_fitness` | `california fitness\|cali fitness\|california centuryon\|\bcfyc\b\|california (gym\|yoga)` |
   | `halloween` | `halloween` |
   | `olympia` | `olympia\|đường lên đỉnh` |
   | `a2_prison_escape` | `trại giam a2\|trốn trại` |
   | `us_midterms` | `bầu cử giữa (kỳ\|nhiệm kỳ)\|midterm` |
   | `laos_na_visit` | `quốc hội lào` |
   | `shark_binh_trial` | `shark bình\|mr\.? ?pips` |
   | `quan_nha_haha` | `nhà haha` |
   | `ecco` | `\becco\b` |
   | `binance_hack` | `binance` |
   | `france_unrest` | `(biểu tình\|bạo loạn\|đình công).{0,60}(pháp\|paris)\|(pháp\|paris).{0,60}(biểu tình\|bạo loạn\|đình công)` |

3. **LLM gán nhãn** cho mọi bài, theo lô (khoảng 30–50 bài mỗi lần gọi):
   - Prompt gồm: mục 2 nguyên văn (bảng nhãn và luật ca biên), rồi danh sách bài.
   - Danh sách nhãn **đóng**: chỉ được chọn 1 trong 15 giá trị ở mục 2.
   - Trả JSON theo schema, mỗi bài: `content_item_id`, `label`, `unsure` (bool), `reason` (một câu, tiếng Việt hoặc tiếng Anh).
   - Bài trả thiếu, sai schema hoặc nhãn ngoài danh sách thì gọi lại riêng bài đó.
   - Dùng một model duy nhất cho cả tập, ghi tên và phiên bản model vào manifest. Bộ cũ dùng `claude-fable-5-2`.
4. **Ghi kết quả** ra `labels.jsonl` (định dạng ở mục 5).
5. **Kiểm tra chất lượng** và ghi ra `qa.md`:
   - **Regex và nhãn lệch nhau:** bài regex trúng nhãn X nhưng LLM gán khác X, và bài LLM gán X mà regex không trúng. Đếm theo từng nhãn. Đọc lại một phần các bài lệch, sửa nếu LLM sai rõ ràng, ghi lại đã sửa bao nhiêu.
   - **Đường cong theo ngày:** số bài mỗi ngày của từng nhãn. So với cột mốc thời gian ở mục 2; nhãn nào lệch nhiều (ví dụ `ecco` có bài rải từ tháng 10) thì kiểm lại.
   - **Độ ổn định:** gán lại một mẫu ngẫu nhiên 2% (seed cố định) trong một phiên mới, báo tỷ lệ trùng nhãn.
6. **Mẫu để Kiệt duyệt mù:** xuất `review.csv` khoảng 300 bài, chọn theo tầng (khoảng 15 bài mỗi nhãn trend, phần còn lại là `noise`, ưu tiên bài `unsure` và bài lệch regex), seed cố định.
   - File này **không có cột nhãn LLM**; có cột trống `reviewer_label` để Kiệt điền.
   - Giữ một file đối chiếu riêng `review-key.csv` (cũng không commit) chứa nhãn LLM.
   - Lý do duyệt mù: lần duyệt bộ cũ (100/100 đồng ý) nhìn thấy nhãn LLM nên con số có thể bị thổi lên.

## 5. Kết quả bàn giao

Thư mục `experiments/ground-truth/sets/trend-labels-20261127/`:

| File | Commit | Nội dung |
| --- | --- | --- |
| `manifest.json` | Có | Ngày tạo, truy vấn chọn tập, số bài, sha256 của danh sách `content_item_id` đã sắp xếp, model LLM và phiên bản, kích thước lô, phiên bản prompt, đường dẫn tới file này |
| `labels.jsonl` | Có | Mỗi dòng một bài: `{"content_item_id": "...", "label": "bigbang", "unsure": false, "reason": "...", "annotator": "<model>", "source": "tiktok", "published_at": "2026-10-25T11:00:00Z", "corrected": false}` (`corrected` = true nếu bước 5 đã sửa) |
| `rules.json` | Có | Các regex ở bước 2 |
| `prompt.md` | Có | Prompt đã dùng, nguyên văn |
| `qa.md` | Có | Kết quả bước 5: số lệch, số đã sửa, đường cong theo ngày, độ ổn định, phân bố nhãn |
| `texts.jsonl`, `review.csv`, `review-key.csv` | **Không** | Text gốc và file duyệt |

- Script viết ở `experiments/ground-truth/`, tiếng Anh, có docstring, có test cho phần thuần logic (chọn mẫu, kiểm schema, đếm lệch), giống các script đang có (`export_sample.py`, `sampling.py`, `test_*.py`).
- Không cài thêm package khi chưa hỏi Kiệt; `pymongo` đã có trong môi trường của thư mục này.
- Commit một dòng theo Conventional Commits, ví dụ `feat(ground-truth): label 66k corpus with trend labels`, trên nhánh riêng, không commit thẳng `dev`.

## 6. Ngoài phạm vi của việc gán nhãn

- **Sửa scorer** (`scoring.py`, `evaluate.py`) để đọc bộ nhãn mới: việc riêng, làm sau khi Kiệt duyệt nhãn.
- **Bảng kỳ vọng** để chấm theo mức đạt (dưới đây là nháp, Kiệt chưa duyệt ngưỡng). Người gán nhãn **không** đọc hay dùng bảng này.

| Nhãn | Gom về topic chính | Độ thuần | Số mảnh tối đa | Phát hiện |
| --- | --- | --- | --- | --- |
| `organ_donation`, `olympia`, `halloween`, `iphone_duo` | ≥ 0,7 | ≥ 0,7 | 2 | Có, trễ ≤ 24 giờ |
| `bigbang` | ≥ 0,6 | ≥ 0,8 | 3 | Có, trễ ≤ 12 giờ |
| `california_fitness` | ≥ 0,5 | ≥ 0,6 | 2 | Có, trong lúc sự kiện còn diễn ra |
| `a2_prison_escape`, `shark_binh_trial`, `us_midterms`, `laos_na_visit`, `quan_nha_haha` | ≥ 0,6 | ≥ 0,7 | 2 | Có, trễ ≤ 24 giờ |
| `ecco`, `binance_hack` | ≥ 0,6 | ≥ 0,6 | 1 | Có, trễ ≤ 12 giờ |
| `france_unrest` | ≥ 0,6 | ≥ 0,7 | 2 | Không đòi (khởi phát nằm trước dữ liệu) |
| Dương tính giả | Trend mở trên topic có > 50% bài `noise` | | | Càng ít càng tốt, báo số tuyệt đối |
