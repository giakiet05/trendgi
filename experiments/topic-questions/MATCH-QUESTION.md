# Thử một cách hỏi khác cho câu "cụm này có phải topic cũ không"

Viết ngày 27/12/2026, **trước lời gọi đầu tiên** của câu hỏi mới. Phần dưới đây tới hết mục "Cách làm" không đổi sau đó.

## Vì sao thử

Với câu đang chạy, chỉ đổi Gemma sang Jev đã mất 38 trên 118 lần nối cụm đúng trong mẫu ở data prod (xem [REPORT.md](REPORT.md)). Bài này thử đúng **một** cách hỏi khác. Không đạt thì ghi không đạt rồi dừng, không có bản thứ hai.

## Câu hỏi mới

Trong lời gọi 1, mỗi câu `same_n` (chọn SAME hoặc NOT_SAME) được thay bằng một câu đúng/sai (`noul`). Phần bằng chứng, câu "một chuyện" và câu "quảng cáo" giữ nguyên từng chữ. Luật và ngưỡng 0,70 giữ nguyên; xác suất "đúng" thay cho xác suất SAME.

> Most posts of the new cluster are about the matter of existing topic {n}. The matter and the anchor posts were written when the topic began, so the cluster may show a later stage of it. A post is about the matter when it covers the same event, case, product, show or competition, including new developments, reactions, consequences, confirmation or denial, and another side of it. A post is not about the matter when it only shares the field, a person, an organisation or a place with it.

Lý do chọn, không dựa vào ca sai nào:

1. Câu cũ đòi hai bên giống nhau cả "main subject" lẫn "main matter". Danh tính topic thì viết một lần lúc mới sinh và không đổi, còn cụm thì đi tiếp theo thời gian. Câu mới hỏi việc cần biết: đa số bài có thuộc chuyện đó không.
2. Đây cũng là định nghĩa "cụm đúng chuyện" của bộ nhãn và của câu soát topic từng bài, nên ba chỗ dùng chung một thước đo.
3. "Đa số bài" đã bao gồm ý "cụm rộng chỉ chứa một phần chuyện này thì không tính" của câu cũ.

Tao đã biết từ lần trước rằng chuyện hiến tạng và Mr Pips mất nhiều nhất, và biết mức xác suất của hiến tạng. Vì vậy hai chuyện này không được tính vào kết luận.

## Chia hai nửa

- Chia theo chuyện, không theo cụm. Topic cùng tên, có nhãn "cùng" hoặc "một phần", hoặc kéo dài qua cả hai chuỗi thì là một chuyện.
- Xếp các chuyện theo số lần nối đúng mà câu cũ làm mất ở prod, rồi theo số ca. Cứ hai chuyện liền nhau thì tung đồng xu với seed 42 để chia mỗi nửa một chuyện. Chỉ chia một lần, kết quả ở `match_split.json`.
- **Nửa A** (39 chuyện, 340 ca): chỉ gọi 20 ca để kiểm kỹ thuật, tức là có đủ đáp án, đọc được, đếm được token. Không dùng để sửa câu chữ.
- **Nửa B** (39 chuyện, 284 ca: 265 cụm đã nối, 19 cụm từng thành topic mới): dùng để kết luận, chấm một lần.
- **Để riêng** (68 ca): hiến tạng và Mr Pips.

## Tiêu chí đạt, chỉ trên nửa B

So câu mới với câu cũ của chính Jev. Phải đạt cả năm.

1. **Lấy lại ít nhất một phần ba số lần nối đúng đã mất ở prod.** Nửa B có 62 cụm đúng, câu cũ nối được 43, mất 19. Câu mới phải nối đúng nhiều hơn câu cũ ít nhất 7. Tính số ròng: câu mới làm mất thêm cụm nào thì bị trừ.
2. **Không thêm quá 1 lần nối sai**, tính cả hai chuỗi và cả hai lần gom. Nối sai là: cụm có hơn nửa bài không thuộc chuyện mà vẫn được nối, hoặc cụm bị nối vào topic của chuyện khác. Câu cũ sai 8 lần.
3. **Không nuốt cụm nào từng đúng là topic mới.** Trong 19 cụm từng thành topic mới, không cụm nào bị nối vào chuyện khác nếu câu cũ không làm vậy. Câu cũ là 0.
4. **Hai câu còn lại không tệ đi.** Số cụm bị câu "một chuyện" xếp sai so với nhãn không tăng quá 2% số ca. Câu "quảng cáo" không có nhãn, nên số ca đổi bên ở mốc 0,70 không được quá 2%.
5. **Token vào không tăng quá 30%**, theo số nhà cung cấp tính tiền.

Báo thêm nhưng không quyết: số run được nối của từng chuyện ở bộ 66k, hai chuyện để riêng, và các cụm trùng được nối sớm.

## Cách làm

Trần 0,20 USD cho cả bài này. Ước tính: 20 ca kiểm 0,003, nửa B 0,050, phần để riêng 0,013 USD. Chỉ gửi bài đã nằm trong bộ thử cũ.

```bash
python3 match_question.py ask check $D/texts.json $D/match-answers --max-usd 0.20
python3 match_question.py ask B $D/texts.json $D/match-answers --max-usd 0.20
python3 match_question.py ask aside $D/texts.json $D/match-answers --max-usd 0.20
python3 match_question.py score B $D/answers $D/match-answers
```

---

# Kết quả

**Đạt cả năm tiêu chí.** Gọi ngày 27/12/2026, sau commit tiêu chí `050520c`. Nửa B chấm một lần, câu chữ và luật không sửa sau khi gọi. 369 lời gọi, 1.531.608 token vào, **0,064 USD** theo giá niêm yết. Mọi câu đều có trả lời.

| Tiêu chí, nửa B | Câu cũ | Câu mới | |
|---|---:|---:|---|
| 1. Nối đúng ở prod (trên 62), cần thêm ít nhất 7 | 43 | 53 | Đạt: lấy lại 10 trên 19 |
| 2. Nối sai, cả hai chuỗi, tối đa thêm 1 | 8 | 6 | Đạt |
| 3. Topic mới bị nuốt vào chuyện khác | 0 | 0 | Đạt |
| 4a. Câu "một chuyện" xếp sai so với nhãn | 25 | 25 | Đạt |
| 4b. Câu "quảng cáo" đổi bên | | 0 ca | Đạt |
| 5. Token vào | 1.181.482 | 1.167.049 | Đạt: giảm 1,2% |

## Hai chuyện để riêng, không tính vào kết luận

| Chuyện, bộ 66k | Cụm đúng | Câu cũ nối được | Câu mới nối được |
|---|---:|---:|---:|
| Cục Trẻ em lấy ý kiến hiến tạng | 52 | 8 | 52 |
| Mr Pips lừa đảo | 13 | 3 | 5 |

Hiến tạng hết hẳn. **Mr Pips vẫn mất 8 trên 13**, nên vẫn cần đếm riêng ở backtest.

## Chắc tới đâu

Các số dưới đây xem sau khi chấm, chỉ để đọc kết quả.

- **10 lần lấy lại đến từ 7 chuyện**, trong đó một chuyện góp 4 lần (nhân viên gác chắn cứu người). Prod không mất lại cụm đúng nào. Bộ 66k ở nửa B mất 1 trên 148 (iPhone Duo 48 còn 47).
- **Không chỉ do ca sát ngưỡng.** Bốn ca của chuyện gác chắn từ 0,16-0,25 lên 0,71-0,80. Nhưng 5 ca khác trong 10 vốn đã ở 0,62-0,69, nên có thể hỏi lại câu cũ cũng qua được. Mỗi câu chỉ hỏi một lần, dao động chưa đo.
- **Vẫn còn mất so với Gemma.** Ước cho cả chuỗi từ nửa B: câu cũ mất 18%, câu mới mất 12%. Mẫu nhỏ nên con số này thô.
- **Nối sai:** 18 cụm sai chuyện của prod ở nửa B đều không được nối, cao nhất 0,55. 529 lượt so với topic của chuyện khác cao nhất 0,29. Cả 8 lần sai của câu cũ và 6 lần sai của câu mới đều là chuyện Binance ở bộ 66k. Biên an toàn có hẹp lại: cụm sai chuyện của prod được cho điểm cao hơn trước (trung bình 0,18 lên 0,33, cao nhất 0,44 lên 0,55).
- **Phép thử 3 yếu:** chỉ 7 trên 19 cụm mới có nhãn khác chuyện với topic cũ gần nhất. Hai trong các cụm trùng được nối sớm vào đúng Đại hội Thể thao, là điều tốt.
- **Câu "một chuyện" vẫn dao động nhẹ** dù không đổi chữ nào: 4 trên 284 ca đổi bên, đều nằm trong khoảng 0,59-0,78. Một ca trong đó làm mất một topic đúng ở một run (Bầu cử giữa kỳ Mỹ, run 54: 0,78 xuống 0,68, từ tạo mới thành bị bỏ). Tiêu chí không bắt lỗi kiểu này.
- Nhãn do một mô hình đọc, chưa người nào soát. Bài thử giữ nguyên cụm và topic của chuỗi cũ, nên backtest mới cho biết hậu quả thật.

## Đề xuất

Dùng câu mới cho lời gọi 1 khi chạy Jev, giữ ngưỡng 0,70. Khi đưa vào code phải đổi hai chỗ: `questions_for` hỏi kiểu `noul` cho từng topic, và `LLMClusterJudge` đọc `noul` thay cho xác suất SAME; nhớ tăng `PROMPT_VERSION`. Nếu backtest chạy một model không có kiểu `noul` thì kết quả này không áp dụng.

Kết quả đầy đủ: [results/match.json](results/match.json).

## Dòng cho LOG.md

- [topic-questions, câu nối topic](topic-questions/MATCH-QUESTION.md): đổi câu "có phải topic cũ không" của Jev thành câu đúng/sai "đa số bài có thuộc chuyện này không". Tiêu chí viết trước, chấm trên nửa số chuyện chưa dùng: đạt, lấy lại 10 trên 19 lần nối đúng bị mất ở prod, nối sai 8 xuống 6, token không tăng. Hiến tạng 8 lên 52 trên 52 run, Mr Pips mới 5 trên 13. 0,064 USD.
