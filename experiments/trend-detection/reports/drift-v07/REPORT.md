# Lab v0.7 3.11 bước 3: đóng trend khi câu chuyện rời topic (`TOPIC_DRIFTED`)

> 26/11/2026. Plan: docs/v0.7.0-plan.md (local reference: `docs/plans/v0.7.0-plan.md`) mục 3.11, [ADR-0027](../../../../docs/adr/0027-trend-identity.md) phần 2.
> Lệnh: `experiments/lab/lab.sh drift --name drift-v07/<series> --pipeline-series bt-66k-<series> [--min-cos 0.3,0.4,0.5,0.6] [--confirm 1,2]`
> Chỉ đọc MongoDB. Nhãn ở [`drift-labels.json`](../../drift-labels.json): ECCO và Quán Nhà Haha phải đóng; BIGBANG, Halloween, Olympia và iPhone Duo phải sống.

## Tín hiệu đo

Với mỗi trend đã lưu của series, ở mỗi run từ lúc mở trở đi mà topic của nó còn xuất hiện, lab đo:

- **`item_share`:** phần thành viên hiện tại (content item) vốn là thành viên lúc mở.
- **`story_cos`:** cosine giữa embedding trung bình của thành viên hiện tại và của thành viên lúc mở, sau khi trừ tâm corpus (trung bình 5000 vector).
  - Nếu không trừ tâm thì trend nào cũng ra 0,98–0,999, vì embedding có một thành phần chung rất lớn.
- **`scope`:** scope topic mới nhất tính đến run đó, và **`scope_before_open`:** scope ngay trước run mở trend (`NEW` nếu topic sinh ra cùng lúc đó).

Kết quả từng run nằm ở `points.csv`. `rules.csv` ghi, với mỗi luật, số giờ sau khi mở mà trend sẽ bị đóng.

## Kết quả `bt-66k-v07r5`

| Trend (tên topic lúc mở) | Nhãn | Trạng thái lưu | Scope trước khi mở | Đóng thật sau (giờ) | Luật GENERAL thùng chứa | `story_cos` thấp nhất |
|---|---|---|---|---|---|---|
| iPhone Duo mở bán | sống | ENDED | EVENT | 42 | không đóng | 0,996 |
| Vé concert BIGBANG | sống | ENDED | EVENT | 60 | không đóng | 0,946 |
| Concert BIGBANG | sống | FALLING | NEW | | không đóng | 0,829 |
| BIGBANG World Tour | sống | DISMISSED | NEW | 24 | không đóng | 0,976 |
| Show thực tế Quán Nhà Haha | **đóng** | ENDED | GENERAL | 30 | **12** | 0,961 |
| Halloween Bùi Viện | sống | ENDED | GENERAL | 60 | không đóng | 0,991 |
| Chung kết Olympia 2026 | sống | ENDED | EVENT | 54 | không đóng | 0,965 |
| Lương, thưởng Tết tại ECCO | **đóng** | PEAKED (không bao giờ đóng) | GENERAL | | **18** | 0,984 |
| 4 trend không nhãn | | | NEW / EVENT | | không đóng | 0,959–0,994 |

Các luật cosine (`story_cos` dưới 0,3 / 0,4 / 0,5 / 0,6, liên tiếp 1 hoặc 2 run) **không đóng trend nào**.

## Kết luận

1. **Tín hiệu centroid không tách được ca ECCO.** ECCO là sự kiện nhỏ (58 bài/6 giờ) nằm trong một topic thùng chứa. Lúc mở, thành viên topic chính là cái thùng, nên "câu chuyện lúc mở" đo theo centroid cũng là cái thùng; về sau topic vẫn giống chính nó (cosine 0,98). Kiểu 1 (BIGBANG đổi bài nhưng cùng câu chuyện) thấp nhất cũng chỉ xuống 0,83. Không có ngưỡng cosine nào có ích, nên không đưa vào pipeline.
2. **Luật GENERAL thùng chứa tách đúng toàn bộ nhãn:** topic đã GENERAL trước lúc mở mà sau đó lại GENERAL thì đóng ngay, không chờ `general_end_analyses`.
   - Quán Nhà Haha đóng sau 12 giờ thay vì 30.
   - ECCO đóng sau 18 giờ; trước đây trend này không bao giờ đóng.
   - Halloween cũng có scope GENERAL trước lúc mở, nhưng suốt đời trend topic không quay lại GENERAL, nên vẫn sống nguyên. Mọi trend có nhãn "sống" đều không bị ảnh hưởng.
3. Tín hiệu thành viên (`item_share`) giảm theo cửa sổ 7 ngày ở mọi trend, cả trend sống, nên cũng không dùng làm ngưỡng.

## Đã đưa vào pipeline

- `EVALUATE_TRENDS` lưu `trends.scope_before_open` lúc tạo trend: scope phân tích gần nhất trước run mở, từ `topic_analyses`.
- Trend đang mở có `scope_before_open = GENERAL` sẽ kết thúc với lý do **`TOPIC_DRIFTED`** ở run đầu tiên topic bị chặn vì GENERAL (`general_scope = block`). Có counter `trends_ended_topic_drifted`.
- Trend tạo trước thay đổi này không có field đó, nên vẫn theo luật cũ.

Cần đo lại trên `bt-66k-v07r7` (luật chủ `recent`) để chắc kết quả không đổi khi tập topic đổi.
