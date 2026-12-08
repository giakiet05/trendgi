# ADR-0010: Dùng MinIO cho kho ảnh local

> Status: Accepted<br>
> Date: 2026-11-03<br>
> Governing SAD section: [Ranh giới dữ liệu Kafka](../03-architecture.md#2-technology-and-responsibilities)<br>
> Supersedes: [ADR-0009](0009-s3-image-archive.md)

## Bối cảnh

Kiệt chọn MinIO vì đã quen giao diện duyệt object và yêu cầu chuyển cả ảnh đã thu thập. Dữ liệu hiện có còn nhỏ; adapter Boto3 đã giao tiếp qua S3 và event không chứa endpoint nên không cần sửa scraper hoặc Kafka contract.

## Các phương án

- Giữ SeaweedFS, mở Admin/Filer UI: không phải chuyển dữ liệu, nhưng giao diện chưa quen với người vận hành.
- Chuyển MinIO: phù hợp cách vận hành hiện tại, đổi lại cần copy object và chấp nhận Community không còn được upstream bảo trì, giao diện chủ yếu là Object Browser.

## Quyết định

Chọn MinIO local một node, volume riêng, S3 tại port 9000 và Console tại port 9001; cả hai chỉ publish trên localhost. Build release `RELEASE.2025-10-15T17-29-55Z` từ source upstream đã xác minh commit, dùng image build/runtime cố định theo digest. Release này có bản vá mới hơn image MinIO sẵn trên máy.

> In the context of a local thesis image archive, facing an unfamiliar storage interface and an established S3 boundary, we decided for MinIO with its object browser, to simplify daily inspection, accepting an archived community upstream and a bounded object migration, because the operator explicitly prefers the familiar workflow.

Giữ nguyên kiến trúc của ADR-0009: scraper lưu bytes bằng S3, Kafka giữ tham chiếu bucket/key/hash và kết quả tải, backend giữ counters; không đưa bytes qua backend/MongoDB và chưa làm OCR. AWS vẫn dùng cùng adapter với cấu hình endpoint/region/bucket và credential chain của SDK.

## Hệ quả

- Copy object giữ nguyên bucket/key, content metadata và bytes; đối chiếu SHA-256 trước khi chuyển endpoint. Không sửa event cũ trong Kafka.
- Volume MinIO tách khỏi định dạng SeaweedFS; giữ volume SeaweedFS để rollback, không tự xóa.
- Account Console có credentials riêng trong file local được ignore và đặt quyền 0600. Scraper giữ credentials cũ, được initializer cấp quyền S3 read/write, không dùng account quản trị Console.
- Chỉ chọn backend local khác; cấu trúc thư mục, các module media và contract raw v2 không đổi. Không triển khai HA hoặc backup ngoài host trong bước này.

## Xác minh và xem xét lại

Kiểm tra đầy đủ object đã copy, upload/read/reuse qua adapter hiện có, event qua Kafka test riêng, truy cập anonymous bị từ chối, dữ liệu còn sau khi recreate container và đăng nhập Console nhìn thấy bucket. Xem xét lại khi cần triển khai production dài hạn hoặc cần tính năng quản trị Community không còn cung cấp.

## Tham khảo

- [MinIO upstream và trạng thái bảo trì](https://github.com/minio/minio)
- [Release được build](https://github.com/minio/minio/releases/tag/RELEASE.2025-10-15T17-29-55Z)
- [Phạm vi giao diện Community](https://github.com/minio/minio/issues/21317)
