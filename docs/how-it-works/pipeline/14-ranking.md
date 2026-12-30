# Xếp hạng trend

> **Phần xếp hạng chấm điểm các trend đang mở, để chuyện đáng chú ý nhất nằm trên đầu.**

**Tóm tắt.** Mỗi trend đang mở có một điểm từ 0 tới 100: một nửa là độ nóng hiện tại, nửa còn lại là lượt tương tác và quy mô. Server tính lúc hiển thị. Điểm chỉ để xếp thứ tự, không ảnh hưởng tới mở hay đóng trend.

## Cách tính

![Xếp hạng](images/14-ranking.png)

Mỗi phần tính bằng `ln(1 + x) / ln(1 + giá trị lớn nhất trong các trend đang mở)`.

## Ví dụ

Tính bằng công thức hiện tại trên số liệu cuối chuỗi backtest v0.9.24:

| Hạng | Trend | Bài 24 giờ | Tương tác | Bài 7 ngày | Điểm |
|---:|---|---:|---:|---:|---:|
| 1 | Triển lãm Quốc phòng quốc tế | 162 | 1.869.033 | 2.256 | 96,2 |
| 2 | Tô Lâm dự Hội nghị G20 | 226 | 224.701 | 579 | 91,3 |
| 5 | FIFA U-17 World Cup 2026 | 97 | 159.254 | 345 | 81,3 |
| 9 | Đám cưới của Bi Max và Windy Baby | 31 | 2.909.295 | 520 | 77,2 |

Đám cưới có nhiều tương tác nhất nhưng chỉ đứng thứ 9, vì hôm đó ít người nói tới.

## Vì sao làm vậy

- **Logarit** để một video triệu lượt xem không kéo cả bảng.
- **Độ nóng chiếm một nửa** vì người xem muốn biết chuyện gì đang diễn ra.
- **Thiếu số tương tác thì không coi là 0.** Báo không công bố số này.
- **Khó bị một bài làm lệch.** Bỏ bài nhiều tương tác nhất thì chỉ 3 trên 700 trường hợp nhảy quá 2 hạng. Công thức thử trước đó là 46 trên 700 nên bị loại ([số đo](../../../experiments/trend-ranking/REPORT.md)).

## Giới hạn

- Điểm chỉ so được giữa các trend cùng một lúc, không so được giữa hai ngày.
- Tỉ trọng 50, 25, 25 do nhóm chọn. Chưa có người dùng nào chấm xem thứ hạng nào hợp lý hơn.

## Hội đồng có thể hỏi

**Sao không xếp theo lượt xem?** Mỗi nền tảng đếm lượt xem một kiểu, và báo, Facebook, Threads không có số này.

**Có bị mua tương tác để lên hạng không?** Tương tác chỉ chiếm 25% và tính theo logarit, nên tăng gấp mười lần cũng chỉ thêm vài điểm. Muốn vào bảng thì trước đó phải qua luật 10 kênh và 3 nguồn.

## Code

- [ranking.go](../../../apps/server/internal/ranking/ranking.go)
- [ADR-0058](../../adr/0058-three-part-trend-ranking.md): quyết định và lý do

---

**Tiếp theo:** [Khi có thứ hỏng](15-failures.md)
