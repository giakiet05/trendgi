# Kết quả: chia mảng nội dung trong topic lớn

Ngày 28/12/2026. Tiêu chí viết trước ở [README](README.md). Model: DeepSeek V4.1 Flash đề xuất mảng, Jev 1.16 xếp bài.

**Kết luận: chưa đạt theo đúng tiêu chí đã viết, cả hai lượt.** Bài khớp nhãn đầu tiên của người chấm là 83/100 rồi 79/100, mốc là 85. Tuy vậy lỗi nặng rất ít: ở lượt chấm lại chỉ 3/100 bài nằm ngoài mọi nhãn mà người chấm chấp nhận. Kiệt đã xem và cho qua ngày 28/12/2026; điểm số giữ nguyên, không chấm lại.

| Tiêu chí | Mức | Lượt 1 | Lượt 2, topic chưa xem |
|---|---|---|---|
| Bài khớp nhãn đầu tiên | Từ 85 | **83** | **79** |
| Bài khớp nhãn đầu tiên hoặc nhãn phụ (chỉ báo kèm) | Không có | 92 | 97 |
| "Khác", tính trên bài đúng chủ đề | Tối đa 20% mỗi topic | 2% tới 18% | 7/9 topic đạt ngay, 2 topic còn lại xuống 4% và 15% sau khi hỏi thêm mảng |
| Tên mảng dính giai đoạn | 0 | 0 | 0 ở lượt đề xuất đầu |

README ban đầu tính "Khác" cộng "Lạc đề". Theo cách đó thì trượt: Giáng sinh 23%, Đại hội Thể thao 39%. Lượt 2 tách "Lạc đề" ra, vì đó là lỗi gom cụm.

## Vì sao hai con số cách nhau xa

Người chấm ghi nhãn trước khi mở câu trả lời. Bài nào có thể vào hai mảng thì ghi cả hai, nhãn đầu là lựa chọn của người chấm. Trong 21 bài lệch ở lượt 2, 18 bài là loại này. Ví dụ: khách Tây ngạc nhiên vì phở vịt, xếp vào "Trải nghiệm của khách" hay "Món phở đặc biệt" đều hợp lý.

Tiêu chí không nói trước về nhãn phụ, nên không được lấy 97 làm điểm chính.

## Phần làm tốt

- **Biết khi nào không chia.** Cả 17 topic một chuyện ở lượt 2 đều không có mảng: vụ án, chuyến thăm, đợt lạnh, tin về Fed. Cách làm: hỏi trước đây là sự kiện có tên hay một sự việc, ba lượt, lấy đa số.
- **Ngoại hạng Anh ra đúng ý:** Manchester United, Arsenal, Chelsea, Manchester City, Các đội khác. Manchester United chiếm 80% số bài.

## Phần còn yếu

- **Tên mảng đổi giữa các lượt.** Tiếng hát Hà Nội có lúc chia theo dòng nhạc, có lúc theo thí sinh. Vì vậy phải khóa mảng sau lần đặt đầu tiên.
- **Có mảng quá nhỏ.** HIEUTHUHAI chỉ có 3 bài trong 336. Giao diện cần số bài tối thiểu mới hiện.
- **Mảng chồng nhau** ở vài topic, ví dụ "Dòng nhạc nhẹ" và "Bình chọn của khán giả".
- **Lượt hỏi thêm mảng kém hơn lượt đầu.** Nó ra "Bình luận về chương trình", loại tên đã cấm. Khi code phải cho qua cùng bộ lọc tên (`pick.py`).

## Phát hiện ngoài dự tính: topic cỡ vừa chứa nhiều bài lạc đề

Người chấm ghi "lạc đề" cho 41 trên 100 bài ở lượt 2. Jev cũng cho tỷ lệ cao:

| Topic | Bài xét | Lạc đề |
|---|---:|---:|
| VinFuture 2026 | 335 | 61% |
| AV Show Hà Nội 2026 | 247 | 60% |
| Tiếng hát Hà Nội 2026 | 247 | 53% |
| Festival OCOP Việt Nam 2026 | 240 | 51% |
| Vietnam iContent 2026 | 229 | 44% |
| AIC 2026 | 224 | 41% |
| Pickleball VTV Cup 2026 | 400 | 40% |
| 2 Ngày 1 Đêm Mùa 5 | 336 | 31% |
| Đại hội Thể thao toàn quốc 2026 | 1.500 | 26% |
| Giáng sinh 2026 | 1.405 | 12% |
| Ngày của Phở 2026 | 360 | 9% |
| Ngoại hạng Anh 2026/27 | 318 | 3% |

Ví dụ trong topic Tiếng hát Hà Nội có bản tin thời tiết và tin Jensen Huang bằng tiếng Tây Ban Nha. AV Show thì một phần do tên topic đã sai từ đợt 1. Đây là topic có sẵn trong backtest `v0924-prod` và prod, không phải do mảng gây ra. Chưa kiểm tra nó làm sai số bài của trend tới đâu.

## Chi phí

| | Token | USD, theo giá niêm yết |
|---|---:|---:|
| DeepSeek bản trả phí | 2,06 triệu | 0,26 |
| Jev | 1,72 triệu, cộng khoảng 0,04 triệu ở lượt hỏi thêm | 0,07 |

Xếp một bài tốn khoảng 290 token, một lần cho mỗi bài. Với 50.600 và 22.500 lượt bài của hai bộ backtest thì khoảng 21 triệu token Jev, tức 0,9 USD.

## Giới hạn

- Người chấm là Claude, cũng là người viết prompt. Nhãn chưa có ai kiểm lại.
- Ở lượt 1, người chấm đã thấy câu trả lời của Jev cho vài bài khi đọc nhóm "Khác" và "Lạc đề". Đại hội Thể thao không còn kín, vì prompt được sửa sau khi xem nó.
- Lượt 2 sạch hơn: prompt và `pick.py` khóa trước khi lấy topic, nhãn ghi trước khi mở kết quả.
- 41 bài lạc đề ở lượt 2 phần lớn dễ. Chỉ tính 59 bài đúng chủ đề thì khớp nhãn đầu là 44, khớp cả nhãn phụ là 57.
- Bài mẫu có nguyên văn nên không lưu trong repo. `results/` chỉ có mã bài, nhãn và các đề xuất.
