# Bảng nhãn cần soát

Một người đọc (mô hình ngôn ngữ, không phải người thật), chưa ai soát. Chỉ cần đọc cột "Nhãn" và gạch dòng nào sai. Sửa ở `pairs.json` hoặc `posts.json`, và phải sửa **trước** khi gọi Jev.

"Một phần": chuyện này nằm trong chuyện kia. Gộp cặp "một phần" không bị tính là gộp nhầm, nhưng được liệt kê riêng.

## 1. Những dòng khó, nên soát trước

| Topic | Topic | Nhãn | Vì sao |
|---|---|---|---|
| Đại hội Thể thao toàn quốc 2026 (cờ tướng, cờ vua) | Đại hội Thể thao toàn quốc 2026 (bóng chuyền), 3 bản | Khác | Trùng tên nhưng là hai môn. Nếu gộp cả hai vào một topic Đại hội là đúng ý mày thì đổi thành "một phần" |
| Ông Thân Nhơn cứu người (Đà Nẵng) | Nhân viên gác chắn cứu người (Nghệ An) | Khác | Hai vụ khác nơi, khác người, nhưng bài hay đi chung |
| Nhân viên gác chắn cứu người | Ông Thân Nhơn cứu người trước mũi tàu (bản thứ ba) | Không chấm | Bản thứ ba lẫn bài của cả hai vụ |
| Trump điều chỉnh chính sách với Ukraine | Trump thúc đẩy đàm phán Nga Ukraine | Một phần | Một bên là G20 và viện trợ, một bên là đàm phán |
| Thành phố Hồ Chí Minh đón Giáng sinh | Lễ Giáng sinh 2026 | Cùng | Tên rộng hẹp khác nhau, bài gần như một |
| Hoa Kỳ và Iran đối đầu tại eo biển Hormuz | Tiêm kích F-16 Mỹ rơi gần eo biển Hormuz | Một phần | Một việc trong cuộc đối đầu |
| Triển lãm Quốc phòng quốc tế Việt Nam 2026 | Máy bay TP-150 ra mắt | Một phần | Máy bay ra mắt ở triển lãm |

## 2. Cùng chuyện

| Nhóm | Số topic |
|---|---|
| Đại hội Thể thao toàn quốc 2026, nói cả đại hội | 3 |
| Đại hội Thể thao toàn quốc 2026, bóng chuyền | 4 |
| Giáng sinh ở TP.HCM, gồm Nhà thờ Đức Bà lên đèn và Lễ Giáng sinh 2026 | 6 |
| Người phụ nữ gãy chân khi chơi pickleball | 2 |
| Festival OCOP Việt Nam 2026 | 3 |
| Ông Thân Nhơn cứu người trước mũi tàu | 3 |
| Kỷ niệm 80 năm Ngày Toàn quốc kháng chiến | 3 |
| Trump, Ukraine và đàm phán hòa bình | 3 |
| Máy bay Learjet 60 rơi tại Florida (bộ 66k) | 2 |

Tám nhóm đầu là 19 topic thừa của mốc cũ: 5 đã gộp, 4 đã gỡ, 10 còn lại.

## 3. Một phần

| Topic nhỏ | Topic lớn |
|---|---|
| Pickleball; cờ; bóng chuyền; MMA tại Đại hội | Đại hội Thể thao toàn quốc 2026 |
| Lời thề non sông | Kỷ niệm 80 năm Ngày Toàn quốc kháng chiến |
| Nhà thờ Đức Bà lên đèn | Thành phố Hồ Chí Minh đón Giáng sinh |

## 4. Khác chuyện (43 cặp)

Toàn những cặp nhìn tên là thấy khác, ví dụ Bitcoin và Kim Jong Un, hai vụ án ở Đồng Nai, V.League và Champions League, Giáng sinh và Tết, giải pickleball VTV Cup và pickleball ở Đại hội. Đủ danh sách ở `pairs.json`.

## 5. Topic có run bị đọc là lẫn

Ở ít nhất một run, tối đa nửa số bài trong mẫu 30 bài đúng chuyện:

Bitcoin lao dốc vì nỗi lo lượng tử; Đại hội Thể thao toàn quốc 2026 (cờ); Đại hội Thể thao toàn quốc 2026 diễn ra (MMA); Lê Văn Luân sát hại chị dâu và cháu ruột; Nổ khí gas tại đường Xô Viết Nghệ Tĩnh; Jensen Huang điều trần; Fed họp; Kim Jong Un thăm Trung Quốc; Phạm Hùng Cường nổ súng; Thưởng Tết 2027; U.17 World Cup 2026; Lưu Thanh Ngọc bạo hành cháu nội; Bữa ăn 16 người tại Phan Thiết; Nhà máy Prva Iskra Baric bị nổ; Tranh chấp di sản cố nghệ sĩ Vũ Linh; Trump thúc đẩy đàm phán Nga Ukraine; Việt Nam và Mỹ hoàn tất đàm phán thương mại; TECHFEST Việt Nam 2026; KOSMIK Live Concert; Tô Lâm dự G20.
