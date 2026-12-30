# 10. Soát topic (`REVIEW_TOPICS`)

> **Bước 10 soát lại các topic, gỡ topic đã lạc khỏi chuyện gốc và gộp topic trùng, để lỗi của bước 9 không tích dần qua các run.**

**Tóm tắt.** [Bước 9](09-match-topics.md) có thể chấm sai, nên mỗi run đều soát lại. Phần A hỏi: topic này còn đúng chuyện gốc không? Phần B hỏi: hai topic này có phải là một không? LLM trả lời, code đếm và quyết định.

## 1. Input, output

| | |
|---|---|
| **Input** | Các topic có bài trong run |
| **Output** | Topic đạt, theo dõi, bị gỡ, hoặc được gộp |
| **Ghi vào** | `topic_checks` (mỗi lần hỏi một dòng), `topics`, `trends`, `topic_assignments` |
| **LLM** | 1 lời gọi Decisions cho mỗi topic, và 1 cho mỗi cặp nghi trùng |

### JSON mẫu

**Phần A, input:** danh tính topic và 30 bài mẫu.

```json
{
  "topic_id": "7b19fc0f…",
  "subject": "FIFA U-17 World Cup 2026",
  "matter": "Các trận đấu và kết quả ở giai đoạn loại trực tiếp của FIFA U-17 World Cup 2026…",
  "posts": ["U17 Italy đấu Tây Ban Nha: Chung kết World Cup lịch sử…", "… còn 29 bài"]
}
```

**Phần A, output:** một dòng `topic_checks`.

```json
{
  "kind": "MATTER",
  "topic_id": "7b19fc0f…",
  "signals": ["SCHEDULED"],
  "sampled": 30,
  "probabilities": { "ON_MATTER": 0.7 },
  "outcome": "KEPT"
}
```

`ON_MATTER` 0,7 là 21 trên 30 bài đúng chuyện, hơn một nửa nên topic đạt.

**Phần B, input:** hai topic nghi trùng, kèm 10 bài mỗi bên. Mẫu này từ backtest v0.9.29.

```json
{
  "first": { "topic_id": "4263d30f…", "name": "FIFA U.17 World Cup 2026" },
  "second": { "topic_id": "139e7a0b…", "name": "FIFA U17 World Cup 2026" }
}
```

**Phần B, output:**

```json
{
  "kind": "PAIR",
  "topic_id": "4263d30f…",
  "other_topic_id": "139e7a0b…",
  "similarity": 0.9982,
  "shared": 0.6108,
  "probabilities": { "SAME": 1.0, "FIRST_IN_SECOND": 0.0, "SECOND_IN_FIRST": 0.0, "DIFFERENT": 0.0 },
  "outcome": "MERGED",
  "reason": "DUPLICATE"
}
```

## 2. Ví dụ thật

Run 06:00 ngày 15/12/2026, trong backtest v0.9.24. Phần A soát 48 topic đang có, tất cả đều đạt. Phần B so 5 cặp:

| Cặp topic | Chung bài | LLM trả lời | Kết quả |
|---|---:|---|---|
| "Facebook, Messenger, Instagram và WhatsApp gặp lỗi", "Meta gặp sự cố dịch vụ" | 95% | Cùng chuyện 0,98 | Gộp |
| "Việt Nam và Hoa Kỳ ký hiệp định…", "…hoàn tất đàm phán thương mại đối ứng" | 88% | Cùng chuyện 1,00 | Gộp |
| Hai topic Nhà thờ Đức Bà thắp đèn Giáng sinh | 81% | Cùng chuyện 0,90 | Gộp |
| "Áp thấp nhiệt đới trên Biển Đông", "Siêu El Nino mạnh nhất lịch sử" | 18% | Khác chuyện 1,00 | Để riêng, không hỏi lại |
| "Jensen Huang điều trần trước Quốc hội Mỹ", "NVIDIA cắt lương CEO Jensen Huang" | 95% | Khác chuyện 0,65 | Chưa chắc, run sau hỏi lại |

Lần chạy này dùng câu hỏi cũ. Theo luật hiện tại, topic Nhà thờ Đức Bà thắp đèn là một phần của "Giáng sinh 2026", và các bước của vụ Jensen Huang là cùng một chuyện.

Topic vừa tạo "Giáng sinh 2026 trang trí rực rỡ khắp nơi" chỉ có 30% bài đúng chuyện nên bị gỡ ngay.

## 3. Cách chạy

### Phần A: topic còn đúng chuyện không

![Soát topic](images/10-review-matter.png)

- **Ô 1.** LLM trả lời từng bài một, code đếm. Bắt LLM tự đếm 30 bài thì hay đếm sai.
- **Ô 4.** Topic đang tốt được thêm một run, vì một câu trả lời lạ không nên xóa một chuyện đúng. Lần hỏi sau đọc 30 bài khác.
- **Topic vừa tạo** được soát ở cuối [bước 11](11-analyze-topics.md), sau khi có danh tính gốc để so.

### Phần B: hai topic có phải là một

![So cặp topic](images/10-review-pairs.png)

- **Ô 1.** Cần cả hai cách tìm. Hai nửa của cùng một concert có thể ít giống nhau về nghĩa nhưng lại đổi bài qua lại.
- **Ô 2.** "Nằm trong" là chuyện con trong sự kiện lớn, như môn bóng chuyền trong Đại hội Thể thao. Chỉ sự kiện có tên và có thời hạn mới chứa được chuyện khác.
- **Ô 3.** Là một phần thì cũng gộp, không cần chung nhiều bài. Topic rộng hơn được giữ, dù nó sinh sau. Nhờ vậy tên không hẹp hơn nội dung.
- **Một topic nhận được nhiều topic con trong một run.** Topic vừa nhận thêm thì chưa bị gộp tiếp vào topic khác, để run sau so lại với nội dung mới.

**Khác gì bước gộp trùng tên ở [bước 11](11-analyze-topics.md#gộp-topic-trùng-tên)?** Bước đó so **tên**, chạy ngay khi topic mới có tên. Phần B so **bài**, chạy ở run sau, nên bắt được cả ca trùng mà tên không gợi ra nhau.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh được |
|---|---|---|
| 30 bài | Số bài LLM đọc khi soát | Có |
| Một nửa, một phần ba | Mức đạt và mức gỡ | Không |
| 0,70 và 30% | Khi nào đem hai topic ra so | Có |
| 0,70 | LLM phải chắc từ mức này mới gộp | Có |
| 10 bài | Ít hơn thì chưa soát | Không |

## 5. Vì sao làm vậy

- **Không soát thì lỗi sống mãi.** Trước khi có bước này, topic "Harry Kane đoạt Quả bóng Vàng" chỉ có 94 trên 657 bài đúng chuyện mà vẫn giữ trend tới hết chuỗi thử.
- **Gỡ ở mức một phần ba, không phải một nửa.** Gỡ ở một nửa thì mất oan vài chuyện thật đang lẫn trong cụm rộng, như vụ Binance bị hack.
- **Hỏi cái nào nằm trong cái nào** để biết giữ topic rộng hơn. Trước đây luôn giữ topic cũ hơn, nên "Bóng chuyền tại Đại hội" từng nuốt cả tin chung của Đại hội.
- **Hạ mức đem so từ 0,85 xuống 0,70** để topic con gặp được topic lớn. Thử trên 117 cặp khác chuyện: không cặp nào bị gộp nhầm ([số đo](../../../experiments/one-event-one-topic/REPORT.md)).
- **Không xóa dữ liệu.** Gỡ hay gộp đều khôi phục được trên admin, và máy không đụng vào topic người dùng đã sửa tay.

## 6. Giới hạn

- LLM sai mà rất tự tin thì bước này cũng sai theo.
- Topic trùng còn phải đợi run sau giờ rất ít: 81 trên 179 topic ở backtest v0.9.24, 11 trên 89 ở v0.9.29, và 0 ở v0.9.30 vì đã gộp theo tên từ trước ([số đo](../../../experiments/v0930-backtest/REPORT.md)).
- Trend vẫn có thể lẫn chuyện: đọc chặt là 8 trên 49 trend ở backtest v0.9.30.
- Tắt LLM thì cả bước bị bỏ qua.

## 7. Hội đồng có thể hỏi

**Dùng LLM kiểm tra LLM thì có ý nghĩa gì?** Hai lần hỏi khác nhau: bước 9 hỏi về cả cụm, bước này hỏi từng bài so với danh tính đã khóa. Mẫu bài cũng khác, và mỗi run hỏi lại một lần.

**Gộp nhầm thì sửa sao?** Người quản trị bấm khôi phục, bài và trend trở về topic cũ, và máy không gộp lại nữa.

## Code

- [review_topics.py](../../../apps/processor/src/trend_processor/steps/review_topics.py)
- [review_rules.py](../../../apps/processor/src/trend_processor/processing/review_rules.py): luật đạt, gỡ, gộp
- [topic_pairs.py](../../../apps/processor/src/trend_processor/steps/topic_pairs.py): tìm và so cặp

---

**Tiếp theo:** [Bước 11. Viết nội dung topic](11-analyze-topics.md)
