# 10. Soát topic (`REVIEW_TOPICS`)

**Tóm tắt.** [Bước 9](09-match-topics.md) có thể chấm sai, nên mỗi run đều soát lại. Phần A hỏi: topic này còn đúng chuyện gốc không? Phần B hỏi: hai topic này có phải là một không? LLM trả lời, code đếm và quyết định.

## 1. Vào và ra

| | |
|---|---|
| **Nhận** | Các topic có bài trong run |
| **Trả** | Topic đạt, theo dõi, bị gỡ, hoặc được gộp |
| **Ghi vào** | `topic_checks` (mỗi lần hỏi một dòng), `topics`, `trends`, `topic_assignments` |
| **LLM** | 1 lời gọi Decisions cho mỗi topic, và 1 cho mỗi cặp nghi trùng |

## 2. Ví dụ thật

Run 06:00 ngày 15/12/2026. Phần A soát 48 topic đang có, tất cả đều đạt. Phần B so 5 cặp:

| Cặp topic | Chung bài | LLM trả lời | Kết quả |
|---|---:|---|---|
| "Facebook, Messenger, Instagram và WhatsApp gặp lỗi", "Meta gặp sự cố dịch vụ" | 95% | Cùng chuyện 0,98 | Gộp |
| "Việt Nam và Hoa Kỳ ký hiệp định…", "…hoàn tất đàm phán thương mại đối ứng" | 88% | Cùng chuyện 1,00 | Gộp |
| Hai topic Nhà thờ Đức Bà thắp đèn Giáng sinh | 81% | Cùng chuyện 0,90 | Gộp |
| "Áp thấp nhiệt đới trên Biển Đông", "Siêu El Nino mạnh nhất lịch sử" | 18% | Khác chuyện 1,00 | Để riêng, không hỏi lại |
| "Jensen Huang điều trần trước Quốc hội Mỹ", "NVIDIA cắt lương CEO Jensen Huang" | 95% | Khác chuyện 0,65 | Chưa chắc, run sau hỏi lại |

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
- **Ô 3.** "Một phần" là chuyện con trong chuyện lớn, như môn bóng chuyền trong Đại hội Thể thao. Chỉ gộp khi hai bên đã dùng chung từ nửa số bài.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh được |
|---|---|---|
| 30 bài | Số bài LLM đọc khi soát | Có |
| Một nửa, một phần ba | Mức đạt và mức gỡ | Không |
| 0,85 và 30% | Khi nào đem hai topic ra so | Có |
| 0,70 | LLM phải chắc từ mức này mới gộp | Có |
| 10 bài | Ít hơn thì chưa soát | Không |

## 5. Vì sao làm vậy

- **Không soát thì lỗi sống mãi.** Trước khi có bước này, topic "Harry Kane đoạt Quả bóng Vàng" chỉ có 94 trên 657 bài đúng chuyện mà vẫn giữ trend tới hết chuỗi thử.
- **Gỡ ở mức một phần ba, không phải một nửa.** Gỡ ở một nửa thì mất oan vài chuyện thật đang lẫn trong cụm rộng, như vụ Binance bị hack.
- **Có đáp án "một phần"** vì chỉ hỏi "cùng hay khác" thì gộp nhầm 3 trên 69 cặp, thêm đáp án này thì còn 0.
- **Không xóa dữ liệu.** Gỡ hay gộp đều khôi phục được trên admin, và máy không đụng vào topic người dùng đã sửa tay.

## 6. Giới hạn

- LLM sai mà rất tự tin thì bước này cũng sai theo.
- Backtest cuối gộp 81 lần cho 179 topic. Topic trùng còn nhiều, chỉ là được dọn sau ([số đo](../../../experiments/v0924-backtest/REPORT.md)).
- Có lúc gộp quá rộng: "Bóng chuyền tại Đại hội" nuốt cả tin chung của Đại hội, nên tên hẹp hơn nội dung. Từ v0.9.28, prompt đặt tên theo cả sự kiện ngay từ đầu để tránh ca này.
- Tắt LLM thì cả bước bị bỏ qua.

## 7. Hội đồng có thể hỏi

**Dùng LLM kiểm tra LLM thì có ý nghĩa gì?** Hai lần hỏi khác nhau: bước 9 hỏi về cả cụm, bước này hỏi từng bài so với danh tính đã khóa. Mẫu bài cũng khác, và mỗi run hỏi lại một lần.

**Gộp nhầm thì sửa sao?** Người quản trị bấm khôi phục, bài và trend trở về topic cũ, và máy không gộp lại nữa.

## Code

- [review_topics.py](../../../apps/processor/src/trend_processor/steps/review_topics.py)
- [review_rules.py](../../../apps/processor/src/trend_processor/processing/review_rules.py): luật đạt, gỡ, gộp
- [topic_pairs.py](../../../apps/processor/src/trend_processor/steps/topic_pairs.py): tìm và so cặp
