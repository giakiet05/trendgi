# Threads: thời gian đi đâu, và cắt được bao nhiêu (26/12/2026)

**Kết luận: tạm được, chưa chốt.** Code mới không mất bài nào trong bản replay offline và chắc chắn bớt 16% thời gian kênh và từ khóa. Mốc 30% **chưa được chứng minh**: phải chờ chạy thật trên stack 3090. Mục "Còn chờ" ghi cách đo.

Thủ phạm chính không phải kênh ít bài mà là bảng tin For You: 84% thời gian của Threads. Nhưng nó cũng mang về 89% số bài, nên không cắt.

## Dữ liệu

Chỉ đọc, không cào thêm:

- Log của `deploy-threads-scraper-1`: 115 lượt chạy, 874 mục (kể cả 115 lần đọc bảng tin), từ 24/12 tới sáng 26/12.
- Topic `raw-threads`, đọc theo offset, không vào consumer group. 27.280 tin khớp hết với một mục trong log.

Thời gian một mục tính từ lúc mục trước xong, nên gồm cả quãng nghỉ, và cả lúc mở trình duyệt nếu là mục đầu. Số đầy đủ: [toàn bộ](results/before-all.txt), [từ 13:46 ngày 25/12 tới 06:27 ngày 26/12](results/before-queue-window.txt).

## Trước khi sửa

| Loại | Số mục | Giây mỗi mục | Tỷ lệ thời gian | Bài mới | Bài mới mỗi phút | Có thích | Có bình luận | Có đăng lại |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Kênh | 454 | 12,7 | 11% | 2.287 | 23,9 | 61% | 99% | 26% |
| Từ khóa | 305 | 9,3 | 5% | 367 | 7,8 | 61% | 99% | 21% |
| Bảng tin | 115 | 378,7 | 84% | 21.195 | 29,2 | 71% | 87% | 42% |

- **Bảng tin chạy sau mỗi lô.** [Plan v0.9.16](../../docs/v0.9.16-plan.md) thiết kế cho nhịp 3 giờ một lần. Hàng đợi v0.9.22 chia lô nhỏ, nên nó chạy lại sau từng lô.
- **Kênh và từ khóa đã dừng sớm theo tuổi bài từ trước.** 662 trên 759 mục dừng vì gặp 5 bài cũ liên tiếp, giữa chừng khoảng 7–8 giây. Bài ghim không làm dừng nhầm.
- **Chờ thừa rõ nhất:** 75 mục hết bài vẫn ngồi chờ đủ 30 giây. Trong 4.295 bài của kênh và từ khóa, khoảng cách dài nhất giữa hai đợt bài chỉ là 7 giây.
- **Bảng tin thì khác:** trong toàn bộ Kafka có 16 lần im hơn 25 giây rồi mới ra bài tiếp, nên giữ ngưỡng 30 giây cho nó.

## Đã sửa

| Thay đổi | Trước | Sau |
|---|---|---|
| Kênh, từ khóa không ra bài mới | Dừng sau 30 giây | Dừng sau 12 giây (`THREADS_TARGET_IDLE_SECONDS`) |
| Chờ sau khi mở trang | Cứng 2,5 giây | Tới khi thẻ bài hiện và đứng yên, tối đa 2,5 giây |
| Chờ sau mỗi lần cuộn | Cứng 1,5 giây | Như trên, tối đa 1,5 giây |
| Thẻ hiện đúng lúc hết giờ chờ | Đọc luôn, số đếm có thể chưa hiện | Chờ thêm tối đa 0,5 giây |
| Nhịp bảng tin | Mỗi lượt chạy | Chỉnh được bằng `THREADS_FEED_INTERVAL_MINUTES`, mặc định 0 là mỗi lượt chạy |

Quãng nghỉ 1–1,5 giây giữa các mục, giới hạn số bài và luật bài cũ giữ nguyên. Nghỉ giữ nguyên nhưng mỗi mục ngắn hơn, nên số trang mở mỗi phút vẫn tăng. Khi chạy thật phải để ý dấu hiệu chặn.

## Bảng tin: giãn nhịp hay cắt ngắn

Mô phỏng trên 115 lượt đã ghi. Một bài chỉ tính một lần, và chỉ những bài đã cào thật mới được tính.

| Giãn tối thiểu | Giữ được bài | Thời gian còn lại | Bài mỗi giờ chạy |
|---|---:|---:|---:|
| 0 (hiện tại) | 100% | 100% | 1.647 |
| 15 phút | 83% | 86% | 1.595 |
| 30 phút | 52% | 55% | 1.563 |
| 60 phút | 37% | 39% | 1.587 |
| 180 phút | 22% | 25% | 1.450 |

**Không có khoảng giãn nào giữ được gần hết bài.** Hai lượt cách nhau dưới 5 phút cũng chỉ lặp 11%, vì mỗi lần mở là một bảng tin gần như mới. Giãn nhịp thì mất bài theo đúng tỷ lệ thời gian bớt được. Vì vậy mặc định là 0.

Cắt ngắn mỗi lượt mới là cách lời hơn, vì phần đầu bảng tin ra bài nhanh nhất:

| Cắt ở | Giữ được bài | Thời gian còn lại | Bài mỗi giờ chạy |
|---|---:|---:|---:|
| 45 giây | 33% | 26% | 2.106 |
| 120 giây | 49% | 40% | 2.006 |
| 300 giây | 78% | 70% | 1.840 |
| Không cắt | 100% | 100% | 1.647 |

Chỉ có lợi nếu phần thời gian bớt được lấp bằng nhiều lượt Threads hơn, hoặc nhường cho Facebook. Nếu số lượt không tăng thì mất bài. Đây là lựa chọn của Kiệt, code chưa tự cắt. Muốn thử thì đặt `THREADS_FEED_TIMEOUT_SECONDS`, nhưng lượt chạy sẽ báo `DEGRADED` mỗi lần chạm giờ.

## Replay offline, bản cũ và bản mới

Chromium thật, trang giả trả lời từ bộ nhớ, không có mạng. Chạy hai lần mỗi bản, hai lần lệch nhau tối đa 0,1 giây. Bản cũ là commit `a778ce1`.

| Trang | Cũ | Mới | Bài cũ / mới | Bài đủ số đếm cũ / mới |
|---|---:|---:|---:|---:|
| Kênh: 2 bài ghim, 3 bài mới, rồi bài cũ | 4,2 s | 2,2 s | 3 / 3 | 3 / 3 |
| Kênh: 8 bài rồi hết | 34,5 s | 14,4 s | 8 / 8 | 8 / 8 |
| Kênh: không có bài | 31,4 s | 14,9 s | 0 / 0 | 0 / 0 |
| Kênh: thẻ đầu hiện sau 7 giây | 7,2 s | 7,6 s | 3 / 3 | 0 / 3 |
| Kênh: mỗi đợt chờ 7 giây | 25,4 s | 23,9 s | 12 / 12 | 12 / 12 |
| Từ khóa: đủ 50 bài | 8,7 s | 6,2 s | 50 / 50 | 50 / 50 |
| Bảng tin: đứng 25 giây rồi chạy tiếp | 59,5 s | 57,7 s | 60 / 60 | 60 / 60 |
| Bảng tin: tải nhanh, 0,6 giây mỗi đợt | 37,9 s | 31,0 s | 120 / 120 | 120 / 120 |
| Bảng tin: tải chậm, 1,3 giây mỗi đợt | 37,9 s | 42,6 s | 120 / 120 | 110 / 120 |

Đây là trang giả với độ trễ tự đặt: nó chứng minh logic, **không** cho biết tốc độ trên Threads thật. Dòng cuối là mặt trái: nếu Threads trả mỗi đợt mất khoảng 1,3 giây thì bảng tin chậm hơn 12%, đổi lại số đếm đúng.

## Dự kiến khi chạy thật

| Phần | Chắc chắn bớt | Nhiều nhất, ước tính |
|---|---:|---:|
| Kênh và từ khóa | 16% | 39% |
| Bảng tin | 0%, có thể chậm hơn chút nếu tải chậm | 32% |
| Bài không trùng mỗi giờ chạy | 1.647 lên khoảng 1.690 (+3%) | khoảng 2.450 (+49%) |

"Chắc chắn" chỉ tính 18 giây bớt được ở mỗi mục hết bài. "Nhiều nhất" giả định trang hiện bài ngay sau 0,5 giây ở mọi lần chờ, nên khó đạt. Tính theo giờ đồng hồ, trước khi sửa là khoảng 630 bài mỗi giờ, vì Threads chỉ chạy 14,5 trên 37,6 giờ (còn lại nhường Facebook hoặc nghỉ).

## Test

Trong image build từ `apps/scraper/threads/Dockerfile`: 100 test Threads qua; 140 test shared, 137 qua và 3 test tích hợp bị bỏ qua vì cần dịch vụ ngoài.

## Còn chờ: so sánh chạy thật

Đoạn chat chính giữ stack 3090 không cho cào thử bằng bản sao phiên đăng nhập, vì Threads chỉ có một tài khoản. Phần "sau" sẽ đo khi họ thay container:

1. Lưu log và đọc Kafka như phần đầu [analyze.py](analyze.py), chạy lại với `--since` là lúc thay container.
2. So giây mỗi mục theo loại, bài mới mỗi phút, tỷ lệ có thích, bình luận, đăng lại với bảng "Trước khi sửa". Chỉ so trên các kênh có ở cả hai bên.
3. Lùi lại nếu có 429, đòi xác minh, hoặc tỷ lệ mục lỗi tăng rõ so với 62 trên 759.

## Ngoài phạm vi

- Từ 17:21 ngày 25/12, 13 lượt bảng tin chỉ trả về 0–4 bài. Không có lỗi chặn trong log, chưa rõ nguyên nhân. Có thể Threads đang bớt bài cho tài khoản này.
- Bộ lọc tiếng Việt của bảng tin (`_VI_DISTINCTIVE_RE`) thiếu các chữ như `ế ớ ấ ắ ố ứ ề ờ`. Bài ngắn chỉ có các chữ đó, ví dụ "Bài viết mới", bị loại nhầm. Chưa đo được mất bao nhiêu vì bài bị loại không được ghi lại.
