# TikTok: vì sao bị hỏi captcha dày, và chỉnh gì để bớt

26/12/2026. Mục 2.5 của plan v0.9.23. Nghỉ 10 giây: không đạt. Giữ bài khi gặp 429 cộng với nghỉ cố định 20 giây: đạt, 135 mục mỗi giờ so với 79 ở mốc.

**Kết quả:** captcha đi theo đồng hồ, không theo số request. TikTok hỏi lại khi đã quá khoảng 10 phút kể từ lần xác minh trước. Muốn ít captcha trên mỗi 100 mục thì phải cào được nhiều mục hơn trong mỗi 10 phút và bớt các lô lẻ. Nghỉ 35 hay 50 giây nhiều khả năng làm tỷ lệ này xấu đi. Nghỉ 10 giây bớt captcha một chút nhưng bị 429 nhiều hơn, mà mỗi lần 429 nghỉ khoảng 10 phút, nên số mục mỗi giờ giảm.

## 1. Đo được

Nguồn: log container TikTok từ 24/12 21:56 tới 26/12 10:25 (giờ Việt Nam) và topic `raw-tiktok`, chỉ đọc.

| Mục chạy khi | Lô mở trình duyệt mới, mục đầu | Các mục sau |
|---|---:|---:|
| Chưa tới 10 phút từ captcha trước | 0/12 bị hỏi | 0/1.136 |
| Đã quá 10 phút | 58/60 | 35/40 |

- Khoảng cách ngắn nhất giữa hai lần captcha là 10,08 phút.
- **Phiên trình duyệt mới không phải nguyên nhân:** 0/12 lô mở trình duyệt mới trong 10 phút bị hỏi.

| Loại lượt | Mục | Captcha | Captcha/100 mục | Giây mỗi mục |
|---|---:|---:|---:|---:|
| Chạy tay một mạch, nghỉ 3–8 giây | 664 | 14 | 2,1 | 12,4 |
| Lô từ 15 mục, tính cả quãng nghỉ dài | 238 | 17 | 7,1 | 41,9 |
| Lô dưới 15 mục | 327 | 61 | 18,7 | 45,0 |

- **Lô lẻ tốn nhất:** gom 15 phút chỉ được vài mục, lô nào cũng đã quá 10 phút nên mất một captcha ngay mục đầu.
- **Thời gian chủ yếu là nghỉ:** cào một kênh mất khoảng 4,3 giây, nghỉ khoảng 22 giây.
- **Kênh hỏng gây nghỉ dài:** khoảng 10 kênh hỏng lặp lại. Ba kênh hỏng liền nhau làm lô nghỉ 5–10 phút, đã xảy ra 4 lần. Lỗi 429 làm nghỉ thêm 4 lần nữa, không lần nào ở lượt chạy tay.
- 100% bài có đủ lượt xem, thích, bình luận, chia sẻ. Scraper không mở trang chi tiết video, nên không có request nào ở đó để bỏ.

## 2. Suy đoán

- 10 phút là thời hạn của lần xác minh phía TikTok. Số liệu khớp, nhưng không có tài liệu xác nhận và TikTok có thể đổi.
- Theo luật này, lô chạy liên tục có số captcha/100 mục xấp xỉ `100 × giây mỗi mục / 600`: nghỉ 20 giây khoảng 4–5, nghỉ 35 giây khoảng 7, nghỉ 50 giây khoảng 9. Chưa chạy thật.

## 3. Đã sửa

### Ba biến ở server

Ba biến ở server, chỉ áp dụng cho TikTok. Mặc định giữ nguyên cách chạy cũ.

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `SCRAPER_QUEUE_TIKTOK_BATCH_SIZE` | 25 | Số mục tối đa mỗi lô (1–100) |
| `SCRAPER_QUEUE_TIKTOK_BATCH_WAIT` | 15m | Thời gian gom lô |
| `SCRAPER_QUEUE_TIKTOK_TARGET_DELAY` | trống | Cố định quãng nghỉ; trống thì tự chỉnh như cũ. Khi cố định, bị chặn cũng không tự giãn ra |

### Kênh hỏng không còn làm cả lô nghỉ 5–10 phút

Trước đây ba mục hỏng liền nhau luôn bị coi là dấu hiệu bị chặn. Giờ kênh hỏng vì chính nó thì không tính vào chuỗi đó:

- **Có bằng chứng từ TikTok:** trang ghi tài khoản không tồn tại hoặc riêng tư, hoặc TikTok trả video nhưng tất cả thuộc tên kênh khác (đã đổi tên). Mã lỗi mới là `CONTENT_UNAVAILABLE`.
- **Đã hỏng từ lượt trước:** kênh báo `TARGET_UNAVAILABLE`, rồi ngay trong lượt đó một kênh chạy sau vẫn cào được. Tức là phiên không bị chặn, lỗi nằm ở kênh. Scraper nhớ điều này trong RAM; khởi động lại thì có thể nghỉ thừa thêm một lần.

Captcha, hết giờ và kênh hỏng lần đầu vẫn xử lý như cũ.

**Chưa kiểm chứng với TikTok thật:** mã trạng thái tài khoản lấy từ yt-dlp (10222, riêng tư) và từ hiểu biết chung (10202, 10221, không tồn tại). Log giờ ghi mã thật của từng kênh hỏng ở `browser_diagnostic.profile`. Nếu các mã này sai thì cách nhớ kênh hỏng vẫn có tác dụng.

### 429 không còn làm mất bài đã nhận

Trong log từ 24/12 21:00 tới 26/12 13:08 có 12 mục hỏng vì 429. Cả 12 là kênh và đều đã nhận 24–51 video, nhưng scraper bỏ hết rồi nghỉ khoảng 10 phút.

**Đo được:**

- **Trang TikTok tự gọi trang danh sách thứ hai, không phải do mình cuộn.** Trong 1.007 lượt có hai phản hồi và từ 40 video trở lên, 714 lượt chỉ cần trang đầu là đủ. Nếu lúc đó trang thứ hai chưa có thì scraper đã dừng ở khoảng 24 video. Vì vậy phần này giữ nguyên. Code vốn đã dừng trước khi cuộn nếu trang đầu đủ, giờ có thêm test giữ điều đó.
- **Trang tự thử lại sau 429.** 4 trong 12 lần có đúng ba phản hồi, phản hồi cuối thành công và đủ hai trang video. Một lần nữa cũng kết thúc bằng phản hồi thành công nhưng lẫn một phản hồi lỗi khác. 7 lần còn lại scraper bỏ ngay khi 429 vừa tới, nên không biết trang có thử lại được không.
- Ở hàng đợi, 354/408 lượt kênh (87%) giữ từ 16 bài trở xuống, tức trang đầu đã đủ.

**Cách xử lý mới:**

| Trường hợp | Kết quả của mục | Nghỉ |
|---|---|---|
| 429, nhưng bài đã nhận đủ khung giờ hoặc đủ giới hạn số video | Hoàn thành | Khoảng 60 giây |
| 429, rồi trang tự thử lại được | Hoàn thành | Khoảng 60 giây |
| 429 khi chưa đủ khung giờ | Giữ bài, báo thiếu | Khoảng 10 phút rồi cào lại, như cũ |
| 429, không có bài nào | Hỏng | Khoảng 10 phút rồi cào lại, như cũ |
| Hai mục liền nhau đều gặp 429 | Theo các dòng trên | Khoảng 10 phút, kể cả khi mục đã hoàn thành |
| 403 | Dừng cả lô, như cũ | |

- **Vì sao 60 giây:** trang tự thử lại được trong vài giây, nên giới hạn này có vẻ ngắn. 60 giây bằng khoảng ba quãng nghỉ thường. Con số là lựa chọn, chưa đo. Nếu TikTok gửi `Retry-After` dài hơn thì theo TikTok.
- **Server cũng chậm lại:** lần nghỉ 60 giây vẫn tính vào `rate_limit_pauses`, nên lô sau nghỉ giữa các mục lâu hơn 1,5 lần, tối đa 30 giây (xem bước 2).
- Log ghi `rate_limit_absorbed` với mã `ENOUGH_ITEMS` hoặc `LATER_RESPONSE_SUCCEEDED`. Script báo cáo có thêm dòng đếm.

**Chưa kiểm chứng:** khi chạy thật mới gặp trường hợp trang tự thử lại được (3 lần), chưa gặp các dòng còn lại. Log cũ không ghi ngày của từng video, nên chưa chắc cả 12 lần đều đủ khung giờ. Bỏ bớt quãng nghỉ 10 phút có thể làm 429 dày hơn; khi đó luật hai mục liền nhau sẽ cho nghỉ dài lại.

Test: 231/231 test TikTok pass trong Docker. Test server pass ở lần sửa server trước, kể cả phần cần MongoDB (đoạn chat chính chạy); lần này không sửa server.

### Script báo cáo

[report.py](report.py) đọc `run_logs`, `scraper_runs` trong MongoDB và topic `raw-tiktok`, không ghi gì. Log trong MongoDB có đủ sự kiện như log container (cùng 98 captcha) và không mất khi deploy lại.

```bash
python report.py --range baseline=2026-12-26T02:27:05Z,2026-12-26T04:24:00Z --range nghi-10s=<giờ bắt đầu>
```

| | Mốc: lô đầy, nghỉ tự chỉnh khoảng 20 giây | Lô lẻ, 25/12 10:00 – 26/12 08:46 | Chạy tay một mạch, nghỉ 3–8 giây |
|---|---:|---:|---:|
| Số giờ (đang cào) | 1,95 (1,92) | 22,77 (5,48) | 2,31 (2,29) |
| Mục | 168 | 407 | 664 |
| Captcha | 10 | 70 | 14 |
| Captcha/100 mục | 6,0 | 17,2 | 2,1 |
| Mục mỗi giờ | 86,2 | 17,9 | 287,7 |
| Bài mới mỗi giờ | 458,3 | 192,7 | 6005,2 |
| Bài có đủ tương tác | 100,0% | 100,0% | 100,0% |
| Mục hỏng | 1 | 42 | 3 |
| Nghỉ vì 429 | 2 | 3 | 0 |
| Nghỉ dài vì mục hỏng liền nhau | 0 | 4 | 0 |

Bài mới mỗi giờ của lượt chạy tay không so được với hai cột kia: đó là lần cào đầu của các kênh nên đọc lùi 7 ngày, còn hàng đợi chỉ đọc khoảng 24 giờ. Khi so cấu hình, xem captcha/100 mục và số mục mỗi giờ trước; bài mới mỗi giờ còn tùy kênh nào tới hẹn.

## 4. So sánh

### Bước 1: nghỉ 10 giây, không đạt

Chạy thật ngày 26/12, giờ UTC. Cả hai đều dùng scraper cũ.

| | Mốc: tự chỉnh, 02:27–04:39 | Nghỉ 10 giây, 04:39–06:08 |
|---|---:|---:|
| Mục | 175 | 96 |
| Captcha | 12 | 5 |
| Captcha/100 mục | 6,9 | 5,2 |
| Mục mỗi giờ | 79,4 | 65,0 |
| Bài mới mỗi giờ | 416,8 | 514,8 |
| Lần 429 | 3 | 6 |
| Phút nghỉ vì 429 | 30 trong 132 | 61 trong 89, chưa tính lần cuối |

- 429 trên mỗi mục tăng khoảng 3,6 lần. Mẫu nhỏ, nhưng quãng nghỉ sau 429 chiếm hơn hai phần ba thời gian.
- Bài mới mỗi giờ còn tùy kênh nào tới hẹn, nên không coi đó là phần thắng.
- **Quyết định:** bỏ mức 10 giây. Kết quả chạy tay (nghỉ 3–8 giây, không 429) không đúng với hàng đợi.
- **Suy đoán:** phần thua của nghỉ 10 giây gần như chỉ do nghỉ sau 429. Nếu cách xử lý 429 mới chạy tốt thì đáng thử lại mức này, sau khi đã có mốc mới.

### Quãng nghỉ tự chỉnh kéo lên 120 giây

Sau bước 1, server được trả về tự chỉnh nhưng hai lô kế tiếp nghỉ trung bình 120 giây (13:29–15:19 giờ Việt Nam). Trong lúc cố định 10 giây, server vẫn tính ngầm: mỗi lô gặp 429 nhân 1,5, mỗi lô sạch chỉ giảm 5%, nên con số lên tới trần 120. Trong 64 phút đầu: 29 mục, 5 captcha (17,2/100 mục), 27 mục mỗi giờ. Mẫu nhỏ, nhưng đúng chiều dự đoán là nghỉ càng lâu càng nhiều captcha trên mỗi mục.

Mốc cũng không đúng 20 giây như bản đầu của báo cáo ghi: bảy lô nghỉ trung bình 20, 20, 30, 28, 27, 41 và 39 giây.

### Bước 2: scraper giữ bài khi gặp 429, nghỉ cố định 20 giây, đạt

Chạy thật ngày 26/12, 08:19–09:35 UTC.

| | Mốc: scraper cũ, nghỉ 20–41 giây | Scraper mới, nghỉ 20 giây |
|---|---:|---:|
| Mục | 175 | 170 |
| Captcha/100 mục | 6,9 | 4,7 |
| Mục mỗi giờ | 79,4 | 135,2 |
| Bài mới mỗi giờ | 416,8 | 833,4 |
| Mục gặp 429 | 3 | 2 |
| Quãng nghỉ 10 phút vì 429 | 3 | 0 |
| Bài có đủ tương tác | 100% | 100% |

- Hai thứ đổi cùng lúc (scraper và quãng nghỉ), nên không tách được phần của từng thứ. Bỏ 30 phút nghỉ vì 429 thì mốc cũng chỉ đạt khoảng 103 mục mỗi giờ; phần còn lại nhiều khả năng do nghỉ ngắn hơn.
- 429 không dày hơn sau khi bỏ quãng nghỉ 10 phút, nhưng mẫu mới có 75 phút.
- **Quyết định:** giữ cấu hình này. Khoảng tự chỉnh của server thu từ 20–120 xuống 20–30 giây, bắt đầu từ 20, và giá trị cũ đã lưu bị cắt về 30. Nhờ vậy bản mặc định chạy gần như cấu hình đã đo, không cần đặt biến.

### Các bước tiếp theo

Đổi một thứ một lần, so với bước 2.

| Bước | Quãng nghỉ | Lô | Gom | Dự đoán captcha/100 mục |
|---|---|---:|---|---:|
| 3 | 20 giây | 25 | **60 phút** | giảm rõ khi hết hàng tồn, vì bớt lô lẻ |
| 4 | 20 giây | **50** | 60 phút | gần như không đổi khi lô đã chạy liền nhau |

- **Bỏ mức 35 và 50 giây:** theo số đo thì làm tăng captcha trên mỗi mục.
- **Không làm tùy chọn giữ một phiên trình duyệt qua nhiều lô:** 0/12 lô mở trình duyệt mới trong 10 phút bị hỏi captcha.
- **Deploy scraper mới giữa hai bước**, không giữa chừng, vì nó cũng làm đổi thời gian mỗi lô.
- **Dừng và quay lại mức trước** nếu 429 nhiều hơn mốc (3 lần trên 175 mục). Từ scraper mới, đếm cả mục hỏng vì `RATE_LIMITED` lẫn mục hoàn thành dù gặp 429. Khi quãng nghỉ đang cố định, server không tự giãn ra lúc bị chặn. Mốc chỉ dài 2 giờ, nên chênh lệch nhỏ về 429 chưa nói lên gì.

## 5. Quay lại như cũ

- **Server:** xóa ba biến `SCRAPER_QUEUE_TIKTOK_*` rồi tạo lại container server.
- **Scraper:** chạy lại image TikTok cũ. Không đổi dữ liệu nên không cần dọn gì.
