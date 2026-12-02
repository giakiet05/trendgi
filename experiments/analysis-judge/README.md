# Chấm analysis topic và trend (plan v0.9 mục 3.4)

Đo chất lượng tên, summary và các list do ANALYZE_TOPICS / ANALYZE_TRENDS sinh ra, để so prompt cũ và mới bằng số thay vì đọc bằng mắt (Option B, chốt 01/12).

## Thành phần

| Bước plan | File | Trạng thái |
|---|---|---|
| 1. Reference card cho 14 trend | [references.json](../ground-truth/sets/trend-labels-20261127/references.json) | Nháp 02/12, **chờ Kiệt duyệt** |
| 2. Check tất định | [checks.py](checks.py), [test_checks.py](test_checks.py) | Xong |
| 3. Rubric cho judge | [rubric.md](rubric.md) | `analysis-rubric-v1`, chốt trước khi sửa prompt |
| 6. Evidence replay | chưa có | Dump `TopicInput`/`TrendInput` từ một namespace backtest |
| 5. Kiệt chấm mù 20–30 output | chưa có | Sau khi có output để chấm |

## Reference card

- Agent soạn từ `texts.jsonl` của các bài đã gán nhãn (không đọc topic, trend hay analysis của hệ thống), cùng luật độc lập với bộ nhãn.
- `must_mention[0]` là thực thể chính: title/name phải chứa một alias của nó. Mọi `must_mention` nên có trong summary.
- `key_facts` có `id` để verdict trích được; `off_topic` là hướng không được lan sang; `scope` là scope mong đợi của topic.
- Alias so khớp không phân biệt hoa thường, sau NFC. Kiểu bỏ dấu cũ/mới (`hoà`/`hòa`) là hai chuỗi khác nhau, nên card ghi cả hai khi cần.

## Chạy check tất định

```bash
python3 checks.py --references ../ground-truth/sets/trend-labels-20261127/references.json --outputs outputs.jsonl --report checks.json
```

```bash
python3 -m unittest test_checks -v
```

Định dạng `outputs.jsonl` ở docstring của [checks.py](checks.py). Script chỉ dùng thư viện chuẩn.

## Judge

Coding agent (Claude) chấm trực tiếp theo [rubric.md](rubric.md), không gọi API judge riêng (chốt 01/12). Điều kiện: blind A/B, rubric cố định, verdict lưu JSON, chấm từng item độc lập, Kiệt hiệu chỉnh mù.
