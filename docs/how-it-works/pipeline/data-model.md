# Dữ liệu lưu ở đâu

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
| `run_documents` | Một bài trong một run | 5, bổ sung ở 7, 8, 9 |
| `document_embeddings` | Vector của một văn bản | 6 |
| `run_clusters` | Một cụm trong một run | 8, bổ sung ở 9 |
| `topics` | Một chuyện | 9, 10, 11 |
| `topic_assignments` | Bài này đang thuộc topic nào | 9, 10 |
| `topic_checks` | Một lần soát hoặc so cặp | 10, 11 |
| `topic_analyses` | Một lần LLM viết | 11 |
| `trends` | Một đợt nóng của topic | 12, 13 |
| `topic_observations` | Số đếm của một topic ở một run | 12, 13 |

## Ba điểm đáng nhớ

- **Tên và tóm tắt thuộc về topic, không thuộc về trend.** Trend chỉ có số liệu và trạng thái, nên hai đợt nóng của một chuyện không kể khác nhau.
- **Biểu đồ vẽ từ `topic_observations`,** mỗi run một điểm, liên tục qua nhiều trend.
- **Gỡ hay gộp topic không xóa dòng nào,** chỉ đánh dấu, nên khôi phục được.

## Hội đồng có thể hỏi

**Sao dùng MongoDB, không dùng PostgreSQL?** Bài từ 5 nguồn có cấu trúc khác nhau, và pipeline chủ yếu ghi hàng loạt rồi đọc theo ID. PostgreSQL mạnh hơn về khóa ngoại và nối bảng, nhưng hệ thống ít cần tới.

**Khóa ngoại trong sơ đồ có được database kiểm tra không?** Không. Đó là quan hệ do code giữ, MongoDB không ép.
