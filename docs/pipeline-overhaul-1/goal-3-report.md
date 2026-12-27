# Kết quả đợt sửa thứ ba

25/12/2026, nhánh `refactor/pipeline-overhaul-1`, chỉ có commit local. Đề bài: [goal-3.md](goal-3.md). Đợt trước: [goal-2-report.md](goal-2-report.md).

## Kết luận

- **Chuỗi 59 run đạt cả năm tiêu chí**, điểm cao nhất từ khi đại tu: 78,6% kỳ vọng, 11/12 sự kiện lớn có trend.
- **Hai lỗi cũ không còn thấy:** Binance chỉ còn một trend thay vì bốn, không có trend Harry Kane.
- **Cái giá:** vài trend mở trễ hơn, nặng nhất là Binance trễ 7 run.
- **Trốn trại A2 không có trend**, vì cụm của nó lẫn quá nhiều tin khác.
- **Prod chưa đổi gì.** Đây là số của Gemma 4 31B trên một bộ dữ liệu, một seed.

| Chỉ số | Chuỗi C | Chuỗi D (54 run) | Mục tiêu | **Đợt này** |
|---|---:|---:|---:|---:|
| Kỳ vọng đạt | 53/70 = 75,7% | 52/69 = 75,4% | ≥ 75,4% | **55/70 = 78,6%** |
| Sự kiện lớn có trend | 11/12 | – | ≥ 10/12 | **11/12** |
| Trend báo sai | 3/15 | 0/14 | ≤ 5 | **2/13** |
| Vi phạm chủ đề phải tránh | 0 | 0 | 0 | **0** |
| ARI, mọi bài | 0,813 | 0,863 | ≥ 0,75 | **0,849** |
| ARI, bài được giữ | 0,895 | – | – | 0,920 |

C là `overhaul2-c-gemma`, D là `overhaul2-d-occasion`, đợt này là `overhaul3-gemma`. Cả ba dùng cùng model và cùng cụm. Chênh 2 tiêu chí so với C là nhỏ; chưa chạy lại nhiều lần để biết dao động.

## Đọc từng trend

| Trend | Mở ở run | Chuỗi C | Đỉnh 24 giờ | Nhận xét |
|---|---:|---:|---:|---|
| Pháp xảy ra bạo loạn | 1 | 1 | 101 | Đúng |
| BIGBANG tổ chức concert tại Hà Nội | 5 | 5 | 724 | Đúng |
| Cục Trẻ em lấy ý kiến hiến tạng | 7 | 7 | 591 | Đúng |
| Apple ra mắt iPhone Duo | 9 | 8 | 181 | Đúng, trễ 1 run vì phải chờ đạt |
| California Fitness & Yoga đóng cửa hàng loạt | 20 | 20 | 82 | Đúng |
| Halloween 2026 tại Việt Nam | 28 | Không có | 329 | Đúng |
| Quán Nhà Haha ra mắt | 33 | 33 | 73 | Đúng |
| Mr Pips lừa đảo | 41 | 42 | 71 | Đúng, còn lẫn tin pháp luật khác |
| Đường lên đỉnh Olympia 2026 | 41 | 41 | 684 | Đúng |
| Binance bị hack | 48 | 41 | 72 | Đúng, còn lẫn tin giá Bitcoin |
| Bầu cử giữa kỳ Mỹ | 55 | 55 | 84 | Đúng |
| Nga và Ukraine đàm phán hòa bình | 58 | 58 | 88 | Chuyện thật ngoài bộ nhãn, bị tính sai |
| Hoa Kỳ không kích đảo Qeshm của Iran | 59 | 58 | 59 | Chuyện thật ngoài bộ nhãn, bị tính sai |

- 13 trend đều xuất phát từ chuyện thật, không cặp nào trùng tên.
- So với C thì mất hai trend: Trốn trại A2, và Kỷ niệm 10 năm Liên Quân vì ở run đạt soát nó không đủ bài.

## Luật mới làm được gì

| Kết quả soát | Số lần |
|---|---:|
| Đạt | 352 |
| Theo dõi | 69 |
| Gỡ | 1 |

- **Binance** bị theo dõi từ run 40 tới 47, tới khi hơn một nửa số bài đúng chuyện mới mở trend. Trước đây nó bị gỡ rồi tạo lại ba lần.
- **Khôi phục topic đã gỡ đã chạy thật một lần:** Liên Quân bị gỡ ngay run 52, run 53 cụm sạch lên thì quay lại với đúng ID và tên.
- **Harry Kane không kiểm được luật soát.** Lần này LLM đọc mẫu bài khác và loại cụm ngay ở bước nối topic. Bài thử riêng cho thấy nếu topic có được tạo thì vẫn bị gỡ ngay run đầu ([số đo](../../experiments/pipeline-overhaul/prompts/REPORT-goal-3.md)).

## Còn hạn chế

- **Hai topic cùng tên "Máy bay Learjet 60 rơi tại Florida"** ở run 52 và 56. LLM không nhận ra cùng chuyện dù cụm mới giữ 79% số bài của topic cũ, và topic đang theo dõi thì không được xét gộp. Cả hai không mở trend.
- **Chuyện vừa và nhỏ chìm trong cụm tạp.** Bước gom lại phần bị bỏ xử lý một phần, xem mục dưới.
- **Bộ 66k đã bị dùng để chỉnh luật nhiều vòng**, nên điểm trên bộ này là điểm tham khảo, có thể đẹp hơn thực tế.
- Nhãn là nhãn nháp, chưa được duyệt.

## Đã làm

| Mục | Kết quả |
|---|---|
| Luật soát, mở trend, nhớ topic đã gỡ, mẫu bài cố định | Xong |
| Số bài mẫu | Giữ 30: đọc 20 hay 15 bài đều sót 5/58 cụm chuyện thật |
| Dùng lại cụm trong lab | Xong, phần lớn run mất khoảng 60 giây |
| Test | Processor 267 unit, 43 tích hợp; server, admin (289), docs (13) đều qua |
| Tài liệu | Bốn flowchart, tài liệu thiết kế, trang người dùng, [trang tổng hợp luật](rules.md) |

**Chi phí:** Modal khoảng 7,2 USD trên trần 8 (tính từ lúc bắt đầu đợt), chưa gồm hai chuỗi có gom lại; OpenAI 0.

## Bật gom lại phần bị bỏ

Chuỗi `overhaul3-regroup`: cùng cụm, cùng model, cùng luật với `overhaul3-gemma`, chỉ bật thêm bước này. Tiêu chí chốt trước khi có kết quả; sau khi xem kết quả không sửa gì thêm.

| Chỉ số | Không gom lại | **Có gom lại** | Tiêu chí |
|---|---:|---:|---:|
| Kỳ vọng đạt | 55/70 = 78,6% | **57/70 = 81,4%** | ≥ 75,4% |
| Sự kiện lớn có trend | 11/12 | **11/12** | ≥ 10/12 |
| Trend báo sai | 2/13 | **2/15** | ≤ 5 |
| Vi phạm chủ đề phải tránh | 0 | **0** | 0 |
| ARI, mọi bài | 0,849 | **0,864** | ≥ 0,75 |
| ARI, bài được giữ | 0,920 | 0,932 | – |

**Kết luận: đạt cả năm, bật mặc định và khóa thuật toán.** Từ đây chỉ sửa lỗi code, không đổi luật, prompt hay ngưỡng.

- **Thêm hai trend, đều là chuyện thật:** ECCO Việt Nam giải thể (run 56) và máy bay Learjet 60 rơi tại Florida (run 53).
- **Bốn trend mở sớm hơn, không trend nào trễ hơn:** Quán Nhà Haha 7 run, Mr Pips 4, Mỹ và Iran 3, California Fitness 1.
- **Trốn trại A2 vẫn không có trend**, dù độ phủ tăng từ 0,13 lên 0,30.
- Hai trend báo sai vẫn là Nga và Ukraine, Mỹ và Iran: chuyện thật ngoài bộ nhãn.
- Hơn 2 trên 70 kỳ vọng là chênh lệch nhỏ, mới chạy một lần. Lý do bật là không chỉ số nào tệ đi, chứ không phải vì mức tăng này.

**Cách đọc số 57/70:** 70 là số tiêu chí chấm, mỗi chuyện có 5–6 tiêu chí, không phải 70 chuyện. Tính theo chuyện: 12 trong 14 chuyện có nhãn được mở trend, gồm 11/12 sự kiện lớn (sót vụ trốn trại A2) và 1/2 chuyện nhỏ (sót chuyến thăm Lào).

## Chạy một lần trên data prod

Sau khi khóa thuật toán, chuỗi `overhaul3-prod` chạy đủ 28 run trên data prod: 45 trend trong gần 7 ngày, đọc tay thấy 34 đúng một chuyện, 11 bị lẫn chuyện khác lúc đông bài nhất. Topic đang bị "theo dõi" vẫn cập nhật số của trend đang mở, nên đỉnh và trạng thái của các trend bị lẫn không đáng tin. [Chi tiết](../../experiments/pipeline-overhaul/REPORT-prod.md).
