# Qwen tự host trên Modal: chạy được không, nhanh cỡ nào, lệch gpt-6-luna bao nhiêu

> 23/12/2026. App [`trend-llm`](../../packages/modal-apps/llm.py), chỉ dùng cho lab, test, benchmark. Prod vẫn dùng OpenAI.

**Kết luận:** dùng được cho benchmark. Trên 58 cụm có nhãn nháp, kết quả sau lọc ngang `gpt-6-luna`. Điểm yếu là chọn "cùng chuyện" cho các cụm chung chung, nhưng luồng v8 loại các cụm đó trước nên không ảnh hưởng.

## Cấu hình

`Qwen/Qwen3.6-35B-A3B-FP8`, revision `c653bba46dfa`, vLLM 0.35.0, một A100 80 GB, ngữ cảnh 32.768 token, tắt suy nghĩ, `temperature` 0.

## Tốc độ

| Việc | Số đo |
|---|---:|
| Từ lúc gọi tới lúc sẵn sàng (gồm chờ GPU, nạp và làm nóng model) | 351 giây |
| Viết tên, tóm tắt, ý chính: gọi từng cái | 3,0–5,0 giây, 46–84 token/giây |
| Viết: 32 lời gọi, 16 cái cùng lúc | 20,4 giây; 323 token/giây; 32/32 ra JSON đúng mẫu |
| Chấm: 58 cụm, 287 câu hỏi, 8 cụm cùng lúc | 84,2 giây; khoảng 9.300 token vào mỗi giây, gồm phần dùng lại từ cache |

## Chất lượng, ngưỡng 0,7

Cùng bài mẫu, câu hỏi và lựa chọn như lần chấm một lời gọi của `gpt-6-luna` ngày 23/12/2026 (`judge-ads-old58.jsonl`). Qwen hỏi từng câu một, trả lời một chữ cái, xác suất lấy từ logprobs.

| Chỉ số | Qwen | gpt-6-luna |
|---|---:|---:|
| Nhận đúng loại cụm | 48/48 | 47/48 |
| Giữ cụm "một chuyện" | 13/13 | 13/13 |
| Cụm được giữ, nhận đúng topic cùng chuyện | 11/11 | 11/11 |
| Cụm được giữ, nối nhầm | 1/27 | 2/30 |
| Mọi cụm, nhận đúng topic cùng chuyện | 19/29 | 27/29 |
| Mọi cụm, nối nhầm | 4/114 | 7/114 |

Hai model cho cùng câu trả lời ở 263/287 câu (91,6%). 22 trong 24 câu lệch là câu "cùng chuyện". Giữ hay bỏ cụm chỉ lệch 1 cụm (`01a27692:37`): luna giữ, Qwen bỏ, nhãn nháp là cụm nhiều chuyện.

## Bảo mật và chi phí

- Thiếu khóa hoặc sai khóa: 401. `/invocations` và `/metrics` bị chặn: 404.
- Modal báo khoảng 0,38 USD cho tải model, bật máy và cả lần đo. Số có thể còn tăng nhẹ vì Modal cập nhật trễ.
- App đã tắt sau khi đo. Địa chỉ của app là công khai, ai gọi vào cũng làm GPU bật, nên chỉ deploy khi cần.

## Chưa kiểm

- Nhãn là nhãn nháp, Kiệt chưa duyệt; mẫu nhỏ.
- Chưa thử qua processor: phần chấm (Decisions) chưa có đường nối tới máy chủ kiểu OpenAI.
- Chất lượng viết mới đọc 3 topic, chưa chấm. Chưa thử cập nhật nội dung và chấm từ khóa, cảm xúc, rủi ro.

## Chạy lại

Deploy theo [README](../../packages/modal-apps/README.md), rồi:

```bash
LLM_URL=<url> LLM_KEY_FILE=~/.config/trendgi/modal-llm.key LLM_CASES=<cases-old58.json> python3 experiments/self-hosted-llm/bench.py experiments/topic-matching-llm
```

`cases-old58.json` chứa nguyên văn bài nên chỉ có ở máy local. Số liệu: [`results/bench.json`](results/bench.json).
