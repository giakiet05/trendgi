# Lọc diễn biến lặp và nhận định trước khi lưu (27/12/2026)

**Kết luận: đạt cả ba tiêu chí, ở cả hai bộ.** Model chấm (`typesafe/jev-1.16`) bỏ được mục ghi lại việc cũ bằng câu khác và mục chỉ là nhận định, không làm mất việc nào. Đã đưa vào ANALYZE_TOPICS.

## Cách làm

- Một lần gọi cho mỗi lần viết, hai câu đúng/sai cho mỗi mục mới: đã được ghi chưa, và có phải chỉ là nhận định không.
- Bỏ mục khi một trong hai xác suất ≥ 0,70. Đây là ngưỡng `llm_min_probability` có sẵn, không dò ngưỡng mới.
- Lời gọi lỗi hoặc bị từ chối thì giữ nguyên các mục và ghi vào bộ đếm `event_checks_failed`.

## Cách đo

- Phát lại các lần viết đã lưu, không gọi model viết. Mỗi lần viết được chấm dựa trên những gì bộ lọc đã cho qua trước đó, rồi áp giới hạn 5 mục mỗi ngày.
- **Bộ viết câu hỏi:** 225 mục của lần thử [writer-v4](../writer-v4/REPORT.md), 10 topic.
- **Bộ kiểm cuối:** 163 mục của 8 topic khác (`v0924-prod`, seed 42), do prompt cũ viết. Chạy đúng một lần.
- Tiêu chí ghi trong [plan v0.9.25](../../docs/v0.9.25-plan.md) và nhãn trong `labels.json` đã commit trước khi gọi Jev. Câu hỏi không phải sửa lần nào.

## Kết quả

| Tiêu chí | Ngưỡng | Bộ viết câu hỏi | Bộ kiểm cuối |
|---|---|---|---|
| Mục chỉ là nhận định | ≤ 5% | 5/161 (3,1%) | 1/95 (1,1%) |
| Mục lặp ý | ≤ 1 mỗi topic | nhiều nhất 1; tổng 2 | nhiều nhất 1; tổng 1 |
| Việc bị lọc mất hẳn | ≤ 5%, không mất bước ngoặt | 0/156 | 0/81 |

- 83 lần gọi, không lần nào lỗi, 116.571 token vào.
- Topic lặp nặng nhất (`46b83db9`): quyết định ngày 10/12 còn một mục, trước đó là bốn.

## Đo lại khi hỏi thêm câu về ý thiếu (`event-filter-v2`)

Lần gọi này về sau có thêm tóm tắt và một câu hỏi ([missing-main-event](../missing-main-event/REPORT.md)). Đo lại trên cùng hai bộ, vẫn đạt: nhận định 4,3% và 1,1%, nhiều nhất 1 mục lặp mỗi topic, mất 1/156 và 0/81 việc, không mất bước ngoặt nào.

## Giới hạn

- **Nhãn do AI gán, chưa có người kiểm lại.** 69 mục khó phân được ghi là "không rõ" và không tính vào kết quả. Bộ lọc bỏ 16 mục trong số đó (4 và 12). Nếu coi tất cả mục "không rõ" là việc thật thì tỷ lệ mất là 4/189 (2,1%) và 12/117 (10,3%).
- Giới hạn 5 mục mỗi ngày vẫn cắt thêm 27 và 10 việc phụ, không cắt bước ngoặt nào. Đây là giới hạn đã chốt, không phải lỗi của bộ lọc.
- Bộ lọc không thêm việc bị model viết bỏ sót. Topic `f27694b6` vẫn thiếu mục nói chính việc qua đời.
- Phát lại nên model viết không thấy danh sách đã lọc. Chưa chạy cả chuỗi viết và lọc với nhau bằng model thật.

## Chạy lại

`export_holdout.py` xuất bộ kiểm từ lab, `run_filter.py` phát lại và chấm. Kết quả từng mục ở `trial-result.json` và `holdout-result.json`, chỉ có số thứ tự.
