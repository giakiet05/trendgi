# Gom lại phần bị bỏ

25/12/2026. Câu hỏi: gom thêm một lần các bài lẻ và cụm bị bỏ thì có thêm chuyện thật không, mà không làm hỏng topic đang tốt?

## Kết luận

- **Có, rõ nhất trên data prod.** Bốn run cho thêm 12 chuyện thật đủ nóng để mở trend.
- **Gemma lọc được phần rác.** Trong 155 cụm nóng, nó nhận 18 và loại 137. Đọc tiêu đề thì cả 18 đều là chuyện hoặc dịp có thật.
- **Kết quả ổn định:** chạy hai lần trên đủ 59 run, giống nhau 59/59.
- **Đã bật mặc định.** Chuỗi 59 run có LLM đạt 57/70, thêm hai trend thật, không chỉ số nào tệ đi ([kết quả](../../docs/pipeline-overhaul-1/goal-3-report.md#bật-gom-lại-phần-bị-bỏ)).

## Vì sao cần

UMAP nén cả cửa sổ xuống 5 chiều, nên chuyện nhỏ bị ép dính vào đám đông cùng lĩnh vực. Bỏ các topic lớn ra rồi nén lại từ vector gốc thì phần còn lại tách rõ hơn.

Hai cách cũ không làm được việc này. Bản legacy chỉ gắn bài lẻ vào cụm gần nhất. `burst_pass` ([ADR-0036](../../docs/adr/0036-burst-pass-and-dimension-reduction-options.md)) lấy cả bài trong cụm tốt và dùng lại vector đã nén.

## So cách gom

20 run của `overhaul3-gemma`, cỡ cụm 40. "Tách được" là sự kiện có nhãn còn từ 40 bài trong phần bị bỏ, và có một cụm mà từ 60% số bài là của nó.

| Cách | Tách được | Cụm mỗi run | Giống nhau ở cả ba seed |
|---|---:|---:|---:|
| **UMAP + HDBSCAN** | **33,3/54** | 45 | 75% |
| UMAP + HDBSCAN `leaf` | 36,0/54 | 54 | 73% |
| Gom theo cây, ngưỡng 0,4 | 27/54 | 17 | Không dùng seed |
| Gom theo cây, ngưỡng 0,5 | 25/54 | 26 | Không dùng seed |
| Gom theo cây, ngưỡng 0,6 | 22/54 | 31 | Không dùng seed |

Chọn dòng đầu. `leaf` tách nhiều hơn một chút nhưng xé nhỏ chuyện đang nóng: 1,3 lượt đủ nóng so với 2,7.

## Data prod

Chuỗi `overhaul-e-prod`, run 2, 5, 8, 11. Phần bị bỏ có 26–32 nghìn bài và ra 176–231 cụm con mỗi run; chỉ 15–27 cụm đủ nóng để hỏi LLM. Gemma nhận 14 cụm, là 12 chuyện:

| Chuyện | Gom lại thấy ở run | Chuỗi cũ có trend ở run |
|---|---:|---:|
| Tạm hoãn xuất cảnh do nợ thuế | 2 | 7 |
| Fed tăng lãi suất | 2 | 9 |
| Pickleball tại Đại hội Thể thao | 2 | 6 |
| Miss Grand All Stars | 5 | 6 |
| Gãy chân khi chơi pickleball ở Hải Phòng | 8 | 10 |
| Nổ khí gas ở TP.HCM | 2 | Có topic, không có trend |
| Miền Bắc nóng bất thường giữa đông | 2 | Không có topic |
| Trang trí Giáng sinh 2026 | 2 | Không có topic |
| Nhà thờ Đức Bà lên đèn | 5 | Không có topic |
| Triệt phá nhóm livestream khiêu dâm | 5 | Không có topic |
| Việt – Mỹ xong đàm phán thương mại | 8 | Không có topic |
| Chủ tịch Quốc hội thăm Kazakhstan | 11 | Không có topic |

Chỉ đo 4 trong 11 run, nên "thấy ở run" có thể còn sớm hơn. Chuỗi cũ dùng luna và luật cũ.

## Bộ 66k

- Gemma nhận 4/72 cụm nóng ở 9 run: California Fitness (run 17, chuỗi thật mở ở run 20), trốn trại A2 (run 56, chuỗi thật không có trend), công ty giày giải thể, Chủ tịch Quốc hội Lào.
- Lợi ít hơn prod vì dữ liệu nhỏ hơn và không có Facebook.

## Chưa bắt được

- **Bốc đầu xe ở Hồ Hoàn Kiếm** và **bà nội bạo hành cháu ở Đồng Nai**: có cụm riêng đủ nóng, nhưng Gemma chấm "không phải một chuyện".
- **Rơi máy bay ở Florida:** bộ 66k, run 54, cũng bị loại.

## Giới hạn

- LLM được hỏi từng cụm riêng, không kèm topic cũ. Chuỗi thật còn phải soát topic và so với topic có sẵn.
- "Đúng" là đọc tay các bài gần tâm, chưa đọc hết cụm.
- 9 run bộ 66k và 4 run prod, một seed ở phần hỏi LLM.

## Chi phí

- **CPU:** 6–46 giây mỗi run ở bộ 66k.
- **LLM:** thêm khoảng 6 lời gọi mỗi run ở bộ 66k và 15–27 ở prod, trong khi cụm chính của prod khoảng 100 lời gọi. Có thêm lời gọi soát cho topic mới.
- **Lần đo này:** khoảng 0,55 USD Modal.

## Chạy lại

[regroup_leftovers.py](regroup_leftovers.py) so các cách gom, không dùng LLM. [judge_leftovers.py](judge_leftovers.py) hỏi LLM về cụm nóng. Cả hai chỉ đọc database. Câu trả lời: [results/leftovers-judged.json](results/leftovers-judged.json).
