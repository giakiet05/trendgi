# ADR-0009: Lưu ảnh thu thập trong object storage tương thích S3

> Status: Superseded by [ADR-0010](0010-minio-local-image-storage.md)<br>
> Date: 2026-11-03<br>
> Governing SAD section: [Ranh giới dữ liệu Kafka](../03-architecture.md#2-technology-and-responsibilities)

ADR-0010 thay lựa chọn storage local bằng MinIO; ranh giới S3, contract media và quyền sở hữu dữ liệu trong quyết định này được giữ lại.

## Bối cảnh và động lực

Bộ dữ liệu thực nghiệm cần giữ ảnh bài Threads và thumbnail TikTok/YouTube để chạy lại OCR trong tương lai. URL nguồn có thể thay đổi hoặc không còn truy cập được. Kiệt đã chốt tải ảnh ngay trong scraper, lưu riêng bytes và metadata, dùng SeaweedFS local và có thể chuyển sang AWS S3 bằng cấu hình.

## Các phương án đã cân nhắc

- Chỉ lưu URL: nhẹ và ít thành phần, nhưng không giữ được đúng bytes ảnh đầu vào để tái hiện thực nghiệm.
- Lưu bytes trong Kafka: dữ liệu đi cùng event, nhưng làm tăng kích thước message, dung lượng broker và chi phí replay.
- Lưu object và tham chiếu trong Kafka: giữ ảnh độc lập với vòng đời broker, đổi lại thêm storage và không có transaction nguyên tử giữa object store và Kafka.

## Quyết định

Chọn SeaweedFS một node với persistent volume cho local, giao tiếp qua S3 bằng Boto3. MinIO Community được cân nhắc nhưng upstream đã archive; không bắt đầu triển khai mới trên nhánh này. Backend quản lý run và counters; scraper không ghi MongoDB. Module chung nằm trong `scraper_shared`, adapter nguồn giữ trách nhiệm quan sát ảnh. Chưa triển khai OCR hoặc worker tải ảnh riêng.

> In the context of reproducible multi-source experiments, facing expiring image URLs and a future AWS deployment, we decided for S3-compatible object storage with metadata references in Kafka, to preserve observed image bytes and reuse the same application code, accepting an additional storage service and non-atomic publication, because image retention must be independent of event replay.

## Hệ quả

- Raw event v2 giữ danh sách ảnh theo thứ tự, mức đầy đủ của quan sát và kết quả tải; validator vẫn nhận v1.
- Key dựa trên SHA-256 của bytes, không dựa trên event ID hoặc URL. Metadata giữ bucket/key, không chứa hostname nội bộ hoặc URL ký có thời hạn.
- Ảnh lỗi không làm mất item; thiếu ảnh được ghi nhận và làm health `DEGRADED`. Lỗi Kafka giữ counters đã xác nhận. Object không có event tham chiếu không bị tự xóa.
- AWS sử dụng region/bucket và credential chain của SDK; local dùng endpoint và path-style. Chuyển ảnh cũ cần copy object, giữ key và đổi tham chiếu nếu bucket đổi tên.
- Persistent volume một node không cung cấp dự phòng mất host. Ảnh ground truth không có lifecycle tự hết hạn; cần backup khi bộ dữ liệu trở thành tài sản nghiên cứu.

## Xác minh và điều kiện xem xét lại

Kiểm tra trong Docker: fixture ảnh qua S3 và Kafka riêng cho test, tải object lại đối chiếu bytes/hash, kiểm tra reuse và giữ ảnh khi tạo lại container. Tách hoàn toàn dữ liệu fixture khỏi Kafka dùng cho đợt thu thập thật. Benchmark dung lượng và throughput sau khi có mẫu được phép cào; chưa dùng giả định kích thước ảnh như số đo.

Xem xét worker ảnh riêng khi việc tải ảnh làm nghẽn collector hoặc cần retry bền vững độc lập sau khi run kết thúc. Xem xét triển khai nhiều node hoặc AWS khi cần dự phòng mất host.

## Tham khảo

- [Ghi chú OCR](../research/ocr-research-notes.md)
- [SeaweedFS](https://github.com/seaweedfs/seaweedfs)
- [Trạng thái MinIO Community](https://github.com/minio/minio)
- [Boto3 S3](https://docs.aws.amazon.com/boto3/latest/reference/services/s3.html)
