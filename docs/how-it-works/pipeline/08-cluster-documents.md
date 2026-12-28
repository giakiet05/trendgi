# 8. Gom cụm (`CLUSTER_DOCUMENTS`)

**Tóm tắt.** Chia các bài trong 7 ngày thành những cụm gần nghĩa nhau. Dùng HDBSCAN, một thuật toán chuẩn, kèm một phép trừ tâm để các bài dễ tách hơn. Mỗi run gom lại từ đầu, nên cụm chưa có danh tính.

## 1. Vào và ra

| | |
|---|---|
| **Nhận** | Vector của các bài còn lại sau [bước 7](07-filter-off-query.md) |
| **Trả** | Mỗi bài thuộc một cụm, hoặc không thuộc cụm nào |
| **Ghi vào** | `run_clusters`, `run_documents`, `run_cluster_maps` (bản đồ cụm trên admin) |
| **LLM** | Không |

## 2. Ví dụ thật

Run 06:00 ngày 15/12/2026: 52.777 bài ra 123 cụm. 12.012 bài (23%) không thuộc cụm nào.

| Cụm | Số bài | Nhận xét |
|---|---:|---|
| Triển lãm Quốc phòng quốc tế | 2.256 | Cụm sạch, gần như cả cụm là một chuyện |
| U-17 World Cup | 345 | Một chuyện |
| Tai nạn, cứu người khắp nơi | 420 | Cụm tạp: vụ cứu người ở Đà Nẵng chỉ chiếm 91 bài |

Cụm tạp là bình thường. Bước này chỉ biết "giống nhau", bước 9 mới xét "có phải một chuyện không".

## 3. Cách chạy

![Gom cụm](images/08-cluster-documents.png)

- **Ô 1, trừ tâm.** Mọi bài đều là tin tiếng Việt trong cùng một tuần nên vector lệch chung về một hướng, trông giống nhau hơn thực tế. Trừ đi vector trung bình thì chỉ còn phần riêng của từng bài.
- **Ô 2, UMAP.** Trong không gian 1.024 chiều, khoảng cách giữa các bài gần như bằng nhau nên khó thấy vùng dày đặc. Rút còn 5 chiều thì thấy rõ.
- **Ô 3, HDBSCAN.** Coi mỗi bài là một điểm, chỗ nào nhiều điểm chụm lại thì thành cụm. Không cần cho trước số cụm.

## 4. Các con số

Đều chỉnh được trên trang cấu hình.

| Số | Ý nghĩa |
|---|---|
| 100 bài | Cụm nhỏ nhất, vì hệ thống nhắm vào chuyện lớn |
| 5 | `min_samples`: một điểm cần mấy hàng xóm gần để tính là dày đặc |
| 10 láng giềng, 5 chiều | Tham số UMAP |
| 42 | Seed, để chạy lại ra cùng kết quả |

## 5. Vì sao làm vậy

- **HDBSCAN** không cần biết trước có bao nhiêu chuyện, và chấp nhận bài lẻ không thuộc cụm nào.
- **Trừ tâm giúp cụm khớp nhãn hơn rõ rệt.** Đo trên bộ 66k, 59 cửa sổ, trung bình 3 seed ([số đo](../../../experiments/hdbscan-fair-comparison/REPORT.md)):

| Khớp cụm với nhãn (ARI, cao nhất là 1) | Không trừ tâm | Trừ tâm |
|---|---:|---:|
| Bộ `full` | 0,663 | **0,780** |
| Bộ `flat` | 0,617 | **0,785** |

**Phương án đã loại:**

- **Valley Carve,** thuật toán nhóm tự xây: ở cỡ cụm 100 thì nhỉnh hơn một chút, nhưng có 32 tham số và khó giải thích.
- **Thêm TF-IDF (đếm từ):** ARI cao hơn, nhưng số sự kiện lớn đạt tiêu chí không tăng đủ mức đã đặt trước.
- **Cụm nhỏ hơn 100 bài:** bắt thêm sự kiện nhỏ nhưng ra quá nhiều cụm.

## 6. Giới hạn

- **Chuyện nhỏ hay chìm trong cụm chung.** Đây là lý do bước 9 có lần gom thứ hai.
- **Kết quả phụ thuộc seed.** Đổi seed thì tổng tiêu chí đạt trên bộ `full` dao động từ 63,6% tới 70,9%.
- **UMAP và HDBSCAN chạy trên một máy.** Đây là giới hạn cuối khi dữ liệu tăng rất lớn. Chia bằng Spark mới là hướng mở rộng, chưa thử.

## 7. Hội đồng có thể hỏi

**Sao không dùng K-means?** K-means bắt cho trước số cụm và ép mọi bài vào một cụm. Ở đây không biết hôm nay có bao nhiêu chuyện, và gần một phần tư số bài không thuộc cụm nào.

**Sao không dùng LDA hay BERTopic?** LDA dựa vào đếm từ, yếu với bài ngắn. BERTopic cũng là vector, UMAP rồi HDBSCAN; hệ thống dùng cùng nền đó, thêm trừ tâm và thay phần đặt tên bằng LLM.

**Lấy nhãn ở đâu để đo?** Từ bộ 66k bài với các sự kiện được gán nhãn. Bộ này từng được dùng để chỉnh thuật toán trước, nên chưa phải tập kiểm tra độc lập.

## Code

- [cluster_documents.py](../../../apps/processor/src/trend_processor/steps/cluster_documents.py)
- [clustering.py](../../../apps/processor/src/trend_processor/processing/clustering.py): UMAP và HDBSCAN
- [centering.py](../../../apps/processor/src/trend_processor/processing/centering.py): trừ tâm
