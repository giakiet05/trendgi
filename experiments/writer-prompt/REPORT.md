# Thử sửa prompt viết topic: không đạt

Ngày chạy: 27/12/2026, `deepseek/deepseek-v4.1-flash:free` trên Sandbase, 0 đồng. Tiêu chí commit trước khi xem topic và gọi model (`8546966`), bảng chấm mù commit trước khi mở ánh xạ (`32bd3c1`). Cách làm: [README](README.md). Số đầy đủ và cả 80 bản viết: [results/report.json](results/report.json).

**Kết luận: không đạt, không đề nghị đưa hai ý này vào pipeline.** Trên 10 topic chưa xem, số tên hẹp không giảm: prompt cũ 3, prompt mới cũng 3, đúng ba topic đó. Không `subject` nào sai, nhưng prompt cũ cũng không sai, nên điều kiện này không chứng minh được gì.

## Kết quả

Mỗi ô là số topic trên 10. **Chỉ cột "chưa xem, lượt 1" dùng để kết luận.**

| | Chưa xem, lượt 1: cũ → mới | Chưa xem, lượt 2 | Đã dùng, lượt 1 | Đã dùng, lượt 2 |
|---|---:|---:|---:|---:|
| Tên hẹp | **3 → 3** | 4 → 1 | 0 → 0 | 1 → 0 |
| Tên quá rộng | 0 → 0 | 0 → 1 | 0 → 1 | 1 → 0 |
| `subject` sai | **0 → 0** | 0 → 0 | 1 → 1 | 0 → 0 |
| `subject` thừa chức vụ, địa chỉ | 1 → 1 | 0 → 1 | 3 → 2 | 5 → 0 |
| `matter` sai | 0 → 2 | 1 → 0 | 0 → 0 | 0 → 0 |
| `matter` hẹp | 2 → 2 | 1 → 2 | 0 → 0 | 1 → 0 |

| Điều kiện đã chốt | Kết quả |
|---|---|
| Prompt mới không có `subject` sai | Đạt (0/10) |
| Tên hẹp giảm ít nhất một nửa | **Không đạt** (3 → 3) |
| Không thêm từ 2 tên quá rộng trở lên | Không vi phạm (0 → 0) |

**Lượt 2 trông tốt hơn (4 → 1) nhưng không cứu được kết luận.** Lượt 1 đã được chọn trước làm lượt quyết định. Chỉ gọi lại y hệt, số tên hẹp đã đổi từ 3 thành 4 ở prompt cũ và từ 3 thành 1 ở prompt mới. Chênh lệch giữa hai lượt lớn ngang tác dụng muốn đo, nên 10 topic là quá ít để nói prompt mới có ích nhẹ hay không.

## Vì sao không ăn thua

- **Tên hẹp vì bài lúc đó chỉ nói về một bước.** Trương Ngọc Ánh hẹp ở cả bốn bản: phần lớn bài nói thẳng "bị truy tố", nên có vẻ model coi đó là cả chuyện. Lúc topic vừa ra đời, model chưa thấy chuyện sẽ đi tiếp thế nào.
- **Cấm địa chỉ hành chính mà model vẫn viết, và viết sai.** `subject` về xã Yên Khương có thêm "huyện Lang Chánh" ở cả prompt cũ lẫn mới, trong khi không bài nào nhắc tới huyện này.
- **Ý 1 có vẻ làm `subject` gọn hơn:** tính cả 20 topic và hai lượt, số `subject` thừa chức vụ hay địa chỉ giảm từ 9/40 xuống 4/40. Đây là số phụ, không nằm trong điều kiện đạt.
- **Lỗi "nghệ sĩ nhân dân Vũ Linh" lần trước không lặp lại**, kể cả với prompt cũ: cả bốn bản đều ghi "Vũ Linh".

## Tên cũ và tên mới, lượt 1

10 topic chưa xem, dùng để kết luận:

| # | Tên cũ | Tên mới | `subject` cũ | `subject` mới |
|---|---|---|---|---|
| 11 | JBL Fest 2026 | JBL Fest 2026 | JBL Fest 2026 | như cũ |
| 12 | Shark Thủy bị xét xử | Nguyễn Ngọc Thủy hầu tòa vụ lừa đảo tại Egroup | Nguyễn Ngọc Thủy (Shark Thủy), Công ty Egroup | Nguyễn Ngọc Thủy |
| 13 | Trương Ngọc Ánh bị truy tố (**hẹp**) | Trương Ngọc Ánh bị truy tố (**hẹp**) | Trương Ngọc Ánh | như cũ |
| 14 | Bi Max và Windy Baby tổ chức đám cưới | Đám cưới Bi Max và Windy Baby | Bi Max và Windy Baby | Bi Max |
| 15 | Phạm Hùng Cường nổ súng ở Hải Phòng | Nổ súng tại phường Lê Chân, Hải Phòng | Phạm Hùng Cường | như cũ |
| 16 | Phở Thìn Lò Đúc gây tranh cãi chuyện giá phở (**hẹp**) | Phở Thìn Lò Đúc gây tranh cãi về giá (**hẹp**) | Phở Thìn Lò Đúc | như cũ |
| 17 | Giám đốc FBI Kash Patel thăm Nga | Giám đốc FBI Kash Patel bí mật thăm Nga | Giám đốc FBI Kash Patel | như cũ |
| 18 | Kim Jong-un thăm cấp nhà nước Trung Quốc | Kim Jong-un thăm cấp nhà nước Trung Quốc | Kim Jong-un | như cũ |
| 19 | Sơn Tùng M-TP biểu diễn tại Tomorrowland Thái Lan | Sơn Tùng M-TP biểu diễn tại Tomorrowland Thailand | Sơn Tùng M-TP | như cũ |
| 20 | Tiếng hát Hà Nội 2026 bình chọn vào chung kết (**hẹp**) | Tiếng hát Hà Nội 2026 bước vào vòng chung kết (**hẹp**) | Tiếng hát Hà Nội 2026 | như cũ |

10 topic đã dùng ở [decision-models](../decision-models/REPORT.md), chỉ để tham khảo:

| # | Tên cũ | Tên mới | `subject` cũ | `subject` mới |
|---|---|---|---|---|
| 1 | Tranh chấp bữa ăn ở villa Phan Thiết | Bữa ăn 16 người 4,8 triệu đồng tại Phan Thiết gây tranh cãi | Bữa ăn của 16 người tại một villa ở Phan Thiết | Bữa ăn 16 người tại Phan Thiết |
| 2 | Tranh chấp thừa kế di sản của Vũ Linh | Vũ Linh tranh chấp di sản thừa kế | Vũ Linh | như cũ |
| 3 | Chủ tịch Quốc hội Trần Thanh Mẫn thăm chính thức Kazakhstan và Liên bang Nga | Chủ tịch Quốc hội Trần Thanh Mẫn thăm chính thức Kazakhstan và Liên bang Nga | Chủ tịch Quốc hội Trần Thanh Mẫn | như cũ |
| 4 | Trung tâm Anh ngữ AMES dừng hoạt động | Trung tâm Anh ngữ AMES đóng cửa hàng loạt | Trung tâm Anh ngữ AMES | như cũ |
| 5 | Quán Nhà Haha lên sóng | Quán Nhà Haha lên sóng | Quán Nhà Haha | như cũ |
| 6 | Tổng Bí thư, Chủ tịch nước Tô Lâm dự Hội nghị thượng đỉnh G20 | Tô Lâm dự Hội nghị thượng đỉnh G20 tại Mỹ | Tổng Bí thư, Chủ tịch nước Tô Lâm | Tô Lâm |
| 7 | TikToker Đan Thy qua đời | Đan Thy qua đời | Đan Thy | như cũ |
| 8 | Fed họp lãi suất tháng 12 | Fed họp quyết định lãi suất tháng 12 | Cục Dự trữ Liên bang Mỹ (Fed) | như cũ |
| 9 | Tinh giản biên chế giai đoạn 2027-2031 | Tinh giản biên chế và hoàn thiện vị trí việc làm (**rộng**) | Chính phủ Việt Nam | Công cuộc tinh giản biên chế và sắp xếp tổ chức bộ máy nhà nước giai đoạn 2027-2031 |
| 10 | Ba nữ cán bộ xã Yên Khương xô xát tại công sở | Ba nữ cán bộ xã Yên Khương xô xát tại công sở | UBND xã Yên Khương, huyện Lang Chánh, tỉnh Thanh Hóa (**sai**) | Ba nữ cán bộ xã Yên Khương, huyện Lang Chánh, tỉnh Thanh Hóa (**sai**) |

`matter` sai ở prompt mới, lượt 1: topic 15 ghi nghi phạm là "chủ nhà", topic 17 ghi có "các quan chức" đi cùng. Cả hai đều không có trong bài. Prompt cũ có một lỗi cùng loại ở lượt 2: topic 14 ghi đám cưới ở TP.HCM.

## Đoạn prompt đã thử

**Không đề nghị đưa vào.** Ghi lại để khỏi thử lại đúng cách này:

```diff
-- `subject`: đối tượng chính của chuyện (người, tổ chức, giải đấu, sản phẩm, địa điểm), dùng tên đầy đủ, chính thức.
+- `subject`: đối tượng chính của chuyện (người, tổ chức, giải đấu, sản phẩm, địa điểm), dùng tên đầy đủ, chính thức. Chỉ ghi tên, không kèm chức vụ, danh hiệu hay địa chỉ hành chính, trừ khi thiếu thì không biết là ai.
 - `matter`: ...
   * Viết trung tính và bền: vẫn phải đúng khi chuyện có diễn biến mới.
+  * Viết theo cả chuyện, không theo diễn biến mới nhất.
 - `name`: ...
+  * Đặt theo cả chuyện, không theo diễn biến mới nhất: "Đội A dự giải B", không phải "Đội A thắng trận mở màn giải B".
   * Không thu hẹp theo một địa điểm hay khía cạnh phụ nếu các bài trải rộng hơn.
```

## Đề nghị

1. **Giữ nguyên prompt viết cho đợt backtest.**
2. **Chống topic trùng bằng gói B**, tức so với topic cũ trước khi tạo topic mới. Theo plan, 12 trong 18 lần tạo lại chuyện cũ có danh tính gần như y hệt topic cũ, nên tên có rộng hơn cũng không cứu được.
3. **Không chỉnh câu chữ rồi thử lại trên 20 topic này**, vì giờ chúng đều đã bị xem.

## Giới hạn

- Một người chấm là Claude, cũng là bên viết tiêu chí. Chấm mù A–D, nhưng nhiều tên giống hệt nhau nên việc mù chỉ có tác dụng một phần.
- **Phở Thìn là ca sát ngưỡng:** tên về giá bỏ sót đúng 3 bài về tranh chấp thương hiệu. Nếu coi là không hẹp thì còn 2 → 2, và theo tiêu chí sẽ là "không đủ để kết luận". Cả hai cách đều không phải đạt.
- Hai ý được thử chung, chưa biết riêng ý 1 thì sao.
- Có 3/80 `subject` ghi cơ quan xử lý thay vì đối tượng chính, ví dụ "UBND phường Mũi Né" cho vụ bữa ăn ở Phan Thiết. Tiêu chí viết trước không có mục này nên không tính là sai.

## Kỹ thuật

- **Input đúng lần viết đầu thật.** Khóa cache tính lại từ 20 input đều khớp câu trả lời pipeline đã lưu. Trước khi chọn topic, tao kiểm cả 104 topic của chuỗi và đều khớp. Danh sách bài đúng chuyện ([on_story.json](on_story.json)) chốt trước khi gọi model.
- **80/80 câu trả lời** có JSON hợp lệ, không tốn token suy nghĩ, trung vị 27 giây mỗi lần.
- **Bản free hay quá tải:** 37 lần bị lỗi 503, trong đó 4 câu hỏng hết lượt gọi lại và phải chạy script lần hai.

## Dòng cho LOG.md

Thêm ngay dưới dòng `decision-models`:

```markdown
- [writer-prompt](writer-prompt/REPORT.md) (27/12/2026): thêm hai ý vào prompt viết (`subject` chỉ ghi tên; đặt tên theo cả chuyện). **Không đạt**: 10 topic chưa xem, tên hẹp 3 → 3, `subject` sai 0 → 0. Gọi lại y hệt đã lệch 1–2 tên. Giữ prompt cũ.
```
