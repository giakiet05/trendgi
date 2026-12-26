# So model chấm: Jev 1.16 và Gemini Decision 2

Mục đích: chọn model chấm (lời gọi 1, 4, 5, 6) khi chạy trên Sandbase, và xem thử DeepSeek V4.1 Flash có viết được topic (lời gọi 2) không.
Tiêu chí dưới đây viết ngày 26/12/2026, **trước khi gọi model lần nào**.

## Dữ liệu

60 cụm của namespace `overhaul3-regroup` (bộ 66k): lấy mỗi 8 run một run, cụm từ 40 bài và có ít nhất 10% số bài thuộc một chuyện có nhãn. Bài gửi đi là đúng 30 bài mà pipeline sẽ bốc (`pick`, seed 42), cắt 400 ký tự.

## Ba phép đo

| | Câu hỏi | Đáp án đúng |
|---|---|---|
| M1 | Kiểu lời gọi 5 mới: từng bài có thuộc chuyện của topic không (đúng/sai), 30 bài một lần gọi | Nhãn của từng bài |
| M2 | Lời gọi 1, câu `kind`: cụm có phải một chuyện không, ngưỡng 0,70 | Chuyện có nhãn chiếm hơn nửa cụm |
| M3 | Lời gọi 1, câu `same`: cụm có cùng chuyện với topic cũ không, ngưỡng 0,70 | Nhãn của topic cũ chiếm hơn nửa cụm |

M2 và M3 dùng nguyên prompt đang chạy, và so được với đáp án Gemma đã lưu của chính các cụm đó.

## Luật chọn

1. Loại model nào sai ở M2 nhiều hơn Gemma từ 4 cụm trở lên, hoặc M1 (độ chính xác cân bằng) dưới 85%.
2. Còn lại hai model: model nào hơn M1 từ 3 điểm phần trăm trở lên thì thắng.
3. Chênh ít hơn thế thì chọn model tốn ít tiền thật hơn.

## Phần viết

DeepSeek V4.1 Flash (bản miễn phí, tắt suy nghĩ) viết 10 topic của `overhaul3-prod` bằng nguyên prompt đang chạy. Đạt khi cả 10 lần trả JSON hợp lệ. Chất lượng câu chữ chỉ đọc và so với bản Gemma, không chấm điểm.

## Chạy lại

`export_set.py` chạy trong container processor và chỉ đọc Mongo. Nội dung bài cào nằm ngoài repo, nên `$OUT` phải là thư mục ngoài repo.

```bash
python3 -c "import json;print(json.dumps({r['content_item_id']:r['label'] for r in map(json.loads,open('experiments/ground-truth/sets/benchmark-66k-v2/labels.jsonl'))}))" > "$OUT/labels.json"
docker exec -i overhaul-processor-1 python -c "$(cat experiments/decision-models/export_set.py)" < "$OUT/labels.json" > "$OUT/set.json"
SANDBASE_API_KEY=... python3 experiments/decision-models/run_models.py "$OUT/set.json" "$OUT/answers"
python3 experiments/decision-models/score.py "$OUT/set.json" "$OUT/answers"
```
