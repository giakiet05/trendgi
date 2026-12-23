# Loại bài lạc từ khóa

> 23/12/2026. **Đã chốt giữ nguyên.** Bước trong pipeline: `FILTER_OFF_QUERY`.

**Tóm tắt.** Bài chỉ tìm thấy nhờ từ khóa mà nội dung quá xa từ khóa đó thì không đưa vào gom cụm. Giữ cơ chế và ngưỡng 0,21. Không gọi LLM.

## 1. Đang chạy thế nào

![Luồng hiện tại](images/filter-off-query-current.png)

Bài từ báo hoặc kênh theo dõi không bị xét. Bài bị loại vẫn được lưu cùng vector, nên đổi ngưỡng không phải tính lại vector.

## 2. Vì sao giữ

Đo trên 13 run cũ ([REPORT](../../experiments/hdbscan-fair-comparison/REPORT.md)): xét 14.320 bài, loại 2.865 bài.

| Bài bị loại | Số bài | Tỉ lệ |
|---|---:|---:|
| Không thuộc sự kiện nào có nhãn | 2.330 | 81% |
| Thuộc sự kiện, loại nhầm | 471 | 16% |
| Không chắc nhãn | 64 | 2% |

Loại được 44% số bài ngoài sự kiện bị xét, mất 5,4% số bài sự kiện bị xét. Trên bộ nhãn cũ, nâng ngưỡng từ 0,21 lên 0,30 chỉ bắt thêm nhiều nhất 5 bài lạc ([số đo](../../experiments/ground-truth/README.md)).

## 3. Chưa chắc

- "Ngoài sự kiện" là ngoài 14 sự kiện có nhãn, có thể lẫn chuyện thật khác.
- Chưa thử HDBSCAN khi tắt bước này. Thử thêm khi phát lại cả chuỗi run; kết quả không kém đi thì xét bỏ bước này.

## 4. Khi code

- Phép trừ tâm viết thành một hàm dùng chung với bước 8, không thành bước riêng. Mỗi bước vẫn tính tâm trên tập bài của mình.
- Dữ liệu quá sức một máy thì chia bằng Spark, vì từng bài được chấm độc lập sau khi có tâm ([hướng chung](clustering.md#khi-dữ-liệu-quá-sức-một-máy)).
