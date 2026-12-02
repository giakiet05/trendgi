# Tỷ lệ tuân thủ lược đồ JSON (plan v0.9 P2)

Đo hạng mục "Structured Output Parsing Rate" của đề cương: tỷ lệ lời gọi LLM trả về câu trả lời đầy đủ, đúng lược đồ.

```bash
docker cp experiments/structured-output/parse_rate.py deploy-processor-1:/tmp/parse_rate.py
docker exec deploy-processor-1 python /tmp/parse_rate.py --namespace live --namespace bt-66k-v08-episode --namespace all --output /tmp/parse-rate.json
docker cp deploy-processor-1:/tmp/parse-rate.json experiments/structured-output/results/local.json
```

Trên homeserver làm tương tự với container processor của Coolify (`docker ps | grep processor`). Script chỉ đọc.

## Đo cái gì

- Strict schema (Responses `text_format`, Decisions) đã bảo đảm cú pháp JSON, nên tỷ lệ này **không** đo lỗi parse cú pháp. Nó đo hai cách hỏng còn lại:
  - `REFUSED`: model từ chối (Responses có phần `refusal`, hoặc Decisions không trả đáp án cho câu hỏi);
  - `INCOMPLETE`: Responses bị cắt (`max_output_tokens`) hoặc rỗng (`empty_output`).
- Mỗi phân tích topic gồm 1 lời gọi Responses và 2 câu hỏi Decisions (`coherence`, `scope`); trend gồm 1 Responses và 2 câu hỏi (`sentiment`, `risk`). Mỗi phần được đếm riêng.
- Processor không thử lại khi model từ chối hay trả thiếu (SDK chỉ thử lại lỗi mạng, 429, 5xx), nên status lưu lại chính là kết quả của lời gọi đó.

## Nguồn số liệu

- **Chính:** lịch sử `topic_analyses`, `trend_analyses` (mỗi lần phân tích một bản ghi). Bản ghi có `usage.input_tokens = 0` là cache hit; cache chỉ lưu câu trả lời đầy đủ, nên cột "Gọi API" bỏ chúng đi để tỷ lệ không bị đẩy lên. Cột "Tính cả cache" để tham khảo.
- Bản ghi trước 02/12 không có `judgement_status` và `incomplete_reason`; script coi câu hỏi Decisions không có đáp án là `REFUSED`. Từ 02/12 processor lưu cả hai trường này, nên lý do `INCOMPLETE` được đếm.
- **Đối chiếu:** bộ đếm của `pipeline_runs` (`topics_refused`, `trends_incomplete`, `keyword_reviews_failed`...), có tính cả cache hit.
- **Chấm keyword:** review hỏng không được lưu vào proposal, nên chỉ đếm được qua `keyword_proposals_reviewed` / `keyword_reviews_failed` của run.

## Kết quả 02/12/2026

Xem [LOG.md](../LOG.md), mục P2. Tóm tắt: 0 `REFUSED`, 0 `INCOMPLETE` trên 4.888 lời gọi topic và 151 lời gọi trend ở local, 96 lời gọi topic live ở homeserver. Chấm keyword chưa có lời gọi nào (homeserver có 3 run `LLM_ASSISTED` nhưng không còn proposal PENDING để chấm).
