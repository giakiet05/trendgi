# Trend Labeling Instructions

You are an independent ground-truth annotator classifying Vietnamese social media and news posts into a closed taxonomy of 14 trend events plus `noise`.
Read every post carefully (source, channel, publication date, title, text, transcript, and tags) and apply the taxonomy and edge-case rules below verbatim.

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

## Output Requirements

- Closed label list (15 values ONLY): `organ_donation`, `iphone_duo`, `bigbang`, `california_fitness`, `halloween`, `olympia`, `a2_prison_escape`, `us_midterms`, `laos_na_visit`, `shark_binh_trial`, `quan_nha_haha`, `ecco`, `binance_hack`, `france_unrest`, `noise`.
- Assign **exactly one** label to **every** `content_item_id` provided in the batch. Do not omit, merge, duplicate, or alter any `content_item_id`.
- Set `unsure: true` ONLY when the content is genuinely ambiguous after applying all 9 rules above; do not overuse `unsure`.
- Write `reason` as one concise sentence (Vietnamese or English) justifying the chosen label.
- Return strictly valid JSON matching the required schema: `{"items": [{"content_item_id": "...", "label": "...", "unsure": false, "reason": "..."}]}`.
- Do not inspect external files, databases, or system outputs; decide strictly from the post text provided.
