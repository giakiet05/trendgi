# ADR-0035: Document giữ từng phần nội dung, processing chọn công thức ghép

> Status: Accepted<br>
> Date: 2026-11-30<br>
> Liên quan: [ADR-0029](0029-embedding-profiles-per-run.md) (profile theo run, cùng cách làm danh mục), v0.8.0-plan.md (local reference: `docs/plans/v0.8.0-plan.md`) mục 3.19 và 3.3

## Bối cảnh

- BUILD_DOCUMENTS ghép title, text, transcript, OCR, tags thành một chuỗi `analysis_text`, theo bộ luật cứng trong code (`VERSION_OPTIONS` của `compose.py`). Muốn thử đem nội dung khác đi embed (bỏ transcript, chỉ title, có cổng lọc) phải thêm version, build lại toàn bộ document rồi embed lại.
- Kiệt (30/11): preprocessing thiếu linh hoạt; mỗi loại nội dung nên nằm riêng, processing quyết định dùng cái nào.
- Câu hỏi transcript/OCR có ích hay gây loãng chỉ trả lời được bằng backtest, nên phải chạy được nhiều cách ghép trên cùng dữ liệu mà không đụng nhau.

## Quyết định

1. **Document lưu thêm `parts`, giữ version `v3`.**
   - BUILD_DOCUMENTS ghi `parts` = `title`, `text`, `transcript`, `ocr` đã làm sạch theo luật v3 (chuẩn hoá, bỏ hashtag rác và hashtag chữ ký kênh, lọc cue phụ đề, bỏ dòng watermark OCR, bỏ boilerplate YouTube), **không cắt trần, không khử trùng**, cùng `hashtags` và `sources` (observation của từng phần).
   - `analysis_text`, `text_parts`, `flags`, `keyword_tokens` giữ nguyên ý nghĩa: đó là kết quả của công thức mặc định.
   - Không đổi version vì `analysis_text` không đổi một ký tự. Server, dashboard, backtest và cache LLM đọc tiếp như cũ.
2. **Công thức ghép (recipe) là danh mục dùng chung**, `packages/contracts/src/trend_contracts/compose_recipes.json`, server có bản sao `go:embed` kèm test chống lệch, theo cùng cách làm với ADR-0029.
   - Mỗi recipe gồm danh sách phần theo thứ tự, trần từng phần, tổng trần, và cổng tuỳ chọn `{parts, tau, min_head_chars}`.
   - Recipe chỉ chọn và cắt, không đổi luật làm sạch. Đổi luật làm sạch vẫn là đổi version.
   - Danh mục ban đầu: `v3` (mặc định), `v3-notx`, `v3-noocr`, `title`, `title-text`, `v3-gated-p90` (τ 0,926), `v3-gated-p95` (τ 0,947).
3. **`compose_recipe` là tham số snapshot của run**, như `embedding_profile`: chọn trong config processing (nhóm Embedding), env `PROCESSING_COMPOSE_RECIPE`, override được trong backtest series và `lab run --set`.
4. **SELECT_DOCUMENTS ghép.**
   - **Recipe mặc định:** đi đường cũ, đọc `analysis_text` và cờ đã lưu.
   - **Recipe khác:**
     - ghép từng document từ `parts` bằng `compose_parts`, phát lại đúng thứ tự khử trùng, cắt và hashtag còn thiếu của v3;
     - tính lại `empty_text`, `short_text`, `reply`, `low_content`, `bot_author` trên text đã ghép;
     - document chưa có `parts` bị bỏ và đếm `documents_missing_parts`;
     - text ghép lưu một lần mỗi nội dung trong `composed_texts` (khoá SHA-256, kèm keyword token); `run_documents` chỉ giữ `text_sha256`.
5. **Cổng tương đồng:**
   - Với phần trong `gate.parts`, tính cosine giữa phần đó (đã cắt theo trần) và phần còn lại của document. Dưới τ thì bỏ phần đó khỏi document này.
   - Phần còn lại ngắn hơn `min_head_chars` thì giữ không xét (caption TikTok chỉ có hashtag).
   - Vector của các đoạn này dùng kho khoá theo nội dung `query_embeddings`, nên chạy lại hay recipe khác cùng đoạn không phải embed lại.
6. **Vector theo recipe:** recipe mặc định giữ khoá cũ `{document_id}:{identity_key}`, nên vector đã có vẫn dùng được, không cần chuyển dữ liệu. Recipe khác lưu ở `{document_id}:{identity_key}+{recipe}`. Hai recipe không bao giờ ghi đè vector của nhau. `topics.identity_key` vẫn chỉ là khoá encoder: đổi recipe không làm mất mạch topic.
7. **Bằng chứng gửi LLM không phụ thuộc recipe:** ANALYZE_TOPICS và ANALYZE_TRENDS vẫn dựng bài mẫu từ `item_documents.analysis_text`. Nhờ vậy series với recipe mới vẫn trúng `llm_analysis_cache` cho các cụm giống nhau.
8. **Lab:** `lab snapshot` copy thêm `media_ocr` và `composed_texts`; cổng tuân theo `--allow-embed`; `lab.sh` mặc định chấm bằng bộ nhãn trend; `evaluate_trends.py --compare <baseline.json>` áp luật X/Y của plan.

## Hệ quả

- Đo parity ngày 30/11 trên toàn bộ stack local (68.028 item, gồm 11.692 có transcript backfill và 22.221 có OCR): `compose_parts` với recipe `v3` khớp `analysis_text` 100%.
- Đổi nội dung embed giờ chỉ cần đổi config. Lần đầu dùng một recipe mới, EMBED tạo vector cho cửa sổ gom cụm dưới khoá của recipe đó.
- Document cũ cần một lần REPROCESS để có `parts`. Thiếu `parts` thì chỉ recipe mặc định dùng được, nên homeserver lên bản này không phải làm gì nếu vẫn dùng `v3`.
- Biến thể version cũ (`v3-notx`, `v3-noocr`, `v3-nobudget` trong `VERSION_OPTIONS`) vẫn giữ để `lab build --version` đọc được dữ liệu thí nghiệm cũ. Thí nghiệm mới dùng recipe.
- `embed-corpus` chưa có `--recipe`: lab và series embed phần thiếu ngay trong run, chỉ mất khả năng so thời gian run giữa các recipe.
