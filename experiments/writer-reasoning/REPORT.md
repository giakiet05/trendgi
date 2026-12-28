# Kết quả: bật suy luận cho phần viết

Ngày 28/12/2026. Tiêu chí viết trước khi chạy, xem [README](README.md). Số đầy đủ: [results/scores.json](results/scores.json).

**Tóm tắt mảng: không đáng bật.** `none` chỉ sai 4 trên 114 bản, nên không mức nào giảm được 5 bản như tiêu chí đòi.

**Đặt tên topic mới: có dấu hiệu nên bật `low`**, nhưng mẫu 24 topic chưa đủ để khẳng định.

## Tóm tắt mảng (114 mảng, 10 topic)

| | none | low | medium |
|---|---|---|---|
| Có chi tiết sai hoặc không có trong bài | 4 | 2 | 3 |
| Không cụ thể, hoặc nhắc tới bài đăng | 6 | 7 | 8 |
| Lời gọi hỏng, thiếu mảng | 0 | 0 | 0 |
| Chưa chắc sai (không tính ở dòng đầu) | 2 | 4 | 1 |
| Chép câu bình chọn dán nhầm | 1 | 4 | 4 |

Dòng cuối tách riêng vì câu đó có thật trong bài: kênh Tiếng hát Hà Nội dán cùng một câu kêu gọi bầu cho một thí sinh vào video của mọi thí sinh. Bản tóm tắt chép đúng bài nhưng nội dung vô nghĩa. Có suy luận cũng không nhận ra.

## Tên topic mới (24 topic)

| | none | low | medium |
|---|---|---|---|
| Tên có vấn đề | 3 | 1 | 0 |

- `none` gộp hai vụ nổ khí gas ở TP.HCM và Hà Nội vào một topic. `low` và `medium` giữ đúng một vụ.
- `none` đặt tên theo cuộc thanh tra dược. Hai mức kia đặt theo Traphaco, là chuyện mà bài nói tới.
- `none` và `low` thu hẹp chuyện tạm hoãn xuất cảnh vào dịp Tết. `medium` thì không.
- Tên hiển thị của `medium` ổn, nhưng trường `subject` có hai chỗ quá chung: "Máy bay chiến đấu F-16 của Mỹ" và "Hộ kinh doanh ăn uống trên đường Xô Viết Nghệ Tĩnh".

## Chi phí

| | none | low | medium |
|---|---|---|---|
| Mảng, token ra (39 lời gọi) | 8.251 | 73.859 | 121.161 |
| Mảng, giây mỗi lời gọi (giữa) | 3,1 | 14,2 | 21,5 |
| Mảng, giây lời gọi lâu nhất | 9 | 54 | 107 |
| Tên topic, token ra (24 lời gọi) | 34.644 | 90.282 | 106.560 |
| Tên topic, giây mỗi lời gọi (giữa) | 15,6 | 39,9 | 36,0 |

Một lời gọi có suy luận dùng tới 7.731 token ra khi đặt tên và 10.048 khi tóm tắt mảng. Trần mặc định của pipeline là 4.000, nên bật mà không nới trần thì câu trả lời sẽ bị cụt.

## Nếu bật

- `llm_clients.py` hiện chỉ gửi mức suy luận khi là `none`. Mức khác không được gửi, và DeepSeek tự bật suy luận khi không nhận được gì.
- Cần mức riêng cho từng việc: `low` cho đặt tên topic, `none` cho tóm tắt mảng.
- Cần nới trần token ra cho việc đặt tên lên khoảng 12.000.

## Giới hạn

- Một người chấm, chấm mù. Với 19 mảng (20 đến 38) đọc hết bài. Với các mảng còn lại đọc hai bài gần nội dung nhất, rồi tra bài gốc ở những chỗ nghi sai, nên có thể sót lỗi.
- Tóm tắt của topic mới chỉ được dò tự động các con số, chưa đọc tay.
- Mỗi mức chạy một lần. Chênh lệch 4, 2, 3 nằm trong mức ngẫu nhiên.
- Lượt chạy mảng đầu tiên hỏng do lỗi đánh số trong `run.py`, đã sửa và chạy lại cả ba mức.
