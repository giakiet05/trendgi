# 8. Gom cụm (`CLUSTER_DOCUMENTS`)

> **Bước 8 gom các bài gần nghĩa thành cụm, để tìm ra những chuyện đang được nhiều người nói mà không cần biết trước chủ đề.**

**Tóm tắt.** Chia các bài trong 7 ngày thành những cụm gần nghĩa nhau. Dùng HDBSCAN, một thuật toán chuẩn, kèm một phép trừ tâm để các bài dễ tách hơn. Mỗi run gom lại từ đầu, nên cụm chưa có danh tính.

## 1. Input, output

| | |
|---|---|
| **Input** | Vector của các bài còn lại sau [bước 7](07-filter-off-query.md) |
| **Output** | Mỗi bài thuộc một cụm, hoặc không thuộc cụm nào |
| **Ghi vào** | `run_clusters`, `run_documents`, `run_cluster_maps` (bản đồ cụm trên admin) |
| **LLM** | Không |

### JSON mẫu

**Input**, vector của 52.777 bài và tham số:

```json
{
  "min_cluster_size": 100,
  "min_samples": 5,
  "reduction": "umap",
  "umap_neighbors": 10,
  "umap_components": 5,
  "seed": 42
}
```

**Output 1**, mỗi cụm là một dòng `run_clusters`:

```json
{
  "run_id": "01a2b408…",
  "label": 39,
  "size": 345,
  "sources": { "facebook": 81, "news": 89, "threads": 19, "tiktok": 45, "youtube": 111 },
  "representative_document_ids": ["1b485d05…", "fd5bf5f9…", "7b8230b0…"]
}
```

**Output 2**, mỗi bài biết mình ở cụm nào, ghi vào `run_documents`:

```json
{ "document_id": "37093c8c…", "cluster_label": 39 }
```

Cụm chỉ có số 39, chưa có tên. Run sau, cùng chuyện này có thể mang số khác.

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

### Trừ tâm: ví dụ và vì sao tính lại mỗi run

**Tâm** là vector trung bình của mọi bài đang xét. Ví dụ minh họa, mỗi bài chỉ có 2 con số, tâm là (8, 5):

| | Vector gốc | Sau khi trừ tâm |
|---|---|---|
| Bài bão | (9, 6) | (1, 1) |
| Bài bóng đá | (7, 6) | (−1, 1) |
| Bài giá vàng | (8, 3) | (0, −2) |

Trước khi trừ, ba bài chỉ về hướng khá giống nhau vì có chung phần (8, 5). Trừ đi rồi thì ba bài tách ra ba hướng.

Tâm không được lưu lại mà tính mới ở mỗi run:

- **Tâm cũ không còn đúng.** Run sau có bài mới vào và bài quá 7 ngày rơi ra, nên trung bình đổi, và vector đã trừ của mọi bài cũng đổi theo.
- **Tính lại rất rẻ,** dưới 1 giây cho khoảng 53 nghìn bài.
- **Lưu thì dễ dùng sai.** Hai vector đã trừ hai tâm khác nhau thì không so với nhau được.

Chỉ vector gốc từ e5 được lưu, vì tạo ra tốn GPU và không đổi khi văn bản không đổi.

## 4. Các con số

**UMAP**, rút 1.024 chiều còn 5:

| Thông số | Đang dùng | Nghĩa | Tăng lên thì | Chỉnh được |
|---|---|---|---|---|
| `n_neighbors` | 10 | Mỗi bài nhìn mấy bài gần nhất để giữ quan hệ | Thấy bức tranh rộng hơn, chuyện nhỏ dễ nhòa vào chuyện lớn | Có |
| `n_components` | 5 | Rút còn bao nhiêu chiều | Giữ nhiều thông tin hơn, nhưng khó thấy vùng dày đặc | Có |
| `min_dist` | 0 | Các điểm được nằm sát nhau tới đâu | Điểm bị dàn ra, khó gom cụm | Không |
| `metric` | cosine | So hai bài theo hướng vector | | Không |
| `random_state` | 42 | Seed, để chạy lại ra cùng kết quả | | Có |

**HDBSCAN**, tìm chỗ các bài chụm lại thành cụm:

| Thông số | Đang dùng | Nghĩa | Tăng lên thì | Chỉnh được |
|---|---|---|---|---|
| `min_cluster_size` | 100 | Cụm phải có ít nhất bao nhiêu bài | Ít cụm hơn, chỉ còn chuyện lớn | Có |
| `min_samples` | 5 | Quanh một bài cần mấy bài gần thì chỗ đó mới tính là dày đặc | Khắt khe hơn, thường nhiều bài lẻ hơn | Có |
| `cluster_selection_method` | `eom` | Ưu tiên cụm lớn, ổn định. Lựa chọn kia là `leaf`, chia thành nhiều cụm nhỏ | | Có |
| `metric` | euclidean | Khoảng cách thường, trên 5 chiều đã rút | | Không |

Quan trọng nhất là `min_cluster_size`, vì nó quyết định hệ thống nhìn thấy chuyện cỡ nào. Chọn 100 vì hệ thống nhắm vào chuyện lớn.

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

**Sao `min_samples` chỉ có 5?** Vì nó không quyết định cỡ cụm, việc đó là của `min_cluster_size`. Số 100 hỏi "nhóm này đủ đông chưa", số 5 hỏi "quanh bài này có đông không". Đã thử 2, 5, 10 và 20 trên bộ có nhãn, kết quả gần như không đổi ([số đo](../../../experiments/ground-truth/README.md)). Lần thử đó dùng cụm tối thiểu 150 bài và chưa trừ tâm, chưa đo lại với cấu hình hiện tại.

**Sao không dùng LDA?** LDA (Latent Dirichlet Allocation) bản thường bắt cho trước số chủ đề, mà ở đây không biết hôm nay có bao nhiêu chuyện. Nó đoán chủ đề từ việc những từ nào hay đi cùng nhau, nên yếu với bài ngắn và với cùng một chuyện mà mỗi người viết một kiểu.

| | LDA | HDBSCAN trên vector |
|---|---|---|
| Số chủ đề | Phải cho trước | Tự tìm ra |
| Dựa vào | Từ nào hay đi cùng nhau | Nghĩa của cả bài |
| Bài ngắn | Yếu, quá ít từ để đoán | Tốt hơn |
| Bài lẻ | Vẫn chia vào các chủ đề | Được để riêng |
| Kết quả là | Chủ đề rộng như "thể thao" | Gần với từng chuyện cụ thể hơn |

Loại LDA là do lập luận, **chưa chạy thử** trên dữ liệu của mình. Có bản mở rộng (HDP) tự tìm được số chủ đề, nhưng vẫn dựa vào từ trùng nhau.

**Sao không dùng BERTopic?** Đã dùng, từ 12/11 ([ADR-0012](../../adr/0012-processing-bertopic-without-bertrend.md)) tới 24/12/2026 ([ADR-0056](../../adr/0056-topic-centred-pipeline.md)). Hệ thống hiện vẫn cùng nền với nó, chỉ là gọi thẳng từng phần:

| Việc của BERTopic | Hiện nay |
|---|---|
| Đổi bài thành vector | Tự gọi e5, có lưu lại |
| UMAP | Gọi thẳng `umap-learn` |
| HDBSCAN | Gọi thẳng `hdbscan` |
| Rút từ nổi bật của mỗi cụm (c-TF-IDF) | LLM đọc bài rồi viết tên và tóm tắt |

Trước khi bỏ, thư viện chỉ còn dùng để đánh số cụm và rút từ nổi bật, mà LLM đã thay việc đó. c-TF-IDF chỉ dán nhãn sau khi gom xong, không quyết định bài nào vào cụm nào, nên bỏ nó không đổi cách gom. Gọi thẳng từng phần thì chèn được bước trừ tâm và thử riêng được từng khâu.

**Còn BERTrend?** Thư viện khác, phát hiện trend dựa trên BERTopic. Đã thử và loại ngay từ đầu:

- Độ nóng chỉ là số bài cộng dồn, không có lúc trend bắt đầu và kết thúc.
- Coi nguồn là tên miền web, hợp với báo hơn là mạng xã hội.
- Chạy theo ngày thì 2.288 trên 2.766 lát bị lỗi vì quá ít bài.
- Kéo theo nhiều thư viện nặng.

**Lấy nhãn ở đâu để đo?** Từ bộ 66k bài với các sự kiện được gán nhãn. Bộ này từng được dùng để chỉnh thuật toán trước, nên chưa phải tập kiểm tra độc lập.

## Code

- [cluster_documents.py](../../../apps/processor/src/trend_processor/steps/cluster_documents.py)
- [clustering.py](../../../apps/processor/src/trend_processor/processing/clustering.py): UMAP và HDBSCAN
- [centering.py](../../../apps/processor/src/trend_processor/processing/centering.py): trừ tâm

---

**Tiếp theo:** [Bước 9. Nối cụm vào topic](09-match-topics.md)
