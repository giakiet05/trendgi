# Bộ luật của topic

Ngày 28/12/2026, đối chiếu với code v0.9.30. Bộ luật nói topic **phải** như thế nào. Luật máy đang chạy nằm ở [rules.md](rules.md).

**Hiện trạng: 4 luật đạt, 7 gần đạt.** Lần đối chiếu trước, ở v0.9.28, còn 2 luật chưa đạt là "một chuyện một topic" và "đã gộp thì không tách lại". Những việc đã làm từ đó nằm ở [mục 4](#4-đã-làm-gì-để-đạt).

## 1. Nguyên tắc: không có ngoại lệ

Mỗi ngoại lệ là thêm một ranh giới để LLM đoán. Bài nằm sát ranh giới thì run này ra một kiểu, run sau ra kiểu khác, rồi sinh topic trùng. Vì vậy:

- Ca khó thì sửa câu chữ của luật cho đúng với mọi ca, không thêm "trừ trường hợp".
- Bỏ ngoại lệ không làm LLM hết sai. Phần còn lại do luật 7 (không chắc thì để riêng) và [mức chấp nhận](#5-mức-chấp-nhận) lo.
- Admin sửa tay không phải ngoại lệ của luật. Đó là quyền của con người đứng ngoài luật.

## 2. Mười một luật

### Thế nào là một topic

**Luật 1. Topic là một chuyện cụ thể:** một sự kiện có tên, hoặc một sự việc đã xảy ra. Rộng hay hẹp đều được.

- Là topic: Giáng sinh 2026, V-League 2026/27, Nam sinh mất liên lạc khi leo núi Tà Chì Nhù.
- Không phải topic: Manchester United, Nvidia, Hà Nội, bóng đá.

**Luật 2. Topic hữu hạn.** Hỏi: *"Chuyện này bao giờ kết thúc?"* Không cần biết ngày, chỉ cần biết nó sẽ hết. Không trả lời được thì không phải topic.

| | Giáng sinh 2026 | V-League 2026/27 | Giá vàng |
|---|---|---|---|
| Bao giờ kết thúc? | Hết mùa lễ | Hết mùa giải | Không bao giờ |
| Có từng lần tách bạch? | 2025, 2026 | 2025/26, 2026/27 | Không |
| Là topic? | Có | Có | **Không** |

Một đợt biến động cụ thể của giá vàng, như "Giá vàng lao dốc tháng 12/2026", thì hữu hạn nên được. Giống như thời tiết không phải topic, còn một cơn bão thì phải.

**Luật 3. Phần lớn bài phải đúng chuyện.** Bài lạc quá nhiều thì gỡ topic, không đổi danh tính cho vừa với bài.

### Ranh giới giữa các topic

**Luật 4. Mỗi chuyện chỉ có một topic.** Diễn biến tiếp theo của một sự việc vẫn là sự việc đó.

- Jensen Huang bị điều tra, điều trần, được phục chức, bị cắt lương: một topic.

**Luật 5. Phần nằm bên trong một sự kiện có tên thì thuộc sự kiện đó.** Hỏi: *"Chuyện này có diễn ra bên trong sự kiện lớn không?"* Trận đấu, môn thi, đêm diễn, tiết mục, gian hàng, thứ hạng trong giải đều là bên trong. Lấy sự kiện có tên lớn nhất mà vẫn hữu hạn.

- "Lời thề non sông" thuộc Kỷ niệm 80 năm Ngày Toàn quốc kháng chiến.
- "Manchester United rơi xuống cuối bảng" thuộc Ngoại hạng Anh 2026/27, giống như một trận V-League thuộc V-League 2026/27.
- Không lên tới "bóng đá", vì bóng đá không hữu hạn (luật 2).

Đã đọc tiêu đề cả 318 bài của topic Manchester United trên prod để thử luật này:

| Bài nói về | Số bài |
|---|---:|
| Manchester United là chính | khoảng 240 (75%) |
| Đội khác hoặc cả giải Ngoại hạng Anh | khoảng 65 (20%) |
| Ngoài Ngoại hạng Anh (Real Madrid, Chelsea vô địch C1 2012...) | khoảng 10 (3%) |

Tên "Ngoại hạng Anh 2026/27" đúng với khoảng 97% số bài, tên cũ của topic chỉ đúng với khoảng 75%.

**Luật 6. Chỉ liên quan thì không gộp.** Chung lĩnh vực, chung người, chung nơi, hoặc chỉ là chuyện ăn theo một sự kiện thì là topic riêng.

- HLV Kim Sang-sik gia hạn hợp đồng: không diễn ra bên trong V-League.
- Giá vé Tết: ăn theo Tết, không phải một hoạt động của Tết.

**Luật 7. Không chắc thì để riêng.** Hai topic trùng thì run sau còn gộp được. Gộp nhầm thì hai chuyện lẫn vào nhau, phải có người gỡ.

### Danh tính

**Luật 8. Tên đúng từ đầu tới cuối.** Phải giữ năm, mùa hoặc lần tổ chức. Không chứa giai đoạn, kết quả hay lời nhận định.

- Đúng: "Phim Căn Nhà Không Mái Che". Sai: "Căn Nhà Không Mái Che bị chê kéo dài".
- "Manchester United rơi xuống cuối bảng" cũng sai: đội này đã thắng Nottingham Forest 2-0 và thoát nhóm xuống hạng, tin đó nằm ngay trong 318 bài của topic.

**Luật 9. Tên đặt một lần rồi khóa.** Chỉ admin đổi được. Điểm đang nóng, ví dụ Manchester United cuối bảng, nằm ở tóm tắt, diễn biến và mảng nội dung, không nằm ở tên. Mô tả cũng không được đổi sang chuyện khác, nhưng **được mở rộng** khi nó hẹp hơn tên (luật 11).

**Luật 11. Mô tả phải bao hết tên.** Máy so bài với mô tả chứ không so với tên. Mô tả hẹp hơn tên thì bài đúng tên vẫn bị coi là chuyện khác, rồi đẻ ra topic trùng.

- Tên: "Ngoại hạng Anh 2026/27". Mô tả sai: "Trận Man City gặp Chelsea ở vòng 15". Mô tả đúng: nói về cả mùa giải.
- Mô tả rộng **đúng bằng** tên, không rộng hơn, và không nêu giai đoạn.
- Chỉ mở rộng ở hai lúc: khi topic vừa được đặt tên, và khi topic vừa nhận topic khác gộp vào.

Luật này thêm sau nên mang số 11, để số của các luật cũ không đổi.

### Qua nhiều run

**Luật 10. Topic không phụ thuộc cách gom cụm.** Đã gộp thì run sau không tách lại. Nguội rồi nóng lại thì mở trend mới trên topic cũ.

## 3. Hệ thống đáp ứng tới đâu

"Đạt" nghĩa là có cơ chế và số đo chưa thấy lỗi, không có nghĩa là không bao giờ sai. Số đo lấy từ [backtest v0.9.30](../../experiments/v0930-backtest/REPORT.md), trừ chỗ ghi nguồn khác.

| Luật | Mức | Đang có gì | Còn thiếu gì |
|---|---|---|---|
| 1. Một chuyện cụ thể | **Đạt** | LLM phân loại từng cụm, chỉ nhận một chuyện hoặc một dịp có tên | |
| 2. Hữu hạn | Gần đạt | Câu hỏi chấm cụm đòi "có bắt đầu và kết thúc". Prompt đặt tên nhận cả mùa giải, cấm lấy một người, một công ty hay một lĩnh vực | Chưa đo riêng luật này |
| 3. Phần lớn bài đúng chuyện | Gần đạt | Mọi run đều soát 30 bài mẫu: hơn nửa đúng thì đạt, dưới một phần ba thì gỡ | Còn 8 trong 49 trend lẫn chuyện, đọc chặt |
| 4. Một chuyện một topic | Gần đạt | Khóa mềm, so tên ngay trong run, so cặp ở mọi run | 70/89 sự kiện có đúng một topic. 1 sự kiện còn bị chia, phần còn lại không có topic hoặc bị nuốt vào topic khác |
| 5. Phần thuộc sự kiện lớn | Gần đạt | Đặt tên theo cả sự kiện, là một phần thì gộp luôn, giữ topic rộng hơn. 61/61 cặp cùng dịp lớn gộp được ([số đo](../../experiments/one-event-one-topic/REPORT.md)) | Tên không gợi ra nhau thì phải đợi run sau |
| 6. Chỉ liên quan thì không gộp | Gần đạt | Chỉ sự kiện có tên và có thời hạn mới chứa được chuyện khác | 11 cặp khác chuyện từng ở chung một topic, mức cho phép là 10. Không cặp nào được bước gộp tên trực tiếp gây ra |
| 7. Không chắc thì để riêng | **Đạt** | LLM phải chắc từ 0,70 mới nối hoặc gộp. Khóa mềm nhận 0,40 nhưng đòi thêm nửa số bài chung | |
| 8. Tên đúng từ đầu tới cuối | Gần đạt | Còn 2/68 tên lỗi khi thử riêng. Code kiểm năm trong tên | Tên cũ trên prod đã khóa, không tự sửa |
| 9. Đặt tên một lần rồi khóa | **Đạt** | Lời gọi cập nhật không có trường tên và danh tính, nên LLM không sửa được | |
| 10. Không phụ thuộc gom cụm | Gần đạt | Khóa mềm và nhớ tên đã gộp. 64/80 cụm từng đẻ topic trùng về đúng topic ([số đo](../../experiments/one-event-matching/REPORT.md)) | 16/80 cụm còn lại chưa về đúng |
| 11. Mô tả bao hết tên | **Đạt** | Kiểm ngay khi đặt tên và sau khi gộp. 0/74 topic có mô tả hẹp hơn tên | |

## 4. Đã làm gì để đạt

| Việc | Phục vụ luật | Bản |
|---|---|---|
| **A. Sửa prompt đặt tên** | 2, 5, 8 | v0.9.29 |
| **B. Sửa luật gộp** | 4, 5 | v0.9.29 |
| **C. Khóa mềm** | 4, 10 | v0.9.29 |
| **D. Nhớ danh tính đã gộp** | 10 | v0.9.29 |
| **E. Sửa câu hỏi nối, soát và gộp** | 5, 6 | v0.9.29 |
| **F. Gộp topic trùng tên ngay trong run** | 4 | v0.9.30 |
| **G. Kiểm mô tả bao hết tên** | 4, 11 | v0.9.30 |

**A. Prompt đặt tên.** Một mùa giải là một sự kiện có tên. Tên nêu sự việc gốc, bỏ các bước sau nó. Không còn "ngoại lệ".

**B. Luật gộp.** Là một phần thì gộp luôn, không đòi chung nửa số bài. LLM trả lời cái nào nằm trong cái nào, nên giữ được topic rộng hơn. Mức giống nhau để được đem so hạ từ 0,85 xuống 0,70. Một topic nhận được nhiều phần trong một run.

**C. Khóa mềm.** Cụm sắp thành topic mới mà từ nửa số bài đang thuộc một topic cũ, và LLM cho "cùng chuyện" từ 0,40, thì về topic cũ. Không trái luật 7, vì ở đây có hai bằng chứng cùng lúc: bài chung và LLM.

**D. Nhớ danh tính đã gộp.** Lúc nối cụm, LLM đọc thêm dòng "Also covers" ghi tên các topic đã gộp vào. Đo thì chưa thấy tác dụng rõ, giữ lại vì gần như không tốn gì.

**E. Câu hỏi nối, soát và gộp.** Chỉ sự kiện có tên mới nhận phần bên trong. Chuyện ăn theo không tính là cùng chuyện. Hệ quả của một sự việc thì tính.

**F. Gộp trùng tên.** Topic mới vừa có tên là được so với tên của các topic còn cụm trong 7 ngày. Trùng nguyên tên thì gộp luôn, tên gần giống thì LLM đọc bài để xác nhận. Backtest gộp 10 topic, không lần nào sai.

**G. Kiểm mô tả.** Xem luật 11. Luồng của F và G: [topic-analysis.md](topic-analysis.md#mô-tả-bao-hết-tên).

Mọi ngưỡng của B, C, F chỉnh được trên trang cấu hình.

## 5. Mức chấp nhận

Mức đặt ra trước khi thử. Đo riêng từng phần, ngoài pipeline:

| Đo gì | Luật | Trước | Mức cần | Kết quả |
|---|---|---:|---:|---:|
| Cụm từng đẻ topic trùng về đúng topic | 4, 10 | 51/80 | Từ 64/80 | 64/80 |
| **Cặp khác chuyện bị gộp** | 6, 7 | 1/117 | Tối đa 2/117, hai giải bóng đá khác nhau: 0 | 0/117 |
| **Chuyện mới bị nối nhầm vào topic cũ** | 6, 7 | 3/70 | Tối đa 3/70 | 1/70 |
| Tên lỗi hoặc quá rộng | 8 | 4/68 | Tối đa 3/68 | 2/68 |

Trên cả chuỗi backtest, v0.9.30 đạt 6 trên 7 tiêu chí. Tiêu chí trượt là số cặp khác chuyện từng ở chung topic: 11, mức cho phép là 10. Kiệt đã xem và chấp nhận.

## 6. Ví dụ thật

"Prod" là run 05:00 ngày 28/12/2026, trước khi lên v0.9.30. "Backtest" là chuỗi `v0924-prod`. Cả hai đều dùng luật cũ, nên bảng này nói topic **phải** ra sao, không phải kết quả của bản hiện tại.

### Phải gộp

| Tên hiện tại | Gộp thành | Luật | Nguồn |
|---|---|---|---|
| Giáng sinh 2026; Ẩm thực Giáng sinh | **Giáng sinh 2026** | 5 | Prod |
| Nhà thờ Đức Bà Sài Gòn lên đèn Giáng sinh; Điểm check-in Giáng sinh tại TP.HCM; Trang trí Giáng sinh 2026 (tổng cộng 26 topic) | **Giáng sinh 2026** | 4, 5 | Backtest |
| Viettel Y-Fest 2026; Y-Fest Hà Nội 2026; CONGB Y-Fest Hà Nội 2026; Sơn Tùng M-TP biểu diễn tại Hà Nội 2026 | **Viettel Y-Fest 2026** | 5 | Prod |
| Bóng chuyền, cờ tướng, MMA, pickleball tại Đại hội Thể thao toàn quốc (tổng cộng 32 topic) | **Đại hội Thể thao toàn quốc 2026** | 4, 5 | Backtest |
| Lời thề non sông; Kỷ niệm 80 năm Ngày Toàn quốc kháng chiến (tổng cộng 10 topic) | **Kỷ niệm 80 năm Ngày Toàn quốc kháng chiến** | 4, 5 | Backtest |
| CLB Hà Nội thắng Thể Công Viettel tại V-League; LPBank V.League 1 2026/27 diễn ra | **V-League 2026/27** | 5 | Backtest |
| Manchester United rơi xuống cuối bảng Ngoại hạng Anh | **Ngoại hạng Anh 2026/27** | 5 | Prod |
| Manchester United thua Crystal Palace | **Ngoại hạng Anh 2026/27** | 5 | Backtest |
| TP-150 ra mắt tại Triển lãm Quốc phòng; Triển lãm Quốc phòng quốc tế Việt Nam 2026 | **Triển lãm Quốc phòng quốc tế Việt Nam 2026** | 5 | Backtest |
| Tô Lâm tham dự Hội nghị Thượng đỉnh G20; Tô Lâm phát biểu tại Diễn đàn Công nghệ Toàn cầu | **Hội nghị Thượng đỉnh G20 2026** | 5 | Backtest |
| Jensen Huang điều trần trước Quốc hội Mỹ; bị cắt lương xuống 1 USD; được phục chức; tin đồn về mối quan hệ | **Bê bối của CEO Nvidia Jensen Huang** | 4 | Backtest |

### Chỉ cần sửa tên (luật 8)

| Tên trên prod | Tên mong muốn |
|---|---|
| Căn Nhà Không Mái Che bị chê kéo dài | **Phim Căn Nhà Không Mái Che** |
| Chính phủ gỡ tạm hoãn xuất cảnh do nợ thuế | **Tạm hoãn xuất cảnh vì nợ thuế** |
| Giá vé máy bay Tết Đinh Mùi 2027 tăng cao | **Giá vé Tết Đinh Mùi 2027** |

Cả ba do prompt cũ đặt. Admin sửa tay được, nhưng sửa xong thì máy không gỡ và không gộp topic đó nữa.

### Không được gộp

| Các topic | Vì sao | Luật |
|---|---|---|
| V-League; U17 World Cup 2026; Ngoại hạng Anh | Ba giải khác nhau, chỉ chung môn bóng đá | 6 |
| HLV Kim Sang-sik gia hạn hợp đồng; V-League | Không diễn ra bên trong giải | 6 |
| Pickleball VTV Cup 2026; pickleball ở Đại hội Thể thao toàn quốc | Hai giải khác nhau | 6 |
| Viettel Y-Fest; Say Hi 2027 Concert; No Drugs Concert; Sao Nhập Ngũ Concert | Bốn concert khác nhau | 6 |
| Nắng nóng tháng 12 ở miền Bắc; Không khí lạnh ở miền Bắc | Hai đợt thời tiết khác nhau | 6 |
| Mạo danh thông tin cá nhân để thành lập doanh nghiệp; Tạm hoãn xuất cảnh vì nợ thuế | Hai sự việc có liên quan. Luật cũ đã gộp nhầm, câu hỏi mới thì không (0,31) | 6 |
| Giá vé Tết; Lịch nghỉ Tết của học sinh | Hai chuyện ăn theo Tết | 6 |
| F-16 Mỹ rơi gần eo biển Hormuz; Căng thẳng Mỹ - Iran | Căng thẳng không phải sự kiện có tên, nguyên nhân máy bay rơi còn đang điều tra. Câu hỏi thử ban đầu muốn gộp (0,86), câu hỏi đang chạy chấm khác nhau 0,99 | 5, 7 |

## 7. Cái giá của bộ luật này

- **Tên mất điểm nhấn.** "Ngoại hạng Anh 2026/27" không cho biết Manchester United đang là chuyện nóng. Phải đọc tóm tắt, diễn biến hoặc các mảng nội dung.
- **Nhiều chuyện nóng cùng một giải chỉ ra một trend.** Hai đội cùng gây chú ý trong một tuần thì đếm chung.
- **Dịp lớn hút nhiều thứ.** Theo đúng luật 5, một chương trình làm ra để đón Tết như Táo Quân sẽ thuộc Tết, giống "Lời thề non sông" thuộc lễ kỷ niệm.
- **Chữ "bên trong" vẫn cần LLM phán đoán.** Đây là chỗ dễ dao động nhất còn lại.
