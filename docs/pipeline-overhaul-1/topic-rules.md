# Bộ luật của topic

Ngày 28/12/2026, đối chiếu với code v0.9.28. Bộ luật nói topic **phải** như thế nào. Luật máy đang chạy nằm ở [rules.md](rules.md).

**Hiện trạng: 3 luật đạt, 4 gần đạt, 1 đạt một phần, 2 chưa đạt.** Hai luật chưa đạt là "một chuyện một topic" và "đã gộp thì không tách lại". Phần cần làm ở [mục 4](#4-cần-làm-gì) chưa được code.

## 1. Nguyên tắc: không có ngoại lệ

Mỗi ngoại lệ là thêm một ranh giới để LLM đoán. Bài nằm sát ranh giới thì run này ra một kiểu, run sau ra kiểu khác, rồi sinh topic trùng. Vì vậy:

- Ca khó thì sửa câu chữ của luật cho đúng với mọi ca, không thêm "trừ trường hợp".
- Bỏ ngoại lệ không làm LLM hết sai. Phần còn lại do luật 7 (không chắc thì để riêng) và [mức chấp nhận](#5-mức-chấp-nhận) lo.
- Admin sửa tay không phải ngoại lệ của luật. Đó là quyền của con người đứng ngoài luật.

## 2. Mười luật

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

Tên "Ngoại hạng Anh 2026/27" đúng với khoảng 97% số bài, tên hiện tại chỉ đúng với khoảng 75%.

**Luật 6. Chỉ liên quan thì không gộp.** Chung lĩnh vực, chung người, chung nơi, hoặc chỉ là chuyện ăn theo một sự kiện thì là topic riêng.

- HLV Kim Sang-sik gia hạn hợp đồng: không diễn ra bên trong V-League.
- Giá vé Tết: ăn theo Tết, không phải một hoạt động của Tết.

**Luật 7. Không chắc thì để riêng.** Hai topic trùng thì run sau còn gộp được. Gộp nhầm thì hai chuyện lẫn vào nhau, phải có người gỡ.

### Danh tính

**Luật 8. Tên đúng từ đầu tới cuối.** Phải giữ năm, mùa hoặc lần tổ chức. Không chứa giai đoạn, kết quả hay lời nhận định.

- Đúng: "Phim Căn Nhà Không Mái Che". Sai: "Căn Nhà Không Mái Che bị chê kéo dài".
- "Manchester United rơi xuống cuối bảng" cũng sai: đội này đã thắng Nottingham Forest 2-0 và thoát nhóm xuống hạng, tin đó nằm ngay trong 318 bài của topic.

**Luật 9. Danh tính và tên đặt một lần rồi khóa.** Chỉ admin đổi được. Điểm đang nóng, ví dụ Manchester United cuối bảng, nằm ở tóm tắt và diễn biến, không nằm ở tên.

### Qua nhiều run

**Luật 10. Topic không phụ thuộc cách gom cụm.** Đã gộp thì run sau không tách lại. Nguội rồi nóng lại thì mở trend mới trên topic cũ.

## 3. Hệ thống đáp ứng tới đâu

"Đạt" nghĩa là có cơ chế và số đo chưa thấy lỗi, không có nghĩa là không bao giờ sai.

| Luật | Mức | Đang có gì | Còn thiếu gì |
|---|---|---|---|
| 1. Một chuyện cụ thể | **Đạt** | LLM phân loại từng cụm, chỉ nhận một chuyện hoặc một dịp có tên | |
| 2. Hữu hạn | Gần đạt | Câu hỏi chấm cụm đã đòi "có bắt đầu và kết thúc". Cụm giá vàng 201 bài trên prod bị loại (0,01 điểm), 0/179 topic backtest nói về giá vàng | Prompt đặt tên đang cấm lấy cả mùa V-League, Ngoại hạng Anh |
| 3. Phần lớn bài đúng chuyện | Gần đạt | Mọi run đều soát 30 bài mẫu: hơn nửa đúng thì đạt, dưới một phần ba thì gỡ | Backtest còn 8 trend lẫn chuyện, đọc chặt là 9 |
| 4. Một chuyện một topic | **Chưa** | Có so cặp rồi gộp mỗi run | Backtest prompt cũ: 81/179 topic là trùng. Với prompt mới, 51/80 cụm từng đẻ topic trùng về đúng chỗ |
| 5. Phần thuộc sự kiện lớn | Một phần | Prompt đặt tên lấy cả sự kiện, kể cả khi bài chỉ nói một phần | Bước gộp đòi chung nửa số bài, và giữ topic cũ hơn chứ không giữ topic rộng hơn. Y-Fest trên prod vẫn là bốn topic |
| 6. Chỉ liên quan thì không gộp | Gần đạt | 9/9 cặp bóng đá khác chuyện được chấm "khác nhau" 1,0 | Đã gộp nhầm "Mạo danh lập doanh nghiệp" vào "Tạm hoãn xuất cảnh vì nợ thuế". Prompt đang tính cả "hệ quả" là cùng chuyện |
| 7. Không chắc thì để riêng | **Đạt** | LLM phải chắc từ 0,7 mới nối hoặc gộp | |
| 8. Tên đúng từ đầu tới cuối | Gần đạt | Prompt mới còn 4/68 tên lỗi, giảm từ 31/68 tên dính giai đoạn của prompt cũ | Còn 3/68 nếu tính tên cả mùa V-League là đúng. Tên cũ trên prod đã khóa, không tự sửa |
| 9. Đặt một lần rồi khóa | **Đạt** | Lời gọi cập nhật không có trường tên và danh tính, nên LLM không sửa được | |
| 10. Không phụ thuộc gom cụm | **Chưa** | Nóng lại thì mở trend mới trên topic cũ | 78/81 topic trùng sinh ra từ chính topic nó bị gộp vào, 73 cái bị gộp ngay run sau |

## 4. Cần làm gì

| Việc | Phục vụ luật | Đã thử chưa |
|---|---|---|
| **A. Sửa prompt đặt tên** | 2, 5, 8 | Chưa |
| **B. Sửa luật gộp** | 4, 5 | Thử offline, đạt |
| **C. Khóa mềm** | 4, 10 | Thử offline, đạt |
| **D. Nhớ danh tính đã gộp** | 10 | Thử offline, mới có một ca thật cho thấy có ích |
| **E. Sửa câu hỏi nối, soát và gộp** | 5, 6 | Chưa |

**A. Sửa prompt đặt tên.** Bỏ dòng cấm giải kéo dài cả năm, đổi ví dụ "Trận Arsenal gặp Chelsea" thành "Ngoại hạng Anh 2024/25". Prompt còn một chỗ ghi "Ngoại lệ" cho "qua đời", "cầu hôn"; viết lại thành luật: tên nêu sự việc gốc, bỏ các bước sau nó. Qua đời chính là sự việc gốc nên không cần ngoại lệ.

**B. Sửa luật gộp.** Là một phần thì gộp luôn, không đòi chung nửa số bài. Hỏi LLM cái nào nằm trong cái nào để giữ topic rộng hơn. Hạ mức giống nhau để được đem so từ 0,85 xuống 0,70. Cho nhiều phần gộp vào một topic trong cùng run (riêng ý này chưa thử).

**C. Khóa mềm.** Cụm sắp thành topic mới mà từ nửa số bài đang thuộc một topic cũ, và LLM cho "cùng chuyện" từ 0,4, thì về topic cũ. Không trái luật 7, vì ở đây có hai bằng chứng cùng lúc: bài chung và LLM.

**D. Nhớ danh tính đã gộp.** Lúc nối cụm, cho LLM đọc thêm dòng "gồm cả CONGB Y-Fest Hà Nội 2026".

**E. Sửa câu hỏi nối, soát và gộp.** Nói rõ chỉ sự kiện có tên mới nhận phần bên trong, và chuyện ăn theo không tính là cùng chuyện. Việc B nới tay gộp nên cần E đi cùng, nếu không những ca như F-16 dễ bị gộp nhầm hơn.

Số đo của B, C, D nằm ở `experiments/merge-memory/REPORT.md`. Chấm từng cụm riêng, **chưa phát lại nối tiếp qua nhiều run**. Ngưỡng mới phải chỉnh được trên admin web.

## 5. Mức chấp nhận

Đề xuất, chưa chốt. Đạt đủ bảng thì dừng chỉnh. Gộp nhầm và nối nhầm là vạch cứng: vượt thì không đưa vào, dù các dòng khác tốt lên.

| Đo gì | Luật | Hiện tại | Mức cần |
|---|---|---:|---:|
| Cụm từng đẻ topic trùng về đúng topic | 4, 10 | 51/80 | Từ 64/80 |
| **Cặp khác chuyện bị gộp** | 6, 7 | 1/117 khi thử offline việc B (ca F-16) | Tối đa 2/117, hai giải bóng đá khác nhau: 0 |
| **Chuyện mới bị nối nhầm vào topic cũ** | 6, 7 | 3/70 | Tối đa 3/70 |
| Tên lỗi hoặc quá rộng | 8 | 4/68 | Tối đa 3/68 |
| Trend lẫn chuyện khác trong backtest | 3 | 8 tới 9 | Tối đa 9 |

Dòng cuối cần chạy lại cả chuỗi backtest, tốn tiền LLM.

## 6. Ví dụ thật

"Prod" là run 05:00 ngày 28/12/2026. "Backtest" là chuỗi `v0924-prod`, dùng prompt cũ.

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
| Mạo danh thông tin cá nhân để thành lập doanh nghiệp; Tạm hoãn xuất cảnh vì nợ thuế | Hai sự việc có liên quan. **Backtest đã gộp nhầm** | 6 |
| Giá vé Tết; Lịch nghỉ Tết của học sinh | Hai chuyện ăn theo Tết | 6 |
| F-16 Mỹ rơi gần eo biển Hormuz; Căng thẳng Mỹ - Iran | Căng thẳng không phải sự kiện có tên, nguyên nhân máy bay rơi còn đang điều tra. **LLM đang muốn gộp (0,86)** | 5, 7 |

## 7. Cái giá của bộ luật này

- **Tên mất điểm nhấn.** "Ngoại hạng Anh 2026/27" không cho biết Manchester United đang là chuyện nóng. Phải đọc tóm tắt hoặc diễn biến.
- **Nhiều chuyện nóng cùng một giải chỉ ra một trend.** Hai đội cùng gây chú ý trong một tuần thì đếm chung.
- **Dịp lớn hút nhiều thứ.** Theo đúng luật 5, một chương trình làm ra để đón Tết như Táo Quân sẽ thuộc Tết, giống "Lời thề non sông" thuộc lễ kỷ niệm.
- **Chữ "bên trong" vẫn cần LLM phán đoán.** Đây là chỗ dễ dao động nhất còn lại.
