# Bài lẻ có nên tồn tại không

**Khuyến nghị: chọn A4, bỏ hẳn bài lẻ.** Không trend nào bị mất, và số bài bị thổi phồng giảm chủ yếu ở trend lẫn chứ không ở trend sạch. Nhưng A4 không làm số bài hết nhảy, và mục tiêu "giảm nửa số lần lật" **chưa chứng minh được** nếu không gọi LLM.

> 27/12/2026. Bước 2 của [plan v0.9.24](../../docs/v0.9.24-plan.md). [Cách đo và tiêu chí](README.md) được commit trước khi chạy. Không gọi LLM, không sửa pipeline. Số liệu: [data prod](results/overhaul3-prod.json), [bộ 66k](results/overhaul3-regroup.json).

## Mô phỏng có đáng tin không

Có. Chạy với luật hiện tại, nó ra lại đúng **100%** những gì pipeline đã lưu:

| | Data prod | Bộ 66k |
|---|---:|---:|
| Dòng số bài 24 giờ, số kênh, số nguồn | 1.438/1.438 | 463/463 |
| Trend và trạng thái ở từng dòng | 1.438/1.438 | 463/463 |
| Trend đúng ID, lúc mở, lúc đóng, lý do, đỉnh | 46/46 | 15/15 |

Bộ chấm 66k cũng ra lại đúng 57/70.

## Kết quả theo tiêu chí

| Tiêu chí | A4 | |
|---|---|---|
| Không trend sạch nào mất trend | 0/34 bị mất | Đạt |
| Bộ 66k không mất trend của chuyện có nhãn | 0/15 trend bị mất | Đạt |
| Số lần lật giảm ít nhất một nửa | 350 → 94, **chỉ là ước lượng và không đủ tin** | **Chưa kết luận** |

A1 không được chạy, vì A4 không làm mất trend sạch nào.

**Vì sao không tin con số 94.** Cách ước lượng được thử trên 401 lần soát đã biết đáp án: đoán đúng 95% lần "đạt" nhưng chỉ 30% lần "theo dõi", độ chính xác cân bằng 62%, dưới mức 70% đã đặt trước. Nó dễ dãi nên con số thật có thể cao hơn. Nếu không giả định gì thì số lần lật nằm đâu đó giữa 46 và 994, tức là không nói được gì.

**Tiêu chí này cũng không giúp chọn giữa A4 và giữ như cũ.** Bước soát đã chốt là chỉ đọc bài trong cụm, nên hai cách cho cùng một dãy "đạt / theo dõi".

## Trend bị ảnh hưởng

Tính với trạng thái "đạt" đã lưu. Số run đếm từ 1.

| Trend | Loại | Hiện tại | A4 |
|---|---|---|---|
| Gadi Eisenkot lập chính phủ mới | Sạch | Mở run 12 | Mở run 13, trễ 1 run |
| Triệt phá đường dây livestream trên MMLive | Sạch | Đóng run 17 | Đóng run 16, sớm 1 run |
| Việt Nam và Mỹ hoàn tất đàm phán thương mại | Sạch | Một trend, từ run 8 tới hết | Đóng run 22, mở lại run 23: **một trend thành hai** |
| Trump điều chỉnh chính sách với Ukraine | Lẫn | Còn mở tới hết | Đóng run 15, sớm 14 run |
| UEFA Champions League | Lẫn | Đóng run 18 | Đóng run 17, sớm 1 run |
| BIGBANG concert tại Hà Nội (bộ 66k) | Có nhãn | Mở run 5 | Mở run 7, trễ 2 run (12 giờ) |

Còn lại 31 trend sạch, 9 trend lẫn, 1 trend trùng và 14 trend của bộ 66k mở và đóng y như cũ. Với trạng thái ước lượng thì cũng không mất trend nào.

## Được gì

**Bài lẻ chủ yếu thổi phồng trend lẫn.** Đỉnh số bài 24 giờ khi bỏ bài lẻ còn lại (trung vị):

- 34 trend sạch: **98%** đỉnh cũ.
- 11 trend lẫn: **62%** đỉnh cũ.

| Trend lẫn | Đỉnh hiện tại | Đỉnh A4 |
|---|---:|---:|
| V.League vòng 10 | 275 | 107 |
| UEFA Champions League | 202 | 82 |
| HLV Kim Sang Sik | 188 | 116 |
| KOSMIK Live Concert | 157 | 60 |
| Mỹ và Iran ở Hormuz | 95 | 56 |
| Trump và Ukraine | 86 | 49 |

Ngoại lệ ở nhóm sạch là U.17 World Cup: 345 còn 169.

**Bài lẻ đi kèm với việc lật.** Trong 180 lần topic đang "đạt" chuyển thành "theo dõi" ở data prod, chỉ 6 lần topic không có bài lẻ. Tỷ lệ chuyển tăng theo phần bài lẻ:

| Bài lẻ chiếm | Lần soát ngay sau khi "đạt" | Chuyển thành "theo dõi" |
|---|---:|---:|
| 0% | 142 | 4% |
| Dưới 10% | 428 | 10% |
| 10–25% | 194 | 11% |
| 25–50% | 101 | 28% |
| Từ 50% | 158 | 53% |

Đây là bằng chứng gián tiếp, tính sau khi đã thấy kết quả: topic rộng vừa hay lẫn vừa hút nhiều bài lẻ, nên chưa chắc bài lẻ là nguyên nhân duy nhất.

## Mất gì và chưa giải quyết được gì

**Số bài vẫn nhảy nhiều.** Nhảy lớn là gấp hoặc giảm từ 2 lần và chênh từ 20 bài giữa hai run:

| | Cặp run | Hiện tại | A4 |
|---|---:|---:|---:|
| Data prod, nhảy lớn | 743 | 150 | 116 (giảm 23%) |
| Data prod, mức đổi trung vị | 743 | 26% | 24% |
| Bộ 66k, nhảy lớn | 386 | 16 | **23 (tăng)** |

116 lần nhảy còn lại hoàn toàn do cụm: 74 lần cụm phình ra hoặc co lại, 42 lần topic mất hẳn cụm ở một trong hai run. 92 lần vốn đã có ở luật hiện tại, 24 lần là mới, vì không còn bài lẻ che bớt. Số lượt trend đang mở mà 24 giờ không có bài nào tăng từ 53 lên 70 trên 791. Đây là vấn đề ở mục 8 của plan, A4 không sửa được.

**Bộ 66k giảm nhẹ:**

| | Hiện tại | A4 |
|---|---:|---:|
| Số mục đạt | 57/70 | 56/70 |
| ARI | 0,864 | 0,833 |

Mục bị mất là độ phủ của vụ Shark Bình (0,60 còn 0,48); trend của nó vẫn mở đúng lúc. Trên bộ này bài lẻ **không phải rác**: 85% số bài lẻ có nhãn đúng chuyện của topic (2.785/3.275), gần bằng bài trong cụm (87%). Nhưng bài lẻ ở đây chỉ chiếm 3% số bài 24 giờ của trend, còn ở data prod là 14%. Data prod không có nhãn từng bài nên không đo được tỷ lệ này.

## Vì sao vẫn là A4

- **So với giữ như cũ:** được đỉnh sát thật hơn ở trend lẫn, ít nhảy hơn trên data prod và bớt hai ngưỡng. Giá phải trả là 1/70 mục và ba trend sạch lệch nhẹ.
- **So với A1:** A1 thêm một luật để cứu trend sạch, mà không có trend nào cần cứu. A1 cũng không giúp lúc topic mất cụm, vì khi đó mức trần là 0.
- **A2** (vẫn gắn bài lẻ nhưng không đếm cho trend) cho số bài và trend giống hệt A4. Nó là đường lui nếu backtest cho thấy lần gom hai xấu đi, xem ngay dưới.
- **A3** không còn ý nghĩa, vì bài lẻ không còn làm topic bị "theo dõi" được.

## Đợt backtest phải kiểm

1. **Số lần lật** so với 350. Mục tiêu của plan là từ 175 trở xuống.
2. **Lần gom hai.** Bài lẻ hiện được giữ lại, không đưa vào lần gom hai. Bỏ bài lẻ thì mỗi run có thêm trung bình tối đa khoảng 2.500 bài vào đó (run cuối 3.290), nên cụm có thể khác. Mô phỏng không tính được.
3. **Gộp topic trùng và nhớ topic đã gỡ.** Hai luật "chung 30% số bài" đang tính cả bài lẻ, nên số cặp được hỏi có thể giảm. Liên quan tới gói B.
4. **Lúc mở trend.** 25 trong 47 lần mở của A4 ở data prod dựa vào giả định: đọc cả bài lẻ mà "đạt" thì bỏ bài lẻ ra vẫn "đạt".

Giới hạn khác: phương án "giữ như cũ" ở đây dùng dữ liệu lúc bước soát còn đọc bài lẻ. Khi bước soát chỉ đọc bài trong cụm, topic ít bị "theo dõi" hơn nên có thể hút nhiều bài lẻ hơn số đã đo. Nhãn sạch/lẫn là của một người đọc.

## Code phải sửa nếu chọn A4

Chỉ liệt kê, chưa sửa gì.

**Processor** (`apps/processor/src/trend_processor/`)

| File | Sửa gì |
|---|---|
| `steps/match_topics.py` | `_place`: chỉ còn bài trong cụm. `_regroup`: bỏ đoạn để dành bài cho topic (`claimed`). Bỏ `_open_to_posts` và hai bộ đếm `loose_posts`, `loose_posts_assigned` |
| `processing/matching.py` | Bỏ `assign_loose_posts`, `LOOSE_REASONS`, `BY_POST` |
| `worker/schemas.py` | Bỏ `loose_min_similarity`, `loose_min_margin` |
| `steps/detect_trends.py` | Bỏ `loose_posts` trong `topic_observations` |
| `storage/assignments.py`, `steps/analyze_topics.py`, `processing/review_rules.py`, `processing/trend_rules.py` | Sửa mô tả; bộ lọc `BY_CLUSTER` ở `analyze_topics.py` thành thừa |
| `tests/unit/test_matching.py`, `test_processing.py` | Bỏ test của bài lẻ, thêm test bài ngoài cụm không có topic |

`steps/matter_check.py` **không cần sửa**: không còn bài lẻ thì `posts_of` tự chỉ còn bài trong cụm, đúng với điều đã chốt cho lời gọi 5.

**Server** (`apps/server/internal/`): `pipeline/model/parameters.go`, `pipeline/model/config.go`, `analytics/model.go`, `analytics/repository.go` và test.

**Admin web** (`apps/admin-web/src/`): `features/pipeline/pages.tsx`, `features/pipeline/config.tsx`, `lib/i18n-vi-pipeline.ts`, `data/contracts.ts`, `data/fixtures.ts`, `data/demo-pipeline.ts`.

**Tài liệu:** `docs/pipeline-overhaul-1/rules.md`, `topic-matching.md`, `review-topics.md`, `docs/05-database.md`, và các trang `clustering`, `topic-matching`, `topics`, `processing-config` của `apps/docs`.

**Hai chỗ dễ vỡ:**

- Schema tham số từ chối khóa lạ (`extra="forbid"`). Server và processor phải bỏ hai tham số cùng lúc, và cấu hình đã lưu trong Mongo còn hai khóa này thì phải xử lý.
- Dữ liệu cũ vẫn có `assigned_by = LOOSE` và `loose_posts`, nên phần đọc phải chịu được.

## Dòng cho LOG.md

```
- [loose-posts](loose-posts/REPORT.md): mô phỏng bỏ hẳn bài lẻ (A4) trên 28 run prod và 59 run của bộ 66k, không gọi LLM. Mô phỏng khớp 100% data đã lưu. Không trend nào mất; đỉnh trend lẫn còn 62%, trend sạch còn 98%; nhảy lớn 150 → 116 ở prod nhưng 16 → 23 ở bộ 66k; 57 → 56/70. Số lần lật chưa chứng minh được, phải xem ở backtest. Khuyến nghị A4.
```
