# Đáp án mức sự kiện cho bộ prod và bản 66k v3 (28/12/2026)

Tốt để đo topic trùng, topic lẫn và gộp nhầm. Không đo được tỷ lệ bỏ sót thật. Kiệt đã duyệt [danh sách](EVENTS.md) ngày 28/12.

Không gọi LLM của pipeline, không tốn tiền Sandbase.

## Bộ prod

- Đọc tên và bài của mọi topic trong `overhaul3-prod` (104 topic) và `v0924-prod` (179 topic), gom tay theo 10 luật topic (`docs/pipeline-overhaul-1/topic-rules.md`) thành 94 sự kiện.
- Đọc thêm 229 nhóm bài mà cả hai chuỗi cùng bỏ. Đa số là quảng cáo và chuyện chung. Nhận thêm hai chuyện: phim Avengers: Doomsday và Ca Sĩ Mặt Nạ 2026.
- 7 sự kiện có dưới 30 bài chắc chắn nên bị bỏ. Còn 89 sự kiện với 21.277 bài.
- Đọc mẫu 267 bài sau khi chốt, mỗi sự kiện 3 bài: 2 bài sai rõ, khoảng 7 bài đáng ngờ. Sau đó loại thêm 54 bài bị nhận nhầm là Ngoại hạng Anh, gồm bài pickleball và U17 có sẵn cụm này trong lời mời đăng ký kênh, và bài Champions League.

### Khác với plan

- Plan định nghĩa bài chắc chắn là bài cả hai chuỗi cùng đưa vào. Đọc thử thì vẫn lẫn, vì hai chuỗi dùng chung cách gom cụm nên sai giống nhau. Vì vậy thêm điều kiện: 300 ký tự đầu của bài phải nhắc đúng sự kiện, theo từ khóa viết tay.
- Sự kiện chỉ một chuỗi thấy vẫn được giữ, lấy bài của chuỗi đó. Nếu bỏ thì mất các cặp như nắng nóng và không khí lạnh. Các sự kiện này kém chắc hơn.

### Cách tính đạt

Theo ý Kiệt ngày 28/12: không bắt mọi sự kiện nên mở trend đều phải mở. Chuỗi đạt khi ít nhất 80% số đó có trend, mốc nằm ở `meta.due_trends_min_share` trong `events.json`. Sự kiện chưa mở được liệt kê để xem. Topic trùng và gộp nhầm chấm riêng.

F-16 rơi và căng thẳng Mỹ - Iran được phép gộp hoặc tách, cách nào cũng không trừ điểm (Kiệt chốt ngày 28/12). Cặp này nằm ở `may_merge` trong `events.json`. Nếu một topic chứa cả hai thì nó được tính cho cả hai sự kiện.

### Điểm của hai chuỗi cũ

| Chỉ số | overhaul3-prod | v0924-prod |
|---|---|---|
| Sự kiện có đúng một topic | 55/89 | 65/89 |
| Sự kiện bị chia nhiều topic | 8 | 8 |
| Sự kiện bị nuốt vào topic khác | 23 | 7 |
| Sự kiện không có topic | 3 | 9 |
| Topic thừa lúc cuối chuỗi | 17 | 12 |
| Topic từng tạo cho các sự kiện này | 91 | 175 |
| Trend trùng | 2 | 18 |
| Sự kiện nên mở trend đã mở, đạt từ 80% | 32/37 (86%), đạt | 37/37 (100%), đạt |
| Cặp cấm gộp bị gộp | 28 | 12 |
| Topic trộn, không chuyện nào chiếm nửa | 10 | 0 |

- `v0924-prod` tách chuyện tốt hơn, nhưng tạo gần gấp đôi topic: 32 topic cho Đại hội Thể thao, 26 topic cho Giáng sinh.
- 37/37 của `v0924-prod` không phải thành tích: danh sách nên mở trend lấy từ những sự kiện cả hai chuỗi từng mở.
- Đối chiếu phép gán topic của máy với bản gom tay: khớp 86/104 và 172/179. Chỗ lệch là topic trộn, hoặc sự kiện đã bị bỏ khỏi đáp án.

## Bộ 66k, bản v3

Nhãn từng bài giữ nguyên. Thay đổi:

- Tên chuẩn theo luật 8.
- Bỏ số đợt nóng, thay bằng số trend mà một topic được mở. Đếm bài theo ngày thì mọi nhãn chỉ có một đợt, nên mỗi topic bắt buộc phải mở đúng một trend.
- Nhận thêm 6 chuyện có thật, và bỏ "Ngoại hạng Anh" khỏi danh sách cấm.
- BIGBANG và Halloween phải có mảng nội dung. Chuỗi cũ chạy trước khi có mảng nên mục này không chấm.

| Chuỗi | Điểm v2 | Điểm v3 | Trend sai v2 | Trend sai v3 |
|---|---|---|---|---|
| v0924-66k | 55/71 | 56/71 | 2 | 0 |
| overhaul3-regroup | 57/70 | 58/70 | 2 | 1 |

- Điểm tăng là do đáp án đổi, không phải pipeline tốt lên. Mỗi chuỗi được thêm một điểm ở hiến tạng, trước đó đòi 2 tới 3 đợt.
- 6 chuyện nhận thêm được chọn sau khi đã thấy trend của các chuỗi cũ, nên cột trend sai có lợi cho chúng.
- Chấm lại theo v2 vẫn ra đúng số cũ, nên phần sửa công cụ không làm lệch kết quả.

## Hạn chế

- Đáp án prod chỉ gồm chuyện các lần chạy cũ từng thấy, cộng hai chuyện tìm thêm. Chuyện mới của lần chạy sau được đếm riêng, không bị trừ điểm.
- Từ khóa chỉ nhìn phần đầu bài, nên bài nhắc sự kiện ở cuối sẽ bị bỏ qua.
- Một người đọc và gom (trợ lý LLM). Nhãn 66k cũng do LLM gán, 0/300 bài kiểm tra mù đã được người đọc lại.
- Hiến tạng không có mảng phải có, dù plan nêu làm ví dụ: theo cách chia mảng hiện tại, một vụ việc thì không chia mảng.

## Chạy lại

Chạy trong container processor, tại thư mục `experiments/ground-truth`:

```bash
python evaluate_events.py --set sets/benchmark-prod-v1 score v0924-prod
```
