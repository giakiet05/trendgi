# 1. Hàng đợi cào

> **Hàng đợi quyết định mỗi kênh, mỗi từ khóa bao lâu cào lại một lần, để số lần mở trang có hạn được dồn cho chỗ có bài mới.**

**Bối cảnh.** Trước v0.9.22, cứ 6 giờ hệ thống cào lại toàn bộ danh sách của một nguồn. Kênh cả tuần không đăng gì vẫn bị mở 4 lần mỗi ngày. Scraper chết giữa chừng thì mất hết phần còn lại của danh sách. Hàng đợi thay cách đó bằng giờ hẹn riêng cho từng mục.

Facebook, Threads, TikTok và YouTube dùng hàng đợi. Báo thì theo lịch, vì tải hết RSS chỉ mất ít phút.

## 1. Input, output

| | |
|---|---|
| **Input** | Danh sách kênh và từ khóa đang bật, kết quả lần cào trước của từng mục |
| **Output** | Một lô tối đa 25 mục giao cho scraper, và giờ hẹn mới của từng mục |
| **Ghi vào** | `scraper_crawl_states` (từng mục), `scraper_runs` (từng lượt cào) |
| **LLM** | Không |

## 2. Ví dụ thật

Page VTV Giải trí trên máy local, 26 và 27/12/2026, giờ Việt Nam. Cả bốn lần đều thấy lại cùng một video đăng lúc 16:50:

| Lần cào | Cách lần trước | Lượt thích của video |
|---|---:|---:|
| 17:51 | | 330 |
| 20:56 | 3 giờ 5 phút | 804 |
| 01:07 | 4 giờ 11 phút | 1.122 |
| 05:21 | 4 giờ 14 phút | 1.155 |

Page này đăng dày nên được quay lại sau 3 tới 4 giờ. Nhờ vậy vừa không sót bài, vừa thấy lượt thích tăng.

**Tính nhịp Facebook** (minh họa): mỗi lần thấy 9 bài, Page đăng 20 bài mỗi ngày. 9 bài đó bị thay hết sau 10,8 giờ. Quay lại ở 60% quãng đó, tức sau khoảng 6,5 giờ.

## 3. Cách chạy

![Hàng đợi](images/01-queue.png)

- **Ô 1.** Scraper báo kết quả từng mục, nên biết kênh nào vừa có bài, kênh nào lỗi.
- **Ô 2.** Có ba làn, mỗi làn chạy một lô một lúc: TikTok, Facebook chung với Threads, và YouTube. Facebook và Threads thay phiên nhau vì mỗi trình duyệt tốn nhiều RAM.
- **Ô 4.** Gom lô để không phải bật trình duyệt chỉ vì một kênh.
- **Ô 5.** "Trễ mấy nhịp" khác với "trễ mấy giờ". Kênh 3 giờ một lần mà trễ 3 giờ là trễ một nhịp, được đi trước kênh 2 ngày một lần mà trễ 10 giờ.

**Bao lâu cào lại một kênh** (Threads, TikTok, YouTube):

| Kênh | Quay lại sau |
|---|---|
| Từ 40 bài mỗi ngày | 6 giờ |
| Từ 20 bài mỗi ngày | 12 giờ |
| Ít hơn | 1 ngày |
| 3 ngày không có bài mới | 2 ngày |
| 7 ngày không có bài mới | 3 ngày |

Kênh có bài lại thì về nhịp thường ngay ở lần cào sau.

**Từ khóa:** 6 giờ một lần. Riêng YouTube tính theo [ngân sách tìm kiếm](06-youtube.md).

**Mục mới thêm:** từ khóa cào ngay, vì chuyện đang nóng. Kênh thì rải đều trong 24 giờ, để thêm vài trăm kênh không làm nghẽn hàng.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh ở đâu |
|---|---|---|
| 30 giây | Hàng đợi kiểm tra một lần | Trong code |
| 25 mục | Cỡ lô | Trang scraper |
| 15 phút | Mục tới hẹn chờ gom lô lâu nhất | Trang scraper |
| 5 từ khóa | Nhiều nhất trong một lô | Trang scraper |
| 0,3 | Trọng số của lần cào mới nhất khi tính số bài mỗi ngày | Trang scraper |
| 60%, từ 2 tới 48 giờ | Nhịp của Facebook | Trang scraper |
| Không đặt | Trần số mục mỗi ngày | Trang scraper |

Mọi số chỉnh riêng được cho từng nguồn, không cần khởi động lại.

## 5. Vì sao làm vậy

Mô phỏng 7 ngày trên dữ liệu thật ([báo cáo](../../../experiments/queue-budget/REPORT.md)). Bản "trước" đã là hàng đợi, nhưng chưa giãn nhịp kênh im lặng:

| Nguồn | Số lượt cào kênh | Bài lấy được |
|---|---|---|
| YouTube | Bớt 13% | Giữ nguyên |
| TikTok | Bớt 12% | Giữ nguyên |
| Threads | Bớt 28% | Giữ nguyên |

- **Cào thưa không mất bài** ở ba nguồn này, vì mỗi lần cào đọc lùi tới tận lần trước.
- **Facebook thì có mất,** vì không cuộn sâu được. Nên nó cần luật nhịp riêng.
- **Server giữ hàng đợi,** không để từng scraper tự giữ, để luật chỉ viết một lần. Quyết định gốc: [ADR-0057](../../adr/0057-per-target-crawl-queue.md).

## 6. Giới hạn

- **Đổi lại là trễ.** Bài của kênh ít đăng có thể tới trễ 2 ngày, thay vì 1 ngày như trước.
- **Số ở trên là mô phỏng,** không có captcha hay kênh hỏng, và các mức được chọn trên chính tuần dữ liệu đó.
- **Chỉ một server được chạy hàng đợi.** Hai server có thể mở hai trình duyệt trong cùng một làn.
- **Kênh có bài ghim cũ** có thể bị tính thiếu số bài mỗi ngày, nên cào thưa hơn cần thiết.

## 7. Hội đồng có thể hỏi

**Sao không cào tất cả liên tục?** Vì mở trang càng dày càng dễ bị chặn, và máy chỉ đủ RAM cho vài trình duyệt. Cào dày kênh không có bài mới cũng không được gì thêm.

**Nhiều kênh hơn thì sao?** Hàng dài ra, kênh thưa phải nhường kênh dày. Thêm máy thì mở được nhiều trình duyệt hơn, nhưng nền tảng vẫn giới hạn số lần mở trang, nên không tăng mãi được.

**Sao không dùng một thư viện hàng đợi có sẵn?** Phần khó là tính giờ hẹn, thư viện không làm thay. Lưu giờ hẹn trong MongoDB là đủ, khởi động lại vẫn còn.

## Code

- [queue_policy.go](../../../apps/server/internal/scraper/service/queue_policy.go): tính nhịp, xếp thứ tự
- [queue_service.go](../../../apps/server/internal/scraper/service/queue_service.go): kiểm tra và giao lô
- [queue_settings.go](../../../apps/server/internal/scraper/model/queue_settings.go): mọi con số mặc định

---

**Tiếp theo:** [2. Một lượt cào](02-run.md)
