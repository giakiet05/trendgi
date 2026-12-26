# TikTok: vì sao bị hỏi captcha dày, và chỉnh gì để bớt

26/12/2026. Mục 2.5 của plan v0.9.23. **Chưa xong:** mới có phần đo và phần chỉnh được ở server; xem mục 5.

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
| Lô từ 15 mục | 238 | 17 | 7,1 | 41,9 |
| Lô dưới 15 mục | 327 | 61 | 18,7 | 45,0 |

- **Lô lẻ tốn nhất:** gom 15 phút chỉ được vài mục, lô nào cũng đã quá 10 phút nên mất một captcha ngay mục đầu.
- **Thời gian chủ yếu là nghỉ:** cào một kênh mất khoảng 4,3 giây, nghỉ khoảng 22 giây.
- **Kênh hỏng gây nghỉ dài:** khoảng 10 kênh hỏng lặp lại. Ba kênh hỏng liền nhau làm lô nghỉ 5–10 phút, đã xảy ra 4 lần. Lỗi 429 làm nghỉ thêm 4 lần nữa, không lần nào ở lượt chạy tay.
- 100% bài có đủ lượt xem, thích, bình luận, chia sẻ. Scraper không mở trang chi tiết video, nên không có request nào ở đó để bỏ.

## 2. Suy đoán

- 10 phút là thời hạn của lần xác minh phía TikTok. Số liệu khớp, nhưng không có tài liệu xác nhận và TikTok có thể đổi.
- Theo luật này, lô chạy liên tục có số captcha/100 mục xấp xỉ `100 × giây mỗi mục / 600`: nghỉ 20 giây khoảng 4–5, nghỉ 35 giây khoảng 7, nghỉ 50 giây khoảng 9. Chưa chạy thật.

## 3. Đã thêm

Ba biến ở server, chỉ áp dụng cho TikTok. Mặc định giữ nguyên cách chạy cũ.

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `SCRAPER_QUEUE_TIKTOK_BATCH_SIZE` | 25 | Số mục tối đa mỗi lô (1–100) |
| `SCRAPER_QUEUE_TIKTOK_BATCH_WAIT` | 15m | Thời gian gom lô |
| `SCRAPER_QUEUE_TIKTOK_TARGET_DELAY` | trống | Cố định quãng nghỉ; trống thì tự chỉnh như cũ. Khi cố định, bị chặn cũng không tự giãn ra |

## 4. Thứ tự chạy thử, mỗi cấu hình khoảng một ngày

1. **Mốc:** 25 mục, gom 15 phút, nghỉ cố định 20 giây.
2. **Gom 60 phút**, còn lại như mốc. Thử trước vì nhắm đúng chỗ tốn nhất. Chỉ thấy tác dụng khi hết hàng tồn.
3. **Lô 50**, giữ mức gom tốt hơn.
4. **Nghỉ 35 giây**, rồi 50 giây nếu 35 giây không xấu đi như dự đoán.

Dừng thử và quay về mặc định nếu lỗi 429 tăng. Quay lại: xóa ba biến rồi khởi động lại server.

## 5. Chưa làm

- Tùy chọn giữ một phiên trình duyệt qua nhiều lô. Số đo ở mục 1 cho thấy khó bớt được captcha.
- Không để kênh hỏng lặp lại kích hoạt quãng nghỉ 5–10 phút.
- Script báo cáo theo khoảng thời gian (captcha/100 mục, bài mới mỗi giờ, tỷ lệ có tương tác, lỗi).
- Chưa sửa scraper nên chưa chạy bộ test TikTok.
