# Giới hạn số bài cũ mỗi kênh khi tìm hashtag thừa

> 29/12/2026, plan v0.9.31 mục A. Dữ liệu: bản sao data prod tới 15/12 trên máy, chỉ đọc.

**Kết luận: đạt.** Đọc 500 bài gần nhất của mỗi kênh, mỗi bài một bản ghi, thì giảm 91% số bản ghi phải đọc và chỉ 0,32% văn bản bị khác. Chọn mức 500 làm mặc định.

## Câu hỏi

`BUILD_DOCUMENTS` bỏ những hashtag mà kênh gắn vào ít nhất 50% số bài. Để đếm, nó đọc lại mọi bản ghi cũ của mọi kênh có bài mới. Đếm trên một số bài gần nhất thì văn bản có khác nhiều không?

**Cổng:** giảm ít nhất 80% số bản ghi phải đọc, tối đa 1% văn bản bị khác.

## Cách đo

`measure.py` chạy lại 12 lượt gần nhất: 100.786 bài, 18.738 lần kênh xuất hiện. Cách cũ đọc 6.707.642 bản ghi, 76% là News. Có hai cách giới hạn:

- **Đọc cả bản ghi lặp:** đọc tối đa 5 bản ghi cho mỗi bài.
- **Mỗi bài một bản ghi:** chỉ mở bản ghi mới nhất của mỗi bài. Cần index chứa đủ kênh, giờ cào và ID bài.

| Số bài mỗi kênh | Đọc cả bản lặp: giảm | Văn bản khác | Mỗi bài một bản: giảm | Văn bản khác |
|---:|---:|---:|---:|---:|
| 200 | 83,5% | 2,35% | 93,5% | 1,52% |
| 300 | 80,7% | 1,14% | 92,3% | 1,00% |
| 400 | 78,8% | 0,68% | 91,5% | 0,69% |
| **500** | 77,1% | 0,33% | **91,0%** | **0,32%** |

Cách đọc cả bản lặp không có mức nào qua được cả hai cổng.

## Chạy lại bằng code thật

`replay_code.py` chạy bản đang ở prod và bản mới trên một bản sao riêng, ba lượt gần nhất.

| | Bản cũ | Bản mới |
|---|---:|---:|
| Thời gian tìm hashtag mỗi lượt | 41 tới 120 giây | 7,3 tới 7,5 giây |
| RAM cao nhất của tiến trình | 1.612 MB | 80 MB |
| Kênh có kết quả khác, trên khoảng 400 kênh có hashtag thừa | | 3 |

Tạo index mới mất 21 giây trên 683.508 bản ghi.

## Giới hạn

- Data chỉ tới 15/12, ít hơn prod. Mức giảm trên prod có thể khác, cần đo lại sau khi release.
- Đo trên máy cá nhân, nên số giây chỉ để so hai bản với nhau.
- Không chạy backtest, vì thay đổi chỉ là vài hashtag ở 0,32% văn bản.
