# Topic ổn định đến đâu giữa hai run liền nhau (22/12/2026)

## Câu hỏi

Hai run liền nhau có phần lớn bài trùng nhau. Vậy bài có giữ nguyên topic không?

## Cách đo

- 6 run prod, từ 19/12 13:59 đến 20/12 22:00 UTC, chỉ đọc (`fetch_runs.py`).
- Lấy mẫu khoảng 1/16 số bài mỗi run (ID bản ghi bắt đầu bằng `0`), khoảng 3.200 đến 3.360 bài.
- Chỉ xét từng topic khi có ít nhất 15 bài mẫu, tức khoảng 240 bài thật trở lên.

## Kết quả

| Chỉ số, 5 cặp run liền nhau | Khoảng |
|---|---|
| Bài của run sau đã có ở run trước | 92,8–98,3% |
| Bài có topic ở cả hai run: giữ đúng topic | 89,6–93,5% |
| Bài chung: từ có topic thành outlier | 3,6–7,1% |
| Bài chung: từ outlier vào topic | 3,1–10,2% |
| Topic điển hình (trung vị) giữ lại | 90–95% số bài |
| Topic mất hơn nửa số bài | 15/241 lượt (6%) |

Ca bóng đá:

- 20/12 10:00: CLB châu Âu và bóng đá Việt Nam dính thành một cụm 1.867 bài. MATCH vẫn chia bài về hai topic cũ. Run sau hai cụm lại tách.
- 20/12 22:00: U17 và bóng đá Việt Nam dính thành một cụm 811 bài. MATCH cũng chia về hai topic.
- Theo dõi 46 bài mẫu của U17: từ 19/12 22:00 có 9 bài sang topic bóng đá Việt Nam và phần lớn ở lại đó.

## Kết luận

Đa số topic ổn định. Vấn đề nằm ở một số ít topic đổi mạnh mỗi run, và ở nhóm bài ranh giới bị chuyển topic rồi không quay về.

## Giới hạn

Chỉ 6 run trong 1,5 ngày, thuật toán Valley Carve, không đo topic nhỏ dưới khoảng 240 bài, không có nhãn người để biết bài chuyển topic là đúng hay sai.
