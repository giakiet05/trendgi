# Kết quả: câu chữ mới cho "một sự kiện lớn, một topic"

Ngày 28/12/2026. Tiêu chí viết trước ở [README](README.md). Model: DeepSeek V4.1 Flash đặt tên, Jev 1.16 chấm.

**Kết luận: đạt cả ba tiêu chí.** Phần so cặp đạt rất rõ. Phần đặt tên đạt nhưng còn dao động, và lộ một lỗi phải chặn bằng code: LLM thỉnh thoảng ghi sai năm.

| Tiêu chí | Mức | Kết quả |
|---|---|---|
| Tên lỗi trên 68 topic giữ kín | Tối đa 3 | **2** (prompt cũ: 4, chấm theo tiêu chí lần trước) |
| Cặp khác chuyện bị gộp, trên 117 cặp | Tối đa 2 | **0** (câu hỏi cũ: 1) |
| Hai giải bóng đá khác nhau bị gộp | 0 | **0** |

## 1. Đặt tên (`topic-writer-v7`)

Hai tên lỗi:

| Tên | Lỗi |
|---|---|
| Trương Ngọc Ánh bị truy tố | "Bị truy tố" là một bước của vụ án |
| AV Show Hà Nội 2026 | Sai chuyện: cụm chủ yếu nói về JBL Fest 2026 |

Ba tên ở lằn ranh, không tính là lỗi. Chấm chặt hơn thì phần này trượt, nên ghi ra đây:

- "Bitcoin lao dốc vì lo ngại AI và máy tính lượng tử": đợt bán tháo là một sự việc, nhưng tên khẳng định luôn nguyên nhân.
- "Hà Nội đào vỉa hè dồn dập cuối năm 2026": có hạn thời gian, nhưng "dồn dập" là lời nhận định.
- "Vụ án mạng tại Đồng Nai": đúng chuyện nhưng quá chung chung.

**Nửa dev kém hơn:** cùng prompt đã khóa, 6 trên 75 tên lỗi. Ví dụ "Man United khủng hoảng ở Ngoại hạng Anh 2026/27" và "Nhà thờ Đức Bà Sài Gòn lên đèn Giáng sinh 2026". Tỷ lệ lỗi thật nên hiểu là khoảng 3% tới 8%, không phải đúng 2/68.

**Tên dao động giữa các lượt.** Cùng cụm Manchester United: bản cuối ra "Ngoại hạng Anh" ở cả ba lượt trên data prod, nhưng ra "Man United khủng hoảng…" ở lượt trên backtest.

**Ghi sai năm.** Các bản nháp đều có 1 ca, như "Giáng sinh 2025" dù bài và ngày đều ghi 2026. Bản đã khóa còn 0 trên 179 topic của backtest, nhưng 1 trên 78 lượt của prod. Hậu quả nặng: "Giáng Sinh 2025" bị chấm là khác chuyện với "Giáng sinh 2026" (0,98), và câu "khác nhau" được nhớ mãi. Đúng năm thì cặp này gộp được (0,79). Dò bằng code rất dễ: năm trong tên phải có trong bài, hoặc là năm của bài mới nhất ([years.py](years.py)).

## 2. So cặp (`topic-inspector-v3`)

| | Câu hỏi thử lần trước, tên v6 | Câu hỏi v3, tên v7 |
|---|---|---|
| Cặp cùng một dịp lớn (Giáng sinh, Đại hội Thể thao) gộp được | 57/61 | **61/61** |
| Cặp lưng chừng, không bên nào tới 0,7 | 6 | **1** |
| F-16 rơi và Căng thẳng Mỹ - Iran | 0,86 "nằm trong", gộp nhầm | **0,99 khác nhau** |

- Mọi cặp giữa "Nhà thờ Đức Bà lên đèn" và "Giáng sinh 2026" đều chọn đúng Giáng sinh là bên rộng hơn.
- Cặp lưng chừng còn lại: "Bê bối của CEO Nvidia Jensen Huang" và "Jensen Huang điều trần trước Quốc hội Mỹ" (0,59). Theo luật thì nên gộp.
- **81 cặp backtest cũ đã gộp, hỏi lại:** 79 vẫn gộp. Cặp từng gộp nhầm "Mạo danh lập doanh nghiệp" với "Tạm hoãn xuất cảnh do nợ thuế" nay không gộp (0,31). Cặp kia mất vì tên sai "AV Show Hà Nội".

## 3. Nối cụm (`cluster-judge-v4`)

310 cụm, hỏi bằng câu cũ với tên cũ và câu mới với tên mới.

| Nhóm cụm | Cũ | Mới |
|---|---|---|
| 80 cụm từng nối đúng, vẫn nối đúng | 78 | **80** |
| 80 cụm từng bị loại vì không phải một chuyện, nay được cho qua | 0 | **2** |
| 80 cụm từng sinh topic trùng, nay nối đúng topic có sẵn | 49 | 47 |

- Hai cụm được cho qua: một cụm gần như toàn Champions League lẫn vài giải khác, một cụm phần lớn là vụ án mạng Đồng Nai lẫn vài vụ khác. Đều là lẫn một phần, không phải rác.
- Một cụm toàn V-League trước bị loại oan (0,55), nay được nhận (0,99).
- Câu chữ **không** chữa được topic trùng lúc sinh ra (47 so với 49). Phần đó phải trông vào khóa mềm và phần nhớ tên đã gộp, mục D và E của plan.

## 4. Luật soát từng bài (`MATTER_RULE`)

94 topic, mỗi topic 30 bài. Tỷ lệ bài đúng chuyện trung bình 62,5% xuống 61,8%, coi như không đổi. Không topic đúng nào bị gỡ oan. Topic mang tên sai "AV Show Hà Nội 2026" còn 0%, tức là bước soát tự bắt được. Topic Manchester United từ 43% lên 83%.

## 5. Ca thật trên prod

26 topic của run 05:00 ngày 28/12, mỗi topic đặt tên ba lần. Chỉ để bắt lỗi, vì luật được viết từ chính các ca này.

- Đúng ở cả ba lượt: Manchester United thành Ngoại hạng Anh (có lượt ghi "Premier League") 2026/27, "Căn Nhà Không Mái Che", "Y-Fest 2026", giá vé Tết đứng riêng, lịch nghỉ Tết đứng riêng.
- Cả sáu cặp giữa bốn topic Y-Fest đều gộp được. Y-Fest, Say Hi, No Drugs và Sao Nhập Ngũ vẫn là bốn concert khác nhau.
- "Tạm hoãn xuất cảnh do nợ thuế" vẫn có lượt dính bước ("tạm ngưng tạm hoãn").

## Giới hạn

- Người chấm là Claude, cũng là người viết prompt. Nửa `test` đã đọc ở lần thử trước nên không còn kín.
- Phần 81 cặp đã gộp, luật soát và ba lượt lặp ở prod được thêm sau khi viết tiêu chí.
- Bài mẫu của prod không kèm nguồn và ngày như pipeline thật.
- Từng cụm rời không cho thấy lỗi tích lại qua nhiều run. Việc đó để cho backtest.

## Token

Đặt tên: 4,0 triệu vào, 0,7 triệu ra. Chấm: khoảng 3,9 triệu vào.

## Chạy lại

Từ `apps/processor`: [names.sh](names.sh) đặt tên, [judge_jobs.py](judge_jobs.py) gom câu hỏi trong source, rồi [judge_run.py](judge_run.py), [merged_run.py](merged_run.py), [matter_run.py](matter_run.py) chạy trong container lab. Kết quả ở `results/`, không kèm nguyên văn bài.
