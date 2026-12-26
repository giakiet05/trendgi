# Bài lẻ có nên tồn tại không

Bước 2 của [plan v0.9.24](../../docs/v0.9.24-plan.md), gói A. Tính lại từ data đã lưu, không gọi LLM, không gom cụm lại.
Cách đo và tiêu chí dưới đây viết ngày 27/12/2026, **trước khi chạy mô phỏng lần nào**, và không đổi sau khi thấy kết quả.

## Câu hỏi

Bài lẻ là bài ngoài mọi cụm được nối vào topic, nhưng đủ giống một topic nên được gắn để đếm (`run_documents.assigned_by = LOOSE`).
Đã chốt: bước soát chỉ đọc bài trong cụm. Còn lại: bài lẻ có được đếm cho trend không?

| Cách | Trong mô phỏng |
|---|---|
| Hiện tại | Đếm mọi bài của topic. Dùng để kiểm mô phỏng có đúng không |
| **A4** | Chỉ đếm bài `CLUSTER` |
| **A1** | Bài lẻ của một topic trong một run không nhiều hơn số bài trong cụm; giữ những bài giống topic nhất. Chỉ chạy khi A4 làm mất trend sạch |
| A2 | Số bài 24 giờ giống hệt A4, vì cả hai đều không đếm bài lẻ cho trend. Không chạy riêng |
| A3 | Không còn ý nghĩa: khi bước soát chỉ đọc bài trong cụm thì topic không thể bị "theo dõi" vì bài lẻ |

## Dữ liệu

`overhaul3-prod` (28 run) và `overhaul3-regroup` (59 run, bộ 66k), database lab `trend_overhaul`, chỉ đọc, lọc theo `run_ids` của chuỗi.
Nhãn sạch/lẫn lấy từ [overhaul3-prod-reading.json](../pipeline-overhaul/results/overhaul3-prod-reading.json); chuyện có nhãn của bộ 66k chấm bằng [trend_scoring.py](../ground-truth/trend_scoring.py) có sẵn.

## Mô phỏng

Đi từng run theo thứ tự. Dùng nguyên hàm của pipeline: `count_window`, `decide_open`, `follow_trend`, `may_open`, `cleared`.
Giữ nguyên như đã lưu: cụm, việc nối cụm vào topic, topic bị gỡ, topic bị gộp, tham số của chuỗi, nguồn bị sập.

**Trạng thái "đạt" khi không có bài lẻ** chỉ biết được một phần:

| Lần soát | Trạng thái dùng |
|---|---|
| Topic không có bài lẻ ở run đó | Đúng như đã lưu, vì LLM đọc đúng những bài đó |
| Topic có dưới 10 bài trong cụm | Không soát, giữ trạng thái cũ (luật `MIN_POSTS`) |
| Còn lại ("chưa biết") | **Ước lượng**: "đạt" thì vẫn "đạt"; "theo dõi" đổi thành "đạt" nếu hơn nửa số bài trong cụm nằm ở cụm mà LLM đã chấm là một chuyện (`one_story` từ 0,70); "gỡ" thì vẫn gỡ |

`one_story` là câu trả lời đã lưu của lời gọi 1, vốn chỉ đọc bài trong cụm. Cách ước lượng này được thử trên các lần soát không có bài lẻ, nơi đã biết đáp án.
Nếu độ chính xác cân bằng dưới 70% thì không tin ước lượng, chỉ báo cận dưới và cận trên.
Cận: cho mọi lần soát "chưa biết" nhận "đạt" hoặc "theo dõi" tùy ý, lấy số lần lật ít nhất và nhiều nhất.

A4 chạy hai lần: với trạng thái đã lưu, và với trạng thái ước lượng.

## Đo gì

- **Khớp với đã lưu** (chạy luật hiện tại): tỷ lệ dòng `topic_observations` khớp số bài 24 giờ, số kênh, số nguồn; khớp trend, trạng thái, số run nguội; danh sách trend khớp ID, lúc mở, lúc đóng, lý do đóng. **Dưới 99% thì dừng, tìm lỗi, chưa đọc kết quả A4.**
- **Mất trend**: trend có ở luật hiện tại mà topic đó không mở trend nào tới hết chuỗi.
- **Mở trễ / đóng sớm**: số run chênh so với trend gốc. Trễ quá 4 run (24 giờ) thì nêu riêng.
- **Vỡ trend**: một trend gốc thành từ hai trend trở lên.
- **Lật**: hai lần soát liền nhau của một topic, một lần "đạt" và một lần "theo dõi".
- **Nhảy số bài**: xét các cặp run liền nhau mà trend gốc đang mở ở cả hai. Nhảy lớn là số bài 24 giờ gấp hoặc giảm từ 2 lần **và** chênh từ 20 bài. Báo thêm trung vị của mức đổi tương đối `|b − a| / max(a, b)`.
- **Bộ 66k**: số mục đạt trên 70, số sự kiện lớn có trend, lúc mở trend của từng chuyện có nhãn.

## Luật chọn

1. **A4** nếu không trend sạch nào bị mất ở cả hai lần chạy, bộ 66k không mất trend của chuyện có nhãn nào, và số lần lật ước lượng giảm ít nhất một nửa.
2. Nếu A4 làm mất trend sạch thì chạy A1 và áp cùng tiêu chí.
3. Không cách nào đạt thì giữ như cũ.

Tiêu chí lật **không phân biệt được A4, A1 hay giữ như cũ**: vì bước soát đã chốt là chỉ đọc bài trong cụm, cả ba cho cùng một dãy trạng thái. Nó vẫn được đo để biết riêng quyết định đó có đạt mục tiêu của plan không.

## Không đo được

- Bỏ bài lẻ thì các bài đó quay lại nhóm được gom lần hai, nên cụm của lần gom hai có thể khác. Phải gom lại mới biết.
- Việc gộp topic trùng và nhớ topic đã gỡ có dùng cả bài lẻ để tính bài chung.
- Trạng thái "đạt" ở các lần soát "chưa biết".

Ba điểm này chỉ đợt backtest cuối mới trả lời được.

## Chạy lại

Script xuất data chạy trong container processor và chỉ đọc Mongo. File xuất không có nội dung bài nhưng có ID kênh, nên `$OUT` phải là thư mục ngoài repo.

```bash
docker exec -i overhaul-processor-1 python - overhaul3-prod < experiments/loose-posts/export_runs.py > "$OUT/prod.jsonl.gz"
docker exec -i overhaul-processor-1 python - overhaul3-regroup --items < experiments/loose-posts/export_runs.py > "$OUT/66k.jsonl.gz"
```

Phần còn lại chạy trong một container tạm từ image của lab, dùng code pipeline của repo:

```bash
docker run --rm --network none -v "$PWD:/repo:ro" -v "$OUT:/data" -v "$PWD/experiments/loose-posts/results:/results" \
  -e PYTHONPATH=/repo/apps/processor/src -e PYTHONDONTWRITEBYTECODE=1 --entrypoint python overhaul-processor:latest \
  /repo/experiments/loose-posts/analyze.py /data/prod.jsonl.gz /data/66k.jsonl.gz \
  --reading /repo/experiments/pipeline-overhaul/results/overhaul3-prod-reading.json \
  --labels /repo/experiments/ground-truth/sets/benchmark-66k-v2 --output /results
```

Test: cùng lệnh `docker run` trên, thay phần sau tên image bằng `-m unittest discover -s /repo/experiments/loose-posts`.

`diagnose.py` được viết **sau khi** thấy kết quả lần đầu, chỉ để giải thích, không dùng để chọn. Cùng lúc đó sửa một lỗi ghép trend: trend đã bị gộp từng bị tính là một mảnh của trend sống sót.
