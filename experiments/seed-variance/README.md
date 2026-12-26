# Đổi seed thì cụm dao động bao nhiêu, và vì sao 6 cụm bị dính

> Bước 1 của [plan v0.9.24](../../docs/v0.9.24-plan.md#5-thứ-tự-làm). Cách đo dưới đây viết và commit **trước** khi chạy seed khác 42. Trước đó chỉ đọc tay các cụm đang có và chạy lại seed 42 để kiểm kỹ thuật. Kết quả ở `REPORT.md`.

## Giữ nguyên gì, đổi gì

Giữ nguyên bài, vector đã lưu, phép trừ tâm, UMAP (10 láng giềng, 5 chiều), HDBSCAN (100 bài, `min_samples` 5, `eom`), và dùng đúng hàm của processor. **Chỉ đổi seed.** Không gọi LLM, chỉ đọc Mongo lab.

**Kiểm trước:** seed 42 phải ra y hệt cụm đã lưu. Không khớp thì dừng, tìm lý do.

## Câu 1: dao động do seed

| Bộ | Run | Seed | Lần gom |
|---|---|---|---|
| `overhaul3-regroup` (66k, có nhãn) | 5, 11, 17, 23, 29, 35, 41, 47, 53, 59 | 42 tới 51 | Hai lần |
| `overhaul3-prod` | 2, 4, 9, 14, 21, 26, 28 | 42 tới 51 | Lần đầu |

Run của bộ 66k cách đều nhau. Run của prod là các run chứa 6 cụm ở câu 2, cộng run cuối. Thiếu RAM hoặc thời gian thì bỏ bớt seed từ 51 trở xuống, rồi mới bỏ bớt run; báo cáo ghi rõ đã bỏ gì.

**Lần gom hai trên bộ 66k.** Phần đem gom lại phụ thuộc LLM đã giữ cụm nào, mà seed mới thì không có LLM chấm. Thay bằng luật: cụm mới coi như được giữ khi từ nửa số bài của nó nằm trong cụm được giữ ở chuỗi gốc.

### Các số đo

1. **Chuyện có nhãn còn cụm riêng.** 12 sự kiện lớn của `benchmark-66k-v2`, xét ở run có từ 100 bài của sự kiện đó (40 bài khi tính cả lần gom hai). Có cụm riêng khi một cụm chứa từ nửa số bài của sự kiện, và từ 60% số bài của cụm là của nó. Bài có nhãn `unsure` hoặc không có nhãn thì không tính.
2. **Cụm có topic còn cụm tương ứng.** Lấy từng cụm được nối hoặc tạo topic ở chuỗi gốc (seed 42), tìm cụm của seed mới chứa nhiều bài của nó nhất:
   - **Còn:** cụm mới chứa từ nửa số bài của cụm cũ, và từ nửa số bài của cụm mới là của cụm cũ.
   - **Dính:** cụm mới chứa từ nửa số bài của cụm cũ, nhưng quá nửa cụm mới là bài khác.
   - **Tách:** không cụm mới nào chứa tới nửa, nhưng từ nửa số bài vẫn nằm trong các cụm.
   - **Tan:** còn lại, phần lớn bài thành bài đứng một mình.
3. **Mốc để so:** cùng cách đếm ở mục 2, nhưng so hai run liền nhau của chuỗi gốc, cùng seed 42, chỉ tính bài có mặt ở cả hai run. Số này cho biết đổi seed gây xáo trộn nhiều hay ít hơn việc sang run mới.
4. **Biên sai số cho backtest.** 57/70 cần LLM nối topic, soát topic và mở trend, nên **không chấm lại được ở đây**. Thay bằng phần gom cụm của bộ chấm: coi mọi cụm có từ 60% số bài thuộc một sự kiện là cụm đúng của sự kiện đó, rồi chấm 36 kỳ vọng (độ phủ, độ thuần, số mảnh của 12 sự kiện) theo ngưỡng của bộ nhãn, gộp các run của một seed. Độ phủ là phần bài của sự kiện nằm trong cụm đúng, độ thuần là phần bài đúng trong các cụm đó, số mảnh là số cụm chứa từ 10% bài của sự kiện, lấy trung bình các run.
   - Biên sai số là **khoảng từ thấp nhất tới cao nhất giữa các seed**, báo kèm độ lệch chuẩn.
   - Đối chiếu với số có sẵn: 59 run, 3 seed, không LLM ở [hdbscan-fair-comparison](../hdbscan-fair-comparison/REPORT.md).

## Câu 2: vì sao 6 cụm bị dính

### Chọn 6 cụm

Plan ghi "6/11 trend lẫn" mà không nêu tên. Tách bài của 11 trend lẫn ở run đỉnh thành bài trong cụm và bài lẻ, rồi đọc mẫu cụm (60 bài cho 6 cụm được chọn, 25 bài cho các cụm còn lại):

| Trend | Run | Bài trong cụm | Bài lẻ | Nguồn lẫn |
|---|---:|---:|---:|---|
| **F-16 rơi gần Hormuz** | 4 | 443 | 136 | Cụm |
| **Nổ khí gas Xô Viết Nghệ Tĩnh** | 2 | 490 | 2 | Cụm |
| **Jensen Huang điều trần** | 14 | 499 | 1 | Cụm |
| **Pickleball ở Đại hội** | 9 | 290 | 11 | Cụm |
| **Giáng sinh TP.HCM** | 21 | 321 | 1 | Cụm |
| **KOSMIK** | 26 | 168, lần gom hai | 13 | Cụm |
| V.League vòng 10 | 15 | 305 | 1.182 | Bài lẻ; cụm sạch |
| HLV Kim Sang Sik | 26 | 295 | 818 | Bài lẻ; cụm gần như sạch |
| Trump và Ukraine | 11 | 0 | 431 | Chỉ có bài lẻ |
| Champions League | 24 | 0 | 1.151 | Chỉ có bài lẻ |
| Mỹ và Iran ở Hormuz | 18 | 252 | 275 | Cả hai |

5 trend dưới khớp với câu "góp chính vào 5/11 trend lẫn" của lỗi 1, 6 trend trên là phần còn lại. Cụm Mỹ và Iran cũng lẫn tin quốc tế tổng hợp, nhưng bài lẻ nhiều hơn nên xếp vào nhóm bài lẻ.

### Đánh dấu "chuyện chính"

Mỗi cụm có một biểu thức từ khóa trong [`stories.json`](stories.json), áp cho phần đầu (150 hoặc 300 ký tự, viết thường) của mọi bài được đem gom trong lần gom đó. Từ khóa được đối chiếu với 60 bài đọc tay mỗi cụm; độ khớp từ 0,88 tới 1,00, ghi trong `stories.json`. Đáp án đọc tay (chỉ ID bài) ở [`results/read-by-hand.json`](results/read-by-hand.json). Từ khóa chỉ dùng để chẩn đoán, không đề xuất đưa vào pipeline.

### Truy từng bước

"Tách được" ở câu này nghĩa là có một nhóm bài chứa từ nửa số bài của chuyện chính, và từ **90%** số bài trong nhóm là chuyện chính. Dùng 90% vì ở vài cụm chuyện chính đã chiếm hơn 70% sẵn. Xét lần lượt, dừng ở bước đầu tiên không tách được:

| Bước | Cách xem | Nếu không tách được |
|---|---|---|
| 1. Vector đã trừ tâm, 1.024 chiều | Gom cây (average linkage, cosine) trên bài của cụm cộng bài chuyện chính nằm ngoài, xét mọi nhánh từ 20 bài | **Vector đã gần nhau sẵn** |
| 2. Sau UMAP, 5 chiều | Cùng cây, cùng tập bài, khoảng cách euclid | **UMAP ép lại** |
| 3. Cây của HDBSCAN | Mọi nhánh trong cây rút gọn của cả cửa sổ, với cỡ tối thiểu đang dùng (100, hoặc 40 ở lần gom hai) | **Mức tối thiểu**: phần tách ra không đủ bài để thành nhánh |
| 4. Cụm được chọn | Nhánh sạch có trong cây nhưng không được chọn | **HDBSCAN chọn cụm cha** |

**Do seed:** ở 9 seed còn lại, nếu từ 5 seed trở lên có cụm tách được chuyện chính thì kết luận là dính do seed, bất kể bảng trên. Từ 1 tới 4 seed thì ghi seed là yếu tố góp phần.

Đưa thêm số láng giềng: trong 10 bài gần nhất của mỗi bài chuyện chính, bao nhiêu là cùng chuyện, bao nhiêu là bài lạ trong cụm, bao nhiêu nằm ngoài, đo ở 1.024 chiều và ở 5 chiều.

**Chỉ tìm nguyên nhân.** Không đề xuất thay thuật toán.

## Giới hạn biết trước

- Một người đọc. Từ khóa có sai số.
- 10 seed là ít để ước lượng đuôi của phân bố.
- Dao động ở mức gom cụm không gồm dao động do LLM.
- Seed 42 là chuỗi gốc nên mục 2 của câu 1 so mọi seed với nó, không phải với "đáp án đúng".

## Chạy lại

```bash
docker exec -i overhaul-processor-1 python - overhaul3-regroup both 59 42,43 1300 < experiments/seed-variance/cluster_seeds.py > labels.jsonl
```

Test phần tính toán: `python3 -m unittest discover -s experiments/seed-variance`.
