# 6. Đổi văn bản thành vector (`EMBED_DOCUMENTS`)

**Tóm tắt.** Máy không so nghĩa trực tiếp trên chữ được. Bước này đổi mỗi bài thành 1.024 con số, sao cho hai bài gần nghĩa thì hai dãy số gần nhau. Dùng model multilingual-e5-large chạy trên GPU thuê của Modal.

## 1. Vào và ra

| | |
|---|---|
| **Nhận** | Danh sách bài của run, và các từ khóa đã dùng để tìm bài |
| **Trả** | Mỗi bài và mỗi từ khóa một vector |
| **Ghi vào** | `document_embeddings`, `query_embeddings` |
| **LLM** | Không. e5 chỉ đổi chữ thành số, không viết ra chữ |

## 2. Ví dụ (minh họa)

| Bài | Gần với "U17 Ý vô địch World Cup" |
|---|---|
| "Italia lần đầu lên ngôi ở giải U17 thế giới" | Rất gần, dù ít từ trùng |
| "Giá vàng hôm nay tăng" | Xa |

Trên GPU, làm mới 20.234 bài mất 307 giây khi gửi lần lượt. Run hằng ngày chỉ có khoảng 500–2.000 bài mới nên mất khoảng 13 giây.

## 3. Cách chạy

![Đổi văn bản thành vector](images/06-embed-documents.png)

- **Ô 1.** Vector gắn với đúng văn bản và đúng model. Đổi một trong hai thì mới phải tính lại.

## 4. Các con số

| Số | Ý nghĩa |
|---|---|
| 1.024 số | Độ dài vector của e5-large |
| 1.024 bài | Mỗi lượt gửi lên GPU |
| 4 lượt | Gửi cùng lúc. Mức chọn tạm, chỉnh được trong cấu hình |

## 5. Vì sao làm vậy

- **Chọn e5-large** vì nó đứng đầu nhóm model dưới 1 tỉ tham số về gom cụm trên VN-MTEB: 52,96 điểm, bge-m3 được 45,90 ([khảo sát](../../research/encoder-survey.md)).
- **Thuê GPU** vì CPU quá chậm: laptop làm 66k bài mất khoảng 15 giờ.

## 6. Giới hạn

- **Chưa so các model trên dữ liệu của mình.** VN-MTEB dịch máy từ tiếng Anh, không có văn mạng xã hội.
- **e5 là model đa ngữ,** còn đề cương ghi "mô hình nhúng tiếng Việt".
- **Phụ thuộc Modal.** Modal lỗi thì run dừng ở bước này, chạy lại được.

## 7. Hội đồng có thể hỏi

**Sao không dùng PhoBERT hay ViSoBERT?** Hai model đó chưa được huấn luyện để so độ giống giữa hai đoạn văn. e5 được huấn luyện đúng việc này và có điểm đo công khai trên tiếng Việt.

**Có tự huấn luyện model không?** Không. Đề tài tập trung vào hệ thống phát hiện trend, dùng model có sẵn.

## Code

- [embed_documents.py](../../../apps/processor/src/trend_processor/steps/embed_documents.py)
- [embedding.py](../../../apps/processor/src/trend_processor/processing/embedding.py): gọi Modal
