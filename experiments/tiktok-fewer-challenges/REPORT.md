# TikTok: vì sao bị hỏi captcha dày, và chỉnh gì để bớt

26/12/2026. Mục 2.5 của plan v0.9.23. Code đã xong, chưa có số chạy thật của cấu hình mới.

**Kết quả:** captcha đi theo đồng hồ, không theo số request. TikTok hỏi lại khi đã quá khoảng 10 phút kể từ lần xác minh trước. Muốn ít captcha trên mỗi 100 mục thì phải cào được nhiều mục hơn trong mỗi 10 phút và bớt các lô lẻ. Nghỉ 35 hay 50 giây nhiều khả năng làm tỷ lệ này xấu đi.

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

Lỗi 429, captcha, hết giờ và kênh hỏng lần đầu vẫn xử lý như cũ.

**Chưa kiểm chứng với TikTok thật:** mã trạng thái tài khoản lấy từ yt-dlp (10222, riêng tư) và từ hiểu biết chung (10202, 10221, không tồn tại). Log giờ ghi mã thật của từng kênh hỏng ở `browser_diagnostic.profile`. Nếu các mã này sai thì cách nhớ kênh hỏng vẫn có tác dụng.

Test: 213/213 test TikTok pass trong Docker. Test server pass, kể cả phần cần MongoDB (đoạn chat chính chạy).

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

## 4. Thứ tự so sánh

Mỗi cấu hình khoảng một ngày, đổi một thứ một lần.

| Bước | Quãng nghỉ | Lô | Gom | Dự đoán captcha/100 mục |
|---|---|---:|---|---:|
| Mốc | tự chỉnh, khoảng 20 giây | 25 | 15 phút | đo được 6,0 |
| 1 | **10 giây** (7–13) | 25 | 15 phút | khoảng 2,5–4 khi lô đầy |
| 2 | mức tốt hơn ở bước 1 | 25 | **60 phút** | giảm rõ khi hết hàng tồn, vì bớt lô lẻ |
| 3 | như bước 2 | **50** | 60 phút | gần như không đổi khi lô đã chạy liền nhau |

- **Bước 1 thử nghỉ ngắn trước** vì lượt chạy tay nghỉ 3–8 giây có ít captcha nhất và không lần nào bị 429.
- **Bỏ mức 35 và 50 giây:** theo số đo thì chỉ làm tăng captcha trên mỗi mục. Chỉ thử lại nếu nghỉ 10 giây làm 429 tăng.
- **Không làm tùy chọn giữ một phiên trình duyệt qua nhiều lô:** 0/12 lô mở trình duyệt mới trong 10 phút bị hỏi captcha.
- **Deploy scraper mới giữa hai bước**, không giữa chừng, vì nó cũng làm đổi thời gian mỗi lô.
- **Dừng và quay lại mức trước** nếu 429 nhiều hơn mốc (2 lần trong 2 giờ). Khi quãng nghỉ đang cố định, server không tự giãn ra lúc bị chặn. Mốc chỉ dài 2 giờ, nên chênh lệch nhỏ về 429 chưa nói lên gì.

## 5. Quay lại như cũ

- **Server:** xóa ba biến `SCRAPER_QUEUE_TIKTOK_*` rồi tạo lại container server.
- **Scraper:** chạy lại image TikTok cũ. Không đổi dữ liệu nên không cần dọn gì.
