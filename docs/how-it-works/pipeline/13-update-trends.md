# 13. Theo dõi và kết thúc trend (`UPDATE_TRENDS`)

> **Bước 13 cập nhật mỗi trend đang mới nổi, tăng hay giảm, và đóng trend khi nó đã nguội hẳn.**

**Tóm tắt.** Mỗi run, trend đang mở được gắn một nhãn: mới nổi, đang tăng hoặc đang giảm. Trend kết thúc khi **dưới 20 bài trong 24 giờ ở 8 run liền**, tức 2 ngày.

## 1. Input, output

| | |
|---|---|
| **Input** | Các trend đang mở và bài của topic trong run |
| **Output** | Nhãn mới, đỉnh mới, hoặc kết thúc |
| **Ghi vào** | `trends`, `topic_observations` |
| **LLM** | Không |

### JSON mẫu

**Input**, trạng thái trend U-17 ở run trước và số đếm mới:

```json
{
  "before": { "trend_id": "a5fd0ce8…", "trend_status": "RISING", "low_streak": 0, "peak_posts": 169 },
  "posts_24h": 97,
  "previous_posts_24h": 109,
  "down_sources": {}
}
```

**Output**, một dòng `topic_observations`. Trạng thái mới cũng được ghi vào `trends`:

```json
{
  "run_id": "01a2b408…",
  "topic_id": "7b19fc0f…",
  "trend_id": "a5fd0ce8…",
  "trend_status": "FALLING",
  "posts_24h": 97,
  "previous_posts_24h": 109,
  "channels_24h": 74,
  "sources_24h": { "facebook": 15, "news": 9, "tiktok": 18, "youtube": 55 },
  "low_streak": 0,
  "peak_posts": 169,
  "end_reason": null
}
```

97 so với 109 là giảm 11%, quá mức 10% nên nhãn đổi sang đang giảm. Vẫn trên 20 bài nên `low_streak` là 0.

## 2. Ví dụ thật

Trend U-17 World Cup từ tứ kết tới sau chung kết, nhãn tính theo luật hiện tại:

| Giờ Việt Nam | Bài trong 24 giờ | 24 giờ liền trước | Nhãn | Số run nguội liền |
|---|---:|---:|---|---:|
| 08/12, 12:00 | 57 | 38 | Mới nổi | 0 |
| 09/12, 12:00 | 43 | 57 | Đang giảm | 0 |
| 11/12, 00:00 | 17 | 3 | Đang giảm | 5 |
| 11/12, 06:00 (sau bán kết) | 23 | 4 | Đang tăng | 0 |
| 13/12, 06:00 | 8 | 25 | Đang giảm | 4 |
| 14/12, 12:00 (sau chung kết) | 169 | 37 | Đang tăng | 0 |
| 15/12, 06:00 | 97 | 109 | Đang giảm | 0 |

Giữa tứ kết và bán kết, trend nguội 5 run liền rồi nóng lại. Vì phải đủ 8 run mới đóng nên cả giải vẫn là **một** trend, không bị cắt thành ba.

## 3. Cách chạy

![Vòng đời trend](images/13-update-trends.png)

- **Ô 3.** Dòng 11/12, 00:00 trong bảng tăng từ 3 lên 17 bài nhưng vẫn là đang giảm. Ít bài tới mức đó thì tăng giảm chỉ là nhiễu.
- **Ô 4.** Mới nổi là trend thật, đã qua đủ luật mở. Nhãn chỉ nói là chưa đủ lâu để bàn chiều hướng.

### Khi một nguồn bị sập

Hệ thống chỉ thấy bài cào được, nên nguồn sập trông giống hệt chuyện nguội.

![Khi nguồn sập](images/13-source-outage.png)

Nguồn im quá 7 ngày thì coi như đã bỏ và tính như bình thường, để trend không mở mãi.

## 4. Các con số

Đều chỉnh được trên trang cấu hình.

| Số | Ý nghĩa |
|---|---|
| 20 bài | Dưới mức này là nguội |
| 8 run | Nguội liền bao lâu thì đóng |
| 4 run | Thời gian mang nhãn mới nổi |
| 10% | Chênh ít hơn thì không đổi nhãn |
| 12 giờ, 30% | Hai dấu hiệu nguồn sập |

## 5. Vì sao làm vậy

- **Mức đóng thấp hơn hẳn mức mở** (20 so với 40), nếu không thì topic quanh mức 40 sẽ đóng mở liên tục.
- **Chọn 20 bài và 8 run** bằng cách phát lại 12 sự kiện lớn, lý tưởng là ra đúng 12 trend ([số đo](../../../experiments/hdbscan-fair-comparison/REPORT.md)):

| Đóng khi dưới | 2 run liền | 8 run liền |
|---:|---:|---:|
| **20 bài** | 12 | **12** |
| 30 bài | 18 | 14 |
| 40 bài | 20 | 17 |

- **Luật nguồn sập đáng làm.** Thử cho nguồn sập 72 giờ: không xử lý gì thì 47,2% trend kết thúc oan, có luật thì còn 0,1%. Số này đo khi còn đóng ở 2 run.

## 6. Giới hạn

- **Trend đóng chậm.** Chuyện dừng hẳn vẫn mất khoảng 2,5 ngày mới đóng.
- **Topic mất cụm ở một run thì run đó đếm 0 bài,** nên đường biểu đồ có chỗ rơi về 0 dù chuyện chưa hết.
- **20 là số tuyệt đối,** phải chỉnh cùng mức 40.

## 7. Hội đồng có thể hỏi

**Có dự đoán trend sắp tới không?** Không. Hệ thống phát hiện và theo dõi, không dự báo.

**Sao không có nhãn "ổn định"?** Đi ngang thì nhìn biểu đồ là thấy, thêm nhãn không giúp ai quyết định gì.

## Code

- [update_trends.py](../../../apps/processor/src/trend_processor/steps/update_trends.py)
- [trend_rules.py](../../../apps/processor/src/trend_processor/processing/trend_rules.py)

---

**Tiếp theo:** [Xếp hạng trend](14-ranking.md)
