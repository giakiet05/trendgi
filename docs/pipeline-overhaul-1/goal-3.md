# Đợt sửa thứ ba: soát topic mọi run và giảm số bài mẫu

Kiệt duyệt ngày 24/12/2026. Kết quả đợt trước: [goal-2-report.md](goal-2-report.md).

## Việc cần làm

| # | Việc |
|---|---|
| 1 | Bốc bài mẫu ngẫu nhiên nhưng cố định theo ID bài |
| 2 | Thử 30, 20, 15 bài trên 310 cụm có nhãn nháp |
| 3 | Soát mọi topic ở mọi run, kể cả topic vừa tạo; dưới 10 bài thì bỏ qua |
| 4 | Chỉ mở trend ở run mà topic soát đạt |
| 5 | Topic chưa từng đạt: một lần "dưới một phần ba" là gỡ. Đã từng đạt: hai run liền |
| 6 | Không tạo lại topic vừa gỡ từ gần đúng những bài cũ; cụm sạch lên thì khôi phục topic cũ |
| 7 | Lab dùng lại cụm đã gom của chuỗi trước |
| 8 | Unit test, test tích hợp |
| 9 | Thử riêng cụm Binance và Harry Kane; hỏng thì dừng |
| 10 | Chuỗi `overhaul3-gemma`, đủ 59 run |
| 11 | Chấm điểm, đọc tay từng trend, so với chuỗi cũ |
| 12 | Cập nhật tài liệu, báo cáo, LOG; commit local |
| 13 | Một trang tổng hợp toàn bộ luật của hệ thống |

## Tiêu chí

- **Số bài mẫu:** chỉ giảm khi số chuyện thật nhận đúng không thua bản 30 bài quá 1 cụm và nhận nhầm không tăng.
- **Chuỗi 59 run:** kỳ vọng ít nhất 75,4%, ít nhất 10/12 sự kiện lớn có trend, không quá 5 trend sai, 0 vi phạm, ARI ít nhất 0,75.
- **Đọc tay:** không còn trend Harry Kane, không còn trend trùng tên. Trượt thì báo thật, không sửa nhãn, bộ chấm hay ngưỡng.

## Giới hạn

- Modal tối đa **8 USD** cho cả đợt, trên profile `trendgi-lab`; xong thì tắt Gemma. Không gọi OpenAI, không đụng acc Modal cũ ngoài phần embed đã có sẵn.
- Chỉ chạy local, chỉ commit local.

## Không làm

Thử lại luna, nâng ngưỡng 0,7, dùng lại câu trả lời cho cụm ít đổi, model nhỏ lọc trước.
