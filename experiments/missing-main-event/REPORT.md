# Model chấm có nhận ra bài thiếu ý chính không (27/12/2026)

**Kết luận: có.** Hỏi "đoạn tóm tắt có nói một việc lớn mà không diễn biến nào ghi không", Jev 1.16 bắt được 10/11 bài thiếu và không báo nhầm bài nào trong 58 bài còn lại, ở ngưỡng 0,70 có sẵn. Câu này hỏi chung được trong lần gọi lọc diễn biến, không thêm lần gọi. Chưa đưa vào pipeline.

## Cách thử

- **Bài thiếu, 11 bài:** bài thật của topic `f27694b6` ở lần thử [writer-v4](../writer-v4/REPORT.md), và 10 bài viết lại của nó đã bị xóa mục nói việc qua đời.
- **Bài còn lại, 58 bài:** 48 lần viết khác của lần thử và 10 bài viết lại để nguyên. Tám topic của bộ kiểm lọc chỉ có diễn biến, không có tóm tắt, nên chỉ hỏi được câu thứ nhất.

## Kết quả

| Câu hỏi | Bắt được | Báo nhầm |
|---|---|---|
| Không diễn biến nào nói việc trung tâm của topic | 11/11 | 4/66 |
| Tóm tắt nói một việc lớn mà không diễn biến nào ghi | 10/11 | 0/58 |

Câu thứ nhất báo nhầm cả bốn lần viết về Fed trước ngày họp: việc trung tâm lúc đó chưa xảy ra nên không thể ghi. Vì vậy chọn câu thứ hai.

## Giới hạn

- Các bài thiếu đều thuộc một topic, và 10 trong 11 bài là do xóa tay.
- 58 bài còn lại được coi là đủ ý, chưa có người đọc kiểm từng bài.
- Chỉ bắt được khi tóm tắt có nhắc việc đó. Bài sót ở cả tóm tắt lẫn diễn biến thì không bắt được.
