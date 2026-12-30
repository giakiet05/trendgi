# 7. Loại bài lạc từ khóa (`FILTER_OFF_QUERY`)

> **Bước 7 loại những bài không liên quan tới từ khóa đã tìm ra chúng, để bài lạc không làm bẩn các cụm.**

**Tóm tắt.** Tìm một từ khóa trên TikTok hay YouTube thường ra lẫn bài không liên quan. Bước này so bài với từ khóa đã tìm ra nó, quá xa thì loại khỏi run.

## 1. Input, output

| | |
|---|---|
| **Input** | Danh sách bài và vector của [bước 6](06-embed-documents.md) |
| **Output** | Danh sách bài còn lại |
| **Ghi vào** | `run_documents` (điểm giống, lý do loại) |
| **LLM** | Không |

### JSON mẫu

**Input**, bài và từ khóa, kèm vector của cả hai:

```json
{
  "document_id": "37093c8c…",
  "query": "u17 italy vô địch thế giới",
  "query_relevance_min": 0.21
}
```

**Output**, điền thêm vào dòng `run_documents`. Bài được giữ:

```json
{
  "document_id": "37093c8c…",
  "query_relevance": 0.863001,
  "excluded_reason": null
}
```

Một bài TikTok bị loại trong cùng run:

```json
{
  "document_id": "003599ed…",
  "query_relevance": 0.091348,
  "excluded_reason": "off_query"
}
```

## 2. Ví dụ thật

Run 06:00 ngày 15/12/2026: 6.325 bài bị xét, loại 427, còn 52.777 bài đi tiếp.

| Từ khóa | Bài tìm được | Điểm | Kết quả |
|---|---|---:|---|
| triển lãm quốc phòng 2026 uav | Khai mạc Triển lãm Quốc phòng quốc tế, 19 UAV bay chào mừng | 0,76 | Giữ |
| áp thấp nhiệt đới suy yếu 7/12 | Ưu đãi mặt nạ tẩy da chết, combo 2 giảm 40% | −0,03 | Loại đúng |
| bùi lý thiên hương omar harfouch | Bùi Lý Thiên Hương nhận 1 điểm tại MGI All Stars | 0,01 | **Loại nhầm** |

## 3. Cách chạy

![Loại bài lạc từ khóa](images/07-filter-off-query.png)

- **Ô 1.** Bài từ báo và từ kênh theo dõi không bị xét, vì không đến từ tìm kiếm.
- **Ô 2.** "Trừ tâm" là bỏ phần giống nhau của mọi bài trong cửa sổ, giải thích ở [bước 8](08-cluster-documents.md).

## 4. Các con số

| Số | Ý nghĩa | Chỉnh được |
|---|---|---|
| 0,21 | Điểm giống tối thiểu | Có, tắt hẳn cũng được |

## 5. Vì sao làm vậy

- **Bài lạc làm bẩn cụm.** Trên 13 run của bộ 66k, bước này xét 14.320 bài và loại 2.865. Trong số bị loại, 81% không thuộc sự kiện nào có nhãn, 16% là loại nhầm ([số đo](../../../experiments/hdbscan-fair-comparison/REPORT.md)).

## 6. Giới hạn

- **Loại nhầm nhiều với từ khóa ghép nhiều tên riêng.** Từ khóa ngắn chỉ gồm tên thì vector không giống một câu văn. Đọc thử 22 bài bị loại ngẫu nhiên trong run trên, khoảng một nửa thật ra đúng chuyện. Bù lại số bị loại chỉ là 0,8% tổng số bài.
- **Chưa thử** tắt hẳn bước này với cách gom cụm hiện tại.

## 7. Hội đồng có thể hỏi

**Có thể thay bằng cách kiểm tra bài có chứa từ khóa không?** Bài đúng chuyện hay dùng từ khác với từ khóa, nên so chữ dễ bỏ sót. Ngược lại, so nghĩa hay hụt với từ khóa toàn tên riêng, như ví dụ ở trên.

## Code

- [filter_off_query.py](../../../apps/processor/src/trend_processor/steps/filter_off_query.py)
- [relevance.py](../../../apps/processor/src/trend_processor/processing/relevance.py): cách tính điểm

---

**Tiếp theo:** [Bước 8. Gom cụm](08-cluster-documents.md)
