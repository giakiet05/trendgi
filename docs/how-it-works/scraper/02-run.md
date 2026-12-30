# 2. Một lượt cào

> **Một lượt cào đi từ lệnh của server tới lúc Kafka xác nhận đã nhận bài, và cả năm scraper đều theo cùng một quy trình.**

**Tóm tắt.** Server lưu lượt cào trước rồi mới giao việc. Scraper cào từng mục, cứ gom được 50 bài thì gửi vào Kafka. Hỏng giữa chừng thì phần đã gửi vẫn còn.

## 1. Input, output

| | |
|---|---|
| **Input** | Một lệnh gồm mã lệnh, danh sách mục và cấu hình |
| **Output** | Bài trong Kafka, kết quả từng mục, sức khỏe của nguồn |
| **Ghi vào** | Kafka: `raw-<nguồn>` và `source-health`. Database: `scraper_runs`, do server ghi |
| **LLM** | Không |

### JSON mẫu

**Input**, lệnh server gửi cho scraper (minh họa, đúng cấu trúc thật):

```json
{
  "command_id": "01a2b46f…",
  "targets": [
    { "kind": "SEED", "target_key": "vtvgiaitri", "display_name": "VTV Giải trí" },
    { "kind": "KEYWORD", "query": "giá vàng" }
  ],
  "options": { "seed_timeout_seconds": 180, "download_images": false }
}
```

**Output 1**, một bài thật trong `raw-facebook`, cũng là video ở [phần 1](01-queue.md#2-ví-dụ-thật):

```json
{
  "schema_version": 2,
  "event_id": "01a2b471…",
  "source": "facebook",
  "external_id": "1676688164499931",
  "content_type": "video",
  "url": "https://www.facebook.com/reel/2514891665704594/",
  "published_at": "2026-12-26T09:50:57Z",
  "collected_at": "2026-12-26T22:21:04Z",
  "content": {
    "title": null,
    "text": "Trang phạm lỗi lớn, Khánh An chẳng ngại đứng ra gánh cùng | Mặt Trời Không Lặn | Tập 5…"
  },
  "author": { "username": "vtvgiaitri", "display_name": "VTV Giải trí", "verified": true },
  "metrics": { "views": 48561, "likes": 1155, "comments": 1, "shares": 7, "saves": null },
  "discovery": { "method": "target_account", "scope": "seed", "target": "vtvgiaitri", "query": null }
}
```

- `event_id` là mã của **lần cào**, `external_id` là mã của **bài**. Cào lại bài này thì `event_id` đổi, `external_id` giữ nguyên.
- `published_at` là giờ đăng, `collected_at` là giờ cào.
- `discovery` ghi bài tới từ đâu. [Bước 7 của pipeline](../pipeline/07-filter-off-query.md) dùng `query` để loại bài lạc từ khóa.

**Output 2**, kết quả của một mục, trả về cho server (minh họa):

```json
{
  "kind": "SEED",
  "key": "vtvgiaitri",
  "state": "COMPLETED",
  "item_count": 9,
  "posts_per_day": 34.0,
  "latest_published_at": "2026-12-26T21:40:00Z",
  "error_code": null
}
```

Hàng đợi dùng `posts_per_day` và `latest_published_at` để tính giờ hẹn kế tiếp.

## 2. Ví dụ thật

Một video TikTok của Meow Entertainment được thấy ở ba lượt cào, giờ Việt Nam:

| Lượt cào | Xem | Thích | Bình luận | Chia sẻ |
|---|---:|---:|---:|---:|
| 26/12, 19:00 | 1.600.000 | 104.400 | 302 | 10.100 |
| 27/12, 01:20 | 2.400.000 | 147.400 | 427 | 22.900 |
| 27/12, 07:36 | 2.500.000 | 153.100 | 447 | 23.400 |

Ba lượt cho ba bản ghi Kafka của cùng một bài. [Bước 2 của pipeline](../pipeline/02-store-observations.md) gộp lại thành một.

## 3. Cách chạy

![Một lượt cào](images/02-run.png)

- **Ô 1.** Lưu trước khi giao, nên server khởi động lại vẫn biết mình đã giao việc gì.
- **Ô 2.** Mạng chập chờn thì server gửi lại cùng mã lệnh. Scraper thấy mã đã nhận thì trả về lượt đang chạy, không cào lần thứ hai.
- **Ô 3.** Ba cách dừng: gặp 5 bài liên tiếp quá cũ (Facebook, Threads), đủ số bài tối đa, hoặc hết giờ của mục.
- **Ô 5.** Kafka không trả lời rõ thì **không gửi lại**, vì có thể nó đã nhận. Lượt cào báo lỗi, lần cào sau sẽ thấy lại bài đó.
- **Ô 7.** Có ba kết quả cho một mục: xong, lỗi, hoặc chưa đụng tới. Chưa đụng tới thì không bị tính là lỗi.

**Đọc lùi bao xa.** Kênh mới: 7 ngày. Kênh đã cào: về tới lần cào trước cộng 6 giờ, ít nhất 24 giờ. Mốc này chỉ được ghi khi bài đã vào Kafka. Facebook không dùng mốc này, thấy bài nào dưới 7 ngày thì lấy bài đó.

**Dừng giữa chừng.** Admin tạm dừng, chạy tiếp hoặc hủy được. Scraper dừng ở chỗ an toàn gần nhất, và thời gian tạm dừng không tính vào giờ của mục.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh ở đâu |
|---|---|---|
| 7 ngày | Tuổi tối đa của bài từ kênh. Từ khóa Threads và TikTok không lọc tuổi ở đây, [bước 2 của pipeline](../pipeline/02-store-observations.md) mới bỏ bài cũ | Biến môi trường |
| 24 giờ | Luôn đọc lại, để cập nhật tương tác | Biến môi trường |
| 100 bài | Tối đa mỗi mục. Facebook 30 | Trang scraper |
| 3 phút, 5 phút | Giờ tối đa cho một kênh, một từ khóa. Facebook 10 phút cho từ khóa | Trang scraper |
| 1 giờ | Giờ tối đa cho cả lượt | Trang scraper |
| 50 bài | Gửi Kafka một lần | Trong code |

## 5. Vì sao làm vậy

- **Gửi từng đợt nhỏ** nên trình duyệt chết ở mục 20 thì 19 mục đầu vẫn còn.
- **Một khuôn chung** nên pipeline không cần biết bài tới từ nguồn nào. Thêm nguồn thứ sáu thì phần lớn việc nằm ở scraper mới.
- **Mỗi nguồn một container riêng.** TikTok cần Chrome, báo thì không cần trình duyệt. Tách ra thì cái này hỏng không kéo cái kia.
- **Python cho scraper, Go cho server.** Thư viện điều khiển trình duyệt của Python tốt hơn. Quyết định gốc: [ADR-0007](../../adr/0007-python-scraper-runtime-and-private-poll-control.md).

## 6. Giới hạn

- **Scraper nhớ lượt đang chạy trong RAM.** Nó khởi động lại thì lượt đó mất, server ghi trạng thái `UNKNOWN`. Bài đã gửi vẫn còn.
- **Có thể gửi trùng, ít khi mất.** Pipeline bỏ trùng theo mã bài nên trùng không sao.
- **Ảnh và phụ đề** có code lấy nhưng là phần tùy chọn, tắt được cho từng nguồn.

## 7. Hội đồng có thể hỏi

**Có đảm bảo mỗi bài vào đúng một lần không?** Không, và không cần. Cùng một bài vào nhiều lần là bình thường, vì mỗi lần mang số tương tác mới. Điều phải đảm bảo là không đếm thành hai bài, và mã bài lo việc đó.

**Trang web đổi giao diện thì sao?** Scraper của nguồn đó hỏng, phải sửa code. Kết quả từng mục và sức khỏe nguồn cho thấy ngay nguồn nào ngừng ra bài. YouTube và báo ít rủi ro này nhất.

## Code

- [worker.py](../../../apps/scraper/shared/src/scraper_shared/api/worker.py): nhận lệnh, chạy tuần tự
- [batches.py](../../../apps/scraper/shared/src/scraper_shared/batches.py): gom và gửi
- [kafka.py](../../../apps/scraper/shared/src/scraper_shared/kafka.py): gửi và chờ xác nhận
- [ledger.py](../../../apps/scraper/shared/src/scraper_shared/ledger.py): nhớ lần cào trước
- [run_service.go](../../../apps/server/internal/scraper/service/run_service.go): phía server

---

**Tiếp theo:** [3. Facebook](03-facebook.md)
