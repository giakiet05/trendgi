# Đo pipeline lấy topic làm trung tâm

Ngày 23–24/12/2026, nhánh `refactor/pipeline-overhaul-1`. Thiết kế: [docs/pipeline-overhaul-1](../../docs/pipeline-overhaul-1/README.md), quyết định: [ADR-0056](../../docs/adr/0056-topic-centred-pipeline.md).

> **Đợt sửa thứ hai (cùng ngày):** chuỗi `overhaul2-c-gemma` đạt 53/70 = 75,7% kỳ vọng, 11/12 sự kiện lớn, 3/15 trend sai, ARI 0,813. Xem [kết quả đợt hai](../../docs/pipeline-overhaul-1/goal-2-report.md) và [so Gemma, Qwen, luna](prompts/REPORT-goal-2.md). Phần dưới là kết quả của đợt đầu.
>
> **Đính chính:** đợt đầu ghi mọi trend của chuỗi C đều là chuyện thật. Sai: topic "Harry Kane đoạt Quả bóng Vàng" chỉ có 94/657 bài nói về Kane hoặc giải, còn lại là tin bóng đá khác. Bộ chấm không bắt được ca này.

## Kết luận

- **Bộ chấm không thấy trend sai nào** (trừ ca Kane ở trên): 0 trend báo sai và 0 chủ đề phải tránh, so với 3 và 11 trend sai ở hai mốc cũ.
- **Nhưng bỏ sót nhiều:** chuỗi chính đạt 65,2% kỳ vọng, dưới mức 75,4% đặt ra. 7 trên 12 sự kiện lớn có trend, hai mốc cũ là 10.
- **Phần lớn do câu "cụm này có phải một chuyện không".** `Qwen3.6-35B` loại 36/36 cụm Halloween và cả 5 cụm bầu cử Mỹ. Trên cùng 8 run, `gpt-6-luna` mở được 9 trend, Qwen được 6.
- **Chưa biết 59 run bằng `gpt-6-luna` đạt bao nhiêu.** Số của chuỗi C là của Qwen, không phải của prod.
- **Có hai điểm yếu của thiết kế**; điểm đầu xảy ra với cả hai model (xem [bên dưới](#hai-điểm-yếu-của-thiết-kế)).

## Các chuỗi

Stack riêng, database `trend_overhaul`. Bộ nhãn `benchmark-66k-v2`, chấm bằng `evaluate_trends.py`. Kỳ vọng tính trên các mục đo được, nên mẫu số khác nhau.

| Chuỗi | Run | LLM | Kỳ vọng đạt | Sự kiện lớn có trend | Trend sai | Vi phạm | ARI toàn bộ | ARI bài được giữ |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| v0.9.14, Valley Carve | 59 | `gpt-6-luna` | 57/69 = 82,6% | 10/12 | 3/16 | 0 | 0,844 | 0,917 |
| v0.9.14, HDBSCAN | 59 | tắt | 52/69 = 75,4% | 10/12 | 11/27 | 1 | 0,652 | 0,708 |
| B `overhaul-b-nollm` | 59 | tắt | 47/71 = 66,2% | 12/12 | 49/84 | 1 | 0,649 | 0,703 |
| **C `overhaul-c-qwen`** | 59 | Qwen | **43/66 = 65,2%** | **7/12** | **0/10** | **0** | **0,478** | **0,548** |
| **C2 `overhaul2-c-gemma`** (đợt hai) | 59 | Gemma | **53/70 = 75,7%** | **11/12** | **3/15** | **0** | **0,813** | **0,895** |
| A `overhaul-a-openai` | 8 cuối | `gpt-6-luna` | 46/68 = 67,6% | – | 0/9 | 0 | 0,648 | – |
| A2 `overhaul-a2-qwen` | 8 cuối | Qwen | 39/65 = 60,0% | – | 0/6 | 0 | 0,496 | – |

- Hai mốc v0.9.14 được chấm lại bằng bộ chấm mới. Số cũ là 56/69 và 52/69.
- "Bài được giữ" là các bài còn lại sau bước lọc lạc đề; cả hai mốc cũ cũng chấm trên đúng tập này.
- A và A2 chỉ có 8 run nên chỉ so với nhau, không so với chuỗi 59 run.
- B tắt LLM nên không loại được chủ đề thường trực. Vì vậy có nhiều trend sai; đó là lý do trang công khai không lấy topic chưa xác nhận.

## Vì sao chuỗi C bỏ sót

Các cụm có ít nhất một nửa số bài mang nhãn của sự kiện, tính cả 59 run:

| Sự kiện | Số cụm | Bị loại | Điểm "một chuyện" cao nhất |
|---|---:|---:|---:|
| Halloween | 36 | 36 | 0,08 |
| Quán Nhà Haha | 16 | 16 | 0,53 |
| iPhone Duo | 51 | 34 | 0,96 |
| Biểu tình Pháp | 59 | 19 | 0,99 |
| Bầu cử Mỹ | 5 | 5 | 0,56 |
| Vụ án Shark Bình | 3 | 3 | 0,66 |
| Trốn trại A2 | 1 | 1 | 0,55 |

BIGBANG bị tách thành 3 topic. Ở run thứ 45, cụm mới chứa 93% bài cũ và 99% bài của topic, nhưng Qwen chỉ cho điểm "cùng chuyện" 0,65, dưới ngưỡng 0,7.

## Hai điểm yếu của thiết kế

**1. Một lần chấm trượt làm topic đã xác nhận mất bài.** Khi cụm bị loại ở một run, topic chỉ còn nhận bài lẻ. Số bài 24 giờ tụt rồi bật lại dù ngoài đời không đổi:

| Chuỗi | Topic | Run trước | Run bị loại | Run sau |
|---|---|---:|---:|---:|
| C | Biểu tình Pháp | 62 | 26 | 48 |
| C | Hiến tạng | 238 | 146 | 173 |
| C | BIGBANG | 105 | 0 | 228 |
| A | Biểu tình Pháp | 60 | 11 | (run cuối) |

Trong 59 run của C có 45 lần như vậy: model nói cụm **cùng chuyện** với topic (≥ 0,7) nhưng lại không phải **một chuyện**.

**2. Nối topic dựa hoàn toàn vào điểm của LLM.** Khi hai bên trùng gần hết bài mà điểm hơi thấp thì vẫn sinh topic mới. Có hai topic trùng nhau thì bài lẻ cũng không vào được topic nào, vì luật đòi hơn topic nhì 0,05.

**Đã xử lý ở đợt hai:** điểm 1 bằng cách xét "cùng chuyện" trước "một chuyện"; điểm 2 bằng bước `REVIEW_TOPICS` gộp topic trùng. Đề xuất ban đầu dưới đây không dùng.

**Đề xuất cũ:** nếu cụm trùng ít nhất 70% số bài của cụm và 25% số bài của một topic **đã xác nhận** thì nối luôn, không cần hai điểm trên. Đây chính là luật đang dùng khi LLM tắt. Cần Kiệt quyết vì nó đổi luật đã chốt, và luật này cũng nối nhầm vài cặp (xem [dữ liệu prod](#chạy-thử-trên-dữ-liệu-prod)).

## Prompt

Chạy bằng code của processor ([`prompts/`](prompts/README.md)). Mỗi lời gọi được sửa tối đa hai vòng.

| Lời gọi | Đạt khi | `gpt-6-luna` | Qwen |
|---|---|---|---|
| Một chuyện | ≥ 46/48 | 47/48 | 48/48 |
| Nối đúng | ≥ 10/11 | 10/10 | 10/11 |
| Nối nhầm | ≤ 3/114 | **4/114** | 2/114 |
| Quảng cáo: nhận đúng, nhận nhầm | – | 15/15, 0/8 | 14/15, 0/8 |
| Lĩnh vực | ≥ 91,5% | 93,6% | **83,7%** |
| Chấm gộp khớp hỏi riêng | ≥ 90% | 309/318 | 314/323 |

- Chỗ in đậm là không đạt.
- Bộ thử nhỏ không báo trước được vấn đề của chuỗi C: Qwen đạt 48/48 câu "một chuyện" ở đây nhưng loại hết cụm Halloween khi chạy thật.
- Nhãn chưa được Kiệt duyệt nên số chỉ là tạm.
- Phần viết chỉ thử trên 19 topic thay vì 60, vì chuỗi B không có đủ topic là một chuyện.
- Vòng đầu cả hai model ghi nhầm năm; đã sửa bằng cách đưa ngày mới nhất vào prompt.

## Tốc độ và dung lượng

Thời gian trung bình mỗi run, giây:

| Bước | v0.9.14 Valley Carve | v0.9.14 HDBSCAN | B | C |
|---|---:|---:|---:|---:|
| Gom cụm | 16,1 | 24,9 | 24,4 | 21,7 |
| Nối topic | 1,4 | 2,5 | 1,1 | 14,5 |
| Phân tích topic | 11,6 | – | – | 8,9 |
| Trend | 5,5 | 0,7 | 0,6 | 0,2 |
| **Cả run** | **46,8** | **37,7** | **37,7** | **58,4** |

- Chuỗi C chạy lúc máy có việc khác nên số có nhiễu.
- **Embed 8.000 bài:** 1 lượt 124,7 giây, 2 lượt 71,4, 4 lượt 42,1–45,8. Vector giống hệt nhau ở mọi mức ([số liệu](results/embed-calls.json)).
- **Dựng văn bản:** 108.792 bài trong 93 giây, bỏ 3.848 bài rác.
- **Bảng gán bài vào topic:** 475.126 dòng còn 30.742 dòng cho cùng 59 run không LLM, vì mỗi bài chỉ giữ một dòng thay vì một dòng mỗi run.
- **Gom cụm 49.000 bài:** 64 giây, đỉnh 1,8 GB RAM; 12.000 bài mất 48 giây ([49.000](results/cluster-49000.json), [12.000](results/cluster-12000.json)). Bộ 66k chỉ có 19.276 bài khác nhau nên số còn lại là bản sao; số đo này chỉ nói về tốc độ và RAM, không nói về chất lượng cụm.
- **RAM của từng bước** so với v0.9.14: chưa đo.

## Nhận ra nguồn ngừng cào

Giả lập trên 35 run của chuỗi B ([`outage/`](outage/simulate.py)). Luật: số bài 24 giờ dưới 30% mức trung bình 6 ngày trước.

| Mức | Báo nhầm | Bắt được sau 12 giờ im | Sau 18 giờ | Sau 24 giờ |
|---:|---:|---:|---:|---:|
| 20% | 0/140 | 0% | 26% | 100% |
| **30%** | **0/140** | **3%** | **40%** | **100%** |
| 50% | 0/140 | 29% | 71% | 100% |

Giữ 30% là an toàn. Nâng lên 50% thì phát hiện sớm hơn mà vẫn chưa báo nhầm trên bộ này, nhưng dữ liệu prod dao động mạnh hơn nên chưa đủ căn cứ để đổi. Ngoài luật này, prod còn luật "không cào thành công trong 12 giờ".

## Chạy thử trên dữ liệu prod

Chuỗi E `overhaul-e-prod`: 108.792 bài kéo từ prod (tới 15/12/2026), khoảng 46.000 bài mỗi run. Bộ này không có nhãn, nên phần này là đọc tay chứ không phải điểm số.

**Khác kế hoạch:** chỉ xong 10 trong 28 run (từ 12 giờ ngày 08/12), và dùng `gpt-6-luna` thay cho Qwen vì tiền Modal đã gần hết trần. Đổi lại, đây là lần chạy dài nhất bằng đúng model của prod. Lượt thứ 11 bị hủy giữa chừng nhưng đã kịp ghi topic và trend, nên các số dưới đây tính cả lượt đó.

- **Mỗi run có 98–118 cụm, 21–29 cụm thành topic, 72–89 cụm bị bỏ.** Run đầu tạo 25 topic, các run sau 0–4.
- **26 trend, đọc cả 26:** đều là chuyện thật. Một trend còn mơ hồ (thi công vỉa hè cuối năm ở Hà Nội). **Bốn trend là bản trùng** của trend khác: đám cưới Bi Max, Đại hội Thể thao toàn quốc, Thân Nhơn cứu người, U-17 World Cup. Tức là 22 chuyện khác nhau.
- **Cụm bị bỏ, đọc 51 mẫu:** nhóm điểm "một chuyện" từ 0,15 trở xuống (22 mẫu) gần như đúng hết: tin tổng hợp, bóng đá chung, khuyến mãi, xổ số; sai rõ một cụm (nước thải ở Khánh Hòa). Nhóm trên 0,15 (29 mẫu, lấy các điểm cao nhất) có ít nhất 13 cụm là chuyện thật, như Bitcoin lao dốc, nổ khí gas, Warren Buffett qua đời, đàm phán thương mại Việt – Mỹ, em chồng sát hại chị dâu ở Đồng Nai.
- **Cả hai điểm yếu ở trên đều lặp lại với model của prod.** Topic trùng sinh ra khi cụm chứa 85% bài cũ và 98% bài của topic mà điểm "cùng chuyện" chỉ 0,65 (Thân Nhơn). Luật đề xuất nối đúng ca này và ca Đồng Nai, nhưng **cũng sẽ nối nhầm**: "người phụ nữ gãy chân khi chơi pickleball" trùng 74%/30% với topic pickleball ở Đại hội, và hai cặp vụ đánh người khác nhau ở TP.HCM trùng 77–83%/61–97%. Vì vậy phải đo trước khi đổi.
- **Facebook:** 7 trong 26 trend sẽ chưa đủ điều kiện mở ở thời điểm đó nếu bỏ bài Facebook.

Chuỗi này còn lộ một lỗi hiển thị: trend về 0 bài vẫn giữ nhãn "đang tăng". Đã sửa thành "đang giảm", trừ khi có nguồn đang sập.

## Chi phí

| Khoản | USD | Trần |
|---|---:|---:|
| OpenAI: thử prompt | ≈ 0,21 | |
| OpenAI: chuỗi A | ≈ 0,13 | |
| OpenAI: chuỗi E | ≈ 0,56 | |
| **OpenAI, tổng** | **≈ 0,90** | 1 |
| **Modal, cả tháng 12** | **13,16** | 15 |

- OpenAI tính từ số token ghi trong run nhân với đơn giá, chưa đối chiếu với hóa đơn.
- Modal lấy từ `modal billing summary`; gồm khoảng 7 USD đã dùng trước đợt này. Phần này nằm trong mức miễn phí hằng tháng nên hóa đơn là 0.
- App `trend-llm` đã tắt.

## Chạy lại

- Stack: xem đầu file [`compose.yaml`](compose.yaml).
- Tạo chuỗi: trang **Kiểm thử lịch sử** trên trang admin.
- Chấm: `experiments/ground-truth/README.md`, thư viện nhãn `sets/benchmark-66k-v2`. File JSON của từng chuỗi nằm trong `reports/` ở đó.
- Chép dữ liệu prod: [`prod-replay/copy_items.py`](prod-replay/copy_items.py), rồi chạy một lượt REPROCESS.
