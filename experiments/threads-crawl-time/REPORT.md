# Threads: thời gian đi đâu, và cắt được bao nhiêu (26/12/2026)

**Kết luận: tốt với kênh và từ khóa, bảng tin thì không đổi.** Chạy thật trên stack 3090, cùng một kênh hoặc từ khóa giờ nhanh hơn 38% (khoảng tin cậy 95%: 31–44%), qua mốc 30%. Chưa thấy mất bài, và không bài nào mất số tương tác đã có. Nhưng kênh và từ khóa chỉ chiếm 12% thời gian chạy, nên tính cả Threads mới bớt được khoảng 7%. Mẫu bản mới còn nhỏ: 9 lô, 78 lượt kênh và từ khóa, 9 lượt bảng tin.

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

## Dự kiến trước khi chạy thật

| Phần | Chắc chắn bớt | Nhiều nhất, ước tính |
|---|---:|---:|
| Kênh và từ khóa | 16% | 39% |
| Bảng tin | 0%, có thể chậm hơn chút nếu tải chậm | 32% |
| Bài không trùng mỗi giờ chạy | 1.647 lên khoảng 1.690 (+3%) | khoảng 2.450 (+49%) |

"Chắc chắn" chỉ tính 18 giây bớt được ở mỗi mục hết bài. "Nhiều nhất" giả định trang hiện bài ngay sau 0,5 giây ở mọi lần chờ, nên khó đạt. Tính theo giờ đồng hồ, trước khi sửa là khoảng 630 bài mỗi giờ, vì Threads chỉ chạy 14,5 trên 37,6 giờ (còn lại nhường Facebook hoặc nghỉ).

## Test

Trong image build từ `apps/scraper/threads/Dockerfile`: 100 test Threads qua; 140 test shared, 137 qua và 3 test tích hợp bị bỏ qua vì cần dịch vụ ngoài.

## So sánh chạy thật

Bản mới (`4f88643`) chạy trên stack 3090 từ 09:01 ngày 26/12, giờ Việt Nam. Bản cũ là 116 lô trước đó. Cả hai bên chỉ đọc log và Kafka. Số đầy đủ: [so hai bản](results/live-comparison.txt), [riêng bản mới](results/after-live.txt), tính bằng [compare.py](compare.py).

Mục đầu tiên của mỗi lô bị bỏ ra khi so thời gian, vì nó gồm cả lúc mở trình duyệt.

### Kênh và từ khóa: nhanh hơn, đạt mốc 30%

| So trên | Lượt cũ / mới | Giây cũ | Giây mới | Bớt | Khoảng 95% | Bài mỗi lượt cũ / mới |
|---|---:|---:|---:|---:|---:|---:|
| 53 kênh và từ khóa có ở cả hai bản | 223 / 53 | 10,6 | 6,5 | 38% | 31–44% | 3,95 / 2,40 |
| trong đó 40 từ khóa | 205 / 40 | 8,8 | 5,9 | 33% | 22–42% | 2,81 / 2,62 |
| trong đó 13 kênh | 18 / 13 | 16,2 | 8,6 | 47% | 41–52% | 7,46 / 1,69 |
| Mọi kênh dừng vì gặp bài cũ | 306 / 22 | 8,3 | 5,2 | 37% | 28–44% | 5,01 / 3,86 |
| Mọi từ khóa dừng vì gặp bài cũ | 265 / 37 | 6,9 | 5,0 | 28% | 17–38% | 1,69 / 1,03 |
| Kênh hết bài | 48 / 7 | 33,8 | 17,5 | 48% | 47–49% | 0 / 0 |

- **Từ khóa là phép so sạch nhất:** cùng từ khóa, số bài gần bằng nhau.
- **13 kênh chung không sạch:** lượt cũ của chúng có nhiều bài hơn hẳn (7,46 so với 1,69), nên một phần 47% là do ít việc hơn. Con số 37% của các kênh dừng vì gặp bài cũ đáng tin hơn, dù cũng khác kênh.
- Hai bản chạy ở giờ khác nhau, nên tốc độ mạng và Threads lúc đó cũng lẫn vào kết quả.

### Mất bài và số tương tác: chưa thấy

- **Bài:** trong khoảng thời gian mà một lượt kênh đã đọc, bản mới sót 2 trên 97 bài đã biết (2,1%), bản cũ sót 101 trên 2.189 (4,6%). Mẫu mới chỉ có 16 lượt, đủ để loại trừ việc mất nhiều, không đủ để nói bản mới tốt hơn.
- **Số tương tác:** 251 lần bản mới đọc lại một bài mà bản cũ đã đọc. Không lần nào mất lượt thích, bình luận hay đăng lại đã có.
- **Tỷ lệ thô có lệch:** từ khóa có lượt thích 51% so với 62% trước đó. 91 bài từ khóa đọc ở cả hai bản thì không lệch bài nào, nên đây là do bài khác nhau, không phải do đọc sót.

| Loại | Bài bản mới | Có thích cũ / mới | Có bình luận cũ / mới | Có đăng lại cũ / mới |
|---|---:|---:|---:|---:|
| Kênh | 95 | 61% / 65% | 99% / 100% | 26% / 23% |
| Từ khóa | 105 | 62% / 51% | 99% / 100% | 21% / 14% |
| Bảng tin | 2.206 | 71% / 64% | 87% / 89% | 42% / 36% |

### Lỗi: không thấy lỗi do bản mới

10 trên 78 lượt lỗi (13%), trước là 65 trên 772 (8%). Tất cả là `TARGET_UNAVAILABLE`, thuộc 9 mục. 8 mục đã lỗi ở **mọi** lượt của bản cũ. Mục còn lại, `nuuk_vn`, chưa từng có trong log cũ nên không so được; nó lỗi cả 2 lượt. Không thấy 429 hay đòi xác minh trong log.

### Bảng tin: không nhanh hơn, và mẫu quá nhỏ

Một lượt "cạn" là lượt chờ 30 giây mà không có thẻ mới nào rồi tự dừng.

| Giai đoạn | Trạng thái | Số lượt | Giây mỗi lượt | Bài mỗi lượt | Bài mỗi phút | Khoảng 95% |
|---|---|---:|---:|---:|---:|---:|
| Cũ, trước 17:20 ngày 25/12 | Chạy đều | 63 / 63 | 488 | 271 | 33,3 | 30–36 |
| Cũ, sau 17:20 | Cạn | 38 / 53 | 138 | 75 | 32,4 | 29–36 |
| Cũ, sau 17:20 | Chạy đều | 15 / 53 | 546 | 262 | 28,8 | 25–33 |
| Mới | Cạn | 1 / 9 | 155 | 81 | 31,3 | chỉ 1 lượt |
| Mới | Chạy đều | 8 / 9 | 504 | 266 | 31,6 | 25–42 |

- **Tốc độ ra bài không đổi rõ:** các khoảng 95% chồng lên nhau. Bản mới không làm bảng tin nhanh hơn, cũng chưa thấy chậm hơn.
- **Bảng tin đỡ cạn hơn hẳn:** 1 trên 9 lượt, không lượt nào chỉ có 0–4 bài. **Chưa thể nói là đã hết**, vì bản cũ sau 17:20 cũng từng có 9 lượt liền không cạn rồi cạn lại.
- **Đừng tính công cho bản mới:** ngưỡng chờ 30 giây của bảng tin giữ nguyên, và chuỗi 9 lượt kia chạy bằng code cũ. Nhiều khả năng Threads tự thay đổi.
- Vì lượt chạy đều dài gấp 3–4 lần lượt cạn, tổng giây mỗi mục của bản mới cao hơn (61 so với 45). Đó là do bảng tin hết cạn, không phải do code chậm.

## Ngoài phạm vi

- **13 lượt bảng tin chỉ có 0–4 bài** từ 17:21 ngày 25/12: không phải do bộ lọc tiếng Việt. Thẻ mới chỉ hiện trong 12 giây đầu rồi bảng tin ngừng tải. Chưa rõ nguyên nhân.
- **Bộ lọc tiếng Việt thiếu chữ** như `ế ớ ấ ắ ố ứ ề ờ`: đã sửa ở commit `53ca62e`, đã vào `dev`, chưa deploy nên chưa có trong số đo ở trên. Mất mát nhỏ: 18 trên 2.808 bài của kênh (0,6%) sẽ bị loại nhầm nếu đi qua bộ lọc cũ.
