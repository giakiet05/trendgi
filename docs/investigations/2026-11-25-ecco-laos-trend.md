# Ca trend "lao động, lào, chủ tịch" (series `bt-66k-v07r3`)

> Ghi ngày 25/11/2026. Dữ liệu lấy trực tiếp từ MongoDB local (`trend_detection`, namespace `bt-66k-v07r3`), code ở `dev` 0c0356e.
> Kết luận ngắn: không có bug, mọi bước chạy đúng thiết kế. Ca này lộ ra hai điểm yếu: hệ thống **không xử lý được hai topic bị gộp vào một cụm**, và **độ trễ GENERAL (k = 2) vẫn hoãn đóng trend cả khi topic vừa đổi thành viên lớn**.

## ID để tra lại

| Thứ | ID |
|---|---|
| Topic lao động | `4d425489-7c6c-5f26-af5b-78f698eb0e96` |
| Trend ECCO | `8d0555dc-6908-5070-ad34-96e36e706077` |
| Topic Lào bị nuốt | `07b30cfb-6b3a-519d-b63c-007c26f06545` |
| Run mở trend (03/11 11:00 UTC) | `01a2104e-9fb9-75df-a7e7-bf1a9bd4017d` |
| Run trước khi gộp (03/11 23:00) | `01a21052-58d6-7e52-a63e-ff3ae477c1da` |
| Run gộp, cuối series (04/11 05:00) | `01a21053-df7a-7606-9ce7-2157c30a56bf` |

## Trend ECCO có tồn tại, chỉ bị đổi tên

- Trend `…6e706077` **chính là trend ECCO**, mở lúc 03/11 11:00.
- Tên hiện tại "Tin lao động nổi bật giữa cụm tin việc làm và Việt–Lào" do ANALYZE_TRENDS viết lại ở run cuối, sau khi topic bị gộp.
- `topic_at_open` vẫn giữ bản lúc mở: **"Đóng cửa nhà máy ECCO và lương thưởng Tết 2027"**. Trang trend có hiện mục "Topic when the trend opened".
- Vì vậy nhìn danh sách trend thì không thấy chữ "ECCO" đâu.

## Diễn biến

1. **Topic là "thùng chứa" chung chung từ đầu.**
   - Ra đời 30/10, gom tin chính sách lao động, lương và Bộ Nội vụ.
   - 12 lần LLM phân tích: 10 lần `GENERAL`, 2 lần `EVENT` (30/10 05:00 và 03/11 11:00). Cả 12 lần coherence đều `MIXED`.
2. **03/11 11:00, trend mở (đúng).**
   - Tin ECCO chấm dứt hoạt động, hơn 1.600 công nhân, đổ vào topic: 58 bài trong 6 giờ, kỳ vọng 17,3. z = 9,49, có 35 kênh, spread 0,95.
   - Run này topic có thành viên đổi nên LLM phân tích lại và gắn `EVENT`. Mọi cổng (coverage, volume, channels, coherent, scope) đều `TRUE`, ra `TREND_CREATED`.
3. **03/11 17:00:** 23 bài, kỳ vọng 3,9, z = 8,59, vẫn CANDIDATE (`WAITING_FOR_RISE`).
4. **03/11 23:00:** 0 bài trong cửa sổ 6 giờ, nhưng trend được xác nhận thành RISING (`TREND_DETECTED`) theo vòng đời v2.
5. **04/11 05:00, run cuối: HDBSCAN gộp hai topic vào một cụm.**
   - Cụm mới 487 bài, gồm 257 bài của topic lao động, **178 bài của topic Lào** ("Chủ tịch Quốc hội Lào thăm chính thức Việt Nam") và 43 bài mới hoặc outlier.
   - MATCH ghép một-một theo số bài chung: cụm nhận ID của topic lao động (257 > 178).
   - Topic Lào không còn cụm nào để nối, nên **biến mất im lặng**: `last_seen_at` dừng ở 03/11 23:00, trend Lào (`…0173ed46`, FALLING) bị bỏ lơ.
   - `joined_clusters = 0`: tính năng join của đợt 3 **không liên quan**, vì join chỉ xử lý chiều ngược lại (một topic tách thành nhiều cụm).
   - LLM phân tích lại và gắn `GENERAL`: "Tin lao động và hoạt động Việt Nam – Lào".
6. **Vì sao trend không đóng mà còn "tăng":**
   - Độ trễ `detection.general_end_analyses = 2`: đây mới là lần GENERAL đầu tiên sau khi mở trend, nên giữ. Bản `bt-66k-v07r0` (k = 1) đóng trend này đúng ở run này.
   - `share_24h` tăng giả từ 0,0246 lên 0,0377: share tính theo thành viên **hiện tại**, nên các bài Lào vừa bị gộp vào cũng bị đếm. Cửa sổ 6 giờ chỉ có 1 bài (z = −1,97), nhưng lý do vẫn là `ACTIVITY_INCREASING`. Trend giữ RISING, peak ghi ở run này.
   - Series kết thúc ở đây. Chạy live thì run sau nhiều khả năng lại GENERAL và đóng, trễ một nhịp 6 giờ.

## Cơ chế MATCH liên quan (chế độ `shared_items`)

- `overlap(C, T) = số item của cụm C từng thuộc topic T ở lần xuất hiện gần nhất / |C|`. Cặp nào dưới `topic_match_min_overlap = 0,2` thì bỏ.
- Lấy cặp theo **số item chung giảm dần**. Mỗi cụm và mỗi topic chỉ dùng một lần (một-một).
- Join (đợt 3): cụm còn thừa được nhập vào topic đã có chủ nếu overlap ≥ 0,5 và cos (đã trừ trung bình) với cụm giữ ID ≥ 0,5. Tức là **một topic nhận nhiều cụm**; không có chiều **một cụm chứa nhiều topic**.
- Topic không được ghép thì không bị xoá. Nó vẫn là ứng viên chừng nào `last_seen_at` còn trong `max_item_age_hours` (720 giờ), nên có thể sống lại.
- Vòng đời topic (ACTIVE < 24 giờ, DORMANT < 8 ngày, ARCHIVED) chỉ để hiển thị, tính từ `last_seen_at`.

## Điểm yếu lộ ra

1. **Gộp hai topic vào một cụm không được phát hiện.** Topic nhỏ chết im lặng, trend của nó bị bỏ lơ. Topic lớn đổi nghĩa, kéo theo lịch sử và share tăng giả.
2. **Độ trễ GENERAL áp dụng sai tình huống.** k = 2 được thêm để chống LLM dao động khi topic vẫn như cũ. Ở đây GENERAL là do 47% bài là bài mới, vậy mà vẫn bị hoãn.
3. **Trend "ký sinh" trên topic thùng chứa** (vấn đề T4 cũ): sự kiện ECCO không có topic riêng, mà nổi lên bên trong một topic GENERAL.

## Hướng xử lý đã bàn (chưa làm)

1. Bỏ độ trễ khi thành viên topic thay đổi lớn (≥ X% bài mới): đóng ngay ở lần GENERAL đầu tiên. Sửa nhỏ, đo bằng backtest.
2. Phát hiện gộp trong MATCH: cụm chứa phần lớn bài của hai topic đang sống thì đánh dấu. Có thể trả bài về topic cũ, hoặc kết thúc topic nhỏ kèm trend một cách tường minh.
3. Tính share theo thành viên lúc mở trend, để chống share tăng giả. Việc lớn nhất.
4. Bước đầu đề xuất: đo trong lab xem series 66k có bao nhiêu vụ gộp kiểu này, rồi mới chọn giữa 1 và 2.

## Lab tiếp theo

- 25/11: [match-v07-sticky](../../experiments/trend-detection/reports/match-v07-sticky/REPORT.md). Giữ cố định thành viên thô hỏng; merge guard xử lý được ca này mà không đổi chỉ số sự kiện.
- 25/11 tối: merge guard vào pipeline ([ADR-0026](../adr/0026-topic-merge-guard.md)). Backtest `bt-66k-v07r5` tách đúng ca này: topic lao động 309 bài, topic Lào sống với 178 bài, trend ECCO PEAKED ([report](../../experiments/trend-detection/reports/match-v07-guard/REPORT.md)).
