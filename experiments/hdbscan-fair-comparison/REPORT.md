# So lại HDBSCAN và Valley Carve với cùng đặc trưng, cùng matcher

Ngày 22/12/2026. Chạy offline trên máy local, không gọi LLM, không đụng prod.

## Vì sao làm

ADR-0042 so Valley Carve với HDBSCAN khi đổi cùng lúc đặc trưng (trừ tâm, TF-IDF), thuật toán và matcher. Thí nghiệm này giữ nguyên đặc trưng và matcher để xem riêng thuật toán.

## Cách đo

- Corpus `flat` của bộ 66k: 59 cửa sổ, seed 42/43/44, 55 tiêu chí của `trend-labels-20261127`.
- Mọi cấu hình đi qua cùng SmartMatch và cùng bước phát hiện trend (`run_smart_series`, `score_goal`).
- Ba loại đặc trưng cho UMAP 5D + HDBSCAN: `raw` (embedding thô), `centered` (trừ tâm cửa sổ), `hybrid` (láng giềng theo 0,65 trừ tâm + 0,35 TF-IDF).
- "Ngưỡng 100" là bỏ cụm dưới 100 bài sau gom cụm, như prod.

## Kết quả (trung bình 3 seed)

| Cấu hình | % tiêu chí | ARI | Báo sai | Sự kiện nhỏ thuần (/7) | Topic/lượt |
|---|---:|---:|---:|---:|---:|
| HDBSCAN raw, mcs 100 (cấu hình cũ) | 65,45 | 0,617 | 3,33 | 0 | 21,0 |
| **HDBSCAN centered, mcs 100** | **72,12** | 0,785 | 3,33 | 0,33 | 21,7 |
| HDBSCAN hybrid, mcs 100 | 68,48 | 0,883 | 5,33 | 0,33 | 20,7 |
| Valley Carve, ngưỡng 100 | 69,09 | 0,819 | 2,00 | 4,00 | 14,7 |
| HDBSCAN hybrid, mcs 18, min_samples 15 | 83,64 | 0,685 | 7,00 | 4,00 | 68,4 |
| Valley Carve, ngưỡng 18 | 81,21 | 0,867 | 4,33 | 5,67 | 29,2 |

Cả ba dòng HDBSCAN mcs 100 dùng min_samples 5. Số sự kiện lớn đạt mọi tiêu chí (trên 7, theo seed): raw 5/4/4, centered 6/5/5, hybrid 6/6/6, Valley Carve ngưỡng 100 6/6/6.

Thay gom cụm bằng nhãn đúng (seed 42): 94,55% khi không lọc cỡ, 74,55% ở ngưỡng 100.

### Kiểm lại trên corpus `full`

| Cấu hình | % tiêu chí | ARI | Báo sai |
|---|---:|---:|---:|
| Valley Carve, ngưỡng 18 | 80,61 | 0,877 | 19,67 |
| HDBSCAN hybrid, mcs 18, min_samples 15 | 79,39 | 0,663 | 36,00 |
| Valley Carve, ngưỡng 100 | 68,48 | 0,834 | 10,33 |
| HDBSCAN hybrid, mcs 50, ngưỡng 100 | 73,94 | 0,856 | 13,33 |

Bổ sung 23/12/2026, HDBSCAN mcs 100, min_samples 5, không lọc thêm (trung bình 3 seed):

| Cấu hình | % tiêu chí | ARI | Báo sai | Sự kiện lớn đạt mọi tiêu chí, theo seed |
|---|---:|---:|---:|---|
| HDBSCAN raw | 67,88 | 0,663 | 16,00 | 4/5/3 |
| HDBSCAN centered | 67,88 | 0,780 | 15,33 | 5/4/5 |
| HDBSCAN hybrid | 68,48 | 0,888 | 14,33 | 6/6/6 |

Valley Carve ngưỡng 100 trên `full` đạt 6/6/6.

### Có thêm TF-IDF vào HDBSCAN không (23/12/2026)

Luật đặt trước khi có kết quả `full`: chỉ thêm nếu nhóm 7 sự kiện lớn đạt thêm ít nhất 2 tiêu chí mà báo sai không tăng.

| Bộ | centered, tiêu chí đạt trên 27 | hybrid, tiêu chí đạt trên 27 | Báo sai |
|---|---|---|---|
| `flat` | 26/25/25 | 26/26/26 | 3,33 → 5,33 |
| `full` | 25/24/25 | 25/25/25 | 15,33 → 14,33 |

Không đạt luật ở cả hai bộ, nên không thêm TF-IDF. Điểm ngược lại: hybrid có ARI cao hơn khoảng 0,1, và trên `full` BIGBANG đạt đủ ở cả 3 seed trong khi centered trượt 2/3.

### Bộ nhãn thứ hai (`topic-labels-20261105`, cửa sổ cuối của `full`)

153 bài thuộc 8 chủ đề lớn, người gán nhãn khác, có chủ đề tài chính chưa dùng để chỉnh. ARI ở ngưỡng 100: Valley Carve 0,698; HDBSCAN hybrid mcs 50 là 0,710; HDBSCAN hybrid mcs 18 là 0,689. Ba cấu hình gần như bằng nhau.

### Cụm từ 100 bài nóng tới đâu trong 24 giờ (23/12/2026)

Mục đích: chọn ngưỡng mở trend theo số bài 24 giờ. `heat24.py`, HDBSCAN trừ tâm mcs 100, seed 42, mỗi cụm mỗi
cửa sổ là một dòng. Chưa ghép topic, chưa lọc bằng LLM nên còn cả cụm chủ đề chung. "Đạt" = đủ số bài, 10 kênh
và 3 bài mạng xã hội trong 24 giờ. Đây là tỉ lệ ở từng run, không phải tỉ lệ topic từng đạt trong cả vòng đời.

| Ngưỡng bài/24 giờ | flat: cụm đạt | flat: cụm/run | full: cụm đạt | full: cụm/run | Sự kiện theo dõi có đỉnh đạt (trên 12) |
|---:|---:|---:|---:|---:|---:|
| 20 | 78% | 16,6 | 85% | 20,6 | 12 |
| 40 | 51% | 10,9 | 61% | 14,8 | 12 |
| 60 | 28% | 5,9 | 40% | 9,6 | 10 |
| 80 | 16% | 3,5 | 26% | 6,3 | 6 |
| 100 | 12% | 2,5 | 19% | 4,6 | 5 |

12 sự kiện là các sự kiện có ít nhất 100 bài được gán nhãn trong một cửa sổ; cột cuối chỉ xét số bài. Ngưỡng 60 mất
`shark_binh_trial` (đỉnh 42) và `quan_nha_haha` (đỉnh 56). Trung vị 24 giờ có 1.339 bài (flat) và 1.501 bài (full);
lượng bài thật khác thì ngưỡng tuyệt đối phải xem lại.

### Mức kết thúc trend (23/12/2026)

`lifecycle24.py` phát lại luật mở ở 40 bài/24 giờ trên 12 sự kiện lớn, 59 run cách nhau 6 giờ, chỉ dùng bài có nhãn nên
không có lỗi gom cụm hay matching. `flat` và `full` cho cùng số trend. Lý tưởng là 12 trend, không sự kiện nào bị cắt vụn.

| Kết thúc khi dưới | 1 run | 2 run liền | 4 run liền | 8 run liền |
|---:|---:|---:|---:|---:|
| 10 bài | 12 | 12 | 12 | 12 |
| 20 bài | 13 | 12 | 12 | 12 |
| 30 bài | 19 | 18 | 16 | 14 |
| 40 bài | 21 | 20 | 19 | 17 |

Với 20 bài và 8 run liền (luật đã chốt), không trend nào đóng trong 14,5 ngày của bộ thử, nên ca đóng chưa được kiểm.

Nhãn tăng/giảm so với 24 giờ liền trước: mức 1,25/0,8 có 10 lần đổi qua lại rồi quay về, ít hơn 1,1/0,9 (16) và
1,5/0,67 (13–15). Chênh lệch nhỏ, chỉ 12 sự kiện.

Chỉ hai nhãn tăng và giảm (`labels2.py`, 353 lượt trend-run, kết thúc dưới 20 bài ở 2 run); chênh ít hơn mức thì giữ nhãn cũ:

| Mức đổi nhãn | Đổi rồi quay lại ngay | Nhãn ngược hướng thật của run |
|---:|---:|---:|
| Không có | 7 | 0 |
| 10% | 3 | 23 |
| 1,25/0,8 lần | 1 | 41 |

### Gắn bài lẻ vào topic đã biết (23/12/2026)

`loose_docs.py`: topic là cụm của run trước đó 1 hoặc 7 ngày; mỗi bài mới trong 24 giờ được gắn vào topic có vector trung bình
gần nhất (cosine sau khi trừ tâm), nếu đủ ngưỡng và hơn topic đứng nhì 0,05. Chỉ chấm khi topic được chọn là một sự kiện có nhãn.
15 cửa sổ, seed 42. "Mọi bài" giả sử run không có cụm nào, tức ca topic đã nguội.

| Bài thử | Topic từ | Ngưỡng | flat: tìm lại / gắn sai | full: tìm lại / gắn sai |
|---|---|---:|---:|---:|
| Mọi bài | 7 ngày trước | 0,60 | 80% / 5,6% | 81% / 13,7% |
| Mọi bài | 7 ngày trước | 0,70 | 67% / 3,1% | 68% / 8,3% |
| Mọi bài | 7 ngày trước | 0,80 | 37% / 1,8% | 38% / 5,3% |
| Chỉ bài ngoài cụm | 1 ngày trước | 0,70 | 48% / 1,4% | 25% / 7,1% |
| Chỉ bài ngoài cụm | 7 ngày trước | 0,70 | 84% / 0% | 34% / 27,8% |

Hàng cuối của `full` chỉ có 18 bài được gắn. So bằng trung bình 5 bài gần nhất thay cho vector trung bình gắn sai nhiều hơn ở cùng mức
tìm lại (`full`, bài ngoài cụm). Chưa thử topic nguội lâu hơn 7 ngày và chưa thử qua chuỗi run.

### Một nguồn cào bị sập (23/12/2026)

`outage.py`: lần lượt tắt news, threads, tiktok, youtube từ mỗi run có trend mở của 12 sự kiện lớn, so với dòng thời gian không sập.
Chỉ dùng bài có nhãn, không có lỗi gom cụm. Nguồn được coi là sập sau 12 giờ. `flat` và `full` cho cùng kết quả. Bộ 66k không có Facebook.

| Sập | Cách xử lý | Trend kết thúc oan | Nhãn sai |
|---:|---|---:|---:|
| 6 giờ | Không làm gì | 0,2% | 4% |
| 24 giờ | Không làm gì | 7,0% | 9% |
| 24 giờ | Ước lượng theo tỉ trọng nguồn | 2,3% | 7% |
| 24 giờ | Đếm nguồn còn sống, chưa cho kết thúc | 0,2% | 7% |
| 72 giờ | Không làm gì | 47,2% | 11% |
| 72 giờ | Giữ nguyên mọi thứ | 0,1% | 43% |
| 72 giờ | Ước lượng theo tỉ trọng nguồn | 6,6% | 11% |
| 72 giờ | Đếm nguồn còn sống, chưa cho kết thúc | 0,1% | 8% |

Đổi lại, sập 72 giờ thì 6,0% trend đáng lẽ đã kết thúc vẫn mở tới khi nguồn sống lại. Chưa đo ảnh hưởng tới gom cụm, matching và mở trend.

### Ngưỡng mở trend khi một nguồn sập (23/12/2026)

`outage_open.py`: giả sử một nguồn mất trọn 24 giờ, lần lượt bốn nguồn, 59 cửa sổ. "Nóng thật" là đủ 40 bài khi có mọi nguồn.
Số bài thấy được không bao giờ vượt số thật, nên ca mở thêm ở ngưỡng 35 đều thật sự có 35–39 bài. Chưa xét số kênh, không gom cụm lại.

| Ngưỡng | Sự kiện nóng vẫn mở | Cụm nóng vẫn mở (flat / full) | Cụm chưa đủ 40 mà mở (flat / full) |
|---|---:|---:|---:|
| Giữ 40 | 72% | 67% / 72% | 0% / 0% |
| 35 | 79% | 76% / 79% | 4,4% / 6,4% |
| 30 | 83% | 81% / 83% | 15,9% / 20,1% |
| 40 nhân tỉ trọng các nguồn còn sống | 81–82% | 81% / 83% | 12,7% / 14,3% |

## Kết luận

1. Ở cỡ cụm 100, hai thuật toán ngang nhau về % tiêu chí. Chênh 3 điểm chưa tới hai tiêu chí trên 55.
2. Phần lớn chênh lệch trong ADR-0042 đến từ đặc trưng. Chỉ trừ tâm đã đưa HDBSCAN mcs 100 từ 65,45% lên 72,12%.
3. Embedding thô không đủ cho chủ đề lớn: BIGBANG chỉ đạt độ phủ 0,48 và độ thuần 0,74; khi trừ tâm là 0,79 và 0,88.
4. Valley Carve vẫn hơn về báo sai và độ thuần sự kiện nhỏ, và gọn hơn khi cần cụm nhỏ.
5. Ngưỡng 100 giới hạn kết quả nhiều hơn việc chọn thuật toán.
6. Trên `full` ở cỡ 100, tổng tiêu chí vẫn ngang (67,88 so với 68,48) nhưng HDBSCAN centered báo sai nhiều hơn (15,33 so với 10,33) và ít sự kiện lớn đạt đủ hơn.
7. Quyết định 23/12/2026: dùng HDBSCAN centered, mcs 100, vì đơn giản hơn. Xem [clustering.md](../../docs/pipeline-overhaul-1/clustering.md).

## Giới hạn

- Bộ nhãn này đã dùng để chỉnh Valley Carve, và cấu hình HDBSCAN cũng được chọn trên nó. Chưa có tập kiểm tra độc lập.
- Ba seed trên cùng dữ liệu không phải ba phép đo độc lập.
- Matcher mô phỏng dùng `winner_config.json`, vốn được chỉnh cho Valley Carve.

## Chạy lại

Đặt `CORPUS` tới thư mục chứa `corpus-66k-flat`, rồi chạy `dk.sh reduce.py`, `dk.sh screen.py`, `dk.sh series.py`, `dk.sh oracle.py`. Số thô nằm trong `results/`.

## Giới hạn 35% mỗi nguồn (23/12/2026)

Câu hỏi: bỏ `source_max_share` thì báo có lấn át cụm mạng xã hội không? Chạy `source_cap_check.py` trên `full`, cửa sổ 30 và 58, seed 42/43, HDBSCAN trừ tâm mcs 100. `news60` là bỏ ngẫu nhiên bài mạng xã hội cho tới khi báo chiếm 60%, giống prod ngày 05/12. Số trong bảng là tổng 4 lượt.

| Tình huống | Giới hạn | Số cụm | Cụm từ 90% là báo | Cụm mà mạng xã hội chiếm đa số | Sự kiện gom sạch |
|---|---|---:|---:|---:|---:|
| Như dữ liệu thật | không | 128 | 16 | 46 | 21 |
| Như dữ liệu thật | 35% | 125 | 2 | 64 | 20 |
| Báo chiếm 60% | không | 117 | 36 | 34 | 19 |
| Báo chiếm 60% | 35% | 66 | 0 | 36 | 16 |

- Khi báo áp đảo, bỏ giới hạn không làm mất cụm mạng xã hội (34 so với 36). Phần tăng thêm chủ yếu là cụm có nhiều báo.
- Cắt báo làm tỉ lệ mạng xã hội trong cụm tự tăng, nên cột đó nghiêng về phía có giới hạn.
- Đổi lại có nhiều cụm hơn, tức thêm lời gọi LLM ở bước nối và phân tích topic.
- Giới hạn của phép đo: 2 cửa sổ, 2 seed, chưa chạy qua matching và trend, chưa thử cỡ prod (khoảng 49.000 bài trong 7 ngày).

Kết quả từng lượt: [source-cap.json](results/source-cap.json).

## Điều kiện nguồn khi mở trend (23/12/2026)

Câu hỏi: thay "ít nhất 3 bài mạng xã hội" bằng "nhiều nguồn" thì sao? Chạy `source_rule.py` trên `full`, đều giữ mức 40 bài và 10 kênh trong 24 giờ. Cụm: 5 cửa sổ (18, 28, 38, 48, 58), seed 42, chưa qua bộ lọc LLM. Sự kiện: 12 sự kiện lớn, đếm theo nhãn, đủ 59 run.

| Điều kiện nguồn | Cụm nóng được mở, trên 84 | Sự kiện mở đúng lúc như luật cũ, trên 12 |
|---|---:|---:|
| 3 bài mạng xã hội (cũ) | 83 | mốc so |
| 2 nguồn, mỗi nguồn 3 bài | 80 | 11 |
| **2 nguồn, mỗi nguồn 5 bài** | **69** | **11** |
| 3 nguồn, mỗi nguồn 3 bài | 69 | 7 |

- Luật cũ gần như không chặn gì.
- Mức 2 nguồn × 5 bài chặn 15 cụm: 13 cụm chủ yếu là báo (giới thiệu ô tô, sức khỏe, ngân hàng, giáo dục, chuyến thăm của Quốc hội Lào...) và 2 cụm chủ yếu là Threads (vé BIGBANG, một show diễn).
- Sự kiện trễ duy nhất là hiến tạng: lúc đầu chỉ có trên Threads (50 bài), mở trễ 5 run, tức 30 giờ. Mọi sự kiện vẫn mở được.

Kết quả đầy đủ: [source-rule.json](results/source-rule.json).

### Bổ sung: ít nhất 3 nguồn

Chạy `source_rule_three.py`, cùng 84 cụm nóng và 12 sự kiện. Mỗi nguồn từ 1 bài: mở 83 cụm, 10 sự kiện đúng lúc, trễ 12 giờ (hiến tạng) và 24 giờ (BIGBANG). Từ 2 bài: 77 cụm, 10 sự kiện, trễ 42 và 54 giờ. Từ 3 bài: 69 cụm, 7 sự kiện. Kiệt chọn 3 nguồn, mỗi nguồn từ 1 bài. Kết quả: [source-rule-three.json](results/source-rule-three.json).

## Bước 7 loại đúng bài không (23/12/2026)

`query_gate_check.py` đếm trên 13 run local (20/10–04/11/2026), ngưỡng 0,21, mỗi bài tính một lần. Nhãn: `trend-labels-20261127`; "noise" là bài ngoài 14 sự kiện theo dõi, có thể vẫn là chuyện thật khác.

- Bị xét (chỉ tìm thấy nhờ từ khóa): 14.320 bài. Bị loại: 2.865 bài (Threads 2.618, TikTok 158, YouTube 89).
- Trong bài bị loại: 2.330 bài noise (81%), 471 bài thuộc sự kiện (16%), 64 bài không chắc nhãn.
- Loại được 44% số bài noise bị xét (2.330/5.254), mất 5,4% số bài sự kiện bị xét (471/8.758). Mất nhiều nhất: BIGBANG 203, hiến tạng 138, California Fitness 57.
- Chưa thử HDBSCAN khi tắt bước này, và chưa tính phần trùng với luật mới ở bước 2 và 4 (bài trả lời, bot).

Kết quả: [query-gate.json](results/query-gate.json).
