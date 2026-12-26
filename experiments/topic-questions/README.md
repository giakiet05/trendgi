# Thử gói B (topic trùng) và gói C (cụm lẫn) bằng Jev 1.16

Bước 7a của [plan v0.9.24](../../docs/v0.9.24-plan.md): dựng bộ thử, nhãn, script và tiêu chí. **Chưa gọi model lần nào.** Lần gọi thật (7b) ước tính 0,25 USD, chờ Kiệt duyệt. Tiêu chí giữ nguyên, xem mục "Hai điểm phải chốt".

Tiêu chí ở mục "Tiêu chí đạt" viết ngày 27/12/2026, trước khi gán nhãn và trước khi có câu trả lời nào của Jev. Không đổi sau đó.

## Hỏi gì

Mọi câu đều hỏi Jev. Câu cũ và câu mới dùng cùng model, cùng bài, nên phần chênh lệch là do luật chứ không do model.

| Phần | Câu cũ | Câu mới |
|---|---|---|
| **B6.** Lời gọi 6, so hai topic đã có | Prompt đang chạy; topic "theo dõi" không được so; "một phần" thành "khác nhau" | Cùng prompt, cùng câu trả lời; đổi luật chọn cặp và luật đọc đáp án |
| **B2.** Lời gọi 2, cụm sắp thành topic mới | Lời gọi 1 đang chạy: cụm có cùng chuyện với topic cũ không | Prompt so cặp của lời gọi 6: topic cũ và cụm (cụm ghi "not described yet" vì chưa có danh tính) |
| **C1.** Lời gọi 1, cụm nối vào topic cũ | Cùng chuyện thì nối | Cùng câu trả lời; ở lần gom đầu, không phải một chuyện thì chưa nối |
| **C5.** Lời gọi 5, soát topic | Một câu ba đáp án | Mỗi bài một câu đúng/sai, code đếm |

- Prompt, cách bốc bài và luật cũ được gọi thẳng từ code pipeline (`apps/processor`), không chép lại.
- B6 và C1 chỉ khác nhau ở luật, nên mỗi ca chỉ hỏi một lần rồi tính cả hai luật.
- C5 đọc 30 bài ngẫu nhiên trong cụm cho cả hai kiểu. Bài lẻ không được đọc, nên phần này không đo ảnh hưởng của gói A.

## Luật mới, viết đủ chi tiết để tính

**So cặp (B6, B2).** Hỏi khi giống nhau từ 0,85, chung từ 30% số bài, hoặc trùng tên. Topic đang "theo dõi" cũng được so.

| Jev trả lời | Chung từ nửa số bài của topic nhỏ hơn | Chung ít hơn |
|---|---|---|
| Cùng chuyện từ 70% | Gộp | Gộp |
| Cùng chuyện + một phần từ 70% | Gộp | Để riêng, run sau hỏi lại |
| Khác nhau từ 70% | Để riêng, không hỏi lại | Để riêng, không hỏi lại |
| Còn lại | Để riêng, run sau hỏi lại | Để riêng, run sau hỏi lại |

"Chung" đo như pipeline đang đo: mọi bài hai topic từng giữ trong 7 ngày, gồm cả bài lẻ. Số tính trên bài trong cụm được báo kèm.

**Hỏi trước khi tạo topic (B2).** Hỏi khi cụm của topic cũ ở lần có cụm gần nhất giữ từ nửa số bài của cụm mới. Gộp thì cụm được nối vào topic cũ.

## Tiêu chí đạt

"Mốc" là số đã có của Gemma trong plan, không đổi.

### Gói B

1. **Topic thừa còn lại ở run cuối của `overhaul3-prod` tối đa 5** (mốc 10), tính bằng cách chạy lại lần lượt từng run với đáp án của Jev.
2. **Không gộp cặp nào có nhãn "khác chuyện"**, ở cả B6 và B2, trên cả hai chuỗi.

Báo thêm để biết phần nào có ích, không dùng để quyết định đạt: bật từng phần của luật mới (cho topic "theo dõi" vào so, tên trùng, luật "một phần", hỏi trước khi tạo). Phần nào không bớt được topic thừa nào thì đề xuất bỏ.

### Gói C

Hai phần được quyết riêng, phần nào không đạt thì bỏ phần đó.

**C1, siết việc nối cụm.** Đạt khi có cả ba:

1. Trên data prod, trong các cụm của lần gom đầu, số cụm bị nối sai giảm ít nhất một nửa so với luật cũ.
2. Trên data prod, số cụm đúng chuyện bị mất tối đa 5% số cụm đúng chuyện mà luật cũ nối được.
3. Trên bộ 66k, không chuyện có nhãn nào mất cụm ở nhiều hơn 10% số run so với luật cũ (mất đúng một run thì không tính).

**C5, đổi câu soát topic.** Đạt khi có cả hai:

1. Số topic lẫn được cho "đạt" giảm ít nhất một nửa so với câu cũ. Nếu câu cũ cho đạt nhầm dưới 4 topic thì chỉ cần câu mới không nhiều hơn.
2. Số topic đúng chuyện không được "đạt" không tăng quá 5% số topic đúng chuyện.

**Cả gói, bám mục 4 của plan.** Trong 11 trend lẫn, ít nhất 3 trend phải bị chặn, và tối đa 1 trong 34 trend sạch bị chặn. Một trend bị chặn khi có ít nhất một trong hai:

- ở run mở trend, câu soát mới không cho "đạt" (topic không đạt thì không mở được trend);
- ở run đông nhất, mọi cụm của topic đều không được nối nữa.

Con số 57/70 và 11/12 của bộ 66k chỉ đo được bằng backtest, nên điều 3 của C1 là phép thay thế gần nhất.

## Nhãn

- **Bộ 66k:** nhãn của `experiments/ground-truth/sets/benchmark-66k-v2`. Một cụm đúng chuyện khi hơn nửa số bài mang nhãn chuyện của topic. Topic không có chuyện tương ứng trong bộ nhãn thì không chấm.
- **Data prod:** một người đọc (mô hình ngôn ngữ, không phải người thật), chưa ai soát. Cách đọc ghi ở phần "Cách gán nhãn". Bảng ngắn để soát: [labels/REVIEW.md](labels/REVIEW.md).
- **Ca mơ hồ** được đánh dấu và loại khỏi phần chấm. Với cụm và topic: mơ hồ là khi các bài không chắc đủ để lật kết quả "hơn nửa".

## Cách gán nhãn

Nhãn commit trước khi có câu trả lời nào của Jev. Người đọc có thấy câu trả lời cũ của Gemma và kết luận "sạch/lẫn" của lần đọc trước khi dựng bộ thử, nên nhãn không hoàn toàn mù.

- **Bài (`labels/posts.json`):** 3.668 cặp topic và bài của 69 topic prod. 2.013 bài được đọc từng bài, phần lớn chỉ đọc 75 đến 110 ký tự đầu, ca khó đọc 260 ký tự. 1.655 bài còn lại có từ khóa rất riêng của chuyện (ví dụ "hormuz", "than nhon", "vinfuture") nên được nhận là đúng chuyện mà không đọc.
- Một bài đúng chuyện khi nó nói về `matter` của topic, kể cả phản ứng và hệ quả trực tiếp. Bài cùng lĩnh vực nhưng khác việc là không đúng. Bài không đủ chữ để biết là "không rõ".
- **Cặp (`labels/pairs.json`):** 86 cặp topic, đọc tên, `matter` và khoảng 12 bài mỗi bên. Khóa `duplicates` là 8 nhóm trùng của prod, dùng để đếm topic thừa.
- **Bộ 66k (`labels/benchmark.json`):** chép từ bộ nhãn có sẵn bằng `build_labels.py`. Bài không có trong bộ nhãn thì tính là "không rõ".

## Bộ thử

| Phần | Số ca | Có gì |
|---|---|---|
| Cặp topic, lời gọi 6 | 639 lượt so, 79 cặp | Mọi cặp luật mới có thể hỏi, ở mọi run: 605 lượt của prod, 34 lượt của bộ 66k |
| Cụm sắp thành topic, lời gọi 2 mới | 38 | 30 ca luật mới sẽ hỏi, thêm 8 ca dễ nhầm mà luật không hỏi (chỉ để tham khảo) |
| Cụm nối vào topic, lời gọi 1 | 659 | Prod: 82 cụm được nối dù không phải một chuyện, 82 cụm một chuyện, 8 cụm của trend lẫn, 5 cụm chỉ để xét trend. Bộ 66k: 482 cụm |
| Topic, lời gọi 5 | 311 | Prod 205 lượt topic và run, bộ 66k 106 |

- 86 cặp có nhãn: 43 khác chuyện, 24 cùng chuyện, 18 một phần, 1 không chấm.
- Prompt dựng lại trùng từng chữ với prompt pipeline đã gửi ở 683 trên 692 lời gọi cụm và ở cả 26 lần so cặp đã lưu (đối chiếu khóa cache trong Mongo lab). 9 cụm còn lại được pipeline hỏi hai lần (lần hai so với topic từng bị gỡ) rồi ghi chung một dòng; tách ra thì cũng khớp.
- Chạy lại luật cũ với đáp án Gemma ra đúng 25 lần hỏi, 5 lần gộp và 10 topic thừa của mốc.

## Chi phí

`run_jev.py --dry-run`, ước tính cao hơn thực tế một chút (2,8 ký tự một token, đo trên `experiments/decision-models`):

| Câu hỏi | Lời gọi | Token vào | USD |
|---|---:|---:|---:|
| Cụm (lời gọi 1) | 693 | 2.805.582 | 0,118 |
| Cặp topic (lời gọi 6) | 525 | 982.513 | 0,041 |
| Cụm và topic cũ, chưa có danh tính | 38 | 68.762 | 0,003 |
| Cụm và topic cũ, có danh tính (để chẩn đoán) | 38 | 69.539 | 0,003 |
| Soát topic, câu cũ | 309 | 933.931 | 0,039 |
| Soát topic, mỗi bài một câu | 309 | 1.203.199 | 0,051 |
| **Tổng** | **1.912** | **6.063.526** | **0,25** |

**Luật mới của gói B hỏi bao nhiêu mỗi run** (tính bằng code, giả định đáp án đúng như nhãn):

| Chuỗi | Luật cũ, cả chuỗi | Luật mới, cả chuỗi | Trung bình mỗi run | Run nhiều nhất |
|---|---:|---:|---:|---:|
| Prod, 28 run | 24 | 116 (29 lần trước khi tạo topic) | 4 | 9 |
| Bộ 66k, 59 run | 1 | 5 | 0,1 | 1 |

116 lần hỏi tốn khoảng 0,01 USD cho cả chuỗi. Nếu Jev không bao giờ trả lời chắc chắn thì trần là 605 lần so cặp ở prod.

## Trần của bài thử: nếu Jev trả lời đúng hết

`python3 score.py --oracle` thay đáp án bằng nhãn.

| Tiêu chí | Kết quả khi đúng hết | Đạt được không |
|---|---|---|
| B1, topic thừa tối đa 5 | 0 | Được |
| B2, không gộp cặp khác chuyện | 0 cặp | Được |
| C1, ba điều | Cụm nối sai 26 xuống 0, không mất cụm đúng | Được |
| C5, hai điều | Không nhầm | Được |
| **Cả gói C: chặn từ 3 trend lẫn, tối đa 1 trend sạch** | **Chặn 1 trend lẫn và 3 trend sạch** | **Không** |

## Hai điểm phải chốt

Tiêu chí đã viết trước nên không tự sửa. Hai điểm dưới đây lộ ra khi chạy thử script chấm với đáp án đúng hết và với đáp án cũ của Gemma, trước khi hỏi Jev.

1. **Điều "cả gói C" không thể đạt, dù model đúng hết.** Mười một trend được gọi là "lẫn" theo cách đọc 14 bài trong 24 giờ, gồm cả bài lẻ. Bước soát thì đọc bài trong cụm của cả 7 ngày. Đọc theo kiểu đó thì ở run mở trend, cả mười trend có bài để đọc đều đúng chuyện hơn nửa. Đề xuất: bỏ điều này khỏi phần quyết định, báo kèm số liệu, và đo số trend lẫn ở đợt backtest.
2. **Điều 2 của C1 (mất tối đa 5% cụm đúng) tính trên mẫu hay trên cả chuỗi?** Mẫu lấy hết 82 cụm nối thoáng nhưng chỉ lấy 90 trên 1.202 cụm còn lại, nên tỉ lệ mất trên mẫu bị thổi lên. Với đáp án cũ của Gemma: mất 16 trên 118 cụm, tức 13,6% trên mẫu, nhưng ước cho cả chuỗi chỉ 1,4%. Script báo cả hai. Khi chưa chốt thì dùng số trên mẫu, là số khắt khe hơn. Đề xuất: dùng số của cả chuỗi.

**Đã chốt 27/12/2026, trước câu trả lời đầu tiên của Jev: giữ nguyên tiêu chí.** Điều "cả gói C" vẫn tính và báo là không đạt được bằng cách thử này. Điều 2 của C1 dùng số trên mẫu, báo kèm số ước cho cả chuỗi. Báo cáo so ba mức: Gemma với câu cũ (đã lưu), Jev với câu cũ, Jev với câu và luật mới.

## Phát hiện khi dựng bộ thử

1. **Luật mới của lời gọi 1 chỉ chạm 50 trên 82 cụm nối thoáng.** 32 cụm còn lại nằm ở lần gom hai nên không đổi gì. Trong 82 cụm có 34 cụm sai chuyện, 37 cụm thật ra đúng chuyện, 11 cụm không rõ.
2. **Cụm bị giữ lại chưa chắc được cứu ở lần gom hai.** Ở chuỗi đã chạy, topic có cụm chính bị bỏ ở lần đầu thì lần hai lấy lại được 219 trên 374 lần ở prod, 41 trên 61 lần ở bộ 66k. Bài thử không mô phỏng được việc này nên tính là mất.
3. **Halloween và Pháp không nằm trong nhóm được cứu nhờ nối thoáng ở `overhaul3-regroup`.** Vì vậy bộ thử lấy mọi cụm đã nối của bộ 66k thay vì chỉ hai chuyện này.
4. **"Chung từ nửa số bài" rất hay đúng cả với hai chuyện khác hẳn.** Kim Jong Un và Bitcoin chung 79%, hai vụ án ở Đồng Nai chung 94%, Giáng sinh và Tết chung 98%. Luật "một phần thì gộp" vì vậy dựa hết vào việc Jev nói "khác nhau".
5. **Luật "một phần" gộp cả những cặp chưa chắc nên gộp.** Khi đáp án đúng hết, nó gộp máy bay TP-150 vào Triển lãm Quốc phòng, bóng chuyền vào Đại hội, và gộp "Kỷ niệm 80 năm" (rộng) vào "Lời thề non sông" (hẹp) vì topic cũ hơn được giữ. Bỏ luật này thì còn 1 topic thừa thay vì 0.
6. **Hai phần không bớt topic thừa nào ở run cuối khi đáp án đúng hết:** hỏi vì trùng tên, và hỏi trước khi tạo topic. Hỏi trước khi tạo chỉ giúp topic trùng không kịp hiện ra. Kết luận chờ đáp án thật.
7. **Trùng tên nhưng khác môn bị hỏi mãi.** Topic cờ và topic Đại hội không chung bài, nên đáp án "một phần" không gộp và run nào cũng hỏi lại. Tốn không đáng kể.
8. **Lỗi nhỏ của code đang chạy, chưa sửa vì pipeline đang khóa:** topic vừa hết "theo dõi" ở run này vẫn bị loại khỏi so cặp thêm một run.

## Giới hạn

- Một người đọc, chưa ai soát. Khoảng 45% nhãn bài dựa vào từ khóa.
- Chạy lại từng run chỉ đổi việc gộp topic. Cụm, bài và kết quả soát giữ như chuỗi đã lưu.
- Khi cụm nhập vào một topic cũ mà topic đó cũng vừa được gộp, script coi là nhập vào topic còn sống.
- Số "chung" gồm cả bài lẻ. Nếu gói A bỏ bài lẻ thì xem dòng `new_counting_cluster_posts_only` trong báo cáo.
- Câu cũ của C5 đọc bài trong cụm, còn pipeline đang đọc cả bài lẻ, nên số của nó không so thẳng với kết quả soát đã lưu.
- Xác suất dao động giữa các lần hỏi không được đo; mỗi câu hỏi một lần.

## Chạy lại

Bài gốc, dữ liệu chuỗi và câu trả lời thô nằm ngoài repo (repo công khai). `D` là một thư mục ngoài repo.

```bash
mkdir -p $D/base && for s in overhaul3-prod overhaul3-regroup; do echo $s | docker exec -i overhaul-processor-1 python -c "$(cat export_base.py)" > $D/base/$s.json; done
python3 build_cases.py $D/base && python3 build_labels.py $D/base
python3 document_ids.py | docker exec -i overhaul-processor-1 python -c "$(cat export_texts.py)" > $D/texts.json
python3 -m unittest
python3 run_jev.py $D/texts.json $D/answers --dry-run
python3 score.py --oracle
```

Lần gọi thật, **chỉ chạy khi Kiệt duyệt** (dừng khi tổng tiền chạm trần, chạy lại thì đi tiếp chỗ dở):

```bash
SANDBASE_API_KEY=... python3 run_jev.py $D/texts.json $D/answers --max-usd 0.50
python3 score.py $D/answers
```

## Dòng cho LOG.md

- [topic-questions](topic-questions/README.md): bộ thử gói B (topic trùng) và gói C (cụm lẫn) cho Jev 1.16, 639 lượt so cặp, 697 cụm, 311 lượt soát topic, nhãn đọc tay. Chưa gọi model; ước tính 0,25 USD. Một tiêu chí của gói C không đạt được dù model đúng hết, phải chốt lại trước khi gọi.
