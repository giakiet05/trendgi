# Lab v0.8: nội dung embed, giảm chiều, burst pass (plan 3.3, 3.4, V8)

Ngày 30/11–01/12/2026. Encoder `multilingual-e5-large-instruct` (giữ nguyên, so encoder dời sang v0.9).

## Cách chạy

- Base run `01a21817` (run cuối của `bt-66k-v07r8`): đánh giá lúc 04/11/2026 05:00 UTC, cửa sổ gom cụm 7 ngày.
- Lab DB:
  - lấy từ `lab snapshot` (có `media_ocr`);
  - nhập 11.660 transcript backfill;
  - `lab build` lại 23.178 document của cửa sổ, trong đó 4.970 có transcript và 7.456 có OCR.
- Mỗi biến thể chạy 3 seed (42, 43, 44) qua `lab run`, không `--analyze` (không gọi LLM). Chấm bằng `evaluate_trends.py` với bộ nhãn `trend-labels-20261127`.
- Lab đơn cửa sổ không đo được phát hiện trend, nên % kỳ vọng đạt tính trên 3 tiêu chí mỗi nhãn (gom về, độ thuần, số mảnh) × 14 nhãn = 42.
- Luật chọn (plan 3.3, Q15):
  - tăng ít nhất X = 5 điểm % kỳ vọng đạt;
  - không nhãn nào tụt;
  - dương tính giả không tăng.

Kết quả chi tiết: `experiments/lab/runs/v08-*/trend-report.json`.

## Kết quả

Bảng dưới gồm % kỳ vọng đạt, số nhãn đạt đủ, ARI, và độ thuần của topic chính cho các nhãn khó.

| Biến thể | % đạt | Nhãn đạt đủ | ARI | bigbang | quan_nha_haha | ecco | binance | laos | shark_binh |
|---|---|---|---|---|---|---|---|---|---|
| **v3 (mốc)** | 76,19 | 4 | 0,860 | 0,26 | 0,08 | 0,12 | 0,41 | 0,20 | 0,28 |
| v3-notx | 78,57 | 6 | **0,896** | 0,27 | **0,69** | 0,14 | 0,39 | 0,21 | 0,28 |
| v3-noocr | 73,81 | 4 | 0,869 | 0,22 | 0,05 | 0,09 | 0,42 | 0,19 | 0,21 |
| title-text | 76,19 | 4 | 0,884 | 0,42 | 0,74 | 0,13 | 0,41 | 0,20 | 0,23 |
| title | 61,90 | 3 | 0,729 | 0,14 | 0,06 | – | 0,57 | 0,31 | 0,14 |
| v3-gated-p90 | 76,19 | 6 | 0,867 | 0,30 | 0,43 | 0,23 | 0,41 | 0,22 | 0,25 |
| v3-gated-p95 | 76,19 | 4 | 0,862 | 0,21 | 0,07 | 0,12 | 0,40 | 0,21 | 0,24 |
| UMAP 10 | 78,57 | 5 | 0,848 | 0,19 | 0,08 | 0,09 | 0,41 | 0,18 | 0,21 |
| UMAP 20 | 78,57 | 5 | 0,842 | 0,18 | 0,08 | 0,08 | 0,42 | 0,20 | 0,22 |
| UMAP 50 | 76,19 | 4 | 0,842 | 0,22 | 0,07 | 0,11 | 0,43 | 0,20 | 0,23 |
| PCA 50 | 52,38 | 0 | 0,031 | 0,03 | 0,01 | 0,00 | 0,01 | 0,00 | 0,01 |
| burst α 0,01 | 73,81 | 3 | 0,853 | 0,21 | 0,09 | 0,12 | 0,41 | 0,20 | 0,28 |
| burst (luật tách khỏi cụm cha) α 0,01 | 73,81 | 3 | 0,853 | 0,21 | 0,09 | 0,12 | 0,41 | 0,20 | 0,28 |

- **Không giảm chiều** (HDBSCAN trên 1024 chiều): mất khoảng 1 giờ cho 3 seed và không tìm ra cụm nào, nên đạt 0%.

## Kết luận

1. **Nội dung: giữ `v3`.** Không biến thể nào tăng đủ 5 điểm. `v3-notx` tốt nhất (+2,4 điểm, ARI +0,036, 6/14 nhãn đạt đủ), nhưng dưới ngưỡng.
2. **Transcript gây hại rõ ở một nhãn:** độ thuần `quan_nha_haha` là 0,08 khi có transcript và 0,69 khi không có. Transcript của các video này phần lớn là lời bài hát, kéo bài sang cụm âm nhạc (cụm của `bigbang`).
   - Cổng p90 cứu được một phần (0,43).
   - Cổng p95 hầu như không giúp. Ngưỡng τ lấy từ phép thử 840 item quá lỏng với lời bài hát.
   - Đây là căn cứ cho v0.9: lọc transcript theo loại nội dung (âm nhạc) thay vì chỉ theo cosine.
3. **OCR có ích nhẹ:** bỏ OCR thì tụt 2,4 điểm.
4. **Giảm chiều: giữ UMAP 5.**
   - UMAP 10/20 tăng 2,4 điểm % nhưng ARI giảm, và độ thuần các nhãn nhỏ (ecco, bigbang) tụt.
   - PCA 50 làm HDBSCAN gộp gần hết thành một cụm.
5. **Burst pass: không đạt, mặc định tắt** (ADR-0036).
   - Ecco không phải outlier: bài của nó bị nuốt vào topic "lương thưởng Tết / lao động".
   - Lần thử đầu bỏ qua cụm con vì nó giống cụm cha. Lần hai cho tách cụm con khỏi cụm cha phần lớn là bài cũ: số cụm tăng từ 51 lên 78, nhưng MATCH theo bài chung (split-join của ADR-0024, `join_min_overlap` 0,5) nhập các cụm tách trở lại topic cha, nên topic không đổi.
   - Dừng theo luật ngắt mạch sau 2 lần. Hướng tiếp theo (v0.9): miễn luật nhập lại cho cụm burst, hoặc làm burst ở tầng topic.
6. **V8 (`lab drift` trên `bt-66k-v07r8`):** luật `confident` và `latest` cho kết quả giống hệt.
   - Trend "Lương thưởng Tết / ECCO" đóng sau 18 giờ ở cả hai luật.
   - Halloween không bị đóng nhầm ở cả hai luật.
   - Không có số đo nào cho thấy cần đổi, nên giữ `latest` mặc định. `confident` vẫn chọn được trong config.

## Chi phí

- Modal: khoảng 7 lượt embed cửa sổ khoảng 23k document, cộng vector từng phần cho cổng. Không vượt mức "dưới $0,5 cho 20k document" của v0.2 mỗi lượt.
- OpenAI: không gọi.
- Không chạy series 66k nào cho nội dung, giảm chiều hay burst, vì không biến thể nào qua luật trên lab đơn.

## Series base 66k (`bt-66k-v08-base`, 01/12)

- Code `dev` sau mọi thay đổi v0.8 và config local hiện tại, 59 run.
- **Không tốn token LLM:** 692 lượt phân tích topic và 44 lượt phân tích trend đều trúng `llm_analysis_cache`, vì bằng chứng vẫn lấy từ `analysis_text`.
- Kết quả: đạt 63,64% kỳ vọng (35/55, có đo phát hiện), bằng `bt-66k-v07r8`, nhưng ARI 0,600 so với 0,755 và có 1 dương tính giả so với 0.
- **Nguyên nhân là config, không phải code.** Config processing đã lưu ở stack local (revision 11) khác env deploy: `topic_guard_min_items` 0 (deploy 30), `topic_join_min_overlap` 0 (deploy 0,5), `topic_join_min_cos` 0,5 (deploy 0,4), `general_end_analyses` 1 (deploy 2). Merge guard và split-join đang tắt ở local. Các tham số mới của v0.8 đều giữ hành vi cũ (recipe `v3`, UMAP, burst tắt).
- **TrendScore (trọng số 0,3/0,2/0,15/0,15/0,2)**, top trend mở theo điểm tại các mốc:
  - 24/10: iPhone Duo (56) > hiến tạng (52).
  - 01/11: chung kết Olympia (99) > hiến tạng (65) > Halloween (53).
  - 03/11: bầu cử Mỹ (87), trốn trại A2 (86) > hiến tạng (58).

  Thứ hạng khớp các sự kiện có nhãn đang nổi ở từng mốc, nên chưa chỉnh trọng số. Hiến tạng luôn có mặt vì đây là sự kiện dài nhiều sóng.

## Series base chạy lại với tham số như v07r8 (`bt-66k-v08-base2`, 01/12)

- Cùng code và cửa sổ với `bt-66k-v08-base`. Lần này series override đúng 4 giá trị bị lệch về như v07r8: `topic_guard_min_items` 30, `topic_join_min_overlap` 0,5, `topic_join_min_cos` 0,4, `general_end_analyses` 2. Riêng `keyword_review_mode` ép về MANUAL.
- **Kết quả trùng `bt-66k-v07r8` ở mọi số đo:**
  - 35/55 kỳ vọng đạt (63,64%), 4/14 nhãn đạt đủ;
  - 0 dương tính giả trên 12 trend;
  - ARI 0,7547, NMI 0,7977;
  - từng nhãn cùng độ phủ, độ thuần, số mảnh và độ trễ.
- **Không tốn token LLM:** 562 lượt phân tích topic và 41 lượt phân tích trend đều trúng cache.
- **Kết luận:**
  - Code v0.8 (parts, recipe `v3`, tham số giảm chiều/burst ở mặc định, TrendScore mới) không làm đổi kết quả gom cụm và phát hiện so với v0.7.
  - Mức ARI 0,600 của `bt-66k-v08-base` hoàn toàn do config local lệch.

## Series 66k bỏ transcript (`bt-66k-v08-notx-r2`, 01/12)

Cùng tham số với `bt-66k-v08-base2`, chỉ đổi `compose_recipe` sang `v3-notx`.

| | base2 (`v3`) | notx-r2 (`v3-notx`) |
|---|---|---|
| % kỳ vọng đạt | 63,64 (35/55) | 63,64 (35/55) |
| Nhãn đạt đủ | 4/14 | 4/14 |
| ARI / NMI | 0,7547 / 0,7977 | **0,8324 / 0,8231** |
| Trend lưu / ngoài bộ nhãn | 12 / 0 | 14 / 4 |

- **Tốt lên:**
  - ARI +0,078.
  - Độ thuần `quan_nha_haha` từ 0,04 lên 0,33, khớp kết quả lab: lời bài hát trong transcript kéo bài sang cụm âm nhạc.
  - Độ thuần `a2_prison_escape` từ 0,06 lên 0,37 và `ecco` từ 0,04 lên 0,14.
  - Phát hiện thêm trend `shark_binh_trial`.
- **Tệ đi:**
  - Độ thuần `us_midterms` từ 0,64 xuống 0,05.
  - `organ_donation` từ 0,93 xuống 0,72.
  - `olympia` tách thành 2 mảnh.
  - `a2_prison_escape` mất kỳ vọng phát hiện.
- **4 trend ngoài bộ nhãn:**
  - "Trực thăng quân sự Italy rơi tại Bosnia";
  - "Trúc Nhân ra mắt album Tân Mùi";
  - "Tai nạn Learjet 60 tại Florida", xuất hiện 2 lần.

  Đây có thể là sự kiện thật mà bộ 14 nhãn không có, không hẳn là báo sai. Riêng Learjet bị mở 2 trend là lỗi phân mảnh thật. Cần người xem lại trước khi tính là dương tính giả.
- **Luật (X = 5, Y = 2): từ chối.** % kỳ vọng không tăng, và số trend ngoài bộ nhãn tăng 4. Giữ `v3` mặc định.
- **Chi phí:** 2,60M input + 0,31M output token LLM. Đổi recipe làm thành viên topic thay đổi, nên bằng chứng gửi LLM khác và cache trượt. Giả định "đổi recipe không tốn LLM" của ADR-0035 chỉ đúng khi cụm giữ nguyên.
