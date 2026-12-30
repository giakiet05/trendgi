# 2. Lưu bài vào database (`STORE_OBSERVATIONS`)

> **Bước 2 chép các bản ghi đã chốt từ Kafka vào database, để các bước sau đọc bài từ database mà không cần quay lại Kafka.**

**Tóm tắt.** Bước này chép bài từ Kafka vào database bằng Spark. Bài chắc chắn không dùng được thì bỏ ngay tại đây. Mỗi lần cào được lưu nguyên bản, nên một bài cào ba lần có ba dòng nhưng vẫn chỉ tính là một bài.

## 1. Input, output

| | |
|---|---|
| **Input** | Khoảng bản ghi Kafka đã chốt ở [bước 1](01-seal-input.md) |
| **Output** | Bài đã lưu, kèm số bài bị bỏ theo từng nguồn và lý do |
| **Ghi vào** | `item_observations` (mỗi lần cào), `content_items` (mỗi bài), bình luận |
| **LLM** | Không |

### JSON mẫu

**Input**, một bản ghi Kafka từ scraper YouTube:

```json
{
  "event_id": "01a27537…",
  "source": "youtube",
  "external_id": "KKvu44SwqWg",
  "content_type": "video",
  "published_at": "2026-12-13T12:18:26Z",
  "collected_at": "2026-12-14T15:42:05Z",
  "content": {
    "title": "U17 Italy đấu Tây Ban Nha: Chung kết World Cup lịch sử, đội thắng lần đầu lên ngôi",
    "text": "Nguồn ảnh: https://dantri.com.vn/… U17 Italy và U17 Tây Ban Nha gặp nhau trong trận chung kết…",
    "tags": ["giaitri", "tintuc", "vanhoa"]
  },
  "author": { "external_id": "UCCyu20O…" },
  "metrics": { "views": 1687, "likes": 8, "comments": 0, "shares": null },
  "discovery": { "method": "keyword_search", "query": "u17 italy vô địch thế giới" }
}
```

**Output 1**, một dòng `item_observations`: giữ nguyên bản ghi trên và thêm các trường này:

```json
{
  "_id": "01a27537…",
  "content_item_id": "b774583b…",
  "kafka": { "topic": "prod-raw-youtube", "partition": 0, "offset": 62030 },
  "ingest_run_id": "01a27548…",
  "stored_at": "2026-12-14T16:01:19Z"
}
```

**Output 2**, một dòng `content_items`, chung cho mọi lần cào video này:

```json
{
  "_id": "b774583b…",
  "source": "youtube",
  "external_id": "KKvu44SwqWg",
  "published_at": "2026-12-13T12:18:26Z",
  "first_seen_at": "2026-12-14T15:42:05Z",
  "last_seen_at": "2026-12-14T21:41:50Z",
  "latest_observation_id": "01a27681…",
  "observation_count": 2
}
```

`shares` là `null` vì YouTube không cho số này. `null` là không biết, khác với 0.

## 2. Ví dụ thật

Một video YouTube về trận chung kết U-17 World Cup được cào nhiều lần. Đây là hai lần đầu, giờ Việt Nam:

| Lần cào | Lượt xem | Lượt thích |
|---|---:|---:|
| 14/12, 22:42 | 149 | 0 |
| 15/12, 04:41 | 176 | 1 |

`item_observations` có mỗi lần cào một dòng, `content_items` chỉ có một dòng cho video này. Cả database lab có 177.210 bài và 562.961 lần cào, trung bình mỗi bài 3,2 lần.

## 3. Cách chạy

![Lưu bài](images/02-store-observations.png)

- **Ô 2.** Bài không có giờ đăng thì bỏ, không lấy giờ cào thay thế. Làm vậy thì bài cũ thành bài mới và tạo trend giả.
- **Ô 3.** So giờ đăng với **giờ cào**, không so với lúc chạy, để chạy lại vẫn ra cùng kết quả.
- **Ô 5.** Mỗi lần cào có một mã riêng, nên đọc lại cùng đoạn Kafka không sinh dòng trùng.
- **Bước này xử lý năm nguồn như nhau.** Báo có ít dòng lặp hơn là nhờ scraper: từ 26/12/2026, scraper báo chỉ gửi vào Kafka bài mới hoặc bài đã sửa tiêu đề hay nội dung. Báo không có số tương tác, nên gửi lại bài y hệt không thêm được gì.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh được |
|---|---|---|
| 7 ngày | Tuổi tối đa của bài, bằng cửa sổ phân tích | Có |

## 5. Vì sao làm vậy

- **Bỏ bài cũ sớm đỡ được rất nhiều việc.** Trong bộ 66k (tháng 11/2026), 41.640 trên 65.985 bài (63%) đã quá 7 ngày ngay lần cào đầu.
- **Lưu nguyên bản từng lần cào** giữ được lịch sử tương tác, và xử lý lại được khi đổi luật làm sạch.
- **Dùng Spark** vì mỗi bài xử lý độc lập, dữ liệu lớn hơn thì chia được cho nhiều máy.

## 6. Giới hạn

- **Spark hiện chạy trên một máy.** Mỗi nguồn chỉ có một phân vùng Kafka, và mọi máy cùng ghi vào một MongoDB. Thêm máy lúc này chưa nhanh hơn.
- **Chưa có số đo** cho thấy Spark nhanh hơn Python thường ở bước này.
- Bài qua 7 ngày thì lượt thích và bình luận ngừng cập nhật.

## 7. Hội đồng có thể hỏi

**Đằng nào cũng lưu vào database, sao còn cần Kafka?** Scraper cào liên tục, còn pipeline 6 giờ mới chạy một lần. Kafka đứng giữa để hai bên không phụ thuộc nhau. Scraper chỉ thả bài thô vào Kafka, bước 2 mới kiểm tra, lọc rồi cất vào database.

| | Có Kafka | Scraper ghi thẳng database |
|---|---|---|
| MongoDB ngừng | Scraper vẫn cào, bài chờ trong Kafka | Mỗi scraper phải tự giữ bài và thử lại, không thì mất |
| Luật lưu bài | Nằm một chỗ, ở bước 2 | Cả năm scraper phải theo, đổi cấu trúc bảng là sửa cả năm |
| Chốt đầu vào của run | Có sẵn offset | Phải tự làm cách đánh dấu bài nào thuộc run nào |
| Bước 2 lưu sai | Bản gốc còn 14 ngày, sửa xong đọc lại được | Không còn bản gốc |
| Dữ liệu lớn lên | Chia nhiều phân vùng cho nhiều máy cùng đọc | Mọi lượt ghi dồn vào database ngay lúc cào |

Ghi thẳng vào database ở quy mô này vẫn chạy được, nhưng phải tự làm lại những phần trên. Đổi lại, Kafka là một dịch vụ phải nuôi thêm, và đang chạy một máy nên hỏng ổ đĩa vẫn mất bài. Quyết định gốc: [ADR-0002](../../adr/0002-apache-kafka-message-broker.md).

**Dữ liệu chỉ vài chục nghìn bài, cần gì Spark?** Ở quy mô hiện tại thì chưa cần. Spark là đường mở rộng khi dữ liệu vượt quá một máy, và đúng với đề cương.

**Sao lưu nhiều dòng cho một bài?** Để biết lượt tương tác thay đổi ra sao và xử lý lại được từ dữ liệu gốc.

## Code

- [store_observations.py](../../../apps/processor/src/trend_processor/steps/store_observations.py)

---

**Tiếp theo:** [Bước 3. Đọc chữ trong ảnh](03-extract-ocr.md)
