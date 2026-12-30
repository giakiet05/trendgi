# 7. Báo

> **Scraper báo đọc RSS của các tòa soạn 30 phút một lần, và chỉ gửi vào Kafka bài mới hoặc bài vừa bị sửa.**

**Tóm tắt.** Đây là nguồn dễ và ổn định nhất. Vấn đề duy nhất là RSS trả lại cùng một danh sách bài trong nhiều ngày, nên phải nhớ bài nào đã gửi.

## 1. Input, output

| | |
|---|---|
| **Input** | Danh sách báo và địa chỉ RSS |
| **Output** | Tiêu đề và đoạn tóm tắt của bài |
| **Ghi vào** | `raw-news` |
| **LLM** | Không |

### JSON mẫu

Một bài thật của Kenh14:

```json
{
  "source": "news",
  "external_id": "https://kenh14.vn/tin-vui-trong-nam-2027-voi-nguoi-dan-o-ha-noi-215261227083400875.chn",
  "content_type": "article",
  "published_at": "2026-12-27T02:00:00Z",
  "collected_at": "2026-12-27T02:31:39Z",
  "content": {
    "title": "Tin vui trong năm 2027 với người dân ở Hà Nội",
    "text": "Ngay từ những ngày đầu năm 2027, người dân và du khách tại Hà Nội sẽ được hưởng một chính sách giúp tiết kiệm chi phí."
  },
  "author": { "external_id": "kenh14.vn", "display_name": "Kenh14" },
  "metrics": null
}
```

Mã của bài là chính địa chỉ bài báo. `metrics` là `null` vì RSS không có số tương tác.

## 2. Ví dụ thật

Một bài của Tuổi Trẻ ngày 26/12/2026 được gửi hai lần, vì tòa soạn đổi tít:

| Giờ | Tiêu đề |
|---|---|
| 19:30 | Đuông dừa nguy hiểm ra sao mà nhiều địa phương miền Tây cấm nhân nuôi? |
| 21:00 | Nhiều địa phương miền Tây đồng loạt cấm nhân nuôi đuông dừa |

Hai lượt cào ở giữa cũng thấy bài này nhưng không gửi, vì chưa có gì đổi. Địa chỉ bài giữ nguyên nên pipeline vẫn tính là một bài.

## 3. Cách chạy

![Báo](images/07-news.png)

- **Ô 1.** Nhiều báo có một trang liệt kê các RSS theo chuyên mục. Đọc trang đó nên báo thêm chuyên mục thì tự có.
- **Ô 2.** Chỉ nhận HTTPS và đúng tên miền của báo, kể cả khi bị chuyển hướng. Một RSS lỗi không làm hỏng các RSS khác.
- **Ô 3.** Bài không có giờ đăng thì vẫn gửi, [bước 2 của pipeline](../pipeline/02-store-observations.md) mới bỏ.
- **Ô 4.** Dấu vân tay tính từ tiêu đề và đoạn tóm tắt. Nhãn chuyên mục đổi thì không tính là sửa.
- **Ô 5.** Kafka chưa xác nhận thì không ghi sổ, lượt sau gửi lại.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh ở đâu |
|---|---|---|
| 30 phút | Khoảng cách giữa hai lượt | Trang scraper |
| 8 | Số RSS tải cùng lúc | Trang scraper |
| 7 ngày | Tuổi tối đa của bài, cũng là thời gian giữ trong sổ | Biến môi trường |
| 10% | RSS lỗi quá mức này thì báo nguồn chập chờn | Trong code |

## 5. Vì sao làm vậy

- **Chỉ gửi bài mới** bớt 94,3% số bản ghi: phát lại 32 lượt thật, từ 105.191 xuống 5.961 ([báo cáo](../../../experiments/news-send-new-only/REPORT.md)).
- **Mạng xã hội thì vẫn gửi lại,** vì mỗi lần thấy lại có số tương tác mới. Báo không có số đó nên gửi lại là thừa.
- **Không cần hàng đợi,** vì không ai chặn RSS và mỗi lượt chỉ mất ít phút.

## 6. Giới hạn

- **Chỉ có tít và tóm tắt,** không có toàn văn. Đủ để biết bài nói chuyện gì, không đủ để phân tích sâu.
- **Không biết bài nào được đọc nhiều.**
- **Các báo đăng lại của nhau.** Một tin có thể thành nhiều bài gần giống nhau, xem [ADR-0055](../../adr/0055-news-syndication-dampening-and-keyword-review-v3.md).
- **Mất file sổ** thì lượt sau gửi lại cả 7 ngày một lần. Không sai, chỉ thừa.

## 7. Hội đồng có thể hỏi

**Báo có phải mạng xã hội đâu, sao lại lấy?** Báo cho biết chuyện gì **thật sự xảy ra**, mạng xã hội cho biết mọi người phản ứng ra sao. Một chuyện có cả hai thì đáng tin hơn. Tít báo cũng viết rõ nghĩa hơn bài mạng xã hội, giúp gom cụm.

**Sao không lấy toàn văn?** Phải mở từng bài trên từng trang, mỗi báo một kiểu trang, và vướng bản quyền nội dung. Tít và tóm tắt đã đủ để gom cụm.

## Code

- [collector.py](../../../apps/scraper/news/src/news_scraper/collector.py): tìm và tải RSS
- [ledger.py](../../../apps/scraper/news/src/news_scraper/ledger.py): sổ bài đã gửi
- [service.py](../../../apps/scraper/news/src/news_scraper/service.py): một lượt cào

---

**Tiếp theo:** [8. Từ khóa](08-keywords.md)
