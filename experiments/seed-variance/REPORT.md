# Đổi seed thì cụm dao động bao nhiêu, và vì sao 6 cụm bị dính

> 27/12/2026. Bước 1 của [plan v0.9.24](../../docs/v0.9.24-plan.md#5-thứ-tự-làm). Cách đo ở [README.md](README.md), commit trước khi chạy. Không gọi LLM, không sửa pipeline.

## Kết luận

**Seed không phải lý do chính làm cụm bị dính, và chỉ đổi seed thì khoảng 90% cụm có topic ở prod vẫn còn (bộ 66k: 95%).**

| Câu hỏi | Trả lời |
|---|---|
| Đổi seed xáo trộn bao nhiêu? | Cỡ bằng việc sang run kế tiếp. Yếu nhất là cụm 100–199 bài: ở prod chỉ còn 80% |
| Biên sai số cho backtest cuối? | Riêng phần gom cụm: lệch **1/36** kỳ vọng. Cả chuỗi: lệch tới khoảng **5/70** thì chưa kết luận được |
| Vì sao 6 cụm bị dính? | 4 cụm do UMAP ép lại, 2 cụm có vector đã gần nhau sẵn. F-16 nằm sát ranh với "do seed" |
| Bỏ bài lẻ thì lần gom hai ra sao? | Cụm cũ không xáo trộn hơn mức đổi seed, nhưng ở prod có thêm cụm: khoảng 14 cụm mỗi run, trong đó 2 cụm đủ nóng |

## Câu 1: dao động do seed

**Kiểm trước:** seed 42 ra y hệt cụm đã lưu ở cả 17 run. Đã chạy đủ 170 job như README, không bỏ run hay seed nào.

### Cụm có topic còn hay mất

Lấy cụm của seed 42 rồi tìm cụm tương ứng ở 9 seed còn lại.

| | Prod, 7 run | 66k, 10 run |
|---|---:|---:|
| Số cụm có topic | 250 | 77 |
| **Còn** | **89,7%** | **95,1%** |
| Dính vào cụm lớn hơn | 7,1% | 3,9% |
| Tách | 1,2% | 1,0% |
| Tan | 2,0% | 0% |
| Thấp nhất–cao nhất giữa các seed (còn) | 88,0–91,6% | 90,9–100% |
| Còn ở cả 9 seed | 180 (72%) | 65 (84%) |
| Mốc so: cùng seed 42, sang run kế tiếp (còn) | 88,7% | 91,8% |

- **Cỡ cụm quyết định ở prod:** cụm 100–199 bài còn 80,0%, cụm 200–499 bài còn 95,0%, cụm từ 500 bài còn 97,7%. Bộ 66k không thấy khác biệt này (94–96% ở cả ba cỡ).
- **Có 19/250 cụm prod chỉ còn ở nửa số seed trở xuống.** Những cụm này có mặt hay không phần nhiều là do may rủi.
- **Seed 42 không phải seed lạ.** So mọi cặp seed trên mọi cụm, kể cả cụm không có topic: prod còn 79–82%, 66k còn 84–90%, seed 42 nằm trong khoảng đó (81,9% và 89,5%). Phép so này thêm sau, không có trong README.

### Chuyện có nhãn còn cụm riêng

Mỗi ca là một sự kiện lớn ở một run.

| Bộ 66k, 10 seed | Số ca | Có cụm riêng, thấp nhất–cao nhất | Seed 42 | Cả 10 seed cho cùng câu trả lời |
|---|---:|---:|---:|---:|
| Chỉ lần gom đầu | 69 | 53–58 | 58 | 55 (80%) |
| Cả hai lần gom | 87 | 64–70 | 69 | 68 (78%) |

Seed 42 nằm ở nhóm cao nhất của cả hai dòng, nên chuỗi gốc có thể hơi may ở số đo này. Ở 36 kỳ vọng bên dưới thì seed 42 không cao hơn seed khác.

### Biên sai số cho backtest cuối

**57/70 không chấm lại được ở đây**, vì nó cần LLM nối topic, soát topic và mở trend. Có hai số thay thế:

| Cách đo | Seed | Kết quả | Khoảng dao động |
|---|---:|---:|---|
| 36 kỳ vọng gom cụm, chỉ lần gom đầu | 10 | trung bình 29,0, độ lệch chuẩn 0,47 | 28–30 |
| 36 kỳ vọng gom cụm, cả hai lần gom | 10 | trung bình 31,4, độ lệch chuẩn 0,52 | **31–32** |
| Cả chuỗi 59 run, không LLM ([số cũ](../hdbscan-fair-comparison/REPORT.md)) | 3 | 38, 35, 39 trên 55 | **35–39**, rộng 7,3 điểm % |

Dòng thứ ba rộng hơn vì gồm cả nối topic, nơi một lần nối khác đi kéo theo nhiều run sau. Backtest cuối giống dòng này hơn.

**Cách dùng với mốc 57/70 và 11/12:**

- **Lệch tới khoảng 5 kỳ vọng thì chưa kết luận được** là do thay đổi hay do seed (4/55 quy ra 70). Đây là quy đổi thô từ 3 seed của cách nối topic cũ, **chưa gồm dao động của LLM**.
- **Biên 5/70 rất rộng, nên phải xem kỳ vọng nào rớt.** France unrest, Halloween, iPhone Duo và hiến tạng đạt số kỳ vọng như nhau ở mọi seed trong cả hai phép đo. Một trong bốn chuyện này rớt là dấu hiệu thật, dù tổng vẫn trong biên.
- **Quán nhà Haha và Shark Bình đổi kết quả theo seed ở phần gom cụm** (bầu cử giữa kỳ Mỹ cũng đổi ở 1/10 seed). Các chuyện này rớt một kỳ vọng thì đừng vội kết luận.
- **11/12 sự kiện lớn:** tính cả hai lần gom, số sự kiện từng có cụm riêng là 10–11/12 tùy seed. Lệch 1 sự kiện là trong biên.

## Câu 2: vì sao 6 cụm bị dính

"Tách được" là có một nhóm chứa từ nửa số bài của chuyện chính và từ 90% nhóm là chuyện đó. Mỗi ô ghi độ thuần / phần bài của chuyện nằm trong nhóm tốt nhất.

| Cụm | Vector gốc | Sau UMAP | Cây HDBSCAN | Seed khác tách được | Nguyên nhân theo luật |
|---|---|---|---|---:|---|
| Nổ khí gas | **93% / 58%** | 73% / 76% | 41% / 78% | 0/9 | UMAP ép lại |
| Jensen Huang | **96% / 83%** | 81% / 100% | 71% / 59% | 0/9 | UMAP ép lại |
| Pickleball | **94% / 56%** | 59% / 74% | 38% / 74% | 0/9 | UMAP ép lại |
| F-16 | **95% / 87%** | 83% / 100% | 74% / 58% | 1/9 | UMAP ép lại, seed góp phần |
| Giáng sinh TP.HCM | 81% / 59% | 65% / 74% | 40% / 75% | 0/9 | Vector đã gần nhau sẵn |
| KOSMIK | 52% / 100% | **94% / 53%** | 95% / 46% | 0/9 | Vector đã gần nhau sẵn |

**Ở cả 6 cụm, UMAP chủ yếu làm mất khoảng trống giữa các chuyện chứ không trộn lẫn chúng.** Trong 10 bài gần nhất của một bài chuyện chính, số bài cùng chuyện chỉ giảm nhẹ: từ 7,3–9,4 xuống 7,0–9,0 bài. Số bài lạ trong cụm tăng khoảng 2 tới 5 lần nhưng vẫn ít: từ 0,1–0,7 lên 0,4–1,5 bài. Cách hiểu khớp nhất: các chuyện vẫn là từng nhóm nhưng nằm sát nhau hơn, nên HDBSCAN gộp thành một cụm.

**Mức tối thiểu 100 bài không phải lý do.** Hạ xuống 60, 40 hay 20 bài trên cùng kết quả UMAP cũng không cụm nào trong 5 cụm của lần gom đầu đạt 90%. Có cụm thuần lên rõ: nổ khí gas từ 41% lên 83% ở mức 40.

### Hai cụm phải đọc kỹ hơn nhãn

- **F-16 nằm sát ranh.** 7/9 seed khác cho cụm thuần 86–90% và chứa hơn nửa số bài của chuyện; seed 42 chỉ được 74%. Nếu đặt ngưỡng 86% thay vì 90% thì kết luận sẽ là **do seed**. Tao giữ ngưỡng đã ghi trước, nhưng nên hiểu là ở cụm này seed 42 khá xui.
- **KOSMIK không khớp gọn vào luật.** Luật dừng ở bước vector, nhưng UMAP lại tách ra được. HDBSCAN có một nhánh 57 bài, thuần 95%, chỉ thiếu chút là đủ nửa số bài của chuyện, rồi chọn cụm cha 168 bài. Vì vậy việc chọn cụm cha cũng góp phần. Ở các seed khác, cụm tốt nhất thuần nhất cũng chỉ 75%.

**5 trend lẫn còn lại không phải do gom cụm:** V.League, Kim Sang Sik, Trump–Ukraine và Champions League lẫn vì bài lẻ, Mỹ–Iran lẫn vì cả hai.

## Bổ sung: bỏ bài lẻ thì lần gom hai đổi ra sao

Đã chạy đủ 7 run, 5 seed, hai tập bài. Số bài dựng lại khớp log ở cả 7 run.

| Trung bình 5 seed, cộng các run | Prod, 3 run | Khoảng do seed | 66k, 4 run | Khoảng do seed |
|---|---:|---:|---:|---:|
| Bài thêm vào mỗi run | 1.401–1.984 | | 16–152 | |
| Số cụm | 744,6 → **785,8** | 727–770 | 191,2 → 190,0 | 185–198 |
| Cụm đủ nóng | 57,8 → **64,8** | 53–61 | 24,4 → 23,6 | 23–25 |
| Cụm cũ còn | 77,5% | 76,9–83,0% | 84,6% | 79,6–89,3% |
| Cụm đủ nóng cũ còn | 77,2% | 77,0–87,6% | 86,1% | 70,0–93,8% |
| Chuyện có nhãn có cụm riêng | | | 6,4 → **7,2** | 6–7 |

**In đậm** là vượt mốc đáng kể đã đặt trước.

- **Prod có thêm cụm, vượt mức do seed:** khoảng 14 cụm mỗi run, trong đó hơn 2 cụm đủ nóng.
- **Cụm cũ không xáo trộn hơn mức đổi seed, nhưng sát mốc.** Tỷ lệ còn ở prod chỉ cao hơn cặp seed tệ nhất chưa tới 1 điểm %.
- **Nguy cơ topic trùng là có thật.** 81% bài lẻ ở prod chui vào cụm. Mỗi run có khoảng 8 cụm gồm chủ yếu bài lẻ, trong đó khoảng 1 cụm đủ nóng. Chúng có thể là chuyện của topic đã có cụm, nên LLM phải nối đúng.
- **Cụm đã thành topic, cùng seed 42:** 51/54 còn ở prod, 4/4 ở 66k. Ba cụm đổi ở prod:
  - Trump và Ukraine (53 bài) bị dính;
  - AIC 2026 (96 bài) bị dính;
  - KOSMIK (168 bài, cụm vốn đã lẫn) bị tách.
- **Chuyện có nhãn được thêm ở 66k không phải lợi thật.** Phần thêm là vụ hiến tạng ở run 53: nó đã có cụm lớn chứa 92% số bài từ lần gom đầu, bài lẻ chỉ tạo ra cụm thứ hai 79 bài. Bỏ ca này thì còn 6,4 → 6,2. Quán nhà Haha ở run 17 mất cụm ở 1/5 seed.

**Bộ 66k gần như không kiểm được việc bỏ bài lẻ**, vì ở đây chỉ có 16–152 bài lẻ được để dành mỗi run. Muốn biết ảnh hưởng thì phải nhìn vào chuỗi prod.

**Chưa đo được:** LLM có nối các cụm mới vào đúng topic hay không, và ảnh hưởng cộng dồn qua nhiều run.

## Giới hạn

- **Có một chỗ không lặp lại tuyệt đối.** Truy nguyên nhân cụm Jensen với cùng bài và cùng seed ra 501, 499, 501 bài (bản lưu: 499). `cluster_seeds.py` thì khớp cả ba lần chạy run 14. Tao chưa tìm ra lý do. Lệch 2 bài không đổi kết luận nào ở câu 2.
- **Từ khóa và phần đọc tay chỉ có một lượt đọc,** Kiệt chưa soát.
- **Prod chỉ đổi seed ở lần gom đầu** cho câu 1; lần gom hai của prod chỉ có ở phần bỏ bài lẻ và cụm KOSMIK.
- **Các run chung nhiều bài** vì cửa sổ 7 ngày chồng nhau, nên số ca không độc lập.
- **Máy yếu RAM:** hạ mức RAM trống bắt buộc từ 2.000 MB xuống 1.500 MB (prod) và 1.300 MB (66k). Có khoảng 2 phút hai job cùng tồn tại do lỗi script chờ, trong đó một job chỉ đứng đợi RAM. Kết quả không bị ảnh hưởng vì seed 42 vẫn khớp bản lưu.

## Dữ liệu

- [`results/seeds.json`](results/seeds.json): câu 1 và câu 2.
- [`results/loose-posts.json`](results/loose-posts.json): phần bỏ bài lẻ. `new` là số cụm không có cụm tương ứng, `new_other_seed_only` là cùng phép đếm khi chỉ đổi seed (20 cặp có thứ tự thay vì 5 seed).
- [`results/repeat-run-14.json`](results/repeat-run-14.json): các lượt chạy lặp lại của run 14.
- [`results/read-by-hand.json`](results/read-by-hand.json): đáp án đọc tay, chỉ có ID bài.

Nhãn cụm của từng seed không commit vì nặng; chạy lại theo lệnh trong README.

## Dòng cho LOG.md

```markdown
## Dao động do seed và nguyên nhân cụm dính (27/12/2026)

17 run, 10 seed, không LLM. Đổi seed thì 89,7% cụm có topic ở prod và 95,1% ở bộ 66k vẫn còn, ngang việc sang run kế tiếp. Biên sai số: 1/36 kỳ vọng ở phần gom cụm, khoảng 5/70 cho cả chuỗi (quy đổi thô, chưa gồm LLM). 6 cụm dính: 4 do UMAP ép lại (F-16 sát ranh với do seed), 2 do vector đã gần nhau sẵn. Bỏ bài lẻ làm lần gom hai của prod thêm khoảng 14 cụm mỗi run, cụm cũ không xáo trộn hơn mức đổi seed. Xem [REPORT](seed-variance/REPORT.md).
```
