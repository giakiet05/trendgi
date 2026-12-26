# Thử topic trùng và cụm lẫn bằng Jev 1.16

**Gói B không đạt, vì gộp nhầm đúng một cặp. Gói C không đạt trọn: phần đổi câu soát topic (C5) đạt, phần siết nối cụm (C1) đạt trên giấy nhưng gần như vô ích, và không trend lẫn nào bị chặn.** Bài thử còn lộ một rủi ro lớn hơn cả hai gói: chỉ đổi Gemma sang Jev đã làm mất khoảng 16% số lần nối cụm đúng ở data prod.

Chạy 27/12/2026, `typesafe/jev-1.16` qua Sandbase. 1.912 lời gọi, 6.271.680 token vào, **0,263 USD** tính theo giá niêm yết. Mọi câu đều có trả lời. Nhãn và tiêu chí commit trước câu trả lời đầu tiên (`10fea51`, `cb6e64b`), không sửa sau đó. Nhãn do một mô hình đọc, chưa người nào soát.

**Cập nhật cùng ngày:** đã thử một cách hỏi khác cho rủi ro này, đạt tiêu chí và lấy lại hơn nửa số lần nối đúng ở nửa dùng để chấm. Xem [MATCH-QUESTION.md](MATCH-QUESTION.md).

## Kết quả theo tiêu chí viết sẵn

| Tiêu chí | Kết quả | |
|---|---|---|
| B1. Topic thừa ở run cuối tối đa 5 | 1 | Đạt |
| B2. Không gộp cặp khác chuyện | Gộp nhầm 1 cặp | **Không đạt** |
| C1.1. Cụm nối sai giảm ít nhất nửa | 1 xuống 0 | Đạt |
| C1.2. Mất tối đa 5% cụm đúng | Mất 3 trên 80 (3,75%; ước cho cả chuỗi 1,9%) | Đạt |
| C1.3. Bộ 66k không mất cụm ở quá 10% số run | Nhiều nhất 1 run | Đạt |
| C5.1. Topic lẫn được cho đạt giảm ít nhất nửa | 6 xuống 3 | Đạt, vừa đúng ngưỡng |
| C5.2. Topic đúng bị đánh trượt không tăng quá 5% | 7 xuống 3 | Đạt |
| Cả gói C. Chặn ít nhất 3 trend lẫn | 0 | **Không đạt** |
| Cả gói C. Chặn tối đa 1 trend sạch | 1 (TECHFEST) | Đạt |

Điều "chặn ít nhất 3 trend lẫn" không thể đạt bằng cách thử này: trả lời đúng hết cũng chỉ chặn được 1. Đã ghi trong README trước khi gọi.

## Phần nào nhờ model, phần nào nhờ câu hỏi và luật

| | Gemma, luật cũ | Jev, luật cũ | Jev, luật mới | Nhờ đâu |
|---|---:|---:|---:|---|
| Topic thừa ở run cuối | 10 | 11 | 1 | Luật mới |
| Cặp khác chuyện bị gộp | 0 | 0 | 1 | Luật mới |
| Cụm nối sai ở lần gom đầu (trên 26) | 26 | 1 | 0 | Model |
| Cụm đúng nối được (trên 118) | 118 | 80 | 77 | Model làm mất |
| Topic lẫn được cho đạt (trên 44) | 5 | 6 | 3 | Câu hỏi mới |
| Topic đúng bị đánh trượt (trên 244) | 29 | 7 | 3 | Phần lớn nhờ model |

- Cột Gemma ở hai dòng cụm luôn là tối đa, vì bộ thử chỉ lấy cụm mà chuỗi cũ đã nối. Jev có thể nối đúng những cụm Gemma bỏ qua, nhưng bài này không đo được.
- Cột Gemma ở hai dòng topic đọc cả bài lẻ, hai cột Jev chỉ đọc bài trong cụm. Nên phần "nhờ model" ở đó lẫn cả phần nhờ bỏ bài lẻ.

## Rủi ro lớn nhất: Jev khắt khe hơn ở câu "cụm này có phải topic cũ không"

Giữ nguyên luật và ngưỡng 70%, chỉ đổi model:

- **Data prod:** mất 38 trên 118 lần nối đúng trong mẫu. Mẫu cố ý lấy nhiều cụm lẫn; ước cho cả chuỗi là **15,7%**.
- **Bộ 66k,** số run chuyện còn được nối đúng:

| Chuyện | Gemma | Jev |
|---|---:|---:|
| Cục Trẻ em lấy ý kiến hiến tạng | 52 | **8** |
| Mr Pips lừa đảo | 13 | **3** |
| Apple ra mắt iPhone Duo | 51 | 48 |
| Pháp xảy ra bạo loạn | 58 | 56 |
| California Fitness, Olympia | 39 và 28 | 38 và 27 |
| Sáu chuyện còn lại, có Halloween và BIGBANG | giữ nguyên | giữ nguyên |

**Vì sao mất:** ở chuyện hiến tạng, Jev chắc 99% cụm chỉ nói một chuyện, nhưng ở 44 run bị mất chỉ cho dưới 70% (cụm chính: 33% tới 68%) là cùng topic cũ. Theo luật hiện tại, cụm như vậy thành **topic mới**, tức là có thêm topic trùng. Cụm vừa không khớp topic cũ vừa không phải một chuyện thì bị bỏ.

**Chưa biết hậu quả thật.** Các run được xét riêng, nên nếu run 12 tạo topic mới thì run 13 có thể nối vào topic đó. Lời gọi 6 mới cũng có thể gộp lại. Phải chạy pipeline mới biết. Tao không chỉnh ngưỡng, vì chỉnh sau khi thấy số là chế thêm luật.

## Gói B

- **Lời gọi 6 rất tốt.** Cả 368 lượt so cặp khác chuyện đều được Jev trả lời "khác nhau". Trong 121 lượt cùng chuyện, 104 lượt trả lời "cùng", 12 lượt "một phần", 5 lượt "khác".
- **Cặp gộp nhầm đến từ lời gọi 2:** vụ người phụ nữ ở Hải Phòng gãy chân khi chơi pickleball bị nhập vào "Pickleball tại Đại hội Thể thao". Jev nói 79% là một phần của nhau, và hai bên chung 72% số bài nên luật "một phần" cho gộp.
- Khi cho Jev xem danh tính đã viết của topic mới, nó trả lời 99% là khác chuyện. Lúc chưa có danh tính, câu hỏi thiếu thông tin.

Từng phần của luật mới, chạy lại trên data prod. **Hai dòng cuối được thử sau khi đã thấy đáp án**, nên chỉ là gợi ý:

| Biến thể | Topic thừa | Gộp nhầm | Số lần hỏi |
|---|---:|---:|---:|
| Luật mới đủ phần | 1 | 1 | 119 |
| Bỏ hỏi trước khi tạo topic | 1 | **0** | 103 |
| Bỏ hỏi vì trùng tên | 1 | 1 | 92 |
| Bỏ cho topic "theo dõi" vào so | 1 | 1 | 61 |
| Bỏ luật "một phần" | 3 | 0 | 190 |
| Chỉ lời gọi 6, bỏ luôn hỏi vì trùng tên | 1 | **0** | 76 |
| Chỉ lời gọi 6, không so topic "theo dõi" | 7 | 0 | 41 |

- Hỏi trước khi tạo topic và hỏi vì trùng tên không bớt được topic thừa nào. README đã ghi trước là phần như vậy thì đề xuất bỏ.
- Khi đã bỏ hỏi trước khi tạo, bắt buộc phải cho topic "theo dõi" vào so, nếu không còn 7 topic thừa.
- Luật "một phần" vẫn gộp TP-150 vào Triển lãm Quốc phòng và bóng chuyền vào Đại hội. Nhãn của các cặp này là "một phần", không tính là nhầm.

## Gói C

- **C1:** với Jev, luật cũ chỉ còn nối sai 1 cụm, vì Jev đã tự chặn. Siết thêm thì bớt được 1 cụm sai và mất thêm 3 cụm đúng. Đạt tiêu chí nhưng không đáng thêm.
- **C5:** câu "từng bài một" đúng 96,8% số bài có nhãn (8.478 trên 8.761) và bớt cả hai loại lỗi. Số ca ít: 6 xuống 3 và 7 xuống 3. Hầu hết các ca khác nhau nằm sát mức một nửa số bài, nên hỏi lại có thể đổi vài ca.
- **Trend lẫn:** không trend nào bị chặn. TECHFEST là trend sạch duy nhất bị chặn, ở run mở trend.

## Đề xuất

1. **Gói B: không đưa nguyên gói.** Nếu Kiệt đồng ý tách, chỉ đưa lời gọi 6 mới, có so cả topic "theo dõi" và có luật "một phần", bỏ lời gọi 2 mới và bỏ hỏi vì trùng tên. Bản tách này được chọn sau khi thấy kết quả, nên backtest mới là bằng chứng thật.
2. **Gói C: đưa C5, bỏ C1.** Đừng kỳ vọng C5 làm giảm số trend lẫn; bài thử không cho thấy điều đó.
3. **Trước backtest, xử lý rủi ro ở lời gọi 1.** Có hai đường, Kiệt chọn:
   - Giữ Jev và chấp nhận, backtest đếm riêng số topic trùng của chuyện hiến tạng và Mr Pips.
   - Thử nhỏ trước, khoảng 0,12 USD: chỉ đổi cách hỏi câu "có phải topic cũ không" của lời gọi 1, viết tiêu chí trước, chấm trên chính 659 cụm này.

## Giới hạn

- Nhãn do một mô hình đọc, chưa người soát. Nếu Kiệt sửa nhãn thì chấm lại từ câu trả lời đã lưu, không tốn tiền.
- Mỗi câu hỏi một lần, chưa biết Jev dao động bao nhiêu giữa các lần hỏi.
- Bài thử giữ nguyên cụm, bài và topic của chuỗi cũ. Cụm bị bỏ có thể được cứu ở lần gom hai, và cụm mới tạo có thể được gộp lại; cả hai chưa mô phỏng.
- Số bài chung giữa hai topic đang tính cả bài lẻ. Tính riêng bài trong cụm thì gói B cho kết quả y hệt.

## Chạy lại

Kết quả đầy đủ ở [results/score.json](results/score.json) và [results/compare.json](results/compare.json). Câu trả lời thô không có trong repo.

```bash
python3 score.py <thư mục câu trả lời>
python3 compare_models.py <thư mục câu trả lời>
```

## Dòng cho LOG.md

- [topic-questions](topic-questions/REPORT.md): thử gói B và C bằng Jev 1.16, 1.912 lời gọi, 0,263 USD. Gói B không đạt (topic thừa 10 xuống 1 nhưng gộp nhầm 1 cặp ở bước hỏi trước khi tạo topic); C5 đạt, C1 gần như vô ích, không trend lẫn nào bị chặn. Đổi Gemma sang Jev làm mất khoảng 16% số lần nối cụm đúng, chuyện hiến tạng ở bộ 66k từ 52 run còn 8.
