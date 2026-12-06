# Gán lĩnh vực topic bằng câu hỏi Decisions của `topic-analysis-v9` (plan v0.9.1 mục 3.13)

> Ngày 06/12/2026. Lab đọc Mongo local, không ghi dữ liệu. Code: branch `claude/topic-domain-7439ce`, [ADR-0047](../../docs/adr/0047-topic-domain-classification.md).

## Câu hỏi

1. Một câu hỏi lựa chọn `domain` (8 nhãn, 4 quy tắc phân xử) thêm vào lượt Decisions hiện có có gán đúng lĩnh vực không?
2. Độ tin cậy model trả về có tách được ca chắc chắn và ca cần người soát không?

## Dữ liệu và cách chạy

- Bộ dữ liệu: 141 topic EVENT/GENERAL có analysis của backtest `bt-66k-v09-prompt-v7-v5`. Đây là bộ của lab đặt tên 3.17, đã bỏ 4 topic NOISE vì NOISE không gán lĩnh vực.
- **Nhãn tay:** tao gán **mù**, tức là xong nhãn rồi mới chạy LLM, theo bảng lĩnh vực và 4 quy tắc của plan. Nhãn dựa trên tên, tóm tắt và keyword của topic. 46 topic được đánh dấu **giao thoa** (cột `also` trong [labels.jsonl](labels.jsonl)), nghĩa là có lĩnh vực thứ hai cũng hợp lý. Nhãn chưa được Kiệt duyệt; danh sách cần soát ở [review-cases.md](review-cases.md).
- **LLM:** gửi đúng lượt Decisions của production v9 (`coherence`, `scope`, `domain`) trên evidence dựng lại bằng `AnalyzeTopicsStep._input` tại run phân tích gần nhất của từng topic. Không gọi lượt describe. Model và effort lấy theo config của processor local.
- **Token thực tế: 353.348 input**, output 0 theo usage của Decisions. Ước trước là 0,39M; Kiệt duyệt mức ~0,4M.
- Script: [run_domain_lab.py](run_domain_lab.py) (`dump`, `run`, `score`). Kết quả thô: [topics.jsonl](topics.jsonl), [decisions.jsonl](decisions.jsonl). Điểm: [score.json](score.json).

## Kết quả

**Accuracy 91,5% (129/141).** Không lượt nào bị từ chối (141/141 `OK`).

| Tập | n | Đúng |
|---|---|---|
| Tất cả | 141 | **91,5%** |
| Không giao thoa | 95 | 97,9% (93) |
| Giao thoa | 46 | 78,3% (36) |

### Theo lĩnh vực

| Lĩnh vực | Số nhãn | Precision | Recall |
|---|---|---|---|
| Thời sự (`NEWS`) | 46 | 0,90 | 0,94 |
| Drama | 5 | 1,00 | 0,80 |
| Kinh tế – Tài chính | 28 | 1,00 | 0,82 |
| Công nghệ | 7 | 0,86 | 0,86 |
| Giải trí | 22 | 0,96 | 1,00 |
| Thể thao | 15 | 1,00 | 0,93 |
| Đời sống – Sức khỏe | 16 | 0,76 | 1,00 |
| Khác | 2 | 1,00 | 0,50 |

### Ma trận nhầm lẫn (hàng: nhãn tay, cột: LLM; chỉ ô khác 0)

| Nhãn tay | NEWS | DRAMA | ECONOMY | TECH | ENT. | SPORTS | LIFESTYLE | OTHER |
|---|---|---|---|---|---|---|---|---|
| NEWS | **43** | | | | | | 3 | |
| DRAMA | | **4** | | | 1 | | | |
| ECONOMY | 3 | | **23** | 1 | | | 1 | |
| TECH | 1 | | | **6** | | | | |
| ENTERTAINMENT | | | | | **22** | | | |
| SPORTS | 1 | | | | | **14** | | |
| LIFESTYLE | | | | | | | **16** | |
| OTHER | | | | | | | 1 | **1** |

### Độ tin cậy

| Confidence của model | n | Đúng |
|---|---|---|
| ≥ 0,95 | 82 | 100% |
| 0,80–0,95 | 23 | 95,7% |
| 0,60–0,80 | 23 | 65,2% |
| < 0,60 | 13 | 76,9% |

Ở ngưỡng 0,8: 105 topic trên ngưỡng đúng 104 (99%), còn 36 topic dưới ngưỡng chứa 11/12 lỗi.

### 12 ca sai

| Topic | Nhãn tay → LLM | Confidence | Nhận xét |
|---|---|---|---|
| Du thuyền Villa Vie Odyssey dừng hoạt động ở Campuchia | ECONOMY → LIFESTYLE | 0,65 | giao thoa (doanh nghiệp / du lịch) |
| Bạn đọc Dân trí chung tay giúp người khó khăn | NEWS → LIFESTYLE | 0,78 | giao thoa; từ thiện là "xã hội" hay "đời sống" chưa có quy ước |
| Tin tức và câu chuyện showbiz trên kênh iHay TV | DRAMA → ENTERTAINMENT | 0,68 | cụm GENERAL trộn tin nghệ sĩ và lùm xùm |
| Elon Musk bàn sáp nhập Tesla và SpaceX | ECONOMY → TECH | 0,33 | giao thoa |
| Bộ Nội vụ yêu cầu báo cáo lương, thưởng Tết 2027 | ECONOMY → NEWS | 0,66 | chính sách hay kinh tế |
| Thông báo tạm ngưng hoạt động của quán và cửa hàng | OTHER → LIFESTYLE | 0,84 | cụm rời rạc gần NOISE |
| Tấn công mạng vào hệ thống tủ lạnh siêu thị châu Âu | TECH → NEWS | 0,73 | giao thoa |
| Giá điện và bảo đảm cung ứng điện tại Việt Nam | ECONOMY → NEWS | 0,65 | giá cả hay chính sách |
| Karl Bushby hoàn thành hành trình đi bộ vòng quanh thế giới | NEWS → LIFESTYLE | 0,69 | giao thoa; LLM hợp lý hơn nhãn tay |
| Chính sách thuế mới và nghĩa vụ nộp thuế năm 2026 | ECONOMY → NEWS | 0,71 | chính sách hay kinh tế |
| Các dự án sân vận động lớn tại Việt Nam | SPORTS → NEWS | 0,47 | giao thoa (hạ tầng) |
| Sân bay Long Thành chuẩn bị khai thác thương mại từ 24/12 | NEWS → LIFESTYLE | 0,27 | lỗi rõ của LLM, confidence rất thấp |

## Kết luận

- Một câu hỏi Decisions là đủ cho 3.13. Model gán đúng 98% ca rõ ràng, nên không cần thêm lượt gọi LLM riêng.
- Lỗi tập trung ở ranh giới **Kinh tế – Tài chính / Thời sự**: chính sách thuế, lương, giá điện có cơ quan nhà nước ban hành. Quy tắc 1 chỉ nói "bắt, khởi tố, xét xử, xử phạt", nên model đang mở rộng "cơ quan chức năng" sang cả việc ban hành chính sách. Nếu Kiệt muốn chính sách kinh tế về ECONOMY thì thêm một câu vào instructions: "chính sách thuế, giá, lương thuộc ECONOMY". Việc này cần đổi prompt version và đo lại.
- Model hay gom nhầm sang **Đời sống – Sức khỏe** (precision 0,76) khi topic mơ hồ.
- Confidence dùng được làm tín hiệu soát: dưới 0,8 có 31% sai, trên 0,8 chỉ 1%. Bản này chưa làm gì với confidence. Nếu cần, có thể thêm hàng chờ "lĩnh vực chưa chắc" trên dashboard sau.

## Backtest xem trên dashboard

Series `bt-3d-v091-domain-sharecap-naming` (13 run, 6 giờ/run, 01/11 05:00 → 04/11 05:00 UTC) chạy trên image `local-topic-domain-b8021ec`. Mục đích là để Kiệt xem cùng lúc tên topic theo quy tắc mới (#165), trần nguồn 50% (#164) và lĩnh vực. Tham số giống `bt-66k-v09-prompt-v7-v5`, cộng `source_max_share: 0.5`, truyền bằng override của series. Config Mongo không đổi (vẫn revision 11).

- **Token: 1.556.744 input, 132.211 output.** Ước trước khoảng 0,6M, thực tế gấp 2,6 lần: 275 lượt phân tích topic so với 197 của series 3 ngày cũ, không trúng cache (prompt v9 mới), và mỗi lượt tốn khoảng 5,4k token (Decisions + describe). Con số vẫn dưới mốc 2,6M Kiệt đặt.
- **Kết quả:** 111 topic (46 EVENT, 59 GENERAL, 6 NOISE) và 13 trend. Lĩnh vực của 105 topic không phải NOISE: Thời sự 40, Kinh tế – TC 19, Giải trí 15, Đời sống – SK 13, Thể thao 9, Drama 4, Công nghệ 3, Khác 2. Không topic nào thiếu lĩnh vực.
- **Tên topic:** 8/105 tên vi phạm quy tắc máy kiểm được. Có 5 nhãn GENERAL ghép bằng "và" ("Tình yêu và hôn nhân"...), "Tin thời sự", và 2 tên chính thức chứa dấu phẩy.
- **Trần nguồn:** không cắt bài nào. Trong cửa sổ này news chỉ chiếm 42,8% document, dưới trần 50%, nên backtest này **không thể hiện được tác dụng của #164**.
- **API sửa tay** (chạy trên stack thật): đặt DRAMA, nhận 422 với mã sai, reset về null. `analysis.domain` và scope không đổi.

## Giới hạn

- Nhãn tay do một người gán và chưa được Kiệt duyệt. Ca giao thoa có thể có nhiều đáp án đúng, nên accuracy giao thoa chỉ mang tính tham khảo.
- Drama (5) và Khác (2) có quá ít mẫu, chưa kết luận được precision/recall của hai nhãn này.
- Evidence là của run phân tích cuối của backtest v7-v5, không phải dữ liệu production hiện tại.
