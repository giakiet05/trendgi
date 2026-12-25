# Chạy một lần trên data prod

25/12/2026, chuỗi `overhaul3-prod`, Gemma 4 31B. Chạy sau khi đã khóa thuật toán, chỉ để ghi nhận, không sửa gì theo kết quả.

## Kết luận

- **Tốt nhưng chưa sạch hẳn:** 45 trend trong gần 7 ngày, khoảng ba phần tư đúng một chuyện.
- **11 trend bị lẫn chuyện khác lúc đông bài nhất**, chủ yếu là bóng đá và tin chiến sự quốc tế.
- **Chuyện vừa và nhỏ trong nước là điểm mạnh nhất:** gần như cái nào cũng sạch.
- **Một dịp có thể thành hai trend** khi topic cũ bị một topic mới rộng hơn thay chỗ (Giáng sinh).

## Thiết lập

| | |
|---|---|
| Dữ liệu | Bản sao prod, các mốc từ 08/12 05:00 tới 14/12 23:00 UTC, cách nhau 6 giờ |
| Số run | Đủ 28, không run nào lỗi |
| Số bài mỗi run | Khoảng 36.000 tới 53.000 |
| Thời gian mỗi run | Khoảng 8 tới 12 phút, phần lớn là LLM đọc bài |

**Chuỗi có một lần gián đoạn.** Run 23 bị hủy khi chạm mức tiền đã đặt, trước khi ghi topic hay trend nào. Sau đó chuỗi được mở lại bằng cách sửa trạng thái trong database lab, bỏ run bị hủy (`01a2ab9c-075f-7344-a1db-242256b697cb`) khỏi danh sách và chạy lại đúng mốc đó, tham số giữ nguyên. Khi truy vấn phải lọc theo `run_ids` của chuỗi, vì bài và cụm của run bị hủy vẫn còn.

**Cách đọc:** với mỗi trend, lấy run có nhiều bài nhất trong 24 giờ kể từ lúc mở, bốc ngẫu nhiên tối đa 14 bài và đọc phần đầu. "Lẫn" nghĩa là khoảng một nửa số bài trở lên nói chuyện khác. Không có nhãn chuẩn, một người đọc, nên đây là ước lượng. Không đo được số chuyện bị sót. ID bài đã bốc, run đỉnh và kết luận từng trend ở [overhaul3-prod-reading.json](results/overhaul3-prod-reading.json).

## Kết quả

46 trend được mở; một trend Đại hội Thể thao trùng đã được hệ thống tự gộp.

| | Số trend |
|---|---:|
| Đúng một chuyện hay một dịp có tên | 34 |
| Lẫn chuyện khác lúc đông nhất | 11 |
| Trùng, đã tự gộp | 1 |

**Ví dụ sạch:** xét xử Shark Thủy, ba nữ cán bộ xã Yên Khương, bữa ăn 4,8 triệu đồng ở Phan Thiết, kết luận thanh tra Traphaco, vỉa hè Hà Nội, clip gãy chân khi chơi pickleball, Phở Thìn, Ngày của Phở, Fed họp lãi suất, chính phủ mới của Israel. Trong 6 run cuối có thêm động đất Cam Túc, sự cố Meta, Sơn Tùng ở Tomorrowland, PlayLeague và TECHFEST.

**Vụ bà nội bạo hành cháu ở Đồng Nai** từng bị loại nhầm ở [lần đo trước](REPORT-leftovers.md), lần này có trend.

### Mười một trend bị lẫn

| Trend | Lẫn với | Bước soát ở run đó |
|---|---|---|
| V.League vòng 10 | U.17, đội tuyển, bóng đá châu Âu | Theo dõi |
| UEFA Champions League | Ngoại hạng Anh, La Liga và bóng đá khác | Theo dõi |
| HLV Kim Sang Sik gia hạn hợp đồng | Bóng đá châu Âu, U.17 | Theo dõi |
| KOSMIK Live Concert | Concert của nghệ sĩ khác | Theo dõi |
| Nổ khí gas Xô Viết Nghệ Tĩnh (TP.HCM) | Vụ nổ khác ở phố Nguyễn Văn Tuyết, Hà Nội | Theo dõi |
| Mỹ và Iran ở eo biển Hormuz | Nga và Ukraine, tin quốc tế tổng hợp | Theo dõi |
| Trump điều chỉnh chính sách với Ukraine | Nhiều tin chiến sự khác nhau | Theo dõi |
| F-16 Mỹ rơi gần Hormuz | Tin quốc tế tổng hợp | Đạt |
| Jensen Huang điều trần | Tin về các tỷ phú công nghệ khác | Đạt |
| Pickleball ở Đại hội Thể thao | Clip gãy chân khi chơi pickleball | Đạt |
| Giáng sinh ở TP.HCM | Giáng sinh nơi khác, tin cuối năm | Đạt |

**Cơ chế của lỗi:** các chuyện gần nhau lúc thì tách thành cụm riêng, lúc thì dính thành một cụm lớn. Khi dính, cả cụm được nối vào một topic cũ nên số bài nhảy lên xuống. U.17 World Cup trong sáu run đầu có 78, 167, 64, 201, 43, 215 bài trong 24 giờ. Ở các run nhảy lên, bước soát đều báo "theo dõi", nhưng **"theo dõi" chỉ chặn mở trend mới, không chặn cập nhật số của trend đang mở**. Vì vậy đỉnh và trạng thái tăng giảm của các trend này không đáng tin.

## So với lần đọc 22 run đầu

Lần đọc trước có 38 trend, 29 sạch và 9 lẫn.

- **U.17 World Cup chuyển sang sạch lúc đông nhất:** đỉnh mới là run có trận chung kết, 11 trên 14 bài đúng chuyện. Các run trước đó vẫn lẫn nặng, nên topic này vẫn thuộc nhóm hay dính.
- **Champions League và Kim Sang Sik chuyển sang lẫn:** đỉnh mới rơi vào run bị dính.
- **Bảy trend mới:** sáu sạch, KOSMIK bị lẫn.

Kết luận sạch hay lẫn vì vậy phụ thuộc vào run được chọn để đọc.

## Hạn chế khác

- **Một dịp thành hai trend:** topic "Thành phố Hồ Chí Minh đón Giáng sinh" không còn bài nào từ run 23, đúng lúc "Lễ Giáng sinh 2026" ra đời với 334 bài. Bước gộp topic trùng không so hai topic này lần nào.
- **Topic lẫn lâu mới bị gỡ:** V.League bị theo dõi tám run liền (18 tới 25) rồi mới bị gỡ ở run 26. Trend của nó vẫn cập nhật số trong suốt thời gian đó.
- Topic gãy chân lẫn khoảng 50 bài về voi rừng và trâu ở một run rồi tự sạch lại. Số bài 24 giờ chỉ lẫn 8 trên 87.
- Vài tên hơi chung, ví dụ "UEFA Champions League diễn ra sôi động".
- Một lần LLM viết phân tích bị cắt vì quá dài. Mọi topic có trend vẫn có tóm tắt.

## Chi phí

Modal khoảng 13 USD cho chuỗi này, tức 0,4 tới 0,5 USD mỗi run. Hóa đơn cả acc lab trong tháng là 26,73 USD, có thể còn nhích nhẹ vì Modal cập nhật chậm. OpenAI 0.
