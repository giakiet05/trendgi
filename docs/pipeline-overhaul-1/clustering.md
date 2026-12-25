# Gom cụm

> 23/12/2026. **Đã chốt**: HDBSCAN trên vector đã trừ tâm, cụm tối thiểu 100 bài. Đã code trên nhánh `refactor/pipeline-overhaul-1` (24/12/2026). Bước trong pipeline: `CLUSTER_DOCUMENTS`, nằm sau `FILTER_OFF_QUERY` và trước `MATCH_TOPICS`.

**Tóm tắt.** Bỏ Valley Carve, quay về HDBSCAN và thêm một phép trừ tâm. Ở cỡ cụm 100, hai cách đạt tổng tiêu chí gần bằng nhau, còn HDBSCAN đơn giản hơn nhiều. Cái giá là nhiều báo sai hơn trên bộ dữ liệu lớn, và sự kiện nhỏ thường bị trộn vào cụm chung.

## 1. Bước này làm gì

Chia các bài trong cửa sổ 7 ngày thành các cụm bài giống nhau. Mỗi run gom lại từ đầu, cụm chưa có ID lâu dài; việc đó thuộc [topic matching](topic-matching.md). Bước này không gọi LLM.

## 2. Đang chạy thế nào

![Luồng gom cụm hiện tại](images/clustering-current.png)

Valley Carve nối các bài giống nhau thành một mạng lưới, chia thành nhóm lớn, rồi tách chuyện nhỏ trong từng nhóm. Nó cần cả nghĩa lẫn từ ngữ (TF-IDF) ở nhiều chỗ: tạo mạng, nhập nhóm và tách nhóm.

## 3. Điểm nghẽn

- **Quá nhiều tham số.** 32 biến `PROCESSING_VALLEY_CARVE_*`, khó giải thích vì sao chọn từng giá trị.
- **Tự xây, khó bảo vệ.** Đây là chuỗi nhiều thuật toán và ngưỡng ghép lại, không phải một thuật toán chuẩn.
- **Nhiều code.** Khoảng 820 dòng cho thuật toán và bước nhập mảnh, thêm 1.480 dòng để chạy nó trên Spark.
- **Thế mạnh không được dùng.** Valley Carve giỏi tách sự kiện nhỏ, nhưng hệ thống nhắm vào chuyện lớn và đã bỏ cụm dưới 100 bài.

## 4. Hướng mới (đã chốt)

![Luồng gom cụm mới](images/clustering-proposed.png)

| Bước | Tham số |
|---|---|
| Trừ tâm | Không có tham số |
| Giảm chiều (UMAP) | 10 láng giềng, 5 chiều, khoảng cách cosine, seed 42 |
| Tìm vùng dày đặc (HDBSCAN) | Cụm tối thiểu 100 bài, `min_samples` 5, chọn cụm kiểu `eom` |

Đây là lần gom thứ nhất. `MATCH_TOPICS` gom thêm một lần phần bị bỏ, cụm từ 40 bài ([chi tiết](topic-matching.md#gom-lại-phần-bị-bỏ)).

Gom cụm bổ sung cho bài mới nổi (burst) vẫn tắt.

**Trừ tâm là gì, vì sao cần?** Các bài trong cùng cửa sổ có phần nội dung giống nhau, nên vector của chúng đều lệch về một hướng chung và trông gần nhau hơn thực tế. Trừ đi vector trung bình bỏ phần chung đó, để lại điểm riêng của từng bài. Ví dụ BIGBANG trên bộ `flat`: độ phủ tăng từ 0,48 lên 0,79, độ thuần từ 0,74 lên 0,88.

**Chỉ dùng vector đã trừ tâm để gom cụm.** Tâm cụm lưu lại vẫn tính từ vector gốc như hiện nay, vì trung bình của mỗi cửa sổ khác nhau nên vector đã trừ tâm không so được giữa các run.

**Code phải đổi:** hiện `HdbscanStrategy` đưa thẳng vector gốc vào UMAP. Phép trừ tâm đã có trong `build_run_features`, cần tách riêng ra để dùng lại mà không phải tính TF-IDF.

## 5. Bằng chứng

66k bài, 59 cửa sổ, trung bình 3 seed, không LLM. `full` là bộ đầy đủ hơn, tới khoảng 19.500 bài mỗi cửa sổ. Chi tiết: [REPORT](../../experiments/hdbscan-fair-comparison/REPORT.md).

| Bộ `full` | HDBSCAN gốc | **HDBSCAN trừ tâm** | HDBSCAN trừ tâm + TF-IDF | Valley Carve, ngưỡng 100 |
|---|---:|---:|---:|---:|
| Tổng tiêu chí đạt | 67,9% | **67,9%** | 68,5% | 68,5% |
| Khớp cụm với nhãn (ARI) | 0,663 | **0,780** | 0,888 | 0,834 |
| Báo sai | 16,0 | **15,3** | 14,3 | 10,3 |
| Sự kiện lớn đạt mọi tiêu chí (trên 7) | 4,0 | **4,7** | 6,0 | 6,0 |

| Bộ `flat` | HDBSCAN gốc | **HDBSCAN trừ tâm** | HDBSCAN trừ tâm + TF-IDF | Valley Carve, ngưỡng 100 |
|---|---:|---:|---:|---:|
| Tổng tiêu chí đạt | 65,5% | **72,1%** | 68,5% | 69,1% |
| Khớp cụm với nhãn (ARI) | 0,617 | **0,785** | 0,883 | 0,819 |
| Báo sai | 3,3 | **3,3** | 5,3 | 2,0 |
| Sự kiện lớn đạt mọi tiêu chí (trên 7) | 4,3 | **5,3** | 6,0 | 6,0 |

Trên `full`, trừ tâm không tăng tổng tiêu chí; lợi ích nằm ở độ khớp cụm và sự kiện lớn.

Giảm chiều một cửa sổ 19.400 bài mất khoảng 15 giây trên máy local, một luồng.

## 6. Phương án đã loại

| Phương án | Vì sao loại |
|---|---|
| Giữ Valley Carve | Số đo ở cỡ 100 tốt hơn một chút, nhưng phức tạp và khó bảo vệ |
| Thêm TF-IDF vào HDBSCAN | Luật đặt trước: phải đạt thêm ít nhất 2 tiêu chí ở nhóm sự kiện lớn mà báo sai không tăng. Thực tế chỉ thêm 0,7 (`flat`) và 0,3 (`full`) trên 27 |
| HDBSCAN trên vector gốc | Khớp nhãn kém hơn rõ trên cả hai bộ |
| Cụm nhỏ hơn 100 bài | Bắt được nhiều sự kiện nhỏ hơn, nhưng nhiều cụm hơn và lệch mục tiêu chuyện lớn |

## 7. Đánh đổi và rủi ro

- **Nhiều báo sai hơn trên `full`:** 15,3 so với 10,3. Matching mới bỏ cụm không phải một chuyện nên có thể giảm con số này, nhưng **chưa đo**.
- **Sự kiện nhỏ bị trộn vào cụm chung.** Cụm chứa vụ Binance chỉ có 21–38% bài đúng chuyện, Valley Carve là 93–94% (`full`). Matching mới sẽ bỏ cả cụm như vậy, nên chuyện nhỏ có thể mất hẳn.
- **Sự kiện lớn kém ổn định hơn.** BIGBANG trượt tiêu chí ở 2/3 seed trên `full`. TF-IDF chữa được ca này; nếu đo lại vẫn trượt thì đây là thứ đầu tiên nên xem lại.
- **Kết quả phụ thuộc seed.** Tổng tiêu chí trên `full` dao động 63,6–70,9%. Seed được cố định nên chạy lại cùng dữ liệu cho cùng kết quả, nhưng con số không vững tới từng điểm phần trăm.
- **Bộ nhãn thiên về Valley Carve:** nhãn và luật matching trong phép đo từng được dùng để chỉnh nó. Chưa có tập kiểm tra độc lập.

## 8. Ảnh hưởng tới phần khác

- **Spark:** chỉ Valley Carve gom cụm trên Spark. HDBSCAN chạy trên một máy, nên Spark chỉ còn ở bước đọc dữ liệu và tạo văn bản. Còn đáng giữ hay không: bàn ở mục 19 của [checklist](checklist.md).
- **Bản đồ cụm trên dashboard:** không còn dữ liệu các giai đoạn tách nhóm để hiển thị.
- **Cấu hình:** phần Valley Carve trong form dashboard, server và compose thành thừa.

## 9. Trước khi bỏ Valley Carve

1. Thêm phép trừ tâm vào nhánh HDBSCAN, kèm test.
2. Phát lại chuỗi run với HDBSCAN trừ tâm **và** matching mới, trên cả `flat` và `full`.
3. Đạt thì đổi mặc định sang HDBSCAN. Xóa code Valley Carve và Spark tương ứng ở một thay đổi riêng, để còn đường quay lại.

**Đạt khi:** báo sai trên `full` không cao hơn Valley Carve (10,3), và số sự kiện lớn đạt mọi tiêu chí không thấp hơn mức đo được ở đây (4,7).

## Dùng lại cụm trong lab

Chỉ khi chạy thử, bật bằng biến `PROCESSOR_CLUSTER_CACHE`. Cùng danh sách bài, cùng vector và cùng tham số thì lấy cụm đã gom ở chuỗi trước. Mỗi run của bộ 66k còn khoảng 60 giây thay vì 133, và hai chuỗi so được với nhau vì cùng cụm. Prod để tắt.

## Khi dữ liệu quá sức một máy

> Hướng mở rộng, **chưa nghiên cứu sâu, chưa thử**. Làm sau khi refactor xong đường chạy một máy.

Bước 6, 7 và phần đầu bước 8 có hai đường, chọn bằng cấu hình: mặc định chạy một máy, dữ liệu lớn chạy trên Spark.

| Phần việc | Chia nhiều máy được không |
|---|---|
| Trừ tâm | Được. Mỗi máy tính tổng và số bài, gộp thành một tâm rồi gửi lại. Đã có code trong nhánh Spark của Valley Carve (`processing/spark_clustering/features.py`, ADR-0050) |
| Tìm các bài gần nhau nhất | Được. Đã có code (`graph.py`) nhưng đang trộn TF-IDF, phải sửa. Dữ liệu rất lớn thì cần cách tìm gần đúng |
| UMAP | Bản đang dùng chạy một máy, nhưng nhận được danh sách bài gần nhau tính sẵn |
| HDBSCAN | Bản đang dùng chạy một máy, trên 5 số mỗi bài |

Với 10 triệu bài, vector gốc khoảng 41 GB còn vector sau UMAP khoảng 200 MB. Spark lo phần nặng về bộ nhớ; **thời gian chạy UMAP và HDBSCAN trên một máy vẫn là giới hạn cuối**.

Khi bỏ Valley Carve, giữ lại phần trừ tâm và tìm bài gần nhau của nhánh Spark.
