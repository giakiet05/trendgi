# Thử câu chữ mới: một sự kiện lớn, một topic

Đợt 1 của v0.9.29. Viết ngày 28/12/2026, **trước khi gọi LLM**. Luật gốc: 10 luật của topic đã chốt.

**Câu hỏi:** đổi câu chữ của ba prompt (đặt tên, nối cụm, so cặp) thì LLM có theo đúng luật mới không, mà không gộp nhầm chuyện khác nhau?

## Đổi gì

| Prompt | Đổi |
|---|---|
| Đặt tên, `topic-writer-v7` | Một mùa giải là sự kiện có tên, có ngày kết thúc. Chuyện ăn theo dịp lễ đứng riêng. Bỏ chữ "Ngoại lệ" |
| Nối cụm, `cluster-judge-v4` | Một mùa của một giải là dịp có tên, bóng đá nói chung thì không. Chuyện chỉ chịu ảnh hưởng của sự kiện thì không cùng chuyện |
| So cặp, `topic-inspector-v3` | Câu hỏi có chiều: bên nào nằm trong bên nào. Chỉ sự kiện có tên mới chứa được chuyện khác |

## Data

- **Tên:** 179 topic của chuỗi backtest `v0924-prod`, đúng bộ và cách chia của [topic-identity-prompt](../topic-identity-prompt/README.md). Chỉnh câu chữ trên nửa `dev`, chấm một lần trên 68 topic của nửa `test`.
- **Cặp:** 117 cặp giống nhau từ 0,70 đã dùng ở lần thử merge-memory, hỏi lại bằng danh tính v7 và câu hỏi v3.
- **Loại cụm:** 80 cụm từng bị loại vì không phải một chuyện và 80 cụm từng nối đúng, hỏi bằng v3 và v4 để xem câu mới có thả cụm lẫn vào không.
- **Ca thật trên prod** ở mục 6 của bộ luật: chỉ để bắt lỗi, không tính là bằng chứng, vì luật được viết từ chính các ca này.

## Đạt khi

1. Tên lỗi hoặc quá rộng: tối đa 3/68. Lỗi gồm: dính giai đoạn, chỉ là một phần, quá rộng (không có ngày kết thúc), sai với bài. Tên mùa giải không còn là lỗi.
2. Cặp khác chuyện bị gộp: tối đa 2/117. Gộp khi "cùng chuyện" cộng "là một phần" từ 0,70.
3. Hai giải bóng đá khác nhau: 0 cặp bị gộp.

**Báo kèm, không có ngưỡng:** cặp cùng chuyện mà không gộp, chọn đúng bên rộng hơn không, số cụm lẫn được v4 cho qua thêm.

## Giới hạn biết trước

- Người chấm là Claude, cũng là người viết prompt. Nửa `test` đã được đọc ở lần thử trước nên không còn kín.
- Model: DeepSeek V4.1 Flash đặt tên, Jev 1.16 chấm, đúng như prod.
