# Thử gói B (topic trùng) và gói C (cụm lẫn) bằng Jev 1.16

Bước 7a của [plan v0.9.24](../../docs/v0.9.24-plan.md): dựng bộ thử, nhãn, script và tiêu chí. **Chưa gọi model lần nào.** Lần gọi thật (7b) chờ Kiệt duyệt.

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
