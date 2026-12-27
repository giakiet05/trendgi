# Centroid và từ khóa có nhận ra hai cụm cùng một chuyện không?

> Ngày 22/12/2026. Chỉ đọc dữ liệu prod, không gọi LLM. Script: [measure_pairs.py](measure_pairs.py).

## Câu hỏi

Ở lượt chưa có topic làm chốt, làm sao biết "Chung kết U17" là mảnh của "U17 World Cup", còn "CLB châu Âu" không phải mảnh của "Bóng đá Việt Nam"?

## Cách đo

- Dữ liệu: `run_clusters` của 3 run prod ngày 19/12 có đủ bốn cụm: `01a28df0` (71 cụm), `01a28e99` (78), `01a28f08` (74).
- Cosine trừ tâm: trừ trung bình centroid của run rồi chuẩn hóa.
- Từ khóa: cosine giữa các từ khóa c-TF-IDF lưu trên cụm.
- Đáp án gán tay sau khi đọc bài mẫu của bốn cụm.

## Kết quả

| Cặp | Đáp án | Cosine thô | Cosine trừ tâm | Từ khóa |
|---|---|---:|---:|---:|
| U17 World Cup – Chung kết U17 | Cùng chuyện | 0,980 | 0,84–0,85 | 0,11 |
| CLB châu Âu – Bóng đá Việt Nam | Khác | 0,992–0,993 | **0,91** | 0,00 |
| U17 World Cup – Bóng đá Việt Nam | Khác | 0,989–0,990 | **0,88–0,89** | 0,09–0,10 |
| U17 World Cup – CLB châu Âu | Khác | 0,985–0,986 | 0,84–0,85 | 0,00 |

- **Không ngưỡng cosine nào tách được:** hai cặp khác chuyện có điểm cao hơn cặp cùng chuyện.
- **Từ khóa gần như không tách được:** 0,11 so với 0,09–0,10. Cụm chung kết gồm bài tiếng Anh, Ả Rập, Pháp, Thái, nên ít trùng chữ với cụm tiếng Việt.
- **Cosine trừ tâm lọc ứng viên tốt:** ngưỡng 0,70 giữ lại 19–30 cặp trong 2.485–3.003 cặp mỗi run, và cặp cùng chuyện luôn nằm trong đó (hạng 5–7).

## Kết luận

Centroid và từ khóa hợp để chọn cặp đáng xét, không đủ để quyết định cùng chuyện.

## Giới hạn

- Chỉ một cặp cùng chuyện, lặp lại ở 3 run gần như cùng dữ liệu. Chưa đủ để chốt ngưỡng 0,70.
- Chưa thử so ở mức từng bài, tên riêng đã chuẩn hóa, reranker hay LLM.
