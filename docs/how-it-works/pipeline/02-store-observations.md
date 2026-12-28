# 2. Lưu bài vào database (`STORE_OBSERVATIONS`)

**Tóm tắt.** Bước này chép bài từ Kafka vào database bằng Spark. Bài chắc chắn không dùng được thì bỏ ngay tại đây. Mỗi lần cào được lưu nguyên bản, nên một bài cào ba lần có ba dòng nhưng vẫn chỉ tính là một bài.

## 1. Vào và ra

| | |
|---|---|
| **Nhận** | Khoảng bản ghi Kafka đã chốt ở [bước 1](01-seal-input.md) |
| **Trả** | Bài đã lưu, kèm số bài bị bỏ theo từng nguồn và lý do |
| **Ghi vào** | `item_observations` (mỗi lần cào), `content_items` (mỗi bài), bình luận |
| **LLM** | Không |

## 2. Ví dụ thật

Một video YouTube về trận chung kết U-17 World Cup được cào nhiều lần. Đây là hai lần đầu, giờ Việt Nam:

| Lần cào | Lượt xem | Lượt thích |
|---|---:|---:|
| 14/12, 22:42 | 149 | 0 |
| 15/12, 04:41 | 176 | 1 |

`item_observations` có mỗi lần cào một dòng, `content_items` chỉ có một dòng cho video này. Cả database lab có 177.210 bài và 562.961 lần cào, trung bình mỗi bài 3,2 lần.

## 3. Cách chạy

![Lưu bài](images/02-store-observations.png)

- **Ô 2.** Bài không có giờ đăng thì bỏ, không lấy giờ cào thay thế. Làm vậy thì bài cũ thành bài mới và tạo trend giả.
- **Ô 3.** So giờ đăng với **giờ cào**, không so với lúc chạy, để chạy lại vẫn ra cùng kết quả.
- **Ô 5.** Mỗi lần cào có một mã riêng, nên đọc lại cùng đoạn Kafka không sinh dòng trùng.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh được |
|---|---|---|
| 7 ngày | Tuổi tối đa của bài, bằng cửa sổ phân tích | Có |

## 5. Vì sao làm vậy

- **Bỏ bài cũ sớm đỡ được rất nhiều việc.** Trong bộ 66k (tháng 11/2026), 41.640 trên 65.985 bài (63%) đã quá 7 ngày ngay lần cào đầu.
- **Lưu nguyên bản từng lần cào** giữ được lịch sử tương tác, và xử lý lại được khi đổi luật làm sạch.
- **Dùng Spark** vì mỗi bài xử lý độc lập, dữ liệu lớn hơn thì chia được cho nhiều máy.

## 6. Giới hạn

- **Spark hiện chạy trên một máy.** Mỗi nguồn chỉ có một phân vùng Kafka, và mọi máy cùng ghi vào một MongoDB. Thêm máy lúc này chưa nhanh hơn.
- **Chưa có số đo** cho thấy Spark nhanh hơn Python thường ở bước này.
- Bài qua 7 ngày thì lượt thích và bình luận ngừng cập nhật.

## 7. Hội đồng có thể hỏi

**Dữ liệu chỉ vài chục nghìn bài, cần gì Spark?** Ở quy mô hiện tại thì chưa cần. Spark là đường mở rộng khi dữ liệu vượt quá một máy, và đúng với đề cương.

**Sao lưu nhiều dòng cho một bài?** Để biết lượt tương tác thay đổi ra sao và xử lý lại được từ dữ liệu gốc.

## Code

- [store_observations.py](../../../apps/processor/src/trend_processor/steps/store_observations.py)
