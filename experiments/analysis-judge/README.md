# Chấm analysis topic và trend (plan v0.9 mục 3.4)

Đo chất lượng tên, summary và các list do ANALYZE_TOPICS / ANALYZE_TRENDS sinh ra, để so prompt cũ và mới bằng số thay vì đọc bằng mắt (Option B, chốt 01/12).

## Thành phần

| Bước plan | File | Trạng thái |
|---|---|---|
| 1. Reference card cho 14 trend | [references.json](../ground-truth/sets/trend-labels-20261127/references.json) | Nháp 02/12, **chờ Kiệt duyệt** |
| 2. Check tất định | [checks.py](checks.py), [test_checks.py](test_checks.py) | Xong; số đo nền ở dưới |
| 3. Rubric cho judge | [rubric.md](rubric.md) | `analysis-rubric-v1`, chốt trước khi sửa prompt |
| 6. Evidence replay | [dump_inputs.py](dump_inputs.py), [run_prompts.py](run_prompts.py) và test | Dump xong; bên A (`v6`/`v4`) đã chạy 02/12: 124 item, 0 lỗi, 483k input token |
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
python3 -m unittest test_checks test_dump_inputs test_run_prompts -v
```

Định dạng `outputs.jsonl` ở docstring của [checks.py](checks.py). Script chỉ dùng thư viện chuẩn.

## Evidence replay

Dựng lại `TopicInput`/`TrendInput` bằng chính `_input` của processor, ghi kèm text evidence đúng như model nhận, nhãn trend của item (`tracked_label` của scorer bộ nhãn) và analysis series đã lưu. Cách chạy ở docstring của [dump_inputs.py](dump_inputs.py) (chạy trong container processor, chỉ đọc).

- Input dựng từ trạng thái topic/trend **hiện tại**, tại run phân tích gần nhất. Cache LLM chỉ lưu hash của evidence nên không khôi phục được evidence của run cũ (ví dụ run mở trend). Prompt cũ và mới cùng chạy trên evidence đã đóng băng này, đủ cho so cặp.
- Trend có thêm `rendered_evidence_naming`: cùng evidence nhưng bỏ câu chuyện đã khoá, tức thứ lần phân tích mở trend nhìn thấy. Dùng bản này để chấm title.
- File dump nằm ở `replay/`, **không commit** (chứa text bài gốc, giống `texts.jsonl`).

- **Card nào áp cho item nào (`card_label`):** trend theo nhãn tracked, vì trend là câu chuyện gây ra đợt tăng, dù câu chuyện đó chỉ chiếm phần nhỏ của topic (ca ECCO). Topic chỉ chấm theo card khi nhãn tracked cũng là nhãn đa số. Topic thùng chứa nuốt phần lớn một sự kiện nhỏ (tracked nhờ luật recall, ví dụ "Tin xe, giao thông và an toàn phương tiện" có 1,7% bài A2) không bị đòi đặt tên theo sự kiện đó. Lỗi đó thuộc gom cụm (3.5), không thuộc prompt.

Dump 02/12 từ `bt-66k-v08-episode`, `bt-66k-v08-notx-r2`, `bt-66k-v08-base2`: 261 topic (71 tracked một nhãn, 35 có card), 38 trend (33 có card). Analysis đã lưu đều là `topic-analysis-v5`, `trend-analysis-v3`.

### Số đo: check tất định

| Tập | Output | Tên/title 8–20 âm tiết | Tên/title có thực thể chính | Đủ thực thể | List đúng số mục | Report |
|---|---|---|---|---|---|---|
| Topic đã lưu (`v5`), evidence của run lúc đó | 261 | 228/261 | 35/35 | 33/35 | 216/226 | [json](results/checks-stored-topic-v5-trend-v3.json) |
| Trend đã lưu (`v3`), evidence của run lúc đó | 38 | 33/38 | 29/33 | 26/33 | 38/38 | [json](results/checks-stored-topic-v5-trend-v3.json) |
| Topic replay (`v6`), 86 item | 86 | 70/86 | 35/35 | 33/35 | 73/73 | [json](results/checks-replay-topic-v6-trend-v4.json) |
| Trend replay (`v4`, chế độ đặt tên) | 38 | 37/38 | 29/33 | 22/33 | 38/38 | [json](results/checks-replay-topic-v6-trend-v4.json) |

- Tên topic có card đều nêu đúng thực thể chính, ở cả v5 lẫn v6. Lỗi tên nằm ở trend.
- Trend đã lưu thiếu thực thể chính: `ecco` ở `notx-r2` ("Quyền lợi BHXH và nhu cầu việc làm thu hút chú ý"), hai trend A2 không nêu "Trại giam A2", một trend Shark Bình lệch hẳn ("Làn sóng bài đăng mới lệch khỏi chuyến thăm châu Âu").
- Trend replay `v4` thiếu: ECCO ("Lương, thưởng Tết và việc làm thu hút chú ý trở lại"), BIGBANG ("Tin giải trí rời rạc thu hút chú ý trên mạng xã hội"), Quán Nhà Haha ("Tin diễn viên và chương trình giải trí tăng chú ý"), Shark Bình ("Bằng chứng hiện có chưa xác nhận diễn biến về giá điện"). Đây đều là trend có câu chuyện chỉ chiếm phần nhỏ evidence. Evidence replay là của run phân tích **gần nhất**, nên với trend đã ENDED nó loãng hơn lúc mở trend. Judge (C3 `coverage_given_evidence`) tách được phần lỗi do evidence với phần lỗi do prompt.
- Số đã lưu và số replay **không so trực tiếp được**: khác evidence. Phép so prompt là replay A (`v6`/`v4`) với replay B (prompt mới) trên cùng file dump.

### Chạy prompt trên evidence đã dump

[run_prompts.py](run_prompts.py) gọi đúng analyzer OpenAI và hàm ghi analysis của processor trong container, nên output là thứ ANALYZE_TOPICS / ANALYZE_TRENDS sẽ lưu cho evidence đó (kể cả luật bỏ list của topic bị flag). Không ghi Mongo, không đi qua cache.

- Trend chạy ở chế độ đặt tên (bỏ câu chuyện đã khoá), vì title được viết ở lần mở trend.
- Trước khi gọi API, mỗi input dựng lại phải render ra đúng từng ký tự text đã dump; lệch là dừng.
- Chọn item tất định: mọi trend, mọi topic tracked một nhãn, và 15 topic không nhãn lấy mẫu theo seed `20261202`. Chạy phiên bản prompt khác với cùng tham số sẽ ra cùng tập item.
- Ghi nối vào file output và bỏ qua item đã có, nên run lỗi chạy lại không trả tiền hai lần.
- Chi phí đo thật: khoảng 0,8 input token mỗi ký tự evidence, tính cả 2 lời gọi; 124 item khoảng 450k input token mỗi phiên bản prompt.

```bash
docker exec -w /tmp/judge deploy-processor-1 python run_prompts.py --inputs inputs.jsonl --output outputs-current.jsonl --noise-sample 15
```

### Prompt B (`topic-analysis-v7`, `trend-analysis-v5`), 02/12: kết quả âm tính

Diff đầy đủ: [results/prompt-b-topic-v7-trend-v5.patch](results/prompt-b-topic-v7-trend-v5.patch). Code chưa commit vào processor. Chạy bằng `run_prompts.py` với code branch chép vào container (`PYTHONPATH`), cùng 124 item, cùng evidence với bên A. 0 lỗi; 495k input token (134k cached), 66k output.

Thay đổi so với A:
- **Topic:**
  - tìm chủ đề chính trước, bỏ bài lạc chủ đề;
  - tên khoảng 8–20 âm tiết, có danh từ riêng cụ thể nhất;
  - không nối chủ đề phụ bằng "và".
- **Trend:**
  - trend là câu chuyện gây ra đợt tăng;
  - bài evidence gắn tag `episode` / `background`;
  - topic đổi thành "Background topic (may contain unrelated stories)";
  - title khoảng 8–20 âm tiết, bắt buộc có danh từ riêng cụ thể nhất của câu chuyện.

| | A (`v6`/`v4`) | B (`v7`/`v5`) | Report B |
|---|---|---|---|
| Topic: tên có thực thể chính | 35/35 | 34/35 | [json](results/checks-replay-topic-v7-trend-v5.json) |
| Topic: tên 8–20 âm tiết | 70/86 | 81/86 | |
| Trend: title có thực thể chính | 29/33 | **22/33** | |
| Trend: đủ thực thể | 22/33 | 19/33 | |
| Trend: title 8–20 âm tiết | 37/38 | 38/38 | |
| Trend: list đúng số mục | 38/38 | 36/38 | |

- **B sửa được vài ca:**
  - ECCO `notx-r2`: "ECCO Việt Nam ngừng sản xuất, 12 doanh nghiệp muốn nhận lao động";
  - Trúc Nhân: "Trúc Nhân ra mắt album đầu tay Tân Mùi sau 14 năm".
- **B hỏng nặng hơn ở chỗ khác:**
  - ECCO `base2` → "GrabFood bàn chuyện quán cạn vốn phải đóng cửa";
  - Lào → "Quảng Ngãi dự kiến chấm KPI xử lý nhà đất dôi dư";
  - BIGBANG → "Cư dân mạng đòi Gấm Kami trở lại như xưa";
  - bầu cử Mỹ → "Roy Cooper giành ghế Thượng viện đầu tiên cho Dân chủ".
- **Nguyên nhân:** luật "danh từ riêng cụ thể nhất" làm model bám một chi tiết hẹp. Evidence replay của trend đã kết thúc lẫn bài lạc trong phần `episode`, nên B đặt tên theo chuyện lạc. A nhờ tên topic đứng đầu nên vô tình bám câu chuyện chính.
- **Kết luận:** không dùng B. Gốc của ca ECCO là gom cụm (ECCO không có topic riêng, xem [lab/reports/ecco-small-events](../lab/reports/ecco-small-events/REPORT.md)). Prompt chỉ sửa tầng đặt tên, nên sẽ làm lại sau khi gom cụm tách được sự kiện nhỏ. Judge chưa chạy, vì B thua ngay ở check tất định.

## Judge

Coding agent (Claude) chấm trực tiếp theo [rubric.md](rubric.md), không gọi API judge riêng (chốt 01/12). Điều kiện: blind A/B, rubric cố định, verdict lưu JSON, chấm từng item độc lập, Kiệt hiệu chỉnh mù.
