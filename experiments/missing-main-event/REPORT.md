# Bắt bài thiếu ý chính và viết lại (27/12/2026)

**Kết luận: có.** Hỏi "đoạn tóm tắt có nói một việc lớn mà không diễn biến nào ghi không", Jev 1.16 bắt được 10/11 bài thiếu và không báo nhầm bài nào trong 58 bài còn lại, ở ngưỡng 0,70 có sẵn. Câu này hỏi chung được trong lần gọi lọc diễn biến, không thêm lần gọi. Đã đưa vào ANALYZE_TOPICS, bị báo thì viết lại tối đa 2 lần. Chạy thật cả chuỗi thì **đạt 6/7 tiêu chí**: vẫn còn 1 việc lớn bị sót mà viết lại không cứu được.

# Phần 1: Jev có nhận ra không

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

# Phần 2: chạy thật cả chuỗi viết, chấm, viết lại

10 topic của lần thử writer-v4, mỗi topic viết lại từ đầu theo đúng thứ tự cũ, một lần, bằng `run_trial.py`. Tiêu chí ghi trong [plan v0.9.25](../../docs/v0.9.25-plan.md) trước khi chạy.

| Tiêu chí | Ngưỡng | Kết quả | |
|---|---|---|---|
| Hai bộ của bước lọc, hỏi thêm câu mới | vẫn đạt | nhận định 4,3% và 1,1%; lặp ≤ 1 mỗi topic; mất 1/156 và 0/81 việc | Đạt |
| Bài lỗi thật của Đan Thy | bị báo | 0,97 | Đạt |
| Số lần viết phải viết lại | ≤ 10% | 3/58 (5,2%) | Đạt |
| Bài vẫn lỗi sau 2 lần viết lại | ≤ 1 | 0; sau khi sửa code là 1 | Đạt |
| Số mục mỗi ngày | ≤ 5 | nhiều nhất 5 | Đạt |
| Nhận định; lặp ý (đọc tay) | ≤ 5%; ≤ 1 mỗi topic | 6/167 (3,6%); nhiều nhất 1 | Đạt |
| Việc lớn bị sót (đọc tay) | 0 | 1: chung kết bóng chuyền nam ở `cd284817` | **Trượt** |

61 lần gọi model viết, 57/58 lần viết xong (một lần bị cắt cụt). Cả viết lẫn chấm tốn 467 nghìn token vào, 109 nghìn token ra. Đủ 5 đề xuất ở 57/57 lần, topic `f27694b6` lần này có mục nói việc qua đời.

## Lỗ hổng tìm thấy

Ở `cd284817`, Jev báo đúng: tóm tắt nói đội vô địch bóng chuyền nam mà không diễn biến nào ghi. Bản viết lại không nhắc việc đó nữa và không có diễn biến nào, nên không bị chấm và được coi là sạch.

Đã sửa: bản viết lại được chấm theo cả tóm tắt đã bị báo, và bản không có diễn biến nào vẫn tính là thiếu. `repair_flagged.py` chạy lại ba ca từng phải viết lại, từ cùng bản đầu:

| Ca | Xác suất thiếu | Kết quả |
|---|---|---|
| `1b5d9ebc` | 0,76 → 0,09 | Viết lại một lần là đủ |
| `cd284817` | 0,91 | Hai lần viết lại đều không ghi diễn biến nào; giữ bản đầu và ghi nhận còn lỗi |
| `7b19fc0f` | 0,67 | Lần này không bị báo: sát ngưỡng nên hai lần chấm cho hai kết quả |

## Giới hạn của phần 2

- Cả chuỗi chạy trước khi sửa lỗ hổng, sau khi sửa chỉ chạy lại ba ca trên.
- Viết lại dùng đúng prompt cũ nên chỉ chữa được lỗi ngẫu nhiên. Model viết không được cho biết nó thiếu gì.
- Trên bộ 8 topic mới, Jev báo 2/34 lần viết, cùng một topic. Đọc lại thì một lần có vẻ báo nhầm, lần kia do mục quốc tang đã bị giới hạn 5 mục mỗi ngày cắt.
- Lần viết không có diễn biến mới nào thì không được chấm (4 trong 57 lần).
- Một bản tóm tắt bị model dán thừa danh sách từ khóa ở cuối. Hiện chưa có luật nào bắt lỗi này.
- Một người đọc tay, và người đọc là AI.
