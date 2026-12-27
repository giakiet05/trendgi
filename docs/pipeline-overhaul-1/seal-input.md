# Chốt đầu vào của run

> 23/12/2026. **Đã chốt**, đã code trên nhánh `refactor/pipeline-overhaul-1` (24/12/2026). Bước trong pipeline: `SEAL_INPUT`, bước đầu tiên.

**Tóm tắt.** Bước này chốt run sẽ xử lý đúng những bài nào và lấy "bây giờ" là lúc nào. Giữ nguyên cơ chế, chỉ ghi thêm giờ cào thành công gần nhất của từng nguồn để nhận ra nguồn sập.

## 1. Vì sao cần chốt

Scraper vẫn đẩy bài vào Kafka trong lúc pipeline chạy. Không chốt thì mỗi bước có thể thấy một tập bài khác nhau, và chạy lại sẽ ra kết quả khác.

## 2. Đang chạy thế nào

![Luồng chốt đầu vào hiện tại](images/seal-input-current.png)

- **Điểm đọc chỉ tiến khi cả run hoàn tất.** Run hỏng thì run sau đọc lại từ chỗ cũ; bước 2 bỏ qua bài đã lưu.
- **Chạy lại từ bước lỗi** dùng đúng khoảng bản ghi và mốc thời gian đã chốt.
- **Kafka mặc định giữ bài 14 ngày.** Bài hết hạn trước khi kịp đọc thì được đếm và báo trên dashboard.

## 3. Điểm nghẽn

- **Không biết nguồn nào đang sập.** Nguồn không có bài mới trông giống hệt nguồn bị sập.
- **Tạo lại Kafka topic có thể sót bài mà không báo,** nếu topic mới đã vượt điểm đọc cũ. Chỉ xảy ra khi tự tay xóa topic; khi đó dùng chức năng đặt lại điểm đọc. Không thêm logic cho ca này.

## 4. Hướng mới (đã chốt)

![Luồng chốt đầu vào mới](images/seal-input-proposed.png)

Ghi giờ cào thành công gần nhất của từng nguồn vào run. Luật [nguồn cào bị sập](update-trends.md#khi-nguồn-cào-bị-sập) có hai vế:

| Vế | Xét ở đâu |
|---|---|
| Quá 12 giờ không có lượt cào thành công | Từ giờ đã ghi ở bước này |
| Số bài 24 giờ dưới 30% trung bình 6 ngày trước | Đầu bước mở trend, vì phải lưu bài xong mới đếm được |

Ghi ở đây để chạy lại vẫn ra cùng kết quả, dù nguồn đã sống lại trong lúc đó.

## 5. Còn phải lo khi code

- Run đánh giá tại một mốc quá khứ không dùng giờ cào hiện tại được. Bộ dữ liệu thử không có thông tin này thì coi như mọi nguồn đều sống.
- Run cũ chưa có trường này cũng coi như mọi nguồn đều sống.
