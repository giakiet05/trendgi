# 12. Mở trend (`DETECT_TRENDS`)

> **Bước 12 mở trend cho những topic đang đủ nóng trong 24 giờ qua, để tách chuyện đang nóng khỏi chuyện chỉ đang tồn tại.**

**Tóm tắt.** Topic là một chuyện, trend là khoảng thời gian chuyện đó đang nóng. Bước này mở trend cho topic có ít nhất **40 bài, từ 10 kênh và 3 nguồn trong 24 giờ**, đã được soát là đúng chuyện và không nghi trùng.

## 1. Input, output

| | |
|---|---|
| **Input** | Các topic của run chưa có trend đang mở |
| **Output** | Trend mới, hoặc lý do chưa mở |
| **Ghi vào** | `trends`, `topic_observations` (số đếm của từng run) |
| **LLM** | Không |

### JSON mẫu

**Input**, topic Đại hội Thể thao toàn quốc và số đếm trong 24 giờ:

```json
{
  "topic_id": "66415407…",
  "check": { "outcome": "KEPT" },
  "posts_24h": 46,
  "channels_24h": 22,
  "sources_24h": { "facebook": 28, "news": 10, "threads": 4, "tiktok": 3, "youtube": 1 }
}
```

**Output**, một dòng `trends`:

```json
{
  "_id": "ab8dbf19…",
  "topic_id": "66415407…",
  "status": "EMERGING",
  "started_at": "2026-12-14T23:00:00Z",
  "open_reason": "confirmed",
  "open_threshold": 40,
  "posts_24h": 46,
  "peak_posts": 46,
  "low_streak": 0
}
```

Topic không đủ nóng thì chỉ ghi lý do vào `topic_observations`. Đây là vụ xô xát ở xã Yên Khương:

```json
{
  "topic_id": "4fb094f9…",
  "posts": 279,
  "posts_24h": 2,
  "trend_id": null,
  "opening": { "opens": false, "reason": "few_posts", "threshold": 40 }
}
```

## 2. Ví dụ thật

Run 06:00 ngày 15/12/2026 có 60 topic: 32 topic đang có trend, 28 topic còn lại được xét.

| Topic | 24 giờ | Kết quả |
|---|---:|---|
| Đại hội Thể thao toàn quốc lần thứ X | 46 bài | Mở trend |
| Meta gặp sự cố dịch vụ | 64 bài | Đủ nóng nhưng đang bị theo dõi, chưa mở |
| Ba nữ cán bộ xã Yên Khương xô xát | 2 bài | Không mở, dù cả tuần có 279 bài. Chuyện đã qua |

Trong 28 topic: 25 topic thiếu bài, 1 topic chưa đạt lần soát, 1 topic bị chặn, 1 topic mở trend. Ô 3 trong hình được thêm sau lần chạy này; theo luật hiện tại, Đại hội Thể thao vừa sinh ra đã giống một topic cũ nên phải đợi thêm một run.

## 3. Cách chạy

![Mở trend](images/12-detect-trends.png)

- **Ô 1.** Đếm theo **giờ đăng bài**, không theo giờ cào, nên cào trễ không tạo ra trend giả.
- **Ô 3.** Topic vừa sinh có thể trùng một topic cũ mà bước 9 không nhận ra. Trùng tên thì [bước 11](11-analyze-topics.md#gộp-topic-trùng-tên) đã gộp rồi, còn lại là ca trùng mà tên khác nhau. Đợi một run để [bước 10](10-review-topics.md) so xong thì không có trend trùng.
- **Topic từng có trend** mà nóng lại thì mở trend mới, không mở lại trend cũ.

**Khi tắt LLM** thì không có ô 2 và ô 3. Thay vào đó tỉ trọng của topic trong 24 giờ phải gấp ít nhất 1,5 lần trung bình 3 ngày trước, để chặn chủ đề ngày nào cũng nhiều bài.

**Khi có nguồn sập,** mỗi nguồn sập giảm ngưỡng 40 đi 5 bài, thấp nhất còn 30. Xem [bước 13](13-update-trends.md#khi-một-nguồn-bị-sập).

## 4. Các con số

Đều chỉnh được trên trang cấu hình.

| Số | Ý nghĩa |
|---|---|
| 40 bài | Độ nóng tối thiểu |
| 10 kênh | Chặn một vài tài khoản đăng dồn dập |
| 3 nguồn | Chuyện phải lan qua nhiều nền tảng |

## 5. Vì sao làm vậy

- **Vì sao 40.** Topic nhỏ nhất ở lần gom chính có 100 bài mỗi 7 ngày, tức khoảng 14 bài mỗi ngày. 40 là gần gấp ba. Trên bộ 66k ([số đo](../../../experiments/hdbscan-fair-comparison/REPORT.md)):

| Ngưỡng 24 giờ | Sự kiện lớn có lúc đạt |
|---:|---:|
| **40** | 12/12 |
| 60 | 10/12 |
| 80 | 6/12 |

- **Không đòi phải tăng đột biến.** Đòi như vậy thì bỏ lỡ chuyện nóng dần nhiều ngày, vì mức nền cũng tăng theo.
- **Tách topic và trend** để chuyện nguội rồi nóng lại vẫn là một topic, chỉ khác đợt.

## 6. Giới hạn

- **40 là số tuyệt đối.** Lượng bài cào thay đổi nhiều thì phải chỉnh lại.
- **Chuyện chỉ nổ trên một hai nền tảng** sẽ mở muộn hoặc không mở.
- **Mức 10 kênh** chọn theo kinh nghiệm, chưa đo riêng.

## 7. Hội đồng có thể hỏi

**Định nghĩa trend của nhóm là gì?** Một chuyện cụ thể, đang được nhiều người nói cùng lúc trên nhiều nền tảng. Cụ thể là 40 bài, 10 kênh, 3 nguồn trong 24 giờ.

**Sao không dùng mô hình phát hiện đột biến như Kleinberg hay z-score?** Nhóm từng dùng điểm kiểu z-score so với 3 ngày trước. Cách đó hụt chuyện nóng dần và nhạy với giờ cào lệch giữa các nguồn, nên đã đổi sang ngưỡng dễ giải thích hơn.

**Có đo kết quả chưa?** Bộ 66k: 12/12 sự kiện lớn có trend, đo ở v0.9.24 ([số đo](../../../experiments/v0924-backtest/REPORT.md)). Trên dữ liệu prod ở v0.9.30: 37/37 sự kiện nên mở trend đã mở, không có trend trùng, 8 trong 49 trend bị lẫn chuyện khi đọc chặt ([số đo](../../../experiments/v0930-backtest/REPORT.md)). Cả hai bộ đều đã xem khi chỉnh luật, nên chưa phải kiểm tra độc lập.

## Code

- [detect_trends.py](../../../apps/processor/src/trend_processor/steps/detect_trends.py)
- [trend_rules.py](../../../apps/processor/src/trend_processor/processing/trend_rules.py): mọi luật mở, gắn nhãn và đóng

---

**Tiếp theo:** [Bước 13. Theo dõi và kết thúc trend](13-update-trends.md)
