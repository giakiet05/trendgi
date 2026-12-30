# TrendGi chạy như thế nào

Giải thích hệ thống **đang chạy**, theo code bản v0.9.32, lên prod ngày 29/12/2026. Mỗi file là một bước, có flowchart, ví dụ thật, lý do và câu hỏi hay bị hỏi.

![Toàn hệ thống](images/system.png)

## Đọc gì trước

| Có bao lâu | Đọc |
|---|---|
| 10 phút | [Tổng quan pipeline](pipeline/00-overview.md), [tổng quan scraper](scraper/00-overview.md) |
| 1 giờ | Thêm bước [8](pipeline/08-cluster-documents.md), [9](pipeline/09-match-topics.md), [10](pipeline/10-review-topics.md), [12](pipeline/12-detect-trends.md), [13](pipeline/13-update-trends.md). Đây là phần lõi của đề tài. Phần scraper thì đọc [hàng đợi](scraper/01-queue.md) và [TikTok](scraper/05-tiktok.md) |
| Trước ngày bảo vệ | Mục 6 và 7 của mọi file: giới hạn, và câu hỏi của hội đồng |

## Các phần

- [pipeline/](pipeline/00-overview.md): từ bài thô tới trend
- [scraper/](scraper/00-overview.md): từ kênh và từ khóa tới bài thô trong Kafka

## Quy ước

- **Màu trong flowchart:** xanh dương là code, cam là LLM, vàng là rẽ nhánh, xanh lá là kết quả, xám là bỏ qua.
- **Ví dụ thật** lấy từ run cuối của backtest v0.9.24, mốc 06:00 ngày 15/12/2026. Backtest đó chạy trước các luật thêm ở v0.9.25 tới v0.9.31; chỗ nào khác luật hiện tại thì file có ghi. Số đo mới nhất lấy từ backtest v0.9.30.
- **JSON mẫu** ở mục 1 của mỗi bước là dữ liệu thật, đã bỏ bớt trường phụ và cắt ngắn ID. Từ bước 2 tới 9 là cùng một video về trận chung kết U-17. Bước 10, 11 và 13 là topic chứa video đó. Mẫu nào lấy chỗ khác thì có ghi. Giờ trong JSON là UTC, cộng 7 ra giờ Việt Nam. Khối output theo đúng tên trường trong database. Khối input có khi gom từ nhiều bảng cho dễ đọc, nên không phải nguyên văn một dòng dữ liệu.
- **Ví dụ trong phần scraper** lấy từ bài thật trong Kafka của máy local, chiều 26/12 tới sáng 27/12/2026, không phải prod. Chỗ nào tự đặt số thì ghi "minh họa".
- **Lịch sử thay đổi,** cách cũ và các phương án đã bàn nằm ở [pipeline-overhaul-1](../pipeline-overhaul-1/README.md).
