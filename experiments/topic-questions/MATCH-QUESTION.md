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
