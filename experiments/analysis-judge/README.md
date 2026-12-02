# Chấm analysis topic và trend (plan v0.9 mục 3.4)

Đo chất lượng tên, summary và các list do ANALYZE_TOPICS / ANALYZE_TRENDS sinh ra, để so prompt cũ và mới bằng số thay vì đọc bằng mắt (Option B, chốt 01/12).

## Thành phần

| Bước plan | File | Trạng thái |
|---|---|---|
| 1. Reference card cho 14 trend | [references.json](../ground-truth/sets/trend-labels-20261127/references.json) | Nháp 02/12, **chờ Kiệt duyệt** |
| 2. Check tất định | [checks.py](checks.py), [test_checks.py](test_checks.py) | Xong; số đo nền ở dưới |
| 3. Rubric cho judge | [rubric.md](rubric.md) | `analysis-rubric-v1`, chốt trước khi sửa prompt |
| 6. Evidence replay | [dump_inputs.py](dump_inputs.py), [test_dump_inputs.py](test_dump_inputs.py) | Dump xong (02/12); chưa có runner gọi prompt cũ/mới |
| 5. Kiệt chấm mù 20–30 output | chưa có | Sau khi có output để chấm |

## Reference card

- Agent soạn từ `texts.jsonl` của các bài đã gán nhãn (không đọc topic, trend hay analysis của hệ thống), cùng luật độc lập với bộ nhãn.
- `must_mention[0]` là thực thể chính: title/name phải chứa một alias của nó. Mọi `must_mention` phải có mặt trong title/name hoặc summary.
- `key_facts` có `id` để verdict trích được; `off_topic` là hướng không được lan sang; `scope` là scope mong đợi của topic.
- Check thực thể đếm trên title/name và summary gộp lại: summary trend kể diễn biến dưới một title đã nêu câu chuyện, nên hay không lặp tên.
- Alias so khớp không phân biệt hoa thường, sau NFC. Kiểu bỏ dấu cũ/mới (`hoà`/`hòa`) là hai chuỗi khác nhau, nên card ghi cả hai khi cần.

## Chạy check tất định

```bash
python3 checks.py --references ../ground-truth/sets/trend-labels-20261127/references.json --outputs outputs.jsonl --report checks.json
```

```bash
python3 -m unittest test_checks test_dump_inputs -v
```

Định dạng `outputs.jsonl` ở docstring của [checks.py](checks.py). Script chỉ dùng thư viện chuẩn.

## Evidence replay

Dựng lại `TopicInput`/`TrendInput` bằng chính `_input` của processor, ghi kèm text evidence đúng như model nhận, nhãn trend của item (`tracked_label` của scorer bộ nhãn) và analysis series đã lưu. Cách chạy ở docstring của [dump_inputs.py](dump_inputs.py) (chạy trong container processor, chỉ đọc).

- Input dựng từ trạng thái topic/trend **hiện tại**, tại run phân tích gần nhất. Cache LLM chỉ lưu hash của evidence nên không khôi phục được evidence của run cũ (ví dụ run mở trend). Prompt cũ và mới cùng chạy trên evidence đã đóng băng này, đủ cho so cặp.
- Trend có thêm `rendered_evidence_naming`: cùng evidence nhưng bỏ câu chuyện đã khoá, tức thứ lần phân tích mở trend nhìn thấy. Dùng bản này để chấm title.
- File dump nằm ở `replay/`, **không commit** (chứa text bài gốc, giống `texts.jsonl`).

Dump 02/12 từ `bt-66k-v08-episode`, `bt-66k-v08-notx-r2`, `bt-66k-v08-base2`: 261 topic (71 map được vào 14 trend), 38 trend (33 map được). Analysis đã lưu đều là `topic-analysis-v5`, `trend-analysis-v3`.

### Số đo nền: check tất định trên analysis đã lưu

[results/checks-stored-topic-v5-trend-v3.json](results/checks-stored-topic-v5-trend-v3.json)

| | Số output | Tên/title 8–20 âm tiết | Tên/title có thực thể chính | Đủ thực thể | Số mục list đúng |
|---|---|---|---|---|---|
| Topic (`v5`) | 261 | 228/261 (87%) | 53/71 (75%) | 54/71 (76%) | 216/226 (96%) |
| Trend (`v3`) | 38 | 33/38 (87%) | 29/33 (88%) | 26/33 (79%) | 38/38 (100%) |

Title trend thiếu thực thể chính: `ecco` ở `notx-r2` ("Quyền lợi BHXH và nhu cầu việc làm thu hút chú ý"), hai trend `a2_prison_escape` nêu Khánh Hòa và tên phạm nhân nhưng không nêu Trại giam A2, một trend `shark_binh_trial` của `episode` có title lệch hẳn ("Làn sóng bài đăng mới lệch khỏi chuyến thăm châu Âu"). Analysis lưu ở series được sinh trên evidence của run lúc đó, không phải evidence đã dump, nên đây là số đo nền của pipeline, chưa phải điểm so prompt.

## Judge

Coding agent (Claude) chấm trực tiếp theo [rubric.md](rubric.md), không gọi API judge riêng (chốt 01/12). Điều kiện: blind A/B, rubric cố định, verdict lưu JSON, chấm từng item độc lập, Kiệt hiệu chỉnh mù.
