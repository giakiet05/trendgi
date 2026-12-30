# 6. Đổi văn bản thành vector (`EMBED_DOCUMENTS`)

> **Bước 6 đổi mỗi bài thành một dãy số (vector), để máy đo được hai bài gần nghĩa nhau tới đâu.**

**Tóm tắt.** Máy không so nghĩa trực tiếp trên chữ được. Bước này đổi mỗi bài thành 1.024 con số, sao cho hai bài gần nghĩa thì hai dãy số gần nhau. Dùng model multilingual-e5-large chạy trên GPU thuê của Modal.

## 1. Input, output

| | |
|---|---|
| **Input** | Danh sách bài của run, và các từ khóa đã dùng để tìm bài |
| **Output** | Mỗi bài và mỗi từ khóa một vector |
| **Ghi vào** | `document_embeddings`, `query_embeddings` |
| **LLM** | Không. e5 chỉ đổi chữ thành số, không viết ra chữ |

### JSON mẫu

**Input**, văn bản của bài và từ khóa đã tìm ra nó:

```json
{
  "document": "U17 Italy đấu Tây Ban Nha: Chung kết World Cup lịch sử, đội thắng lần đầu lên ngôi…",
  "query": "u17 italy vô địch thế giới"
}
```

**Output**, một dòng `document_embeddings`:

```json
{
  "document_id": "37093c8c…",
  "identity": {
    "model": "intfloat/multilingual-e5-large-instruct",
    "max_seq_length": 512,
    "normalize": true
  },
  "dimension": 1024,
  "vector": [0.0315, 0.0329, -0.0087, -0.0363, "… còn 1.020 số"]
}
```

Từ khóa cũng có một dòng như vậy trong `query_embeddings`, vector bắt đầu bằng 0,0295; 0,0242; −0,0105. Trong database, vector lưu dạng nhị phân cho gọn.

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

**Sao không dùng PhoBERT hay ViSoBERT?** Hai model đó là model nền, được dạy để hiểu chữ trong câu. Muốn so nghĩa tốt thì phải huấn luyện thêm bằng các cặp câu. e5 đã được huấn luyện sẵn cho việc đó và có điểm đo công khai trên tiếng Việt.

| | PhoBERT | ViSoBERT | multilingual-e5-large-instruct |
|---|---|---|---|
| Ai làm | VinAI | UIT | Microsoft |
| Ngôn ngữ | Tiếng Việt | Tiếng Việt | Khoảng 100 thứ tiếng |
| Học từ | Báo và Wikipedia | Bài đăng, bình luận mạng xã hội | Rất nhiều cặp văn bản liên quan nhau |
| Mạnh ở | Văn viết chuẩn | Teencode, emoji, viết sai chính tả | So nghĩa cả đoạn |
| Phải tách từ trước | Có | Không | Không |
| Dùng thẳng để so hai bài | Không tốt | Không tốt | **Tốt** |

- **PhoBERT và ViSoBERT học bằng cách điền từ bị che:** "U17 Ý vô địch World ___". Nhờ vậy chúng hiểu từ ngữ, nhưng chưa được dạy rằng hai bài cùng chuyện thì vector phải gần nhau.
- **e5 học thêm bằng các cặp văn bản:** cặp liên quan thì kéo lại gần, không liên quan thì đẩy ra xa. Mục tiêu là hai câu như "U17 Ý vô địch World Cup" và "Đội trẻ Italia lên ngôi ở Qatar" vẫn gần nhau, dù gần như không chung từ nào (ví dụ minh họa, chưa đo).
- **Dùng đúng bản `instruct`.** Bản e5-large thường kém 7 điểm gom cụm trên VN-MTEB.

**Đã thử hai model đó chưa?**

- **ViSoBERT:** đã thử ở thiết kế ban đầu ([ADR-0003](../../adr/0003-visobert-and-hdbscan-for-topic-clustering.md)). Gần như mọi bài dồn vào một cụm nên đổi sang e5 ([ADR-0012](../../adr/0012-processing-bertopic-without-bertrend.md)). Lần thử đó chỉ có 48 bài mẫu, chưa phải so sánh kỹ.
- **PhoBERT:** chưa thử trực tiếp. SimCSE-PhoBERT, bản đã huấn luyện thêm để so nghĩa, nằm trong nhóm thấp nhất về gom cụm trên VN-MTEB ([khảo sát](../../research/encoder-survey.md)).

**e5 có hiểu tiếng Việt hơn không?** Không khẳng định được. Với teencode, ViSoBERT có thể hiểu tốt hơn. Cái e5 hơn là so nghĩa giữa hai bài.

**Có tự huấn luyện model không?** Không. Đề tài tập trung vào hệ thống phát hiện trend, dùng model có sẵn.

## Code

- [embed_documents.py](../../../apps/processor/src/trend_processor/steps/embed_documents.py)
- [embedding.py](../../../apps/processor/src/trend_processor/processing/embedding.py): gọi Modal

---

**Tiếp theo:** [Bước 7. Loại bài lạc từ khóa](07-filter-off-query.md)
