# TrendGi chạy như thế nào

Giải thích hệ thống **đang chạy**, theo code trên `dev` ngày 27/12/2026. Mỗi file là một bước, có flowchart, ví dụ thật, lý do và câu hỏi hay bị hỏi.

![Toàn hệ thống](images/system.png)

## Đọc gì trước

| Có bao lâu | Đọc |
|---|---|
| 10 phút | [Tổng quan pipeline](pipeline/00-overview.md) |
| 1 giờ | Thêm bước [8](pipeline/08-cluster-documents.md), [9](pipeline/09-match-topics.md), [10](pipeline/10-review-topics.md), [12](pipeline/12-detect-trends.md), [13](pipeline/13-update-trends.md). Đây là phần lõi của đề tài |
| Trước ngày bảo vệ | Mục 6 và 7 của mọi file: giới hạn, và câu hỏi của hội đồng |

## Các phần

- [pipeline/](pipeline/00-overview.md): từ bài thô tới trend
- `scraper/`: chưa viết

## Quy ước

- **Màu trong flowchart:** xanh dương là code, cam là LLM, vàng là rẽ nhánh, xanh lá là kết quả, xám là bỏ qua.
- **Ví dụ thật** lấy từ run cuối của backtest v0.9.24, mốc 06:00 ngày 15/12/2026. Backtest chạy trước vài luật thêm ngày 27/12; chỗ nào khác luật hiện tại thì file có ghi.
- **Lịch sử thay đổi,** cách cũ và các phương án đã bàn nằm ở [pipeline-overhaul-1](../pipeline-overhaul-1/README.md).
