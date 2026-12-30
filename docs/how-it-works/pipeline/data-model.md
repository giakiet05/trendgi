# Dữ liệu lưu ở đâu

> **Trang này cho biết mỗi loại dữ liệu nằm ở bảng nào, bước nào ghi và giữ bao lâu.**

**Tóm tắt.** Dùng MongoDB. Sơ đồ dưới là 13 bảng chính, chia ba nhóm theo màu.

| Màu | Nhóm | Giữ bao lâu |
|---|---|---|
| Xanh dương | Bài viết | Lâu dài |
| Xanh lá | Topic và trend | Lâu dài |
| Xám | Chi tiết của từng run | Danh sách bài và cụm tự xóa sau 7 ngày |

![Các bảng chính](images/data-model.png)

## Bước nào ghi bảng nào

| Bảng | Mỗi dòng là | Bước ghi |
|---|---|---|
| `pipeline_runs` | Một lần chạy | Server |
| `item_observations` | Một lần cào một bài | 2 |
| `content_items` | Một bài | 2 |
| `item_documents` | Văn bản sạch của một bài | 4 |
| `run_documents` | Một bài trong một run | 5, bổ sung ở 7, 8, 9. Gộp topic ở 10, 11 thì sửa lại |
| `document_embeddings` | Vector của một văn bản | 6 |
| `run_clusters` | Một cụm trong một run | 8, bổ sung ở 9 |
| `topics` | Một chuyện, kèm các mảng của nó | 9, 10, 11 |
| `topic_assignments` | Bài này đang thuộc topic nào, mảng nào | 9, 10, 11 |
| `topic_checks` | Một lần soát, so cặp hoặc so tên | 10, 11 |
| `topic_analyses` | Một lần LLM viết | 11 |
| `trends` | Một đợt nóng của topic | 12, 13. Gỡ hoặc gộp topic ở 10, 11 thì đóng hoặc chuyển trend |
| `topic_observations` | Số đếm của một topic ở một run | 12, 13 |

## Bốn điểm đáng nhớ

- **Tên và tóm tắt thuộc về topic, không thuộc về trend.** Trend chỉ có số liệu và trạng thái, nên hai đợt nóng của một chuyện không kể khác nhau.
- **Biểu đồ vẽ từ `topic_observations`,** mỗi run một điểm, liên tục qua nhiều trend.
- **Gỡ hay gộp topic không xóa dòng nào,** chỉ đánh dấu, nên khôi phục được. Mô tả được mở rộng vì gộp cũng trả lại được, nhờ `topic_checks` lưu bản trước và bản sau.
- **Mảng nằm trong `topics.facets`,** không phải bảng riêng và không phải topic con. Mỗi topic có tối đa 8 mảng và luôn được đọc cùng topic.

## Hội đồng có thể hỏi

**Sao dùng MongoDB, không dùng PostgreSQL?** Bài từ 5 nguồn có cấu trúc khác nhau, và pipeline chủ yếu ghi hàng loạt rồi đọc theo ID. PostgreSQL mạnh hơn về khóa ngoại và nối bảng, nhưng hệ thống ít cần tới.

**Khóa ngoại trong sơ đồ có được database kiểm tra không?** Không. Đó là quan hệ do code giữ, MongoDB không ép.

---

**Tiếp theo:** [Các lời gọi LLM](llm-calls.md)
