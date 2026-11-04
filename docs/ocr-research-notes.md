# OCR cho dữ liệu TikTok

Cập nhật: 03/11/2026.

## 1. Vấn đề và mục tiêu

Nhiều kênh TikTok dạng tin ngắn, tổng hợp sự kiện và nội dung cộng đồng đặt tiêu đề hoặc phần tóm tắt trực tiếp lên ảnh/video. Caption và hashtag có thể thiếu thông tin để nhận diện chủ đề. Vì vậy, chỉ dùng caption có nguy cơ bỏ sót nội dung hữu ích cho embedding và gom cụm.

Ảnh người dùng cung cấp có nội dung chính: “Thường xuyên trả lời tin nhắn công việc ngoài giờ có thể làm tăng gấp đôi nguy cơ rối loạn giấc ngủ.” Đây là bản đọc thủ công để minh họa, chưa phải kết quả chạy OCR và không phải xác nhận tính đúng đắn của phát biểu trong ảnh.

Mục tiêu là trích chữ với chi phí thấp, giữ được tên riêng và nội dung sự kiện, đồng thời có bằng chứng để kiểm tra và chạy lại thực nghiệm.

## 2. Trạng thái và phạm vi

- Đang nghiên cứu, chưa chốt engine hoặc tích hợp OCR vào hệ thống.
- Chưa cài thư viện, chạy benchmark hoặc xác nhận độ chính xác trên bộ ảnh TikTok thực tế.
- Note này không cho phép thay đổi backend, cấu hình seed hoặc khởi chạy cào.
- Code hiện ánh xạ `video.cover` vào `content.thumbnail_url` tại [TikTok parser](../apps/scraper/tiktok/src/tiktok_scraper/parser.py). Có URL chưa đồng nghĩa đã tải hoặc lưu ảnh.
- Ảnh cover và frame đang hiển thị khi xem video có thể khác nhau. Cần kiểm tra cover thực tế có chứa phần chữ mong muốn trước khi chọn cách thu thập.

## 3. Các lựa chọn và hướng thử nghiệm

| Lựa chọn | Chi phí và khả năng | Đánh đổi cần kiểm tra |
| --- | --- | --- |
| Tesseract với model tiếng Việt `vie` | Chạy local trên CPU, không phí API; có bộ model `tessdata_fast` ưu tiên tốc độ | Độ chính xác với dấu tiếng Việt, chữ cách điệu, nền phức tạp và bố cục nhiều vùng |
| PaddleOCR với cấu hình nhẹ hỗ trợ tiếng Việt | Chạy local trên CPU, không phí API; có bước phát hiện vùng chữ và nhận dạng | Nhiều thành phần triển khai hơn; cần chọn đúng model/ngôn ngữ và đo CPU, RAM thực tế |
| LLM có vision | Có thể đọc chữ và ngữ cảnh ảnh | Tốn phí API hoặc tài nguyên chạy local; cần kiểm soát việc suy diễn, thêm hoặc sửa chữ |

Đề xuất thử PaddleOCR bản nhẹ làm ứng viên chính và Tesseract làm baseline. Đây là đề xuất thực nghiệm, chưa phải quyết định công nghệ. Chưa đủ bằng chứng để kết luận engine nào rẻ nhất hoặc chính xác nhất trên data của hệ thống. Không phí API vẫn có chi phí tải ảnh, CPU, RAM và lưu trữ.

## 4. Luồng xử lý dự kiến

1. Lấy cover và kiểm tra ảnh có đủ thông tin. Ưu tiên ảnh thay vì tải video nếu cover đáp ứng nhu cầu.
2. OCR ảnh, giữ nguyên kết quả thô và vị trí các vùng chữ nếu engine cung cấp.
3. Tạo bản văn bản đã làm sạch: ghép dòng theo thứ tự đọc, xử lý khoảng trắng và lọc nội dung lặp không mang nghĩa chủ đề. Không cắt cố định một vùng cho mọi kênh vì template khác nhau.
4. Giữ caption, hashtag và OCR thành các nguồn riêng; tạo đầu vào kết hợp cho embedding, tránh lặp lại cùng một tiêu đề nhiều lần.
5. Nếu cover không chứa thông tin cần thiết, mới nghiên cứu lấy một số frame đại diện. Không OCR toàn bộ frame mặc định; đây là nhánh mở rộng, chưa triển khai.

Không dùng caption ngắn làm điều kiện duy nhất để OCR: caption dài vẫn có thể bỏ thiếu tên sự kiện nằm trên ảnh. Chính sách chọn item cần OCR phải được đánh giá trên mẫu thực tế.

Về ranh giới trách nhiệm, OCR là bước làm giàu dữ liệu trước embedding/gom cụm. Vị trí tải và lưu ảnh, contract truyền ảnh/tham chiếu ảnh và cách backend điều phối bước này chưa chốt; không mặc định scraper phải chạy OCR hoặc processor tự quản lý toàn bộ pipeline.

## 5. Lưu bằng chứng và tránh xử lý lặp

Các thông tin nên giữ cho thực nghiệm, chưa phải schema đã duyệt:

- `video_id`, URL ảnh nguồn, thời điểm tải và tham chiếu tới ảnh được lưu.
- Hash nội dung ảnh để phát hiện ảnh thay đổi và tái sử dụng kết quả khi phù hợp; không dùng URL làm khóa cache duy nhất.
- Engine, model, phiên bản và cấu hình tiền xử lý để tái hiện kết quả.
- Văn bản OCR thô, bản đã làm sạch và trạng thái xử lý. Phân biệt không phát hiện chữ với tải ảnh lỗi hoặc OCR lỗi.
- Vị trí vùng chữ và điểm nhận dạng nếu có. Điểm của engine không mặc định là xác suất đúng đã được hiệu chuẩn.

Với bộ dữ liệu thực nghiệm, cần lưu ảnh đã dùng để OCR theo chính sách dung lượng phù hợp; chỉ giữ URL có thể không đủ để chạy lại khi liên kết hết hạn. Khi cùng video và ảnh không đổi, cấu hình OCR không đổi thì không OCR lại chỉ vì có snapshot tương tác mới.

Không ghi đè caption gốc bằng OCR. Không dùng LLM âm thầm sửa tên riêng hoặc bổ sung thông tin còn thiếu. Ngày in trên ảnh chỉ là nội dung được nhận dạng, không tự động thay thế thời điểm xuất bản lấy từ nền tảng.

## 6. Thực nghiệm tối thiểu trước khi tích hợp

1. Chuẩn bị khoảng 100 ảnh từ nhiều kênh và template: nền đơn giản/phức tạp, chữ nhỏ/lớn, nhiều dấu tiếng Việt, tên riêng và chữ Việt–Anh. Kiểm tra cả trường hợp cover khác frame có chữ.
2. Chép tay phần chữ mục tiêu làm bản đối chiếu; phân biệt nội dung chủ đề với logo và chữ giao diện.
3. Chạy Tesseract và PaddleOCR trên cùng phần cứng, cùng bộ ảnh; ghi riêng thời gian khởi tạo model, thời gian xử lý ảnh, RAM và cấu hình CPU. Khi triển khai thử nghiệm trong dự án, chạy bằng Docker.
4. Đánh giá lỗi ký tự, lỗi tên người/tổ chức/sự kiện, số ảnh mất thông tin chính và lượng chữ nhiễu. Không chỉ đánh giá bằng vài ảnh rõ chữ.
5. So sánh chất lượng gom cụm với caption/hashtag và với caption/hashtag cộng OCR trên cùng tập item, cùng cấu hình xử lý còn lại. OCR cần chứng minh có ích cho bài toán topic, không chỉ đọc chữ đẹp.

Chưa đặt ngưỡng chất lượng hoặc tốc độ để chốt engine; quyết định sau khi có số đo. Việc lấy mẫu, cài dependency và chạy thử cần được chỉ đạo riêng.

## 7. Nguồn tham khảo

- [Tesseract: bộ model, đánh đổi tốc độ/độ chính xác và ngôn ngữ tiếng Việt](https://tesseract-ocr.github.io/tessdoc/Data-Files.html).
- [PaddleOCR: nhận dạng đa ngôn ngữ, có tiếng Việt](https://www.paddleocr.ai/latest/en/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.html).
- [PaddleOCR: cấu hình pipeline và CPU inference](https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/pipeline_usage/OCR.en.md).

Tài liệu thư viện có thể thay đổi. Cần kiểm tra phiên bản, model và hướng dẫn triển khai tương ứng tại thời điểm làm thực nghiệm; chưa dùng số benchmark của nhà phát triển để dự đoán throughput trên máy của dự án.

## 8. Ranh giới đã chốt ngày 03/11/2026

Đợt update scraper chỉ thu thập ảnh, chưa làm OCR. Threads cố lấy đủ ảnh đính kèm theo thứ tự; TikTok/YouTube giữ thumbnail. Module chung tải ảnh vào object storage qua S3 và phát tham chiếu trong raw event v2, giữ tương thích đọc v1. Storage local chuyển từ SeaweedFS sang MinIO theo [ADR-0010](adr/0010-minio-local-image-storage.md), giữ nguyên bucket/key của ảnh cũ và khả năng chuyển AWS. Ảnh lỗi giữ URL/mã lỗi; thiếu quan sát không được coi là không có ảnh. Phần OCR, đánh giá engine và retry ảnh độc lập sau run vẫn chưa triển khai.
