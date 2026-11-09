# Ghi chú module archive

Ngày chốt hướng đi: 2026-11-08. Chưa thiết kế kỹ thuật và chưa triển khai.

## Mục tiêu

Lưu data lâu dài trên Google Drive để giảm dung lượng cần giữ trên máy, đồng thời bảo toàn khả năng recover và chạy lại thực nghiệm. Người dùng hiện có 5 TB Drive để dự kiến sử dụng.

## Những điểm đã chốt

- Archive là module độc lập về trách nhiệm và vòng đời, do backend điều phối. Không coi archive là bước cuối bắt buộc của processing pipeline.
- Processing pipeline có thể yêu cầu archive nhưng không sở hữu toàn bộ vòng đời của nó. Archive có thể áp dụng cho data chưa xử lý, xử lý thành công hoặc xử lý lỗi.
- Chính sách kích hoạt cần linh hoạt: theo retention Kafka, số batch, dung lượng, yêu cầu của pipeline hoặc thao tác thủ công. Chưa chốt ngưỡng cụ thể.
- Processing, archiving và cleanup có trách nhiệm riêng. Archive thành công không tự động cho phép xóa bản data đang dùng.
- Khi giải phóng data, phải xét nhu cầu retry, khả năng recover và thứ tự xử lý; không chỉ xét việc đã upload lên Drive.
- Cần bảo toàn raw input, kể cả item bị preprocess loại, để có thể chạy lại khi thay đổi cách xử lý.

## Lý do tách vòng đời

Không muốn cứng nhắc theo chuỗi `Kafka → process → archive → xóa local`. Việc xử lý, lưu dài hạn và giải phóng dung lượng có thể cần thời điểm và điều kiện khác nhau.

Nếu data đã bị dọn rồi được phục hồi bằng cách publish lại vào luồng Kafka đang chạy, nó nhận offset mới và có thể được xử lý sau data mới. Giữ được nội dung chưa đồng nghĩa giữ được vị trí xử lý ban đầu. Đây là yêu cầu cần giải quyết khi bàn về recover; chưa chốt cách restore/replay.

Kafka tự xóa theo retention, không đợi processor hay archive hoàn tất. Archive theo retention phải diễn ra trước hạn, có khoảng dự phòng cho gián đoạn. Mốc 3–7 ngày mới là ví dụ thảo luận, chưa phải cấu hình đã áp dụng.

## Các phương án mới được đề xuất

Drive được định hướng làm kho archive; Kafka và MinIO giữ phần data đang cần truy cập. Upload và kiểm chứng phải hoàn tất trước khi đánh dấu bản archive đã sẵn sàng. Chưa chốt chính sách cleanup.

| Data | Định dạng đã cân nhắc, chưa chốt |
| --- | --- |
| Raw message Kafka, gồm transcript nếu có | JSONL nén, kèm metadata Kafka cần cho kiểm chứng/recover |
| Data đã xử lý | Parquet |
| Ảnh trong MinIO | Các gói tar, giữ object key/hash và liên kết về item |
| Thông tin từng gói archive | Manifest gồm phạm vi data, số record, phiên bản/cấu hình liên quan và checksum |

Chỉ archive JSONL không bảo toàn được ảnh nếu ảnh mới được tham chiếu bằng bucket/key. Cần xét data và tài nguyên liên quan cùng nhau, đặc biệt khi ảnh được dùng chung giữa nhiều batch.

## Bàn sau

- Vị trí code, ngôn ngữ, tiến trình/container và việc có tách thành service riêng hay không.
- Chính sách kích hoạt, điều kiện cleanup và cách bảo vệ data còn cần retry trước hạn retention.
- Đơn vị archive, định dạng, metadata và liên kết giữa raw data, kết quả xử lý và ảnh.
- Cách phục hồi phục vụ xử lý lại mà không mặc định đẩy data cũ xuống cuối luồng đang chạy.
- Trạng thái, retry và cách backend theo dõi archive độc lập với processing.
- Công cụ upload Drive, xác thực, kiểm chứng và xử lý gián đoạn. Rclone và Drive API mới là ứng viên.

Ghi chú này lưu hướng đi đã thống nhất; thiết kế triển khai và ADR tương ứng sẽ được bàn riêng trước khi code.
