# Keyword review agreement

Đo mức LLM duyệt keyword (`LLM_ASSISTED`, ADR-0034) đồng ý với quyết định của admin.

```bash
docker cp experiments/keyword-review/evaluate.py deploy-processor-1:/tmp/evaluate.py
docker exec deploy-processor-1 python /tmp/evaluate.py --output /tmp/keyword-review.json
docker cp deploy-processor-1:/tmp/keyword-review.json experiments/keyword-review/output/
```

- Chỉ đọc; không ghi gì vào `keyword_proposals`. Câu trả lời của LLM đi qua `llm_analysis_cache`, nên chạy lại không tốn token.
- Cần database có proposal đã APPROVED/REJECTED. Stack local ngày 30/11 có 517 proposal, tất cả đều PENDING, nên chưa đo được độ khớp. Phải chạy trên dữ liệu homeserver sau khi admin duyệt đủ (ít nhất khoảng 30 quyết định).
- `--statuses PENDING --limit 5` là lượt chạy thử: xem câu trả lời của LLM nhưng không tính độ khớp.
