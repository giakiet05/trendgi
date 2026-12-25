# Chạy một lần trên data prod

25/12/2026, chuỗi `overhaul3-prod`, Gemma 4 31B. Chạy sau khi đã khóa thuật toán, chỉ để ghi nhận, không sửa gì theo kết quả.

## Kết luận

- **Tốt nhưng chưa sạch hẳn:** 38 trend trong 5 ngày rưỡi, khoảng ba phần tư đúng một chuyện.
- **9 trend bị lẫn chuyện khác lúc đông bài nhất**, chủ yếu là bóng đá và tin chiến sự quốc tế.
- **Chuyện vừa và nhỏ trong nước là điểm mạnh nhất:** gần như cái nào cũng sạch.
- **Số trend phụ thuộc vào data, không phải vào luật.** Cùng luật này, bộ 66k chỉ có 15 trend trong 15 ngày.

## Thiết lập

| | |
|---|---|
| Dữ liệu | Bản sao prod, các mốc từ 08/12 05:00 tới 13/12 11:00 UTC, cách nhau 6 giờ |
| Số run | 22 run xong trên 28 dự kiến; run 23 bị hủy khi chạm mức tiền đã đặt |
| Số bài mỗi run | Khoảng 36.000 tới hơn 47.000 |
| Thời gian mỗi run | Khoảng 8 tới 10 phút, phần lớn là LLM đọc bài |

**Cách đọc:** với mỗi trend, lấy run có nhiều bài nhất trong 24 giờ, bốc ngẫu nhiên tối đa 14 bài và đọc phần đầu. "Lẫn" nghĩa là khoảng một nửa số bài trở lên nói chuyện khác. Không có nhãn chuẩn, một người đọc, nên đây là ước lượng. Không đo được số chuyện bị sót.

## Kết quả

Có 39 trend được mở; một trend Đại hội Thể thao trùng đã được hệ thống tự gộp.

| | Số trend |
|---|---:|
| Đúng một chuyện hay một dịp có tên | 29 |
| Lẫn chuyện khác lúc đông nhất | 9 |
| Trùng, đã tự gộp | 1 |

**Ví dụ sạch:** xét xử Shark Thủy, ba nữ cán bộ xã Yên Khương, bữa ăn 4,8 triệu đồng ở Phan Thiết, kết luận thanh tra Traphaco, vỉa hè Hà Nội, clip gãy chân khi chơi pickleball, Phở Thìn, Ngày của Phở, Fed tăng lãi suất, chính phủ mới của Israel.

**Vụ bà nội bạo hành cháu ở Đồng Nai** từng bị loại nhầm ở [lần đo trước](REPORT-leftovers.md), lần này có trend.

### Chín trend bị lẫn

| Trend | Lẫn với | Bước soát ở run đó |
|---|---|---|
| U.17 World Cup 2026 | Champions League và bóng đá khác | Theo dõi |
| V.League vòng 10 | U.17, đội tuyển, bóng đá châu Âu | Theo dõi |
| Nổ khí gas Xô Viết Nghệ Tĩnh (TP.HCM) | Vụ nổ khác ở phố Nguyễn Văn Tuyết, Hà Nội | Theo dõi |
| Mỹ và Iran ở eo biển Hormuz | Nga và Ukraine, tin quốc tế tổng hợp | Theo dõi |
| Trump điều chỉnh chính sách với Ukraine | Nhiều tin chiến sự khác nhau | Theo dõi |
| F-16 Mỹ rơi gần Hormuz | Tin quốc tế tổng hợp | Đạt |
| Jensen Huang điều trần | Tin về các tỷ phú công nghệ khác | Đạt |
| Pickleball ở Đại hội Thể thao | Clip gãy chân khi chơi pickleball | Đạt |
| Giáng sinh ở TP.HCM | Giáng sinh nơi khác, tin cuối năm | Đạt |

**Cơ chế của lỗi:** các chuyện gần nhau lúc thì tách thành cụm riêng, lúc thì dính thành một cụm lớn. Khi dính, cả cụm được nối vào một topic cũ nên số bài nhảy lên xuống. U.17 World Cup trong sáu run đầu có 78, 167, 64, 201, 43, 215 bài trong 24 giờ. Ở các run nhảy lên, bước soát đều báo "theo dõi", nhưng **"theo dõi" chỉ chặn mở trend mới, không chặn cập nhật số của trend đang mở**. Vì vậy đỉnh và trạng thái tăng giảm của các trend này không đáng tin.

## Hạn chế khác

- Topic gãy chân lẫn khoảng 50 bài về voi rừng và trâu ở một run rồi tự sạch lại. Số bài 24 giờ chỉ lẫn 8 trên 87.
- Vài tên hơi chung, ví dụ "UEFA Champions League diễn ra sôi động".

## Chi phí

Modal khoảng 10 USD cho chuỗi này, tức 0,4 tới 0,5 USD mỗi run. Cả acc lab đã dùng 23,78 USD trên trần 25. Gemma đã tắt, OpenAI 0.
