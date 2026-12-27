# Thử prompt cho bước 9 và 10

`measure.py` gọi LLM bằng đúng code của processor (`cluster_judge`, `topic_writer`, `topic_review`), không có prompt riêng.

| Lệnh | Đo gì |
|---|---|
| `clusters` | Một chuyện, quảng cáo, cùng chuyện với topic cũ; trên các cụm có nhãn |
| `topics` | Chọn các topic làm bộ thử từ chuỗi `overhaul-b-nollm`, chỉ chạy một lần |
| `first`, `update` | Viết lần đầu và cập nhật |
| `domain` | Lĩnh vực trên 141 topic có nhãn |
| `review` | Chấm gộp so với hỏi riêng |
| `score` | In số, là phần duy nhất được chép vào báo cáo |

Chạy trong image của processor, gắn hai thư mục:

- `/lab`: thư mục `experiments/` chứa các bộ nhãn.
- `/work`: thư mục làm việc ngoài repo. **Có nguyên văn bài đăng nên không được commit.**

Chọn LLM bằng biến môi trường `LLM_*` của processor (xem `apps/processor/.env.example`). Kết quả và nhận xét ở [REPORT.md](../REPORT.md).
